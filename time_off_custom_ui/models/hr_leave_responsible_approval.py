# -*- coding: utf-8 -*-
from odoo import api, fields, models


class HrLeaveResponsibleApproval(models.Model):
    _inherit = "hr.leave.responsible.approval"

    # Chỉ hiển thị: bước đang "pending" nhưng đơn đã chuyển cấp (quá hạn) lên người ở bước sau
    lug_overdue = fields.Boolean(compute="_compute_lug_overdue", compute_sudo=True)

    @api.depends("state", "leave_id.approval_escalated", "leave_id.approval_escalation_user_id")
    def _compute_lug_overdue(self):
        for line in self:
            leave = line.leave_id
            esc_user = leave.approval_escalation_user_id
            overdue = False
            if line.state == "pending" and leave.approval_escalated and esc_user and line.user_id != esc_user:
                esc_line = leave.responsible_approval_line_ids.filtered(lambda ln: ln.user_id == esc_user)[:1]
                overdue = bool(esc_line and line.sequence < esc_line.sequence)
            line.lug_overdue = overdue
