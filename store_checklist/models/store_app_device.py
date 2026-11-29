# -*- coding: utf-8 -*-
import hashlib
import secrets

from odoo import api, fields, models


def _hash(token):
    return hashlib.sha256((token or '').encode()).hexdigest()


class StoreAppDevice(models.Model):
    """Điện thoại đã cài App định vị (tự Check in / Check out ASM theo vùng cửa hàng).
    App nhận mã máy sau khi đăng nhập Odoo trong app; server chỉ lưu mã đã băm."""
    _name = 'store.app.device'
    _description = 'Thiết bị App định vị'
    _order = 'last_seen_at desc, id desc'

    user_id = fields.Many2one('res.users', string='Người dùng', required=True, index=True, ondelete='cascade')
    name = fields.Char('Thiết bị')
    token_hash = fields.Char('Mã máy (đã băm)', required=True, index=True, copy=False)
    active = fields.Boolean('Đang dùng', default=True)
    last_seen_at = fields.Datetime('Lần cuối gửi dữ liệu')
    last_event = fields.Char('Sự kiện cuối')

    @api.model
    def _issue_token(self, user, device_name=''):
        """Cấp mã máy mới cho user (mỗi user + tên thiết bị giữ 1 mã: cấp lại thì mã cũ hết hiệu lực)."""
        token = secrets.token_urlsafe(32)
        Dev = self.sudo()
        name = (device_name or '')[:100]
        Dev.search([('user_id', '=', user.id), ('name', '=', name)]).write({'active': False})
        Dev.create({'user_id': user.id, 'name': name, 'token_hash': _hash(token)})
        return token

    @api.model
    def _from_token(self, token):
        if not token or len(token) < 20:
            return self.browse()
        dev = self.sudo().search([('token_hash', '=', _hash(token)), ('active', '=', True)], limit=1)
        if dev and not dev.user_id.active:
            return self.browse()
        return dev
