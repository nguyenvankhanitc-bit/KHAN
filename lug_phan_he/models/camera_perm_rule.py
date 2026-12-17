# -*- coding: utf-8 -*-
"""Phân quyền Camera kiểu Checklist: danh sách nhóm quyền, mỗi nhóm = tên + user + ma trận
Xem / Thêm / Sửa / Xóa theo từng menu Camera (Cài đặt › Phân quyền Camera).

User nằm trong một nhóm ở đây thì quyền Camera lấy theo nhóm này (thay cho quyền Camera từ
Nhóm quyền / Ma trận theo user). User chưa thuộc nhóm nào giữ nguyên cách phân quyền cũ."""

from odoo import _, api, fields, models
from odoo.exceptions import AccessError

from .camera_menu_permission import (
    CAMERA_MENU_TREE,
    _empty_camera_menu_rights,
    _fold_parent_rights,
)

CAM_RULE_OPS = ("read", "create", "write", "unlink")
CAM_RULE_FOLDERS = [(code, name) for code, name, is_folder, _p in CAMERA_MENU_TREE if is_folder]
CAM_RULE_MENUS = [(code, name, parent) for code, name, is_folder, parent in CAMERA_MENU_TREE if not is_folder]
CAM_RULE_MENU_KEYS = [code for code, _n, _p in CAM_RULE_MENUS]
# "Xem Password NVR" hiện thành CỘT "Xem Pass NVR" ở dòng Danh sách camera (không phải dòng riêng);
# lưu trong perms dưới khóa camera_pass_nvr.read như các menu khác.
CAM_PASS_KEY = "camera_pass_nvr"
CAM_PASS_ROW = "camera_active"
CAM_PASS_OP = "pass_nvr"
CAM_RULE_DISPLAY_MENUS = [m for m in CAM_RULE_MENUS if m[0] != CAM_PASS_KEY]


def _is_camera_bypass(user):
    return bool(
        user.has_group("base.group_system")
        or user.has_group("lug_phan_he.group_phan_he_admin")
        or user.has_group("lug_phan_he.group_phan_he_service_manager")
    )


class PhanHeCameraPermRule(models.Model):
    _name = "phan.he.camera.perm.rule"
    _description = "Nhóm phân quyền Dịch vụ Camera"
    _order = "group_label, id"

    group_label = fields.Char("Tên nhóm quyền")
    user_ids = fields.Many2many(
        "res.users",
        "phan_he_camera_perm_rule_users",
        "rule_id",
        "user_id",
        string="User",
    )
    perms = fields.Json("Quyền", default=dict)  # {menu_code: {read, create, write, unlink}}

    @api.model
    def _camera_rule_menus(self, user_id):
        """{menu_code: {op: bool}} từ các nhóm của user; None = user chưa thuộc nhóm nào."""
        rules = self.sudo().search([("user_ids", "in", user_id)])
        if not rules:
            return None
        result = _empty_camera_menu_rights()
        for key in CAM_RULE_MENU_KEYS:
            for op in CAM_RULE_OPS:
                result[key][op] = any(((r.perms or {}).get(key) or {}).get(op) for r in rules)
        return _fold_parent_rights(result)

    def _manager_only(self):
        if not _is_camera_bypass(self.env.user):
            raise AccessError(_("Chỉ Quản trị viên mới được cấu hình phân quyền Camera."))

    @api.model
    def get_rules(self):
        self._manager_only()
        blank = {op: False for op in CAM_RULE_OPS}
        groups = (
            [
                {"name": g.name, "users": [{"id": u.id, "name": u.name} for u in g.user_ids]}
                for g in self.env["lug.group"].sudo().search([])
            ]
            if "lug.group" in self.env
            else []
        )
        users = self.env["res.users"].sudo().search([("share", "=", False), ("id", "not in", [1, 2])])
        users = users.filtered(lambda u: not _is_camera_bypass(u)).sorted("name")
        return {
            "menus": [
                {"key": k, "label": l, "folder": f, "extra_ops": [CAM_PASS_OP] if k == CAM_PASS_ROW else []}
                for k, l, f in CAM_RULE_DISPLAY_MENUS
            ],
            "folders": [{"id": i, "label": l} for i, l in CAM_RULE_FOLDERS],
            "groups": groups,
            "users": [{"id": u.id, "name": u.name} for u in users],
            "rules": [
                {
                    "id": r.id,
                    "group": r.group_label or "",
                    "users": [{"id": u.id, "name": u.name} for u in r.user_ids],
                    "perms": self._perms_for_ui(r.perms or {}, blank),
                }
                for r in self.sudo().search([])
            ],
        }

    @api.model
    def _perms_for_ui(self, stored, blank):
        res = {k: {**blank, **(stored.get(k) or {})} for k, _l, _f in CAM_RULE_DISPLAY_MENUS}
        res[CAM_PASS_ROW][CAM_PASS_OP] = bool((stored.get(CAM_PASS_KEY) or {}).get("read"))
        return res

    @api.model
    def save_rules(self, rules):
        """rules: danh sách đầy đủ [{id|0, group, user_ids, perms}]; nhóm không còn trong danh sách bị xóa.
        Mỗi user chỉ thuộc MỘT nhóm: giữ ở nhóm đứng sau cùng (nhóm vừa sửa được gửi cuối)."""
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
            perms = {
                k: {op: bool((src.get(k) or {}).get(op)) for op in CAM_RULE_OPS}
                for k in CAM_RULE_MENU_KEYS if k != CAM_PASS_KEY
            }
            pass_ok = (src.get(CAM_PASS_ROW) or {}).get(CAM_PASS_OP)
            if pass_ok is None:
                pass_ok = (src.get(CAM_PASS_KEY) or {}).get("read")
            perms[CAM_PASS_KEY] = {op: (op == "read" and bool(pass_ok)) for op in CAM_RULE_OPS}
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


class PhanHeModuleAccessCameraRule(models.Model):
    _inherit = "phan.he.module.access"

    @api.model
    def _phan_he_extend_module_rights(self, result, user_id):
        super()._phan_he_extend_module_rights(result, user_id)
        user = self.env["res.users"].browse(user_id or self.env.user.id)
        if _is_camera_bypass(user):
            return result
        menus = self.env["phan.he.camera.perm.rule"]._camera_rule_menus(user.id)
        if menus is None:
            return result
        result["camera_menus"] = menus
        leaf = [menus[k] for k in CAM_RULE_MENU_KEYS]
        app = dict(result.get("camera") or {})
        app.update(
            view=any(m["read"] for m in leaf),
            create=any(m["create"] for m in leaf),
            edit=any(m["write"] for m in leaf),
            delete=any(m["unlink"] for m in leaf),
            admin=False,
        )
        result["camera"] = app
        return result
