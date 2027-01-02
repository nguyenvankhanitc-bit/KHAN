# -*- coding: utf-8 -*-
"""Dữ liệu cho 2 tab phụ của «Danh sách dự án»: Công việc cá nhân và Sơ đồ quy trình."""

from datetime import datetime, timedelta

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
            "cost_kind": task.lug_cost_kind or False,
            # Hình ảnh (nhiều hình): ảnh nhỏ trong bảng, bấm mở ảnh gốc.
            **task._lug_image_urls(),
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
            "violations": task._lug_violation_refs(),
            "late": bool(state != "done" and task.deadline and task.deadline < today),
            "result_update": (
                "%s · %s" % (
                    fields.Datetime.context_timestamp(task, task.lug_result_update_date).strftime("%d/%m/%Y %H:%M"),
                    task.lug_result_update_uid.name or "",
                )
                if task.lug_result_update_date else ""
            ),
        }

    @api.model
    def _lug_people_row(self, task, today, ref, stage_name, tone, index, done_free, can_set_image):
        """1 dòng của bảng Công việc cá nhân (dùng chung cho popup «Công việc chi tiết»)."""
        payload = dict(
            self._lug_tab_task(task, today),
            project=ref,
            stage=stage_name,
            stage_tone=tone,
            stage_index=index,
        )
        # Chỉ Người phụ trách của công việc (chưa bấm Lưu lần nào) hoặc quản lý mới sửa được.
        payload["can_edit"] = task._lug_member_can_edit(done_free)
        payload["saved_lock"] = bool(task.sudo().lug_saved_lock)
        # Đến / quá deadline: nhân sự thường chỉ cập nhật kết quả (tên, ngày bị khóa).
        payload["plan_locked"] = task._lug_plan_locked(today, done_free)
        # Nút «Sửa»: Người phụ trách mở lại việc đã Hoàn thành / đã Lưu khi hôm nay còn trước deadline.
        payload["can_reopen"] = task._lug_can_reopen_member(today, done_free)
        payload["done_free"] = done_free
        # Hình ảnh: chỉ người có tên trong công việc (hoặc quản lý) mới thêm / xóa.
        payload["can_image"] = task._lug_image_editable(can_set_image, done_free)
        return payload

    @api.model
    def get_lug_task_row(self, task_id):
        """Popup «Công việc chi tiết»: 1 dòng giống bảng Công việc cá nhân."""
        task = self.env["project.stage.task"].browse(int(task_id)).exists()
        if not task:
            raise UserError("Công việc không còn tồn tại.")
        task.check_access("read")
        Task = self.env["project.stage.task"]
        today = Task._lug_today()
        done_free = bool(self.env.su or self.env["lug.project.app.perm"]._is_full())
        can_set_image = Task._lug_can_set_image()
        project = task.sudo().project_id
        ref = project._lug_tab_project_ref() if project else {"id": 0, "code": "", "name": ""}
        stage = task.sudo().stage_id
        stage_name, tone, index = "", self._LUG_PHASE_TONES[0], 0
        if project and stage:
            stages = list(project._lug_sorted_stages())
            if stage in stages:
                index = stages.index(stage) + 1
                stage_name = "%s. %s" % (lug_roman(index), _stage_name(stage, index))
                tone = self._LUG_PHASE_TONES[(index - 1) % len(self._LUG_PHASE_TONES)]
        row = self._lug_people_row(task, today, ref, stage_name, tone, index, done_free, can_set_image)
        return {"row": row, "project": ref, "stage": stage_name, "full": done_free}

    @api.model
    def get_lug_people_tasks(self):
        """Công việc giai đoạn của từng nhân sự liên quan tới dự án.

        Nhân sự thuộc dự án nhưng chưa được giao việc vẫn có mặt, với ``tasks`` rỗng.
        """
        self._lug_perm().check("people_tab", "view")
        projects = self._lug_tab_projects()
        today = self.env["project.stage.task"]._lug_today()
        people = {}
        is_admin = self.env.user.has_group("base.group_system")
        # Quy tắc Lưu: chỉ Administrator / Quản lý dự án hoặc user được phân quyền Sửa.
        can_edit = self.env["lug.project.app.perm"].can_edit_project("people_tab")
        # Quản lý (Administrator / Quản lý dự án) vẫn sửa được hình khi công việc đã Hoàn thành.
        done_free = bool(self.env.su or self.env["lug.project.app.perm"]._is_full())
        can_set_image = self.env["project.stage.task"]._lug_can_set_image()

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
                    payload = self._lug_people_row(
                        task, today, ref, stage_name, tone, index, done_free, can_set_image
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
        "lug_image": "image",
    }

    @api.model
    def lug_people_save_task(self, task_id, field, value, reopen=False):
        """Lưu 1 ô của công việc từ tab Công việc cá nhân; trả lại dữ liệu dòng mới.

        ``reopen``: dòng đã bấm «Sửa» → Người phụ trách sửa được việc đã Hoàn thành / đã Lưu,
        chỉ khi hôm nay còn trước deadline (kiểm tra lại tại máy chủ)."""
        kind = self._LUG_PEOPLE_EDITABLE.get(field)
        if not kind:
            raise UserError("Không được sửa trường này.")
        task = self.env["project.stage.task"].browse(int(task_id)).exists()
        if not task:
            raise UserError("Công việc không còn tồn tại.")
        reopen_ok = bool(reopen) and task._lug_can_reopen_member()
        if reopen and not reopen_ok and task._lug_is_task_member() and not task._lug_member_can_edit():
            raise UserError(
                "Công việc «%s» đã đến / quá deadline nên không sửa lại được. Liên hệ Quản lý dự án."
                % (task.name or "")
            )
        if not reopen_ok and not task._lug_member_can_edit():
            if task.sudo().lug_saved_lock and task._lug_is_task_member():
                raise AccessError(
                    "Công việc «%s» đã được Lưu nên bị khóa.."
                    % (task.name or "")
                )
            raise AccessError("Bạn không phải Người phụ trách công việc «%s» nên không sửa được." % (task.name or ""))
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
        elif kind == "image":
            if not reopen_ok:
                task._lug_check_image_done_lock()
            # base64 (không có tiền tố data:...) hoặc False = xóa hình.
            if value:
                value = str(value)
                if "," in value[:100] and value.startswith("data:"):
                    value = value.split(",", 1)[1]
                if len(value) > 14 * 1024 * 1024:  # ~10 MB ảnh gốc
                    raise UserError("Hình ảnh quá lớn (tối đa 10 MB).")
            else:
                value = False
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
        if not reopen_ok:
            task._lug_check_done_lock(vals)
        # Khóa theo deadline: máy chủ ghi bằng sudo nên phải kiểm tra tại đây.
        task._lug_check_plan_lock(vals)
        if task.deadline and task._lug_today() >= task.deadline:
            # Cập nhật kết quả khi đã đến / quá deadline → ghi lại thời điểm và người cập nhật.
            vals.update(lug_result_update_date=fields.Datetime.now(), lug_result_update_uid=self.env.uid)
        task.sudo().write(vals)
        today = task._lug_today()
        return self._lug_tab_task(task.sudo(), today)

    @api.model
    def lug_people_lock_tasks(self, task_ids=None):
        """Bấm Lưu ở tab Công việc cá nhân → khóa các công việc vừa lưu (Người phụ trách không sửa lại được)."""
        ids = [int(i) for i in (task_ids or []) if i]
        tasks = self.env["project.stage.task"].browse(ids).exists()
        tasks.filtered(lambda t: t._lug_is_task_member())._lug_lock_after_save()
        return True

    @api.model
    def get_lug_project_flow(self, project_id=False):
        """Sơ đồ quy trình của 1 dự án (mặc định: dự án đầu danh sách)."""
        self._lug_perm().check("flow_tab", "view")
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

    # ------------------------------------------------------------------
    # Gantt dạng bảng ma trận: Hạng mục (giai đoạn) / Công việc / Ngày
    # ------------------------------------------------------------------
    @api.model
    def _lug_gantt_status(self, task, today):
        """4 trạng thái hiển thị: done / late / in_progress / draft.

        Trễ hạn = chưa Hoàn thành và deadline < hôm nay (cùng quy tắc với nút lọc
        "Trễ hạn", Timeleft và sơ đồ quy trình). Việc đã xong luôn là "done".
        """
        state = task.state or "draft"
        if state == "done":
            return "done"
        if task.deadline and task.deadline < today:
            return "late"
        return "in_progress" if state == "in_progress" else "draft"

    def _lug_is_member(self, user):
        """User được phân công trong dự án: Trưởng dự án / Người phụ trách / Nhân sự dự án,
        hoặc Phụ trách / Giám sát / Nhân sự của ít nhất 1 công việc giai đoạn."""
        self.ensure_one()
        project = self.sudo()
        members = (
            project.user_id
            | project.lug_pic_id
            | project.lug_pic_ids
            | project.lug_pic_pool_ids
            | project.lug_staff_pool_ids
            | project.lug_assignee_ids
        )
        if user in members:
            return True
        tasks = project.stage_line_ids.task_ids
        return bool(user & (tasks.user_ids | tasks.supervisor_ids | tasks.staff_ids))

    @api.model
    def get_lug_gantt_matrix(self, project_id=0):
        """Dữ liệu Gantt ma trận cho 1 dự án (hoặc tất cả dự án xem được nếu project_id = 0).
        Quy tắc: xem được khi có quyền Xem «Gantt Chart» trong ma trận phân quyền (Administrator / Quản lý dự án luôn được)."""
        today = fields.Date.context_today(self)
        self._lug_perm().check("gantt", "view")
        scoped = self._lug_scoped("gantt")
        projects = scoped.search(scoped._lug_base_domain(), order="lug_stt, id")
        pid = int(project_id or 0)
        if pid:
            projects = projects.filtered(lambda rec: rec.id == pid)
        projects = projects[:50]
        labels = {
            "done": "Hoàn thành",
            "late": "Trễ hạn",
            "in_progress": "Đang làm",
            "draft": "Chưa làm",
        }
        win_days = [today]
        out = []
        for project in projects:
            proj_start = project.date_start
            stages = []
            for index, stage in enumerate(project._lug_sorted_stages(), 1):
                tasks = stage.task_ids.sorted(lambda rec: (rec.sequence or 0, rec.id or 0))
                rows = []
                for task in tasks:
                    start = task.execution_date or task.deadline or proj_start
                    end = task.deadline or start
                    if start and end and end < start:
                        start, end = end, start
                    if start:
                        win_days += [start, end]
                    status = self._lug_gantt_status(task, today)
                    rows.append({
                        "id": task.id,
                        "stt": task.stt or "",
                        "name": task.name or "—",
                        "users": ", ".join(task.user_ids.mapped("name")) or "—",
                        "start": fields.Date.to_string(start) if start else False,
                        "end": fields.Date.to_string(end) if end else False,
                        "start_label": self._lug_fmt_date(start) if start else "",
                        "end_label": self._lug_fmt_date(end) if end else "",
                        "status": status,
                        "status_label": labels[status],
                    })
                done = sum(1 for row in rows if row["status"] == "done")
                stages.append({
                    "id": stage.id,
                    "label": "%s. %s" % (lug_roman(index), _stage_name(stage, index)),
                    "roman": lug_roman(index),
                    "name": _stage_name(stage, index),
                    "done": done,
                    "total": len(rows),
                    "pct": round(done * 100.0 / len(rows)) if rows else 0,
                    "late": sum(1 for row in rows if row["status"] == "late"),
                    "tasks": rows,
                })
            for day in (project.date_start, project.lug_deadline or project.date):
                if day:
                    win_days.append(day)
            out.append(dict(project._lug_tab_project_ref(), stages=stages))
        start = min(win_days) - timedelta(days=2)
        end = max(win_days) + timedelta(days=2)
        # Giới hạn khung lịch ~6 tháng để bảng không quá nặng.
        if (end - start).days > 186:
            end = start + timedelta(days=186)
        return {
            "today": fields.Date.to_string(today),
            "start": fields.Date.to_string(start),
            "end": fields.Date.to_string(end),
            "projects": out,
        }

    @api.model
    def export_lug_gantt_matrix_xlsx(self, project_id=0):
        """Xuất Gantt ma trận ra Excel.

        Mỗi dự án 1 sheet: khối tiêu đề 4 khung (Nhân sự / Kế hoạch & thời gian / Chi phí & hiệu quả /
        Tiến độ — giống popup dự án) + bảng giai đoạn / công việc / ngày với chữ "x" màu theo trạng thái.
        """
        self._lug_perm().check("gantt", "export")
        import base64
        import io

        try:
            import xlsxwriter
        except ImportError as exc:
            raise UserError("Thiếu thư viện xlsxwriter. Cài đặt: pip install xlsxwriter") from exc

        pid = int(project_id or 0)
        if pid:
            datasets = [self.get_lug_gantt_matrix(pid)]
        else:
            datasets = [self.get_lug_gantt_matrix(ref["id"]) for ref in self.get_lug_gantt_matrix(0)["projects"]]
        datasets = [data for data in datasets if data["projects"]]
        if not datasets:
            raise UserError("Không có dữ liệu để xuất.")

        buffer = io.BytesIO()
        wb = xlsxwriter.Workbook(buffer, {"in_memory": True})
        cache = {}

        def fmt(**extra):
            props = {"font_name": "Arial", "font_size": 10, "valign": "vcenter"}
            props.update(extra)
            key = tuple(sorted(props.items()))
            if key not in cache:
                cache[key] = wb.add_format(props)
            return cache[key]

        used_names = set()
        for data in datasets:
            project = data["projects"][0]
            name = "".join(ch for ch in (project.get("code") or project["name"]) if ch not in "[]:*?/\\")[:31] or "Du an"
            base_name, n = name, 2
            while name.lower() in used_names:
                name = ("%s (%s)" % (base_name[:26], n)); n += 1
            used_names.add(name.lower())
            self._lug_gantt_xlsx_sheet(wb, wb.add_worksheet(name), fmt, data)
        wb.close()
        if pid:
            slug = datasets[0]["projects"][0].get("code") or "du_an"
        else:
            slug = "tat_ca_du_an"
        slug = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in slug)
        today = fields.Date.context_today(self)
        return {
            "filename": "gantt_%s_%s.xlsx" % (slug, today.strftime("%Y%m%d")),
            "file_base64": base64.b64encode(buffer.getvalue()).decode(),
        }

    @api.model
    def _lug_gantt_xlsx_sheet(self, wb, ws, fmt, data):
        """Vẽ 1 sheet: khối tiêu đề dự án + bảng Gantt ma trận."""
        project = data["projects"][0]
        rec = self.browse(project["id"])
        row_info = self._lug_serialize_project_row(rec)
        fin = row_info.get("finance") or {}
        start = fields.Date.from_string(data["start"])
        end = fields.Date.from_string(data["end"])
        today = fields.Date.from_string(data["today"])
        days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
        weekdays = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"]
        colors = {
            "done": ("#16A34A", "#F0FDF4", "#DCFCE7"),
            "in_progress": ("#EAB308", "#FEFCE8", "#FEF9C3"),
            "draft": ("#6B7280", "#F9FAFB", "#F3F4F6"),
            "late": ("#DC2626", "#FEF2F2", "#FEE2E2"),
        }
        line = "#CBD5E1"

        def money(value):
            return ("{:,.0f}".format(value or 0)).replace(",", ".") + " đ"

        def day_bg(day, default=None):
            if day == today:
                return "#FEF9C3"
            if day.weekday() >= 5:
                return "#F1F5F9"
            return default

        # ---------- Tiêu đề ----------
        ws.write(0, 0, "GANTT CHART — [%s] %s" % (project.get("code") or "", project["name"]),
                 fmt(bold=True, font_size=14, font_color="#4C1D95"))
        ws.write(1, 0, "Xuất ngày %s · Khung lịch %s – %s" % (
            today.strftime("%d/%m/%Y"), start.strftime("%d/%m/%Y"), end.strftime("%d/%m/%Y")),
            fmt(font_size=9, font_color="#64748B"))

        # ---------- Khối 4 khung (giống popup dự án) ----------
        top = 3
        stages = project["stages"]
        stage_rows = max(1, (len(stages) + 1) // 2)
        body_rows = max(5, 1 + stage_rows)
        bottom = top + body_rows  # dòng cuối của khung

        def box(c1, c2, title, title_color, title_bg, lines, split=None):
            """Khung có viền đậm bên ngoài. lines: [(nhãn, giá trị, {format giá trị})] hoặc [(văn bản, None, {...})]."""
            def edge(r, cs, ce, **props):
                props.setdefault("border_color", line)
                props.update({
                    "top": 2 if r == top else 1,
                    "bottom": 2 if r == bottom else 1,
                    "left": 2 if cs == c1 else 1,
                    "right": 2 if ce == c2 else 1,
                })
                return fmt(**props)

            def put(r, cs, ce, value, f):
                if ce > cs:
                    ws.merge_range(r, cs, r, ce, value, f)
                elif value in (None, ""):
                    ws.write_blank(r, cs, None, f)
                else:
                    ws.write(r, cs, value, f)

            put(top, c1, c2, title, edge(top, c1, c2, bold=True, font_color=title_color, bg_color=title_bg))
            for i in range(body_rows):
                r = top + 1 + i
                item = lines[i] if i < len(lines) else None
                if split and item and item[1] is not None:
                    put(r, c1, split, item[0], edge(r, c1, split, font_color="#64748B"))
                    put(r, split + 1, c2, item[1], edge(r, split + 1, c2, **dict({"bold": True, "align": "right"}, **item[2])))
                elif item:
                    put(r, c1, c2, item[0], edge(r, c1, c2, **item[2]))
                else:
                    put(r, c1, c2, "", edge(r, c1, c2))

        # Khung 1: NHÂN SỰ (cột A, nhãn + giá trị trong 1 ô)
        people = [
            ("Cửa hàng: %s" % (row_info.get("store_name") or "—"), None, {"bold": True}),
            ("Trưởng dự án: %s" % (row_info.get("leader_names") or "—"), None, {"bold": True}),
            ("Độ ưu tiên: %s" % ("Gấp" if row_info.get("urgent") else "Bình thường"), None,
             {"bold": True, "font_color": "#DC2626" if row_info.get("urgent") else "#0F172A"}),
        ]
        box(0, 0, "NHÂN SỰ", "#6D28D9", "#F5F3FF", people)

        # Khung 2: KẾ HOẠCH & THỜI GIAN (B = nhãn, C = giá trị)
        timeleft = (row_info.get("project_timeleft") or {}).get("label") or "—"
        contracts = ", ".join(f.get("name") or "" for f in (row_info.get("contract_files") or [])) or "—"
        plan = [
            ("Ngày tạo", row_info.get("created") or "—", {}),
            ("Ngày bắt đầu", row_info.get("date_start") or "—", {"font_color": "#0369A1"}),
            ("Ngày kết thúc", row_info.get("date_end") or "—", {"font_color": "#B45309"}),
            ("Timeleft", timeleft, {"font_color": "#15803D", "bg_color": "#DCFCE7"}),
            ("File hợp đồng", contracts, {"bold": False}),
        ]
        box(1, 2, "KẾ HOẠCH & THỜI GIAN", "#1D4ED8", "#EFF6FF", plan, split=1)

        # Khung 3 + 4 nằm trên các cột ngày (thêm cột trống nếu lịch ngắn)
        c3a, c3b, c3s = 3, 18, 11          # Chi phí: nhãn D..L, giá trị M..S
        c4a = 20                           # Tiến độ: từ cột U
        half = 12                          # mỗi nửa (2 cột giai đoạn) rộng 12 cột
        c4b = c4a + half * 2 - 1
        revenue = fin.get("revenue") or 0
        profit = fin.get("profit_amount")
        finance = [
            ("Tổng chi phí", money(fin.get("cost")), {}),
            ("Target phải đạt", money(fin.get("target")), {}),
            ("Doanh thu thực tế", money(revenue) if revenue else "—", {}),
            ("Lợi nhuận", ("%s%s" % ("+" if profit >= 0 else "", money(profit))) if profit is not None else "—",
             {"font_color": "#15803D" if (profit or 0) >= 0 else "#DC2626"}),
            ("Biên lợi nhuận", ("%s%%" % fin.get("profit_margin", 0)) if revenue else "—",
             {"font_color": "#15803D" if (profit or 0) >= 0 else "#DC2626"}),
        ]
        box(c3a, c3b, "CHI PHÍ & HIỆU QUẢ", "#0F172A", "#F8FAFC", finance, split=c3s)

        # Khung 4: TIẾN ĐỘ — dòng % + danh sách giai đoạn chia 2 cột
        def stage_text(stage):
            if stage["total"] and stage["done"] == stage["total"]:
                mark, color = "✓", "#15803D"
            elif stage["done"] or any(t["status"] in ("in_progress",) for t in stage["tasks"]):
                mark, color = "▶", "#C2410C"
            elif not stage["total"]:
                mark, color = "○", "#94A3B8"
            else:
                mark, color = "○", "#334155"
            return "%s GĐ %s: %s   %s/%s" % (mark, stage["roman"], stage["name"], stage["done"], stage["total"]), color

        def edge4(r, cs, ce, **props):
            props.setdefault("border_color", line)
            props.update({
                "top": 2 if r == top else 1,
                "bottom": 2 if r == bottom else 1,
                "left": 2 if cs == c4a else 1,
                "right": 2 if ce == c4b else 1,
            })
            return fmt(**props)

        ws.merge_range(top, c4a, top, c4b, "TIẾN ĐỘ THỰC HIỆN DỰ ÁN (%s%%) · %s GIAI ĐOẠN" % (
            row_info.get("progress_pct") or 0, len(stages)),
            edge4(top, c4a, c4b, bold=True, font_color="#0F172A", bg_color="#FFF7ED"))
        pct = row_info.get("progress_pct") or 0
        ws.merge_range(top + 1, c4a, top + 1, c4b, "Hoàn thành %s%% · %s/%s công việc" % (
            pct, sum(st["done"] for st in stages), sum(st["total"] for st in stages)),
            edge4(top + 1, c4a, c4b, bold=True, font_color="#C2410C"))
        for i in range(body_rows - 1):
            r = top + 2 + i
            for side in (0, 1):
                idx = i * 2 + side
                cs = c4a + side * half
                ce = cs + half - 1
                if idx < len(stages):
                    text, color = stage_text(stages[idx])
                    ws.merge_range(r, cs, r, ce, text, edge4(r, cs, ce, font_color=color, font_size=9))
                else:
                    ws.merge_range(r, cs, r, ce, "", edge4(r, cs, ce))

        # ---------- Chú thích + bảng Gantt ----------
        legend_row = bottom + 2
        col = 0
        for key, label in (("done", "Hoàn thành"), ("in_progress", "Đang làm"), ("draft", "Chưa làm"), ("late", "Trễ hạn")):
            ws.write_rich_string(legend_row, col, fmt(bold=True, font_color=colors[key][0]), "x ", fmt(), label)
            col += 1

        hr1, hr2 = legend_row + 2, legend_row + 3
        cellf = {"border": 1, "border_color": "#E2E8F0"}
        ws.merge_range(hr1, 0, hr2, 0, "Hạng mục / Công việc", fmt(bold=True, bg_color="#F8FAFC", **cellf))
        ws.merge_range(hr1, 1, hr2, 1, "Người phụ trách", fmt(bold=True, bg_color="#F8FAFC", **cellf))
        ws.merge_range(hr1, 2, hr2, 2, "Trạng thái", fmt(bold=True, bg_color="#F8FAFC", align="center", **cellf))
        month_start = 0
        for i, day in enumerate(days):
            if i == len(days) - 1 or days[i + 1].month != day.month:
                label = "Tháng %02d/%s" % (day.month, day.year)
                f = fmt(bold=True, bg_color="#EEF2FF", font_color="#3730A3", align="center", **cellf)
                if i > month_start:
                    ws.merge_range(hr1, 3 + month_start, hr1, 3 + i, label, f)
                else:
                    ws.write(hr1, 3 + i, label, f)
                month_start = i + 1
            ws.write(hr2, 3 + i, "%s\n%s" % (day.day, "HN" if day == today else weekdays[day.weekday()]),
                     fmt(bold=True, align="center", text_wrap=True, font_size=9,
                         bg_color=day_bg(day, "#F8FAFC"),
                         font_color="#DC2626" if day.weekday() == 6 else "#334155", **cellf))
        ws.set_row(hr2, 28)

        row = hr2 + 1
        for stage in stages:
            f = fmt(bold=True, bg_color="#F5F3FF", font_color="#4C1D95", **cellf)
            late = (" · %s trễ" % stage["late"]) if stage["late"] else ""
            ws.write(row, 0, "%s  (%s/%s%s)" % (stage["label"], stage["done"], stage["total"], late), f)
            ws.write(row, 1, "%s công việc" % stage["total"], f)
            pct_txt = "—" if not stage["total"] else ("Xong" if stage["done"] == stage["total"] else "%s%%" % stage["pct"])
            ws.write(row, 2, pct_txt, fmt(bold=True, bg_color="#F5F3FF", font_color="#4C1D95", align="center", **cellf))
            for i, day in enumerate(days):
                ws.write_blank(row, 3 + i, None, fmt(bg_color=day_bg(day, "#F5F3FF"), **cellf))
            row += 1
            for task in stage["tasks"]:
                status = task["status"]
                ink, soft, badge = colors[status]
                ws.write(row, 0, "    %s %s" % (task["stt"], task["name"]), fmt(**cellf))
                ws.write(row, 1, task["users"], fmt(font_color="#475569", **cellf))
                ws.write(row, 2, task["status_label"], fmt(bold=True, align="center", font_color=ink, bg_color=badge, **cellf))
                t_start = fields.Date.from_string(task["start"]) if task["start"] else None
                t_end = fields.Date.from_string(task["end"]) if task["end"] else None
                for i, day in enumerate(days):
                    if t_start and t_start <= day <= t_end:
                        ws.write(row, 3 + i, "x", fmt(bold=True, align="center", font_color=ink,
                                                      bg_color="#FEF9C3" if day == today else soft, **cellf))
                    else:
                        bg = day_bg(day)
                        ws.write_blank(row, 3 + i, None, fmt(bg_color=bg, **cellf) if bg else fmt(**cellf))
                row += 1

        ws.set_column(0, 0, 52)
        ws.set_column(1, 1, 30)
        ws.set_column(2, 2, 14)
        ws.set_column(3, max(2 + len(days), c4b), 4.6)
        for r in range(top + 1, bottom + 1):
            ws.set_row(r, 18)
        ws.freeze_panes(hr2 + 1, 3)
        ws.set_landscape()
        ws.fit_to_pages(1, 0)
