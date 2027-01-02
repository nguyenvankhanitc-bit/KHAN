import logging
import base64
import io

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from .store_notify import bot_send, card

_logger = logging.getLogger(__name__)

PHOTO_COL_PX = 24 * 7 + 5  # độ rộng cột Hình ảnh (24 ký tự) theo pixel của Excel


class StoreAuditAction(models.Model):
    _name = 'store.audit.action'
    _description = 'Hành động khắc phục sau audit'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'deadline, id'
    _rec_name = 'issue'

    audit_id = fields.Many2one('store.audit', string='Phiếu audit', required=True, ondelete='cascade', index=True)
    line_id = fields.Many2one(
        'store.audit.line', string='Tiêu chí', ondelete='set null',
        domain="[('audit_id', '=', audit_id)]")
    store_id = fields.Many2one(related='audit_id.store_id', store=True)
    date_found = fields.Date(string='Ngày phát hiện', default=fields.Date.context_today)
    issue = fields.Text(string='Lỗi / Vấn đề phát hiện', required=True)
    root_cause = fields.Text(string='Nguyên nhân gốc rễ')
    action_plan = fields.Text(string='Hành động khắc phục')
    responsible = fields.Char(string='Bộ phận phụ trách')
    responsible_ids = fields.Many2many(
        'hr.employee', 'store_audit_action_responsible_rel', 'action_id', 'employee_id', string='Người phụ trách')
    date_done = fields.Date(string='Ngày hoàn thành')
    reviewer_id = fields.Many2one('res.users', string='Kiểm Soát (cũ)', ondelete='set null')  # shortcut: giữ cột cũ cho migration, thay bằng reviewer_ids
    reviewer_ids = fields.Many2many(
        'res.users', 'store_audit_action_reviewer_rel', 'action_id', 'user_id', string='Kiểm Soát')
    control_done = fields.Boolean(string='Kết quả kiểm soát', help='Tích chọn = kiểm soát đã hoàn thành')
    review_note = fields.Text(string='Ghi chú kiểm soát')
    attachment_ids = fields.Many2many(
        'ir.attachment', 'store_audit_action_attachment_rel', 'action_id', 'attachment_id', string='File đính kèm')
    resp_note = fields.Text(string='Ghi chú')
    line_sequence = fields.Integer(related='line_id.sequence', string='STT tiêu chí')
    line_category = fields.Selection(related='line_id.category', string='Nhóm tiêu chí', store=True)
    line_max_score = fields.Float(related='line_id.max_score', string='Điểm chuẩn')
    # Giống cột Điểm đánh giá của Checklist GS: tiêu chí có "Chi tiết lỗi" hiện điểm bị trừ (= -điểm chuẩn), còn lại là điểm đã chấm
    line_actual_score = fields.Float(compute='_compute_line_actual_score', string='Điểm đánh giá')

    @api.depends('line_id.note', 'line_id.max_score', 'line_id.actual_score')
    def _compute_line_actual_score(self):
        for rec in self:
            line = rec.line_id
            rec.line_actual_score = -line.max_score if (line.note or '').strip() else line.actual_score
    audit_date = fields.Datetime(related='audit_id.audit_date', string='Ngày kiểm tra', store=True)
    audit_name = fields.Char(related='audit_id.name', string='Mã phiếu')
    auditor_id = fields.Many2one(related='audit_id.auditor_id', string='Người đánh giá')
    mien = fields.Selection(related='audit_id.mien', string='Miền')
    line_requirement = fields.Text(related='line_id.requirement', string='Quy định cơ bản')
    line_attachment_ids = fields.Many2many(related='line_id.attachment_ids', string='Hình ảnh', readonly=True)
    score_deduct = fields.Float(string='Điểm trừ', compute='_compute_score_deduct', store=True)
    refund = fields.Boolean(string='Hoàn điểm', tracking=True, copy=False,
                            help='Tích: điểm trừ của tiêu chí được hoàn lại cho cửa hàng (cộng vào điểm, tỷ lệ đạt, xếp loại của phiếu giám sát; biên bản PDF giữ nguyên).')

    done_notified = fields.Boolean(string='Đã báo hoàn thành', copy=False)
    resp_locked = fields.Boolean(string='Đã khóa việc khắc phục', copy=False, help='Bật khi lưu Hoàn thành: người phụ trách không sửa lại được nữa')
    can_edit_resp = fields.Boolean(compute='_compute_can_edit')
    can_edit_ctrl = fields.Boolean(compute='_compute_can_edit')
    is_admin = fields.Boolean(compute='_compute_can_edit')

    @api.depends('responsible_ids', 'reviewer_ids')
    @api.depends_context('uid')
    def _compute_can_edit(self):
        """Khắc phục: chỉ user gắn với "Người phụ trách"; kiểm soát: chỉ user trong "Kiểm Soát" của bảng điểm đánh giá."""
        uid = self.env.uid
        admin = self.env.user.has_group('base.group_system')  # quản trị hệ thống có toàn quyền, kể cả sửa việc đã khóa
        for rec in self:
            rec.is_admin = admin
            rec.can_edit_resp = admin or uid in rec.sudo().responsible_ids.user_id.ids
            rec.can_edit_ctrl = admin or uid in rec.reviewer_ids.ids

    def write(self, vals):
        if not self.env.su:  # code hệ thống (sudo/cron) không bị chặn
            resp = {'action_plan', 'attachment_ids', 'resp_note', 'date_done', 'state'} & set(vals)
            ctrl = {'control_done', 'review_note', 'refund'} & set(vals)
            for rec in self:
                if 'issue' in vals and vals['issue'] != rec.issue:
                    raise AccessError(_('Chi tiết lỗi là nội dung của người đánh giá, không được chỉnh sửa.'))
                if resp and not rec.can_edit_resp:
                    raise AccessError(_('Chỉ người phụ trách của tiêu chí này mới được cập nhật việc khắc phục.'))
                if resp and rec.resp_locked and not rec.is_admin:
                    raise AccessError(_('Việc khắc phục đã hoàn thành và đã lưu, không được chỉnh sửa nữa.'))
                if ctrl and not rec.can_edit_ctrl:
                    raise AccessError(_('Chỉ người kiểm soát của tiêu chí này mới được cập nhật kết quả kiểm soát.'))
        by_user = not self.env.su and bool({'action_plan', 'attachment_ids', 'resp_note', 'date_done', 'state'} & set(vals))
        if 'state' in vals:  # ghi lại ngày chuyển Hoàn thành để Timeleft dừng lại; mở lại thì xóa
            if vals['state'] == 'done':
                vals = dict(vals, done_at=fields.Date.context_today(self))
            else:
                vals = dict(vals, done_at=False)
        res = super().write(vals)
        newly_done = self.browse()
        if 'state' in vals:
            if vals['state'] == 'done':
                self.filtered(lambda a: not a.resp_locked).sudo().write({'resp_locked': True})
                newly_done = self.filtered(lambda a: not a.done_notified)
                newly_done._notify_done()
            else:  # mở lại việc thì lần hoàn thành sau báo lại
                self.filtered('done_notified').sudo().write({'done_notified': False})
        if by_user:
            self._notify_store_users(newly_done)
        return res

    def _store_department_users(self):
        """User có "Mã bộ phận" trên hồ sơ nhân viên trùng với cửa hàng bị vi phạm (nhân sự của cửa hàng đó)."""
        self.ensure_one()
        store = self.audit_id.sudo().store_id
        Employee = self.env['hr.employee'].sudo()
        base = []
        if 'ma_bo_phan' in Employee._fields and store.code:
            base.append(('ma_bo_phan', '=ilike', store.code))
        if 'ma_bo_phan_id' in Employee._fields:
            base.append(('ma_bo_phan_id', '=', store.id))
        if not base:
            return self.env['res.users']
        users = Employee.search(['|'] * (len(base) - 1) + base).mapped('user_id')
        return users.filtered(lambda u: u.active and not u.share)

    def _notify_store_users(self, newly_done):
        """Người phụ trách cập nhật xử lý vi phạm: báo (Discuss + Zalo) cho user có Mã bộ phận cùng cửa hàng bị vi phạm.
        Người vừa nhận tin "đã khắc phục xong" (giám sát, người kiểm soát) không nhận thêm tin này."""
        states = dict(self._fields['state'].selection)
        for act in self:
            try:
                with self.env.cr.savepoint():
                    users = act._store_department_users() - self.env.user
                    if act in newly_done:
                        users -= (act.audit_id.sudo().auditor_id | act.reviewer_ids)
                    if not users:
                        continue
                    audit = act.audit_id.sudo()
                    done = act.date_done
                    bot_send(self.env, users, card('CẬP NHẬT XỬ LÝ VI PHẠM', [
                        ('Người cập nhật', self.env.user.name),
                        ('Cửa hàng', audit.store_id.display_name),
                        ('Tiêu chí', act.line_id.name),
                        ('Lỗi ghi nhận', (act.issue or '').replace('\n', '; ')),
                        ('Nội dung khắc phục', (act.action_plan or '').replace('\n', '; ')),
                        ('Ghi chú', (act.resp_note or '').replace('\n', '; ')),
                        ('Trạng thái', states.get(act.state, '')),
                        ('Ngày hoàn thành', done.strftime('%d/%m/%Y') if done else '—'),
                    ], label='Xem chi tiết'))
            except Exception:
                _logger.exception('store_checklist: báo cập nhật xử lý vi phạm thất bại, dòng %s', act.id)

    def _notify_done(self):
        """Người phụ trách khắc phục xong: báo giám sát (người đánh giá) và người kiểm soát, mỗi lần hoàn thành 1 tin."""
        for act in self:
            try:
                with self.env.cr.savepoint():
                    audit = act.audit_id.sudo()
                    users = (audit.auditor_id | act.reviewer_ids) - self.env.user
                    done = act.date_done or fields.Date.context_today(act)
                    if users:
                        bot_send(self.env, users, card('VI PHẠM ĐÃ ĐƯỢC KHẮC PHỤC XONG', [
                            ('Người thực hiện', self.env.user.name),
                            ('Cửa hàng', audit.store_id.display_name),
                            ('Tiêu chí', act.line_id.name),
                            ('Lỗi ghi nhận', (act.issue or '').replace('\n', '; ')),
                            ('Nội dung khắc phục', (act.action_plan or '').replace('\n', '; ')),
                            ('Hạn', act.deadline.strftime('%d/%m/%Y') if act.deadline else '—'),
                            ('Ngày hoàn thành', done.strftime('%d/%m/%Y')),
                            ('Đề nghị', 'Người kiểm soát xác nhận kết quả'),
                        ]))
                    act.sudo().write({'done_notified': True})
            except Exception:
                _logger.exception('store_checklist: báo hoàn thành khắc phục thất bại, dòng %s', act.id)

    @api.depends('line_id.max_score', 'line_id.actual_score')
    def _compute_score_deduct(self):
        for rec in self:
            rec.score_deduct = rec.line_id.actual_score - rec.line_id.max_score
    deadline = fields.Date(string='Hạn hoàn thành (SLA)', tracking=True)
    time_left = fields.Char(string='Timeleft', compute='_compute_time_left')
    time_left_tone = fields.Selection([('ok', 'Còn hạn'), ('warn', 'Sắp hết hạn'), ('late', 'Quá hạn'), ('done', 'Đã xong')],
                                      compute='_compute_time_left')

    done_at = fields.Date(string='Ngày chuyển Hoàn thành', readonly=True, copy=False)

    @api.model
    def _backfill_done_at_once(self):
        """Việc đã Hoàn thành trước khi có done_at: lấy ngày chuyển trạng thái từ lịch sử theo dõi (không có thì ngày sửa cuối)."""
        ICP = self.env['ir.config_parameter'].sudo()
        if ICP.get_param('store_checklist.done_at_backfill_v1'):
            return
        Track = self.env['mail.tracking.value'].sudo()
        for act in self.sudo().search([('state', '=', 'done'), ('done_at', '=', False)]):
            tv = Track.search([('mail_message_id.model', '=', self._name), ('mail_message_id.res_id', '=', act.id),
                               ('field_id.name', '=', 'state'), ('new_value_char', '=', 'Hoàn thành')], order='id desc', limit=1)
            when = tv.mail_message_id.date or act.write_date
            act.with_context(tracking_disable=True).write({'done_at': fields.Datetime.context_timestamp(act, when).date()})
        ICP.set_param('store_checklist.done_at_backfill_v1', '1')

    @api.depends('deadline', 'state', 'date_done', 'done_at')
    @api.depends_context('uid')
    def _compute_time_left(self):
        """Đếm ngược tới Deadline (= ngày giám sát lưu phiếu + số ngày Deadline của tiêu chí):
        Timeleft = Deadline - hôm nay. > 0: "Còn N ngày"; = 0: "Hết hạn hôm nay"; < 0: "Trễ N ngày".
        Đã hoàn thành thì so Ngày hoàn thành với Deadline."""
        today = fields.Date.context_today(self)
        for rec in self:
            if not rec.deadline:
                rec.time_left, rec.time_left_tone = '', False
            else:
                # Hoàn thành: Timeleft dừng lại tại ngày hoàn thành (Ngày hoàn thành, không có thì ngày chuyển trạng thái)
                end = today
                if rec.state == 'done':
                    end = rec.date_done or rec.done_at or (
                        rec.write_date and fields.Datetime.context_timestamp(rec, rec.write_date).date()) or today
                left = (rec.deadline - end).days
                if rec.state == 'done':
                    rec.time_left_tone = 'late' if left < 0 else 'done'
                    rec.time_left = (_('Trễ %s ngày') % -left if left < 0 else
                                     _('Hết hạn hôm nay') if left == 0 else _('Còn %s ngày') % left)
                elif left < 0:
                    rec.time_left, rec.time_left_tone = _('Trễ %s ngày') % -left, 'late'
                elif left == 0:
                    rec.time_left, rec.time_left_tone = _('Hết hạn hôm nay'), 'warn'
                else:
                    rec.time_left = _('Còn %s ngày') % left
                    rec.time_left_tone = 'warn' if left <= 2 else 'ok'
    state = fields.Selection([
        ('todo', 'Chưa làm'),
        ('doing', 'Đang làm'),
        ('done', 'Hoàn thành'),
    ], string='Trạng thái', default='todo', required=True, tracking=True)

    def web_read(self, specification):
        """User thường không xem được hồ sơ nhân viên khác (hr_employee_self_only) nên đọc người phụ trách bằng sudo."""
        if 'responsible_ids' not in specification:
            return super().web_read(specification)
        res = super().web_read({k: v for k, v in specification.items() if k != 'responsible_ids'})
        for vals in res:
            rec = self.browse(vals['id']).sudo()
            rec.invalidate_recordset(['responsible_ids'])  # cache có thể đang giữ giá trị đã bị record rule nhân viên lọc
            emps = rec.responsible_ids
            vals['responsible_ids'] = [{'id': e.id, 'display_name': e.display_name} for e in emps]
        return res

    @api.model
    def get_violation_header(self, audit_id):
        """Số liệu tiêu đề popup Xử lý vi phạm: điểm đạt / chuẩn của các tiêu chí vi phạm và tiến độ khắc phục."""
        audit = self.env['store.audit'].browse(audit_id)
        acts = audit.action_ids.filtered(lambda a: a.line_id.error_count > 0)
        done = len(acts.filtered(lambda a: a.state == 'done'))
        total = len(acts)
        date = fields.Datetime.context_timestamp(self, audit.audit_date).strftime('%d/%m/%Y') if audit.audit_date else ''
        return {
            'company_id': self.env.company.id,
            'store': audit.store_id.display_name or '',
            'date': date,
            # điểm đạt / chuẩn của cả phiếu; điểm trừ chỉ của các tiêu chí đang xử lý trong bảng
            'max': audit.max_score,
            'got': audit.total_score,
            'deduct': sum(acts.line_id.mapped('actual_score')) - sum(acts.line_id.mapped('max_score'))
                      + sum(max(0.0, a.line_id.max_score - a.line_id.actual_score) for a in acts.filtered('refund')),
            'total': total,
            'done': done,
            'status': 'Hoàn thành' if total and done == total else 'Đang xử lý',
        }

    @api.model
    def export_violation_xlsx(self, audit_id):
        """Kết xuất popup Xử lý vi phạm ra Excel đúng bố cục trên web: logo, tiêu đề, 4 thẻ số liệu, bảng nhóm theo
        nhóm tiêu chí với màu tiêu đề / ô như giao diện; trả về {name, data base64}."""
        self.env['store.perm.rule'].check_export()
        import xlsxwriter
        h = self.get_violation_header(audit_id)
        audit = self.env['store.audit'].browse(audit_id)
        acts = audit.action_ids.filtered(lambda a: a.line_id.error_count > 0).sorted(
            lambda a: (a.line_category or '', a.line_sequence))
        states = dict(self._fields['state'].selection)
        cats = dict(self._fields['line_category']._description_selection(self.env))
        buf = io.BytesIO()
        book = xlsxwriter.Workbook(buf, {'in_memory': True})
        sheet = book.add_worksheet('Xu ly vi pham')
        sheet.hide_gridlines(2)
        fmt = book.add_format
        title = fmt({'bold': True, 'font_size': 20, 'font_color': '#12285F', 'valign': 'vcenter'})
        sub = fmt({'font_size': 11, 'font_color': '#475569', 'valign': 'vcenter'})

        def card(bg, border, color=None):
            lab = {'bg_color': bg, 'font_size': 10, 'bold': True, 'font_color': '#334155', 'left': 1, 'right': 1,
                   'top': 1, 'border_color': border, 'align': 'center', 'valign': 'vcenter'}
            val = {'bg_color': bg, 'font_size': 18, 'bold': True, 'font_color': color or '#12285F', 'left': 1,
                   'right': 1, 'bottom': 1, 'border_color': border, 'align': 'center', 'valign': 'vcenter'}
            return fmt(lab), fmt(val)

        def head_fmt(bg):
            return fmt({'bold': True, 'font_color': '#FFFFFF', 'bg_color': bg, 'align': 'center', 'valign': 'vcenter',
                        'border': 1, 'text_wrap': True})

        grp = fmt({'bold': True, 'bg_color': '#DCE6F2', 'font_color': '#1E3A8A', 'border': 1})
        orange = '#FFF1E0'

        def body(bg=None, align=None, numeric=False):
            d = {'border': 1, 'valign': 'vcenter', 'text_wrap': True}
            if bg:
                d['bg_color'] = bg
            if align:
                d['align'] = align
            return fmt(d)

        cols = [('STT', 6, '#1E3A6E'), ('Tiêu chí vi phạm', 30, '#1E3A6E'),
                ('Chi tiết lỗi giám sát ghi nhận', 36, '#1E3A6E'), ('Điểm chuẩn', 11, '#1E3A6E'),
                ('Điểm đạt', 11, '#1E3A6E'), ('Điểm trừ', 11, '#1E3A6E'), ('Người phụ trách', 24, '#15803D'),
                ('Nội dung khắc phục', 36, '#15803D'), ('File đính kèm', 24, '#15803D'), ('Ghi chú', 24, '#15803D'),
                ('Ngày hoàn thành', 16, '#15803D'),
                ('Trạng thái xử lý', 16, '#15803D'), ('Kiểm Soát', 24, '#C2410C'),
                ('Kết quả kiểm soát', 18, '#C2410C'), ('Ghi chú kiểm soát', 28, '#C2410C')]
        n = len(cols)
        for i, (_name, width, _bg) in enumerate(cols):
            sheet.set_column(i, i, width)
        for r in (0, 1, 2):
            sheet.set_row(r, 26)
        # logo công ty (cao ~72px) + tiêu đề
        logo = self.env.company.logo_web or self.env.company.logo
        if logo:
            raw = base64.b64decode(logo)
            scale = 1.0
            try:
                from PIL import Image
                scale = 72.0 / Image.open(io.BytesIO(raw)).height
            except Exception:  # shortcut: không đọc được kích thước thì giữ nguyên cỡ ảnh
                pass
            sheet.insert_image(0, 0, 'logo.png', {'image_data': io.BytesIO(raw), 'x_scale': scale, 'y_scale': scale,
                                                  'x_offset': 4, 'y_offset': 2, 'object_position': 2})
        sheet.merge_range(0, 2, 1, 5, 'BIÊN BẢN XỬ LÝ VI PHẠM', title)
        sheet.merge_range(2, 2, 2, 5, 'Cửa hàng: %s   |   Ngày kiểm tra: %s' % (h['store'], h['date']), sub)
        # 4 thẻ số liệu (mỗi thẻ 3 cột): nhãn + giá trị
        trim = lambda v: ('%g' % v)
        pct = int(round(h['done'] * 100.0 / h['total'])) if h['total'] else 0
        cards = [
            ('Tổng điểm đạt', '%s / %s' % (trim(h['got']), trim(h['max'])), '#E8F0FF', '#DBE4F3', None),
            ('Tổng điểm trừ', trim(h['deduct']), '#FDE8EA', '#FBCFD5', '#DC2626'),
            ('Số lỗi cần xử lý', '%s tiêu chí' % h['total'], '#E6F7EC', '#BFE8CD', None),
            ('Tiến độ khắc phục', '%s / %s (%s%%)' % (h['done'], h['total'], pct), '#EEF1F6', '#DBE4F3', None),
        ]
        sheet.set_row(4, 20)
        sheet.set_row(5, 34)
        for k, (lab, val, bg, border, color) in enumerate(cards):
            fl, fv = card(bg, border, color)
            c0 = k * 3
            sheet.merge_range(4, c0, 4, c0 + 2, lab, fl)
            sheet.merge_range(5, c0, 5, c0 + 2, val, fv)
        # bảng
        top = 7
        sheet.set_row(top, 32)
        for i, (name, _w, bg) in enumerate(cols):
            sheet.write(top, i, name, head_fmt(bg))
        r, last = top + 1, None
        for a in acts:
            if a.line_category != last:
                last = a.line_category
                sheet.merge_range(r, 0, r, n - 1, cats.get(last, '') or '', grp)
                r += 1
            a = a.sudo()
            row = [a.line_sequence, a.line_id.name, a.issue or '', a.line_max_score, a.line_actual_score,
                   a.score_deduct, ', '.join(a.responsible_ids.mapped('name')), a.action_plan or '',
                   ', '.join(a.attachment_ids.mapped('name')), a.resp_note or '',
                   a.date_done.strftime('%d/%m/%Y') if a.date_done else '', states.get(a.state, ''),
                   ', '.join(a.reviewer_ids.mapped('name')), 'Đã kiểm soát' if a.control_done else 'Chưa',
                   a.review_note or '']
            for i, v in enumerate(row):
                bg = orange if i >= 12 else None
                align = 'center' if i in (0, 3, 4, 5, 10, 11, 13) else None
                sheet.write(r, i, v, body(bg, align))
            r += 1
        sheet.freeze_panes(top + 1, 0)
        sheet.set_landscape()
        sheet.fit_to_pages(1, 0)
        book.close()
        stamp = fields.Datetime.context_timestamp(self, fields.Datetime.now()).strftime('%d%m%Y_%H%M')
        return {'name': 'Xu_ly_vi_pham_%s_%s.xlsx' % ((audit.name or 'phieu').replace('/', '-'), stamp),
                'data': base64.b64encode(buf.getvalue()).decode()}

    @api.model
    def violation_all_print_data(self, domain):
        """Dữ liệu in "Danh sách chưa xử lý" (cùng 14 cột như Excel), nhóm theo phiếu của từng cửa hàng."""
        acts = self._violation_all_scope(True).search(list(domain) + [('line_id.error_count', '>', 0)],
                           order='store_id, audit_date desc, audit_id, line_category, line_sequence')
        states = dict(self._fields['state'].selection)
        headers = [('STT', 0), ('Tiêu chuẩn, yêu cầu', 0), ('Quy định cơ bản', 0), ('Điểm chuẩn', 0),
                   ('Điểm đánh giá', 0), ('Chi tiết lỗi', 0), ('Hình ảnh', 0), ('Điểm trừ', 1),
                   ('Người phụ trách', 1), ('Nội dung khắc phục', 1), ('File đính kèm', 1), ('Ghi chú', 1), ('Ngày hoàn thành', 1),
                   ('Trạng thái xử lý', 1), ('Kiểm Soát', 2), ('Kết quả kiểm soát', 2), ('Ghi chú kiểm soát', 2)]
        groups, last = [], None
        for a in acts.sudo():
            if a.audit_id != last:
                last = a.audit_id
                when = fields.Datetime.context_timestamp(self, a.audit_date) if a.audit_date else None
                groups.append({'title': 'Cửa hàng: %s  |  Phiếu: %s  |  Ngày kiểm tra: %s' % (
                    a.store_id.display_name or '', a.audit_name or '', when.strftime('%d/%m/%Y') if when else ''),
                    'rows': []})
            photo = a.line_id.attachment_ids.filtered(lambda t: (t.mimetype or '').startswith('image/'))[:1]
            groups[-1]['rows'].append({'photo': photo.id or 0, 'cells': [
                a.line_sequence, a.line_id.name, a.line_requirement or '', a.line_max_score, a.line_actual_score,
                a.issue or '', '', a.score_deduct, ', '.join(a.responsible_ids.mapped('name')), a.action_plan or '',
                ', '.join(a.attachment_ids.mapped('name')), a.resp_note or '',
                a.date_done.strftime('%d/%m/%Y') if a.date_done else '', states.get(a.state, ''),
                ', '.join(a.reviewer_ids.mapped('name')), 'Đã kiểm soát' if a.control_done else 'Chưa',
                a.review_note or '']})
        return {'headers': headers, 'groups': groups}

    @api.model
    def export_violation_all_xlsx(self, domain, done=False):
        """Danh sách chưa xử lý = bảng 1 (checklist giám sát: STT, tiêu chuẩn / yêu cầu, quy định cơ bản, điểm chuẩn,
        điểm đánh giá, chi tiết lỗi, hình ảnh) + bảng 2 (biên bản xử lý: điểm trừ, người phụ trách, nội dung khắc phục,
        ngày hoàn thành, trạng thái, kiểm soát, kết quả kiểm soát); nhóm theo phiếu của từng cửa hàng."""
        self.env['store.perm.rule'].check_export()
        import xlsxwriter
        from odoo.tools.image import image_process
        acts = self._violation_all_scope(True).search(list(domain) + [('line_id.error_count', '>', 0)],
                           order='store_id, audit_date desc, audit_id, line_category, line_sequence')
        states = dict(self._fields['state'].selection)
        buf = io.BytesIO()
        book = xlsxwriter.Workbook(buf, {'in_memory': True})
        sheet = book.add_worksheet('Danh sach da xu ly' if done else 'Danh sach chua xu ly')
        fmt = book.add_format
        big = fmt({'bold': True, 'font_size': 16, 'font_color': '#12285F'})
        grp = fmt({'bold': True, 'bg_color': '#DCE6F2', 'font_color': '#1E3A8A', 'border': 1})
        cell = fmt({'border': 1, 'valign': 'top', 'text_wrap': True})
        ctr = fmt({'border': 1, 'align': 'center', 'valign': 'top', 'text_wrap': True})
        orange = fmt({'border': 1, 'valign': 'top', 'text_wrap': True, 'bg_color': '#FFF1E0'})
        orange_c = fmt({'border': 1, 'align': 'center', 'valign': 'top', 'bg_color': '#FFF1E0'})

        def head(bg):
            return fmt({'bold': True, 'font_color': '#FFFFFF', 'bg_color': bg, 'align': 'center', 'valign': 'vcenter',
                        'border': 1, 'text_wrap': True})

        cols = [('STT', 7, '#1E3A6E'), ('Tiêu chuẩn, yêu cầu', 30, '#1E3A6E'), ('Quy định cơ bản', 40, '#1E3A6E'),
                ('Điểm chuẩn', 10, '#1E3A6E'), ('Điểm đánh giá', 11, '#1E3A6E'), ('Chi tiết lỗi', 34, '#1E3A6E'),
                ('Hình ảnh', 24, '#1E3A6E'), ('Điểm trừ', 10, '#15803D'), ('Người phụ trách', 22, '#15803D'),
                ('Nội dung khắc phục', 34, '#15803D'), ('File đính kèm', 24, '#15803D'), ('Ghi chú', 24, '#15803D'),
                ('Ngày hoàn thành', 15, '#15803D'),
                ('Trạng thái xử lý', 15, '#15803D'), ('Kiểm Soát', 22, '#C2410C'), ('Kết quả kiểm soát', 17, '#C2410C'),
                ('Ghi chú kiểm soát', 28, '#C2410C')]
        n = len(cols)
        sheet.merge_range(0, 0, 0, n - 1, 'DANH SÁCH ĐÃ XỬ LÝ' if done else 'DANH SÁCH CHƯA XỬ LÝ', big)
        sheet.set_row(2, 32)
        for i, (name, width, bg) in enumerate(cols):
            sheet.write(2, i, name, head(bg))
            sheet.set_column(i, i, width)
        r, last = 3, None
        for a in acts:
            a = a.sudo()
            if a.audit_id != last:
                last = a.audit_id
                when = fields.Datetime.context_timestamp(self, a.audit_date) if a.audit_date else None
                sheet.merge_range(r, 0, r, n - 1, 'Cửa hàng: %s  |  Phiếu: %s  |  Ngày kiểm tra: %s' % (
                    a.store_id.display_name or '', a.audit_name or '', when.strftime('%d/%m/%Y') if when else ''), grp)
                r += 1
            row = [a.line_sequence, a.line_id.name, a.line_requirement or '', a.line_max_score, a.line_actual_score,
                   a.issue or '', '', a.score_deduct, ', '.join(a.responsible_ids.mapped('name')),
                   a.action_plan or '', ', '.join(a.attachment_ids.mapped('name')), a.resp_note or '',
                   a.date_done.strftime('%d/%m/%Y') if a.date_done else '',
                   states.get(a.state, ''), ', '.join(a.reviewer_ids.mapped('name')),
                   'Đã kiểm soát' if a.control_done else 'Chưa', a.review_note or '']
            for i, v in enumerate(row):
                if i >= 14:
                    f = orange_c if i == 15 else orange
                else:
                    f = ctr if i in (0, 3, 4, 7, 12, 13) else cell
                sheet.write(r, i, v, f)
            # Ảnh phủ kín đúng ô (không lề) và ô cao theo tỉ lệ ảnh: kéo giãn cột / dòng thì ảnh co giãn theo ("move and size with cells")
            sheet.set_row(r, 75)
            for att in a.line_id.attachment_ids.filtered(lambda t: (t.mimetype or '').startswith('image/'))[:1]:
                try:
                    from PIL import Image
                    raw = image_process(att.raw, size=(600, 600), quality=85)
                    w, h = Image.open(io.BytesIO(raw)).size
                    row_px = max(90, min(320, int(round(PHOTO_COL_PX * h / w))))  # shortcut: ảnh quá dài bị kéo giãn nhẹ khi vượt 320px
                    sheet.set_row(r, row_px * 0.75)
                    sheet.insert_image(r, 6, 'p.png', {'image_data': io.BytesIO(raw), 'x_scale': PHOTO_COL_PX / w,
                                                       'y_scale': row_px / h, 'x_offset': 0, 'y_offset': 0,
                                                       'object_position': 1})
                except Exception:  # ảnh hỏng thì bỏ qua, không làm hỏng cả file
                    pass
            r += 1
        sheet.freeze_panes(3, 2)
        sheet.set_landscape()
        sheet.fit_to_pages(1, 0)
        book.close()
        stamp = fields.Datetime.context_timestamp(self, fields.Datetime.now()).strftime('%d%m%Y_%H%M')
        return {'name': '%s_%s.xlsx' % ('Danh_sach_da_xu_ly' if done else 'Danh_sach_chua_xu_ly', stamp),
                'data': base64.b64encode(buf.getvalue()).decode()}

    def _sync_violation_actions(self):
        """Danh sách tổng thể phải đủ mọi lỗi đã ghi nhận (NVBH / ASM / GS), kể cả phiếu chưa ai mở popup:
        tạo dòng khắc phục còn thiếu cho các phiếu đã hoàn tất có lỗi."""
        audits = self.env['store.audit'].sudo().search([('state', '!=', 'draft'), ('error_count', '>', 0)])
        for audit in audits:
            audit.action_create_actions()

    @api.model
    def _migrate_refresh_issue(self):
        """Chạy một lần: "Chi tiết lỗi giám sát ghi nhận" của các việc chưa hoàn thành = nội dung Chi tiết lỗi hiện tại của giám sát."""
        icp = self.env['ir.config_parameter'].sudo()
        if icp.get_param('store_checklist.issue_refreshed_298'):
            return
        for act in self.sudo().search([('state', '!=', 'done'), ('line_id.error_count', '>', 0)]):
            note = (act.line_id.note or '').strip()
            if note and act.issue != act.line_id.note:
                act.with_context(tracking_disable=True).write({'issue': act.line_id.note})
        icp.set_param('store_checklist.issue_refreshed_298', '1')

    def action_admin_edit(self):
        """Cây bút (chỉ quản trị hệ thống): mở form đầy đủ của dòng vi phạm để sửa."""
        self.ensure_one()
        if not self.env.user.has_group('base.group_system'):
            raise UserError('Chỉ quản trị hệ thống mới được sửa dòng vi phạm.')
        return {
            'type': 'ir.actions.act_window',
            'name': 'Sửa dòng vi phạm',
            'res_model': 'store.audit.action',
            'res_id': self.id,
            'view_mode': 'form',
            'views': [(self.env.ref('store_checklist.view_store_audit_action_form').id, 'form')],
            'target': 'new',
        }

    def action_admin_delete(self):
        """Thùng rác (chỉ quản trị hệ thống): xóa dòng vi phạm.
        Xóa dòng DUY NHẤT của tiêu chí còn lỗi thì đánh dấu tiêu chí "bỏ xử lý" để đồng bộ không tự tạo lại."""
        self.ensure_one()
        if not self.env.user.has_group('base.group_system'):
            raise UserError('Chỉ quản trị hệ thống mới được xóa dòng vi phạm.')
        act = self.sudo()
        if act.line_id and act.line_id.error_count > 0:
            siblings = act.audit_id.action_ids.filtered(lambda a: a.line_id == act.line_id) - act
            if not siblings:
                act.line_id.action_dismissed = True
        act.unlink()
        return False  # danh sách tự nạp lại sau khi bấm nút

    def action_view_audit_report(self):
        """Mở phiếu đánh giá giám sát (PDF) của biên bản chứa dòng lỗi này."""
        self.ensure_one()
        return self.audit_id.action_view_report()

    def _remind_line(self, today):
        """1 dòng lỗi trong tin nhắc: "STT. Tiêu chí — Chưa làm | KT 21/12/2026 | quá hạn 3 ngày"."""
        self.ensure_one()
        state = dict(self._fields['state']._description_selection(self.env)).get(self.state, self.state)
        found = fields.Datetime.context_timestamp(self, self.audit_date).date() if self.audit_date else (self.date_found or today)
        if self.deadline:
            left = (self.deadline - today).days
            due = 'quá hạn %d ngày' % -left if left < 0 else ('hết hạn hôm nay' if left == 0 else 'còn %d ngày' % left)
        else:
            due = '%d ngày từ lúc kiểm tra' % (today - found).days
        name = '%s. %s' % (self.line_sequence, self.line_id.name or '') if self.line_sequence else (self.line_id.name or '')
        return '%s — %s | KT %s | %s' % (name, state, found.strftime('%d/%m/%Y'), due)

    @api.model
    def _cron_notify_unresolved(self):
        """Mỗi sáng: nhắc từng người phụ trách các lỗi vi phạm CHƯA hoàn thành (Zalo + OdooBot), mỗi người 1 tin gộp theo cửa hàng."""
        self._sync_violation_actions()
        acts = self.sudo().search([('line_id.error_count', '>', 0), ('audit_id.state', '!=', 'draft'), ('state', '!=', 'done')],
                                  order='store_id, audit_date, line_sequence')
        by_emp = {}
        for act in acts:
            for emp in act.responsible_ids:
                by_emp[emp] = by_emp.get(emp, self.browse()) | act
        today = fields.Date.context_today(self)
        Zalo = self.env.get('daily.task.zalo')  # module Công việc hàng ngày (không bắt buộc cài)
        for emp, items in by_emp.items():
            try:
                with self.env.cr.savepoint():
                    stores = {}
                    for act in items:
                        stores.setdefault(act.store_id, []).append(act)
                    lines, rows = ['⚠️ VI PHẠM CHƯA XỬ LÝ', 'Bạn còn %d lỗi chưa khắc phục:' % len(items)], []
                    for store, store_acts in stores.items():
                        lines.append('🏬 %s' % (store.display_name or '—'))
                        for act in store_acts[:6]:
                            lines.append('  • ' + act._remind_line(today))
                        if len(store_acts) > 6:
                            lines.append('  … và %d lỗi khác' % (len(store_acts) - 6))
                        rows.append((store.display_name or '—', '%d lỗi' % len(store_acts)))
                    lines.append('Vào Checklist Audit → Xử lý vi phạm để cập nhật.')
                    if Zalo is not None:
                        Zalo.notify_employee(emp, '\n'.join(lines), '\n— Checklist Audit')
                    user = emp.sudo().user_id
                    if user:
                        bot_send(self.env, user, card('VI PHẠM CHƯA XỬ LÝ', [('Số lỗi còn lại', str(len(items)))] + rows,
                                                      label='Xử lý vi phạm'), zalo=False)  # Zalo đã gửi riêng ở trên
            except Exception:
                _logger.exception('store_checklist: nhắc vi phạm chưa xử lý cho nhân viên %s thất bại', emp.id)
        return True

    def _violation_all_scope(self, force=False):
        """"Danh sách chưa xử lý" (chế độ xem): user được phân quyền Xem mục này thì thấy mọi dòng,
        không bị rule "giám sát chỉ xem phiếu của mình" cắt mất."""
        if force or self.env.context.get('sync_violations'):
            rights = self.env['store.perm.rule']._rights()
            if rights is not None and (rights['violation_all']['read'] or rights['violation_done']['read']):
                return self.sudo()
        return self

    @api.model
    def violation_badge_counts(self):
        """Số trên menu = số CỬA HÀNG có trong "Danh sách chưa xử lý" (lỗi chưa hoàn thành) và "Danh sách đã xử lý"
        (đã tích Kết quả kiểm soát): cùng điều kiện lọc và phạm vi xem với hai danh sách (danh sách gom nhóm theo cửa hàng)."""
        base = [('line_id.error_count', '>', 0), ('audit_id.state', '!=', 'draft')]
        model = self._violation_all_scope(True)

        def stores(extra):
            return len(model._read_group(base + extra, ['store_id']))
        return {
            'violation_all': stores([('state', '!=', 'done')]),
            'violation_done': stores([('control_done', '=', True)]),
        }

    @api.model
    def web_search_read(self, *args, **kwargs):  # không đánh dấu readonly: có thể tạo dòng khắc phục còn thiếu
        scoped = self._violation_all_scope()
        if scoped is not self:
            return scoped.web_search_read(*args, **kwargs)
        if self.env.context.get('sync_violations'):
            self._sync_violation_actions()
        return super().web_search_read(*args, **kwargs)

    @api.model
    def web_read_group(self, *args, **kwargs):
        scoped = self._violation_all_scope()
        if scoped is not self:
            return scoped.web_read_group(*args, **kwargs)
        if self.env.context.get('sync_violations'):
            self._sync_violation_actions()
        return super().web_read_group(*args, **kwargs)
