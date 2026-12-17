# -*- coding: utf-8 -*-
"""Danh sách camera: Xuất / Nhập file Excel (đúng các cột trên màn hình)."""
import base64
import io
import re
import unicodedata
from datetime import date, datetime

from odoo import api, fields, models
from odoo.exceptions import UserError

# (key, tiêu đề cột, độ rộng)
CAM_XLS_COLUMNS = [
    ("stt", "STT", 6),
    ("store_name", "Tên cửa hàng", 28),
    ("region", "Khu vực", 12),
    ("camera_domain", "Domain / DDNS", 28),
    ("camera_retention_days", "Số ngày lưu trữ", 10),
    ("camera_ip", "IP Đầu ghi (NVR)", 16),
    ("camera_port", "Cổng kết nối (Port)", 12),
    ("camera_username", "Username NVR", 14),
    ("camera_password", "Password NVR", 16),
    ("camera_attendance_ip", "IP Máy chấm công", 16),
    ("camera_modem_user", "Username Modem", 14),
    ("camera_modem_password", "Password Modem", 16),
    ("camera_brand", "Hãng Camera", 16),
    ("note", "Ghi chú", 30),
    ("camera_amount", "Số tiền", 14),
    ("purchase", "Năm mua", 12),
    ("provider_text", "Nhà CC", 18),
    ("invoice", "File hợp đồng", 22),
    ("camera_count", "Số kênh", 8),
    ("ops_status", "Trạng thái", 14),
]
CAM_XLS_HEADER_ROW = 3

CAM_REGION_LABELS = {"Nam": "Miền Nam", "ĐTT": "Miền ĐTT", "Bắc": "Miền Bắc", "VP": "Văn phòng"}
CAM_STATUS_LABELS = {"active": "Đang hoạt động", "suspend": "Tạm ngưng", "liquidated": "Thanh lý"}
CAM_TEXT_FIELDS = (
    "camera_domain", "camera_ip", "camera_username", "camera_password",
    "camera_attendance_ip", "camera_modem_user", "camera_modem_password",
    "camera_brand", "note", "provider_text",
)


def _cam_fold(value):
    text = unicodedata.normalize("NFD", str(value or "")).replace("đ", "d").replace("Đ", "D")
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", text).strip().lower()


def _cam_cell_text(value):
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value).strip()
    return "" if text in ("—", "–", "-") else text


def _cam_number(value):
    """'1.500.000' / '1,500,000' / 1500000 → 1500000.0 (None nếu không đọc được)."""
    if value in (None, "") or _cam_cell_text(value) == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = re.sub(r"[^\d,.\-]", "", str(value))
    if not text:
        return None
    if "," in text and "." in text:
        text = text.replace(".", "").replace(",", ".") if text.rfind(",") > text.rfind(".") else text.replace(",", "")
    elif text.count(".") > 1 or re.fullmatch(r"-?\d{1,3}(\.\d{3})+", text):
        text = text.replace(".", "")
    elif text.count(",") > 1 or re.fullmatch(r"-?\d{1,3}(,\d{3})+", text):
        text = text.replace(",", "")
    else:
        text = text.replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


def _cam_purchase(value):
    """Năm mua: ô ngày Excel, 'dd/mm/yyyy' hoặc chỉ năm → (date | False, năm)."""
    if isinstance(value, datetime):
        return value.date(), value.year
    if isinstance(value, date):
        return value, value.year
    text = _cam_cell_text(value)
    if not text:
        return None
    if re.fullmatch(r"\d{4}", text):
        return False, int(text)
    m = re.fullmatch(r"(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})", text)
    if m:
        try:
            d = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            raise UserError(f"Năm mua không hợp lệ: {text}") from None
        return d, d.year
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", text)
    if m:
        d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        return d, d.year
    raise UserError(f"Năm mua phải dạng dd/mm/yyyy hoặc yyyy: {text}")


class PhanHeServiceCameraExcel(models.Model):
    _inherit = "phan.he.service"

    @api.model
    def _camera_list_records(self, filter_code="active", region=None, search=""):
        domain = self.internet_board_domain(filter_code or "active", service_type_code="camera")
        if region:
            domain.append(("store_mien", "=", region))
        q = (search or "").strip()
        if q:
            domain += [
                "|", "|", "|",
                ("name", "ilike", q),
                ("code", "ilike", q),
                ("customer_code", "ilike", q),
                ("store_id.name", "ilike", q),
            ]
        return self.search(domain, order="store_mien_rank asc, store_name_sort asc, id asc")

    @api.model
    def export_camera_inventory_excel(self, filter_code="active", region=None, search="", template=False):
        """Xuất danh sách camera (đúng cột màn hình). template=True: chỉ tiêu đề + 1 dòng ví dụ."""
        try:
            import openpyxl
            from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
            from openpyxl.utils import get_column_letter
        except ImportError as exc:
            raise UserError("Thiếu thư viện openpyxl trên server.") from exc

        recs = self.browse() if template else self._camera_list_records(filter_code, region, search)
        pass_ok = self._camera_pass_visible()

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Danh sach camera"
        thin = Side(style="thin", color="BFBFBF")
        border = Border(left=thin, right=thin, top=thin, bottom=thin)
        last_col = get_column_letter(len(CAM_XLS_COLUMNS))

        ws.merge_cells(f"A1:{last_col}1")
        ws["A1"] = "DANH SÁCH CAMERA" if not template else "MẪU NHẬP DANH SÁCH CAMERA"
        ws["A1"].font = Font(size=15, bold=True, color="1E7B34")
        ws["A1"].alignment = Alignment(horizontal="left", vertical="center")
        ws.row_dimensions[1].height = 28
        ws.merge_cells(f"A2:{last_col}2")
        ws["A2"] = (
            "Nhập lại: tìm theo Tên cửa hàng (đã có camera → cập nhật, chưa có → tạo mới). Giá trị trong file ghi đè dữ liệu cũ, ô để trống sẽ xóa giá trị cũ (trừ Trạng thái). Dòng trùng cửa hàng: lấy dòng cuối. Năm mua: dd/mm/yyyy hoặc yyyy."
        )
        ws["A2"].font = Font(italic=True, size=9, color="666666")

        head_fill = PatternFill("solid", fgColor="1E7B34")
        for col, (_key, label, width) in enumerate(CAM_XLS_COLUMNS, 1):
            cell = ws.cell(CAM_XLS_HEADER_ROW, col, label)
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = head_fill
            cell.border = border
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            ws.column_dimensions[get_column_letter(col)].width = width
        ws.row_dimensions[CAM_XLS_HEADER_ROW].height = 32
        ws.freeze_panes = ws.cell(CAM_XLS_HEADER_ROW + 1, 3)

        rows = []
        for idx, rec in enumerate(recs, 1):
            purchase = ""
            if rec.date_start:
                purchase = rec.date_start.strftime("%d/%m/%Y")
            elif rec.camera_purchase_year:
                purchase = str(rec.camera_purchase_year)
            rows.append({
                "stt": idx,
                "store_name": rec.store_id.name or "",
                "region": CAM_REGION_LABELS.get(rec.store_mien or "", rec.store_mien or ""),
                "camera_domain": rec.camera_domain or "",
                "camera_retention_days": rec.camera_retention_days or "",
                "camera_ip": rec.camera_ip or "",
                "camera_port": rec.camera_port or "",
                "camera_username": rec.camera_username or "",
                "camera_password": (rec.camera_password or "") if pass_ok else "",
                "camera_attendance_ip": rec.camera_attendance_ip or "",
                "camera_modem_user": rec.camera_modem_user or "",
                "camera_modem_password": rec.camera_modem_password or "",
                "camera_brand": rec.camera_brand or "",
                "note": rec.note or "",
                "camera_amount": rec.camera_amount or "",
                "purchase": purchase,
                "provider_text": rec.provider_id.name or "",
                "invoice": (rec.invoice_filename or "Có file") if rec.invoice_file else "",
                "camera_count": rec.camera_count or "",
                "ops_status": CAM_STATUS_LABELS.get(rec.ops_status or "", rec.ops_status or ""),
            })
        if template:
            rows.append({
                "stt": 1, "store_name": "Tên cửa hàng",
                "camera_domain": "tencuahang.ddns.net", "camera_retention_days": 30,
                "camera_ip": "192.168.1.2", "camera_port": 37777, "camera_username": "admin",
                "camera_brand": "Dahua", "camera_amount": 15000000, "purchase": "15/03/2026",
                "camera_count": 8, "ops_status": "Đang hoạt động",
            })

        for r_i, row in enumerate(rows, CAM_XLS_HEADER_ROW + 1):
            for col, (key, _label, _w) in enumerate(CAM_XLS_COLUMNS, 1):
                val = row.get(key, "")
                cell = ws.cell(r_i, col, val)
                cell.border = border
                cell.alignment = Alignment(vertical="center", wrap_text=(key == "note"))
                if key == "camera_amount" and val != "":
                    cell.number_format = "#,##0"
                elif key in ("stt", "camera_retention_days", "camera_port", "camera_count", "purchase"):
                    cell.alignment = Alignment(horizontal="center", vertical="center")
                if key in CAM_TEXT_FIELDS or key == "purchase":
                    cell.number_format = "@"

        buf = io.BytesIO()
        wb.save(buf)
        today = fields.Date.context_today(self)
        fname = "Mau_nhap_camera.xlsx" if template else f"Danh_sach_camera_{today.strftime('%d%m%Y')}.xlsx"
        return {
            "file_base64": base64.b64encode(buf.getvalue()).decode("ascii"),
            "filename": fname,
            "mimetype": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        }

    # ------------------------------------------------------------------ import
    @api.model
    def _camera_xls_header_map(self, ws):
        """Tìm dòng tiêu đề (10 dòng đầu) → (row_index, {key: col_index})."""
        by_label = {_cam_fold(label): key for key, label, _w in CAM_XLS_COLUMNS}
        by_label.update({
            _cam_fold("Cửa hàng"): "store_name",
            _cam_fold("Nhà cung cấp"): "provider_text",
            _cam_fold("Password NVR (Mật khẩu)"): "camera_password",
            _cam_fold("Port"): "camera_port",
            _cam_fold("Mã HĐ"): "code",
            _cam_fold("Mã hợp đồng"): "code",
            _cam_fold("Mã cửa hàng"): "store_code",
        })
        for r_i, row in enumerate(ws.iter_rows(min_row=1, max_row=10, values_only=True), 1):
            found = {}
            for c_i, val in enumerate(row):
                key = by_label.get(_cam_fold(val))
                if key and key not in found:
                    found[key] = c_i
            if "store_name" in found or "store_code" in found:
                return r_i, found
        raise UserError("Không tìm thấy dòng tiêu đề (cần cột 'Tên cửa hàng' hoặc 'Mã cửa hàng'). "
                        "Hãy dùng file mẫu hoặc file đã xuất từ danh sách camera.")

    @api.model
    def _camera_xls_find_store(self, store_code, store_name):
        Store = self.env["phan.he.store"]
        if store_code:
            store = Store.search([("code", "=ilike", store_code)], limit=2)
            if len(store) == 1:
                return store
        if store_name:
            store = Store.search([("name", "=ilike", store_name)], limit=2)
            if len(store) == 1:
                return store
            folded = _cam_fold(store_name)
            cands = Store.search([("name", "ilike", store_name.split()[0])]) if store_name.split() else Store
            matches = cands.filtered(lambda s: _cam_fold(s.name) == folded)
            if len(matches) == 1:
                return matches
            if len(store) > 1 or len(matches) > 1:
                raise UserError(f"Có nhiều cửa hàng tên '{store_name}', hãy điền Mã cửa hàng.")
        label = store_code or store_name
        raise UserError(f"Không tìm thấy cửa hàng '{label}'.")

    @api.model
    def _camera_xls_row_vals(self, cells, pass_ok, present):
        """Giá trị trong file là mới nhất: cột nào có trong file thì ghi đè, ô trống = xóa giá trị cũ.

        Cột không có trong file → giữ nguyên. Password NVR khi không có quyền xem → bỏ qua.
        Trạng thái để trống → giữ nguyên (trường bắt buộc).
        """
        vals = {}
        for key in CAM_TEXT_FIELDS:
            if key not in present or (key == "camera_password" and not pass_ok):
                continue
            vals[key] = _cam_cell_text(cells.get(key)) or False
        for key in ("camera_retention_days", "camera_port", "camera_count", "camera_amount"):
            if key not in present:
                continue
            raw = cells.get(key)
            num = _cam_number(raw)
            if num is None and _cam_cell_text(raw):
                label = next(lbl for k, lbl, _w in CAM_XLS_COLUMNS if k == key)
                raise UserError(f"Cột '{label}' phải là số: {_cam_cell_text(raw)}")
            num = num or 0
            vals[key] = num if key == "camera_amount" else int(num)
        if "purchase" in present:
            purchase = _cam_purchase(cells.get("purchase"))
            if purchase:
                d, year = purchase
                vals["date_start"] = d or False
                vals["camera_purchase_year"] = year
            else:
                vals["date_start"] = False
                vals["camera_purchase_year"] = 0
        status = _cam_fold(cells.get("ops_status")) if "ops_status" in present else ""
        if status:
            code = next((c for c, lbl in CAM_STATUS_LABELS.items() if status in (c, _cam_fold(lbl))), None)
            if not code:
                if "ngung" in status:
                    code = "suspend"
                elif "thanh ly" in status or "huy" in status:
                    code = "liquidated"
                elif "hoat dong" in status or "su dung" in status:
                    code = "active"
            if not code:
                raise UserError(f"Trạng thái không hợp lệ: {cells.get('ops_status')} "
                                "(Đang hoạt động / Tạm ngưng / Thanh lý).")
            vals["ops_status"] = code
            vals["state"] = code
        return vals

    @api.model
    def import_camera_inventory_excel(self, file_base64, filename=""):
        """Nhập danh sách camera từ Excel. Trả về {created, updated, skipped, errors: [..]}."""
        try:
            import openpyxl
        except ImportError as exc:
            raise UserError("Thiếu thư viện openpyxl trên server.") from exc
        if not file_base64:
            raise UserError("Chưa chọn file Excel.")
        if filename and not filename.lower().endswith((".xlsx", ".xlsm")):
            raise UserError("Chỉ hỗ trợ file .xlsx (Excel 2007 trở lên).")
        try:
            data = base64.b64decode(file_base64.split(",")[-1])
            wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        except Exception as exc:
            raise UserError("Không đọc được file Excel. Hãy lưu lại dưới dạng .xlsx rồi thử lại.") from exc
        ws = wb.worksheets[0]
        head_row, colmap = self._camera_xls_header_map(ws)

        stype = self.env["phan.he.service.type"].search([("code", "=", "camera")], limit=1)
        if not stype:
            raise UserError("Chưa cấu hình loại dịch vụ Camera.")
        pass_ok = self._camera_pass_visible()
        Cam = self.with_context(
            phan_he_service_type_code="camera",
            phan_he_camera_menu="camera_active",
            mail_create_nosubscribe=True,
        )
        cam_domain = [("service_type_id", "=", stype.id)]
        created = updated = skipped = 0
        errors = []
        for r_i, row in enumerate(ws.iter_rows(min_row=head_row + 1, values_only=True), head_row + 1):
            cells = {key: (row[c] if c < len(row) else None) for key, c in colmap.items()}
            code = _cam_cell_text(cells.get("code"))
            store_code = _cam_cell_text(cells.get("store_code"))
            store_name = _cam_cell_text(cells.get("store_name"))
            if not (code or store_code or store_name):
                continue
            try:
                with self.env.cr.savepoint():
                    vals = self._camera_xls_row_vals(cells, pass_ok, colmap)
                    rec = self.browse()
                    if code:
                        rec = Cam.with_context(active_test=False).search(cam_domain + [("code", "=", code)], limit=1)
                    store = self.env["phan.he.store"]
                    if store_code or store_name:
                        store = self._camera_xls_find_store(store_code, store_name)
                    if not rec:
                        if not store:
                            raise UserError(f"Không tìm thấy bản ghi Mã HĐ '{code}' và không có cửa hàng.")
                        rec = Cam.search(cam_domain + [("store_id", "=", store.id)], limit=2)
                        if len(rec) > 1:
                            raise UserError(f"Cửa hàng '{store.name}' có nhiều bản ghi camera, hãy điền Mã HĐ.")
                    if rec:
                        if store and store != rec.store_id:
                            vals["store_id"] = store.id
                        if "camera_count" in vals and rec.camera_channel_ids.filtered(
                            lambda ch: (ch.device_type or "camera") == "camera"
                        ):
                            vals.pop("camera_count")  # số kênh lấy theo danh sách kênh đã khai báo
                        if not vals:
                            skipped += 1
                            continue
                        rec.write(vals)
                        updated += 1
                    else:
                        vals.update({"store_id": store.id, "service_type_id": stype.id, "contract_amount": 0})
                        if code:
                            vals["code"] = code
                        vals.setdefault("ops_status", "active")
                        vals.setdefault("state", vals["ops_status"])
                        Cam.create([vals])
                        created += 1
            except Exception as exc:  # noqa: BLE001 — báo lỗi từng dòng, không dừng cả file
                msg = getattr(exc, "args", [str(exc)])[0] if getattr(exc, "args", None) else str(exc)
                errors.append(f"Dòng {r_i}: {msg}")
        wb.close()
        return {"created": created, "updated": updated, "skipped": skipped, "errors": errors[:50],
                "error_count": len(errors)}
