# -*- coding: utf-8 -*-
"""Deadline công việc theo mốc Thời gian (N-3...): giữ deadline đã có, chỉ điền ô đang trống."""

from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    # lug_sync_lock: khong dong bo sang Cong viec hang ngay trong luc nang cap.
    Task = env["project.stage.task"].with_context(active_test=False, lug_sync_lock=True)
    Task.search([("deadline", "!=", False)]).with_context(lug_auto_deadline=True).write(
        {"lug_deadline_manual": True}
    )
    Task.search([("deadline", "=", False)])._lug_apply_auto_deadline()
