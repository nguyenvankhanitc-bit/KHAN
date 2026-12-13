from datetime import datetime, timedelta


def migrate(cr, version):
    """Cron gửi Lịch ca hôm nay: đổi từ 06:00 sang 09:00 giờ Việt Nam (02:00 UTC). Cron noupdate nên cập nhật bằng SQL."""
    now = datetime.utcnow()
    nxt = now.replace(hour=2, minute=0, second=0, microsecond=0)
    if nxt <= now:
        nxt += timedelta(days=1)
    cr.execute("""
        UPDATE ir_cron SET nextcall = %s
         WHERE id IN (SELECT res_id FROM ir_model_data
                       WHERE module = 'store_checklist' AND name = 'cron_store_nvbh_today_shift')
    """, (nxt,))
