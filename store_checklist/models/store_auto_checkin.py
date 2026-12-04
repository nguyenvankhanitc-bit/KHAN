# -*- coding: utf-8 -*-
"""Check in tự động khi mở Odoo (Checklist NVBH › Check in tự động).

Mỗi lần Odoo đang mở gửi tín hiệu vị trí (hr_employee_location /update_position: lúc mở, mở lại app, rồi 5 phút / lần),
nếu người dùng có chức vụ Nhân viên / Cửa hàng trưởng / ASM / RSM / Giám sát thì ghi nhật ký:
một dòng cho mỗi (người dùng, ngày, cửa hàng). Lần đầu = giờ Check in, các lần sau cập nhật "Lần cuối mở app".
Người dùng chức vụ khác (QLBH, Admin, không có hồ sơ nhân viên...) không bị ghi gì.
Không đụng tới Báo cáo CV ASM (store.asm.work.report) đang tự Check in/out riêng cho ASM.
"""
import json
import logging
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from .store_asm_work_report import (
    DEFAULT_RADIUS_M, LOC_STATUS_LABELS, LOC_STATUS_SELECTION, MAX_ACCURACY_BONUS_M, MAX_GPS_ACCURACY_M,
    RADIUS_PARAM, RELIABLE_GEOCODE, _haversine_m,
)
from .store_role import ROLE_LEVEL_MAP, role_label, role_level

_logger = logging.getLogger(__name__)

# Nhánh 1 - MẶC ĐỊNH (cố định, không chỉnh ở Phân quyền): Cửa hàng trưởng (CHT, CHTTT, ASMTT), ASM, RSM, Giám sát (GS, GSTT)
# mở Odoo là tự Check in.
DEFAULT_LEVELS = (2, 3, 4, 5)
AUTO_CHECKIN_ROLES = tuple(c for c, lv in ROLE_LEVEL_MAP.items() if lv in DEFAULT_LEVELS)
SOURCE_SELECTION = [('role', 'Mặc định theo chức vụ'), ('config', 'Phân quyền chỉ định')]
# Xóa cuốn chiếu: giữ N ngày gần nhất (tham số hệ thống ghi đè được)
KEEP_DAYS_PARAM = 'store_checklist.auto_checkin_keep_days'
KEEP_DAYS = 65
# Nhánh 2 - PHÂN QUYỀN (Cài đặt › Phân quyền › tab Check in tự động): chỉ định THÊM nhóm quyền / user khác
# (vd. HR, Admin miền, Nhân viên) và loại trừ người trong các nhóm / user chỉ định đó. Không ảnh hưởng nhánh 1.
CFG_PARAM = 'store_checklist.auto_checkin_cfg'
DEFAULT_CFG = {'group_ids': [], 'user_ids': [], 'exclude_ids': [], 'exclude_group_ids': []}


class StoreAutoCheckin(models.Model):
    _name = 'store.auto.checkin'
    _description = 'Check in tự động khi mở Odoo'
    _order = 'work_date desc, check_in_at desc, id desc'
    _rec_name = 'user_id'

    work_date = fields.Date('Ngày', required=True, index=True, readonly=True)
    # Nhãn ngày dd/mm/yyyy dùng để nhóm (nhóm theo trường Date thì Odoo hiện "29 thg 11 2026")
    work_date_label = fields.Char('Ngày (dd/mm/yyyy)', compute='_compute_work_date_label', store=True, index=True)
    user_id = fields.Many2one('res.users', string='Người dùng', required=True, index=True, readonly=True, ondelete='cascade')
    employee_id = fields.Many2one('hr.employee', string='Nhân viên', index=True, readonly=True, ondelete='set null')
    # Tên nhân viên đọc bằng quyền hệ thống: không lỗi khi user xem không có quyền với hồ sơ hr.employee đó
    employee_name = fields.Char('Nhân viên', compute='_compute_employee_name')
    employee_code = fields.Char('ID HRM', readonly=True)
    role_code = fields.Char('Mã chức vụ', readonly=True, index=True)
    role_label = fields.Char('Chức vụ', readonly=True)
    role_level = fields.Integer('Cấp bậc', readonly=True, index=True)
    store_id = fields.Many2one('hr.store', string='Cửa hàng nhận diện', index=True, readonly=True, ondelete='set null')
    # Mã bộ phận + Miền: theo HỒ SƠ NHÂN VIÊN (không theo cửa hàng nhận diện được lúc mở app)
    ma_bo_phan = fields.Char('Mã bộ phận', index=True, readonly=True)
    mien = fields.Selection(selection='_mien_selection', string='Miền', index=True, readonly=True)
    check_in_at = fields.Datetime('Giờ Check in', readonly=True)
    last_seen_at = fields.Datetime('Lần cuối mở app', readonly=True)
    open_count = fields.Integer('Số lần ghi nhận', default=1, readonly=True)
    latitude = fields.Float('Vĩ độ', digits=(10, 6), readonly=True)
    longitude = fields.Float('Kinh độ', digits=(10, 6), readonly=True)
    accuracy = fields.Integer('Sai số GPS (m)', readonly=True, aggregator=False)
    distance = fields.Integer('Cách cửa hàng (m)', readonly=True, aggregator=False)  # không cộng dồn ở dòng nhóm
    address = fields.Char('Vị trí Check in', readonly=True)
    ip = fields.Char('IP', readonly=True)
    device_name = fields.Char('Thiết bị', readonly=True)
    match_by = fields.Selection([('wifi', 'Wifi cửa hàng'), ('gps', 'GPS gần cửa hàng (4G)'),
                                 ('assigned', 'Theo lịch ca / CH phụ trách'), ('none', 'Ngoài cửa hàng')],
                                string='Nhận diện theo', readonly=True)
    status = fields.Selection(LOC_STATUS_SELECTION, string='Xác thực', readonly=True)
    note = fields.Char('Chi tiết xác thực', readonly=True)
    source = fields.Selection(SOURCE_SELECTION, string='Nguồn', readonly=True, index=True)
    # Mã phiên đăng nhập (băm): mỗi lần đăng nhập mới = 1 dòng Check in mới; tải lại trang cùng phiên thì cập nhật dòng cũ
    session_key = fields.Char('Phiên đăng nhập', readonly=True, index=True)
    map_url = fields.Char('Bản đồ', compute='_compute_map_url')

    @api.model
    def _mien_selection(self):
        return self.env['hr.store']._fields['mien']._description_selection(self.env)

    @api.model
    def _person_mien(self, user, emp):
        """Miền của nhân viên (khi không có cửa hàng): hồ sơ nhân viên -> user -> tên phòng ban (MIỀN NAM...)."""
        keys = {k for k, _l in self._mien_selection()}
        cands = []
        if emp and 'mien' in emp._fields:
            cands.append(emp.mien)
        if 'employee_mien' in user._fields:
            cands.append(user.sudo().employee_mien)
        for c in cands:
            if c in keys:
                return c
        dept = ((emp.department_id.name if emp and emp.department_id else '') or '').upper()
        for word, key in (('NAM', 'Nam'), ('BẮC', 'Bắc'), ('ĐTT', 'ĐTT'), ('ĐÔNG', 'ĐTT'), ('VĂN PHÒNG', 'VP')):
            if word in dept and key in keys:
                return key
        return False

    @api.model
    def _emp_ma_bo_phan(self, emp):
        """Mã bộ phận trên hồ sơ nhân viên (vd. LUG_KDV); nhân viên văn phòng thường để trống."""
        emp = emp.sudo() if emp else emp
        if not emp:
            return False
        if 'ma_bo_phan' in emp._fields and emp.ma_bo_phan:
            return emp.ma_bo_phan
        if 'ma_bo_phan_id' in emp._fields and emp.ma_bo_phan_id:
            return emp.ma_bo_phan_id.display_name
        return False

    @api.depends('employee_id')
    def _compute_employee_name(self):
        for rec in self:
            rec.employee_name = rec.sudo().employee_id.name or False

    @api.depends('work_date')
    def _compute_work_date_label(self):
        for rec in self:
            rec.work_date_label = rec.work_date.strftime('%d/%m/%Y') if rec.work_date else False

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
        own = [('user_id', '=', user.id)]
        # Phân quyền xem nhân sự (Miền / Cửa hàng) có áp mục Check in tự động: thay cho phạm vi mặc định
        ids = self.env['store.staff.view.rule']._scope_store_ids(('nvbh_autocheckin',))
        if ids is True:
            return []
        if ids is not None:
            miens = list({m for m in self.env['hr.store'].sudo().browse(list(ids)).mapped('mien') if m})
            return ['|', '|'] + own + [('store_id', 'in', list(ids)), '&', ('store_id', '=', False), ('mien', 'in', miens)]
        if getattr(user.sudo(), 'lug_data_scope', False) == 'company':
            return []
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
        # Mã bộ phận trên hồ sơ nhân viên trùng mã cửa hàng (vd. LUG_KDV)
        mbp = self._emp_ma_bo_phan(emp)
        if mbp and 'code' in Store._fields:
            stores = Store.search([('code', '=', mbp)], limit=1)
            if stores:
                return stores
        ef = emp._fields
        for fname in ('store_id', 'managed_store_ids', 'store_ids', 'checklist_store_ids'):
            if fname in ef and emp[fname]:
                return emp[fname]
        # cửa hàng gắn trên tài khoản user (LUG / LinkQ): chỉ dùng khi user có ĐÚNG 1 cửa hàng.
        # (res.users.store_id = cửa hàng đầu tiên trong danh sách phân quyền → người quản nhiều cửa hàng
        #  như admin / văn phòng từng bị gán nhầm cửa hàng đầu danh sách, vd. AEBD_DDL)
        user = emp.user_id.sudo()
        if user:
            uf = user._fields
            if 'linkq_store_ids' in uf and len(user.linkq_store_ids) == 1:
                return user.linkq_store_ids
            # ASM / RSM / GS: các cửa hàng trong phạm vi quản lý (chỉ áp dụng đúng các chức vụ này;
            # admin / văn phòng có phạm vi toàn bộ cửa hàng → không đoán cửa hàng)
            if emp._checklist_effective_level() not in (3, 4, 5):
                return Store.browse()
            scope = self.env['store.audit'].with_user(user)._user_store_scope()
            if scope:
                return Store.browse(scope)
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
    def _app_open_ping(self, user, ip, lat=False, lng=False, accuracy=False, session_key=False):
        """Gọi (sudo) mỗi lần Odoo của user gửi tín hiệu.
        Nhánh 1: CHT / ASM / RSM / GS luôn ghi. Nhánh 2: nhóm quyền / user được chỉ định ở Phân quyền. Khác thì bỏ qua."""
        if not user:
            return False
        emp = user.sudo().employee_id
        code = self._role_code(emp)
        source = self._checkin_source(user, code)
        if not source:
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
                          ('store_id', '=', store.id or False), ('session_key', '=', session_key or False)],
                         order='id desc', limit=1)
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
            'ma_bo_phan': self._emp_ma_bo_phan(emp),
            'mien': self._person_mien(user, emp) or (store.mien if store else False),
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
            'source': source,
            'session_key': session_key or False,
            'status': res['status'],
            'note': (res['note'] or '')[:250] or False,
        })
        _logger.info('Check in tự động: %s (%s) tại %s [%s]', user.login, code, store.display_name or '-',
                     LOC_STATUS_LABELS.get(res['status'], ''))
        return rec.id

    # ------------------------------------------------------------------
    @api.model
    def _backfill_store_mien(self):
        """Dòng cũ chưa có Cửa hàng / Miền: điền theo lịch ca ngày đó / cửa hàng phụ trách / miền nhân viên.
        Trùng (người, ngày, cửa hàng) với dòng đã có thì gộp vào dòng đó."""
        Rec = self.sudo()
        # dòng cũ chưa có Nguồn: theo chức vụ lúc ghi
        no_src = Rec.search([('source', '=', False)])
        no_src.filtered(lambda r: r.role_code in AUTO_CHECKIN_ROLES).write({'source': 'role'})
        no_src.filtered(lambda r: r.role_code not in AUTO_CHECKIN_ROLES).write({'source': 'config'})
        for rec in Rec.search(['|', ('store_id', '=', False), ('mien', '=', False)]):
            if not rec.exists():
                continue
            emp = rec.employee_id.sudo() or rec.user_id.sudo().employee_id
            vals = {}
            if not rec.store_id and emp:
                stores = self._assigned_stores(emp, rec.work_date)
                if len(stores) > 1 and (rec.latitude or rec.longitude) and 'latitude' in stores._fields:
                    xy = stores.filtered(lambda s: s.latitude or s.longitude)
                    stores = xy.sorted(lambda s: _haversine_m(rec.latitude, rec.longitude, s.latitude, s.longitude))[:1] if xy else stores
                if len(stores) == 1:
                    dup = Rec.search([('user_id', '=', rec.user_id.id), ('work_date', '=', rec.work_date),
                                      ('store_id', '=', stores.id), ('session_key', '=', rec.session_key or False),
                                      ('id', '!=', rec.id)], limit=1)
                    if dup:
                        dup.write({'check_in_at': min(dup.check_in_at, rec.check_in_at),
                                   'last_seen_at': max(dup.last_seen_at, rec.last_seen_at),
                                   'open_count': dup.open_count + rec.open_count})
                        rec.unlink()
                        continue
                    res = self.env['store.asm.work.report'].sudo().new({'store_id': stores.id})._verify_location(
                        rec.latitude, rec.longitude, rec.accuracy, rec.ip)
                    vals.update({'store_id': stores.id, 'match_by': 'assigned', 'status': res['status'],
                                 'distance': res['distance'],
                                 'note': ('Lấy cửa hàng theo lịch ca / phụ trách; %s' % res['note'])[:250]})
            store = self.env['hr.store'].sudo().browse(vals.get('store_id')) if vals.get('store_id') else rec.store_id
            mien = self._person_mien(rec.user_id, emp) or (store.mien if store else False)
            if mien and mien != rec.mien:
                vals['mien'] = mien
            if vals:
                rec.write(vals)
        # Mã bộ phận + Miền theo hồ sơ nhân viên cho mọi dòng (dòng cũ từng lấy theo cửa hàng nhận diện)
        for rec in Rec.search([]):
            emp = rec.employee_id.sudo() or rec.user_id.sudo().employee_id
            if not emp:
                continue
            vals = {}
            mbp = self._emp_ma_bo_phan(emp)
            if (mbp or False) != (rec.ma_bo_phan or False):
                vals['ma_bo_phan'] = mbp
            mien = self._person_mien(rec.user_id, emp)
            if mien and mien != rec.mien:
                vals['mien'] = mien
            if vals:
                rec.write(vals)
        return True

    @api.model
    def _cron_purge_old(self):
        """Xóa cuốn chiếu: dòng Check in tự động cũ hơn KEEP_DAYS ngày (mặc định 65)."""
        try:
            days = int(self.env['ir.config_parameter'].sudo().get_param(KEEP_DAYS_PARAM) or KEEP_DAYS)
        except (TypeError, ValueError):
            days = KEEP_DAYS
        limit = fields.Date.context_today(self) - timedelta(days=max(days, 1))
        old = self.sudo().search([('work_date', '<', limit)])
        n = len(old)
        old.unlink()
        if n:
            _logger.info('Check in tự động: đã xóa %s dòng trước ngày %s', n, limit)
        return n

    # ------------------------------------------------------------------
    # Xuất Excel theo ngày đang xem (đúng phạm vi dữ liệu user được xem)
    # ------------------------------------------------------------------
    @api.model
    def export_xlsx(self, work_date=False):
        rights = self.env['store.perm.rule']._rights()
        if rights is not None and not (rights.get('nvbh_autocheckin') or {}).get('export'):
            raise AccessError('Bạn không có quyền Xuất Excel mục Check in tự động.')
        day = fields.Date.to_date(work_date) if work_date else fields.Date.context_today(self)
        recs = self.search([('work_date', '=', day)])
        if not recs:
            raise UserError('Không có dữ liệu Check in tự động ngày %s.' % day.strftime('%d/%m/%Y'))
        mien_labels = dict(self._mien_selection())
        recs = recs.sorted(lambda r: (mien_labels.get(r.mien, r.mien or '~'), r.ma_bo_phan or '~',
                                      r.check_in_at or fields.Datetime.now()))

        def fmt(dt):
            return fields.Datetime.context_timestamp(self, dt).strftime('%d/%m/%Y %H:%M:%S') if dt else ''

        status_labels = dict(LOC_STATUS_SELECTION)
        rows = []
        for i, r in enumerate(recs, 1):
            rows.append([
                i, r.work_date_label or '', mien_labels.get(r.mien, r.mien or ''),
                r.ma_bo_phan or '',
                r.employee_code or '', r.user_id.name or '', r.role_label or '',
                fmt(r.check_in_at), fmt(r.last_seen_at), r.open_count or 0,
                status_labels.get(r.status, ''), r.distance or 0, r.address or '', r.note or '', r.map_url or '',
            ])
        sheet = {
            'name': 'Check in tu dong',
            'title': 'CHECK IN TỰ ĐỘNG KHI MỞ ODOO - NGÀY %s' % day.strftime('%d/%m/%Y'),
            'subtitle': '%s lượt check in · Xuất lúc %s bởi %s' % (
                len(rows), fmt(fields.Datetime.now()), self.env.user.name),
            'headers': ['STT', 'Ngày', 'Miền', 'Mã bộ phận', 'ID HRM', 'Họ và tên', 'Chức vụ', 'Giờ Check in',
                        'Lần cuối mở app', 'Số lần ghi nhận', 'Xác thực', 'Cách CH (m)', 'Vị trí Check in',
                        'Chi tiết xác thực', 'Bản đồ'],
            'rows': rows,
            'foot': None,
        }
        return self.env['store.nvbh.check']._xlsx_book([sheet], 'Check_in_tu_dong_%s' % day.strftime('%d-%m-%Y'))

    # ------------------------------------------------------------------
    # Cấu hình: ai được tự Check in khi mở Odoo (Cài đặt › Phân quyền › Check in tự động)
    # ------------------------------------------------------------------
    @api.model
    def _cfg(self):
        try:
            cfg = json.loads(self.env['ir.config_parameter'].sudo().get_param(CFG_PARAM) or 'null') or {}
        except ValueError:
            cfg = {}
        return {k: [int(x) for x in (cfg.get(k, v) or [])] for k, v in DEFAULT_CFG.items()}

    @api.model
    def _role_code(self, emp):
        """Mã chức vụ: theo Chức danh hồ sơ; chưa có thì theo dòng Lịch xếp ca mới nhất của chính người đó."""
        if not emp:
            return ''
        code = (emp.checklist_role_code or '').strip().upper()
        if code:
            return code
        line = self.env['store.nvbh.schedule.line'].sudo().search(
            [('staff_name', '=ilike', (emp.name or '').replace('%', r'\%').replace('_', r'\_'))],
            order='work_date desc, id desc', limit=1)
        pos = (line.position or '').strip().upper()
        return pos if pos in ROLE_LEVEL_MAP else ''

    @api.model
    def _checkin_source(self, user, code):
        """'role' (nhánh 1, mặc định theo chức vụ) / 'config' (nhánh 2, Phân quyền chỉ định) / False (không ghi)."""
        # Nhánh 1: cố định, Phân quyền không tắt được
        if code in AUTO_CHECKIN_ROLES:
            return 'role'
        # Nhánh 2: chỉ định thêm; loại trừ chỉ áp cho nhánh này
        cfg = self._cfg()
        Rule = self.env['store.perm.rule'].sudo()
        if user.id in cfg['exclude_ids'] or (cfg['exclude_group_ids'] and Rule.search_count(
                [('id', 'in', cfg['exclude_group_ids']), ('user_ids', 'in', user.id)])):
            return False
        if user.id in cfg['user_ids'] or (cfg['group_ids'] and Rule.search_count(
                [('id', 'in', cfg['group_ids']), ('user_ids', 'in', user.id)])):
            return 'config'
        return False

    @api.model
    def _user_enabled(self, user, code):
        return bool(self._checkin_source(user, code))

    def _check_cfg_manager(self):
        if not (self.env.user.has_group('store_checklist.group_store_manager') or self.env.is_admin()):
            raise AccessError('Chỉ Quản lý / Admin mới được cấu hình Check in tự động.')

    @api.model
    def get_checkin_config(self):
        self._check_cfg_manager()
        cfg = self._cfg()
        Users = self.env['res.users'].sudo()
        users = Users.search([('share', '=', False), ('id', 'not in', [1])], order='name')

        def info(u):
            emp = u.employee_id
            code = (emp.checklist_role_code or '') if emp else ''
            return {'id': u.id, 'name': u.name, 'role': role_label(code) if code else ''}

        Rule = self.env['store.perm.rule'].sudo()

        def ginfo(r):
            return {'id': r.id, 'name': r.group_label or ', '.join(r.user_ids.mapped('name')) or 'Nhóm #%s' % r.id, 'count': len(r.user_ids),
                    'members': ', '.join(r.user_ids.mapped('name'))}

        return {
            'default_roles': 'Cửa hàng trưởng (CHT, CHTTT, ASMTT) · ASM · RSM · Giám sát (GS, GSTT)',
            'groups': [ginfo(r) for r in Rule.browse(cfg['group_ids']).exists()],
            'exclude_groups': [ginfo(r) for r in Rule.browse(cfg['exclude_group_ids']).exists()],
            'all_groups': [ginfo(r) for r in Rule.search([])],
            'users': [info(u) for u in Users.browse(cfg['user_ids']).exists()],
            'excludes': [info(u) for u in Users.browse(cfg['exclude_ids']).exists()],
            'all_users': [info(u) for u in users],
        }

    @api.model
    def save_checkin_config(self, levels=None, user_ids=None, exclude_ids=None, group_ids=None, exclude_group_ids=None):
        self._check_cfg_manager()
        include = [int(x) for x in (user_ids or [])]
        exclude = [int(x) for x in (exclude_ids or []) if int(x) not in include]
        Rule = self.env['store.perm.rule'].sudo()
        groups = Rule.browse([int(x) for x in (group_ids or [])]).exists()
        ex_groups = Rule.browse([int(x) for x in (exclude_group_ids or [])]).exists() - groups
        cfg = {'group_ids': groups.ids, 'user_ids': include, 'exclude_ids': exclude, 'exclude_group_ids': ex_groups.ids}
        self.env['ir.config_parameter'].sudo().set_param(CFG_PARAM, json.dumps(cfg))
        return self.get_checkin_config()
