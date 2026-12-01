# -*- coding: utf-8 -*-

from odoo import api, fields, models


RESULT_SELECTION = [
    ("correct", "Đúng"),
    ("violation", "Vi phạm"),
    ("done", "Xong"),
    ("khong", "Không"),
]

# Ô tiêu chí của nhân viên là văn bản tự nhập: có chữ mô tả lỗi thì tính là vi phạm,
# để trống hoặc ghi "Không / Đúng / Xong / OK..." thì không tính.
NO_VIOLATION_TEXTS = {
    "", "-", "--", "0", "k", "ko", "không", "khong", "đúng", "dung", "đạt", "dat",
    "ok", "xong", "bình thường", "binh thuong", "bt", "correct", "done",
}


def is_violation_text(text):
    return (text or "").strip().casefold() not in NO_VIOLATION_TEXTS


LEGACY_CRITERIA = (
    ("criterion_bo_quay", "c_bo_quay"),
    ("criterion_dong_phuc", "c_dong_phuc"),
    ("criterion_an_uong", "c_an_uong"),
    ("criterion_ngu", "c_ngu"),
    ("criterion_kho", "c_kho"),
    ("criterion_trung_bay", "c_trung_bay"),
)


class CameraCriterion(models.Model):
    """Tiêu chí đánh giá. Thêm mới thì bảng checklist thêm một cột."""

    _name = "camera.criterion"
    _description = "Tiêu chí đánh giá camera"
    _inherit = "camera.perm.mixin"
    _order = "sequence, id"

    _perm_enforce_read = False

    def _perm_key(self):
        return "criteria"

    @api.model
    def _perm_key_vals(self, vals):
        return "criteria"

    sequence = fields.Integer(string="Thứ tự", default=10)
    name = fields.Char(string="Tiêu chí", required=True)
    scope = fields.Selection(
        selection=[
            ("staff", "I. Kiểm tra nhân viên"),
            ("goods", "II. Hàng hóa"),
            ("business", "III. Kinh doanh"),
            ("store", "IV. Cửa hàng"),
            ("ops", "V. Vận hành bảo trì"),
        ],
        string="Nhóm (phần B)",
        required=True,
        default="staff",
        help="Nhân viên: chấm từng người. Các nhóm còn lại: chấm theo cửa hàng trên phần B.",
    )
    active = fields.Boolean(string="Đang dùng", default=True)
    content = fields.Char(
        string="Nội dung kiểm tra",
        help="Mô tả ngắn hiện ở cột Nội dung kiểm tra trên phần B.",
    )

    SECTION_META = {
        "staff": {"roman": "I", "title": "KIỂM TRA NHÂN VIÊN", "tone": "staff"},
        "goods": {"roman": "II", "title": "HÀNG HÓA", "tone": "goods"},
        "business": {"roman": "III", "title": "KINH DOANH", "tone": "business"},
        "store": {"roman": "IV", "title": "CỬA HÀNG", "tone": "store"},
        "ops": {"roman": "V", "title": "VẬN HÀNH BẢO TRÌ", "tone": "ops"},
    }
    STORE_SCOPES = ("goods", "business", "store", "ops")

    _STORE_SCOPE_NAMES = ("kho", "trưng bày", "bảng sale")

    @api.model
    def _migrate_store_scope(self):
        """Chạy một lần: Kho / Trưng bày / Bảng sale thành tiêu chí cửa hàng,
        kết quả đã chấm theo nhân viên được gộp lên dòng tiêu chí cửa hàng."""
        params = self.env["ir.config_parameter"].sudo()
        if params.get_param("camera_checklist.store_scope_migrated"):
            return
        criteria = self.with_context(active_test=False).search([]).filtered(
            lambda c: (c.name or "").strip().lower() in self._STORE_SCOPE_NAMES
        )
        criteria.write({"scope": "store"})
        StaffResult = self.env["camera.staff.criterion.line"].with_context(skip_process_sync=True)
        StoreResult = self.env["camera.store.criterion.line"]
        old = StaffResult.search([("criterion_id", "in", criteria.ids)])
        merged = {}
        for row in old:
            staff = row.staff_line_id
            key = (staff.check_id.id, staff.store_id.id, row.criterion_id.id)
            # Có một người vi phạm thì cả cửa hàng tính vi phạm
            if row.result and (key not in merged or is_violation_text(row.result)):
                merged[key] = row.result
        StoreResult.create([
            {"check_id": check_id, "store_id": store_id, "criterion_id": criterion_id,
             "result": result if result in dict(RESULT_SELECTION) else ("violation" if is_violation_text(result) else "correct")}
            for (check_id, store_id, criterion_id), result in merged.items()
        ])
        staff_lines = old.staff_line_id
        old.unlink()
        staff_lines._sync_process_state()
        params.set_param("camera_checklist.store_scope_migrated", "1")

    @api.model
    def _migrate_section_scopes(self):
        """Gán nhóm I–V cho tiêu chí cũ: Kho/Trưng bày → IV.Cửa hàng."""
        mapping = {
            "kho": "store",
            "trưng bày": "store",
            "bảng sale": "store",
            "bỏ quầy": "staff",
            "đồng phục": "staff",
            "ăn uống": "staff",
            "ngủ": "staff",
        }
        for name, scope in mapping.items():
            recs = self.with_context(active_test=False).search([
                ("name", "=ilike", name),
            ])
            if recs:
                recs.write({"scope": scope})
        return True

    @api.model
    def _migrate_staff_results(self):
        """Chép kết quả các cột cũ sang dòng tiêu chí. Chạy lại không ghi đè."""
        Result = self.env["camera.staff.criterion.line"].with_context(skip_process_sync=True)
        Staff = self.env["camera.daily.staff.line"]
        for xmlid, field_name in LEGACY_CRITERIA:
            criterion = self.env.ref(
                "camera_checklist.%s" % xmlid, raise_if_not_found=False
            )
            if not criterion or field_name not in Staff._fields:
                continue
            staff = Staff.search([(field_name, "in", ("ok", "correct", "violation", "done"))])
            if not staff:
                continue
            existing = Result.search([("criterion_id", "=", criterion.id)])
            have = set(existing.mapped("staff_line_id").ids)
            to_create = []
            for line in staff:
                if line.id in have:
                    continue
                result = line[field_name]
                if result == "ok":
                    result = "correct"
                to_create.append({
                    "staff_line_id": line.id,
                    "criterion_id": criterion.id,
                    "result": result,
                })
            if to_create:
                Result.create(to_create)
        # Đổi nhãn cũ "Đạt" (ok) sang "Đúng" (correct) trên kết quả đã lưu.
        self.env.cr.execute(
            """
            UPDATE camera_staff_criterion_line
               SET result = 'correct'
             WHERE result = 'ok'
            """
        )
        self.env.cr.execute(
            """
            UPDATE camera_daily_task_line
               SET status = 'violation'
             WHERE status = 'issue'
            """
        )


class CameraStaffCriterionLine(models.Model):
    """Một ô Đạt / Vi phạm của một tiêu chí trên dòng nhân sự."""

    _name = "camera.staff.criterion.line"
    _description = "Kết quả tiêu chí check camera"
    _order = "criterion_id, id"

    staff_line_id = fields.Many2one(
        "camera.daily.staff.line",
        string="Dòng nhân sự",
        required=True,
        ondelete="cascade",
        index=True,
    )
    criterion_id = fields.Many2one(
        "camera.criterion",
        string="Tiêu chí",
        required=True,
        ondelete="restrict",
        index=True,
    )
    result = fields.Char(string="Kết quả")
    is_violation = fields.Boolean(string="Vi phạm", compute="_compute_is_violation")

    @api.depends("result")
    def _compute_is_violation(self):
        for rec in self:
            rec.is_violation = is_violation_text(rec.result)

    _staff_criterion_uniq = models.Constraint(
        "UNIQUE(staff_line_id, criterion_id)",
        "Mỗi tiêu chí chỉ có một kết quả trên một dòng nhân sự.",
    )

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        if not self.env.context.get("skip_process_sync"):
            records.staff_line_id._sync_process_state()
        return records

    def write(self, vals):
        res = super().write(vals)
        if "result" in vals and not self.env.context.get("skip_process_sync"):
            self.staff_line_id._sync_process_state()
        return res


class CameraStoreCriterionLine(models.Model):
    """Kết quả một tiêu chí cấp cửa hàng (kho, trưng bày...) trên phiếu ngày."""

    _name = "camera.store.criterion.line"
    _description = "Kết quả tiêu chí cửa hàng"
    _order = "store_id, criterion_id, id"

    check_id = fields.Many2one(
        "camera.daily.check",
        string="Phiếu check",
        required=True,
        ondelete="cascade",
        index=True,
    )
    store_id = fields.Many2one("camera.store", string="Cửa hàng", required=True, index=True)
    criterion_id = fields.Many2one(
        "camera.criterion",
        string="Tiêu chí",
        required=True,
        ondelete="restrict",
        index=True,
    )
    result = fields.Selection(RESULT_SELECTION, string="Kết quả")
    note = fields.Char(string="Ghi chú")

    _check_store_criterion_uniq = models.Constraint(
        "UNIQUE(check_id, store_id, criterion_id)",
        "Mỗi tiêu chí cửa hàng chỉ có một kết quả trên phiếu.",
    )
