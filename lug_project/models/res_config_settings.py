# -*- coding: utf-8 -*-

from odoo import api, fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    lug_notify_lead_days = fields.Integer(
        string="Thời gian thông báo (ngày)",
        config_parameter="lug_project.notify_lead_days",
        default=1,
        help="Số ngày thông báo trước hạn công việc cho người phụ trách, giám sát và nhân sự.",
    )

    @api.model
    def fields_get(self, allfields=None, attributes=None):
        """Dự án nội bộ (nghỉ phép -> timesheet) đã bỏ: không bắt buộc chọn để lưu Cài đặt."""
        res = super().fields_get(allfields=allfields, attributes=attributes)
        if res.get("internal_project_id", {}).get("required"):
            res["internal_project_id"]["required"] = False
        return res
