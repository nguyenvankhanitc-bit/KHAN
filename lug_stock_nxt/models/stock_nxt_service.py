# -*- coding: utf-8 -*-
import io
from collections import defaultdict
from datetime import date, datetime, time, timedelta

import xlsxwriter
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.tools import float_round


class StockNxtService(models.AbstractModel):
    _name = "stock.nxt.service"
    _description = "Dịch vụ tính toán Xuất Nhập Tồn & Dashboard Kho"

    # -------------------------------------------------------------------------
    # Helpers
    # -------------------------------------------------------------------------

    def _parse_date_range(self, date_from=None, date_to=None):
        today = fields.Date.context_today(self)
        if not date_from:
            d_from = today.replace(month=1, day=1)
        elif isinstance(date_from, str):
            d_from = fields.Date.from_string(date_from)
        else:
            d_from = date_from

        if not date_to:
            d_to = today
        elif isinstance(date_to, str):
            d_to = fields.Date.from_string(date_to)
        else:
            d_to = date_to

        if d_from > d_to:
            d_from, d_to = d_to, d_from

        dt_from = datetime.combine(d_from, time.min)
        dt_to = datetime.combine(d_to, time.max)
        return d_from, d_to, dt_from, dt_to

    def _get_internal_location_ids(self, warehouse_id=False, warehouse_ids=None):
        Location = self.env["stock.location"].sudo()
        company_id = self.env.company.id
        domain = [
            ("usage", "=", "internal"),
            ("company_id", "in", [company_id, False]),
        ]
        wh_ids = []
        if warehouse_id:
            wh_ids = [int(warehouse_id)]
        elif warehouse_ids:
            wh_ids = [int(w) for w in warehouse_ids]

        if wh_ids:
            warehouses = self.env["stock.warehouse"].sudo().browse(wh_ids).exists()
            view_loc_ids = warehouses.mapped("view_location_id").ids
            if not view_loc_ids:
                return []
            domain.append(("id", "child_of", view_loc_ids))
        return Location.search(domain).ids

    def _get_location_to_warehouse_map(self):
        """Map every internal stock.location id to its owning stock.warehouse."""
        Warehouse = self.env["stock.warehouse"].sudo()
        Location = self.env["stock.location"].sudo()
        warehouses = Warehouse.search([("company_id", "=", self.env.company.id)])
        loc_to_wh = {}
        for wh in warehouses:
            if wh.view_location_id:
                child_locs = Location.search([
                    ("id", "child_of", wh.view_location_id.id),
                    ("usage", "=", "internal"),
                ])
                for loc_id in child_locs.ids:
                    loc_to_wh[loc_id] = wh
        return loc_to_wh, warehouses

    def _get_product_cost_and_price(self, product_ids):
        """Return dicts of {product_id: standard_price}, {product_id: list_price}, and metadata."""
        if not product_ids:
            return {}
        products = self.env["product.product"].sudo().with_company(self.env.company).browse(list(set(product_ids))).exists()
        info = {}
        for p in products:
            tmpl = p.product_tmpl_id
            info[p.id] = {
                "id": p.id,
                "default_code": p.default_code or "",
                "name": p.name or "",
                "uom": p.uom_id.name if p.uom_id else "",
                "origin": tmpl.nxt_origin or "",
                "group_code": tmpl.nxt_group_code or "",
                "department_code": tmpl.nxt_department_code or "",
                "categ_id": p.categ_id.id if p.categ_id else False,
                "categ_name": p.categ_id.name if p.categ_id else "Chưa phân nhóm",
                "standard_price": float(p.standard_price or 0.0),
                "list_price": float(p.list_price or 0.0),
            }
        return info

    def _get_move_sale_unit_price(self, move):
        """Gracefully read sale unit price if sale_stock is installed, else product.list_price."""
        if move and "sale_line_id" in move._fields and move.sale_line_id:
            line = move.sale_line_id
            if "price_reduce_taxexcl" in line._fields and line.price_reduce_taxexcl:
                return float(line.price_reduce_taxexcl)
            discount = float(getattr(line, "discount", 0.0) or 0.0)
            return float(line.price_unit or 0.0) * (1.0 - discount / 100.0)
        if move and move.product_id:
            return float(move.product_id.list_price or 0.0)
        return 0.0

    def _get_move_purchase_unit_price(self, move):
        """Gracefully read purchase unit price if purchase_stock is installed, else product.standard_price."""
        if move and "purchase_line_id" in move._fields and move.purchase_line_id:
            return float(move.purchase_line_id.price_unit or 0.0)
        if move and move.product_id:
            return float(move.product_id.standard_price or 0.0)
        return 0.0

    # -------------------------------------------------------------------------
    # Filter Options
    # -------------------------------------------------------------------------

    @api.model
    def get_filter_options(self):
        company = self.env.company
        warehouses = self.env["stock.warehouse"].sudo().search(
            [("company_id", "=", company.id)],
            order="nxt_region_id, nxt_column_code, name",
        )
        # Thứ tự theo danh mục Miền / Khu vực
        regions = [r.name for r in self.env["stock.nxt.region"].sudo().search([]) if r in warehouses.nxt_region_id]
        categories = self.env["product.category"].sudo().search([], order="complete_name")
        products = self.env["product.product"].sudo().search(
            [("is_storable", "=", True)], limit=200, order="default_code, name"
        )
        self.env.cr.execute(
            "SELECT DISTINCT nxt_group_code FROM product_template WHERE nxt_group_code IS NOT NULL AND nxt_group_code != '' ORDER BY nxt_group_code"
        )
        group_codes = [r[0] for r in self.env.cr.fetchall()]
        self.env.cr.execute(
            "SELECT DISTINCT nxt_department_code FROM product_template WHERE nxt_department_code IS NOT NULL AND nxt_department_code != '' ORDER BY nxt_department_code"
        )
        department_codes = [r[0] for r in self.env.cr.fetchall()]
        return {
            "company_name": company.name,
            "currency_symbol": company.currency_id.symbol or "đ",
            "warehouses": [
                {
                    "id": w.id,
                    "name": w.name,
                    "code": w.code,
                    "nxt_store_code": w.nxt_store_code or w.code or "",
                    "nxt_region": w.nxt_region or "",
                    "nxt_column_code": w.nxt_column_code or w.name,
                }
                for w in warehouses
            ],
            "regions": regions,
            "group_codes": group_codes,
            "department_codes": department_codes,
            "categories": [{"id": c.id, "name": c.complete_name} for c in categories],
            "sample_products": [
                {
                    "id": p.id,
                    "code": p.default_code or "",
                    "name": p.name or "",
                    "label": f"[{p.default_code}] {p.name}" if p.default_code else p.name,
                }
                for p in products
            ],
        }

    @api.model
    def search_products(self, query="", limit=30):
        domain = [("is_storable", "=", True)]
        if query:
            domain = [
                "&",
                ("is_storable", "=", True),
                "|",
                ("default_code", "ilike", query),
                ("name", "ilike", query),
            ]
        products = self.env["product.product"].sudo().search(domain, limit=int(limit), order="default_code, name")
        return [
            {
                "id": p.id,
                "code": p.default_code or "",
                "name": p.name or "",
                "label": f"[{p.default_code}] {p.name}" if p.default_code else p.name,
            }
            for p in products
        ]

    # -------------------------------------------------------------------------
    # Quick Actions
    # -------------------------------------------------------------------------

    @api.model
    def action_quick_picking(self, kind):
        if kind == "inventory":
            return self.env.ref("stock.action_view_inventory_tree").read()[0]

        code_map = {
            "incoming": "incoming",
            "outgoing": "outgoing",
            "internal": "internal",
        }
        code = code_map.get(kind, "incoming")
        picking_type = self.env["stock.picking.type"].sudo().search(
            [("code", "=", code), ("company_id", "=", self.env.company.id)],
            limit=1,
        )
        ctx = {}
        if picking_type:
            ctx["default_picking_type_id"] = picking_type.id
        form_view_id = False
        xmlid = {"outgoing": "view_picking_nxt_issue_form", "internal": "view_picking_nxt_issue_form",
                 "incoming": "view_picking_nxt_receipt_form"}.get(code)
        issue_view = self.env.ref("lug_stock_nxt.%s" % xmlid, raise_if_not_found=False) if xmlid else False
        if issue_view:
            form_view_id = issue_view.id
        return {
            "type": "ir.actions.act_window",
            "name": {
                "incoming": "Phiếu nhập kho",
                "outgoing": "Phiếu xuất kho",
                "internal": "Phiếu chuyển kho",
            }.get(code, "Phiếu kho"),
            "res_model": "stock.picking",
            "view_mode": "form",
            "views": [(form_view_id, "form")],
            "target": "current",
            "context": ctx,
        }

    @api.model
    def action_open_record(self, model_name, res_id):
        if model_name not in ("stock.picking", "product.product", "res.partner"):
            return False
        form_view_id = False
        if model_name == "stock.picking":
            # phiếu xuất kho / chuyển kho: mở form riêng (Chi tiết mặt hàng có Mã số, Đvt, Đơn giá, Thành tiền)
            picking = self.env["stock.picking"].browse(int(res_id)).exists()
            form_view_id = picking._nxt_form_view_id() if picking else False
        return {
            "type": "ir.actions.act_window",
            "res_model": model_name,
            "res_id": int(res_id),
            "view_mode": "form",
            "views": [(form_view_id, "form")],
            "target": "current",
        }

    @api.model
    def action_open_menu_target(self, target_key):
        """Open native Odoo stock/catalog/settings views from the left sidebar."""
        if target_key in ("incoming", "outgoing", "internal"):
            title_map = {
                "incoming": "Phiếu nhập kho",
                "outgoing": "Phiếu xuất kho",
                "internal": "Phiếu chuyển kho",
            }
            picking_type = self.env["stock.picking.type"].sudo().search(
                [("code", "=", target_key), ("company_id", "=", self.env.company.id)],
                limit=1,
            )
            ctx = {}
            if picking_type:
                ctx["default_picking_type_id"] = picking_type.id
            form_view_id = False
            xmlid = {"outgoing": "view_picking_nxt_issue_form", "internal": "view_picking_nxt_issue_form",
                     "incoming": "view_picking_nxt_receipt_form"}[target_key]
            issue_view = self.env.ref("lug_stock_nxt.%s" % xmlid, raise_if_not_found=False)
            if issue_view:
                form_view_id = issue_view.id
            return {
                "type": "ir.actions.act_window",
                "name": title_map[target_key],
                "res_model": "stock.picking",
                "view_mode": "list,form",
                "views": [(False, "list"), (form_view_id, "form")],
                "domain": [("picking_type_code", "=", target_key)],
                "context": ctx,
                "target": "current",
            }
        xmlid_map = {
            "inventory": "stock.action_view_inventory_tree",
            "quants": "stock.dashboard_open_quants",
            "products": "stock.product_template_action_product",
            "partners": "base.action_partner_form",
            "users": "base.action_res_users",
            "settings": "stock.action_stock_config_settings",
            "warehouses": "stock.action_warehouse_form",
            "export_matrix": "lug_stock_nxt.action_stock_nxt_matrix_export",
            "regions": "lug_stock_nxt.action_stock_nxt_region",
            "import_excel": "lug_stock_nxt.action_stock_nxt_excel_import",
        }
        xmlid = xmlid_map.get(target_key)
        if not xmlid:
            return False
        action = self.env.ref(xmlid, raise_if_not_found=False)
        if action:
            return action.read()[0]
        if target_key == "quants":
            return {
                "type": "ir.actions.act_window",
                "name": "Tồn kho hiện tại",
                "res_model": "stock.quant",
                "view_mode": "list,form",
                "views": [(False, "list"), (False, "form")],
                "domain": [("location_id.usage", "=", "internal")],
                "target": "current",
            }
        return False

    @api.model
    def global_search(self, query=""):
        q = (query or "").strip()
        if len(q) < 2:
            return {"products": [], "pickings": [], "partners": []}
        products = self.env["product.product"].sudo().search(
            ["|", ("default_code", "ilike", q), ("name", "ilike", q)],
            limit=6,
        )
        pickings = self.env["stock.picking"].sudo().search(
            ["|", ("name", "ilike", q), ("origin", "ilike", q)],
            limit=5,
            order="id desc",
        )
        partners = self.env["res.partner"].sudo().search(
            [("name", "ilike", q)],
            limit=5,
        )
        return {
            "products": [
                {"id": p.id, "code": p.default_code or "", "name": p.name}
                for p in products
            ],
            "pickings": [
                {"id": pk.id, "name": pk.name, "state": pk.state, "partner": pk.partner_id.name or ""}
                for pk in pickings
            ],
            "partners": [
                {"id": pt.id, "name": pt.name}
                for pt in partners
            ],
        }

    # -------------------------------------------------------------------------
    # 1. DASHBOARD TỔNG QUAN
    # -------------------------------------------------------------------------

    @api.model
    def get_dashboard_data(self, warehouse_id=False):
        company = self.env.company
        today = fields.Date.context_today(self)
        month_start = today.replace(day=1)
        prev_month_start = (month_start - relativedelta(months=1))
        prev_month_end = month_start - timedelta(days=1)

        internal_loc_ids = self._get_internal_location_ids(warehouse_id=warehouse_id)
        loc_to_wh, warehouses = self._get_location_to_warehouse_map()

        # --- Current Inventory via stock.quant ---
        quant_domain = [("location_id", "in", internal_loc_ids)] if internal_loc_ids else [("id", "=", 0)]
        quants = self.env["stock.quant"].sudo().search(quant_domain)

        prod_qty_map = defaultdict(float)
        wh_value_map = defaultdict(float)
        categ_value_map = defaultdict(float)

        quant_product_ids = quants.mapped("product_id").ids
        prod_info = self._get_product_cost_and_price(quant_product_ids)

        total_inv_qty = 0.0
        total_inv_value = 0.0
        for q in quants:
            qty = float(q.quantity or 0.0)
            if qty == 0:
                continue
            p_data = prod_info.get(q.product_id.id)
            if not p_data:
                continue
            cost = p_data["standard_price"]
            val = qty * cost
            prod_qty_map[q.product_id.id] += qty
            total_inv_qty += qty
            total_inv_value += val

            wh = loc_to_wh.get(q.location_id.id)
            wh_name = wh.name if wh else q.location_id.complete_name
            wh_value_map[wh_name] += val
            categ_value_map[p_data["categ_name"]] += val

        active_sku_count = sum(1 for v in prod_qty_map.values() if v > 0)

        # --- Moves in last 6 months for KPIs & Charts ---
        six_months_start = (month_start - relativedelta(months=5))
        dt_6m_start = datetime.combine(six_months_start, time.min)
        dt_today_end = datetime.combine(today, time.max)

        ml_domain = [
            ("state", "=", "done"),
            ("date", ">=", dt_6m_start),
            ("date", "<=", dt_today_end),
            ("company_id", "=", company.id),
        ]
        if internal_loc_ids:
            ml_domain += ["|", ("location_id", "in", internal_loc_ids), ("location_dest_id", "in", internal_loc_ids)]

        move_lines = self.env["stock.move.line"].sudo().search(ml_domain)
        ml_prod_ids = move_lines.mapped("product_id").ids
        missing_pids = [pid for pid in ml_prod_ids if pid not in prod_info]
        if missing_pids:
            prod_info.update(self._get_product_cost_and_price(missing_pids))

        internal_set = set(internal_loc_ids)

        # Buckets
        rev_month = 0.0
        cost_month = 0.0
        rev_prev_month = 0.0
        cost_prev_month = 0.0
        month_out_pickings = set()

        # 6-month series
        month_keys = []
        cur_m = six_months_start
        for _ in range(6):
            month_keys.append(cur_m.strftime("%m/%Y"))
            cur_m = cur_m + relativedelta(months=1)
        m6_in_val = defaultdict(float)
        m6_rev_val = defaultdict(float)

        # 30-day series
        d30_start = today - timedelta(days=29)
        day_keys = [(d30_start + timedelta(days=i)).strftime("%d/%m") for i in range(30)]
        d30_rev = defaultdict(float)
        d30_profit = defaultdict(float)

        # Top 5 selling this month
        top_prod_rev = defaultdict(float)

        for ml in move_lines:
            qty = float(ml.quantity_product_uom or ml.quantity or 0.0)
            if qty <= 0:
                continue
            p_data = prod_info.get(ml.product_id.id)
            if not p_data:
                continue
            ml_date = ml.date.date() if ml.date else today
            m_key = ml_date.strftime("%m/%Y")
            d_key = ml_date.strftime("%d/%m")

            src_in = ml.location_id.id in internal_set
            dst_in = ml.location_dest_id.id in internal_set

            # Incoming from supplier/external
            if dst_in and not src_in and ml.location_id.usage != "inventory":
                unit_buy = self._get_move_purchase_unit_price(ml.move_id)
                m6_in_val[m_key] += qty * unit_buy

            # Outgoing to customer
            elif src_in and not dst_in and ml.location_dest_id.usage == "customer":
                unit_sell = self._get_move_sale_unit_price(ml.move_id)
                unit_cost = p_data["standard_price"]
                rev = qty * unit_sell
                cogs = qty * unit_cost
                prof = rev - cogs

                m6_rev_val[m_key] += rev
                if ml_date >= d30_start:
                    d30_rev[d_key] += rev
                    d30_profit[d_key] += prof

                if ml_date >= month_start:
                    rev_month += rev
                    cost_month += cogs
                    top_prod_rev[ml.product_id.id] += rev
                    if ml.picking_id:
                        month_out_pickings.add(ml.picking_id.id)
                elif prev_month_start <= ml_date <= prev_month_end:
                    rev_prev_month += rev
                    cost_prev_month += cogs

        profit_month = rev_month - cost_month
        profit_prev_month = rev_prev_month - cost_prev_month
        profit_margin_pct = round((profit_month / rev_month * 100.0), 1) if rev_month > 0 else 0.0
        rev_growth_pct = round(((rev_month - rev_prev_month) / rev_prev_month * 100.0), 1) if rev_prev_month > 0 else 0.0
        profit_growth_pct = (
            round(((profit_month - profit_prev_month) / abs(profit_prev_month) * 100.0), 1)
            if profit_prev_month != 0
            else 0.0
        )

        # --- Pickings count this month & today ---
        Picking = self.env["stock.picking"].sudo()
        pick_domain = [
            ("company_id", "=", company.id),
            ("state", "!=", "cancel"),
            ("scheduled_date", ">=", datetime.combine(month_start, time.min)),
            ("scheduled_date", "<=", dt_today_end),
        ]
        if warehouse_id:
            pick_domain.append(("picking_type_id.warehouse_id", "=", int(warehouse_id)))
        month_pickings = Picking.search(pick_domain)
        pickings_month = len(month_pickings)
        pickings_today_in = sum(
            1
            for p in month_pickings
            if p.picking_type_code == "incoming" and p.scheduled_date and p.scheduled_date.date() == today
        )
        pickings_today_out = sum(
            1
            for p in month_pickings
            if p.picking_type_code == "outgoing" and p.scheduled_date and p.scheduled_date.date() == today
        )

        # --- Low stock / Need reorder ---
        orderpoints = self.env["stock.warehouse.orderpoint"].sudo().search([("company_id", "=", company.id)])
        min_qty_by_prod = defaultdict(float)
        for op in orderpoints:
            if warehouse_id and op.warehouse_id.id != int(warehouse_id):
                continue
            min_qty_by_prod[op.product_id.id] += float(op.product_min_qty or 0.0)

        attention_items = []
        out_of_stock_count = 0
        low_stock_count = 0

        # Check all products with orderpoints first, plus storable products with qty <= 0
        check_pids = set(min_qty_by_prod.keys())
        if len(check_pids) < 20:
            extra_prods = self.env["product.product"].sudo().search(
                [("is_storable", "=", True)], limit=50, order="id"
            )
            check_pids.update(extra_prods.ids)

        missing_check = [pid for pid in check_pids if pid not in prod_info]
        if missing_check:
            prod_info.update(self._get_product_cost_and_price(missing_check))

        for pid in check_pids:
            p_data = prod_info.get(pid)
            if not p_data:
                continue
            qty = prod_qty_map.get(pid, 0.0)
            min_q = min_qty_by_prod.get(pid, 0.0)
            if qty <= 0:
                out_of_stock_count += 1
                attention_items.append({
                    "id": pid,
                    "code": p_data["default_code"],
                    "name": p_data["name"],
                    "qty": round(qty, 2),
                    "min_qty": round(min_q, 2),
                    "uom": p_data["uom"],
                    "status": "out",
                    "status_label": "Hết hàng",
                })
            elif min_q > 0 and qty <= min_q:
                low_stock_count += 1
                attention_items.append({
                    "id": pid,
                    "code": p_data["default_code"],
                    "name": p_data["name"],
                    "qty": round(qty, 2),
                    "min_qty": round(min_q, 2),
                    "uom": p_data["uom"],
                    "status": "low",
                    "status_label": "Sắp hết",
                })

        attention_items.sort(key=lambda x: (0 if x["status"] == "out" else 1, x["qty"]))

        # --- Recent pickings ---
        recent_domain = [("company_id", "=", company.id), ("state", "!=", "cancel")]
        if warehouse_id:
            recent_domain.append(("picking_type_id.warehouse_id", "=", int(warehouse_id)))
        recent_recs = Picking.search(recent_domain, limit=8, order="date_done desc, id desc")
        recent_pickings = []
        type_labels = {
            "incoming": "Nhập kho",
            "outgoing": "Xuất kho",
            "internal": "Chuyển kho",
        }
        for pk in recent_recs:
            est_val = 0.0
            for m in pk.move_ids:
                q = float(m.quantity or m.product_uom_qty or 0.0)
                if pk.picking_type_code == "outgoing":
                    est_val += q * self._get_move_sale_unit_price(m)
                else:
                    est_val += q * self._get_move_purchase_unit_price(m)
            dt_show = pk.date_done or pk.scheduled_date
            recent_pickings.append({
                "id": pk.id,
                "name": pk.name,
                "code": pk.picking_type_code or "internal",
                "type_label": type_labels.get(pk.picking_type_code, "Phiếu kho"),
                "date": dt_show.strftime("%d/%m/%Y") if dt_show else "",
                "partner_name": pk.partner_id.name if pk.partner_id else (pk.location_dest_id.complete_name or ""),
                "amount": round(est_val),
                "line_count": len(pk.move_ids),
                "state": pk.state,
            })

        # --- Charts formatting ---
        wh_sorted = sorted(wh_value_map.items(), key=lambda x: x[1], reverse=True)
        if len(wh_sorted) > 6:
            top_wh = wh_sorted[:5]
            other_val = sum(v for _, v in wh_sorted[5:])
            top_wh.append(("Kho khác", other_val))
        else:
            top_wh = wh_sorted

        categ_sorted = sorted(categ_value_map.items(), key=lambda x: x[1], reverse=True)
        if len(categ_sorted) > 6:
            top_cat = categ_sorted[:5]
            other_cat = sum(v for _, v in categ_sorted[5:])
            top_cat.append(("Nhóm khác", other_cat))
        else:
            top_cat = categ_sorted

        top5_sorted = sorted(top_prod_rev.items(), key=lambda x: x[1], reverse=True)[:5]

        return {
            "user_name": self.env.user.name,
            "company_name": company.name,
            "currency_symbol": company.currency_id.symbol or "đ",
            "summary_line": {
                "month_out_count": len(month_out_pickings),
                "revenue_month": round(rev_month),
                "need_reorder_count": out_of_stock_count + low_stock_count,
            },
            "kpi": {
                "inventory_value": round(total_inv_value),
                "inventory_qty": round(total_inv_qty, 2),
                "active_sku_count": active_sku_count,
                "revenue_month": round(rev_month),
                "revenue_growth_pct": rev_growth_pct,
                "profit_month": round(profit_month),
                "profit_margin_pct": profit_margin_pct,
                "profit_growth_pct": profit_growth_pct,
                "pickings_month": pickings_month,
                "pickings_today_in": pickings_today_in,
                "pickings_today_out": pickings_today_out,
                "need_reorder_count": out_of_stock_count + low_stock_count,
                "out_of_stock_count": out_of_stock_count,
                "low_stock_count": low_stock_count,
            },
            "charts": {
                "in_out_6m": {
                    "labels": month_keys,
                    "in_values": [round(m6_in_val[k]) for k in month_keys],
                    "revenue_values": [round(m6_rev_val[k]) for k in month_keys],
                },
                "rev_profit_30d": {
                    "labels": day_keys,
                    "revenue": [round(d30_rev[k]) for k in day_keys],
                    "profit": [round(d30_profit[k]) for k in day_keys],
                },
                "stock_by_warehouse": {
                    "labels": [k for k, _ in top_wh],
                    "values": [round(v) for _, v in top_wh],
                    "total": round(total_inv_value),
                },
                "top5_selling": {
                    "labels": [
                        (prod_info[pid]["name"][:28] + "...") if len(prod_info[pid]["name"]) > 28 else prod_info[pid]["name"]
                        for pid, _ in top5_sorted
                        if pid in prod_info
                    ],
                    "values": [round(v) for pid, v in top5_sorted if pid in prod_info],
                },
                "stock_by_category": {
                    "labels": [k for k, _ in top_cat],
                    "values": [round(v) for _, v in top_cat],
                    "total": round(total_inv_value),
                },
            },
            "attention_items": attention_items[:8],
            "recent_pickings": recent_pickings,
        }

    # -------------------------------------------------------------------------
    # 2. REPORT TAB 1: NHẬP - XUẤT - TỒN (NXT)
    # -------------------------------------------------------------------------

    def _compute_nxt_rows(
        self,
        date_from,
        date_to,
        warehouse_id=False,
        category_id=False,
        search="",
        group_code="",
        department_code="",
    ):
        d_from, d_to, dt_from, dt_to = self._parse_date_range(date_from, date_to)
        internal_loc_ids = self._get_internal_location_ids(warehouse_id=warehouse_id)
        if not internal_loc_ids:
            return [], {"opening": 0, "in_qty": 0, "out_qty": 0, "adj_qty": 0, "closing": 0, "closing_value": 0}, {"labels": [], "in_qty": [], "out_qty": []}

        company_id = self.env.company.id
        cr = self.env.cr

        wh_rec = self.env["stock.warehouse"].sudo().browse(int(warehouse_id)).exists() if warehouse_id else False
        wh_code_default = (wh_rec.nxt_store_code or wh_rec.code or "") if wh_rec else ""
        wh_region_default = (wh_rec.nxt_region or "") if wh_rec else ""

        # Fast SQL aggregation on stock_move_line
        sql = """
            SELECT
                sml.product_id,
                SUM(CASE
                    WHEN sml.date < %(dt_from)s AND sml.location_dest_id = ANY(%(loc_ids)s) AND NOT (sml.location_id = ANY(%(loc_ids)s))
                        THEN COALESCE(sml.quantity_product_uom, sml.quantity, 0)
                    WHEN sml.date < %(dt_from)s AND sml.location_id = ANY(%(loc_ids)s) AND NOT (sml.location_dest_id = ANY(%(loc_ids)s))
                        THEN -COALESCE(sml.quantity_product_uom, sml.quantity, 0)
                    ELSE 0
                END) AS opening_qty,
                SUM(CASE
                    WHEN sml.date >= %(dt_from)s AND sml.date <= %(dt_to)s
                         AND sml.location_dest_id = ANY(%(loc_ids)s) AND NOT (sml.location_id = ANY(%(loc_ids)s))
                        THEN COALESCE(sml.quantity_product_uom, sml.quantity, 0)
                    ELSE 0
                END) AS in_qty,
                SUM(CASE
                    WHEN sml.date >= %(dt_from)s AND sml.date <= %(dt_to)s
                         AND sml.location_id = ANY(%(loc_ids)s) AND NOT (sml.location_dest_id = ANY(%(loc_ids)s))
                        THEN COALESCE(sml.quantity_product_uom, sml.quantity, 0)
                    ELSE 0
                END) AS out_qty,
                SUM(CASE
                    WHEN sml.date >= %(dt_from)s AND sml.date <= %(dt_to)s
                         AND sml.location_dest_id = ANY(%(loc_ids)s) AND NOT (sml.location_id = ANY(%(loc_ids)s))
                         AND src.usage = 'inventory'
                        THEN COALESCE(sml.quantity_product_uom, sml.quantity, 0)
                    WHEN sml.date >= %(dt_from)s AND sml.date <= %(dt_to)s
                         AND sml.location_id = ANY(%(loc_ids)s) AND NOT (sml.location_dest_id = ANY(%(loc_ids)s))
                         AND dst.usage = 'inventory'
                        THEN -COALESCE(sml.quantity_product_uom, sml.quantity, 0)
                    ELSE 0
                END) AS adj_qty
            FROM stock_move_line sml
            JOIN stock_location src ON src.id = sml.location_id
            JOIN stock_location dst ON dst.id = sml.location_dest_id
            WHERE sml.state = 'done'
              AND sml.company_id = %(company_id)s
              AND sml.date <= %(dt_to)s
              AND (sml.location_id = ANY(%(loc_ids)s) OR sml.location_dest_id = ANY(%(loc_ids)s))
            GROUP BY sml.product_id
        """
        cr.execute(sql, {
            "dt_from": dt_from,
            "dt_to": dt_to,
            "loc_ids": internal_loc_ids,
            "company_id": company_id,
        })
        sql_rows = cr.fetchall()

        product_ids = [r[0] for r in sql_rows if r[0]]
        prod_info = self._get_product_cost_and_price(product_ids)

        # When filtering "Tất cả kho", infer primary warehouse per product from current stock.quant
        prod_wh_map = {}
        if not wh_rec and product_ids:
            loc_to_wh, _ = self._get_location_to_warehouse_map()
            quants = self.env["stock.quant"].sudo().search([
                ("product_id", "in", product_ids),
                ("location_id", "in", internal_loc_ids),
            ])
            for q in quants:
                if q.product_id.id not in prod_wh_map and q.location_id.id in loc_to_wh:
                    prod_wh_map[q.product_id.id] = loc_to_wh[q.location_id.id]

        q_lower = (search or "").strip().lower()
        cat_filter = int(category_id) if category_id else False
        grp_filter = (group_code or "").strip()
        dept_filter = (department_code or "").strip()

        rows = []
        totals = {"opening": 0.0, "in_qty": 0.0, "out_qty": 0.0, "adj_qty": 0.0, "closing": 0.0, "closing_value": 0.0}
        for pid, opening, in_q, out_q, adj_q in sql_rows:
            p = prod_info.get(pid)
            if not p:
                continue
            if cat_filter and p["categ_id"] != cat_filter:
                continue
            if grp_filter and p["group_code"] != grp_filter:
                continue
            if dept_filter and p["department_code"] != dept_filter:
                continue
            if q_lower and q_lower not in p["default_code"].lower() and q_lower not in p["name"].lower():
                continue

            opening = float(opening or 0.0)
            in_q = float(in_q or 0.0)
            out_q = float(out_q or 0.0)
            adj_q = float(adj_q or 0.0)
            # Công thức chuẩn: Tồn cuối kỳ = Tồn đầu kỳ + Nhập trong kỳ - Xuất trong kỳ
            closing = opening + in_q - out_q
            if opening == 0 and in_q == 0 and out_q == 0 and closing == 0:
                continue
            closing_val = closing * p["standard_price"]

            row_wh = wh_rec or prod_wh_map.get(pid)
            row_wh_code = wh_code_default or ((row_wh.nxt_store_code or row_wh.code or "") if row_wh else "")
            row_region = wh_region_default or ((row_wh.nxt_region or "") if row_wh else "")

            rows.append({
                "product_id": pid,
                "code": p["default_code"],
                "name": p["name"],
                "origin": p["origin"],
                "group_code": p["group_code"],
                "uom": p["uom"],
                "warehouse_code": row_wh_code,
                "region_code": row_region,
                "department_code": p["department_code"],
                "opening": round(opening, 2),
                "in_qty": round(in_q, 2),
                "out_qty": round(out_q, 2),
                "adj_qty": round(adj_q, 2),
                "closing": round(closing, 2),
                "closing_value": round(closing_val),
            })
            totals["opening"] += opening
            totals["in_qty"] += in_q
            totals["out_qty"] += out_q
            totals["adj_qty"] += adj_q
            totals["closing"] += closing
            totals["closing_value"] += closing_val

        rows.sort(key=lambda r: (r["code"] or "ZZZ", r["name"]))
        totals = {k: (round(v) if k == "closing_value" else round(v, 2)) for k, v in totals.items()}

        # Monthly In/Out Chart
        chart_sql = """
            SELECT
                TO_CHAR(DATE_TRUNC('month', sml.date), 'MM/YYYY') AS m_label,
                DATE_TRUNC('month', sml.date) AS m_sort,
                SUM(CASE
                    WHEN sml.location_dest_id = ANY(%(loc_ids)s) AND NOT (sml.location_id = ANY(%(loc_ids)s))
                        THEN COALESCE(sml.quantity_product_uom, sml.quantity, 0)
                    ELSE 0
                END) AS in_qty,
                SUM(CASE
                    WHEN sml.location_id = ANY(%(loc_ids)s) AND NOT (sml.location_dest_id = ANY(%(loc_ids)s))
                        THEN COALESCE(sml.quantity_product_uom, sml.quantity, 0)
                    ELSE 0
                END) AS out_qty
            FROM stock_move_line sml
            JOIN stock_location src ON src.id = sml.location_id
            JOIN stock_location dst ON dst.id = sml.location_dest_id
            WHERE sml.state = 'done'
              AND sml.company_id = %(company_id)s
              AND sml.date >= %(dt_from)s AND sml.date <= %(dt_to)s
              AND (sml.location_id = ANY(%(loc_ids)s) OR sml.location_dest_id = ANY(%(loc_ids)s))
            GROUP BY 1, 2
            ORDER BY 2
        """
        cr.execute(chart_sql, {
            "dt_from": dt_from,
            "dt_to": dt_to,
            "loc_ids": internal_loc_ids,
            "company_id": company_id,
        })
        c_rows = cr.fetchall()
        monthly_chart = {
            "labels": [r[0] for r in c_rows],
            "in_qty": [round(float(r[2] or 0.0), 2) for r in c_rows],
            "out_qty": [round(float(r[3] or 0.0), 2) for r in c_rows],
        }
        return rows, totals, monthly_chart

    @api.model
    def get_report_nxt(
        self,
        date_from=None,
        date_to=None,
        warehouse_id=False,
        category_id=False,
        search="",
        page=1,
        page_size=25,
        group_code="",
        department_code="",
    ):
        rows, totals, monthly_chart = self._compute_nxt_rows(
            date_from=date_from,
            date_to=date_to,
            warehouse_id=warehouse_id,
            category_id=category_id,
            search=search,
            group_code=group_code,
            department_code=department_code,
        )
        total_count = len(rows)
        page = max(1, int(page or 1))
        page_size = max(1, int(page_size or 25))
        start = (page - 1) * page_size
        end = start + page_size
        return {
            "rows": rows[start:end],
            "totals": totals,
            "total_count": total_count,
            "page": page,
            "page_size": page_size,
            "monthly_chart": monthly_chart,
        }

    # -------------------------------------------------------------------------
    # 3. REPORT TAB 2: THẺ KHO (STOCK CARD)
    # -------------------------------------------------------------------------

    @api.model
    def get_report_stock_card(self, product_id=False, date_from=None, date_to=None, warehouse_id=False):
        if not product_id:
            return {"product": False, "opening": 0.0, "closing": 0.0, "rows": []}
        d_from, d_to, dt_from, dt_to = self._parse_date_range(date_from, date_to)
        internal_loc_ids = self._get_internal_location_ids(warehouse_id=warehouse_id)
        internal_set = set(internal_loc_ids)
        product = self.env["product.product"].sudo().browse(int(product_id)).exists()
        if not product or not internal_loc_ids:
            return {"product": False, "opening": 0.0, "closing": 0.0, "rows": []}

        # Opening qty before dt_from
        self.env.cr.execute(
            """
            SELECT COALESCE(SUM(CASE
                WHEN location_dest_id = ANY(%s) AND NOT (location_id = ANY(%s))
                    THEN COALESCE(quantity_product_uom, quantity, 0)
                WHEN location_id = ANY(%s) AND NOT (location_dest_id = ANY(%s))
                    THEN -COALESCE(quantity_product_uom, quantity, 0)
                ELSE 0
            END), 0)
            FROM stock_move_line
            WHERE state = 'done'
              AND company_id = %s
              AND product_id = %s
              AND date < %s
              AND (location_id = ANY(%s) OR location_dest_id = ANY(%s))
            """,
            (
                internal_loc_ids,
                internal_loc_ids,
                internal_loc_ids,
                internal_loc_ids,
                self.env.company.id,
                product.id,
                dt_from,
                internal_loc_ids,
                internal_loc_ids,
            ),
        )
        opening = float(self.env.cr.fetchone()[0] or 0.0)

        move_lines = self.env["stock.move.line"].sudo().search(
            [
                ("state", "=", "done"),
                ("company_id", "=", self.env.company.id),
                ("product_id", "=", product.id),
                ("date", ">=", dt_from),
                ("date", "<=", dt_to),
                "|",
                ("location_id", "in", internal_loc_ids),
                ("location_dest_id", "in", internal_loc_ids),
            ],
            order="date asc, id asc",
        )

        balance = opening
        rows = []
        for ml in move_lines:
            src_in = ml.location_id.id in internal_set
            dst_in = ml.location_dest_id.id in internal_set
            if src_in and dst_in:
                # Internal move inside the selected scope — show as transfer with 0 net change
                in_q = 0.0
                out_q = 0.0
                kind = "Chuyển nội bộ"
            elif dst_in and not src_in:
                qty = float(ml.quantity_product_uom or ml.quantity or 0.0)
                in_q = qty
                out_q = 0.0
                balance += qty
                kind = "Điều chỉnh (+)" if ml.location_id.usage == "inventory" else "Nhập kho"
            else:
                qty = float(ml.quantity_product_uom or ml.quantity or 0.0)
                in_q = 0.0
                out_q = qty
                balance -= qty
                kind = "Điều chỉnh (-)" if ml.location_dest_id.usage == "inventory" else "Xuất kho"

            rows.append({
                "id": ml.id,
                "picking_id": ml.picking_id.id if ml.picking_id else False,
                "date": ml.date.strftime("%d/%m/%Y %H:%M") if ml.date else "",
                "reference": ml.picking_id.name if ml.picking_id else (ml.reference or ""),
                "kind": kind,
                "partner": ml.picking_id.partner_id.name if (ml.picking_id and ml.picking_id.partner_id) else "",
                "location_from": ml.location_id.complete_name,
                "location_to": ml.location_dest_id.complete_name,
                "in_qty": round(in_q, 2),
                "out_qty": round(out_q, 2),
                "balance": round(balance, 2),
            })

        return {
            "product": {
                "id": product.id,
                "code": product.default_code or "",
                "name": product.name,
                "uom": product.uom_id.name if product.uom_id else "",
            },
            "opening": round(opening, 2),
            "closing": round(balance, 2),
            "rows": rows,
        }

    # -------------------------------------------------------------------------
    # 4. REPORT TAB 3: DOANH THU & LÃI GỘP
    # -------------------------------------------------------------------------

    @api.model
    def get_report_revenue_profit(self, date_from=None, date_to=None, warehouse_id=False, search="", page=1, page_size=25):
        d_from, d_to, dt_from, dt_to = self._parse_date_range(date_from, date_to)
        internal_loc_ids = self._get_internal_location_ids(warehouse_id=warehouse_id)
        if not internal_loc_ids:
            return {"rows": [], "totals": {}, "total_count": 0, "chart": {"labels": [], "revenue": [], "profit": []}}

        move_lines = self.env["stock.move.line"].sudo().search([
            ("state", "=", "done"),
            ("company_id", "=", self.env.company.id),
            ("date", ">=", dt_from),
            ("date", "<=", dt_to),
            ("location_id", "in", internal_loc_ids),
            ("location_dest_id.usage", "=", "customer"),
        ])

        prod_info = self._get_product_cost_and_price(move_lines.mapped("product_id").ids)
        agg = defaultdict(lambda: {"pickings": set(), "qty_out": 0.0, "revenue": 0.0, "cogs": 0.0})

        for ml in move_lines:
            qty = float(ml.quantity_product_uom or ml.quantity or 0.0)
            if qty <= 0:
                continue
            pid = ml.product_id.id
            p = prod_info.get(pid)
            if not p:
                continue
            unit_sell = self._get_move_sale_unit_price(ml.move_id)
            unit_cost = p["standard_price"]
            bucket = agg[pid]
            if ml.picking_id:
                bucket["pickings"].add(ml.picking_id.id)
            else:
                bucket["pickings"].add(ml.id)
            bucket["qty_out"] += qty
            bucket["revenue"] += qty * unit_sell
            bucket["cogs"] += qty * unit_cost

        q_lower = (search or "").strip().lower()
        rows = []
        tot_sales = 0
        tot_qty = 0.0
        tot_rev = 0.0
        tot_cogs = 0.0

        for pid, b in agg.items():
            p = prod_info[pid]
            if q_lower and q_lower not in p["default_code"].lower() and q_lower not in p["name"].lower():
                continue
            rev = b["revenue"]
            cogs = b["cogs"]
            prof = rev - cogs
            margin = round((prof / rev * 100.0), 1) if rev > 0 else 0.0
            s_cnt = len(b["pickings"])
            rows.append({
                "product_id": pid,
                "code": p["default_code"],
                "name": p["name"],
                "sales_count": s_cnt,
                "qty_out": round(b["qty_out"], 2),
                "revenue": round(rev),
                "cogs": round(cogs),
                "gross_profit": round(prof),
                "margin_pct": margin,
            })
            tot_sales += s_cnt
            tot_qty += b["qty_out"]
            tot_rev += rev
            tot_cogs += cogs

        rows.sort(key=lambda r: r["revenue"], reverse=True)
        tot_prof = tot_rev - tot_cogs
        tot_margin = round((tot_prof / tot_rev * 100.0), 1) if tot_rev > 0 else 0.0

        top10 = rows[:10]
        chart = {
            "labels": [(r["name"][:18] + "...") if len(r["name"]) > 18 else r["name"] for r in top10],
            "revenue": [r["revenue"] for r in top10],
            "profit": [r["gross_profit"] for r in top10],
        }

        total_count = len(rows)
        page = max(1, int(page or 1))
        page_size = max(1, int(page_size or 25))
        start = (page - 1) * page_size
        return {
            "rows": rows[start : start + page_size],
            "totals": {
                "sales_count": tot_sales,
                "qty_out": round(tot_qty, 2),
                "revenue": round(tot_rev),
                "cogs": round(tot_cogs),
                "gross_profit": round(tot_prof),
                "margin_pct": tot_margin,
            },
            "total_count": total_count,
            "page": page,
            "page_size": page_size,
            "chart": chart,
        }

    # -------------------------------------------------------------------------
    # 5. REPORT TAB 4: THEO KHÁCH HÀNG
    # -------------------------------------------------------------------------

    @api.model
    def get_report_by_customer(self, date_from=None, date_to=None, warehouse_id=False, search=""):
        d_from, d_to, dt_from, dt_to = self._parse_date_range(date_from, date_to)
        internal_loc_ids = self._get_internal_location_ids(warehouse_id=warehouse_id)
        if not internal_loc_ids:
            return {"rows": [], "totals": {}}

        move_lines = self.env["stock.move.line"].sudo().search([
            ("state", "=", "done"),
            ("company_id", "=", self.env.company.id),
            ("date", ">=", dt_from),
            ("date", "<=", dt_to),
            ("location_id", "in", internal_loc_ids),
            ("location_dest_id.usage", "=", "customer"),
        ])
        prod_info = self._get_product_cost_and_price(move_lines.mapped("product_id").ids)

        agg = defaultdict(lambda: {"name": "Khách lẻ / Không xác định", "pickings": set(), "qty": 0.0, "revenue": 0.0, "cogs": 0.0})
        for ml in move_lines:
            qty = float(ml.quantity_product_uom or ml.quantity or 0.0)
            if qty <= 0:
                continue
            partner = ml.picking_id.partner_id if ml.picking_id else False
            key = partner.id if partner else 0
            b = agg[key]
            if partner:
                b["name"] = partner.name
            if ml.picking_id:
                b["pickings"].add(ml.picking_id.id)
            p = prod_info.get(ml.product_id.id)
            unit_sell = self._get_move_sale_unit_price(ml.move_id)
            unit_cost = p["standard_price"] if p else 0.0
            b["qty"] += qty
            b["revenue"] += qty * unit_sell
            b["cogs"] += qty * unit_cost

        q_lower = (search or "").strip().lower()
        rows = []
        tot_pick = 0
        tot_qty = 0.0
        tot_rev = 0.0
        tot_cogs = 0.0
        for partner_id, b in agg.items():
            if q_lower and q_lower not in b["name"].lower():
                continue
            prof = b["revenue"] - b["cogs"]
            margin = round((prof / b["revenue"] * 100.0), 1) if b["revenue"] > 0 else 0.0
            p_cnt = len(b["pickings"])
            rows.append({
                "partner_id": partner_id or False,
                "name": b["name"],
                "picking_count": p_cnt,
                "qty": round(b["qty"], 2),
                "revenue": round(b["revenue"]),
                "cogs": round(b["cogs"]),
                "gross_profit": round(prof),
                "margin_pct": margin,
            })
            tot_pick += p_cnt
            tot_qty += b["qty"]
            tot_rev += b["revenue"]
            tot_cogs += b["cogs"]

        rows.sort(key=lambda r: r["revenue"], reverse=True)
        tot_prof = tot_rev - tot_cogs
        return {
            "rows": rows,
            "totals": {
                "picking_count": tot_pick,
                "qty": round(tot_qty, 2),
                "revenue": round(tot_rev),
                "cogs": round(tot_cogs),
                "gross_profit": round(tot_prof),
                "margin_pct": round((tot_prof / tot_rev * 100.0), 1) if tot_rev > 0 else 0.0,
            },
        }

    # -------------------------------------------------------------------------
    # 6. REPORT TAB 5: THEO NHÀ CUNG CẤP
    # -------------------------------------------------------------------------

    @api.model
    def get_report_by_supplier(self, date_from=None, date_to=None, warehouse_id=False, search=""):
        d_from, d_to, dt_from, dt_to = self._parse_date_range(date_from, date_to)
        internal_loc_ids = self._get_internal_location_ids(warehouse_id=warehouse_id)
        if not internal_loc_ids:
            return {"rows": [], "totals": {}}

        move_lines = self.env["stock.move.line"].sudo().search([
            ("state", "=", "done"),
            ("company_id", "=", self.env.company.id),
            ("date", ">=", dt_from),
            ("date", "<=", dt_to),
            ("location_id.usage", "=", "supplier"),
            ("location_dest_id", "in", internal_loc_ids),
        ])

        agg = defaultdict(lambda: {"name": "Nhà cung cấp khác", "pickings": set(), "qty": 0.0, "amount": 0.0})
        for ml in move_lines:
            qty = float(ml.quantity_product_uom or ml.quantity or 0.0)
            if qty <= 0:
                continue
            partner = ml.picking_id.partner_id if ml.picking_id else False
            key = partner.id if partner else 0
            b = agg[key]
            if partner:
                b["name"] = partner.name
            if ml.picking_id:
                b["pickings"].add(ml.picking_id.id)
            unit_buy = self._get_move_purchase_unit_price(ml.move_id)
            b["qty"] += qty
            b["amount"] += qty * unit_buy

        q_lower = (search or "").strip().lower()
        rows = []
        tot_pick = 0
        tot_qty = 0.0
        tot_amt = 0.0
        for partner_id, b in agg.items():
            if q_lower and q_lower not in b["name"].lower():
                continue
            p_cnt = len(b["pickings"])
            rows.append({
                "partner_id": partner_id or False,
                "name": b["name"],
                "picking_count": p_cnt,
                "qty": round(b["qty"], 2),
                "amount": round(b["amount"]),
            })
            tot_pick += p_cnt
            tot_qty += b["qty"]
            tot_amt += b["amount"]

        rows.sort(key=lambda r: r["amount"], reverse=True)
        return {
            "rows": rows,
            "totals": {
                "picking_count": tot_pick,
                "qty": round(tot_qty, 2),
                "amount": round(tot_amt),
            },
        }

    # -------------------------------------------------------------------------
    # 7. REPORT TAB 6: ĐỊNH MỨC THÁNG
    # -------------------------------------------------------------------------

    @api.model
    def get_report_monthly_quota(self, warehouse_id=False, search=""):
        today = fields.Date.context_today(self)
        dt_90_ago = datetime.combine(today - timedelta(days=90), time.min)
        internal_loc_ids = self._get_internal_location_ids(warehouse_id=warehouse_id)
        if not internal_loc_ids:
            return {"rows": []}

        # Current stock by product
        quants = self.env["stock.quant"].sudo().search([("location_id", "in", internal_loc_ids)])
        qty_map = defaultdict(float)
        for q in quants:
            qty_map[q.product_id.id] += float(q.quantity or 0.0)

        # Outgoing qty over last 90 days -> monthly average
        self.env.cr.execute(
            """
            SELECT product_id, COALESCE(SUM(COALESCE(quantity_product_uom, quantity, 0)), 0)
            FROM stock_move_line sml
            JOIN stock_location dst ON dst.id = sml.location_dest_id
            WHERE sml.state = 'done'
              AND sml.company_id = %s
              AND sml.date >= %s
              AND sml.location_id = ANY(%s)
              AND NOT (sml.location_dest_id = ANY(%s))
              AND dst.usage != 'inventory'
            GROUP BY product_id
            """,
            (self.env.company.id, dt_90_ago, internal_loc_ids, internal_loc_ids),
        )
        out_90_map = {r[0]: float(r[1] or 0.0) for r in self.env.cr.fetchall()}

        # Orderpoints
        op_domain = [("company_id", "=", self.env.company.id)]
        if warehouse_id:
            op_domain.append(("warehouse_id", "=", int(warehouse_id)))
        orderpoints = self.env["stock.warehouse.orderpoint"].sudo().search(op_domain)
        min_map = defaultdict(float)
        max_map = defaultdict(float)
        for op in orderpoints:
            min_map[op.product_id.id] += float(op.product_min_qty or 0.0)
            max_map[op.product_id.id] += float(op.product_max_qty or 0.0)

        all_pids = set(qty_map.keys()) | set(out_90_map.keys()) | set(min_map.keys())
        prod_info = self._get_product_cost_and_price(list(all_pids))
        q_lower = (search or "").strip().lower()

        rows = []
        for pid in all_pids:
            p = prod_info.get(pid)
            if not p:
                continue
            if q_lower and q_lower not in p["default_code"].lower() and q_lower not in p["name"].lower():
                continue
            cur_q = qty_map.get(pid, 0.0)
            avg_m = out_90_map.get(pid, 0.0) / 3.0
            min_q = min_map.get(pid, 0.0)
            max_q = max_map.get(pid, 0.0)
            target_q = max_q if max_q > 0 else (avg_m * 1.5 if avg_m > 0 else min_q)
            suggest = max(0.0, target_q - cur_q) if (cur_q <= min_q or (avg_m > 0 and cur_q < avg_m)) else 0.0
            months_cover = round(cur_q / avg_m, 1) if avg_m > 0 else (99.0 if cur_q > 0 else 0.0)

            if cur_q <= 0:
                status = "out"
                status_label = "Hết hàng"
            elif (min_q > 0 and cur_q <= min_q) or (avg_m > 0 and months_cover < 1.0):
                status = "low"
                status_label = "Cần nhập"
            else:
                status = "ok"
                status_label = "Đủ định mức"

            rows.append({
                "product_id": pid,
                "code": p["default_code"],
                "name": p["name"],
                "uom": p["uom"],
                "current_qty": round(cur_q, 2),
                "min_qty": round(min_q, 2),
                "max_qty": round(max_q, 2),
                "avg_monthly_out": round(avg_m, 2),
                "months_cover": months_cover,
                "suggested_order": round(suggest, 2),
                "status": status,
                "status_label": status_label,
            })

        rows.sort(key=lambda r: (0 if r["status"] == "out" else (1 if r["status"] == "low" else 2), -r["suggested_order"]))
        return {"rows": rows[:300]}

    # -------------------------------------------------------------------------
    # 8. REPORT TAB 7: HÀNG TỒN LÂU (AGING STOCK)
    # -------------------------------------------------------------------------

    @api.model
    def get_report_aging(self, warehouse_id=False, min_days=30, search=""):
        today = fields.Date.context_today(self)
        internal_loc_ids = self._get_internal_location_ids(warehouse_id=warehouse_id)
        if not internal_loc_ids:
            return {"rows": [], "totals": {"qty": 0, "value": 0}}

        quants = self.env["stock.quant"].sudo().search([
            ("location_id", "in", internal_loc_ids),
            ("quantity", ">", 0),
        ])
        qty_map = defaultdict(float)
        for q in quants:
            qty_map[q.product_id.id] += float(q.quantity or 0.0)

        if not qty_map:
            return {"rows": [], "totals": {"qty": 0, "value": 0}}

        pids = list(qty_map.keys())
        # Last outgoing date per product
        self.env.cr.execute(
            """
            SELECT product_id, MAX(date)
            FROM stock_move_line
            WHERE state = 'done'
              AND company_id = %s
              AND product_id = ANY(%s)
              AND location_id = ANY(%s)
              AND NOT (location_dest_id = ANY(%s))
            GROUP BY product_id
            """,
            (self.env.company.id, pids, internal_loc_ids, internal_loc_ids),
        )
        last_out_map = {r[0]: r[1] for r in self.env.cr.fetchall()}

        # Fallback: last incoming date if never moved out
        self.env.cr.execute(
            """
            SELECT product_id, MAX(date)
            FROM stock_move_line
            WHERE state = 'done'
              AND company_id = %s
              AND product_id = ANY(%s)
              AND location_dest_id = ANY(%s)
            GROUP BY product_id
            """,
            (self.env.company.id, pids, internal_loc_ids),
        )
        last_in_map = {r[0]: r[1] for r in self.env.cr.fetchall()}

        prod_info = self._get_product_cost_and_price(pids)
        q_lower = (search or "").strip().lower()
        min_d = int(min_days or 0)

        rows = []
        tot_qty = 0.0
        tot_val = 0.0
        for pid, qty in qty_map.items():
            p = prod_info.get(pid)
            if not p:
                continue
            if q_lower and q_lower not in p["default_code"].lower() and q_lower not in p["name"].lower():
                continue
            ref_dt = last_out_map.get(pid) or last_in_map.get(pid)
            days_idle = (today - ref_dt.date()).days if ref_dt else 999
            if days_idle < min_d:
                continue
            val = qty * p["standard_price"]
            if days_idle >= 180:
                bucket = "> 180 ngày"
                level = "danger"
            elif days_idle >= 90:
                bucket = "90 - 180 ngày"
                level = "warning"
            elif days_idle >= 60:
                bucket = "60 - 90 ngày"
                level = "info"
            else:
                bucket = "30 - 60 ngày"
                level = "normal"

            rows.append({
                "product_id": pid,
                "code": p["default_code"],
                "name": p["name"],
                "uom": p["uom"],
                "qty": round(qty, 2),
                "value": round(val),
                "last_out_date": last_out_map[pid].strftime("%d/%m/%Y") if pid in last_out_map and last_out_map[pid] else "Chưa xuất",
                "days_idle": days_idle if ref_dt else 0,
                "bucket": bucket,
                "level": level,
            })
            tot_qty += qty
            tot_val += val

        rows.sort(key=lambda r: (-r["days_idle"], -r["value"]))
        return {
            "rows": rows[:300],
            "totals": {"qty": round(tot_qty, 2), "value": round(tot_val)},
        }

    # -------------------------------------------------------------------------
    # 9. REPORT TAB 8: TỔNG HỢP NHẬP XUẤT TỒN THEO CỘT (MA TRẬN ĐA KHO)
    # -------------------------------------------------------------------------

    def _compute_matrix_data(self, date_to=None, region="", warehouse_ids=None, search="", hide_zero=False):
        _, d_to, _, dt_to = self._parse_date_range(date_from=date_to, date_to=date_to)
        Warehouse = self.env["stock.warehouse"].sudo()
        wh_domain = [("company_id", "=", self.env.company.id)]
        if region:
            wh_domain.append(("nxt_region", "=", region))
        if warehouse_ids:
            wh_domain.append(("id", "in", [int(w) for w in warehouse_ids]))

        warehouses = Warehouse.search(wh_domain, order="nxt_region_id, nxt_column_code, name")
        if not warehouses:
            return d_to, [], []

        Location = self.env["stock.location"].sudo()
        loc_to_wh_id = {}
        all_loc_ids = []
        for wh in warehouses:
            if wh.view_location_id:
                locs = Location.search([
                    ("id", "child_of", wh.view_location_id.id),
                    ("usage", "=", "internal"),
                ])
                for lid in locs.ids:
                    loc_to_wh_id[lid] = wh.id
                    all_loc_ids.append(lid)

        # Compute closing stock per (product_id, location_id) at dt_to
        prod_wh_qty = defaultdict(lambda: defaultdict(float))
        if all_loc_ids:
            self.env.cr.execute(
                """
                SELECT product_id, location_id, SUM(delta) AS qty
                FROM (
                    SELECT product_id, location_dest_id AS location_id,
                           COALESCE(quantity_product_uom, quantity, 0) AS delta
                    FROM stock_move_line
                    WHERE state = 'done' AND company_id = %s AND date <= %s
                      AND location_dest_id = ANY(%s)
                    UNION ALL
                    SELECT product_id, location_id AS location_id,
                           -COALESCE(quantity_product_uom, quantity, 0) AS delta
                    FROM stock_move_line
                    WHERE state = 'done' AND company_id = %s AND date <= %s
                      AND location_id = ANY(%s)
                ) t
                GROUP BY product_id, location_id
                HAVING SUM(delta) != 0
                """,
                (
                    self.env.company.id,
                    dt_to,
                    all_loc_ids,
                    self.env.company.id,
                    dt_to,
                    all_loc_ids,
                ),
            )
            for pid, lid, qty in self.env.cr.fetchall():
                wh_id = loc_to_wh_id.get(lid)
                if wh_id:
                    prod_wh_qty[pid][wh_id] += float(qty or 0.0)

        # Determine product list
        p_domain = [("is_storable", "=", True)]
        if search:
            p_domain = [
                "&",
                ("is_storable", "=", True),
                "|",
                ("default_code", "ilike", search.strip()),
                ("name", "ilike", search.strip()),
            ]
        if hide_zero:
            active_pids = [pid for pid, wm in prod_wh_qty.items() if any(abs(v) > 1e-6 for v in wm.values())]
            p_domain.append(("id", "in", active_pids or [0]))

        products = self.env["product.product"].sudo().search(p_domain, order="default_code, name")

        columns = [
            {
                "id": wh.id,
                "label": wh.nxt_column_code or wh.name,
                "region": wh.nxt_region or "",
            }
            for wh in warehouses
        ]

        rows = []
        for p in products:
            wm = prod_wh_qty.get(p.id, {})
            total = 0.0
            vals = {}
            for wh in warehouses:
                q = round(wm.get(wh.id, 0.0), 2)
                if q != 0:
                    vals[wh.id] = q
                    total += q
            rows.append({
                "product_id": p.id,
                "code": p.default_code or "",
                "name": p.name or "",
                "total": round(total, 2),
                "values": vals,
            })

        return d_to, columns, rows

    @api.model
    def get_report_matrix(self, date_to=None, region="", warehouse_ids=None, search="", hide_zero=True, page=1, page_size=30):
        d_to, columns, rows = self._compute_matrix_data(
            date_to=date_to,
            region=region,
            warehouse_ids=warehouse_ids,
            search=search,
            hide_zero=bool(hide_zero),
        )
        total_count = len(rows)
        page = max(1, int(page or 1))
        page_size = max(1, int(page_size or 30))
        start = (page - 1) * page_size
        return {
            "date_to": d_to.strftime("%d/%m/%Y"),
            "columns": columns,
            "rows": rows[start : start + page_size],
            "total_count": total_count,
            "page": page,
            "page_size": page_size,
        }

    # -------------------------------------------------------------------------
    # 10. EXCEL EXPORTS (XLSXWRITER)
    # -------------------------------------------------------------------------

    @api.model
    def generate_matrix_excel_bytes(self, date_to=None, region="", warehouse_ids=None, hide_zero=False):
        d_to, columns, rows = self._compute_matrix_data(
            date_to=date_to,
            region=region,
            warehouse_ids=warehouse_ids,
            search="",
            hide_zero=bool(hide_zero),
        )
        company = self.env.company
        address_parts = [
            company.street or "",
            company.street2 or "",
            company.city or "",
            company.state_id.name if company.state_id else "",
        ]
        company_address = ", ".join([p for p in address_parts if p])

        output = io.BytesIO()
        wb = xlsxwriter.Workbook(output, {"in_memory": True})
        ws = wb.add_worksheet("Sheet1")

        fmt_company = wb.add_format({"bold": True, "font_size": 12, "font_name": "Arial"})
        fmt_addr = wb.add_format({"font_size": 10, "font_name": "Arial"})
        fmt_title = wb.add_format({"bold": True, "font_size": 14, "font_name": "Arial"})
        fmt_date = wb.add_format({"italic": True, "font_size": 10, "font_name": "Arial"})
        fmt_header = wb.add_format({
            "bold": True,
            "font_size": 10,
            "font_name": "Arial",
            "bg_color": "#1E3A5F",
            "font_color": "#FFFFFF",
            "border": 1,
            "align": "center",
            "valign": "vcenter",
            "text_wrap": True,
        })
        fmt_text = wb.add_format({"font_size": 10, "font_name": "Arial", "border": 1})
        fmt_num = wb.add_format({"font_size": 10, "font_name": "Arial", "border": 1, "num_format": "#,##0.##"})
        fmt_total_lbl = wb.add_format({
            "bold": True,
            "font_size": 10,
            "font_name": "Arial",
            "bg_color": "#E2E8F0",
            "border": 1,
        })
        fmt_total_num = wb.add_format({
            "bold": True,
            "font_size": 10,
            "font_name": "Arial",
            "bg_color": "#E2E8F0",
            "border": 1,
            "num_format": "#,##0.##",
        })

        # Rows 0-4 matching exact Sáng Tâm template
        ws.write(0, 0, (company.name or "").upper(), fmt_company)
        ws.write(1, 0, company_address, fmt_addr)
        ws.write(2, 0, "Tổng hợp nhập xuất tồn theo cột", fmt_title)
        ws.write(3, 0, f"Ngày {d_to.strftime('%d/%m/%Y')}", fmt_date)
        ws.write(4, 0, "")

        # Row 5: Headers
        ws.set_row(5, 28)
        ws.write(5, 0, "Mã vật tư", fmt_header)
        ws.write(5, 1, "Tên vật tư", fmt_header)
        for idx, col in enumerate(columns, start=2):
            ws.write(5, idx, col["label"], fmt_header)
        total_col_idx = 2 + len(columns)
        ws.write(5, total_col_idx, "Tổng tồn", fmt_header)

        ws.set_column(0, 0, 24)
        ws.set_column(1, 1, 42)
        if columns:
            ws.set_column(2, total_col_idx, 18)
        ws.freeze_panes(6, 2)

        col_totals = defaultdict(float)
        grand_total = 0.0

        for r_idx, row in enumerate(rows, start=6):
            ws.write(r_idx, 0, row["code"], fmt_text)
            ws.write(r_idx, 1, row["name"], fmt_text)
            vals = row["values"]
            for c_idx, col in enumerate(columns, start=2):
                v = vals.get(col["id"])
                if v:
                    ws.write_number(r_idx, c_idx, v, fmt_num)
                    col_totals[col["id"]] += v
                else:
                    ws.write_blank(r_idx, c_idx, None, fmt_num)
            if row["total"]:
                ws.write_number(r_idx, total_col_idx, row["total"], fmt_num)
                grand_total += row["total"]
            else:
                ws.write_blank(r_idx, total_col_idx, None, fmt_num)

        # Summary row
        sum_row = 6 + len(rows)
        ws.write(sum_row, 0, "TỔNG CỘNG", fmt_total_lbl)
        ws.write(sum_row, 1, f"{len(rows)} vật tư", fmt_total_lbl)
        for c_idx, col in enumerate(columns, start=2):
            ws.write_number(sum_row, c_idx, round(col_totals[col["id"]], 2), fmt_total_num)
        ws.write_number(sum_row, total_col_idx, round(grand_total, 2), fmt_total_num)

        wb.close()
        filename = f"Tong_hop_nhap_xuat_ton_theo_cot_{d_to.strftime('%Y%m%d')}.xlsx"
        return output.getvalue(), filename

    @api.model
    def generate_nxt_excel_bytes(
        self,
        date_from=None,
        date_to=None,
        warehouse_id=False,
        category_id=False,
        group_code="",
        department_code="",
        search="",
    ):
        d_from, d_to, _, _ = self._parse_date_range(date_from, date_to)
        rows, totals, _ = self._compute_nxt_rows(
            date_from=d_from,
            date_to=d_to,
            warehouse_id=warehouse_id,
            category_id=category_id,
            search=search,
            group_code=group_code,
            department_code=department_code,
        )
        company = self.env.company
        address_parts = [
            company.street or "",
            company.street2 or "",
            company.city or "",
            company.state_id.name if company.state_id else "",
        ]
        company_address = ", ".join([p for p in address_parts if p]) or "32-34 đường 74, Phường Bình Phú, TP. Hồ Chí Minh"

        filter_parts = []
        if warehouse_id:
            wh = self.env["stock.warehouse"].sudo().browse(int(warehouse_id)).exists()
            if wh:
                wh_code = wh.nxt_store_code or wh.code or ""
                filter_parts.append(f"Mã kho: {wh_code} - {wh.name}" if wh_code else f"Kho: {wh.name}")
        else:
            filter_parts.append("Mã kho: Tất cả kho")
        if group_code:
            filter_parts.append(f"Nhóm vật tư: {group_code}")
        if department_code:
            filter_parts.append(f"Bộ phận: {department_code}")
        filter_line = " | ".join(filter_parts)

        output = io.BytesIO()
        wb = xlsxwriter.Workbook(output, {"in_memory": True})
        ws = wb.add_worksheet("Tong_hop_NXT")

        fmt_company = wb.add_format({"bold": True, "font_size": 12, "font_name": "Arial"})
        fmt_addr = wb.add_format({"font_size": 10, "font_name": "Arial"})
        fmt_title = wb.add_format({"bold": True, "font_size": 14, "font_name": "Arial"})
        fmt_sub = wb.add_format({"italic": True, "font_size": 10, "font_name": "Arial"})
        fmt_filter = wb.add_format({"bold": True, "font_size": 10, "font_name": "Arial"})
        fmt_header = wb.add_format({
            "bold": True,
            "font_size": 10,
            "font_name": "Arial",
            "bg_color": "#1E3A5F",
            "font_color": "#FFFFFF",
            "border": 1,
            "align": "center",
            "valign": "vcenter",
            "text_wrap": True,
        })
        fmt_text = wb.add_format({"font_size": 10, "font_name": "Arial", "border": 1})
        fmt_center = wb.add_format({"font_size": 10, "font_name": "Arial", "border": 1, "align": "center"})
        fmt_num = wb.add_format({"font_size": 10, "font_name": "Arial", "border": 1, "num_format": "#,##0.##"})
        fmt_tot_lbl = wb.add_format({"bold": True, "font_size": 10, "font_name": "Arial", "bg_color": "#E2E8F0", "border": 1})
        fmt_tot_num = wb.add_format({"bold": True, "font_size": 10, "font_name": "Arial", "bg_color": "#E2E8F0", "border": 1, "num_format": "#,##0.##"})

        # Đúng 5 dòng header đầu trang theo mẫu CÔNG TY TNHH SÁNG TÂM
        ws.write(0, 0, (company.name or "CÔNG TY TNHH SÁNG TÂM").upper(), fmt_company)
        ws.write(1, 0, company_address, fmt_addr)
        ws.write(2, 0, "Tổng hợp nhập xuất tồn", fmt_title)
        ws.write(3, 0, f"Từ ngày {d_from.strftime('%d/%m/%Y')} đến ngày {d_to.strftime('%d/%m/%Y')}", fmt_sub)
        ws.write(4, 0, filter_line, fmt_filter)
        ws.write(5, 0, "")

        headers = [
            "Mã vật tư",
            "Tên vật tư",
            "Xuất xứ",
            "Mã nhóm vật tư",
            "Đvt",
            "Mã kho",
            "Mã khu vực",
            "Mã bộ phận",
            "Tồn đầu kỳ",
            "Nhập trong kỳ",
            "Xuất trong kỳ",
            "Tồn cuối kỳ",
        ]
        ws.set_row(6, 26)
        for i, h in enumerate(headers):
            ws.write(6, i, h, fmt_header)

        ws.set_column(0, 0, 24)
        ws.set_column(1, 1, 44)
        ws.set_column(2, 2, 14)
        ws.set_column(3, 3, 22)
        ws.set_column(4, 4, 9)
        ws.set_column(5, 5, 16)
        ws.set_column(6, 6, 14)
        ws.set_column(7, 7, 16)
        ws.set_column(8, 11, 14)
        ws.freeze_panes(7, 2)

        for idx, r in enumerate(rows, start=7):
            ws.write(idx, 0, r["code"], fmt_text)
            ws.write(idx, 1, r["name"], fmt_text)
            ws.write(idx, 2, r.get("origin", ""), fmt_center)
            ws.write(idx, 3, r.get("group_code", ""), fmt_text)
            ws.write(idx, 4, r["uom"], fmt_center)
            ws.write(idx, 5, r.get("warehouse_code", ""), fmt_center)
            ws.write(idx, 6, r.get("region_code", ""), fmt_center)
            ws.write(idx, 7, r.get("department_code", ""), fmt_center)
            ws.write_number(idx, 8, r["opening"], fmt_num)
            ws.write_number(idx, 9, r["in_qty"], fmt_num)
            ws.write_number(idx, 10, r["out_qty"], fmt_num)
            ws.write_number(idx, 11, r["closing"], fmt_num)

        sr = 7 + len(rows)
        ws.write(sr, 0, "", fmt_tot_lbl)
        ws.write(sr, 1, f"Tổng cộng ({len(rows)} vật tư)", fmt_tot_lbl)
        for c in range(2, 8):
            ws.write(sr, c, "", fmt_tot_lbl)
        ws.write_number(sr, 8, totals.get("opening", 0), fmt_tot_num)
        ws.write_number(sr, 9, totals.get("in_qty", 0), fmt_tot_num)
        ws.write_number(sr, 10, totals.get("out_qty", 0), fmt_tot_num)
        ws.write_number(sr, 11, totals.get("closing", 0), fmt_tot_num)

        wb.close()
        filename = f"Tong_hop_NXT_{d_from.strftime('%Y%m%d')}_{d_to.strftime('%Y%m%d')}.xlsx"
        return output.getvalue(), filename
