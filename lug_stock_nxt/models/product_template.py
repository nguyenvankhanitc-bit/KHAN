# -*- coding: utf-8 -*-
from odoo import api, fields, models


class ProductTemplate(models.Model):
    _inherit = "product.template"

    nxt_origin = fields.Char(
        string="Xuất xứ",
        index=True,
        help="Xuất xứ vật tư/hàng hóa (VD: VIET NAM, CHÍNH HÃNG).",
    )
    nxt_group_code = fields.Char(
        string="Mã nhóm vật tư",
        index=True,
        help="Mã nhóm vật tư theo hệ thống Sáng Tâm (VD: 2.2.1 TB_CAMERA, 2.2.4 TB_MAYTINH).",
    )
    nxt_department_code = fields.Char(
        string="Mã bộ phận",
        index=True,
        help="Mã bộ phận/cửa hàng sử dụng mặc định (VD: SANGTAM, LUG_VC304_L3, LUG_HVP).",
    )


class StockQuant(models.Model):
    _inherit = "stock.quant"

    nxt_product_code = fields.Char(
        string="Mã vật tư",
        related="product_id.default_code",
        readonly=True,
    )
    nxt_origin = fields.Char(
        string="Xuất xứ",
        related="product_id.product_tmpl_id.nxt_origin",
        readonly=True,
    )
    nxt_group_code = fields.Char(
        string="Mã nhóm vật tư",
        related="product_id.product_tmpl_id.nxt_group_code",
        readonly=True,
    )
    nxt_department_code = fields.Char(
        string="Mã bộ phận",
        related="product_id.product_tmpl_id.nxt_department_code",
        readonly=True,
    )
    nxt_warehouse_code = fields.Char(
        string="Mã kho",
        compute="_compute_nxt_warehouse_info",
    )
    nxt_region_code = fields.Char(
        string="Mã khu vực",
        compute="_compute_nxt_warehouse_info",
    )

    @api.depends("location_id", "warehouse_id", "warehouse_id.nxt_store_code", "warehouse_id.nxt_region")
    def _compute_nxt_warehouse_info(self):
        for q in self:
            wh = q.warehouse_id
            if not wh and q.location_id:
                wh = self.env["stock.warehouse"].sudo().search(
                    [("view_location_id", "parent_of", q.location_id.id)],
                    limit=1,
                )
            q.nxt_warehouse_code = (wh.nxt_store_code or wh.code or "") if wh else ""
            q.nxt_region_code = (wh.nxt_region or "") if wh else ""
