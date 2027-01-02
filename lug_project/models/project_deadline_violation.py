# -*- coding: utf-8 -*-
"""Biên bản ghi nhận vi phạm deadline (theo mẫu BB-VP của công ty).

Cron hằng ngày tự lập biên bản nháp cho từng Người phụ trách của công việc giai đoạn
(project.stage.task) chưa Hoàn thành mà đã quá deadline. Mỗi cặp (công việc, người) chỉ 1 biên bản.
Biên bản chỉ để ghi nhận / trao đổi, KHÔNG dùng để tự động phạt tiền hay cắt lương.
"""

from datetime import datetime, time, timedelta

import pytz

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from .lug_roman import lug_stage_label

YES_NO = [("yes", "Có"), ("no", "Không")]


class ProjectDeadlineViolation(models.Model):
    _name = "project.deadline.violation"
    _description = "Biên bản ghi nhận vi phạm deadline"
    _inherit = ["mail.thread"]
    _order = "date_record desc, id desc"

    # ------------------------------------------------------------------ chung
    name = fields.Char(string="Số biên bản", default="Mới", readonly=True, copy=False, index=True)
    state = fields.Selection(
        [
            ("draft", "Chờ giải trình"),
            ("explained", "Chờ xác nhận"),
            ("confirmed", "Đã xác nhận"),
            ("closed", "Đã đóng"),
        ],
        string="Trạng thái", default="draft", required=True, tracking=True, index=True,
    )
    date_record = fields.Datetime(string="Thời điểm lập", default=fields.Datetime.now, required=True)
    location = fields.Char(string="Địa điểm lập", default=lambda self: self._default_location())
    copies = fields.Integer(string="Số bản lập", default=3)
    company_id = fields.Many2one("res.company", string="Công ty", default=lambda self: self.env.company, required=True)
    auto_created = fields.Boolean(string="Tự động lập", readonly=True, copy=False)

    # ------------------------------------------------------------------ I. người liên quan
    violator_id = fields.Many2one("res.users", string="Người được ghi nhận", required=True, tracking=True, index=True)
    violator_position = fields.Char(string="Bộ phận / Chức vụ")
    assigner_id = fields.Many2one("res.users", string="Người giao việc", tracking=True)
    manager_id = fields.Many2one("res.users", string="Quản lý trực tiếp", tracking=True)

    # ------------------------------------------------------------------ II. công việc & deadline
    task_id = fields.Many2one("project.stage.task", string="Công việc", ondelete="set null", index=True)
    project_id = fields.Many2one("project.project", string="Dự án", index=True)
    task_name = fields.Char(string="Tên công việc / nhiệm vụ")
    date_assigned = fields.Date(string="Ngày giao việc")
    deadline = fields.Date(string="Deadline đã thống nhất")
    date_done = fields.Date(string="Ngày hoàn thành thực tế")
    late_days = fields.Integer(string="Số ngày trễ")
    late_note = fields.Char(string="Số ngày / giờ trễ (ghi chú)")
    impact = fields.Selection(
        [("personal", "Cá nhân"), ("department", "Bộ phận"), ("customer", "Khách hàng / Đối tác"), ("other", "Khác")],
        string="Mức độ ảnh hưởng",
    )
    impact_other = fields.Char(string="Ảnh hưởng khác")

    # ------------------------------------------------------------------ III. nội dung ghi nhận
    situation = fields.Text(string="Mô tả tình trạng công việc")
    reminded = fields.Selection(YES_NO, string="Đã được nhắc nhở trước deadline")
    risk_reported = fields.Selection(YES_NO, string="Người phụ trách đã thông báo nguy cơ trễ hạn")
    extension = fields.Selection(YES_NO, string="Đã đề xuất / được chấp thuận gia hạn")

    # ------------------------------------------------------------------ IV. giải trình
    cause = fields.Text(string="Nguyên nhân trễ deadline")
    opinion = fields.Text(string="Ý kiến / tài liệu liên quan")
    attachment_ids = fields.Many2many(
        "ir.attachment", "project_deadline_violation_attachment_rel", "violation_id", "attachment_id",
        string="Tài liệu đính kèm",
    )

    # ------------------------------------------------------------------ V. khắc phục & cam kết
    fix_remind = fields.Boolean(string="Nhắc nhở và yêu cầu cập nhật tiến độ")
    fix_explain = fields.Boolean(string="Yêu cầu giải trình bổ sung")
    fix_kpi = fields.Boolean(string="Đánh giá theo tiêu chí / KPI đã công bố")
    fix_escalate = fields.Boolean(string="Chuyển cấp có thẩm quyền xem xét")
    fix_other = fields.Boolean(string="Khác")
    fix_other_note = fields.Char(string="Hướng xử lý khác")
    fix_deadline = fields.Datetime(string="Thời hạn hoàn thành / khắc phục")
    fix_measures = fields.Text(string="Biện pháp và mốc cập nhật tiến độ")

    _task_violator_uniq = models.Constraint(
        "unique(task_id, violator_id)",
        "Công việc này đã có biên bản cho người được ghi nhận.",
    )

    # ------------------------------------------------------------------ mặc định / onchange
    @api.model
    def _default_location(self):
        company = self.env.company
        return company.city or company.name or ""

    @api.model
    def _lug_people_info(self, user, task=False):
        """Bộ phận / chức vụ và quản lý trực tiếp của user (theo hồ sơ nhân viên)."""
        employee = user.sudo().employee_id
        position = ""
        manager = self.env["res.users"]
        if employee:
            parts = [p for p in (employee.department_id.name, employee.job_title or employee.job_id.name) if p]
            position = " / ".join(parts)
            manager = employee.parent_id.user_id or employee.department_id.manager_id.user_id
        if manager == user:
            manager = self.env["res.users"]
        return position, manager

    @api.model
    def _lug_task_vals(self, task, today=None):
        task = task.sudo()
        project = task.project_id
        deadline = task.deadline
        end = task.date_done or today or fields.Date.context_today(self)
        late = (end - deadline).days if deadline and end > deadline else 0
        assigner = (project.lug_pic_ids[:1] if "lug_pic_ids" in project._fields else False) or project.user_id
        label = "%s%s" % (("%s. " % task.stt) if task.stt else "", task.name or "")
        if project:
            label = "[%s] %s" % (project.lug_code or project.name, label)
        return {
            "task_id": task.id,
            "project_id": project.id,
            "task_name": label,
            "date_assigned": task.execution_date or (task.create_date and task.create_date.date()),
            "deadline": deadline,
            "date_done": task.date_done,
            "late_days": late,
            "assigner_id": (assigner or task.create_uid).id,
        }

    @api.onchange("task_id")
    def _onchange_task_id(self):
        if self.task_id:
            self.update(self._lug_task_vals(self.task_id))
            if not self.violator_id and self.task_id.user_ids:
                self.violator_id = self.task_id.user_ids[:1]

    @api.onchange("violator_id")
    def _onchange_violator_id(self):
        if self.violator_id:
            position, manager = self._lug_people_info(self.violator_id)
            self.violator_position = position
            if manager:
                self.manager_id = manager

    @api.model_create_multi
    def create(self, vals_list):
        Seq = self.env["ir.sequence"]
        for vals in vals_list:
            if not vals.get("name") or vals.get("name") == "Mới":
                date = vals.get("date_record") or fields.Datetime.now()
                vals["name"] = Seq.next_by_code("project.deadline.violation", sequence_date=date) or "Mới"
        return super().create(vals_list)

    # ------------------------------------------------------------------ trạng thái
    def action_explained(self):
        self.write({"state": "explained"})

    def action_confirm(self):
        self.write({"state": "confirmed"})

    def action_close(self):
        self.write({"state": "closed"})

    def action_reset_draft(self):
        self.write({"state": "draft"})

    def action_print(self):
        return self.env.ref("lug_project.action_report_deadline_violation").report_action(self)

    def unlink(self):
        if any(rec.state == "confirmed" for rec in self) and not self.env.user.has_group(
            "project.group_project_manager"
        ):
            raise UserError("Biên bản đã xác nhận chỉ Quản lý dự án mới được xóa.")
        return super().unlink()

    # ------------------------------------------------------------------ in
    def _lug_dt_parts(self, value):
        """Datetime (UTC) → {h, m, d, mo, y} theo múi giờ người dùng, để điền «…giờ…phút, ngày…»."""
        if not value:
            return {"h": "……", "m": "……", "d": "……", "mo": "……", "y": "……"}
        local = fields.Datetime.context_timestamp(self.with_context(tz=self.env.user.tz or "Asia/Ho_Chi_Minh"), value)
        return {
            "h": "%02d" % local.hour, "m": "%02d" % local.minute,
            "d": "%02d" % local.day, "mo": "%02d" % local.month, "y": str(local.year),
        }

    def _lug_fmt_date(self, value):
        return value.strftime("%d/%m/%Y") if value else "……/……/…………"

    def _lug_late_text(self):
        self.ensure_one()
        parts = []
        if self.late_days:
            parts.append("%s ngày" % self.late_days)
        if self.late_note:
            parts.append(self.late_note)
        return " · ".join(parts)

    # ------------------------------------------------------------------ màn hình «Biên bản trễ Deadline»
    _LUG_STATE_TONES = {"draft": "warn", "explained": "info", "confirmed": "ok", "closed": "muted"}

    @api.model
    def _lug_is_full(self):
        return bool(self.env.su or self.env.user.has_group("project.group_project_manager"))

    @api.model
    def _lug_fmt_dt(self, value):
        if not value:
            return ""
        local = fields.Datetime.context_timestamp(self.with_context(tz=self.env.user.tz or "Asia/Ho_Chi_Minh"), value)
        return local.strftime("%d/%m/%Y %H:%M")

    @api.model
    def _lug_board_domain(self, search="", project_id=False, month=False):
        domain = []
        if project_id:
            domain.append(("project_id", "=", int(project_id)))
        if month:
            year, mon = (int(x) for x in str(month).split("-")[:2])
            start = datetime(year, mon, 1)
            end = datetime(year + (mon == 12), mon % 12 + 1, 1)
            domain += [("date_record", ">=", start), ("date_record", "<", end)]
        for word in (search or "").split():
            domain += [
                "|", "|", "|", "|",
                ("name", "ilike", word),
                ("violator_id.name", "ilike", word),
                ("project_id.name", "ilike", word),
                ("project_id.lug_code", "ilike", word),
                ("task_name", "ilike", word),
            ]
        return domain

    def _lug_still_late(self):
        """Biên bản còn mở mà công việc vẫn chưa xong (đang trễ)."""
        self.ensure_one()
        return bool(self.state != "closed" and self.late_days > 0 and not self.date_done)

    def _lug_board_row(self, index):
        self.ensure_one()
        return {
            "id": self.id,
            "stt": index,
            "name": self.name,
            "date": self._lug_fmt_dt(self.date_record),
            "violator": self.violator_id.name or "—",
            "violator_id": self.violator_id.id,
            "project": self.project_id.name or "—",
            "project_id": self.project_id.id or 0,
            "project_code": self.project_id.lug_code or "",
            "late_days": self.late_days,
            "still_late": self._lug_still_late(),
            "state": self.state,
            "state_label": dict(self._fields["state"].selection).get(self.state, self.state),
            "tone": self._LUG_STATE_TONES.get(self.state, "muted"),
        }

    @api.model
    def get_lug_violation_board(self, search="", project_id=False, month=False, kpi=False, offset=0, limit=20):
        """Dữ liệu màn hình Biên bản trễ Deadline (ô thống kê + bảng + bộ lọc)."""
        base = self._lug_board_domain(search, project_id, month)
        recs = self.search(base)
        kpis = {
            "late": len(recs.filtered(lambda r: r._lug_still_late())),
            "draft": len(recs.filtered(lambda r: r.state == "draft")),
            "explained": len(recs.filtered(lambda r: r.state == "explained")),
            "confirmed": len(recs.filtered(lambda r: r.state in ("confirmed", "closed"))),
        }
        if kpi == "late":
            recs = recs.filtered(lambda r: r._lug_still_late())
        elif kpi == "confirmed":
            recs = recs.filtered(lambda r: r.state in ("confirmed", "closed"))
        elif kpi in ("draft", "explained"):
            recs = recs.filtered(lambda r: r.state == kpi)
        total = len(recs)
        # limit = 0 -> lay het (che do Nhom theo Du an / Nguoi vi pham)
        page = recs[offset:offset + limit] if limit else recs
        projects = self.search([]).mapped("project_id")
        months = []
        today = fields.Date.context_today(self)
        y, m = today.year, today.month
        for _i in range(12):
            months.append({"key": "%04d-%02d" % (y, m), "label": "Tháng %02d/%04d" % (m, y)})
            y, m = (y - 1, 12) if m == 1 else (y, m - 1)
        # Thông báo «Tự động tạo biên bản thành công»: biên bản tự lập trong 24 giờ qua
        recent = self.search(
            [("auto_created", "=", True), ("create_date", ">=", fields.Datetime.now() - timedelta(days=1))],
            order="id desc",
        )
        return {
            "kpis": kpis,
            "rows": [rec._lug_board_row(offset + i + 1) for i, rec in enumerate(page)],
            "total": total,
            "offset": offset,
            "limit": limit,
            "projects": [{"id": p.id, "name": p.name} for p in projects.sorted("name")],
            "months": months,
            "full": self._lug_is_full(),
            "recent_auto": {
                "count": len(recent),
                "last_id": recent[:1].id or 0,
                "name": recent[:1].name or "",
                "task": recent[:1].task_name or "",
                "late_days": recent[:1].late_days or 0,
            },
        }

    def _lug_perm_flags(self):
        self.ensure_one()
        user = self.env.user
        full = self._lug_is_full()
        boss = full or user in (self.manager_id | self.assigner_id | self.create_uid)
        mine = user == self.violator_id
        open_ = self.state in ("draft", "explained")
        return {
            "full": full,
            # IV. Giải trình: người được ghi nhận (hoặc quản lý) khi biên bản còn mở
            "can_explain": open_ and (mine or boss),
            # III / V: quản lý / người giao việc khi biên bản còn mở
            "can_manage": open_ and boss,
            "can_submit": self.state == "draft" and (mine or boss),
            "can_confirm": self.state == "explained" and boss,
            "can_close": self.state == "confirmed" and boss,
            "can_reopen": self.state in ("confirmed", "closed") and full,
        }

    def get_lug_violation_detail(self):
        self.ensure_one()
        self.check_access("read")
        task = self.task_id.sudo()
        stage_label = ""
        if task and task.stage_id:
            stages = task.project_id.stage_line_ids.sorted(lambda r: (r.sequence or 0, r.id or 0))
            idx = list(stages).index(task.stage_id) + 1 if task.stage_id in stages else 0
            stage_label = lug_stage_label(task.stage_id.name, idx) if idx else (task.stage_id.name or "")
        fix = ""
        if self.fix_deadline:
            fix = fields.Datetime.context_timestamp(
                self.with_context(tz=self.env.user.tz or "Asia/Ho_Chi_Minh"), self.fix_deadline
            ).strftime("%Y-%m-%d")
        return {
            "id": self.id,
            "name": self.name,
            "state": self.state,
            "date": self._lug_fmt_dt(self.date_record),
            "location": self.location or "",
            "violator": self.violator_id.name or "",
            "position": self.violator_position or "",
            "assigner": self.assigner_id.name or "",
            "manager": self.manager_id.name or "",
            "project": self.project_id.name or "",
            "project_code": self.project_id.lug_code or "",
            "stage": stage_label,
            "task_name": self.task_name or "",
            "deadline": self._lug_fmt_date(self.deadline) if self.deadline else "",
            "date_done": self._lug_fmt_date(self.date_done) if self.date_done else "",
            "late_days": self.late_days,
            "late_note": self.late_note or "",
            "progress": task._lug_effective_percent() if task else 0,
            "impact": self.impact or "",
            "situation": self.situation or "",
            "reminded": self.reminded or "",
            "risk_reported": self.risk_reported or "",
            "extension": self.extension or "",
            "cause": self.cause or "",
            "opinion": self.opinion or "",
            "attachments": [
                {"id": a.id, "name": a.name, "url": "/web/content/%s?download=true" % a.id}
                for a in self.sudo().attachment_ids
            ],
            "fix": {k: bool(self[k]) for k in ("fix_remind", "fix_explain", "fix_kpi", "fix_escalate", "fix_other")},
            "fix_other_note": self.fix_other_note or "",
            "fix_deadline": fix,
            "fix_measures": self.fix_measures or "",
            "perm": self._lug_perm_flags(),
        }

    _LUG_EXPLAIN_FIELDS = ("cause", "opinion")
    _LUG_MANAGE_FIELDS = (
        "situation", "impact", "reminded", "risk_reported", "extension", "fix_remind", "fix_explain",
        "fix_kpi", "fix_escalate", "fix_other", "fix_other_note", "fix_deadline", "fix_measures", "late_note",
    )

    def lug_violation_save(self, vals):
        """Lưu các ô sửa được trong popup (máy chủ kiểm tra lại quyền từng nhóm ô)."""
        self.ensure_one()
        perm = self._lug_perm_flags()
        clean = {}
        for key, value in (vals or {}).items():
            if key in self._LUG_EXPLAIN_FIELDS and perm["can_explain"]:
                clean[key] = value or False
            elif key in self._LUG_MANAGE_FIELDS and perm["can_manage"]:
                if key == "fix_deadline":
                    # Ngày (yyyy-mm-dd) → 17:00 giờ địa phương → lưu UTC
                    if value:
                        tz = pytz.timezone(self.env.user.tz or "Asia/Ho_Chi_Minh")
                        local = tz.localize(datetime.combine(fields.Date.to_date(value), time(17, 0)))
                        value = local.astimezone(pytz.utc).replace(tzinfo=None)
                    else:
                        value = False
                clean[key] = value if value not in ("",) else False
            else:
                raise AccessError("Bạn không được sửa mục này của biên bản.")
        if clean:
            self.sudo().write(clean)
        return self.get_lug_violation_detail()

    def lug_violation_step(self, step):
        """Chuyển bước: submit (→ Chờ xác nhận), confirm, close, reopen."""
        self.ensure_one()
        perm = self._lug_perm_flags()
        target = {
            "submit": ("can_submit", "explained"),
            "confirm": ("can_confirm", "confirmed"),
            "close": ("can_close", "closed"),
            "reopen": ("can_reopen", "draft"),
        }.get(step)
        if not target or not perm[target[0]]:
            raise AccessError("Bạn không được chuyển bước này.")
        self.sudo().write({"state": target[1]})
        return self.get_lug_violation_detail()

    def lug_violation_add_files(self, files):
        """Đính kèm tài liệu cho phần giải trình."""
        self.ensure_one()
        if not self._lug_perm_flags()["can_explain"]:
            raise AccessError("Bạn không được đính kèm tài liệu cho biên bản này.")
        Att = self.env["ir.attachment"].sudo()
        for item in files or []:
            data = str(item.get("data") or "")
            if not data:
                continue
            if len(data) * 3 // 4 > 25 * 1024 * 1024:
                raise UserError("File «%s» quá lớn (tối đa 25 MB)." % item.get("name"))
            att = Att.create({
                "name": item.get("name") or "file",
                "datas": data,
                "res_model": self._name,
                "res_id": self.id,
            })
            self.sudo().attachment_ids = [(4, att.id)]
        return self.get_lug_violation_detail()

    # ------------------------------------------------------------------ liên kết công việc
    @api.model
    def _lug_visible_refs(self, violations):
        """Biên bản (sudo) → [{id, name, who, state}] mà user hiện tại được xem (giống ir.rule)."""
        user = self.env.user
        full = self.env.su or user.has_group("project.group_project_manager")
        out = []
        for rec in violations:
            if full or user in (rec.violator_id | rec.assigner_id | rec.manager_id | rec.create_uid):
                out.append({
                    "id": rec.id,
                    "name": rec.name,
                    "who": rec.violator_id.name or "",
                    "state": rec.state,
                })
        return out

    # ------------------------------------------------------------------ cron
    @api.model
    def _cron_create_deadline_violations(self):
        """Quét công việc chưa Hoàn thành đã quá deadline → lập biên bản nháp cho từng Người phụ trách."""
        Task = self.env["project.stage.task"].sudo()
        today = Task._lug_today() if hasattr(Task, "_lug_today") else fields.Date.context_today(self)
        tasks = Task.search([
            ("state", "!=", "done"),
            ("deadline", "!=", False),
            ("deadline", "<", today),
            ("project_id.active", "=", True),
            ("project_id.lug_workflow_state", "not in", ("done", "cancel", "closed")),
        ])
        Violation = self.sudo()
        existing = {
            (row["task_id"][0], row["violator_id"][0])
            for row in Violation.search_read([("task_id", "in", tasks.ids)], ["task_id", "violator_id"])
            if row["task_id"] and row["violator_id"]
        }
        vals_list = []
        for task in tasks:
            base = self._lug_task_vals(task, today)
            for user in task.user_ids.filtered(lambda u: u.active and not u.share):
                if (task.id, user.id) in existing:
                    continue
                position, manager = self._lug_people_info(user, task)
                vals_list.append(dict(
                    base,
                    violator_id=user.id,
                    violator_position=position,
                    manager_id=manager.id or False,
                    auto_created=True,
                    situation="Công việc «%s» chưa hoàn thành, đã quá deadline %s ngày (tính đến %s)."
                    % (base["task_name"], base["late_days"], today.strftime("%d/%m/%Y")),
                ))
                existing.add((task.id, user.id))
        created = Violation.create(vals_list) if vals_list else Violation
        # Biên bản nháp còn mở: cập nhật số ngày trễ / ngày hoàn thành theo công việc.
        for rec in Violation.search([("state", "=", "draft"), ("task_id", "!=", False)]):
            vals = self._lug_task_vals(rec.task_id, today)
            upd = {k: vals[k] for k in ("late_days", "date_done") if rec[k] != vals[k]}
            if upd:
                rec.write(upd)
        return len(created)
