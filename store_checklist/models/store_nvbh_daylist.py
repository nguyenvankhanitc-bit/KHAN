# -*- coding: utf-8 -*-
"""Checklist NVBH > Danh sách check list NVBH: các phiếu NVBH nhân viên đã check list (đã lưu / gửi),
gom theo ngày (mỗi ngày một dropdown), mới nhất lên trước."""
from odoo import api, fields, models

WEEKDAYS = ['Thứ Hai', 'Thứ Ba', 'Thứ Tư', 'Thứ Năm', 'Thứ Sáu', 'Thứ Bảy', 'Chủ Nhật']


class StoreNvbhCheckDayList(models.Model):
    _inherit = 'store.nvbh.check'

    def _daylist_status(self):
        """(nhãn, tông màu) trạng thái đánh giá của phiếu, cùng cách ghi với Bảng checklist / Checklist NV."""
        self.ensure_one()
        late = self._late_code()
        if late == 'NVBH':
            return 'Quá hạn - không ghi nhận', 'bad'
        if late:
            return '%s trễ hạn' % late, 'warn'
        if self._fully_evaluated():
            return 'Đã đánh giá', 'ok'
        return 'Chờ đánh giá', 'wait'

    @api.model
    def get_nvbh_day_list(self, month=None, mien=None, store_id=None, q=None):
        start, end, _n = self._month_range(month)
        dom = [('work_date', '>=', start), ('work_date', '<', end), ('kind', '=', 'nvbh'), ('submitted', '=', True)]
        if store_id:
            dom.append(('store_id', '=', int(store_id)))
        elif mien:
            dom.append(('store_id.mien', '=', mien))
        q = (q or '').strip()
        if q:
            dom += ['|', '|', ('staff_name', 'ilike', q), ('schedule_line_id.employee_code', 'ilike', q), ('name', 'ilike', q)]
        # tìm theo quyền xem của người dùng (phạm vi cửa hàng / nhân sự), đọc bằng sudo
        checks = self.search(dom, order='work_date desc, store_id, staff_name, id').sudo()
        days = {}
        n_ok = 0
        for c in checks:
            label, tone = c._daylist_status()
            n_ok += tone == 'ok'
            mp = sum(c.line_ids.mapped('max_score'))
            sent = fields.Datetime.context_timestamp(self, c.submit_date).strftime('%H:%M %d/%m') if c.submit_date else ''
            d = days.setdefault(c.work_date, {
                'key': c.work_date.strftime('%Y-%m-%d'), 'date': c.work_date.strftime('%d/%m/%Y'),
                'weekday': WEEKDAYS[c.work_date.weekday()], 'items': [], 'ok': 0, 'stores': set(),
            })
            d['ok'] += tone == 'ok'
            d['stores'].add(c.store_id.id)
            d['items'].append({
                'id': c.id, 'code': c.name or '', 'store': c.store_id.code or c.store_id.display_name or '',
                'staff': c.staff_name or '', 'emp_code': c.schedule_line_id.employee_code or '',
                'position': c.schedule_line_id.position or '', 'shift': c.shift_id.code or '-',
                'done': c.cnt_done, 'total': c.cnt_total, 'errors': c.error_total,
                'points': round(c.points, 2), 'max_points': round(mp, 2), 'evaluated': tone == 'ok',
                'status': label, 'tone': tone, 'sent': sent,
            })
        out = []
        for d in days.values():
            d['count'] = len(d['items'])
            d['store_count'] = len(d.pop('stores'))
            out.append(d)
        return {
            'month': start.strftime('%Y-%m'), 'month_label': start.strftime('%m/%Y'),
            'days': out, 'total': len(checks), 'evaluated': n_ok,
        }
