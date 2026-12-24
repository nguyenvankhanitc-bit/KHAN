# -*- coding: utf-8 -*-
import base64
import io
import re

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError

try:
    import xlsxwriter
except ImportError:
    xlsxwriter = None


class HrLeave(models.Model):
    _inherit = "hr.leave"

    # Chỉ để hiển thị trên form mới (không lưu, không ảnh hưởng luồng duyệt)
    lug_manager_name = fields.Char(
        string="Quản lý trực tiếp",
        related="employee_id.parent_id.name",
        compute_sudo=True,
    )

    # Danh sách trong khung Ngày nghỉ (chỉ hiển thị): ký hiệu loại nghỉ + ngày tạo "HH:MM DD/MM/YYYY"
    lug_type_code = fields.Char(string="Loại ngày nghỉ", compute="_compute_lug_list_display", compute_sudo=True)
    lug_create_display = fields.Char(string="Ngày tạo đơn", compute="_compute_lug_list_display", compute_sudo=True)
    lug_period_display = fields.Char(string="Thời gian nghỉ", compute="_compute_lug_list_display", compute_sudo=True)
    lug_step_display = fields.Char(string="Bước duyệt", compute="_compute_lug_step_display", compute_sudo=True)
    # Sắp xếp danh sách duyệt: đơn chờ duyệt (confirm / validate1) lên đầu
    lug_pending_rank = fields.Integer(string="Thứ tự chờ duyệt", compute="_compute_lug_pending_rank", store=True, index=True)

    # Tên tiếng Việt cho các trường kỹ thuật (module khác) hiện ở Chỉ số báo cáo / bộ lọc
    _LUG_FIELD_LABELS = {
        "handover_escalation_level": "Cấp chuyển tiếp bàn giao",
        "approval_escalation_level": "Cấp chuyển tiếp phê duyệt",
    }

    @api.model
    def fields_get(self, allfields=None, attributes=None):
        res = super().fields_get(allfields, attributes)
        for name, label in self._LUG_FIELD_LABELS.items():
            if name in res and "string" in res[name]:
                res[name]["string"] = label
        return res

    @api.depends("state")
    def _compute_lug_pending_rank(self):
        for leave in self:
            leave.lug_pending_rank = 0 if leave.state in ("confirm", "validate1") else 1

    # Lý do xin nghỉ phép: ai đọc được đơn (theo phân quyền hiện có) cũng thấy lý do, kể cả người nhận bàn giao
    # (Odoo gốc chỉ cho người làm đơn / quản lý trực tiếp / cán bộ nhân sự, người khác thấy "*****").
    # Chỉ đổi phần XEM; quyền SỬA lý do (_inverse_description) giữ nguyên.
    def _compute_description(self):
        self.check_access("read")
        for leave in self:
            leave.name = leave.sudo().private_name

    def _compute_leave_reason_display(self):
        for leave in self:
            leave.leave_reason_display = (leave.sudo().private_name or "").strip()

    # Khung Ngày nghỉ (popup form bố cục mới): bấm "Chấp nhận bàn giao" xong thì đóng popup luôn
    # (nghiệp vụ chấp nhận giữ nguyên; danh sách + số trên menu tự nạp lại khi popup đóng)
    # ---- Quản trị hệ thống: cây bút / thùng rác trên danh sách đơn ----
    # ---- Chỉ người tạo đơn (hoặc chính nhân viên của đơn) được sửa nội dung / xóa đơn ----
    # Người duyệt, người nhận bàn giao, quản lý... chỉ xem + bấm nút duyệt / bàn giao.
    # Quản trị hệ thống (base.group_system) và các xử lý nội bộ chạy sudo không bị chặn.
    _LUG_CONTENT_FIELDS = frozenset({
        "name", "private_name", "holiday_status_id", "employee_id", "employee_ids",
        "request_date_from", "request_date_to", "request_hour_from", "request_hour_to",
        "request_unit_half", "request_unit_hours", "request_date_from_period",
        "request_date_to_period", "supported_attachment_ids", "handover_acceptance_ids",
    })

    def _lug_is_content_owner(self):
        self.ensure_one()
        if not self.id:
            return True
        uid = self.env.uid
        rec = self.sudo()
        return rec.create_uid.id == uid or rec.employee_id.user_id.id == uid

    def _lug_content_locked(self):
        """Các đơn mà user hiện tại KHÔNG được sửa nội dung / xóa."""
        if self.env.su or self.env.user.has_group("base.group_system"):
            return self.browse()
        return self.filtered(lambda l: not l._lug_is_content_owner())

    def lug_can_edit_content(self):
        """Gọi từ khung Ngày nghỉ: False -> mở popup chỉ đọc."""
        return not self.exists()._lug_content_locked()

    def write(self, vals):
        if self._LUG_CONTENT_FIELDS.intersection(vals) and self._lug_content_locked():
            raise UserError(_("Bạn không có quyền thay đổi nội dung đơn nghỉ phép của người khác."))
        return super().write(vals)

    def unlink(self):
        if self._lug_content_locked():
            raise UserError(_("Bạn không có quyền xóa đơn nghỉ phép của người khác."))
        return super().unlink()

    @api.model
    def lug_flow_strip(self, domain=None, limit=50, pending_only=True):
        """Sơ đồ quy trình duyệt (tab "Sơ đồ quy trình duyệt" của "Tất cả đơn nghỉ phép")."""
        dom = list(domain or [])
        if pending_only:
            dom += [("state", "in", ("confirm", "validate1"))]
        states = dict(self._fields["state"]._description_selection(self.env))
        res = []
        for leave in self.search(dom, order="lug_pending_rank asc, date_from desc", limit=limit):
            sl = leave.sudo()
            d_from = sl.request_date_from or (sl.date_from and sl.date_from.date())
            d_to = sl.request_date_to or (sl.date_to and sl.date_to.date())
            res.append({
                "id": leave.id,
                "employee": sl.employee_id.name or "",
                "step": (leave.lug_step_display or "").replace("\n", " · "),
                "html": str(leave.lug_flow_html or ""),
                "pct": leave.lug_flow_percent or 0,
                "state": leave.state,
                "state_label": states.get(leave.state, leave.state or ""),
                "type": sl.holiday_status_id.name or "",
                "date_from": d_from.strftime("%d/%m/%Y") if d_from else "",
                "date_to": d_to.strftime("%d/%m/%Y") if d_to else "",
                "days": sl.number_of_days or 0,
            })
        return res

    def _lug_check_admin(self):
        if not self.env.user.has_group("base.group_system"):
            raise UserError(_("Chỉ quản trị hệ thống mới được sửa / xóa đơn nghỉ phép."))

    def action_lug_admin_edit(self):
        self.ensure_one()
        self._lug_check_admin()
        return {
            "type": "ir.actions.act_window",
            "name": _("Đơn xin nghỉ phép"),
            "res_model": "hr.leave",
            "res_id": self.id,
            "view_mode": "form",
            "views": [(self.env.ref("lug_time_off.hr_leave_view_form_lug_layout").id, "form")],
            "target": "new",
            "context": {"form_view_ref": "lug_time_off.hr_leave_view_form_lug_layout"},
        }

    def action_lug_admin_delete(self):
        """Xóa hẳn đơn (không lưu lại), kể cả đơn đang trong quá trình duyệt / đã duyệt."""
        self._lug_check_admin()
        leaves = self.sudo().with_context(leave_skip_state_check=True, leave_skip_date_check=True)
        leaves.filtered(lambda l: l.state in ("validate", "validate1"))._remove_resource_leave()
        leaves.unlink()
        return False  # danh sách tự nạp lại sau khi bấm nút

    def _lug_close_popup(self, res):
        # Bấm nút trong popup đơn (khung Nghỉ phép) xong thì tự đóng popup (đã lưu)
        if res in (True, None) and self.env.context.get("form_view_ref") == "lug_time_off.hr_leave_view_form_lug_layout":
            return {"type": "ir.actions.act_window_close"}
        return res

    def action_handover_accept(self):
        return self._lug_close_popup(super().action_handover_accept())

    def action_responsible_approve(self):
        return self._lug_close_popup(super().action_responsible_approve())

    def action_multi_step_approve(self):
        return self._lug_close_popup(super().action_multi_step_approve())

    def action_approve(self, *args, **kwargs):
        return self._lug_close_popup(super().action_approve(*args, **kwargs))

    # File đính kèm (Đơn xin nghỉ phép): chỉ người làm đơn và cán bộ nhân sự / quản trị được thêm / xóa;
    # người nhận bàn giao, người duyệt chỉ xem (không hiện nút xóa / Đính kèm tệp)
    lug_attach_readonly = fields.Boolean(compute="_compute_lug_attach_readonly")

    @api.depends("employee_id.user_id", "create_uid")
    @api.depends_context("uid")
    def _compute_lug_attach_readonly(self):
        user = self.env.user
        officer = user.has_group("hr_holidays.group_hr_holidays_user") or user.has_group("base.group_system")
        for leave in self:
            owner = not leave.id or user in (leave.sudo().employee_id.user_id | leave.sudo().create_uid)
            leave.lug_attach_readonly = not (owner or officer)

    @api.depends("holiday_status_id.name", "create_date", "request_date_from", "request_date_to", "duration_display")
    @api.depends_context("tz")
    def _compute_lug_list_display(self):
        for leave in self:
            name = (leave.holiday_status_id.name or "").strip()
            m = re.search(r"\(([^()]+)\)\s*$", name)
            leave.lug_type_code = m.group(1).strip() if m else name
            if leave.create_date:
                local = fields.Datetime.context_timestamp(leave, leave.create_date)
                leave.lug_create_display = local.strftime("%H:%M %d/%m/%Y")
            else:
                leave.lug_create_display = False
            d_from = leave.request_date_from
            d_to = leave.request_date_to or d_from
            if d_from and d_to:
                if d_from == d_to:
                    date_str = d_from.strftime("%d/%m/%Y")
                elif d_from.year == d_to.year:
                    date_str = "%s - %s" % (d_from.strftime("%d/%m"), d_to.strftime("%d/%m/%Y"))
                else:
                    date_str = "%s - %s" % (d_from.strftime("%d/%m/%Y"), d_to.strftime("%d/%m/%Y"))
            else:
                date_str = ""
            dur = (leave.duration_display or "").strip()
            leave.lug_period_display = "\n".join(p for p in (date_str, dur) if p) or False

    @api.depends("state", "approval_current_step_label")
    def _compute_lug_step_display(self):
        for leave in self:
            if leave.state == "validate":
                leave.lug_step_display = "Hoàn tất"
            elif leave.state == "refuse":
                leave.lug_step_display = "Từ chối"
            elif leave.state == "cancel":
                leave.lug_step_display = "Đã hủy"
            else:
                label = leave.approval_current_step_label or "Chờ duyệt"
                # Tên người duyệt xuống dòng: "Bước 1 / 3 (Bàn giao)\nCH_LUG_KDV"
                leave.lug_step_display = re.sub(
                    r"^(Bước\s*\d+\s*/\s*\d+(?:\s*\([^)]*\))?)\s+(?=\S)", "\\1\n", label, count=1
                )

    # Ô "Không cần bàn giao" mặc định chưa tích: bỏ phần tự tích theo chức danh
    # (lúc chọn nhân viên và lúc lưu). Quyền miễn bàn giao vẫn giữ nguyên vì khi nộp
    # đơn time_off_work_handover kiểm tra _should_skip_work_handover() theo chức danh.
    @api.onchange("employee_id")
    def _onchange_employee_id_apply_handover_exemption(self):
        for leave in self:
            if leave.skip_work_handover and not leave._can_skip_work_handover_by_job_title(
                leave._get_effective_employee_for_skip_handover()
            ):
                leave.skip_work_handover = False

    def _apply_job_title_work_handover_exemption(self):
        return self

    # ---- Hiển thị dạng thẻ trên điện thoại (chỉ đọc, không lưu) ----
    lug_flow_html = fields.Html(
        string="Tiến trình duyệt",
        compute="_compute_lug_flow_html",
        compute_sudo=True,
        sanitize=False,
    )
    lug_flow_percent = fields.Integer(compute="_compute_lug_flow_html", compute_sudo=True)

    # ---- Sơ đồ duyệt: NT / CHT / ASM / NV cửa hàng hiển thị dừng ở "Admin tổng" ----
    # CHỈ ĐỔI HIỂN THỊ, không đổi dòng duyệt thật (user chọn "chỉ sửa sơ đồ hiển thị").
    _LUG_FLOW_CUT_TITLES = frozenset({"nhóm trưởng", "cửa hàng trưởng", "asm", "nhân viên ch"})
    _LUG_FLOW_FINAL_TITLE = "admin tổng"

    lug_flow_line_ids = fields.Many2many(
        "hr.leave.responsible.approval",
        string="Các bước duyệt (hiển thị)",
        compute="_compute_lug_flow_line_ids",
        compute_sudo=True,
    )

    # Thẻ "Bàn giao" trong sơ đồ duyệt (chỉ hiển thị)
    lug_handover_step = fields.Selection(
        [("none", "Không"), ("waiting", "Chờ xác nhận"), ("done", "Đã chấp nhận"),
         ("refused", "Từ chối"), ("timeout", "Quá hạn")],
        compute="_compute_lug_handover_step",
        compute_sudo=True,
    )
    lug_handover_names = fields.Char(compute="_compute_lug_handover_step", compute_sudo=True)

    @api.depends("handover_acceptance_ids.state", "handover_status_waiting", "skip_work_handover")
    def _compute_lug_handover_step(self):
        for leave in self:
            acc = leave.handover_acceptance_ids
            names = ", ".join(n for n in acc.mapped("employee_id.name") if n) or (
                leave.handover_recipient_display or ""
            )
            leave.lug_handover_names = names
            if leave.skip_work_handover or not (acc or leave.handover_recipient_display):
                leave.lug_handover_step = "none"
            elif leave.handover_status_waiting:
                leave.lug_handover_step = "waiting"
            elif acc.filtered(lambda a: a.state == "refused"):
                leave.lug_handover_step = "refused"
            elif acc.filtered(lambda a: a.state == "pending"):
                leave.lug_handover_step = "timeout"
            else:
                leave.lug_handover_step = "done"

    def _lug_flow_lines(self):
        """Dòng duyệt để hiển thị: cắt sau bước "Admin tổng" cho NT/CHT/ASM/NV CH.
        Không cắt nếu đơn đang chờ (hoặc đã có người duyệt) ở bước sau Admin tổng,
        để sơ đồ không giấu bước đang thực sự chờ."""
        self.ensure_one()
        lines = self.sudo().responsible_approval_line_ids.sorted(lambda ln: (ln.sequence, ln.id))
        title = (self.sudo().employee_id.job_title or "").strip().lower()
        if title not in self._LUG_FLOW_CUT_TITLES:
            return lines
        cut_at = None
        for idx, ln in enumerate(lines):
            emp = ln.user_id.employee_ids[:1]
            if (emp.job_title or "").strip().lower() == self._LUG_FLOW_FINAL_TITLE:
                cut_at = idx
                break
        if cut_at is None:
            return lines
        kept, rest = lines[: cut_at + 1], lines[cut_at + 1:]
        final_line = lines[cut_at]
        if final_line.state != "approved" and not rest.filtered(lambda ln: ln.state in ("approved", "refused")):
            return kept
        if final_line.state == "approved" and self.state == "validate":
            return kept
        return lines

    @api.depends("responsible_approval_line_ids.state", "employee_id")
    def _compute_lug_flow_line_ids(self):
        for leave in self:
            leave.lug_flow_line_ids = leave._lug_flow_lines() if leave.id else False

    def _lug_flow_steps(self):
        """[(nhãn, trạng thái)] — trạng thái: done / current / refused / skipped / todo."""
        self.ensure_one()
        steps = [("Nhân viên", "done")]
        has_handover = bool(getattr(self, "handover_recipient_display", False))
        waiting = bool(getattr(self, "handover_status_waiting", False))
        if has_handover:
            steps.append(("Bàn giao", "current" if waiting else "done"))
        lines = self._lug_flow_lines()
        current_seq = None
        if not waiting:
            pend = lines.filtered(lambda ln: ln.state == "pending")
            current_seq = pend[:1].sequence if pend else None
        for ln in lines:
            emp = ln.user_id.employee_ids[:1]
            label = (emp.job_title or ln.user_id.name or "").strip() or "Duyệt"
            if ln.state == "approved":
                st = "done"
            elif ln.state == "refused":
                st = "refused"
            elif ln.state == "skipped":
                st = "skipped"
            elif self.state in ("confirm", "validate1") and ln.sequence == current_seq:
                st = "current"
            else:
                st = "todo"
            steps.append((label, st))
        if self.validation_type == "multi_step_6" and not lines:
            cur = self.multi_step_current or 1
            msteps = self.holiday_status_id.multi_approval_step_ids.sorted(lambda s: (s.sequence, s.id))
            for idx, stp in enumerate(msteps, 1):
                if idx < cur:
                    st = "done"
                elif idx == cur and not waiting and self.state in ("confirm", "validate1"):
                    st = "current"
                elif idx == cur and self.state == "refuse":
                    st = "refused"
                else:
                    st = "todo"
                steps.append((stp.name or "Bước %d" % idx, st))
        # Đã chuyển cấp (quá hạn duyệt) tới người không nằm trong các bước → thêm thẻ "Chuyển cấp" đang chờ,
        # để sơ đồ khớp cột "Bước duyệt" (bước cũ không còn quyền duyệt)
        esc_user = getattr(self, "approval_escalation_user_id", False)
        if (
            not waiting
            and self.state in ("confirm", "validate1")
            and getattr(self, "approval_escalated", False)
            and esc_user
            and esc_user not in lines.mapped("user_id")
        ):
            steps = [(lb, "todo" if st == "current" else st) for lb, st in steps]
            steps.append(("Chuyển cấp: %s" % esc_user.sudo().name, "current"))
        if self.state == "validate":
            steps = [(lb, "done" if st in ("current", "todo") else st) for lb, st in steps]
        return steps

    @api.depends("state", "multi_step_current", "responsible_approval_line_ids.state")
    def _compute_lug_flow_html(self):
        icons = {"done": "✓", "current": "⏳", "refused": "✕", "skipped": "»", "todo": ""}
        for leave in self:
            if not leave.id:
                leave.lug_flow_html = False
                leave.lug_flow_percent = 0
                continue
            steps = leave._lug_flow_steps()
            done = sum(1 for _lb, st in steps if st in ("done", "skipped"))
            pct = int(round(done * 100.0 / len(steps))) if steps else 0
            leave.lug_flow_percent = pct
            chips = []
            for i, (lb, st) in enumerate(steps, 1):
                if i > 1:
                    chips.append('<span class="o_lug_fc_arrow">→</span>')
                chips.append(
                    '<span class="o_lug_fc is-%s">%d. %s %s</span>'
                    % (st, i, Markup.escape(lb), icons[st])
                )
            leave.lug_flow_html = Markup(
                '<div class="o_lug_fbar"><div class="o_lug_fbar_in" style="width:%d%%"></div></div>'
                '<div class="o_lug_fpct">%d%%</div><div class="o_lug_fchips">%s</div>'
            ) % (pct, pct, Markup("".join(chips)))

    @api.model
    def lug_mobile_tab_counts(self, domain):
        """Số đơn + id theo từng tab trạng thái (dùng cho tab trên điện thoại)."""
        recs = self.search(domain or [])
        waiting = recs.filtered(lambda l: l.state in ("confirm", "validate1") and l.handover_status_waiting)
        groups = {
            "all": recs,
            "handover": waiting,
            "approve": recs.filtered(lambda l: l.state in ("confirm", "validate1")) - waiting,
            "validate": recs.filtered(lambda l: l.state == "validate"),
            "refuse": recs.filtered(lambda l: l.state == "refuse"),
            "cancel": recs.filtered(lambda l: l.state == "cancel"),
        }
        return {k: v.ids for k, v in groups.items()}

    def _compute_approval_current_step_label(self):
        """Đang chờ bàn giao thì "Bước duyệt" hiện Bước 1 / N (Bàn giao) + tên người nhận bàn giao."""
        super()._compute_approval_current_step_label()
        for leave in self:
            if not leave.handover_status_waiting:
                continue
            acc = leave.sudo().handover_acceptance_ids
            names = acc.filtered(lambda a: a.state == "pending").mapped("employee_id.name") or acc.mapped("employee_id.name")
            names = ", ".join(n for n in names if n) or leave.handover_recipient_display
            if names:
                shown = len(leave._lug_flow_lines()) if leave.id else 0
                total = shown + 1
                leave.approval_current_step_label = "Bước 1 / %d (Bàn giao) · %s" % (total, names)
        # Đơn đã chuyển cấp do quá hạn duyệt: chỉ người được chuyển tới mới duyệt được
        # → "Bước duyệt" hiện đúng người đó (không phải người ở bước cũ đã mất quyền).
        for leave in self:
            esc_user = getattr(leave, "approval_escalation_user_id", False)
            if (
                not leave.id
                or leave.state not in ("confirm", "validate1")
                or not getattr(leave, "approval_escalated", False)
                or not esc_user
                or leave.handover_status_waiting
            ):
                continue
            shown = leave._lug_flow_lines()
            idx = next((i for i, ln in enumerate(shown, 1) if ln.user_id == esc_user), None)
            name = esc_user.sudo().name
            has_ho = not leave.skip_work_handover and bool(
                leave.sudo().handover_acceptance_ids or leave.handover_recipient_display
            )
            offset = 1 if has_ho else 0
            if idx:
                leave.approval_current_step_label = "Bước %d / %d · %s" % (idx, len(shown), name)
            else:
                leave.approval_current_step_label = "Chuyển cấp · %s" % name
        # Sơ đồ dừng ở Admin tổng + tính thêm bước Bàn giao (nếu có) → đồng nhất "Bước k / N"
        for leave in self:
            label = leave.approval_current_step_label
            if not label or not leave.id or not label.startswith("Bước ") or "(Bàn giao)" in label:
                continue
            m = re.match(r"^Bước (\d+) / (\d+)", label)
            if not m:
                continue
            step_num = int(m.group(1))
            total_num = int(m.group(2))
            shown = len(leave._lug_flow_lines())
            if shown and step_num <= shown < total_num:
                total_num = shown
            has_ho = not leave.skip_work_handover and bool(
                leave.sudo().handover_acceptance_ids or leave.handover_recipient_display
            )
            if has_ho and not leave.handover_status_waiting:
                step_num += 1
                total_num += 1
            leave.approval_current_step_label = "Bước %d / %d%s" % (step_num, total_num, label[m.end():])
        # "Bước 2 / 3 · Tên" → 2 dòng: bước ở trên, tên người ở dưới
        for leave in self:
            label = leave.approval_current_step_label
            if label and " · " in label:
                leave.approval_current_step_label = label.replace(" · ", "\n", 1)

    # Rút gọn nhãn cột "Trạng thái" (chỉ đổi chữ hiển thị, không đổi logic)
    _LUG_STATUS_SHORT = {
        "Đang chờ bàn giao công việc": "Chờ bàn giao",
        "Đang chờ duyệt": "Chờ duyệt",
    }

    def _compute_status_display_label(self):
        super()._compute_status_display_label()
        for leave in self:
            label = leave.status_display_label
            if label in self._LUG_STATUS_SHORT:
                leave.status_display_label = self._LUG_STATUS_SHORT[label]

    # Menu "Bàn giao công việc": chỉ đơn mình còn phải trả lời VÀ chưa quá hạn bàn giao.
    # Đã chấp nhận / từ chối / quá hạn (đơn đã chuyển sang duyệt) → ẩn.
    lug_handover_todo = fields.Boolean(
        string="Bàn giao chờ tôi trả lời",
        compute="_compute_lug_handover_todo",
        search="_search_lug_handover_todo",
    )

    @api.depends_context("uid")
    def _compute_lug_handover_todo(self):
        for leave in self:
            leave.lug_handover_todo = bool(leave.can_respond_handover and leave.handover_status_waiting)

    def _lug_handover_todo_candidates(self):
        uid = self.env.uid
        return self.search([
            ("state", "in", ("confirm", "validate1")),
            "|",
            ("handover_acceptance_ids", "any", [("employee_id.user_id", "=", uid), ("state", "=", "pending")]),
            "&",
            ("handover_escalation_user_id", "=", uid),
            ("handover_acceptance_ids.state", "=", "pending"),
        ])

    def _search_lug_handover_todo(self, operator, value):
        # Odoo 19 chuẩn hoá ("=", True) thành ("in", [True])
        if operator in ("in", "not in"):
            vals = set(value or [])
            if vals not in ({True}, {False}):
                return [("id", "=", 0)] if operator == "in" else []
            operator, value = ("=" if operator == "in" else "!="), vals.pop()
        if operator not in ("=", "!=") or not isinstance(value, bool):
            return [("id", "=", 0)]
        ids = self._lug_handover_todo_candidates().filtered("lug_handover_todo").ids
        positive = (operator == "=") == value
        return [("id", "in" if positive else "not in", ids)]

    @api.model
    def _lug_month_domain(self, month):
        """Đơn có ngày nghỉ nằm (một phần) trong tháng 'YYYY-MM'."""
        if not month:
            return []
        y, m = (int(x) for x in month.split("-")[:2])
        start = "%04d-%02d-01" % (y, m)
        end = "%04d-%02d-01" % (y + (m == 12), 1 if m == 12 else m + 1)
        return [("request_date_from", "<", end), ("request_date_to", ">=", start)]

    _LUG_OVERVIEW_REGIONS = [("Nam", "Miền Nam"), ("ĐTT", "Miền ĐTT"), ("Bắc", "Miền Bắc"), ("VP", "Văn phòng")]

    @api.model
    def lug_overview_region(self, month=False):
        """Tổng quan: số ngày nghỉ theo miền và loại phép trong tháng 'YYYY-MM'
        (đơn đã duyệt + đang chờ duyệt; đơn kéo dài qua tháng khác chỉ tính phần trong tháng)."""
        from datetime import date, timedelta

        today = fields.Date.context_today(self)
        month = month or today.strftime("%Y-%m")
        y, m = (int(x) for x in month.split("-")[:2])
        m_start = date(y, m, 1)
        m_end = date(y + (m == 12), 1 if m == 12 else m + 1, 1) - timedelta(days=1)
        dom = self._lug_month_domain(month) + [("state", "in", ("confirm", "validate1", "validate"))]
        regions = {k: {"key": k, "label": lbl, "items": {}} for k, lbl in self._LUG_OVERVIEW_REGIONS}
        for leave in self.search(dom).sudo():
            d_from, d_to = leave.request_date_from, leave.request_date_to
            days = leave.number_of_days or 0.0
            if d_from and d_to and (d_from < m_start or d_to > m_end):
                span = (d_to - d_from).days + 1
                inside = (min(d_to, m_end) - max(d_from, m_start)).days + 1
                days = days * inside / span if span > 0 else days
            if days <= 0:
                continue
            key = leave.employee_leave_mien or "VP"
            reg = regions.setdefault(key, {"key": key, "label": key, "items": {}})
            code = leave.lug_type_code or (leave.holiday_status_id.name or "?")
            item = reg["items"].setdefault(code, {"code": code, "name": leave.holiday_status_id.name or code, "days": 0.0})
            item["days"] += days
        out = []
        for reg in regions.values():
            items = sorted(reg["items"].values(), key=lambda i: -i["days"])
            for i in items:
                i["days"] = round(i["days"], 1)
            out.append({
                "key": reg["key"],
                "label": reg["label"],
                "total": round(sum(i["days"] for i in items), 1),
                "items": items,
            })
        return {
            "month": month,
            "month_label": "Tháng %02d/%04d" % (m, y),
            "total": round(sum(r["total"] for r in out), 1),
            "regions": out,
        }

    # ---- Email: CHỈ gửi email cho người tạo đơn khi đơn được duyệt xong / bị từ chối ----
    # Mọi thông báo khác của đơn nghỉ phép (đến lượt duyệt, phân công hoạt động, đổi trạng thái...)
    # không gửi email nữa: user nội bộ vẫn nhận trong hộp thư Odoo (chuông / Thảo luận).
    def _lug_mail_allowed_partner(self, message, msg_vals):
        if len(self) != 1 or self.state not in ("validate", "refuse"):
            return False
        requester = self.sudo().employee_id.user_id.partner_id
        if not requester:
            return False
        vals = msg_vals or {}
        subtype_id = vals.get("subtype_id") or (message.subtype_id.id if message else False)
        if subtype_id != self.env["ir.model.data"]._xmlid_to_res_id("mail.mt_note"):
            return False
        pids = vals.get("partner_ids")
        if pids is None:
            pids = message.partner_ids.ids if message else []
        pids = [p[1] if isinstance(p, (list, tuple)) else p for p in (pids or [])]
        return requester.id if requester.id in pids else False

    def action_refuse(self, reason=False):
        """Sau khi từ chối: gửi 1 thông báo (kèm email) cho người tạo đơn."""
        before = {leave.id: leave.state for leave in self}
        res = super().action_refuse(reason=reason)
        for leave in self:
            if before.get(leave.id) == "refuse" or leave.state != "refuse":
                continue
            partner = leave.sudo().employee_id.user_id.partner_id
            if not partner:
                continue
            body = Markup("Đơn <b>%s</b> của bạn (%s) đã bị <b>từ chối</b> bởi %s.") % (
                leave.holiday_status_id.display_name or "",
                leave.lug_period_display or "",
                self.env.user.display_name,
            )
            reason_text = (reason or "").strip()
            if reason_text:
                body += Markup("<br/>Lý do: %s") % reason_text
            leave.sudo().message_post(body=body, partner_ids=partner.ids, subtype_xmlid="mail.mt_note")
        return res

    def _notify_get_recipients(self, message, msg_vals=False, **kwargs):
        recipients = super()._notify_get_recipients(message, msg_vals=msg_vals, **kwargs)
        allowed = self._lug_mail_allowed_partner(message, msg_vals)
        out = []
        for rdata in recipients:
            if rdata.get("notif") == "email" and rdata.get("id") != allowed:
                if rdata.get("uid") and not rdata.get("share"):
                    rdata["notif"] = "inbox"
                else:
                    continue
            out.append(rdata)
        return out

    # Tất cả đơn nghỉ phép: user Nhóm trưởng / Cửa hàng trưởng chỉ thấy đơn của NT, CHT, Nhân viên CH
    _LUG_STORE_VIEWER_ROLES = ("NT", "CHT")
    _LUG_STORE_VISIBLE_ROLES = ("NT", "CHT", "NVBH")

    @api.model
    def lug_store_scope_domain(self):
        """Domain thêm cho danh sách Tất cả đơn nghỉ phép ([] = không giới hạn):
        - NT / CHT chỉ thấy đơn của NT, CHT, Nhân viên CH;
        - người nhận bàn giao đã trả lời bàn giao (chấp nhận / từ chối) thì đơn đó ẩn khỏi danh sách,
          trừ khi user còn là người duyệt / quản lý của đơn.
        """
        if self.env.su:
            return []
        user = self.env.user
        if user.has_group("base.group_system") or user.has_group("hr_holidays.group_hr_holidays_manager"):
            return []
        domain = []
        Emp = self.env["hr.employee"].sudo().with_context(active_test=False)
        me = user.sudo().employee_id
        if "checklist_role_code" in Emp._fields and me and me.checklist_role_code in self._LUG_STORE_VIEWER_ROLES:
            ids = Emp.search([("checklist_role_code", "in", list(self._LUG_STORE_VISIBLE_ROLES))]).ids
            domain.append(("employee_id", "in", ids))
        if not user.has_group("hr_holidays.group_hr_holidays_user"):
            hide = self._lug_handover_done_ids()
            if hide:
                domain.append(("id", "not in", hide))
        return domain

    # NT / CHT xin nghỉ: chuyển cấp (bàn giao không ai nhận / quá hạn duyệt) dừng ở ASM trên sơ đồ tổ chức
    _LUG_ESCALATION_CAP_TITLE = "asm"

    def _lug_store_escalation_cap_title(self):
        """Chức danh ASM đầu tiên phía trên người xin nghỉ (chỉ khi người xin nghỉ là NT / CHT), không có thì False."""
        self.ensure_one()
        emp = self.employee_id.sudo()
        if not emp or "checklist_role_code" not in emp._fields:
            return False
        if emp.checklist_role_code not in self._LUG_STORE_VIEWER_ROLES:
            return False
        cur, seen = emp, set()
        while cur.parent_id and cur.parent_id.id not in seen:
            seen.add(cur.id)
            cur = cur.parent_id.sudo()
            title = (cur.job_title or "").strip()
            if title.casefold() == self._LUG_ESCALATION_CAP_TITLE and cur.user_id and not cur.user_id.share:
                return title
        return False

    def _handover_max_escalation_job_title(self):
        return self._lug_store_escalation_cap_title() or super()._handover_max_escalation_job_title()

    def _approval_max_escalation_job_title(self):
        return self._lug_store_escalation_cap_title() or super()._approval_max_escalation_job_title()

    def _lug_owner_at_or_above_store_cap(self, owner):
        """NT / CHT: người đang giữ chuyển cấp là ASM hoặc đã ở trên ASM (đơn cũ) → không chuyển tiếp nữa."""
        self.ensure_one()
        if not owner or not self._lug_store_escalation_cap_title():
            return False
        cap_user = self._get_handover_escalation_cap_user_for_max_title()
        if not cap_user:
            return False
        return owner == cap_user or self._user_is_ancestor_manager(owner, cap_user)

    def _approval_is_max_escalation_reached(self):
        if self._lug_owner_at_or_above_store_cap(self.approval_escalation_user_id):
            return True
        return super()._approval_is_max_escalation_reached()

    def _handover_is_max_escalation_reached(self):
        if self._lug_owner_at_or_above_store_cap(self.handover_escalation_user_id):
            return True
        return super()._handover_is_max_escalation_reached()

    @api.model
    def _lug_handover_done_ids(self):
        """Đơn mà user chỉ là người nhận bàn giao và đã trả lời bàn giao xong."""
        uid = self.env.uid
        leaves = self.sudo().with_context(active_test=False).search([
            ("employee_id.user_id", "!=", uid),
            ("handover_acceptance_ids", "any", [("employee_id.user_id", "=", uid), ("state", "in", ("accepted", "refused"))]),
        ])
        out = []
        for leave in leaves:
            if leave.handover_acceptance_ids.filtered(lambda a: a.employee_id.user_id.id == uid and a.state == "pending"):
                continue
            involved = (
                uid in leave.approval_actionable_user_ids.ids
                or uid in leave.responsible_approval_line_ids.mapped("user_id").ids
                or uid in leave.multi_approval_line_ids.mapped("approver_user_id").ids
                or leave.employee_id.leave_manager_id.id == uid
                or leave.employee_id.parent_id.user_id.id == uid
            )
            if not involved:
                out.append(leave.id)
        return out

    @api.model
    def lug_shell_badges(self, month=False):
        """Badge menu trái: số đơn đang chờ mình xác nhận bàn giao (chưa quá hạn)."""
        n = len(self._lug_handover_todo_candidates().filtered("lug_handover_todo"))
        # Quản lý > Tất cả đơn nghỉ phép: số đơn CHỜ DUYỆT (khớp nút "Chờ duyệt") của tháng đang chọn
        approve = self.search_count(
            [("employee_id.company_id", "in", self.env.companies.ids), ("state", "in", ("confirm", "validate1"))]
            + self.lug_store_scope_domain()
            + self._lug_month_domain(month)
        )
        return {"handover": n, "approve": approve}

    @api.model
    def lug_shell_target(self, res_id):
        """Mở 1 đơn từ ngoài khung: chọn mục menu trái phù hợp (xmlid menu)."""
        leave = self.browse(int(res_id)).exists()
        if not leave:
            return False
        uid = self.env.uid
        if leave.sudo().employee_id.user_id.id == uid:
            return "hr_holidays.hr_leave_menu_my"
        if uid in leave.sudo().handover_employee_ids.user_id.ids:
            return "lug_time_off.menu_lug_leave_handover_me"
        return "hr_holidays.menu_open_department_leave_approve"

    @api.model
    def _lug_filter_approve_leaves(self, base_domain, month=False, mien=False, store_query="", emp_query=""):
        """Lọc danh sách Tất cả đơn nghỉ phép theo tháng, miền, cửa hàng, nhân viên (tôn trọng phân quyền user)."""
        domain = list(base_domain or []) + self._lug_month_domain(month)
        if mien:
            domain.append(("employee_leave_mien", "=", mien))
        recs = self.search(domain, order="lug_pending_rank asc, date_from desc")
        stores = set()
        for leave in recs:
            emp = leave.sudo().employee_id
            st_name = (
                (getattr(emp, "store_id", False) and emp.store_id.name)
                or (getattr(emp, "ten_bo_phan", False) or "")
                or (emp.department_id and emp.department_id.name)
                or ""
            ).strip()
            if st_name:
                stores.add(st_name)

        sq = (store_query or "").strip().lower()
        eq = (emp_query or "").strip().lower()
        if sq or eq:
            matched_ids = []
            for leave in recs:
                emp = leave.sudo().employee_id
                if sq:
                    hay_store = " ".join(
                        filter(
                            None,
                            [
                                getattr(emp, "store_id", False) and emp.store_id.name or "",
                                getattr(emp, "ma_bo_phan", False) or "",
                                getattr(emp, "ten_bo_phan", False) or "",
                                emp.department_id and emp.department_id.name or "",
                            ],
                        )
                    ).lower()
                    if sq not in hay_store:
                        continue
                if eq:
                    hay_emp = " ".join(
                        filter(
                            None,
                            [
                                emp.name or "",
                                getattr(emp, "ten_khong_dau", False) or "",
                                getattr(emp, "id_hrm", False) or "",
                                getattr(emp, "ma_nv_ke_toan", False) or "",
                                getattr(emp, "ma_cham_cong", False) or "",
                                emp.barcode or "",
                            ],
                        )
                    ).lower()
                    if eq not in hay_emp:
                        continue
                matched_ids.append(leave.id)
            recs = self.browse(matched_ids)
        return recs, sorted(stores)

    @api.model
    def lug_approve_filter_summary(self, base_domain, month=False, mien=False, store_query="", emp_query=""):
        """Đếm số đơn theo 4 thẻ trạng thái + danh sách cửa hàng + id khớp bộ lọc text."""
        recs, stores = self._lug_filter_approve_leaves(
            base_domain, month=month, mien=mien, store_query=store_query, emp_query=emp_query
        )
        pending = recs.filtered(lambda l: l.state in ("confirm", "validate1"))
        validated = recs.filtered(lambda l: l.state == "validate")
        cancelled = recs.filtered(lambda l: l.state in ("refuse", "cancel"))
        has_text = bool((store_query or "").strip() or (emp_query or "").strip())
        return {
            "counts": {
                "all": len(recs),
                "pending": len(pending),
                "validate": len(validated),
                "cancel": len(cancelled),
            },
            "ids": recs.ids if has_text else None,
            "stores": stores,
        }

    @api.model
    def lug_export_approve_xlsx(
        self, base_domain, month=False, mien=False, store_query="", emp_query="", status_tab="all"
    ):
        """Xuất Excel danh sách đơn nghỉ phép theo đúng bộ lọc đang chọn."""
        # Phân quyền hạng mục Ngày nghỉ: cần quyền "Xuất Excel" ở mục Tất cả đơn nghỉ phép
        self.env["lug.leave.perm.rule"].check_op("hr_holidays.menu_open_department_leave_approve", "export")
        if xlsxwriter is None:
            raise UserError(_("Thiếu thư viện xlsxwriter để xuất Excel."))
        recs, _stores = self._lug_filter_approve_leaves(
            base_domain, month=month, mien=mien, store_query=store_query, emp_query=emp_query
        )
        if status_tab == "pending":
            recs = recs.filtered(lambda l: l.state in ("confirm", "validate1"))
        elif status_tab == "validate":
            recs = recs.filtered(lambda l: l.state == "validate")
        elif status_tab == "cancel":
            recs = recs.filtered(lambda l: l.state in ("refuse", "cancel"))

        buf = io.BytesIO()
        wb = xlsxwriter.Workbook(buf, {"in_memory": True})
        ws = wb.add_worksheet("Don nghi phep")
        head_fmt = wb.add_format({
            "bold": True, "bg_color": "#714B67", "font_color": "#FFFFFF",
            "border": 1, "align": "center", "valign": "vcenter", "text_wrap": True,
        })
        cell_fmt = wb.add_format({"border": 1, "valign": "vcenter", "text_wrap": True})
        center_fmt = wb.add_format({"border": 1, "align": "center", "valign": "vcenter"})

        headers = [
            ("Nhân viên", 24),
            ("Bước duyệt", 18),
            ("Người nhận bàn giao", 24),
            ("Nội dung bàn giao", 28),
            ("Lý do", 26),
            ("Loại phép", 12),
            ("Thời gian nghỉ", 22),
            ("Ngày tạo đơn", 18),
            ("Trạng thái", 16),
        ]
        ws.set_row(0, 26)
        for col, (title, width) in enumerate(headers):
            ws.set_column(col, col, width)
            ws.write(0, col, title, head_fmt)

        for row_idx, leave in enumerate(recs, 1):
            period = (leave.lug_period_display or "").replace("\n", " · ")
            ws.write(row_idx, 0, leave.employee_id.name or "", cell_fmt)
            ws.write(row_idx, 1, (leave.lug_step_display or "").replace("\n", " - "), center_fmt)
            ws.write(row_idx, 2, leave.handover_recipient_display or "", cell_fmt)
            ws.write(row_idx, 3, leave.handover_work_content_display or "", cell_fmt)
            ws.write(row_idx, 4, leave.leave_reason_display or "", cell_fmt)
            ws.write(row_idx, 5, leave.lug_type_code or "", center_fmt)
            ws.write(row_idx, 6, period, cell_fmt)
            ws.write(row_idx, 7, leave.lug_create_display or "", center_fmt)
            ws.write(row_idx, 8, leave.status_display_label or "", center_fmt)

        wb.close()
        suffix = month.replace("-", "_") if month else "tat_ca"
        return {
            "filename": "tat_ca_don_nghi_phep_%s.xlsx" % suffix,
            "content_b64": base64.b64encode(buf.getvalue()).decode("ascii"),
        }
