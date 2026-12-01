# -*- coding: utf-8 -*-

from odoo import api, fields, models


class CameraTaskTemplate(models.Model):
    """Tên công việc bảng A — cấu hình trong Cài đặt, sinh dòng trên phiếu ngày."""

    _name = "camera.task.template"
    _description = "Công việc bảng A"
    _inherit = "camera.perm.mixin"
    _order = "sequence, id"

    _perm_enforce_read = False

    def _perm_key(self):
        return "config"

    @api.model
    def _perm_key_vals(self, vals):
        return "config"

    sequence = fields.Integer(string="STT", default=10)
    name = fields.Char(string="Tên công việc", required=True)
    time_from = fields.Float(string="Từ giờ")
    time_to = fields.Float(string="Đến giờ")
    task_kind = fields.Selection(
        selection=[
            ("normal", "Công việc thường"),
            ("no_sale", "No sale (theo lịch)"),
            ("detail", "Chi tiết (theo lịch)"),
        ],
        string="Loại",
        default="normal",
        required=True,
        help="No sale / Chi tiết chỉ hiện badge khi cửa hàng được phân lịch ngày đó.",
    )
    status_option_ids = fields.Many2many(
        "camera.task.cell.option",
        "camera_task_template_cell_option_rel",
        "template_id",
        "option_id",
        string="Tiêu chí",
        help="Các lựa chọn hiện trên ô cửa hàng của bảng A. Để trống nếu chỉ hiện badge lịch (No sale / Chi tiết).",
    )
    active = fields.Boolean(string="Đang dùng", default=True)

    _AFTERNOON_XMLIDS = (
        "camera_checklist.task_live",
        "camera_checklist.task_ecommerce",
        "camera_checklist.task_goods",
        "camera_checklist.task_report",
    )

    def status_options_payload(self):
        """Danh sách {code, name} theo thứ tự để sheet OWL render select."""
        self.ensure_one()
        return [
            {"code": opt.code, "name": opt.name}
            for opt in self.status_option_ids.sorted(lambda o: (o.sequence, o.id))
        ]

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._sync_daily_checks()
        return records

    def write(self, vals):
        res = super().write(vals)
        if any(
            key in vals
            for key in (
                "active",
                "sequence",
                "time_from",
                "time_to",
                "task_kind",
                "name",
                "status_option_ids",
            )
        ):
            self._sync_daily_checks()
        return res

    def unlink(self):
        self.env["camera.daily.task.line"].search([
            ("task_template_id", "in", self.ids),
        ]).unlink()
        return super().unlink()

    def _sync_daily_checks(self):
        checks = self.env["camera.daily.check"].search([])
        if checks:
            checks._sync_lines()

    @api.model
    def _migrate_remove_afternoon_tasks(self):
        return True

    @api.model
    def _migrate_restore_afternoon_tasks(self):
        templates = self.browse()
        for xmlid in self._AFTERNOON_XMLIDS:
            rec = self.env.ref(xmlid, raise_if_not_found=False)
            if rec:
                templates |= rec
        if not templates:
            templates = self.with_context(active_test=False).search([
                ("name", "in", [
                    "Check trực tiếp",
                    "Check record cam sàn TMĐT",
                    "Check cam đối chiếu hàng hóa cho AD và kế toán",
                    "Lập biên bản, gửi email cửa hàng, nhập biên bản lên HRM",
                ]),
            ])
        if templates:
            templates.write({"active": True})
        self.env["camera.daily.check"].search([])._sync_lines()
        return True

    @api.model
    def _migrate_task_kinds(self):
        mapping = {
            "camera_checklist.task_no_sale": "no_sale",
            "camera_checklist.task_detail": "detail",
        }
        for xmlid, kind in mapping.items():
            rec = self.env.ref(xmlid, raise_if_not_found=False)
            if rec and rec.task_kind != kind:
                rec.task_kind = kind
        for name, kind in (("Check no sale", "no_sale"), ("Check chi tiết", "detail")):
            recs = self.with_context(active_test=False).search([
                ("name", "=", name),
                ("task_kind", "=", "normal"),
            ])
            if recs:
                recs.write({"task_kind": kind})
        return True

    @api.model
    def _migrate_task_status_options(self):
        """Gán tiêu chí mặc định; Check trực tiếp = -/Không/Vi phạm."""
        Option = self.env["camera.task.cell.option"].with_context(active_test=False)
        by_code = {opt.code: opt for opt in Option.search([])}
        dash = by_code.get("pending")
        khong = by_code.get("khong")
        violation = by_code.get("violation")
        if not (dash and khong and violation):
            return True

        live = self.env.ref("camera_checklist.task_live", raise_if_not_found=False)
        if not live:
            live = self.with_context(active_test=False).search([
                ("name", "ilike", "trực tiếp"),
            ], limit=1)
        if live:
            live.status_option_ids = [(6, 0, [dash.id, khong.id, violation.id])]

        # Công việc thường khác (không phải lịch): mặc định - và Vi phạm nếu chưa gán
        normals = self.with_context(active_test=False).search([
            ("task_kind", "=", "normal"),
            ("id", "!=", live.id if live else 0),
            ("status_option_ids", "=", False),
        ])
        if normals:
            normals.write({"status_option_ids": [(6, 0, [dash.id, violation.id])]})

        # No sale / Chi tiết: không có tiêu chí select
        schedule = self.with_context(active_test=False).search([
            ("task_kind", "in", ["no_sale", "detail"]),
        ])
        if schedule:
            schedule.write({"status_option_ids": [(5, 0, 0)]})
        return True
