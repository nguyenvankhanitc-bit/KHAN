# -*- coding: utf-8 -*-
"""Cấu hình → Phân quyền: Nhóm quyền ma trận Quản lý dịch vụ (giống Phân quyền app Dự án).

Mỗi nhóm quyền = tên nhóm + nhiều user dùng chung một ma trận
Thư mục (dịch vụ) › Mục (menu thanh bên) × Xem / Thêm / Sửa / Xóa / Xuất Excel.
- Quản trị hệ thống / Quản trị Quản lý dịch vụ: luôn đủ quyền, cấu hình được ma trận.
- User thuộc một nhóm ở đây: quyền lấy đúng theo ô đã tích (thay cho Nhóm quyền cũ /
  Ma trận theo user / Phân quyền Camera). Mục không tích Xem thì bị ẩn.
- User chưa thuộc nhóm nào: giữ nguyên cách phân quyền cũ.
"""

from odoo import _, api, fields, models
from odoo.exceptions import AccessError

from .user_menu_perm import (
    APP_LABELS,
    CAMERA_RUNTIME_MAP,
    RUNTIME_CODE_MAP,
    UNIFIED_MENU_TREE,
)

RULE_OPS = ("read", "create", "write", "unlink", "export")
APP_ORDER = ("internet", "camera", "camera_checklist", "attendance", "server", "linkq_nb")
# Checklist Camera / Máy chấm công: chỉ phân quyền cả phân hệ (menu con chưa tách quyền riêng).
APP_ONLY = {
    "camera_checklist": ("app_camera_checklist", "Truy cập Checklist Camera"),
    "attendance": ("app_attendance", "Truy cập Máy chấm công"),
}
HUB_FOLDER = "hub"
HUB_MENUS = (
    ("hub_provider", "Nhà cung cấp", "provider"),
    ("hub_store", "Cửa hàng", "store"),
    ("hub_config", "Cấu hình chung", "config"),
)


def _build_menus():
    names = {code: name for code, name, _a, _p, _f in UNIFIED_MENU_TREE}
    parents = {parent for _c, _n, _a, parent, _f in UNIFIED_MENU_TREE if parent}
    menus = []
    for app in APP_ORDER:
        if app in APP_ONLY:
            key, label = APP_ONLY[app]
            menus.append((key, label, app))
            continue
        for code, name, app_code, parent, _is_folder in UNIFIED_MENU_TREE:
            if app_code != app or code.startswith("app_") or code in parents:
                continue
            label = name
            if parent and not parent.startswith("app_"):
                label = "%s › %s" % ((names.get(parent) or parent).capitalize(), name)
            menus.append((code, label, app))
    menus += [(key, label, HUB_FOLDER) for key, label, _c in HUB_MENUS]
    return menus


RULE_MENUS = _build_menus()
RULE_MENU_KEYS = tuple(key for key, _l, _f in RULE_MENUS)
RULE_FOLDERS = [(app, APP_LABELS.get(app, app)) for app in APP_ORDER] + [(HUB_FOLDER, "Cấu hình chung")]


def _is_bypass(user):
    return bool(
        user._is_superuser()
        or user.has_group("base.group_system")
        or user.has_group("lug_phan_he.group_phan_he_admin")
        or user.has_group("lug_phan_he.group_phan_he_service_manager")
    )


class PhanHePermRule(models.Model):
    _name = "phan.he.perm.rule"
    _description = "Nhóm quyền ma trận Quản lý dịch vụ"
    _order = "group_label, id"

    group_label = fields.Char("Tên nhóm quyền")
    user_ids = fields.Many2many(
        "res.users", "phan_he_perm_rule_users", "rule_id", "user_id", string="User",
    )
    perms = fields.Json("Quyền", default=dict)  # {menu_key: {read, create, write, unlink, export}}

    # ------------------------------------------------------------------ quyền của user
    @api.model
    def _rule_perms(self, user_id):
        """{menu_key: {op: bool}} cộng dồn các nhóm của user; None nếu user không thuộc nhóm nào."""
        rules = self.sudo().search([("user_ids", "in", int(user_id))])
        if not rules:
            return None
        return {
            key: {op: any(bool(((r.perms or {}).get(key) or {}).get(op)) for r in rules) for op in RULE_OPS}
            for key in RULE_MENU_KEYS
        }

    @api.model
    def _rule_matrix(self, user_id):
        """Cùng dạng get_user_matrix_rights (configured, apps, *_menus) để mọi chỗ chặn sẵn có dùng tiếp."""
        perms = self._rule_perms(user_id)
        if perms is None:
            return None
        apps = {
            code: {"view": False, "create": False, "edit": False, "delete": False, "admin": False, "export": False}
            for code in APP_LABELS
        }
        menus = {"internet": {}, "camera": {}, "server": {}, "linkq_nb": {}}
        for key, _label, app in RULE_MENUS:
            if app == HUB_FOLDER:
                continue
            flags = perms[key]
            row = apps.get(app)
            if row is not None:
                row["view"] = row["view"] or any(flags.values())
                row["create"] = row["create"] or flags["create"]
                row["edit"] = row["edit"] or flags["write"]
                row["delete"] = row["delete"] or flags["unlink"]
                row["export"] = row["export"] or flags["export"]
            if app not in menus:
                continue
            if app == "camera":
                runtime = CAMERA_RUNTIME_MAP.get(key)
                if not runtime:
                    continue
            else:
                runtime = RUNTIME_CODE_MAP.get(key, key)
            menus[app][runtime] = {
                "read": any(flags.values()),
                "create": flags["create"],
                "write": flags["write"],
                "unlink": flags["unlink"],
                "admin": False,
            }
        return {
            "configured": True,
            "bypass": False,
            "group_rule": True,
            "apps": apps,
            "internet_menus": menus["internet"],
            "camera_menus": menus["camera"],
            "server_menus": menus["server"],
            "linkq_menus": menus["linkq_nb"],
            "hub": {code: any(perms[key].values()) for key, _l, code in HUB_MENUS},
        }

    # ------------------------------------------------------------------ cấu hình (OWL)
    def _manager_only(self):
        if not _is_bypass(self.env.user):
            raise AccessError(_("Chỉ Quản trị viên mới được cấu hình phân quyền Quản lý dịch vụ."))

    @api.model
    def get_rules(self):
        self._manager_only()
        blank = {op: False for op in RULE_OPS}
        groups = (
            [
                {"name": g.name, "users": [{"id": u.id, "name": u.name} for u in g.user_ids]}
                for g in self.env["lug.group"].sudo().search([])
            ]
            if "lug.group" in self.env
            else []
        )
        users = self.env["res.users"].sudo().search([("share", "=", False), ("active", "=", True)], order="name")
        users = users.filtered(lambda u: not _is_bypass(u))
        return {
            "menus": [{"key": k, "label": l, "folder": f} for k, l, f in RULE_MENUS],
            "folders": [{"id": i, "label": l} for i, l in RULE_FOLDERS],
            "groups": groups,
            "users": [{"id": u.id, "name": u.name} for u in users],
            "rules": [
                {
                    "id": r.id,
                    "group": r.group_label or "",
                    "users": [{"id": u.id, "name": u.name} for u in r.user_ids],
                    "perms": {k: {**blank, **((r.perms or {}).get(k) or {})} for k in RULE_MENU_KEYS},
                }
                for r in self.sudo().search([])
            ],
        }

    @api.model
    def save_rules(self, rules):
        """rules: danh sách đầy đủ [{id|0, group, user_ids, perms}]; nhóm không còn trong danh sách bị xóa.
        Mỗi user chỉ thuộc MỘT nhóm quyền: giữ ở nhóm đứng sau cùng (nhóm vừa sửa được gửi cuối)."""
        self._manager_only()
        owner = {}
        for idx in range(len(rules) - 1, -1, -1):
            for uid in rules[idx].get("user_ids") or []:
                owner.setdefault(uid, idx)
        cleaned = []
        for idx, r in enumerate(rules):
            had = r.get("user_ids") or []
            uids = [u for u in had if owner.get(u) == idx]
            if had and not uids:
                continue
            cleaned.append(dict(r, user_ids=uids))
        Rule = self.sudo()
        keep = Rule.browse([r["id"] for r in cleaned if r.get("id")]).exists()
        (Rule.search([]) - keep).unlink()
        for r in cleaned:
            src = r.get("perms") or {}
            perms = {}
            for key in RULE_MENU_KEYS:
                flags = {op: bool((src.get(key) or {}).get(op)) for op in RULE_OPS}
                # Có Thêm / Sửa / Xóa / Xuất Excel thì phải xem được mục đó.
                if any(flags[op] for op in RULE_OPS if op != "read"):
                    flags["read"] = True
                perms[key] = flags
            vals = {
                "group_label": (r.get("group") or "").strip() or False,
                "perms": perms,
                "user_ids": [(6, 0, r.get("user_ids") or [])],
            }
            rec = Rule.browse(r["id"]).exists() if r.get("id") else Rule.browse()
            if rec:
                rec.write(vals)
            else:
                Rule.create(vals)
        # Quyền user được cache theo (uid, stamp): xóa cache để áp ngay, không bắt user đăng xuất.
        self.env.registry.clear_cache()
        return True


class PhanHeModuleAccessPermRule(models.Model):
    _inherit = "phan.he.module.access"

    @api.model
    def get_user_matrix_rights(self, user_id=None):
        """User thuộc Nhóm quyền ma trận → quyền theo nhóm (ưu tiên hơn Ma trận theo user)."""
        user = self.env["res.users"].browse(user_id or self.env.user.id)
        if not _is_bypass(user):
            matrix = self.env["phan.he.perm.rule"]._rule_matrix(user.id)
            if matrix is not None:
                return matrix
        return super().get_user_matrix_rights(user_id)

    @api.model
    def _phan_he_extend_module_rights(self, result, user_id):
        result = super()._phan_he_extend_module_rights(result, user_id) or result
        user = self.env["res.users"].browse(user_id or self.env.user.id)
        bypass = _is_bypass(user)
        hub = {"manage": bypass, "matrix": False, "provider": None, "store": None, "config": None}
        matrix = None if bypass else self.env["phan.he.perm.rule"]._rule_matrix(user.id)
        if matrix is not None:
            hub.update(matrix["hub"], matrix=True)
            for code, flags in matrix["apps"].items():
                if code in result and isinstance(result[code], dict):
                    result[code].update(flags)
            # Phân quyền Camera (nhóm riêng) không áp cho user đã thuộc nhóm ma trận chung.
            result["camera_menus"] = self.get_user_camera_menu_rights(user.id)
            if "camera_perm" in result:
                result["camera_perm"] = {"manage": False}
        result["hub_perm"] = hub
        return result
