# -*- coding: utf-8 -*-
"""Bảng checklist Tổng = Bảng tính KPI hằng ngày & tổng kết tháng của nhân viên (14 cột).

Mỗi ngày: Target Ngày NV, Doanh thu thực tế, % DT, DT còn thiếu, Việc đã làm, Điểm chuẩn ca, Điểm CHT xác nhận,
Điểm trừ / lỗi, Điểm thực đạt, % Checklist, KPI ngày, Xếp loại ngày. Dòng TỔNG LŨY KẾ chỉ tính các ngày <= hôm nay
có Target Ngày NV > 0. Tỷ trọng Doanh thu / Checklist và Điểm chuẩn 1 ngày cấu hình ở tham số hệ thống."""
import io
import math
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from .store_nvbh_check import EVAL_SCORE_RATE, count_errors

import json

KPI_DAY_RANKS = [(100.0, 'XUẤT SẮC'), (80.0, 'ĐẠT'), (-1.0, 'KHÔNG ĐẠT')]
CFG_KEYS = {'w_dt': ('store_checklist.kpi_w_dt', 50.0), 'w_cl': ('store_checklist.kpi_w_cl', 50.0),
            'day_std': ('store_checklist.kpi_day_std', 97.0),
            # Thang điểm KPI và xếp loại (từ điểm): Xuất sắc / Đạt; còn lại là Không đạt
            'r_xs': ('store_checklist.kpi_r_xs', 100.0), 'r_dat': ('store_checklist.kpi_r_dat', 80.0)}
RANK_KEYS = [('r_xs', 'XUẤT SẮC'), ('r_dat', 'ĐẠT')]
RANK_LAST = 'KHÔNG ĐẠT'
EXAMPLES_KEY = 'store_checklist.kpi_examples'
# Bảng mô phỏng KPI (Cấu hình): mỗi dòng = [% Doanh thu, % Checklist]
DEFAULT_EXAMPLES = [[30, 100], [30, 50], [0, 100], [80, 100], [100, 80], [100, 100]]


def _vn(v):
    return ('%g' % v).replace('.', ',')


def rank_ranges(ranks):
    """{tên xếp loại: khoảng điểm} theo bảng ngưỡng [(từ điểm, tên), ..., (-1, 'KHÔNG ĐẠT')]."""
    out, upper = {}, None
    for lim, name in ranks:
        if lim < 0:
            out[name] = '< %s' % _vn(upper if upper is not None else 0)
        elif upper is None:
            out[name] = _vn(lim) if lim >= 100 else '≥ %s' % _vn(lim)
        else:
            out[name] = '%s – %s' % (_vn(lim), _vn(round(upper - 0.1, 1)))
        upper = lim
    return out


def rank_formula(ref, ranks):
    """Công thức Excel xếp loại (IF lồng nhau) theo bảng ngưỡng."""
    expr = '"%s"' % ranks[-1][1]
    for lim, name in reversed(ranks[:-1]):
        expr = 'IF(%s>=%g,"%s",%s)' % (ref, lim, name, expr)
    return expr


def _round1(v):
    """ROUND(x, 1) như Excel (làm tròn nửa lên, không làm tròn kiểu ngân hàng)."""
    return math.floor(v * 10 + 0.5 + 1e-9) / 10.0


def kpi_rank(score, ranks=None):
    if score is None:
        return '-'
    return next(name for lim, name in (ranks or KPI_DAY_RANKS) if score >= lim)


class StoreNvbhCheckKpiDaily(models.Model):
    _inherit = 'store.nvbh.check'

    # ------------------------------------------------------------------ cấu hình
    @api.model
    def get_kpi_daily_cfg(self):
        P = self.env['ir.config_parameter'].sudo()
        out = {}
        for k, (key, dflt) in CFG_KEYS.items():
            try:
                out[k] = float(P.get_param(key) or dflt)
            except ValueError:
                out[k] = dflt
        out['ranks'] = [[out[k], nm] for k, nm in RANK_KEYS] + [[-1.0, RANK_LAST]]
        out['rank_ranges'] = rank_ranges(out['ranks'])
        try:
            ex = json.loads(P.get_param(EXAMPLES_KEY) or 'null')
            out['examples'] = [[float(a), float(b)] for a, b in ex] if isinstance(ex, list) else DEFAULT_EXAMPLES
        except (ValueError, TypeError):
            out['examples'] = DEFAULT_EXAMPLES
        out['can_edit'] = self.env.is_admin() or self.env.user.has_group('store_checklist.group_store_manager')
        return out

    @api.model
    def save_kpi_daily_cfg(self, w_dt, w_cl, day_std, ranks=None, examples=None):
        if not (self.env.is_admin() or self.env.user.has_group('store_checklist.group_store_manager')):
            raise AccessError(_('Chỉ Quản lý mới được sửa cấu hình KPI.'))
        cur = self.get_kpi_daily_cfg()
        vals = {'w_dt': float(w_dt or 0), 'w_cl': float(w_cl or 0), 'day_std': float(day_std or 0)}
        for k, _nm in RANK_KEYS:
            vals[k] = float((ranks or {}).get(k, cur[k]) or 0)
        lims = [vals[k] for k, _nm in RANK_KEYS]
        if not (lims[0] <= 100 and lims[-1] >= 0 and all(a > b for a, b in zip(lims, lims[1:]))):
            raise UserError(_('Thang điểm phải giảm dần trong khoảng 0 – 100: Xuất sắc > Đạt.'))
        if not (0 <= vals['w_dt'] <= 100 and 0 <= vals['w_cl'] <= 100) or abs(vals['w_dt'] + vals['w_cl'] - 100) > 0.001:
            raise UserError(_('Tỷ trọng Doanh thu + Checklist phải bằng 100%.'))
        if vals['day_std'] < 0:
            raise UserError(_('Điểm chuẩn 1 ngày không hợp lệ.'))
        P = self.env['ir.config_parameter'].sudo()
        for k, (key, _d) in CFG_KEYS.items():
            P.set_param(key, ('%g' % vals[k]))
        if examples is not None:
            rows = []
            for ex in list(examples)[:30]:
                try:
                    rows.append([max(0.0, min(1000.0, float(ex[0] or 0))), max(0.0, min(1000.0, float(ex[1] or 0)))])
                except (TypeError, ValueError, IndexError):
                    continue
            P.set_param(EXAMPLES_KEY, json.dumps(rows))
        return self.get_kpi_daily_cfg()

    # ------------------------------------------------------------------ dữ liệu
    @staticmethod
    def _kpi_line_scores(line):
        """(điểm xác nhận, điểm trừ lỗi) của một đầu mục: kết quả cấp cuối đã chốt, chưa có thì kết quả cấp đánh giá đầu tiên (CHT).
        Đầu mục có ghi lỗi bị trừ đúng bằng điểm đã xác nhận của chính nó (không vượt điểm chuẩn, không ảnh hưởng mục khác)."""
        result, detail = line._final_eval()
        if not result:
            result, detail = line.eval_result, line.error_detail
        if result == 'bad':  # Không đạt: trừ bằng điểm chuẩn của mục
            return 0.0, round(line.max_score or 0.0, 2)
        conf = round((line.max_score or 0.0) * EVAL_SCORE_RATE.get(result or '', 0.0), 2)
        minus = min(conf, line.max_score or 0.0) if count_errors(detail) else 0.0
        return conf, minus

    @api.model
    def _kpi_staff_target(self, month_key, name, code, store_ids):
        """Target Tháng NV: tổng Target NV (Phân bổ Target) của nhân viên ở các cửa hàng làm trong tháng."""
        norm = lambda v: (v or '').strip().casefold()
        total = 0.0
        for t in self.env['store.nvbh.target'].sudo().search([('month', '=', month_key), ('store_id', 'in', list(store_ids))]):
            line = (code and t.line_ids.filtered(lambda l: (l.employee_code or '').strip() == code)[:1]) \
                or t.line_ids.filtered(lambda l: norm(l.staff_name) == norm(name))[:1]
            if line:
                total += line.amount or (t.target or 0.0) * (line.pct or 0.0) / 100.0
        return round(total)

    @api.model
    def _kpi_revenue_by_day(self, start, end, name, code, store_ids):
        """Doanh thu thực tế theo ngày (Doanh thu đã lưu của nhân viên): khớp theo ID, không có ID thì theo họ tên."""
        rev_dom = [('work_date', '>=', start), ('work_date', '<', end), ('is_saved', '=', True)]
        if store_ids:
            rev_dom.append(('store_id', 'in', list(store_ids)))
        norm = lambda v: (v or '').strip().casefold()
        revenue = {}
        for r in self.env['store.nvbh.revenue'].sudo().search(rev_dom):
            rc = (r.employee_code or '').strip()
            if (code and rc == code) or ((not rc or not code) and norm(r.staff_name) == norm(name)):
                revenue[r.work_date] = revenue.get(r.work_date, 0.0) + (r.revenue or 0.0)
        return revenue

    @api.model
    def _kpi_month_totals(self, checks, start, end, days_in_month, name, code, store_ids, group_of=None, n_groups=0):
        """TỔNG LŨY KẾ của bảng Checklist NV (cùng quy tắc với _done_kpi) tính thẳng từ các phiếu của nhân viên trong tháng:
        ngày hợp lệ = ngày <= hôm nay có phiếu checklist (có việc). group_of(line) -> chỉ số nhóm để cộng Điểm CHT xác nhận theo nhóm."""
        cfg = self.get_kpi_daily_cfg()
        w_dt, w_cl = cfg['w_dt'] / 100.0, cfg['w_cl'] / 100.0
        today = fields.Date.context_today(self)
        target_month = self._kpi_staff_target(start.strftime('%Y-%m'), name, code, store_ids) if store_ids else 0
        target_day = round(target_month / days_in_month) if days_in_month else 0
        revenue = self._kpi_revenue_by_day(start, end, name, code, store_ids)
        groups = [0.0] * n_groups
        std = conf = minus = 0.0
        days = set()
        for c in checks:
            if c.work_date > today or not c.line_ids:
                continue
            days.add(c.work_date)
            for ln in c.line_ids:
                std += ln.max_score or 0.0
                a, b = self._kpi_line_scores(ln)
                conf += a
                minus += b
                if group_of:
                    gi = group_of(ln)
                    if gi is not None:
                        groups[gi] += a
        t_target = target_day * len(days)
        # Doanh thu thực tế: cộng MỌI ngày có doanh thu đã lưu trong tháng (<= hôm nay), kể cả ngày không có phiếu checklist
        # (khớp Doanh thu tháng / Theo dõi Target)
        t_rev = round(sum(round(v) for d, v in revenue.items() if d <= today))
        real = max(0.0, conf - minus)
        # % DT tính KPI = Doanh thu thực tế ÷ Target đến ngày hiện tại (Target ngày × số ngày có checklist)
        m_dt = (t_rev / t_target) if t_target > 0 else 0.0
        m_month = (t_rev / target_month) if target_month > 0 else 0.0
        m_cl = (real / std) if std > 0 else 0.0
        m_kpi = _round1(w_dt * min(100.0, m_dt * 100) + w_cl * min(100.0, m_cl * 100))
        return {
            'target_month': target_month, 'target': t_target, 'revenue': t_rev, 'dt_pct': m_dt, 'dt_month_pct': m_month,
            'missing': max(0, target_month - t_rev), 'std': round(std, 2), 'conf': round(conf, 2), 'minus': round(minus, 2),
            'real': round(real, 2), 'cl_pct': m_cl, 'kpi': m_kpi, 'rank': kpi_rank(m_kpi, cfg['ranks']), 'days': len(days),
            'kpi_dt': round(w_dt * min(100.0, m_dt * 100), 2), 'kpi_cl': round(w_cl * min(100.0, m_cl * 100), 2),
            'groups': [round(g, 2) for g in groups],
        }

    @api.model
    def _done_kpi(self, data, start, end, days_in_month, name, store_id=None):
        """Phần KPI (14 cột + TỔNG LŨY KẾ) cho kết quả get_done_monthly."""
        cfg = self.get_kpi_daily_cfg()
        w_dt, w_cl = cfg['w_dt'] / 100.0, cfg['w_cl'] / 100.0
        today = fields.Date.context_today(self)
        dom = [('work_date', '>=', start), ('work_date', '<', end), ('staff_name', '=ilike', name)]
        if store_id:
            dom.append(('store_id', '=', int(store_id)))
        sched = self.env['store.nvbh.schedule.line'].sudo().search(dom)
        ids = [r['id'] for r in data['rows'] if r.get('id')]
        checks = self.sudo().browse(ids)
        code = next((l.employee_code.strip() for l in sched if (l.employee_code or '').strip()), '')
        store_ids = set(sched.store_id.ids) | set(checks.store_id.ids) | ({int(store_id)} if store_id else set())
        target_month = self._kpi_staff_target(start.strftime('%Y-%m'), name, code, store_ids) if store_ids else 0
        target_day = round(target_month / days_in_month) if days_in_month else 0

        revenue = self._kpi_revenue_by_day(start, end, name, code, store_ids)

        # gom các dòng của get_done_monthly theo ngày (một ngày có thể nhiều phiếu)
        by_day = {}
        for r in data['rows']:
            by_day.setdefault(r['date'], []).append(r)
        chk = {c.id: c for c in checks}
        rows = []
        for i in range(days_in_month):
            day = start + timedelta(days=i)
            key = day.strftime('%d/%m/%Y')
            items = by_day.get(key) or []
            std = conf = minus = 0.0
            done = total = 0
            first_id = False
            for r in items:
                c = chk.get(r.get('id'))
                if not c:
                    continue
                first_id = first_id or c.id
                done += c.cnt_done
                total += c.cnt_total
                for ln in c.line_ids:
                    std += ln.max_score or 0.0
                    a, b = self._kpi_line_scores(ln)
                    conf += a
                    minus += b
            off = bool(items) and all(r['kind'] == 'off' for r in items)
            shifts = [r['shift'] for r in items if r['kind'] != 'off' and r.get('shift') and r['shift'] != '-']
            future = day > today
            # ngày hợp lệ: đã tới ngày và có phiếu checklist (có việc) -> tính vào dòng TỔNG, kể cả khi NV chưa có Target
            valid = not future and total > 0
            tg = target_day if valid else 0
            rev = round(revenue.get(day, 0.0))
            real = 0.0 if future else max(0.0, conf - minus)
            dt_pct = (rev / tg) if tg else None
            cl_pct = (real / std) if (valid and std) else None
            # KPI Doanh thu ngày = w_DT × MIN(100, % DT); KPI Checklist ngày = w_CL × MIN(100, % Checklist); Tổng KPI ngày = cộng 2 phần
            kpi_dt = round(w_dt * min(100.0, dt_pct * 100), 2) if dt_pct is not None else None
            kpi_cl = round(w_cl * min(100.0, cl_pct * 100), 2) if cl_pct is not None else None
            kpi = _round1(w_dt * min(100.0, dt_pct * 100) + w_cl * min(100.0, cl_pct * 100)) \
                if (dt_pct is not None and cl_pct is not None) else None
            rows.append({
                'date': key, 'ymd': day.strftime('%Y-%m-%d'), 'id': first_id, 'valid': valid,
                'kind': 'off' if off else ('future' if future else ('ok' if valid else 'nowork')),
                'shift': 'OFF' if off else (', '.join(dict.fromkeys(shifts)) or '-'),
                'target': tg, 'revenue': rev, 'dt_pct': dt_pct, 'missing': max(0, tg - rev) if tg else None,
                'done': done, 'total': total, 'std': round(std, 2), 'conf': round(conf, 2) if not future else 0.0,
                'minus': round(minus, 2) if not future else 0.0, 'real': round(real, 2), 'cl_pct': cl_pct,
                'kpi_dt': kpi_dt, 'kpi_cl': kpi_cl, 'kpi': kpi, 'rank': kpi_rank(kpi, cfg['ranks']),
            })

        valid = [r for r in rows if r['valid']]
        t_target = sum(r['target'] for r in valid)
        # Doanh thu: cộng mọi ngày <= hôm nay có doanh thu (kể cả ngày không có phiếu checklist), khớp Doanh thu tháng
        t_rev = sum(r['revenue'] for r in rows if r['kind'] != 'future')
        t_std = sum(r['std'] for r in valid)
        t_conf = sum(r['conf'] for r in valid)
        t_minus = sum(r['minus'] for r in valid)
        t_real = max(0.0, t_conf - t_minus)
        # % DT tính KPI = Doanh thu thực tế ÷ Target đến ngày hiện tại (Target ngày × số ngày có checklist)
        m_dt = (t_rev / t_target) if t_target > 0 else 0.0
        m_month = (t_rev / target_month) if target_month > 0 else 0.0
        m_cl = (t_real / t_std) if t_std > 0 else 0.0
        m_kpi = _round1(w_dt * min(100.0, m_dt * 100) + w_cl * min(100.0, m_cl * 100))
        last = max((r['date'] for r in valid), key=lambda d: d[6:] + d[3:5] + d[:2], default='')
        total = {
            'target': t_target, 'revenue': t_rev, 'dt_pct': m_dt, 'dt_month_pct': m_month, 'missing': max(0, target_month - t_rev),
            'std': round(t_std, 2), 'conf': round(t_conf, 2), 'minus': round(t_minus, 2), 'real': round(t_real, 2),
            'cl_pct': m_cl, 'kpi_dt': round(w_dt * min(100.0, m_dt * 100), 2), 'kpi_cl': round(w_cl * min(100.0, m_cl * 100), 2),
            'kpi': m_kpi, 'rank': kpi_rank(m_kpi, cfg['ranks']), 'days': len(valid), 'until': last[:5],
        }
        return {'cfg': cfg, 'target_month': target_month, 'target_day': target_day, 'code': code,
                'today': today.strftime('%d/%m/%Y'), 'rows': rows, 'total': total}

    # ------------------------------------------------------------------ Excel (có công thức như file mẫu)
    @api.model
    def export_done_kpi_xlsx(self, month=None, staff_names=None, store_id=None, only_work=True):
        """Bảng checklist Tổng (KPI 14 cột): mỗi nhân viên một sheet, các cột tính bằng công thức Excel."""
        import xlsxwriter
        self.env['store.perm.rule'].check_export()
        if not staff_names:
            raise UserError(_('Chưa chọn nhân viên nào để xuất.'))
        start, _end, _n = self._month_range(month)
        mlabel = start.strftime('%m/%Y')
        buf = io.BytesIO()
        book = xlsxwriter.Workbook(buf, {'in_memory': True})
        F = lambda **kw: book.add_format(dict({'font_name': 'Arial', 'font_size': 10, 'border': 1, 'border_color': '#cbd5e1',
                                               'valign': 'vcenter'}, **kw))
        f_title = F(bold=True, font_size=12, font_color='#ffffff', bg_color='#1e3a5f', align='center')
        f_lbl = F(bold=True, align='center', text_wrap=True, bg_color='#f1f5f9')
        f_wpct = F(bold=True, align='center', num_format='0%', bg_color='#fef9c3')
        f_money_c = F(bold=True, align='center', num_format='#,##0', bg_color='#ecfeff')
        f_num_c = F(bold=True, align='center', num_format='0', bg_color='#ecfeff')
        f_head = F(bold=True, font_color='#ffffff', bg_color='#1e3a5f', align='center', text_wrap=True)
        styles = {}

        def fmt(kind, base):
            key = (kind, base)
            if key not in styles:
                red = base.endswith('_red')  # Doanh thu thực tế / % Checklist /Ngày / KPI Ngày: số màu đỏ
                base_spec = base[:-4] if red else base
                extra = {'italic': True, 'font_color': '#94a3b8'} if kind in ('future', 'nowork', 'off') else {}
                if red:
                    extra.update(font_color='#f87171' if extra else '#dc2626', bold=not extra)
                if kind == 'ok' and base in ('date', 'shift'):
                    extra['bold'] = True
                spec = {'money': {'num_format': '#,##0', 'align': 'right'}, 'pct': {'num_format': '0.0%', 'align': 'right'},
                        'num': {'num_format': '#,##0.##', 'align': 'right'}, 'kpi': {'num_format': '0.0', 'align': 'right', 'bold': True, 'font_color': '#1d4ed8', 'bg_color': '#eff6ff'},
                        'rank': {'align': 'center', 'bold': True, 'font_size': 9},
                        'date': {'align': 'left'}, 'shift': {'align': 'center'}, 'txt': {'align': 'center'}}[base_spec]
                styles[key] = F(**dict(spec, **extra))
            return styles[key]

        f_tot = {b: F(bold=True, bg_color='#dbeafe', top=2, bottom=6, **s) for b, s in {
            'lbl': {'align': 'center'}, 'money': {'num_format': '#,##0', 'align': 'right'}, 'pct': {'num_format': '0.0%', 'align': 'right'},
            'num': {'num_format': '#,##0.##', 'align': 'right'}, 'kpi': {'num_format': '0.0', 'align': 'right', 'font_color': '#b91c1c'},
            'rank': {'align': 'center', 'font_color': '#b91c1c'}, 'txt': {'align': 'center'}}.items()}
        f_note_h = F(bold=True, bg_color='#e2e8f0', border=0)
        f_note_k = F(bold=True, bg_color='#f8fafc', border=0)
        f_note_v = F(bg_color='#f8fafc', border=0)
        used = set()
        for name in staff_names:
            data = self.get_done_monthly(month, name, store_id, with_kpi=True)
            k = data.get('kpi') or {}
            if not k:
                continue
            sheet = ''.join(ch for ch in name if ch not in '[]:*?/\\')[:28] or 'NV'
            n, base_sheet = 1, sheet
            while sheet.casefold() in used:
                n += 1
                sheet = '%s %d' % (base_sheet[:25], n)
            used.add(sheet.casefold())
            ws = book.add_worksheet(sheet)
            ws.set_landscape()
            ws.set_paper(9)
            ws.fit_to_pages(1, 0)
            ws.hide_gridlines(2)
            for col, w in enumerate([12, 8, 13, 13, 9, 13, 10, 10, 10, 11, 10, 11, 10, 10, 10, 12]):
                ws.set_column(col, col, w)
            ws.set_column(16, 16, 6, None, {'hidden': True})  # cột phụ: 1 = ngày tính vào dòng TỔNG (<= hôm nay, có checklist)
            store = data.get('store_name') or ''
            ws.set_row(0, 26)
            ws.merge_range(0, 0, 0, 15, 'BẢNG TÍNH KPI THÁNG - %s%s | THÁNG %s' % (
                name.upper(), (' (%s)' % store) if store else '', mlabel), f_title)
            cfg = k['cfg']
            ws.set_row(2, 34)
            ws.write(2, 0, 'Doanh thu', f_lbl)
            ws.write_number(2, 1, cfg['w_dt'] / 100.0, f_wpct)
            ws.write(2, 2, 'Checklist', f_lbl)
            ws.write_number(2, 3, cfg['w_cl'] / 100.0, f_wpct)
            ws.write(2, 4, 'Target Tháng NV:', f_lbl)
            ws.write_number(2, 5, k['target_month'], f_money_c)
            ws.write(2, 6, 'Target Ngày:', f_lbl)
            ws.write_formula(2, 7, '=ROUND(F3/%d,0)' % data['days_in_month'], f_money_c, k['target_day'])
            ws.write(2, 8, 'Điểm chuẩn 1 ngày:', f_lbl)
            ws.write_number(2, 9, cfg['day_std'], f_num_c)
            heads = ['Ngày', 'Mã ca', 'Target Ngày NV', 'Doanh thu thực tế', '% DT Ngày', 'Doanh thu còn thiếu', 'Tổng Việc Đã Làm',
                     'Điểm Chuẩn Ca', 'Điểm CHT Xác Nhận', 'Điểm Trừ / Điểm Lỗi', 'Điểm Thực Đạt', '% Checklist /Ngày', 'KPI Doanh thu\n(tối đa %g điểm)' % cfg['w_dt'], 'KPI Checklist\n(tối đa %g điểm)' % cfg['w_cl'], 'Tổng KPI\n(thang 100 điểm)', 'Xếp Loại']
            ws.set_row(4, 32)
            for col, h in enumerate(heads):
                ws.write(4, col, h, f_head)
            ws.freeze_panes(5, 0)
            # ngày OFF vẫn giữ nếu có doanh thu, để dòng TỔNG Doanh thu (=SUM) khớp
            rows = [r for r in k['rows'] if not (only_work and r['kind'] == 'off' and not r['revenue'])]
            r0 = 5
            for i, r in enumerate(rows):
                x = r0 + i + 1  # số dòng Excel (1-based)
                row = r0 + i
                kd = r['kind']
                ws.set_row(row, 20)
                ws.write(row, 0, r['date'], fmt(kd, 'date'))
                ws.write(row, 1, r['shift'], fmt(kd, 'shift'))
                if r['target']:
                    ws.write_formula(row, 2, '=$H$3', fmt(kd, 'money'), r['target'])
                else:
                    ws.write_number(row, 2, 0, fmt(kd, 'money'))
                ws.write_number(row, 3, r['revenue'], fmt(kd, 'money_red'))
                ws.write_formula(row, 4, '=IF(C{0}=0,"-",D{0}/C{0})'.format(x), fmt(kd, 'pct'), r['dt_pct'] if r['dt_pct'] is not None else '-')
                ws.write_formula(row, 5, '=IF(C{0}=0,"-",MAX(0,C{0}-D{0}))'.format(x), fmt(kd, 'money'), r['missing'] if r['missing'] is not None else '-')
                ws.write(row, 6, '%s/%s' % (r['done'], r['total']), fmt(kd, 'txt'))
                ws.write_number(row, 7, r['std'], fmt(kd, 'num'))
                ws.write_number(row, 8, r['conf'], fmt(kd, 'num'))
                ws.write_number(row, 9, r['minus'], fmt(kd, 'num'))
                if kd == 'future':
                    ws.write_number(row, 10, 0, fmt(kd, 'num'))
                else:
                    ws.write_formula(row, 10, '=MAX(0,I{0}-J{0})'.format(x), fmt(kd, 'num'), r['real'])
                ws.write_number(row, 16, 1 if r['valid'] else 0)
                ws.write_formula(row, 11, '=IF(OR(Q{0}=0,H{0}=0),"-",K{0}/H{0})'.format(x), fmt(kd, 'pct_red'), r['cl_pct'] if r['cl_pct'] is not None else '-')
                dash = lambda v: v if v is not None else '-'
                ws.write_formula(row, 12, '=IF(C{0}=0,"-",ROUND($B$3*MIN(100,E{0}*100),2))'.format(x), fmt(kd, 'num'), dash(r['kpi_dt']))
                ws.write_formula(row, 13, '=IF(L{0}="-","-",ROUND($D$3*MIN(100,L{0}*100),2))'.format(x), fmt(kd, 'num'), dash(r['kpi_cl']))
                ws.write_formula(row, 14, '=IF(OR(C{0}=0,H{0}=0,Q{0}=0),"-",ROUND($B$3*MIN(100,E{0}*100)+$D$3*MIN(100,L{0}*100),1))'.format(x),
                                 fmt(kd, 'kpi_red'), dash(r['kpi']))
                ws.write_formula(row, 15, '=IF(O{0}="-","-",%s)'.format(x) % rank_formula('O%d' % x, cfg['ranks']),
                                 fmt(kd, 'rank'), r['rank'])
            a, b = r0 + 1, r0 + max(len(rows), 1)
            tr = r0 + len(rows)
            y = tr + 1
            t = k['total']
            rng = lambda col: '%s%d:%s%d' % (col, a, col, b)
            ws.set_row(tr, 24)
            ws.write(tr, 0, 'TỔNG (<= %s)' % (t['until'] or k['today'][:5]), f_tot['lbl'])
            ws.write(tr, 1, '', f_tot['lbl'])
            ws.write_formula(tr, 2, '=SUMIF(%s,1,%s)' % (rng('Q'), rng('C')), f_tot['money'], t['target'])
            ws.write_formula(tr, 3, '=SUM(%s)' % rng('D'), f_tot['money'], t['revenue'])
            ws.write_formula(tr, 4, '=IF(C{0}>0,D{0}/C{0},0)'.format(y), f_tot['pct'], t['dt_pct'])
            ws.write_formula(tr, 5, '=MAX(0,$F$3-D%d)' % y, f_tot['money'], t['missing'])
            ws.write(tr, 6, '-', f_tot['txt'])
            ws.write_formula(tr, 7, '=SUMIF(%s,1,%s)' % (rng('Q'), rng('H')), f_tot['num'], t['std'])
            ws.write_formula(tr, 8, '=SUMIF(%s,1,%s)' % (rng('Q'), rng('I')), f_tot['num'], t['conf'])
            ws.write_formula(tr, 9, '=SUMIF(%s,1,%s)' % (rng('Q'), rng('J')), f_tot['num'], t['minus'])
            ws.write_formula(tr, 10, '=MAX(0,I{0}-J{0})'.format(y), f_tot['num'], t['real'])
            ws.write_formula(tr, 11, '=IF(H{0}>0,K{0}/H{0},0)'.format(y), f_tot['pct'], t['cl_pct'])
            ws.write_formula(tr, 12, '=ROUND($B$3*MIN(100,E{0}*100),2)'.format(y), f_tot['num'], t['kpi_dt'])
            ws.write_formula(tr, 13, '=ROUND($D$3*MIN(100,L{0}*100),2)'.format(y), f_tot['num'], t['kpi_cl'])
            ws.write_formula(tr, 14, '=ROUND($B$3*MIN(100,E{0}*100)+$D$3*MIN(100,L{0}*100),1)'.format(y), f_tot['kpi'], t['kpi'])
            ws.write_formula(tr, 15, '=' + rank_formula('O%d' % y, cfg['ranks']),
                             f_tot['rank'], t['rank'])
            nr = tr + 2
            ws.merge_range(nr, 0, nr, 15, 'CÔNG THỨC TỔNG CUỐI THÁNG:', f_note_h)
            for j, (lbl, txt) in enumerate(self._KPI_FORMULA_NOTES):
                ws.merge_range(nr + 1 + j, 0, nr + 1 + j, 2, lbl % y, f_note_k)
                ws.merge_range(nr + 1 + j, 3, nr + 1 + j, 15, txt % {'y': y}, f_note_v)
        if not used:
            raise UserError(_('Không có dữ liệu để xuất.'))
        book.close()
        import base64
        fname = 'Bang_KPI_%s_%s.xlsx' % ((staff_names[0] if len(staff_names) == 1 else '%d_NV' % len(staff_names)).replace(' ', '_'),
                                         start.strftime('%m-%Y'))
        return {'name': fname, 'data': base64.b64encode(buf.getvalue()).decode()}

    _KPI_FORMULA_NOTES = [
        ('1. Điểm thực đạt tháng (K%d):', 'Công thức: MAX(0, I%(y)s - J%(y)s) — Tổng điểm CHT xác nhận trừ Tổng điểm trừ lỗi '
                                          '(mỗi mục chỉ trừ trong phạm vi điểm chuẩn của mục đó).'),
        ('2. Tỷ lệ đạt Checklist tháng (L%d):', 'Công thức: K%(y)s / H%(y)s — Điểm thực đạt tháng chia Tổng điểm chuẩn của các đầu mục '
                                                'NV thực sự phụ trách trong tháng.'),
        ('2b. %% Doanh thu tháng (E%d):', 'Công thức: D%(y)s / C%(y)s — Doanh thu thực tế chia Target đến ngày hiện tại '
                                     '(Target ngày × số ngày có checklist), không chia Target cả tháng.'),
        ('3. Tổng KPI Tháng (O%d):', 'Công thức: (w_DT × Điểm Doanh thu) + (w_CL × Tỷ lệ đạt Checklist tháng %%) = '
                                     'ROUND($B$3*MIN(100, E%(y)s*100) + $D$3*MIN(100, L%(y)s*100), 1).'),
    ]
