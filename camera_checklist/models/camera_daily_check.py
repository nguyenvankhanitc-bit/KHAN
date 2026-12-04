# -*- coding: utf-8 -*-

import base64
import logging

from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.fields import Command

_logger = logging.getLogger(__name__)


class CameraDailyCheck(models.Model):
    """Phiếu checklist camera của một nhân viên trong một ngày."""

    _name = "camera.daily.check"
    _description = "Phiếu check camera ngày"
    _inherit = ["camera.perm.mixin", "mail.thread", "mail.activity.mixin"]
    _order = "date desc, id desc"

    def _perm_key(self):
        return "checklist"

    def _perm_keys(self, operation=None):
        return ("checklist", "overview") if operation == "read" else ("checklist",)

    @api.model
    def _perm_key_vals(self, vals):
        return "checklist"

    name = fields.Char(string="Số phiếu", compute="_compute_name", store=True, tracking=True)
    date = fields.Date(
        string="Ngày",
        required=True,
        default=fields.Date.context_today,
        tracking=True,
        index=True,
    )
    inspector_id = fields.Many2one(
        "hr.employee",
        string="Nhân viên camera",
        required=True,
        default=lambda self: self.env.user.employee_id,
        tracking=True,
        index=True,
    )
    region = fields.Selection(
        selection=[
            ("south", "Miền Nam"),
            ("dtt", "Miền ĐTT"),
            ("north", "Miền Bắc"),
            ("central", "Miền Trung"),
        ],
        string="Khu vực",
        default="south",
        tracking=True,
    )
    mien_names = fields.Char(
        string="Miền",
        compute="_compute_mien_names",
    )
    store_ids = fields.Many2many(
        "camera.store",
        "camera_daily_check_store_rel",
        "check_id",
        "store_id",
        string="Cửa hàng phụ trách",
    )
    state = fields.Selection(
        selection=[
            ("draft", "Nháp"),
            ("in_progress", "Đang check"),
            ("done", "Hoàn thành"),
            ("confirmed", "Quản lý xác nhận"),
        ],
        string="Trạng thái",
        default="draft",
        required=True,
        tracking=True,
        copy=False,
    )
    task_line_ids = fields.One2many(
        "camera.daily.task.line",
        "check_id",
        string="Lịch công việc",
        copy=True,
    )
    staff_line_ids = fields.One2many(
        "camera.daily.staff.line",
        "check_id",
        string="Nhân sự",
        copy=True,
    )
    store_criterion_line_ids = fields.One2many(
        "camera.store.criterion.line",
        "check_id",
        string="Tiêu chí cửa hàng",
    )
    conclusion_action = fields.Selection(
        selection=[
            ("remind", "Nhắc nhở"),
            ("none", "Không cần xử lý"),
            ("report", "Lập biên bản"),
            ("email", "Gửi email cửa hàng"),
            ("hrm", "Nhập HRM"),
            ("recheck", "Yêu cầu check lại"),
        ],
        string="Hướng xử lý",
        default="remind",
    )
    conclusion_level = fields.Selection(
        selection=[
            ("low", "Nhẹ"),
            ("medium", "Trung bình"),
            ("high", "Nặng"),
        ],
        string="Mức độ",
        default="low",
    )
    conclusion_note = fields.Text(string="Góp ý & kết luận")
    conclusion_video_url = fields.Char(string="Link video minh chứng Camera")
    store_sheet_json = fields.Json(
        string="Dữ liệu phiếu theo cửa hàng",
        default=dict,
        help="Lưu mục 2 (Vệ sinh & Hàng hóa), mục 3 (No Sale / Chi tiết), mục 4 (Nhận xét & Hướng xử lý) theo từng cửa hàng.",
    )
    completion_rate = fields.Float(
        string="% hoàn thành",
        compute="_compute_stats",
        store=True,
    )
    staff_count = fields.Integer(
        string="NV đi làm",
        compute="_compute_stats",
        store=True,
    )
    absent_count = fields.Integer(
        string="Vắng / trễ",
        compute="_compute_stats",
        store=True,
    )
    violation_count = fields.Integer(
        string="Số vi phạm",
        compute="_compute_stats",
        store=True,
    )
    pending_hrm_count = fields.Integer(
        string="BB chưa nhập HRM",
        compute="_compute_stats",
        store=True,
    )

    _inspector_date_uniq = models.Constraint(
        "UNIQUE(inspector_id, date)",
        "Mỗi nhân viên camera chỉ có một phiếu trong một ngày.",
    )

    @api.depends("store_ids.region", "region")
    def _compute_mien_names(self):
        """Miền trên phiếu lấy từ khu vực đã gắn ở Cài đặt cửa hàng."""
        pairs = self.env["camera.store"]._fields["region"]._description_selection(self.env)
        labels = dict(pairs)
        order = [key for key, _label in pairs]
        for rec in self:
            present = set(rec.store_ids.mapped("region"))
            names = [labels[key] for key in order if key in present]
            if not names and rec.region:
                names = [labels.get(rec.region, "")]
            rec.mien_names = ", ".join(name for name in names if name)

    @api.depends("date", "inspector_id", "inspector_id.name")
    def _compute_name(self):
        """Số phiếu dạng CAM/27-10-2026/Lê Ngọc Hùng."""
        for rec in self:
            date_label = rec.date.strftime("%d-%m-%Y") if rec.date else ""
            who = rec.inspector_id.name or ""
            rec.name = "CAM/%s/%s" % (date_label, who) if (date_label or who) else _("Phiếu check camera")

    @api.depends(
        "task_line_ids.status",
        "staff_line_ids.attendance",
        "staff_line_ids.violation_count",
        "staff_line_ids.hrm_state",
        "store_criterion_line_ids.result",
    )
    def _compute_stats(self):
        """% đầu việc đã Xong hoặc Có lỗi, và số liệu nhân sự / vi phạm."""
        for rec in self:
            tasks = rec.task_line_ids
            total = len(tasks)
            finished = len(tasks.filtered(
                lambda line: line.status in ("correct", "violation", "done")
            ))
            rec.completion_rate = (finished / total * 100.0) if total else 0.0
            staff = rec.staff_line_ids
            rec.staff_count = len(staff.filtered(lambda line: line.attendance in ("present", "late")))
            rec.absent_count = len(staff.filtered(lambda line: line.attendance in ("absent", "late")))
            rec.violation_count = sum(staff.mapped("violation_count")) + len(
                rec.store_criterion_line_ids.filtered(lambda line: line.result == "violation")
            )
            rec.pending_hrm_count = len(staff.filtered(
                lambda line: line.violation_count > 0 and line.hrm_state == "pending"
            ))

    def _sheet_stores(self, employee=None, region=None):
        """Cột cửa hàng trên phiếu lấy từ Cài đặt cửa hàng.

        Người phụ trách đã được gán thì chỉ thấy cửa hàng của mình.
        Chưa gán thì lấy cửa hàng đúng khu vực trong Cài đặt cửa hàng.
        """
        store_model = self.env["camera.store"]
        if employee:
            assigned = store_model.search([("inspector_id", "=", employee.id)])
            if assigned:
                return assigned
        if not self.env.user.has_group("camera_checklist.group_camera_manager"):
            return store_model.browse()
        return store_model.search([("region", "=", region or "south")])

    @api.onchange("inspector_id")
    def _onchange_inspector_id(self):
        """Phiếu mới: lấy cửa hàng từ Cài đặt cửa hàng."""
        stores = self._sheet_stores(self.inspector_id, self.region)
        if stores and not self.store_ids:
            self.store_ids = stores
        self._onchange_store_ids()

    @api.onchange("region")
    def _onchange_region(self):
        """Đổi khu vực thì đổi cột cửa hàng theo danh sách trong Cài đặt cửa hàng."""
        if not self.region or not self.inspector_id:
            return
        assigned = self.env["camera.store"].search([
            ("inspector_id", "=", self.inspector_id.id),
        ])
        if assigned:
            return
        self.store_ids = self.env["camera.store"].search([("region", "=", self.region)])
        self._onchange_store_ids()

    @api.onchange("store_ids")
    def _onchange_store_ids(self):
        """Sinh dòng đầu việc và dòng nhân sự theo cửa hàng đang chọn."""
        if len(set(self.store_ids.mapped("region"))) == 1 and self.store_ids:
            self.region = self.store_ids[0].region
        task_cmds, staff_cmds = self._build_line_commands()
        if task_cmds:
            self.task_line_ids = task_cmds
        if staff_cmds:
            self.staff_line_ids = staff_cmds

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._sync_lines()
        return records

    def write(self, vals):
        res = super().write(vals)
        if "store_ids" in vals:
            self._sync_lines()
        if "store_sheet_json" in vals:
            self._sync_schedules_from_sheet()
        return res

    def _sync_schedules_from_sheet(self):
        """Lưu phiếu xong -> lượt check của cửa hàng đó chuyển sang 'Chờ duyệt' trong Danh sách lịch check,
        kèm số liệu khách / bill / nội dung báo cáo, công việc giao chuyển Đã hoàn thành."""
        Schedule = self.env["camera.check.schedule"].sudo()
        for rec in self:
            sheet = rec.store_sheet_json or {}
            for sid, data in sheet.items():
                if not str(sid).isdigit() or not isinstance(data, dict):
                    continue
                sales = data.get("sales") or {}
                remark = data.get("remark") or {}
                hygiene = data.get("hygiene") or {}
                customers = int(sales.get("customer_count") or 0)
                bills = int(sales.get("bill_count") or 0)
                note = (remark.get("general_note") or "").strip()
                evaluated = customers or bills or note or any(hygiene.values())
                if not evaluated:
                    continue
                schedules = rec._sheet_schedules(Schedule, [int(sid)])
                numbers = dict(
                    customer_count=customers,
                    bill_count=bills,
                    vali_count=int(sales.get("vali") or 0),
                    balo_count=int(sales.get("balo") or 0),
                    accessory_count=int(sales.get("phu_kien") or 0),
                    bag_count=int(sales.get("tui") or 0),
                    shoes_count=int(sales.get("giay") or 0),
                    total_sold=sum(int(sales.get(k) or 0) for k in ("vali", "balo", "phu_kien", "tui", "giay", "goi_co")),
                )
                for sch in schedules:
                    vals = dict(numbers)  # số liệu bán hàng của cửa hàng hiện ở mọi lượt check (No sale / Chi tiết)
                    open_state = sch.state in ("todo", "returned")
                    if open_state:
                        if sch.check_type == "no_sale":
                            if note:
                                vals["report_note"] = note
                        else:
                            vals["report_note"] = note or "Đã check chi tiết theo phiếu %s." % (rec.display_name or "")
                    sch.write(vals)
                    minutes = int(sales.get("duration_minutes") or 0)
                    if minutes and sch.task_id and sch.task_id.duration_minutes != minutes:
                        sch.task_id.sudo().write({"duration_minutes": minutes})
                    if not open_state:
                        continue
                    try:
                        with self.env.cr.savepoint():
                            if sch.check_type != "no_sale" or sch.bill_count <= sch.customer_count:
                                sch.action_submit()
                                if minutes and sch.task_id:
                                    sch.task_id.sudo().write({"duration_minutes": minutes})
                    except Exception:
                        _logger.exception("Không chuyển lịch %s sang chờ duyệt", sch.display_name)

    def _templates(self):
        return self.env["camera.task.template"].search([("active", "=", True)])

    def _build_line_commands(self):
        """Lệnh thêm/xóa dòng để mỗi cửa hàng có đủ đầu việc và nhân sự."""
        self.ensure_one()
        templates = self._templates()
        task_cmds = []
        existing_tasks = {}
        for line in self.task_line_ids:
            if line.store_id and line.task_template_id:
                existing_tasks[(line.store_id.id, line.task_template_id.id)] = line
        wanted_tasks = set()
        for store in self.store_ids:
            for template in templates:
                key = (store.id, template.id)
                wanted_tasks.add(key)
                if key not in existing_tasks:
                    task_cmds.append(Command.create({
                        "store_id": store.id,
                        "task_template_id": template.id,
                        "status": "pending",
                    }))
        for key, line in existing_tasks.items():
            if key not in wanted_tasks and line.id:
                task_cmds.append(Command.delete(line.id))

        staff_cmds = []
        existing_staff = set()
        for line in self.staff_line_ids:
            if line.store_id and line.store_id not in self.store_ids and line.id:
                staff_cmds.append(Command.delete(line.id))
                continue
            if line.store_id and line.employee_id:
                existing_staff.add((line.store_id.id, line.employee_id.id))
        for store in self.store_ids:
            if store.employee_ids:
                for employee in store.employee_ids:
                    key = (store.id, employee.id)
                    if key not in existing_staff:
                        staff_cmds.append(Command.create({
                            "store_id": store.id,
                            "employee_id": employee.id,
                            "employee_name": employee.name,
                        }))
                        existing_staff.add(key)
                continue
            has_row = any(line.store_id == store for line in self.staff_line_ids)
            if not has_row:
                # File mẫu để 4 dòng trống mỗi cửa hàng khi chưa gắn nhân viên.
                for _index in range(4):
                    staff_cmds.append(Command.create({"store_id": store.id}))
        return task_cmds, staff_cmds

    @staticmethod
    def _norm_store_code(code):
        key = "".join(ch for ch in str(code or "").upper() if ch.isalnum())
        if key.startswith("LUG") and len(key) > 3:
            key = key[3:]
        return key

    def _schedule_staff_by_store(self, with_meta=False):
        """Nhân sự đi làm theo Lịch ca (Checklist NVBH > Lịch ca hôm nay) đúng ngày của phiếu.

        Check No sale / Chi tiết là xem lại playback nên lấy Lịch ca của ngày N-1 (ngày trước ngày phiếu).
        Ưu tiên đúng work_date == N-1; nếu cửa hàng chưa nhập lịch ngày đó thì tự lấy
        ngày lịch ca gần nhất trước đó (trong vòng 31 ngày) để không bị trống danh sách NV.
        Trả {camera.store.id: [(name, shift, start, end, pos, emp_code), ...]} (hoặc kèm meta ngày).
        """
        self.ensure_one()
        Line = self.env.get("store.nvbh.schedule.line")
        if Line is None or not self.date:
            return ({}, {}) if with_meta else {}

        def _extract_by_key(lines):
            by_key = {}
            for ln in lines:
                if (ln.shift_id.code or "").strip().upper() == "OFF" or not (ln.staff_name or "").strip():
                    continue
                item = (
                    ln.staff_name.strip(),
                    (ln.shift_id.code or "").strip(),
                    ln.shift_id.start_time,
                    ln.shift_id.end_time,
                    (ln.position or "").strip(),
                    (ln.employee_code or "").strip() if "employee_code" in ln._fields else "",
                )
                keys = {
                    self._norm_store_code(ln.store_id.code),
                    self._norm_store_code(ln.store_id.name),
                }
                for k in keys:
                    if k:
                        by_key.setdefault(k, []).append(item)
            return by_key

        def _dedupe(items):
            out = []
            seen = set()
            for it in items:
                ck = it[0].casefold()
                if ck not in seen:
                    seen.add(ck)
                    out.append(it)
            return out

        from datetime import timedelta

        ref_date = self.date - timedelta(days=1)  # N-1: lịch ca của ngày được xem lại playback
        today_lines = Line.sudo().search([("work_date", "=", ref_date)], order="store_id, sequence, id")
        by_key = _extract_by_key(today_lines)

        result = {}
        meta = {}
        missing_stores = []
        for store in self.store_ids:
            items = by_key.get(self._norm_store_code(store.code)) or by_key.get(self._norm_store_code(store.name)) or []
            if items:
                result[store.id] = _dedupe(items)
                meta[str(store.id)] = {"date": ref_date.strftime("%d/%m/%Y"), "exact": True}
            else:
                missing_stores.append(store)

        if missing_stores:
            min_date = ref_date - timedelta(days=31)
            recent_lines = Line.sudo().search(
                [("work_date", "<", ref_date), ("work_date", ">=", min_date)],
                order="work_date desc, store_id, sequence, id",
            )
            by_key_date = {}
            for ln in recent_lines:
                if (ln.shift_id.code or "").strip().upper() == "OFF" or not (ln.staff_name or "").strip():
                    continue
                item = (
                    ln.staff_name.strip(),
                    (ln.shift_id.code or "").strip(),
                    ln.shift_id.start_time,
                    ln.shift_id.end_time,
                    (ln.position or "").strip(),
                    (ln.employee_code or "").strip() if "employee_code" in ln._fields else "",
                )
                for k in {self._norm_store_code(ln.store_id.code), self._norm_store_code(ln.store_id.name)}:
                    if not k:
                        continue
                    slot = by_key_date.get(k)
                    if slot is None:
                        by_key_date[k] = (ln.work_date, [item])
                    elif slot[0] == ln.work_date:
                        slot[1].append(item)
            for store in missing_stores:
                slot = by_key_date.get(self._norm_store_code(store.code)) or by_key_date.get(self._norm_store_code(store.name))
                if slot:
                    result[store.id] = _dedupe(slot[1])
                    meta[str(store.id)] = {"date": slot[0].strftime("%d/%m/%Y"), "exact": False}

        return (result, meta) if with_meta else result

    def web_read(self, specification):
        """Mở phiếu: điền sẵn tên / lịch ca / giờ vào ra từ Lịch ca hôm nay trước khi trả dữ liệu cho màn hình."""
        todo = self.filtered(lambda r: r.state in ("draft", "in_progress"))
        if todo and len(todo) <= 5:
            todo.sudo().action_sync_schedule_staff()
        return super().web_read(specification)

    def action_sync_schedule_staff(self):
        """Điền cột Mã NV, Tên nhân viên, Chức vụ, Lịch ca, Giờ vào/ra từ Lịch ca hôm nay theo từng cửa hàng.

        Dòng trống được điền trước, thiếu thì thêm dòng, dòng trống thừa sẽ được dọn gọn.
        Trả True nếu có thay đổi.
        """
        changed = False
        for rec in self.filtered(lambda r: r.state != "confirmed"):
            plan = rec._schedule_staff_by_store()
            cmds = []
            for store in rec.store_ids:
                names = plan.get(store.id)
                if not names:
                    continue
                lines = rec.staff_line_ids.filtered(lambda l, s=store: l.store_id == s)
                by_name = {(l.employee_name or l.employee_id.name or "").strip().casefold(): l for l in lines}
                blanks = list(lines.filtered(lambda l: not (l.employee_name or l.employee_id)))
                for name, shift, start, end, pos, emp_code in names:
                    times = {"shift_code": shift, "checkin_time": start or 0.0, "checkout_time": end or 0.0}
                    if pos:
                        times["job_position"] = pos
                    if emp_code:
                        times["employee_code"] = emp_code
                    line = by_name.get(name.casefold())
                    if line:
                        if shift and line.shift_code != shift:
                            vals = times
                        else:  # cùng ca: chỉ điền ô còn trống, giữ giờ đã sửa tay
                            vals = {}
                            if shift and not line.shift_code:
                                vals["shift_code"] = shift
                            if pos and not line.job_position:
                                vals["job_position"] = pos
                            if emp_code and not line.employee_code:
                                vals["employee_code"] = emp_code
                            if start and not line.checkin_time:
                                vals["checkin_time"] = start
                            if end and not line.checkout_time:
                                vals["checkout_time"] = end
                        if vals:
                            cmds.append(Command.update(line.id, vals))
                        continue
                    if blanks:
                        cmds.append(Command.update(blanks.pop(0).id, {"employee_name": name, **times}))
                    else:
                        cmds.append(Command.create({"store_id": store.id, "employee_name": name, **times}))
                    by_name[name.casefold()] = self.env["camera.daily.staff.line"]
                # Dọn các dòng trống mặc định còn dư khi đã có nhân sự từ Lịch ca
                for leftover in blanks:
                    cmds.append(Command.delete(leftover.id))
            if cmds:
                super(CameraDailyCheck, rec).write({"staff_line_ids": cmds})
                changed = True
        return changed

    def _sync_lines(self):
        """Đồng bộ dòng sau khi lưu phiếu hoặc đổi cửa hàng."""
        for rec in self:
            task_cmds, staff_cmds = rec._build_line_commands()
            vals = {}
            if task_cmds:
                vals["task_line_ids"] = task_cmds
            if staff_cmds:
                vals["staff_line_ids"] = staff_cmds
            if vals:
                super(CameraDailyCheck, rec).write(vals)
            rec.action_sync_schedule_staff()

    def action_add_region_stores(self, region):
        """Tab Miền: thêm cửa hàng của miền được chọn vào phiếu (giữ nguyên dữ liệu các miền đã có)."""
        self.ensure_one()
        self._ensure_manager()
        allowed = self.env["camera.perm.rule"]._my_regions()
        if allowed is not None and region not in allowed:
            raise AccessError("Bạn không được xem miền này (phân quyền theo miền).")
        stores = self.env["camera.store"].search([("region", "=", region)])
        missing = stores - self.store_ids
        if missing:
            self.write({"store_ids": [Command.link(sid) for sid in missing.ids]})
        return True

    def get_region_tabs(self):
        """Các tab miền hiện trên phiếu: quản lý thấy đủ 3 miền, nhân viên chỉ thấy miền của cửa hàng mình."""
        self.ensure_one()
        labels = dict(self.env["camera.store"]._fields["region"]._description_selection(self.env))
        wanted = ("south", "dtt", "north")
        counts = {}
        for store in self.env["camera.store"].search([("region", "in", wanted)]):
            counts[store.region] = counts.get(store.region, 0) + 1
        present = set(self.store_ids.mapped("region"))
        is_manager = self.env.user.has_group("camera_checklist.group_camera_manager")
        allowed = self.env["camera.perm.rule"]._my_regions()
        return [
            {"value": value, "label": labels.get(value, value), "count": counts.get(value, 0)}
            for value in wanted
            if (is_manager or value in present) and (allowed is None or value in allowed)
        ]

    def action_start(self):
        """Nháp → Đang check."""
        self._check_state("draft")
        self.write({"state": "in_progress"})

    def action_done(self):
        """Đang check → Hoàn thành."""
        self._check_state("in_progress")
        self.write({"state": "done"})

    def action_confirm(self):
        """Hoàn thành → Quản lý xác nhận. Chỉ nhóm Quản lý."""
        self._ensure_manager()
        self._check_state("done")
        self.write({"state": "confirmed"})

    def action_back_to_done(self):
        """Quản lý mở lại phiếu đã xác nhận để sửa."""
        self._ensure_manager()
        self._check_state("confirmed")
        self.write({"state": "done"})

    def action_back_to_progress(self):
        """Đưa phiếu hoàn thành về đang check."""
        self._check_state("done")
        self.write({"state": "in_progress"})

    def _check_state(self, expected):
        wrong = self.filtered(lambda rec: rec.state != expected)
        if wrong:
            raise UserError(_("Không chuyển được trạng thái của phiếu %s.") % ", ".join(wrong.mapped("name")))

    def _ensure_manager(self):
        if not self.env.user.has_group("camera_checklist.group_camera_manager"):
            raise AccessError(_("Chỉ nhóm Quản lý được xác nhận phiếu."))

    def action_send_violation_emails(self):
        """Gửi biên bản cho mọi dòng vi phạm chưa gửi email trên phiếu."""
        lines = self.staff_line_ids.filtered(
            lambda line: line.violation_count > 0 and line.email_state != "done"
        )
        return self._send_violation_emails(lines)

    def _send_violation_emails(self, lines):
        """Gửi một email mỗi cửa hàng, đính kèm PDF, rồi đánh dấu Đã gửi."""
        lines = lines.filtered(lambda line: line.violation_count > 0)
        if not lines:
            raise UserError(_("Không có dòng vi phạm cần gửi email."))
        template = self.env.ref("camera_checklist.mail_template_violation")
        sent = 0
        for store in lines.mapped("store_id"):
            store_lines = lines.filtered(lambda line: line.store_id == store)
            if not store.email:
                raise UserError(_("Cửa hàng %s chưa có email.") % (store.display_name,))
            check = store_lines.check_id[:1]
            pdf_content, _report_type = self.env["ir.actions.report"].with_context(
                camera_store_id=store.id,
            )._render_qweb_pdf(
                "camera_checklist.action_report_camera_violation",
                res_ids=check.ids,
            )
            filename = "Bien_ban_%s_%s.pdf" % (
                store.code or store.name or "CH",
                check.date.strftime("%d-%m-%Y") if check.date else "",
            )
            attachment = self.env["ir.attachment"].create({
                "name": filename,
                "type": "binary",
                "datas": base64.b64encode(pdf_content),
                "res_model": "camera.daily.check",
                "res_id": check.id,
                "mimetype": "application/pdf",
            })
            template.send_mail(
                store_lines[0].id,
                force_send=True,
                raise_exception=True,
                email_values={
                    "email_to": store.email,
                    "attachment_ids": [Command.link(attachment.id)],
                },
            )
            store_lines.write({"email_state": "done"})
            check.message_post(body=Markup(
                "Đã gửi biên bản vi phạm tới <b>%s</b> (%s)."
            ) % (escape(store.display_name), escape(store.email)))
            sent += 1
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Check Camera"),
                "message": _("Đã gửi %s email biên bản.") % sent,
                "type": "success",
                "sticky": False,
            },
        }

    def _report_violation_lines(self):
        """Dòng nhân sự vi phạm đưa vào PDF. Lọc theo cửa hàng nếu đang gửi email."""
        self.ensure_one()
        lines = self.staff_line_ids.filtered(lambda line: line.violation_count > 0)
        store_id = self.env.context.get("camera_store_id")
        if store_id:
            lines = lines.filtered(lambda line: line.store_id.id == store_id)
        return lines.sorted(key=lambda line: (line.store_id.sequence, line.store_id.name or "", line.id))

    def _report_violation_data(self):
        """Dữ liệu biên bản: vi phạm nhân sự + tiêu chí cửa hàng, nhóm theo CH."""
        self.ensure_one()
        store_id = self.env.context.get("camera_store_id")
        staff_lines = self._report_violation_lines()
        store_lines = self.store_criterion_line_ids.filtered(lambda line: line.result == "violation")
        if store_id:
            store_lines = store_lines.filtered(lambda line: line.store_id.id == store_id)

        stores = (staff_lines.mapped("store_id") | store_lines.mapped("store_id")).sorted(
            key=lambda store: (store.sequence, store.name or "", store.id)
        )
        blocks = []
        for store in stores:
            blocks.append({
                "store_name": store.name or "",
                "store_code": store.code or "",
                "store_email": store.email or "",
                "store_manager": store.manager_id.name or "",
                "staff_rows": [{
                    "employee": staff._employee_label(),
                    "criteria": staff._violation_criteria_labels(),
                    "time": staff._format_float_time(staff.violation_time) if staff.violation_time else "",
                    "description": staff.description or "",
                } for staff in staff_lines.filtered(lambda line: line.store_id == store)],
                "store_rows": [{
                    "criterion": line.criterion_id.name or "",
                    "note": line.note or "",
                } for line in store_lines.filtered(lambda line: line.store_id == store)],
            })
        return {"stores": blocks}

    @api.model
    def _cron_create_daily_checks(self):
        """08:00 mỗi ngày: tạo phiếu cho từng nhân viên camera và cửa hàng họ phụ trách."""
        today = fields.Date.context_today(self.with_context(tz="Asia/Ho_Chi_Minh"))
        stores = self.env["camera.store"].search([("inspector_id", "!=", False)])
        grouped = {}
        for store in stores:
            grouped.setdefault(store.inspector_id, self.env["camera.store"])
            grouped[store.inspector_id] |= store
        for inspector, inspector_stores in grouped.items():
            regions = [region for region in inspector_stores.mapped("region") if region]
            region = regions[0] if len(set(regions)) == 1 else (regions[0] if regions else "south")
            check = self.search([
                ("inspector_id", "=", inspector.id),
                ("date", "=", today),
            ], limit=1)
            if check:
                missing = inspector_stores - check.store_ids
                if missing:
                    check.write({"store_ids": [Command.link(store.id) for store in missing]})
                continue
            self.create({
                "date": today,
                "inspector_id": inspector.id,
                "region": region,
                "store_ids": [Command.set(inspector_stores.ids)],
            })

    def _sheet_schedules(self, Schedule, store_ids):
        """Lịch No sale / Chi tiết của phiếu: ngày phân = ngày phiếu - 1 (check playback của ngày hôm trước).
        Phiếu của hôm nay còn nhận thêm các lịch những ngày trước (trong 14 ngày) chưa làm / bị trả lại."""
        self.ensure_one()
        from datetime import timedelta
        target = self.date - timedelta(days=1)
        domain = [("store_id", "in", list(store_ids))]
        if self.date == fields.Date.context_today(self):
            domain += [
                "|", ("date", "=", target),
                "&", "&", ("date", "<", target),
                ("date", ">=", target - timedelta(days=14)),
                ("state", "in", ("todo", "returned")),
            ]
        else:
            domain.append(("date", "=", target))
        return Schedule.search(domain)

    def get_sheet_extra(self):
        """Dữ liệu thêm cho phiếu: lịch No sale / Chi tiết trong ngày và kết quả tiêu chí cửa hàng."""
        self.ensure_one()
        schedules = self._sheet_schedules(self.env["camera.check.schedule"], self.store_ids.ids)
        state_labels = dict(self.env["camera.check.schedule"]._fields["state"]._description_selection(self.env))
        by_store = {}
        for rec in schedules:
            by_store.setdefault(str(rec.store_id.id), []).append({
                "id": rec.id,
                "type": rec.check_type,
                "state": rec.state,
                "state_label": state_labels.get(rec.state, ""),
                "customer_count": rec.customer_count,
                "bill_count": rec.bill_count,
                "bill_detail": rec.bill_detail or "",
                "report_note": rec.report_note or "",
                "admin_note": rec.admin_note or "",
            })
        store_results = {}
        for line in self.store_criterion_line_ids:
            store_results.setdefault(str(line.store_id.id), {})[str(line.criterion_id.id)] = {
                "result": line.result or "",
                "note": line.note or "",
            }
        inspector = self.inspector_id.sudo()
        inspector_job = inspector.job_title or inspector.job_id.name or "Nhân viên camera"
        write_dt = fields.Datetime.context_timestamp(self, self.write_date) if self.write_date else False
        _plan, schedule_dates = self._schedule_staff_by_store(with_meta=True)
        return {
            "schedules": by_store,
            "store_results": store_results,
            "schedule_dates": schedule_dates,
            "inspector_job": inspector_job,
            "inspector_id": inspector.id or False,
            "saved_at": write_dt.strftime("%d/%m/%Y %H:%M") if write_dt else "",
        }

    @staticmethod
    def _media_key(kind):
        """'evidence' = Minh chứng Camera (Video/Ảnh), 'report' = Biên bản (mọi loại tệp)."""
        return "report_files" if kind == "report" else "files"

    def action_upload_store_media(self, store_id, filename, data_b64, mimetype=None, kind="evidence"):
        """Tải tệp minh chứng / biên bản cho một cửa hàng trên phiếu (lưu ir.attachment)."""
        self.ensure_one()
        if self.state == "confirmed":
            raise UserError(_("Phiếu đã được quản lý xác nhận, không thể tải tệp."))
        att = self.env["ir.attachment"].create({
            "name": filename or "media",
            "type": "binary",
            "datas": data_b64,
            "res_model": self._name,
            "res_id": self.id,
            "mimetype": mimetype or False,
        })
        sid = str(int(store_id))
        sheet = dict(self.store_sheet_json or {})
        store_data = dict(sheet.get(sid) or {})
        remark = dict(store_data.get("remark") or {})
        key = self._media_key(kind)
        files = list(remark.get(key) or [])
        item = {"id": att.id, "name": att.name, "mimetype": att.mimetype or ""}
        files.append(item)
        remark[key] = files
        store_data["remark"] = remark
        sheet[sid] = store_data
        self.write({"store_sheet_json": sheet})
        return item

    def action_delete_store_media(self, store_id, attachment_id, kind="evidence"):
        """Xóa một tệp Video/Ảnh minh chứng của cửa hàng khỏi phiếu."""
        self.ensure_one()
        if self.state == "confirmed":
            raise UserError(_("Phiếu đã được quản lý xác nhận, không thể xóa tệp."))
        att_id = int(attachment_id)
        sid = str(int(store_id))
        sheet = dict(self.store_sheet_json or {})
        store_data = dict(sheet.get(sid) or {})
        remark = dict(store_data.get("remark") or {})
        key = self._media_key(kind)
        files = [f for f in (remark.get(key) or []) if int(f.get("id") or 0) != att_id]
        remark[key] = files
        store_data["remark"] = remark
        sheet[sid] = store_data
        self.write({"store_sheet_json": sheet})
        att = self.env["ir.attachment"].sudo().browse(att_id).exists()
        if att and att.res_model == self._name and att.res_id == self.id:
            att.unlink()
        return True

    def set_store_criterion(self, store_id, criterion_id, values):
        """Lưu kết quả / ghi chú một tiêu chí cửa hàng trên phiếu."""
        self.ensure_one()
        if self.state == "confirmed":
            raise UserError(_("Phiếu đã được quản lý xác nhận, không sửa được."))
        vals = {key: values[key] or False for key in ("result", "note") if key in values}
        line = self.store_criterion_line_ids.filtered(
            lambda item: item.store_id.id == int(store_id) and item.criterion_id.id == int(criterion_id)
        )
        if line:
            line.write(vals)
        else:
            self.env["camera.store.criterion.line"].create({
                "check_id": self.id,
                "store_id": int(store_id),
                "criterion_id": int(criterion_id),
                **vals,
            })
        return True

    @api.model
    def get_shell_overview(self):
        """Số liệu phiếu trong ngày cho màn Tổng quan của Check Camera."""
        today = fields.Date.context_today(self)
        checks = self.search([("date", "=", today)])
        state_labels = dict(self._fields["state"]._description_selection(self.env))
        region_labels = dict(self._fields["region"]._description_selection(self.env))
        rates = checks.mapped("completion_rate")
        return {
            "date": fields.Date.to_string(today),
            "check_count": len(checks),
            "completion_rate": round(sum(rates) / len(rates), 1) if rates else 0.0,
            "violation_count": int(sum(checks.mapped("violation_count"))),
            "pending_hrm_count": int(sum(checks.mapped("pending_hrm_count"))),
            "checks": [
                {
                    "id": check.id,
                    "name": check.name or "",
                    "inspector": check.inspector_id.name or "",
                    "region": region_labels.get(check.region, ""),
                    "state": state_labels.get(check.state, ""),
                    "completion_rate": round(check.completion_rate or 0.0, 1),
                    "violation_count": check.violation_count,
                }
                # sudo: tên người check có thể thuộc nhân viên mà tài khoản đang xem không đọc được (quy tắc hr.employee)
                for check in checks.sudo()
            ],
        }

    @api.model
    def action_open_today_sheet(self):
        """Mở phiếu hôm nay. Tạo mới nếu chưa có, để vào là thấy bảng checklist."""
        today = fields.Date.context_today(self)
        employee = self.env.user.employee_id or self.env["hr.employee"].search(
            [("user_id", "=", self.env.user.id)], limit=1
        )
        if not employee and self.env.user.has_group("camera_checklist.group_camera_manager"):
            employee = self.env["hr.employee"].search([], limit=1)
        if not employee:
            raise UserError(_("Tài khoản chưa gắn với nhân viên, chưa mở được phiếu check."))
        check = self.search([
            ("inspector_id", "=", employee.id),
            ("date", "=", today),
        ], limit=1)
        if not check:
            stores = self._sheet_stores(employee, "south")
            if not stores:
                raise UserError(_("Chưa có cửa hàng trong Cài đặt cửa hàng."))
            regions = stores.mapped("region")
            check = self.create({
                "date": today,
                "inspector_id": employee.id,
                "region": regions[0] if len(set(regions)) == 1 and regions else "south",
                "store_ids": [Command.set(stores.ids)],
            })
        else:
            stores = self._sheet_stores(employee, check.region)
            if stores and set(check.store_ids.ids) != set(stores.ids):
                regions = stores.mapped("region")
                check.write({
                    "store_ids": [Command.set(stores.ids)],
                    "region": regions[0] if len(set(regions)) == 1 else check.region,
                })
        return {
            "type": "ir.actions.act_window",
            "name": _("Phiếu check ngày"),
            "res_model": self._name,
            "res_id": check.id,
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "current",
        }

    def action_run_today_cron(self):
        """Nút quản lý: chạy ngay việc tạo phiếu của hôm nay."""
        self._ensure_manager()
        self._cron_create_daily_checks()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Check Camera"),
                "message": _("Đã tạo phiếu check cho hôm nay."),
                "type": "success",
                "sticky": False,
            },
        }
