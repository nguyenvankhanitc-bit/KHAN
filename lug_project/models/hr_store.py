# -*- coding: utf-8 -*-
from odoo import models


class HrStore(models.Model):
    _inherit = "hr.store"

    def write(self, vals):
        res = super().write(vals)
        if "accountant_ids" in vals:
            self._lug_sync_accountant_tasks()
        return res

    def _lug_sync_accountant_tasks(self):
        """Đổi Kế toán cửa hàng → công việc "Giao kế toán cửa hàng" chưa Hoàn thành của các dự án
        đang chạy (chưa Hoàn thành / Hủy) gắn cửa hàng này lấy theo kế toán mới. Trả về số việc đã cập nhật."""
        Project = self.env["project.project"].sudo()
        count = 0
        for store in self.sudo():
            projects = Project.search([
                ("lug_store_id", "=", store.id),
                ("lug_workflow_state", "not in", ("done", "cancel", "closed")),
            ])
            if not projects:
                continue
            users = store.accountant_ids.mapped("user_id").filtered(lambda user: user and not user.share)
            if not users:
                continue
            for project in projects:
                tasks = project.stage_line_ids.task_ids.filtered(
                    lambda task: task.lug_store_accountant and task.state != "done" and task.user_ids != users
                )
                if not tasks:
                    continue
                if project.lug_pic_pool_ids:
                    project.with_context(lug_sync_lock=True).write(
                        {"lug_pic_pool_ids": [(4, user.id) for user in users]}
                    )
                tasks.write({"user_ids": [(6, 0, users.ids)]})
                count += len(tasks)
        return count
