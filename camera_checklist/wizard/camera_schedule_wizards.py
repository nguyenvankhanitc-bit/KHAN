# -*- coding: utf-8 -*-

import base64
import datetime
import io
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError

from ..models.camera_check_schedule import CHECK_TYPES, normalize_store_key


class CameraScheduleReturnWizard(models.TransientModel):
    """Admin không đồng ý: ghi chú và trả task về nhân viên."""

    _name = "camera.schedule.return.wizard"
    _description = "Trả lại báo cáo check camera"

    schedule_ids = fields.Many2many("camera.check.schedule", string="Lượt check")
    note = fields.Text(string="Lý do trả lại / yêu cầu check lại", required=True)

    def action_return(self):
        self.ensure_one()
        if not (self.note or "").strip():
            raise UserError("Hãy ghi lý do trả lại.")
        self.schedule_ids._return_to_inspector(self.note.strip())
        return {"type": "ir.actions.act_window_close"}


class CameraSchedulePlanWizard(models.TransientModel):
    """Thêm nhanh lịch check cho nhiều cửa hàng trong một khoảng ngày."""

    _name = "camera.schedule.plan.wizard"
    _description = "Lập lịch check camera"

    date_from = fields.Date(string="Từ ngày", required=True, default=fields.Date.context_today)
    date_to = fields.Date(string="Đến ngày", required=True, default=fields.Date.context_today)
    check_type = fields.Selection(CHECK_TYPES, string="Loại check", required=True, default="no_sale")
    store_ids = fields.Many2many("camera.store", string="Cửa hàng", required=True)
    inspector_id = fields.Many2one(
        "hr.employee",
        string="Nhân viên phụ trách",
        help="Để trống: lấy nhân viên camera phụ trách của từng cửa hàng.",
    )

    def action_plan(self):
        self.ensure_one()
        if self.date_to < self.date_from:
            raise UserError("Đến ngày phải sau Từ ngày.")
        if (self.date_to - self.date_from).days > 62:
            raise UserError("Mỗi lần chỉ lập lịch tối đa 2 tháng.")
        schedule = self.env["camera.check.schedule"]
        existing = {
            (rec.date, rec.store_id.id)
            for rec in schedule.search([
                ("date", ">=", self.date_from),
                ("date", "<=", self.date_to),
                ("store_id", "in", self.store_ids.ids),
                ("check_type", "=", self.check_type),
            ])
        }
        vals_list = []
        day = self.date_from
        while day <= self.date_to:
            for store in self.store_ids:
                if (day, store.id) in existing:
                    continue
                vals = {"date": day, "store_id": store.id, "check_type": self.check_type}
                if self.inspector_id:
                    vals["inspector_id"] = self.inspector_id.id
                vals_list.append(vals)
            day += timedelta(days=1)
        schedule.create(vals_list)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "message": "Đã tạo %s lượt check (bỏ qua %s lượt đã có)." % (len(vals_list), len(existing)),
                "type": "success",
                "next": {"type": "ir.actions.act_window_close"},
            },
        }


class CameraScheduleImportWizard(models.TransientModel):
    """Nhập lịch check tháng từ file Excel dạng sheet "Lịch phân" (ngày × cửa hàng)."""

    _name = "camera.schedule.import.wizard"
    _description = "Nhập lịch check camera từ Excel"

    file = fields.Binary(string="File Excel (.xlsx)", required=True)
    filename = fields.Char(string="Tên file")
    sheet_name = fields.Char(
        string="Tên sheet",
        help="Để trống: tự tìm sheet có tên bắt đầu bằng 'Lịch'.",
    )
    result = fields.Text(string="Kết quả", readonly=True)
    state = fields.Selection([("draft", "Chọn file"), ("done", "Xong")], default="draft")

    @api.model
    def _cell_check_type(self, value):
        text = normalize_store_key(value)
        if "NOSALE" in text:
            return "no_sale"
        if "CHITIET" in text:
            return "detail"
        return False

    def _pick_sheet(self, workbook):
        if self.sheet_name:
            if self.sheet_name not in workbook.sheetnames:
                raise UserError("Không có sheet '%s'. Các sheet: %s" % (self.sheet_name, ", ".join(workbook.sheetnames)))
            return workbook[self.sheet_name]
        for name in workbook.sheetnames:
            if normalize_store_key(name).startswith("LICH"):
                return workbook[name]
        return workbook.worksheets[0]

    @api.model
    def _find_employee(self, name, cache):
        name = " ".join(str(name or "").split())
        if not name:
            return self.env["hr.employee"]
        if name not in cache:
            employees = self.env["hr.employee"].search([("name", "=ilike", name)], limit=1)
            if not employees:
                employees = self.env["hr.employee"].search([("name", "ilike", name)])
                employees = employees if len(employees) == 1 else self.env["hr.employee"]
            cache[name] = employees
        return cache[name]

    def action_import(self):
        self.ensure_one()
        try:
            import openpyxl
        except ImportError as exc:
            raise UserError("Máy chủ chưa cài thư viện openpyxl.") from exc
        try:
            workbook = openpyxl.load_workbook(io.BytesIO(base64.b64decode(self.file)), data_only=True)
        except Exception as exc:
            raise UserError("Không đọc được file Excel: %s" % exc) from exc
        ws = self._pick_sheet(workbook)
        rows = list(ws.iter_rows(values_only=True))

        # Dòng tiêu đề cửa hàng = dòng ngay trên ngày đầu tiên có chữ (bỏ qua dòng trống)
        first_date_idx = next(
            (i for i, row in enumerate(rows) if row and isinstance(row[0], (datetime.date, datetime.datetime))),
            None,
        )
        if first_date_idx is None:
            raise UserError("Không thấy cột ngày ở cột A của sheet '%s'." % ws.title)
        header_idx = next(
            (i for i in range(first_date_idx - 1, -1, -1) if sum(1 for v in rows[i][2:] if v) >= 2),
            None,
        )
        if header_idx is None:
            raise UserError("Không thấy dòng tên cửa hàng phía trên các dòng ngày.")
        header = rows[header_idx]
        assignee_row = rows[header_idx - 1] if header_idx > 0 else ()

        stores = self.env["camera.store"].search([])
        columns, unmatched = {}, []
        employee_cache = {}
        for col, name in enumerate(header):
            if col < 2 or not name or "ADMIN" in normalize_store_key(name):
                continue
            store = self.env["camera.store"]._match_store_by_name(name, stores)
            if not store:
                unmatched.append(str(name).strip())
                continue
            assignee = assignee_row[col] if col < len(assignee_row) else None
            columns[col] = (store, self._find_employee(assignee, employee_cache))

        schedule = self.env["camera.check.schedule"]
        created = skipped = 0
        vals_list = []
        seen = set()
        for row in rows[first_date_idx:]:
            if not row or not isinstance(row[0], (datetime.date, datetime.datetime)):
                continue
            day = row[0].date() if isinstance(row[0], datetime.datetime) else row[0]
            for col, (store, employee) in columns.items():
                check_type = self._cell_check_type(row[col] if col < len(row) else None)
                if not check_type:
                    continue
                key = (day, store.id, check_type)
                if key in seen or schedule.search_count([
                    ("date", "=", day), ("store_id", "=", store.id), ("check_type", "=", check_type),
                ]):
                    skipped += 1
                    continue
                seen.add(key)
                vals = {"date": day, "store_id": store.id, "check_type": check_type}
                if employee:
                    vals["inspector_id"] = employee.id
                vals_list.append(vals)
        schedule.create(vals_list)
        created = len(vals_list)

        lines = [
            "Sheet: %s" % ws.title,
            "Đã tạo: %s lượt check" % created,
            "Bỏ qua (đã có): %s" % skipped,
        ]
        if unmatched:
            lines.append(
                "Không khớp cửa hàng (%s): %s\n→ Vào Cài đặt cửa hàng, thêm vào ô 'Tên gọi khác' rồi nhập lại."
                % (len(unmatched), ", ".join(unmatched))
            )
        self.write({"state": "done", "result": "\n".join(lines)})
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }
