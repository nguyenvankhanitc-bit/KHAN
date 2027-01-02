# -*- coding: utf-8 -*-

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError


class PhanHeService(models.Model):
    _name = "phan.he.service"
    _description = "Hợp đồng dịch vụ"
    _inherit = ["mail.thread", "mail.activity.mixin", "phan.he.currency.mixin", "phan.he.access.mixin"]
    _order = "date_end desc, code, id desc"
    _rec_names_search = ["code", "customer_code", "name"]

    code = fields.Char(
        string="Mã hợp đồng",
        required=True,
        copy=False,
        tracking=True,
    )
    name = fields.Char(string="Tiêu đề", compute="_compute_name", store=True)
    store_id = fields.Many2one(
        "phan.he.store", string="Cửa hàng", required=True,
        tracking=True, ondelete="restrict", index=True,
    )
    mien_id = fields.Many2one(related="store_id.mien_id", store=True, string="Miền")
    area_id = fields.Many2one(related="store_id.area_id", store=True, string="Khu vực")
    store_mien = fields.Selection(related="store_id.mien", store=True, string="Miền (cũ)")
    store_name_sort = fields.Char(
        string="Tên cửa hàng (sắp xếp)",
        related="store_id.name",
        store=True,
        index=True,
    )
    store_mien_rank = fields.Integer(
        string="Thứ tự miền",
        compute="_compute_store_mien_rank",
        store=True,
        index=True,
    )
    customer_code = fields.Char(string="Mã khách hàng", tracking=True)
    service_type_id = fields.Many2one(
        "phan.he.service.type", string="Loại dịch vụ", required=True,
        tracking=True, ondelete="restrict", index=True,
        default=lambda self: self._default_service_type_id(),
    )
    service_type_name = fields.Char(related="service_type_id.name", store=True)
    category = fields.Selection(
        selection=[
            ("internet", "INTERNET"),
            ("camera", "CAMERA"),
            ("attendance", "MÁY CHẤM CÔNG"),
            ("linkq_hrm", "LINKQ HRM"),
            ("linkq_nb", "LINKQ NB"),
            ("server", "MÁY CHỦ"),
            ("software", "SOFTWARE"),
            ("phone", "PHONE"),
            ("other", "OTHER"),
        ],
        compute="_compute_category", store=True, readonly=True,
    )
    package_name = fields.Char(string="Loại thanh toán")
    service_content = fields.Text(string="Nội dung / gói dịch vụ")
    bandwidth = fields.Char(
        string="Băng thông",
        tracking=True,
        help="VD: 100Mbps, 200Mbps, Fiber 1Gbps",
    )
    server_kind_id = fields.Many2one(
        "phan.he.server.kind",
        string="Loại máy chủ",
        tracking=True,
        ondelete="restrict",
        index=True,
    )
    server_kind = fields.Selection(
        selection=[
            ("vps", "VPS"),
            ("cloud", "Cloud"),
            ("dedicated", "Dedicated"),
            ("colocation", "Colocation"),
            ("onprem", "On-premise"),
        ],
        string="Loại máy chủ",
        tracking=True,
    )
    hostname = fields.Char(string="Hostname", tracking=True)
    ip_address = fields.Char(string="Địa chỉ IP", tracking=True)
    cpu_cores = fields.Integer(string="CPU (core)")
    ram_gb = fields.Integer(string="RAM (GB)")
    storage_gb = fields.Integer(string="Ổ đĩa (GB)")
    os_name = fields.Char(string="Hệ điều hành")
    datacenter = fields.Char(string="Datacenter / Region", tracking=True)
    server_spec = fields.Char(
        string="Cấu hình",
        compute="_compute_server_spec",
    )
    # --- Thông tin riêng cho Dịch vụ Camera ---
    camera_location_code = fields.Char(string="Mã địa điểm", tracking=True)
    camera_count = fields.Integer(string="Số lượng camera CH", default=0, tracking=True)
    camera_retention_days = fields.Integer(
        string="Số ngày lưu trữ dữ liệu (Ngày)", default=30, tracking=True
    )
    camera_domain = fields.Char(string="Địa chỉ Domain / DDNS", tracking=True)
    camera_ip = fields.Char(string="Địa chỉ IP LAN/WAN", tracking=True)
    camera_port = fields.Integer(string="Cổng kết nối (Port)", default=37777, tracking=True)
    camera_username = fields.Char(string="Tài khoản Camera (Username)", tracking=True)
    camera_password = fields.Char(string="Mật khẩu Camera (Password)")
    camera_password_locked = fields.Boolean(
        string="Không được xem Password NVR",
        compute="_compute_camera_password_locked",
        help="Phân quyền Camera › Xem Password NVR: user không có quyền thì Password NVR bị ẩn.",
    )
    camera_attendance_ip = fields.Char(string="IP Máy chấm công", tracking=True)
    camera_modem_user = fields.Char(string="Username Modem", tracking=True)
    camera_modem_password = fields.Char(string="Password Modem")
    camera_brand = fields.Char(string="Hãng sản xuất / Loại camera", tracking=True)
    camera_amount = fields.Float(string="Số tiền", default=0.0, tracking=True)
    camera_purchase_year = fields.Integer(string="Năm mua", tracking=True)
    camera_online = fields.Boolean(
        string="Trạng thái kết nối (Online)", default=True, tracking=True
    )
    camera_channel_ids = fields.One2many(
        "phan.he.camera.channel",
        "service_id",
        string="Danh sách IP Camera",
    )
    camera_cost_ids = fields.One2many(
        "phan.he.camera.cost",
        "service_id",
        string="Lịch sử chi phí Camera",
    )
    bandwidth_display = fields.Char(
        string="Băng thông",
        compute="_compute_bandwidth_display",
    )
    usage_address = fields.Text(string="Địa chỉ lắp đặt")
    payment_type = fields.Selection(
        selection=[
            ("monthly", "Trả sau hàng tháng"),
            ("prepaid_6", "Trả trước / 6 tháng"),
            ("prepaid_12", "Trả trước / 12 tháng"),
        ],
        string="Loại thanh toán",
        default="prepaid_12",
        tracking=True,
    )
    bank_account_holder = fields.Char(string="Tên tài khoản")
    bank_account_number = fields.Char(string="Số tài khoản")
    bank_name = fields.Char(string="Ngân hàng")
    bank_branch = fields.Char(string="Chi nhánh")
    bank_display = fields.Char(
        string="Ngân hàng",
        compute="_compute_bank_display",
        inverse="_inverse_bank_display",
    )
    invoice_attachment_ids = fields.Many2many(
        "ir.attachment",
        "phan_he_service_invoice_attachment_rel",
        "service_id",
        "attachment_id",
        string="File hóa đơn đính kèm",
    )
    invoice_file = fields.Binary(string="File hóa đơn đính kèm", attachment=True)
    invoice_filename = fields.Char(string="Tên file hóa đơn")
    technical_info = fields.Text(string="Thông tin kỹ thuật")
    stt = fields.Integer(string="STT", copy=False, index=True)
    date_start = fields.Date(string="Ngày bắt đầu", tracking=True)
    date_end = fields.Date(string="Ngày kết thúc", tracking=True)
    contract_amount = fields.Monetary(
        string="Cước tháng",
        currency_field="currency_id",
        tracking=True,
        required=True,
        default=0.0,
        readonly=False,
    )
    currency_id = fields.Many2one(
        "res.currency",
        string="Tiền tệ",
        default=lambda self: self._default_currency_vnd() or self.env.company.currency_id,
        required=True,
    )
    duration = fields.Char(compute="_compute_duration", store=True, string="Thời hạn")
    remaining_time = fields.Char(
        compute="_compute_remaining",
        store=True,
        string="Thời gian còn lại",
    )
    remaining_days = fields.Integer(
        compute="_compute_remaining",
        store=True,
        string="Số ngày còn lại",
    )
    alert_level = fields.Selection(
        selection=[
            ("ok", "Bình thường"),
            ("warn", "Sắp hết hạn (≤30 ngày)"),
            ("danger", "Sắp hết hạn (≤7 ngày)"),
            ("expired", "Đã hết hạn"),
        ],
        compute="_compute_remaining",
        store=True,
        string="Mức cảnh báo",
    )
    remaining_alert = fields.Html(
        compute="_compute_remaining_alert",
        string="Còn lại (cảnh báo)",
        sanitize=False,
    )
    state = fields.Selection(
        selection=[
            ("draft", "Nháp"),
            ("waiting", "Chờ duyệt"),
            ("active", "Đang hoạt động"),
            ("suspend", "Tạm ngưng"),
            ("liquidated", "Thanh lý"),
            ("expired", "Đã hết hạn"),
            ("cancel", "Đã hủy"),
        ],
        string="Trạng thái (nội bộ)",
        default="active",
        required=True,
        tracking=True,
    )
    # Cột TRẠNG THÁI bảng theo dõi: chỉ 3 giá trị
    ops_status = fields.Selection(
        selection=[
            ("active", "Đang hoạt động"),
            ("suspend", "Tạm ngưng"),
            ("liquidated", "Thanh lý"),
        ],
        string="Trạng thái",
        default="active",
        required=True,
        tracking=True,
        index=True,
    )

    @api.model
    def _map_state_to_ops(self, state):
        if state == "suspend":
            return "suspend"
        if state in ("liquidated", "expired", "cancel"):
            return "liquidated"
        return "active"

    provider_id = fields.Many2one(
        "phan.he.provider", string="Nhà cung cấp",
        tracking=True, ondelete="set null", index=True,
    )
    provider_text = fields.Char(
        string="Nhà cung cấp",
        compute="_compute_provider_text",
        inverse="_inverse_provider_text",
        help="Nhập trực tiếp tên nhà cung cấp (tự động liên kết hoặc tạo mới).",
    )
    company_id = fields.Many2one(related="store_id.company_id", store=True, readonly=True)
    payment_ids = fields.One2many("phan.he.payment", "service_id", string="Danh sách thanh toán")
    payment_count = fields.Integer(compute="_compute_counts")
    invoice_ids = fields.One2many("phan.he.invoice", "service_id", string="Hóa đơn")
    invoice_count = fields.Integer(compute="_compute_counts")
    document_ids = fields.One2many("phan.he.document", "service_id", string="Chứng từ")
    document_count = fields.Integer(compute="_compute_counts")
    active = fields.Boolean(default=True)
    note = fields.Text(string="Ghi chú")

    # --- Cột bảng theo dõi (giống Excel) ---
    store_address = fields.Text(
        related="store_id.address",
        string="Địa chỉ CH",
        readonly=True,
    )
    next_payment_id = fields.Many2one(
        "phan.he.payment",
        compute="_compute_next_payment",
        store=True,
        ondelete="set null",
        string="Kỳ TT gần nhất",
    )
    next_invoice_number = fields.Char(
        string="HĐ / Số hóa đơn",
        compute="_compute_next_payment_fields",
        inverse="_inverse_next_payment_fields",
        store=True,
        readonly=False,
    )
    next_payment_amount = fields.Monetary(
        string="Số tiền thanh toán",
        currency_field="currency_id",
        compute="_compute_next_payment_fields",
        inverse="_inverse_next_payment_fields",
        store=True,
        readonly=False,
    )
    next_payment_date = fields.Date(
        string="Ngày TT tiếp theo",
        compute="_compute_next_payment_fields",
        inverse="_inverse_next_payment_fields",
        store=True,
        readonly=False,
    )
    payment_info_text = fields.Text(
        string="Thông tin thanh toán",
        compute="_compute_payment_info_text",
        inverse="_inverse_payment_info_text",
        store=True,
        readonly=False,
    )
    payment_info_manual = fields.Text(
        string="Thông tin thanh toán (nhập tay)",
    )
    store_card_html = fields.Html(
        string="Cửa hàng",
        compute="_compute_tracking_cards",
        sanitize=False,
    )
    remaining_card_html = fields.Html(
        string="Thời gian còn lại",
        compute="_compute_tracking_cards",
        sanitize=False,
    )

    MIEN_LIST_RANK = {
        "Nam": 1,
        "ĐTT": 2,
        "Bắc": 3,
        "VP": 4,
    }
    INTERNET_LIST_ORDER = "store_mien_rank asc, store_name_sort asc, id asc"

    @api.depends("store_mien")
    def _compute_store_mien_rank(self):
        """Nam → ĐTT → Bắc → Văn phòng; trong miền sắp A→Z theo tên CH."""
        for rec in self:
            rec.store_mien_rank = self.MIEN_LIST_RANK.get(rec.store_mien, 99)

    @api.depends(
        "store_id", "store_id.name", "customer_code", "code",
        "date_end", "remaining_days", "alert_level", "remaining_time",
    )
    def _compute_tracking_cards(self):
        from markupsafe import Markup, escape

        for rec in self:
            store_name = escape(rec.store_id.name or "—")
            code = escape((rec.customer_code or rec.code or "").strip())
            code_html = (
                f'<div class="o_phan_he_store_code">{code}</div>'
                if code else
                '<div class="o_phan_he_store_code is-empty">—</div>'
            )
            rec.store_card_html = Markup(
                f'<div class="o_phan_he_store_card">'
                f'<div class="o_phan_he_store_name">{store_name}</div>'
                f"{code_html}"
                f"</div>"
            )
            label = escape(rec.remaining_time or "—")
            level = rec.alert_level or "ok"
            css = {
                "ok": "is-ok",
                "warn": "is-warn",
                "danger": "is-danger",
                "expired": "is-danger",
            }.get(level, "is-ok")
            rec.remaining_card_html = Markup(
                f'<span class="o_phan_he_remaining_card {css}">{label}</span>'
            )

    _code_company_uniq = models.Constraint(
        "unique(code, company_id)",
        "Mã hợp đồng phải duy nhất trong cùng công ty.",
    )

    @api.model
    def _default_service_type_id(self):
        return self.env.ref("lug_phan_he.service_type_internet", raise_if_not_found=False)

    def _phan_he_service_code(self):
        self.ensure_one()
        return (self.service_type_id.code or self.category or "").lower() or False

    @api.model
    def _phan_he_service_code_from_vals(self, vals):
        stype_id = vals.get("service_type_id")
        if stype_id:
            stype = self.env["phan.he.service.type"].browse(stype_id)
            return (stype.code or "").lower() or False
        ctx_code = (self.env.context.get("phan_he_service_type_code") or "").lower()
        if ctx_code:
            return ctx_code
        default = self._default_service_type_id()
        return (default.code or "").lower() if default else False

    def _phan_he_internet_menu_code(self):
        if self and self.id:
            status = (self.ops_status or "active")
            from .internet_menu_permission import STATUS_TO_MENU
            return STATUS_TO_MENU.get(status, "internet_active")
        return self.env.context.get("phan_he_internet_menu") or "internet_entry"

    def _phan_he_internet_menu_codes(self, operation):
        from .internet_menu_permission import SERVICE_READ_MENUS, STATUS_TO_MENU
        if self and self.id:
            if (self.service_type_id.code or self.category or "").lower() != "internet":
                return []
        else:
            ctx_type = (self.env.context.get("phan_he_service_type_code") or "").lower()
            if ctx_type and ctx_type != "internet":
                return []
        if operation == "read":
            return list(SERVICE_READ_MENUS)
        if operation == "create":
            # Thêm được nếu có THÊM trên Thêm mới HOẶC list quản lý (Đang sử dụng / …)
            ctx = self.env.context.get("phan_he_internet_menu")
            codes = [
                "internet_entry",
                "internet_active",
                "internet_suspend",
                "internet_liquidation",
                "group_manage_internet",
            ]
            if ctx and ctx not in codes:
                codes.insert(0, ctx)
            elif ctx:
                codes = [ctx] + [c for c in codes if c != ctx]
            return codes
        status = "active"
        if self and self.id:
            status = self.ops_status or "active"
        return [STATUS_TO_MENU.get(status, "internet_active")]

    def _phan_he_camera_menu_code(self):
        if self and self.id:
            status = (self.ops_status or "active")
            from .camera_menu_permission import CAMERA_STATUS_TO_MENU
            return CAMERA_STATUS_TO_MENU.get(status, "camera_active")
        return self.env.context.get("phan_he_camera_menu") or "camera_entry"

    def _phan_he_camera_menu_codes(self, operation):
        from .camera_menu_permission import CAMERA_SERVICE_READ_MENUS, CAMERA_STATUS_TO_MENU
        if self and self.id:
            if (self.service_type_id.code or self.category or "").lower() != "camera":
                return []
        else:
            ctx_type = (self.env.context.get("phan_he_service_type_code") or "").lower()
            if ctx_type != "camera":
                return []
        if operation == "read":
            return list(CAMERA_SERVICE_READ_MENUS)
        if operation == "create":
            ctx = self.env.context.get("phan_he_camera_menu")
            codes = [
                "camera_entry",
                "camera_active",
                "group_manage_camera",
            ]
            if ctx and ctx not in codes:
                codes.insert(0, ctx)
            elif ctx:
                codes = [ctx] + [c for c in codes if c != ctx]
            return codes
        status = "active"
        if self and self.id:
            status = self.ops_status or "active"
        return [CAMERA_STATUS_TO_MENU.get(status, "camera_active")]


    @api.depends("cpu_cores", "ram_gb", "storage_gb")
    def _compute_server_spec(self):
        for rec in self:
            parts = []
            if rec.cpu_cores:
                parts.append(f"{rec.cpu_cores}C")
            if rec.ram_gb:
                parts.append(f"{rec.ram_gb}GB RAM")
            if rec.storage_gb:
                parts.append(f"{rec.storage_gb}GB")
            rec.server_spec = " / ".join(parts)

    @api.depends("service_type_id", "store_id", "hostname", "server_kind", "server_kind_id")
    def _compute_name(self):
        kind_label = dict(self._fields["server_kind"].selection)
        for rec in self:
            stype = rec.service_type_id.name or ""
            store = rec.store_id.name or ""
            if (rec.service_type_id.code or "").lower() == "server":
                host = rec.hostname or store
                kind = rec.server_kind_id.name or kind_label.get(rec.server_kind) or stype or "Máy chủ"
                rec.name = f"{kind} - {host}" if host else (kind or rec.code or "")
                continue
            rec.name = f"{stype} - {store}" if stype and store else (stype or store or rec.code or "")

    @api.depends("service_type_id", "service_type_id.code")
    def _compute_category(self):
        valid = {
            "internet",
            "camera",
            "attendance",
            "linkq_hrm",
            "linkq_nb",
            "server",
            "software",
            "phone",
            "other",
        }
        for rec in self:
            code = (rec.service_type_id.code or "").lower()
            rec.category = code if code in valid else "other"

    @api.depends("payment_ids", "invoice_ids", "document_ids")
    def _compute_counts(self):
        for rec in self:
            rec.payment_count = len(rec.payment_ids)
            rec.invoice_count = len(rec.invoice_ids)
            rec.document_count = len(rec.document_ids)

    def _get_next_payment_record(self):
        """Kỳ TT gần nhất: chưa thanh toán theo date_due, fallback kỳ đầu."""
        self.ensure_one()
        unpaid = self.payment_ids.filtered(
            lambda p: p.payment_state not in ("paid", "cancel")
        ).sorted(key=lambda p: p.date_due or fields.Date.today())
        return unpaid[:1] or self.payment_ids[:1]

    @api.depends(
        "payment_ids",
        "payment_ids.date_due",
        "payment_ids.payment_state",
        "payment_ids.invoice_number",
        "payment_ids.amount",
    )
    def _compute_next_payment(self):
        for rec in self:
            rec.next_payment_id = rec._get_next_payment_record()

    @api.depends(
        "payment_ids",
        "payment_ids.invoice_number",
        "payment_ids.amount",
        "payment_ids.date_due",
        "payment_ids.payment_state",
    )
    def _compute_next_payment_fields(self):
        for rec in self:
            pay = rec._get_next_payment_record()
            rec.next_invoice_number = pay.invoice_number if pay else False
            rec.next_payment_date = pay.date_due if pay else False
            # Cước tháng ≠ số tiền thanh toán (chu kỳ 6/12 tháng): không copy contract_amount.
            if pay:
                rec.next_payment_amount = pay.amount
            else:
                rec.next_payment_amount = rec.next_payment_amount or 0.0

    def _inverse_next_payment_fields(self):
        """Cho phép nhập liệu trên bảng tổng → ghi vào kỳ thanh toán (tạo mới nếu chưa có).

        Cập nhật payment bằng SQL để tránh ORM modified() search theo
        next_payment_id (lỗi khi field chưa store / registry cũ).
        """
        Payment = self.env["phan.he.payment"]
        for rec in self:
            pay = rec._get_next_payment_record()
            invoice_number = rec.next_invoice_number or False
            amount = rec.next_payment_amount or 0.0
            date_due = rec.next_payment_date or False
            if pay:
                self.env.cr.execute(
                    """
                    UPDATE phan_he_payment
                       SET invoice_number = %s,
                           amount = %s,
                           date_due = %s,
                           write_date = (now() at time zone 'UTC'),
                           write_uid = %s
                     WHERE id = %s
                    """,
                    (
                        invoice_number or None,
                        amount,
                        date_due or None,
                        self.env.uid,
                        pay.id,
                    ),
                )
                pay.invalidate_recordset(["invoice_number", "amount", "date_due", "write_date", "write_uid"])
                rec.invalidate_recordset([
                    "next_payment_id",
                    "next_invoice_number",
                    "next_payment_amount",
                    "next_payment_date",
                    "payment_info_text",
                ])
            elif invoice_number or date_due or rec.next_payment_amount:
                Payment.create({
                    "service_id": rec.id,
                    "provider_id": rec.provider_id.id or False,
                    "period": "HĐ 001",
                    "payment_state": "pending",
                    "invoice_number": invoice_number,
                    "amount": amount,
                    "date_due": date_due,
                })

    @api.depends(
        "payment_info_manual",
        "provider_id",
        "provider_id.bank_account_ids",
        "provider_id.bank_account_ids.is_default",
        "provider_id.bank_account_ids.account_name",
        "provider_id.bank_account_ids.account_number",
        "provider_id.bank_account_ids.bank_name",
        "provider_id.bank_account_ids.bank_branch",
        "payment_ids",
        "payment_ids.bank_account_id",
        "payment_ids.payment_content",
        "payment_ids.payment_state",
        "payment_ids.date_due",
    )
    def _compute_payment_info_text(self):
        for rec in self:
            if rec.payment_info_manual:
                rec.payment_info_text = rec.payment_info_manual
                continue
            pay = rec._get_next_payment_record()
            bank = pay.bank_account_id if pay else False
            if not bank and rec.provider_id:
                bank = rec.provider_id.bank_account_ids.filtered("is_default")[:1] \
                    or rec.provider_id.bank_account_ids[:1]
            if bank:
                rec.payment_info_text = (
                    f"{bank.account_name or rec.provider_id.name or ''}\n"
                    f"- STK: {bank.account_number or ''}\n"
                    f"- NGÂN HÀNG: {bank.bank_name or ''}"
                    + (f" - {bank.bank_branch}" if bank.bank_branch else "")
                ).strip()
            elif pay and pay.payment_content:
                rec.payment_info_text = pay.payment_content
            elif rec.provider_id:
                rec.payment_info_text = rec.provider_id.name
            else:
                rec.payment_info_text = False

    @api.depends("provider_id", "provider_id.name")
    def _compute_provider_text(self):
        for rec in self:
            rec.provider_text = rec.provider_id.name or ""

    @api.model
    def resolve_provider_by_name(self, name):
        text = (name or "").strip()
        if not text:
            return False
        Provider = self.env["phan.he.provider"].sudo()
        existing = Provider.with_context(active_test=False).search(
            [("name", "=ilike", text)], limit=1
        )
        if existing:
            if not existing.active:
                existing.active = True
            return existing.id
        created = Provider.create({"name": text})
        return created.id

    def _inverse_provider_text(self):
        for rec in self:
            text = (rec.provider_text or "").strip()
            rec.provider_id = self.resolve_provider_by_name(text) if text else False

    @api.depends("bank_name", "bank_branch")
    def _compute_bank_display(self):
        for rec in self:
            name = (rec.bank_name or "").strip()
            branch = (rec.bank_branch or "").strip()
            if branch and name and branch.lower() not in name.lower():
                rec.bank_display = f"{name} - {branch}"
            else:
                rec.bank_display = name or branch

    def _inverse_bank_display(self):
        for rec in self:
            rec.bank_name = (rec.bank_display or "").strip() or False
            rec.bank_branch = False

    def _inverse_payment_info_text(self):
        for rec in self:
            rec.payment_info_manual = rec.payment_info_text


    def _selection_kind_code(self, kind_id):
        if not kind_id:
            return False
        kind = self.env["phan.he.server.kind"].browse(kind_id)
        code = kind.code or False
        allowed = dict(self._fields["server_kind"].selection)
        return code if code in allowed else False

    def _apply_server_kind_vals(self, vals):
        if vals.get("server_kind_id") and "server_kind" not in vals:
            vals["server_kind"] = self._selection_kind_code(vals.get("server_kind_id"))
        elif vals.get("server_kind") and not vals.get("server_kind_id"):
            kind = self.env["phan.he.server.kind"].search(
                [("code", "=", vals["server_kind"])], limit=1
            )
            if kind:
                vals["server_kind_id"] = kind.id

    @api.model_create_multi
    def create(self, vals_list):
        next_stt = self._next_stt()
        Seq = self.env["ir.sequence"]
        for vals in vals_list:
            if not vals.get("stt"):
                vals["stt"] = next_stt
                next_stt += 1
            code = (vals.get("code") or "").strip() if vals.get("code") else ""
            if code:
                vals["code"] = code
            else:
                vals["code"] = Seq.next_by_code("phan.he.service") or "New"
            if "bandwidth" in vals:
                vals["bandwidth"] = self._normalize_bandwidth(vals.get("bandwidth"))
            self._apply_server_kind_vals(vals)
            if vals.get("ops_status") and not vals.get("state"):
                vals["state"] = vals["ops_status"]
            elif vals.get("state") and not vals.get("ops_status"):
                vals["ops_status"] = self._map_state_to_ops(vals["state"])
            else:
                vals.setdefault("ops_status", "active")
                vals.setdefault("state", vals.get("ops_status", "active"))
        records = super().create(vals_list)
        records._bind_invoice_attachments()
        return records

    # ---- Phân quyền xem Password NVR (Cài đặt › Phân quyền Camera › Xem Password NVR) ----
    def _camera_pass_visible(self):
        if self._phan_he_bypass_internet_menus():
            return True
        return self.env["phan.he.module.access"].camera_operation_allowed(["camera_pass_nvr"], "read")

    @api.depends_context("uid")
    def _compute_camera_password_locked(self):
        locked = not self._camera_pass_visible()
        for rec in self:
            rec.camera_password_locked = locked

    def _read_format(self, fnames, load="_classic_read"):
        # read / search_read / web_read đều đi qua đây → che Password NVR cho user không có quyền
        res = super()._read_format(fnames, load)
        if res and "camera_password" in (fnames or ()) and not self._camera_pass_visible():
            for row in res:
                if "camera_password" in row:
                    row["camera_password"] = False
        return res

    def export_data(self, fields_to_export):
        res = super().export_data(fields_to_export)
        if "camera_password" in (fields_to_export or []) and not self._camera_pass_visible():
            idx = list(fields_to_export).index("camera_password")
            for row in res.get("datas") or []:
                if idx < len(row):
                    row[idx] = False
        return res

    def write(self, vals):
        vals = dict(vals)
        # Không có quyền xem Password NVR: bỏ qua giá trị gửi lên (form chỉ có ô trống → không xóa mật khẩu cũ).
        if "camera_password" in vals and not self._camera_pass_visible():
            vals.pop("camera_password")
        if "bandwidth" in vals:
            vals["bandwidth"] = self._normalize_bandwidth(vals.get("bandwidth"))
        self._apply_server_kind_vals(vals)
        if "ops_status" in vals and "state" not in vals:
            vals["state"] = vals["ops_status"]
        elif "state" in vals and "ops_status" not in vals:
            vals["ops_status"] = self._map_state_to_ops(vals["state"])
        # Thanh lý / hủy (hoặc HĐ đã đóng): không cho ghi đè trống NCC / ngày / băng thông.
        _keep = (
            "provider_id",
            "date_start",
            "date_end",
            "bandwidth",
            "contract_amount",
            "package_name",
            "customer_code",
            "usage_address",
        )
        new_ops = vals.get("ops_status") or vals.get("state")
        closing = new_ops in ("liquidated", "cancel", "expired")
        already_closed = any(
            (r.ops_status in ("liquidated", "cancel") or r.state in ("liquidated", "cancel", "expired"))
            for r in self
        )
        if closing or (already_closed and new_ops not in ("active", "suspend", "waiting", "draft")):
            for fname in _keep:
                if fname in vals and not vals.get(fname):
                    vals.pop(fname)
        res = super().write(vals)
        if "invoice_attachment_ids" in vals:
            self._bind_invoice_attachments()
        return res

    def _bind_invoice_attachments(self):
        for rec in self:
            atts = rec.invoice_attachment_ids.filtered(lambda a: not a.res_id or a.res_model != rec._name)
            if atts:
                atts.sudo().write({"res_model": rec._name, "res_id": rec.id})

    def unlink(self):
        Payment = self.env["phan.he.payment"].sudo()
        Invoice = self.env["phan.he.invoice"].sudo()
        self.sudo().write({"next_payment_id": False})
        invoices = Invoice.search([("service_id", "in", self.ids)])
        if invoices:
            invoices.unlink()
        payments = Payment.search([("service_id", "in", self.ids)])
        if payments:
            payments.unlink()
        return super().unlink()

    @api.model
    def _normalize_bandwidth(self, value):
        import re

        text = (value or "").strip()
        if not text:
            return text or False
        if re.search(r"mbps|gbps|kbps|bps", text, flags=re.I):
            return re.sub(r"\s*mbps\b", " Mbps", text, flags=re.I).strip()
        return f"{text} Mbps"

    @api.model
    def _next_stt(self):
        self.env.cr.execute("SELECT COALESCE(MAX(stt), 0) FROM phan_he_service")
        return (self.env.cr.fetchone() or (0,))[0] + 1

    @api.model
    def action_renumber_stt_desc(self):
        """Đánh STT từ lớn → nhỏ theo id (mới nhất = STT lớn nhất)."""
        records = self.with_context(active_test=False).search([], order="id asc")
        total = len(records)
        for idx, rec in enumerate(records):
            # id cũ nhất = 1, id mới nhất = total → list sort stt desc = lớn → nhỏ
            stt_val = idx + 1
            if rec.stt != stt_val:
                rec.stt = stt_val
        return total

    @api.depends("bandwidth")
    def _compute_bandwidth_display(self):
        import re

        for rec in self:
            value = (rec.bandwidth or "").strip()
            if not value:
                rec.bandwidth_display = False
            elif re.search(r"mbps|gbps|kbps|bps", value, flags=re.I):
                rec.bandwidth_display = re.sub(r"\s*mbps\b", " Mbps", value, flags=re.I).strip()
            else:
                rec.bandwidth_display = f"{value} Mbps"

    @api.depends("date_start", "date_end")
    def _compute_duration(self):
        for rec in self:
            if rec.date_start and rec.date_end and rec.date_end >= rec.date_start:
                delta = relativedelta(rec.date_end, rec.date_start)
                parts = []
                if delta.years:
                    parts.append(f"{delta.years} năm")
                if delta.months:
                    parts.append(f"{delta.months} tháng")
                if delta.days or not parts:
                    parts.append(f"{delta.days} ngày")
                rec.duration = " ".join(parts)
            else:
                rec.duration = False

    @api.depends("date_end", "state")
    def _compute_remaining(self):
        """Thời gian còn lại = ngày hết hạn − hôm nay; ≤30 ngày → cảnh báo."""
        today = fields.Date.context_today(self)
        for rec in self:
            if not rec.date_end:
                rec.remaining_days = 0
                rec.remaining_time = False
                rec.alert_level = "ok"
                continue

            days = (rec.date_end - today).days
            rec.remaining_days = days

            if days >= 0:
                rec.remaining_time = f"Còn {days} ngày"
            else:
                rec.remaining_time = f"Quá hạn {abs(days)} ngày"

            if days < 0:
                rec.alert_level = "expired"
            elif days <= 7:
                rec.alert_level = "danger"
            elif days <= 30:
                rec.alert_level = "warn"
            else:
                rec.alert_level = "ok"

    @api.depends("remaining_time", "alert_level")
    def _compute_remaining_alert(self):
        for rec in self:
            if not rec.remaining_time:
                rec.remaining_alert = False
                continue
            rec.remaining_alert = (
                f'<span class="o_phan_he_remaining_alert is-{rec.alert_level}">'
                f'<i class="fa fa-clock-o" title="Thời gian còn lại"/> {rec.remaining_time}</span>'
            )

    @api.depends("name", "code")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = rec.name or rec.code or ""

    def action_submit(self):
        self.write({"state": "waiting"})

    def action_approve(self):
        self.write({"state": "active"})

    def action_suspend(self):
        self.write({"state": "suspend"})

    def action_reactivate(self):
        self.write({"state": "active"})

    def action_expire(self):
        """Giữ tương thích: đánh dấu Thanh lý (không xóa nội dung HĐ)."""
        self.write({"state": "liquidated"})

    def action_liquidate(self):
        """Chỉ đánh dấu thanh lý — giữ NCC / ngày bắt đầu / ngày kết thúc."""
        self.write({"state": "liquidated"})

    def action_cancel(self):
        self.write({"state": "cancel"})

    def action_set_draft(self):
        self.write({"state": "draft"})

    @api.onchange("store_id")
    def _onchange_store_id_address(self):
        if self.store_id and self.store_id.address:
            self.usage_address = self.store_id.address

    @api.onchange("payment_type")
    def _onchange_payment_type(self):
        labels = dict(self._fields["payment_type"].selection or [])
        if self.payment_type:
            self.package_name = labels.get(self.payment_type)

    def action_save_internet_form(self):
        return True

    def action_open_payments(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": "Danh sách thanh toán",
            "res_model": "phan.he.payment",
            "view_mode": "list,form",
            "domain": [("service_id", "=", self.id)],
            "context": {
                "default_service_id": self.id,
                "default_amount": self.next_payment_amount,
                "default_provider_id": self.provider_id.id,
            },
        }

    def action_open_invoices(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": "Hóa đơn",
            "res_model": "phan.he.invoice",
            "view_mode": "list,form",
            "domain": [("service_id", "=", self.id)],
            "context": {"default_service_id": self.id},
        }

    def action_open_documents(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": "Chứng từ",
            "res_model": "phan.he.document",
            "view_mode": "list,form",
            "domain": [("service_id", "=", self.id)],
            "context": {"default_service_id": self.id},
        }

    @api.model
    def _refresh_remaining_days(self):
        """Tính lại «Còn lại» (lưu sẵn) theo ngày hôm nay.

        remaining_days / remaining_time / alert_level chỉ tự tính khi đổi Ngày kết thúc,
        nên phải làm mới mỗi ngày (cron) — nếu không sẽ giữ số ngày của lần sửa cuối.
        """
        recs = self.with_context(active_test=False).sudo().search([("date_end", "!=", False)])
        if recs:
            recs.modified(["date_end"])
            self.env.flush_all()
        return len(recs)

    @api.model
    def _cron_update_alerts(self):
        """Cron hàng ngày: tạo activity cảnh báo sắp hết hạn (không đổi trạng thái)."""
        self._refresh_remaining_days()
        today = fields.Date.context_today(self)
        soon30 = today + relativedelta(days=30)
        for rec in self.search([
            ("state", "in", ("active", "suspend")),
            ("date_end", "!=", False),
            ("date_end", ">=", today),
            ("date_end", "<=", soon30),
        ]):
            days = (rec.date_end - today).days
            summary = f"Hợp đồng sắp hết hạn: {rec.name}"
            note = (
                f"<p><b>{rec.store_id.name}</b><br/>"
                f"Dịch vụ: {rec.service_type_id.name}<br/>"
                f"Ngày hết hạn: {rec.date_end}<br/>"
                f"Còn lại: {days} ngày</p>"
            )
            existing = self.env["mail.activity"].search([
                ("res_model", "=", self._name),
                ("res_id", "=", rec.id),
                ("summary", "=", summary),
                ("activity_type_id", "=", self.env.ref("mail.mail_activity_data_todo").id),
            ], limit=1)
            if not existing:
                rec.activity_schedule(
                    "mail.mail_activity_data_todo",
                    summary=summary,
                    note=note,
                    user_id=rec.create_uid.id or self.env.uid,
                )
        return True

    @api.model
    def get_tracking_mien_stats(self, domain=None):
        """Thống kê theo miền cho header nhóm bảng theo dõi."""
        domain = list(domain or [])
        today = fields.Date.context_today(self)
        soon30 = today + relativedelta(days=30)
        color_map = {
            "BAC": "#ef4444",
            "NAM": "#3b82f6",
            "DTT": "#f59e0b",
            "TRUNG": "#22c55e",
            "VP": "#64748b",
        }
        by_mien = {}
        totals = {
            "count": 0,
            "amount": 0.0,
            "expire_soon": 0,
            "overdue": 0,
        }
        for svc in self.search(domain):
            mid = svc.mien_id.id or 0
            key = str(mid)
            if key not in by_mien:
                mien = svc.mien_id
                code = (mien.code or "").upper() if mien else ""
                by_mien[key] = {
                    "id": mid,
                    "name": (mien.name or "Chưa gán miền").upper() if mid else "CHƯA GÁN MIỀN",
                    "display_name": mien.name or "Chưa gán miền",
                    "code": code,
                    "color": color_map.get(code, "#64748b"),
                    "count": 0,
                    "amount": 0.0,
                    "expire_soon": 0,
                    "overdue": 0,
                }
            row = by_mien[key]
            row["count"] += 1
            totals["count"] += 1

            # Chi phí tháng: cộng mọi HĐ chưa hủy / chưa thanh lý
            is_closed = svc.state in ("cancel", "liquidated")
            if not is_closed:
                pay = float(svc.next_payment_amount or 0.0)
                row["amount"] += pay
                totals["amount"] += pay

            if svc.date_end and not is_closed:
                if svc.date_end < today:
                    row["overdue"] += 1
                    totals["overdue"] += 1
                elif today <= svc.date_end <= soon30 and svc.state == "active":
                    row["expire_soon"] += 1
                    totals["expire_soon"] += 1

        return {"by_mien": by_mien, "totals": totals}

    REGION_COLORS = {
        "NAM": "#2f80ed",
        "DTT": "#f2994a",
        "TRUNG": "#f2994a",
        "BAC": "#27ae60",
        "VP": "#9b51e0",
    }
    REGION_ORDER = ("NAM", "DTT", "BAC", "VP", "TRUNG")

    @api.model
    def _internet_payment_period_bounds(self, year=None, month=None, month_offset=0):
        """Bounds tháng UI. Không truyền year/month → tháng hiện tại + month_offset.

        month_offset=0: Danh sách TT / Xác nhận / Lịch dự kiến (tháng hiện tại)
        """
        today = fields.Date.context_today(self)
        try:
            y = int(year) if year not in (None, False, "") else 0
            m = int(month) if month not in (None, False, "") else 0
        except (TypeError, ValueError):
            y, m = 0, 0
        if y and 1 <= m <= 12:
            period_start = fields.Date.to_date(f"{y}-{m:02d}-01")
        else:
            period_start = today.replace(day=1) + relativedelta(months=int(month_offset or 0))
        period_end = (period_start + relativedelta(months=1)) - relativedelta(days=1)
        return period_start, period_end, today

    @api.model
    def _service_type_code_norm(self, service_type_code=None):
        code = (service_type_code or "internet").strip().lower()
        return code or "internet"

    @api.model
    def _service_type_domain_term(self, service_type_code=None):
        """Điều kiện lọc loại dịch vụ (internet / server / …)."""
        code = self._service_type_code_norm(service_type_code)
        stype = self.env["phan.he.service.type"].search([("code", "=", code)], limit=1)
        if stype:
            return ("service_type_id", "=", stype.id)
        return ("service_type_id.code", "=", code)

    @api.model
    def _internet_payment_need_domain(self, year=None, month=None, service_type_code="internet"):
        """Danh sách TT — đúng tháng chọn + quá hạn các tháng trước.

        Không lấy HĐ tháng sau chỉ vì còn ≤ 30 ngày
        (vd đang xem T9 thì HĐ hết hạn T10 không hiện).
        Chọn T10/T11/T12 vẫn thấy HĐ đến hạn trong đúng tháng đó.
        """
        period_start, period_end, today = self._internet_payment_period_bounds(
            year, month, month_offset=0
        )
        return [
            ("active", "=", True),
            self._service_type_domain_term(service_type_code),
            ("state", "=", "active"),
            "|",
            "|",
            "&", ("date_end", ">=", period_start), ("date_end", "<=", period_end),
            "&", ("next_payment_date", ">=", period_start), ("next_payment_date", "<=", period_end),
            "&", ("date_end", "!=", False), ("date_end", "<", period_start),
        ], period_start, period_end, today

    @api.model
    def _internet_payment_schedule_domain(self, year=None, month=None, service_type_code="internet"):
        """Lịch dự kiến TT — HĐ Đang sử dụng có kỳ / date_end trong tháng chọn + quá hạn.

        Mặc định tháng hiện tại khi không truyền year/month.
        Sang tháng tiếp theo trên bộ lọc thì lấy đúng tháng đó (vd 10/2026 → 11/2026).
        """
        period_start, period_end, today = self._internet_payment_period_bounds(
            year, month, month_offset=0
        )
        return [
            ("active", "=", True),
            self._service_type_domain_term(service_type_code),
            ("state", "=", "active"),
            "|", "|",
            "&", ("date_end", ">=", period_start), ("date_end", "<=", period_end),
            "&", ("next_payment_date", ">=", period_start), ("next_payment_date", "<=", period_end),
            "&", ("date_end", "!=", False), ("date_end", "<", today),
        ], period_start, period_end, today

    @api.model
    def _payment_state_from_due(self, due, today):
        if not due:
            return "pending"
        if due < today:
            return "overdue"
        if due <= today + relativedelta(days=7):
            return "due_soon"
        return "pending"

    @api.model
    def _schedule_due_date(self, service, period_start, period_end, today):
        """Ngày đến hạn hiển thị = cùng logic Lịch TT (next_payment / date_end)."""
        next_due = service.next_payment_date
        end = service.date_end
        if next_due and period_start <= next_due <= period_end:
            return next_due
        if end and period_start <= end <= period_end:
            return end
        if end and end < today:
            return end
        return next_due or end or period_end or today

    @api.model
    def _schedule_period_label(self, service, period_start):
        """Kỳ TT: gói HĐ, hoặc khoảng ngày HĐ — không gắn cứng tháng filter."""
        pkg = (service.package_name or "").strip()
        if pkg:
            return pkg
        start = service.date_start
        end = service.date_end
        if start and end:
            return (
                f"{start.day:02d}/{start.month:02d}/{start.year}"
                f"-{end.day:02d}/{end.month:02d}/{end.year}"
            )
        if end:
            return f"{end.month:02d}/{end.year}"
        return f"{period_start.month:02d}/{period_start.year}"

    @api.model
    def _schedule_payment_vals(self, service, period_start, period_end, today):
        """Giá trị phiếu map từ Lịch TT (HĐ) — nguồn đúng cho Xác nhận TT."""
        due = self._schedule_due_date(service, period_start, period_end, today)
        amount = service.next_payment_amount or service.contract_amount or 0.0
        return {
            "provider_id": service.provider_id.id if service.provider_id else False,
            "date_due": due,
            "amount": amount,
            "payment_state": self._payment_state_from_due(due, today),
            "period": self._schedule_period_label(service, period_start),
        }

    @api.model
    def _ensure_open_payment_for_service(self, service, period_start, period_end, today, create_missing=True):
        """Lấy phiếu chưa TT cho HĐ Lịch TT (không đụng state HĐ).

        - Có phiếu unpaid → sync + trả về.
        - Đã có phiếu paid đúng hạn kỳ → không tạo lại (để Xác nhận TT ẩn cửa hàng).
        - Chưa có phiếu → tạo mới nếu create_missing.
        """
        Payment = self.env["phan.he.payment"]
        schedule = self._schedule_payment_vals(service, period_start, period_end, today)
        unpaid = service.payment_ids.filtered(
            lambda p: p.active and p.payment_state not in ("paid", "cancel")
        ).sorted(key=lambda p: (p.date_due or today, p.id))
        if unpaid:
            pay = unpaid[0]
            vals = {}
            if schedule["date_due"] and pay.date_due != schedule["date_due"]:
                vals["date_due"] = schedule["date_due"]
            if schedule["provider_id"] and pay.provider_id.id != schedule["provider_id"]:
                vals["provider_id"] = schedule["provider_id"]
            if schedule["amount"] and float(pay.amount or 0) != float(schedule["amount"] or 0):
                vals["amount"] = schedule["amount"]
            if schedule["period"] and (pay.period or "").strip() != schedule["period"]:
                vals["period"] = schedule["period"]
            new_state = schedule["payment_state"]
            if pay.payment_state not in ("paid", "cancel") and pay.payment_state != new_state:
                vals["payment_state"] = new_state
            if vals:
                pay.write(vals)
            return pay

        if self._payment_confirm_already_paid(service, period_start, period_end, schedule):
            return Payment.browse()
        if not create_missing:
            return Payment.browse()
        return Payment.create({
            "service_id": service.id,
            **schedule,
        })

    @api.model
    def _payment_confirm_already_paid(self, service, period_start, period_end, schedule=None):
        """True nếu cửa hàng đã xác nhận TT kỳ hiện tại (ẩn khỏi bảng Xác nhận)."""
        today = fields.Date.context_today(self)
        if schedule is None:
            schedule = self._schedule_payment_vals(service, period_start, period_end, today)
        due = schedule.get("date_due")
        end = service.date_end
        paid = service.payment_ids.filtered(
            lambda p: p.active and p.payment_state == "paid"
        )
        if not paid:
            return False
        same_cycle = paid.filtered(
            lambda p: (due and p.date_due == due)
            or (end and p.date_due == end)
            or (p.date_due and period_start <= p.date_due <= period_end)
            or (p.date_paid and period_start <= p.date_paid <= period_end)
        )
        if same_cycle:
            return True
        latest_due = max((p.date_due for p in paid if p.date_due), default=None)
        if latest_due and due and due <= latest_due:
            return True
        if latest_due and end and latest_due >= end:
            return True
        return False

    @api.model
    def _service_needs_payment_confirm(self, service, period_start, period_end, today):
        """Cần hiện trên Xác nhận TT: thuộc Lịch TT và chưa paid kỳ này."""
        unpaid = service.payment_ids.filtered(
            lambda p: p.active and p.payment_state not in ("paid", "cancel")
        )
        if unpaid:
            return True
        schedule = self._schedule_payment_vals(service, period_start, period_end, today)
        if self._payment_confirm_already_paid(service, period_start, period_end, schedule):
            return False
        return True

    @api.model
    def get_payment_confirm_board(self, year=None, month=None, search="", service_type_code="internet"):
        """Xác nhận TT = cùng tháng / cùng bộ HĐ Lịch TT, chỉ HĐ chưa xác nhận TT.

        Sau khi bấm xác nhận (phiếu → paid) cửa hàng biến mất khỏi bảng này.
        """
        payload = self.search_internet_payment_period(
            year, month, search, mode="schedule", service_type_code=service_type_code
        )
        period_start = fields.Date.to_date(payload["period_start"])
        period_end = fields.Date.to_date(payload["period_end"])
        today = fields.Date.context_today(self)
        rows = []
        for svc_row in payload.get("records") or []:
            svc = self.browse(svc_row["id"])
            if not svc.exists():
                continue
            if not self._service_needs_payment_confirm(svc, period_start, period_end, today):
                continue
            pay = self._ensure_open_payment_for_service(
                svc, period_start, period_end, today, create_missing=True
            )
            if not pay:
                continue
            amount = svc_row.get("next_payment_amount") or svc_row.get("contract_amount") or 0.0
            due = pay.date_due or self._schedule_due_date(svc, period_start, period_end, today)
            row = dict(svc_row)
            row.update({
                "payment_id": pay.id,
                "forecast_amount": amount,
                "date_due": fields.Date.to_string(due) if due else False,
                "payment_state": pay.payment_state or self._payment_state_from_due(due, today),
                "period": pay.period or self._schedule_period_label(svc, period_start),
                "amount": pay.amount or amount,
            })
            rows.append(row)

        def _sort_key(row):
            end = str(row.get("date_end") or "")[:10]
            due = str(row.get("date_due") or "")[:10]
            overdue_first = 0 if (end and end < str(today)) else 1
            return (overdue_first, due or end, row.get("id") or 0)

        rows.sort(key=_sort_key)
        return {
            "records": rows,
            "total": len(rows),
            "year": payload.get("year") or period_start.year,
            "month": payload.get("month") or period_start.month,
            "period_start": payload.get("period_start"),
            "period_end": payload.get("period_end"),
        }

    @api.model
    def get_internet_alert_counts(self, year=None, month=None, service_type_code="internet"):
        """Số HĐ / phiếu thanh toán hiển thị badge sidebar (Internet / Máy chủ…).

        year/month: tháng đang chọn.
        Danh sách TT / Xác nhận: mặc định tháng hiện tại; cửa hàng cần TT (≤30 ngày hoặc quá hạn).
        Lịch dự kiến TT: mặc định tháng hiện tại; theo tháng chọn + quá hạn.
        """
        today = fields.Date.context_today(self)
        soon30 = today + relativedelta(days=30)
        stype_code = self._service_type_code_norm(service_type_code)
        inet_base = [
            ("active", "=", True),
            self._service_type_domain_term(stype_code),
        ]
        list_active = self.search_count(inet_base + [("state", "=", "active")])
        list_suspend = self.search_count(inet_base + [
            "|",
            ("state", "=", "suspend"),
            ("ops_status", "=", "suspend"),
        ])
        list_liquidated = self.search_count(inet_base + [
            "|",
            ("state", "in", ["liquidated", "cancel"]),
            ("ops_status", "=", "liquidated"),
        ])
        expire_soon = self.search_count(inet_base + [
            ("state", "=", "active"),
            ("date_end", "!=", False),
            ("date_end", ">=", today),
            ("date_end", "<=", soon30),
        ])
        overdue = self.search_count(inet_base + [
            ("state", "=", "active"),
            ("date_end", "!=", False),
            ("date_end", "<", today),
        ])
        need_domain, period_start, period_end, today = self._internet_payment_need_domain(
            year, month, service_type_code=stype_code
        )
        payment_need = self.search_count(need_domain)
        # Xác nhận = subset Lịch TT chưa đánh dấu paid kỳ hiện tại
        confirm_pending = sum(
            1
            for svc in self.search(need_domain)
            if self._service_needs_payment_confirm(svc, period_start, period_end, today)
        )
        forecast_domain, _ps2, _pe2, _td2 = self._internet_payment_schedule_domain(
            service_type_code=stype_code
        )
        payment_forecast = self.search_count(forecast_domain)
        counts = {
            "list_active": list_active,
            "list_suspend": list_suspend,
            "list_liquidated": list_liquidated,
            "expire_soon": expire_soon,
            "overdue_contract": overdue,
            "payment_schedule": payment_need,
            "payment_confirm": confirm_pending,
            "payment_forecast": payment_forecast,
            "alert_count": expire_soon + overdue,
            "payment_period_year": period_start.year,
            "payment_period_month": period_start.month,
        }
        if stype_code == "server":
            counts["srv_active"] = list_active
            counts["srv_suspend"] = list_suspend
            counts["srv_liquidated"] = list_liquidated
        return counts

    @api.model
    def get_dashboard_data(
        self, month=None, year=None, region_id=None, store_id=None, service_type_code="internet"
    ):
        """Dashboard chi phí (Internet / Máy chủ…): lọc tháng/năm + miền + cửa hàng."""
        today = fields.Date.context_today(self)
        stype_code = self._service_type_code_norm(service_type_code)
        # Gọi cũ: get_dashboard_data("2026-09", region)
        if isinstance(month, str):
            extra_region = year
            year, month = self._parse_dash_month(month, today)
            if region_id in (None, False, "", "all") and extra_region not in (None, False):
                if not isinstance(extra_region, int) or extra_region < 1000:
                    region_id = extra_region
        else:
            if not year:
                year = today.year
            if not month:
                month = today.month
            year = int(year)
            month = int(month)

        region_id = self._dash_int(region_id)
        store_id = self._dash_int(store_id)

        m_start = fields.Date.to_date(f"{year}-{month:02d}-01")
        m_end = m_start + relativedelta(months=1, days=-1)
        prev_start = m_start - relativedelta(months=1)
        prev_end = m_start - relativedelta(days=1)

        base = self._dash_base_domain(region_id, store_id, service_type_code=stype_code)
        miens = self.env["phan.he.mien"].search([("active", "=", True)])
        mien_meta = self._dash_mien_meta(miens)

        # Tổng quan tháng = cùng Kỳ/Tổng với Báo cáo → Chi phí tháng
        month_recs = self.search_month_cost_ky(
            year, month, extra_domain=base, service_type_code=stype_code
        )
        month_total = sum(self._month_ky_period_amount(r) for r in month_recs)

        # Bảng miền (Nam/ĐTT/Bắc/VP): cùng tập Danh sách thanh toán
        # (date_end ≤ today+30 hoặc quá hạn) — không chỉ HĐ có date_end trong tháng.
        cal_year, cal_month = today.year, today.month
        pay_domain, _ps, _pe, _td = self._internet_payment_need_domain(
            cal_year, cal_month, service_type_code=stype_code
        )
        pay_extra = []
        if store_id:
            pay_extra.append(("store_id", "=", store_id))
        elif region_id:
            pay_extra.append(("mien_id", "=", region_id))
        pay_list_recs = self.search(
            list(pay_domain) + pay_extra, order="date_end asc, id asc"
        )
        by_rows, due_sum = self._dash_group_payment_list_rows(
            pay_list_recs, service_type_code=stype_code
        )
        # Biểu đồ: T1→T12 năm lịch; chỉ có số liệu đến tháng hiện tại
        # (vd đang T9/2026 thì T10–T12 = 0). Nguồn = Danh sách thanh toán.
        month_day_chart = self._dash_build_year_month_chart(
            cal_year,
            mien_meta,
            store_id=store_id,
            region_id=region_id,
            service_type_code=stype_code,
        )

        prev_recs = self.search_month_cost_ky(
            prev_start.year,
            prev_start.month,
            extra_domain=base,
            service_type_code=stype_code,
        )
        month_delta = self._dash_delta(
            month_total,
            sum(self._month_ky_period_amount(r) for r in prev_recs),
        )

        # Sparkline: phân bổ các kỳ tháng N theo tuần (cùng nguồn Chi phí tháng)
        month_weeks = []
        day = m_start
        w = 1
        week_slots = []
        while day <= m_end:
            week_end = min(day + relativedelta(days=6), m_end)
            week_slots.append((w, day, week_end))
            day = week_end + relativedelta(days=1)
            w += 1
        week_amts = [0.0] * len(week_slots)
        last_i = len(week_slots) - 1
        for rec in month_recs:
            amt = self._month_ky_period_amount(rec)
            de = rec.date_end
            placed = False
            if de:
                for i, (_wn, d0, d1) in enumerate(week_slots):
                    if d0 <= de <= d1:
                        week_amts[i] += amt
                        placed = True
                        break
                if not placed and de < m_start and last_i >= 0:
                    week_amts[0] += amt
                    placed = True
            if not placed and last_i >= 0:
                week_amts[last_i] += amt
        for i, (wn, d0, _d1) in enumerate(week_slots):
            month_weeks.append({
                "key": f"W{wn}",
                "label": f"Tuần {wn}",
                "full": f"{d0.day:02d}/{d0.month:02d}",
                "amount": week_amts[i],
            })

        # Xu hướng 6 tháng — mỗi tháng = Tổng chi phí tháng (Báo cáo)
        trend = []
        for i in range(5, -1, -1):
            ts = m_start - relativedelta(months=i)
            trend.append({
                "key": f"{ts.year}-{ts.month:02d}",
                "label": f"Th{ts.month}",
                "full": f"{ts.month:02d}/{ts.year}",
                "amount": self.sum_month_cost_ky(
                    ts.year, ts.month, extra_domain=base, service_type_code=stype_code
                ),
            })

        region_rows = []
        ky_sum = {}
        for rec in month_recs:
            mid = rec.mien_id.id or 0
            ky_sum[mid] = ky_sum.get(mid, 0.0) + self._month_ky_period_amount(rec)
        for m in mien_meta:
            mid = m["id"]
            amt = float(ky_sum.get(mid, 0.0) or 0.0)
            prev_amt = sum(
                self._month_ky_period_amount(r)
                for r in prev_recs
                if (r.mien_id.id or 0) == mid
            )
            cnt = len([r for r in month_recs if (r.mien_id.id or 0) == mid])
            pct = round((amt / month_total) * 100, 1) if month_total else 0.0
            region_rows.append({
                **m,
                "amount": amt,
                "pct": pct,
                "count": cnt,
                "delta": self._dash_delta(amt, prev_amt),
            })
        if month_total and region_rows:
            drift = round(100.0 - sum(r["pct"] for r in region_rows), 1)
            if drift:
                region_rows[0]["pct"] = round(region_rows[0]["pct"] + drift, 1)

        year_history = {}
        year_rows_by_year = {}
        year_bars = []
        # Biểu đồ Chi phí theo năm: bắt đầu từ năm hiện tại (không lùi 2023, 2024, 2025)
        ys = fields.Date.to_date(f"{year}-01-01")
        ye = fields.Date.to_date(f"{year}-12-31")
        y_recs = self.search(base + self._dash_cost_domain(ys, ye), order="id desc")
        y_rows, y_sum = self._dash_group_due_stores(y_recs, service_type_code=stype_code)
        year_history[year] = y_sum
        year_rows_by_year[year] = y_rows
        year_bars.append({
            "year": year,
            "amount": self._dash_mien_total(y_sum, mien_meta),
            "is_current": True,
        })
        prev_y = year - 1
        prev_recs_y = self.search(
            base + self._dash_cost_domain(
                fields.Date.to_date(f"{prev_y}-01-01"),
                fields.Date.to_date(f"{prev_y}-12-31"),
            ),
            order="id desc",
        )
        _prev_rows, prev_sum = self._dash_group_due_stores(
            prev_recs_y, service_type_code=stype_code
        )
        cur_year = year_bars[-1]["amount"] if year_bars else 0.0
        prev_year_amt = self._dash_mien_total(prev_sum, mien_meta)
        year_delta = self._dash_delta(cur_year, prev_year_amt)
        year_by_rows = year_rows_by_year.get(year, {})
        year_sum = year_history.get(year, {})

        usage_rows = self.read_group(
            base, ["id:count"], ["ops_status"]
        )
        usage_map = {r.get("ops_status") or "": r.get("ops_status_count") or r.get("id_count") or 0 for r in usage_rows}
        # Odoo read_group count key is typically ops_status_count
        def _cnt(key):
            for row in usage_rows:
                if (row.get("ops_status") or "") == key:
                    for k, v in row.items():
                        if k.endswith("_count") and k != "__count":
                            return int(v or 0)
                    return int(row.get("__count") or 0)
            return 0

        n_active = _cnt("active")
        n_suspend = _cnt("suspend")
        n_liq = _cnt("liquidated")
        total_cnt = sum(_cnt(k) for k in ("active", "suspend", "liquidated", "expired")) or (
            n_active + n_suspend + n_liq
        )
        if not total_cnt:
            total_cnt = n_active + n_suspend + n_liq
        active_pct = round((n_active / total_cnt) * 100) if total_cnt else 0

        # Widget 6: T1 → tháng đang chọn — mỗi cột = Chi phí tháng
        month_bars = []
        for mo in range(1, month + 1):
            month_bars.append({
                "month": mo,
                "label": f"T{mo}",
                "amount": self.sum_month_cost_ky(
                    year, mo, extra_domain=base, service_type_code=stype_code
                ),
            })

        detail_tables = []
        for m in mien_meta:
            rows = by_rows.get(m["id"], [])
            spark = []
            for i in range(3, -1, -1):
                ts = m_start - relativedelta(months=i)
                spark.append({
                    "key": f"{ts.year}-{ts.month:02d}",
                    "amount": self.sum_month_cost_ky(
                        ts.year,
                        ts.month,
                        extra_domain=self._dash_base_domain(
                            m["id"], store_id, service_type_code=stype_code
                        ),
                        service_type_code=stype_code,
                    ),
                })
            spark_max = max((s["amount"] for s in spark), default=1) or 1
            for item in spark:
                item["pct"] = max(8, round((item["amount"] / spark_max) * 100)) if item["amount"] else 8
            y_amt = float(year_sum.get(m["id"], 0.0) or 0.0)
            py_amt = float(year_history.get(year - 1, {}).get(m["id"], 0.0) or 0.0)
            year_spark = []
            for y in range(year - 3, year + 1):
                year_spark.append({
                    "key": str(y),
                    "amount": float(year_history.get(y, {}).get(m["id"], 0.0) or 0.0),
                })
            ys_max = max((s["amount"] for s in year_spark), default=1) or 1
            for item in year_spark:
                item["pct"] = max(8, round((item["amount"] / ys_max) * 100)) if item["amount"] else 8
            detail_tables.append({
                **m,
                "amount": float(due_sum.get(m["id"], 0.0) or 0.0),
                "delta": 0.0,
                "count": len(rows),
                "rows": rows,
                "spark": spark,
                "year_amount": y_amt,
                "year_delta": self._dash_delta(y_amt, py_amt),
                "year_count": len(year_by_rows.get(m["id"], [])),
                "year_spark": year_spark,
                "year_rows": rows[:8],
            })

        Store = self.env["phan.he.store"]
        store_dom = []
        if "active" in Store._fields:
            store_dom.append(("active", "=", True))
        if region_id:
            store_dom.append(("mien_id", "=", region_id))
        stores = Store.search(store_dom, limit=500, order="name")
        store_options = [{"id": "all", "name": "Tất cả cửa hàng"}] + [
            {"id": s.id, "name": s.name} for s in stores
        ]

        month_options = []
        for i in range(0, 18):
            dt = today.replace(day=1) - relativedelta(months=i)
            month_options.append({
                "value": f"{dt.year}-{dt.month:02d}",
                "label": f"Tháng {dt.month}/{dt.year}",
            })

        result = {
            "user_name": self.env.user.name or "Admin",
            "service_type_code": stype_code,
            "selected_month": f"{year}-{month:02d}",
            "selected_month_label": f"Tháng {month}/{year}",
            "selected_year": year,
            "selected_region": region_id or "all",
            "selected_store": store_id or "all",
            "month_total": month_total,
            "month_delta": month_delta,
            "month_weeks": month_weeks,
            "trend": trend,
            "regions": region_rows,
            "region_options": [{"id": "all", "name": "Tất cả khu vực"}] + [
                {"id": m["id"], "name": m["name"]} for m in mien_meta
            ],
            "store_options": store_options,
            "year_total": cur_year,
            "year_delta": year_delta,
            "year_bars": year_bars,
            "month_bars": month_bars,
            "month_day_chart": month_day_chart,
            "usage": {
                "active_pct": active_pct,
                "active": n_active,
                "suspend": n_suspend,
                "liquidated": n_liq,
                "total": total_cnt,
            },
            "kpis": region_rows,
            "detail_tables": detail_tables,
            "month_options": month_options,
            "updated_at": fields.Datetime.context_timestamp(
                self, fields.Datetime.now()
            ).strftime("%H:%M %d/%m/%Y"),
            **self.get_internet_alert_counts(service_type_code=stype_code),
        }
        if stype_code == "server":
            all_server = self.search([
                ("active", "=", True),
                self._service_type_domain_term("server"),
            ])
            result["server_inventory"] = self.env["phan.he.dashboard"]._server_inventory(
                all_server
            )
        if stype_code == "internet":
            result["ov"] = self._dash_build_inet_overview(
                result,
                month_recs=month_recs,
                prev_recs=prev_recs,
                mien_meta=mien_meta,
                year=year,
                month=month,
                base=base,
                stype_code=stype_code,
            )
        return result

    @api.model
    def _dash_build_inet_overview(
        self,
        data,
        month_recs=None,
        prev_recs=None,
        mien_meta=None,
        year=None,
        month=None,
        base=None,
        stype_code="internet",
    ):
        """Payload bố cục Tổng quan Internet theo mockup."""
        month_recs = month_recs or self.browse()
        prev_recs = prev_recs or self.browse()
        mien_meta = mien_meta or []
        year = int(year or fields.Date.context_today(self).year)
        month = int(month or 1)
        base = list(base or [])
        regions = data.get("regions") or []
        month_total = float(data.get("month_total") or 0.0)
        year_total = float(data.get("year_total") or 0.0)
        month_delta = float(data.get("month_delta") or 0.0)
        year_delta = float(data.get("year_delta") or 0.0)
        usage = data.get("usage") or {}
        lines = int(usage.get("total") or 0)
        new_lines = max(0, int(usage.get("active") or 0) - max(0, lines - 5))

        # Dự báo cuối năm + ngân sách (ước lượng từ lũy kế)
        forecast = round(year_total / month * 12.0, 0) if month else year_total
        budget = round(max(forecast * 1.08, year_total * 1.15, 1.0), 0)
        remaining = max(0.0, budget - year_total)
        budget_used_pct = round(year_total * 100.0 / budget, 1) if budget else 0.0
        remaining_pct = round(remaining * 100.0 / budget, 1) if budget else 0.0
        expire_soon = int(data.get("expire_soon") or 0)
        overdue = int(data.get("overdue_contract") or 0)
        high_delta = sum(1 for r in regions if float(r.get("delta") or 0) >= 10)
        alert_n = expire_soon + overdue + high_delta

        kpi6 = [
            {
                "id": "month",
                "label": "Chi phí tháng này",
                "value": month_total,
                "tone": "blue",
                "icon": "fa-database",
                "hint": f"{'+' if month_delta >= 0 else ''}{str(month_delta).replace('.', ',')}% so với tháng trước",
                "hint_tone": "up" if month_delta >= 0 else "down",
            },
            {
                "id": "ytd",
                "label": "Chi phí lũy kế năm",
                "value": year_total,
                "tone": "green",
                "icon": "fa-calendar",
                "hint": f"{'+' if year_delta >= 0 else ''}{str(year_delta).replace('.', ',')}% so với cùng kỳ năm trước",
                "hint_tone": "up" if year_delta >= 0 else "down",
            },
            {
                "id": "forecast",
                "label": "Dự báo chi phí cuối năm",
                "value": forecast,
                "tone": "purple",
                "icon": "fa-bar-chart",
                "hint": f"{str(budget_used_pct).replace('.', ',')}% ngân sách năm",
                "hint_tone": "muted",
            },
            {
                "id": "remain",
                "label": "Ngân sách năm còn lại",
                "value": remaining,
                "tone": "orange",
                "icon": "fa-money",
                "hint": f"{str(remaining_pct).replace('.', ',')}% tổng ngân sách",
                "hint_tone": "muted",
            },
            {
                "id": "lines",
                "label": "Tổng số đường truyền",
                "value": lines,
                "tone": "teal",
                "icon": "fa-sitemap",
                "hint": f"+{new_lines} đường truyền mới" if new_lines else "Ổn định",
                "hint_tone": "up" if new_lines else "muted",
                "is_count": True,
            },
            {
                "id": "alerts",
                "label": "Đường truyền cần xử lý",
                "value": alert_n,
                "tone": "red",
                "icon": "fa-exclamation-triangle",
                "hint": f"{expire_soon} sắp hết hạn | {high_delta} chi phí tăng cao",
                "hint_tone": "down" if alert_n else "muted",
                "is_count": True,
            },
        ]

        # So sánh miền: tháng này vs tháng trước
        prev_sum = {}
        for rec in prev_recs:
            mid = rec.mien_id.id or 0
            prev_sum[mid] = prev_sum.get(mid, 0.0) + self._month_ky_period_amount(rec)
        region_compare_rows = []
        for r in regions:
            mid = r.get("id") or 0
            this_m = float(r.get("amount") or 0.0)
            last_m = float(prev_sum.get(mid, 0.0) or 0.0)
            diff = this_m - last_m
            pct = round(diff * 100.0 / abs(last_m), 1) if last_m else (100.0 if this_m else 0.0)
            region_compare_rows.append({
                "id": mid,
                "name": r.get("short") or r.get("name") or "",
                "full_name": r.get("name") or "",
                "color": r.get("color") or "#94a3b8",
                "this_month": this_m,
                "last_month": last_m,
                "diff": diff,
                "pct": pct,
            })

        # Chi phí theo năm (đường T1–T12, 3 năm)
        year_labels = [f"T{i}" for i in range(1, 13)]
        year_series = []
        palette_years = {
            year - 2: "#94a3b8",
            year - 1: "#2563eb",
            year: "#f59e0b",
        }
        for y in (year - 2, year - 1, year):
            amounts = []
            for mo in range(1, 13):
                if y == year and mo > month:
                    # Dự báo các tháng còn lại = trung bình các tháng đã có
                    done = [a for a in amounts if a]
                    avg = (sum(done) / len(done)) if done else 0.0
                    amounts.append(round(avg, 0))
                else:
                    amounts.append(round(self.sum_month_cost_ky(
                        y, mo, extra_domain=base, service_type_code=stype_code
                    ), 0))
            year_series.append({
                "year": y,
                "label": f"{y}" + (" (dự báo)" if y == year else ""),
                "color": palette_years.get(y, "#64748b"),
                "dashed": y == year,
                "amounts": amounts,
            })

        # Donut nhà cung cấp
        prov_sum = {}
        for rec in month_recs:
            pname = (rec.provider_id.name if rec.provider_id else "") or "Khác"
            prov_sum[pname] = prov_sum.get(pname, 0.0) + self._month_ky_period_amount(rec)
        prov_colors = ["#2563eb", "#f59e0b", "#22c55e", "#94a3b8", "#8b5cf6", "#14b8a6"]
        prov_items = sorted(prov_sum.items(), key=lambda x: x[1], reverse=True)
        if len(prov_items) > 4:
            head = prov_items[:3]
            other = sum(v for _, v in prov_items[3:])
            prov_items = head + [("Khác", other)]
        providers = []
        for i, (name, amt) in enumerate(prov_items):
            providers.append({
                "id": i + 1,
                "name": name,
                "amount": amt,
                "pct": round(amt * 100.0 / month_total, 1) if month_total else 0.0,
                "color": prov_colors[i % len(prov_colors)],
            })

        # Hiệu suất sử dụng
        Store = self.env["phan.he.store"]
        efficiency = []
        for r in regions:
            mid = r.get("id") or 0
            store_dom = [("mien_id", "=", mid)]
            if "active" in Store._fields:
                store_dom.append(("active", "=", True))
            n_stores = Store.search_count(store_dom)
            n_lines = int(r.get("count") or 0)
            amt = float(r.get("amount") or 0.0)
            efficiency.append({
                "id": mid,
                "name": r.get("short") or r.get("name") or "",
                "stores": n_stores,
                "lines": n_lines,
                "cost_per_line": round(amt / n_lines, 0) if n_lines else 0.0,
                "cost_per_store": round(amt / n_stores, 0) if n_stores else 0.0,
            })

        # Dự báo dòng tiền 12 tháng
        labels_cf = [f"T{i}" for i in range(1, 13)]
        actual_cf = []
        projected_cf = []
        done_amts = []
        for mo in range(1, 13):
            if mo <= month:
                amt = float(self.sum_month_cost_ky(
                    year, mo, extra_domain=base, service_type_code=stype_code
                ) or 0.0)
                actual_cf.append(amt)
                projected_cf.append(0.0)
                if amt:
                    done_amts.append(amt)
            else:
                avg = (sum(done_amts) / len(done_amts)) if done_amts else 0.0
                actual_cf.append(0.0)
                projected_cf.append(round(avg, 0))
        actual_sum = sum(actual_cf)
        projected_sum = sum(projected_cf)
        payable = float(sum(
            float(t.get("amount") or 0.0) for t in (data.get("detail_tables") or [])
        ) or 0.0)
        cashflow = {
            "labels": labels_cf,
            "actual": actual_cf,
            "projected": projected_cf,
            "summary": {
                "total_12m": round(actual_sum + projected_sum, 0),
                "actual": round(actual_sum, 0),
                "payable": round(payable, 0),
                "remaining_proj": round(projected_sum, 0),
            },
        }

        # Kế hoạch ngân sách năm sau
        next_budget = []
        for r in regions:
            y_amt = 0.0
            for t in data.get("detail_tables") or []:
                if t.get("id") == r.get("id"):
                    y_amt = float(t.get("year_amount") or 0.0)
                    break
            if not y_amt:
                # scale month * 12
                y_amt = float(r.get("amount") or 0.0) * (12.0 / max(month, 1))
            plan = round(y_amt * 1.08, 0)
            diff = plan - y_amt
            pct = round(diff * 100.0 / y_amt, 1) if y_amt else 0.0
            next_budget.append({
                "id": r.get("id"),
                "name": r.get("short") or r.get("name") or "",
                "forecast": round(y_amt, 0),
                "plan": plan,
                "diff": round(diff, 0),
                "pct": pct,
            })

        alerts = []
        for r in region_compare_rows:
            if r["pct"] >= 8 and r["this_month"] > 0:
                alerts.append({
                    "tone": "red" if r["pct"] >= 12 else "orange",
                    "icon": "fa-arrow-up",
                    "title": f"{r['full_name'] or r['name']} tăng {r['pct']}%",
                    "text": f"Chi phí tháng này {self._format_ov_money(r['this_month'])} (+{self._format_ov_money(r['diff'])}).",
                })
        if expire_soon:
            alerts.append({
                "tone": "orange",
                "icon": "fa-clock-o",
                "title": f"{expire_soon} đường truyền sắp hết hạn",
                "text": "Trong 30 ngày tới — cần gia hạn / đàm phán lại.",
            })
        if overdue:
            alerts.append({
                "tone": "red",
                "icon": "fa-exclamation-circle",
                "title": f"{overdue} hợp đồng quá hạn",
                "text": "Cần xử lý thanh toán / gia hạn ngay.",
            })
        if not alerts:
            alerts.append({
                "tone": "blue",
                "icon": "fa-check-circle",
                "title": "Không có cảnh báo bất thường",
                "text": "Chi phí và gia hạn đang trong ngưỡng ổn định.",
            })
        alerts = alerts[:5]

        return {
            "kpi6": kpi6,
            "region_compare": {
                "labels": [r["name"] for r in region_compare_rows],
                "this_month": [r["this_month"] for r in region_compare_rows],
                "last_month": [r["last_month"] for r in region_compare_rows],
                "rows": region_compare_rows,
            },
            "year_lines": {
                "labels": year_labels,
                "series": year_series,
            },
            "providers": providers,
            "efficiency": efficiency,
            "cashflow": cashflow,
            "next_budget": next_budget,
            "alerts": alerts,
            "period_options": [
                {"id": "month", "name": "Tháng"},
                {"id": "quarter", "name": "Quý"},
                {"id": "year", "name": "Năm"},
            ],
        }

    @api.model
    def _format_ov_money(self, value):
        try:
            n = int(round(float(value or 0)))
        except (TypeError, ValueError):
            n = 0
        return f"{n:,}".replace(",", ".") + " đ"

    @api.model
    def _dash_int(self, value):
        if value in (None, False, "", "all", "0", 0, "false"):
            return False
        try:
            return int(value)
        except (TypeError, ValueError):
            mien = self.env["phan.he.mien"].search(
                [("code", "=", str(value).upper())], limit=1
            )
            return mien.id or False

    @api.model
    def _internet_period_bounds(self, period):
        today = fields.Date.context_today(self)
        year = today.year
        month = today.month
        if period in ("month", "report_month"):
            start = today.replace(day=1)
            end = (start + relativedelta(months=1)) - relativedelta(days=1)
            return start, end
        if period in ("quarter", "report_quarter"):
            q_start_month = ((month - 1) // 3) * 3 + 1
            start = today.replace(month=q_start_month, day=1)
            end = (start + relativedelta(months=3)) - relativedelta(days=1)
            return start, end
        start = today.replace(month=1, day=1)
        end = today.replace(month=12, day=31)
        return start, end

    @api.model
    def internet_board_domain(self, filter_code="all", service_type_code="internet"):
        """Domain danh sách dịch vụ — mọi filter từ model HĐ (bảng chính Đang sử dụng).

        - active: Đang sử dụng (master)
        - suspend / liquidated: cùng bảng HĐ, lọc trạng thái
        - payment_* / expired: subset của Đang sử dụng theo ngày TT / quá hạn
        """
        today = fields.Date.context_today(self)
        soon30 = today + relativedelta(days=30)
        domain = [
            ("active", "=", True),
            self._service_type_domain_term(service_type_code),
        ]
        code = filter_code or "all"
        if code == "active":
            domain.append(("state", "=", "active"))
        elif code in ("suspend", "paused"):
            domain += [
                "|",
                ("state", "=", "suspend"),
                ("ops_status", "=", "suspend"),
            ]
        elif code == "liquidated":
            domain += [
                "|",
                ("state", "in", ("liquidated", "cancel")),
                ("ops_status", "=", "liquidated"),
            ]
        elif code == "expire_soon":
            domain += [
                ("state", "=", "active"),
                ("date_end", ">=", today),
                ("date_end", "<=", soon30),
            ]
        elif code == "expired":
            # Quá hạn = Đang sử dụng + date_end đã qua
            domain += [
                ("state", "=", "active"),
                ("date_end", "<", today),
            ]
        elif code in ("payment_due", "payment_schedule"):
            # Danh sách TT: đúng tháng hiện tại + quá hạn các tháng trước
            need_domain, _ps, _pe, _td = self._internet_payment_need_domain()
            return need_domain
        elif code == "payment_forecast":
            # Dự kiến: theo tháng chọn (+ quá hạn)
            pay_domain, _ps, _pe, _td = self._internet_payment_schedule_domain()
            return pay_domain
        elif code in ("month", "quarter", "year", "report_month", "report_quarter", "report_year"):
            start, end = self._internet_period_bounds(code)
            domain += self._dash_overlap(start, end)
        return domain

    @api.model
    def search_internet_payment_period(
        self, year=None, month=None, search="", region=False, mode="schedule", service_type_code="internet"
    ):
        """API Danh sách TT (mode=schedule) / Lịch dự kiến TT (mode=forecast).

        schedule: cần TT = date_end còn ≤30 ngày hoặc quá hạn; tháng UI = tháng hiện tại.
        forecast: HĐ có kỳ/date_end trong tháng chọn + quá hạn; mặc định tháng hiện tại.
        """
        if mode == "forecast":
            domain, period_start, period_end, _today = self._internet_payment_schedule_domain(
                year, month, service_type_code=service_type_code
            )
        else:
            domain, period_start, period_end, _today = self._internet_payment_need_domain(
                year, month, service_type_code=service_type_code
            )
        if region:
            domain = list(domain) + [("store_mien", "=", region)]
        q = (search or "").strip()
        if q:
            domain = list(domain) + [
                "|", "|", "|",
                ("name", "ilike", q),
                ("code", "ilike", q),
                ("customer_code", "ilike", q),
                ("store_id.name", "ilike", q),
            ]
        fields_list = [
            "name", "code", "customer_code", "store_id", "provider_id",
            "date_start", "date_end", "bandwidth", "contract_amount",
            "ops_status", "state", "store_mien", "next_payment_amount",
            "next_payment_date", "note", "invoice_filename",
        ]
        rows = self.search_read(
            domain,
            fields_list,
            order="date_end asc, id desc",
            limit=2000,
        )
        return {
            "records": rows,
            "total": len(rows),
            "year": period_start.year,
            "month": period_start.month,
            "period_start": str(period_start),
            "period_end": str(period_end),
            "mode": mode,
        }

    @api.model
    def _check_camera_list_read(self, domain):
        """Danh sách Camera (domain lọc service_type_id.code = camera): bắt buộc có quyền XEM menu Camera."""
        is_camera = any(
            isinstance(term, (list, tuple)) and len(term) == 3
            and term[0] == "service_type_id.code" and term[1] == "=" and term[2] == "camera"
            for term in domain or []
        )
        if not is_camera or self._phan_he_bypass_internet_menus():
            return
        from .camera_menu_permission import CAMERA_SERVICE_READ_MENUS
        if not self.env["phan.he.module.access"].camera_operation_allowed(list(CAMERA_SERVICE_READ_MENUS), "read"):
            raise AccessError("Bạn chưa được cấp quyền Xem danh sách Camera.")

    @api.model
    def search_internet_list_page(self, domain=None, fields_list=None, offset=0, limit=10, order=None):
        """Một RPC: total + records (tránh search_count + search_read 2 round-trip)."""
        domain = list(domain or [])
        fields_list = list(fields_list or [
            "name", "code", "customer_code", "store_id", "provider_id",
            "date_start", "date_end", "bandwidth", "contract_amount",
            "ops_status", "state", "store_mien", "next_payment_amount",
            "note", "invoice_filename",
            "camera_location_code", "camera_count", "camera_retention_days",
            "camera_domain", "camera_ip", "camera_port",
            "camera_username", "camera_password", "camera_password_locked", "camera_attendance_ip",
            "camera_modem_user", "camera_modem_password",
            "camera_brand", "camera_amount", "camera_purchase_year", "camera_online",
        ])
        order = order or self.INTERNET_LIST_ORDER
        self._check_camera_list_read(domain)
        total = self.search_count(domain)
        records = self.search_read(
            domain,
            fields_list,
            offset=offset or 0,
            limit=limit or 10,
            order=order,
        )
        return {"records": records, "total": total}

    @api.model
    def search_internet_board(self, filter_code="all", limit=300, offset=0):
        domain = self.internet_board_domain(filter_code)
        fields_list = [
            "name", "code", "customer_code", "store_id", "provider_id",
            "date_start", "date_end", "bandwidth", "contract_amount",
            "next_payment_amount", "ops_status", "state",
            "remaining_days", "remaining_time", "alert_level", "store_mien",
        ]
        return self.search_read(
            domain,
            fields_list,
            offset=offset,
            limit=limit,
            order=self.INTERNET_LIST_ORDER,
        )

    @api.model
    def _excel_dmy(self, val):
        if not val:
            return ""
        try:
            y, m, d = str(val)[:10].split("-")
            return f"{d}/{m}/{y}"
        except Exception:
            return str(val)

    def _excel_payment_content(self, rec, month, year):
        pay = rec._get_next_payment_record()
        if pay and (pay.payment_content or "").strip():
            return pay.payment_content.strip()
        pkg = (rec.package_name or rec.duration or "").strip()
        start = self._excel_dmy(rec.date_start)
        end = self._excel_dmy(rec.date_end)
        store = rec.store_id.name or rec.name or ""
        stype = (rec.service_type_id.code or rec.category or "internet").lower()
        svc_word = "camera" if stype == "camera" else "internet"
        if pkg and start and end:
            return f"Thanh toán {pkg} từ: {start} - {end}"
        if start and end:
            return f"Thanh toán cước {svc_word} {store} từ: {start} - {end}"
        return f"Thanh toán cước {svc_word} {store} Tháng {month}/{year}"

    def _excel_account_block(self, rec):
        pay = rec._get_next_payment_record()
        bank = pay.bank_account_id if pay else False
        if not bank and rec.provider_id:
            bank = rec.provider_id.bank_account_ids.filtered("is_default")[:1] \
                or rec.provider_id.bank_account_ids[:1]
        name = ""
        stk = ""
        bank_name = ""
        ndung = ""
        if bank:
            name = bank.account_name or rec.provider_id.name or ""
            stk = bank.account_number or ""
            bank_name = " - ".join(
                p for p in [(bank.bank_name or "").strip(), (bank.bank_branch or "").strip()] if p
            )
            ndung = (bank.transfer_content_template or "").strip()
        elif rec.payment_info_text:
            return rec.payment_info_text.strip()
        if pay and (pay.payment_content or "").strip():
            ndung = pay.payment_content.strip()
        lines = [
            f"- TÊN TK: {name}",
            f"- STK: {stk}",
            f"- NGÂN HÀNG: {bank_name}",
        ]
        if ndung:
            lines.append(f"- Nội dung: {ndung}")
        return "\n".join(lines)

    @api.model
    def export_internet_list_excel(
        self, filter_code="payment_due", region=None, search="", service_type_code="internet"
    ):
        """Xuất Excel mẫu thanh toán Internet / Camera (STT, CÔNG TY, CỬA HÀNG, MÃ KH, NỘI DUNG, SỐ TIỀN, TK)."""
        import base64
        import io
        import os

        try:
            import openpyxl
            from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        except ImportError as exc:
            from odoo.exceptions import UserError

            raise UserError("Thiếu thư viện openpyxl trên server.") from exc

        stype_code = self._service_type_code_norm(service_type_code)
        svc_upper = "CAMERA" if stype_code == "camera" else "INTERNET"
        svc_slug = "camera" if stype_code == "camera" else "internet"
        domain = self.internet_board_domain(
            filter_code or "payment_due", service_type_code=stype_code
        )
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
        recs = self.search(domain, order="remaining_days asc, date_end asc, id desc")
        today = fields.Date.context_today(self)
        month, year = today.month, today.year

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = f"T{month} {year}"[:31]

        font_title = Font(name="Times New Roman", size=18, bold=True)
        font_header = Font(name="Times New Roman", size=10, bold=True)
        font_cell = Font(name="Times New Roman", size=10)
        font_cell_bold = Font(name="Times New Roman", size=10, bold=True)
        fill_peach = PatternFill("solid", fgColor="FBE4D5")
        thin = Border(
            left=Side(style="thin"),
            right=Side(style="thin"),
            top=Side(style="thin"),
            bottom=Side(style="thin"),
        )
        align_center = Alignment(horizontal="center", vertical="center", wrap_text=True)
        align_left = Alignment(horizontal="left", vertical="center", wrap_text=True)
        num_fmt = '_-* #,##0\\ _₫_-;\\-* #,##0\\ _₫_-;_-* "-"??\\ _₫_-;_-@'

        ws.merge_cells("A1:G1")
        ws.row_dimensions[1].height = 36
        ws["A1"].value = f"DANH SÁCH THANH TOÁN {svc_upper} THÁNG T{month}/{year} "
        ws["A1"].font = font_title
        ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[2].height = 18
        ws.row_dimensions[3].height = 30.75

        headers = ["STT", "CÔNG TY", "CỬA HÀNG", "MÃ KH", "NỘI DUNG", "SỐ TIỀN", "TÊN TÀI KHOẢN"]
        for col, h in enumerate(headers, 1):
            cell = ws.cell(3, col, h)
            cell.font = font_header
            cell.fill = fill_peach
            cell.border = thin
            cell.alignment = align_center
            if col == 6:
                cell.number_format = num_fmt

        data_start = 4
        row_i = data_start
        for idx, rec in enumerate(recs, 1):
            acct = self._excel_account_block(rec)
            content = self._excel_payment_content(rec, month, year)
            ws.row_dimensions[row_i].height = max(45, 18 * (acct.count("\n") + 2))
            values = [
                idx,
                "ST",
                rec.store_id.name or rec.name or "",
                rec.customer_code or "",
                content,
                float(rec.next_payment_amount or 0.0),
                acct,
            ]
            for col, val in enumerate(values, 1):
                cell = ws.cell(row_i, col, val)
                cell.border = thin
                if col in (1, 2):
                    cell.font = font_cell_bold
                    cell.alignment = align_center
                elif col == 6:
                    cell.font = font_cell
                    cell.alignment = align_center
                    cell.number_format = num_fmt
                elif col == 7:
                    cell.font = font_cell
                    cell.alignment = align_left
                    cell.number_format = "@"
                else:
                    cell.font = font_cell
                    cell.alignment = align_center if col in (3, 4) else align_left
            row_i += 1

        data_end = row_i - 1 if recs else data_start - 1
        total_row = row_i
        ws.row_dimensions[total_row].height = 31.5
        ws.merge_cells(start_row=total_row, start_column=1, end_row=total_row, end_column=5)
        for col in range(1, 8):
            cell = ws.cell(total_row, col)
            cell.border = thin
            if col <= 6:
                cell.fill = fill_peach
            cell.font = font_header if col in (1, 6) else font_cell
            cell.alignment = align_center
        ws.cell(total_row, 1).value = "TỔNG THANH TOÁN"
        ws.cell(total_row, 6).value = f"=SUM(F{data_start}:F{data_end})" if recs else 0
        ws.cell(total_row, 6).number_format = num_fmt
        ws.cell(total_row, 6).font = font_header

        sig_row = total_row + 2
        ws.merge_cells(start_row=sig_row, start_column=2, end_row=sig_row, end_column=4)
        ws.merge_cells(start_row=sig_row, start_column=5, end_row=sig_row, end_column=6)
        for col, label in ((2, "NGƯỜI ĐỀ NGHỊ"), (5, "KẾ TOÁN"), (7, "NGƯỜI DUYỆT")):
            cell = ws.cell(sig_row, col, label)
            cell.font = font_header
            cell.alignment = Alignment(horizontal="center", vertical="center")

        name_row = sig_row + 6
        ws.merge_cells(start_row=name_row, start_column=2, end_row=name_row, end_column=4)
        ws.merge_cells(start_row=name_row, start_column=6, end_row=name_row, end_column=7)
        proposer = (self.env.user.name or "").upper()
        ws.cell(name_row, 2).value = proposer
        ws.cell(name_row, 2).font = font_cell_bold
        ws.cell(name_row, 2).alignment = Alignment(horizontal="center", vertical="center")
        ws.cell(name_row, 7).font = font_cell_bold
        ws.cell(name_row, 7).alignment = Alignment(horizontal="center", vertical="center")

        for letter, width in {
            "A": 6.29, "B": 10.86, "C": 17.71, "D": 21.71, "E": 39.66, "F": 13.43, "G": 68.0,
        }.items():
            ws.column_dimensions[letter].width = width

        try:
            from openpyxl.drawing.image import Image as XLImage
            static_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static", "description")
            logo0 = os.path.join(static_dir, "payment_logo_0.png")
            if os.path.isfile(logo0):
                img0 = XLImage(logo0)
                img0.width = 228
                img0.height = 77
                ws.add_image(img0, "A1")
        except Exception:
            pass

        buf = io.BytesIO()
        wb.save(buf)
        fname = f"Thanh toan {svc_slug} T{month} {year}.xlsx"
        return {
            "file_base64": base64.b64encode(buf.getvalue()).decode("ascii"),
            "filename": fname,
            "mimetype": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        }

    @api.model
    def _dash_base_domain(self, region_id=None, store_id=None, service_type_code="internet"):
        domain = [
            ("active", "=", True),
            ("state", "not in", ("cancel", "draft")),
            self._service_type_domain_term(service_type_code),
        ]
        if store_id:
            domain.append(("store_id", "=", store_id))
        elif region_id:
            domain.append(("mien_id", "=", region_id))
        return domain

    @api.model
    def _dash_overlap(self, start, end):
        return [
            "|", ("date_start", "=", False), ("date_start", "<=", end),
            "|", ("date_end", "=", False), ("date_end", ">=", start),
        ]

    @api.model
    def _dash_payment_list_amount(self, rec):
        """Số tiền TT — cùng công thức Danh sách thanh toán / biểu đồ miền."""
        amt = float(rec.next_payment_amount or 0.0)
        if amt > 0:
            return amt
        return float(rec.contract_amount or 0.0)

    @api.model
    def _dash_payment_month_records(
        self, year, month, store_id=None, region_id=None, service_type_code="internet"
    ):
        """HĐ thuộc tháng lịch (date_end / next_payment_date trong tháng).

        Không dùng cửa sổ today+30 — danh sách ổn định suốt tháng, chỉ đổi khi sang tháng mới.
        """
        year = int(year)
        month = min(12, max(1, int(month)))
        start = fields.Date.to_date(f"{year:04d}-{month:02d}-01")
        end = (start + relativedelta(months=1)) - relativedelta(days=1)
        domain = [
            ("active", "=", True),
            self._service_type_domain_term(service_type_code),
            ("state", "=", "active"),
            "|",
            "&", ("date_end", ">=", start), ("date_end", "<=", end),
            "&", ("next_payment_date", ">=", start), ("next_payment_date", "<=", end),
        ]
        if store_id:
            domain.append(("store_id", "=", store_id))
        elif region_id:
            domain.append(("mien_id", "=", region_id))
        return self.search(domain, order="date_end asc, id asc")

    @api.model
    def _dash_build_year_month_chart(
        self, year, mien_meta, store_id=None, region_id=None, service_type_code="internet"
    ):
        """Biểu đồ dự tính chi phí: T1→T12, nguồn Danh sách thanh toán.

        - Mỗi tháng = tổng HĐ có date_end / next_payment_date trong tháng đó
          (cùng công thức số tiền Danh sách TT).
        - Chỉ điền đến tháng lịch hiện tại; tháng tương lai = 0
          (vd đang 9/2026 → T10–T12 trống, sang T10 mới có số liệu T10).
        """
        today = fields.Date.context_today(self)
        year = int(year)
        if year < today.year:
            last_month = 12
        elif year > today.year:
            last_month = 0
        else:
            last_month = int(today.month)

        labels = [f"T{m}" for m in range(1, 13)]
        by_mien = {m["id"]: [0.0] * 12 for m in mien_meta}

        if last_month >= 1:
            y_start = fields.Date.to_date(f"{year:04d}-01-01")
            y_end = (
                fields.Date.to_date(f"{year:04d}-{last_month:02d}-01")
                + relativedelta(months=1)
            ) - relativedelta(days=1)
            domain = [
                ("active", "=", True),
                self._service_type_domain_term(service_type_code),
                ("state", "=", "active"),
                "|",
                "&", ("date_end", ">=", y_start), ("date_end", "<=", y_end),
                "&", ("next_payment_date", ">=", y_start), ("next_payment_date", "<=", y_end),
            ]
            if store_id:
                domain.append(("store_id", "=", store_id))
            elif region_id:
                domain.append(("mien_id", "=", region_id))
            recs = self.search(domain, order="date_end asc, id asc")
            for rec in recs:
                amt = self._dash_payment_list_amount(rec)
                if amt <= 0:
                    continue
                mo = None
                if rec.date_end and y_start <= rec.date_end <= y_end:
                    mo = rec.date_end.month
                elif rec.next_payment_date and y_start <= rec.next_payment_date <= y_end:
                    mo = rec.next_payment_date.month
                if not mo or mo > last_month:
                    continue
                mid = rec.mien_id.id or 0
                if mid not in by_mien:
                    by_mien[mid] = [0.0] * 12
                by_mien[mid][mo - 1] += amt

        regions = []
        for m in mien_meta:
            amounts = [float(x) for x in by_mien.get(m["id"], [0.0] * 12)]
            regions.append({
                "id": m["id"],
                "code": m["code"],
                "name": m["name"],
                "short": m.get("short") or m["name"],
                "color": m.get("color") or "#94a3b8",
                "amounts": amounts,
            })
        totals = [
            float(sum(r["amounts"][i] for r in regions))
            for i in range(12)
        ]
        return {
            "year": year,
            "month": last_month or None,
            "through_month": last_month,
            "label": f"Năm {year}",
            "days": labels,
            "months": labels,
            "regions": regions,
            "totals": totals,
        }

    @api.model
    def _dash_build_month_day_chart(self, recs, year, month, mien_meta):
        """API cũ — chuyển sang biểu đồ 12 tháng trong năm."""
        return self._dash_build_year_month_chart(year, mien_meta)

    @api.model
    def _dash_group_payment_list_rows(self, recs, service_type_code="internet"):
        """Bảng miền: từng HĐ như Danh sách thanh toán, nhóm theo miền."""
        stype_code = self._service_type_code_norm(service_type_code)
        by_rows = {}
        due_sum = {}
        for svc in recs:
            mid = svc.mien_id.id or 0
            amt = self._dash_payment_list_amount(svc)
            if stype_code == "server":
                store_label = svc.hostname or svc.name or svc.code or "—"
                pkg = svc.server_kind_id.name or (svc.provider_id.name or "—")
                bandwidth = svc.server_spec or svc.ip_address or "—"
            else:
                store_label = svc.store_id.name or svc.name or "—"
                pkg = (svc.package_name or "").strip() or (svc.provider_id.name or "—")
                bandwidth = svc.bandwidth or "—"
            by_rows.setdefault(mid, []).append({
                "id": svc.id,
                "store": store_label,
                "provider": pkg,
                "bandwidth": bandwidth,
                "amount": amt,
                "remaining_days": int(svc.remaining_days or 0),
                "remaining_time": svc.remaining_time or "",
            })
            due_sum[mid] = due_sum.get(mid, 0.0) + amt
        for mid, rows in by_rows.items():
            rows.sort(key=lambda r: (r["remaining_days"], r["store"]))
            for i, row in enumerate(rows, 1):
                row["stt"] = i
        return by_rows, due_sum

    @api.model
    def _dash_group_due_stores(self, recs, service_type_code="internet"):
        """Gộp 1 cửa hàng / miền; bỏ Tạm ngưng / Thanh lý."""
        stype_code = self._service_type_code_norm(service_type_code)
        blocked_dom = [
            ("active", "=", True),
            "|", ("ops_status", "in", ("suspend", "liquidated")),
            ("state", "in", ("suspend", "liquidated", "cancel")),
            self._service_type_domain_term(stype_code),
        ]
        blocked = set(self.search(blocked_dom).mapped("store_id").ids)
        by_best = {}
        for svc in recs:
            if (svc.ops_status or "") in ("suspend", "liquidated"):
                continue
            if (svc.state or "") in ("suspend", "liquidated", "cancel", "expired"):
                continue
            if svc.store_id.id and svc.store_id.id in blocked:
                continue
            mid = svc.mien_id.id or 0
            if stype_code == "server":
                store_key = svc.id
                store_label = svc.hostname or svc.name or svc.code or "—"
                provider = svc.server_kind_id.name or (svc.provider_id.name or "—")
                bandwidth = svc.server_spec or svc.ip_address or "—"
            else:
                store_key = svc.store_id.id or (svc.store_id.name or svc.name or svc.id)
                store_label = svc.store_id.name or "—"
                provider = svc.provider_id.name or "—"
                bandwidth = svc.bandwidth or "—"
            key = (mid, store_key)
            amt = self._dash_payment_list_amount(svc)
            days = int(svc.remaining_days or 0)
            row = by_best.get(key)
            if not row:
                by_best[key] = {
                    "id": svc.id,
                    "store": store_label,
                    "provider": provider,
                    "bandwidth": bandwidth,
                    "amount": amt,
                    "remaining_days": days,
                    "remaining_time": svc.remaining_time or "",
                }
                continue
            row["amount"] += amt
            if days < row["remaining_days"]:
                row["id"] = svc.id
                row["provider"] = provider or row["provider"]
                row["bandwidth"] = bandwidth or row["bandwidth"]
                row["remaining_days"] = days
                row["remaining_time"] = svc.remaining_time or row["remaining_time"]
        by_rows = {}
        due_sum = {}
        for (mid, _sk), row in by_best.items():
            by_rows.setdefault(mid, []).append(row)
            due_sum[mid] = due_sum.get(mid, 0.0) + row["amount"]
        for mid, rows in by_rows.items():
            rows.sort(key=lambda r: (r["remaining_days"], r["store"]))
            for i, row in enumerate(rows, 1):
                row["stt"] = i
        return by_rows, due_sum

    @api.model
    def _dash_mien_total(self, due_sum, mien_meta):
        return sum(float(due_sum.get(m["id"], 0.0) or 0.0) for m in mien_meta)

    @api.model
    def _dash_cost_domain(self, start, end):
        """HĐ Đang sử dụng còn hiệu lực trong kỳ — cộng Số tiền thanh toán."""
        if not start or not end or start > end:
            return [("id", "=", 0)]
        return [
            ("ops_status", "=", "active"),
        ] + self._dash_overlap(start, end)

    @api.model
    def _month_ky_bounds(self, year, month):
        """Thời điểm lập kỳ tháng N → (start, end, as_of, soon)."""
        today = fields.Date.context_today(self)
        year = int(year)
        month = min(12, max(1, int(month)))
        start = fields.Date.from_string(f"{year:04d}-{month:02d}-01")
        end = (start + relativedelta(months=1)) - relativedelta(days=1)
        if start <= today <= end:
            as_of = today
        elif end < today:
            as_of = end
        else:
            as_of = start
        soon = as_of + relativedelta(days=30)
        return start, end, as_of, soon

    @api.model
    def _month_ky_period_amount(self, rec):
        """Số tiền kỳ = Lịch thanh toán (next_payment_amount)."""
        return float(rec.next_payment_amount or rec.contract_amount or 0.0)

    @api.model
    def _month_ky_paid_amount(self, rec, start, end, as_of, soon):
        """Đã TT = xác nhận thanh toán (paid) gắn kỳ."""
        term_start = rec.date_start

        def in_term(p):
            # Chỉ tính khoản thuộc kỳ hợp đồng hiện tại (hạn TT từ ngày bắt đầu trở đi);
            # tiền các kỳ cũ (vd tháng 8) không được tính là đã thanh toán cho kỳ đang xét.
            if not term_start:
                return True
            day = p.date_due or p.date_paid
            return bool(day) and day >= term_start

        paid_pays = rec.payment_ids.filtered(
            lambda p: p.active and p.payment_state == "paid" and in_term(p)
        )
        in_month = paid_pays.filtered(
            lambda p: p.date_paid and start <= p.date_paid <= end
        )
        if in_month:
            return sum(float(p.amount or 0.0) for p in in_month)
        window_start = as_of - relativedelta(days=365)
        in_ky = paid_pays.filtered(
            lambda p: p.date_due and window_start <= p.date_due <= soon
        )
        return sum(float(p.amount or 0.0) for p in in_ky)

    @api.model
    def search_month_cost_ky(self, year, month, extra_domain=None, service_type_code="internet"):
        """Kỳ Chi phí tháng = cùng tập Danh sách thanh toán.

        - HĐ Đang sử dụng (state=active), có date_end
        - date_end còn ≤ 30 ngày kể từ hôm nay hoặc đã quá hạn
        - Số tiền kỳ = next_payment_amount / contract_amount (Lịch TT)
        """
        domain, _ps, _pe, _today = self._internet_payment_need_domain(
            year, month, service_type_code=service_type_code
        )
        domain = list(domain)
        if extra_domain:
            domain = domain + list(extra_domain)
        return self.search(domain, order="date_end asc, id asc")

    @api.model
    def sum_month_cost_ky(self, year, month, extra_domain=None, service_type_code="internet"):
        """Tổng chi phí tháng N = tổng tiền các kỳ đưa vào tháng N."""
        recs = self.search_month_cost_ky(
            year, month, extra_domain=extra_domain, service_type_code=service_type_code
        )
        return sum(self._month_ky_period_amount(r) for r in recs)

    @api.model
    def _dash_due_soon_domain(self, start, end, soon_days=30):
        """HĐ đang dùng, thời gian còn lại ≤ 30 ngày (kể cả quá hạn).

        Dùng as_of theo kỳ (giống Chi phí tháng): tháng chứa tại → hôm nay;
        tháng quá khứ → cuối tháng; tương lai → đầu tháng.
        """
        if not start or not end or start > end:
            return [("id", "=", 0)]
        today = fields.Date.context_today(self)
        if start <= today <= end:
            as_of = today
        elif end < today:
            as_of = end
        else:
            as_of = start
        soon = as_of + relativedelta(days=int(soon_days or 30))
        return [
            ("ops_status", "=", "active"),
            ("state", "=", "active"),
            ("ops_status", "not in", ("suspend", "liquidated")),
            ("state", "not in", ("suspend", "liquidated", "cancel", "expired")),
            ("date_end", "!=", False),
            ("date_end", "<=", soon),
        ]

    @api.model
    def _dash_pay_due_domain(self, start, end, soon_days=30):
        """API cũ: cần thanh toán ≤ 30 ngày trong kỳ."""
        return self._dash_due_soon_domain(start, end, soon_days=soon_days)

    @api.model
    def _dash_sum(self, domain):
        """Tổng chi phí dashboard = Số tiền thanh toán (không dùng cước tháng)."""
        groups = self.read_group(domain, ["next_payment_amount:sum"], [])
        if not groups:
            return 0.0
        return float(groups[0].get("next_payment_amount") or 0.0)

    @api.model
    def _parse_dash_month(self, selected_month, today):
        raw = str(selected_month or "").strip()
        if raw:
            if "-" in raw and len(raw) >= 7:
                parts = raw.split("-")
                try:
                    return int(parts[0]), int(parts[1])
                except (TypeError, ValueError):
                    pass
            if "/" in raw:
                parts = raw.split("/")
                try:
                    if len(parts[0]) == 4:
                        return int(parts[0]), int(parts[1])
                    return int(parts[1]), int(parts[0])
                except (TypeError, ValueError, IndexError):
                    pass
        return today.year, today.month

    @api.model
    def _dash_mien_meta(self, miens):
        ordered = []
        used = set()
        by_code = {(m.code or "").upper(): m for m in miens}
        for code in self.REGION_ORDER:
            m = by_code.get(code)
            if m:
                ordered.append(m)
                used.add(m.id)
        for m in miens:
            if m.id not in used:
                ordered.append(m)
        rows = []
        fallback = ["#2f80ed", "#f2994a", "#27ae60", "#9b51e0"]
        for i, m in enumerate(ordered):
            code = (m.code or "").upper()
            rows.append({
                "id": m.id,
                "code": code,
                "name": m.name or code,
                "short": (m.name or "").replace("Miền ", "").strip() or code,
                "color": self.REGION_COLORS.get(code) or fallback[i % len(fallback)],
            })
        return rows

    @api.model
    def _dash_delta(self, current, previous):
        if not previous:
            return 0.0 if not current else 100.0
        return round(((current - previous) / previous) * 100.0, 1)


class PhanHeCameraChannel(models.Model):
    _name = "phan.he.camera.channel"
    _description = "Chi tiết mắt IP Camera theo đầu ghi"
    _order = "sequence, id"

    service_id = fields.Many2one(
        "phan.he.service",
        string="Hệ thống Camera",
        required=True,
        ondelete="cascade",
        index=True,
    )
    sequence = fields.Integer(string="Thứ tự", default=10)
    channel_code = fields.Char(string="Kênh (CH)", required=True, default="CH01")
    device_type = fields.Selection(
        selection=[
            ("camera", "Camera"),
            ("switch_poe", "Switch PoE"),
            ("hdd", "Ổ cứng"),
        ],
        string="Tên thiết bị",
        default="camera",
    )
    location = fields.Char(string="Vị trí lắp đặt")
    ip_address = fields.Char(string="Địa chỉ IP Camera")
    port = fields.Integer(string="Cổng (Port)", default=80)
    username = fields.Char(string="Username", default="admin")
    password = fields.Char(string="Password")
    quantity = fields.Integer(string="Số lượng", default=1)
    capacity = fields.Char(string="Dung lượng")
    warranty_months = fields.Integer(string="Bảo hành", default=0)
    online = fields.Boolean(string="Đang kết nối", default=True)


class PhanHeCameraCost(models.Model):
    _name = "phan.he.camera.cost"
    _description = "Chi phí sửa chữa / bảo trì / đầu tư Camera"
    _order = "date desc, id desc"

    # ---- Phân quyền theo menu Camera (Danh sách chi phí / Chi phí sửa chữa / Tổng quan)
    def _camera_cost_bypass(self):
        user = self.env.user
        return bool(self.env.su or user.has_group("base.group_system") or user.has_group("lug_phan_he.group_phan_he_admin"))

    def _camera_cost_allowed(self, operation):
        if self._camera_cost_bypass():
            return True
        from .camera_menu_permission import CAMERA_COST_READ_MENUS, CAMERA_COST_WRITE_MENUS
        codes = CAMERA_COST_READ_MENUS if operation == "read" else CAMERA_COST_WRITE_MENUS
        return self.env["phan.he.module.access"].camera_operation_allowed(list(codes), operation)

    def _camera_cost_check(self, operation):
        if not self._camera_cost_allowed(operation):
            label = {"read": "Xem", "create": "Thêm", "write": "Sửa", "unlink": "Xóa"}.get(operation, operation)
            raise AccessError("Bạn chưa được cấp quyền %s chi phí Camera." % label)

    def _search(self, domain, *args, **kwargs):
        if not self._camera_cost_allowed("read"):
            domain = [("id", "=", 0)]
        return super()._search(domain, *args, **kwargs)

    @api.model_create_multi
    def create(self, vals_list):
        self._camera_cost_check("create")
        return super().create(vals_list)

    def write(self, vals):
        self._camera_cost_check("write")
        return super().write(vals)

    def unlink(self):
        self._camera_cost_check("unlink")
        return super().unlink()

    service_id = fields.Many2one(
        "phan.he.service",
        string="Hệ thống Camera",
        required=True,
        ondelete="cascade",
        index=True,
    )
    store_id = fields.Many2one(
        related="service_id.store_id",
        string="Cửa hàng",
        store=True,
        readonly=True,
        index=True,
    )
    store_mien = fields.Selection(
        related="service_id.store_mien",
        string="Miền",
        store=True,
        readonly=True,
        index=True,
    )
    date = fields.Date(
        string="Ngày",
        required=True,
        default=fields.Date.context_today,
        index=True,
    )
    cost_type = fields.Selection(
        selection=[
            ("invest", "Đầu tư"),
            ("repair", "Sửa chữa"),
            ("maintenance", "Bảo trì"),
        ],
        string="Loại chi phí",
        required=True,
        default="repair",
        index=True,
    )
    name = fields.Char(string="Nội dung", required=True)
    amount = fields.Float(string="Thành tiền", required=True, default=0.0)
    note = fields.Text(string="Ghi chú")

    @api.model
    def _region_label(self, raw):
        return {
            "Nam": "Miền Nam",
            "ĐTT": "Miền ĐTT",
            "Bắc": "Miền Bắc",
            "VP": "Văn phòng",
        }.get(raw or "", raw or "—")

    @api.model
    def _dmy(self, val):
        if not val:
            return "—"
        try:
            y, m, d = str(val)[:10].split("-")
            return f"{d}/{m}/{y}"
        except Exception:
            return str(val)

    @api.model
    def get_camera_cost_board(self, region=False, store_id=False, cost_type=False, search=""):
        self._camera_cost_check("read")
        Service = self.env["phan.he.service"]
        base_domain = [
            ("active", "=", True),
            ("service_type_id.code", "=", "camera"),
            ("ops_status", "=", "active"),
        ]
        all_services = Service.search(base_domain, order="store_mien_rank asc, store_name_sort asc, id asc")

        region_opts = []
        seen_regions = set()
        store_opts = []
        for s in all_services:
            rkey = s.store_mien or ""
            if rkey and rkey not in seen_regions:
                seen_regions.add(rkey)
                region_opts.append({"code": rkey, "label": self._region_label(rkey)})
            store_opts.append({
                "service_id": s.id,
                "store_id": s.store_id.id,
                "name": s.store_id.name or s.name or f"Camera #{s.id}",
                "region": rkey,
                "region_label": self._region_label(rkey),
            })

        q = (search or "").strip().lower()
        target_store_id = int(store_id) if store_id and str(store_id).isdigit() else False
        services = all_services
        if region and region != "all":
            services = services.filtered(lambda s: (s.store_mien or "") == region)
        if target_store_id:
            services = services.filtered(lambda s: s.store_id.id == target_store_id)

        costs = self.search([("service_id", "in", services.ids)], order="date asc, id asc")
        costs_by_svc = {}
        for c in costs:
            costs_by_svc.setdefault(c.service_id.id, []).append(c)

        type_labels = {
            "invest": "Đầu tư",
            "repair": "Sửa chữa",
            "maintenance": "Bảo trì",
        }

        summary_rows = []
        cost_rows = []
        tot_invest = tot_repair = tot_maint = 0.0

        for s in services:
            store_name = s.store_id.name or s.name or "—"
            rkey = s.store_mien or ""
            rlabel = self._region_label(rkey)
            init_amount = float(s.camera_amount or 0.0)
            svc_costs = costs_by_svc.get(s.id, [])

            if q:
                match_store = q in store_name.lower() or q in rlabel.lower()
                match_cost = any(
                    q in (c.name or "").lower() or q in (c.note or "").lower()
                    for c in svc_costs
                )
                if not match_store and not match_cost:
                    continue

            invest_sum = init_amount
            repair_sum = 0.0
            maint_sum = 0.0
            history = []

            if init_amount > 0:
                init_date = (
                    self._dmy(s.date_start)
                    if s.date_start
                    else (
                        f"01/01/{s.camera_purchase_year}"
                        if s.camera_purchase_year
                        else self._dmy(s.create_date and s.create_date.date())
                    )
                )
                history.append({
                    "id": f"init_{s.id}",
                    "date": str(s.date_start or (f"{s.camera_purchase_year}-01-01" if s.camera_purchase_year else "")),
                    "date_display": init_date,
                    "cost_type": "invest",
                    "cost_type_label": "Đầu tư",
                    "name": "Lắp đặt hệ thống",
                    "amount": init_amount,
                    "note": s.note or "",
                    "is_initial": True,
                })

            for c in svc_costs:
                amt = float(c.amount or 0.0)
                if c.cost_type == "invest":
                    invest_sum += amt
                elif c.cost_type == "maintenance":
                    maint_sum += amt
                else:
                    repair_sum += amt

                entry = {
                    "id": c.id,
                    "service_id": s.id,
                    "store_id": s.store_id.id,
                    "store_name": store_name,
                    "region": rkey,
                    "region_label": rlabel,
                    "date": str(c.date or ""),
                    "date_display": self._dmy(c.date),
                    "cost_type": c.cost_type,
                    "cost_type_label": type_labels.get(c.cost_type, c.cost_type),
                    "name": c.name or "",
                    "amount": amt,
                    "note": c.note or "",
                    "is_initial": False,
                }
                history.append(entry)
                if not cost_type or cost_type == "all" or c.cost_type == cost_type:
                    if not q or q in store_name.lower() or q in (c.name or "").lower() or q in (c.note or "").lower():
                        cost_rows.append(entry)

            row_total = invest_sum + repair_sum + maint_sum
            tot_invest += invest_sum
            tot_repair += repair_sum
            tot_maint += maint_sum

            summary_rows.append({
                "stt": len(summary_rows) + 1,
                "service_id": s.id,
                "store_id": s.store_id.id,
                "store_name": store_name,
                "region": rkey,
                "region_label": rlabel,
                "invest": invest_sum,
                "repair": repair_sum,
                "maintenance": maint_sum,
                "total": row_total,
                "history": history,
            })

        cost_rows.sort(key=lambda r: (r["date"] or "", r["id"] or 0), reverse=True)
        for idx, r in enumerate(cost_rows, 1):
            r["stt"] = idx

        return {
            "summary_rows": summary_rows,
            "cost_rows": cost_rows,
            "totals": {
                "invest": tot_invest,
                "repair": tot_repair,
                "maintenance": tot_maint,
                "total": tot_invest + tot_repair + tot_maint,
            },
            "regions": region_opts,
            "stores": store_opts,
        }

    @api.model
    def export_camera_cost_excel(self, mode="summary", region=False, store_id=False, cost_type=False, search=""):
        self._camera_cost_check("read")
        import base64
        import io
        try:
            import openpyxl
            from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
            from openpyxl.utils import get_column_letter
        except ImportError as exc:
            from odoo.exceptions import UserError
            raise UserError("Thiếu thư viện openpyxl trên server.") from exc

        data = self.get_camera_cost_board(
            region=region, store_id=store_id, cost_type=cost_type, search=search
        )
        summary_rows = data.get("summary_rows") or []
        totals = data.get("totals") or {}

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Danh sach chi phi Camera"

        font_title = Font(name="Times New Roman", size=15, bold=True, color="FFFFFF")
        font_header = Font(name="Times New Roman", size=11, bold=True, color="FFFFFF")
        font_cell = Font(name="Times New Roman", size=10)
        font_bold = Font(name="Times New Roman", size=10, bold=True)
        fill_green = PatternFill("solid", fgColor="15803D")
        fill_total = PatternFill("solid", fgColor="DCFCE7")
        thin = Border(
            left=Side(style="thin", color="CBD5E1"),
            right=Side(style="thin", color="CBD5E1"),
            top=Side(style="thin", color="CBD5E1"),
            bottom=Side(style="thin", color="CBD5E1"),
        )
        align_c = Alignment(horizontal="center", vertical="center", wrap_text=True)
        align_l = Alignment(horizontal="left", vertical="center", wrap_text=True)
        align_r = Alignment(horizontal="right", vertical="center")
        money_fmt = "#,##0"

        headers = ["STT", "Cửa hàng", "Khu vực", "Số tiền (đ)", "Sửa chữa (đ)", "Bảo trì (đ)", "Tổng (đ)"]
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(headers))
        ws["A1"].value = "DANH SÁCH CHI PHÍ DỊCH VỤ CAMERA"
        ws["A1"].font = font_title
        ws["A1"].fill = fill_green
        ws["A1"].alignment = align_c
        ws.row_dimensions[1].height = 30

        ws.row_dimensions[3].height = 24
        for col, h in enumerate(headers, 1):
            c = ws.cell(3, col, h)
            c.font = font_header
            c.fill = fill_green
            c.border = thin
            c.alignment = align_c

        for idx, row in enumerate(summary_rows, 1):
            r = 3 + idx
            vals = [
                idx,
                row["store_name"],
                row["region_label"],
                row["invest"],
                row["repair"],
                row["maintenance"],
                row["total"],
            ]
            for col, val in enumerate(vals, 1):
                cell = ws.cell(r, col, val)
                cell.font = font_bold if col == 7 else font_cell
                cell.border = thin
                if col == 1:
                    cell.alignment = align_c
                elif col <= 3:
                    cell.alignment = align_l
                else:
                    cell.alignment = align_r
                    cell.number_format = money_fmt

        tot_r = 3 + len(summary_rows) + 1
        tot_vals = [
            "",
            "TỔNG CỘNG",
            "",
            totals.get("invest", 0.0),
            totals.get("repair", 0.0),
            totals.get("maintenance", 0.0),
            totals.get("total", 0.0),
        ]
        for col, val in enumerate(tot_vals, 1):
            cell = ws.cell(tot_r, col, val)
            cell.font = font_bold
            cell.fill = fill_total
            cell.border = thin
            if col >= 4:
                cell.alignment = align_r
                cell.number_format = money_fmt
            else:
                cell.alignment = align_l

        ws2 = wb.create_sheet("Lich su chi phi")
        h2 = ["STT", "Ngày", "Cửa hàng", "Khu vực", "Loại chi phí", "Nội dung", "Thành tiền (đ)", "Ghi chú"]
        ws2.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(h2))
        ws2["A1"].value = "LỊCH SỬ CHI PHÍ & SỬA CHỮA CAMERA"
        ws2["A1"].font = font_title
        ws2["A1"].fill = fill_green
        ws2["A1"].alignment = align_c
        ws2.row_dimensions[1].height = 30

        ws2.row_dimensions[3].height = 24
        for col, h in enumerate(h2, 1):
            c = ws2.cell(3, col, h)
            c.font = font_header
            c.fill = fill_green
            c.border = thin
            c.alignment = align_c

        detail_idx = 0
        detail_sum = 0.0
        for srow in summary_rows:
            for item in srow.get("history") or []:
                if mode == "repair" and item.get("is_initial"):
                    continue
                if cost_type and cost_type != "all" and item.get("cost_type") != cost_type:
                    continue
                detail_idx += 1
                r = 3 + detail_idx
                amt = float(item.get("amount") or 0.0)
                detail_sum += amt
                vals = [
                    detail_idx,
                    item.get("date_display") or "",
                    srow["store_name"],
                    srow["region_label"],
                    item.get("cost_type_label") or "",
                    item.get("name") or "",
                    amt,
                    item.get("note") or "",
                ]
                for col, val in enumerate(vals, 1):
                    cell = ws2.cell(r, col, val)
                    cell.font = font_cell
                    cell.border = thin
                    if col in (1, 2, 5):
                        cell.alignment = align_c
                    elif col == 7:
                        cell.alignment = align_r
                        cell.number_format = money_fmt
                    else:
                        cell.alignment = align_l

        tot_r2 = 3 + detail_idx + 1
        for col, val in enumerate(["", "", "TỔNG CHI PHÍ LŨY KẾ", "", "", "", detail_sum, ""], 1):
            cell = ws2.cell(tot_r2, col, val)
            cell.font = font_bold
            cell.fill = fill_total
            cell.border = thin
            if col == 7:
                cell.alignment = align_r
                cell.number_format = money_fmt
            else:
                cell.alignment = align_l

        for sheet in (ws, ws2):
            for col in range(1, (sheet.max_column or 1) + 1):
                maxlen = 10
                for r in range(3, min(sheet.max_row or 3, 200) + 1):
                    maxlen = max(maxlen, len(str(sheet.cell(r, col).value or "")))
                sheet.column_dimensions[get_column_letter(col)].width = min(36, max(12, maxlen + 3))

        buf = io.BytesIO()
        wb.save(buf)
        slug = "Chi_phi_sua_chua_Camera" if mode == "repair" else "Danh_sach_chi_phi_Camera"
        return {
            "file_base64": base64.b64encode(buf.getvalue()).decode("ascii"),
            "filename": f"{slug}.xlsx",
            "mimetype": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        }

    @api.model
    def get_camera_overview(self, region=False, period="all", cost_scope="all"):
        """Dữ liệu tổng quan Camera theo khu vực: số cửa hàng & chi phí."""
        if not self._camera_cost_bypass() and not self.env["phan.he.module.access"].camera_operation_allowed(
                ["overview_dashboard"], "read"):
            raise AccessError("Bạn chưa được cấp quyền Xem Tổng quan Camera.")
        today = fields.Date.context_today(self)
        Service = self.env["phan.he.service"]
        domain = [
            ("active", "=", True),
            ("service_type_id.code", "=", "camera"),
            ("ops_status", "=", "active"),
        ]
        all_services = Service.search(domain, order="store_mien_rank asc, store_name_sort asc, id asc")

        services = all_services
        if region and region != "all":
            services = services.filtered(lambda s: (s.store_mien or "") == region)

        # Lọc chi phí sửa chữa / bảo trì theo kỳ
        cost_domain = [("service_id", "in", services.ids)]
        if period == "this_month":
            m_start = today.replace(day=1)
            m_end = m_start + relativedelta(months=1, days=-1)
            cost_domain += [("date", ">=", m_start), ("date", "<=", m_end)]
        elif period == "this_year":
            cost_domain += [
                ("date", ">=", today.replace(month=1, day=1)),
                ("date", "<=", today.replace(month=12, day=31)),
            ]
        elif period == "last_year":
            ly = today.year - 1
            cost_domain += [
                ("date", ">=", fields.Date.to_date(f"{ly}-01-01")),
                ("date", "<=", fields.Date.to_date(f"{ly}-12-31")),
            ]

        costs = self.search(cost_domain)
        cost_by_svc = {}
        for c in costs:
            cost_by_svc[c.service_id.id] = cost_by_svc.get(c.service_id.id, 0.0) + float(c.amount or 0.0)

        # Nhóm theo khu vực chuẩn (giữ thứ tự Nam -> Bắc -> ĐTT -> VP)
        order_keys = ["Nam", "Bắc", "ĐTT", "VP"]
        store_colors = {
            "Nam": "#6b5b95",
            "Bắc": "#4f959d",
            "ĐTT": "#7c6ee6",
            "VP": "#3b82f6",
        }
        cost_colors = {
            "Nam": "#1b6e35",
            "Bắc": "#2f8f4e",
            "ĐTT": "#5ca971",
            "VP": "#86c598",
        }

        buckets = {}
        for s in services:
            rkey = s.store_mien or "Khác"
            b = buckets.setdefault(
                rkey,
                {
                    "code": rkey,
                    "label": self._region_label(rkey),
                    "store_count": 0,
                    "camera_count": 0,
                    "invest_amount": 0.0,
                    "repair_amount": 0.0,
                    "total_amount": 0.0,
                    "store_color": store_colors.get(rkey, "#64748b"),
                    "cost_color": cost_colors.get(rkey, "#22c55e"),
                },
            )
            b["store_count"] += 1
            b["camera_count"] += int(s.camera_count or 0)
            rep = cost_by_svc.get(s.id, 0.0)
            inv = 0.0
            if cost_scope != "repair_only":
                if period == "all":
                    inv = float(s.camera_amount or 0.0)
                elif period == "this_year":
                    if (s.date_start and s.date_start.year == today.year) or s.camera_purchase_year == today.year:
                        inv = float(s.camera_amount or 0.0)
                elif period == "last_year":
                    if (s.date_start and s.date_start.year == today.year - 1) or s.camera_purchase_year == today.year - 1:
                        inv = float(s.camera_amount or 0.0)
                elif period == "this_month":
                    if s.date_start and s.date_start.year == today.year and s.date_start.month == today.month:
                        inv = float(s.camera_amount or 0.0)
            b["invest_amount"] += inv
            b["repair_amount"] += rep
            b["total_amount"] += inv + rep

        # Bảo đảm 3 khu vực chính luôn hiện khi chọn Tất cả khu vực
        if not region or region == "all":
            for rk in ("Nam", "Bắc", "ĐTT"):
                buckets.setdefault(
                    rk,
                    {
                        "code": rk,
                        "label": self._region_label(rk),
                        "store_count": 0,
                        "camera_count": 0,
                        "invest_amount": 0.0,
                        "repair_amount": 0.0,
                        "total_amount": 0.0,
                        "store_color": store_colors[rk],
                        "cost_color": cost_colors[rk],
                    },
                )

        rows = sorted(
            buckets.values(),
            key=lambda r: (
                order_keys.index(r["code"]) if r["code"] in order_keys else 99,
                -r["store_count"],
            ),
        )

        total_stores = sum(r["store_count"] for r in rows)
        total_cameras = sum(r["camera_count"] for r in rows)
        total_cost = sum(r["total_amount"] for r in rows)
        max_stores = max((r["store_count"] for r in rows), default=0)
        max_cost = max((r["total_amount"] for r in rows), default=0.0)

        for r in rows:
            r["store_pct"] = round((r["store_count"] / total_stores) * 100.0, 1) if total_stores else 0.0
            r["cost_pct"] = round((r["total_amount"] / total_cost) * 100.0, 1) if total_cost else 0.0
            r["store_bar_pct"] = round((r["store_count"] / max_stores) * 100.0, 1) if max_stores else 0.0
            r["cost_bar_pct"] = round((r["total_amount"] / max_cost) * 100.0, 1) if max_cost else 0.0

        region_options = [
            {"code": rk, "label": self._region_label(rk)}
            for rk in order_keys
            if rk in buckets or rk in ("Nam", "Bắc", "ĐTT")
        ]

        return {
            "rows": rows,
            "total_stores": total_stores,
            "total_cameras": total_cameras,
            "total_cost": total_cost,
            "max_stores": max_stores,
            "max_cost": max_cost,
            "regions": region_options,
        }
