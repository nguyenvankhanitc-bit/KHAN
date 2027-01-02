from unittest.mock import patch

from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestViolationRemind(TransactionCase):
    """Nhắc Zalo vi phạm chưa xử lý: dòng có Trạng thái xử lý = Hoàn thành thì không nhắc nữa."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.Zalo = type(env['daily.task.zalo'])
        cls.emp = env['hr.employee'].create({'name': 'NV nhắc vi phạm test'})
        store_vals = {'name': 'Cửa hàng test nhắc'}
        if 'code' in env['hr.store']._fields:
            store_vals['code'] = 'TEST_REMIND'
        store = env['hr.store'].create(store_vals)
        Line = env['store.audit.line']
        category = Line._fields['category'].selection(Line)[0][0]
        with patch.object(cls.Zalo, 'send_zalo', lambda *a, **k: True):
            cls.audit = env['store.audit'].create({'store_id': store.id})
            cls.line = Line.create({'audit_id': cls.audit.id, 'category': category, 'name': 'Tường, trần, sàn',
                                    'note': 'Tường bẩn'})
            cls.audit.state = 'audited'
            cls.act = env['store.audit.action'].create({
                'audit_id': cls.audit.id, 'line_id': cls.line.id, 'issue': 'Tường bẩn',
                'responsible_ids': [(6, 0, cls.emp.ids)],
                'deadline': fields.Date.context_today(cls.audit),
            })

    def _run_cron(self):
        sent = []
        Action = self.env['store.audit.action']
        # chỉ kiểm tra tin nhắc: không tạo lại dòng khắc phục từ dữ liệu khác trong DB
        with patch.object(self.Zalo, 'notify_employee', lambda _s, emp, text, footer=None: sent.append((emp, text))), \
                patch.object(type(Action), '_sync_violation_actions', lambda _s: None):
            Action._cron_notify_unresolved()
        return [text for emp, text in sent if emp == self.emp]

    def test_remind_until_done(self):
        texts = self._run_cron()
        self.assertEqual(len(texts), 1, 'Dòng Chưa làm phải được nhắc')
        self.assertIn('Tường, trần, sàn — Chưa làm | KT ', texts[0])
        self.assertIn('hết hạn hôm nay', texts[0])

        self.act.state = 'doing'
        self.assertIn('— Đang làm |', self._run_cron()[0], 'Đang làm vẫn nhắc')

        self.act.state = 'done'
        self.assertEqual(self._run_cron(), [], 'Trạng thái xử lý = Hoàn thành thì không nhắc Zalo nữa')
