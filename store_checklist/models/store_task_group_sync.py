# -*- coding: utf-8 -*-
"""Nhóm công việc dùng chung giữa Danh sách công việc NVBH và Danh sách công việc CHT:
tạo / đổi tên / đổi thứ tự / xóa nhóm ở bên này thì bên kia làm theo; công việc bên trong mỗi nhóm vẫn riêng."""
import re

from odoo import api, fields, models

SYNC = 'task_group_sync'  # context: đang đồng bộ từ bên kia -> không đồng bộ ngược lại


def _base(name):
    """Tên bỏ số thứ tự đầu (01. / I.), không phân biệt hoa/thường và dấu gạch — để khớp nhóm hai bên."""
    name = re.sub(r'^\s*(\d+|[IVXLC]+)\s*[.)\-:]\s*', '', name or '')
    return ' '.join(name.replace('–', '-').replace('—', '-').split()).casefold()


def _upper(vals):
    """Tên nhóm công việc luôn viết CHỮ IN HOA (giữ số thứ tự đầu)."""
    if vals.get('name'):
        vals['name'] = ' '.join(vals['name'].split()).upper()
    return vals


class StoreNvbhTaskGroupSync(models.Model):
    _inherit = 'store.nvbh.task.group'

    cht_group_id = fields.Many2one('store.cht.task.group', string='Nhóm CHT tương ứng', ondelete='set null',
                                   index=True, copy=False)

    def _cht_find(self, name):
        Cht = self.env['store.cht.task.group'].sudo().with_context(active_test=False)
        base = _base(name)
        linked = self.sudo().with_context(active_test=False).search([('cht_group_id', '!=', False)]).cht_group_id
        for g in Cht.search([('id', 'not in', linked.ids)], order='active desc, sequence, id'):
            if _base(g.name) == base:
                return g
        return Cht.browse()

    def _sync_to_cht(self):
        """Nhóm NVBH chưa có nhóm CHT tương ứng: khớp theo tên, chưa có thì tạo nhóm CHT cùng tên / thứ tự."""
        Cht = self.env['store.cht.task.group'].sudo().with_context(**{SYNC: True})
        for g in self.sudo():
            if g.cht_group_id or not g.name:
                continue
            cg = self._cht_find(g.name)
            if cg:
                if not cg.active and g.active:
                    cg.with_context(**{SYNC: True}).active = True
            else:
                cg = Cht.create({'name': g.name, 'sequence': g.sequence})
            g.with_context(**{SYNC: True}).cht_group_id = cg

    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [_upper(dict(v)) for v in vals_list]
        recs = super().create(vals_list)
        if not self.env.context.get(SYNC):
            recs._sync_to_cht()
        return recs

    def write(self, vals):
        if vals.get('name'):
            vals = _upper(dict(vals))
        res = super().write(vals)
        if not self.env.context.get(SYNC) and ({'name', 'sequence', 'active'} & set(vals)):
            Task = self.env['store.cht.task'].sudo().with_context(active_test=False)
            for g in self.sudo().with_context(active_test=False).filtered('cht_group_id'):
                cg = g.cht_group_id.with_context(**{SYNC: True}, active_test=False)
                upd = {}
                # ẩn nhóm (hết công việc) -> bên kia chỉ ẩn khi cũng không còn công việc; hiện lại -> hiện cả hai
                if 'active' in vals and cg.active != g.active and (g.active or not Task.search_count([('group_id', '=', cg.id)])):
                    upd['active'] = g.active
                if 'name' in vals and cg.name != g.name:
                    upd['name'] = g.name
                if cg.sequence != g.sequence:
                    upd['sequence'] = g.sequence
                if upd:
                    cg.write(upd)
        return res

    def unlink(self):
        partners = self.sudo().cht_group_id
        res = super().unlink()
        if not self.env.context.get(SYNC):
            Task = self.env['store.cht.task'].sudo().with_context(active_test=False)
            for cg in partners.exists():
                if not Task.search_count([('group_id', '=', cg.id)]):
                    cg.with_context(**{SYNC: True}).unlink()
            self.env['store.nvbh.task.group']._renumber_all()  # xóa nhóm -> đánh số lại 01, 02... liên tục
        return res

    @api.model
    def _sync_cht_groups_once(self):
        """Chạy một lần: ghép các nhóm hiện có hai bên theo tên (bỏ số đầu); nhóm đang dùng mà bên kia chưa có thì tạo thêm.
        Không đổi tên nhóm đã có (để không đổi Nhóm trên các phiếu đã đánh giá)."""
        key = 'store_checklist.nvbh_cht_group_sync.v2'
        params = self.env['ir.config_parameter'].sudo()
        if params.get_param(key):
            return
        Nv = self.sudo().with_context(active_test=False)
        Cht = self.env['store.cht.task.group'].sudo().with_context(active_test=False)
        # 1. ghép theo tên
        for g in Nv.search([('cht_group_id', '=', False)], order='active desc, sequence, id'):
            cg = g._cht_find(g.name)
            if cg:
                g.with_context(**{SYNC: True}).cht_group_id = cg
        # 1b. cặp đã ghép mà một bên đang ẩn: cả hai đều không có công việc -> ẩn cả hai, ngược lại -> hiện cả hai
        NvTask = self.env['store.nvbh.task'].sudo().with_context(active_test=False)
        ChtTask = self.env['store.cht.task'].sudo().with_context(active_test=False)
        for g in Nv.search([('cht_group_id', '!=', False)]):
            cg = g.cht_group_id
            if g.active != cg.active:
                used = NvTask.search_count([('group_id', '=', g.id)]) or ChtTask.search_count([('group_id', '=', cg.id)])
                g.with_context(**{SYNC: True}).active = bool(used)
                cg.with_context(**{SYNC: True}).active = bool(used)
        # 2. nhóm NVBH đang dùng chưa có bên CHT -> tạo
        Nv.search([('active', '=', True), ('cht_group_id', '=', False)])._sync_to_cht()
        # 3. nhóm CHT đang dùng chưa có bên NVBH -> tạo
        linked = Nv.search([('cht_group_id', '!=', False)]).cht_group_id
        for cg in Cht.search([('active', '=', True), ('id', 'not in', linked.ids)]):
            cg._sync_to_nvbh()
        params.set_param(key, '1')


class StoreNvbhTaskGroupRenumber(models.Model):
    _inherit = 'store.nvbh.task.group'

    @api.model
    def _renumber_groups_once(self):
        """Chạy một lần: nhóm đang dùng (hai bên NVBH / CHT) viết CHỮ IN HOA và đánh số lại 01, 02, 03...
        theo thứ tự hiện tại (số đầu tên cũ, rồi Thứ tự); tên hai bên giống hệt nhau."""
        key = 'store_checklist.nvbh_cht_group_renumber.v3'  # v3: lấp số còn trống sau các lần xóa nhóm trước v393
        params = self.env['ir.config_parameter'].sudo()
        if params.get_param(key):
            return
        self._sync_cht_groups_once()
        self._renumber_all()
        params.set_param(key, '1')

    @api.model
    def _renumber_all(self):
        """Đánh số lại 01, 02, 03... liên tục cho mọi nhóm đang dùng (hai bên NVBH / CHT, tên giống hệt nhau, CHỮ IN HOA).
        Gọi khi nâng cấp (một lần) và mỗi khi xóa nhóm công việc."""
        Nv = self.sudo().with_context(active_test=False)
        Cht = self.env['store.cht.task.group'].sudo().with_context(active_test=False)
        NvT = self.env['store.nvbh.task'].sudo().with_context(active_test=False)
        ChT = self.env['store.cht.task'].sudo().with_context(active_test=False)
        nv_used = lambda g: bool(g) and (g.active or bool(NvT.search_count([('group_id', '=', g.id)])))  # noqa: E731
        ch_used = lambda c: bool(c) and (c.active or bool(ChT.search_count([('group_id', '=', c.id)])))  # noqa: E731
        # nhóm đang dùng (đang hiện hoặc còn công việc) mà bên kia chưa có -> ghép / tạo bên kia
        Nv.search([('cht_group_id', '=', False)]).filtered(nv_used)._sync_to_cht()
        linked = Nv.search([('cht_group_id', '!=', False)]).cht_group_id
        Cht.search([('id', 'not in', linked.ids)]).filtered(ch_used)._sync_to_nvbh()
        items = [(g, g.cht_group_id) for g in Nv.search([]) if nv_used(g) or ch_used(g.cht_group_id)]
        linked = Nv.search([('cht_group_id', '!=', False)]).cht_group_id
        items += [(Nv.browse(), c) for c in Cht.search([('id', 'not in', linked.ids)]) if ch_used(c)]
        # nhóm còn công việc mà đang bị ẩn -> hiện lại cả hai bên
        for g, c in items:
            for rec in (g, c):
                if rec and not rec.active:
                    rec.with_context(**{SYNC: True}).active = True

        def order(it):
            rec = it[0] or it[1]
            num = self._lead_number(rec.name)
            return (num if num is not None else 999, rec.sequence, rec.id)

        items.sort(key=order)
        # tên tạm để không vướng kiểm tra trùng tên khi đổi chéo
        for i, (g, c) in enumerate(items, 1):
            base = re.sub(r'^\s*(\d+|[IVXLC]+)\s*[.)\-:]\s*', '', (g or c).name or '')
            name = '%02d. %s' % (i, ' '.join(base.split()).upper())
            for rec in (g, c):
                if rec and (rec.name != name or rec.sequence != i * 10):
                    rec.with_context(**{SYNC: True}, active_test=True).write({'name': name, 'sequence': i * 10})


class StoreChtTaskGroupSync(models.Model):
    _inherit = 'store.cht.task.group'

    def _is_cht(self):
        return self._name == 'store.cht.task.group'  # lớp ASM kế thừa: không đồng bộ

    def _nvbh_partner(self):
        return self.env['store.nvbh.task.group'].sudo().with_context(active_test=False).search(
            [('cht_group_id', 'in', self.ids)])

    def _sync_to_nvbh(self):
        Nv = self.env['store.nvbh.task.group'].sudo().with_context(active_test=False)
        for cg in self.sudo():
            if not cg.name or Nv.search_count([('cht_group_id', '=', cg.id)]):
                continue
            base = _base(cg.name)
            g = next((x for x in Nv.search([('cht_group_id', '=', False)], order='active desc, sequence, id')
                      if _base(x.name) == base), None)
            if g:
                vals = {'cht_group_id': cg.id}
                if cg.active and not g.active:
                    vals['active'] = True
                g.with_context(**{SYNC: True}).write(vals)
            else:
                Nv.with_context(**{SYNC: True}, no_auto_number=True).create(
                    {'name': cg.name, 'sequence': cg.sequence, 'cht_group_id': cg.id})

    @api.model_create_multi
    def create(self, vals_list):
        if self._is_cht() and not self.env.context.get(SYNC) and not self.env.context.get('no_auto_number'):
            # tạo tay ở Danh sách công việc CHT: chống trùng + tự đánh số như bên NVBH (dùng chung một dãy số)
            Nv = self.env['store.nvbh.task.group']
            for vals in vals_list:
                name = ' '.join((vals.get('name') or '').split())
                if not name:
                    continue
                for g in self.sudo().search([]):
                    if _base(g.name) == _base(name):
                        from odoo.exceptions import UserError
                        raise UserError('Nhóm công việc "%s" đã có rồi — không tạo trùng.' % g.name)
                if not Nv._has_prefix(name):
                    nums = [n for n in (Nv._lead_number(g.name) for g in self.sudo().search([])) if n is not None]
                    name = '%02d. %s' % (max(Nv._next_number(), (max(nums) + 1) if nums else 1), name)
                vals['name'] = name
                num = Nv._lead_number(name)
                if num is not None and vals.get('sequence') in (None, False, 0, 10):
                    vals['sequence'] = num * 10
        if self._is_cht():
            vals_list = [_upper(dict(v)) for v in vals_list]
        recs = super().create(vals_list)
        if self._is_cht() and not self.env.context.get(SYNC):
            recs._sync_to_nvbh()
        return recs

    def write(self, vals):
        if self._is_cht() and vals.get('name'):
            vals = _upper(dict(vals))
        res = super().write(vals)
        if self._is_cht() and not self.env.context.get(SYNC) and ({'name', 'sequence', 'active'} & set(vals)):
            Task = self.env['store.nvbh.task'].sudo().with_context(active_test=False)
            for cg in self.sudo().with_context(active_test=False):
                for g in cg._nvbh_partner():
                    upd = {}
                    if 'active' in vals and g.active != cg.active and (cg.active or not Task.search_count([('group_id', '=', g.id)])):
                        upd['active'] = cg.active
                    if 'name' in vals and g.name != cg.name:
                        upd['name'] = cg.name
                    if g.sequence != cg.sequence:
                        upd['sequence'] = cg.sequence
                    if upd:
                        g.with_context(**{SYNC: True}).write(upd)
        return res

    def unlink(self):
        partners = self._nvbh_partner() if self._is_cht() else self.env['store.nvbh.task.group']
        res = super().unlink()
        if partners and not self.env.context.get(SYNC):
            Task = self.env['store.nvbh.task'].sudo().with_context(active_test=False)
            for g in partners.exists():
                if not Task.search_count([('group_id', '=', g.id)]):
                    g.with_context(**{SYNC: True}).unlink()
        if self._is_cht() and not self.env.context.get(SYNC):
            self.env['store.nvbh.task.group']._renumber_all()  # xóa nhóm -> đánh số lại 01, 02... liên tục
        return res

    @api.model
    def _find_or_create(self, text):
        # nhập Excel: giữ nguyên tên trong file (không tự đánh số)
        return super(StoreChtTaskGroupSync, self.with_context(no_auto_number=True))._find_or_create(text)
