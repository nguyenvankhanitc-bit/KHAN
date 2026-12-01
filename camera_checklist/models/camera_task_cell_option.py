# -*- coding: utf-8 -*-

from odoo import fields, models


class CameraTaskCellOption(models.Model):
    """Giá trị tiêu chí chọn trên ô bảng A (theo từng công việc)."""

    _name = "camera.task.cell.option"
    _description = "Tiêu chí ô công việc bảng A"
    _order = "sequence, id"

    name = fields.Char(string="Nhãn", required=True)
    code = fields.Selection(
        selection=[
            ("pending", "-"),
            ("khong", "Không"),
            ("violation", "Vi phạm"),
            ("correct", "Đúng"),
            ("done", "Xong"),
        ],
        string="Mã",
        required=True,
    )
    sequence = fields.Integer(string="STT", default=10)
    active = fields.Boolean(default=True)

    _code_uniq = models.Constraint(
        "UNIQUE(code)",
        "Mỗi mã tiêu chí chỉ được khai báo một lần.",
    )
