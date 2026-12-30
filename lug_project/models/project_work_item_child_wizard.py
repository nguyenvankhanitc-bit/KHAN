# -*- coding: utf-8 -*-
"""Thêm mục con cho một hạng mục (nhóm công việc) trong Công việc dự án.

Mục con nhập trong popup, chỉ được tạo khi bấm "Lưu" (bấm "Hủy" thì không lưu gì).
STT tự đánh theo hạng mục (III → 3.1, 3.2 ...), mục con chèn ngay sau mục con cuối của hạng mục.
"""
from odoo import api, fields, models
from odoo.exceptions import UserError

_ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}


def _roman_to_int(text):
    text = (text or "").strip().upper().rstrip(".")
    if not text or any(ch not in _ROMAN for ch in text):
        return 0
    total = 0
    for i, ch in enumerate(text):
        val = _ROMAN[ch]
        nxt = _ROMAN[text[i + 1]] if i + 1 < len(text) else 0
        total += -val if val < nxt else val
    return total


class LugProjectWorkItem(models.Model):
    _inherit = "lug.project.work.item"

    def _lug_ordered_all(self):
        return self.with_context(active_test=False).search([], order="sequence, id")

    def _lug_section_children(self):
        """Các mục con hiện có của hạng mục (các dòng sau hạng mục, tới hạng mục kế tiếp)."""
        self.ensure_one()
        items = self._lug_ordered_all()
        out, inside = self.browse(), False
        for item in items:
            if item == self:
                inside = True
                continue
            if inside:
                if item.is_section:
                    break
                out |= item
        return out

    def _lug_section_number(self):
        self.ensure_one()
        num = _roman_to_int(self.stt)
        if num:
            return num
        if (self.stt or "").strip().isdigit():
            return int(self.stt.strip())
        sections = self._lug_ordered_all().filtered("is_section")
        return (sections.ids.index(self.id) + 1) if self.id in sections.ids else 1

    def action_lug_add_children(self):
        self.ensure_one()
        if not self.is_section:
            raise UserError("Chỉ thêm mục con cho dòng hạng mục (nhóm công việc).")
        return {
            "type": "ir.actions.act_window",
            "name": "Thêm mục con: %s" % self.name,
            "res_model": "lug.project.work.item.child.wizard",
            "view_mode": "form",
            "views": [(self.env.ref("lug_project.view_lug_project_work_item_child_wizard_form").id, "form")],
            "target": "new",
            "context": {"default_section_id": self.id},
        }


class LugProjectWorkItemChildWizard(models.TransientModel):
    _name = "lug.project.work.item.child.wizard"
    _description = "Them muc con cho hang muc"

    section_id = fields.Many2one("lug.project.work.item", string="Hạng mục", required=True, readonly=True)
    section_label = fields.Char(string="Hạng mục", compute="_compute_section_info")
    next_stt = fields.Char(string="STT tiếp theo", compute="_compute_section_info")
    line_ids = fields.One2many("lug.project.work.item.child.line", "wizard_id", string="Mục con")

    @api.depends("section_id")
    def _compute_section_info(self):
        for wiz in self:
            sec = wiz.section_id
            if not sec:
                wiz.section_label = wiz.next_stt = False
                continue
            wiz.section_label = "%s. %s" % (sec.stt, sec.name) if sec.stt else sec.name
            wiz.next_stt = "%s.%s" % (sec._lug_section_number(), len(sec._lug_section_children()) + 1)

    def action_save(self):
        self.ensure_one()
        lines = self.line_ids.filtered(lambda l: (l.name or "").strip())
        if not lines:
            raise UserError("Vui lòng nhập ít nhất một mục con.")
        for line in lines:
            if line.date_start and line.date_end and line.date_end < line.date_start:
                raise UserError("Mục con \"%s\": ngày kết thúc phải sau hoặc bằng ngày bắt đầu." % line.name)
        sec = self.section_id
        Item = self.env["lug.project.work.item"]
        children = sec._lug_section_children()
        anchor = children[-1:] or sec
        num = sec._lug_section_number()
        start = len(children)
        new = Item.browse()
        for i, line in enumerate(lines, 1):
            new |= Item.with_context(lug_defer_project_sync=True).create({
                "stt": "%s.%s" % (num, start + i),
                "name": line.name.strip(),
                "is_section": False,
                "user_ids": [(6, 0, line.user_ids.ids)],
                "date_start": line.date_start,
                "date_end": line.date_end,
                "duration": line.duration,
            })
        # Chèn mục con mới ngay sau anchor rồi đánh lại thứ tự (chỉ ghi dòng thay đổi)
        ordered = [it for it in Item._lug_ordered_all() if it not in new]
        pos = ordered.index(anchor) + 1 if anchor in ordered else len(ordered)
        ordered[pos:pos] = list(new)
        for idx, it in enumerate(ordered, 1):
            if it.sequence != idx * 10:
                it.sequence = idx * 10
        # Thứ tự đã đúng → thêm các mục con mới vào các dự án đang chạy.
        new._lug_sync_to_projects()
        return {"type": "ir.actions.act_window_close"}


class LugProjectWorkItemChildLine(models.TransientModel):
    _name = "lug.project.work.item.child.line"
    _description = "Dong muc con"

    wizard_id = fields.Many2one("lug.project.work.item.child.wizard", required=True, ondelete="cascade")
    name = fields.Char(string="Tiêu đề công việc")
    user_ids = fields.Many2many(
        "res.users",
        "lug_pwi_child_line_user_rel",
        "line_id",
        "user_id",
        string="Người phụ trách",
        domain=[("share", "=", False)],
    )
    date_start = fields.Date(string="Ngày bắt đầu")
    date_end = fields.Date(string="Ngày kết thúc")
    duration = fields.Char(string="Định biên", help="vd: N-7, N, N+1, Mỗi ngày")
