# -*- coding: utf-8 -*-
"""Dữ liệu cho 2 tab phụ của «Danh sách dự án»: Công việc cá nhân và Sơ đồ quy trình."""

from datetime import datetime

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from .lug_roman import lug_roman, lug_stage_label

# Tên mặc định của giai đoạn chưa đặt tên, khớp nhãn GĐ I–IV trên thẻ dự án (lug_project_list.js).
_STAGE_FALLBACK_NAMES = ("Chuẩn bị", "Thực hiện", "Nghiệm thu", "Đóng DA")


def _stage_name(stage, index):
    if (stage.name or "").strip():
        return stage.name.strip()
    if index <= len(_STAGE_FALLBACK_NAMES):
        return _STAGE_FALLBACK_NAMES[index - 1]
    return lug_stage_label(False, index)


class ProjectProjectListTabs(models.Model):
    _inherit = "project.project"

    @api.model
    def _lug_tab_projects(self):
        """Các dự án user hiện tại được thấy ở Danh sách dự án (không gồm Thùng rác)."""
        self._lug_perm().check("list", "view")
        scoped = self._lug_scoped("list")
        return scoped.search(scoped._lug_base_domain(), order="lug_stt, id")

    def _lug_tab_project_ref(self):
        self.ensure_one()
        return {
            "id": self.id,
            "code": self.lug_code or "—",
            "name": self._lug_project_title(),
            "date_start": self._lug_fmt_date(self.date_start),
            "date_end": self._lug_fmt_date(self.date),
            "store_name": self._lug_store_name(self),
            "timeleft": self._lug_project_timeleft_badge(self),
        }

    def _lug_sorted_stages(self):
        self.ensure_one()
        return self.stage_line_ids.sorted(lambda rec: (rec.sequence or 0, rec.id or 0))

    @api.model
    def _lug_people_row_timeleft(self, task, today):
        """Timeleft từng công việc (tab Công việc cá nhân).

        Còn > 3 ngày: xanh; còn 1–3 ngày: cam; đến hạn hôm nay / trễ: đỏ.
        Hoàn thành → dừng đếm, tính theo Ngày hoàn thành so với Deadline.
        """
        deadline = task.deadline
        if (task.state or "draft") == "done":
            done = task.date_done or today
            if deadline and done > deadline:
                return {"state": "done-late", "label": "Xong · trễ %s ngày" % (done - deadline).days}
            if deadline and done < deadline:
                return {"state": "done", "label": "Hoàn thành sớm %s ngày" % (deadline - done).days}
            if deadline:
                return {"state": "done", "label": "Hoàn thành đúng hạn"}
            return {"state": "done", "label": "Hoàn thành"}
        if not deadline:
            return {"state": "none", "label": "Chưa có deadline"}
        delta = (deadline - today).days
        if delta < 0:
            return {"state": "late", "label": "Trễ deadline %s ngày" % abs(delta)}
        if delta == 0:
            return {"state": "late", "label": "Đến deadline hôm nay"}
        if delta <= 3:
            return {"state": "soon", "label": "Còn %s ngày đến deadline" % delta}
        return {"state": "ok", "label": "Còn %s ngày" % delta}

    @api.model
    def _lug_tab_task(self, task, today):
        state = task.state or "draft"
        return {
            "id": task.id,
            "stt": task.stt or "",
            "name": task.name or "—",
            "date_start": self._lug_fmt_date(task.execution_date),
            "deadline": self._lug_fmt_date(task.deadline),
            "duration": task._lug_duration_text(),
            "deadline_auto": not task.lug_deadline_manual,
            "date_done": self._lug_fmt_date(task.date_done),
            "cost": task.cost or 0,
            "link": task.link or "",
            "work_name": task.lug_work_name or "",
            "link_url": (
                task.link if not task.link or "://" in task.link else "https://" + task.link.strip()
            ),
            "notes": task.notes or "",
            "notes_clean": task._lug_notes_clean(),
            "percent": task._lug_effective_percent(),
            "state": state,
            "state_label": self._LUG_TASK_STATE_LABELS.get(state, state),
            "timeleft": self._lug_task_timeleft_meta(task, today=today),
            "row_timeleft": self._lug_people_row_timeleft(task, today),
            "late": bool(state != "done" and task.deadline and task.deadline < today),
        }

    @api.model
    def get_lug_people_tasks(self):
        """Công việc giai đoạn của từng nhân sự liên quan tới dự án.

        Nhân sự thuộc dự án nhưng chưa được giao việc vẫn có mặt, với ``tasks`` rỗng.
        """
        projects = self._lug_tab_projects()
        today = fields.Date.context_today(self)
        people = {}
        is_admin = self.env.user.has_group("base.group_system")

        def person_of(user, project_ref):
            person = people.get(user.id)
            if not person:
                person = people[user.id] = dict(self._lug_user_chip(user), projects=[], tasks=[])
            if project_ref not in person["projects"]:
                person["projects"].append(project_ref)
            return person

        for project in projects:
            ref = project._lug_tab_project_ref()
            members = (
                (project.lug_pic_ids or project.lug_pic_id or project.user_id)
                | project.lug_pic_pool_ids
                | project.lug_staff_pool_ids
                | project.lug_assignee_ids
            )
            for user in members:
                person_of(user, ref)
            for index, stage in enumerate(project._lug_sorted_stages(), 1):
                stage_name = "%s. %s" % (lug_roman(index), _stage_name(stage, index))
                tone = self._LUG_PHASE_TONES[(index - 1) % len(self._LUG_PHASE_TONES)]
                for task in stage.task_ids.sorted(lambda rec: (rec.sequence or 0, rec.id or 0)):
                    payload = dict(
                        self._lug_tab_task(task, today),
                        project=ref,
                        stage=stage_name,
                        stage_tone=tone,
                        stage_index=index,
                    )
                    payload["can_edit"] = is_admin or bool(
                        self.env.user & (task.user_ids | task.supervisor_ids | task.staff_ids)
                    )
                    for user in task.user_ids | task.supervisor_ids | task.staff_ids:
                        roles = [
                            label
                            for label, users in (
                                ("Phụ trách", task.user_ids),
                                ("Giám sát", task.supervisor_ids),
                                ("Nhân sự", task.staff_ids),
                            )
                            if user in users
                        ]
                        person_of(user, ref)["tasks"].append(dict(payload, role=", ".join(roles)))

        # Chỉ Administrator xem công việc của mọi người; user khác chỉ thấy việc của chính mình.
        only_me = not self.env.user.has_group("base.group_system")
        if only_me:
            mine = people.get(self.env.uid)
            people = {self.env.uid: mine} if mine else {}
            own_ids = {p["id"] for p in (mine or {}).get("projects", [])}
            own_ids |= {t["project"]["id"] for t in (mine or {}).get("tasks", [])}
            projects = projects.filtered(lambda rec: rec.id in own_ids)
        return {
            "uid": self.env.uid,
            "only_me": only_me,
            "projects": [project._lug_tab_project_ref() for project in projects],
            "people": sorted(people.values(), key=lambda p: (not p["tasks"], p["name"].lower())),
        }

    # Các ô sửa trực tiếp trên tab Công việc cá nhân.
    _LUG_PEOPLE_EDITABLE = {
        "execution_date": "date",
        "deadline": "date",
        "date_done": "date",
        "state": "state",
        "link": "char",
        "lug_work_name": "char",
        "cost": "number",
        "notes": "char",
    }

    @api.model
    def lug_people_save_task(self, task_id, field, value):
        """Lưu 1 ô của công việc từ tab Công việc cá nhân; trả lại dữ liệu dòng mới."""
        kind = self._LUG_PEOPLE_EDITABLE.get(field)
        if not kind:
            raise UserError("Không được sửa trường này.")
        task = self.env["project.stage.task"].browse(int(task_id)).exists()
        if not task:
            raise UserError("Công việc không còn tồn tại.")
        is_admin = self.env.user.has_group("base.group_system")
        if not is_admin and not (self.env.user & (task.user_ids | task.supervisor_ids | task.staff_ids)):
            raise AccessError("Bạn chỉ được sửa công việc của chính mình.")
        if kind == "date":
            text = (value or "").strip()
            if not text:
                value = False
            else:
                try:
                    value = datetime.strptime(text, "%d/%m/%Y").date()
                except ValueError:
                    raise UserError("Ngày không hợp lệ, nhập theo dạng dd/mm/yyyy.") from None
        elif kind == "number":
            digits = "".join(ch for ch in str(value or "") if ch.isdigit())
            value = float(digits) if digits else 0.0
        elif kind == "percent":
            digits = "".join(ch for ch in str(value or "") if ch.isdigit())
            value = max(0, min(100, int(digits))) if digits else 0
            if task.state != "in_progress":
                raise UserError("Chỉ nhập % hoàn thành khi công việc đang làm.")
            if value < 1:
                raise UserError("Công việc đang làm: nhập % từ 1 đến 99 (100% = Hoàn thành).")
        elif kind == "state":
            if value not in ("draft", "in_progress", "done"):
                raise UserError("Trạng thái không hợp lệ.")
        else:
            value = (value or "").strip() or False
        vals = {field: value}
        if field == "notes":
            # Ghi chú hiển thị bỏ dòng "Thời gian: N-x" → giữ mốc đó ở trường Thời gian để Deadline vẫn tự tính.
            duration = task._lug_duration_text()
            if duration and not (task.lug_duration or "").strip():
                vals["lug_duration"] = duration
        task.sudo().write(vals)
        today = fields.Date.context_today(self)
        return self._lug_tab_task(task.sudo(), today)

    @api.model
    def get_lug_project_flow(self, project_id=False):
        """Sơ đồ quy trình của 1 dự án (mặc định: dự án đầu danh sách)."""
        projects = self._lug_tab_projects()
        project = projects.filtered(lambda rec: rec.id == int(project_id or 0)) or projects[:1]
        result = {
            "projects": [rec._lug_tab_project_ref() for rec in projects],
            "flow": False,
        }
        if not project:
            return result

        today = fields.Date.context_today(self)
        stages = []
        current_found = False
        for index, stage in enumerate(project._lug_sorted_stages(), 1):
            tasks = stage.task_ids.sorted(lambda rec: (rec.sequence or 0, rec.id or 0))
            done = len(tasks.filtered(lambda rec: rec.state == "done"))
            if not tasks:
                state = "empty"
            elif done == len(tasks):
                state = "done"
            elif not current_found or any(task.state != "draft" for task in tasks):
                state = "active"
                current_found = True
            else:
                state = "todo"
            stages.append({
                "id": stage.id,
                "index": lug_roman(index),
                "name": _stage_name(stage, index),
                "state": state,
                "done": done,
                "total": len(tasks),
                "tasks": [
                    dict(
                        self._lug_tab_task(task, today),
                        users=[self._lug_user_chip(user) for user in task.user_ids],
                    )
                    for task in tasks
                ],
            })
        workflow = project.lug_workflow_state or "todo"
        result["flow"] = dict(
            project._lug_tab_project_ref(),
            date_start=self._lug_fmt_date(project.date_start),
            deadline=self._lug_fmt_date(project.lug_deadline or project.date),
            finished=workflow == "done",
            status=workflow,
            status_label=self._LUG_WF_LABELS.get(workflow, workflow),
            progress_pct=project.lug_progress_pct or 0,
            stages=stages,
        )
        return result
