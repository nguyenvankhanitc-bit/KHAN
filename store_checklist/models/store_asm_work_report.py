# -*- coding: utf-8 -*-
import base64
import calendar
import ipaddress
import logging
import math
import re
from datetime import date, timedelta

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

_logger = logging.getLogger(__name__)

RESULT_SELECTION = [
    ('violation', 'Phát hiện vi phạm'),
    ('discrepancy', 'Sai lệch'),
    ('ok', 'Không có vấn đề gì'),
]
RESULT_LABELS = dict(RESULT_SELECTION)

RATING_SELECTION = [
    ('excellent', 'Xuất sắc'),
    ('pass', 'Đạt'),
    ('need_improve', 'Cần cải thiện'),
    ('average', 'Trung bình'),
    ('fail', 'Chưa đạt'),
]
RATING_LABELS = dict(RATING_SELECTION)

STATE_SELECTION = [
    ('draft', 'Chưa làm'),
    ('in_progress', 'Đang làm'),
    ('done', 'Hoàn thành'),
]
# Trạng thái phiếu Báo cáo CV ASM ↔ trạng thái việc được giao (daily.task)
REPORT_TO_TASK_STATE = {'draft': 'not_started', 'in_progress': 'in_progress', 'done': 'done'}
TASK_TO_REPORT_STATE = {v: k for k, v in REPORT_TO_TASK_STATE.items()}
STATE_LABELS = dict(STATE_SELECTION)

LOC_STATUS_SELECTION = [
    ('verified', 'Hợp lệ (GPS + Wifi)'),
    ('valid', 'Hợp lệ (GPS)'),
    ('network', 'Hợp lệ theo mạng'),
    ('verify', 'Cần xác minh'),
    ('invalid', 'Không hợp lệ'),
    ('unknown', 'Không xác minh được'),
]
LOC_STATUS_LABELS = dict(LOC_STATUS_SELECTION)

# Bán kính hợp lệ quanh cửa hàng (m), chỉnh qua tham số hệ thống
RADIUS_PARAM = 'store_checklist.asm_checkin_radius_m'
DEFAULT_RADIUS_M = 150
# GPS sai số lớn hơn mức này coi như không dùng được để kết luận
MAX_GPS_ACCURACY_M = 500
# Cộng thêm tối đa phần sai số GPS vào bán kính (tránh báo sai khi GPS dao động)
MAX_ACCURACY_BONUS_M = 100
# Tọa độ cửa hàng chỉ tin cậy khi do geopy tính hoặc nhập tay (không dùng tọa độ ước tính theo IP)
RELIABLE_GEOCODE = ('success', 'manual')
# Tự Check in/out theo wifi cửa hàng: chức vụ áp dụng, số phút mất tín hiệu thì tự Check out
AUTO_CHECK_ROLES = ('ASM', 'ASMTT')
AUTO_CHECKOUT_PARAM = 'store_checklist.asm_auto_checkout_minutes'
AUTO_CHECKOUT_MINUTES = 30
# App định vị: ra rồi vào lại vùng trong N phút thì mở lại phiếu; phiếu mở quá N giờ không có sự kiện ra vùng thì đóng
APP_REOPEN_MINUTES = 30
APP_MAX_OPEN_HOURS = 12


def _haversine_m(lat1, lng1, lat2, lng2):
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _client_ip():
    """IP công khai của người dùng (sau nginx: IP cuối trong X-Forwarded-For)."""
    try:
        from odoo.http import request
        hr = request.httprequest
    except Exception:
        return ''
    ip = (hr.remote_addr or '').strip()
    try:
        addr = ipaddress.ip_address(ip)
        private = addr.is_private or addr.is_loopback
    except ValueError:
        private = True
    if private:
        xff = [x.strip() for x in (hr.headers.get('X-Forwarded-For') or '').split(',') if x.strip()]
        if xff:
            ip = xff[-1]
        elif hr.headers.get('X-Real-IP'):
            ip = hr.headers['X-Real-IP'].strip()
    return ip

_TIME_RE = re.compile(r'^([01]\d|2[0-3]):([0-5]\d)$')


def _norm_hhmm(val):
    s = (val or '').strip()
    if not s:
        return ''
    if re.match(r'^\d:[0-5]\d$', s):
        s = '0' + s
    if not _TIME_RE.match(s):
        raise UserError('Giờ phải theo định dạng 24 tiếng HH:MM (ví dụ: 10:30, 12:00).')
    return s


class StoreAsmWorkReport(models.Model):
    _name = 'store.asm.work.report'
    _description = 'Báo cáo công việc ASM'
    _order = 'work_date desc, time_in desc, id desc'

    work_date = fields.Date('Ngày', required=True, default=fields.Date.context_today, index=True)
    time_in = fields.Char('Giờ vào', size=5)
    time_out = fields.Char('Giờ ra', size=5)
    store_id = fields.Many2one('hr.store', string='Tên cửa hàng', required=True, index=True, ondelete='restrict')
    user_id = fields.Many2one('res.users', string='Người thực hiện', default=lambda self: self.env.user, index=True)
    work_group_ids = fields.Many2many(
        'store.asm.task.group', 'store_asm_work_report_group_rel', 'report_id', 'group_id',
        string='Nhóm công việc',
    )
    work_task_ids = fields.Many2many(
        'store.asm.task', 'store_asm_work_report_task_rel', 'report_id', 'task_id',
        string='Công việc con',
    )
    work_group = fields.Char('Nhóm công việc (tên)')
    goal_plan = fields.Text('Mục tiêu / kế hoạch')
    work_content = fields.Text('Nội dung công việc')
    result = fields.Selection(RESULT_SELECTION, string='Kết quả đạt được', default='ok')
    error_count = fields.Integer('Chi tiết lỗi (số cũ)', default=0)
    error_detail = fields.Text('Chi tiết lỗi')
    violation_photo_ids = fields.Many2many(
        'ir.attachment', 'store_asm_work_report_photo_rel', 'report_id', 'attachment_id',
        string='Hình ảnh sai phạm',
    )
    attachment_ids = fields.Many2many(
        'ir.attachment', 'store_asm_work_report_att_rel', 'report_id', 'attachment_id',
        string='Đính kèm',
    )
    line_ids = fields.One2many('store.asm.work.report.line', 'report_id', string='Chi tiết nhóm công việc')
    rating = fields.Selection(RATING_SELECTION, string='Đánh giá', default='pass')
    note = fields.Text('Ghi chú')
    state = fields.Selection(STATE_SELECTION, string='Trạng thái', default='done', required=True)
    # % hoàn thành (giống Quản lý công việc): 0 = Chưa làm, 1–99 = Đang làm, 100 = Hoàn thành
    completion_percent = fields.Integer('% hoàn thành', default=0)
    check_in_at = fields.Datetime('Check in')
    check_in_lat = fields.Float('Vĩ độ Check in', digits=(10, 6))
    check_in_lng = fields.Float('Kinh độ Check in', digits=(10, 6))
    check_in_address = fields.Char('Vị trí Check in')
    check_out_at = fields.Datetime('Check out')
    check_out_lat = fields.Float('Vĩ độ Check out', digits=(10, 6))
    check_out_lng = fields.Float('Kinh độ Check out', digits=(10, 6))
    check_out_address = fields.Char('Vị trí Check out')
    # Xác thực vị trí: GPS so với tọa độ cửa hàng + IP truy cập so với IP WAN (DDNS) cửa hàng
    check_in_accuracy = fields.Integer('Sai số GPS Check in (m)')
    check_in_distance = fields.Integer('Khoảng cách Check in (m)')
    check_in_ip = fields.Char('IP Check in')
    check_in_status = fields.Selection(LOC_STATUS_SELECTION, string='Xác thực Check in')
    check_in_note = fields.Char('Chi tiết xác thực Check in')
    check_out_accuracy = fields.Integer('Sai số GPS Check out (m)')
    check_out_distance = fields.Integer('Khoảng cách Check out (m)')
    check_out_ip = fields.Char('IP Check out')
    check_out_status = fields.Selection(LOC_STATUS_SELECTION, string='Xác thực Check out')
    check_out_note = fields.Char('Chi tiết xác thực Check out')
    # Tự Check in/out theo tín hiệu Odoo đang mở trên mạng (wifi) cửa hàng
    check_in_auto = fields.Boolean('Check in tự động')
    check_out_auto = fields.Boolean('Check out tự động')
    last_seen_at = fields.Datetime('Lần cuối thấy trên mạng cửa hàng')
    last_seen_lat = fields.Float('Vĩ độ lần cuối', digits=(10, 6))
    last_seen_lng = fields.Float('Kinh độ lần cuối', digits=(10, 6))
    last_seen_accuracy = fields.Integer('Sai số GPS lần cuối (m)')
    last_seen_ip = fields.Char('IP lần cuối')
    presence_source = fields.Selection([('wifi', 'Wifi cửa hàng (Odoo đang mở)'), ('app', 'App định vị (vùng cửa hàng)')],
                                       string='Nguồn tự Check in')

    @api.model
    def _is_manager(self):
        u = self.env.user
        return self.env.su or u.has_group('base.group_system') or u.has_group('store_checklist.group_store_manager')

    def _fmt_check(self, dt_val, lat, lng):
        if not dt_val:
            return {'at': '', 'time': '', 'date': '', 'gps': '', 'map_url': ''}
        local_dt = fields.Datetime.context_timestamp(self, dt_val)
        has_gps = bool(lat or lng)
        gps_str = f'{lat:.6f}, {lng:.6f}' if has_gps else ''
        return {
            'at': local_dt.strftime('%H:%M %d/%m/%Y'),
            'time': local_dt.strftime('%H:%M'),
            'date': local_dt.strftime('%d/%m/%Y'),
            'gps': gps_str,
            'map_url': f'https://www.google.com/maps?q={lat:.6f},{lng:.6f}' if has_gps else '',
        }

    @api.model
    def _daily_task_info(self, task):
        """Thông tin việc được giao (daily.task) gắn vào dòng báo cáo — đọc sudo để ai xem phiếu cũng thấy tên."""
        task = task.sudo().with_context(active_test=False) if task else task
        if not task or not task.exists():
            return {'daily_task_id': 0, 'daily_task_name': '', 'daily_task_state': '',
                    'daily_task_state_label': '', 'daily_task_deadline': '', 'daily_task_assigner': '',
                    'daily_task_priority': '', 'daily_task_priority_label': '', 'daily_task_category': '',
                    'daily_task_assignee': ''}
        state_labels = dict(task._fields['state'].selection)
        prio_labels = dict(task._fields['priority'].selection)
        return {
            'daily_task_id': task.id,
            'daily_task_name': task.name or '',
            'daily_task_state': task.state or '',
            'daily_task_state_label': state_labels.get(task.state, ''),
            'daily_task_deadline': task.deadline.strftime('%d/%m/%Y') if task.deadline else '',
            'daily_task_assigner': task.assigned_by_id.name or '',
            'daily_task_priority': task.priority or '',
            'daily_task_priority_label': prio_labels.get(task.priority, ''),
            'daily_task_category': task.work_group_id.name or '',
            'daily_task_assignee': task.assignee_id.name or '',
        }

    @api.model
    def get_asm_assigned_tasks(self, include_ids=False):
        """Việc được giao (chưa hoàn thành) của user hiện tại — để chọn liên kết trên phiếu Báo cáo CV ASM.
        include_ids: các việc đã liên kết sẵn trên phiếu đang sửa (giữ lại dù đã hoàn thành)."""
        Task = self.env['daily.task'].sudo()
        tasks = Task.search([
            ('assignee_user_id', '=', self.env.uid),
            ('state', '!=', 'done'),
        ], order='deadline asc, id asc', limit=300)
        extra_ids = [int(x) for x in (include_ids or []) if str(x).isdigit() and int(x)]
        if extra_ids:
            tasks |= Task.with_context(active_test=False).browse(extra_ids).exists()
        res = []
        for t in tasks:
            info = self._daily_task_info(t)
            info['label'] = '%s%s' % (
                t.name or '',
                ' — hạn %s' % info['daily_task_deadline'] if info['daily_task_deadline'] else '',
            )
            res.append(info)
        return res

    @api.model
    def _is_asm_rsm_user(self, user=None):
        """Rule rẽ nhánh: người có chức vụ ASM (cấp 3) hoặc RSM (cấp 4) → việc được giao chuyển vào
        hàng chờ của Báo cáo CV ASM. Cấp lấy theo Lịch xếp ca mới nhất, không có thì theo Chức danh."""
        user = user or self.env.user
        emps = self.env['hr.employee'].sudo().search([('user_id', '=', user.id)])
        return any(e._checklist_effective_level() in (3, 4) for e in emps)

    @api.model
    def get_asm_pending_tasks(self, month=False):
        """Việc được giao cho ASM/RSM, chưa gắn vào phiếu Báo cáo CV ASM nào:
        - chưa hoàn thành: luôn hiện; đã hoàn thành: hiện lại trong tháng hoàn thành (month 'YYYY-MM').
        Ai thấy: chính ASM/RSM được giao, người giao việc, và quản lý (thấy tất cả)."""
        today = fields.Date.context_today(self)
        mkey = (month or '').strip()
        if not re.match(r'^\d{4}-\d{2}$', mkey):
            mkey = today.strftime('%Y-%m')
        y, m = int(mkey[:4]), int(mkey[5:7])
        d1, d2 = date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])
        uid = self.env.uid
        is_mgr = self._is_manager()
        domain = [
            ('assignee_user_id', '!=', False),
            ('asm_report_line_ids', '=', False),
            '|', ('state', '!=', 'done'),
            '&', ('date_done', '>=', d1), ('date_done', '<=', d2),
        ]
        if not is_mgr:
            domain = ['|', ('assignee_user_id', '=', uid), ('assigned_by_id', '=', uid)] + domain
        tasks = self.env['daily.task'].sudo().search(domain, order='deadline asc, id asc', limit=500)
        # Rule rẽ nhánh: chỉ việc giao cho người có chức vụ ASM / RSM
        asm_cache = {}

        def is_asm(user):
            if user.id not in asm_cache:
                asm_cache[user.id] = self._is_asm_rsm_user(user)
            return asm_cache[user.id]

        tasks = tasks.filtered(lambda t: is_asm(t.assignee_user_id))
        # chưa xong lên trước, đã hoàn thành xuống dưới
        tasks = tasks.sorted(lambda t: (t.state == 'done', t.deadline or d2, t.id))
        res = []
        for t in tasks:
            info = self._daily_task_info(t)
            is_mine = t.assignee_user_id.id == uid
            info['assignee_user_id'] = t.assignee_user_id.id
            info['assign_date'] = t.assign_date.strftime('%d/%m/%Y') if t.assign_date else ''
            info['is_mine'] = is_mine
            info['can_edit'] = bool(is_mine or is_mgr or t.assigned_by_id.id == uid)
            info['overdue'] = bool(t.deadline and t.deadline < (t.date_done or today))
            info['note'] = (t.note or '').strip()
            info['priority'] = t.priority or 'medium'
            info['priority_label'] = dict(t._fields['priority'].selection).get(t.priority, '')
            info['completion_percent'] = 100 if t.state == 'done' else max(0, min(100, int(t.completion_percent or 0)))
            res.append(info)
        return res

    def _link_daily_tasks(self, prev_links, done_task_ids):
        """Sau khi lưu phiếu: cập nhật việc được giao đã liên kết.
        - Liên kết mới: ghi chatter trên việc gốc (kèm phiếu ASM) + Chưa bắt đầu → Đang xử lý.
        - done_task_ids: người báo cáo tick "Hoàn thành việc giao" → chuyển Đã hoàn thành.
        Lỗi quyền cập nhật trạng thái thì bỏ qua (chỉ ghi log), không chặn lưu phiếu."""
        self.ensure_one()
        for ln in self.line_ids.filtered('daily_task_id'):
            task = ln.daily_task_id
            is_new = prev_links.get(ln.id) != task.id
            want_done = task.id in done_task_ids and task.state != 'done'
            if not (is_new or want_done):
                continue
            # Markup % (...) tự escape giá trị người dùng nhập
            body_parts = [
                Markup('Báo cáo CV ASM ngày %s tại <b>%s</b>') % (
                    self.work_date.strftime('%d/%m/%Y') if self.work_date else '',
                    self.store_id.display_name or '',
                ),
                Markup('Nhóm công việc: %s') % (ln.task_name or '-'),
            ]
            if ln.work_content:
                body_parts.append(Markup('Nội dung: %s') % ln.work_content)
            body_parts.append(Markup('Kết quả: %s') % RESULT_LABELS.get(ln.result, ''))
            if ln.error_detail:
                body_parts.append(Markup('Lỗi: %s') % ln.error_detail)
            try:
                if want_done:
                    task.write({'state': 'done'})
                    body_parts.append(Markup('→ Đánh dấu <b>Đã hoàn thành</b> từ Báo cáo CV ASM'))
                elif task.state == 'not_started':
                    task.write({'state': 'in_progress'})
            except (AccessError, UserError) as e:
                _logger.warning('Không cập nhật được trạng thái việc %s từ báo cáo ASM %s: %s', task.id, self.id, e)
            try:
                task.sudo().message_post(
                    body=Markup('<br/>').join(body_parts),
                    message_type='comment', subtype_xmlid='mail.mt_note',
                    author_id=self.env.user.partner_id.id,
                )
            except Exception as e:  # chatter không được làm hỏng việc lưu phiếu
                _logger.warning('Không ghi chatter việc %s: %s', task.id, e)

    def _serialize(self):
        self.ensure_one()
        uid = self.env.uid
        is_mgr = self._is_manager()
        d = self.work_date
        ci = self._fmt_check(self.check_in_at, self.check_in_lat, self.check_in_lng)
        co = self._fmt_check(self.check_out_at, self.check_out_lat, self.check_out_lng)
        return {
            'id': self.id,
            'work_date': d.strftime('%Y-%m-%d') if d else '',
            'date_label': d.strftime('%d/%m/%Y') if d else '',
            'time_in': self.time_in or '',
            'time_out': self.time_out or '',
            'check_in_at': ci['at'],
            'check_in_time': ci['time'],
            'check_in_date': ci['date'],
            'check_in_gps': ci['gps'],
            'check_in_map_url': ci['map_url'],
            'check_in_address': self.check_in_address or '',
            'check_in_distance': int(self.check_in_distance or 0),
            'check_out_at': co['at'],
            'check_out_time': co['time'],
            'check_out_date': co['date'],
            'check_out_gps': co['gps'],
            'check_out_map_url': co['map_url'],
            'check_out_address': self.check_out_address or '',
            'check_out_distance': int(self.check_out_distance or 0),
            'check_in_status': self.check_in_status or '',
            'check_in_status_label': LOC_STATUS_LABELS.get(self.check_in_status, ''),
            'check_in_note': self.check_in_note or '',
            'check_out_status': self.check_out_status or '',
            'check_out_status_label': LOC_STATUS_LABELS.get(self.check_out_status, ''),
            'check_out_note': self.check_out_note or '',
            'check_in_auto': bool(self.check_in_auto),
            'check_out_auto': bool(self.check_out_auto),
            'store_id': self.store_id.id,
            'store_name': self.store_id.display_name or self.store_id.name or '',
            'user_id': self.user_id.id,
            'user_name': self.user_id.name or '',
            'work_group_ids': self.work_group_ids.ids,
            'work_group_names': [g.name for g in self.work_group_ids.sorted(lambda x: (x.sequence, x.id))],
            'work_task_ids': self.work_task_ids.ids,
            'work_task_names': [t.name for t in self.work_task_ids.sorted(lambda x: (x.group_id.sequence, x.sequence, x.id))],
            'work_group': ', '.join(g.name for g in self.work_group_ids.sorted(lambda x: (x.sequence, x.id))) or (self.work_group or ''),
            'goal_plan': self.goal_plan or '',
            'work_content': self.work_content or '',
            'result': self.result or '',
            'result_label': RESULT_LABELS.get(self.result, ''),
            'error_count': int(self.error_count or 0),
            'error_detail': self.error_detail or (str(self.error_count) if self.error_count else ''),
            'photos': [
                {
                    'id': a.id,
                    'name': a.name or 'anh_sai_pham.jpg',
                    'url': f'/web/image/{a.id}',
                    'thumb_url': f'/web/image/{a.id}/120x120',
                }
                for a in self.violation_photo_ids.sorted('id')
            ],
            'attachments': [
                {
                    'id': a.id,
                    'name': a.name or 'tep_dinh_kem',
                    'url': f'/web/content/{a.id}?download=true',
                }
                for a in self.attachment_ids.sorted('id')
            ],
            'lines': [
                {
                    'id': ln.id,
                    'sequence': idx,
                    'task_id': ln.task_id.id or 0,
                    'group_id': ln.group_id.id or (ln.task_id.group_id.id if ln.task_id else 0),
                    'task_name': ln.task_name or (ln.task_id.name if ln.task_id else ''),
                    'work_content': ln.work_content or '',
                    'result': ln.result or 'ok',
                    'result_label': RESULT_LABELS.get(ln.result, 'Không có vấn đề gì'),
                    'error_detail': ln.error_detail or '',
                    'rating': ln.rating or 'pass',
                    'rating_label': RATING_LABELS.get(ln.rating or 'pass', ''),
                    **self._daily_task_info(ln.daily_task_id),
                    'photos': [
                        {
                            'id': a.id,
                            'name': a.name or 'anh_sai_pham.jpg',
                            'url': f'/web/image/{a.id}',
                            'thumb_url': f'/web/image/{a.id}/120x120',
                        }
                        for a in ln.photo_ids.sorted('id')
                    ],
                }
                for idx, ln in enumerate(self.line_ids.sorted(lambda x: (x.sequence, x.id)), 1)
            ],
            'rating': self.rating or '',
            'rating_label': RATING_LABELS.get(self.rating, ''),
            'note': self.note or '',
            'state': self.state or 'done',
            'completion_percent': self._report_percent(),
            'state_label': STATE_LABELS.get(self.state, 'Hoàn thành'),
            'can_edit': bool(is_mgr or self.user_id.id == uid),
        }

    @api.model
    def get_asm_work_reports(self, month=False, store_id=False, q=False):
        today = fields.Date.context_today(self)
        mkey = (month or '').strip()
        if not re.match(r'^\d{4}-\d{2}$', mkey):
            mkey = today.strftime('%Y-%m')
        y, m = int(mkey[:4]), int(mkey[5:7])
        d1 = date(y, m, 1)
        d2 = date(y, m, calendar.monthrange(y, m)[1])

        stores = self.env['store.nvbh.check'].get_my_stores()
        allowed_ids = [s['id'] for s in stores]
        is_mgr = self._is_manager()

        dom = [('work_date', '>=', d1), ('work_date', '<=', d2)]
        if store_id:
            dom.append(('store_id', '=', int(store_id)))
        elif not is_mgr:
            if allowed_ids:
                dom.extend(['|', ('store_id', 'in', allowed_ids), ('user_id', '=', self.env.uid)])
            else:
                dom.append(('user_id', '=', self.env.uid))

        recs = self.sudo().search(dom, order='work_date desc, time_in desc, id desc')
        rows = [r._serialize() for r in recs]
        q_str = (q or '').strip().lower()
        if q_str:
            rows = [
                r for r in rows
                if q_str in (r['store_name'] or '').lower()
                or q_str in (r['work_group'] or '').lower()
                or any(q_str in (tn or '').lower() for tn in (r.get('work_task_names') or []))
                or any(
                    q_str in (ln.get('task_name') or '').lower()
                    or q_str in (ln.get('work_content') or '').lower()
                    or q_str in (ln.get('error_detail') or '').lower()
                    for ln in (r.get('lines') or [])
                )
                or q_str in (r['goal_plan'] or '').lower()
                or q_str in (r['work_content'] or '').lower()
                or q_str in (r['error_detail'] or '').lower()
                or q_str in (r['note'] or '').lower()
                or q_str in (r['user_name'] or '').lower()
                or q_str in (r['check_in_address'] or '').lower()
                or q_str in (r['check_out_address'] or '').lower()
            ]
        all_groups = self.env['store.asm.task.group'].sudo().search([], order='sequence, id')
        all_tasks = self.env['store.asm.task'].sudo().search([], order='sequence, id')
        tasks_by_grp = {}
        for t in all_tasks:
            tasks_by_grp.setdefault(t.group_id.id or 0, []).append(t)
        groups = []
        for gi, g in enumerate(all_groups, 1):
            gt = tasks_by_grp.get(g.id, [])
            groups.append({
                'id': g.id,
                'name': g.name,
                'tasks': [
                    {'id': t.id, 'name': t.name, 'code': f'{gi}.{ti}'}
                    for ti, t in enumerate(gt, 1)
                ],
            })
        if tasks_by_grp.get(0):
            groups.append({
                'id': 0,
                'name': 'Khác',
                'tasks': [
                    {'id': t.id, 'name': t.name, 'code': f'{len(groups) + 1}.{ti}'}
                    for ti, t in enumerate(tasks_by_grp[0], 1)
                ],
            })
        return {
            'month': mkey,
            'month_label': f'{m:02d}/{y}',
            'current_user_name': self.env.user.name or '',
            'pending_tasks': self.get_asm_pending_tasks(mkey),
            'stores': stores,
            'groups': groups,
            'rows': rows,
        }

    @api.model
    def save_asm_work_report(self, vals):
        vals = vals or {}
        rec_id = int(vals.get('id') or 0)
        work_date = (vals.get('work_date') or '').strip()
        if not work_date:
            raise UserError('Vui lòng chọn Ngày.')
        store_id = int(vals.get('store_id') or 0)
        if not store_id:
            raise UserError('Vui lòng chọn Tên cửa hàng.')
        if not self._is_manager():
            allowed_ids = {s['id'] for s in self.env['store.nvbh.check'].get_my_stores()}
            if allowed_ids and store_id not in allowed_ids:
                raise AccessError('Bạn chỉ được tạo báo cáo cho cửa hàng mình quản lý.')

        time_in = _norm_hhmm(vals.get('time_in'))
        time_out = _norm_hhmm(vals.get('time_out'))
        if time_in and time_out and time_out < time_in:
            raise UserError('Giờ ra phải lớn hơn hoặc bằng Giờ vào.')

        result = vals.get('result') or 'ok'
        if result not in RESULT_LABELS:
            result = 'ok'
        rating = vals.get('rating') or 'pass'
        if rating not in RATING_LABELS:
            rating = 'pass'
        error_detail = (vals.get('error_detail') or '').strip()

        raw_lines = vals.get('lines')
        has_lines = isinstance(raw_lines, list)
        clean_lines = []
        done_task_ids = set()
        DailyTask = self.env['daily.task'].sudo().with_context(active_test=False)
        if has_lines:
            for idx, item in enumerate(raw_lines, 1):
                if not isinstance(item, dict):
                    continue
                dtid = int(item.get('daily_task_id') or 0)
                d_task = DailyTask.browse(dtid).exists() if dtid else DailyTask
                if d_task and not self._is_manager() and d_task.assignee_user_id.id != self.env.uid:
                    # Chỉ được liên kết việc được giao cho chính mình (giữ nguyên liên kết cũ đã có)
                    old_ln = self.env['store.asm.work.report.line'].sudo().browse(int(item.get('id') or 0)).exists()
                    if not old_ln or old_ln.daily_task_id != d_task:
                        raise AccessError('Chỉ được liên kết công việc được giao cho chính bạn: %s' % d_task.name)
                if d_task and item.get('mark_task_done'):
                    done_task_ids.add(d_task.id)
                tid = int(item.get('task_id') or 0)
                t_rec = self.env['store.asm.task'].sudo().browse(tid).exists() if tid else self.env['store.asm.task']
                l_res = item.get('result') or 'ok'
                if l_res not in RESULT_LABELS:
                    l_res = 'ok'
                clean_lines.append({
                    'id': int(item.get('id') or 0),
                    'sequence': idx,
                    'task_id': t_rec.id or False,
                    'group_id': t_rec.group_id.id if t_rec else (int(item.get('group_id') or 0) or False),
                    'task_name': (item.get('task_name') or (t_rec.name if t_rec else '')).strip(),
                    'work_content': (item.get('work_content') or '').strip(),
                    'result': l_res,
                    'error_detail': (item.get('error_detail') or '').strip(),
                    'rating': item.get('rating') if item.get('rating') in RATING_LABELS else 'pass',
                    'daily_task_id': d_task.id or False,
                })

        raw_tids = vals.get('work_task_ids') or []
        if clean_lines:
            tids = [ln['task_id'] for ln in clean_lines if ln['task_id']]
        else:
            tids = [int(x) for x in raw_tids if str(x).isdigit()]
        task_recs = self.env['store.asm.task'].sudo().browse(tids).exists().sorted(
            lambda x: (x.group_id.sequence, x.sequence, x.id)
        )
        raw_gids = vals.get('work_group_ids') or []
        gids = [int(x) for x in raw_gids if str(x).isdigit()]
        if task_recs:
            gids = list(dict.fromkeys(task_recs.mapped('group_id').ids))
        grp_recs = self.env['store.asm.task.group'].sudo().browse(gids).exists().sorted(lambda x: (x.sequence, x.id))
        wg_text = ', '.join(grp_recs.mapped('name')) or (vals.get('work_group') or '').strip()

        if clean_lines:
            if any(ln['result'] == 'violation' for ln in clean_lines):
                result = 'violation'
            elif any(ln['result'] == 'discrepancy' for ln in clean_lines):
                result = 'discrepancy'
            else:
                result = 'ok'
            content_parts = [f"{ln['sequence']}. {ln['work_content']}" for ln in clean_lines if ln['work_content']]
            err_parts = [f"{ln['sequence']}. {ln['error_detail']}" for ln in clean_lines if ln['error_detail']]
            work_content_val = '\n'.join(content_parts)
            error_detail = '\n'.join(err_parts)
        else:
            work_content_val = (vals.get('work_content') or '').strip()

        write_vals = {
            'work_date': work_date,
            'time_in': time_in or False,
            'time_out': time_out or False,
            'store_id': store_id,
            'work_group_ids': [(6, 0, grp_recs.ids)],
            'work_task_ids': [(6, 0, task_recs.ids)],
            'work_group': wg_text,
            'goal_plan': (vals.get('goal_plan') or '').strip(),
            'work_content': work_content_val,
            'result': result,
            'error_count': 0,
            'error_detail': error_detail,
            'rating': rating,
            'note': (vals.get('note') or '').strip(),
            'state': 'done',  # khi lưu phiếu -> Hoàn thành
            'completion_percent': 100,
        }
        if rec_id:
            rec = self.sudo().browse(rec_id).exists()
            if not rec:
                raise UserError('Không tìm thấy phiếu báo cáo.')
            if not self._is_manager() and rec.user_id.id != self.env.uid:
                raise AccessError('Bạn không có quyền sửa phiếu báo cáo này.')
            rec.write(write_vals)
        else:
            write_vals['user_id'] = self.env.uid
            rec = self.sudo().create(write_vals)

        prev_links = {ln.id: ln.daily_task_id.id for ln in rec.line_ids}
        if has_lines:
            Line = self.env['store.asm.work.report.line'].sudo()
            existing_by_id = {ln.id: ln for ln in rec.line_ids}
            existing_by_task = {ln.task_id.id: ln for ln in rec.line_ids if ln.task_id}
            keep_ids = set()
            for ln_vals in clean_lines:
                lid = ln_vals.pop('id', 0)
                target = existing_by_id.get(lid) or (existing_by_task.get(ln_vals['task_id']) if ln_vals['task_id'] else None)
                if target:
                    target.write(ln_vals)
                    keep_ids.add(target.id)
                else:
                    ln_vals['report_id'] = rec.id
                    new_ln = Line.create(ln_vals)
                    keep_ids.add(new_ln.id)
            to_drop = rec.line_ids.filtered(lambda x: x.id not in keep_ids)
            if to_drop:
                to_drop.unlink()
            rec._link_daily_tasks(prev_links, done_task_ids)
        return rec._serialize()

    def _verify_location(self, lat, lng, accuracy, ip):
        """Đánh giá vị trí Check in/out: GPS so với tọa độ cửa hàng + IP so với IP WAN cửa hàng.
        Trả về dict(status, distance, note). Chỉ gắn nhãn, không chặn thao tác."""
        self.ensure_one()
        store = self.store_id.sudo()
        sf = store._fields
        try:
            radius = int(self.env['ir.config_parameter'].sudo().get_param(RADIUS_PARAM) or DEFAULT_RADIUS_M)
        except (TypeError, ValueError):
            radius = DEFAULT_RADIUS_M
        notes = []

        # 1) GPS: in = trong bán kính, out = ngoài bán kính, None = không kết luận được
        gps = None
        distance = 0
        s_lat = store.latitude if 'latitude' in sf else 0.0
        s_lng = store.longitude if 'longitude' in sf else 0.0
        geo_ok = bool(s_lat or s_lng) and ('geocode_status' not in sf or store.geocode_status in RELIABLE_GEOCODE)
        if not (lat or lng):
            notes.append('Không lấy được GPS')
        elif not geo_ok:
            notes.append('Cửa hàng chưa có tọa độ chuẩn (geopy/nhập tay)')
        else:
            distance = int(round(_haversine_m(lat, lng, s_lat, s_lng)))
            if accuracy and accuracy > MAX_GPS_ACCURACY_M:
                notes.append('GPS cách %s m, sai số ±%s m (quá lớn)' % (distance, accuracy))
            else:
                allowed = radius + min(accuracy or 0, MAX_ACCURACY_BONUS_M)
                gps = distance <= allowed
                notes.append('GPS cách cửa hàng %s m%s (cho phép %s m)' % (
                    distance, ' ±%s m' % accuracy if accuracy else '', allowed))

        # 2) IP: so IP truy cập với IP WAN (DDNS) của cửa hàng; lệch thì tra lại DDNS 1 lần
        ip_match = False
        if 'wan_ip' in sf and ip:
            ip_match = bool(store.wan_ip) and store.wan_ip == ip
            if not ip_match and store.ddns_domain and hasattr(store, '_sync_wan_ip'):
                try:
                    store._sync_wan_ip()
                    ip_match = bool(store.wan_ip) and store.wan_ip == ip
                except Exception as e:
                    _logger.warning('Không tra lại được DDNS cửa hàng %s: %s', store.display_name, e)
            if not store.wan_ip:
                notes.append('Cửa hàng chưa có IP WAN')
            else:
                notes.append('IP %s %s mạng cửa hàng (%s)' % (ip, 'khớp' if ip_match else 'không khớp', store.wan_ip))

        # 3) Kết luận
        if gps is True:
            status = 'verified' if ip_match else 'valid'
        elif gps is False:
            status = 'verify' if ip_match else 'invalid'
        else:
            status = 'network' if ip_match else 'unknown'
        return {'status': status, 'distance': distance, 'note': '; '.join(notes)[:250]}

    @api.model
    def _reverse_geocode_addr(self, lat, lng):
        """Tọa độ GPS -> địa chỉ tiếng Việt (Nominatim qua hr.store._reverse_geocode). Lỗi thì trả về ''."""
        if not (lat or lng):
            return ''
        try:
            Store = self.env['hr.store'].sudo()
            if hasattr(Store, '_reverse_geocode'):
                return Store._reverse_geocode(lat, lng) or ''
        except Exception as e:
            _logger.warning('Không tra được địa chỉ Check in (%s, %s): %s', lat, lng, e)
        return ''

    @api.model
    def do_asm_check(self, rec_id, action_type, lat=False, lng=False, accuracy=False):
        rec = self.sudo().browse(int(rec_id or 0)).exists()
        if not rec:
            raise UserError('Không tìm thấy phiếu báo cáo.')
        if not self._is_manager() and rec.user_id.id != self.env.uid:
            raise AccessError('Bạn không có quyền Check in / Check out phiếu này.')
        try:
            f_lat = float(lat) if lat not in (False, None, '') else 0.0
            f_lng = float(lng) if lng not in (False, None, '') else 0.0
        except (TypeError, ValueError):
            f_lat, f_lng = 0.0, 0.0
        try:
            f_acc = int(round(float(accuracy))) if accuracy not in (False, None, '') else 0
        except (TypeError, ValueError):
            f_acc = 0
        now = fields.Datetime.now()
        if action_type == 'in':
            if rec.check_in_at:
                raise UserError('Phiếu này đã Check in rồi.')
        elif action_type == 'out':
            if not rec.check_in_at:
                raise UserError('Vui lòng Check in trước khi Check out.')
            if rec.check_out_at:
                raise UserError('Phiếu này đã Check out rồi.')
        else:
            raise UserError('Thao tác không hợp lệ.')
        ip = _client_ip()
        res = rec._verify_location(f_lat, f_lng, f_acc, ip)
        p = 'check_%s_' % action_type
        vals = {
            p + 'at': now, p + 'lat': f_lat, p + 'lng': f_lng,
            p + 'address': self._reverse_geocode_addr(f_lat, f_lng) or False,
            p + 'accuracy': f_acc, p + 'distance': res['distance'], p + 'ip': ip or False,
            p + 'status': res['status'], p + 'note': res['note'],
        }
        rec.write(vals)
        return rec._serialize()

    # ------------------------------------------------------------------
    # Tự Check in / Check out: Odoo đang mở trên điện thoại ASM gửi tín hiệu (IP + GPS) định kỳ
    # (hr_employee_location /update_position). IP trùng IP WAN cửa hàng = đang ở cửa hàng.
    # ------------------------------------------------------------------
    def _auto_close(self, reason):
        """Check out tự động tại thời điểm lần cuối thấy trên mạng cửa hàng."""
        for rec in self:
            if rec.check_out_at or not rec.check_in_at:
                continue
            at = max(rec.last_seen_at or rec.check_in_at, rec.check_in_at)
            res = rec._verify_location(rec.last_seen_lat, rec.last_seen_lng, rec.last_seen_accuracy, rec.last_seen_ip)
            rec.write({
                'check_out_at': at, 'check_out_lat': rec.last_seen_lat, 'check_out_lng': rec.last_seen_lng,
                'check_out_address': self._reverse_geocode_addr(rec.last_seen_lat, rec.last_seen_lng) or False,
                'check_out_accuracy': rec.last_seen_accuracy, 'check_out_distance': res['distance'],
                'check_out_ip': rec.last_seen_ip, 'check_out_status': res['status'],
                'check_out_note': ('Tự động (%s); %s' % (reason, res['note']))[:250],
                'check_out_auto': True,
            })

    @api.model
    def _presence_ping(self, user, ip, lat=False, lng=False, accuracy=False):
        """Gọi (sudo) mỗi lần Odoo của user gửi tín hiệu vị trí. Chỉ áp dụng chức vụ ASM / ASMTT."""
        if not user or not ip:
            return False
        emp = user.sudo().employee_id
        if not emp or (emp.checklist_role_code or '') not in AUTO_CHECK_ROLES:
            return False
        try:
            f_lat = float(lat) if lat not in (False, None, '') else 0.0
            f_lng = float(lng) if lng not in (False, None, '') else 0.0
            f_acc = int(round(float(accuracy))) if accuracy not in (False, None, '') else 0
        except (TypeError, ValueError):
            f_lat, f_lng, f_acc = 0.0, 0.0, 0
        now = fields.Datetime.now()
        Rep = self.sudo()
        tz_ctx = {'tz': user.tz or 'Asia/Ho_Chi_Minh'}
        today = fields.Date.context_today(Rep.with_context(**tz_ctx))

        # Cửa hàng có IP WAN trùng, trong phạm vi cửa hàng ASM được xem
        Store = self.env['hr.store'].sudo()
        if 'wan_ip' not in Store._fields:
            return False
        stores = Store.search([('wan_ip', '=', ip)])
        scope = self.env['store.audit'].with_user(user)._user_store_scope()
        if scope is not None:
            stores = stores.filtered(lambda s: s.id in scope)
        if len(stores) > 1 and (f_lat or f_lng):
            # Nhiều cửa hàng chung mạng: chọn cửa hàng gần GPS nhất
            stores = stores.sorted(lambda s: _haversine_m(f_lat, f_lng, s.latitude, s.longitude)
                                   if (s.latitude or s.longitude) else 1e9)
        store = stores[:1]

        # Phiếu đang mở (đã Check in, chưa Check out) của ASM
        # (phiếu do App định vị Check in thì để App tự Check out khi ra khỏi vùng)
        open_recs = Rep.search([('user_id', '=', user.id), ('check_in_at', '!=', False),
                                ('check_out_at', '=', False), ('last_seen_at', '!=', False),
                                ('presence_source', '!=', 'app')])
        # Đã sang mạng khác / cửa hàng khác -> Check out cửa hàng cũ
        leaving = open_recs.filtered(lambda r: r.store_id != store)
        if leaving:
            leaving._auto_close('rời mạng cửa hàng')
        if not store:
            return False

        seen = {'last_seen_at': now, 'last_seen_lat': f_lat, 'last_seen_lng': f_lng,
                'last_seen_accuracy': f_acc, 'last_seen_ip': ip}
        here = Rep.search([('user_id', '=', user.id), ('store_id', '=', store.id), ('work_date', '=', today)],
                          order='id')
        current = here.filtered(lambda r: r.check_in_at and not r.check_out_at)[:1]
        if current:
            current.write(seen)
            return current.id
        if here and all(r.check_out_at for r in here):
            return False  # hôm nay đã Check in/out xong tại cửa hàng này
        rec = here.filtered(lambda r: not r.check_in_at)[:1]
        if not rec:
            rec = Rep.create({'store_id': store.id, 'user_id': user.id, 'work_date': today, 'state': 'draft'})
        res = rec._verify_location(f_lat, f_lng, f_acc, ip)
        rec.write(dict(seen, **{
            'check_in_at': now, 'check_in_lat': f_lat, 'check_in_lng': f_lng,
            'check_in_address': self._reverse_geocode_addr(f_lat, f_lng) or False,
            'check_in_accuracy': f_acc, 'check_in_distance': res['distance'], 'check_in_ip': ip,
            'check_in_status': res['status'], 'check_in_note': ('Tự động; %s' % res['note'])[:250],
            'check_in_auto': True, 'presence_source': 'wifi',
        }))
        return rec.id

    # ------------------------------------------------------------------
    # App định vị (Expo): hệ điều hành báo vào / ra vùng bán kính quanh tọa độ cửa hàng, kể cả khi tắt màn hình
    # ------------------------------------------------------------------
    @api.model
    def _app_store_list(self, user):
        """Cửa hàng có tọa độ chuẩn trong phạm vi của ASM, để App đăng ký vùng. Không phải ASM -> []."""
        emp = user.sudo().employee_id
        if not emp or (emp.checklist_role_code or '') not in AUTO_CHECK_ROLES:
            return []
        Store = self.env['hr.store'].sudo()
        sf = Store._fields
        if 'latitude' not in sf:
            return []
        domain = [('latitude', '!=', 0), ('longitude', '!=', 0)]
        if 'geocode_status' in sf:
            domain.append(('geocode_status', 'in', list(RELIABLE_GEOCODE)))
        scope = self.env['store.audit'].with_user(user)._user_store_scope()
        if scope is not None:
            domain.append(('id', 'in', scope))
        return [{'id': s.id, 'name': s.display_name or s.name or '', 'lat': s.latitude, 'lng': s.longitude}
                for s in Store.search(domain, order='name')]

    @api.model
    def _geofence_event(self, user, store, event, ip, lat=False, lng=False, accuracy=False):
        """event = 'enter' -> Check in; 'exit' -> Check out. Trả về id phiếu hoặc False."""
        emp = user.sudo().employee_id
        if not store or not emp or (emp.checklist_role_code or '') not in AUTO_CHECK_ROLES:
            return False
        try:
            f_lat = float(lat) if lat not in (False, None, '') else 0.0
            f_lng = float(lng) if lng not in (False, None, '') else 0.0
            f_acc = int(round(float(accuracy))) if accuracy not in (False, None, '') else 0
        except (TypeError, ValueError):
            f_lat, f_lng, f_acc = 0.0, 0.0, 0
        now = fields.Datetime.now()
        Rep = self.sudo()
        today = fields.Date.context_today(Rep.with_context(tz=user.tz or 'Asia/Ho_Chi_Minh'))
        seen = {'last_seen_at': now, 'last_seen_lat': f_lat, 'last_seen_lng': f_lng,
                'last_seen_accuracy': f_acc, 'last_seen_ip': ip or False}
        mine = [('user_id', '=', user.id), ('check_in_at', '!=', False), ('check_out_at', '=', False)]

        if event == 'exit':
            rec = Rep.search(mine + [('store_id', '=', store.id)], order='check_in_at desc', limit=1)
            if not rec:
                return False
            rec.write(seen)
            res = rec._verify_location(f_lat, f_lng, f_acc, ip)
            rec.write({
                'check_out_at': max(now, rec.check_in_at), 'check_out_lat': f_lat, 'check_out_lng': f_lng,
                'check_out_accuracy': f_acc, 'check_out_distance': res['distance'], 'check_out_ip': ip or False,
                'check_out_status': res['status'], 'check_out_auto': True,
                'check_out_note': ('Tự động (App: ra khỏi vùng cửa hàng); %s' % res['note'])[:250],
            })
            return rec.id
        if event != 'enter':
            return False

        # Còn phiếu App đang mở ở cửa hàng khác (lỡ sự kiện ra vùng) -> Check out cửa hàng đó
        Rep.search(mine + [('store_id', '!=', store.id), ('presence_source', '=', 'app')])._auto_close('App: đã vào cửa hàng khác')
        here = Rep.search([('user_id', '=', user.id), ('store_id', '=', store.id), ('work_date', '=', today)],
                          order='id')
        current = here.filtered(lambda r: r.check_in_at and not r.check_out_at)[:1]
        if current:
            current.write(dict(seen, presence_source=current.presence_source or 'app'))
            return current.id
        # Vừa ra khỏi vùng chưa lâu (GPS dao động) -> mở lại phiếu thay vì tạo phiếu mới
        reopen_after = now - timedelta(minutes=APP_REOPEN_MINUTES)
        recent = here.filtered(lambda r: r.check_out_auto and r.presence_source == 'app'
                               and r.check_out_at and r.check_out_at >= reopen_after)[:1]
        if recent:
            recent.write(dict(seen, check_out_at=False, check_out_lat=0.0, check_out_lng=0.0, check_out_accuracy=0,
                              check_out_distance=0, check_out_ip=False, check_out_status=False,
                              check_out_note=False, check_out_auto=False))
            return recent.id
        if here and all(r.check_out_at for r in here):
            return False  # hôm nay đã Check in/out xong tại cửa hàng này
        rec = here.filtered(lambda r: not r.check_in_at)[:1]
        if not rec:
            rec = Rep.create({'store_id': store.id, 'user_id': user.id, 'work_date': today, 'state': 'draft'})
        res = rec._verify_location(f_lat, f_lng, f_acc, ip)
        rec.write(dict(seen, **{
            'check_in_at': now, 'check_in_lat': f_lat, 'check_in_lng': f_lng,
            'check_in_address': self._reverse_geocode_addr(f_lat, f_lng) or False,
            'check_in_accuracy': f_acc, 'check_in_distance': res['distance'], 'check_in_ip': ip or False,
            'check_in_status': res['status'], 'check_in_note': ('Tự động (App: vào vùng cửa hàng); %s' % res['note'])[:250],
            'check_in_auto': True, 'presence_source': 'app',
        }))
        return rec.id

    @api.model
    def _cron_auto_check_out(self):
        """Quá AUTO_CHECKOUT_MINUTES không còn tín hiệu trên mạng cửa hàng -> tự Check out."""
        try:
            minutes = int(self.env['ir.config_parameter'].sudo().get_param(AUTO_CHECKOUT_PARAM) or AUTO_CHECKOUT_MINUTES)
        except (TypeError, ValueError):
            minutes = AUTO_CHECKOUT_MINUTES
        limit = fields.Datetime.now() - timedelta(minutes=minutes)
        recs = self.sudo().search([('check_in_at', '!=', False), ('check_out_at', '=', False),
                                   ('last_seen_at', '!=', False), ('last_seen_at', '<', limit),
                                   ('presence_source', '!=', 'app')])
        recs._auto_close('mất tín hiệu %s phút' % minutes)
        # Phiếu App định vị không nhận được sự kiện ra vùng quá APP_MAX_OPEN_HOURS giờ -> đóng
        stale = fields.Datetime.now() - timedelta(hours=APP_MAX_OPEN_HOURS)
        self.sudo().search([('check_in_at', '!=', False), ('check_out_at', '=', False),
                            ('presence_source', '=', 'app'), ('check_in_at', '<', stale)]
                           )._auto_close('App: quá %s giờ không có sự kiện ra vùng' % APP_MAX_OPEN_HOURS)

    @api.model
    def upload_report_photo(self, rec_id, name, data):
        rec = self.sudo().browse(int(rec_id or 0)).exists()
        if not rec:
            raise UserError('Không tìm thấy phiếu báo cáo.')
        if not self._is_manager() and rec.user_id.id != self.env.uid:
            raise AccessError('Bạn không có quyền tải ảnh lên phiếu báo cáo này.')
        if not data:
            raise UserError('Không có dữ liệu hình ảnh.')
        att = self.env['ir.attachment'].sudo().create({
            'name': (name or 'anh_sai_pham.jpg').strip()[:180],
            'datas': data,
            'res_model': self._name,
            'res_id': rec.id,
        })
        rec.write({'violation_photo_ids': [(4, att.id)]})
        return rec._serialize()

    @api.model
    def remove_report_photo(self, rec_id, attachment_id):
        rec = self.sudo().browse(int(rec_id or 0)).exists()
        if not rec:
            raise UserError('Không tìm thấy phiếu báo cáo.')
        if not self._is_manager() and rec.user_id.id != self.env.uid:
            raise AccessError('Bạn không có quyền xóa ảnh của phiếu báo cáo này.')
        rec.write({'violation_photo_ids': [(3, int(attachment_id or 0))]})
        return rec._serialize()

    @api.model
    def upload_line_photo(self, rec_id, line_id, task_id, name, data):
        rec = self.sudo().browse(int(rec_id or 0)).exists()
        if not rec:
            raise UserError('Không tìm thấy phiếu báo cáo.')
        if not self._is_manager() and rec.user_id.id != self.env.uid:
            raise AccessError('Bạn không có quyền tải ảnh lên phiếu báo cáo này.')
        if not data:
            raise UserError('Không có dữ liệu hình ảnh.')
        Line = self.env['store.asm.work.report.line'].sudo()
        line = Line.browse(int(line_id or 0)).exists() if line_id else Line
        if line and line.report_id.id != rec.id:
            line = Line
        if not line and task_id:
            line = rec.line_ids.filtered(lambda x: x.task_id.id == int(task_id))[:1]
        if not line:
            raise UserError('Không tìm thấy dòng công việc để đính kèm ảnh.')
        att = self.env['ir.attachment'].sudo().create({
            'name': (name or 'anh_sai_pham.jpg').strip()[:180],
            'datas': data,
            'res_model': line._name,
            'res_id': line.id,
        })
        line.write({'photo_ids': [(4, att.id)]})
        return rec._serialize()

    @api.model
    def remove_line_photo(self, rec_id, line_id, attachment_id):
        rec = self.sudo().browse(int(rec_id or 0)).exists()
        if not rec:
            raise UserError('Không tìm thấy phiếu báo cáo.')
        if not self._is_manager() and rec.user_id.id != self.env.uid:
            raise AccessError('Bạn không có quyền xóa ảnh của phiếu báo cáo này.')
        line = self.env['store.asm.work.report.line'].sudo().browse(int(line_id or 0)).exists()
        if not line or line.report_id.id != rec.id:
            raise UserError('Không tìm thấy dòng công việc.')
        line.write({'photo_ids': [(3, int(attachment_id or 0))]})
        return rec._serialize()

    @api.model
    def upload_report_attachment(self, rec_id, name, data):
        rec = self.sudo().browse(int(rec_id or 0)).exists()
        if not rec:
            raise UserError('Không tìm thấy phiếu báo cáo.')
        if not self._is_manager() and rec.user_id.id != self.env.uid:
            raise AccessError('Bạn không có quyền đính kèm tệp cho phiếu báo cáo này.')
        if not data:
            raise UserError('Không có dữ liệu tệp đính kèm.')
        att = self.env['ir.attachment'].sudo().create({
            'name': (name or 'tep_dinh_kem').strip()[:180],
            'datas': data,
            'res_model': self._name,
            'res_id': rec.id,
        })
        rec.write({'attachment_ids': [(4, att.id)]})
        return rec._serialize()

    @api.model
    def remove_report_attachment(self, rec_id, attachment_id):
        rec = self.sudo().browse(int(rec_id or 0)).exists()
        if not rec:
            raise UserError('Không tìm thấy phiếu báo cáo.')
        if not self._is_manager() and rec.user_id.id != self.env.uid:
            raise AccessError('Bạn không có quyền xóa tệp đính kèm của phiếu báo cáo này.')
        rec.write({'attachment_ids': [(3, int(attachment_id or 0))]})
        return rec._serialize()

    @api.model
    def _xlsx_photo_bytes(self, photos):
        """Nội dung (bytes) các ảnh sai phạm của một dòng báo cáo để chèn vào ô Excel; không có ảnh -> ''."""
        ids = [int(p['id']) for p in (photos or []) if p.get('id')]
        if not ids:
            return ''
        atts = self.env['ir.attachment'].sudo().browse(ids).exists()
        return [a.raw for a in atts if a.raw and (a.mimetype or '').startswith('image/')] or ''

    @api.model
    def _asm_report_sheet(self, rows_data, who, mlabel, logo, tasks=None):
        """Một sheet Excel của Báo cáo CV ASM (các phiếu của một ASM): đúng các cột đang hiển thị trên màn hình."""
        headers = [
            'STT', 'Ngày', 'Tên cửa hàng', 'Check In / Check out', 'Vị trí',
            'Nhóm công việc', 'Nội dung công việc', 'Deadline', 'Mức độ ưu tiên',
            'Mục tiêu / kế hoạch', 'Kết quả đạt được', 'Ghi chú',
            'Hình ảnh sai phạm', 'Đính kèm', '% hoàn thành', 'Trạng thái',
        ]
        out_rows = []
        stt = 0
        for r in rows_data:
            # Check In / Check out: mỗi lần một dòng, giống cột trên màn hình
            chk = []
            if r.get('check_in_at'):
                chk.append('Check in: %s' % r['check_in_at'])
            if r.get('check_out_at'):
                chk.append('Check out: %s' % r['check_out_at'])
            chk_str = '\n'.join(chk) or '-'
            ci_loc = r.get('check_in_address') or r.get('check_in_gps') or ''
            co_loc = r.get('check_out_address') or r.get('check_out_gps') or ''
            loc = []
            if ci_loc:
                loc.append('Check in: %s' % ci_loc)
            if co_loc and co_loc != ci_loc:
                loc.append('Check out: %s' % co_loc)
            loc_str = '\n'.join(loc) or '-'
            att_names = ', '.join(a.get('name', '') for a in (r.get('attachments') or []) if a.get('name'))
            pct = int(r.get('completion_percent') or 0)
            common_tail = [r.get('note', ''), None, att_names, '%s%%' % pct, r.get('state_label', '')]
            lines = r.get('lines') or []
            if lines:
                for ln in lines:
                    stt += 1
                    out_rows.append([
                        stt, r.get('date_label', ''), r.get('store_name', ''), chk_str, loc_str,
                        ln.get('task_name', ''), ln.get('work_content', ''),
                        ln.get('daily_task_deadline', '') or '-', ln.get('daily_task_priority_label', '') or '-',
                        r.get('goal_plan', '') or '-',
                        'Đạt' if ln.get('result') == 'ok' else ln.get('result_label', ''),  # giống nhãn trên màn hình
                        common_tail[0], self._xlsx_photo_bytes(ln.get('photos')), common_tail[2], common_tail[3], common_tail[4],
                    ])
            else:
                stt += 1
                grp_lbl = ', '.join(r.get('work_task_names') or r.get('work_group_names') or []) or r.get('work_group', '')
                out_rows.append([
                    stt, r.get('date_label', ''), r.get('store_name', ''), chk_str, loc_str,
                    grp_lbl, r.get('work_content', ''), '-', '-', r.get('goal_plan', '') or '-',
                    'Đạt' if r.get('result') == 'ok' else r.get('result_label', ''),
                    common_tail[0], self._xlsx_photo_bytes(r.get('photos')), common_tail[2], common_tail[3], common_tail[4],
                ])
        # việc được giao (chưa có phiếu / chưa gắn vào phiếu): cũng nằm trong bảng của ASM trên màn hình
        for t in tasks or []:
            stt += 1
            out_rows.append([
                stt, t.get('assign_date', '') or '-', 'Chưa chọn', '-', '-',
                t.get('daily_task_category', '') or '-', t.get('daily_task_name', ''),
                t.get('daily_task_deadline', '') or '-', t.get('priority_label', '') or '-',
                '-', '-', t.get('note', ''), '', '', '%s%%' % int(t.get('completion_percent') or 0),
                t.get('daily_task_state_label', ''),
            ])
        sub = f"ASM: {who} · Tháng {mlabel} · {len(rows_data)} phiếu · {len(tasks or [])} việc được giao ({len(out_rows)} dòng)"
        return {
            'name': who,
            'title': f'BÁO CÁO CÔNG VIỆC ASM — THÁNG {mlabel}',
            'subtitle': sub,
            'headers': headers,
            'rows': out_rows,
            'max_width': 30,
            'compact': True,
            'logo': logo,
        }

    @api.model
    def export_asm_work_reports_xlsx(self, month=False, store_id=False, q=False, user_ids=False):
        """Xuất Excel Báo cáo CV ASM: mỗi ASM một sheet riêng. user_ids = các ASM được chọn (rỗng = tất cả ASM trong báo cáo)."""
        import re
        data = self.get_asm_work_reports(month=month, store_id=store_id, q=q)
        rows_data = data.get('rows') or []
        tasks_data = data.get('pending_tasks') or []
        if user_ids:
            want = {int(u) for u in user_ids}
            rows_data = [r for r in rows_data if int(r.get('user_id') or 0) in want]
            tasks_data = [t for t in tasks_data if int(t.get('assignee_user_id') or 0) in want]
        if not rows_data and not tasks_data:
            raise UserError('Không có dữ liệu báo cáo công việc ASM để xuất.')
        mkey = data.get('month') or ''
        mlabel = data.get('month_label') or mkey
        logo = base64.b64decode(self.env.company.sudo().logo) if self.env.company.sudo().logo else False

        def _clean(name):
            return re.sub(r'[\\/:*?"<>|]+', ' ', name or 'ASM').strip()

        # gom theo ASM: phiếu báo cáo + việc được giao của chính ASM đó
        groups = {}
        for r in rows_data:
            g = groups.setdefault(int(r.get('user_id') or 0), {'name': r.get('user_name') or '', 'rows': [], 'tasks': []})
            g['rows'].append(r)
        for t in tasks_data:
            g = groups.setdefault(int(t.get('assignee_user_id') or 0), {'name': t.get('daily_task_assignee') or '', 'rows': [], 'tasks': []})
            g['name'] = g['name'] or t.get('daily_task_assignee') or ''
            g['tasks'].append(t)
        sheets = [self._asm_report_sheet(g['rows'], _clean(g['name']) or 'ASM', mlabel, logo, g['tasks'])
                  for g in sorted(groups.values(), key=lambda g: (g['name'] or '').casefold())]
        # tên file: một ASM -> "BCCV <tên ASM>"; nhiều ASM -> "BCCV <n> ASM"
        fname = f"BCCV {sheets[0]['name']}" if len(sheets) == 1 else f'BCCV {len(sheets)} ASM'
        return self.env['store.nvbh.check']._xlsx_book(sheets, fname, add_date=False)

    @api.model
    def _sync_task_state(self, tasks, task_state):
        """Đổi trạng thái việc được giao (kèm % hoàn thành: Chưa bắt đầu 0%, Hoàn thành 100%,
        Đang xử lý giữ % đang có nếu 1–99); thiếu quyền thì ghi log, không chặn."""
        for task in tasks:
            if task.state == task_state:
                continue
            cur = int(task.completion_percent or 0)
            pct = {'done': 100, 'not_started': 0}.get(task_state, cur if 0 < cur < 100 else 0)
            try:
                task.write({'state': task_state, 'completion_percent': pct})
            except (AccessError, UserError) as e:
                _logger.warning('Không đổi được trạng thái việc %s: %s', task.id, e)

    @api.model
    def set_asm_report_state(self, rec_id, state):
        """Cột Trạng thái (Chưa làm / Đang làm / Hoàn thành) trên bảng Báo cáo CV ASM.
        Đồng bộ luôn sang các việc được giao đã liên kết với phiếu."""
        if state not in STATE_LABELS:
            raise UserError('Trạng thái không hợp lệ.')
        rec = self.sudo().browse(int(rec_id or 0)).exists()
        if not rec:
            raise UserError('Không tìm thấy phiếu báo cáo.')
        if not self._is_manager() and rec.user_id.id != self.env.uid:
            raise AccessError('Bạn không có quyền đổi trạng thái phiếu báo cáo này.')
        pct = {'done': 100, 'draft': 0}.get(state, rec._report_percent() if 0 < rec._report_percent() < 100 else 0)
        rec.write({'state': state, 'completion_percent': pct})
        self._sync_task_state(rec.line_ids.mapped('daily_task_id'), REPORT_TO_TASK_STATE[state])
        return rec._serialize()

    def _report_percent(self):
        """% hoàn thành hiển thị: Hoàn thành luôn 100%, Chưa làm 0%, Đang làm theo số đã nhập."""
        self.ensure_one()
        if self.state == 'done':
            return 100
        if self.state == 'draft':
            return 0
        return max(0, min(100, int(self.completion_percent or 0)))

    @staticmethod
    def _clamp_pct(pct):
        try:
            return max(0, min(100, int(round(float(pct or 0)))))
        except (TypeError, ValueError):
            raise UserError('% hoàn thành phải là số từ 0 đến 100.')

    @staticmethod
    def _state_from_pct(pct):
        return 'done' if pct >= 100 else ('in_progress' if pct > 0 else 'draft')

    @api.model
    def set_asm_report_percent(self, rec_id, pct):
        """Cột % hoàn thành của phiếu: 0 → Chưa làm, 1–99 → Đang làm, 100 → Hoàn thành (giống Quản lý công việc).
        Đồng bộ % sang các việc được giao đã liên kết với phiếu."""
        pct = self._clamp_pct(pct)
        rec = self.sudo().browse(int(rec_id or 0)).exists()
        if not rec:
            raise UserError('Không tìm thấy phiếu báo cáo.')
        if not self._is_manager() and rec.user_id.id != self.env.uid:
            raise AccessError('Bạn không có quyền sửa phiếu báo cáo này.')
        rec.write({'completion_percent': pct, 'state': self._state_from_pct(pct)})
        for task in rec.line_ids.mapped('daily_task_id'):
            try:
                task.write({'completion_percent': pct})
            except (AccessError, UserError) as e:
                _logger.warning('Không đổi được %% hoàn thành việc %s: %s', task.id, e)
        return rec._serialize()

    @api.model
    def set_asm_task_percent(self, task_id, pct, month=False):
        """Cột % hoàn thành của dòng việc được giao: ghi vào việc gốc (daily.task tự đổi trạng thái theo %)."""
        pct = self._clamp_pct(pct)
        task = self.env['daily.task'].sudo().browse(int(task_id or 0)).exists()
        if not task:
            raise UserError('Không tìm thấy công việc được giao.')
        if not self._is_manager() and self.env.uid not in (task.assignee_user_id.id, task.assigned_by_id.id):
            raise AccessError('Bạn chỉ được sửa việc mình được giao hoặc mình đã giao.')
        task.write({'completion_percent': pct})
        return self.get_asm_pending_tasks(month)

    @api.model
    def set_asm_task_state(self, task_id, state, month=False):
        """Cột Trạng thái của dòng việc được giao (chưa có phiếu): đổi trạng thái việc gốc (daily.task)."""
        if state not in REPORT_TO_TASK_STATE:
            raise UserError('Trạng thái không hợp lệ.')
        task = self.env['daily.task'].sudo().browse(int(task_id or 0)).exists()
        if not task:
            raise UserError('Không tìm thấy công việc được giao.')
        if not self._is_manager() and self.env.uid not in (task.assignee_user_id.id, task.assigned_by_id.id):
            raise AccessError('Bạn chỉ được đổi trạng thái việc mình được giao hoặc mình đã giao.')
        self._sync_task_state(task, REPORT_TO_TASK_STATE[state])
        return self.get_asm_pending_tasks(month)

    @api.model
    def delete_asm_work_report(self, rec_id):
        rec = self.sudo().browse(int(rec_id or 0)).exists()
        if not rec:
            return True
        if not self._is_manager() and rec.user_id.id != self.env.uid:
            raise AccessError('Bạn không có quyền xóa phiếu báo cáo này.')
        rec.unlink()
        return True


class StoreAsmWorkReportLine(models.Model):
    _name = 'store.asm.work.report.line'
    _description = 'Chi tiết công việc trong Báo cáo CV ASM'
    _order = 'sequence, id'

    report_id = fields.Many2one('store.asm.work.report', string='Phiếu báo cáo', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer('STT', default=10)
    task_id = fields.Many2one('store.asm.task', string='Công việc con', ondelete='set null', index=True)
    group_id = fields.Many2one('store.asm.task.group', string='Nhóm công việc', ondelete='set null')
    task_name = fields.Char('Tên công việc')
    work_content = fields.Text('Nội dung công việc')
    result = fields.Selection(RESULT_SELECTION, string='Kết quả', default='ok')
    error_detail = fields.Text('Chi tiết lỗi')
    rating = fields.Selection(RATING_SELECTION, string='Đánh giá', default='pass')
    photo_ids = fields.Many2many(
        'ir.attachment', 'store_asm_work_report_line_photo_rel', 'line_id', 'attachment_id',
        string='Hình ảnh sai phạm',
    )
    # Liên kết 1 chiều: dòng báo cáo ASM → công việc được giao (Quản lý công việc / Giao việc)
    daily_task_id = fields.Many2one(
        'daily.task', string='Việc được giao', ondelete='set null', index=True,
        help='Công việc được giao (module Công việc hằng ngày) mà dòng báo cáo này thực hiện.',
    )


class DailyTaskAsmLink(models.Model):
    _inherit = 'daily.task'

    asm_report_line_ids = fields.One2many(
        'store.asm.work.report.line', 'daily_task_id', string='Báo cáo CV ASM liên kết',
    )
