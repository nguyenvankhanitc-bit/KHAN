# -*- coding: utf-8 -*-

import json

from odoo import api, fields, models


class CameraDailyTaskLine(models.Model):
    """Một đầu việc của một cửa hàng trên phiếu check ngày."""

    _name = "camera.daily.task.line"
    _description = "Dòng công việc check camera"
    _order = "store_id, time_from, id"

    check_id = fields.Many2one(
        "camera.daily.check",
        string="Phiếu check",
        required=True,
        ondelete="cascade",
        index=True,
    )
    store_id = fields.Many2one("camera.store", string="Cửa hàng", required=True, index=True)
    store_color = fields.Integer(related="store_id.color", string="Màu cửa hàng")
    store_sequence = fields.Integer(related="store_id.sequence", string="Thứ tự cửa hàng")
    store_region = fields.Selection(related="store_id.region", string="Miền")
    task_template_id = fields.Many2one(
        "camera.task.template",
        string="Công việc bảng A",
        required=True,
        ondelete="cascade",
    )
    sequence = fields.Integer(related="task_template_id.sequence", store=True)
    time_from = fields.Float(related="task_template_id.time_from", string="Từ giờ", store=True)
    time_to = fields.Float(related="task_template_id.time_to", string="Đến giờ", store=True)
    task_kind = fields.Selection(related="task_template_id.task_kind", store=True)
    status_options_json = fields.Char(
        string="Tiêu chí JSON",
        compute="_compute_status_options_json",
    )
    status = fields.Selection(
        selection=[
            ("pending", "-"),
            ("khong", "Không"),
            ("correct", "Đúng"),
            ("violation", "Vi phạm"),
            ("done", "Xong"),
        ],
        string="Trạng thái",
        default="pending",
        required=True,
    )
    note = fields.Text(string="Ghi chú")

    _check_store_task_uniq = models.Constraint(
        "UNIQUE(check_id, store_id, task_template_id)",
        "Mỗi cửa hàng chỉ có một dòng cho mỗi đầu việc trên phiếu.",
    )

    @api.depends(
        "task_template_id",
        "task_template_id.status_option_ids",
        "task_template_id.status_option_ids.code",
        "task_template_id.status_option_ids.name",
        "task_template_id.status_option_ids.sequence",
    )
    def _compute_status_options_json(self):
        for line in self:
            payload = []
            if line.task_template_id:
                payload = line.task_template_id.status_options_payload()
            line.status_options_json = json.dumps(payload, ensure_ascii=False)
