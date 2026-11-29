# -*- coding: utf-8 -*-
"""Check in tự động khi mở Odoo (Checklist NVBH › Check in tự động).

Mỗi lần Odoo đang mở gửi tín hiệu vị trí (hr_employee_location /update_position: lúc mở, mở lại app, rồi 5 phút / lần),
nếu người dùng có chức vụ Nhân viên / Cửa hàng trưởng / ASM / RSM / Giám sát thì ghi nhật ký:
một dòng cho mỗi (người dùng, ngày, cửa hàng). Lần đầu = giờ Check in, các lần sau cập nhật "Lần cuối mở app".
Người dùng chức vụ khác (QLBH, Admin, không có hồ sơ nhân viên...) không bị ghi gì.
Không đụng tới Báo cáo CV ASM (store.asm.work.report) đang tự Check in/out riêng cho ASM.
"""
import logging

from odoo import api, fields, models

from .store_asm_work_report import (
    DEFAULT_RADIUS_M, LOC_STATUS_LABELS, LOC_STATUS_SELECTION, MAX_ACCURACY_BONUS_M, MAX_GPS_ACCURACY_M,
    RADIUS_PARAM, RELIABLE_GEOCODE, _haversine_m,
)
from .store_role import ROLE_LEVEL_MAP, role_label, role_level

_logger = logging.getLogger(__name__)

# Chức vụ được tự Check in: Nhân viên (cấp 1), Cửa hàng trưởng (CHT, CHTTT, ASMTT), ASM, RSM, Giám sát (GS, GSTT)
AUTO_CHECKIN_ROLES = tuple(c for c, lv in ROLE_LEVEL_MAP.items() if lv in (1, 2, 3, 4, 5))


class StoreAutoCheckin(models.Model):
    _name = 'store.auto.checkin'
    _description = 'Check in tự động khi mở Odoo'
    _order = 'work_date desc, check_in_at desc, id desc'
    _rec_name = 'user_id'

    work_date = fields.Date('Ngày', required=True, index=True, readonly=True)
    user_id = fields.Many2one('res.users', string='Người dùng', required=True, index=True, readonly=True, ondelete='cascade')
    employee_id = fields.Many2one('hr.employee', string='Nhân viên', index=True, readonly=True, ondelete='set null')
    employee_code = fields.Char('ID HRM', readonly=True)
    role_code = fields.Char('Mã chức vụ', readonly=True, index=True)
    role_label = fields.Char('Chức vụ', readonly=True)
    role_level = fields.Integer('Cấp bậc', readonly=True, index=True)
    store_id = fields.Many2one('hr.store', string='Cửa hàng', index=True, readonly=True, ondelete='set null')
    mien = fields.Selection(related='store_id.mien', string='Miền', store=True, index=True)
    check_in_at = fields.Datetime('Giờ Check in', readonly=True)
    last_seen_at = fields.Datetime('Lần cuối mở app', readonly=True)
    open_count = fields.Integer('Số lần ghi nhận', default=1, readonly=True)
    latitude = fields.Float('Vĩ độ', digits=(10, 6), readonly=True)
    longitude = fields.Float('Kinh độ', digits=(10, 6), readonly=True)
    accuracy = fields.Integer('Sai số GPS (m)', readonly=True)
    distance = fields.Integer('Cách cửa hàng (m)', readonly=True)
    address = fields.Char('Vị trí Check in', readonly=True)
    ip = fields.Char('IP', readonly=True)
    device_name = fields.Char('Thiết bị', readonly=True)
    match_by = fields.Selection([('wifi', 'Wifi cửa hàng'), ('gps', 'GPS gần cửa hàng (4G)'),
                                 ('assigned', 'Theo lịch ca / CH phụ trách'), ('none', 'Ngoài cửa hàng')],
                                string='Nhận diện theo', readonly=True)
    status = fields.Selection(LOC_STATUS_SELECTION, string='Xác thực', readonly=True)
    note = fields.Char('Chi tiết xác thực', readonly=True)
    map_url = fields.Char('Bản đồ', compute='_compute_map_url')

    @api.depends('latitude', 'longitude')
    def _compute_map_url(self):
        for rec in self:
            rec.map_url = ('https://www.google.com/maps?q=%s,%s' % (rec.latitude, rec.longitude)
                           if (rec.latitude or rec.longitude) else False)

    # ------------------------------------------------------------------
    # Chỉ user được cấp quyền Xem mục này (hoặc Quản lý / Admin) mới xem được dữ liệu.
    # Phạm vi xem: NV chỉ thấy của mình; CHT thấy mình + NV cấp 1 tại cửa hàng mình;
    # ASM / RSM / GS theo phạm vi cửa hàng; Quản lý / Admin / phạm vi COMPANY thấy tất cả.
    # ------------------------------------------------------------------
    @api.model
    def _scope_domain(self):
        user = self.env.user
        if self.env.su or user._is_admin() or user.has_group('store_checklist.group_store_manager'):
            return []
        # Mục chỉ dành cho user được phân quyền (Phân quyền › Checklist NVBH › Check in tự động: Xem)
        rights = self.env['store.perm.rule']._rights()
        if rights is not None and not (rights.get('nvbh_autocheckin') or {}).get('read'):
            return [('id', '=', 0)]
        if getattr(user.sudo(), 'lug_data_scope', False) == 'company':
            return []
        own = [('user_id', '=', user.id)]
        emp = user.sudo().employee_id
        level = role_level(emp.checklist_role_code) if emp else 0
        if level == 1 or not emp:
            return own
        scope = self.env['store.audit']._user_store_scope()
        if level == 2:
            in_store = [('store_id', 'in', scope or [])] if scope is not None else []
            return ['|'] + own + ['&', ('role_level', '=', 1)] + (in_store or [('id', '!=', 0)])
        if scope is None:
            return []
        return ['|'] + own + [('store_id', 'in', scope)]

    @api.model
    def _search(self, domain, *args, **kwargs):
        extra = self._scope_domain()
        if extra:
            domain = extra + list(domain or [])
        return super()._search(domain, *args, **kwargs)

    # ------------------------------------------------------------------
    # Nhận tín hiệu mở app
    # ------------------------------------------------------------------
    @api.model
    def _radius(self):
        try:
            return int(self.env['ir.config_parameter'].sudo().get_param(RADIUS_PARAM) or DEFAULT_RADIUS_M)
        except (TypeError, ValueError):
            return DEFAULT_RADIUS_M

    @api.model
    def _assigned_stores(self, emp, today):
        """Cửa hàng của người dùng khi không nhận diện được qua wifi / GPS (vd. đang dùng 4G):
        ưu tiên cửa hàng có ca hôm nay trong Lịch xếp ca, rồi cửa hàng trên hồ sơ nhân viên."""
        Store = self.env['hr.store'].sudo()
        Line = self.env['store.nvbh.schedule.line'].sudo()
        key = (emp.name or '').strip().casefold()
        lines = Line.search([('work_date', '=', today)])
        stores = lines.filtered(lambda l: key and (l.staff_name or '').strip().casefold() == key).mapped('store_id')
        if stores:
            return stores
        ef = emp._fields
        for fname in ('store_id', 'managed_store_ids', 'store_ids', 'checklist_store_ids'):
            if fname in ef and emp[fname]:
                return emp[fname]
        return Store.browse()

    @api.model
    def _find_store(self, emp, ip, lat, lng, accuracy, today=False):
        """(cửa hàng, cách nhận diện): wifi (IP WAN trùng) -> GPS gần nhất trong bán kính
        -> cửa hàng theo lịch ca / phụ trách (4G, GPS không chuẩn) -> không có."""
        Store = self.env['hr.store'].sudo()
        sf = Store._fields
        prefer = Store.browse()
        if 'store_ids' in emp._fields:
            prefer |= emp.store_ids
        if 'checklist_store_ids' in emp._fields:
            prefer |= emp.checklist_store_ids
        if ip and 'wan_ip' in sf:
            stores = Store.search([('wan_ip', '=', ip)])
            if stores:
                mine = stores & prefer
                stores = mine or stores
                if len(stores) > 1 and (lat or lng):
                    stores = stores.sorted(lambda s: _haversine_m(lat, lng, s.latitude, s.longitude)
                                           if (s.latitude or s.longitude) else 1e9)
                return stores[:1], 'wifi'
        if (lat or lng) and 'latitude' in sf and not (accuracy and accuracy > MAX_GPS_ACCURACY_M):
            domain = [('latitude', '!=', 0), ('longitude', '!=', 0)]
            if 'geocode_status' in sf:
                domain.append(('geocode_status', 'in', list(RELIABLE_GEOCODE)))
            allowed = self._radius() + min(accuracy or 0, MAX_ACCURACY_BONUS_M)
            best, best_d = Store.browse(), None
            for s in Store.search(domain):
                d = _haversine_m(lat, lng, s.latitude, s.longitude)
                if d <= allowed and (best_d is None or d < best_d or (d == best_d and s in prefer)):
                    best, best_d = s, d
            if best:
                return best, 'gps'
        # 4G / mạng khác mà GPS không khớp cửa hàng nào: lấy cửa hàng theo lịch ca hôm nay / cửa hàng phụ trách
        assigned = self._assigned_stores(emp, today or fields.Date.context_today(self))
        if len(assigned) > 1 and (lat or lng):
            with_xy = assigned.filtered(lambda s: s.latitude or s.longitude) if 'latitude' in sf else assigned.browse()
            if with_xy:
                assigned = with_xy.sorted(lambda s: _haversine_m(lat, lng, s.latitude, s.longitude))
        if len(assigned) == 1 or (assigned and (lat or lng) and 'latitude' in sf and (assigned[0].latitude or assigned[0].longitude)):
            return assigned[:1], 'assigned'
        return Store.browse(), 'none'

    @api.model
    def _app_open_ping(self, user, ip, lat=False, lng=False, accuracy=False):
        """Gọi (sudo) mỗi lần Odoo của user gửi tín hiệu. Chỉ chức vụ trong AUTO_CHECKIN_ROLES; khác thì bỏ qua."""
        if not user:
            return False
        emp = user.sudo().employee_id
        code = (emp.checklist_role_code or '').strip().upper() if emp else ''
        if code not in AUTO_CHECKIN_ROLES:
            return False
        try:
            f_lat = float(lat) if lat not in (False, None, '') else 0.0
            f_lng = float(lng) if lng not in (False, None, '') else 0.0
            f_acc = int(round(float(accuracy))) if accuracy not in (False, None, '') else 0
        except (TypeError, ValueError):
            f_lat, f_lng, f_acc = 0.0, 0.0, 0
        Rec = self.sudo()
        now = fields.Datetime.now()
        today = fields.Date.context_today(Rec.with_context(tz=user.tz or 'Asia/Ho_Chi_Minh'))
        store, match_by = self._find_store(emp.sudo(), ip, f_lat, f_lng, f_acc, today)

        rec = Rec.search([('user_id', '=', user.id), ('work_date', '=', today),
                          ('store_id', '=', store.id or False)], limit=1)
        if rec:
            vals = {'last_seen_at': now, 'open_count': rec.open_count + 1}
            if match_by == 'wifi' and rec.match_by != 'wifi':
                # lần sau vào được wifi cửa hàng: nâng mức nhận diện + xác thực lại
                res = self.env['store.asm.work.report'].sudo().new({'store_id': store.id})._verify_location(
                    f_lat, f_lng, f_acc, ip)
                vals.update({'match_by': 'wifi', 'status': res['status'], 'distance': res['distance'],
                             'note': ('Đã vào wifi cửa hàng lúc mở app lần sau; %s' % res['note'])[:250]})
            rec.write(vals)
            return rec.id

        if store:
            res = self.env['store.asm.work.report'].sudo().new({'store_id': store.id})._verify_location(
                f_lat, f_lng, f_acc, ip)
            if match_by == 'assigned':
                res['note'] = ('Mạng 4G / khác, lấy cửa hàng theo lịch ca / phụ trách; %s' % res['note'])[:250]
        else:
            res = {'status': 'invalid' if (f_lat or f_lng) else 'unknown', 'distance': 0,
                   'note': 'Không ở wifi cửa hàng và không có cửa hàng nào trong bán kính GPS'
                           if (f_lat or f_lng) else 'Không lấy được GPS, IP không thuộc cửa hàng nào'}
        rec = Rec.create({
            'work_date': today,
            'user_id': user.id,
            'employee_id': emp.id,
            'employee_code': (getattr(emp, 'barcode', False) or getattr(emp, 'identification_id', False) or '') or False,
            'role_code': code,
            'role_label': role_label(code),
            'role_level': role_level(code),
            'store_id': store.id or False,
            'check_in_at': now,
            'last_seen_at': now,
            'open_count': 1,
            'latitude': f_lat,
            'longitude': f_lng,
            'accuracy': f_acc,
            'distance': res['distance'],
            'address': self.env['store.asm.work.report']._reverse_geocode_addr(f_lat, f_lng) or False,
            'ip': ip or False,
            'device_name': (emp.device_name if 'device_name' in emp._fields else False) or False,
            'match_by': match_by,
            'status': res['status'],
            'note': (res['note'] or '')[:250] or False,
        })
        _logger.info('Check in tự động: %s (%s) tại %s [%s]', user.login, code, store.display_name or '-',
                     LOC_STATUS_LABELS.get(res['status'], ''))
        return rec.id
