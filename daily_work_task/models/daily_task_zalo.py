# -*- coding: utf-8 -*-
"""Gửi thông báo Zalo qua server riêng: POST {url} {"phone": ..., "message": ...}.

Cấu hình (Cài đặt → Kỹ thuật → Tham số hệ thống):
- daily_work_task.zalo_enabled : True/False (mặc định True)
- daily_work_task.zalo_url     : mặc định http://127.0.0.1:8000/send
Lỗi gửi Zalo chỉ ghi log, không bao giờ làm hỏng nghiệp vụ.
"""
import logging
import re

from odoo import api, models

_logger = logging.getLogger(__name__)

try:
    import httpx
except ImportError:  # pragma: no cover
    httpx = None

DEFAULT_URL = "http://127.0.0.1:8000/send"
TIMEOUT = 5.0
FOOTER = "\n— QLCV Odoo"


class DailyTaskZalo(models.AbstractModel):
    _name = "daily.task.zalo"
    _description = "Gửi thông báo Zalo (Quản lý công việc)"

    # ------------------------------------------------------------ cấu hình
    @api.model
    def _zalo_enabled(self):
        val = self.env["ir.config_parameter"].sudo().get_param("daily_work_task.zalo_enabled", "True")
        return str(val).strip().lower() not in ("0", "false", "no", "off", "")

    @api.model
    def _zalo_url(self):
        return (
            self.env["ir.config_parameter"].sudo().get_param("daily_work_task.zalo_url") or DEFAULT_URL
        ).strip()

    # ------------------------------------------------------------ số điện thoại
    @api.model
    def _normalize_phone(self, value):
        """'+84 949.662.951' → '0949662951'. Không hợp lệ → False."""
        digits = re.sub(r"[^\d+]", "", value or "")
        if digits.startswith("+84"):
            digits = "0" + digits[3:]
        elif digits.startswith("84") and len(digits) == 11:
            digits = "0" + digits[2:]
        digits = digits.lstrip("+")
        return digits if re.fullmatch(r"0\d{9,10}", digits) else False

    @api.model
    def _employee_phone(self, hr):
        """SĐT từ hồ sơ nhân viên (hr.employee): di động → công việc → cá nhân."""
        if not hr:
            return False
        hr = hr.sudo()
        for cand in (hr.mobile_phone, hr.work_phone, getattr(hr, "private_phone", False)):
            phone = self._normalize_phone(cand)
            if phone:
                return phone
        return False

    @api.model
    def _user_phone(self, user):
        if not user:
            return False
        hr = self.env["hr.employee"].sudo().search([("user_id", "=", user.id)], limit=1)
        return self._employee_phone(hr)

    # ------------------------------------------------------------ gửi
    @api.model
    def send_zalo(self, phone, message, footer=None):
        """Gửi 1 tin. Trả True nếu server nhận (HTTP 2xx). footer: dòng ký tên cuối tin (mặc định «QLCV Odoo»)."""
        phone = self._normalize_phone(phone)
        if not phone or not (message or "").strip() or not self._zalo_enabled():
            return False
        payload = {"phone": phone, "message": message + (FOOTER if footer is None else footer)}
        url = self._zalo_url()
        try:
            if httpx is not None:
                resp = httpx.post(url, json=payload, timeout=TIMEOUT)
                ok = resp.is_success
                status = resp.status_code
            else:  # httpx chưa cài → dùng requests (đã có sẵn cùng Odoo)
                import requests
                resp = requests.post(url, json=payload, timeout=TIMEOUT)
                ok = resp.ok
                status = resp.status_code
            if not ok:
                _logger.warning("Zalo: %s trả %s cho %s", url, status, phone)
            return ok
        except Exception as exc:
            _logger.warning("Zalo: gửi tới %s thất bại (%s)", phone, exc)
            return False

    @api.model
    def notify_employee(self, hr, message, footer=None):
        return self.send_zalo(self._employee_phone(hr), message, footer)

    @api.model
    def notify_user(self, user, message, footer=None):
        return self.send_zalo(self._user_phone(user), message, footer)

    # ------------------------------------------------------------ mẫu tin nhắn
    @staticmethod
    def _d(value):
        return value.strftime("%d/%m/%Y") if value else "—"

    @api.model
    def task_url(self, task):
        """Đường dẫn mở thẳng công việc (form daily.task) — bấm trong Zalo dẫn tới nội dung việc đó."""
        base = (self.env["ir.config_parameter"].sudo().get_param("web.base.url") or "").rstrip("/")
        return "%s/odoo/daily.task/%d" % (base, task.id)

    @api.model
    def tpl_assigned(self, task, assigner_name):
        return (
            "📌 CÔNG VIỆC ĐƯỢC GIAO\n"
            "Công việc: %s\nNgười giao: %s\nHạn hoàn thành: %s\n"
            "🔗 Xem chi tiết: %s"
            % (task.name or "", assigner_name or "—", self._d(task.deadline), self.task_url(task))
        )

    @api.model
    def tpl_done(self, task, assignee_name):
        return (
            "✅ CÔNG VIỆC ĐÃ HOÀN THÀNH\n"
            "Người thực hiện: %s\nCông việc: %s\nHạn: %s\n"
            "🔗 Xem chi tiết: %s"
            % (assignee_name or "—", task.name or "", self._d(task.deadline), self.task_url(task))
        )

    @api.model
    def tpl_morning(self, name, in_progress, soon, today, overdue=None, afternoon=False):
        """Tin 8h00 / 16h00: việc cá nhân quá hạn + sắp tới hạn + đang làm (mỗi việc chỉ xuất hiện ở một nhóm)."""
        overdue = overdue or in_progress.browse()
        in_progress = in_progress - overdue
        soon = soon - overdue
        if afternoon:
            lines = ["🌤️ Chào %s, nhắc việc buổi chiều:" % (name or "bạn")]
        else:
            lines = ["☀️ Chào %s, việc của bạn hôm nay:" % (name or "bạn")]
        if overdue:
            lines.append("🔴 Quá hạn (%d):" % len(overdue))
            for t in overdue[:6]:
                late = (today - t.deadline).days if t.deadline else 0
                lines.append("  • %s — hạn %s (trễ %d ngày)" % (t.name or "", self._d(t.deadline), late))
            if len(overdue) > 6:
                lines.append("  … và %d việc quá hạn khác" % (len(overdue) - 6))
        if soon:
            lines.append("⏰ Sắp tới hạn (%d):" % len(soon))
            for t in soon[:6]:
                days = (t.deadline - today).days
                when = "HÔM NAY" if days <= 0 else "ngày mai" if days == 1 else "%d ngày nữa" % days
                lines.append("  • %s — hạn %s (%s)" % (t.name or "", self._d(t.deadline), when))
        if in_progress:
            lines.append("🔵 Đang làm (%d):" % len(in_progress))
            lines += [
                "  • %s (hạn %s)" % (t.name or "", self._d(t.deadline))
                for t in in_progress[:6]
            ]
            if len(in_progress) > 6:
                lines.append("  … và %d việc khác" % (len(in_progress) - 6))
        lines.append("🔗 Xem chi tiết: %s" % self.my_tasks_url())
        return "\n".join(lines)

    @api.model
    def my_tasks_url(self):
        """Link chung tới trang công việc của tôi (1 link cho cả tin nhắc việc)."""
        base = (self.env["ir.config_parameter"].sudo().get_param("web.base.url") or "").rstrip("/")
        return "%s/odoo/action-daily_work_task.action_daily_work_employee_ws" % base

    @api.model
    def tpl_plan_decision(self, month, year, approved, approver_name, reason=""):
        if approved:
            return "✅ Plan tháng %02d/%s của bạn đã được %s DUYỆT." % (month, year, approver_name or "quản lý")
        return "❌ Plan tháng %02d/%s của bạn bị %s TỪ CHỐI.\nLý do: %s" % (
            month, year, approver_name or "quản lý", reason or "—"
        )
