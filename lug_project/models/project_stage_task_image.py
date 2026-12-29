# -*- coding: utf-8 -*-
"""Nhiều hình ảnh cho 1 công việc giai đoạn (cột Hình ảnh ở tab Thông tin dự án / Công việc cá nhân)."""

from odoo import fields, models


class LugStageTaskImage(models.Model):
    _name = "lug.stage.task.image"
    _description = "Hinh anh cong viec giai doan"
    _order = "sequence, id"

    task_id = fields.Many2one("project.stage.task", string="Công việc", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    image = fields.Image(string="Hình ảnh", max_width=1024, max_height=1024, attachment=True, required=True)
