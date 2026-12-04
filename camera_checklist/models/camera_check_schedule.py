# -*- coding: utf-8 -*-

import re
import unicodedata
from datetime import date, datetime, timedelta

from dateutil.relativedelta import relativedelta
from markupsafe import Markup

import logging

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

_logger = logging.getLogger(__name__)

CHECK_TYPES = [
    ("no_sale", "No sale"),
    ("detail", "Chi tiết"),
]

SCHEDULE_STATES = [
    ("todo", "Chờ check"),
    ("submitted", "Chờ duyệt"),
    ("returned", "Bị trả lại"),
    ("approved", "Đã duyệt"),
]


def normalize_store_key(name):
    """Chuẩn hóa tên cửa hàng để so khớp: bỏ dấu, ký tự đặc biệt và tiền tố LUG."""
    text = str(name or "").replace("Đ", "D").replace("đ", "d")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    key = re.sub(r"[^A-Z0-9]", "", text.upper())
    if key.startswith("LUG") and len(key) > 3:
        key = key[3:]
    return key


class CameraCheckSchedule(models.Model):
    """Một lượt check No sale / Chi tiết của một cửa hàng trong ngày, giao cho nhân viên camera."""

    _name = "camera.check.schedule"
    _description = "Lịch check camera"
    _inherit = ["camera.perm.mixin", "mail.thread", "mail.activity.mixin"]
    _order = "date desc, region, store_sequence, check_type, id"

    def _perm_key(self):
        return "schedule"

    def _perm_keys(self, operation=None):
        return ("schedule", "schedule_grid", "schedule_review")

    @api.model
    def _perm_key_vals(self, vals):
        return ("schedule", "schedule_grid", "schedule_review")

    date = fields.Date(string="Ngày", required=True, index=True, tracking=True)
    date_group = fields.Char(string="Ngày (dd/mm/yyyy)", compute="_compute_date_group", store=True, index=True)
    store_id = fields.Many2one("camera.store", string="Cửa hàng", required=True, index=True, tracking=True)
    store_color = fields.Integer(related="store_id.color", string="Màu cửa hàng")
    store_sequence = fields.Integer(related="store_id.sequence", string="Thứ tự cửa hàng", store=True)
    region = fields.Selection(related="store_id.region", string="Miền", store=True, index=True)
    check_type = fields.Selection(CHECK_TYPES, string="Loại check", required=True, default="no_sale", tracking=True)
    inspector_id = fields.Many2one(
        "hr.employee",
        string="Nhân viên phụ trách",
        compute="_compute_inspector_id",
        store=True,
        readonly=False,
        index=True,
        tracking=True,
    )
    state = fields.Selection(
        SCHEDULE_STATES,
        string="Trạng thái",
        default="todo",
        required=True,
        tracking=True,
        copy=False,
        index=True,
    )

    task_id = fields.Many2one(
        "daily.task",
        string="Công việc giao",
        copy=False,
        index=True,
        ondelete="set null",
        help="Công việc trong Quản lý công việc của nhân viên phụ trách, tạo tự động khi phân lịch.",
    )

    task_status = fields.Selection(
        [("not_started", "Chưa bắt đầu"), ("in_progress", "Đang xử lý"), ("done", "Đã hoàn thành"), ("overdue", "Trễ hạn")],
        string="Công việc",
        compute="_compute_task_status",
        help="Trạng thái công việc của người được giao trong Quản lý công việc.",
    )

    review_status = fields.Selection(
        [("todo", "Chờ check"), ("waiting", "Chờ kiểm tra"), ("returned", "Bị trả lại"), ("approved", "Đã kiểm tra")],
        string="Trạng thái",
        compute="_compute_review_status",
        help="Người check bấm Hoàn thành -> Chờ kiểm tra; admin duyệt -> Đã kiểm tra.",
    )

    # Kết quả nhân viên báo cáo
    customer_count = fields.Integer(string="Lượt khách")
    bill_count = fields.Integer(string="Số bill")
    total_sold = fields.Integer(string="Tổng SP bán")
    vali_count = fields.Integer(string="Vali")
    balo_count = fields.Integer(string="Balo")
    accessory_count = fields.Integer(string="Phụ kiện")
    bag_count = fields.Integer(string="Túi")
    shoes_count = fields.Integer(string="Giày, dép")
    return_task = fields.Boolean(
        string="Trả task",
        copy=False,
        help="Tích chọn rồi bấm Lưu để trả công việc về nhân viên check lại.",
    )
    conversion_rate = fields.Float(string="Tỷ lệ chốt (%)", compute="_compute_conversion_rate", store=True)
    bill_detail = fields.Text(string="Chi tiết bill", help="Mỗi dòng một bill, vd: 1 valy 14:36")
    report_note = fields.Text(string="Nội dung báo cáo")
    attachment_ids = fields.Many2many(
        "ir.attachment",
        "camera_check_schedule_attachment_rel",
        "schedule_id",
        "attachment_id",
        string="Hình / clip",
    )
    submitted_at = fields.Datetime(string="Báo cáo lúc", readonly=True, copy=False)

    # Admin duyệt
    approved = fields.Boolean(
        string="Duyệt",
        copy=False,
        tracking=True,
        help="Tích chọn để duyệt báo cáo. Không đồng ý thì bấm Trả lại và ghi chú.",
    )
    admin_note = fields.Text(string="Ghi chú admin", copy=False, tracking=True)
    reviewer_id = fields.Many2one("res.users", string="Người duyệt", readonly=True, copy=False)
    reviewed_at = fields.Datetime(string="Duyệt lúc", readonly=True, copy=False)
    return_count = fields.Integer(string="Số lần trả", readonly=True, copy=False)

    _date_store_type_uniq = models.Constraint(
        "UNIQUE(date, store_id, check_type)",
        "Cửa hàng này đã có lịch check cùng loại trong ngày.",
    )

    @api.depends("store_id", "store_id.inspector_id")
    def _compute_inspector_id(self):
        for rec in self:
            rec.inspector_id = rec.store_id.inspector_id or rec.inspector_id

    @api.depends("date")
    def _compute_date_group(self):
        for rec in self:
            rec.date_group = rec.date.strftime("%d/%m/%Y") if rec.date else False

    @api.depends("task_id", "task_id.state", "task_id.deadline")
    def _compute_task_status(self):
        for rec in self:
            rec.task_status = rec._task_status() or False

    @api.depends("state", "task_id", "task_id.state")
    def _compute_review_status(self):
        for rec in self:
            if rec.state == "approved":
                rec.review_status = "approved"
            elif rec.state == "returned":
                rec.review_status = "returned"
            elif rec.state == "submitted" or (rec.task_id and rec.task_id.state == "done"):
                rec.review_status = "waiting"
            else:
                rec.review_status = "todo"

    @api.depends("customer_count", "bill_count")
    def _compute_conversion_rate(self):
        for rec in self:
            rec.conversion_rate = (rec.bill_count / rec.customer_count * 100) if rec.customer_count else 0.0

    @api.depends("date", "store_id", "check_type")
    def _compute_display_name(self):
        types = dict(CHECK_TYPES)
        for rec in self:
            date_str = rec.date.strftime("%d/%m/%Y") if rec.date else ""
            rec.display_name = "%s · %s · %s" % (date_str, rec.store_id.code or "", types.get(rec.check_type, ""))

    # ----- Phân quyền -----
    def _is_camera_manager(self):
        return self.env.user.has_group("camera_checklist.group_camera_manager")

    def _ensure_manager(self):
        if not self._is_camera_manager():
            raise AccessError("Chỉ admin / quản lý camera mới được duyệt hoặc trả báo cáo.")

    @api.model
    def _can_edit_grid(self):
        """Được phân lịch trên bảng lịch tháng: Quản lý hoặc nhóm quyền có Thêm + Sửa ở mục "Lịch check camera"."""
        if self._is_camera_manager() or self.env.su:
            return True
        rights = self.env["camera.perm.rule"]._rights()
        if rights is None:
            return False
        grid = rights.get("schedule_grid", {})
        return bool(grid.get("create") and grid.get("write"))

    can_review = fields.Boolean(string="Được duyệt / trả task", compute="_compute_can_review")

    def _can_review(self):
        """Quyền Duyệt / Trả task một lượt check: Quản lý, người phân lịch (người tạo lượt check),
        hoặc nhóm quyền được tick "Duyệt / Trả task" ở mục DS kiểm tra Camera."""
        self.ensure_one()
        if self.env.su or self._is_camera_manager():
            return True
        if self.create_uid == self.env.user:
            return True
        rights = self.env["camera.perm.rule"]._rights()
        return bool(rights and any(rights.get(k, {}).get("approve") for k in ("schedule", "schedule_review")))

    is_system_admin = fields.Boolean(string="Là Administrator", compute="_compute_is_system_admin")

    def _compute_is_system_admin(self):
        is_admin = self._is_administrator()
        for rec in self:
            rec.is_system_admin = is_admin

    def _compute_can_review(self):
        for rec in self:
            rec.can_review = rec._can_review()

    def _ensure_reviewer(self):
        if not all(rec._can_review() for rec in self):
            raise AccessError(
                "Chỉ người phân lịch, Quản lý hoặc user được cấp quyền Duyệt / Trả task mới được duyệt hoặc trả báo cáo."
            )

    _MANAGER_FIELDS = {"date", "store_id", "check_type", "inspector_id", "admin_note"}
    _REPORT_FIELDS = {"customer_count", "bill_count", "bill_detail", "report_note", "attachment_ids"}

    # ----- Khóa chỉnh sửa lịch -----
    _LOCK_HOUR = 20  # từ 20:00 (giờ Việt Nam) bảng lịch bị khóa, chỉ Administrator được sửa
    _SCHEDULE_FIELDS = {"date", "store_id", "check_type", "inspector_id"}

    def _is_administrator(self):
        return self.env.user.has_group("base.group_system")

    @api.model
    def _is_time_locked(self):
        """Sau 20:00 (Asia/Ho_Chi_Minh) bảng lịch khóa với mọi tài khoản trừ Administrator."""
        if self._is_administrator():
            return False
        now = fields.Datetime.context_timestamp(self.with_context(tz="Asia/Ho_Chi_Minh"), fields.Datetime.now())
        return now.hour >= self._LOCK_HOUR

    @api.model
    def _check_time_lock(self):
        if self._is_time_locked():
            raise UserError("Sau 20:00 bảng lịch check camera đã khóa, chỉ tài khoản Administrator mới được chỉnh sửa.")

    def _is_cell_locked(self):
        """Nhân viên camera đã bấm Hoàn thành công việc: khóa dòng lịch (Administrator vẫn sửa được)."""
        self.ensure_one()
        return not self._is_administrator() and self._task_status() == "done"

    def _check_schedule_editable(self):
        self._check_time_lock()
        for rec in self:
            if rec._is_cell_locked():
                raise UserError(
                    "%s: nhân viên đã bấm Hoàn thành công việc, lịch bị khóa không chỉnh sửa được." % rec.display_name
                )

    @api.model
    def _search(self, domain, offset=0, limit=None, order=None, **kwargs):
        """User được phân quyền theo miền chỉ thấy lịch của miền đó."""
        if not self.env.su:
            allowed = self.env["camera.perm.rule"]._my_regions()
            if allowed is not None:
                domain = list(domain or []) + [("region", "in", allowed)]
        return super()._search(domain, offset=offset, limit=limit, order=order, **kwargs)

    @api.model_create_multi
    def create(self, vals_list):
        # Sau 20:00 vẫn phân được cho ô còn trống; chỉ khóa sửa/xóa các ô đã phân (xem write/unlink)
        records = super().create(vals_list)
        records._sync_daily_task()
        return records

    def write(self, vals):
        if self._SCHEDULE_FIELDS & set(vals):
            self._check_schedule_editable()
        return_flag = vals.pop("return_task", None) if "return_task" in vals else None
        if ("approved" in vals or return_flag) and not self.env.su:
            self._ensure_reviewer()
            self = self.sudo()  # đã kiểm quyền duyệt / trả ở trên
        res = self._write_checked(vals)
        if return_flag:
            self.filtered(lambda r: r.review_status in ("waiting", "approved"))._return_to_inspector(
                self[:1].admin_note or "Trả lại từ Danh sách lịch check, vui lòng check lại."
            )
        if {"date", "store_id", "check_type", "inspector_id"} & set(vals):
            self._sync_daily_task()
        return res

    def unlink(self):
        self._check_schedule_editable()
        self._remove_daily_task()
        return super().unlink()

    # ----- Liên kết Quản lý công việc (giống giao việc) -----
    _TASK_DONE_STATES = ("submitted", "approved")

    # Hạng mục trong Quản lý công việc: Camera > "Check No sale" / "Check camera chi tiết"
    _TASK_GROUP_NAMES = {
        "no_sale": ("Check No sale",),
        "detail": ("Check chi tiết", "Check camera chi tiết"),
    }

    def _task_work_group(self):
        """Hạng mục công việc: Camera > "Check No sale" / "Check chi tiết" (không phân biệt hoa thường,
        tên nhóm chỉ cần chứa chữ "camera", vd. "I. CAMERA")."""
        self.ensure_one()
        Group = self.env["daily.task.work.group"].sudo()
        for task_name in self._TASK_GROUP_NAMES.get(self.check_type, ()):
            base = [("task_name", "=ilike", task_name), ("active", "=", True)]
            group = Group.search(base + [("name", "ilike", "camera")], limit=1) or Group.search(base, limit=1)
            if group:
                return group
        return Group

    @api.model
    def _fix_task_groups_once(self):
        """Chạy một lần: gán Hạng mục cho các công việc check camera đã tạo nhưng chưa có hạng mục."""
        params = self.env["ir.config_parameter"].sudo()
        if params.get_param("camera_checklist.task_groups_fixed"):
            return
        for rec in self.sudo().with_context(active_test=False).search([("task_id", "!=", False)]):
            try:
                with self.env.cr.savepoint():
                    group = rec._task_work_group()
                    if group and not rec.task_id.work_group_id:
                        vals = {"work_group_id": group.id}
                        if group.department_id and not rec.task_id.department_id:
                            vals["department_id"] = group.department_id.id
                        rec.task_id.sudo().write(vals)
            except Exception:
                _logger.exception("Không gán hạng mục cho công việc của %s", rec.display_name)
        params.set_param("camera_checklist.task_groups_fixed", "1")

    def _daily_task_vals(self):
        self.ensure_one()
        emp = self.inspector_id
        bridge = self.env["daily.task.employee"].sudo().get_or_create_from_hr(emp.id)
        label = {"no_sale": "no sale", "detail": "chi tiết"}.get(self.check_type, "")
        group = self._task_work_group()
        return {
            "name": "check camera %s %s" % (label, self.store_id.code or self.store_id.name),
            # Ngày phân = ngày được check playback (N-1); công việc làm vào ngày hôm sau (N)
            "assign_date": self.date + timedelta(days=1),
            "deadline": self.date + timedelta(days=1),
            "assignee_id": bridge.id,
            "department_id": (group.department_id.id if group else False) or (emp.department_id.id if emp.department_id else False),
            "work_group_id": group.id if group else False,
        }

    def _task_state_vals(self):
        self.ensure_one()
        if self.state in self._TASK_DONE_STATES:
            return {"state": "done", "date_done": fields.Date.context_today(self)}
        if self.state == "returned":
            # Trả task: hiện lại ở Quản lý công việc của người check, trạng thái Đang làm, nền cam "QL trả lại"
            return {
                "state": "in_progress",
                "date_done": False,
                "completion_percent": 0,
                "manager_returned": True,
                "manager_returned_date": fields.Datetime.now(),
                "manager_returned_uid": self.env.uid,
                "manager_confirmed": False,
            }
        return {"state": "not_started", "date_done": False}

    def _sync_daily_task(self):
        """Phân lịch check -> tạo / cập nhật công việc của nhân viên phụ trách trong Quản lý công việc,
        người giao là user đang phân lịch. Lỗi ở đây không chặn việc phân lịch."""
        Task = self.env["daily.task"].sudo()
        for rec in self:
            assigner = rec.create_uid.id or self.env.uid
            if not rec.date or not rec.store_id:
                continue
            if not rec.inspector_id:
                rec._remove_daily_task()
                continue
            try:
                with self.env.cr.savepoint():
                    vals = rec._daily_task_vals()
                    if rec.task_id:
                        rec.task_id.sudo().write(vals)
                    else:
                        task = Task.with_context(daily_task_assigner_uid=assigner).create({
                            **vals, **rec._task_state_vals(), "assigned_by_id": assigner,
                        })
                        super(CameraCheckSchedule, rec).write({"task_id": task.id})
                        if not self.env.context.get("skip_task_notify"):
                            # Thông báo giống Giao việc: Discuss (OdooBot) + Inbox + việc cần làm cho người nhận
                            task._notify_assignee_assigned()
            except Exception:
                _logger.exception("Không tạo được công việc cho lịch check %s", rec.display_name)

    @api.model
    def _shift_task_dates_once(self):
        """Chạy một lần: công việc của các lịch chưa làm / bị trả lại chuyển Ngày bắt đầu + Deadline sang ngày phân + 1."""
        params = self.env["ir.config_parameter"].sudo()
        if params.get_param("camera_checklist.task_dates_shifted"):
            return
        for rec in self.sudo().with_context(active_test=False).search(
            [("task_id", "!=", False), ("state", "in", ("todo", "returned"))]
        ):
            try:
                with self.env.cr.savepoint():
                    nxt = rec.date + timedelta(days=1)
                    if rec.task_id.assign_date != nxt or rec.task_id.deadline != nxt:
                        rec.task_id.sudo().write({"assign_date": nxt, "deadline": nxt})
            except Exception:
                _logger.exception("Không đổi ngày công việc của %s", rec.display_name)
        params.set_param("camera_checklist.task_dates_shifted", "1")

    @api.model
    def _backfill_daily_tasks(self):
        """Chạy một lần: tạo công việc cho các lịch check đã phân trước khi có liên kết (người giao = người tạo lịch)."""
        params = self.env["ir.config_parameter"].sudo()
        if params.get_param("camera_checklist.daily_task_backfilled"):
            return
        self.sudo().with_context(active_test=False, skip_task_notify=True).search(
            [("task_id", "=", False), ("inspector_id", "!=", False)]
        )._sync_daily_task()
        params.set_param("camera_checklist.daily_task_backfilled", "1")

    def _task_status(self):
        """Màu ô lịch theo trạng thái công việc của người được giao: done / in_progress / overdue / not_started;
        chưa có công việc thì rỗng (nền trắng)."""
        self.ensure_one()
        task = self.task_id.sudo()
        if not task or not task.exists():
            return ""
        if task.state == "done":
            return "done"
        if task.deadline and task.deadline < fields.Date.context_today(self):
            return "overdue"
        return task.state or "not_started"

    def _sync_daily_task_state(self):
        """Báo cáo / duyệt / trả lại -> trạng thái công việc tương ứng."""
        for rec in self.filtered("task_id"):
            try:
                with self.env.cr.savepoint():
                    rec.task_id.sudo().write(rec._task_state_vals())
            except Exception:
                _logger.exception("Không cập nhật được trạng thái công việc của %s", rec.display_name)

    def _remove_daily_task(self):
        tasks = self.mapped("task_id").sudo()
        if tasks:
            tasks.write({"active": False, "deleted_by_id": self.env.uid, "deleted_date": fields.Datetime.now()})

    def _write_checked(self, vals):
        if not self.env.su and not self._is_camera_manager():
            if self._MANAGER_FIELDS & set(vals):
                raise AccessError("Nhân viên không được sửa lịch hoặc tự duyệt báo cáo.")
            if "approved" in vals or vals.get("state") == "approved":
                self._ensure_reviewer()
            if self._REPORT_FIELDS & set(vals) and self.filtered(lambda r: r.state in ("submitted", "approved")):
                raise UserError("Báo cáo đã gửi, chờ admin duyệt hoặc trả lại mới được sửa.")
        # Tích chọn "Duyệt" ngay trên danh sách
        if "approved" in vals and "state" not in vals:
            to_review = self.filtered(lambda r: r.approved != vals["approved"])
            res = super().write(vals)
            if vals["approved"]:
                to_review._mark_approved()
            else:
                to_review.filtered(lambda r: r.state == "approved").write({"state": "submitted", "reviewer_id": False, "reviewed_at": False})
            return res
        return super().write(vals)

    # ----- Nhân viên -----
    def action_submit(self):
        """Nhân viên check xong, gửi báo cáo cho admin."""
        for rec in self:
            if rec.state not in ("todo", "returned"):
                raise UserError("Lượt check %s đã được báo cáo." % rec.display_name)
            if rec.check_type == "detail" and not (rec.report_note or "").strip():
                raise UserError("Check chi tiết %s: hãy ghi nội dung báo cáo trước khi gửi." % rec.display_name)
            if rec.check_type == "no_sale" and rec.bill_count > rec.customer_count:
                raise UserError("%s: số bill không được lớn hơn lượt khách." % rec.display_name)
        self.sudo().write({"state": "submitted", "submitted_at": fields.Datetime.now()})
        self._sync_daily_task_state()
        self.activity_feedback(["mail.mail_activity_data_todo"])
        for rec in self:
            rec.message_post(body="Đã gửi báo cáo, chờ admin duyệt.")

    def action_open_detail(self):
        """Mở form chi tiết để ghi báo cáo, đính kèm hình / clip."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.display_name,
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }

    def action_view_sheet(self):
        """Mở phiếu check list đã đánh giá của cửa hàng này trong ngày."""
        self.ensure_one()
        Check = self.env["camera.daily.check"]
        # Phiếu làm vào ngày hôm sau ngày phân (ngày phân 03/12 -> phiếu 04/12)
        domain = [("date", "=", self.date + timedelta(days=1)), ("store_ids", "in", self.store_id.ids)]
        check = Check.search(domain + [("inspector_id", "=", self.inspector_id.id)], limit=1) or Check.search(
            domain, limit=1
        )
        if not check:
            raise UserError("Chưa có phiếu check list của %s ngày %s." % (self.store_id.display_name, self.date))
        return {
            "type": "ir.actions.act_window",
            "name": check.display_name,
            "res_model": "camera.daily.check",
            "res_id": check.id,
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "current",
            "context": {
                "camera_store_id": self.store_id.id,
                # Mở từ "DS đã kiểm tra": chỉ xem, chỉ Administrator được chỉnh sửa
                "camera_sheet_readonly": bool(self.env.context.get("camera_readonly")) and not self._is_administrator(),
            },
        }

    # ----- Admin -----
    def action_approve(self):
        self._ensure_reviewer()
        self.write({"approved": True})

    def _mark_approved(self):
        not_ready = self.filtered(
            lambda r: r.state not in ("submitted", "returned", "approved") and r.review_status != "waiting"
        )
        if not_ready:
            raise UserError("Chưa có báo cáo để duyệt: %s" % ", ".join(not_ready.mapped("display_name")))
        super(CameraCheckSchedule, self).write({
            "state": "approved",
            "approved": True,
            "reviewer_id": self.env.uid,
            "reviewed_at": fields.Datetime.now(),
        })
        self._sync_daily_task_state()
        for rec in self:
            rec.message_post(body="Admin đã duyệt báo cáo.")

    def action_open_return_wizard(self):
        self._ensure_reviewer()
        return {
            "type": "ir.actions.act_window",
            "name": "Trả lại báo cáo",
            "res_model": "camera.schedule.return.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_schedule_ids": self.ids},
        }

    def _return_to_inspector(self, note):
        """Trả task về nhân viên kèm ghi chú, tạo việc cần làm cho họ."""
        self._ensure_reviewer()
        for rec in self:
            super(CameraCheckSchedule, rec).write({
                "state": "returned",
                "approved": False,
                "admin_note": note,
                "reviewer_id": self.env.uid,
                "reviewed_at": fields.Datetime.now(),
                "return_count": rec.return_count + 1,
            })
            rec._sync_daily_task_state()
            rec.message_post(body=Markup("<b>Admin trả lại:</b> %s") % note)
            if rec.task_id:
                try:
                    with self.env.cr.savepoint():
                        task = rec.task_id.sudo()
                        task.message_post(
                            body=Markup("<b>Trả task:</b> %s") % note,
                            message_type="comment",
                            subtype_xmlid="mail.mt_comment",
                            author_id=self.env.user.partner_id.id,
                        )
                        rec.inspector_id.user_id.partner_id._bus_send(
                            "daily_task/discussion", {"task_id": task.id}
                        )
                except Exception:
                    _logger.exception("Không báo trả task cho %s", rec.display_name)
            user = rec.inspector_id.user_id
            if user:
                rec.activity_schedule(
                    "mail.mail_activity_data_todo",
                    date_deadline=fields.Date.context_today(rec),
                    summary="Check lại: %s" % rec.display_name,
                    note=note,
                    user_id=user.id,
                )

    def action_reset_todo(self):
        self._ensure_reviewer()
        super(CameraCheckSchedule, self).write({"state": "todo", "approved": False, "reviewer_id": False, "reviewed_at": False})
        self._sync_daily_task_state()

    # ----- Báo cáo No Sale -----
    @api.model
    def get_no_sale_report(self, year, month, region=False):
        """Báo cáo No Sale theo tháng, mỗi cửa hàng một dòng:
        - Tổng No Sale: số lượt No sale được phân trong Lịch check camera.
        - Tổng lượng khách: lượng khách ghi nhận ở các lượt đã check list (chờ duyệt / đã duyệt),
          mỗi ngày của một cửa hàng chỉ tính một lần.
        - Số biên bản: tổng "Số biên bản" nhập ở phiếu Check Camera (mục 4) của cửa hàng trong tháng,
          mỗi ngày của một cửa hàng chỉ tính một lần."""
        first = date(int(year), int(month), 1)
        last = first + relativedelta(months=1, days=-1)
        domain = [("date", ">=", first), ("date", "<=", last)]
        allowed = self.env["camera.perm.rule"]._my_regions()
        if allowed is not None:
            domain.append(("region", "in", allowed))
        if region:
            domain.append(("region", "=", region))
        stats = {}
        per_day = {}
        for rec in self.sudo().search(domain):
            row = stats.setdefault(rec.store_id.id, {"store": rec.store_id, "no_sale": 0, "customers": 0})
            if rec.check_type == "no_sale":
                row["no_sale"] += 1
            if rec.state in ("submitted", "approved"):
                key = (rec.store_id.id, rec.date)
                per_day[key] = max(per_day.get(key, 0), rec.customer_count)
        for (store_id, _day), customers in per_day.items():
            stats[store_id]["customers"] += customers
        for row in stats.values():
            row["reports"] = 0
        # Số biên bản nhập ở phiếu Check Camera (store_sheet_json[store_id].remark.report_no)
        per_day_reports = {}
        checks = self.env["camera.daily.check"].sudo().search([("date", ">=", first), ("date", "<=", last)])
        for check in checks:
            for sid, data in (check.store_sheet_json or {}).items():
                if not str(sid).isdigit() or not isinstance(data, dict):
                    continue
                try:
                    count = int(float(((data.get("remark") or {}).get("report_no")) or 0))
                except (TypeError, ValueError):
                    count = 0
                if count > 0:
                    key = (int(sid), check.date)
                    per_day_reports[key] = max(per_day_reports.get(key, 0), count)
        report_store_ids = {sid for sid, _day in per_day_reports}
        missing = report_store_ids - set(stats)
        if missing:
            store_domain = [("id", "in", list(missing))]
            if allowed is not None:
                store_domain.append(("region", "in", allowed))
            if region:
                store_domain.append(("region", "=", region))
            for store in self.env["camera.store"].sudo().search(store_domain):
                stats[store.id] = {"store": store, "no_sale": 0, "customers": 0, "reports": 0}
        for (store_id, _day), count in per_day_reports.items():
            if store_id in stats:
                stats[store_id]["reports"] += count
        stats = {k: v for k, v in stats.items() if v["no_sale"] or v["customers"] or v["reports"]}
        labels = dict(self.env["camera.store"]._fields["region"]._description_selection(self.env))
        region_order = {key: i for i, key in enumerate(("south", "dtt", "north", "central"))}
        rows = sorted(
            stats.values(),
            key=lambda r: (region_order.get(r["store"].region, 9), r["store"].sequence, r["store"].code or ""),
        )
        lines = [
            {
                "stt": i,
                "region": labels.get(r["store"].region, ""),
                "store": r["store"].code or r["store"].name,
                "no_sale": r["no_sale"],
                "customers": r["customers"],
                "reports": r["reports"],
            }
            for i, r in enumerate(rows, 1)
        ]
        regions = [
            {"value": v, "label": labels.get(v, v)}
            for v in ("south", "dtt", "north")
            if allowed is None or v in allowed
        ]
        return {
            "rows": lines,
            "total_no_sale": sum(r["no_sale"] for r in lines),
            "total_customers": sum(r["customers"] for r in lines),
            "total_reports": sum(r["reports"] for r in lines),
            "regions": regions,
        }

    # ----- Lưới lịch tháng (ngày × cửa hàng) -----
    _WEEKDAYS = ("T2", "T3", "T4", "T5", "T6", "T7", "CN")

    @api.model
    def get_month_grid(self, year, month, region=False):
        """Dữ liệu cho bảng lịch tháng: cửa hàng (cột), ngày (dòng), ô = loại check đã phân."""
        first = date(int(year), int(month), 1)
        last = first + relativedelta(months=1, days=-1)
        allowed = self.env["camera.perm.rule"]._my_regions()
        if allowed is not None and region and region not in allowed:
            region = allowed[0] if allowed else False
        store_domain = [("region", "=", region)] if region else []
        if allowed is not None:
            store_domain.append(("region", "in", allowed))
        stores = self.env["camera.store"].search(store_domain)
        schedules = self.search([
            ("date", ">=", first),
            ("date", "<=", last),
            ("store_id", "in", stores.ids),
        ])
        cells = {}
        for rec in schedules:
            key = "%s|%s" % (rec.date.isoformat(), rec.store_id.id)
            # Một ô chỉ hiện một lượt; nếu lỡ có cả 2 loại thì ưu tiên lượt đã báo cáo
            if key in cells and cells[key]["state"] != "todo":
                continue
            cells[key] = {
                "id": rec.id, "type": rec.check_type, "state": rec.state,
                "task_status": rec._task_status(), "locked": rec._is_cell_locked(),
                "locked_done": rec._task_status() == "done",
            }
        days = []
        day = first
        today = fields.Date.context_today(self)
        # Người dùng thường chỉ thấy các ngày từ đầu tháng đến hôm nay (qua ngày mới thì hiện thêm ngày đó);
        # Administrator thấy cả tháng để lên lịch trước.
        end_day = last if self._is_administrator() else min(last, today)
        while day <= end_day:
            days.append({
                "date": day.isoformat(),
                "label": day.strftime("%d/%m/%Y"),
                "weekday": self._WEEKDAYS[day.weekday()],
                "is_sunday": day.weekday() == 6,
                "is_today": day == today,
            })
            day += timedelta(days=1)
        region_labels = dict(self.env["camera.store"]._fields["region"]._description_selection(self.env))
        # Chỉ hiện miền đang có cửa hàng (Excel: Nam / ĐTT / Bắc — không có Trung)
        region_counts = {
            row["region"]: row["region_count"]
            for row in self.env["camera.store"].read_group(
                [("region", "!=", False)],
                ["region"],
                ["region"],
            )
            if row.get("region")
        }
        regions = [
            {"value": key, "label": label, "count": region_counts.get(key, 0)}
            for key, label in region_labels.items()
            if region_counts.get(key, 0) and (allowed is None or key in allowed)
        ]
        return {
            "year": first.year,
            "month": first.month,
            "is_manager": self._is_camera_manager(),
            "can_edit": self._can_edit_grid(),
            "time_locked": self._is_time_locked(),
            "is_admin": self._is_administrator(),
            "regions": regions,
            "default_region": regions[0]["value"] if regions else False,
            "stores": [{
                "id": s.id,
                "code": s.code or s.name,
                "color": s.color or 0,
                "inspector": s.inspector_id.name or "",
                "region": s.region or "",
                "region_label": region_labels.get(s.region, "") if s.region else "",
            } for s in stores],
            "days": days,
            "cells": cells,
        }

    @api.model
    def set_month_cell(self, date_str, store_id, check_type=False):
        """Admin chọn No sale / Chi tiết / "-" cho một ô trên bảng lịch tháng."""
        if not self._can_edit_grid():
            raise AccessError("Bạn không có quyền phân lịch check camera (cần quyền Thêm + Sửa ở mục Lịch check camera).")
        if check_type and check_type not in dict(CHECK_TYPES):
            raise UserError("Loại check không hợp lệ.")
        store = self.env["camera.store"].browse(int(store_id)).exists()
        allowed = self.env["camera.perm.rule"]._my_regions()
        if allowed is not None and store.region not in allowed:
            raise AccessError("Bạn không được phân lịch cho miền này (phân quyền theo miền).")
        # Quyền đã kiểm ở trên (ma trận Lịch check camera) → thao tác bằng sudo để không vướng quyền Xóa/mục khác
        self = self.sudo()
        recs = self.search([("date", "=", date_str), ("store_id", "=", int(store_id))])
        locked = recs.filtered(lambda r: r.state != "todo")
        if locked:
            raise UserError(
                "%s đã có báo cáo (%s), không đổi được lịch."
                % (locked[0].display_name, dict(SCHEDULE_STATES)[locked[0].state])
            )
        if not check_type:
            recs.unlink()
            return False
        if recs:
            recs[1:].unlink()
            recs[:1].write({"check_type": check_type})
            rec = recs[:1]
        else:
            rec = self.create({"date": date_str, "store_id": int(store_id), "check_type": check_type})
        return {"id": rec.id, "type": rec.check_type, "state": rec.state}

    # ----- Dashboard -----
    @api.model
    def get_schedule_counts(self):
        """Số lượt check hôm nay theo trạng thái (cho trang tổng quan)."""
        today = fields.Date.context_today(self)
        groups = self._read_group([("date", "=", today)], ["state"], ["__count"])
        counts = {state: count for state, count in groups}
        return {
            "today_total": sum(counts.values()),
            "todo": counts.get("todo", 0) + counts.get("returned", 0),
            "submitted": counts.get("submitted", 0),
            "approved": counts.get("approved", 0),
        }


class CameraStore(models.Model):
    _inherit = "camera.store"

    alias_names = fields.Char(
        string="Tên gọi khác",
        help="Các tên khác trong file Excel, cách nhau bởi dấu phẩy (vd: LĐH, LUG LDH)",
    )

    @api.model
    def _match_store_by_name(self, name, stores=None):
        """Tìm cửa hàng theo mã, tên hoặc tên gọi khác (không phân biệt dấu, khoảng trắng)."""
        key = normalize_store_key(name)
        if not key:
            return self.browse()
        for store in stores if stores is not None else self.search([]):
            names = [store.code, store.name] + (store.alias_names or "").split(",")
            if key in {normalize_store_key(n) for n in names if n}:
                return store
        return self.browse()
