# -*- coding: utf-8 -*-
"""Biên bản vi phạm deadline: cron tự lập biên bản nháp cho Người phụ trách công việc quá hạn."""
from datetime import timedelta

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestDeadlineViolation(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Users = cls.env["res.users"].with_context(no_reset_password=True)
        grp = [cls.env.ref("base.group_user").id, cls.env.ref("project.group_project_user").id]
        cls.boss = Users.create({"name": "QL Test BBVP", "login": "lug_test_bbvp_boss", "group_ids": [(6, 0, grp)]})
        cls.u1 = Users.create({"name": "NV1 Test BBVP", "login": "lug_test_bbvp_u1", "group_ids": [(6, 0, grp)]})
        cls.u2 = Users.create({"name": "NV2 Test BBVP", "login": "lug_test_bbvp_u2", "group_ids": [(6, 0, grp)]})
        dept = cls.env["hr.department"].create({"name": "Phòng Test BBVP"})
        boss_emp = cls.env["hr.employee"].create({"name": "QL Test BBVP", "user_id": cls.boss.id})
        cls.env["hr.employee"].create({
            "name": "NV1 Test BBVP", "user_id": cls.u1.id, "department_id": dept.id,
            "job_id": cls.env["hr.job"].create({"name": "Kế toán Test BBVP"}).id, "parent_id": boss_emp.id,
        })
        cls.project = cls.env["project.project"].create({"name": "DA Test BBVP", "user_id": cls.boss.id})
        line = cls.env["project.stage.line"].create({"project_id": cls.project.id, "name": "GĐ Test"})
        Task = cls.env["project.stage.task"].with_context(lug_template_fill=True)
        cls.today = Task._lug_today()

        def mk(name, deadline, users, state="draft"):
            return Task.create({
                "stage_id": line.id, "name": name, "user_ids": [(6, 0, users.ids)],
                "deadline": deadline, "lug_deadline_manual": True, "state": state,
            })

        cls.late = mk("CV trễ", cls.today - timedelta(days=3), cls.u1 | cls.u2)
        cls.ontime = mk("CV chưa tới hạn", cls.today + timedelta(days=2), cls.u1)
        cls.done = mk("CV xong", cls.today - timedelta(days=5), cls.u1, state="done")
        cls.V = cls.env["project.deadline.violation"]

    def _mine(self):
        return self.V.search([("project_id", "=", self.project.id)])

    def test_cron_creates_one_per_task_user(self):
        self.V._cron_create_deadline_violations()
        recs = self._mine()
        self.assertEqual(set(recs.mapped("violator_id").ids), {self.u1.id, self.u2.id})
        self.assertEqual(recs.mapped("task_id"), self.late, "Chỉ công việc chưa xong và đã quá hạn")
        r1 = recs.filtered(lambda r: r.violator_id == self.u1)
        self.assertEqual(r1.late_days, 3)
        self.assertEqual(r1.deadline, self.late.deadline)
        self.assertEqual(r1.violator_position, "Phòng Test BBVP / Kế toán Test BBVP")
        self.assertEqual(r1.manager_id, self.boss)
        self.assertEqual(r1.assigner_id, self.project.lug_pic_ids[:1] or self.boss)
        self.assertEqual(r1.state, "draft")
        self.assertTrue(r1.auto_created)
        self.assertRegex(r1.name, r"^\d{3}/BB-VP/\d{4}$")
        # Chạy lại không tạo trùng
        self.V._cron_create_deadline_violations()
        self.assertEqual(len(self._mine()), 2)

    def test_report_renders(self):
        self.V._cron_create_deadline_violations()
        rec = self._mine()[:1]
        html, _ = self.env["ir.actions.report"]._render_qweb_html(
            "lug_project.action_report_deadline_violation", rec.ids
        )
        html = html.decode()
        for text in ("BIÊN BẢN GHI NHẬN VI PHẠM DEADLINE", rec.name, "CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM",
                     "VI. XÁC NHẬN", "ĐẠI DIỆN CÔNG TY", rec.violator_id.name):
            self.assertIn(text, html)
