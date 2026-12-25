# -*- coding: utf-8 -*-

from odoo import fields, models


class LugProjectType(models.Model):
    _name = "lug.project.type"
    _description = "Loại dự án"
    _order = "sequence, name"

    name = fields.Char(string="Tên loại", required=True, translate=True)
    code = fields.Char(string="Mã", index=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    auto_fill_tasks = fields.Boolean(
        string="Tự điền công việc",
        help="Dự án mới thuộc loại này tự lấy giai đoạn, công việc và người phụ trách "
        "từ Cấu hình → Công việc dự án.",
    )
    description = fields.Text(string="Mô tả")
