# -*- coding: utf-8 -*-
"""Danh mục Công việc dự án (Cấu hình): STT, tiêu đề, người phụ trách, ngày bắt đầu / kết thúc, thời gian."""

from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError


class LugProjectWorkItem(models.Model):
    _name = "lug.project.work.item"
    _description = "Cong viec du an"
    _order = "sequence, id"
    _rec_name = "name"

    sequence = fields.Integer(string="Thứ tự", default=lambda self: self._default_sequence(), index=True)
    stt = fields.Char(string="STT", help="Theo quy trình, vd: III, 3.1, 3.10")
    is_section = fields.Boolean(string="Là nhóm công việc", help="Dòng tiêu đề nhóm, không phải công việc.")
    name = fields.Char(string="Tiêu đề công việc", required=True)
    user_ids = fields.Many2many(
        "res.users",
        "lug_project_work_item_user_rel",
        "item_id",
        "user_id",
        string="Người phụ trách",
        domain=[("share", "=", False)],
    )
    date_start = fields.Date(string="Ngày bắt đầu")
    date_end = fields.Date(string="Ngày kết thúc")
    duration = fields.Char(
        string="Định biên",
        help="Mốc so với ngày khai trương N, vd: N-7, N, N+1, Mỗi ngày",
    )
    lug_store_accountant = fields.Boolean(
        string="Giao kế toán cửa hàng",
        help="Người phụ trách = Kế toán của cửa hàng gắn với dự án (Nhân viên → Cấu hình → Cửa hàng).",
    )
    lug_intem_duration = fields.Boolean(
        string="Định biên theo in tem",
        help="Định biên lấy từ Cấu hình → Công việc in tem theo Miền của cửa hàng gắn với dự án.",
    )
    active = fields.Boolean(default=True)

    @api.model
    def _default_sequence(self):
        last = self.with_context(active_test=False).search([], order="sequence desc", limit=1)
        return (last.sequence or 0) + 10

    @api.model
    def _lug_is_roman_stt(self, stt):
        """STT dạng số La Mã (I, II, IV, IX...) = dòng hạng mục (nhóm công việc)."""
        text = (stt or "").strip().upper()
        return bool(text) and all(ch in "IVXLCDM" for ch in text)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            # Bấm «Mới» rồi nhập STT là số La Mã → tự thành hạng mục (giống I, II, ... VIII).
            if "is_section" not in vals and self._lug_is_roman_stt(vals.get("stt")):
                vals["is_section"] = True
        records = super().create(vals_list)
        if not self.env.context.get("lug_defer_project_sync"):
            records._lug_sync_to_projects()
        return records

    def write(self, vals):
        if "stt" in vals and "is_section" not in vals and self._lug_is_roman_stt(vals.get("stt")):
            vals = dict(vals, is_section=True)
        became_section = self.browse()
        if vals.get("is_section"):
            became_section = self.filtered(lambda rec: not rec.is_section)
        res = super().write(vals)
        if became_section and not self.env.context.get("lug_defer_project_sync"):
            # Đổi thành hạng mục → thêm giai đoạn tương ứng vào các dự án đang chạy.
            became_section._lug_sync_to_projects()
        return res

    # ---- Kéo thả mục con sang hạng mục khác: đánh lại STT + cập nhật dự án đang chạy ----
    @api.model
    def _lug_layout(self):
        """Thứ tự hiện tại: (danh sách mục, {mục con: hạng mục}, {mục con: mục con đứng trước})."""
        ordered = self.sudo().search([])  # theo sequence, id
        section_of, prev_of = {}, {}
        section, last = False, False
        for item in ordered:
            if item.is_section:
                section, last = item.id, False
                continue
            section_of[item.id] = section
            prev_of[item.id] = last
            last = item.id
        return ordered, section_of, prev_of

    @api.model
    def _lug_roman(self, number):
        out = ""
        for value, char in ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"),
                            (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
            while number >= value:
                out += char
                number -= value
        return out

    @api.model
    def _lug_renumber_stt(self, ordered=None):
        """Hạng mục: I, II, III...; mục con: <số hạng mục>.1, .2... (mục đứng trước hạng mục đầu tiên giữ nguyên)."""
        if ordered is None:
            ordered = self.sudo().search([])
        sec_no = child_no = 0
        for item in ordered:
            if item.is_section:
                sec_no += 1
                child_no = 0
                want = self._lug_roman(sec_no)
            elif sec_no:
                child_no += 1
                want = "%s.%s" % (sec_no, child_no)
            else:
                continue
            if (item.stt or "").strip() != want:
                item.with_context(lug_defer_project_sync=True).write({"stt": want})

    @api.model
    def _lug_dragged_id(self, old_ids, new_ids, sections):
        """Dòng vừa được kéo = dòng mà bỏ nó ra thì thứ tự cũ và mới giống nhau (ưu tiên mục con)."""
        if old_ids == new_ids:
            return False
        candidates = [i for i in old_ids if i not in sections] + [i for i in old_ids if i in sections]
        for rid in candidates:
            if [i for i in old_ids if i != rid] == [i for i in new_ids if i != rid]:
                return rid
        return False

    def web_resequence(self, specification, field_name="sequence", offset=0):
        if field_name != "sequence":
            return super().web_resequence(specification, field_name=field_name, offset=offset)
        before, sec_old, prev_old = self._lug_layout()
        super().web_resequence(specification, field_name=field_name, offset=offset)
        after, sec_new, prev_new = self._lug_layout()
        sections = set(after.filtered("is_section").ids)
        dragged = self._lug_dragged_id(before.ids, after.ids, sections)
        if dragged and dragged in sections:
            raise UserError("Chỉ kéo thả mục con vào hạng mục. Hạng mục (STT số La Mã) không kéo được.")
        self._lug_renumber_stt(after)
        changed = self.browse([
            rid for rid in sec_new
            if sec_old.get(rid) != sec_new.get(rid) or prev_old.get(rid) != prev_new.get(rid)
        ])
        if changed:
            changed._lug_move_in_projects(sec_old, sec_new, prev_new)
        return self.web_read(specification)

    def _lug_move_in_projects(self, sec_old, sec_new, prev_new):
        """Dự án đang chạy: chuyển công việc của mục con sang giai đoạn cùng tên hạng mục mới,
        đặt ngay sau công việc của mục con đứng trước. Không tạo / xóa công việc. Trả về số việc đã chuyển."""
        from .project_stage_task import _lug_plain

        Item = self.sudo()
        moved = 0
        for project in self._lug_sync_target_projects():
            lines = project.stage_line_ids

            def line_for(section_id, lines=lines):
                if not section_id:
                    return lines.browse()
                key = _lug_plain(Item.browse(section_id).name)
                return lines.filtered(lambda line: _lug_plain(line.name) == key)[:1]

            for item in self.sorted(lambda rec: (rec.sequence, rec.id)):
                key = _lug_plain(item.name)
                new_line = line_for(sec_new.get(item.id))
                if not key or not new_line:
                    continue
                old_line = line_for(sec_old.get(item.id))
                match = lambda task: _lug_plain(task.name) == key
                task = old_line.task_ids.filtered(match)[:1] or new_line.task_ids.filtered(match)[:1]
                if not task:
                    continue
                others = new_line.task_ids - task
                sib = prev_new.get(item.id)
                sib_key = _lug_plain(Item.browse(sib).name) if sib else ""
                anchor = others.filtered(lambda t: sib_key and _lug_plain(t.name) == sib_key)[:1]
                if anchor:
                    seq = (anchor.sequence or 0) + 1
                    for other in others.filtered(lambda t: (t.sequence or 0) >= seq):
                        other.with_context(lug_sync_lock=True).write({"sequence": (other.sequence or 0) + 10})
                elif not sib:
                    seq = min(others.mapped("sequence") or [10]) - 1
                else:
                    seq = max(others.mapped("sequence") or [0]) + 10
                vals = {"sequence": seq}
                if task.stage_id != new_line:
                    vals["stage_id"] = new_line.id
                    moved += 1
                task.with_context(lug_sync_lock=True).write(vals)
        return moved

    @api.model
    def _lug_sync_target_projects(self):
        """Dự án đang chạy (chưa Hoàn thành / Hủy) của loại tự điền mẫu, đã có giai đoạn."""
        return self.env["project.project"].sudo().search([
            ("lug_type_id.auto_fill_tasks", "=", True),
            ("lug_workflow_state", "not in", ("done", "cancel", "closed")),
            ("stage_line_ids", "!=", False),
        ])

    def _lug_sync_to_projects(self):
        """Thêm hạng mục / mục con mới của mẫu vào các dự án đang chạy.

        - Hạng mục mới → thêm giai đoạn (đặt sau giai đoạn của hạng mục đứng trước).
        - Mục con mới → thêm công việc vào giai đoạn cùng tên hạng mục (Chưa bắt đầu).
        Không sửa / xóa gì đang có; bỏ qua nếu dự án đã có giai đoạn / công việc cùng tên.
        Trả về số giai đoạn + công việc đã thêm.
        """
        from .project_stage_task import _lug_plain

        new = self.filtered(lambda rec: rec.active and (rec.name or "").strip())
        if not new:
            return 0
        projects = self._lug_sync_target_projects()
        if not projects:
            return 0
        ordered = self.sudo().search([])  # theo sequence, id
        section_of, prev_section, prev_sibling = {}, {}, {}
        section, last_section, last_item = None, None, None
        for item in ordered:
            if item.is_section:
                prev_section[item.id] = last_section
                section, last_section, last_item = item, item, None
                continue
            section_of[item.id] = section
            prev_sibling[item.id] = last_item
            last_item = item

        Line = self.env["project.stage.line"].sudo()
        Task = self.env["project.stage.task"].sudo().with_context(lug_template_fill=True)
        today = fields.Date.context_today(self)
        added = 0
        sections = new.filtered("is_section").sorted(lambda r: (r.sequence, r.id))
        tasks = (new - sections).sorted(lambda r: (r.sequence, r.id))
        for project in projects:
            lines = project.stage_line_ids.sorted(lambda r: (r.sequence or 0, r.id or 0))

            def find_line(sec, lines=lines):
                if not sec:
                    return lines[:1]
                key = _lug_plain(sec.name)
                return lines.filtered(lambda l: _lug_plain(l.name) == key)[:1]

            for sec in sections:
                if find_line(sec):
                    continue
                prev = prev_section.get(sec.id)
                before = find_line(prev) if prev else Line
                if not prev:
                    # Hạng mục mới đứng đầu danh sách → giai đoạn đầu tiên.
                    seq = min(lines.mapped("sequence") or [10]) - 1
                elif before:
                    seq = (before.sequence or 0) + 1
                    later = lines.filtered(lambda l: (l.sequence or 0) >= seq)
                    if later:
                        # Dời các giai đoạn phía sau để giai đoạn mới nằm đúng vị trí.
                        for line in later:
                            line.sequence = (line.sequence or 0) + 10
                else:
                    seq = max(lines.mapped("sequence") or [0]) + 10
                new_line = Line.create({"project_id": project.id, "name": sec.name, "sequence": seq})
                lines = (lines | new_line).sorted(lambda r: (r.sequence or 0, r.id or 0))
                added += 1
            for item in tasks:
                line = find_line(section_of.get(item.id))
                if not line:
                    continue
                key = _lug_plain(item.name)
                if line.task_ids.filtered(lambda t: _lug_plain(t.name) == key):
                    continue
                tpl = item._lug_template_task()
                self._lug_apply_store_rules([{"tasks": [tpl]}], project.lug_store_id)
                sib = prev_sibling.get(item.id)
                anchor = line.task_ids.filtered(lambda t: sib and _lug_plain(t.name) == _lug_plain(sib.name))[:1]
                if anchor:
                    seq = (anchor.sequence or 0) + 1
                    for t in line.task_ids.filtered(lambda t: (t.sequence or 0) >= seq):
                        t.with_context(lug_sync_lock=True).sequence = (t.sequence or 0) + 10
                elif sib is None:
                    seq = min(line.task_ids.mapped("sequence") or [10]) - 1
                else:
                    seq = max(line.task_ids.mapped("sequence") or [0]) + 10
                if tpl["users"] and project.lug_pic_pool_ids:
                    project.with_context(lug_sync_lock=True).write(
                        {"lug_pic_pool_ids": [(4, user.id) for user in tpl["users"]]}
                    )
                Task.create({
                    "stage_id": line.id,
                    "sequence": seq,
                    "name": tpl["name"],
                    "user_ids": [(6, 0, tpl["users"].ids)],
                    "execution_date": tpl["execution_date"] or today,
                    "deadline": tpl["deadline"] or project.lug_deadline or project.date,
                    "notes": tpl["notes"],
                    "lug_duration": tpl.get("duration") or (False if tpl["deadline"] else "N"),
                    "lug_store_accountant": bool(tpl.get("store_accountant")),
                    "lug_intem_duration": bool(tpl.get("intem_duration")),
                    "state": "draft",
                })
                added += 1
        return added

    @api.constrains("date_start", "date_end")
    def _check_dates(self):
        for rec in self:
            if rec.date_start and rec.date_end and rec.date_end < rec.date_start:
                raise ValidationError("Ngày kết thúc phải sau hoặc bằng ngày bắt đầu.")

    def _lug_template_task(self):
        self.ensure_one()
        return {
            "name": self.name,
            "users": self.user_ids,
            "execution_date": self.date_start,
            "deadline": self.date_end,
            "notes": ("Thời gian: %s" % self.duration) if self.duration else False,
            "duration": self.duration or False,
            "store_accountant": self.lug_store_accountant,
            "intem_duration": self.lug_intem_duration,
        }

    @api.model
    def _lug_template_stages(self, project_type):
        """Giai đoạn mẫu của loại dự án: mỗi nhóm công việc là một giai đoạn.

        Nhóm có người phụ trách nhưng không có công việc con thì chính nhóm đó là một công việc.
        """
        if not project_type or not project_type.auto_fill_tasks:
            return []
        stages = []
        section = None
        for item in self.sudo().search([]):
            if item.is_section:
                section = item
                stages.append({"section": item, "name": item.name, "tasks": []})
                continue
            if section is None and not stages:
                stages.append({"section": None, "name": False, "tasks": []})
            stages[-1]["tasks"].append(item._lug_template_task())
        for stage in stages:
            section = stage.pop("section")
            if section and section.user_ids and not stage["tasks"]:
                stage["tasks"].append(section._lug_template_task())
        return stages

    @api.model
    def _lug_apply_store_rules(self, stages, store):
        """Theo cửa hàng: "KT cửa hàng" → người phụ trách = kế toán; "Theo in tem" → Định biên theo miền."""
        if not store:
            return stages
        accountants = store.accountant_ids.mapped("user_id").filtered(lambda user: user and not user.share)
        Intem = self.env["lug.intem.work.item"]
        for stage in stages:
            for task in stage["tasks"]:
                if task.get("store_accountant") and accountants:
                    task["users"] = task["users"] | accountants
                if task.get("intem_duration"):
                    row = Intem._lug_row_for(store.mien, task.get("name"))
                    duration = (row.duration or "").strip()
                    if duration:
                        task["duration"] = duration
                        task["deadline"] = False
                    # Người phụ trách theo miền (bảng Công việc in tem).
                    if row.user_ids:
                        task["users"] = row.user_ids
        return stages

    @api.model
    def _lug_preview_deadline(self, task, date_start, date_end):
        """Deadline xem trước: Ngày kết thúc mẫu, không thì theo mốc Thời gian (mặc định N = Ngày bắt đầu dự án)."""
        if task["deadline"]:
            return task["deadline"]
        Task = self.env["project.stage.task"]
        match = Task._LUG_DURATION_RE.match(task.get("duration") or "N")
        if not match:
            return False
        base = date_end if match.group(1) else date_start
        if not base:
            return False
        days = int(match.group(3) or 0)
        return base + timedelta(days=-days if match.group(2) == "-" else days)

    @api.model
    def _lug_preview_timeleft(self, deadline):
        if not deadline:
            return False
        delta = (deadline - fields.Date.context_today(self)).days
        return ("%s ngày" % delta) if delta >= 0 else ("Trễ %s ngày" % abs(delta))

    @api.model
    def get_lug_template_stages(self, type_id, date_start=False, date_end=False, store_id=False):
        """Xem trước giai đoạn mẫu trên form Nhập dự án, trước khi dự án được lưu."""
        project_type = self.env["lug.project.type"].browse(type_id or []).exists()
        date_start = fields.Date.to_date(date_start) if date_start else False
        date_end = fields.Date.to_date(date_end) if date_end else False
        today = fields.Date.context_today(self)
        stages = self._lug_template_stages(project_type)
        store = self.env["hr.store"].sudo().browse(store_id or []).exists()
        self._lug_apply_store_rules(stages, store)
        for stage in stages:
            for task in stage["tasks"]:
                task["_deadline"] = self._lug_preview_deadline(task, date_start, date_end)
        return [
            {
                "name": stage["name"] or "",
                "tasks": [
                    {
                        "id": "tpl-%s-%s" % (stage_no, task_no),
                        "stt": "%s.%s" % (stage_no, task_no),
                        "name": task["name"],
                        "user_display": ", ".join(task["users"].mapped("name"))
                        or ("Kế toán cửa hàng" if task.get("store_accountant") else ""),
                        "execution_date": fields.Date.to_string(task["execution_date"] or today),
                        "deadline": fields.Date.to_string(task["_deadline"]) or False,
                        "deadline_hint": False if task["_deadline"] else (task.get("duration") or "N"),
                        "timeleft": self._lug_preview_timeleft(task["_deadline"]),
                        "state": "draft",
                        "notes": task["notes"],
                        "cost": 0,
                    }
                    for task_no, task in enumerate(stage["tasks"], 1)
                ],
            }
            for stage_no, stage in enumerate(stages, 1)
        ]
