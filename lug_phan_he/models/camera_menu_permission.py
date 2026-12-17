# -*- coding: utf-8 -*-

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

# (menu_code, menu_name, is_folder, parent_code) — cấu trúc giống Internet, đổi sang Camera.
CAMERA_MENU_TREE = [
    ("menu_overview", "TỔNG QUAN", True, False),
    ("overview_dashboard", "Tổng quan Dashboard", False, "menu_overview"),
    ("group_manage_camera", "QUẢN LÝ CAMERA", True, False),
    ("camera_active", "Danh sách camera", False, "group_manage_camera"),
    ("camera_entry", "Thêm mới", False, "group_manage_camera"),
    ("camera_pass_nvr", "Xem Password NVR", False, "group_manage_camera"),
    ("group_cost_payment", "CHI PHÍ & THANH TOÁN", True, False),
    ("payment_schedule", "Danh sách chi phí", False, "group_cost_payment"),
    ("cost_estimate", "Chi phí sửa chữa", False, "group_cost_payment"),
    ("group_settings", "CÀI ĐẶT", True, False),
    ("setting_store", "Cửa hàng", False, "group_settings"),
    ("setting_area", "Khu vực / Chi nhánh", False, "group_settings"),
    ("setting_region", "Miền", False, "group_settings"),
    ("setting_provider", "Nhà cung cấp", False, "group_settings"),
    ("setting_bank", "Tài khoản ngân hàng", False, "group_settings"),
]

CAMERA_MENU_LABEL = {code: name for code, name, _f, _p in CAMERA_MENU_TREE}
CAMERA_MENU_IS_FOLDER = {code: is_folder for code, _n, is_folder, _p in CAMERA_MENU_TREE}
CAMERA_MENU_PARENT = {code: parent or False for code, _n, _f, parent in CAMERA_MENU_TREE}
CAMERA_MENU_CODES = [code for code, _n, _f, _p in CAMERA_MENU_TREE]

PARENT_CHILD = {}
for code, _name, _is_folder, parent in CAMERA_MENU_TREE:
    if parent:
        PARENT_CHILD.setdefault(parent, []).append(code)
PARENT_CHILD = {k: tuple(v) for k, v in PARENT_CHILD.items()}

# Menu Camera cũ → menu mới để không mất quyền khi nâng cấp.
LEGACY_CAMERA_MENU_MAP = {
    "overview": "menu_overview",
    "camera_dashboard": "overview_dashboard",
    "manage": "group_manage_camera",
    "camera_list": "camera_active",
    "payment": "group_cost_payment",
    "camera_payment": "payment_schedule",
}
OBSOLETE_CAMERA_MENU_CODES = frozenset(LEGACY_CAMERA_MENU_MAP.keys())

PERM_BOOLS = ("can_read", "can_create", "can_write", "can_unlink")
OP_TO_MENU_FLAG = {
    "read": "read",
    "create": "create",
    "write": "write",
    "unlink": "unlink",
}
# Sidebar Camera chỉ còn một danh sách ("Danh sách camera") cho mọi trạng thái hợp đồng.
CAMERA_STATUS_TO_MENU = {
    "active": "camera_active",
    "suspend": "camera_active",
    "liquidated": "camera_active",
}
CAMERA_SERVICE_READ_MENUS = (
    "overview_dashboard",
    "camera_active",
    "camera_entry",
    "payment_schedule",
    "cost_estimate",
)
# Chi phí Camera (Danh sách chi phí / Chi phí sửa chữa)
CAMERA_COST_READ_MENUS = ("overview_dashboard", "payment_schedule", "cost_estimate")
CAMERA_COST_WRITE_MENUS = ("cost_estimate",)


def camera_menu_op_allowed(menus, menu_code, operation):
    row = (menus or {}).get(menu_code) or {}
    if row.get("admin"):
        return True
    flag = OP_TO_MENU_FLAG.get(operation)
    return bool(flag and row.get(flag))


def _empty_camera_menu_rights():
    return {
        code: {"read": False, "create": False, "write": False, "unlink": False, "admin": False}
        for code in CAMERA_MENU_CODES
    }


def _full_camera_menu_rights():
    return {
        code: {"read": True, "create": True, "write": True, "unlink": True, "admin": True}
        for code in CAMERA_MENU_CODES
    }


def _fold_parent_rights(result):
    for parent, children in PARENT_CHILD.items():
        if parent not in result:
            continue
        for child in children:
            row = result.get(child) or {}
            for op in ("read", "create", "write", "unlink", "admin"):
                result[parent][op] = result[parent][op] or bool(row.get(op))
    return result


def _apply_app_gate_to_camera_menus(menus, app):
    app = app or {}
    if app.get("admin"):
        return menus
    app_open = bool(
        app.get("view")
        or app.get("create")
        or app.get("edit")
        or app.get("delete")
        or app.get("admin")
    )
    if app_open:
        return menus
    for _code, flags in (menus or {}).items():
        if not isinstance(flags, dict):
            continue
        for key in ("read", "create", "write", "unlink", "admin"):
            flags[key] = False
    return menus


class SecurityCameraMenuPermission(models.Model):
    _name = "security.camera.menu.permission"
    _description = "Chi tiết phân quyền Menu Camera"
    _order = "sequence, id"

    role_id = fields.Many2one(
        "phan.he.module.access",
        string="Nhóm quyền",
        required=True,
        ondelete="cascade",
        index=True,
    )
    sequence = fields.Integer(default=10)
    menu_code = fields.Char(string="Mã menu", required=True, index=True)
    menu_name = fields.Char(string="Tên menu", compute="_compute_menu_name", store=True, readonly=False)
    parent_id = fields.Many2one(
        "security.camera.menu.permission",
        string="Menu cha",
        ondelete="cascade",
        index=True,
    )
    child_ids = fields.One2many("security.camera.menu.permission", "parent_id", string="Menu con")
    is_folder = fields.Boolean(string="Thư mục nhóm", default=False)
    can_read = fields.Boolean(string="XEM", default=False)
    can_create = fields.Boolean(string="THÊM", default=False)
    can_write = fields.Boolean(string="SỬA", default=False)
    can_unlink = fields.Boolean(string="XÓA", default=False)
    can_admin = fields.Boolean(string="QUẢN TRỊ", default=False)

    _menu_code_uniq = models.Constraint(
        "unique(role_id, menu_code)",
        "Mỗi menu Camera chỉ xuất hiện một lần trong nhóm quyền.",
    )

    @api.depends("menu_code", "is_folder")
    def _compute_menu_name(self):
        for rec in self:
            label = CAMERA_MENU_LABEL.get(rec.menu_code) or rec.menu_code or ""
            rec.menu_name = ("📁  %s" % label) if rec.is_folder else ("    └─  %s" % label)

    @api.onchange("can_admin")
    def _onchange_can_admin(self):
        if self.can_admin:
            self.can_read = self.can_create = self.can_write = self.can_unlink = True
            for child in self.child_ids:
                child.can_admin = True
                child.can_read = child.can_create = child.can_write = child.can_unlink = True

    def write(self, vals):
        vals = dict(vals)
        if any(vals.get(fname) for fname in ("can_create", "can_write", "can_unlink", "can_admin")):
            vals["can_read"] = True
        if vals.get("can_admin") and not self.env.context.get("skip_camera_menu_cascade"):
            for fname in PERM_BOOLS:
                vals.setdefault(fname, True)
        res = super().write(vals)
        if self.env.context.get("skip_camera_menu_cascade"):
            return res
        perm_keys = [key for key in ("can_read", "can_create", "can_write", "can_unlink", "can_admin") if key in vals]
        if perm_keys:
            for rec in self.filtered("is_folder"):
                child_vals = {key: bool(rec[key]) for key in perm_keys}
                if child_vals:
                    rec.child_ids.with_context(skip_camera_menu_cascade=True).write(child_vals)
        if vals.get("can_admin"):
            for rec in self:
                child_vals = {fname: True for fname in PERM_BOOLS}
                child_vals["can_admin"] = True
                rec.child_ids.with_context(skip_camera_menu_cascade=True).write(child_vals)
        roles = self.mapped("role_id")
        if roles and not self.env.context.get("skip_camera_app_sync"):
            roles._sync_camera_app_line_from_menus()
        return res


class PhanHeModuleAccessCameraMenu(models.Model):
    _inherit = "phan.he.module.access"

    camera_menu_permission_ids = fields.One2many(
        "security.camera.menu.permission",
        "role_id",
        string="Phân quyền Menu Camera",
    )

    def _sync_camera_app_line_from_menus(self):
        for rec in self:
            menus = rec.camera_menu_permission_ids
            line = rec.line_ids.filtered(lambda item: item.service_code == "camera")[:1]
            if not line:
                continue
            vals = {
                "perm_view": any(
                    item.can_read or item.can_create or item.can_write or item.can_unlink or item.can_admin
                    for item in menus
                ),
                "perm_create": any(item.can_create or item.can_admin for item in menus),
                "perm_edit": any(item.can_write or item.can_admin for item in menus),
                "perm_delete": any(item.can_unlink or item.can_admin for item in menus),
                "perm_admin": any(item.can_admin for item in menus),
            }
            to_write = {key: value for key, value in vals.items() if line[key] != value}
            if to_write:
                line.with_context(skip_camera_app_sync=True).write(to_write)

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if "camera_menu_permission_ids" in fields_list and not res.get("camera_menu_permission_ids"):
            res["camera_menu_permission_ids"] = self._default_camera_menu_commands()
        return res

    @api.model
    def _default_camera_menu_commands(self):
        commands = []
        for seq, (code, _name, is_folder, _parent) in enumerate(CAMERA_MENU_TREE, start=1):
            commands.append((0, 0, {
                "sequence": seq * 10,
                "menu_code": code,
                "is_folder": is_folder,
            }))
        return commands

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._ensure_camera_menu_lines()
        return records

    def write(self, vals):
        res = super().write(vals)
        if self.env.context.get("phan_he_ensure_lines"):
            self._ensure_camera_menu_lines()
        return res

    def web_read(self, specification):
        if self.ids and specification and "camera_menu_permission_ids" in specification:
            self._ensure_camera_menu_lines()
            self.invalidate_recordset(["camera_menu_permission_ids"])
        return super().web_read(specification)

    def _migrate_legacy_camera_menu_lines(self):
        for rec in self:
            if not rec.id:
                continue
            by_code = {line.menu_code: line for line in rec.camera_menu_permission_ids}
            for old_code, new_code in LEGACY_CAMERA_MENU_MAP.items():
                old = by_code.get(old_code)
                if not old or not new_code:
                    continue
                target = by_code.get(new_code)
                flags = {
                    "can_read": bool(old.can_read),
                    "can_create": bool(old.can_create),
                    "can_write": bool(old.can_write),
                    "can_unlink": bool(old.can_unlink),
                    "can_admin": bool(old.can_admin),
                }
                if target:
                    updates = {}
                    for fname, val in flags.items():
                        if val and not target[fname]:
                            updates[fname] = True
                    if updates:
                        target.with_context(skip_camera_menu_cascade=True).write(updates)
                    old.with_context(skip_camera_menu_cascade=True).unlink()
                else:
                    old.with_context(skip_camera_menu_cascade=True).write(
                        {"menu_code": new_code}
                    )
                    by_code[new_code] = old
                by_code.pop(old_code, None)
            obsolete = rec.camera_menu_permission_ids.filtered(
                lambda l: l.menu_code in OBSOLETE_CAMERA_MENU_CODES
                or l.menu_code not in CAMERA_MENU_CODES
            )
            if obsolete:
                obsolete.with_context(skip_camera_menu_cascade=True).unlink()

    def _ensure_camera_menu_lines(self):
        Line = self.env["security.camera.menu.permission"].sudo()
        self._migrate_legacy_camera_menu_lines()
        for rec in self:
            if not rec.id:
                continue
            existing = {line.menu_code: line for line in rec.camera_menu_permission_ids}
            fresh = not existing and (rec.code or "").strip().lower() == "camera"
            to_create = []
            for seq, (code, _name, is_folder, _parent) in enumerate(CAMERA_MENU_TREE, start=1):
                meta = {"sequence": seq * 10, "is_folder": is_folder}
                if code in existing:
                    line = existing[code]
                    updates = {}
                    if line.sequence != meta["sequence"]:
                        updates["sequence"] = meta["sequence"]
                    if line.is_folder != is_folder:
                        updates["is_folder"] = is_folder
                    if updates:
                        line.with_context(skip_camera_menu_cascade=True).write(updates)
                    continue
                vals = {
                    "role_id": rec.id,
                    "menu_code": code,
                    "sequence": meta["sequence"],
                    "is_folder": is_folder,
                    "can_read": fresh,
                    "can_create": fresh,
                    "can_write": fresh,
                    "can_unlink": fresh,
                    "can_admin": fresh,
                }
                if not fresh and code == "camera_suspend":
                    src = existing.get("camera_active")
                    if src:
                        vals.update({
                            "can_read": bool(src.can_read),
                            "can_create": bool(src.can_create),
                            "can_write": bool(src.can_write),
                            "can_unlink": bool(src.can_unlink),
                            "can_admin": bool(src.can_admin),
                        })
                elif not fresh and code == "cost_estimate":
                    src = existing.get("payment_schedule")
                    if src:
                        vals.update({
                            "can_read": bool(src.can_read),
                            "can_create": bool(src.can_create),
                            "can_write": bool(src.can_write),
                            "can_unlink": bool(src.can_unlink),
                            "can_admin": bool(src.can_admin),
                        })
                to_create.append(vals)
            if to_create:
                Line.with_context(skip_camera_menu_cascade=True).create(to_create)
            for line in rec.camera_menu_permission_ids:
                label = CAMERA_MENU_LABEL.get(line.menu_code) or line.menu_code or ""
                expected = ("📁  %s" % label) if line.is_folder else ("    └─  %s" % label)
                if line.menu_name != expected:
                    line.with_context(skip_camera_menu_cascade=True).write({"menu_name": expected})
            rec._link_camera_menu_parents()

    def _link_camera_menu_parents(self):
        self.ensure_one()
        by_code = {line.menu_code: line for line in self.camera_menu_permission_ids}
        for code, parent_code in CAMERA_MENU_PARENT.items():
            line = by_code.get(code)
            if not line:
                continue
            parent = by_code.get(parent_code) if parent_code else False
            parent_id = parent.id if parent else False
            if line.parent_id.id != parent_id:
                line.with_context(skip_camera_menu_cascade=True).write({"parent_id": parent_id})

    @api.model
    def get_user_camera_menu_rights(self, user_id=None):
        user = self.env["res.users"].browse(user_id or self.env.user.id)
        groups = self.sudo().search(
            [
                ("user_ids", "in", user.id),
                ("active", "=", True),
                "|",
                ("company_id", "=", False),
                ("company_id", "in", user.company_ids.ids),
            ]
        )
        bypass = user.has_group("lug_phan_he.group_phan_he_admin") or user.has_group(
            "base.group_system"
        )
        if bypass:
            return _full_camera_menu_rights()
        result = _empty_camera_menu_rights()
        if not groups:
            return result
        for line in groups.mapped("camera_menu_permission_ids"):
            code = LEGACY_CAMERA_MENU_MAP.get(line.menu_code, line.menu_code)
            if code not in result:
                continue
            result[code]["read"] = result[code]["read"] or bool(line.can_read)
            result[code]["create"] = result[code]["create"] or bool(line.can_create)
            result[code]["write"] = result[code]["write"] or bool(line.can_write)
            result[code]["unlink"] = result[code]["unlink"] or bool(line.can_unlink)
            result[code]["admin"] = result[code]["admin"] or bool(line.can_admin)
        result = _fold_parent_rights(result)
        app = (self._get_user_module_rights_impl(user.id).get("camera") or {})
        return _apply_app_gate_to_camera_menus(result, app)

    @api.model
    def camera_operation_allowed(self, menu_codes, operation, user_id=None):
        # Dùng quyền đã cache (get_user_module_rights) — gồm cả Ma trận theo user, không tính lại mỗi bản ghi.
        menus = (self.get_user_module_rights(user_id) or {}).get("camera_menus") or {}
        codes = menu_codes if isinstance(menu_codes, (list, tuple, set)) else [menu_codes]
        return any(camera_menu_op_allowed(menus, code, operation) for code in codes if code)

    @api.model
    def _camera_perm_admin(self, user=None):
        """Được mở / sửa màn Phân quyền Camera: Quản trị hệ thống hoặc Admin phân hệ."""
        user = user or self.env.user
        return bool(user.has_group("base.group_system") or user.has_group("lug_phan_he.group_phan_he_admin"))

    @api.model
    def action_open_camera_permission(self):
        """Camera → Cài đặt → Phân quyền Camera: mở form phân quyền dịch vụ Camera (giống Internet)."""
        if not self._camera_perm_admin():
            raise AccessError(_("Chỉ Quản trị viên mới được cấu hình phân quyền Camera."))
        rec = self.sudo().with_context(active_test=False).search([("code", "=", "camera")], limit=1)
        if not rec:
            raise UserError(_("Chưa có nhóm quyền Dịch vụ Camera."))
        rec._ensure_camera_menu_lines()
        return {
            "type": "ir.actions.act_window",
            "name": _("Phân quyền Camera"),
            "res_model": "phan.he.module.access",
            "res_id": rec.id,
            "view_mode": "form",
            "views": [(self.env.ref("lug_phan_he.view_phan_he_service_perm_form").id, "form")],
            "target": "current",
            "context": {"phan_he_service_buckets": True},
        }

    @api.model
    def _phan_he_extend_module_rights(self, result, user_id):
        super()._phan_he_extend_module_rights(result, user_id)
        menus = self.get_user_camera_menu_rights(user_id)
        result["camera_menus"] = _apply_app_gate_to_camera_menus(
            menus, result.get("camera") or {}
        )
        user = self.env["res.users"].browse(user_id or self.env.user.id)
        result["camera_perm"] = {"manage": bool(self._camera_perm_admin(user))}
        return result
