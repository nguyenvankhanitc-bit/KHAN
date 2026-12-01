# -*- coding: utf-8 -*-

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command


class CameraStore(models.Model):
    """Cửa hàng được nhân viên camera giám sát."""

    _name = "camera.store"
    _description = "Cửa hàng camera"
    _inherit = "camera.perm.mixin"
    _order = "sequence, code, id"

    _perm_enforce_read = False

    def _perm_key(self):
        return "store_setup"

    @api.model
    def _perm_key_vals(self, vals):
        return "store_setup"

    name = fields.Char(string="Tên cửa hàng", required=True)
    code = fields.Char(string="Mã", required=True, index=True)
    sequence = fields.Integer(string="Thứ tự", default=10)
    region = fields.Selection(
        selection=[
            ("south", "Miền Nam"),
            ("dtt", "Miền ĐTT"),
            ("north", "Miền Bắc"),
            ("central", "Miền Trung"),
        ],
        string="Khu vực",
        required=True,
        default="south",
    )
    color = fields.Integer(string="Màu")
    email = fields.Char(string="Email")
    manager_id = fields.Many2one("hr.employee", string="Quản lý cửa hàng")
    inspector_id = fields.Many2one(
        "hr.employee",
        string="Nhân viên camera phụ trách",
        index=True,
    )
    employee_ids = fields.Many2many(
        "hr.employee",
        "camera_store_employee_rel",
        "store_id",
        "employee_id",
        string="Nhân viên cửa hàng",
    )
    active = fields.Boolean(string="Đang dùng", default=True)

    _code_uniq = models.Constraint(
        "UNIQUE(code)",
        "Mã cửa hàng phải là duy nhất.",
    )

    # STT, tên, khu vực, người phụ trách — danh sách cửa hàng.xlsx
    _ROSTER = (
        (1, "LUG KDV", "south", "Phan Văn Mẫn"),
        (2, "LUG LDH", "south", "Phan Văn Mẫn"),
        (3, "LUG THD", "south", "Phan Văn Mẫn"),
        (4, "LUG VHM", "south", "Phan Văn Mẫn"),
        (5, "LUG NTRAI", "south", "Phan Văn Mẫn"),
        (6, "AETL_DDL", "south", "Phan Văn Mẫn"),
        (7, "AETP_DDL", "south", "Phan Văn Mẫn"),
        (8, "HVP_ELLE", "south", "Phan Văn Mẫn"),
        (9, "LUG_AETP", "south", "Phan Văn Mẫn"),
        (10, "LUG_CH", "south", "Phan Văn Mẫn"),
        (11, "LUG_ESTELLA", "south", "Phan Văn Mẫn"),
        (12, "LUG_PDL", "south", "Phan Văn Mẫn"),
        (13, "LUG_PSQ1", "south", "Phan Văn Mẫn"),
        (14, "LUG_PVT", "south", "Phan Văn Mẫn"),
        (15, "THU_DM", "south", "Phan Văn Mẫn"),
        (16, "DIA_DM", "south", "Phan Văn Mẫn"),
        (17, "TAKA", "south", "Phan Văn Mẫn"),
        (18, "LUG_NTT", "south", "Phan Văn Mẫn"),
        (19, "AEBD_DDL", "dtt", "Lê Ngọc Hùng"),
        (20, "AETA_DNA", "dtt", "Lê Ngọc Hùng"),
        (21, "LUG_AEBD", "dtt", "Lê Ngọc Hùng"),
        (22, "COUNTRYHIDE_AEHUE", "dtt", "Lê Ngọc Hùng"),
        (23, "GO_BARIA", "dtt", "Lê Ngọc Hùng"),
        (24, "GO_CANTHO", "dtt", "Lê Ngọc Hùng"),
        (25, "GO_DANANG", "dtt", "Lê Ngọc Hùng"),
        (26, "GO_DIAN", "dtt", "Lê Ngọc Hùng"),
        (27, "GO_HUE", "dtt", "Lê Ngọc Hùng"),
        (29, "LUG_BMT_NVC", "dtt", "Lê Ngọc Hùng"),
        (30, "LUG_LEDUAN", "dtt", "Lê Ngọc Hùng"),
        (31, "LUG_NT(QTRUNG)", "dtt", "Lê Ngọc Hùng"),
        (32, "LUG_VC304", "dtt", "Lê Ngọc Hùng"),
        (33, "LUG_VCDN", "dtt", "Lê Ngọc Hùng"),
        (34, "NT_DDL_DNA", "dtt", "Lê Ngọc Hùng"),
        (35, "RVS_TRET", "dtt", "Lê Ngọc Hùng"),
        (36, "VCBH_ALL", "dtt", "Lê Ngọc Hùng"),
        (37, "GLEA_LTKM", "north", "Châu Hoàng Phú"),
        (38, "LTTH_ECH", "north", "Châu Hoàng Phú"),
        (39, "LUG_AEHD", "north", "Châu Hoàng Phú"),
        (40, "LUG_AEHP", "north", "Châu Hoàng Phú"),
        (41, "LUG_AEHP_L1", "north", "Châu Hoàng Phú"),
        (42, "LUG_AELB_L2", "north", "Châu Hoàng Phú"),
        (43, "LUG_AETH", "north", "Châu Hoàng Phú"),
        (44, "LUG_IPH", "north", "Châu Hoàng Phú"),
        (45, "LUG_LTTH", "north", "Châu Hoàng Phú"),
        (46, "LUG_MGW", "north", "Châu Hoàng Phú"),
        (47, "LUG_VCROYAL", "north", "Châu Hoàng Phú"),
        (48, "LUG_VCTDH", "north", "Châu Hoàng Phú"),
        (49, "LUG_VCTIC25", "north", "Châu Hoàng Phú"),
    )
    _ROSTER_COLORS = (4, 10, 2, 11, 7, 1, 5, 8, 9, 6)

    @api.model
    def _roster_code(self, name):
        return " ".join(str(name or "").split()).replace(" ", "_").upper()

    @api.model
    def _apply_store_roster(self):
        """Gán cửa hàng và người phụ trách theo danh sách cửa hàng."""
        employees = {}
        for _seq, _name, _region, person in self._ROSTER:
            if person in employees:
                continue
            employee = self.env["hr.employee"].search([("name", "=ilike", person)], limit=1)
            if not employee:
                raise UserError("Không thấy nhân viên phụ trách: %s" % person)
            employees[person] = employee
        for index, (sequence, name, region, person) in enumerate(self._ROSTER):
            code = self._roster_code(name)
            vals = {
                "name": name,
                "code": code,
                "sequence": sequence,
                "region": region,
                "inspector_id": employees[person].id,
                "active": True,
            }
            store = self.with_context(active_test=False).search([("code", "=", code)], limit=1)
            if store:
                store.write(vals)
            else:
                vals["color"] = self._ROSTER_COLORS[index % len(self._ROSTER_COLORS)]
                self.create(vals)
        group = self.env.ref("camera_checklist.group_camera_user")
        users = self.env["hr.employee"].browse([emp.id for emp in employees.values()]).mapped("user_id")
        if users:
            group.write({"user_ids": [Command.link(user.id) for user in users]})


    def write(self, vals):
        res = super().write(vals)
        if "inspector_id" in vals:
            # Đổi nhân viên phụ trách cửa hàng -> lịch chưa check từ hôm nay đổi theo, công việc giao cập nhật lại
            schedules = self.env["camera.check.schedule"].sudo().search([
                ("store_id", "in", self.ids),
                ("date", ">=", fields.Date.context_today(self)),
                ("state", "in", ("todo", "returned")),
            ])
            if schedules:
                schedules._sync_daily_task()
        return res
