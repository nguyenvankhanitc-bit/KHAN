# -*- coding: utf-8 -*-
from odoo import api, fields, models


class StockNxtRegion(models.Model):
    """Danh mục Miền / Khu vực — gom nhóm kho trong màn hình Kho hàng và
    báo cáo Tổng hợp NXT theo cột. Đổi tên ở đây áp dụng cho mọi kho."""

    _name = "stock.nxt.region"
    _description = "Miền / Khu vực (NXT)"
    _order = "sequence, name, id"

    name = fields.Char(string="Tên Miền / Khu vực", required=True, translate=False)
    sequence = fields.Integer(string="Thứ tự", default=10)
    active = fields.Boolean(string="Đang dùng", default=True)
    note = fields.Char(string="Ghi chú")
    warehouse_ids = fields.One2many("stock.warehouse", "nxt_region_id", string="Kho hàng")
    warehouse_count = fields.Integer(string="Số kho", compute="_compute_warehouse_count")

    _name_uniq = models.Constraint("unique(name)", "Tên Miền / Khu vực đã tồn tại.")

    @api.depends("warehouse_ids")
    def _compute_warehouse_count(self):
        data = self.env["stock.warehouse"].with_context(active_test=False)._read_group(
            [("nxt_region_id", "in", self.ids)], ["nxt_region_id"], ["__count"]
        )
        counts = {region.id: count for region, count in data}
        for rec in self:
            rec.warehouse_count = counts.get(rec.id, 0)

    @api.model
    def _get_or_create_by_name(self, name):
        """Tìm Miền theo tên (bỏ khoảng trắng thừa, không phân biệt hoa thường); chưa có thì tạo."""
        name = " ".join((name or "").split())
        if not name:
            return self.browse()
        region = self.with_context(active_test=False).search([("name", "=ilike", name)], limit=1)
        return region or self.create({"name": name})

    def write(self, vals):
        old_names = {rec.id: rec.name for rec in self} if "name" in vals else {}
        res = super().write(vals)
        if old_names:
            # Mã cột NXT dạng "<Miền>_<Mã kho>": đổi tiền tố theo tên mới
            Warehouse = self.env["stock.warehouse"].with_context(active_test=False)
            for rec in self:
                old = old_names.get(rec.id)
                if not old or old == rec.name:
                    continue
                prefix = f"{old}_"
                for wh in Warehouse.search([("nxt_region_id", "=", rec.id), ("nxt_column_code", "=like", f"{prefix}%")]):
                    wh.nxt_column_code = f"{rec.name}_{wh.nxt_column_code[len(prefix):]}"
        return res

    def action_open_warehouses(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("stock.action_warehouse_form")
        action["domain"] = [("nxt_region_id", "=", self.id)]
        action["context"] = {"default_nxt_region_id": self.id}
        action["name"] = f"Kho hàng – {self.name}"
        return action
