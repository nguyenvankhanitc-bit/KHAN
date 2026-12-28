# -*- coding: utf-8 -*-
"""Cấu hình → Phân quyền → Nhóm quyền (ma trận theo mẫu Checklist NVBH).

Mỗi nhóm quyền: tên nhóm + nhiều user dùng chung một ma trận
Thư mục › Mục (khớp thanh bên app Dự án) × Xem / Thêm / Sửa / Xóa / Xuất Excel.
- Quản trị hệ thống / Quản lý dự án: luôn đủ quyền, cấu hình được ma trận.
- User thuộc nhóm quyền: đúng theo ô đã tích (cộng dồn nếu thuộc nhiều nhóm).
- User chưa thuộc nhóm nào: dùng phân quyền theo user cũ (lug.project.app.perm) như trước.
"""

from odoo import api, fields, models
from odoo.exceptions import AccessError

# Thư mục (khớp các nhóm trên thanh bên) và các mục con: (khóa = mã mục thanh bên, nhãn, thư mục)
FOLDERS = [
    ("project", "Dự án"),
    ("report", "Báo cáo dự án"),
    ("config", "Cấu hình"),
]
MENUS = [
    ("kpi", "Tổng quan / Báo cáo KPI Dự án", "project"),
    ("intake", "Thêm dự án", "project"),
    ("list", "Danh sách dự án", "project"),
    ("people_tab", "Danh sách dự án › Công việc cá nhân", "project"),
    ("flow_tab", "Danh sách dự án › Sơ đồ quy trình", "project"),
    ("track", "Dự án hoàn thành", "project"),
    ("gantt", "Gantt Chart", "project"),
    ("assign", "Phân công nhân sự", "project"),
    ("overdue", "Dự án trễ hạn", "project"),
    ("milestones", "Nhắc mốc dự án", "project"),
    ("report_all", "Báo cáo tổng thể", "report"),
    ("perf", "Báo cáo hiệu suất / nhân sự", "report"),
    ("cfg_phase", "Giai đoạn", "config"),
    ("cfg_work_item", "Công việc dự án Event", "config"),
    ("cfg_intem", "Công việc in tem", "config"),
    ("archived", "Thùng rác", "config"),
    ("types", "Loại dự án", "config"),
    ("cfg_status", "Trạng thái", "config"),
    ("cfg_priority", "Mức độ ưu tiên", "config"),
]
MENU_KEYS = tuple(k for k, _l, _f in MENUS)
OPS = ("read", "create", "write", "unlink", "export")
# Mục mới chưa có trong ma trận đã lưu thì kế thừa quyền mục cũ (nhóm đã lưu không bị mất quyền sau cập nhật)
PERM_INHERIT = {"people_tab": "list", "flow_tab": "list"}
# Tab trong Danh sách dự án: không có trong phân quyền theo user (cũ) → theo quyền Danh sách dự án
TAB_GROUPS = ("people_tab", "flow_tab")


def perm_of(perms, key):
    """Quyền {op: bool} của một mục trong ma trận đã lưu (có kế thừa mục cũ)."""
    perms = perms or {}
    seen = set()
    while key and key not in perms and key not in seen:
        seen.add(key)
        key = PERM_INHERIT.get(key)
    return (perms.get(key) or {}) if key else {}
CONFIG_MENUS = ("cfg_phase", "cfg_work_item", "cfg_intem", "types", "cfg_status", "cfg_priority")
# Nhóm của phân quyền cũ (lug.project.app.perm) → các mục ma trận tương ứng (quyền cộng dồn)
GROUP_MENUS = {
    "people": ("perf",),
    "config": CONFIG_MENUS,
    "contacts": (),
}


class LugProjectPermRule(models.Model):
    _name = "lug.project.perm.rule"
    _description = "Nhóm quyền ma trận ứng dụng Dự án"
    _order = "group_label, id"

    group_label = fields.Char("Tên nhóm quyền")
    user_ids = fields.Many2many(
        "res.users", "lug_project_perm_rule_users", "rule_id", "user_id", string="User",
    )
    perms = fields.Json("Quyền", default=dict)  # {menu_key: {read, create, write, unlink, export}}

    # ------------------------------------------------------------------ quyền của user
    @api.model
    def _menu_rights(self, user=None):
        """{menu_key: {op: bool}} nếu user thuộc ít nhất 1 nhóm quyền; None nếu không thuộc nhóm nào."""
        user = user or self.env.user
        rules = self.sudo().search([("user_ids", "in", user.id)])
        if not rules:
            return None
        return {
            key: {op: any(bool(perm_of(r.perms, key).get(op)) for r in rules) for op in OPS}
            for key in MENU_KEYS
        }

    @api.model
    def _group_map(self, menus):
        """Đổi quyền theo mục → quyền theo nhóm cũ {view, others, write, export, unlink} để các chỗ chặn sẵn có dùng tiếp."""
        from .project_app_perm import GROUPS

        out = {}
        for g in GROUPS + TAB_GROUPS:
            keys = GROUP_MENUS.get(g, (g,))
            rights = [menus[k] for k in keys if k in menus]

            def has(op):
                return any(r[op] for r in rights)

            out[g] = {
                "view": has("read") or has("create") or has("write") or has("unlink") or has("export"),
                "others": has("create"),
                "write": has("write"),
                "export": has("export"),
                "unlink": has("unlink"),
            }
        return out

    # ------------------------------------------------------------------ cấu hình (OWL)
    def _manager_only(self):
        if not self.env["lug.project.app.perm"]._is_full():
            raise AccessError("Chỉ Quản lý dự án / Quản trị viên mới được phân quyền.")

    @api.model
    def get_rules(self):
        self._manager_only()
        blank = {op: False for op in OPS}
        Perm = self.env["lug.project.app.perm"]
        groups = (
            [
                {"name": g.name, "users": [{"id": u.id, "name": u.name} for u in g.user_ids]}
                for g in self.env["lug.group"].sudo().search([])
            ]
            if "lug.group" in self.env
            else []
        )
        users = self.env["res.users"].sudo().search([("share", "=", False), ("active", "=", True)], order="name")
        users = users.filtered(lambda u: not Perm._is_full(u))
        return {
            "menus": [{"key": k, "label": l, "folder": f} for k, l, f in MENUS],
            "folders": [{"id": i, "label": l} for i, l in FOLDERS],
            "groups": groups,
            "users": [{"id": u.id, "name": u.name} for u in users],
            "rules": [
                {
                    "id": r.id,
                    "group": r.group_label or "",
                    "users": [{"id": u.id, "name": u.name} for u in r.user_ids],
                    "perms": {k: {**blank, **perm_of(r.perms, k)} for k in MENU_KEYS},
                }
                for r in self.sudo().search([])
            ],
        }

    @api.model
    def save_rules(self, rules):
        """rules: danh sách đầy đủ [{id|0, group, user_ids, perms}]; dòng không còn trong danh sách bị xóa.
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
        keep = self.sudo().browse([r["id"] for r in cleaned if r.get("id")]).exists()
        (self.sudo().search([]) - keep).unlink()
        for r in cleaned:
            perms = {}
            for key in MENU_KEYS:
                flags = {op: bool(((r.get("perms") or {}).get(key) or {}).get(op)) for op in OPS}
                # Có Thêm / Sửa / Xóa / Xuất Excel thì phải xem được mục đó.
                if any(flags[op] for op in OPS if op != "read"):
                    flags["read"] = True
                perms[key] = flags
            vals = {
                "group_label": (r.get("group") or "").strip() or False,
                "perms": perms,
                "user_ids": [(6, 0, r.get("user_ids") or [])],
            }
            rec = self.sudo().browse(r["id"]).exists() if r.get("id") else False
            if rec:
                rec.write(vals)
            else:
                self.sudo().create(vals)
        return True
