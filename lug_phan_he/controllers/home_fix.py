# -*- coding: utf-8 -*-

from odoo.addons.web.controllers.home import Home
from odoo.addons.web.controllers.webmanifest import WebManifest as WebWebManifest
from odoo.http import request


APP_CENTER_URL = "/odoo/app-center?debug=1"


def _is_record_link(url):
    """Link mở đúng 1 bản ghi (vd. link trong email thông báo): giữ nguyên, không ép về App Center.
    /odoo/action-12/45, /odoo/hr.employee/7, /odoo/.../new, /web#id=45&model=..., /mail/view?..."""
    path, _sep, query = (url or "").partition("?")
    path = path.split("#", 1)[0].rstrip("/")
    last = path.rsplit("/", 1)[-1]
    if last.isdigit() or last == "new":
        return True
    frag = (url or "").partition("#")[2]
    return "id=" in query or "id=" in frag


def _force_app_center(url):
    """Sau khi đăng nhập: mọi trang trong giao diện Odoo (/odoo, /odoo/action-1075, /odoo/discuss, /web...)
    → luôn vào App Center. Trang ngoài giao diện Odoo (/mail/view, /my, /survey...) và link bản ghi: giữ nguyên."""
    path = (url or "/").partition("?")[0].partition("#")[0]
    if path.startswith("/odoo/") or path in ("", "/", "/web", "/odoo"):
        return not _is_record_link(url)
    return False


class PhanHeHome(Home):
    def _login_redirect(self, uid, redirect=None):
        url = super()._login_redirect(uid, redirect=redirect)
        # Đăng nhập xong luôn vào Trung tâm ứng dụng (App Center), kể cả khi phiên hết hạn ở một trang khác
        # (Odoo gửi kèm ?redirect=/odoo/action-...). Chỉ áp dụng khi đã đăng nhập đủ (không phải bước 2FA).
        if (request.session.uid and _force_app_center(url)
                and request.env.ref("lug_app_center.action_lug_app_center", raise_if_not_found=False)):
            return APP_CENTER_URL
        if not url or url in ("/odoo", "/web", "/"):
            return "/odoo?debug=1"
        return url


class PhanHeWebManifest(WebWebManifest):
    """Gỡ Service Worker đang cache trang /odoo trống (màn hình trắng)."""

    def _get_service_worker_content(self):
        return """
self.addEventListener("install", (event) => {
    self.skipWaiting();
});
self.addEventListener("activate", (event) => {
    event.waitUntil((async () => {
        const keys = await caches.keys();
        await Promise.all(keys.map((k) => caches.delete(k)));
        await self.registration.unregister();
        const clients = await self.clients.matchAll({ type: "window" });
        for (const client of clients) {
            client.navigate(client.url);
        }
    })());
});
"""
