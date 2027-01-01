# -*- coding: utf-8 -*-
"""Khóa chỉnh sửa theo deadline ở tab Công việc cá nhân.

- hôm nay < deadline  → nhân sự sửa được như bình thường;
- hôm nay == deadline → khóa tên công việc giai đoạn / thời gian / deadline; Tên công việc, Ngày bắt đầu
                        và kết quả vẫn nhập được (ghi lại người + thời điểm cập nhật);
- hôm nay > deadline  → như trên;
- deadline trống      → không khóa;
- bấm Lưu             → nhân sự không sửa lại được;
- quản lý dự án       → bỏ qua khóa.
"""
from datetime import timedelta

from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestDeadlineLock(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Users = cls.env["res.users"].with_context(no_reset_password=True)
        cls.member = Users.create({
            "name": "NV Test Deadline", "login": "lug_test_deadline_member",
            "group_ids": [(6, 0, [cls.env.ref("base.group_user").id, cls.env.ref("project.group_project_user").id])],
        })
        cls.manager = Users.create({
            "name": "QL Test Deadline", "login": "lug_test_deadline_manager",
            "group_ids": [(6, 0, [cls.env.ref("base.group_user").id, cls.env.ref("project.group_project_manager").id])],
        })
        cls.project = cls.env["project.project"].create({"name": "DA Test Deadline"})
        cls.line = cls.env["project.stage.line"].create({"project_id": cls.project.id, "name": "GĐ Test"})
        cls.Task = cls.env["project.stage.task"]
        cls.Tabs = cls.env["project.project"]
        cls.today = cls.Task._lug_today()

    def _task(self, deadline):
        return self.Task.with_context(lug_template_fill=True).create({
            "stage_id": self.line.id, "name": "CV test", "user_ids": [(6, 0, self.member.ids)],
            "deadline": deadline, "lug_deadline_manual": True, "state": "draft",
        }).with_env(self.env)

    def _save(self, user, task, field, value):
        return self.Tabs.with_user(user).lug_people_save_task(task.id, field, value)

    def test_before_deadline_editable(self):
        task = self._task(self.today + timedelta(days=1))
        self.assertFalse(task.with_user(self.member)._lug_plan_locked())
        row = self._save(self.member, task, "lug_work_name", "Tên mới")
        self.assertEqual(row["work_name"], "Tên mới")
        self._save(self.member, task, "execution_date", self.today.strftime("%d/%m/%Y"))
        self.assertEqual(task.execution_date, self.today)
        self.assertFalse(task.lug_result_update_uid, "Chưa đến hạn thì không ghi log cập nhật kết quả")

    def _assert_locked(self, task):
        self.assertTrue(task.with_user(self.member)._lug_plan_locked())
        # Tên công việc / Ngày bắt đầu vẫn nhập được khi đã đến / quá deadline
        row = self._save(self.member, task, "lug_work_name", "Sửa tên")
        self.assertEqual(row["work_name"], "Sửa tên")
        self._save(self.member, task, "execution_date", self.today.strftime("%d/%m/%Y"))
        self.assertEqual(task.execution_date, self.today)
        # Deadline / thời gian / tên công việc giai đoạn bị khóa (kể cả gọi thẳng API)
        for vals in ({"deadline": self.today + timedelta(days=5)}, {"lug_duration": "N+2"}, {"name": "Đổi tên GĐ"}):
            with self.assertRaises(AccessError):
                task.with_user(self.member)._lug_check_plan_lock(vals)
        with self.assertRaises(AccessError):
            self._save(self.member, task, "deadline", (self.today + timedelta(days=5)).strftime("%d/%m/%Y"))
        # Vẫn cập nhật kết quả được, có ghi người + thời điểm
        self._save(self.member, task, "link", "example.com/ket-qua")
        self._save(self.member, task, "notes", "Đã làm xong phần 1")
        self._save(self.member, task, "state", "in_progress")
        self.assertEqual(task.link, "example.com/ket-qua")
        self.assertEqual(task.state, "in_progress")
        self.assertEqual(task.lug_result_update_uid, self.member)
        self.assertTrue(task.lug_result_update_date)

    def test_on_deadline_locked(self):
        self._assert_locked(self._task(self.today))

    def test_after_deadline_locked(self):
        self._assert_locked(self._task(self.today - timedelta(days=3)))

    def test_no_deadline_not_locked(self):
        task = self._task(False)
        self.assertFalse(task.with_user(self.member)._lug_plan_locked())
        row = self._save(self.member, task, "lug_work_name", "Không deadline")
        self.assertEqual(row["work_name"], "Không deadline")

    def test_saved_then_locked(self):
        task = self._task(self.today - timedelta(days=1))
        self._save(self.member, task, "lug_work_name", "Lần 1")
        self.Tabs.with_user(self.member).lug_people_lock_tasks([task.id])
        self.assertTrue(task.lug_saved_lock)
        with self.assertRaises(AccessError):
            self._save(self.member, task, "lug_work_name", "Lần 2")
        with self.assertRaises(AccessError):
            self._save(self.member, task, "execution_date", self.today.strftime("%d/%m/%Y"))

    def test_manager_bypass(self):
        task = self._task(self.today - timedelta(days=1))
        self.assertFalse(task.with_user(self.manager)._lug_plan_locked())
        row = self._save(self.manager, task, "lug_work_name", "QL sửa")
        self.assertEqual(row["work_name"], "QL sửa")

    # ---- Nút «Sửa»: mở khóa trên màn hình, bấm Lưu mới ghi (gửi reopen=True) ----
    def _save_reopen(self, user, task, field, value):
        return self.Tabs.with_user(user).lug_people_save_task(task.id, field, value, True)

    def test_reopen_done_before_deadline(self):
        from odoo.exceptions import UserError
        task = self._task(self.today + timedelta(days=4))
        task.write({"state": "done"})
        self.assertTrue(task.with_user(self.member)._lug_can_reopen_member())
        with self.assertRaises(UserError):  # chưa bấm «Sửa» → đã Hoàn thành thì khóa
            self._save(self.member, task, "lug_work_name", "Chưa mở")
        row = self._save_reopen(self.member, task, "lug_work_name", "Đã sửa")
        self.assertEqual(row["work_name"], "Đã sửa")
        self.assertEqual(task.state, "done", "Bấm Sửa + Lưu không tự đổi trạng thái")
        self._save_reopen(self.member, task, "link", "example.com/sua")
        self.assertEqual(task.link, "example.com/sua")
        self.assertEqual(task.state, "done")

    def test_reopen_saved_before_deadline(self):
        task = self._task(self.today + timedelta(days=2))
        self.Tabs.with_user(self.member).lug_people_lock_tasks([task.id])
        self.assertTrue(task.lug_saved_lock)
        with self.assertRaises(AccessError):
            self._save(self.member, task, "link", "example.com/khoa")
        self._save_reopen(self.member, task, "link", "example.com/sua-lai")
        self.assertEqual(task.link, "example.com/sua-lai")
        self.Tabs.with_user(self.member).lug_people_lock_tasks([task.id])
        self.assertTrue(task.lug_saved_lock, "Lưu xong thì khóa lại")

    def test_reopen_blocked_on_and_after_deadline(self):
        from odoo.exceptions import UserError
        for deadline in (self.today, self.today - timedelta(days=2), False):
            task = self._task(deadline)
            task.write({"state": "done"})
            self.assertFalse(task.with_user(self.member)._lug_can_reopen_member())
            with self.assertRaises(UserError):
                self._save_reopen(self.member, task, "lug_work_name", "Cố sửa")
            self.assertFalse(task.lug_work_name)
            self.assertEqual(task.state, "done")
