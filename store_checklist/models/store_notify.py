"""Thông báo OdooBot (Discuss) cho Checklist Audit: mẫu giống tin "Công việc đã hoàn thành" của module giao việc."""
import logging
import re
from html import unescape

from markupsafe import Markup, escape

from odoo import fields

_logger = logging.getLogger(__name__)

SHELL_URL = '/odoo/action-store_checklist.action_store_shell'


def card(title, rows, label='Xem chi tiết', check_id=None):
    """Thẻ tin nhắn: tiêu đề đậm, các dòng "Nhãn: giá trị" và nút Xem chi tiết (dẫn tới ứng dụng Checklist Audit)."""
    url = '/store_checklist/open/%s' % int(check_id) if check_id else SHELL_URL  # có check_id: mở thẳng phiếu cần đánh giá (qua cookie, không phụ thuộc tham số URL)
    body = Markup('<b>%s</b><br/>') % title
    for key, value in rows:
        body += Markup('%s: <b>%s</b><br/>') % (key, value or '—')
    return body + Markup(
        '<a href="%s" target="_self" style="display:inline-block;margin-top:10px;padding:8px 18px;'
        'background-color:#714B67;cursor:pointer;color:#ffffff;border-radius:6px;text-decoration:none;'
        'font-weight:600;font-size:14px;line-height:1.2;">%s</a>') % (url, label)


ZALO_MAX = 1800  # Zalo giới hạn độ dài tin nhắn
ZALO_FOOTER = '\n— Checklist Audit'


def html_to_zalo_text(env, body):
    """Đổi thẻ tin Discuss (HTML) thành văn bản Zalo: tiêu đề + các dòng "Nhãn: giá trị" + đường dẫn mở trang (nút Xem chi tiết)."""
    html = str(body or '')
    link = re.search(r'href="([^"]+)"', html)
    html = re.sub(r'<a\b[^>]*>.*?</a>', '', html, flags=re.S)
    html = re.sub(r'</t[dh]>\s*<t[dh]\b[^>]*>', ' | ', html)
    html = re.sub(r'<br\s*/?>|</tr>|</p>|</div>', '\n', html)
    text = unescape(re.sub(r'<[^>]+>', '', html))
    lines = [ln.strip() for ln in text.splitlines()]
    text = re.sub(r'\n{3,}', '\n\n', '\n'.join(lines)).strip()
    if len(text) > ZALO_MAX:
        text = text[:ZALO_MAX].rsplit('\n', 1)[0] + '\n…'
    if link:
        base = (env['ir.config_parameter'].sudo().get_param('web.base.url') or '').rstrip('/')
        url = link.group(1)
        text += '\n🔗 ' + (url if url.startswith('http') else base + url)
    return '🔔 ' + text


def zalo_send(env, users, body):
    """Gửi cùng nội dung qua Zalo tới SĐT trong hồ sơ nhân viên của từng user (không có SĐT / lỗi gửi thì bỏ qua, không ảnh hưởng nghiệp vụ)."""
    Zalo = env.get('daily.task.zalo')
    if Zalo is None:
        return
    try:
        text = html_to_zalo_text(env, body)
        for user in users:
            if user.active and not user.share:
                Zalo.notify_user(user, text, ZALO_FOOTER)
    except Exception:
        _logger.exception('store_checklist: gửi Zalo thất bại')


def bot_send(env, users, body, zalo=True):
    """Gửi tin Discuss từ OdooBot tới từng user, đồng thời nhắn Zalo (zalo=False để tắt). Lỗi gửi không làm hỏng thao tác lưu."""
    if zalo:
        zalo_send(env, users, body)
    bot = env.ref('base.user_root', raise_if_not_found=False)
    if not bot or not bot.partner_id:
        return
    for user in users:
        if not user.active or user.share or not user.partner_id:
            continue
        try:
            with env.cr.savepoint():
                chat = env['discuss.channel'].sudo().with_user(user)._get_or_create_chat([bot.partner_id.id], pin=True)
                member = chat.sudo().channel_member_ids.filtered(lambda m: m.partner_id == user.partner_id)[:1]
                if member:
                    member.write({'unpin_dt': False, 'last_interest_dt': fields.Datetime.now()})
                chat.with_user(bot).sudo().message_post(
                    body=body, message_type='comment', subtype_xmlid='mail.mt_comment', author_id=bot.partner_id.id)
                chat.sudo()._broadcast(user.partner_id.ids)
        except Exception:
            _logger.exception('store_checklist: gửi thông báo OdooBot cho user %s thất bại', user.id)
