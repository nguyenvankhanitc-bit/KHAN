# -*- coding: utf-8 -*-
"""Sửa lỗi "An error occurred while loading javascript modules" do module ctkm_core (CTKM) gây ra.

Odoo 19 đã chuyển các file Pivot (@web/views/pivot/...) sang gói lazy `web.assets_backend_lazy`,
nhưng ctkm_core vẫn khai báo `pivot_notify_detail_patch.js` trong `web.assets_backend`
→ file patch không tìm thấy `@web/views/pivot/pivot_renderer` và cả trang báo lỗi.

Không sửa được manifest của ctkm_core (không nằm trong repo này), nên dùng bản ghi ir.asset trong DB:
gỡ file patch khỏi `web.assets_backend` và thêm vào `web.assets_backend_lazy` (nạp cùng lúc với Pivot).
Chỉ tạo / bật khi ctkm_core đang được cài; không có ctkm_core thì tắt (tránh đường dẫn tới module không có).
"""
from odoo import api, models

CTKM_PIVOT_PATCH = 'ctkm_core/static/src/js/pivot_notify_detail_patch.js'
FIX_NAME = 'store_checklist: chuyển pivot_notify_detail_patch (CTKM) sang gói lazy Odoo 19'
# lớn hơn DEFAULT_SEQUENCE (16) → xử lý SAU phần khai báo trong manifest của ctkm_core
FIX_SEQUENCE = 99


class IrAsset(models.Model):
    _inherit = 'ir.asset'

    @api.model
    def _store_fix_ctkm_pivot_patch(self):
        Asset = self.sudo().with_context(active_test=False)
        mod = self.env['ir.module.module'].sudo().search([('name', '=', 'ctkm_core')], limit=1)
        enabled = bool(mod) and mod.state == 'installed'
        wanted = [
            {'bundle': 'web.assets_backend', 'directive': 'remove'},
            {'bundle': 'web.assets_backend_lazy', 'directive': 'append'},
        ]
        for w in wanted:
            rec = Asset.search([('name', '=', FIX_NAME), ('bundle', '=', w['bundle']),
                                ('path', '=', CTKM_PIVOT_PATCH)], limit=1)
            if rec:
                vals = {}
                if rec.active != enabled:
                    vals['active'] = enabled
                if rec.directive != w['directive']:
                    vals['directive'] = w['directive']
                if rec.sequence != FIX_SEQUENCE:
                    vals['sequence'] = FIX_SEQUENCE
                if vals:
                    rec.write(vals)
            elif enabled:
                Asset.create(dict(w, name=FIX_NAME, path=CTKM_PIVOT_PATCH, sequence=FIX_SEQUENCE, active=True))
        return True
