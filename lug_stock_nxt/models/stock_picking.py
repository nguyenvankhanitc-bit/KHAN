# -*- coding: utf-8 -*-
from collections import defaultdict

from odoo import _, api, fields, models
from odoo.exceptions import UserError


_VI_DIGITS = ["không", "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín"]


def _read_triple_vi(num, full=False):
    hundreds = num // 100
    tens = (num % 100) // 10
    ones = num % 10
    parts = []
    if hundreds > 0 or full:
        parts.append(f"{_VI_DIGITS[hundreds]} trăm")
        if tens == 0 and ones > 0:
            parts.append("lẻ")
    if tens > 1:
        parts.append(f"{_VI_DIGITS[tens]} mươi")
        if ones == 1:
            parts.append("mốt")
        elif ones == 5:
            parts.append("lăm")
        elif ones > 0:
            parts.append(_VI_DIGITS[ones])
    elif tens == 1:
        parts.append("mười")
        if ones == 5:
            parts.append("lăm")
        elif ones > 0:
            parts.append(_VI_DIGITS[ones])
    elif ones > 0:
        parts.append(_VI_DIGITS[ones])
    return " ".join(parts)


def _amount_to_words_vi(amount):
    val = int(round(float(amount or 0.0)))
    if val <= 0:
        return ""
    units = ["", "nghìn", "triệu", "tỷ", "nghìn tỷ", "triệu tỷ"]
    groups = []
    while val > 0:
        groups.append(val % 1000)
        val //= 1000
    parts = []
    for i in range(len(groups) - 1, -1, -1):
        g = groups[i]
        if g > 0:
            full = len(parts) > 0
            text = _read_triple_vi(g, full=full)
            unit = units[i] if i < len(units) else ""
            parts.append(f"{text} {unit}".strip())
    sentence = " ".join(parts).strip()
    if not sentence:
        return ""
    return sentence[0].upper() + sentence[1:] + " đồng chẵn."


class StockMove(models.Model):
    _inherit = "stock.move"

    nxt_product_code = fields.Char(
        string="Mã số",
        related="product_id.default_code",
        readonly=True,
    )
    nxt_department_code = fields.Char(
        string="Mã bộ phận",
        index=True,
    )
    nxt_unit_price = fields.Float(
        string="Đơn giá",
        digits=(16, 0),
        default=0.0,
    )
    nxt_stt = fields.Integer(string="STT", compute="_compute_nxt_stt")
    nxt_product_name = fields.Char(string="Tên vật tư / Sản phẩm", related="product_id.name", readonly=True)
    nxt_subtotal = fields.Float(
        string="Thành tiền",
        compute="_compute_nxt_subtotal",
        store=True,
        digits=(16, 0),
    )

    @api.depends("sequence", "picking_id.move_ids")
    def _compute_nxt_stt(self):
        for move in self:
            moves = list(move.picking_id.move_ids.sorted(lambda m: (m.sequence, m.id))) if move.picking_id else []
            move.nxt_stt = (moves.index(move) + 1) if move in moves else len(moves) + 1

    @api.depends("product_uom_qty", "quantity", "nxt_unit_price")
    def _compute_nxt_subtotal(self):
        for move in self:
            qty = float(move.quantity or 0.0)
            if qty <= 0:
                qty = float(move.product_uom_qty or 0.0)
            move.nxt_subtotal = qty * float(move.nxt_unit_price or 0.0)

    @api.model
    def action_nxt_new_picking(self):
        """Nút Phiếu mới trên danh sách sản phẩm Nhập / Xuất / Chuyển kho: mở form phiếu rỗng đúng loại."""
        code = self.env.context.get("nxt_picking_code") or "incoming"
        picking_type = self.env["stock.picking.type"].search(
            [("code", "=", code), ("company_id", "=", self.env.company.id)], limit=1)
        view_id = self.env["stock.picking"]._nxt_form_view_id_for(code)
        return {
            "type": "ir.actions.act_window", "res_model": "stock.picking", "view_mode": "form",
            "views": [(view_id, "form")], "target": "current",
            "context": {"default_picking_type_id": picking_type.id} if picking_type else {},
        }

    def action_nxt_open_picking(self):
        """Bấm vào một dòng sản phẩm: mở phiếu chứa dòng đó (form riêng theo loại phiếu)."""
        self.ensure_one()
        picking = self.picking_id
        return {
            "type": "ir.actions.act_window", "res_model": "stock.picking", "res_id": picking.id,
            "view_mode": "form", "views": [(picking._nxt_form_view_id(), "form")], "target": "current",
        }

    @api.onchange("product_id")
    def _onchange_product_id_nxt_price(self):
        for move in self:
            if move.product_id and not move.nxt_unit_price:
                move.nxt_unit_price = float(move.product_id.standard_price or 0.0)


class StockPicking(models.Model):
    _inherit = "stock.picking"

    @api.model
    def _nxt_form_view_id_for(self, code):
        xmlid = {"outgoing": "view_picking_nxt_issue_form", "internal": "view_picking_nxt_issue_form",
                 "incoming": "view_picking_nxt_receipt_form"}.get(code)
        view = self.env.ref("lug_stock_nxt.%s" % xmlid, raise_if_not_found=False) if xmlid else False
        return view.id if view else False

    def _nxt_form_view_id(self):
        """Id form riêng: Phiếu xuất kho / chuyển kho và Phiếu nhập kho."""
        self.ensure_one()
        xmlid = {"outgoing": "view_picking_nxt_issue_form", "internal": "view_picking_nxt_issue_form",
                 "incoming": "view_picking_nxt_receipt_form"}.get(self.picking_type_code)
        view = self.env.ref("lug_stock_nxt.%s" % xmlid, raise_if_not_found=False) if xmlid else False
        return view.id if view else False

    def get_formview_id(self, access_uid=None):
        # mở phiếu từ mọi nơi (danh sách, liên kết, ô chọn...) đều dùng form riêng cho xuất / chuyển kho
        view_id = self._nxt_form_view_id() if len(self) == 1 else False
        return view_id or super().get_formview_id(access_uid=access_uid)

    nxt_src_warehouse_id = fields.Many2one(
        "stock.warehouse",
        string="Xuất tại kho",
        help="Chọn kho xuất hàng — tự động gán Vị trí nguồn tương ứng.",
    )
    nxt_dest_warehouse_id = fields.Many2one(
        "stock.warehouse",
        string="Nhập tại kho",
        help="Chọn kho nhận hàng (khi xuất điều chuyển giữa các kho) — tự động gán Vị trí đích.",
    )
    nxt_doc_type = fields.Char(
        string="Mã CT",
        default="PX",
        help="Mã chứng từ in trên Phiếu Xuất Kho (VD: PX).",
    )
    nxt_doc_number = fields.Char(
        string="Số CT",
        help="Số chứng từ tùy chỉnh in trên Phiếu Xuất Kho (để trống sẽ lấy từ số phiếu).",
    )
    nxt_debit_account = fields.Char(
        string="TK Nợ",
        default="6413",
    )
    nxt_credit_account = fields.Char(
        string="TK Có",
        default="153",
    )
    nxt_receiver_name = fields.Char(
        string="Họ tên người nhận hàng",
        help="Để trống sẽ tự động lấy theo Đối tác (Liên hệ) trên phiếu.",
    )
    nxt_receiver_phone = fields.Char(
        string="Điện thoại",
        help="Để trống sẽ tự động lấy theo SĐT của Đối tác trên phiếu.",
    )
    nxt_issue_reason = fields.Char(
        string="Lý do xuất kho",
    )
    nxt_department_code = fields.Char(
        string="Mã bộ phận",
        index=True,
        help="Mã bộ phận nhận/sử dụng (VD: SANGTAM, LUG_VC304_L3, LUG_HVP).",
    )
    nxt_attached_docs = fields.Char(
        string="Số chứng từ gốc kèm theo",
    )
    nxt_total_qty = fields.Float(
        string="Tổng SL",
        compute="_compute_nxt_totals",
    )
    nxt_line_count = fields.Integer(
        string="Số mặt hàng",
        compute="_compute_nxt_totals",
    )
    nxt_product_summary = fields.Char(
        string="Danh sách sản phẩm",
        compute="_compute_nxt_totals",
    )
    nxt_total_amount = fields.Float(
        string="Tổng thành tiền",
        compute="_compute_nxt_totals",
        digits=(16, 0),
    )
    nxt_amount_words = fields.Char(
        string="Tổng số tiền (Viết bằng chữ)",
        compute="_compute_nxt_totals",
    )

    @api.depends("move_ids.product_id", "move_ids.product_uom_qty", "move_ids.quantity", "move_ids.nxt_unit_price", "move_ids.state")
    def _compute_nxt_totals(self):
        for rec in self:
            tot_q = 0.0
            tot_a = 0.0
            active_moves = rec.move_ids.filtered(lambda x: x.state != "cancel")
            names = []
            for m in active_moves:
                q = rec._nxt_get_move_qty(m)
                p = rec._nxt_get_move_unit_price(m)
                tot_q += q
                tot_a += q * p
                if m.product_id and len(names) < 3:
                    code = m.product_id.default_code or m.product_id.name
                    names.append(f"{code} ({rec._nxt_format_number(q)})")
            extra = len(active_moves) - len(names)
            summary = ", ".join(names)
            if extra > 0:
                summary += f" ... (+{extra} SP)"
            rec.nxt_total_qty = tot_q
            rec.nxt_line_count = len(active_moves)
            rec.nxt_product_summary = summary
            rec.nxt_total_amount = tot_a
            rec.nxt_amount_words = _amount_to_words_vi(tot_a)

    @api.onchange("nxt_src_warehouse_id")
    def _onchange_nxt_src_warehouse_id(self):
        for rec in self:
            wh = rec.nxt_src_warehouse_id
            if not wh:
                continue
            if wh.lot_stock_id:
                rec.location_id = wh.lot_stock_id
            if rec.nxt_dest_warehouse_id and wh.int_type_id:
                rec.picking_type_id = wh.int_type_id
            elif wh.out_type_id and (not rec.picking_type_id or rec.picking_type_id.code == "outgoing"):
                rec.picking_type_id = wh.out_type_id

    @api.onchange("nxt_dest_warehouse_id")
    def _onchange_nxt_dest_warehouse_id(self):
        for rec in self:
            wh = rec.nxt_dest_warehouse_id
            if not wh:
                continue
            if wh.lot_stock_id:
                rec.location_dest_id = wh.lot_stock_id
            if not rec.nxt_receiver_name:
                rec.nxt_receiver_name = wh.name
            if rec.nxt_src_warehouse_id and rec.nxt_src_warehouse_id.int_type_id:
                rec.picking_type_id = rec.nxt_src_warehouse_id.int_type_id

    @api.onchange("partner_id")
    def _onchange_partner_id_nxt(self):
        for rec in self:
            if rec.partner_id:
                if not rec.nxt_receiver_name:
                    rec.nxt_receiver_name = rec.partner_id.name
                if not rec.nxt_receiver_phone and rec.partner_id.phone:
                    rec.nxt_receiver_phone = rec.partner_id.phone

    def action_print_nxt_stock_issue(self):
        self.ensure_one()
        return self.env.ref("lug_stock_nxt.action_report_stock_nxt_issue").report_action(self)

    def _nxt_check_available_stock(self):
        """Chặn xuất âm khi xác nhận Hoàn tất phiếu Xuất kho hoặc Chuyển kho."""
        Quant = self.env["stock.quant"].sudo()
        for picking in self:
            if picking.picking_type_code not in ("outgoing", "internal"):
                continue
            needed_by_key = defaultdict(float)
            prod_map = {}
            loc_map = {}
            for move in picking.move_ids.filtered(lambda m: m.state not in ("done", "cancel") and m.product_id.is_storable):
                src_loc = move.location_id
                if not src_loc or src_loc.usage != "internal":
                    continue
                qty = float(move.quantity or 0.0)
                if qty <= 0:
                    qty = float(move.product_uom_qty or 0.0)
                if qty <= 0:
                    continue
                # Quy đổi về ĐVT gốc của sản phẩm nếu khác ĐVT
                if move.product_uom and move.product_id.uom_id and move.product_uom != move.product_id.uom_id:
                    qty = move.product_uom._compute_quantity(qty, move.product_id.uom_id)
                key = (move.product_id.id, src_loc.id)
                needed_by_key[key] += qty
                prod_map[move.product_id.id] = move.product_id
                loc_map[src_loc.id] = src_loc

            errors = []
            for (pid, lid), req_qty in needed_by_key.items():
                product = prod_map[pid]
                loc = loc_map[lid]
                avail_qty = float(Quant._get_available_quantity(product, loc, allow_negative=True) or 0.0)
                # Nếu có đặt trước bởi chính phiếu này thì cộng lại phần đang giữ cho phiếu này
                own_reserved = sum(
                    float(ml.quantity_product_uom or 0.0)
                    for ml in picking.move_line_ids.filtered(
                        lambda l: l.product_id.id == pid and l.location_id.id == lid
                    )
                )
                effective_avail = max(avail_qty, 0.0)
                if avail_qty < req_qty - 1e-6:
                    # Kiểm tra tổng tồn thực tế (quantity) tại vị trí nguồn
                    on_hand = sum(
                        float(q.quantity or 0.0)
                        for q in Quant.search([("product_id", "=", pid), ("location_id", "child_of", lid)])
                    )
                    if on_hand < req_qty - 1e-6:
                        wh_label = picking._nxt_get_warehouse_label(loc)
                        code = product.default_code or ""
                        errors.append(
                            f"- [{code}] {product.name} tại kho '{wh_label}': "
                            f"Tồn hiện có {picking._nxt_format_number(on_hand)}, "
                            f"yêu cầu xuất {picking._nxt_format_number(req_qty)}."
                        )
            if errors:
                raise UserError(
                    _("Không thể hoàn tất phiếu vì vượt quá tồn kho khả dụng (không cho phép xuất âm):\n%s")
                    % "\n".join(errors)
                )

    def button_validate(self):
        # Đảm bảo số lượng hoàn thành được gán theo Nhu cầu nếu người dùng chưa nhập cột Thực hiện
        for picking in self:
            for move in picking.move_ids.filtered(lambda m: m.state not in ("done", "cancel")):
                if (move.quantity or 0.0) <= 0 and (move.product_uom_qty or 0.0) > 0:
                    move.quantity = move.product_uom_qty
                if picking.nxt_department_code and not move.nxt_department_code:
                    move.nxt_department_code = picking.nxt_department_code
        self._nxt_check_available_stock()
        return super().button_validate()

    def _nxt_get_doc_number(self):
        self.ensure_one()
        if self.nxt_doc_number:
            return self.nxt_doc_number
        if self.name and "/" in self.name:
            return self.name.rsplit("/", 1)[-1]
        return self.name or ""

    def _nxt_get_doc_date(self):
        self.ensure_one()
        dt = self.date_done or self.scheduled_date or fields.Datetime.now()
        return fields.Datetime.context_timestamp(self, dt).strftime("%d/%m/%Y")

    def _nxt_get_company_address(self):
        self.ensure_one()
        c = self.company_id
        parts = [
            c.street or "",
            c.street2 or "",
            c.city or "",
            c.state_id.name if c.state_id else "",
        ]
        return ", ".join(p for p in parts if p)

    def _nxt_get_src_warehouse_label(self):
        self.ensure_one()
        if self.nxt_src_warehouse_id:
            return self.nxt_src_warehouse_id.name
        return self._nxt_get_warehouse_label(self.location_id)

    def _nxt_get_dest_warehouse_label(self):
        self.ensure_one()
        if self.nxt_dest_warehouse_id:
            return self.nxt_dest_warehouse_id.name
        return self._nxt_get_warehouse_label(self.location_dest_id)

    def _nxt_get_warehouse_label(self, location):
        self.ensure_one()
        if not location:
            return ""
        wh = self.env["stock.warehouse"].sudo().search(
            [
                ("company_id", "=", self.company_id.id),
                ("view_location_id", "parent_of", location.id),
            ],
            limit=1,
        )
        if wh:
            return wh.name
        return location.complete_name or location.name or ""

    def _nxt_get_receiver_name(self):
        self.ensure_one()
        if self.nxt_receiver_name:
            return self.nxt_receiver_name
        return self.partner_id.name if self.partner_id else ""

    def _nxt_get_receiver_phone(self):
        self.ensure_one()
        if self.nxt_receiver_phone:
            return self.nxt_receiver_phone
        if self.partner_id:
            return self.partner_id.phone or ""
        return ""

    def _nxt_get_issue_reason(self):
        self.ensure_one()
        if self.nxt_issue_reason:
            return self.nxt_issue_reason
        if self.origin:
            return self.origin
        return ""

    def _nxt_get_move_qty(self, move):
        qty = float(move.quantity or 0.0)
        if qty <= 0:
            qty = float(move.product_uom_qty or 0.0)
        return qty

    def _nxt_get_move_unit_price(self, move):
        if move.nxt_unit_price:
            return float(move.nxt_unit_price)
        if "sale_line_id" in move._fields and move.sale_line_id:
            return float(move.sale_line_id.price_unit or 0.0)
        if "purchase_line_id" in move._fields and move.purchase_line_id:
            return float(move.purchase_line_id.price_unit or 0.0)
        if move.product_id and move.product_id.standard_price:
            return float(move.product_id.standard_price or 0.0)
        return 0.0

    def _nxt_format_number(self, value):
        v = float(value or 0.0)
        if abs(v - round(v)) < 1e-6:
            return f"{int(round(v)):,}".replace(",", ".")
        return f"{v:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")

    def _nxt_amount_to_words(self, amount):
        return _amount_to_words_vi(amount)
