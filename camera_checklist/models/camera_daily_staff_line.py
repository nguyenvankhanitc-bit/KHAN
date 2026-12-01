# -*- coding: utf-8 -*-

from odoo import api, fields, models

from .camera_criterion import is_violation_text


CRITERIA = (
    ("c_bo_quay", "n_bo_quay", "Bỏ quầy"),
    ("c_dong_phuc", "n_dong_phuc", "Đồng phục"),
    ("c_an_uong", "n_an_uong", "Ăn uống"),
    ("c_ngu", "n_ngu", "Ngủ"),
    ("c_kho", "n_kho", "Kho"),
    ("c_trung_bay", "n_trung_bay", "Trưng bày"),
)
CRITERIA_FIELDS = [item[0] for item in CRITERIA]
PROCESS_FIELDS = ("report_state", "email_state", "hrm_state")
RESULT_SELECTION = [
    ("correct", "Đúng"),
    ("violation", "Vi phạm"),
    ("done", "Xong"),
    ("khong", "Không"),
]
PROCESS_SELECTION = [
    ("done", "Đã làm"),
    ("pending", "Chưa"),
    ("na", "Không cần"),
]


class CameraDailyStaffLine(models.Model):
    """Nhân sự đi làm và kết quả check camera trực tiếp."""

    _name = "camera.daily.staff.line"
    _description = "Dòng nhân sự check camera"
    _order = "store_id, id"

    check_id = fields.Many2one(
        "camera.daily.check",
        string="Phiếu check",
        required=True,
        ondelete="cascade",
        index=True,
    )
    check_date = fields.Date(
        related="check_id.date",
        string="Ngày",
        store=True,
        index=True,
    )
    inspector_id = fields.Many2one(
        related="check_id.inspector_id",
        string="Nhân viên camera",
        store=True,
    )
    store_id = fields.Many2one("camera.store", string="Cửa hàng", required=True, index=True)
    store_color = fields.Integer(related="store_id.color", string="Màu cửa hàng", store=True)
    store_sequence = fields.Integer(related="store_id.sequence", string="Thứ tự cửa hàng")
    store_region = fields.Selection(related="store_id.region", string="Miền")
    employee_id = fields.Many2one("hr.employee", string="Nhân viên")
    employee_code = fields.Char(string="Mã NV")
    employee_name = fields.Char(string="Tên nhân viên đi làm")
    job_position = fields.Char(string="Chức vụ", help="Chức vụ nhân viên (CHT, NVBH...).")
    shift_code = fields.Char(string="Lịch ca", help="Mã ca lấy từ Checklist NVBH > Lịch ca hôm nay (ví dụ S1, C1).")
    uniform_type = fields.Selection(
        selection=[
            ("ao_lug", "Áo LUG"),
            ("ao_lusseti", "Áo Lusseti"),
            ("ao_somi_den", "Áo sơ mi đen"),
            ("ao_somi_trang", "Áo sơ mi trắng"),
            ("khac", "Sai / Khác"),
        ],
        string="Đồng phục",
    )
    attendance = fields.Selection(
        selection=[
            ("present", "Có mặt"),
            ("absent", "Vắng"),
            ("late", "Đi trễ"),
        ],
        string="Có mặt",
    )
    checkin_time = fields.Float(string="Giờ vào ca")
    checkout_time = fields.Float(string="Giờ ra ca")
    actual_checkin_time = fields.Float(string="Giờ vào TT")
    counter_handover = fields.Char(string="Bàn giao quầy")
    detail_eval_json = fields.Json(string="Đánh giá chi tiết", default=dict)
    nosale_detail_json = fields.Json(string="No Sale / Chi tiết", default=dict)
    c_bo_quay = fields.Selection(RESULT_SELECTION, string="Bỏ quầy")
    c_dong_phuc = fields.Selection(RESULT_SELECTION, string="Đồng phục")
    c_an_uong = fields.Selection(RESULT_SELECTION, string="Ăn uống")
    c_ngu = fields.Selection(RESULT_SELECTION, string="Ngủ")
    c_kho = fields.Selection(RESULT_SELECTION, string="Kho")
    c_trung_bay = fields.Selection(RESULT_SELECTION, string="Trưng bày")
    n_bo_quay = fields.Integer(string="Số bỏ quầy", compute="_compute_legacy_counts", store=True)
    n_dong_phuc = fields.Integer(string="Số đồng phục", compute="_compute_legacy_counts", store=True)
    n_an_uong = fields.Integer(string="Số ăn uống", compute="_compute_legacy_counts", store=True)
    n_ngu = fields.Integer(string="Số ngủ", compute="_compute_legacy_counts", store=True)
    n_kho = fields.Integer(string="Số kho", compute="_compute_legacy_counts", store=True)
    n_trung_bay = fields.Integer(string="Số trưng bày", compute="_compute_legacy_counts", store=True)
    criterion_line_ids = fields.One2many(
        "camera.staff.criterion.line",
        "staff_line_id",
        string="Tiêu chí",
    )
    violation_count = fields.Integer(
        string="Số lỗi",
        compute="_compute_violation_count",
        store=True,
    )
    violation_time = fields.Float(string="Thời điểm vi phạm")
    description = fields.Text(string="Mô tả")
    attachment_ids = fields.Many2many(
        "ir.attachment",
        "camera_staff_line_attachment_rel",
        "line_id",
        "attachment_id",
        string="Hình / clip",
    )
    video_link = fields.Char(string="Link hình / clip")
    report_state = fields.Selection(PROCESS_SELECTION, string="Lập BB", default="na")
    email_state = fields.Selection(PROCESS_SELECTION, string="Gửi email CH", default="na")
    hrm_state = fields.Selection(PROCESS_SELECTION, string="Nhập HRM", default="na")
    note = fields.Char(string="Ghi chú")

    @api.depends(*CRITERIA_FIELDS)
    def _compute_legacy_counts(self):
        """Giữ số đếm của 6 cột cũ để không mất dữ liệu đã lưu trước đây."""
        for line in self:
            for source, measure, _label in CRITERIA:
                line[measure] = 1 if line[source] == "violation" else 0

    @api.depends("criterion_line_ids.result")
    def _compute_violation_count(self):
        """Đếm số tiêu chí đang là Vi phạm."""
        for line in self:
            line.violation_count = len(
                line.criterion_line_ids.filtered(lambda item: is_violation_text(item.result))
            )

    @api.onchange(*CRITERIA_FIELDS)
    def _onchange_criteria(self):
        """Có vi phạm thì việc xử lý chuyển sang Chưa; hết vi phạm thì Không cần."""
        self._apply_process_state()

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._sync_process_state()
        return records

    def write(self, vals):
        res = super().write(vals)
        if set(CRITERIA_FIELDS) & set(vals):
            self._sync_process_state()
        return res

    def _apply_process_state(self):
        """Cập nhật 3 cột xử lý trên bản ghi đang sửa (kể cả form chưa lưu)."""
        for line in self:
            count = len(line.criterion_line_ids.filtered(lambda item: is_violation_text(item.result)))
            if count:
                for fname in PROCESS_FIELDS:
                    if line[fname] in (False, "na"):
                        line[fname] = "pending"
            else:
                for fname in PROCESS_FIELDS:
                    line[fname] = "na"

    def _sync_process_state(self):
        """Ghi lại trạng thái xử lý sau khi lưu tiêu chí."""
        for line in self:
            before = {fname: line[fname] for fname in PROCESS_FIELDS}
            line._apply_process_state()
            updates = {
                fname: line[fname]
                for fname in PROCESS_FIELDS
                if line[fname] != before[fname]
            }
            if updates:
                super(CameraDailyStaffLine, line).write(updates)

    @api.model
    def mail_allowed_qweb_expressions(self):
        """Biểu thức được phép trong mail template biên bản."""
        return super().mail_allowed_qweb_expressions() + (
            "object.store_id.name",
            "object.store_id.code",
            "object.store_id.email",
            "object.check_id.inspector_id.name",
            "object.check_date",
            "object.description",
        )

    def _employee_label(self):
        """Tên tự nhập trên phiếu; nếu trống thì lấy nhân viên đã gắn."""
        self.ensure_one()
        return self.employee_name or self.employee_id.name or ""

    def _violation_criteria_labels(self):
        """Tên các tiêu chí đang vi phạm, dùng cho email và PDF."""
        self.ensure_one()
        lines = self.criterion_line_ids.filtered(lambda item: is_violation_text(item.result))
        lines = lines.sorted(key=lambda item: (item.criterion_id.sequence, item.criterion_id.id))
        return ", ".join(lines.mapped("criterion_id.name")) or ""

    def _format_float_time(self, value):
        """Đổi float_time (8.5) thành chuỗi 08:30."""
        value = value or 0.0
        hours = int(value)
        minutes = int(round((value - hours) * 60))
        if minutes == 60:
            hours += 1
            minutes = 0
        return "%02d:%02d" % (hours, minutes)

    def action_open_form(self):
        """Mở form chi tiết vi phạm (hình, clip, mô tả)."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": "Chi tiết check trực tiếp",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }

    def action_send_violation_email(self):
        """Gửi email biên bản của các dòng được chọn."""
        return self.env["camera.daily.check"]._send_violation_emails(self)
