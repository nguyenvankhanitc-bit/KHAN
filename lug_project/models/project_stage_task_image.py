# -*- coding: utf-8 -*-
"""Nhiều hình ảnh cho 1 công việc giai đoạn (cột Hình ảnh ở tab Thông tin dự án / Công việc cá nhân)."""

from odoo import api, fields, models
from odoo.exceptions import ValidationError


class LugStageTaskImage(models.Model):
    _name = "lug.stage.task.image"
    _description = "Hinh anh cong viec giai doan"
    _order = "sequence, id"

    task_id = fields.Many2one("project.stage.task", string="Công việc", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    image = fields.Image(string="Hình ảnh", max_width=1024, max_height=1024, attachment=True)
    # File đính kèm khác hình (PDF, Word, Excel, nén...): lưu nguyên bản, bấm để tải về.
    file = fields.Binary(string="File", attachment=True)
    file_name = fields.Char(string="Tên file")

    @api.constrains("image", "file")
    def _check_image_or_file(self):
        for rec in self:
            if not rec.image and not rec.file:
                raise ValidationError("Cần có hình ảnh hoặc file.")
