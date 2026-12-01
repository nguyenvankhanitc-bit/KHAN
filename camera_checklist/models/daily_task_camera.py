# -*- coding: utf-8 -*-
from odoo import models
from odoo.exceptions import UserError


class DailyTask(models.Model):
    _inherit = "daily.task"

    def write(self, vals):
        done = vals.get("state") == "done"
        if not done and "completion_percent" in vals:
            try:
                done = int(vals.get("completion_percent") or 0) >= 100
            except (TypeError, ValueError):
                done = False
        if done and self.ids:
            pending = self.env["camera.check.schedule"].sudo().search(
                [("task_id", "in", self.ids), ("state", "in", ("todo", "returned"))], limit=1
            )
            if pending:
                raise UserError(
                    "Công việc check camera chỉ hoàn thành được khi đã điền thông tin và bấm Lưu phiếu "
                    "ở Check Camera (%s)." % pending.display_name
                )
        return super().write(vals)
