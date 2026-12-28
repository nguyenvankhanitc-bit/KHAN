# -*- coding: utf-8 -*-
"""Danh mục Công việc dự án (Cấu hình): STT, tiêu đề, người phụ trách, ngày bắt đầu / kết thúc, thời gian."""

from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError


class LugProjectWorkItem(models.Model):
    _name = "lug.project.work.item"
    _description = "Cong viec du an"
    _order = "sequence, id"
    _rec_name = "name"

    sequence = fields.Integer(string="Thứ tự", default=lambda self: self._default_sequence(), index=True)
    stt = fields.Char(string="STT", help="Theo quy trình, vd: III, 3.1, 3.10")
    is_section = fields.Boolean(string="Là nhóm công việc", help="Dòng tiêu đề nhóm, không phải công việc.")
    name = fields.Char(string="Tiêu đề công việc", required=True)
    user_ids = fields.Many2many(
        "res.users",
        "lug_project_work_item_user_rel",
        "item_id",
        "user_id",
        string="Người phụ trách",
        domain=[("share", "=", False)],
    )
    date_start = fields.Date(string="Ngày bắt đầu")
    date_end = fields.Date(string="Ngày kết thúc")
    duration = fields.Char(
        string="Định biên",
        help="Mốc so với ngày khai trương N, vd: N-7, N, N+1, Mỗi ngày",
    )
    lug_store_accountant = fields.Boolean(
        string="Giao kế toán cửa hàng",
        help="Người phụ trách = Kế toán của cửa hàng gắn với dự án (Nhân viên → Cấu hình → Cửa hàng).",
    )
    lug_intem_duration = fields.Boolean(
        string="Định biên theo in tem",
        help="Định biên lấy từ Cấu hình → Công việc in tem theo Miền của cửa hàng gắn với dự án.",
    )
    active = fields.Boolean(default=True)

    @api.model
    def _default_sequence(self):
        last = self.with_context(active_test=False).search([], order="sequence desc", limit=1)
        return (last.sequence or 0) + 10

    @api.constrains("date_start", "date_end")
    def _check_dates(self):
        for rec in self:
            if rec.date_start and rec.date_end and rec.date_end < rec.date_start:
                raise ValidationError("Ngày kết thúc phải sau hoặc bằng ngày bắt đầu.")

    def _lug_template_task(self):
        self.ensure_one()
        return {
            "name": self.name,
            "users": self.user_ids,
            "execution_date": self.date_start,
            "deadline": self.date_end,
            "notes": ("Thời gian: %s" % self.duration) if self.duration else False,
            "duration": self.duration or False,
            "store_accountant": self.lug_store_accountant,
            "intem_duration": self.lug_intem_duration,
        }

    @api.model
    def _lug_template_stages(self, project_type):
        """Giai đoạn mẫu của loại dự án: mỗi nhóm công việc là một giai đoạn.

        Nhóm có người phụ trách nhưng không có công việc con thì chính nhóm đó là một công việc.
        """
        if not project_type or not project_type.auto_fill_tasks:
            return []
        stages = []
        section = None
        for item in self.sudo().search([]):
            if item.is_section:
                section = item
                stages.append({"section": item, "name": item.name, "tasks": []})
                continue
            if section is None and not stages:
                stages.append({"section": None, "name": False, "tasks": []})
            stages[-1]["tasks"].append(item._lug_template_task())
        for stage in stages:
            section = stage.pop("section")
            if section and section.user_ids and not stage["tasks"]:
                stage["tasks"].append(section._lug_template_task())
        return stages

    @api.model
    def _lug_apply_store_rules(self, stages, store):
        """Theo cửa hàng: "KT cửa hàng" → người phụ trách = kế toán; "Theo in tem" → Định biên theo miền."""
        if not store:
            return stages
        accountants = store.accountant_ids.mapped("user_id").filtered(lambda user: user and not user.share)
        Intem = self.env["lug.intem.work.item"]
        for stage in stages:
            for task in stage["tasks"]:
                if task.get("store_accountant") and accountants:
                    task["users"] = task["users"] | accountants
                if task.get("intem_duration"):
                    row = Intem._lug_row_for(store.mien, task.get("name"))
                    duration = (row.duration or "").strip()
                    if duration:
                        task["duration"] = duration
                        task["deadline"] = False
                    # Người phụ trách theo miền (bảng Công việc in tem).
                    if row.user_ids:
                        task["users"] = row.user_ids
        return stages

    @api.model
    def _lug_preview_deadline(self, task, date_start, date_end):
        """Deadline xem trước: Ngày kết thúc mẫu, không thì theo mốc Thời gian (mặc định N = Ngày bắt đầu dự án)."""
        if task["deadline"]:
            return task["deadline"]
        Task = self.env["project.stage.task"]
        match = Task._LUG_DURATION_RE.match(task.get("duration") or "N")
        if not match:
            return False
        base = date_end if match.group(1) else date_start
        if not base:
            return False
        days = int(match.group(3) or 0)
        return base + timedelta(days=-days if match.group(2) == "-" else days)

    @api.model
    def _lug_preview_timeleft(self, deadline):
        if not deadline:
            return False
        delta = (deadline - fields.Date.context_today(self)).days
        return ("%s ngày" % delta) if delta >= 0 else ("Trễ %s ngày" % abs(delta))

    @api.model
    def get_lug_template_stages(self, type_id, date_start=False, date_end=False, store_id=False):
        """Xem trước giai đoạn mẫu trên form Nhập dự án, trước khi dự án được lưu."""
        project_type = self.env["lug.project.type"].browse(type_id or []).exists()
        date_start = fields.Date.to_date(date_start) if date_start else False
        date_end = fields.Date.to_date(date_end) if date_end else False
        today = fields.Date.context_today(self)
        stages = self._lug_template_stages(project_type)
        store = self.env["hr.store"].sudo().browse(store_id or []).exists()
        self._lug_apply_store_rules(stages, store)
        for stage in stages:
            for task in stage["tasks"]:
                task["_deadline"] = self._lug_preview_deadline(task, date_start, date_end)
        return [
            {
                "name": stage["name"] or "",
                "tasks": [
                    {
                        "id": "tpl-%s-%s" % (stage_no, task_no),
                        "stt": "%s.%s" % (stage_no, task_no),
                        "name": task["name"],
                        "user_display": ", ".join(task["users"].mapped("name"))
                        or ("Kế toán cửa hàng" if task.get("store_accountant") else ""),
                        "execution_date": fields.Date.to_string(task["execution_date"] or today),
                        "deadline": fields.Date.to_string(task["_deadline"]) or False,
                        "deadline_hint": False if task["_deadline"] else (task.get("duration") or "N"),
                        "timeleft": self._lug_preview_timeleft(task["_deadline"]),
                        "state": "draft",
                        "notes": task["notes"],
                        "cost": 0,
                    }
                    for task_no, task in enumerate(stage["tasks"], 1)
                ],
            }
            for stage_no, stage in enumerate(stages, 1)
        ]
