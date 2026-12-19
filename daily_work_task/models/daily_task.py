# -*- coding: utf-8 -*-

import logging
from datetime import timedelta
from html import escape

from markupsafe import Markup
from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.service.model import PG_CONCURRENCY_EXCEPTIONS_TO_RETRY

_logger = logging.getLogger(__name__)


class DailyTask(models.Model):
    _name = "daily.task"
    _description = "Công việc hàng ngày"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "deadline asc, priority asc, id desc"
    _rec_name = "name"

    name = fields.Char(string="Tên công việc", required=True, tracking=True)
    # Phiên bản kế hoạch ban đầu — ghi khi trưởng nhóm duyệt (chốt) Plan tháng; không đổi theo ngày thực tế
    plan_start_date = fields.Date(string="Ngày bắt đầu kế hoạch", copy=False, readonly=True)
    plan_deadline = fields.Date(string="Deadline kế hoạch", copy=False, readonly=True)
    assign_date = fields.Date(
        string="Ngày bắt đầu",
        default=fields.Date.context_today,
        tracking=True,
        index=True,
        help="Ngày giao / tạo việc. Mặc định = ngày hiện tại.",
    )
    assigned_by_id = fields.Many2one(
        "res.users",
        string="Người giao việc",
        tracking=True,
        index=True,
        ondelete="set null",
        help="User đã giao / tạo công việc này.",
    )
    deadline = fields.Date(string="Hạn hoàn thành", required=True, tracking=True, index=True)
    department_id = fields.Many2one(
        "hr.department",
        string="Bộ phận",
        tracking=True,
        index=True,
        ondelete="restrict",
    )
    assignee_id = fields.Many2one(
        "daily.task.employee",
        string="Người phụ trách",
        required=True,
        tracking=True,
        index=True,
        ondelete="restrict",
    )
    employee_hr_id = fields.Many2one(
        related="assignee_id.employee_id",
        string="Hồ sơ nhân viên",
        store=True,
        readonly=True,
    )
    priority = fields.Selection(
        [
            ("high", "Cao"),
            ("medium", "Trung bình"),
            ("low", "Thấp"),
        ],
        string="Mức ưu tiên",
        default="medium",
        required=True,
        tracking=True,
        index=True,
    )
    state = fields.Selection(
        [
            ("not_started", "Chưa bắt đầu"),
            ("in_progress", "Đang xử lý"),
            ("done", "Đã hoàn thành"),
        ],
        string="Trạng thái",
        default="not_started",
        required=True,
        tracking=True,
        index=True,
    )
    date_done = fields.Date(
        string="Ngày hoàn thành",
        tracking=True,
        index=True,
        copy=False,
        help="Ngày bấm hoàn thành công việc. Dùng để tính cột Quá hạn.",
    )
    notify_done_pending = fields.Boolean(
        string="Chờ gửi thông báo hoàn thành", default=False, copy=False, index=True,
    )
    manager_confirmed = fields.Boolean(
        string="Xác nhận QL",
        default=False,
        index=True,
        copy=False,
        help="Quản lý đã kiểm tra công việc trên Checklist CV.",
    )
    manager_confirmed_uid = fields.Many2one(
        "res.users",
        string="Người xác nhận QL",
        copy=False,
        ondelete="set null",
    )
    manager_confirmed_date = fields.Datetime(
        string="Thời điểm xác nhận QL",
        copy=False,
    )
    note = fields.Text(string="Ghi chú")
    # Xoá mềm (Administrator xoá ở Xem CV NV → có thể Hoàn tác / khôi phục từ Thùng rác)
    active = fields.Boolean(default=True, index=True)
    deleted_by_id = fields.Many2one("res.users", string="Người xoá", copy=False, readonly=True)
    deleted_date = fields.Datetime(string="Thời điểm xoá", copy=False, readonly=True)
    assign_line_id = fields.Many2one(
        "daily.task.assign",
        string="Dòng phân công",
        index=True,
        ondelete="set null",
        copy=False,
        help="Liên kết từ bảng Thêm phân công công việc.",
    )
    work_group_id = fields.Many2one(
        "daily.task.work.group",
        string="Hạng mục",
        index=True,
        ondelete="restrict",
        tracking=True,
        domain="[('department_id', '=', department_id),"
        " '|', '|', '|',"
        " '&', '&',"
        " ('detail_user_ids', '=', False),"
        " ('detail_check_user_ids', '=', False),"
        " ('total_user_ids', '=', False),"
        " ('detail_user_ids', 'in', assignee_user_id),"
        " ('detail_check_user_ids', 'in', assignee_user_id),"
        " ('total_user_ids', 'in', assignee_user_id)]",
        help="Hạng mục theo phòng ban. Dropdown chỉ hiện hạng mục của phòng ban, "
        "và hạng mục có User chi tiết / Kiểm chi tiết / tổng trùng người phụ trách "
        "(để trống cả 3 = cả phòng ban).",
    )
    duration_minutes = fields.Integer(
        string="Thời gian thực hiện (phút)",
        default=0,
        tracking=True,
        help="Nhập số phút thực hiện công việc (vd: 60).",
    )
    duration_hours = fields.Float(
        string="Tổng thời gian thực hiện (giờ)",
        compute="_compute_duration_hours",
        store=True,
        digits=(16, 2),
        help="Tự tính = phút / 60.",
    )
    completion_percent = fields.Integer(
        string="% hoàn thành CV",
        default=0,
        tracking=True,
        help="Nhập % hoàn thành công việc (0–100). Khi trạng thái = Đã hoàn thành sẽ tự = 100.",
    )
    is_overdue = fields.Boolean(
        string="Quá hạn",
        compute="_compute_is_overdue",
        store=True,
        index=True,
    )
    kanban_column = fields.Selection(
        [
            ("done", "Hoàn thành"),
            ("overdue", "Quá hạn"),
            ("upcoming", "Sắp đến hạn"),
            ("in_progress", "Đang xử lý"),
            ("not_started", "Chưa hoàn thành"),
        ],
        string="Cột Kanban",
        compute="_compute_kanban_column",
        inverse="_inverse_kanban_column",
        store=True,
        index=True,
        group_expand=True,
        help="Cột Kanban: Chưa bắt đầu / Đang xử lý / Sắp đến hạn / Quá hạn / Hoàn thành.",
    )
    days_to_deadline = fields.Integer(
        string="Số ngày đến hạn",
        compute="_compute_days_to_deadline",
    )
    color = fields.Integer(
        string="Màu lịch",
        compute="_compute_color",
        store=True,
        help="Màu trên Calendar theo trạng thái: xanh=hoàn thành, vàng=đang xử lý, xám=chưa bắt đầu, đỏ=quá hạn.",
    )
    recurring_id = fields.Many2one(
        "daily.task.recurring",
        string="Mẫu lặp",
        index=True,
        ondelete="set null",
        copy=False,
        help="Công việc được sinh tự động từ mẫu lặp (cron ~5h00 giờ VN).",
    )
    checklist_ids = fields.One2many(
        "daily.task.checklist.item",
        "task_id",
        string="Checklist",
    )
    description = fields.Html(
        string="Mô tả công việc",
        help="Mô tả chi tiết yêu cầu giao việc.",
    )
    assignee_user_id = fields.Many2one(
        "res.users",
        string="User người nhận",
        related="assignee_id.employee_id.user_id",
        store=True,
        readonly=True,
        help="User Odoo gắn với người phụ trách của đúng công việc này.",
    )

    _recurring_assign_date_uniq = models.Constraint(
        "unique(recurring_id, assign_date)",
        "Công việc lặp này đã được tạo cho ngày đó.",
    )

    @api.depends("duration_minutes")
    def _compute_duration_hours(self):
        for rec in self:
            minutes = rec.duration_minutes or 0
            rec.duration_hours = round(minutes / 60.0, 2) if minutes else 0.0

    @api.constrains("duration_minutes")
    def _check_duration_minutes(self):
        for rec in self:
            if rec.duration_minutes is not None and rec.duration_minutes < 0:
                raise ValidationError("Thời gian thực hiện (phút) không được âm.")

    @api.constrains("completion_percent")
    def _check_completion_percent(self):
        for rec in self:
            pct = rec.completion_percent
            if pct is not None and (pct < 0 or pct > 100):
                raise ValidationError("% hoàn thành CV phải từ 0 đến 100.")

    @api.constrains("name", "assign_date", "deadline", "assignee_id")
    def _check_duplicate_personal_task(self):
        """Việc bổ sung (tự thêm ở bảng cá nhân / Plan cá nhân) không được trùng nội dung với việc
        đã có của cùng người trong cùng khoảng thời gian (kể cả việc Plan tổng đã áp xuống).
        Không trùng → tự hiện ở Plan cá nhân và Plan tổng."""
        def norm(text):
            return " ".join((text or "").split()).casefold()

        for rec in self:
            if (
                rec.assign_line_id
                or rec.recurring_id
                or not rec.assignee_id
                or getattr(rec, "lug_origin_project_id", False)
                or getattr(rec, "lug_origin_stage_task_id", False)
                or getattr(rec, "lug_origin_project_task_id", False)
            ):
                continue
            key = norm(rec.name)
            if not key:
                continue
            start = rec.assign_date or rec.deadline
            end = rec.deadline or rec.assign_date
            # So tên đã chuẩn hóa (bỏ khoảng trắng thừa, không phân biệt hoa/thường)
            first_word = key.split(" ")[0]
            others = self.sudo().search([
                ("id", "!=", rec.id),
                ("assignee_id", "=", rec.assignee_id.id),
                ("name", "ilike", first_word),
            ])
            today = fields.Date.context_today(self)
            states = dict(self._fields["state"].selection)
            for other in others:
                if norm(other.name) != key:
                    continue
                # Việc đã hoàn thành → vẫn cho phân lịch lại
                if other.state == "done":
                    continue
                o_start = other.assign_date or other.deadline
                o_end = other.deadline or other.assign_date
                overlap = not (start and end and o_start and o_end) or (start <= o_end and o_start <= end)
                if overlap:
                    src = "Plan tổng" if other.assign_line_id else ("Công việc lặp" if other.recurring_id else "bảng cá nhân")
                    state_label = states.get(other.state, "")
                    if other.deadline and other.deadline < today:
                        state_label += " · Trễ hạn"
                    raise ValidationError(
                        "Trùng công việc: «%s» đã có trong %s của %s (%s → %s) — trạng thái: %s.\n"
                        "Không thêm việc trùng nội dung — hãy cập nhật việc có sẵn."
                        % (
                            rec.name,
                            src,
                            rec.assignee_id.name or "",
                            o_start.strftime("%d/%m/%Y") if o_start else "…",
                            o_end.strftime("%d/%m/%Y") if o_end else "…",
                            state_label,
                        )
                    )

    @api.constrains("work_group_id", "department_id", "assignee_user_id")
    def _check_work_group_department(self):
        if self.env.context.get("skip_work_group_user_check"):
            return
        for rec in self:
            group = rec.work_group_id
            if not group:
                continue
            if (
                rec.department_id
                and group.department_id
                and group.department_id != rec.department_id
            ):
                raise ValidationError(
                    "Hạng mục «%s» không thuộc phòng ban của công việc."
                    % (group.name or "")
                )
            # Việc tạo từ bảng Phân công: quản lý gán người → không bắt User áp dụng hạng mục
            if rec.assign_line_id or self.env.context.get("from_daily_task_assign"):
                continue
            if rec.assignee_user_id and not group.is_user_applicable(rec.assignee_user_id):
                raise ValidationError(
                    "Hạng mục «%s» không áp dụng cho người phụ trách này."
                    % (group.name or "")
                )

    def _is_work_completed(self):
        """Đã hoàn thành: trạng thái Done hoặc % = 100."""
        self.ensure_one()
        return self.state == "done" or int(self.completion_percent or 0) >= 100

    @api.depends("deadline", "state", "completion_percent")
    def _compute_is_overdue(self):
        today = fields.Date.context_today(self)
        for rec in self:
            rec.is_overdue = bool(
                rec.deadline
                and not rec._is_work_completed()
                and rec.deadline < today
            )

    @api.depends("state", "is_overdue", "deadline", "completion_percent")
    def _compute_kanban_column(self):
        today = fields.Date.context_today(self)
        upcoming_days = 7
        for rec in self:
            if rec.state == "done" or int(rec.completion_percent or 0) >= 100:
                rec.kanban_column = "done"
            elif rec.is_overdue:
                rec.kanban_column = "overdue"
            elif rec.deadline:
                delta = (rec.deadline - today).days
                if 0 <= delta <= upcoming_days:
                    rec.kanban_column = "upcoming"
                elif rec.state == "in_progress":
                    rec.kanban_column = "in_progress"
                else:
                    rec.kanban_column = "not_started"
            elif rec.state == "in_progress":
                rec.kanban_column = "in_progress"
            else:
                rec.kanban_column = "not_started"

    def _inverse_kanban_column(self):
        """Kéo thẻ / chọn cột: map sang state, tránh vòng lặp compute ↔ inverse."""
        if self.env.context.get("skip_kanban_column_inverse"):
            return
        for rec in self:
            col = rec.kanban_column
            vals = {}
            if col == "done":
                if rec.state != "done":
                    vals["state"] = "done"
                if int(rec.completion_percent or 0) < 100:
                    vals["completion_percent"] = 100
            elif col == "in_progress":
                if rec.state != "in_progress":
                    vals["state"] = "in_progress"
            elif col == "not_started":
                if rec.state != "not_started":
                    vals["state"] = "not_started"
            elif col in ("upcoming", "overdue") and rec.state == "done":
                vals["state"] = "in_progress"
            if vals:
                rec.with_context(skip_kanban_column_inverse=True).write(vals)

    @api.depends("deadline")
    def _compute_days_to_deadline(self):
        today = fields.Date.context_today(self)
        for rec in self:
            if not rec.deadline:
                rec.days_to_deadline = 0
            else:
                rec.days_to_deadline = (rec.deadline - today).days

    def _is_overdue_today(self):
        """Quá hạn đang mở: đã qua hạn và chưa hoàn thành (cho KPI / nhắc mail)."""
        self.ensure_one()
        return (not self._is_work_completed()) and self._days_past_deadline() > 0

    def _days_past_deadline(self):
        """Số ngày đã trễ so với hạn theo ngày hôm nay (việc chưa HT)."""
        self.ensure_one()
        if not self.deadline:
            return 0
        today = fields.Date.context_today(self)
        if self.deadline >= today:
            return 0
        return (today - self.deadline).days

    def _completion_reference_date(self):
        """Mốc cột Quá hạn: ngày bấm HT (không chạy tiếp theo hôm nay)."""
        self.ensure_one()
        if not self._is_work_completed():
            return fields.Date.context_today(self)
        if self.date_done:
            return self.date_done
        # Việc HT cũ chưa có date_done: chốt theo ngày ghi cuối, không lấy hôm nay
        if self.write_date:
            return fields.Datetime.context_timestamp(self, self.write_date).date()
        return False

    def _overdue_days(self):
        """
        Số ngày trễ hiển thị cột Quá hạn.
        - Chưa HT: so hạn với hôm nay.
        - Đã HT (Done hoặc 100%): so hạn với ngày bấm hoàn thành — dừng, không cộng thêm.
        """
        self.ensure_one()
        if not self.deadline:
            return 0
        ref = self._completion_reference_date()
        if not ref:
            return 0
        if self.deadline >= ref:
            return 0
        return (ref - self.deadline).days

    def _overdue_label(self):
        """Nhãn cột Quá hạn."""
        self.ensure_one()
        days = self._overdue_days()
        if not days:
            return ""
        if self._is_work_completed():
            return "Hoàn thành trễ %s ngày" % days
        return "Trễ hạn %s ngày" % days

    def _is_today_work(self, today=None):
        """
        Việc «đúng ngày hôm nay»: hạn hoàn thành = hôm nay, chưa hoàn thành.
        """
        self.ensure_one()
        today = today or fields.Date.context_today(self)
        if self.state == "done":
            return False
        return bool(self.deadline and self.deadline == today)

    @api.model
    def _today_tasks_for_user(self):
        """Việc hôm nay của NV đang đăng nhập (cùng scope Nhập công việc)."""
        today = fields.Date.context_today(self)
        emp = self._my_hr_employee()
        if not emp:
            return self.browse()
        tasks = self.search(
            [
                ("assignee_id.employee_id", "=", emp.id),
                ("deadline", "=", today),
                ("state", "!=", "done"),
            ],
            order="deadline asc, id desc",
        )
        self._refresh_overdue_flags(tasks)
        return tasks

    @api.model
    def count_today_tasks(self):
        """Số việc hạn đúng hôm nay (của user đang login)."""
        return len(self._today_tasks_for_user())

    @api.model
    def get_today_task_list(self):
        """Danh sách Công việc ngày hôm nay — tên + hạn (dd/mm/yyyy)."""
        today = fields.Date.context_today(self)
        tasks = self._today_tasks_for_user()
        rows = []
        for t in tasks:
            rows.append(
                {
                    "id": t.id,
                    "name": t.name or "",
                    "deadline": t.deadline.isoformat() if t.deadline else "",
                    "deadline_display": t.deadline.strftime("%d/%m/%Y")
                    if t.deadline
                    else "—",
                    "state": t.state,
                }
            )
        return {
            "today": today.isoformat(),
            "today_label": today.strftime("%d/%m/%Y"),
            "count": len(rows),
            "rows": rows,
        }

    @api.model
    def action_open_today_tasks(self):
        """Mở Nhập công việc → tab Danh sách công việc."""
        return {
            "type": "ir.actions.client",
            "tag": "daily_work_today",
            "name": "Công việc hôm nay",
            "target": "current",
            "context": {"daily_work_focus_board": True},
        }

    @api.depends("state", "is_overdue")
    def _compute_color(self):
        # Index khớp palette Odoo calendar (o_calendar_color_N):
        # 0 xám, 1 đỏ, 3 vàng, 10 xanh lá
        mapping = {
            "done": 10,  # Đã hoàn thành — xanh (giống badge)
            "in_progress": 3,  # Đang xử lý — vàng
            "not_started": 0,  # Chưa bắt đầu — xám
        }
        for rec in self:
            if rec.is_overdue:
                rec.color = 1  # Quá hạn — đỏ
            else:
                rec.color = mapping.get(rec.state, 0)

    def _can_update_task_state(self):
        """Cập nhật trạng thái / % HT: người nhận, người sửa, người giao, hoặc đã giao việc này."""
        self.ensure_one()
        if self._can_edit_task():
            return True
        if self._is_system_admin():
            return True
        if self.assigned_by_id and self.assigned_by_id.id == self.env.uid:
            return True
        emp = self.assignee_id.employee_id
        if emp and emp.id in (self._access_target_ids_sql("perm_assign") or []):
            return True
        return False

    def action_set_not_started(self):
        for rec in self:
            if not rec._can_update_task_state():
                raise AccessError("Bạn không được cập nhật trạng thái công việc này.")
        self.write({"state": "not_started"})

    def action_set_in_progress(self):
        for rec in self:
            if not rec._can_update_task_state():
                raise AccessError("Bạn không được cập nhật trạng thái công việc này.")
        self.write({"state": "in_progress"})

    def action_set_done(self):
        for rec in self:
            if not rec._can_update_task_state():
                raise AccessError("Bạn không được cập nhật trạng thái công việc này.")
        self.write({"state": "done", "completion_percent": 100})

    @api.model
    def _state_from_percent(self, pct):
        """% hoàn thành → trạng thái: 0 = Chưa bắt đầu, 1–99 = Đang xử lý, 100 = Đã hoàn thành."""
        if pct >= 100:
            return "done"
        if pct > 0:
            return "in_progress"
        return "not_started"

    _PLAN_LOCKED_FIELDS = ("name", "assign_date", "deadline", "work_group_id")

    def _check_plan_locked_vals(self, vals):
        """Chặn cá nhân đổi nội dung việc Plan tổng đã áp xuống (chỉ khi giá trị thật sự đổi)."""
        if self.env.su or self.env.context.get("from_daily_task_assign"):
            return
        keys = [k for k in self._PLAN_LOCKED_FIELDS if k in vals]
        if not keys:
            return
        for rec in self:
            if not rec._is_plan_locked():
                continue
            for k in keys:
                field = rec._fields[k]
                new = vals[k]
                if field.type == "date":
                    new = fields.Date.to_date(new) if new else False
                    old = rec[k] or False
                elif field.type == "many2one":
                    new = int(new) if new else False
                    old = rec[k].id or False
                else:
                    new = (new or "").strip()
                    old = (rec[k] or "").strip()
                if new != old:
                    raise AccessError(
                        "Việc «%s» được áp xuống từ Plan tổng — cá nhân không sửa được Tên / Ngày bắt đầu / "
                        "Deadline / Hạng mục. Bạn vẫn cập nhật được tiến độ, trạng thái, ghi chú." % rec.name
                    )

    def write(self, vals):
        vals = dict(vals)
        self._check_plan_locked_vals(vals)
        if "completion_percent" in vals:
            try:
                pct = int(vals.get("completion_percent") or 0)
            except (TypeError, ValueError):
                pct = 0
            if pct >= 100 or "state" not in vals:
                vals["state"] = self._state_from_percent(pct)
        if vals.get("state") == "done" and "completion_percent" not in vals:
            vals["completion_percent"] = 100
        # Việc bị QL trả lại: nhân viên làm xong lại (Hoàn thành) → bỏ nền cam
        if vals.get("state") == "done" and "manager_returned" not in vals:
            vals["manager_returned"] = False
        becoming_done = self.browse()
        if "state" in vals:
            new_state = vals.get("state")
            for rec in self:
                if rec.state != new_state and not rec._can_update_task_state():
                    raise AccessError("Bạn không được cập nhật trạng thái công việc này.")
            if new_state == "done":
                becoming_done = self.filtered(lambda t: t.state != "done")
                if becoming_done and "date_done" not in vals:
                    vals["date_done"] = fields.Date.context_today(self)
            elif "date_done" not in vals:
                # Mở lại việc đã HT → xóa mốc ngày hoàn thành
                if self.filtered(lambda t: t.state == "done"):
                    vals["date_done"] = False
            if new_state != "done" and "manager_confirmed" not in vals and self.filtered("manager_confirmed"):
                # Việc mở lại (không còn Hoàn thành) → quay về danh sách chưa kiểm tra
                vals.update({"manager_confirmed": False, "manager_confirmed_uid": False,
                             "manager_confirmed_date": False, "manager_eval_percent": 0})
        res = super().write(vals)
        if becoming_done:
            # Gửi thông báo / email cho người giao CHẠY NỀN (cron) — tránh chờ 2–5 giây khi bấm Hoàn thành
            becoming_done._queue_notify_assigner_done()
        if set(vals) & {"assign_date", "deadline", "assign_line_id", "recurring_id", "assignee_id"}:
            self.env["daily.task.plan.day"].sync_tasks(self)
        if not self.env.context.get("from_daily_task_assign"):
            self._push_to_plan_line(vals)
        return res

    # Liên kết 2 chiều Việc cá nhân ↔ Plan (dòng phân công)
    _PLAN_LINE_FIELDS = {"name": "name", "assign_date": "date_start", "deadline": "deadline"}

    def _push_to_plan_line(self, vals):
        """Sửa Tên / Ngày bắt đầu / Deadline ở bảng cá nhân → cập nhật dòng Plan tương ứng.

        Chỉ áp dụng dòng phân công mà người này là người phụ trách duy nhất (dòng chung của
        team chỉ quản lý sửa trên Plan). Không áp dụng việc sinh từ mẫu lặp hằng ngày.
        """
        changed = {k: v for k, v in vals.items() if k in self._PLAN_LINE_FIELDS}
        if not changed:
            return
        for task in self.sudo().filtered(lambda t: t.assign_line_id and not t.recurring_id):
            line = task.assign_line_id
            if line._responsible_users() != task.assignee_user_id:
                continue
            line_vals = {
                self._PLAN_LINE_FIELDS[k]: task[k]
                for k in changed
                if line[self._PLAN_LINE_FIELDS[k]] != task[k]
            }
            if line_vals:
                line.write(line_vals)

    def _assigner_uid(self):
        """UID người thật sự thao tác — không lấy OdooBot khi đang sudo()."""
        return (
            self.env.context.get("daily_task_assigner_uid")
            or (False if self.env.su else self.env.uid)
            or self.env.uid
        )

    @api.model
    def default_get(self, fields_list):
        """Mặc định: người phụ trách = user hiện tại, ngày giao = hôm nay."""
        res = super().default_get(fields_list)
        today = fields.Date.context_today(self)
        if "assign_date" in fields_list and not res.get("assign_date"):
            res["assign_date"] = today
        if "assigned_by_id" in fields_list and not res.get("assigned_by_id"):
            res["assigned_by_id"] = self.env.uid
        if "assignee_id" in fields_list and not res.get("assignee_id"):
            emp = self._my_hr_employee()
            if emp:
                bridge = (
                    self.env["daily.task.employee"]
                    .sudo()
                    .get_or_create_from_hr(emp.id)
                )
                if bridge:
                    res["assignee_id"] = bridge.id
        if "deadline" in fields_list and not res.get("deadline"):
            res["deadline"] = today
        return res

    @api.model_create_multi
    def create(self, vals_list):
        assigner = self._assigner_uid()
        today = fields.Date.context_today(self)
        for vals in vals_list:
            if not vals.get("assigned_by_id") and assigner:
                vals["assigned_by_id"] = assigner
            # Tránh default/sudo ghi OdooBot đè người giao thật
            if vals.get("assigned_by_id") in (1, False, None) and assigner and assigner != 1:
                vals["assigned_by_id"] = assigner
            # Nhập sẵn % khi tạo mà không chọn trạng thái → suy ra trạng thái theo %
            if vals.get("completion_percent") and not vals.get("state"):
                try:
                    vals["state"] = self._state_from_percent(int(vals["completion_percent"]))
                except (TypeError, ValueError):
                    pass
            if vals.get("state") == "done" and not vals.get("date_done"):
                vals["date_done"] = today
        records = super().create(vals_list)
        # Việc cá nhân tự nhập → hiện trên Plan công việc (ô 'x' theo Ngày bắt đầu → Deadline)
        self.env["daily.task.plan.day"].sync_tasks(
            records.filtered(lambda t: not t.recurring_id)
        )
        return records

    def _assignee_user(self):
        """User của người được giao — đọc SQL tránh HR ACL chặn."""
        self.ensure_one()
        hr = self.assignee_id.employee_id
        if not hr:
            return self.env["res.users"]
        self.env.cr.execute(
            """
            SELECT e.user_id
              FROM hr_employee e
             WHERE e.id = %s
               AND e.user_id IS NOT NULL
            """,
            (hr.id,),
        )
        row = self.env.cr.fetchone()
        if not row or not row[0]:
            return self.env["res.users"]
        return self.env["res.users"].sudo().browse(row[0]).exists()

    def _get_assign_bot_user(self):
        bot_user = self.env.ref(
            "daily_work_task.user_bot_assign_task", raise_if_not_found=False
        )
        if not bot_user:
            bot_user = self.env.ref("base.user_root", raise_if_not_found=False)
        return bot_user

    def _ensure_assign_bot_avatar(self, bot_user):
        """Mượn avatar bot duyệt đơn (nếu có) — không phụ thuộc module khác."""
        if not bot_user or not bot_user.partner_id or bot_user.partner_id.image_1920:
            return
        src = self.env.ref(
            "business_discuss_bots.partner_bot_approval", raise_if_not_found=False
        )
        if src and src.image_1920:
            bot_user.partner_id.sudo().write({"image_1920": src.image_1920})

    def _post_assign_bot_discuss_message(self, recipient_user, body):
        """Discuss DM từ OdooBot Giao việc (cùng kiểu OdooBot Duyệt đơn)."""
        Message = self.env["mail.message"]
        if not recipient_user or recipient_user.share or not recipient_user.partner_id:
            return Message
        bot_user = self._get_assign_bot_user()
        if not bot_user or not bot_user.partner_id:
            return Message
        self._ensure_assign_bot_avatar(bot_user)
        bot_partner = bot_user.partner_id
        try:
            with self.env.cr.savepoint():
                chat = (
                    self.env["discuss.channel"]
                    .sudo()
                    .with_user(recipient_user)
                    ._get_or_create_chat([bot_partner.id], pin=True)
                )
                # Ghim chat cho người nhận + cập nhật interest để hiện trên Discuss
                member = chat.sudo().channel_member_ids.filtered(
                    lambda m: m.partner_id == recipient_user.partner_id
                )[:1]
                if member:
                    member.write(
                        {
                            "unpin_dt": False,
                            "last_interest_dt": fields.Datetime.now(),
                        }
                    )
                msg = (
                    chat.with_user(bot_user)
                    .sudo()
                    .with_context(business_bot_skip_apply_logic=True)
                    .message_post(
                        body=body,
                        message_type="comment",
                        subtype_xmlid="mail.mt_comment",
                        author_id=bot_partner.id,
                    )
                )
                # Broadcast để systray/Discuss nhận tin ngay (kể cả user đang online)
                chat.sudo()._broadcast(recipient_user.partner_id.ids)
                if member:
                    try:
                        from odoo.addons.mail.tools.discuss import Store

                        payload = {
                            "channel_id": chat.id,
                            "data": Store(bus_channel=member._bus_channel())
                            .add(chat)
                            .add(member, "unpin_dt")
                            .get_result(),
                        }
                        member._bus_send("discuss.channel/joined", payload)
                    except Exception:
                        _logger.debug(
                            "daily_work_task: bus joined skip channel=%s", chat.id,
                            exc_info=True,
                        )
                return msg
        except PG_CONCURRENCY_EXCEPTIONS_TO_RETRY:
            raise
        except Exception:
            _logger.exception(
                "daily_work_task: Discuss DM giao việc thất bại user_id=%s",
                recipient_user.id,
            )
            return Message

    def _assign_task_detail_button_markup(self, label="Xem chi tiết"):
        """Nút Discuss dẫn tới form công việc được giao (Odoo 19 SPA)."""
        self.ensure_one()
        path = "/odoo/daily.task/%s" % self.id
        return Markup(
            '<a href="{href}" target="_self" '
            'data-oe-model="daily.task" data-oe-id="{res_id}" '
            'style="display:inline-block;margin-top:10px;padding:8px 18px;'
            'background-color:#714B67;cursor:pointer;color:#ffffff;'
            'border-radius:6px;text-decoration:none;font-weight:600;'
            'font-size:14px;line-height:1.2;">{label}</a>'
        ).format(
            href=escape(path),
            res_id=self.id,
            label=escape(label),
        )

    def _notify_assignee_assigned(self):
        """Thông báo Discuss/Inbox/Activity khi giao việc (giống OdooBot Duyệt đơn)."""
        # Email đưa vào hàng đợi (cron gửi) — không gửi SMTP ngay làm chậm nút Lưu
        for task in self.with_context(mail_notify_force_send=False):
            try:
                # Savepoint: lỗi thông báo không làm hỏng transaction lưu việc
                with self.env.cr.savepoint():
                    recipient = task._assignee_user()
                    assigner = task.assigned_by_id or self.env.user
                    if not recipient or not recipient.partner_id:
                        _logger.warning(
                            "daily_work_task: bỏ qua notify task_id=%s — NV chưa gắn User",
                            task.id,
                        )
                        continue

                    assigner_name = assigner.name or "—"
                    deadline = (
                        task.deadline.strftime("%d/%m/%Y") if task.deadline else "—"
                    )
                    assign_date = (
                        task.assign_date.strftime("%d/%m/%Y")
                        if task.assign_date
                        else "—"
                    )
                    priority = dict(task._fields["priority"].selection).get(
                        task.priority, ""
                    ) or "—"
                    note = (task.note or "").strip() or "—"
                    dept = (
                        task.department_id.display_name if task.department_id else "—"
                    )
                    detail_btn = task._assign_task_detail_button_markup("Xem chi tiết")

                    body_assignee = Markup(
                        "<b>CÔNG VIỆC ĐƯỢC GIAO</b><br/>"
                        "Người giao: <b>{assigner}</b><br/>"
                        "Công việc: <b>{name}</b><br/>"
                        "Ngày giao: <b>{assign_date}</b><br/>"
                        "Hạn hoàn thành: <b>{deadline}</b><br/>"
                        "Ưu tiên: <b>{priority}</b><br/>"
                        "Bộ phận: <b>{dept}</b><br/>"
                        "Ghi chú: <b>{note}</b><br/><br/>"
                        "Vào menu <b>Công việc hàng ngày → Nhân viên nhập CV</b> "
                        "để xử lý, hoặc mở trực tiếp bên dưới.<br/>"
                        "{detail_btn}"
                    ).format(
                        assigner=escape(str(assigner_name)),
                        name=escape(str(task.name or "")),
                        assign_date=escape(assign_date),
                        deadline=escape(deadline),
                        priority=escape(str(priority)),
                        dept=escape(str(dept)),
                        note=escape(str(note)),
                        detail_btn=detail_btn,
                    )

                    # Chỉ người được giao nhận Discuss / Inbox / Activity
                    # (không gửi tin xác nhận cho người giao hay user khác)
                    task._post_assign_bot_discuss_message(recipient, body_assignee)
                    bot_user = task._get_assign_bot_user()
                    task.sudo().message_post(
                        body=body_assignee,
                        partner_ids=recipient.partner_id.ids,
                        message_type="notification",
                        subtype_xmlid="mail.mt_note",
                        author_id=bot_user.partner_id.id
                        if bot_user and bot_user.partner_id
                        else None,
                    )
                    if recipient != assigner:
                        Zalo = self.env["daily.task.zalo"]
                        Zalo.notify_employee(
                            task.assignee_id.employee_id,
                            Zalo.tpl_assigned(task, assigner_name),
                        )
                    act_type = self.env.ref(
                        "daily_work_task.mail_act_daily_task_assigned",
                        raise_if_not_found=False,
                    )
                    if act_type:
                        task.sudo().activity_schedule(
                            act_type_xmlid="daily_work_task.mail_act_daily_task_assigned",
                            user_id=recipient.id,
                            summary="Công việc được giao: %s" % (task.name or ""),
                            note=body_assignee,
                            date_deadline=task.deadline
                            or fields.Date.context_today(task),
                        )
            except PG_CONCURRENCY_EXCEPTIONS_TO_RETRY:
                # Xung đột cập nhật đồng thời (Discuss) → để Odoo tự thử lại request
                raise
            except Exception:
                _logger.exception(
                    "daily_work_task: thông báo giao việc thất bại task_id=%s",
                    task.id,
                )

    def _queue_notify_assigner_done(self):
        if not self.ids:
            return
        self.env.cr.execute(
            "UPDATE daily_task SET notify_done_pending = TRUE WHERE id IN %s", (tuple(self.ids),)
        )
        self.invalidate_recordset(["notify_done_pending"])
        cron = self.env.ref("daily_work_task.ir_cron_daily_work_notify_done", raise_if_not_found=False)
        if cron:
            cron.sudo()._trigger()
        else:
            self._notify_assigner_done()

    @api.model
    def cron_notify_assigner_done(self):
        """Cron: gửi thông báo «Công việc đã hoàn thành» cho người giao (việc đang chờ gửi)."""
        tasks = self.sudo().search([("notify_done_pending", "=", True)], limit=200)
        if not tasks:
            return
        self.env.cr.execute(
            "UPDATE daily_task SET notify_done_pending = FALSE WHERE id IN %s", (tuple(tasks.ids),)
        )
        tasks.invalidate_recordset(["notify_done_pending"])
        tasks.filtered(lambda t: t.state == "done")._notify_assigner_done()
        if len(tasks) == 200:
            self.env.ref("daily_work_task.ir_cron_daily_work_notify_done")._trigger()

    def _done_notify_managers(self):
        """Quản lý nhận thông báo hoàn thành: User quản lý hạng mục (kể cả hạng mục cùng tên
        trong phòng ban, vd «1. Camera» ↔ «Camera»); hạng mục chưa có → User quản lý team."""
        self.ensure_one()
        wg = self.sudo().work_group_id
        if not wg:
            return self.env["res.users"]
        managers = wg.category_manager_ids
        if not managers:
            key = " ".join(wg._norm_category_name(wg.name or "").split()).casefold()
            siblings = wg.search([("department_id", "=", wg.department_id.id), ("id", "!=", wg.id)])
            managers = siblings.filtered(
                lambda g: " ".join(g._norm_category_name(g.name or "").split()).casefold() == key
            ).mapped("category_manager_ids")
        if not managers:
            managers = wg.team_id.manager_ids
        return managers

    def _notify_assigner_done(self):
        """Thông báo OdooBot (Discuss/Inbox) khi việc được hoàn thành cho:
        người giao việc + User quản lý hạng mục (không gửi cho chính người làm)."""
        for task in self:
            try:
                assignee = task._assignee_user()
                recipients = (task.assigned_by_id | task._done_notify_managers()).filtered(
                    lambda u: u.active and not u.share and u.partner_id
                )
                if assignee:
                    recipients -= assignee
                if not recipients:
                    continue
                assignee_name = (
                    (assignee.name if assignee else None)
                    or (task.assignee_id.name if task.assignee_id else None)
                    or "—"
                )
                deadline = (
                    task.deadline.strftime("%d/%m/%Y") if task.deadline else "—"
                )
                done_date = fields.Date.context_today(task).strftime("%d/%m/%Y")
                detail_btn = task._assign_task_detail_button_markup("Xem chi tiết")
                body = Markup(
                    "<b>CÔNG VIỆC ĐÃ HOÀN THÀNH</b><br/>"
                    "Người thực hiện: <b>{assignee}</b><br/>"
                    "Công việc: <b>{name}</b><br/>"
                    "Hạng mục: <b>{category}</b><br/>"
                    "Hạn: <b>{deadline}</b><br/>"
                    "Ngày hoàn thành: <b>{done_date}</b><br/>"
                    "{detail_btn}"
                ).format(
                    assignee=escape(str(assignee_name)),
                    name=escape(str(task.name or "")),
                    category=escape(str(task.sudo().work_group_id.name or "—")),
                    deadline=escape(deadline),
                    done_date=escape(done_date),
                    detail_btn=detail_btn,
                )
                for user in recipients:
                    task._post_assign_bot_discuss_message(user, body)
                Zalo = self.env["daily.task.zalo"]
                zalo_msg = Zalo.tpl_done(task, assignee_name)
                for user in recipients:
                    Zalo.notify_user(user, zalo_msg)
                bot_user = task._get_assign_bot_user()
                # Không gửi email khi hoàn thành: chỉ ghi chú vào chatter (không partner_ids),
                # người giao vẫn nhận Discuss/Inbox (bot) + Zalo ở trên.
                task.sudo().with_context(mail_notify_force_send=False).message_post(
                    body=body,
                    message_type="notification",
                    subtype_xmlid="mail.mt_note",
                    author_id=bot_user.partner_id.id
                    if bot_user and bot_user.partner_id
                    else None,
                )
            except Exception:
                _logger.exception(
                    "daily_work_task: thông báo hoàn thành thất bại task_id=%s",
                    task.id,
                )

    @api.model
    def cron_recompute_overdue(self):
        """Cập nhật cờ quá hạn mỗi ngày (phụ thuộc ngày hiện tại)."""
        tasks = self.search([("state", "!=", "done")])
        tasks._compute_is_overdue()
        tasks._compute_color()
        done = self.search([("state", "=", "done"), ("is_overdue", "=", True)])
        if done:
            done._compute_is_overdue()
            done._compute_color()
        # Đảm bảo ghi xuống DB (field store)
        (tasks | done).flush_recordset(["is_overdue", "color", "kanban_column"])
        return True

    @api.model
    def _refresh_overdue_flags(self, tasks=None):
        """Đồng bộ cờ quá hạn trước khi trả API / mở bảng tháng."""
        if tasks is None:
            self.cron_recompute_overdue()
            return self.browse()
        todo = tasks.filtered(lambda t: t.state != "done") | tasks.filtered("is_overdue")
        if todo:
            todo._compute_is_overdue()
            todo._compute_color()
            todo.flush_recordset(["is_overdue", "color", "kanban_column"])
        return tasks

    @api.model
    def get_overdue_tasks(self, assignee_id=False):
        domain = [("is_overdue", "=", True)]
        if assignee_id:
            domain.append(("assignee_id", "=", int(assignee_id)))
        return self.search(domain, order="deadline asc")

    @api.model
    def cron_send_overdue_reminders(self):
        """Giữ tương thích — chuyển sang nhắc sáng (tới hạn / quá hạn / đang làm)."""
        return self.cron_send_morning_reminders()

    @api.model
    def _assignee_email(self, assignee):
        """Email nhận nhắc: bridge → HR work/private → user."""
        if not assignee:
            return False
        if assignee.email and "@" in assignee.email:
            return assignee.email
        hr = assignee.employee_id
        if not hr:
            return False
        return (
            hr.work_email
            or hr.private_email
            or (hr.user_id.email if hr.user_id else False)
            or False
        )

    @api.model
    def cron_send_afternoon_reminders(self):
        """Cron 16h00 VN: nhắc lại qua Zalo (không gửi mail lần nữa) các việc quá hạn / sắp tới hạn / đang làm."""
        return self.cron_send_morning_reminders(afternoon=True)

    @api.model
    def cron_send_morning_reminders(self, afternoon=False):
        """Cron ~8h00 VN: mail + Zalo nhắc việc tới hạn / quá hạn / đang làm theo từng NV."""
        self.cron_recompute_overdue()
        today = fields.Date.context_today(self)
        Task = self.sudo()
        overdue = Task.search(
            [("is_overdue", "=", True)], order="deadline asc, id asc"
        )
        due_today = Task.search(
            [
                ("deadline", "=", today),
                ("state", "!=", "done"),
            ],
            order="priority asc, id asc",
        )
        in_progress = Task.search(
            [("state", "=", "in_progress")], order="deadline asc, id asc"
        )
        soon = Task.search(
            [
                ("deadline", ">=", today),
                ("deadline", "<=", today + timedelta(days=2)),
                ("state", "!=", "done"),
            ],
            order="deadline asc, id asc",
        )
        all_tasks = overdue | due_today | in_progress | soon
        if not all_tasks:
            return True

        by_assignee = {}
        for task in all_tasks:
            by_assignee.setdefault(task.assignee_id, Task.browse())
            by_assignee[task.assignee_id] |= task

        Mail = self.env["mail.mail"].sudo()
        for assignee, _bundle in by_assignee.items():
            email = self._assignee_email(assignee)
            a_overdue = overdue.filtered(lambda t: t.assignee_id == assignee)
            a_due = due_today.filtered(lambda t: t.assignee_id == assignee)
            a_progress = in_progress.filtered(lambda t: t.assignee_id == assignee)
            a_soon = soon.filtered(lambda t: t.assignee_id == assignee)
            if not (a_overdue or a_due or a_progress or a_soon):
                continue
            # Zalo 8h00: chỉ việc cá nhân của từng người — quá hạn + sắp tới hạn + đang làm
            Zalo = self.env["daily.task.zalo"]
            Zalo.notify_employee(
                assignee.employee_id,
                Zalo.tpl_morning(assignee.name, a_progress, a_soon, today, a_overdue, afternoon),
            )
            if afternoon or not (email and (a_overdue or a_due or a_progress)):
                continue
            body = self._build_morning_reminder_email_body(
                assignee, a_overdue, a_due, a_progress
            )
            unique_n = len(a_overdue | a_due | a_progress)
            Mail.create(
                {
                    "subject": "[Nhắc việc] Bạn có %s công việc cần chú ý hôm nay"
                    % unique_n,
                    "body_html": body,
                    "email_to": email,
                    "auto_delete": True,
                }
            ).send()
        return True

    @api.model
    def _email_task_rows_html(self, tasks):
        rows = []
        for task in tasks:
            rows.append(
                "<tr>"
                "<td style='padding:6px;border:1px solid #ddd;'>%s</td>"
                "<td style='padding:6px;border:1px solid #ddd;'>%s</td>"
                "<td style='padding:6px;border:1px solid #ddd;'>%s</td>"
                "<td style='padding:6px;border:1px solid #ddd;'>%s</td>"
                "</tr>"
                % (
                    escape(str(task.name or "")),
                    escape(
                        task.deadline.strftime("%d/%m/%Y") if task.deadline else ""
                    ),
                    escape(
                        dict(task._fields["priority"].selection).get(
                            task.priority, ""
                        )
                        or ""
                    ),
                    escape(
                        dict(task._fields["state"].selection).get(task.state, "")
                        or ""
                    ),
                )
            )
        return "".join(rows)

    @api.model
    def _email_section_html(self, title, color, tasks):
        if not tasks:
            return ""
        return (
            "<h3 style='margin:16px 0 8px;color:%s;'>%s (%s)</h3>"
            "<table style='border-collapse:collapse;width:100%%;'>"
            "<thead><tr>"
            "<th style='padding:6px;border:1px solid #ddd;background:#f5f5f5;'>Tên công việc</th>"
            "<th style='padding:6px;border:1px solid #ddd;background:#f5f5f5;'>Hạn cuối</th>"
            "<th style='padding:6px;border:1px solid #ddd;background:#f5f5f5;'>Ưu tiên</th>"
            "<th style='padding:6px;border:1px solid #ddd;background:#f5f5f5;'>Trạng thái</th>"
            "</tr></thead><tbody>%s</tbody></table>"
        ) % (color, escape(title), len(tasks), self._email_task_rows_html(tasks))

    @api.model
    def _build_morning_reminder_email_body(
        self, assignee, overdue, due_today, in_progress
    ):
        name = escape(str(assignee.name or ""))
        sections = (
            self._email_section_html("Công việc quá hạn", "#dc2626", overdue)
            + self._email_section_html("Công việc tới hạn hôm nay", "#ea580c", due_today)
            + self._email_section_html("Công việc đang làm", "#2563eb", in_progress)
        )
        unique_n = len(overdue | due_today | in_progress)
        return (
            "<p>Xin chào <b>%s</b>,</p>"
            "<p>Bạn đang có <b>%s</b> công việc cần chú ý "
            "(tới hạn / quá hạn / đang làm). Vui lòng cập nhật:</p>"
            "%s"
            "<p>Trân trọng.</p>"
        ) % (name, unique_n, sections)

    @api.model
    def _build_overdue_email_body(self, employee, tasks):
        rows = self._email_task_rows_html(tasks)
        return (
            "<p>Xin chào <b>%s</b>,</p>"
            "<p>Bạn đang có <b>%s</b> công việc quá hạn. Vui lòng cập nhật:</p>"
            "<table style='border-collapse:collapse;width:100%%;'>"
            "<thead><tr>"
            "<th style='padding:6px;border:1px solid #ddd;background:#f5f5f5;'>Tên công việc</th>"
            "<th style='padding:6px;border:1px solid #ddd;background:#f5f5f5;'>Hạn cuối</th>"
            "<th style='padding:6px;border:1px solid #ddd;background:#f5f5f5;'>Ưu tiên</th>"
            "<th style='padding:6px;border:1px solid #ddd;background:#f5f5f5;'>Trạng thái</th>"
            "</tr></thead><tbody>%s</tbody></table>"
            "<p>Trân trọng.</p>"
        ) % (escape(str(employee.name or "")), len(tasks), rows)

    def action_open_form(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "daily.task",
            "res_id": self.id,
            "view_mode": "form",
            "target": "current",
        }

    @api.model
    def export_my_tasks_xlsx(self, ids, title=""):
        """Xuất danh sách công việc đang hiển thị (đúng thứ tự ids) ra file Excel.
        Trả về {filename, data} với data là base64. Chỉ xuất việc người dùng được xem."""
        import base64
        import io

        import xlsxwriter

        records = self.browse([int(i) for i in (ids or [])]).exists()
        order = {rid: idx for idx, rid in enumerate(int(i) for i in ids or [])}
        records = records.sorted(key=lambda r: order.get(r.id, 0))
        output = io.BytesIO()
        wb = xlsxwriter.Workbook(output, {"in_memory": True})
        ws = wb.add_worksheet("Danh sách công việc")
        head = wb.add_format({
            "bold": True, "border": 1, "bg_color": "#DCFCE7", "align": "center",
            "valign": "vcenter", "text_wrap": True,
        })
        cell = wb.add_format({"border": 1, "valign": "top", "text_wrap": True})
        center = wb.add_format({"border": 1, "align": "center", "valign": "top"})
        num = wb.add_format({"border": 1, "align": "center", "valign": "top", "num_format": "0.##"})
        title_fmt = wb.add_format({"bold": True, "font_size": 15, "align": "center", "valign": "vcenter"})
        total_fmt = wb.add_format({"bold": True, "border": 1, "align": "center", "bg_color": "#F1F5F9", "num_format": "0.##"})
        headers = [
            "STT", "Hạng mục", "Tên công việc", "Ngày bắt đầu", "Deadline", "Ngày hoàn thành",
            "Mức ưu tiên", "Thời gian (phút)",
            "Tổng TG (giờ)", "% hoàn thành CV", "Trạng thái công việc", "Ghi chú",
        ]
        ws.merge_range(0, 0, 0, len(headers) - 1, title or "DANH SÁCH CÔNG VIỆC", title_fmt)
        ws.set_row(0, 26)
        for col, text in enumerate(headers):
            ws.write(2, col, text, head)
        ws.set_row(2, 32)
        row = 3
        total_hours = 0.0
        total_minutes = 0
        for idx, rec in enumerate(records, 1):
            d = rec._to_manager_dict()
            detail = (d.get("work_group_task_name") or "").strip()
            if d.get("team_work_no_detail") or detail.lower() == (d.get("name") or "").strip().lower():
                detail = ""
            category = d.get("work_group_label") or d.get("category_name") or ""
            ws.write(row, 0, idx, center)
            ws.write(row, 1, category + ("\n" + detail if detail else ""), cell)
            ws.write(row, 2, d.get("name") or "", cell)
            ws.write(row, 3, d.get("assign_date_display") or "", center)
            ws.write(row, 4, d.get("deadline_display") or "", center)
            ws.write(row, 5, d.get("date_done_display") or "", center)
            ws.write(row, 6, d.get("priority_label") or "", center)
            ws.write_number(row, 7, int(d.get("duration_minutes") or 0), num)
            ws.write_number(row, 8, float(d.get("duration_hours") or 0.0), num)
            ws.write_number(row, 9, int(d.get("completion_percent") or 0), num)
            ws.write(row, 10, d.get("state_label") or "", center)
            ws.write(row, 11, d.get("note") or "", cell)
            total_hours += float(d.get("duration_hours") or 0.0)
            total_minutes += int(d.get("duration_minutes") or 0)
            row += 1
        ws.merge_range(row, 0, row, 6, "Tổng", total_fmt)
        ws.write_number(row, 7, total_minutes, total_fmt)
        ws.write_number(row, 8, round(total_hours, 2), total_fmt)
        ws.write(row, 9, "", total_fmt)
        ws.write(row, 10, "", total_fmt)
        ws.write(row, 11, "", total_fmt)
        widths = [6, 24, 40, 14, 14, 16, 14, 14, 12, 14, 20, 30]
        for col, w in enumerate(widths):
            ws.set_column(col, col, w)
        ws.freeze_panes(3, 0)
        wb.close()
        return {
            "filename": "Danh_sach_cong_viec.xlsx",
            "data": base64.b64encode(output.getvalue()).decode(),
        }

    def _to_manager_dict(self):
        self.ensure_one()
        minutes = int(self.duration_minutes or 0)
        hours = float(self.duration_hours or 0.0)
        wg = self.sudo().work_group_id
        overdue_days = self._overdue_days()
        active_overdue = (not self._is_work_completed()) and overdue_days > 0

        # User áp dụng hạng mục (cấu hình Phòng ban → Hạng mục)
        detail_users = wg.detail_user_ids if wg else self.env["res.users"]
        check_users = wg.detail_check_user_ids if wg else self.env["res.users"]
        total_users = wg.total_user_ids if wg else self.env["res.users"]
        # User chi tiết: ưu tiên cấu hình hạng mục; trống → người thực hiện
        if detail_users:
            user_detail_ids = detail_users.ids
            user_detail_names = detail_users.mapped("name")
        else:
            assignee_user = (
                self.assignee_id.employee_id.user_id
                if self.assignee_id and self.assignee_id.employee_id
                else False
            )
            if assignee_user:
                user_detail_ids = [assignee_user.id]
                user_detail_names = [assignee_user.name or self.assignee_id.name or ""]
            elif self.assignee_id:
                user_detail_ids = []
                user_detail_names = [self.assignee_id.name or ""] if self.assignee_id.name else []
            else:
                user_detail_ids = []
                user_detail_names = []

        # Deadline dạng chu kỳ (Hằng ngày / Tuần / Tháng) từ mẫu lặp
        cycle_labels = {
            "daily": "Hằng ngày",
            "weekly": "Tuần",
            "monthly": "Tháng",
            "yearly": "Cố định ngày",
        }
        rec = self.sudo().recurring_id
        if rec and rec.recurrence_type:
            deadline_period = cycle_labels.get(rec.recurrence_type, "")
            deadline_period_key = rec.recurrence_type
        else:
            deadline_period = ""
            deadline_period_key = ""

        return {
            "id": self.id,
            "name": self.name or "",
            "task_name": self.name or "",
            "assign_date": self.assign_date.isoformat() if self.assign_date else "",
            "assign_date_display": self.assign_date.strftime("%d/%m/%Y")
            if self.assign_date
            else "",
            "assigned_by_id": self.assigned_by_id.id if self.assigned_by_id else False,
            "assigned_by_name": self.assigned_by_id.name if self.assigned_by_id else "",
            # Việc do người khác giao: ẩn nút Chỉnh sửa trên Nhân viên nhập CV
            "can_edit_details": self._can_edit_task_details(),
            # Người nhận vẫn được sửa ghi chú trên bảng
            "can_edit_note": self._can_edit_task(),
            "can_delete": self._can_employee_delete_task(),
            "deadline": self.deadline.isoformat() if self.deadline else "",
            "deadline_display": self.deadline.strftime("%d/%m/%Y") if self.deadline else "",
            "deadline_period": deadline_period,
            "deadline_period_key": deadline_period_key,
            "department_id": self.department_id.id if self.department_id else False,
            "department_label": self.department_id.display_name if self.department_id else "",
            "assignee_id": self.assignee_id.id,
            "assignee_name": self.assignee_id.name or "",
            "hr_employee_id": self.assignee_id.employee_id.id
            if self.assignee_id.employee_id
            else False,
            "work_group_id": wg.id if wg else False,
            "work_group_label": (wg.name or "") if wg else "",
            "category_name": (wg.name or "") if wg else "",
            "work_group_task_name": (wg.task_name or "") if wg else "",
            "team_work_no_detail": bool(self.team_work_no_detail),
            "user_detail_ids": user_detail_ids,
            "user_detail_names": user_detail_names,
            "user_check_ids": check_users.ids,
            "user_check_names": check_users.mapped("name"),
            "user_total_ids": total_users.ids,
            "user_total_names": total_users.mapped("name"),
            "duration_minutes": minutes,
            "duration_hours": hours,
            "duration_hours_display": ("%.2f" % hours).rstrip("0").rstrip(".") or "0",
            "completion_percent": int(self.completion_percent or 0)
            if self.state != "done"
            else max(int(self.completion_percent or 0), 100),
            "priority": self.priority or "",
            "priority_label": dict(self._fields["priority"].selection).get(self.priority, "")
            or "",
            "state": self.state or "",
            "state_label": dict(self._fields["state"].selection).get(self.state, "") or "",
            "note": self.note or "",
            "manager_returned": bool(self.manager_returned),
            # Cột Quá hạn: đã HT → so ngày bấm HT với hạn; chưa HT → so hôm nay
            "is_overdue": overdue_days > 0,
            "is_active_overdue": active_overdue,
            "overdue_days": overdue_days,
            "date_done": self.date_done.isoformat() if self.date_done else "",
            "date_done_display": self.date_done.strftime("%d/%m/%Y") if self.date_done else "",
            "overdue_label": self._overdue_label(),
            "color": int(self.color or 0),
            "color_token": (
                "overdue"
                if active_overdue
                else (self.state or "not_started")
            ),
            "recurring_id": self.recurring_id.id if self.recurring_id else False,
            "is_from_recurring": bool(self.recurring_id),
            "progress": int(self.completion_percent or 0)
            if self.state != "done"
            else max(int(self.completion_percent or 0), 100),
            "discussion_count": 0,
            "discussion_unread": 0,
        }

    @api.model
    def _build_team_assign_rows(self, tasks):
        """Bảng Phân công Team: mỗi (nội dung × khu vực) một dòng.

        Khu vực lấy từ cấu hình Hạng mục (Miền Nam / ĐTT / Bắc / VPTT / VPMB).
        Người phụ trách + User chi tiết = user của khu vực đó.
        User kiểm tra = User Kiểm chi tiết (trống → User tổng).
        User phối hợp = User tổng (chỉ khi đã có User Kiểm chi tiết).
        """
        Users = self.env["res.users"]
        regions = (
            ("south_user_ids", "Miền Nam"),
            ("dtt_user_ids", "Miền ĐTT"),
            ("north_user_ids", "Miền Bắc"),
            ("vptt_user_ids", "VPTT"),
            ("vpmb_user_ids", "VPMB"),
        )
        seen = set()
        unique = self.env["daily.task"]
        for task in tasks:
            key = (
                task.work_group_id.id if task.work_group_id else 0,
                (task.name or "").strip().casefold(),
            )
            if key in seen:
                continue
            seen.add(key)
            unique |= task

        rows = []
        stt = 0
        for task in unique.sorted(
            key=lambda t: (
                (t.work_group_id.name or "").casefold(),
                (t.name or "").casefold(),
                t.id,
            )
        ):
            wg = task.sudo().work_group_id
            check = wg.detail_check_user_ids if wg else Users.browse()
            total = wg.total_user_ids if wg else Users.browse()
            if check:
                check_names = check.mapped("name")
                coord_names = total.mapped("name")
            else:
                check_names = total.mapped("name")
                coord_names = []

            category = (wg.name or "") if wg else ""
            content = task.name or ""
            note = task.note or ""
            emitted = False
            for field, label in regions:
                users = getattr(wg, field, Users.browse()) if wg else Users.browse()
                if not users:
                    continue
                emitted = True
                stt += 1
                names = users.mapped("name")
                rows.append(
                    {
                        "id": "%s-%s" % (task.id, field),
                        "task_id": task.id,
                        "stt": stt,
                        "category_name": category,
                        "task_name": content,
                        "region": label,
                        "assignee_names": names,
                        "user_detail_names": names,
                        "user_check_names": check_names,
                        "user_coord_names": coord_names,
                        "note": note,
                    }
                )
            if not emitted:
                detail = wg.detail_user_ids if wg else Users.browse()
                if detail:
                    names = detail.mapped("name")
                elif task.assignee_id:
                    names = [task.assignee_id.name or ""]
                else:
                    names = []
                stt += 1
                rows.append(
                    {
                        "id": "%s-none" % task.id,
                        "task_id": task.id,
                        "stt": stt,
                        "category_name": category,
                        "task_name": content,
                        "region": "—",
                        "assignee_names": names,
                        "user_detail_names": names,
                        "user_check_names": check_names,
                        "user_coord_names": coord_names,
                        "note": note,
                    }
                )
        return rows

    @api.model
    def _calendar_visible_domain(self):
        """Calendar To Do List: chỉ việc của user đang đăng nhập."""
        my = self._my_hr_employee()
        if my:
            return [("assignee_id.employee_id", "=", my.id)]
        # Fallback: bridge gắn HR của user login
        bridge = (
            self.env["daily.task.employee"]
            .sudo()
            .search([("employee_id.user_id", "=", self.env.user.id)], limit=1)
        )
        if bridge:
            return [("assignee_id", "=", bridge.id)]
        return [("id", "=", 0)]

    @api.model
    def get_fluent_calendar_data(self, year=None, month=None, department_id=None, search=None):
        """Dữ liệu Calendar Fluent: KPI + lưới tháng + sidebar (cá nhân)."""
        from calendar import monthrange

        today = fields.Date.context_today(self)
        year = int(year or today.year)
        month = int(month or today.month)
        last_day = monthrange(year, month)[1]
        start = fields.Date.to_date("%04d-%02d-01" % (year, month))
        end = fields.Date.to_date("%04d-%02d-%02d" % (year, month, last_day))

        domain = list(self._calendar_visible_domain())
        # Bỏ lọc phòng ban trên calendar cá nhân — chỉ việc của mình
        q = (search or "").strip()
        if q:
            domain += [
                "|",
                ("name", "ilike", q),
                ("note", "ilike", q),
            ]

        month_domain = domain + [
            ("deadline", ">=", start),
            ("deadline", "<=", end),
        ]
        tasks = self.search(month_domain, order="deadline asc, priority asc, id desc")

        by_day = {}
        for task in tasks:
            key = task.deadline.day
            by_day.setdefault(key, [])
            by_day[key].append(task._to_manager_dict())

        # KPI trong phạm vi việc của user hiện tại
        all_visible = self.search(domain)
        total = len(all_visible)
        done = len(all_visible.filtered(lambda t: t.state == "done"))
        in_progress = len(all_visible.filtered(lambda t: t.state == "in_progress"))
        overdue = len(all_visible.filtered(lambda t: t.is_overdue))
        today_tasks_rs = all_visible.filtered(lambda t: t.deadline == today)
        completion = int(round((done * 100.0 / total), 0)) if total else 0

        upcoming = self.search(
            domain
            + [
                ("deadline", ">", today),
                ("state", "!=", "done"),
            ],
            order="deadline asc",
            limit=20,
        )
        overdue_list = self.search(
            domain + [("is_overdue", "=", True)],
            order="deadline asc",
            limit=20,
        )
        today_list = self.search(
            domain + [("deadline", "=", today)],
            order="priority asc, id desc",
            limit=20,
        )

        my = self._my_hr_employee()
        my_dept = my.department_id if my else False
        departments = []
        if my_dept:
            departments = [{"id": my_dept.id, "name": my_dept.display_name or ""}]

        return {
            "year": year,
            "month": month,
            "today": today.isoformat(),
            "today_display": today.strftime("%d/%m/%Y"),
            "month_label": "Tháng %s, %s" % (month, year),
            "days_in_month": last_day,
            "first_weekday": start.weekday(),  # Mon=0 … Sun=6
            "by_day": {str(k): v for k, v in by_day.items()},
            "kpi": {
                "total": total,
                "today": len(today_tasks_rs),
                "in_progress": in_progress,
                "completion_rate": completion,
                "overdue": overdue,
            },
            "sidebar": {
                "today": [t._to_manager_dict() for t in today_list],
                "overdue": [t._to_manager_dict() for t in overdue_list],
                "upcoming": [t._to_manager_dict() for t in upcoming],
            },
            "departments": departments,
            "states": [
                {"value": k, "label": v}
                for k, v in self._fields["state"].selection
            ],
            # Calendar cá nhân: user nhập việc cho chính mình
            "can_create": True,
            "my_employee_id": my.id if my else False,
        }

    @api.model
    def action_open_daily_work_home(self):
        """App root: Quản lý vào Báo cáo KPI, user thường vào Nhập công việc."""
        xmlid = (
            "daily_work_task.action_daily_work_dashboard"
            if self._is_manager()
            else "daily_work_task.action_daily_work_employee_ws"
        )
        return self.env["ir.actions.actions"]._for_xml_id(xmlid)

    @api.model
    def _is_manager(self):
        return self.env.user.has_group("daily_work_task.group_daily_work_manager")

    @api.model
    def _is_assigner(self):
        return self.env.user.has_group("daily_work_task.group_daily_work_assigner")

    @api.model
    def _is_viewer(self):
        return self.env.user.has_group("daily_work_task.group_daily_work_viewer")

    @api.model
    def _req_cache(self, key, compute):
        """Nhớ kết quả trong 1 request (cr.cache — xoá khi đóng cursor), tránh truy vấn lặp
        hàng trăm lần khi dựng bảng. Xoá bằng _req_cache_clear() khi đổi phân quyền."""
        store = self.env.cr.cache.setdefault("daily_work_task", {})
        if key not in store:
            store[key] = compute()
        return store[key]

    @api.model
    def _req_cache_clear(self):
        self.env.cr.cache.pop("daily_work_task", None)

    @api.model
    def _my_hr_employee(self):
        emp_id = self._req_cache(
            ("my_emp", self.env.uid, self.env.su),
            lambda: self.env["hr.employee"].search([("user_id", "=", self.env.user.id)], limit=1).id,
        )
        return self.env["hr.employee"].browse(emp_id or [])

    @api.model
    def _access_target_ids_sql(self, perm_field):
        """Đọc ID nhân viên mục tiêu từ bảng quan hệ — không qua rule hr.employee."""
        if perm_field not in (
            "perm_view",
            "perm_assign",
            "perm_edit",
            "perm_delete",
            "perm_checklist",
        ):
            return []
        return list(self._req_cache(
            ("access_targets", self.env.uid, perm_field),
            lambda: self._access_target_ids_sql_raw(perm_field),
        ))

    @api.model
    def _access_target_ids_sql_raw(self, perm_field):
        self.env.cr.execute(
            """
            SELECT DISTINCT rel.employee_id
              FROM daily_task_access_grantee_rel rel
              JOIN daily_task_access a ON a.id = rel.access_id
             WHERE a.user_id = %s
               AND COALESCE(a.active, true) = true
               AND a."""
            + perm_field
            + """ = true
            """,
            (self.env.uid,),
        )
        return [row[0] for row in self.env.cr.fetchall()]

    @api.model
    def _assignable_employee_ids(self):
        """Danh sách HR employee được phép giao việc (None = tất cả nếu quản lý)."""
        if self._is_manager():
            return None
        return self._access_target_ids_sql("perm_assign")

    @api.model
    def _viewable_employee_ids(self):
        if self._is_manager():
            return None
        return self._access_target_ids_sql("perm_view")

    @api.model
    def _editable_employee_ids(self):
        if self._is_manager():
            return None
        return self._access_target_ids_sql("perm_edit")

    @api.model
    def _deletable_employee_ids(self):
        if self._is_manager():
            return None
        return self._access_target_ids_sql("perm_delete")

    @api.model
    def _checklist_employee_ids(self):
        if self._is_manager():
            return None
        ids = list(self._access_target_ids_sql("perm_checklist"))
        # Phân quyền tự kiểm tra CV → thấy việc của chính mình trên Kiểm tra CV
        if self._can_self_review():
            mine = self._my_hr_employee().id
            if mine and mine not in ids:
                ids.append(mine)
        return ids

    @api.model
    def _can_self_review(self):
        return bool(self._req_cache(
            ("self_review", self.env.uid),
            lambda: self.env["daily.task.self.review"].user_can_self_review(),
        ))

    @api.model
    def rule_team_department_ids(self):
        """Phòng ban của user đang login — dùng cho Báo cáo công việc team và ir.rule."""
        employee = self.env.user.employee_id
        dept = employee.department_id if employee else False
        if not dept:
            mine = self._my_hr_employee()
            dept = mine.department_id if mine else False
        return [dept.id] if dept else [0]

    @api.model
    def action_open_team_report(self):
        """Dashboard team — cùng giao diện báo cáo cá nhân, số liệu cả phòng ban."""
        return {
            "type": "ir.actions.client",
            "tag": "daily_work_team_report",
            "name": "Báo cáo CV chi tiết team",
            "context": {"daily_work_team_report": True},
            "target": "current",
        }

    @api.model
    def action_open_team_assign(self):
        """Bảng phân công công việc team — giao diện chỉ xem theo hạng mục."""
        return {
            "type": "ir.actions.client",
            "tag": "daily_work_assign_board",
            "name": "Danh sách phân công công việc",
            "target": "current",
        }

    @api.model
    def _resolve_team_department_id(self, filters):
        """Phòng ban của báo cáo team. Quản lý được chọn; user thường khóa phòng mình."""
        own = [d for d in self.rule_team_department_ids() if d]
        requested = int((filters or {}).get("department_id") or 0)
        if self._is_manager() and requested:
            if self.env["hr.department"].sudo().browse(requested).exists():
                return requested
        return own[0] if own else 0

    @api.model
    def rule_viewable_employee_ids(self):
        """Dùng trong ir.rule domain_force (gọi với uid của user đang login)."""
        uid = self.env.uid
        self.env.cr.execute(
            """
            SELECT DISTINCT rel.employee_id
              FROM daily_task_access_grantee_rel rel
              JOIN daily_task_access a ON a.id = rel.access_id
             WHERE a.user_id = %s
               AND COALESCE(a.active, true) = true
               AND a.perm_view = true
            """,
            (uid,),
        )
        return [row[0] for row in self.env.cr.fetchall()] or [0]

    @api.model
    def rule_assignable_employee_ids(self):
        """NV được giao việc — dùng cho ir.rule write/create."""
        uid = self.env.uid
        self.env.cr.execute(
            """
            SELECT DISTINCT rel.employee_id
              FROM daily_task_access_grantee_rel rel
              JOIN daily_task_access a ON a.id = rel.access_id
             WHERE a.user_id = %s
               AND COALESCE(a.active, true) = true
               AND a.perm_assign = true
            """,
            (uid,),
        )
        return [row[0] for row in self.env.cr.fetchall()] or [0]

    @api.model
    def rule_editable_employee_ids(self):
        """NV được chỉnh sửa — dùng cho ir.rule write."""
        uid = self.env.uid
        self.env.cr.execute(
            """
            SELECT DISTINCT rel.employee_id
              FROM daily_task_access_grantee_rel rel
              JOIN daily_task_access a ON a.id = rel.access_id
             WHERE a.user_id = %s
               AND COALESCE(a.active, true) = true
               AND a.perm_edit = true
            """,
            (uid,),
        )
        return [row[0] for row in self.env.cr.fetchall()] or [0]

    @api.model
    def rule_deletable_employee_ids(self):
        """NV được xóa việc — dùng cho ir.rule unlink."""
        uid = self.env.uid
        self.env.cr.execute(
            """
            SELECT DISTINCT rel.employee_id
              FROM daily_task_access_grantee_rel rel
              JOIN daily_task_access a ON a.id = rel.access_id
             WHERE a.user_id = %s
               AND COALESCE(a.active, true) = true
               AND a.perm_delete = true
            """,
            (uid,),
        )
        return [row[0] for row in self.env.cr.fetchall()] or [0]

    def _can_edit_task(self):
        self.ensure_one()
        if self._is_manager():
            return True
        emp = self.assignee_id.employee_id
        my = self._my_hr_employee()
        if my and emp and emp.id == my.id:
            return True
        allowed = self._editable_employee_ids() or []
        return bool(emp and emp.id in allowed)

    def _can_manager_confirm(self):
        """Tick Xác nhận QL trên Checklist CV team."""
        self.ensure_one()
        if self._is_manager():
            return True
        allowed = self._checklist_employee_ids()
        if allowed is None:
            return True
        emp = self.assignee_id.employee_id
        return bool(emp and emp.id in (allowed or []))

    def _is_plan_locked(self):
        """Việc Plan tổng / Phân công đã áp xuống: cá nhân không sửa nội dung (tên, ngày, hạng mục)."""
        self.ensure_one()
        line = self.sudo().assign_line_id
        return bool(line) and line._is_team_locked()

    def _can_edit_task_details(self):
        """Sửa nội dung phiếu (tên/hạn/ghi chú...). Việc được người khác giao thì khóa."""
        self.ensure_one()
        if self._is_plan_locked():
            return False
        if self._is_manager():
            return True
        emp = self.assignee_id.employee_id
        if emp and emp.id in (self._editable_employee_ids() or []):
            return True
        my = self._my_hr_employee()
        is_own = bool(my and emp and emp.id == my.id)
        if not is_own:
            return False
        if self.assigned_by_id and self.assigned_by_id.id != self.env.uid:
            return False
        return True

    @api.model
    def _is_system_admin(self):
        """Tài khoản Administrator (Settings / base.group_system)."""
        return self.env.user.has_group("base.group_system")

    def _can_delete_task(self):
        """Chỉ Administrator hệ thống được xóa công việc (màn quản lý)."""
        self.ensure_one()
        return self._is_system_admin()

    def _can_employee_delete_task(self):
        """NV được xóa việc mình tự tạo; việc người khác giao thì không."""
        self.ensure_one()
        if self._is_system_admin():
            return True
        my = self._my_hr_employee()
        emp = self.assignee_id.employee_id
        if not (my and emp and emp.id == my.id):
            return False
        if self.assigned_by_id and self.assigned_by_id.id != self.env.uid:
            return False
        return True

    def _soft_delete(self):
        """Xoá mềm: ẩn việc (active=False), gỡ ô Plan — khôi phục được bằng Hoàn tác / Thùng rác."""
        tasks = self.sudo().with_context(tracking_disable=True, mail_notrack=True)
        self.env["daily.task.plan.day"].sudo().search([("task_id", "in", tasks.ids)]).unlink()
        tasks.write({"active": False, "deleted_by_id": self.env.uid, "deleted_date": fields.Datetime.now()})
        self._req_cache_clear()

    def delete_from_manager(self):
        self.ensure_one()
        if not self._can_delete_task():
            raise ValidationError(
                "Chỉ tài khoản Administrator mới được xóa công việc."
            )
        self._soft_delete()
        return [self.id]

    @api.model
    def delete_many_from_manager(self, task_ids):
        """Xem CV NV: tích chọn nhiều việc rồi xóa 1 lần — cùng quyền với nút xóa từng việc.
        Xoá mềm → trả về số việc đã xoá (Hoàn tác bằng restore_deleted_tasks)."""
        tasks = self.browse([int(i) for i in task_ids or []]).exists()
        if not tasks:
            return 0
        if not all(t._can_delete_task() for t in tasks):
            raise ValidationError("Chỉ tài khoản Administrator mới được xóa công việc.")
        count = len(tasks)
        tasks._soft_delete()
        return count

    @api.model
    def restore_deleted_tasks(self, task_ids):
        """Hoàn tác / khôi phục việc đã xoá (chỉ Administrator)."""
        if not self._is_system_admin():
            raise ValidationError("Chỉ tài khoản Administrator mới được khôi phục công việc.")
        tasks = self.sudo().with_context(active_test=False).browse([int(i) for i in task_ids or []]).exists()
        tasks = tasks.filtered(lambda t: not t.active)
        if not tasks:
            return 0
        tasks.with_context(tracking_disable=True, mail_notrack=True).write(
            {"active": True, "deleted_by_id": False, "deleted_date": False}
        )
        self.env["daily.task.plan.day"].sudo().sync_tasks(tasks)
        self._req_cache_clear()
        return len(tasks)

    @api.model
    def get_deleted_tasks(self, limit=300):
        """Thùng rác (Xem CV NV): việc đã xoá mềm, mới nhất trước — chỉ Administrator."""
        if not self._is_system_admin():
            return {"rows": [], "can_restore": False}
        tasks = self.sudo().with_context(active_test=False).search(
            [("active", "=", False), ("deleted_date", "!=", False)],
            order="deleted_date desc, id desc", limit=int(limit or 300),
        )
        fmt = lambda d: d.strftime("%d/%m/%Y") if d else ""
        return {
            "can_restore": True,
            "rows": [{
                "id": t.id,
                "name": t.name or "",
                "employee": t.assignee_id.name or "",
                "department": t.department_id.display_name or "",
                "deadline": fmt(t.deadline),
                "state": dict(self._fields["state"].selection).get(t.state, ""),
                "deleted_at": fields.Datetime.context_timestamp(self, t.deleted_date).strftime("%d/%m/%Y %H:%M")
                if t.deleted_date else "",
                "deleted_by": t.deleted_by_id.name or "",
            } for t in tasks],
        }

    def delete_from_employee(self):
        """Xóa việc từ danh sách Nhân viên nhập CV."""
        self.ensure_one()
        if not self._can_employee_delete_task():
            raise ValidationError(
                "Bạn không được xóa công việc này "
                "(việc được người khác giao chỉ người giao / quản trị được xóa)."
            )
        self.sudo().unlink()
        return True

    @api.model
    def get_employee_workspace(self, filters=None):
        """Không gian nhân viên: chỉ việc của user đang đăng nhập."""
        filters = filters or {}
        emp = self._my_hr_employee()
        states = [
            {"value": k, "label": v}
            for k, v in self._fields["state"].selection
        ]
        if not emp:
            return {
                "employee": False,
                "tasks": [],
                "states": states,
                "priorities": [],
                "work_groups": [],
                "total_duration_minutes": 0,
                "total_duration_hours": 0.0,
                "completion_percent_avg": 0.0,
                "message": "Tài khoản chưa gắn hồ sơ nhân viên (hr.employee). Liên hệ quản trị để liên kết User với Employee.",
            }
        domain = [("assignee_id.employee_id", "=", emp.id)]
        date_from = filters.get("date_from")
        date_to = filters.get("date_to")
        if date_from:
            domain.append(("deadline", ">=", date_from))
        if date_to:
            domain.append(("deadline", "<=", date_to))
        only_done = bool(filters.get("only_done"))
        if only_done:
            domain.append(("state", "=", "done"))
        else:
            # Danh sách công việc: chỉ việc chưa hoàn thành (việc đã xong xem ở bảng tổng tháng)
            domain.append(("state", "!=", "done"))
        tasks = self.search(domain, order="deadline asc, id desc")
        self._refresh_overdue_flags(tasks)
        priorities = [
            {"value": k, "label": v}
            for k, v in self._fields["priority"].selection
        ]
        dept_id = emp.department_id.id if emp.department_id else False
        work_groups = self.env["daily.task.work.group"].get_groups_for_user(
            department_id=dept_id,
            user_id=self.env.uid,
        )
        total_minutes = sum(int(t.duration_minutes or 0) for t in tasks)
        avg_pct = 0.0
        if tasks:
            avg_pct = round(
                sum(
                    max(int(t.completion_percent or 0), 100 if t.state == "done" else 0)
                    for t in tasks
                )
                / float(len(tasks)),
                1,
            )
        return {
            "employee": {
                "id": emp.id,
                "name": emp.name or "",
                "department": emp.department_id.display_name if emp.department_id else "",
                "department_id": dept_id or False,
                "avatar_url": "/web/image/hr.employee/%s/image_128" % emp.id,
            },
            "tasks": self._enrich_assign_discussion(
                [t._to_manager_dict() for t in tasks]
            ),
            "states": states,
            "priorities": priorities,
            "work_groups": work_groups,
            "total_duration_minutes": total_minutes,
            "total_duration_hours": round(total_minutes / 60.0, 2) if total_minutes else 0.0,
            "completion_percent_avg": avg_pct,
            "done_count": self.search_count(
                [
                    ("assignee_id.employee_id", "=", emp.id),
                    ("state", "=", "done"),
                ]
            ),
            "message": False,
        }

    @api.model
    def get_employee_calendar(self, filters=None):
        """Lịch tháng: việc của NV có khoảng [assign_date, deadline] giao với tháng."""
        from calendar import monthrange
        from datetime import timedelta

        filters = filters or {}
        emp = self._my_hr_employee()
        today = fields.Date.context_today(self)
        raw_from = filters.get("date_from") or False
        raw_to = filters.get("date_to") or False

        def _parse(d):
            try:
                return fields.Date.to_date(d) if d else False
            except Exception:
                return False

        d_from = _parse(raw_from)
        d_to = _parse(raw_to)
        if not d_from and not d_to:
            # Mặc định: cả tháng hiện tại
            y, m = today.year, today.month
            last = monthrange(y, m)[1]
            range_from = today.replace(day=1)
            range_to = today.replace(day=last)
        else:
            if d_from and not d_to:
                d_to = d_from
            if d_to and not d_from:
                d_from = d_to
            if d_to < d_from:
                d_from, d_to = d_to, d_from
            # Mở rộng đủ tháng chứa khoảng chọn (toàn bộ ngày trong tháng)
            y1, m1 = d_from.year, d_from.month
            y2, m2 = d_to.year, d_to.month
            range_from = d_from.replace(day=1)
            last2 = monthrange(y2, m2)[1]
            range_to = d_to.replace(day=last2)

        # Pad lưới Mon–Sun để vẽ đủ ô lịch tháng
        grid_from = range_from - timedelta(days=range_from.weekday())
        grid_to = range_to + timedelta(days=(6 - range_to.weekday()))
        month_label = "Tháng %02d/%s" % (range_from.month, range_from.year)
        if (range_from.year, range_from.month) != (range_to.year, range_to.month):
            month_label = "Tháng %02d/%s → %02d/%s" % (
                range_from.month,
                range_from.year,
                range_to.month,
                range_to.year,
            )

        empty = {
            "employee": False,
            "tasks": [],
            "range_from": range_from.isoformat(),
            "range_to": range_to.isoformat(),
            "grid_from": grid_from.isoformat(),
            "grid_to": grid_to.isoformat(),
            "month_label": month_label,
            "message": False,
        }
        if not emp:
            empty["message"] = "Tài khoản chưa gắn hồ sơ nhân viên (hr.employee)."
            return empty

        domain = [
            ("assignee_id.employee_id", "=", emp.id),
            "|",
            ("deadline", "=", False),
            ("deadline", ">=", grid_from),
            "|",
            ("assign_date", "=", False),
            ("assign_date", "<=", grid_to),
        ]
        tasks = self.sudo().search(domain, order="deadline asc, id desc")
        self._refresh_overdue_flags(tasks)
        rows = []
        for t in tasks:
            start = t.assign_date or t.deadline
            end = t.deadline or t.assign_date
            if not start or not end:
                continue
            if end < grid_from or start > grid_to:
                continue
            row = t._to_manager_dict()
            row["code"] = "CV%03d" % (t.id % 1000)
            rows.append(row)
        return {
            "employee": {
                "id": emp.id,
                "name": emp.name or "",
                "department": emp.department_id.display_name if emp.department_id else "",
            },
            "tasks": self._enrich_assign_discussion(rows),
            "range_from": range_from.isoformat(),
            "range_to": range_to.isoformat(),
            "grid_from": grid_from.isoformat(),
            "grid_to": grid_to.isoformat(),
            "month_label": month_label,
            "message": False,
        }

    @api.model
    def _month_date_bounds(self, year=None, month=None):
        from calendar import monthrange

        today = fields.Date.context_today(self)
        year = int(year or today.year)
        month = int(month or today.month)
        last_day = monthrange(year, month)[1]
        date_from = fields.Date.to_date("%04d-%02d-01" % (year, month))
        date_to = fields.Date.to_date("%04d-%02d-%02d" % (year, month, last_day))
        return year, month, date_from, date_to

    @api.model
    def _monthly_task_domain(self, employee_id, date_from, date_to):
        """Việc thuộc tháng: hạn trong tháng HOẶC ngày giao trong tháng."""
        return [
            ("assignee_id.employee_id", "=", int(employee_id)),
            "|",
            "&",
            ("deadline", ">=", date_from),
            ("deadline", "<=", date_to),
            "&",
            ("assign_date", ">=", date_from),
            ("assign_date", "<=", date_to),
        ]

    @api.model
    def _task_completion_percent(self, task):
        """% HT hiệu lực của 1 việc (đã hoàn thành tối thiểu 100)."""
        pct = int(task.completion_percent or 0)
        if getattr(task, "state", None) == "done":
            return max(pct, 100)
        return max(0, min(pct, 100))

    @api.model
    def _completion_averages_by_work_group(self, tasks):
        """
        % HT từng nhóm = AVERAGE(% các việc trong nhóm).
        Tổng % HT = AVERAGE(các % TB nhóm) — giống AVERAGE trong Excel trên các dòng tổng nhóm.
        Returns: (list[{work_group_id, label, avg, count}], month_avg)
        """
        buckets = {}
        for task in tasks:
            wg = task.work_group_id
            key = wg.id if wg else 0
            if key not in buckets:
                buckets[key] = {
                    "work_group_id": key or False,
                    "label": (wg.name if wg else "") or "Không có hạng mục",
                    "values": [],
                }
            buckets[key]["values"].append(self._task_completion_percent(task))

        group_avgs = []
        for key, bucket in buckets.items():
            values = bucket["values"]
            avg = round(sum(values) / float(len(values)), 1) if values else 0.0
            group_avgs.append(
                {
                    "work_group_id": bucket["work_group_id"],
                    "label": bucket["label"],
                    "avg": avg,
                    "count": len(values),
                }
            )

        group_avgs.sort(
            key=lambda g: (0 if g["work_group_id"] else 1, str(g["label"] or ""))
        )
        month_avg = 0.0
        if group_avgs:
            month_avg = round(
                sum(g["avg"] for g in group_avgs) / float(len(group_avgs)),
                1,
            )
        return group_avgs, month_avg

    @api.model
    def _build_monthly_summary_for_employee(self, emp, year=None, month=None, use_sudo=False):
        """Payload bảng tổng công việc tháng — dùng chung NV cập nhật + Xem công việc NV."""
        year, month, date_from, date_to = self._month_date_bounds(year=year, month=month)
        empty_kpi = {
            "total": 0,
            "done": 0,
            "in_progress": 0,
            "not_started": 0,
            "overdue": 0,
            "duration_minutes": 0,
            "duration_hours": 0.0,
            "completion_percent_avg": 0.0,
            "completion_percent_by_group": [],
        }
        if not emp:
            return {
                "employee": False,
                "year": year,
                "month": month,
                "date_from": date_from.isoformat(),
                "date_to": date_to.isoformat(),
                "kpi": empty_kpi,
                "rows": [],
                "message": "Tài khoản chưa gắn hồ sơ nhân viên.",
            }
        Task = self.sudo() if use_sudo else self
        tasks = Task.search(
            self._monthly_task_domain(emp.id, date_from, date_to),
            order="deadline asc, id asc",
        )
        # Cập nhật cờ store + KPI dùng tính realtime (ngày hôm nay)
        self._refresh_overdue_flags(tasks)
        rows = []
        for idx, task in enumerate(tasks, start=1):
            data = task._to_manager_dict()
            data["stt"] = idx
            rows.append(data)
        total_minutes = sum(int(t.duration_minutes or 0) for t in tasks)
        # % HT từng nhóm = AVERAGE(% việc trong nhóm);
        # Tổng % HT tháng = AVERAGE(các % TB nhóm) — giống hàm AVERAGE trong Excel.
        group_avgs, month_avg = self._completion_averages_by_work_group(tasks)
        kpi = {
            "total": len(tasks),
            "done": len(tasks.filtered(lambda t: t.state == "done")),
            "in_progress": len(tasks.filtered(lambda t: t.state == "in_progress")),
            "not_started": len(tasks.filtered(lambda t: t.state == "not_started")),
            "overdue": len(tasks.filtered(lambda t: t._is_overdue_today())),
            "duration_minutes": total_minutes,
            "duration_hours": round(total_minutes / 60.0, 2) if total_minutes else 0.0,
            "completion_percent_avg": month_avg,
            "completion_percent_by_group": group_avgs,
        }
        dept_name = ""
        if emp.department_id:
            dept_name = emp.department_id.display_name or emp.department_id.name or ""
        return {
            "employee": {
                "id": emp.id,
                "name": emp.name or "",
                "department": dept_name,
            },
            "year": year,
            "month": month,
            "date_from": date_from.isoformat(),
            "date_to": date_to.isoformat(),
            "kpi": kpi,
            "rows": rows,
            "message": False,
        }

    @api.model
    def get_employee_monthly_summary(self, year=None, month=None, employee_id=None):
        """Tổng hợp công việc trong tháng (NV đang login, hoặc employee_id nếu có quyền xem)."""
        emp = False
        use_sudo = False
        if employee_id:
            emp_id = int(employee_id)
            if not self._is_viewer():
                raise ValidationError("Bạn không có quyền xem.")
            allowed = self._viewable_employee_ids()
            if allowed is not None and emp_id not in allowed:
                raise ValidationError("Bạn không được xem công việc của nhân viên này.")
            emp = self.env["hr.employee"].sudo().browse(emp_id).exists()
            use_sudo = True
        else:
            emp = self._my_hr_employee()
        data = self._build_monthly_summary_for_employee(
            emp, year=year, month=month, use_sudo=use_sudo
        )
        rows = (data or {}).get("rows") or []
        if rows:
            self._enrich_assign_discussion(rows)
        return data

    @api.model
    def export_employee_monthly_excel(self, year=None, month=None):
        """Xuất Excel báo cáo tháng — logo cạnh tiêu đề, bố cục in A4 ngang."""
        import base64
        import io

        try:
            import xlsxwriter
        except ImportError as exc:
            raise ValidationError(
                "Thiếu thư viện xlsxwriter. Cài đặt: pip install xlsxwriter"
            ) from exc

        summary = self.get_employee_monthly_summary(year=year, month=month)
        if summary.get("message") and not summary.get("employee"):
            raise ValidationError(summary["message"])

        emp = summary.get("employee") or {}
        emp_name = emp.get("name") or "NhanVien"
        dept_name = emp.get("department") or ""
        year = summary["year"]
        month = summary["month"]
        buffer = io.BytesIO()
        wb = xlsxwriter.Workbook(buffer, {"in_memory": True})
        ws = wb.add_worksheet("Bao_cao_cong_viec")

        # ---- Trang in A4 ngang, vừa 1 trang theo chiều ngang ----
        ws.set_landscape()
        ws.set_paper(9)  # A4
        ws.set_margins(left=0.4, right=0.4, top=0.45, bottom=0.45)
        ws.fit_to_pages(1, 0)
        ws.set_print_scale(100)
        ws.center_horizontally()
        ws.hide_gridlines(2)
        ws.set_header("&C&B SATACO — Sáng Tâm Co.Ltd")
        ws.set_footer("&L&D &T&RTrang &P / &N")

        FONT = "Times New Roman"

        def _make_fmt(**kwargs):
            data = {"font_name": FONT, "font_size": 11}
            data.update(kwargs)
            return wb.add_format(data)

        def _row_height(texts, col_widths, base=18, line_h=14, max_h=96):
            """Ước lượng chiều cao dòng để chữ wrap không bị che."""
            lines = 1
            for text, width in zip(texts, col_widths):
                raw = str(text or "").strip()
                if not raw:
                    continue
                per_line = max(int(width * 0.95), 6)
                need = 0
                for part in raw.split("\n"):
                    need += max(1, (len(part) + per_line - 1) // per_line)
                lines = max(lines, need)
            return min(base + (lines - 1) * line_h, max_h)

        title_fmt = _make_fmt(
            bold=True,
            font_size=18,
            font_color="#14532d",
            align="center",
            valign="vcenter",
        )
        emp_fmt = _make_fmt(
            bold=True,
            font_size=12,
            font_color="#0f172a",
            align="center",
            valign="vcenter",
        )
        meta_label = _make_fmt(bold=True, font_size=11, font_color="#334155")
        meta_val = _make_fmt(bold=True, font_size=11, font_color="#0f172a")
        header_fmt = _make_fmt(
            bold=True,
            font_size=11,
            bg_color="#166534",
            font_color="#FFFFFF",
            border=1,
            align="center",
            valign="vcenter",
            text_wrap=True,
        )
        cell_fmt = _make_fmt(border=1, font_size=11, valign="vcenter", text_wrap=True)
        cell_center = _make_fmt(
            border=1,
            font_size=11,
            align="center",
            valign="vcenter",
            text_wrap=True,
        )
        done_fmt = _make_fmt(
            border=1,
            font_size=11,
            bg_color="#DCFCE7",
            valign="vcenter",
            text_wrap=True,
        )
        done_center = _make_fmt(
            border=1,
            font_size=11,
            bg_color="#DCFCE7",
            align="center",
            valign="vcenter",
            text_wrap=True,
        )
        overdue_fmt = _make_fmt(
            border=1,
            font_size=11,
            bg_color="#FEE2E2",
            valign="vcenter",
            text_wrap=True,
        )
        overdue_center = _make_fmt(
            border=1,
            font_size=11,
            bg_color="#FEE2E2",
            align="center",
            valign="vcenter",
            text_wrap=True,
        )
        kpi_label = _make_fmt(
            bold=True,
            font_size=10,
            font_color="#334155",
            align="center",
            valign="vcenter",
            border=1,
            bg_color="#f8fafc",
            text_wrap=True,
        )
        kpi_val = _make_fmt(
            bold=True,
            font_size=13,
            align="center",
            valign="vcenter",
            border=1,
        )
        kpi_done = _make_fmt(
            bold=True,
            font_size=13,
            font_color="#15803d",
            align="center",
            valign="vcenter",
            border=1,
        )
        kpi_progress = _make_fmt(
            bold=True,
            font_size=13,
            font_color="#0369a1",
            align="center",
            valign="vcenter",
            border=1,
        )
        kpi_overdue = _make_fmt(
            bold=True,
            font_size=13,
            font_color="#dc2626",
            align="center",
            valign="vcenter",
            border=1,
        )
        group_fmt = _make_fmt(
            bold=True,
            font_size=11,
            bg_color="#DCFCE7",
            font_color="#14532d",
            border=1,
            valign="vcenter",
            text_wrap=True,
        )

        # Cột rộng hơn + wrap để tên việc / ghi chú không bị che
        widths = [5, 36, 12, 12, 11, 13, 8, 8, 14, 22, 10]
        for col, width in enumerate(widths):
            ws.set_column(col, col, width)

        # Tiêu đề + tên NV canh giữa TOÀN bộ bảng (A–K); logo nổi góc trái (không đẩy lệch phải)
        ws.set_row(0, 40)
        ws.set_row(1, 24)
        ws.merge_range(0, 0, 0, 10, "BÁO CÁO CÔNG VIỆC", title_fmt)
        ws.merge_range(1, 0, 1, 10, emp_name, emp_fmt)

        logo_info = self._sataco_logo_bytes()
        if logo_info:
            # Logo ~+15%: scale 0.38 → 0.44
            ws.insert_image(
                0,
                0,
                "sataco_logo.png",
                {
                    "image_data": logo_info,
                    "x_offset": 2,
                    "y_offset": 4,
                    "x_scale": 0.44,
                    "y_scale": 0.44,
                    "object_position": 1,
                },
            )

        ws.write(2, 0, "Bộ phận:", meta_label)
        ws.merge_range(2, 1, 2, 3, dept_name, meta_val)
        ws.write(2, 4, "Kỳ:", meta_label)
        ws.write(2, 5, "%02d/%s" % (month, year), meta_val)
        ws.write(2, 6, "Tháng BC:", meta_label)
        ws.write(2, 7, "%02d/%s" % (month, year), meta_val)

        kpi = summary.get("kpi") or {}
        kpi_items = [
            ("TỔNG SỐ", kpi.get("total", 0), kpi_val),
            ("HOÀN THÀNH", kpi.get("done", 0), kpi_done),
            ("ĐANG XỬ LÝ", kpi.get("in_progress", 0), kpi_progress),
            ("CHƯA BẮT ĐẦU", kpi.get("not_started", 0), kpi_val),
            ("QUÁ HẠN", kpi.get("overdue", 0), kpi_overdue),
            ("TỔNG TG\n(GIỜ)", kpi.get("duration_hours", 0), kpi_done),
            (
                "% Hoàn thành CV\n(AVERAGE hạng mục)",
                "%s%%" % (kpi.get("completion_percent_avg", 0) or 0),
                kpi_val,
            ),
        ]
        for col, (label, _val, _kpi_fmt) in enumerate(kpi_items):
            ws.write(4, col, label, kpi_label)
        for col, (_label, val, fmt) in enumerate(kpi_items):
            ws.write(5, col, val, fmt)
        ws.set_row(4, 32)
        ws.set_row(5, 24)

        headers = [
            "STT",
            "Tên công việc",
            "Ngày giao",
            "Hạn HT",
            "Ưu tiên",
            "Trạng thái",
            "Phút",
            "Giờ",
            "% Hoàn thành CV",
            "Ghi chú",
            "Quá hạn",
        ]
        start_row = 7
        ws.set_row(start_row, 28)
        for col, header in enumerate(headers):
            ws.write(start_row, col, header, header_fmt)
        ws.repeat_rows(start_row, start_row)

        groups = {}
        group_order = []
        for row in summary.get("rows") or []:
            key = row.get("work_group_id") or 0
            label = (row.get("work_group_label") or "").strip() or "Không có hạng mục"
            if key not in groups:
                groups[key] = {"label": label, "rows": [], "minutes": 0}
                group_order.append(key)
            groups[key]["rows"].append(row)
            groups[key]["minutes"] += int(row.get("duration_minutes") or 0)

        def _group_sort_key(gid):
            if gid == 0:
                return (1, "")
            return (0, groups[gid]["label"])

        group_order.sort(key=_group_sort_key)

        center_cols = {0, 2, 3, 4, 5, 6, 7, 8, 10}
        r = start_row
        group_avg_values = []
        for gid in group_order:
            g = groups[gid]
            hours = round(g["minutes"] / 60.0, 2) if g["minutes"] else 0.0
            pct_vals = [
                max(
                    int(row.get("completion_percent") or 0),
                    100 if row.get("state") == "done" else 0,
                )
                for row in g["rows"]
            ]
            g_avg = round(sum(pct_vals) / float(len(pct_vals)), 1) if pct_vals else 0.0
            group_avg_values.append(g_avg)
            r += 1
            group_title = (
                "%s  —  %s việc · %s giờ · %% Hoàn thành CV TB hạng mục (AVERAGE): %s%%"
                % (g["label"], len(g["rows"]), hours, g_avg)
            )
            ws.merge_range(r, 0, r, 10, group_title, group_fmt)
            ws.set_row(r, _row_height([group_title], [sum(widths)]))
            for stt, row in enumerate(g["rows"], start=1):
                r += 1
                late_days = int(row.get("overdue_days") or 0)
                is_done = row.get("state") == "done"
                is_active_overdue = (not is_done) and late_days > 0
                name_text = row.get("name") or ""
                note_text = row.get("note") or ""
                values = [
                    stt,
                    name_text,
                    row.get("assign_date_display") or "",
                    row.get("deadline_display") or "",
                    row.get("priority_label") or "",
                    row.get("state_label") or "",
                    row.get("duration_minutes") or 0,
                    row.get("duration_hours") or 0,
                    "%s%%" % (row.get("completion_percent") or 0),
                    note_text,
                    (row.get("overdue_label") or "")
                    if late_days > 0
                    else "",
                ]
                for col, val in enumerate(values):
                    if is_done:
                        fmt = done_center if col in center_cols else done_fmt
                    elif is_active_overdue:
                        fmt = overdue_center if col in center_cols else overdue_fmt
                    else:
                        fmt = cell_center if col in center_cols else cell_fmt
                    ws.write(r, col, val, fmt)
                ws.set_row(
                    r,
                    _row_height(
                        [name_text, note_text],
                        [widths[1], widths[9]],
                    ),
                )

        # Tổng % HT tháng = AVERAGE các % TB nhóm
        month_avg = (
            round(sum(group_avg_values) / float(len(group_avg_values)), 1)
            if group_avg_values
            else 0.0
        )
        r += 1
        total_avg_fmt = _make_fmt(
            bold=True,
            font_size=11,
            bg_color="#FEF3C7",
            font_color="#92400e",
            border=1,
            valign="vcenter",
            text_wrap=True,
        )
        ws.merge_range(
            r,
            0,
            r,
            10,
            "Tổng %% hoàn thành công việc trong tháng (AVERAGE các hạng mục): %s%%"
            % month_avg,
            total_avg_fmt,
        )
        ws.set_row(r, 24)

        # ---- Khối chữ ký phía dưới (theo mẫu) ----
        sign_date_fmt = _make_fmt(
            italic=True,
            font_size=11,
            align="right",
            valign="vcenter",
        )
        sign_role_fmt = _make_fmt(
            bold=True,
            font_size=12,
            align="center",
            valign="vcenter",
        )
        sign_name_fmt = _make_fmt(
            bold=True,
            font_size=12,
            align="center",
            valign="vcenter",
            underline=True,
        )

        today = fields.Date.context_today(self)
        r += 2
        ws.merge_range(
            r,
            6,
            r,
            10,
            "TP.HCM, ngày %02d tháng %02d năm %s"
            % (today.day, today.month, today.year),
            sign_date_fmt,
        )

        r += 2
        ws.merge_range(r, 0, r, 2, "Người lập", sign_role_fmt)
        ws.merge_range(r, 3, r, 5, "Trưởng bộ phận", sign_role_fmt)
        ws.merge_range(r, 6, r, 10, "Giám đốc", sign_role_fmt)

        # Khoảng trống ký tên
        for _ in range(5):
            r += 1
            ws.set_row(r, 16)

        r += 1
        ws.merge_range(r, 0, r, 2, emp_name, sign_name_fmt)
        ws.merge_range(r, 3, r, 5, "", sign_name_fmt)
        ws.merge_range(r, 6, r, 10, "Huỳnh Thị Thanh Tâm", sign_name_fmt)

        # Vùng in: từ đầu đến hết chữ ký
        ws.print_area(0, 0, max(r, start_row), 10)

        wb.close()
        raw = buffer.getvalue()
        safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in emp_name)
        filename = "Bao_cao_cong_viec_%s_%02d_%s.xlsx" % (safe_name, month, year)
        return {
            "filename": filename,
            "file_base64": base64.b64encode(raw).decode("ascii"),
        }

    @api.model
    def _sataco_logo_bytes(self):
        """Đọc logo SATACO dạng RGB PNG (tránh lỗi RGBA khi chèn Excel)."""
        import io
        import os

        from odoo.tools import file_path

        path = False
        for rel in (
            "daily_work_task/static/description/sataco_logo.png",
            "daily_work_task/static/src/img/sataco_logo.png",
        ):
            try:
                path = file_path(rel)
            except Exception:
                path = False
            if path and os.path.isfile(path):
                break
        if not path or not os.path.isfile(path):
            module_dir = os.path.dirname(os.path.dirname(__file__))
            path = os.path.join(module_dir, "static", "description", "sataco_logo.png")
        if not path or not os.path.isfile(path):
            return False
        try:
            from PIL import Image

            img = Image.open(path)
            if img.mode in ("RGBA", "LA", "P"):
                background = Image.new("RGB", img.size, (255, 255, 255))
                if img.mode == "P":
                    img = img.convert("RGBA")
                background.paste(img, mask=img.split()[-1] if img.mode == "RGBA" else None)
                img = background
            elif img.mode != "RGB":
                img = img.convert("RGB")
            out = io.BytesIO()
            img.save(out, format="PNG")
            out.seek(0)
            return out
        except Exception:
            with open(path, "rb") as handle:
                return io.BytesIO(handle.read())

    @api.model
    def create_from_employee(self, vals):
        """Nhân viên tự tạo việc — luôn gán cho chính mình."""
        emp = self._my_hr_employee()
        if not emp:
            raise ValidationError(
                "Tài khoản chưa gắn hồ sơ nhân viên. Liên hệ quản trị để liên kết User với Employee."
            )
        bridge = self.env["daily.task.employee"].sudo().get_or_create_from_hr(emp.id)
        department_id = emp.department_id.id if emp.department_id else False
        work_group_id = int(vals.get("work_group_id") or 0) or False
        if work_group_id:
            group = self.env["daily.task.work.group"].sudo().browse(work_group_id)
            if not group.exists() or not group.active:
                raise ValidationError("Nhóm công việc không hợp lệ.")
            if department_id and group.department_id.id != department_id:
                raise ValidationError(
                    "Bạn chỉ được chọn nhóm công việc của phòng ban mình."
                )
            if not group.is_user_applicable(self.env.uid):
                raise ValidationError(
                    "Bạn không nằm trong danh sách User áp dụng của nhóm này."
                )
        try:
            duration_minutes = int(vals.get("duration_minutes") or 0)
        except (TypeError, ValueError) as exc:
            raise ValidationError("Thời gian thực hiện (phút) phải là số nguyên.") from exc
        if duration_minutes < 0:
            raise ValidationError("Thời gian thực hiện (phút) không được âm.")
        assign_date = vals.get("assign_date") or fields.Date.context_today(self)
        assigner_uid = self.env.uid
        task = self.with_context(daily_task_assigner_uid=assigner_uid).create(
            {
                "name": (vals.get("name") or "").strip(),
                "assign_date": assign_date,
                "assigned_by_id": assigner_uid,
                "deadline": vals.get("deadline"),
                "department_id": department_id,
                "assignee_id": bridge.id,
                "work_group_id": work_group_id,
                "duration_minutes": duration_minutes,
                "priority": vals.get("priority") or "medium",
                "state": vals.get("state") or "not_started",
                "note": vals.get("note") or "",
            }
        )
        return task._to_manager_dict()

    @api.model
    def _hr_employee_rows_by_ids(self, employee_ids):
        """Đọc thông tin NV bằng SQL — tránh bị HR access mixin / LUG lọc ORM."""
        ids = [int(i) for i in (employee_ids or []) if i]
        if not ids:
            return []
        self.env.cr.execute(
            """
            SELECT e.id,
                   e.name,
                   e.work_email,
                   e.user_id,
                   v.department_id,
                   COALESCE(d.name->>'en_US', d.name::text) AS department_name
              FROM hr_employee e
         LEFT JOIN hr_version v ON v.id = e.current_version_id
         LEFT JOIN hr_department d ON d.id = v.department_id
             WHERE e.id IN %s
               AND COALESCE(e.active, true) = true
          ORDER BY COALESCE(d.name->>'en_US', d.name::text) NULLS LAST, e.name
            """,
            (tuple(ids),),
        )
        rows = []
        for eid, name, email, user_id, dept_id, dept_name in self.env.cr.fetchall():
            rows.append(
                {
                    "id": eid,
                    "name": name or "",
                    "email": email or "",
                    "user_id": int(user_id) if user_id else False,
                    "department_id": dept_id or False,
                    "department": dept_name or "",
                }
            )
        return rows

    @api.model
    def get_assign_bootstrap(self):
        """Bootstrap màn Giao việc — cần nhóm Người giao việc / Quản lý."""
        if not self._is_assigner():
            raise ValidationError(
                "Bạn không có quyền Giao việc. Liên hệ quản trị để gán nhóm "
                "'Người giao việc' và cấu hình Phân quyền."
            )
        is_manager = self._is_manager()
        my_emp = self._my_hr_employee()
        if is_manager:
            self.env.cr.execute(
                """
                SELECT e.id
                  FROM hr_employee e
                 WHERE COALESCE(e.active, true) = true
              ORDER BY e.name
                """
            )
            allowed_ids = [r[0] for r in self.env.cr.fetchall()]
        else:
            allowed_ids = self._assignable_employee_ids() or []
        hr_rows = self._hr_employee_rows_by_ids(allowed_ids)
        bridges = self.env["daily.task.employee"].sudo().search([("active", "=", True)])
        bridge_by_hr = {b.employee_id.id: b.id for b in bridges if b.employee_id}
        employees = []
        for h in hr_rows:
            employees.append(
                {
                    "id": h["id"],
                    "name": h["name"],
                    "bridge_id": bridge_by_hr.get(h["id"]) or False,
                    "department_id": h["department_id"],
                    "department": h["department"],
                    "email": h["email"],
                    "user_id": h.get("user_id") or False,
                }
            )
        self.env.cr.execute(
            """
            SELECT id, COALESCE(name->>'en_US', name::text)
              FROM hr_department
          ORDER BY 2
            """
        )
        departments = [
            {"id": did, "name": dname or ""} for did, dname in self.env.cr.fetchall()
        ]
        priorities = [
            {"value": k, "label": v}
            for k, v in self._fields["priority"].selection
        ]
        states = [
            {"value": k, "label": v}
            for k, v in self._fields["state"].selection
        ]
        # Toàn bộ hạng mục + user_ids: frontend lọc theo NV được giao
        work_groups = self.env["daily.task.work.group"].get_groups_for_assign()
        return {
            "is_manager": is_manager,
            "my_employee_id": my_emp.id if my_emp else False,
            "employees": employees,
            "departments": departments,
            "work_groups": work_groups,
            "priorities": priorities,
            "states": states,
            "tasks": self.get_assign_tasks(),
            "message": False
            if employees
            else "Chưa được phân quyền giao việc cho nhân viên nào. Vào Cấu hình → Phân quyền.",
        }

    @api.model
    def get_assign_tasks(self):
        """Danh sách việc đã giao (chưa hoàn thành).

        Chỉ hiện việc liên quan trực tiếp tới user hiện tại:
        - người giao (assigned_by_id), hoặc
        - người được giao (assignee có user_id = uid).
        Người khác (kể cả cùng quyền giao việc) không thấy.
        """
        if not self._is_assigner():
            return []
        uid = self.env.uid
        domain = [
            ("state", "!=", "done"),
            "|",
            ("assigned_by_id", "=", uid),
            ("assignee_id.employee_id.user_id", "=", uid),
        ]
        tasks = self.sudo().search(domain, order="deadline asc, id desc")
        rows = []
        uid = self.env.uid
        is_admin = self._is_system_admin()
        for t in tasks:
            row = t._to_manager_dict()
            is_assigner = bool(t.assigned_by_id and t.assigned_by_id.id == uid)
            row["can_edit"] = bool((is_assigner and not t._is_plan_locked()) or t._can_edit_task_details())
            row["can_delete"] = bool(is_admin or is_assigner)
            rows.append(row)
        return self._enrich_assign_discussion(rows)

    @api.model
    def _enrich_assign_discussion(self, rows):
        """Gắn số tin thảo luận + chưa đọc vào danh sách giao việc."""
        ids = [int(r["id"]) for r in rows if r.get("id")]
        if not ids:
            return rows
        counts = {i: 0 for i in ids}
        unread = {i: 0 for i in ids}
        self.env.cr.execute(
            """
            SELECT res_id, COUNT(*)
              FROM mail_message
             WHERE model = 'daily.task'
               AND res_id = ANY(%s)
               AND message_type = 'comment'
               AND COALESCE(body, '') NOT IN ('', '<p></p>', '<p><br></p>', '<p><br/></p>')
          GROUP BY res_id
            """,
            (ids,),
        )
        for res_id, cnt in self.env.cr.fetchall():
            counts[int(res_id)] = int(cnt or 0)
        partner = self.env.user.partner_id
        if partner:
            self.env.cr.execute(
                """
                SELECT mm.res_id, COUNT(*)
                  FROM mail_notification mn
                  JOIN mail_message mm ON mm.id = mn.mail_message_id
                 WHERE mm.model = 'daily.task'
                   AND mm.res_id = ANY(%s)
                   AND mn.res_partner_id = %s
                   AND COALESCE(mn.is_read, false) = false
                   AND mn.notification_type IN ('inbox', 'email')
              GROUP BY mm.res_id
                """,
                (ids, partner.id),
            )
            for res_id, cnt in self.env.cr.fetchall():
                unread[int(res_id)] = int(cnt or 0)
        for row in rows:
            tid = int(row["id"])
            row["discussion_count"] = counts.get(tid, 0)
            row["discussion_unread"] = unread.get(tid, 0)
        return rows

    def _user_can_discuss(self):
        """Người giao hoặc người được giao được thảo luận trên việc."""
        self.ensure_one()
        uid = self.env.uid
        if self.assigned_by_id and self.assigned_by_id.id == uid:
            return True
        emp_user = self.assignee_id.employee_id.user_id if self.assignee_id else False
        if emp_user and emp_user.id == uid:
            return True
        if self._is_manager():
            return True
        # Người được phân quyền Kiểm tra CV nhân viên này cũng thảo luận được
        if self._can_manager_confirm():
            return True
        return False

    def _discussion_partner_ids(self):
        """Partner người giao + người nhận (để notify / follow)."""
        self.ensure_one()
        partners = self.env["res.partner"]
        if self.assigned_by_id and self.assigned_by_id.partner_id:
            partners |= self.assigned_by_id.partner_id
        # assignee: bridge → hr.employee → res.users (sudo để chắc có user_id)
        emp = self.assignee_id.sudo().employee_id if self.assignee_id else False
        emp_user = emp.user_id if emp else False
        if not emp_user and emp:
            self.env.cr.execute(
                """
                SELECT u.partner_id
                  FROM hr_employee e
                  JOIN res_users u ON u.id = e.user_id
                 WHERE e.id = %s
                """,
                (emp.id,),
            )
            row = self.env.cr.fetchone()
            if row and row[0]:
                partners |= self.env["res.partner"].browse(row[0])
        elif emp_user and emp_user.partner_id:
            partners |= emp_user.partner_id
        return partners

    def _force_inbox_notifications(self, message, partners):
        """Đảm bảo đối phương nhận tin trong Inbox (không chỉ email).

        Không tự gửi bus `mail.message/inbox` — payload phải có store_data
        đúng chuẩn Odoo; gửi thiếu sẽ làm client crash (message.thread).
        """
        if not message or not partners:
            return
        Notification = self.env["mail.notification"].sudo()
        for partner in partners:
            notif = Notification.search(
                [
                    ("mail_message_id", "=", message.id),
                    ("res_partner_id", "=", partner.id),
                ],
                limit=1,
            )
            vals = {
                "notification_type": "inbox",
                "is_read": False,
            }
            if notif:
                notif.write(vals)
            else:
                Notification.create(
                    {
                        "mail_message_id": message.id,
                        "res_partner_id": partner.id,
                        **vals,
                    }
                )

    @api.model
    def get_task_discussion(self, task_id):
        """Lấy thread thảo luận của một việc (cho popup Giao việc)."""
        task = self.sudo().browse(int(task_id or 0))
        if not task.exists():
            raise ValidationError("Không tìm thấy công việc.")
        if not task._user_can_discuss():
            raise AccessError("Bạn không có quyền xem thảo luận việc này.")
        Message = self.env["mail.message"].sudo()
        messages = Message.search(
            [
                ("model", "=", "daily.task"),
                ("res_id", "=", task.id),
                ("message_type", "=", "comment"),
            ],
            order="date asc, id asc",
        )
        # Đánh dấu đã đọc cho user hiện tại
        partner = self.env.user.partner_id
        if partner:
            notifs = (
                self.env["mail.notification"]
                .sudo()
                .search(
                    [
                        ("mail_message_id", "in", messages.ids),
                        ("res_partner_id", "=", partner.id),
                        ("is_read", "=", False),
                    ]
                )
            )
            if notifs:
                notifs.write({"is_read": True})
        rows = []
        for msg in messages:
            body = (msg.body or "").strip()
            if not body or body in ("<p></p>", "<p><br></p>", "<p><br/></p>"):
                continue
            author = msg.author_id
            rows.append(
                {
                    "id": msg.id,
                    "body": body,
                    "body_text": Markup(body).striptags() if body else "",
                    "date": fields.Datetime.to_string(msg.date) if msg.date else "",
                    "date_display": msg.date.strftime("%d/%m/%Y %H:%M")
                    if msg.date
                    else "",
                    "author_id": author.id if author else False,
                    "author_name": author.name if author else "Hệ thống",
                    "author_avatar": (
                        "/web/image/res.partner/%s/avatar_128" % author.id
                        if author
                        else "/web/static/img/user_menu_avatar.png"
                    ),
                    "is_mine": bool(author and author.id == self.env.user.partner_id.id),
                }
            )
        return {
            "task_id": task.id,
            "task_name": task.name or "",
            "assignee_name": task.assignee_id.name if task.assignee_id else "",
            "messages": rows,
            "discussion_count": len(rows),
            "discussion_unread": 0,
        }

    @api.model
    def post_task_discussion(self, task_id, body):
        """Gửi tin thảo luận trên việc (mail.thread)."""
        task = self.sudo().browse(int(task_id or 0))
        if not task.exists():
            raise ValidationError("Không tìm thấy công việc.")
        if not task._user_can_discuss():
            raise AccessError("Bạn không có quyền thảo luận việc này.")
        text = (body or "").strip()
        if not text:
            raise ValidationError("Vui lòng nhập nội dung thảo luận.")
        # Plain text → HTML paragraphs
        safe = escape(text).replace("\n", "<br/>")
        html_body = Markup("<p>%s</p>" % safe)
        partners = task._discussion_partner_ids()
        # Theo dõi để nhận thông báo
        if partners:
            task.message_subscribe(partner_ids=partners.ids)
        notify_partners = partners - self.env.user.partner_id
        # Chat nội bộ: KHÔNG gửi email — chỉ lưu tin + thông báo Inbox + đẩy realtime (bus) cho bên kia
        msg = task.with_user(self.env.user).sudo().with_context(
            mail_notify_force_send=False,
            mail_post_autofollow=False,
        ).message_post(
            body=html_body,
            message_type="comment",
            subtype_xmlid="mail.mt_comment",
            partner_ids=[],
            author_id=self.env.user.partner_id.id,
            notify_skip_followers=True,
        )
        task._force_inbox_notifications(msg, notify_partners)
        payload = {"task_id": task.id, "author": self.env.user.name or ""}
        for partner in notify_partners | self.env.user.partner_id:
            partner._bus_send("daily_task/discussion", payload)
        return self.get_task_discussion(task.id)

    @api.model
    def get_task_detail(self, task_id):
        """Chi tiết công việc — layout 3 cột (danh sách | thông tin | trao đổi)."""
        task = self.sudo().browse(int(task_id or 0))
        if not task.exists():
            raise ValidationError("Không tìm thấy công việc.")
        if not task._user_can_discuss():
            raise AccessError("Bạn không có quyền xem công việc này.")
        data = task._to_manager_dict()
        desc_html = task.description or ""
        if not desc_html and task.note:
            desc_html = Markup("<p>%s</p>" % escape(task.note).replace("\n", "<br/>"))
        data["description_html"] = str(desc_html or "")
        data["description_text"] = (
            Markup(desc_html).striptags() if desc_html else (task.note or "")
        )
        data["assign_datetime_display"] = (
            task.assign_date.strftime("%d/%m/%Y")
            if task.assign_date
            else ""
        )
        data["checklist"] = [
            {
                "id": item.id,
                "name": item.name or "",
                "done": bool(item.done),
                "sequence": int(item.sequence or 10),
            }
            for item in task.checklist_ids.sorted(lambda i: (i.sequence, i.id))
        ]
        Attachment = self.env["ir.attachment"].sudo()
        atts = Attachment.search(
            [("res_model", "=", "daily.task"), ("res_id", "=", task.id)],
            order="id desc",
        )
        data["attachments"] = [
            {
                "id": att.id,
                "name": att.name or "",
                "mimetype": att.mimetype or "",
                "url": "/web/content/%s?download=true" % att.id,
                "is_image": bool(
                    (att.mimetype or "").startswith("image/")
                ),
                "preview_url": "/web/image/%s" % att.id
                if (att.mimetype or "").startswith("image/")
                else False,
            }
            for att in atts
        ]
        # Nhật ký thay đổi (không gồm chat comment)
        Message = self.env["mail.message"].sudo()
        logs = Message.search(
            [
                ("model", "=", "daily.task"),
                ("res_id", "=", task.id),
                ("message_type", "!=", "comment"),
            ],
            order="date desc, id desc",
            limit=40,
        )
        history = []
        for msg in logs:
            body = (msg.body or "").strip()
            text = Markup(body).striptags() if body else ""
            tracking = getattr(msg, "tracking_value_ids", False)
            if tracking:
                changes = []
                for tv in tracking:
                    field_label = ""
                    try:
                        field_label = (
                            tv.field_id.field_description
                            or tv.field_id.name
                            or ""
                        )
                    except Exception:
                        field_label = getattr(tv, "field_desc", "") or "Trường"
                    old_v = (
                        getattr(tv, "old_value_char", None)
                        or getattr(tv, "old_value_text", None)
                        or ""
                    )
                    new_v = (
                        getattr(tv, "new_value_char", None)
                        or getattr(tv, "new_value_text", None)
                        or ""
                    )
                    changes.append("%s: %s → %s" % (field_label, old_v, new_v))
                if changes:
                    text = "; ".join(changes)
            if not text:
                continue
            author = msg.author_id
            history.append(
                {
                    "id": msg.id,
                    "body_text": text,
                    "date_display": msg.date.strftime("%d/%m/%Y %H:%M")
                    if msg.date
                    else "",
                    "author_name": author.name if author else "Hệ thống",
                }
            )
        data["history"] = history
        discuss = self.get_task_discussion(task.id)
        data["messages"] = discuss.get("messages") or []
        data["discussion_count"] = discuss.get("discussion_count") or 0
        return data

    @api.model
    def add_task_checklist_item(self, task_id, name):
        task = self.sudo().browse(int(task_id or 0))
        if not task.exists() or not task._user_can_discuss():
            raise AccessError("Bạn không có quyền sửa checklist.")
        label = (name or "").strip()
        if not label:
            raise ValidationError("Nhập nội dung checklist.")
        seq = (max(task.checklist_ids.mapped("sequence") or [0]) + 10)
        self.env["daily.task.checklist.item"].sudo().create(
            {
                "task_id": task.id,
                "name": label,
                "sequence": seq,
            }
        )
        return self.get_task_detail(task.id)

    @api.model
    def set_task_checklist_done(self, item_id, done):
        item = self.env["daily.task.checklist.item"].sudo().browse(int(item_id or 0))
        if not item.exists() or not item.task_id._user_can_discuss():
            raise AccessError("Bạn không có quyền sửa checklist.")
        item.write({"done": bool(done)})
        return self.get_task_detail(item.task_id.id)

    @api.model
    def upload_task_attachment(self, task_id, name, datas, mimetype=False):
        task = self.sudo().browse(int(task_id or 0))
        if not task.exists() or not task._user_can_discuss():
            raise AccessError("Bạn không có quyền đính kèm.")
        fname = (name or "file").strip()
        if not datas:
            raise ValidationError("Không có dữ liệu file.")
        self.env["ir.attachment"].sudo().create(
            {
                "name": fname,
                "datas": datas,
                "res_model": "daily.task",
                "res_id": task.id,
                "mimetype": mimetype or False,
                "type": "binary",
            }
        )
        return self.get_task_detail(task.id)

    @api.model
    def update_task_detail_fields(self, task_id, vals):
        """Cập nhật mô tả / trạng thái từ màn chi tiết."""
        task = self.sudo().browse(int(task_id or 0))
        if not task.exists() or not task._user_can_discuss():
            raise AccessError("Bạn không có quyền sửa công việc này.")
        write_vals = {}
        if "description" in (vals or {}):
            write_vals["description"] = vals.get("description") or False
        if "note" in (vals or {}):
            write_vals["note"] = vals.get("note") or ""
        if "state" in (vals or {}) and vals.get("state") in dict(
            self._fields["state"].selection
        ):
            write_vals["state"] = vals["state"]
        if write_vals:
            task.write(write_vals)
        return self.get_task_detail(task.id)

    @api.model
    def create_from_assign(self, vals):
        """Giao việc cho nhân viên — việc vào danh sách của user được giao."""
        if not self._is_assigner():
            raise ValidationError("Bạn không có quyền giao việc.")
        hr_id = int(vals.get("assignee_id") or 0)
        if not hr_id:
            raise ValidationError("Vui lòng chọn người được giao.")
        allowed = self._assignable_employee_ids()
        if allowed is not None and hr_id not in allowed:
            raise ValidationError(
                "Bạn không được phân quyền giao việc cho nhân viên này."
            )
        name = (vals.get("name") or "").strip()
        if not name:
            raise ValidationError("Vui lòng nhập tên công việc.")
        if not vals.get("deadline"):
            raise ValidationError("Vui lòng chọn hạn hoàn thành.")
        bridge = (
            self.env["daily.task.employee"].sudo().get_or_create_from_hr(hr_id)
        )
        department_id = int(vals.get("department_id") or 0) or False
        if not department_id:
            self.env.cr.execute(
                """
                SELECT v.department_id
                  FROM hr_employee e
             LEFT JOIN hr_version v ON v.id = e.current_version_id
                 WHERE e.id = %s
                """,
                (hr_id,),
            )
            row = self.env.cr.fetchone()
            if row and row[0]:
                department_id = row[0]
        work_group_id = int(vals.get("work_group_id") or 0) or False
        if work_group_id:
            group = self.env["daily.task.work.group"].sudo().browse(work_group_id)
            if not group.exists() or not group.active:
                raise ValidationError("Hạng mục công việc không hợp lệ.")
            if department_id and group.department_id.id != department_id:
                raise ValidationError(
                    "Hạng mục phải thuộc cùng bộ phận với nhân viên được giao."
                )
            if not department_id and group.department_id:
                department_id = group.department_id.id
            # Hạng mục phải trong User áp dụng của người được giao (để trống cả 3 = cả phòng ban)
            if group.applicable_users():
                self.env.cr.execute(
                    "SELECT user_id FROM hr_employee WHERE id = %s",
                    (hr_id,),
                )
                row = self.env.cr.fetchone()
                assignee_uid = int(row[0]) if row and row[0] else False
                if not assignee_uid or not group.is_user_applicable(assignee_uid):
                    raise ValidationError(
                        "Nhân viên được giao không nằm trong User áp dụng của hạng mục «%s»."
                        % (group.name or "")
                    )
        assigner_uid = self.env.uid
        task = (
            self.with_context(daily_task_assigner_uid=assigner_uid)
            .sudo()
            .create(
                {
                    "name": name,
                    "assign_date": vals.get("assign_date")
                    or fields.Date.context_today(self),
                    "assigned_by_id": assigner_uid,
                    "deadline": vals.get("deadline"),
                    "department_id": department_id,
                    "assignee_id": bridge.id,
                    "work_group_id": work_group_id,
                    "priority": vals.get("priority") or "medium",
                    "state": vals.get("state") or "not_started",
                    "note": vals.get("note") or "",
                    "description": (
                        Markup(
                            "<p>%s</p>"
                            % escape((vals.get("note") or "").strip()).replace(
                                "\n", "<br/>"
                            )
                        )
                        if (vals.get("note") or "").strip()
                        else False
                    ),
                }
            )
        )
        task._notify_assignee_assigned()
        partners = task._discussion_partner_ids()
        if partners:
            task.message_subscribe(partner_ids=partners.ids)
        return task._to_manager_dict()

    @api.model
    def update_from_assign(self, task_id, vals):
        """Người giao cập nhật phiếu đã giao."""
        if not self._is_assigner():
            raise ValidationError("Bạn không có quyền sửa phiếu giao việc.")
        task = self.sudo().browse(int(task_id or 0))
        if not task.exists():
            raise ValidationError("Không tìm thấy công việc.")
        uid = self.env.uid
        is_assigner = bool(task.assigned_by_id and task.assigned_by_id.id == uid)
        if not ((is_assigner and not task._is_plan_locked()) or task._can_edit_task_details()):
            raise AccessError("Bạn không được sửa công việc này.")
        name = (vals.get("name") or "").strip()
        if not name:
            raise ValidationError("Vui lòng nhập tên công việc.")
        if not vals.get("deadline"):
            raise ValidationError("Vui lòng chọn hạn hoàn thành.")
        hr_id = int(vals.get("assignee_id") or 0)
        if not hr_id:
            raise ValidationError("Vui lòng chọn người được giao.")
        allowed = self._assignable_employee_ids()
        if allowed is not None and hr_id not in allowed:
            raise ValidationError(
                "Bạn không được phân quyền giao việc cho nhân viên này."
            )
        bridge = (
            self.env["daily.task.employee"].sudo().get_or_create_from_hr(hr_id)
        )
        department_id = int(vals.get("department_id") or 0) or False
        if not department_id:
            self.env.cr.execute(
                """
                SELECT v.department_id
                  FROM hr_employee e
             LEFT JOIN hr_version v ON v.id = e.current_version_id
                 WHERE e.id = %s
                """,
                (hr_id,),
            )
            row = self.env.cr.fetchone()
            if row and row[0]:
                department_id = row[0]
        work_group_id = int(vals.get("work_group_id") or 0) or False
        if work_group_id:
            group = self.env["daily.task.work.group"].sudo().browse(work_group_id)
            if not group.exists() or not group.active:
                raise ValidationError("Hạng mục công việc không hợp lệ.")
            if department_id and group.department_id.id != department_id:
                raise ValidationError(
                    "Hạng mục phải thuộc cùng bộ phận với nhân viên được giao."
                )
            if not department_id and group.department_id:
                department_id = group.department_id.id
            if group.applicable_users():
                self.env.cr.execute(
                    "SELECT user_id FROM hr_employee WHERE id = %s",
                    (hr_id,),
                )
                row = self.env.cr.fetchone()
                assignee_uid = int(row[0]) if row and row[0] else False
                if not assignee_uid or not group.is_user_applicable(assignee_uid):
                    raise ValidationError(
                        "Nhân viên được giao không nằm trong User áp dụng của hạng mục «%s»."
                        % (group.name or "")
                    )
        priority = vals.get("priority") or task.priority or "medium"
        state = vals.get("state") or task.state or "not_started"
        if priority not in dict(self._fields["priority"].selection):
            priority = "medium"
        if state not in dict(self._fields["state"].selection):
            state = "not_started"
        task.write(
            {
                "name": name,
                "deadline": vals.get("deadline"),
                "department_id": department_id,
                "assignee_id": bridge.id,
                "work_group_id": work_group_id,
                "priority": priority,
                "state": state,
                "note": vals.get("note") or "",
            }
        )
        return task._to_manager_dict()

    @api.model
    def delete_from_assign(self, task_id):
        """Người giao xóa việc mình đã giao (hoặc Administrator)."""
        if not self._is_assigner():
            raise ValidationError("Bạn không có quyền xóa phiếu giao việc.")
        task = self.sudo().browse(int(task_id or 0))
        if not task.exists():
            raise ValidationError("Không tìm thấy công việc.")
        uid = self.env.uid
        is_assigner = bool(task.assigned_by_id and task.assigned_by_id.id == uid)
        if not (self._is_system_admin() or is_assigner):
            raise AccessError(
                "Chỉ người đã giao việc hoặc Administrator mới được xóa."
            )
        task.unlink()
        return True

    @api.model
    def get_viewer_bootstrap(self):
        """Màn Xem công việc nhân viên (User A)."""
        if not self._is_viewer():
            raise ValidationError(
                "Bạn không có quyền xem công việc nhân viên khác. "
                "Cần nhóm 'Người xem' và cấu hình Phân quyền."
            )
        if self._is_manager():
            self.env.cr.execute(
                """
                SELECT e.id
                  FROM hr_employee e
                 WHERE COALESCE(e.active, true) = true
              ORDER BY e.name
                """
            )
            allowed = [r[0] for r in self.env.cr.fetchall()]
        else:
            allowed = self._viewable_employee_ids() or []
        result_emps = self._hr_employee_rows_by_ids(allowed)
        states = [
            {"value": k, "label": v}
            for k, v in self._fields["state"].selection
        ]
        return {
            "is_manager": self._is_manager(),
            "can_edit_all": self._is_manager(),
            "can_restore": self._is_system_admin(),
            "employees": result_emps,
            "states": states,
            "message": False
            if result_emps
            else "Chưa được phân quyền xem nhân viên nào. Vào Cấu hình → Phân quyền.",
        }

    @api.model
    def get_viewer_tasks(self, employee_id=None, filters=None):
        """Tổng công việc trong tháng của 1 NV — cùng nguồn bảng tổng tháng."""
        if not self._is_viewer():
            raise ValidationError("Bạn không có quyền xem.")
        filters = filters or {}
        allowed = self._viewable_employee_ids()
        emp_id = int(employee_id or 0)
        today = fields.Date.context_today(self)
        year = int(filters.get("year") or today.year)
        month = int(filters.get("month") or today.month)
        if not emp_id:
            return {
                "tasks": [],
                "rows": [],
                "kpi": {
                    "total": 0,
                    "done": 0,
                    "in_progress": 0,
                    "not_started": 0,
                    "overdue": 0,
                    "duration_minutes": 0,
                    "duration_hours": 0.0,
                },
                "can_edit": False,
                "can_delete": False,
                "year": year,
                "month": month,
            }
        if allowed is not None and emp_id not in allowed:
            raise ValidationError("Bạn không được xem công việc của nhân viên này.")

        emp = self.env["hr.employee"].sudo().browse(emp_id).exists()
        summary = self._build_monthly_summary_for_employee(
            emp, year=year, month=month, use_sudo=True
        )
        can_edit = self._is_manager() or emp_id in (self._editable_employee_ids() or [])
        can_delete = self._is_system_admin()
        rows = summary.get("rows") or []
        return {
            "tasks": rows,
            "rows": rows,
            "kpi": summary.get("kpi") or {},
            "year": summary.get("year"),
            "month": summary.get("month"),
            "date_from": summary.get("date_from"),
            "date_to": summary.get("date_to"),
            "can_edit": can_edit,
            "can_delete": can_delete,
            "message": summary.get("message") or False,
        }

    @api.model
    def get_viewer_month_counts(self, employee_ids=None, year=None, month=None):
        """Đếm nhanh tổng việc / giờ theo tháng cho nhiều NV (khi mở phòng ban)."""
        if not self._is_viewer():
            raise ValidationError("Bạn không có quyền xem.")
        allowed = self._viewable_employee_ids()
        year, month, date_from, date_to = self._month_date_bounds(year=year, month=month)
        counts = {}
        for raw in employee_ids or []:
            emp_id = int(raw or 0)
            if not emp_id:
                continue
            if allowed is not None and emp_id not in allowed:
                continue
            tasks = self.sudo().search(self._monthly_task_domain(emp_id, date_from, date_to))
            total_minutes = sum(int(t.duration_minutes or 0) for t in tasks)
            counts[str(emp_id)] = {
                "total": len(tasks),
                "duration_minutes": total_minutes,
                "duration_hours": round(total_minutes / 60.0, 2) if total_minutes else 0.0,
            }
        return {"year": year, "month": month, "counts": counts}

    @api.model
    def get_summary_report(self, year=None, month=None):
        """Báo cáo tổng theo phòng ban / nhân viên (mẫu Excel)."""
        if not self._is_viewer():
            raise ValidationError(
                "Bạn không có quyền xem báo cáo. Cần nhóm 'Người xem' "
                "hoặc quản lý."
            )
        year, month, date_from, date_to = self._month_date_bounds(year=year, month=month)
        ReportAccess = self.env["daily.task.report.access"]
        allowed_emp_ids = ReportAccess.reportable_employee_ids_for_user()

        if self._is_manager():
            self.env.cr.execute(
                """
                SELECT e.id
                  FROM hr_employee e
                 WHERE COALESCE(e.active, true) = true
              ORDER BY e.name
                """
            )
            allowed = [r[0] for r in self.env.cr.fetchall()]
        else:
            if not allowed_emp_ids:
                return {
                    "year": year,
                    "month": month,
                    "date_from": date_from.isoformat(),
                    "date_to": date_to.isoformat(),
                    "departments": [],
                    "totals": {
                        "total": 0,
                        "done": 0,
                        "in_progress": 0,
                        "not_started": 0,
                        "overdue": 0,
                        "duration_hours": 0.0,
                    },
                    "message": (
                        "Chưa được phân quyền trên Báo cáo tổng. "
                        "Vào Cấu hình → Phân quyền Báo cáo tổng "
                        "để chọn phòng ban hoặc User bị xem."
                    ),
                }
            allowed = list(allowed_emp_ids)

        employees = self._hr_employee_rows_by_ids(allowed)
        if allowed_emp_ids is not None:
            allowed_set = set(allowed_emp_ids)
            employees = [e for e in employees if e.get("id") in allowed_set]
        if not employees:
            return {
                "year": year,
                "month": month,
                "date_from": date_from.isoformat(),
                "date_to": date_to.isoformat(),
                "departments": [],
                "totals": {
                    "total": 0,
                    "done": 0,
                    "in_progress": 0,
                    "not_started": 0,
                    "overdue": 0,
                    "duration_hours": 0.0,
                },
                "message": "Không có nhân viên trong phạm vi được phân quyền.",
            }

        emp_ids = [e["id"] for e in employees]
        month_domain = [
            ("assignee_id.employee_id", "in", emp_ids),
            "|",
            "&",
            ("deadline", ">=", date_from),
            ("deadline", "<=", date_to),
            "&",
            ("assign_date", ">=", date_from),
            ("assign_date", "<=", date_to),
        ]
        tasks = self.sudo().search(month_domain)
        self._refresh_overdue_flags(tasks)

        stats_by_emp = {
            eid: {
                "total": 0,
                "done": 0,
                "in_progress": 0,
                "not_started": 0,
                "overdue": 0,
                "duration_minutes": 0,
            }
            for eid in emp_ids
        }
        for task in tasks:
            eid = (
                task.assignee_id.employee_id.id
                if task.assignee_id and task.assignee_id.employee_id
                else 0
            )
            if eid not in stats_by_emp:
                continue
            s = stats_by_emp[eid]
            s["total"] += 1
            if task.state == "done":
                s["done"] += 1
            elif task.state == "in_progress":
                s["in_progress"] += 1
            else:
                s["not_started"] += 1
            if task._is_overdue_today():
                s["overdue"] += 1
            s["duration_minutes"] += int(task.duration_minutes or 0)

        dept_map = {}
        for emp in employees:
            dept_name = (emp.get("department") or "").strip() or "Chưa có phòng ban"
            dept_key = dept_name.casefold()
            if dept_key not in dept_map:
                dept_map[dept_key] = {
                    "id": emp.get("department_id") or 0,
                    "name": dept_name,
                    "employees": [],
                }
            st = stats_by_emp.get(emp["id"]) or {}
            hours = round((st.get("duration_minutes") or 0) / 60.0, 2)
            dept_map[dept_key]["employees"].append(
                {
                    "id": emp["id"],
                    "name": emp.get("name") or "",
                    "total": st.get("total") or 0,
                    "done": st.get("done") or 0,
                    "in_progress": st.get("in_progress") or 0,
                    "not_started": st.get("not_started") or 0,
                    "overdue": st.get("overdue") or 0,
                    "duration_minutes": st.get("duration_minutes") or 0,
                    "duration_hours": hours,
                }
            )

        departments = list(dept_map.values())
        departments.sort(
            key=lambda d: (
                1 if d["name"] == "Chưa có phòng ban" else 0,
                d["name"].casefold(),
            )
        )
        for dept in departments:
            dept["employees"].sort(key=lambda e: (e.get("name") or "").casefold())
            for idx, row in enumerate(dept["employees"], start=1):
                row["stt"] = idx

        totals = {
            "total": 0,
            "done": 0,
            "in_progress": 0,
            "not_started": 0,
            "overdue": 0,
            "duration_minutes": 0,
            "duration_hours": 0.0,
        }
        for dept in departments:
            for row in dept["employees"]:
                totals["total"] += row["total"]
                totals["done"] += row["done"]
                totals["in_progress"] += row["in_progress"]
                totals["not_started"] += row["not_started"]
                totals["overdue"] += row["overdue"]
                totals["duration_minutes"] += row["duration_minutes"]
        totals["duration_hours"] = (
            round(totals["duration_minutes"] / 60.0, 2)
            if totals["duration_minutes"]
            else 0.0
        )

        return {
            "year": year,
            "month": month,
            "date_from": date_from.isoformat(),
            "date_to": date_to.isoformat(),
            "departments": departments,
            "totals": totals,
            "message": False,
        }

    @api.model
    def _report_profile_for_employee(self, employee_id):
        """Hồ sơ NV cho báo cáo cá nhân (tên, chức danh, phòng, avatar)."""
        eid = int(employee_id or 0)
        if not eid:
            return {
                "id": False,
                "name": self.env.user.name or "",
                "job_title": "",
                "department": "",
                "avatar_url": "/web/image/res.users/%s/avatar_128" % self.env.user.id,
            }
        self.env.cr.execute(
            """
            SELECT e.id,
                   e.name,
                   COALESCE(NULLIF(v.job_title, ''), j.name->>'en_US', j.name::text, '') AS job_title,
                   COALESCE(d.name->>'en_US', d.name::text, '') AS department_name
              FROM hr_employee e
         LEFT JOIN hr_version v ON v.id = e.current_version_id
         LEFT JOIN hr_job j ON j.id = v.job_id
         LEFT JOIN hr_department d ON d.id = v.department_id
             WHERE e.id = %s
             LIMIT 1
            """,
            (eid,),
        )
        row = self.env.cr.fetchone()
        if not row:
            return {
                "id": eid,
                "name": self.env.user.name or "",
                "job_title": "",
                "department": "",
                "avatar_url": "/web/image/hr.employee/%s/avatar_128" % eid,
            }
        return {
            "id": row[0],
            "name": row[1] or "",
            "job_title": row[2] or "Nhân viên",
            "department": row[3] or "",
            "avatar_url": "/web/image/hr.employee/%s/avatar_128" % row[0],
        }

    @api.model
    def get_reminder_systray(self):
        """Số việc quá hạn + sắp tới hạn (7 ngày) — chuông header.

        Dùng search_count nhẹ — KHÔNG gọi get_report_overview (rất chậm).
        """
        from datetime import timedelta

        today = fields.Date.context_today(self)
        soon = today + timedelta(days=7)
        try:
            overdue = self.search_count([("is_overdue", "=", True)])
            upcoming = self.search_count(
                [
                    ("state", "!=", "done"),
                    ("is_overdue", "=", False),
                    ("deadline", "!=", False),
                    ("deadline", ">=", today),
                    ("deadline", "<=", soon),
                ]
            )
            # Ghi chú cá nhân (nếu có module)
            note_ov = note_up = 0
            try:
                self.env.cr.execute("SELECT to_regclass('public.daily_work_note')")
                if self.env.cr.fetchone()[0] and "daily.work.note" in self.env:
                    rows_ov, rows_up = (
                        self.env["daily.work.note"]
                        .sudo()
                        .get_reminder_rows_for_user(
                            self.env.user.id, today=today, upcoming_days=7
                        )
                    )
                    note_ov = len(rows_ov or [])
                    note_up = len(rows_up or [])
            except Exception:
                self.env.cr.rollback()
                note_ov = note_up = 0
            overdue += note_ov
            upcoming += note_up
            return {
                "overdue": overdue,
                "upcoming": upcoming,
                "total": overdue + upcoming,
            }
        except Exception:
            return {"overdue": 0, "upcoming": 0, "total": 0}

    @api.model
    def get_report_overview(self, year=None, month=None, filters=None):
        """
        Báo cáo công việc cá nhân (mẫu dashboard): KPI + biểu đồ + hôm nay /
        deadline / nhắc việc + bảng + đánh giá.
        filters: department_id, employee_id, work_group_id, state, search, team
        """
        from collections import defaultdict
        from datetime import timedelta

        filters = filters or {}
        year, month, date_from, date_to = self._month_date_bounds(year=year, month=month)
        today = fields.Date.context_today(self)
        ReportAccess = self.env["daily.task.report.access"]
        allowed_emp_ids = ReportAccess.reportable_employee_ids_for_user()
        my = self._my_hr_employee()

        if self._is_manager():
            self.env.cr.execute(
                """
                SELECT e.id FROM hr_employee e
                 WHERE COALESCE(e.active, true) = true
              ORDER BY e.name
                """
            )
            allowed = [r[0] for r in self.env.cr.fetchall()]
        elif self._is_viewer():
            if not filters.get("team") and not allowed_emp_ids and not my:
                return {
                    "year": year,
                    "month": month,
                    "message": (
                        "Chưa được phân quyền Báo cáo tổng. "
                        "Vào Cấu hình → Phân quyền Báo cáo tổng."
                    ),
                    "user_name": self.env.user.name or "",
                    "profile": self._report_profile_for_employee(False),
                    "kpi": {},
                    "rows": [],
                    "groups": [],
                    "charts": {},
                    "today": {"date_label": "", "tasks": [], "total_hours": 0},
                    "deadlines": {"in_1_day": [], "in_2_3_days": [], "this_week": []},
                    "reminders": {"overdue": 0, "today": 0, "tomorrow": 0, "this_week": 0},
                    "evaluation": {},
                    "filters": {"departments": [], "employees": [], "work_groups": []},
                    "can_delete": self._is_system_admin(),
                }
            allowed = list(allowed_emp_ids or [])
            if my and my.id not in allowed:
                allowed.append(my.id)
        elif my:
            allowed = [my.id]
        elif filters.get("team"):
            allowed = []
        else:
            raise ValidationError(
                "Không tìm thấy hồ sơ nhân viên gắn với tài khoản. "
                "Liên hệ quản trị để liên kết hr.employee."
            )

        employees = self._hr_employee_rows_by_ids(allowed)
        emp_ids = [e["id"] for e in employees]
        emp_id = int(filters.get("employee_id") or 0)
        wg_id = int(filters.get("work_group_id") or 0)
        state_f = (filters.get("state") or "").strip()
        search = (filters.get("search") or "").strip().lower()
        personal_only = bool(filters.get("personal_only"))
        team = bool(filters.get("team"))
        dept_id = 0

        # Dashboard cá nhân: luôn khóa đúng user đang đăng nhập.
        # Báo cáo team: gom mọi việc của phòng ban, không khóa một nhân viên.
        if team:
            dept_id = self._resolve_team_department_id(filters)
            if not dept_id:
                return {
                    "year": year,
                    "month": month,
                    "message": (
                        "Tài khoản chưa gắn phòng ban nên chưa xem được báo cáo team."
                    ),
                    "user_name": self.env.user.name or "",
                    "profile": {},
                    "kpi": {},
                    "rows": [],
                    "assign_rows": [],
                    "groups": [],
                    "charts": {},
                    "today": {"date_label": "", "tasks": [], "total_hours": 0},
                    "deadlines": {"in_1_day": [], "in_2_3_days": [], "this_week": []},
                    "reminders": {"overdue": 0, "today": 0, "tomorrow": 0, "this_week": 0},
                    "evaluation": {},
                    "filters": {"departments": [], "employees": [], "work_groups": []},
                    "can_delete": False,
                    "can_pick_employee": False,
                    "can_pick_department": False,
                    "team": True,
                    "report_title": "Báo cáo CV chi tiết team",
                }
            emp_id = 0
        elif personal_only:
            if not my:
                raise ValidationError(
                    "Không tìm thấy hồ sơ nhân viên gắn với tài khoản. "
                    "Liên hệ quản trị để liên kết hr.employee."
                )
            emp_id = my.id
        elif not emp_id:
            # Mặc định xem cá nhân: NV đang đăng nhập (nếu được phép)
            if my and my.id in (emp_ids or []):
                emp_id = my.id
            elif emp_ids:
                emp_id = emp_ids[0]
        elif emp_id not in emp_ids:
            # NV ngoài phạm vi được xem (Phân quyền Báo cáo tổng / «Xem báo cáo NV») → về NV của mình
            if my and my.id in emp_ids:
                emp_id = my.id
            else:
                emp_id = emp_ids[0] if emp_ids else 0

        profile = self._report_profile_for_employee(emp_id)

        if team:
            domain = [
                ("department_id", "=", dept_id),
                "|",
                "&",
                ("deadline", ">=", date_from),
                ("deadline", "<=", date_to),
                "&",
                ("assign_date", ">=", date_from),
                ("assign_date", "<=", date_to),
            ]
        else:
            domain = [
                ("assignee_id.employee_id", "=", emp_id or 0),
                "|",
                "&",
                ("deadline", ">=", date_from),
                ("deadline", "<=", date_to),
                "&",
                ("assign_date", ">=", date_from),
                ("assign_date", "<=", date_to),
            ]
        if wg_id:
            domain.append(("work_group_id", "=", wg_id))
        if state_f in ("done", "in_progress", "not_started"):
            domain.append(("state", "=", state_f))

        tasks = self.sudo().search(domain, order="deadline asc, id asc")
        self._refresh_overdue_flags(tasks)

        rows = []
        for task in tasks:
            data = task._to_manager_dict()
            if search:
                blob = " ".join(
                    [
                        data.get("name") or "",
                        data.get("work_group_label") or "",
                        data.get("assignee_name") or "",
                        data.get("note") or "",
                    ]
                ).lower()
                if search not in blob:
                    continue
            rows.append(data)
        for idx, row in enumerate(rows, start=1):
            row["stt"] = idx
            heid = row.get("hr_employee_id") or False
            row["assignee_avatar"] = (
                "/web/image/hr.employee/%s/avatar_128" % heid
                if heid
                else "/web/image/res.users/%s/avatar_128" % self.env.user.id
            )

        # Nhóm theo hạng mục (bảng danh sách): gộp các CV con cùng tên hạng mục
        # ("1. Camera" / "Camera" → 1 nhóm), thứ tự giống Bảng hạng mục
        WG = self.env["daily.task.work.group"].sudo()

        def _cat_key(label):
            return " ".join(WG._norm_category_name(label).split()).casefold()

        cat_order = {}
        # Lưu ý: KHÔNG đặt tên biến vòng lặp là `team` / `dept` — trùng biến cờ báo cáo team của hàm này
        for board_dept in WG.get_category_board_data().get("departments") or []:
            for board_team in board_dept.get("teams") or []:
                for cat in board_team.get("categories") or []:
                    cat_order.setdefault(_cat_key(cat.get("name")), len(cat_order))

        group_map = {}
        group_order = []
        for r in rows:
            raw_label = (r.get("work_group_label") or "").strip()
            key = _cat_key(raw_label) if r.get("work_group_id") and raw_label else 0
            label = " ".join(WG._norm_category_name(raw_label).split()) if key else "Không có hạng mục"
            if key not in group_map:
                group_map[key] = {
                    "key": "cat:%s" % key if key else "0",
                    "label": label,
                    "rows": [],
                    "minutes": 0,
                    "pct_sum": 0,
                    "done": 0,
                }
                group_order.append(key)
            g = group_map[key]
            g["rows"].append(r)
            g["minutes"] += int(r.get("duration_minutes") or 0)
            g["pct_sum"] += int(r.get("completion_percent") or 0)
            if r.get("state") == "done":
                g["done"] += 1

        groups = []
        for key in group_order:
            g = group_map[key]
            count = len(g["rows"])
            g_avg = round(g["pct_sum"] / float(count), 1) if count else 0.0
            g_hours = round(g["minutes"] / 60.0, 2) if g["minutes"] else 0.0
            # STT trong từng nhóm
            for idx, row in enumerate(g["rows"], start=1):
                row["stt"] = idx
            groups.append(
                {
                    "key": g["key"],
                    "label": g["label"],
                    "count": count,
                    "duration_hours": g_hours,
                    "avg_progress": g_avg,
                    "efficiency": g_avg,
                    "meta": "%s việc · %s giờ · %s%% HT"
                    % (
                        count,
                        ("%.2f" % g_hours).rstrip("0").rstrip(".") or "0",
                        g_avg,
                    ),
                    "rows": g["rows"],
                }
            )
        groups.sort(
            key=lambda x: (
                0 if x["key"] != "0" else 1,
                cat_order.get(_cat_key(x["label"]), 10**6),
                str(x["label"] or "").casefold(),
            )
        )

        # KPI
        total = len(rows)
        done = sum(1 for r in rows if r.get("state") == "done")
        in_progress = sum(1 for r in rows if r.get("state") == "in_progress")
        not_started = sum(1 for r in rows if r.get("state") == "not_started")
        overdue = sum(
            1
            for r in rows
            if r.get("is_active_overdue")
            or (r.get("state") != "done" and (r.get("overdue_days") or 0) > 0)
        )
        # TỔNG THỜI GIAN = phút của các việc ĐÃ HOÀN THÀNH — khớp cột THỰC HIỆN của Báo cáo công việc tháng
        minutes = sum(int(r.get("duration_minutes") or 0) for r in rows if r.get("state") == "done")
        hours = round(minutes / 60.0, 1) if minutes else 0.0
        avg_progress = (
            round(
                sum(int(r.get("completion_percent") or 0) for r in rows) / float(len(rows)),
                1,
            )
            if rows
            else 0.0
        )
        # HIỆU SUẤT = kết quả sau cùng do Quản lý đánh giá (% Hoàn thành trên Kiểm tra CV),
        # trung bình trên mọi việc trong tháng (việc chưa được đánh giá tính 0%)
        eval_tasks = self.sudo().browse([r["id"] for r in rows if r.get("id")])
        efficiency = (
            round(sum(int(t.manager_eval_percent or 0) for t in eval_tasks) / float(len(eval_tasks)), 1)
            if eval_tasks
            else 0.0
        )

        # Thời gian theo hạng mục (biểu đồ ngang)
        time_map = defaultdict(int)
        for r in rows:
            label = (r.get("work_group_label") or "").strip() or "Khác"
            time_map[label] += int(r.get("duration_minutes") or 0)
        time_items = sorted(time_map.items(), key=lambda x: -x[1])[:6]
        cat_colors = ["#3b82f6", "#22c55e", "#eab308", "#a855f7", "#94a3b8", "#14b8a6"]
        by_time_category = {
            "labels": [x[0] for x in time_items],
            "values": [round(x[1] / 60.0, 1) for x in time_items],
            "colors": cat_colors[: len(time_items)],
        }

        # Donut: Hoàn thành / Đang thực hiện / Quá hạn / Chưa bắt đầu
        # (Quá hạn ưu tiên hơn trạng thái chưa xong)
        st_done = done
        st_progress = sum(
            1
            for r in rows
            if r.get("state") == "in_progress" and not r.get("is_active_overdue")
        )
        st_overdue = overdue
        st_todo = sum(
            1
            for r in rows
            if r.get("state") == "not_started" and not r.get("is_active_overdue")
        )
        state_legend = [
            {"key": "done", "label": "Hoàn thành", "count": st_done, "color": "#22c55e"},
            {
                "key": "in_progress",
                "label": "Đang thực hiện",
                "count": st_progress,
                "color": "#eab308",
            },
            {"key": "overdue", "label": "Quá hạn", "count": st_overdue, "color": "#ef4444"},
            {
                "key": "not_started",
                "label": "Chưa bắt đầu",
                "count": st_todo,
                "color": "#94a3b8",
            },
        ]
        for item in state_legend:
            item["pct"] = (
                round((item["count"] / float(total)) * 100, 1) if total else 0.0
            )
        by_state = {
            "labels": [x["label"] for x in state_legend],
            "values": [x["count"] for x in state_legend],
            "colors": [x["color"] for x in state_legend],
            "legend": state_legend,
            "center_total": total,
        }

        week_buckets = defaultdict(list)
        for r in rows:
            raw = r.get("deadline") or r.get("assign_date") or ""
            try:
                d = fields.Date.to_date(raw) if raw else False
            except Exception:
                d = False
            if not d:
                continue
            week_idx = min(5, max(1, ((d.day - 1) // 7) + 1))
            week_buckets[week_idx].append(int(r.get("completion_percent") or 0))
        weekly = {
            "labels": ["Tuần %s" % w for w in range(1, 6)],
            "values": [
                round(sum(week_buckets[w]) / float(len(week_buckets[w])), 1)
                if week_buckets.get(w)
                else 0.0
                for w in range(1, 6)
            ],
        }

        # Biểu đồ cột chồng theo thành viên (Báo cáo team)
        by_member = False
        if team:
            member_map = {}
            member_order = []
            for r in rows:
                aid = r.get("assignee_id") or 0
                aname = (r.get("assignee_name") or "").strip() or "Không xác định"
                if aid not in member_map:
                    parts = aname.split()
                    member_map[aid] = {
                        "name": aname,
                        "short": parts[-1] if parts else aname,
                        "done": 0,
                        "in_progress": 0,
                        "overdue": 0,
                        "not_started": 0,
                    }
                    member_order.append(aid)
                m = member_map[aid]
                if r.get("state") == "done":
                    m["done"] += 1
                elif r.get("is_active_overdue"):
                    m["overdue"] += 1
                elif r.get("state") == "in_progress":
                    m["in_progress"] += 1
                else:
                    m["not_started"] += 1
            members = [member_map[aid] for aid in member_order]
            by_member = {
                "labels": [m["short"] for m in members],
                "full_names": [m["name"] for m in members],
                "datasets": [
                    {
                        "key": "done",
                        "label": "Hoàn thành",
                        "color": "#22c55e",
                        "data": [m["done"] for m in members],
                    },
                    {
                        "key": "in_progress",
                        "label": "Đang thực hiện",
                        "color": "#eab308",
                        "data": [m["in_progress"] for m in members],
                    },
                    {
                        "key": "overdue",
                        "label": "Chưa hoàn thành",
                        "color": "#ef4444",
                        "data": [m["overdue"] for m in members],
                    },
                    {
                        "key": "not_started",
                        "label": "Chưa bắt đầu",
                        "color": "#94a3b8",
                        "data": [m["not_started"] for m in members],
                    },
                ],
            }

        pri_order = [("high", "Cao", "#ef4444"), ("medium", "Trung bình", "#f59e0b"), ("low", "Thấp", "#3b82f6")]
        pri_counts = {k: sum(1 for r in rows if r.get("priority") == k) for k, _l, _c in pri_order}
        by_priority = {
            "labels": [l for _k, l, _c in pri_order],
            "values": [pri_counts[k] for k, _l, _c in pri_order],
            "colors": [c for _k, _l, c in pri_order],
        }
        wg_colors = ["#6366f1", "#22c55e", "#f59e0b", "#06b6d4", "#a855f7", "#94a3b8"]
        by_work_group = {
            "labels": [g["label"] for g in groups[:6]],
            "values": [g["count"] for g in groups[:6]],
            "colors": wg_colors[: max(1, min(6, len(groups)))],
        }

        # Việc active (không giới hạn tháng) cho hôm nay / deadline / nhắc
        if team:
            active_domain = [
                ("department_id", "=", dept_id),
                ("state", "!=", "done"),
            ]
        else:
            active_domain = [
                ("assignee_id.employee_id", "=", emp_id or 0),
                ("state", "!=", "done"),
            ]
        active = self.sudo().search(active_domain, order="deadline asc, id asc")
        self._refresh_overdue_flags(active)
        active_rows = []
        for t in active:
            data = t._to_manager_dict()
            heid = data.get("hr_employee_id") or False
            data["assignee_avatar"] = (
                "/web/image/hr.employee/%s/avatar_128" % heid
                if heid
                else "/web/image/res.users/%s/avatar_128" % self.env.user.id
            )
            active_rows.append(data)

        weekday_vi = [
            "Thứ Hai",
            "Thứ Ba",
            "Thứ Tư",
            "Thứ Năm",
            "Thứ Sáu",
            "Thứ Bảy",
            "Chủ Nhật",
        ]
        today_label = "%s, %s" % (
            weekday_vi[today.weekday()],
            today.strftime("%d/%m/%Y"),
        )

        def _deadline(r):
            raw = r.get("deadline") or ""
            try:
                return fields.Date.to_date(raw) if raw else False
            except Exception:
                return False

        def _in_range(r, d_from, d_to):
            d = _deadline(r)
            if not d:
                return False
            return d_from <= d <= d_to

        # Việc hạn đúng hôm nay
        today_tasks = [r for r in active_rows if _deadline(r) == today]
        today_hours = round(
            sum(float(r.get("duration_hours") or 0) for r in today_tasks), 1
        )

        d1 = today + timedelta(days=1)
        d3 = today + timedelta(days=3)
        week_end = today + timedelta(days=(6 - today.weekday()))
        upcoming_end = today + timedelta(days=7)
        deadlines = {
            "in_1_day": [r for r in active_rows if _in_range(r, d1, d1)],
            "in_2_3_days": [r for r in active_rows if _in_range(r, today + timedelta(days=2), d3)],
            "this_week": [
                r
                for r in active_rows
                if _in_range(r, today + timedelta(days=4), week_end)
            ],
        }
        overdue_tasks = [r for r in active_rows if r.get("is_active_overdue")]
        # Sắp tới hạn: còn hạn từ hôm nay → 7 ngày tới (chưa quá hạn)
        upcoming_tasks = [
            r
            for r in active_rows
            if not r.get("is_active_overdue") and _in_range(r, today, upcoming_end)
        ]
        for row in overdue_tasks + upcoming_tasks:
            row.setdefault("source", "task")

        # Ghi chú công việc: ngày ghi chú gắn với chuông Nhắc việc
        note_user_id = False
        if emp_id:
            emp_rec = self.env["hr.employee"].sudo().browse(emp_id).exists()
            if emp_rec and emp_rec.user_id:
                note_user_id = emp_rec.user_id.id
        if not note_user_id and personal_only:
            note_user_id = self.env.user.id
        note_overdue, note_upcoming = [], []
        try:
            self.env.cr.execute(
                "SELECT to_regclass('public.daily_work_note')"
            )
            has_table = bool(self.env.cr.fetchone()[0])
            if (
                has_table
                and note_user_id
                and "daily.work.note" in self.env
            ):
                note_overdue, note_upcoming = (
                    self.env["daily.work.note"]
                    .sudo()
                    .get_reminder_rows_for_user(
                        note_user_id, today=today, upcoming_days=7
                    )
                )
        except Exception:
            self.env.cr.rollback()
            note_overdue, note_upcoming = [], []
        overdue_tasks = overdue_tasks + note_overdue
        upcoming_tasks = upcoming_tasks + note_upcoming

        def _sort_deadline(r):
            raw = r.get("deadline") or ""
            try:
                return fields.Date.to_date(raw) if raw else today
            except Exception:
                return today

        overdue_tasks = sorted(overdue_tasks, key=_sort_deadline)
        upcoming_tasks = sorted(upcoming_tasks, key=_sort_deadline)
        for idx, row in enumerate(overdue_tasks, start=1):
            row["stt"] = idx
        for idx, row in enumerate(upcoming_tasks, start=1):
            row["stt"] = idx
        reminders = {
            "overdue": len(overdue_tasks),
            "today": len(today_tasks)
            + sum(1 for r in note_upcoming if r.get("deadline") == today.isoformat()),
            "tomorrow": len(deadlines["in_1_day"]),
            "this_week": sum(
                1 for r in active_rows if _in_range(r, today, week_end)
            ),
            "upcoming": len(upcoming_tasks),
            "overdue_tasks": overdue_tasks,
            "upcoming_tasks": upcoming_tasks,
        }
        near_deadline = len(
            [
                r
                for r in active_rows
                if not r.get("is_active_overdue") and _in_range(r, today, d3)
            ]
        )
        recent_tasks = sorted(
            rows,
            key=lambda r: int(r.get("id") or 0),
            reverse=True,
        )[:8]
        alerts = [
            {
                "key": "overdue",
                "tone": "danger",
                "icon": "fa-exclamation-circle",
                "title": "%s việc quá hạn" % len(overdue_tasks),
                "subtitle": "Cần xử lý ngay",
                "count": len(overdue_tasks),
            },
            {
                "key": "near",
                "tone": "warning",
                "icon": "fa-clock-o",
                "title": "%s việc gần đến hạn" % near_deadline,
                "subtitle": "Trong 3 ngày tới",
                "count": near_deadline,
            },
            {
                "key": "today",
                "tone": "info",
                "icon": "fa-calendar-check-o",
                "title": "%s việc hôm nay" % len(today_tasks),
                "subtitle": today_label,
                "count": len(today_tasks),
            },
        ]
        hour = fields.Datetime.context_timestamp(self, fields.Datetime.now()).hour
        if hour < 12:
            greet = "Chào buổi sáng"
        elif hour < 18:
            greet = "Chào buổi chiều"
        else:
            greet = "Chào buổi tối"

        # Xếp loại theo kết quả Quản lý đánh giá
        rating = "Trung bình"
        if efficiency >= 85:
            rating = "Tốt"
        elif efficiency >= 70:
            rating = "Khá"
        elif efficiency < 50:
            rating = "Cần cải thiện"
        stars = min(5.0, round((efficiency / 20.0) * 2) / 2.0) if efficiency else 0.0

        depts = {}
        for e in employees:
            did = e.get("department_id") or 0
            if did and did not in depts:
                depts[did] = e.get("department") or "—"
        work_groups = self.env["daily.task.work.group"].sudo().search_read(
            [("active", "=", True)],
            ["id", "name"],
            order="name",
            limit=200,
        )

        report_title = "BÁO CÁO CÔNG VIỆC CÁ NHÂN"
        can_pick_department = False
        selected_department_id = False
        department_options = [
            {"id": k, "name": v}
            for k, v in sorted(depts.items(), key=lambda x: x[1])
        ]
        if team:
            report_title = "Báo cáo CV chi tiết team"
            dept = self.env["hr.department"].sudo().browse(dept_id)
            member_count = self.env["hr.employee"].sudo().search_count(
                [("department_id", "=", dept_id), ("active", "=", True)]
            )
            profile = {
                "id": False,
                "name": dept.display_name or "Team",
                "job_title": "Team",
                "department": "%s nhân viên" % member_count,
                "avatar_url": False,
            }
            selected_department_id = dept_id
            if self._is_manager():
                department_options = [
                    {"id": d.id, "name": d.display_name or d.name or "—"}
                    for d in self.env["hr.department"].sudo().search(
                        [("active", "=", True)], order="name"
                    )
                ]
                can_pick_department = len(department_options) > 1
            else:
                department_options = [{"id": dept_id, "name": profile["name"]}]

        assign_rows = self._build_team_assign_rows(tasks) if team else []

        return {
            "year": year,
            "month": month,
            "date_from": date_from.isoformat(),
            "date_to": date_to.isoformat(),
            "message": False,
            "user_name": self.env.user.name or "",
            "profile": profile,
            "selected_employee_id": emp_id,
            "kpi": {
                "total": total,
                "done": done,
                "in_progress": in_progress,
                "not_started": not_started,
                "overdue": overdue,
                "near_deadline": near_deadline,
                "duration_hours": hours,
                "efficiency": efficiency,
                "avg_progress": avg_progress,
                "done_pct": round((done / float(total)) * 100, 1) if total else 0.0,
                "in_progress_pct": round((in_progress / float(total)) * 100, 1)
                if total
                else 0.0,
                "not_started_pct": round((not_started / float(total)) * 100, 1)
                if total
                else 0.0,
                "overdue_pct": round((overdue / float(total)) * 100, 1) if total else 0.0,
                "near_deadline_pct": round((near_deadline / float(total)) * 100, 1)
                if total
                else 0.0,
                "rating": rating,
            },
            "rows": rows,
            "assign_rows": assign_rows,
            "groups": groups,
            "charts": {
                "by_state": by_state,
                "by_time_category": by_time_category,
                "by_priority": by_priority,
                "by_work_group": by_work_group,
                "weekly": weekly,
                "by_member": by_member,
            },
            "today": {
                "date_label": today_label,
                "tasks": today_tasks,
                "total_hours": today_hours,
            },
            "deadlines": deadlines,
            "reminders": reminders,
            "recent_tasks": recent_tasks,
            "alerts": alerts,
            "greeting": greet,
            "evaluation": {
                "score": efficiency,
                "stars": stars,
                "rating": rating,
                "total": total,
                "done": done,
                "overdue": overdue,
                "hours": hours,
            },
            "filters": {
                "departments": department_options,
                "employees": [
                    {
                        "id": e["id"],
                        "name": e.get("name") or "",
                        "department_id": e.get("department_id") or 0,
                    }
                    for e in employees
                ],
                "work_groups": work_groups,
            },
            "can_delete": self._is_system_admin(),
            "can_pick_employee": False
            if team or personal_only
            else (self._is_viewer() or self._is_manager()),
            "can_pick_department": can_pick_department,
            "selected_department_id": selected_department_id,
            "team": team,
            "report_title": report_title,
            "personal_only": personal_only,
        }

    @api.model
    def _personal_report_sign_block(self, preparer_name=None):
        """Khối chữ ký cuối báo cáo: địa điểm/ngày + 3 cột ký."""
        today = fields.Date.context_today(self)
        ICP = self.env["ir.config_parameter"].sudo()
        place = ICP.get_param("daily_work_task.sign_place", "TP.HCM") or "TP.HCM"
        # Người lập = user đăng nhập (có thể ghi đè bằng preparer_name)
        preparer = (preparer_name or "").strip() or (self.env.user.name or "").strip() or "—"
        dept_head = ICP.get_param("daily_work_task.sign_dept_head", "") or ""
        director = (
            ICP.get_param("daily_work_task.sign_director", "Huỳnh Thị Thanh Tâm")
            or "Huỳnh Thị Thanh Tâm"
        )
        return {
            "date_label": "%s, ngày %02d tháng %02d năm %s"
            % (place, today.day, today.month, today.year),
            "preparer": preparer,
            "dept_head": dept_head,
            "director": director,
        }

    @api.model
    def _work_group_export_icon(self, label):
        text = (label or "").casefold()
        if any(k in text for k in ("máy vi tính", "vi tính", "cntt", "tin học", "laptop")):
            return "💻"
        if "camera" in text:
            return "📷"
        if "điện" in text:
            return "⚡"
        if any(k in text for k in ("máy lạnh", "điều hòa")):
            return "❄️"
        if "xe" in text:
            return "🚗"
        return "📁"

    @api.model
    def _decode_data_url_image(self, data_url):
        """Decode data:image/...;base64,... → BytesIO PNG."""
        import base64
        import io

        if not data_url:
            return False
        raw = data_url
        if isinstance(raw, str) and "," in raw:
            raw = raw.split(",", 1)[1]
        try:
            bio = io.BytesIO(base64.b64decode(raw))
            bio.seek(0)
            return bio
        except Exception:
            return False

    @api.model
    def _png_image_size(self, bio):
        """Đọc width/height từ PNG header (không cần Pillow)."""
        if not bio:
            return 0, 0
        try:
            pos = bio.tell()
            bio.seek(0)
            header = bio.read(24)
            bio.seek(pos)
            if len(header) >= 24 and header[12:16] == b"IHDR":
                w = int.from_bytes(header[16:20], "big")
                h = int.from_bytes(header[20:24], "big")
                return w, h
        except Exception:
            pass
        return 0, 0

    @api.model
    def _excel_fit_image_options(self, bio, target_w_px, target_h_px, pad=8):
        """Scale + offset để ảnh vừa khung ô Excel (giữ tỉ lệ, căn giữa)."""
        w, h = self._png_image_size(bio)
        if not w or not h or target_w_px <= 0 or target_h_px <= 0:
            return {
                "image_data": bio,
                "x_scale": 0.35,
                "y_scale": 0.35,
                "x_offset": pad,
                "y_offset": pad,
                "object_position": 1,
            }
        avail_w = max(40, target_w_px - pad * 2)
        avail_h = max(40, target_h_px - pad * 2)
        scale = min(avail_w / float(w), avail_h / float(h))
        # Không phóng quá lớn ảnh nhỏ
        scale = min(scale, 1.0)
        drawn_w = w * scale
        drawn_h = h * scale
        x_offset = max(0, int(pad + (avail_w - drawn_w) / 2))
        y_offset = max(0, int(pad + (avail_h - drawn_h) / 2))
        return {
            "image_data": bio,
            "x_scale": scale,
            "y_scale": scale,
            "x_offset": x_offset,
            "y_offset": y_offset,
            "object_position": 1,
        }

    @api.model
    def export_personal_report_excel(self, year=None, month=None, filters=None, chart_images=None):
        """
        Xuất Excel báo cáo cá nhân: logo + KPI + ảnh biểu đồ (từ canvas) + bảng nhóm.
        chart_images: {state, weekly, eval} dataURL base64 từ UI.
        """
        import base64
        import io
        import re

        try:
            import xlsxwriter
        except ImportError as exc:
            raise ValidationError(
                "Thiếu thư viện xlsxwriter. Cài đặt: pip install xlsxwriter"
            ) from exc

        data = self.get_report_overview(year=year, month=month, filters=filters or {})
        if data.get("message"):
            raise ValidationError(data["message"])

        year = data["year"]
        month = data["month"]
        profile = data.get("profile") or {}
        kpi = data.get("kpi") or {}
        evaluation = data.get("evaluation") or {}
        groups = data.get("groups") or []
        chart_images = chart_images or {}

        buffer = io.BytesIO()
        wb = xlsxwriter.Workbook(buffer, {"in_memory": True})
        ws = wb.add_worksheet("Bao_cao_ca_nhan")
        ws.set_landscape()
        ws.set_paper(9)
        ws.set_margins(left=0.35, right=0.35, top=0.4, bottom=0.4)
        ws.hide_gridlines(2)

        FONT = "Times New Roman"
        GREEN = "#166534"
        GREEN_SOFT = "#ecfdf5"
        GREEN_MID = "#bbf7d0"
        BORDER_CLR = "#166534"

        def fmt(**kw):
            d = {"font_name": FONT, "font_size": 11}
            d.update(kw)
            return wb.add_format(d)

        # Khung ngoài section
        box_title = fmt(
            bold=True, font_size=12, font_color="#14532d", bg_color=GREEN_SOFT,
            align="left", valign="vcenter",
            border=2, border_color=BORDER_CLR,
        )
        box_empty = fmt(border=1, border_color=BORDER_CLR, bg_color="#ffffff")
        box_empty_soft = fmt(border=1, border_color=GREEN_MID, bg_color="#f8fafc")

        title_fmt = fmt(
            bold=True, font_size=16, font_color="#14532d", align="center", valign="vcenter",
            border=1, border_color=BORDER_CLR, bg_color="#ffffff",
        )
        sub_fmt = fmt(
            bold=True, font_size=11, font_color="#166534", align="center", valign="vcenter",
            border=1, border_color=BORDER_CLR,
        )
        meta_fmt = fmt(
            font_size=10, font_color="#334155", align="center", valign="vcenter",
            border=1, border_color=BORDER_CLR,
        )
        kpi_label = fmt(
            bold=True, font_size=9, font_color="#64748b", align="center", valign="vcenter",
            border=1, border_color=GREEN_MID, bg_color=GREEN_SOFT,
        )
        kpi_val = fmt(
            bold=True, font_size=14, font_color="#14532d", align="center", valign="vcenter",
            border=1, border_color=GREEN_MID, bg_color="#ffffff",
        )
        kpi_sub = fmt(
            font_size=9, font_color="#64748b", align="center", valign="vcenter",
            border=1, border_color=GREEN_MID, bg_color="#ffffff",
        )
        chart_caption = fmt(
            bold=True, font_size=10, font_color="#14532d", align="center", valign="vcenter",
            border=1, border_color=BORDER_CLR, bg_color=GREEN_SOFT,
        )
        chart_body = fmt(
            border=2, border_color=BORDER_CLR, bg_color="#ffffff", valign="vcenter",
        )
        section_fmt = box_title
        group_fmt = fmt(
            bold=True, font_size=11, font_color="#14532d", bg_color="#f0fdf4",
            border=2, border_color=BORDER_CLR, valign="vcenter",
        )
        header_fmt = fmt(
            bold=True, font_size=10, bg_color=GREEN, font_color="#ffffff",
            align="center", valign="vcenter",
            border=1, border_color=BORDER_CLR,
        )
        cell_fmt = fmt(border=1, border_color="#94a3b8", valign="vcenter", text_wrap=True)
        center_fmt = fmt(
            border=1, border_color="#94a3b8", align="center", valign="vcenter",
        )
        urgent_fmt = fmt(
            border=1, border_color="#94a3b8", font_color="#dc2626", bold=True, valign="vcenter",
        )
        frame_fill = fmt(border=2, border_color=BORDER_CLR, bg_color="#ffffff")

        # Cột rộng
        widths = [6, 28, 12, 12, 14, 12, 11, 18, 22, 12]
        for i, w in enumerate(widths):
            ws.set_column(i, i, w)

        r = 0
        # ===== KHUNG HEADER =====
        # Hàng 1: logo | tiêu đề
        logo = self._sataco_logo_bytes()
        if logo:
            ws.set_row(r, 70)
            ws.insert_image(
                r, 0, "sataco_logo.png",
                {"image_data": logo, "x_scale": 0.85, "y_scale": 0.85},
            )
        ws.write(r, 0, "", frame_fill)
        ws.write(r, 1, "", frame_fill)
        report_title = data.get("report_title") or "BÁO CÁO CÔNG VIỆC CÁ NHÂN"
        ws.merge_range(r, 2, r, 9, report_title, title_fmt)
        r += 1
        # Hàng 2: họ tên · phòng ban (căn giữa, cạnh tiêu đề)
        name_dept = "%s%s" % (
            profile.get("name") or "",
            (" · %s" % profile.get("department")) if profile.get("department") else "",
        )
        ws.merge_range(r, 2, r, 9, name_dept, sub_fmt)
        ws.write(r, 0, "", frame_fill)
        ws.write(r, 1, "", frame_fill)
        r += 1
        # Hàng 3: Tháng MM/YYYY — dòng riêng, căn giữa toàn bảng
        month_fmt = fmt(
            bold=True, font_size=12, font_color="#166534",
            align="center", valign="vcenter",
            border=1, border_color=BORDER_CLR,
        )
        ws.merge_range(r, 0, r, 9, "Tháng %02d/%s" % (month, year), month_fmt)
        r += 2

        # ===== KHUNG KPI =====
        ws.merge_range(r, 0, r, 9, "  ■ TỔNG QUAN KPI", section_fmt)
        r += 1
        kpi_items = [
            ("Tổng CV", kpi.get("total"), "100%"),
            ("Hoàn thành", kpi.get("done"), "%s%%" % (kpi.get("done_pct") or 0)),
            ("Đang thực hiện", kpi.get("in_progress"), "%s%%" % (kpi.get("in_progress_pct") or 0)),
            ("Quá hạn", kpi.get("overdue"), "%s%%" % (kpi.get("overdue_pct") or 0)),
            ("Tổng giờ", kpi.get("duration_hours"), "giờ"),
            ("Hiệu suất", "%s%%" % (kpi.get("efficiency") or 0), "chung"),
            ("Tiến độ TB", "%s%%" % (kpi.get("avg_progress") or 0), ""),
        ]
        for col in range(10):
            if col < len(kpi_items):
                lab, val, sub = kpi_items[col]
                ws.write(r, col, lab, kpi_label)
                ws.write(r + 1, col, val if val is not None else 0, kpi_val)
                ws.write(r + 2, col, sub, kpi_sub)
            else:
                ws.write(r, col, "", kpi_label)
                ws.write(r + 1, col, "", kpi_val)
                ws.write(r + 2, col, "", kpi_sub)
        r += 4

        # ===== KHUNG BIỂU ĐỒ =====
        ws.merge_range(r, 0, r, 9, "  ■ BIỂU ĐỒ", section_fmt)
        r += 1
        weekly_caption = (
            "Tình hình công việc theo thành viên"
            if data.get("team")
            else "Xu hướng hoàn thành công việc (theo tuần)"
        )
        is_team = bool(data.get("team"))
        chart_label_row = r
        if is_team:
            caption_spans = (
                (0, 4, "Tỷ lệ trạng thái công việc"),
                (5, 9, weekly_caption),
            )
            panels = (
                ("state", 0, 4),
                ("weekly", 5, 9),
            )
        else:
            caption_spans = (
                (0, 2, "Tỷ lệ trạng thái công việc"),
                (3, 5, weekly_caption),
                (6, 9, "Đánh giá hiệu suất tháng"),
            )
            panels = (
                ("state", 0, 2),
                ("weekly", 3, 5),
                ("eval", 6, 9),
            )
        for c1, c2, label in caption_spans:
            ws.merge_range(chart_label_row, c1, chart_label_row, c2, label, chart_caption)
        r += 1

        pane_box = fmt(
            border=2, border_color=BORDER_CLR, bg_color="#ffffff",
            valign="vcenter", align="center",
        )
        img_rows = 14
        row_pt = 15
        body_top = r
        body_bottom = r + img_rows - 1
        for rr in range(body_top, body_bottom + 1):
            ws.set_row(rr, row_pt)

        def _pane_width_px(c1, c2):
            return int(sum(widths[c] for c in range(c1, c2 + 1)) * 7.0 + 5)

        pane_h_px = int(img_rows * row_pt * 96.0 / 72.0)
        for key, c1, c2 in panels:
            ws.merge_range(body_top, c1, body_bottom, c2, "", pane_box)
            img = self._decode_data_url_image(chart_images.get(key))
            if img:
                opts = self._excel_fit_image_options(
                    img,
                    target_w_px=_pane_width_px(c1, c2),
                    target_h_px=pane_h_px,
                    pad=6,
                )
                ws.insert_image(body_top, c1, "%s.png" % key, opts)

        r = body_bottom + 2

        # ===== KHUNG BẢNG NHÓM =====
        headers = [
            "STT", "Công việc", "Ưu tiên", "Tiến độ", "Trạng thái",
            "Deadline", "Thời gian", "Người phụ trách", "Ghi chú", "Quá hạn",
        ]
        col_count = 10
        for group in groups:
            ws.merge_range(
                r, 0, r, col_count - 1,
                "%s %s  (%s)"
                % (
                    self._work_group_export_icon(group.get("label")),
                    group.get("label") or "",
                    group.get("meta") or "",
                ),
                group_fmt,
            )
            r += 1
            for col, h in enumerate(headers):
                ws.write(r, col, h, header_fmt)
            r += 1
            rows_in_group = group.get("rows") or []
            if not rows_in_group:
                for col in range(col_count):
                    ws.write(r, col, "" if col else "(không có công việc)", cell_fmt)
                r += 1
            for row in rows_in_group:
                vals = [
                    row.get("stt") or "",
                    row.get("name") or "",
                    row.get("priority_label") or "",
                    "%s%%" % (row.get("completion_percent") or 0),
                    row.get("state_label") or "",
                    row.get("deadline_display") or "",
                    "%s giờ" % (row.get("duration_hours_display") or 0),
                    row.get("assignee_name") or "",
                    row.get("note") or "",
                    row.get("overdue_label") or "",
                ]
                for col, val in enumerate(vals):
                    use = urgent_fmt if (col in (5, 9) and row.get("is_active_overdue")) else (
                        center_fmt if col in (0, 3, 6) else cell_fmt
                    )
                    ws.write(r, col, val, use)
                r += 1
            for col in range(col_count):
                ws.write(r, col, "", box_empty_soft)
            r += 1

        # ===== BẢNG PHÂN CÔNG TEAM (nếu báo cáo team) =====
        if bool(data.get("team")):
            r += 1
            assign_title = fmt(
                bold=True, font_size=13, font_color="#166534",
                align="left", valign="vcenter",
            )
            ws.merge_range(r, 0, r, 8, "Phân công công việc Team", assign_title)
            r += 1
            assign_headers = [
                "STT",
                "Hạng mục",
                "Nội dung công việc",
                "Khu vực",
                "Người phụ trách",
                "User chi tiết",
                "User kiểm tra",
                "User phối hợp",
                "Ghi chú",
            ]
            for col, h in enumerate(assign_headers):
                ws.write(r, col, h, header_fmt)
            r += 1
            for row in data.get("assign_rows") or []:
                vals = [
                    row.get("stt") or "",
                    row.get("category_name") or "",
                    row.get("task_name") or "",
                    row.get("region") or "",
                    ", ".join(row.get("assignee_names") or []),
                    ", ".join(row.get("user_detail_names") or []),
                    ", ".join(row.get("user_check_names") or []),
                    ", ".join(row.get("user_coord_names") or []),
                    row.get("note") or "",
                ]
                for col, val in enumerate(vals):
                    use = center_fmt if col in (0, 3) else cell_fmt
                    ws.write(r, col, val, use)
                r += 1

        # ===== KHUNG CHỮ KÝ =====
        sign = self._personal_report_sign_block()
        date_fmt = fmt(
            bold=True, italic=True, font_size=11, font_color="#0f172a",
            align="right", valign="vcenter",
            border=1, border_color=BORDER_CLR,
        )
        sign_title = fmt(
            bold=True, font_size=11, font_color="#0f172a",
            align="center", valign="vcenter",
            border=1, border_color=BORDER_CLR, bg_color=GREEN_SOFT,
        )
        sign_space = fmt(
            border=1, border_color=BORDER_CLR, bg_color="#ffffff",
        )
        sign_name = fmt(
            bold=True, font_size=11, font_color="#0f172a",
            align="center", valign="vcenter",
            border=1, border_color=BORDER_CLR,
        )

        r += 1
        # Dòng ngày — căn phải (không có tiêu đề ■ CHỮ KÝ)
        ws.merge_range(r, 0, r, 5, "", sign_space)
        ws.merge_range(r, 6, r, 9, sign["date_label"], date_fmt)
        r += 1
        # Tiêu đề 3 cột: A–C | D–F | G–J
        ws.merge_range(r, 0, r, 2, "Người lập", sign_title)
        ws.merge_range(r, 3, r, 5, "Trưởng bộ phận", sign_title)
        ws.merge_range(r, 6, r, 9, "Giám đốc", sign_title)
        r += 1
        # Khoảng trống ký: gộp cả khối 5 dòng (không còn đường kẻ ngang trong khung)
        sign_top = r
        sign_bottom = r + 4
        for rr in range(sign_top, sign_bottom + 1):
            ws.set_row(rr, 18)
        ws.merge_range(sign_top, 0, sign_bottom, 2, "", sign_space)
        ws.merge_range(sign_top, 3, sign_bottom, 5, "", sign_space)
        ws.merge_range(sign_top, 6, sign_bottom, 9, "", sign_space)
        r = sign_bottom + 1
        # Họ tên
        ws.merge_range(r, 0, r, 2, sign.get("preparer") or "", sign_name)
        ws.merge_range(r, 3, r, 5, sign.get("dept_head") or "", sign_name)
        ws.merge_range(r, 6, r, 9, sign.get("director") or "", sign_name)
        r += 1

        wb.close()
        raw = buffer.getvalue()
        safe_name = re.sub(r"[^\w\-]+", "_", profile.get("name") or "NhanVien")
        name_prefix = "Bao_cao_team" if data.get("team") else "Bao_cao_ca_nhan"
        filename = "%s_%s_%02d_%s.xlsx" % (name_prefix, safe_name, month, year)
        return {
            "filename": filename,
            "file_base64": base64.b64encode(raw).decode("ascii"),
            "mimetype": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        }

    @api.model
    def export_personal_report_pdf(self, year=None, month=None, filters=None, chart_images=None):
        """Xuất PDF: logo + KPI + ảnh biểu đồ canvas + bảng nhóm hạng mục."""
        import base64
        import io
        import re

        try:
            from reportlab.lib import colors
            from reportlab.lib.enums import TA_CENTER, TA_LEFT
            from reportlab.lib.pagesizes import A4, landscape
            from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
            from reportlab.lib.units import mm
            from reportlab.platypus import (
                Image as RLImage,
                Paragraph,
                SimpleDocTemplate,
                Spacer,
                Table,
                TableStyle,
            )
        except ImportError as exc:
            raise ValidationError(
                "Thiếu thư viện reportlab. Cài đặt: pip install reportlab"
            ) from exc

        data = self.get_report_overview(year=year, month=month, filters=filters or {})
        if data.get("message"):
            raise ValidationError(data["message"])

        year = data["year"]
        month = data["month"]
        profile = data.get("profile") or {}
        kpi = data.get("kpi") or {}
        evaluation = data.get("evaluation") or {}
        groups = data.get("groups") or []
        chart_images = chart_images or {}

        buffer = io.BytesIO()
        doc = SimpleDocTemplate(
            buffer,
            pagesize=landscape(A4),
            leftMargin=10 * mm,
            rightMargin=10 * mm,
            topMargin=10 * mm,
            bottomMargin=10 * mm,
        )
        styles = getSampleStyleSheet()
        title_style = ParagraphStyle(
            "TitleVN",
            parent=styles["Title"],
            fontSize=16,
            textColor=colors.HexColor("#14532d"),
            alignment=TA_CENTER,
            spaceAfter=4,
        )
        sub_style = ParagraphStyle(
            "SubVN",
            parent=styles["Normal"],
            fontSize=11,
            textColor=colors.HexColor("#166534"),
            alignment=TA_CENTER,
            spaceAfter=8,
        )
        body = ParagraphStyle(
            "BodyVN",
            parent=styles["Normal"],
            fontSize=9,
            leading=12,
            alignment=TA_LEFT,
        )
        small = ParagraphStyle(
            "SmallVN", parent=body, fontSize=8, textColor=colors.HexColor("#64748b")
        )

        story = []
        header_bits = []
        logo = self._sataco_logo_bytes()
        if logo:
            try:
                header_bits.append(RLImage(logo, width=42 * mm, height=18 * mm))
            except Exception:
                pass
        report_title = data.get("report_title") or "BÁO CÁO CÔNG VIỆC CÁ NHÂN"
        header_bits.append(
            Paragraph(
                "<b>%s</b>" % report_title,
                title_style,
            )
        )
        if len(header_bits) == 2:
            ht = Table([[header_bits[0], header_bits[1]]], colWidths=[50 * mm, 220 * mm])
            ht.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
            story.append(ht)
        else:
            story.append(header_bits[0])
        story.append(
            Paragraph(
                "%s%s"
                % (
                    profile.get("name") or "",
                    (" · %s" % profile.get("department")) if profile.get("department") else "",
                ),
                sub_style,
            )
        )
        story.append(
            Paragraph(
                "<b>Tháng %02d/%s</b>" % (month, year),
                sub_style,
            )
        )
        story.append(Spacer(1, 3 * mm))

        # KPI table
        kpi_data = [
            ["Tổng CV", "Hoàn thành", "Đang TH", "Quá hạn", "Giờ", "Hiệu suất", "Tiến độ"],
            [
                str(kpi.get("total") or 0),
                "%s (%s%%)" % (kpi.get("done") or 0, kpi.get("done_pct") or 0),
                "%s (%s%%)" % (kpi.get("in_progress") or 0, kpi.get("in_progress_pct") or 0),
                "%s (%s%%)" % (kpi.get("overdue") or 0, kpi.get("overdue_pct") or 0),
                str(kpi.get("duration_hours") or 0),
                "%s%%" % (kpi.get("efficiency") or 0),
                "%s%%" % (kpi.get("avg_progress") or 0),
            ],
        ]
        kt = Table(kpi_data, colWidths=[35 * mm] * 7)
        kt.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#ecfdf5")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#14532d")),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                    ("GRID", (0, 0), (-1, -1), 0.8, colors.HexColor("#166534")),
                    ("BOX", (0, 0), (-1, -1), 1.5, colors.HexColor("#166534")),
                    ("BACKGROUND", (0, 1), (-1, 1), colors.white),
                    ("FONTNAME", (0, 1), (-1, 1), "Helvetica-Bold"),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        story.append(kt)
        story.append(Spacer(1, 6 * mm))

        # 3 ảnh chụp cả thẻ biểu đồ (giống dán ảnh Excel)
        def _panel_img(key, title):
            bits = [Paragraph("<b>%s</b>" % title, body)]
            img = self._decode_data_url_image(chart_images.get(key))
            if img:
                try:
                    bits.append(RLImage(img, width=86 * mm, height=58 * mm))
                except Exception:
                    bits.append(Paragraph("(không đọc được ảnh)", small))
            else:
                bits.append(Paragraph("(không có ảnh khung biểu đồ)", small))
            inner = Table([[b] for b in bits], colWidths=[88 * mm])
            inner.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#ecfdf5")),
                        ("BOX", (0, 0), (-1, -1), 1.2, colors.HexColor("#166534")),
                        ("TOPPADDING", (0, 0), (-1, -1), 3),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                        ("LEFTPADDING", (0, 0), (-1, -1), 3),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("ALIGN", (0, 1), (-1, 1), "CENTER"),
                    ]
                )
            )
            return inner

        weekly_title = (
            "Tình hình công việc theo thành viên"
            if data.get("team")
            else "Xu hướng hoàn thành công việc (theo tuần)"
        )
        if data.get("team"):
            ct = Table(
                [[
                    _panel_img("state", "Tỷ lệ trạng thái công việc"),
                    _panel_img("weekly", weekly_title),
                ]],
                colWidths=[135 * mm, 135 * mm],
            )
        else:
            ct = Table(
                [[
                    _panel_img("state", "Tỷ lệ trạng thái công việc"),
                    _panel_img("weekly", weekly_title),
                    _panel_img("eval", "Đánh giá hiệu suất tháng"),
                ]],
                colWidths=[90 * mm, 90 * mm, 90 * mm],
            )
        ct.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 2),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 2),
                ]
            )
        )
        story.append(ct)
        story.append(Spacer(1, 4 * mm))

        for group in groups:
            story.append(
                Paragraph(
                    "<b>%s %s</b> <font color='#64748b'>(%s)</font>"
                    % (
                        self._work_group_export_icon(group.get("label")),
                        group.get("label") or "",
                        group.get("meta") or "",
                    ),
                    body,
                )
            )
            table_data = [[
                "STT", "Công việc", "Ưu tiên", "Tiến độ", "Trạng thái",
                "Deadline", "Giờ", "PT", "Ghi chú",
            ]]
            for row in group.get("rows") or []:
                table_data.append([
                    str(row.get("stt") or ""),
                    Paragraph(row.get("name") or "", small),
                    row.get("priority_label") or "",
                    "%s%%" % (row.get("completion_percent") or 0),
                    row.get("state_label") or "",
                    row.get("deadline_display") or "",
                    str(row.get("duration_hours_display") or 0),
                    Paragraph(row.get("assignee_name") or "", small),
                    Paragraph((row.get("note") or "—")[:80], small),
                ])
            col_w = [10 * mm, 48 * mm, 22 * mm, 16 * mm, 24 * mm, 20 * mm, 14 * mm, 28 * mm, 40 * mm]
            gt = Table(table_data, colWidths=col_w, repeatRows=1)
            style_cmds = [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#166534")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 7),
                ("ALIGN", (0, 0), (0, -1), "CENTER"),
                ("ALIGN", (3, 0), (6, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#d1d5db")),
                ("BACKGROUND", (0, 1), (-1, -1), colors.white),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
            for i, row in enumerate(group.get("rows") or [], start=1):
                if row.get("is_active_overdue"):
                    style_cmds.append(("TEXTCOLOR", (5, i), (5, i), colors.HexColor("#dc2626")))
            gt.setStyle(TableStyle(style_cmds))
            story.append(gt)
            story.append(Spacer(1, 3 * mm))

        # ===== Chữ ký =====
        sign = self._personal_report_sign_block()
        story.append(Spacer(1, 6 * mm))
        date_style = ParagraphStyle(
            "SignDate",
            parent=styles["Normal"],
            fontSize=10,
            alignment=2,  # TA_RIGHT
            fontName="Helvetica-Oblique",
            textColor=colors.HexColor("#0f172a"),
            spaceAfter=6,
        )
        sign_head = ParagraphStyle(
            "SignHead",
            parent=styles["Normal"],
            fontSize=10,
            alignment=TA_CENTER,
            fontName="Helvetica-Bold",
            textColor=colors.HexColor("#0f172a"),
        )
        sign_name_st = ParagraphStyle(
            "SignName",
            parent=styles["Normal"],
            fontSize=10,
            alignment=TA_CENTER,
            fontName="Helvetica-Bold",
            textColor=colors.HexColor("#0f172a"),
        )
        story.append(Paragraph(sign["date_label"], date_style))
        sign_tbl = Table(
            [
                [
                    Paragraph("Người lập", sign_head),
                    Paragraph("Trưởng bộ phận", sign_head),
                    Paragraph("Giám đốc", sign_head),
                ],
                ["", "", ""],
                ["", "", ""],
                ["", "", ""],
                ["", "", ""],
                ["", "", ""],
                [
                    Paragraph(sign.get("preparer") or "", sign_name_st),
                    Paragraph(sign.get("dept_head") or "", sign_name_st),
                    Paragraph(sign.get("director") or "", sign_name_st),
                ],
            ],
            colWidths=[90 * mm, 90 * mm, 90 * mm],
        )
        sign_tbl.setStyle(
            TableStyle(
                [
                    ("BOX", (0, 0), (-1, -1), 1.2, colors.HexColor("#166534")),
                    ("INNERGRID", (0, 0), (-1, -1), 0.8, colors.HexColor("#166534")),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#ecfdf5")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, 0), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, 0), 6),
                    ("TOPPADDING", (0, 1), (-1, -2), 8),
                    ("BOTTOMPADDING", (0, -1), (-1, -1), 8),
                    ("TOPPADDING", (0, -1), (-1, -1), 6),
                ]
            )
        )
        story.append(sign_tbl)

        doc.build(story)
        raw = buffer.getvalue()
        safe_name = re.sub(r"[^\w\-]+", "_", profile.get("name") or "NhanVien")
        name_prefix = "Bao_cao_team" if data.get("team") else "Bao_cao_ca_nhan"
        filename = "%s_%s_%02d_%s.pdf" % (name_prefix, safe_name, month, year)
        return {
            "filename": filename,
            "file_base64": base64.b64encode(raw).decode("ascii"),
            "mimetype": "application/pdf",
        }

    @api.model
    def export_summary_report_excel(self, year=None, month=None):
        """Xuất Excel Báo cáo tổng theo mẫu phòng ban."""
        import base64
        import io

        try:
            import xlsxwriter
        except ImportError as exc:
            raise ValidationError(
                "Thiếu thư viện xlsxwriter. Cài đặt: pip install xlsxwriter"
            ) from exc

        data = self.get_summary_report(year=year, month=month)
        year = data["year"]
        month = data["month"]
        buffer = io.BytesIO()
        wb = xlsxwriter.Workbook(buffer, {"in_memory": True})
        ws = wb.add_worksheet("Bao_cao_tong")

        title_fmt = wb.add_format(
            {"bold": True, "font_size": 14, "font_color": "#1e3a5f"}
        )
        dept_fmt = wb.add_format({"bold": True, "font_size": 11, "font_color": "#0f172a"})
        header_fmt = wb.add_format(
            {
                "bold": True,
                "bg_color": "#1e3a5f",
                "font_color": "#ffffff",
                "align": "center",
                "valign": "vcenter",
                "border": 1,
            }
        )
        cell_fmt = wb.add_format({"border": 1, "valign": "vcenter"})
        center_fmt = wb.add_format(
            {"border": 1, "align": "center", "valign": "vcenter"}
        )
        overdue_fmt = wb.add_format(
            {
                "border": 1,
                "align": "center",
                "valign": "vcenter",
                "font_color": "#b91c1c",
                "bold": True,
            }
        )

        headers = [
            "STT",
            "HỌ VÀ TÊN NV",
            "Tổng số",
            "Hoàn Thành",
            "Đang xử lý",
            "Chưa bắt đầu",
            "Quá hạn",
            "Tổng giờ",
        ]
        r = 0
        ws.write(r, 0, "Báo cáo tổng — Tháng %02d/%s" % (month, year), title_fmt)
        r += 2

        for dept in data.get("departments") or []:
            ws.write(r, 0, dept.get("name") or "", dept_fmt)
            r += 1
            for col, h in enumerate(headers):
                ws.write(r, col, h, header_fmt)
            r += 1
            rows = dept.get("employees") or []
            if not rows:
                ws.write(r, 0, "", cell_fmt)
                for col in range(1, 8):
                    ws.write(r, col, "", cell_fmt)
                r += 1
            else:
                for emp in rows:
                    vals = [
                        emp.get("stt") or "",
                        emp.get("name") or "",
                        emp.get("total") or 0,
                        emp.get("done") or 0,
                        emp.get("in_progress") or 0,
                        emp.get("not_started") or 0,
                        emp.get("overdue") or 0,
                        emp.get("duration_hours") or 0,
                    ]
                    for col, val in enumerate(vals):
                        fmt = overdue_fmt if col == 6 and val else (
                            center_fmt if col != 1 else cell_fmt
                        )
                        ws.write(r, col, val, fmt)
                    r += 1
            r += 1

        widths = [6, 28, 10, 12, 12, 14, 10, 10]
        for col, width in enumerate(widths):
            ws.set_column(col, col, width)

        wb.close()
        raw = buffer.getvalue()
        filename = "Bao_cao_tong_%02d_%s.xlsx" % (month, year)
        return {
            "filename": filename,
            "file_base64": base64.b64encode(raw).decode("ascii"),
        }

    @api.model
    def get_manager_bootstrap(self):
        is_manager = self._is_manager()
        my_emp = self._my_hr_employee()
        hr_domain = [("active", "=", True)]
        if not is_manager:
            if my_emp:
                hr_domain = [("id", "=", my_emp.id)]
            else:
                hr_domain = [("id", "=", 0)]
        hr_employees = self.env["hr.employee"].search_read(
            hr_domain,
            ["id", "name", "department_id", "work_email"],
            order="name",
        )
        bridges = self.env["daily.task.employee"].search([("active", "=", True)])
        bridge_by_hr = {b.employee_id.id: b.id for b in bridges if b.employee_id}
        employees = []
        for h in hr_employees:
            dept_id = False
            dept_name = ""
            if h.get("department_id"):
                dept_id = h["department_id"][0]
                dept_name = h["department_id"][1] or ""
            employees.append(
                {
                    "id": h["id"],
                    "name": h["name"] or "",
                    "bridge_id": bridge_by_hr.get(h["id"]) or False,
                    "department_id": dept_id or False,
                    "department": dept_name,
                    "email": h.get("work_email") or "",
                }
            )

        if is_manager:
            departments = self.env["hr.department"].search_read(
                [], ["id", "name"], order="name"
            )
            departments = [{"id": d["id"], "name": d.get("name") or ""} for d in departments]
        elif my_emp and my_emp.department_id:
            departments = [
                {"id": my_emp.department_id.id, "name": my_emp.department_id.name or ""}
            ]
        else:
            departments = []
        priorities = [
            {"value": k, "label": v}
            for k, v in self._fields["priority"].selection
        ]
        states = [
            {"value": k, "label": v}
            for k, v in self._fields["state"].selection
        ]
        return {
            "is_manager": is_manager,
            "can_delete": self._is_system_admin(),
            "employees": employees,
            "departments": departments,
            "priorities": priorities,
            "states": states,
            "tasks": self.get_manager_tasks(),
        }

    @api.model
    def get_manager_tasks(self):
        tasks = self.search([], order="deadline asc, id desc")
        return [t._to_manager_dict() for t in tasks]

    @api.model
    def create_from_manager(self, vals):
        if not self._is_manager():
            raise ValidationError(
                "Bạn không có quyền tạo công việc. Chỉ quản lý được giao việc."
            )
        hr_id = int(vals.get("assignee_id") or 0)
        if not hr_id:
            raise ValidationError("Vui lòng chọn người phụ trách.")
        bridge = self.env["daily.task.employee"].get_or_create_from_hr(hr_id)
        hr = self.env["hr.employee"].browse(hr_id)
        department_id = int(vals.get("department_id") or 0) or False
        if not department_id and hr.department_id:
            department_id = hr.department_id.id
        assigner_uid = self.env.uid
        task = self.with_context(daily_task_assigner_uid=assigner_uid).create(
            {
                "name": (vals.get("name") or "").strip(),
                "assign_date": vals.get("assign_date") or fields.Date.context_today(self),
                "assigned_by_id": assigner_uid,
                "deadline": vals.get("deadline"),
                "department_id": department_id,
                "assignee_id": bridge.id,
                "priority": vals.get("priority") or "medium",
                "state": vals.get("state") or "not_started",
                "note": vals.get("note") or "",
            }
        )
        task._notify_assignee_assigned()
        return task._to_manager_dict()

    def update_from_manager(self, vals):
        self.ensure_one()
        if not self._can_edit_task():
            raise ValidationError("Bạn không có quyền chỉnh sửa công việc này.")
        write_vals = {}
        is_manager = self._is_manager()
        my = self._my_hr_employee()
        is_own = bool(
            my and self.assignee_id.employee_id and self.assignee_id.employee_id.id == my.id
        )
        has_edit = is_manager or (
            self.assignee_id.employee_id
            and self.assignee_id.employee_id.id in (self._editable_employee_ids() or [])
        )
        # Việc được giao bởi người khác: người nhận chỉ cập nhật tiến độ (TT / %), không sửa phiếu
        can_edit_content = self._can_edit_task_details()
        can_edit_progress = is_own or has_edit or is_manager
        # Người phụ trách được nhập Tên công việc (giống Ghi chú), kể cả việc được giao
        if "name" in vals and (can_edit_content or can_edit_progress):
            name = (vals.get("name") or "").strip()
            if not name:
                raise ValidationError("Tên công việc không được để trống.")
            write_vals["name"] = name
        if "deadline" in vals and can_edit_content:
            if not vals.get("deadline"):
                raise ValidationError("Hạn hoàn thành không được để trống.")
            write_vals["deadline"] = vals["deadline"]
        if "assign_date" in vals and can_edit_content:
            write_vals["assign_date"] = vals.get("assign_date") or False
        if "state" in vals and vals.get("state") and can_edit_progress:
            write_vals["state"] = vals["state"]
        # Người nhận được phép cập nhật ghi chú (kể cả việc được giao)
        if "note" in vals and (can_edit_content or can_edit_progress):
            write_vals["note"] = vals.get("note") or ""
        if "priority" in vals and vals.get("priority") and can_edit_content:
            write_vals["priority"] = vals["priority"]
        if "department_id" in vals and is_manager:
            write_vals["department_id"] = int(vals.get("department_id") or 0) or False
        if "work_group_id" in vals and can_edit_content:
            wg_id = int(vals.get("work_group_id") or 0) or False
            if wg_id:
                group = self.env["daily.task.work.group"].sudo().browse(wg_id)
                dept = self.department_id
                if not group.exists():
                    raise ValidationError("Nhóm công việc không hợp lệ.")
                if dept and group.department_id and group.department_id != dept:
                    raise ValidationError(
                        "Nhóm công việc phải thuộc cùng phòng ban với công việc."
                    )
            write_vals["work_group_id"] = wg_id
        if "duration_minutes" in vals and can_edit_progress:
            try:
                minutes = int(vals.get("duration_minutes") or 0)
            except (TypeError, ValueError) as exc:
                raise ValidationError(
                    "Thời gian thực hiện (phút) phải là số nguyên."
                ) from exc
            if minutes < 0:
                raise ValidationError("Thời gian thực hiện (phút) không được âm.")
            write_vals["duration_minutes"] = minutes
        if "completion_percent" in vals and can_edit_progress:
            try:
                pct = int(vals.get("completion_percent") or 0)
            except (TypeError, ValueError) as exc:
                raise ValidationError("% hoàn thành CV phải là số nguyên.") from exc
            if pct < 0 or pct > 100:
                raise ValidationError("% hoàn thành CV phải từ 0 đến 100.")
            write_vals["completion_percent"] = pct
            if pct >= 100 and vals.get("state") is None and not write_vals.get("state"):
                # Tự đánh dấu hoàn thành khi đạt 100%
                write_vals["state"] = "done"
        if write_vals:
            self.sudo().write(write_vals)
        return self._to_manager_dict()

    @api.onchange("assignee_id")
    def _onchange_assignee_id(self):
        if self.assignee_id and self.assignee_id.employee_id and self.assignee_id.employee_id.department_id:
            self.department_id = self.assignee_id.employee_id.department_id
        self._clear_work_group_if_out_of_scope()

    @api.onchange("department_id")
    def _onchange_department_id_work_group(self):
        self._clear_work_group_if_out_of_scope()

    def _clear_work_group_if_out_of_scope(self):
        group = self.work_group_id
        if not group:
            return
        if self.department_id and group.department_id and group.department_id != self.department_id:
            self.work_group_id = False
            return
        user = self.assignee_user_id
        if user and not group.is_user_applicable(user):
            self.work_group_id = False

    @api.model
    def action_open_hr_employee(self, hr_employee_id):
        hr_employee_id = int(hr_employee_id or 0)
        if not hr_employee_id:
            return False
        return {
            "type": "ir.actions.act_window",
            "name": "Hồ sơ nhân viên",
            "res_model": "hr.employee",
            "res_id": hr_employee_id,
            "view_mode": "form",
            "target": "current",
        }
