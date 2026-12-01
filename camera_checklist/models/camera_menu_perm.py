# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import AccessError

# Thư mục (khớp sidebar) và các mục con: (khóa, nhãn, thư mục)
FOLDERS = [
    ("work", "Quản lý công việc"),
    ("report", "Báo cáo"),
    ("settings", "Cài đặt"),
]
MENUS = [
    ("overview", "Tổng quan", "work"),
    ("schedule_grid", "Lịch check camera", "work"),
    ("checklist", "Check Camera", "work"),
    ("schedule", "DS kiểm tra Camera", "work"),
    ("schedule_review", "DS đã kiểm tra", "work"),
    ("report_no_sale", "Báo cáo No Sale", "report"),
    ("config", "Tên công việc Bảng A", "settings"),
    ("criteria", "Tiêu chí đánh giá", "settings"),
    ("store_setup", "Cài đặt cửa hàng", "settings"),
]
OPS = ("read", "create", "write", "unlink", "export", "approve")
REGION_OPTIONS = [("south", "Miền Nam"), ("dtt", "Miền ĐTT"), ("north", "Miền Bắc")]
PERM_INHERIT = {}


def perm_of(perms, key):
    """Quyền {op: bool} của một mục trong ma trận đã lưu."""
    perms = perms or {}
    seen = set()
    while key and key not in perms and key not in seen:
        seen.add(key)
        key = PERM_INHERIT.get(key)
    return (perms.get(key) or {}) if key else {}


class CameraPermMixin(models.AbstractModel):
    """Áp ma trận quyền (camera.perm.rule) lên model.
    Model con khai báo _perm_key() và _perm_key_vals(vals) (hoặc _perm_keys())."""
    _name = "camera.perm.mixin"
    _description = "Áp ma trận quyền Check Camera"

    _perm_enforce_read = True  # False: chỉ chặn Thêm/Sửa/Xóa (model cấu hình cần đọc khi làm checklist)
    _perm_manager_ops = ("unlink",)  # thao tác chỉ Quản lý khi user không áp ma trận

    def _perm_key(self):
        raise NotImplementedError

    def _perm_keys(self, operation=None):
        """Các khóa ma trận chấp nhận cho bản ghi; mặc định chỉ có _perm_key()."""
        return (self._perm_key(),)

    @api.model
    def _perm_key_vals(self, vals):
        raise NotImplementedError

    @api.model
    def _perm_keys_vals(self, vals):
        key = self._perm_key_vals(vals)
        return (key,) if isinstance(key, str) else tuple(key)

    def _perm_is_manager(self):
        user = self.env.user
        return (
            self.env.su
            or user.has_group("base.group_system")
            or user.has_group("camera_checklist.group_camera_manager")
        )

    def _check_access(self, operation):
        res = super()._check_access(operation)
        if operation == "read" and not self._perm_enforce_read:
            return res
        rights = self.env["camera.perm.rule"]._rights()
        if rights is None:
            if operation in self._perm_manager_ops and not self._perm_is_manager():
                return self, lambda: AccessError("Bạn không có quyền thực hiện thao tác này.")
            return res
        if self:
            bad = self.browse(
                self.sudo()
                .filtered(lambda r: not any(rights.get(k, {}).get(operation) for k in r._perm_keys(operation)))
                .ids
            )
        elif any(r.get(operation) for r in rights.values()):
            return res
        else:
            return self, lambda: AccessError("Bạn không có quyền này (ma trận phân quyền).")
        if not bad:
            return res
        if res:
            bad |= res[0]
        return bad, lambda: AccessError(
            "Bạn không có quyền thực hiện thao tác này trên mục đã chọn (ma trận phân quyền)."
        )

    @api.model_create_multi
    def create(self, vals_list):
        rights = self.env["camera.perm.rule"]._rights()
        if rights is not None:
            for vals in vals_list:
                keys = self._perm_keys_vals(vals)
                if not any(rights.get(k, {}).get("create") for k in keys):
                    raise AccessError("Bạn không có quyền Thêm ở mục này (ma trận phân quyền).")
        return super().create(vals_list)


class CameraPermRule(models.Model):
    """Một nhóm phân quyền: nhiều user dùng chung một ma trận Xem/Thêm/Sửa/Xóa/Xuất Excel theo từng mục con.
    User Check Camera không nằm trong nhóm nào = không có quyền mục nào; Quản lý / Admin luôn đủ quyền."""
    _name = "camera.perm.rule"
    _description = "Phân quyền mục con Check Camera"
    _order = "group_label, id"

    group_label = fields.Char("Tên nhóm quyền")
    user_ids = fields.Many2many(
        "res.users",
        "camera_perm_rule_users",
        "rule_id",
        "user_id",
        string="User",
    )
    perms = fields.Json("Quyền", default=dict)  # {menu_key: {read, create, write, unlink, export}}

    @api.model
    def _rights(self):
        """{menu_key: {op: bool}} của người dùng hiện tại; None = không áp ma trận (Quản lý / Admin)."""
        user = self.env.user
        if (
            self.env.su
            or user.has_group("base.group_system")
            or user.has_group("camera_checklist.group_camera_manager")
        ):
            return None
        rules = self.sudo().search([("user_ids", "in", user.id)])
        if not rules:
            if user.has_group("camera_checklist.group_camera_user"):
                return {key: {op: False for op in OPS} for key, _l, _f in MENUS}
            return None
        return {
            key: {op: any(perm_of(r.perms, key).get(op) for r in rules) for op in OPS}
            for key, _l, _f in MENUS
        }

    @api.model
    def _my_regions(self):
        """Các miền (south / dtt / north) người dùng hiện tại được xem; None = tất cả."""
        user = self.env.user
        if (
            self.env.su
            or user.has_group("base.group_system")
            or user.has_group("camera_checklist.group_camera_manager")
        ):
            return None
        rules = self.sudo().search([("user_ids", "in", user.id)])
        if not rules:
            return None
        allowed = set()
        for rule in rules:
            regions = (rule.perms or {}).get("_regions")
            if regions is None:
                return None
            allowed.update(regions)
        return sorted(allowed)

    @api.model
    def get_my_rights(self):
        return self._rights()

    @api.model
    def get_my_regions(self):
        return self._my_regions()

    def _manager_only(self):
        if not self.env.user.has_group("camera_checklist.group_camera_manager") and not self.env.is_admin():
            raise AccessError("Chỉ Quản lý mới được phân quyền.")

    @api.model
    def get_rules(self):
        self._manager_only()
        blank = {op: False for op in OPS}
        groups = (
            [
                {"name": g.name, "users": [{"id": u.id, "name": u.name} for u in g.user_ids]}
                for g in self.env["lug.group"].sudo().search([])
            ]
            if "lug.group" in self.env
            else []
        )
        mgr = self.env.ref("camera_checklist.group_camera_manager")
        users = self.env["res.users"].sudo().search([("share", "=", False), ("id", "not in", [1, 2])])
        return {
            "region_options": [{"value": v, "label": l} for v, l in REGION_OPTIONS],
            "menus": [{"key": k, "label": l, "folder": f} for k, l, f in MENUS],
            "folders": [{"id": i, "label": l} for i, l in FOLDERS],
            "groups": groups,
            "users": [
                {"id": u.id, "name": u.name}
                for u in users.filtered(lambda u: mgr not in u.group_ids).sorted("name")
            ],
            "rules": [
                {
                    "id": r.id,
                    "group": r.group_label or "",
                    "users": [{"id": u.id, "name": u.name} for u in r.user_ids],
                    "perms": {k: {**blank, **perm_of(r.perms, k)} for k, _l, _f in MENUS},
                    "regions": (r.perms or {}).get("_regions"),
                }
                for r in self.sudo().search([])
            ],
        }

    @api.model
    def save_rules(self, rules):
        """rules: danh sách đầy đủ [{id|0, group, user_ids, perms}]; dòng không còn trong danh sách bị xóa."""
        self._manager_only()
        # Mỗi user chỉ thuộc MỘT nhóm quyền: giữ ở nhóm đứng sau cùng (nhóm vừa sửa được gửi cuối).
        owner = {}
        for idx in range(len(rules) - 1, -1, -1):
            for uid in rules[idx].get("user_ids") or []:
                owner.setdefault(uid, idx)
        cleaned = []
        all_uids = set()
        for idx, r in enumerate(rules):
            had = r.get("user_ids") or []
            uids = [u for u in had if owner.get(u) == idx]
            if had and not uids:
                continue
            all_uids.update(uids)
            cleaned.append(dict(r, user_ids=uids))
        keep = self.sudo().browse([r["id"] for r in cleaned if r.get("id")])
        (self.sudo().search([]) - keep).unlink()
        for r in cleaned:
            perms = dict(r.get("perms") or {})
            if r.get("regions") is not None:
                perms["_regions"] = [v for v in r["regions"] if v in dict(REGION_OPTIONS)]
            else:
                perms.pop("_regions", None)
            vals = {
                "group_label": r.get("group") or False,
                "perms": perms,
                "user_ids": [(6, 0, r.get("user_ids") or [])],
            }
            if r.get("id"):
                self.sudo().browse(r["id"]).write(vals)
            else:
                self.sudo().create(vals)
        # Đảm bảo user được phân quyền có nhóm cơ bản group_camera_user để mở được app Checklist Camera.
        if all_uids:
            base_group = self.env.ref("camera_checklist.group_camera_user").sudo()
            missing = [uid for uid in all_uids if uid not in base_group.user_ids.ids]
            if missing:
                base_group.write({"user_ids": [(4, uid) for uid in missing]})
        return True
