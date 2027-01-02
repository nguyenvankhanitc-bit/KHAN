# -*- coding: utf-8 -*-

import logging
import re
import unicodedata
from datetime import date, timedelta
from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


def _lug_plain(text):
    """Chữ thường, bỏ dấu tiếng Việt, gộp khoảng trắng — để nhận diện tên công việc."""
    text = (text or "").replace("đ", "d").replace("Đ", "D")
    text = unicodedata.normalize("NFD", text)
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return " ".join(text.lower().split())

_logger = logging.getLogger(__name__)

# Dòng ký tên cuối tin Zalo (thay cho «QLCV Odoo» mặc định của daily.task.zalo).
ZALO_FOOTER = "\n— Quản lý dự án Odoo"


class ProjectStageTask(models.Model):
    _name = "project.stage.task"
    _description = "Công việc chi tiết theo giai đoạn"
    _order = "sequence, id"

    daily_task_ids = fields.One2many(
        "daily.task",
        "lug_origin_stage_task_id",
        string="Công việc hàng ngày liên kết",
    )

    stage_id = fields.Many2one(
        "project.stage.line",
        string="Giai đoạn",
        required=True,
        ondelete="cascade",
        index=True,
    )
    project_id = fields.Many2one(
        "project.project",
        related="stage_id.project_id",
        store=True,
        index=True,
        readonly=True,
    )
    sequence = fields.Integer(default=10, index=True)
    stt = fields.Char(
        string="STT",
        compute="_compute_stt",
        store=False,
    )
    name = fields.Char(string="Tên công việc giai đoạn", required=True)
    partner_name = fields.Char(string="Đối tác")
    user_ids = fields.Many2many(
        "res.users",
        "project_stage_task_user_rel",
        "task_id",
        "user_id",
        string="Người phụ trách",
        domain="[('share', '=', False)]",
    )
    supervisor_ids = fields.Many2many(
        "res.users",
        "project_stage_task_supervisor_rel",
        "task_id",
        "user_id",
        string="Người giám sát",
        domain="[('share', '=', False)]",
    )
    staff_ids = fields.Many2many(
        "res.users",
        "project_stage_task_staff_rel",
        "task_id",
        "user_id",
        string="Nhân sự",
        domain="[('share', '=', False)]",
    )
    user_display = fields.Char(
        string="Người phụ trách (hiển thị)",
        compute="_compute_assignee_display",
    )
    supervisor_display = fields.Char(
        string="Người giám sát (hiển thị)",
        compute="_compute_assignee_display",
    )
    execution_date = fields.Date(string="Ngày thực hiện", default=fields.Date.context_today)
    deadline = fields.Date(string="Ngày hết hạn")
    lug_notified_deadline = fields.Date(
        string="Deadline đã thông báo",
        copy=False,
        index=True,
    )
    state = fields.Selection(
        [
            ("draft", "Chưa bắt đầu"),
            ("in_progress", "Đang làm"),
            ("done", "Hoàn thành"),
        ],
        string="Trạng thái",
        default="draft",
        required=True,
        index=True,
    )
    timeleft = fields.Char(
        string="Timeleft",
        compute="_compute_timeleft",
    )
    notes = fields.Text(string="Ghi chú")
    cost = fields.Float(string="Chi phí", default=0.0, digits=(16, 0))
    # Công việc «Chi phí mặt bằng» / «Chi phí dịch vụ» (mẫu Công việc dự án Event) → dòng tương ứng
    # trong bảng Chi tiết chi phí; các công việc còn lại cộng vào Chi phí Marketing.
    lug_cost_kind = fields.Selection(
        [("premises", "Chi phí mặt bằng"), ("service", "Chi phí dịch vụ")],
        string="Khoản chi phí", compute="_compute_lug_cost_kind", store=True,
    )
    lug_image = fields.Image(string="Hình ảnh", max_width=1024, max_height=1024, attachment=True, copy=False)
    # Thêm nhiều hình: ảnh cũ ở lug_image vẫn hiện đầu tiên.
    lug_image_ids = fields.One2many("lug.stage.task.image", "task_id", string="Hình ảnh thêm", copy=False)
    lug_violation_ids = fields.One2many(
        "project.deadline.violation", "task_id", string="Biên bản vi phạm deadline", copy=False
    )
    date_done = fields.Date(
        string="Ngày hoàn thành",
        copy=False,
        help="Tự điền ngày hôm nay khi công việc chuyển sang Hoàn thành (có thể sửa tay).",
    )
    link = fields.Char(string="Link", help="Đường dẫn tài liệu / kết quả công việc")
    lug_duration = fields.Char(
        string="Thời gian",
        help="Mốc so với ngày bắt đầu dự án N, vd: N-7, N, N+1, N out +1, Mỗi ngày. "
        "Deadline tự tính = Ngày bắt đầu dự án ± số ngày (N out = Ngày kết thúc dự án).",
    )
    lug_store_accountant = fields.Boolean(
        string="Giao kế toán cửa hàng",
        copy=False,
        help="Người phụ trách tự lấy theo Kế toán của cửa hàng gắn với dự án.",
    )
    lug_intem_duration = fields.Boolean(
        string="Định biên theo in tem",
        copy=False,
        help="Định biên tự lấy từ Công việc in tem theo Miền của cửa hàng gắn với dự án.",
    )
    # Popup "Công việc chi tiết": user hiện tại có được sửa công việc này không.
    lug_popup_can_edit = fields.Boolean(compute="_compute_lug_popup_can_edit")
    # Công việc đã Hoàn thành chỉ Administrator / Quản lý dự án mới mở lại & sửa được.
    lug_can_reopen = fields.Boolean(compute="_compute_lug_can_reopen")
    # Khóa theo deadline: từ ngày đến hạn, nhân sự thường không sửa thông tin kế hoạch (tên, ngày, deadline).
    lug_plan_locked = fields.Boolean(compute="_compute_lug_plan_locked")
    lug_result_update_date = fields.Datetime(string="Cập nhật kết quả lúc", readonly=True, copy=False)
    lug_result_update_uid = fields.Many2one("res.users", string="Người cập nhật kết quả", readonly=True, copy=False)

    # Trường kế hoạch bị khóa khi hôm nay >= deadline (trừ Administrator / Quản lý dự án).
    # Tên công việc / Ngày bắt đầu vẫn nhập được — khóa sau khi bấm Lưu (lug_saved_lock).
    _LUG_PLAN_FIELDS = ("name", "lug_duration", "deadline")

    @api.model
    def _lug_today(self):
        """Ngày hôm nay theo giờ Việt Nam (hoặc múi giờ của user)."""
        tz = self.env.context.get("tz") or self.env.user.tz or "Asia/Ho_Chi_Minh"
        return fields.Date.context_today(self.with_context(tz=tz))

    def _lug_plan_locked(self, today=None, full=None):
        """Đã đến / quá deadline (hôm nay >= deadline) và user không phải quản lý → khóa trường kế hoạch.
        Deadline trống → không khóa."""
        self.ensure_one()
        if full is None:
            full = self.env.su or self.env["lug.project.app.perm"]._is_full()
        if full or not self.deadline:
            return False
        return (today or self._lug_today()) >= self.deadline

    @api.depends_context("uid")
    @api.depends("deadline")
    def _compute_lug_plan_locked(self):
        full = self.env.su or self.env["lug.project.app.perm"]._is_full()
        today = self._lug_today()
        for rec in self:
            rec.lug_plan_locked = bool(rec.id) and rec._lug_plan_locked(today, full)

    def _lug_can_reopen_member(self, today=None, full=None):
        """Người phụ trách (không phải quản lý) được bấm «Sửa» để mở lại công việc đã Hoàn thành
        hoặc đã Lưu (đang khóa) — chỉ khi có deadline và hôm nay còn trước deadline."""
        self.ensure_one()
        if full is None:
            full = self.env.su or self.env["lug.project.app.perm"]._is_full()
        if full or not self._lug_is_task_member():
            return False
        if not (self.state == "done" or self.sudo().lug_saved_lock):
            return False
        return bool(self.deadline and (today or self._lug_today()) < self.deadline)

    def _lug_check_plan_lock(self, vals):
        """Chặn ghi trường kế hoạch khi đã đến / quá deadline (cả khi gọi thẳng API)."""
        if self.env.su or any(
            self.env.context.get(k) for k in ("lug_sync_lock", "lug_auto_deadline", "lug_template_fill")
        ):
            return
        if not set(vals) & set(self._LUG_PLAN_FIELDS):
            return
        if self.env["lug.project.app.perm"]._is_full():
            return
        today = self._lug_today()
        locked = self.filtered(lambda r: r.deadline and today >= r.deadline)
        if locked:
            raise AccessError(
                "Công việc «%s» đã đến / quá deadline (%s) nên không sửa được tên công việc giai đoạn, thời gian và deadline. "
                "Bạn chỉ cập nhật kết quả (trạng thái, hình ảnh, link, chi phí, ghi chú). "
                "Cần sửa thông tin gốc, liên hệ Quản lý dự án."
                % (locked[:1].name or "", locked[:1].deadline.strftime("%d/%m/%Y"))
            )
    # Người phụ trách bấm Lưu 1 lần → khóa; chỉ Administrator / Quản lý dự án sửa / mở khóa.
    lug_saved_lock = fields.Boolean(
        string="Khóa sửa (đã Lưu)",
        copy=False,
        help="Người phụ trách đã bấm Lưu nên không sửa lại được. Bỏ chọn để mở khóa (chỉ quản lý).",
    )
    lug_work_name = fields.Char(
        string="Tên công việc",
        help="Tên công việc cụ thể do nhân sự tự ghi (khác Tên công việc giai đoạn).",
    )
    lug_result = fields.Float(
        string="Kết quả",
        digits=(16, 0),
        help="Kết quả / doanh thu thực tế của công việc (VNĐ); cộng dồn lên Kết quả của dự án.",
    )
    lug_percent = fields.Integer(
        string="% hoàn thành",
        default=0,
        help="Chưa bắt đầu = 0, Hoàn thành = 100, Đang làm nhập tay 1–99 (mặc định 50). "
        "Nhập 100 → tự chuyển Hoàn thành.",
    )
    lug_deadline_manual = fields.Boolean(
        string="Deadline nhập tay",
        copy=False,
        help="Đã nhập Deadline tay thì không tự tính lại theo Thời gian.",
    )

    # Được ghi cả khi công việc đã Hoàn thành: Kết quả (doanh thu nhập sau khi xong) và cờ nhắc hạn của hệ thống.
    _LUG_DONE_FREE_FIELDS = frozenset({"lug_result", "lug_notified_deadline"})

    _LUG_DURATION_RE = re.compile(r"^\s*N\s*(out)?\s*(?:([+-])\s*(\d+))?\s*$", re.IGNORECASE)
    _LUG_NOTES_DURATION_RE = re.compile(r"Thời gian:\s*([^\n]+)")

    def _lug_duration_text(self):
        self.ensure_one()
        if (self.lug_duration or "").strip():
            return self.lug_duration.strip()
        match = self._LUG_NOTES_DURATION_RE.search(self.notes or "")
        return match.group(1).strip() if match else ""

    @api.model
    def _lug_percent_vals(self, vals):
        """Đồng bộ % hoàn thành ↔ trạng thái trên vals (create / write)."""
        if "lug_percent" in vals:
            try:
                pct = int(round(float(vals["lug_percent"] or 0)))
            except (TypeError, ValueError):
                pct = 0
            pct = max(0, min(100, pct))
            vals["lug_percent"] = pct
            if "state" not in vals:
                if pct >= 100:
                    vals["state"] = "done"
                elif pct > 0:
                    vals["state"] = "in_progress"
                else:
                    vals["state"] = "draft"
        state = vals.get("state")
        if state == "draft":
            vals["lug_percent"] = 0
        elif state == "done":
            vals["lug_percent"] = 100
        elif state == "in_progress" and not (1 <= int(vals.get("lug_percent") or 0) <= 99):
            # Đang làm: giữ % đang có (1–99) của từng bản ghi, nếu không có → 50 (xử lý sau write).
            vals.pop("lug_percent", None)
        return vals

    def _lug_percent_default_progress(self):
        """Đang làm mà % đang là 0 hoặc 100 → mặc định 50."""
        bad = self.filtered(lambda rec: rec.state == "in_progress" and not (1 <= (rec.lug_percent or 0) <= 99))
        if bad:
            bad.with_context(lug_sync_lock=True, lug_percent_lock=True).write({"lug_percent": 50})

    def _lug_effective_percent(self):
        self.ensure_one()
        if self.state == "done":
            return 100
        if self.state == "in_progress":
            return self.lug_percent if 1 <= (self.lug_percent or 0) <= 99 else 50
        return 0

    def _lug_notes_clean(self):
        """Ghi chú không gồm dòng mốc "Thời gian: N-x" (đã có cột Deadline tự tính)."""
        self.ensure_one()
        text = self._LUG_NOTES_DURATION_RE.sub("", self.notes or "")
        return "\n".join(line for line in text.splitlines() if line.strip()).strip()

    def _lug_auto_deadline(self):
        """Deadline theo mốc N: N = Ngày bắt đầu dự án, "N out" = Ngày kết thúc dự án."""
        self.ensure_one()
        match = self._LUG_DURATION_RE.match(self._lug_duration_text())
        project = self.project_id or self.stage_id.project_id
        if not match or not project:
            return None
        base = project.date if match.group(1) else project.date_start
        if not base:
            return None
        days = int(match.group(3) or 0)
        return base + timedelta(days=-days if match.group(2) == "-" else days)

    def _lug_apply_auto_deadline(self):
        for rec in self:
            if rec.lug_deadline_manual:
                continue
            new = rec._lug_auto_deadline()
            if new and rec.deadline != new:
                rec.with_context(lug_auto_deadline=True).write({"deadline": new})

    def init(self):
        """Migrate old Many2one columns to Many2many relation tables."""
        cr = self.env.cr
        try:
            cr.execute("ALTER TABLE project_stage_task ADD COLUMN IF NOT EXISTS execution_date DATE")
        except Exception:
            pass
        cr.execute(
            """
            SELECT column_name
              FROM information_schema.columns
             WHERE table_name = 'project_stage_task'
               AND column_name IN ('user_id', 'supervisor_id')
            """
        )
        cols = {row[0] for row in cr.fetchall()}
        if "user_id" in cols:
            cr.execute(
                """
                CREATE TABLE IF NOT EXISTS project_stage_task_user_rel (
                    task_id INTEGER NOT NULL REFERENCES project_stage_task(id) ON DELETE CASCADE,
                    user_id INTEGER NOT NULL REFERENCES res_users(id) ON DELETE CASCADE,
                    PRIMARY KEY (task_id, user_id)
                )
                """
            )
            cr.execute(
                """
                INSERT INTO project_stage_task_user_rel (task_id, user_id)
                SELECT t.id, t.user_id
                  FROM project_stage_task t
                 WHERE t.user_id IS NOT NULL
                   AND NOT EXISTS (
                        SELECT 1 FROM project_stage_task_user_rel r
                         WHERE r.task_id = t.id AND r.user_id = t.user_id
                   )
                """
            )
            cr.execute("ALTER TABLE project_stage_task DROP COLUMN IF EXISTS user_id")
        if "supervisor_id" in cols:
            cr.execute(
                """
                CREATE TABLE IF NOT EXISTS project_stage_task_supervisor_rel (
                    task_id INTEGER NOT NULL REFERENCES project_stage_task(id) ON DELETE CASCADE,
                    user_id INTEGER NOT NULL REFERENCES res_users(id) ON DELETE CASCADE,
                    PRIMARY KEY (task_id, user_id)
                )
                """
            )
            cr.execute(
                """
                INSERT INTO project_stage_task_supervisor_rel (task_id, user_id)
                SELECT t.id, t.supervisor_id
                  FROM project_stage_task t
                 WHERE t.supervisor_id IS NOT NULL
                   AND NOT EXISTS (
                        SELECT 1 FROM project_stage_task_supervisor_rel r
                         WHERE r.task_id = t.id AND r.user_id = t.supervisor_id
                   )
                """
            )
            cr.execute("ALTER TABLE project_stage_task DROP COLUMN IF EXISTS supervisor_id")

    @api.depends("user_ids", "supervisor_ids")
    def _compute_assignee_display(self):
        for rec in self:
            rec.user_display = ", ".join(rec.user_ids.mapped("name")) or False
            rec.supervisor_display = ", ".join(rec.supervisor_ids.mapped("name")) or False

    @api.depends(
        "stage_id",
        "stage_id.sequence",
        "stage_id.project_id.stage_line_ids",
        "stage_id.task_ids",
        "stage_id.task_ids.sequence",
        "sequence",
    )
    def _compute_stt(self):
        self.stt = False
        stages = self.mapped("stage_id")
        projects = stages.mapped("project_id")
        stage_no = {}
        for project in projects:
            ordered = project.stage_line_ids.sorted(lambda rec: (rec.sequence or 0, rec.id or 0))
            for index, stage in enumerate(ordered, 1):
                stage_no[stage.id] = index
        for stage in stages:
            tasks = stage.task_ids.sorted(lambda rec: (rec.sequence or 0, rec.id or 0))
            prefix = stage_no.get(stage.id) or 1
            for index, task in enumerate(tasks, 1):
                if task in self:
                    task.stt = "%s.%s" % (prefix, index)

    @api.depends("deadline", "state")
    def _compute_timeleft(self):
        today = fields.Date.context_today(self)
        for rec in self:
            if rec.state == "done":
                rec.timeleft = "Hoàn thành"
                continue
            if not rec.deadline:
                rec.timeleft = False
                continue
            delta = (rec.deadline - today).days
            if delta >= 0:
                rec.timeleft = "%s ngày" % delta
            else:
                rec.timeleft = "Trễ %s ngày" % abs(delta)

    @api.constrains("user_ids", "staff_ids")
    def _check_user_ids(self):
        for rec in self:
            # Công việc mẫu chưa có người trong Cấu hình thì để trống, gán sau.
            if not rec.user_ids and not self.env.context.get("lug_template_fill"):
                raise ValidationError("Vui lòng chọn Người phụ trách cho công việc.")
            project = rec.project_id or (rec.stage_id and rec.stage_id.project_id)
            if project:
                if project.lug_pic_pool_ids:
                    invalid_pics = rec.user_ids - project.lug_pic_pool_ids
                    if invalid_pics:
                        raise ValidationError(
                            "Người phụ trách '%s' không thuộc nhóm người phụ trách của dự án."
                            % (", ".join(invalid_pics.mapped("name")))
                        )
                if project.lug_staff_pool_ids and rec.staff_ids:
                    invalid_staff = rec.staff_ids - project.lug_staff_pool_ids
                    if invalid_staff:
                        raise ValidationError(
                            "Nhân sự '%s' không thuộc nhóm nhân sự của dự án."
                            % (", ".join(invalid_staff.mapped("name")))
                        )

    def _lug_get_or_create_daily_employee(self, user):
        if not user or "daily.task.employee" not in self.env:
            return False
        DailyEmp = self.env["daily.task.employee"]
        # Direct SQL search on hr_employee to bypass HR visibility restrictions
        self.env.cr.execute(
            """
            SELECT id FROM hr_employee
             WHERE user_id = %s AND active = TRUE
             LIMIT 1
            """,
            (user.id,),
        )
        row = self.env.cr.fetchone()
        hr_emp_id = row[0] if row else False
        mail = (user.email or user.login or "").strip()
        if not hr_emp_id and mail:
            self.env.cr.execute(
                """
                SELECT id FROM hr_employee
                 WHERE (LOWER(work_email) = LOWER(%s) OR LOWER(private_email) = LOWER(%s))
                   AND active = TRUE
                 LIMIT 1
                """,
                (mail, mail),
            )
            row = self.env.cr.fetchone()
            if row:
                hr_emp_id = row[0]
                try:
                    self.env.cr.execute(
                        "UPDATE hr_employee SET user_id = %s WHERE id = %s AND user_id IS NULL",
                        (user.id, hr_emp_id),
                    )
                except Exception:
                    pass
        if not hr_emp_id and user.name:
            self.env.cr.execute(
                """
                SELECT id FROM hr_employee
                 WHERE LOWER(name) = LOWER(%s) AND active = TRUE
                 LIMIT 1
                """,
                (user.name.strip(),),
            )
            row = self.env.cr.fetchone()
            if row:
                hr_emp_id = row[0]
                try:
                    self.env.cr.execute(
                        "UPDATE hr_employee SET user_id = %s WHERE id = %s AND user_id IS NULL",
                        (user.id, hr_emp_id),
                    )
                except Exception:
                    pass

        # If user has no hr.employee, automatically create one so that daily.task will be linked and visible
        if not hr_emp_id and "hr.employee" in self.env:
            try:
                emp_rec = self.env["hr.employee"].sudo().create({
                    "name": user.name or "Nhân viên",
                    "user_id": user.id,
                    "work_email": mail or False,
                })
                hr_emp_id = emp_rec.id
            except Exception:
                pass

        if hr_emp_id:
            return DailyEmp.sudo().get_or_create_from_hr(hr_emp_id)

        domain = [("email", "=", mail)] if mail else [("name", "=ilike", user.name)]
        existing = DailyEmp.sudo().with_context(active_test=False).search(domain, limit=1)
        if existing:
            if not existing.active:
                existing.write({"active": True})
            return existing
        return DailyEmp.sudo().create({
            "name": user.name,
            "email": mail or False,
        })

    def _lug_sync_to_daily(self):
        if "daily.task" not in self.env:
            return
        DailyTaskModel = self.env["daily.task"].sudo()
        for task in self:
            try:
                project = task.project_id or (task.stage_id and task.stage_id.project_id)
                proj_name = project.name or "Dự án" if project else "Dự án"
                sync_name = f"[{proj_name}] {task.name}"
                daily_state = (
                    "done"
                    if task.state == "done"
                    else ("in_progress" if task.state == "in_progress" else "not_started")
                )
                daily_priority = (
                    "high"
                    if project and project.lug_priority == "high"
                    else ("low" if project and project.lug_priority == "low" else "medium")
                )
                deadline = (
                    task.deadline
                    or (project and (project.lug_deadline or project.date))
                    or fields.Date.context_today(task)
                )
                assign_date = task.execution_date or fields.Date.context_today(task)
                assigned_by_id = (
                    (project and project.user_id and project.user_id.id)
                    or (project and project.lug_pic_id and project.lug_pic_id.id)
                    or task.env.user.id
                )

                active_daily_emps = {}
                pic_users = task.user_ids if getattr(task, "user_ids", False) and hasattr(task.user_ids, "__iter__") and not isinstance(task.user_ids, (str, dict)) else []
                for user in pic_users:
                    if not hasattr(user, "id") or isinstance(user, (str, dict)):
                        continue
                    emp = task._lug_get_or_create_daily_employee(user)
                    if emp:
                        active_daily_emps[emp.id] = (user, emp)

                active_sup_emps = {}
                sup_users = task.supervisor_ids if getattr(task, "supervisor_ids", False) and hasattr(task.supervisor_ids, "__iter__") and not isinstance(task.supervisor_ids, (str, dict)) else []
                for user in sup_users:
                    if not hasattr(user, "id") or isinstance(user, (str, dict)):
                        continue
                    emp = task._lug_get_or_create_daily_employee(user)
                    if emp:
                        active_sup_emps[emp.id] = (user, emp)

                task_rec = task.sudo() if hasattr(task, "sudo") else task
                existing_daily_tasks = (
                    DailyTaskModel.search([("lug_origin_stage_task_id", "=", task.id)])
                    if hasattr(DailyTaskModel, "search")
                    else []
                )
                if not existing_daily_tasks and hasattr(task_rec, "daily_task_ids") and task_rec.daily_task_ids:
                    existing_daily_tasks = task_rec.daily_task_ids.exists()

                existing_pic_by_emp = {}
                existing_pic_by_user = {}
                existing_sup_by_emp = {}
                existing_sup_by_user = {}
                for dt in existing_daily_tasks:
                    dt_role = getattr(dt, "lug_task_role", "pic") or "pic"
                    eid = dt.assignee_id.id if getattr(dt, "assignee_id", False) else False
                    uid = getattr(dt, "assignee_user_id", False) and dt.assignee_user_id.id
                    if not uid and getattr(dt, "assignee_id", False) and getattr(dt.assignee_id, "employee_id", False) and getattr(dt.assignee_id.employee_id, "user_id", False):
                        uid = dt.assignee_id.employee_id.user_id.id
                    if dt_role == "supervisor":
                        if eid:
                            existing_sup_by_emp[eid] = dt
                        if uid:
                            existing_sup_by_user[uid] = dt
                    else:
                        if eid:
                            existing_pic_by_emp[eid] = dt
                        if uid:
                            existing_pic_by_user[uid] = dt

                # 1. Đồng bộ người phụ trách (role = 'pic')
                for emp_id, (user, emp) in active_daily_emps.items():
                    daily_vals = {
                        "name": sync_name,
                        "deadline": deadline,
                        "assign_date": assign_date,
                        "state": daily_state,
                        "priority": daily_priority,
                        "lug_task_role": "pic",
                    }
                    if daily_state == "done":
                        daily_vals["date_done"] = fields.Date.context_today(task)
                        daily_vals["completion_percent"] = 100
                    elif daily_state == "in_progress":
                        daily_vals["date_done"] = False
                        daily_vals["completion_percent"] = (
                            task.lug_percent if 0 < (task.lug_percent or 0) < 100 else 50
                        )
                    else:
                        daily_vals["date_done"] = False
                        daily_vals["completion_percent"] = 0

                    u_id = getattr(user, "id", None)
                    matched_dt = existing_pic_by_emp.get(emp_id) or (u_id and existing_pic_by_user.get(u_id))
                    if matched_dt:
                        matched_dt.with_context(lug_sync_lock=True, daily_task_assigner_uid=assigned_by_id).sudo().write(daily_vals)
                    else:
                        daily_vals.update({
                            "assignee_id": emp.id,
                            "assigned_by_id": assigned_by_id,
                            "department_id": emp.department_id.id or (project and project.lug_department_id and project.lug_department_id.id) or False,
                            "lug_origin_stage_task_id": task.id,
                            "lug_origin_project_id": project.id if project else False,
                        })
                        DailyTaskModel.with_context(lug_sync_lock=True, daily_task_assigner_uid=assigned_by_id).sudo().create(daily_vals)

                # 2. Đồng bộ người giám sát (role = 'supervisor')
                for emp_id, (user, emp) in active_sup_emps.items():
                    daily_vals = {
                        "name": sync_name,
                        "deadline": deadline,
                        "assign_date": assign_date,
                        "state": daily_state,
                        "priority": daily_priority,
                        "lug_task_role": "supervisor",
                    }
                    if daily_state == "done":
                        daily_vals["date_done"] = fields.Date.context_today(task)
                        daily_vals["completion_percent"] = 100
                    elif daily_state == "in_progress":
                        daily_vals["date_done"] = False
                        daily_vals["completion_percent"] = (
                            task.lug_percent if 0 < (task.lug_percent or 0) < 100 else 50
                        )
                    else:
                        daily_vals["date_done"] = False
                        daily_vals["completion_percent"] = 0

                    u_id = getattr(user, "id", None)
                    matched_dt = existing_sup_by_emp.get(emp_id) or (u_id and existing_sup_by_user.get(u_id))
                    if matched_dt:
                        matched_dt.with_context(lug_sync_lock=True, daily_task_assigner_uid=assigned_by_id).sudo().write(daily_vals)
                    else:
                        daily_vals.update({
                            "assignee_id": emp.id,
                            "assigned_by_id": assigned_by_id,
                            "department_id": emp.department_id.id or (project and project.lug_department_id and project.lug_department_id.id) or False,
                            "lug_origin_stage_task_id": task.id,
                            "lug_origin_project_id": project.id if project else False,
                        })
                        DailyTaskModel.with_context(lug_sync_lock=True, daily_task_assigner_uid=assigned_by_id).sudo().create(daily_vals)

                # 3. Dọn dẹp công việc không còn được phân công
                pic_uids = {getattr(u, "id", None) for u in pic_users if hasattr(u, "id") and not isinstance(u, (str, dict))}
                sup_uids = {getattr(u, "id", None) for u in sup_users if hasattr(u, "id") and not isinstance(u, (str, dict))}
                for dt in existing_daily_tasks:
                    dt_role = getattr(dt, "lug_task_role", "pic") or "pic"
                    emp_id = dt.assignee_id.id if getattr(dt, "assignee_id", False) else False
                    user_id = False
                    if getattr(dt, "assignee_user_id", False):
                        user_id = dt.assignee_user_id.id
                    elif getattr(dt, "assignee_id", False) and getattr(dt.assignee_id, "employee_id", False) and getattr(dt.assignee_id.employee_id, "user_id", False):
                        user_id = dt.assignee_id.employee_id.user_id.id

                    if dt_role == "supervisor":
                        if emp_id not in active_sup_emps and (not user_id or user_id not in sup_uids):
                            try:
                                dt.with_context(lug_sync_lock=True).sudo().unlink()
                            except Exception:
                                pass
                    else:
                        if emp_id not in active_daily_emps and (not user_id or user_id not in pic_uids):
                            try:
                                dt.with_context(lug_sync_lock=True).sudo().unlink()
                            except Exception:
                                pass
            except Exception as e:
                import logging
                logging.getLogger(__name__).exception("Error syncing stage task %s to daily task: %s", task.id, e)

    @api.model_create_multi
    def create(self, vals_list):
        Stage = self.env["project.stage.line"]
        for vals in vals_list:
            if not (vals.get("name") or "").strip():
                vals["name"] = "Công việc mới"
            if not vals.get("sequence") and vals.get("stage_id"):
                siblings = Stage.browse(vals["stage_id"]).task_ids
                vals["sequence"] = (max(siblings.mapped("sequence") or [0]) + 10)
            # Compat: map old single-user keys if still sent from UI/context
            if vals.get("user_id") and not vals.get("user_ids"):
                vals["user_ids"] = [(6, 0, [vals.pop("user_id")])]
            elif "user_id" in vals:
                vals.pop("user_id")
            if vals.get("supervisor_id") and not vals.get("supervisor_ids"):
                vals["supervisor_ids"] = [(6, 0, [vals.pop("supervisor_id")])]
            elif "supervisor_id" in vals:
                vals.pop("supervisor_id")
        for vals in vals_list:
            if vals.get("state") == "done" and not vals.get("date_done"):
                vals["date_done"] = fields.Date.context_today(self)
            self._lug_percent_vals(vals)
            if (
                vals.get("deadline")
                and "lug_deadline_manual" not in vals
                and not self.env.context.get("lug_template_fill")
            ):
                vals["lug_deadline_manual"] = True
        records = super().create(vals_list)
        records._lug_percent_default_progress()
        records._lug_apply_auto_deadline()
        if not self.env.context.get("lug_sync_lock"):
            records._lug_sync_to_daily()
        return records

    @api.depends_context("uid")
    def _compute_lug_can_reopen(self):
        full = self.env.su or self.env["lug.project.app.perm"]._is_full()
        for rec in self:
            rec.lug_can_reopen = full

    def _lug_check_done_lock(self, vals=None):
        """Chặn sửa công việc đã Hoàn thành (trừ Administrator / Quản lý dự án, ghi nội bộ của hệ thống)."""
        if self.env.su or any(self.env.context.get(k) for k in ("lug_sync_lock", "lug_auto_deadline", "lug_percent_lock")):
            return
        if vals is not None and not (set(vals) - self._LUG_DONE_FREE_FIELDS):
            return
        done_recs = self.filtered(lambda r: r.state == "done")
        if vals is not None and not (set(vals) - self._LUG_DONE_FREE_FIELDS - {"cost"}):
            # Công việc «Chi phí mặt bằng / dịch vụ»: vẫn nhập Chi phí sau khi Hoàn thành.
            done_recs = done_recs.filtered(lambda r: not r.lug_cost_kind)
        if done_recs and not self.env["lug.project.app.perm"]._is_full():
            raise UserError(
                "Công việc «%s» đã Hoàn thành nên không sửa được. "
                "Chỉ Administrator / Quản lý dự án mới mở lại được." % (done_recs[:1].name or "")
            )

    @api.depends_context("uid")
    def _compute_lug_popup_can_edit(self):
        # Quy tắc: Administrator / Quản lý dự án; hoặc Người phụ trách của chính công việc, chưa bấm Lưu lần nào.
        full = self.env.su or self.env["lug.project.app.perm"]._is_full()
        for rec in self:
            rec.lug_popup_can_edit = rec._lug_member_can_edit(full) if rec.id else True

    def _lug_member_can_edit(self, full=None):
        """Được sửa công việc: quản lý; hoặc là Người phụ trách và công việc chưa bị khóa sau khi Lưu."""
        self.ensure_one()
        if full is None:
            full = self.env.su or self.env["lug.project.app.perm"]._is_full()
        if full:
            return True
        return bool(self._lug_is_task_member() and not self.sudo().lug_saved_lock)

    def _lug_lock_after_save(self):
        """Người phụ trách (không phải quản lý) vừa Lưu → khóa công việc."""
        if self.env.su or self.env["lug.project.app.perm"]._is_full():
            return
        recs = self.filtered(lambda r: not r.sudo().lug_saved_lock)
        if recs:
            recs.sudo().with_context(lug_sync_lock=True).write({"lug_saved_lock": True})

    def write(self, vals):
        self._lug_check_plan_lock(vals)
        popup_save = bool(self.env.context.get("lug_popup_guard") and not self.env.su and "lug_saved_lock" not in vals)
        if popup_save:
            blocked = self.filtered(lambda r: not r.lug_popup_can_edit)
            if blocked:
                locked = blocked.filtered(lambda r: r.sudo().lug_saved_lock and r._lug_is_task_member())
                if locked:
                    raise AccessError(
                        "Công việc «%s» đã được Lưu nên bị khóa.."
                        % (locked[:1].name or "")
                    )
                raise AccessError(
                    "Bạn không phải Người phụ trách công việc «%s» nên không sửa được." % (blocked[:1].name or "")
                )
        if "lug_saved_lock" in vals and not (self.env.su or self.env["lug.project.app.perm"]._is_full()):
            raise AccessError("Chỉ Administrator / Quản lý dự án mới khóa / mở khóa công việc.")
        if popup_save and not self.env["lug.project.app.perm"]._is_full():
            # Người phụ trách (đã kiểm tra ở trên) có thể không có quyền ghi Odoo trên công việc
            # → máy chủ ghi thay, vẫn giữ khóa Hoàn thành, rồi khóa sau khi Lưu.
            self._lug_check_done_lock(vals)
            res = self.sudo().with_context(lug_popup_guard=False).write(vals)
            self._lug_lock_after_save()
            return res
        self._lug_check_done_lock(vals)
        if "deadline" in vals and "lug_notified_deadline" not in vals:
            vals["lug_notified_deadline"] = False
        vals = dict(vals)
        if vals.get("user_id") and not vals.get("user_ids"):
            vals["user_ids"] = [(6, 0, [vals.pop("user_id")])]
        elif "user_id" in vals:
            vals.pop("user_id")
        if vals.get("supervisor_id") and not vals.get("supervisor_ids"):
            vals["supervisor_ids"] = [(6, 0, [vals.pop("supervisor_id")])]
        elif "supervisor_id" in vals:
            vals.pop("supervisor_id")
        if not self.env.context.get("lug_percent_lock") and ("state" in vals or "lug_percent" in vals):
            self._lug_percent_vals(vals)
        auto_ctx = self.env.context.get("lug_auto_deadline")
        if "deadline" in vals and not auto_ctx and "lug_deadline_manual" not in vals:
            # Nhập tay → giữ nguyên; xoá trống → tự tính lại theo Thời gian.
            vals["lug_deadline_manual"] = bool(vals["deadline"])
        stamp_done = "state" in vals and "date_done" not in vals
        newly_done = self.browse()
        if stamp_done and vals["state"] == "done":
            newly_done = self.filtered(lambda rec: rec.state != "done" or not rec.date_done)
        elif stamp_done:
            # Mở lại công việc → xoá ngày hoàn thành.
            vals["date_done"] = False
        res = super().write(vals)
        if newly_done:
            # Chuyển sang Hoàn thành → Ngày hoàn thành = ngày hiện tại.
            newly_done.with_context(lug_sync_lock=True).write(
                {"date_done": fields.Date.context_today(self)}
            )
        if vals.get("state") == "in_progress" and not self.env.context.get("lug_percent_lock"):
            self._lug_percent_default_progress()
        if not auto_ctx and {"deadline", "lug_duration", "notes", "lug_deadline_manual", "stage_id"} & set(vals):
            self._lug_apply_auto_deadline()
        if not self.env.context.get("lug_sync_lock"):
            sync_fields = {"name", "user_ids", "supervisor_ids", "deadline", "execution_date", "state", "stage_id", "lug_percent"}
            if any(f in vals for f in sync_fields):
                self._lug_sync_to_daily()
        if popup_save:
            # Người phụ trách bấm «Lưu & Đóng» → khóa, không sửa lại được.
            self._lug_lock_after_save()
        return res

    def unlink(self):
        for rec in self:
            if rec.daily_task_ids:
                try:
                    rec.daily_task_ids.with_context(lug_sync_lock=True).unlink()
                except Exception:
                    pass
        return super().unlink()

    def action_open_popup(self):
        self.ensure_one()
        view = self.env.ref("lug_project.view_project_stage_task_popup_form")
        return {
            "type": "ir.actions.act_window",
            "name": "Công việc chi tiết",
            "res_model": "project.stage.task",
            "res_id": self.id,
            "view_mode": "form",
            "views": [(view.id, "form")],
            "target": "new",
            # Lưu từ popup: máy chủ chặn nếu user không có quyền sửa (xem write()).
            "context": {"lug_popup_guard": True},
        }

    def lug_set_result(self, value=0):
        """Nhập Kết quả 1 công việc (bảng chi tiết theo giai đoạn) → trả lại khối Chi phí & Hiệu quả."""
        self.ensure_one()
        project = self.project_id or (self.stage_id and self.stage_id.project_id)
        if project and hasattr(project, "_lug_check_list_write"):
            project._lug_check_list_write()
        else:
            self.check_access_rights("write")
            self.check_access_rule("write")
        digits = "".join(ch for ch in str(value or "") if ch.isdigit())
        self.sudo().write({"lug_result": float(digits) if digits else 0.0})
        return {
            "result": self.lug_result or 0,
            "finance": self.env["project.project"]._lug_finance(project) if project else False,
        }

    @api.depends("name")
    def _compute_lug_cost_kind(self):
        for rec in self:
            key = _lug_plain(rec.name)
            if "chi phi mat bang" in key:
                rec.lug_cost_kind = "premises"
            elif "chi phi dich vu" in key:
                rec.lug_cost_kind = "service"
            else:
                rec.lug_cost_kind = False

    def _lug_images(self):
        """Danh sách hình của công việc: [{key, thumb, url}] — 'main' = ảnh cũ (lug_image)."""
        self.ensure_one()
        task = self.sudo()
        out = []
        if task.lug_image:
            unique = fields.Datetime.to_string(task.write_date) or ""
            base = "/web/image/project.stage.task/%s/lug_image" % task.id
            out.append({"key": "main", "thumb": "%s/96x96?unique=%s" % (base, unique), "url": "%s?unique=%s" % (base, unique)})
        for img in task.lug_image_ids:
            unique = fields.Datetime.to_string(img.write_date) or ""
            if img.file_name and not img.image:
                name = img.file_name
                ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
                out.append({
                    "key": str(img.id),
                    "is_file": True,
                    "name": name,
                    "ext": (ext or "file")[:4].upper(),
                    "icon": self._LUG_FILE_ICONS.get(ext, "fa-file-o"),
                    "url": "/web/content/lug.stage.task.image/%s/file?download=true&filename_field=file_name&unique=%s" % (img.id, unique),
                })
                continue
            base = "/web/image/lug.stage.task.image/%s/image" % img.id
            out.append({"key": str(img.id), "thumb": "%s/96x96?unique=%s" % (base, unique), "url": "%s?unique=%s" % (base, unique)})
        return out

    def _lug_violation_refs(self):
        """Biên bản vi phạm deadline của công việc mà user hiện tại được xem (để hiện nút «BB»)."""
        self.ensure_one()
        return self.env["project.deadline.violation"]._lug_visible_refs(self.sudo().lug_violation_ids)

    def _lug_image_urls(self):
        """Hình ảnh cho bảng: images (tất cả) + image_thumb / image_url (ảnh đầu, giữ tương thích)."""
        self.ensure_one()
        images = self._lug_images()
        pics = [img for img in images if not img.get("is_file")]
        first = pics[0] if pics else {"thumb": "", "url": ""}
        return {"images": images, "image_thumb": first["thumb"], "image_url": first["url"]}

    @api.model
    def _lug_clean_image_data(self, data):
        value = str(data or "")
        if value.startswith("data:") and "," in value[:100]:
            value = value.split(",", 1)[1]
        if not value:
            raise UserError("Không đọc được hình ảnh.")
        if len(value) > 14 * 1024 * 1024:
            raise UserError("Hình ảnh quá lớn (tối đa 10 MB).")
        return value

    def lug_add_images(self, datas=None, reopen=False):
        """Thêm 1 hoặc nhiều hình (base64) cho công việc; trả lại danh sách hình mới."""
        self.ensure_one()
        if not (self._lug_can_set_image() or self._lug_is_task_member()):
            raise AccessError("Bạn không có quyền thêm hình ảnh cho công việc.")
        # Dòng đã bấm «Sửa» (Người phụ trách, hôm nay < deadline) → được sửa hình dù đã Hoàn thành / đã Lưu.
        if not (reopen and self._lug_can_reopen_member()):
            self._lug_check_image_done_lock()
        if isinstance(datas, str):
            datas = [datas]
        values = [self._lug_clean_image_data(d) for d in (datas or []) if d]
        if values:
            Image = self.env["lug.stage.task.image"].sudo()
            last = max(self.sudo().lug_image_ids.mapped("sequence") or [0])
            Image.create([
                {"task_id": self.id, "image": value, "sequence": last + 10 * (i + 1)}
                for i, value in enumerate(values)
            ])
        return self._lug_image_urls()

    _LUG_FILE_ICONS = {
        "pdf": "fa-file-pdf-o",
        "doc": "fa-file-word-o", "docx": "fa-file-word-o",
        "xls": "fa-file-excel-o", "xlsx": "fa-file-excel-o", "csv": "fa-file-excel-o",
        "ppt": "fa-file-powerpoint-o", "pptx": "fa-file-powerpoint-o",
        "zip": "fa-file-archive-o", "rar": "fa-file-archive-o", "7z": "fa-file-archive-o",
        "mp4": "fa-file-video-o", "mov": "fa-file-video-o", "avi": "fa-file-video-o",
        "mp3": "fa-file-audio-o", "wav": "fa-file-audio-o",
        "txt": "fa-file-text-o",
    }
    _LUG_FILE_MAX = 25 * 1024 * 1024

    def lug_add_files(self, files=None, reopen=False):
        """Thêm file (không phải hình) cho công việc: [{name, data(base64)}]; trả lại danh sách mới."""
        self.ensure_one()
        if not (self._lug_can_set_image() or self._lug_is_task_member()):
            raise AccessError("Bạn không có quyền thêm file cho công việc.")
        if not (reopen and self._lug_can_reopen_member()):
            self._lug_check_image_done_lock()
        vals = []
        for item in files or []:
            data = str((item or {}).get("data") or "")
            if data.startswith("data:") and "," in data[:200]:
                data = data.split(",", 1)[1]
            name = str((item or {}).get("name") or "file").strip()[:200] or "file"
            if not data:
                continue
            if len(data) * 3 // 4 > self._LUG_FILE_MAX:
                raise UserError("File «%s» quá lớn (tối đa 25 MB)." % name)
            vals.append((name, data))
        if vals:
            last = max(self.sudo().lug_image_ids.mapped("sequence") or [0])
            self.env["lug.stage.task.image"].sudo().create([
                {"task_id": self.id, "file": data, "file_name": name, "sequence": last + 10 * (i + 1)}
                for i, (name, data) in enumerate(vals)
            ])
        return self._lug_image_urls()

    def lug_remove_image(self, key=False, reopen=False):
        """Xóa 1 hình ('main' = ảnh cũ, còn lại = id hình thêm); trả lại danh sách hình mới."""
        self.ensure_one()
        if not (self._lug_can_set_image() or self._lug_is_task_member()):
            raise AccessError("Bạn không có quyền xóa hình ảnh của công việc.")
        # Dòng đã bấm «Sửa» (Người phụ trách, hôm nay < deadline) → được sửa hình dù đã Hoàn thành / đã Lưu.
        if not (reopen and self._lug_can_reopen_member()):
            self._lug_check_image_done_lock()
        if key == "main":
            self.sudo().write({"lug_image": False})
        else:
            img = self.sudo().lug_image_ids.filtered(lambda rec: str(rec.id) == str(key))
            img.unlink()
        return self._lug_image_urls()

    @api.model
    def _lug_can_set_image(self):
        Perm = self.env["lug.project.app.perm"]
        return bool(Perm.can_edit_project() or Perm.can_edit_project("people_tab"))

    def _lug_is_task_member(self, user=None):
        """User là Người phụ trách của công việc (Giám sát / Nhân sự chỉ xem)."""
        self.ensure_one()
        user = user or self.env.user
        return user in self.sudo().user_ids

    def _lug_check_image_done_lock(self):
        """Hình ảnh: chỉ người trong công việc mới thêm / xóa; đã Hoàn thành thì khóa
        (trừ Administrator / Quản lý dự án)."""
        if self.env.su or self.env["lug.project.app.perm"]._is_full():
            return
        outsider = self.filtered(lambda r: not r._lug_is_task_member())
        if outsider:
            raise AccessError(
                "Bạn không phải Người phụ trách công việc «%s» nên không thêm / xóa hình ảnh được."
                % (outsider[:1].name or "")
            )
        locked = self.filtered(lambda r: r.sudo().lug_saved_lock)
        if locked:
            raise UserError(
                "Công việc «%s» đã được Lưu nên bị khóa.."
                % (locked[:1].name or "")
            )
        done = self.filtered(lambda r: r.state == "done")
        if done:
            raise UserError(
                "Công việc «%s» đã Hoàn thành nên không thêm / xóa hình ảnh được." % (done[:1].name or "")
            )

    def _lug_image_editable(self, can_set=None, full=None):
        """Được thêm / xóa hình trên bảng: quản lý; hoặc Người phụ trách, chưa Hoàn thành, chưa khóa sau Lưu."""
        self.ensure_one()
        if full is None:
            full = self.env.su or self.env["lug.project.app.perm"]._is_full()
        if full:
            return True
        return bool(self.state != "done" and self._lug_member_can_edit(False))

    def lug_set_image(self, data=False):
        """Thêm / đổi / xóa Hình ảnh 1 công việc ngay trên bảng (khóa khi đã Hoàn thành, trừ quản lý)."""
        self.ensure_one()
        if not (self._lug_can_set_image() or self._lug_is_task_member()):
            raise AccessError("Bạn không có quyền thêm hình ảnh cho công việc.")
        self._lug_check_image_done_lock()
        value = False
        if data:
            value = str(data)
            if value.startswith("data:") and "," in value[:100]:
                value = value.split(",", 1)[1]
            if len(value) > 14 * 1024 * 1024:
                raise UserError("Hình ảnh quá lớn (tối đa 10 MB).")
        self.sudo().write({"lug_image": value})
        return self.sudo()._lug_image_urls()

    def lug_set_cost(self, value=0):
        """Nhập Chi phí 1 công việc (bảng chi tiết theo giai đoạn) — cùng trường với tab Công việc cá nhân."""
        self.ensure_one()
        project = self.project_id or (self.stage_id and self.stage_id.project_id)
        if project and hasattr(project, "_lug_check_list_write"):
            project._lug_check_list_write()
        else:
            self.check_access_rights("write")
            self.check_access_rule("write")
        digits = "".join(ch for ch in str(value or "") if ch.isdigit())
        vals = {"cost": float(digits) if digits else 0.0}
        self._lug_check_done_lock(vals)
        self.sudo().write(vals)
        return {
            "cost": self.cost or 0,
            "finance": self.env["project.project"]._lug_finance(project) if project else False,
        }

    def lug_toggle_done(self, is_done=None, new_state=None):
        self.ensure_one()
        project = self.project_id or (self.stage_id and self.stage_id.project_id)
        if project and hasattr(project, "_lug_check_list_write"):
            project._lug_check_list_write()
        elif hasattr(self, "check_access_rights"):
            self.check_access_rights("write")
            self.check_access_rule("write")

        today = fields.Date.context_today(self)
        if isinstance(today, str):
            try:
                from datetime import datetime
                today = datetime.strptime(today[:10], "%Y-%m-%d").date()
            except Exception:
                today = None
        exec_date = self.execution_date
        if isinstance(exec_date, str):
            try:
                from datetime import datetime
                exec_date = datetime.strptime(exec_date[:10], "%Y-%m-%d").date()
            except Exception:
                exec_date = None

        if new_state:
            state_val = new_state
        elif is_done is not None:
            if is_done:
                state_val = "done"
            else:
                state_val = "in_progress" if (exec_date and today and exec_date <= today) else "draft"
        else:
            if self.state == "done":
                state_val = "in_progress" if (exec_date and today and exec_date <= today) else "draft"
            else:
                state_val = "done"

        self.write({"state": state_val})

        Dashboard = self.env["project.project"]
        tl = Dashboard._lug_task_timeleft_meta(self, today=today) if hasattr(Dashboard, "_lug_task_timeleft_meta") else {}
        state_labels = getattr(Dashboard, "_LUG_TASK_STATE_LABELS", {
            "draft": "Chưa bắt đầu",
            "in_progress": "Đang làm",
            "done": "Hoàn thành",
        })

        done_count = 0
        total_count = 0
        pct = 0
        if project:
            tasks = project.stage_line_ids.task_ids
            done_count = len(tasks.filtered(lambda t: t.state == "done"))
            total_count = len(tasks)
            pct = project.lug_progress_pct or 0

        return {
            "task_id": self.id,
            "state": self.state,
            "is_done": self.state == "done",
            "state_label": state_labels.get(self.state, self.state),
            "timeleft": tl,
            "progress_done": done_count,
            "progress_total": total_count,
            "progress_pct": pct,
        }

    def _lug_zalo_deadline_text(self):
        """Nội dung tin Zalo nhắc hạn: dự án, giai đoạn, công việc, hạn + link mở app Dự án."""
        self.ensure_one()
        project = self.project_id or self.stage_id.project_id
        lines = ["⏰ CÔNG VIỆC DỰ ÁN SẮP ĐẾN HẠN"]
        if project:
            lines.append("Dự án: [%s] %s" % (project.lug_code or "—", project._lug_project_title()))
        if (self.stage_id.name or "").strip():
            lines.append("Giai đoạn: %s" % self.stage_id.name.strip())
        lines.append("Công việc: %s" % (self.name or ""))
        if self.deadline:
            days = (self.deadline - fields.Date.to_date(fields.Date.context_today(self))).days
            when = "HÔM NAY" if days <= 0 else "ngày mai" if days == 1 else "%d ngày nữa" % days
            lines.append("Hạn hoàn thành: %s (%s)" % (self.deadline.strftime("%d/%m/%Y"), when))
        lines.append("Vui lòng nhanh chóng hoàn thành và xác nhận công việc.")
        base = (self.env["ir.config_parameter"].sudo().get_param("web.base.url") or "").rstrip("/")
        lines.append("🔗 Xem chi tiết: %s/odoo/du-an" % base)
        return "\n".join(lines)

    def _lug_zalo_notify(self, users, message):
        """Nhắn Zalo qua server riêng, dùng chung ``daily.task.zalo`` của «Quản lý công việc»
        (tham số ``daily_work_task.zalo_enabled`` / ``daily_work_task.zalo_url``).

        SĐT lấy từ hồ sơ nhân viên của từng user; không có SĐT hoặc lỗi gửi thì bỏ qua,
        không làm hỏng nghiệp vụ. Trả về số tin server đã nhận.
        """
        if not message:
            return 0
        Zalo = self.env["daily.task.zalo"]
        sent = 0
        for user in users:
            try:
                if Zalo.notify_user(user, message, ZALO_FOOTER):
                    sent += 1
            except Exception:
                _logger.exception("lug_project: gửi Zalo cho user %s thất bại", user.id)
        return sent

    def _send_deadline_reminder_notification(self, recipients, message_content):
        """Gửi thông báo qua Odoo Discuss / Web Bus / Zalo cho danh sách users liên quan."""
        if not recipients or not message_content:
            return

        # 1. Gửi qua Odoo Bus notification để hiện popup real-time trên giao diện web
        for user in recipients:
            if user.partner_id and hasattr(user.partner_id, "_bus_send"):
                try:
                    user.partner_id._bus_send(
                        "mail.simple_notification",
                        {
                            "type": "warning",
                            "message": message_content,
                            "title": "Thông báo hạn chót công việc",
                            "sticky": True,
                        },
                    )
                except Exception:
                    pass

        # 2. Gửi tin nhắn Odoo Discuss DM nếu có discuss.channel
        if "discuss.channel" in self.env:
            bot_partner = (
                self.env.ref("base.partner_root", raise_if_not_found=False)
                or (self.env.ref("base.user_root", raise_if_not_found=False) and self.env.ref("base.user_root").partner_id)
                or self.env.user.partner_id
            )
            for user in recipients:
                if not user.partner_id or user.share:
                    continue
                try:
                    with self.env.cr.savepoint():
                        chat = (
                            self.env["discuss.channel"]
                            .sudo()
                            .with_user(user)
                            ._get_or_create_chat([bot_partner.id], pin=True)
                        )
                        chat.with_user(bot_partner.user_ids[:1] or user).sudo().message_post(
                            body=message_content,
                            message_type="comment",
                            subtype_xmlid="mail.mt_comment",
                            author_id=bot_partner.id,
                        )
                        chat.sudo()._broadcast(user.partner_id.ids)
                except Exception:
                    pass

        # 3. Nhắn Zalo qua server riêng — cùng kênh với «Quản lý công việc»
        try:
            zalo_text = self._lug_zalo_deadline_text()
        except Exception:
            _logger.exception("lug_project: không dựng được tin Zalo nhắc hạn")
            zalo_text = message_content
        self._lug_zalo_notify(recipients, zalo_text)

    @api.model
    def _cron_check_deadline_reminders(self):
        """Kiểm tra và gửi thông báo cho các công việc sắp đến hạn."""
        lead_days_param = self.env["ir.config_parameter"].sudo().get_param("lug_project.notify_lead_days", "1")
        try:
            lead_days = int(lead_days_param)
        except (ValueError, TypeError):
            lead_days = 1
        lead_days = max(1, lead_days)

        today = fields.Date.context_today(self)
        today_date = fields.Date.to_date(today)
        if isinstance(today_date, str):
            today_date = date.fromisoformat(today_date)
        warning_limit = today_date + timedelta(days=lead_days)

        domain = [
            ("state", "not in", ["done", "cancel"]),
            ("deadline", "!=", False),
            ("deadline", "<=", warning_limit),
            ("deadline", ">=", today),
        ]
        tasks = self.search(domain)

        for task in tasks:
            if task.lug_notified_deadline and task.lug_notified_deadline == task.deadline:
                continue

            all_users = set()
            for user_field in (task.user_ids, task.supervisor_ids, task.staff_ids):
                if user_field:
                    for u in user_field:
                        all_users.add(u)
            recipients = [
                u for u in all_users
                if getattr(u, "active", True)
                and not getattr(u, "share", False)
                and getattr(u, "partner_id", False)
            ]
            if not recipients:
                continue

            msg = f"Công việc {task.name or ''} sắp đến thời hạn, vui lòng nhanh chóng hoàn thành và xác nhận công việc"
            task._send_deadline_reminder_notification(recipients, msg)
            task.sudo().write({"lug_notified_deadline": task.deadline})

