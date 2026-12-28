# -*- coding: utf-8 -*-
"""Phân công nhân sự / Quản lý tải công việc (bảng cây Theo Dự án / Theo Nhân sự).

Dữ liệu dùng công việc giai đoạn (project.stage.task) — cùng nguồn với Gantt Chart và chi tiết dự án.
Trạng thái 4 màu dùng đúng logic Gantt (_lug_gantt_status): Hoàn thành / Trễ hạn / Đang làm / Chưa bắt đầu.
Gom nhóm phía trình duyệt; 1 công việc nhiều nhân sự sẽ nằm dưới từng nhân sự (vai trò ghi rõ).
"""

import base64
import io

from odoo import api, fields, models

from .lug_roman import lug_roman

WORKFLOW_LABELS = {
    "todo": "Đang thực hiện",
    "progress": "Đang thực hiện",
    "pause": "Tạm dừng",
    "done": "Hoàn thành",
    "cancel": "Hủy",
    "closed": "Hủy",
}
STATUS_LABELS = {
    "done": "Hoàn thành",
    "in_progress": "Đang làm",
    "late": "Trễ hạn",
    "draft": "Chưa bắt đầu",
}


class ProjectAssignBoard(models.Model):
    _inherit = "project.project"

    @api.model
    def get_lug_assign_board(self):
        """Toàn bộ dự án xem được + công việc giai đoạn + nhân sự (kèm vai trò) của từng công việc."""
        Perm = self._lug_perm()
        Perm.check("assign", "view")
        scoped = self._lug_scoped("assign")
        projects = scoped.search(scoped._lug_base_domain(), order="lug_stt, id")
        today = fields.Date.context_today(self)
        out = []
        for project in projects:
            leader = project.user_id
            stages = project._lug_sorted_stages()
            tasks = []
            for index, stage in enumerate(stages, 1):
                for task in stage.task_ids.sorted(lambda rec: (rec.sequence or 0, rec.id or 0)):
                    members = {}
                    for role, users in (
                        ("Phụ trách", task.user_ids),
                        ("Giám sát", task.supervisor_ids),
                        ("Nhân sự", task.staff_ids),
                    ):
                        for user in users:
                            members.setdefault(user.id, {"id": user.id, "name": user.name or "", "roles": []})
                            members[user.id]["roles"].append(role)
                    status = self._lug_gantt_status(task, today)
                    tasks.append({
                        "id": task.id,
                        "stt": task.stt or "",
                        "name": task.name or "—",
                        "work_name": task.lug_work_name or "",
                        "stage": "%s. %s" % (lug_roman(index), stage.name or ""),
                        "deadline": fields.Date.to_string(task.deadline) if task.deadline else "",
                        "deadline_label": self._lug_fmt_date(task.deadline) if task.deadline else "",
                        "status": status,
                        "status_label": STATUS_LABELS[status],
                        "owners": ", ".join(task.user_ids.mapped("name")),
                        "members": list(members.values()),
                    })
            end = project.lug_deadline or project.date
            wf = project.lug_workflow_state or "progress"
            out.append({
                "id": project.id,
                "code": project.lug_code or "",
                "name": project._lug_project_title(),
                "store": self._lug_store_name(project),
                "leader_id": leader.id or 0,
                "leader_name": leader.name or "",
                "end": fields.Date.to_string(end) if end else "",
                "end_label": self._lug_fmt_date(end) if end else "",
                "workflow": wf,
                "workflow_label": WORKFLOW_LABELS.get(wf, "Đang thực hiện"),
                "tasks": tasks,
            })
        pmap = Perm.get_map()
        return {
            "today": fields.Date.to_string(today),
            "projects": out,
            "can_export": bool(pmap.get("assign", {}).get("export")),
        }

    @api.model
    def export_lug_assign_board_xlsx(self, rows, mode="project"):
        """Xuất đúng các dòng đang hiển thị trên bảng (đã lọc / mở rộng) ra Excel.
        rows: [{level, label, count, owner, deadline, status, pct}]"""
        self._lug_perm().check("assign", "export")
        import xlsxwriter

        buf = io.BytesIO()
        wb = xlsxwriter.Workbook(buf, {"in_memory": True})
        ws = wb.add_worksheet("Phân công nhân sự")
        title = wb.add_format({"bold": True, "font_size": 14, "font_color": "#4C1D95"})
        head = wb.add_format({"bold": True, "bg_color": "#EDE9FE", "font_color": "#3B0764", "border": 1,
                              "align": "center", "valign": "vcenter", "text_wrap": True})
        lvl = {
            1: wb.add_format({"bold": True, "bg_color": "#F5F3FF", "border": 1}),
            2: wb.add_format({"bold": True, "border": 1, "indent": 2}),
            3: wb.add_format({"border": 1, "indent": 4}),
        }
        cell = wb.add_format({"border": 1, "valign": "vcenter"})
        center = wb.add_format({"border": 1, "align": "center"})
        pct_fmt = wb.add_format({"border": 1, "align": "center", "num_format": "0%"})
        status_fmt = {
            key: wb.add_format({"border": 1, "align": "center", "bold": True, "font_color": color})
            for key, color in (("done", "#16A34A"), ("in_progress", "#CA8A04"), ("late", "#DC2626"),
                               ("draft", "#6B7280"))
        }
        ws.write(0, 0, "PHÂN CÔNG NHÂN SỰ / QUẢN LÝ TẢI CÔNG VIỆC — %s" % (
            "Theo Dự án" if mode == "project" else "Theo Nhân sự"), title)
        ws.write(1, 0, "Xuất ngày %s" % self._lug_fmt_date(fields.Date.context_today(self)))
        first = "Dự án / Nhân sự / Công việc" if mode == "project" else "Nhân sự / Dự án / Công việc"
        headers = [first, "Số lượng công việc", "Người phụ trách / Vai trò", "Hạn chót", "Trạng thái", "Tiến độ"]
        for col, text in enumerate(headers):
            ws.write(3, col, text, head)
        ws.set_column(0, 0, 60)
        ws.set_column(1, 1, 20)
        ws.set_column(2, 2, 42)
        ws.set_column(3, 3, 14)
        ws.set_column(4, 4, 26)
        ws.set_column(5, 5, 10)
        row_idx = 4
        for row in rows or []:
            level = int(row.get("level") or 1)
            ws.write(row_idx, 0, row.get("label") or "", lvl.get(level, cell))
            ws.write(row_idx, 1, row.get("count") or "", center)
            ws.write(row_idx, 2, row.get("owner") or "", cell)
            ws.write(row_idx, 3, row.get("deadline") or "", center)
            ws.write(row_idx, 4, row.get("status") or "", status_fmt.get(row.get("status_key"), center))
            ws.write_number(row_idx, 5, (float(row.get("pct") or 0)) / 100.0, pct_fmt)
            row_idx += 1
        ws.freeze_panes(4, 1)
        wb.close()
        return {
            "filename": "phan_cong_nhan_su_%s.xlsx" % fields.Date.context_today(self).strftime("%Y%m%d"),
            "file_base64": base64.b64encode(buf.getvalue()).decode(),
        }
