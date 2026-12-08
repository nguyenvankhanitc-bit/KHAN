# -*- coding: utf-8 -*-
from odoo import api, fields, models


class StockWarehouse(models.Model):
    _inherit = "stock.warehouse"

    nxt_region_id = fields.Many2one(
        "stock.nxt.region",
        string="Miền / Khu vực",
        index=True,
        ondelete="restrict",
        help="Chọn trong danh mục Miền / Khu vực (Tồn kho › Cấu hình › Miền / Khu vực).",
    )
    # Giữ trường chữ (lưu sẵn) để các báo cáo / bộ lọc cũ dùng tên Miền vẫn chạy.
    nxt_region = fields.Char(
        string="Tên Miền / Khu vực",
        related="nxt_region_id.name",
        store=True,
        index=True,
        readonly=True,
    )
    nxt_store_code = fields.Char(
        string="Mã kho",
        index=True,
        help="Mã kho / cửa hàng đầy đủ (VD: AEHD, LUG_AEHD, DIA_VCBT).",
    )
    nxt_column_code = fields.Char(
        string="Mã cột NXT",
        index=True,
        help="Tên cột đầy đủ trong báo cáo Tổng hợp nhập xuất tồn theo cột (VD: Miền Bắc_AEHD).",
    )
    # Ô chữ do người dùng tự nhập (không ảnh hưởng vị trí kho / liên hệ hệ thống)
    nxt_location_note = fields.Char(string="Vị trí tồn kho")
    nxt_address = fields.Char(string="Địa chỉ")
    nxt_is_warranty = fields.Boolean(
        string="Kho bảo hành (BH)",
        default=False,
        help="Đánh dấu kho bảo hành / sửa chữa (hậu tố _BH).",
    )

    @api.model
    def _nxt_convert_region_vals(self, vals):
        """Cho phép wizard Import ghi tên Miền (nxt_region) → tự tìm / tạo trong danh mục."""
        if "nxt_region" in vals:
            vals = dict(vals)
            name = vals.pop("nxt_region")
            if "nxt_region_id" not in vals:
                vals["nxt_region_id"] = self.env["stock.nxt.region"]._get_or_create_by_name(name).id or False
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        return super().create([self._nxt_convert_region_vals(v) for v in vals_list])

    def write(self, vals):
        return super().write(self._nxt_convert_region_vals(vals))
