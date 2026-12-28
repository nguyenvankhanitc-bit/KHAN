# -*- coding: utf-8 -*-
"""Cấu hình → Công việc in tem: STT, tiêu đề công việc, miền, định biên, người phụ trách."""

from odoo import api, fields, models


class LugIntemWorkItem(models.Model):
    _name = "lug.intem.work.item"
    _description = "Cong viec in tem"
    _order = "stt, id"
    _rec_name = "name"

    stt = fields.Integer(string="STT", default=lambda self: self._default_stt(), index=True)
    name = fields.Char(string="Tiêu đề công việc", required=True)
    mien = fields.Char(string="Miền")
    duration = fields.Char(string="Định biên", help="Mốc thời gian, vd: N-7, N, N+1, Mỗi ngày")
    user_ids = fields.Many2many(
        "res.users",
        "lug_intem_work_item_user_rel",
        "item_id",
        "user_id",
        string="Người phụ trách",
        domain=[("share", "=", False)],
    )
    active = fields.Boolean(default=True)

    @api.model
    def _lug_norm_mien(self, mien):
        text = " ".join(str(mien or "").replace("_", " ").split()).casefold()
        for prefix in ("miền ", "mien "):
            if text.startswith(prefix):
                text = text[len(prefix):]
        return text.replace(" - ", "-").replace(" ", "-")

    @api.model
    def _lug_duration_for(self, mien, task_name=None):
        row = self._lug_row_for(mien, task_name)
        return (row.duration or "").strip() or False

    @api.model
    def _lug_row_for(self, mien, task_name=None):
        """Dòng in tem theo miền: ưu tiên dòng cùng tên công việc, không thì dòng đầu tiên (theo STT) của miền."""
        key = self._lug_norm_mien(mien)
        if not key:
            return self.browse()
        rows = self.sudo().search([]).filtered(lambda row: self._lug_norm_mien(row.mien) == key)
        if not rows:
            return self.browse()
        name = " ".join(str(task_name or "").split()).casefold()
        same = rows.filtered(lambda row: " ".join((row.name or "").split()).casefold() == name) if name else rows.browse()
        return (same or rows)[:1]

    @api.model
    def _default_stt(self):
        last = self.with_context(active_test=False).search([], order="stt desc", limit=1)
        return (last.stt or 0) + 1
