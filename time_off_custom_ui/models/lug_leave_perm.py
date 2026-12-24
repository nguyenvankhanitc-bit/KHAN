# -*- coding: utf-8 -*-
"""Phân quyền theo hạng mục cho app Ngày nghỉ (giống "Quản trị phân quyền" của Checklist Audit).

Phạm vi (theo yêu cầu): chỉ ẩn / hiện hạng mục ở menu trái và các nút Tạo đơn / Sửa / Xóa / Xuất Excel
trong khung Ngày nghỉ. KHÔNG đổi quyền xem dữ liệu (record rule) và KHÔNG đổi quy trình phê duyệt / bàn giao.

- Mỗi nhóm quyền: tên + danh sách user + ma trận {hạng mục: {read, create, write, unlink, export}}.
- Mỗi user chỉ thuộc MỘT nhóm quyền.
- Admin hệ thống / Time Off Administrator: luôn đủ quyền.
- User chưa thuộc nhóm nào: giữ nguyên như hiện tại (không giới hạn).
"""
from odoo import api, fields, models
from odoo.exceptions import AccessError

ROOT_XMLID = "hr_holidays.menu_hr_holidays_root"
# Nhóm menu "Quản lý" của Odoo chỉ hiện cho nhóm Time Off Responsible.
# Ma trận tích Xem ở mục con của Quản lý → tự thêm user vào nhóm MENU_GROUP_XMLID (kéo theo Time Off Responsible);
# bỏ tích → tự gỡ. Chỉ gỡ nhóm do ma trận cấp, không đụng quyền cấp tay trong Thiết lập.
MANAGEMENT_XMLID = "hr_holidays.menu_hr_holidays_management"
MENU_GROUP_XMLID = "time_off_custom_ui.group_leave_perm_management"
OVERVIEW_XMLID = "hr_holidays.menu_hr_holidays_dashboard"
OPS = ("read", "create", "write", "unlink", "export")
# Hạng mục ẩn khỏi khung Ngày nghỉ (giống HIDDEN_MENUS trong time_off_shell.js)
HIDDEN_MENUS = {"hr_holidays.menu_open_allocation"}
MENU_LABELS = {
    "hr_holidays.hr_leave_menu_new_request": "Lịch nghỉ phép",
    "hr_holidays.hr_leave_menu_my": "Theo dõi đơn nghỉ phép",
    "hr_holidays.menu_open_department_leave_approve": "Tất cả đơn nghỉ phép",
    OVERVIEW_XMLID: "Tổng quan",
}


class LugLeavePermRule(models.Model):
    _name = "lug.leave.perm.rule"
    _description = "Phân quyền hạng mục Ngày nghỉ"
    _order = "group_label, id"

    group_label = fields.Char("Tên nhóm quyền")
    user_ids = fields.Many2many("res.users", "lug_leave_perm_rule_users", "rule_id", "user_id", string="User")
    perms = fields.Json("Quyền", default=dict)  # {menu_key: {read, create, write, unlink, export}}
    # Nhóm người dùng LUG (lug.group) liên kết: user của nhóm tự thuộc nhóm quyền này (user mới thêm vào nhóm tự có quyền).
    lug_group_ids = fields.Json("Nhóm người dùng liên kết", default=list)

    # ---------- user hiệu lực = user chọn tay + user của nhóm LUG liên kết ----------
    @api.model
    def _lug_groups(self, ids):
        if not ids or "lug.group" not in self.env:
            return self.env["res.users"].browse()
        return self.env["lug.group"].sudo().browse([int(i) for i in ids]).exists()

    def _group_users(self):
        users = self.env["res.users"]
        for r in self:
            for g in self._lug_groups(r.lug_group_ids or []):
                users |= g.user_ids.filtered(lambda u: not u.share and u.active)
        return users

    def _effective_users(self):
        self.ensure_one()
        return (self.user_ids | self._group_users()).sorted("name")

    @api.model
    def _rules_of_user(self, user):
        rules = self.sudo().search([])
        return rules.filtered(lambda r: user in r.user_ids or user in r._group_users())

    # ---------- danh sách hạng mục (lấy theo menu gốc của app Ngày nghỉ) ----------
    @api.model
    def _menu_key(self, menu):
        xid = menu.get_external_id().get(menu.id)
        return xid or "menu_%s" % menu.id

    @api.model
    def _catalog(self):
        """[(folder_id, folder_label, [(key, label), ...]), ...] theo cây menu Ngày nghỉ (toàn bộ, không lọc quyền)."""
        root = self.env.ref(ROOT_XMLID, raise_if_not_found=False)
        if not root:
            return []
        Menu = self.env["ir.ui.menu"].sudo().with_context(active_test=True)

        def leaves(m):
            kids = Menu.search([("parent_id", "=", m.id)], order="sequence, id")
            if not kids:
                return [m] if m.action else []
            out = []
            for k in kids:
                out += leaves(k)
            return out

        folders = []
        loose = []
        for node in Menu.search([("parent_id", "=", root.id)], order="sequence, id"):
            key = self._menu_key(node)
            if key in HIDDEN_MENUS:
                continue
            if key == OVERVIEW_XMLID:
                folders.insert(0, ("overview", "Tổng quan", [(key, "Tổng quan")]))
                continue
            kids = Menu.search([("parent_id", "=", node.id)], limit=1)
            if not kids:
                if node.action:
                    loose.append((key, MENU_LABELS.get(key, node.name)))
                continue
            items = [
                (self._menu_key(m), MENU_LABELS.get(self._menu_key(m), m.name))
                for m in leaves(node)
                if self._menu_key(m) not in HIDDEN_MENUS
            ]
            if items:
                folders.append(("f%s" % node.id, node.name, items))
        if loose:
            folders.append(("other", "Khác", loose))
        return folders

    @api.model
    def _menu_keys(self):
        return [k for _f, _l, items in self._catalog() for k, _lbl in items]

    # ---------- quyền của user hiện tại ----------
    @api.model
    def _is_perm_manager(self):
        user = self.env.user
        return (
            self.env.su
            or user.has_group("base.group_system")
            or user.has_group("hr_holidays.group_hr_holidays_manager")
        )

    @api.model
    def _rights(self):
        """{menu_key: {op: bool}} của user hiện tại; None = không giới hạn."""
        if self._is_perm_manager():
            return None
        rules = self._rules_of_user(self.env.user)
        if not rules:
            return None
        return {
            key: {op: any((r.perms or {}).get(key, {}).get(op) for r in rules) for op in OPS}
            for key in self._menu_keys()
        }

    @api.model
    def get_my_rights(self):
        self._sync_menu_group_user(self.env.user)
        return {"rights": self._rights(), "can_manage": bool(self._is_perm_manager())}

    @api.model
    def check_op(self, menu_key, op):
        """Chặn phía server cho các thao tác của khung (vd. Xuất Excel)."""
        rights = self._rights()
        if rights is not None and not (rights.get(menu_key) or {}).get(op):
            raise AccessError("Bạn không có quyền thực hiện thao tác này (phân quyền Ngày nghỉ).")
        return True

    # ---------- màn hình Phân quyền ----------
    def _manager_only(self):
        if not self._is_perm_manager():
            raise AccessError("Chỉ quản trị mới được phân quyền Ngày nghỉ.")

    @api.model
    def get_rules(self):
        self._manager_only()
        blank = {op: False for op in OPS}
        catalog = self._catalog()
        keys = [k for _f, _l, items in catalog for k, _lbl in items]
        groups = []
        if "lug.group" in self.env:
            groups = [
                {"id": g.id, "name": g.name, "users": [{"id": u.id, "name": u.name} for u in g.user_ids]}
                for g in self.env["lug.group"].sudo().search([])
            ]
        users = self.env["res.users"].sudo().search([("share", "=", False), ("id", "not in", [1, 2])])
        return {
            "folders": [
                {"id": fid, "label": flabel, "menus": [{"key": k, "label": lbl} for k, lbl in items]}
                for fid, flabel, items in catalog
            ],
            "ops": [
                ["read", "Xem", "fa-eye"],
                ["create", "Tạo đơn", "fa-plus"],
                ["write", "Sửa", "fa-pencil"],
                ["unlink", "Xóa", "fa-trash"],
                ["export", "Xuất Excel", "fa-download"],
            ],
            "groups": groups,
            "users": [{"id": u.id, "name": u.name} for u in users.sorted("name")],
            "rules": [
                {
                    "id": r.id,
                    "group": r.group_label or "",
                    "users": [{"id": u.id, "name": u.name} for u in r._effective_users()],
                    "manual_users": [{"id": u.id, "name": u.name} for u in r.user_ids],
                    "lug_groups": [
                        {"id": g.id, "name": g.name, "users": [{"id": u.id, "name": u.name} for u in g.user_ids]}
                        for g in self._lug_groups(r.lug_group_ids or [])
                    ],
                    "perms": {k: {**blank, **((r.perms or {}).get(k) or {})} for k in keys},
                }
                for r in self.sudo().search([])
            ],
        }

    @api.model
    def _management_keys(self):
        mg = self.env.ref(MANAGEMENT_XMLID, raise_if_not_found=False)
        if not mg:
            return set()
        Menu = self.env["ir.ui.menu"].sudo()
        keys, todo = set(), Menu.search([("parent_id", "=", mg.id)])
        while todo:
            m = todo[0]
            todo = todo[1:]
            kids = Menu.search([("parent_id", "=", m.id)])
            if kids:
                todo |= kids
            else:
                keys.add(self._menu_key(m))
        return keys

    @api.model
    def _sync_menu_groups(self):
        """Cấp / gỡ nhóm "Ngày nghỉ: Quản lý (theo phân quyền)" theo quyền Xem các mục Quản lý trong ma trận."""
        group = self.env.ref(MENU_GROUP_XMLID, raise_if_not_found=False)
        if not group:
            return True
        keys = self._management_keys()
        users = self.env["res.users"]
        for r in self.sudo().search([]):
            perms = r.perms or {}
            if any((perms.get(k) or {}).get("read") for k in keys):
                users |= r.user_ids | r._group_users()
        if set(group.sudo().user_ids.ids) != set(users.ids):
            group.sudo().write({"user_ids": [(6, 0, users.ids)]})
        return True

    @api.model
    def _sync_menu_group_user(self, user):
        """Đồng bộ nhóm menu Quản lý cho riêng user đang mở khung (user mới vào nhóm LUG liên kết)."""
        group = self.env.ref(MENU_GROUP_XMLID, raise_if_not_found=False)
        if not group or user.share:
            return
        keys = self._management_keys()
        need = any(
            any(((r.perms or {}).get(k) or {}).get("read") for k in keys) for r in self._rules_of_user(user)
        )
        # chỉ cấp thêm; gỡ nhóm vẫn làm khi Lưu phân quyền (không đụng quyền cấp tay)
        if need and user not in group.sudo().user_ids:
            group.sudo().write({"user_ids": [(4, user.id)]})

    @api.model
    def save_rules(self, rules):
        """rules: danh sách đầy đủ [{id|0, group, user_ids, perms}]; dòng không còn trong danh sách bị xóa.
        Mỗi user chỉ thuộc một nhóm: user có ở nhiều nhóm thì giữ ở nhóm đứng sau cùng (nhóm vừa sửa gửi cuối)."""
        self._manager_only()
        owner = {}
        for idx in range(len(rules) - 1, -1, -1):
            for uid in rules[idx].get("user_ids") or []:
                owner.setdefault(uid, idx)
        cleaned = []
        for idx, r in enumerate(rules):
            had = r.get("user_ids") or []
            uids = [u for u in had if owner.get(u) == idx]
            if had and not uids and not r.get("lug_group_ids"):
                continue
            cleaned.append(dict(r, user_ids=uids))
        keep = self.sudo().browse([r["id"] for r in cleaned if r.get("id")])
        (self.sudo().search([]) - keep).unlink()
        for r in cleaned:
            vals = {
                "group_label": r.get("group") or False,
                "perms": r.get("perms") or {},
                "user_ids": [(6, 0, r.get("user_ids") or [])],
                "lug_group_ids": [int(g) for g in (r.get("lug_group_ids") or [])],
            }
            if r.get("id"):
                self.sudo().browse(r["id"]).write(vals)
            else:
                self.sudo().create(vals)
        self._sync_menu_groups()
        return True
