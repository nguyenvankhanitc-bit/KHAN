# -*- coding: utf-8 -*-
"""API cho App định vị (Expo): cấp mã máy, danh sách cửa hàng để đăng ký vùng, nhận sự kiện vào / ra vùng.
Sự kiện được gửi khi app chạy nền (không có phiên đăng nhập) -> xác thực bằng mã máy (header X-Device-Token)."""
import json
import logging

from odoo import SUPERUSER_ID, api, fields, http
from odoo.http import request
from odoo.modules.registry import Registry

from ..models.store_asm_work_report import DEFAULT_RADIUS_M, RADIUS_PARAM, _client_ip

_logger = logging.getLogger(__name__)


def _json(data, status=200):
    return request.make_response(json.dumps(data), headers=[('Content-Type', 'application/json')], status=status)


def _run_with_device(fn):
    """Mở đúng database (theo trường db trong body) và tìm thiết bị theo mã máy rồi gọi fn(env, device, body)."""
    try:
        body = json.loads(request.httprequest.get_data() or b'{}')
    except ValueError:
        return _json({'error': 'bad_json'}, 400)
    db = body.get('db') or request.db
    if not db or db not in http.db_filter([db]):
        return _json({'error': 'bad_db'}, 400)
    token = request.httprequest.headers.get('X-Device-Token') or ''
    try:
        registry = Registry(db)
    except Exception:
        return _json({'error': 'bad_db'}, 400)
    with registry.cursor() as cr:
        env = api.Environment(cr, SUPERUSER_ID, {})
        device = env['store.app.device']._from_token(token)
        if not device:
            return _json({'error': 'unauthorized'}, 401)
        return fn(env, device, body)


class StoreAppApi(http.Controller):

    @http.route('/store_checklist/app/token', type='jsonrpc', auth='user')
    def app_token(self, device_name=None, **kw):
        """App gọi từ trong giao diện Odoo (đã đăng nhập) để nhận mã máy."""
        user = request.env.user
        token = request.env['store.app.device'].sudo()._issue_token(user, device_name or '')
        return {'token': token, 'db': request.db, 'user_id': user.id, 'user_name': user.name}

    @http.route('/store_checklist/app/stores', type='http', auth='none', methods=['POST'], csrf=False)
    def app_stores(self, **kw):
        def fn(env, device, body):
            user = device.user_id
            stores = env['store.asm.work.report']._app_store_list(user)
            try:
                radius = int(env['ir.config_parameter'].get_param(RADIUS_PARAM) or DEFAULT_RADIUS_M)
            except (TypeError, ValueError):
                radius = DEFAULT_RADIUS_M
            device.write({'last_seen_at': fields.Datetime.now(), 'last_event': 'stores'})
            return _json({'user_name': user.name, 'radius': radius, 'stores': stores})
        return _run_with_device(fn)

    @http.route('/store_checklist/app/geofence', type='http', auth='none', methods=['POST'], csrf=False)
    def app_geofence(self, **kw):
        def fn(env, device, body):
            event = body.get('event')
            if event not in ('enter', 'exit'):
                return _json({'error': 'bad_event'}, 400)
            try:
                store = env['hr.store'].browse(int(body.get('store_id') or 0)).exists()
            except (TypeError, ValueError):
                store = env['hr.store']
            if not store:
                return _json({'error': 'bad_store'}, 400)
            user = device.user_id
            rid = env['store.asm.work.report'].with_context(tz=user.tz or 'Asia/Ho_Chi_Minh')._geofence_event(
                user, store, event, _client_ip(), body.get('lat'), body.get('lng'), body.get('accuracy'))
            device.write({'last_seen_at': fields.Datetime.now(),
                          'last_event': '%s %s' % (event, store.display_name or store.id)})
            _logger.info('App định vị: %s %s %s -> phiếu %s', user.login, event, store.display_name, rid)
            return _json({'ok': True, 'report_id': rid or False})
        return _run_with_device(fn)
