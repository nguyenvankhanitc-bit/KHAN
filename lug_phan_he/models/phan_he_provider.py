# -*- coding: utf-8 -*-

from odoo import api, fields, models


class PhanHeProvider(models.Model):
    _name = "phan.he.provider"
    _description = "Nhà cung cấp"
    _inherit = ["mail.thread", "mail.activity.mixin", "phan.he.access.mixin"]
    _order = "name"
    _rec_names_search = ["name"]

    name = fields.Char(string="Nhà cung cấp", required=True, tracking=True)
    phone = fields.Char(string="Điện thoại")
    email = fields.Char(string="Email")
    website = fields.Char(string="Website")
    company_id = fields.Many2one(
        "res.company",
        string="Công ty",
        required=True,
        default=lambda self: self.env.company,
    )
    bank_account_ids = fields.One2many(
        "phan.he.bank.account",
        "provider_id",
        string="Tài khoản ngân hàng",
    )
    bank_account_count = fields.Integer(compute="_compute_bank_account_count")
    # Giữ field cũ để tương thích dữ liệu demo/cũ
    account_name = fields.Char(string="Tên tài khoản (mặc định)")
    account_number = fields.Char(string="Số tài khoản (mặc định)")
    bank_name = fields.Char(string="Ngân hàng (mặc định)")
    bank_branch = fields.Char(string="Chi nhánh (mặc định)")
    transfer_content_template = fields.Char(string="Nội dung CK mẫu")
    active = fields.Boolean(default=True)
    note = fields.Text(string="Ghi chú")
    service_ids = fields.One2many("phan.he.service", "provider_id", string="Hợp đồng")

    def _compute_bank_account_count(self):
        for rec in self:
            rec.bank_account_count = len(rec.bank_account_ids)

    def action_open_bank_accounts(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": "Tài khoản ngân hàng",
            "res_model": "phan.he.bank.account",
            "view_mode": "list,form",
            "domain": [("provider_id", "=", self.id)],
            "context": {"default_provider_id": self.id},
        }

    def _phan_he_service_code(self):
        return self._phan_he_shared_service_code()

    def _phan_he_internet_menu_codes(self, operation):
        access = self.env["phan.he.module.access"]
        if hasattr(access, "server_operation_allowed") and access.server_operation_allowed(
            "settings_provider", operation
        ):
            return []
        if self._phan_he_camera_setting_ok("setting_provider", operation):
            return []
        from .internet_menu_permission import SERVICE_READ_MENUS
        if operation == "read":
            return list(SERVICE_READ_MENUS) + ["setting_provider"]
        return ["setting_provider"]

    def unlink(self):
        """Gỡ liên kết hợp đồng / thanh toán (kể cả đã ẩn) rồi xóa."""
        ids = tuple(self.ids)
        if not ids:
            return True
        cr = self.env.cr
        cr.execute(
            "UPDATE phan_he_service SET provider_id = NULL WHERE provider_id IN %s",
            [ids],
        )
        cr.execute(
            "UPDATE phan_he_payment SET provider_id = NULL, bank_account_id = NULL WHERE provider_id IN %s",
            [ids],
        )
        cr.execute(
            """
            UPDATE phan_he_payment SET bank_account_id = NULL
            WHERE bank_account_id IN (
                SELECT id FROM phan_he_bank_account WHERE provider_id IN %s
            )
            """,
            [ids],
        )
        cr.execute(
            "UPDATE phan_he_invoice SET provider_id = NULL WHERE provider_id IN %s",
            [ids],
        )
        self.env.invalidate_all()
        return super().unlink()


class PhanHeBankAccount(models.Model):
    _name = "phan.he.bank.account"
    _description = "Tài khoản ngân hàng nhận"
    _inherit = ["phan.he.access.mixin"]
    _order = "provider_id, name"
    _rec_names_search = ["name", "account_number", "bank_name"]

    name = fields.Char(string="Tên hiển thị", compute="_compute_name", store=True)
    provider_id = fields.Many2one(
        "phan.he.provider",
        string="Nhà cung cấp",
        required=True,
        ondelete="cascade",
        index=True,
    )
    account_name = fields.Char(string="Tên tài khoản", required=True)
    account_number = fields.Char(string="Số tài khoản", required=True)
    bank_name = fields.Char(string="Ngân hàng", required=True)
    bank_branch = fields.Char(string="Chi nhánh")
    transfer_content_template = fields.Char(string="Nội dung chuyển khoản mẫu")
    is_default = fields.Boolean(string="Mặc định")
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        related="provider_id.company_id",
        store=True,
        readonly=True,
    )
    note = fields.Text(string="Ghi chú")

    @api.depends("provider_id", "bank_name", "account_number")
    def _compute_name(self):
        for rec in self:
            parts = []
            if rec.provider_id:
                parts.append(rec.provider_id.name)
            if rec.bank_name:
                parts.append(rec.bank_name)
            if rec.account_number:
                parts.append(rec.account_number)
            rec.name = " — ".join(parts) if parts else "Tài khoản"

    def _phan_he_service_code(self):
        return self._phan_he_shared_service_code()

    def _phan_he_internet_menu_codes(self, operation):
        if self._phan_he_camera_setting_ok("setting_bank", operation):
            return []
        from .internet_menu_permission import SERVICE_READ_MENUS
        if operation == "read":
            return list(SERVICE_READ_MENUS) + ["setting_bank"]
        return ["setting_bank"]
