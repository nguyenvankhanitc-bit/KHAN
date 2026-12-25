# -*- coding: utf-8 -*-
"""Dữ liệu cho 2 tab phụ của «Danh sách dự án»: Công việc cá nhân và Sơ đồ quy trình."""

from odoo import api, fields, models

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
        return {"id": self.id, "code": self.lug_code or "—", "name": self._lug_project_title()}

    def _lug_sorted_stages(self):
        self.ensure_one()
        return self.stage_line_ids.sorted(lambda rec: (rec.sequence or 0, rec.id or 0))

    @api.model
    def _lug_tab_task(self, task, today):
        state = task.state or "draft"
        return {
            "id": task.id,
            "stt": task.stt or "",
            "name": task.name or "—",
            "date_start": self._lug_fmt_date(task.execution_date),
            "deadline": self._lug_fmt_date(task.deadline),
            "state": state,
            "state_label": self._LUG_TASK_STATE_LABELS.get(state, state),
            "timeleft": self._lug_task_timeleft_meta(task, today=today),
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

        return {
            "uid": self.env.uid,
            "projects": [project._lug_tab_project_ref() for project in projects],
            "people": sorted(people.values(), key=lambda p: (not p["tasks"], p["name"].lower())),
        }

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
            status_label=self._LUG_WF_LABELS.get(workflow, workflow),
            progress_pct=project.lug_progress_pct or 0,
            stages=stages,
        )
        return result
