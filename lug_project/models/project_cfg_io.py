# -*- coding: utf-8 -*-
"""Nhập / Xuất Excel cho Cấu hình → Công việc dự án Event và Công việc in tem.

Quy trình nhập 2 bước: kiểm tra file (xem trước từng dòng: thêm mới / cập nhật / không đổi / lỗi)
→ bấm Nhập. Dòng lỗi được bỏ qua, các dòng hợp lệ ghi trong cùng một giao dịch.
Khớp dòng có sẵn: ưu tiên cột "Mã (ID)" (có trong file xuất), không có thì theo STT + Tiêu đề (+ Miền).
"""

import base64
import io
import re
import unicodedata
from datetime import date, datetime

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

MODES = ("upsert", "create", "replace")

SPECS = {
    "lug.project.work.item": {
        "code": "cfg_work_item",
        "title": "Công việc dự án Event",
        "file": "cong_viec_du_an",
        "cols": [
            ("stt", "STT", 10),
            ("kind", "Loại dòng", 14),
            ("name", "Tiêu đề công việc", 60),
            ("users", "Người phụ trách", 36),
            ("duration", "Định biên", 14),
            ("date_start", "Ngày bắt đầu", 14),
            ("date_end", "Ngày kết thúc", 14),
            ("store_acc", "KT cửa hàng", 13),
            ("intem", "Theo in tem", 13),
            ("id", "Mã (ID)", 10),
        ],
        "required": ("name",),
        "guide": [
            ("STT", "Theo quy trình, vd: I, II, 3.1, 3.10. Có thể để trống."),
            ("Loại dòng", "«Nhóm» = dòng tiêu đề nhóm công việc; «Công việc» (hoặc để trống) = công việc."),
            ("Tiêu đề công việc", "Bắt buộc."),
            ("Người phụ trách", "Tên hiển thị, tên đăng nhập hoặc email của user; nhiều người cách nhau dấu phẩy."),
            ("Định biên", "Mốc so với ngày khai trương N, vd: N-7, N, N+1, Mỗi ngày."),
            ("Ngày bắt đầu / kết thúc", "Định dạng ngày Excel hoặc dd/mm/yyyy."),
            ("KT cửa hàng", "«Có» = giao Kế toán của cửa hàng gắn với dự án; để trống / «Không» = tắt."),
            ("Theo in tem", "«Có» = định biên lấy theo Công việc in tem theo Miền của cửa hàng."),
            ("Mã (ID)", "Mã dòng trong hệ thống (có sẵn khi Xuất Excel). KHÔNG sửa; dòng mới để trống."),
            ("Thứ tự", "Thứ tự dòng trong file là thứ tự hiển thị (nhóm đứng trước các công việc của nhóm)."),
        ],
    },
    "lug.intem.work.item": {
        "code": "cfg_intem",
        "title": "Công việc in tem",
        "file": "cong_viec_in_tem",
        "cols": [
            ("stt", "STT", 8),
            ("name", "Tiêu đề công việc", 56),
            ("mien", "Miền", 18),
            ("duration", "Định biên", 14),
            ("users", "Người phụ trách", 36),
            ("id", "Mã (ID)", 10),
        ],
        "required": ("name",),
        "guide": [
            ("STT", "Số nguyên. Để trống thì hệ thống tự đánh số tiếp theo."),
            ("Tiêu đề công việc", "Bắt buộc."),
            ("Miền", "Vd: Miền Bắc, Miền Nam, Miền Trung (dùng để lấy định biên theo cửa hàng)."),
            ("Định biên", "Mốc thời gian, vd: N-7, N, N+1, Mỗi ngày."),
            ("Người phụ trách", "Tên hiển thị, tên đăng nhập hoặc email của user; nhiều người cách nhau dấu phẩy."),
            ("Mã (ID)", "Mã dòng trong hệ thống (có sẵn khi Xuất Excel). KHÔNG sửa; dòng mới để trống."),
        ],
    },
}

FIELD_LABELS = {
    "stt": "STT", "is_section": "Loại dòng", "name": "Tiêu đề", "user_ids": "Người phụ trách",
    "duration": "Định biên", "date_start": "Ngày bắt đầu", "date_end": "Ngày kết thúc",
    "lug_store_accountant": "KT cửa hàng", "lug_intem_duration": "Theo in tem", "mien": "Miền",
    "active": "Khôi phục",
}


def _fold(text):
    """Chuẩn hoá để so khớp: bỏ dấu, chữ thường, gộp khoảng trắng."""
    text = unicodedata.normalize("NFD", str(text or "")).replace("đ", "d").replace("Đ", "D")
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return " ".join(text.replace("*", " ").split()).casefold()


def _text(val):
    if val is None:
        return ""
    if isinstance(val, float) and val.is_integer():
        val = int(val)
    if isinstance(val, datetime):
        val = val.date()
    if isinstance(val, date):
        return val.strftime("%d/%m/%Y")
    return " ".join(str(val).split())


class LugProjectCfgIo(models.AbstractModel):
    _name = "lug.project.cfg.io"
    _description = "Nhap xuat Excel cau hinh du an"

    # ------------------------------------------------------------------ quyền
    @api.model
    def _spec(self, model):
        spec = SPECS.get(model)
        if not spec:
            raise UserError("Danh mục không hỗ trợ nhập / xuất Excel.")
        return spec

    @api.model
    def _right(self, code, op):
        """op: create / write / unlink / export — theo ma trận phân quyền (hoặc phân quyền cũ nhóm Cấu hình)."""
        perm = self.env["lug.project.app.perm"]
        if self.env.su or perm._is_full():
            return True
        menus = self.env["lug.project.perm.rule"]._menu_rights()
        if menus is not None:
            return bool((menus.get(code) or {}).get(op))
        legacy = {"create": "others", "write": "write", "unlink": "unlink", "export": "export"}[op]
        return bool(perm.get_map().get("config", {}).get(legacy))

    @api.model
    def get_io_rights(self, model):
        spec = SPECS.get(model)
        if not spec:
            return {"enabled": False}
        code = spec["code"]
        return {
            "enabled": True,
            "title": spec["title"],
            "export": self._right(code, "export"),
            "create": self._right(code, "create"),
            "write": self._right(code, "write"),
            "unlink": self._right(code, "unlink"),
        }

    # ------------------------------------------------------------------ xuất
    @api.model
    def export_cfg_xlsx(self, model, template=False):
        spec = self._spec(model)
        if not self._right(spec["code"], "export"):
            raise AccessError("Bạn không có quyền xuất Excel «%s»." % spec["title"])
        import xlsxwriter

        buf = io.BytesIO()
        wb = xlsxwriter.Workbook(buf, {"in_memory": True})
        head = wb.add_format({"bold": True, "font_color": "#FFFFFF", "bg_color": "#5B21B6",
                              "border": 1, "border_color": "#C4B5FD", "align": "center", "valign": "vcenter",
                              "text_wrap": True})
        cell = wb.add_format({"border": 1, "border_color": "#E5E7EB", "valign": "top", "text_wrap": True})
        sect = wb.add_format({"border": 1, "border_color": "#E5E7EB", "bold": True, "bg_color": "#EDE9FE",
                              "font_color": "#4C1D95", "valign": "top", "text_wrap": True})
        datef = wb.add_format({"border": 1, "border_color": "#E5E7EB", "valign": "top", "num_format": "dd/mm/yyyy"})
        sdate = wb.add_format({"border": 1, "border_color": "#E5E7EB", "bold": True, "bg_color": "#EDE9FE",
                               "num_format": "dd/mm/yyyy"})
        idf = wb.add_format({"border": 1, "border_color": "#E5E7EB", "font_color": "#9CA3AF", "valign": "top"})

        ws = wb.add_worksheet("Dữ liệu")
        cols = spec["cols"]
        for c, (key, label, width) in enumerate(cols):
            ws.set_column(c, c, width)
            ws.write(0, c, label + (" *" if key in spec["required"] else ""), head)
        ws.set_row(0, 30)
        ws.freeze_panes(1, 0)

        records = self.env[model].browse() if template else self.env[model].sudo().search([])
        for r, rec in enumerate(records, start=1):
            vals = self._export_values(model, rec)
            is_sect = bool(vals.get("kind") == "Nhóm")
            for c, (key, _label, _w) in enumerate(cols):
                val = vals.get(key)
                if key in ("date_start", "date_end") and val:
                    ws.write_datetime(r, c, datetime.combine(val, datetime.min.time()), sdate if is_sect else datef)
                elif key == "id":
                    ws.write_number(r, c, val, idf)
                else:
                    ws.write(r, c, val if val not in (None, False) else "", sect if is_sect else cell)
        if records:
            ws.autofilter(0, 0, len(records), len(cols) - 1)
        if "kind" in dict((k, 1) for k, _l, _w in cols):
            kc = [k for k, _l, _w in cols].index("kind")
            ws.data_validation(1, kc, 2000, kc, {"validate": "list", "source": ["Nhóm", "Công việc"]})
        for key in ("store_acc", "intem"):
            keys = [k for k, _l, _w in cols]
            if key in keys:
                ci = keys.index(key)
                ws.data_validation(1, ci, 2000, ci, {"validate": "list", "source": ["Có", "Không"]})

        gs = wb.add_worksheet("Hướng dẫn")
        gs.set_column(0, 0, 26)
        gs.set_column(1, 1, 100)
        title = wb.add_format({"bold": True, "font_size": 14, "font_color": "#4C1D95"})
        gs.write(0, 0, "Hướng dẫn nhập %s" % spec["title"], title)
        gs.write(1, 0, "Nhập dữ liệu ở sheet «Dữ liệu», giữ nguyên dòng tiêu đề. Cột có dấu * là bắt buộc.")
        gs.write(3, 0, "Cột", head)
        gs.write(3, 1, "Cách nhập", head)
        for i, (label, desc) in enumerate(spec["guide"], start=4):
            gs.write(i, 0, label, cell)
            gs.write(i, 1, desc, cell)
        wb.close()
        stamp = fields.Date.context_today(self).strftime("%Y%m%d")
        name = "%s_%s.xlsx" % (spec["file"] + ("_mau" if template else ""), stamp)
        return {"filename": name, "file_base64": base64.b64encode(buf.getvalue()).decode()}

    @api.model
    def _export_values(self, model, rec):
        users = ", ".join(rec.user_ids.mapped("name"))
        if model == "lug.project.work.item":
            return {
                "id": rec.id, "stt": rec.stt or "", "kind": "Nhóm" if rec.is_section else "Công việc",
                "name": rec.name, "users": users, "duration": rec.duration or "",
                "date_start": rec.date_start, "date_end": rec.date_end,
                "store_acc": "Có" if rec.lug_store_accountant else "",
                "intem": "Có" if rec.lug_intem_duration else "",
            }
        return {"id": rec.id, "stt": rec.stt, "name": rec.name, "mien": rec.mien or "",
                "duration": rec.duration or "", "users": users}

    # ------------------------------------------------------------------ đọc file
    @api.model
    def _read_rows(self, spec, file_base64):
        try:
            from openpyxl import load_workbook

            raw = base64.b64decode((file_base64 or "").split(",")[-1])
            wb = load_workbook(io.BytesIO(raw), data_only=True, read_only=True)
        except Exception:
            raise UserError("Không đọc được file. Vui lòng chọn file Excel .xlsx (có thể tải file mẫu để nhập).")
        ws = wb["Dữ liệu"] if "Dữ liệu" in wb.sheetnames else wb.worksheets[0]
        alias = {_fold(label): key for key, label, _w in spec["cols"]}
        alias.update({"ma": "id", "id": "id", "ma id": "id", "tieu de": "name", "ten cong viec": "name",
                      "nguoi phu trach": "users", "ke toan cua hang": "store_acc", "dinh bien theo in tem": "intem",
                      "loai": "kind", "mien": "mien"})
        head_idx, colmap = None, {}
        all_rows = list(ws.iter_rows(values_only=True))
        for i, row in enumerate(all_rows[:15]):
            found = {}
            for c, val in enumerate(row or ()):
                key = alias.get(_fold(val))
                if key and key not in found.values():
                    found[c] = key
            if "name" in found.values():
                head_idx, colmap = i, found
                break
        if head_idx is None:
            raise UserError("Không tìm thấy dòng tiêu đề có cột «Tiêu đề công việc». Hãy dùng file mẫu.")
        rows = []
        for i, row in enumerate(all_rows[head_idx + 1:], start=head_idx + 2):
            vals = {key: (row[c] if c < len(row) else None) for c, key in colmap.items()}
            if all(_text(v) == "" for v in vals.values()):
                continue
            rows.append((i, vals))
        if not rows:
            raise UserError("File không có dòng dữ liệu nào.")
        if len(rows) > 3000:
            raise UserError("File quá lớn (tối đa 3000 dòng).")
        return rows, set(colmap.values())

    @api.model
    def _user_index(self):
        users = self.env["res.users"].sudo().search([("share", "=", False)])
        index = {}
        for u in users:
            for key in {_fold(u.name), _fold(u.login), _fold(u.email)}:
                if key:
                    index.setdefault(key, set()).add(u.id)
        return index

    @api.model
    def _parse_users(self, raw, index, msgs):
        ids = []
        for part in re.split(r"[,;\n]+", _text(raw) if not isinstance(raw, str) else raw):
            key = _fold(part)
            if not key:
                continue
            hit = index.get(key)
            if not hit:
                msgs.append("Không tìm thấy người phụ trách «%s»." % part.strip())
            elif len(hit) > 1:
                msgs.append("Có nhiều user tên «%s» — hãy ghi tên đăng nhập hoặc email." % part.strip())
            else:
                ids.append(next(iter(hit)))
        return list(dict.fromkeys(ids))

    @staticmethod
    def _parse_date(raw, label, msgs):
        if raw in (None, ""):
            return False
        if isinstance(raw, datetime):
            return raw.date()
        if isinstance(raw, date):
            return raw
        text = _text(raw)
        for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%y"):
            try:
                return datetime.strptime(text, fmt).date()
            except ValueError:
                continue
        msgs.append("%s «%s» không đúng định dạng ngày (dd/mm/yyyy)." % (label, text))
        return False

    @staticmethod
    def _parse_bool(raw):
        return _fold(_text(raw)) in ("co", "x", "1", "true", "yes", "y", "bat", "on", "v")

    # ------------------------------------------------------------------ phân tích
    @api.model
    def _analyse(self, model, file_base64, mode):
        spec = self._spec(model)
        if mode not in MODES:
            mode = "upsert"
        rows, present = self._read_rows(spec, file_base64)
        Model = self.env[model].sudo().with_context(active_test=False)
        existing = Model.search([])
        by_id = {r.id: r for r in existing}
        is_work = model == "lug.project.work.item"

        def key_of(stt, name, mien=""):
            return (_fold(stt), _fold(name)) if is_work else (_fold(stt), _fold(mien), _fold(name))

        by_key = {}
        for r in existing.sorted(lambda x: (not x.active, x.id)):
            k = key_of(r.stt, r.name, getattr(r, "mien", ""))
            by_key.setdefault(k, r)

        uindex = self._user_index()
        seen_keys, seen_ids, out = set(), set(), []
        for line, raw in rows:
            msgs = []
            notes = []
            name = _text(raw.get("name"))
            vals = {}
            if not name:
                msgs.append("Thiếu Tiêu đề công việc.")
            vals["name"] = name
            if is_work:
                vals["stt"] = _text(raw.get("stt")) or False
                kind = _fold(_text(raw.get("kind")))
                vals["is_section"] = kind in ("nhom", "nhom cong viec", "section", "hang muc", "tieu de", "group")
                if "users" in present:
                    vals["user_ids"] = self._parse_users(raw.get("users"), uindex, msgs)
                if "duration" in present:
                    vals["duration"] = _text(raw.get("duration")) or False
                if "date_start" in present:
                    vals["date_start"] = self._parse_date(raw.get("date_start"), "Ngày bắt đầu", msgs)
                if "date_end" in present:
                    vals["date_end"] = self._parse_date(raw.get("date_end"), "Ngày kết thúc", msgs)
                if vals.get("date_start") and vals.get("date_end") and vals["date_end"] < vals["date_start"]:
                    msgs.append("Ngày kết thúc phải sau hoặc bằng ngày bắt đầu.")
                if "store_acc" in present:
                    vals["lug_store_accountant"] = self._parse_bool(raw.get("store_acc"))
                if "intem" in present:
                    vals["lug_intem_duration"] = self._parse_bool(raw.get("intem"))
            else:
                stt_raw = raw.get("stt")
                if _text(stt_raw) == "":
                    vals["stt"] = False
                else:
                    try:
                        num = float(str(stt_raw).replace(",", "."))
                        if not num.is_integer():
                            raise ValueError
                        vals["stt"] = int(num)
                    except ValueError:
                        msgs.append("STT «%s» phải là số nguyên." % _text(stt_raw))
                        vals["stt"] = False
                if "mien" in present:
                    vals["mien"] = _text(raw.get("mien")) or False
                if "duration" in present:
                    vals["duration"] = _text(raw.get("duration")) or False
                if "users" in present:
                    vals["user_ids"] = self._parse_users(raw.get("users"), uindex, msgs)

            # Mã (ID) chỉ là gợi ý: file xuất từ hệ thống khác (vd local → production) có mã không tồn tại ở đây
            # → khớp tiếp theo STT + Tiêu đề (+ Miền); không khớp thì là dòng mới.
            rec = None
            rid = _text(raw.get("id"))
            if rid:
                try:
                    rec = by_id.get(int(float(rid)))
                except ValueError:
                    rec = None
                if rec and name and _fold(rec.name) != _fold(name) and _fold(rec.stt) != _fold(vals.get("stt") or ""):
                    rec = None  # mã trùng tình cờ với một dòng khác hẳn → không dùng
                if not rec:
                    notes.append("Mã (ID) %s không có trên hệ thống này — khớp theo STT + Tiêu đề." % rid)
            if rec is None and name:
                rec = by_key.get(key_of(vals.get("stt") or "", name, vals.get("mien") or ""))
            k = key_of(vals.get("stt") or "", name, vals.get("mien") or "")
            if rec and rec.id in seen_ids or (not rec and name and k in seen_keys):
                msgs.append("Trùng với một dòng phía trên trong file.")
            if rec:
                seen_ids.add(rec.id)
            seen_keys.add(k)

            changes = []
            if msgs:
                action = "error"
            elif rec:
                for f, v in vals.items():
                    cur = rec[f]
                    if f == "user_ids":
                        same = set(cur.ids) == set(v)
                    elif f == "stt" and not is_work:
                        same = (v is False) or cur == v
                    else:
                        same = (cur or False) == (v or False)
                    if not same:
                        changes.append(f)
                if not rec.active:
                    changes.append("active")
                if mode == "create":
                    action = "skip"
                else:
                    action = "update" if changes else "same"
            else:
                action = "create"
            out.append({
                "line": line, "action": action, "msgs": msgs, "notes": notes, "vals": vals,
                "rec_id": rec.id if rec else False, "changes": changes,
                "name": name, "stt": _text(vals.get("stt")) if vals.get("stt") is not False else "",
                "is_section": bool(vals.get("is_section")), "mien": vals.get("mien") or "",
            })

        archive = self.env[model]
        if mode == "replace":
            keep = {r["rec_id"] for r in out if r["rec_id"]}
            archive = existing.filtered(lambda r: r.active and r.id not in keep)
        return spec, out, archive

    @api.model
    def _check_rights(self, spec, out, archive, apply=False):
        code = spec["code"]
        need = set()
        if any(r["action"] == "create" for r in out):
            need.add("create")
        if any(r["action"] == "update" for r in out):
            need.add("write")
        if archive:
            need.add("unlink")
        if not apply and not (self._right(code, "create") or self._right(code, "write")):
            raise AccessError("Bạn không có quyền thêm / sửa «%s»." % spec["title"])
        miss = [op for op in need if not self._right(code, op)]
        labels = {"create": "thêm mới", "write": "chỉnh sửa", "unlink": "xoá (lưu trữ)"}
        return [labels[op] for op in sorted(miss)]

    @api.model
    def preview_cfg_import(self, model, file_base64, mode="upsert"):
        spec, out, archive = self._analyse(model, file_base64, mode)
        missing = self._check_rights(spec, out, archive)
        summary = {a: sum(1 for r in out if r["action"] == a) for a in ("create", "update", "same", "skip", "error")}
        summary["archive"] = len(archive)
        summary["total"] = len(out)
        return {
            "summary": summary,
            "missing_rights": missing,
            "rows": [{
                "line": r["line"], "action": r["action"], "msgs": r["msgs"], "notes": r["notes"],
                "name": r["name"], "stt": r["stt"],
                "is_section": r["is_section"], "mien": r["mien"],
                "changes": [FIELD_LABELS.get(f, f) for f in r["changes"]],
            } for r in out],
            "archive": [{"id": r.id, "name": r.name, "stt": str(r.stt or "")} for r in archive[:200]],
        }

    @api.model
    def apply_cfg_import(self, model, file_base64, mode="upsert"):
        spec, out, archive = self._analyse(model, file_base64, mode)
        missing = self._check_rights(spec, out, archive, apply=True)
        if missing:
            raise AccessError("Bạn không có quyền %s «%s»." % (", ".join(missing), spec["title"]))
        Model = self.env[model].sudo().with_context(active_test=False)
        is_work = model == "lug.project.work.item"
        created = updated = 0
        file_order = []  # bản ghi theo thứ tự dòng trong file (dòng hợp lệ)
        new_ids = set()
        next_stt = None
        for r in out:
            vals = dict(r["vals"])
            if "user_ids" in vals:
                vals["user_ids"] = [(6, 0, vals["user_ids"])]
            if r["action"] == "create":
                if not is_work and not vals.get("stt"):
                    if next_stt is None:
                        last = Model.search([], order="stt desc", limit=1)
                        next_stt = (last.stt or 0) + 1
                    vals["stt"] = next_stt
                    next_stt += 1
                elif not is_work:
                    next_stt = max(next_stt or 0, vals["stt"] + 1)
                rec = Model.create(vals)
                new_ids.add(rec.id)
                created += 1
            elif r["action"] in ("update", "same", "skip"):
                rec = Model.browse(r["rec_id"])
                if r["action"] == "update":
                    if not is_work and vals.get("stt") is False:
                        vals.pop("stt")
                    vals["active"] = True
                    rec.write(vals)
                    updated += 1
            else:
                continue
            file_order.append(rec)
        archived = len(archive)
        if archive:
            archive.sudo().write({"active": False})
        if is_work and file_order:
            self._lug_resequence(Model, file_order, new_ids, mode)
        return {"created": created, "updated": updated, "archived": archived,
                "errors": sum(1 for r in out if r["action"] == "error")}

    @api.model
    def _lug_resequence(self, Model, file_order, new_ids, mode):
        """Công việc dự án: thứ tự (sequence) quyết định dòng nào thuộc nhóm nào.
        Thay thế toàn bộ → đúng thứ tự trong file. Còn lại → dòng cũ giữ chỗ, dòng mới chèn ngay sau dòng
        đứng trước nó trong file (dòng đầu file là dòng mới → đặt cuối danh sách)."""
        if mode == "replace":
            ordered = list(file_order)
        else:
            ordered = [r for r in Model.search([("active", "=", True)], order="sequence, id") if r.id not in new_ids]
            prev = None
            for rec in file_order:
                if rec.id in new_ids:
                    pos = ordered.index(prev) + 1 if prev in ordered else len(ordered)
                    ordered.insert(pos, rec)
                prev = rec
        for i, rec in enumerate(ordered, start=1):
            if rec.sequence != i * 10:
                rec.sequence = i * 10
