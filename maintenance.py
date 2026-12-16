"""Baza hajmini nazorat qilish va eskirgan statistikani avtomatik tozalash.

Qoida:
- Haftada bir marta (yoki baza hajmi DB_WARN_MB ga yetganda) eskirgan daily_activity
  va vaqtinchalik user_states yozuvlari o'chiriladi, so'ng jadvallar ixchamlanadi (VACUUM FULL).
- Foydalanuvchilar, kanallar, sozlamalar va adminlar jadvallariga HECH QACHON tegilmaydi.
- Avto tozalash Admin Panel → Xotira bo'limida o'chirilishi mumkin; hajm ogohlantirishi esa doim ishlaydi.
"""
import threading
import time
from datetime import datetime, timedelta, timezone

import psycopg2

import config
import database as db
import utils

log = utils.log
MB = 1024 * 1024
WEEK = 7 * 86400
DAY = 86400
CHECK_EVERY = 1800  # soniya (30 daqiqa)
CLEAN_TABLES = ["daily_activity", "user_states"]  # VACUUM FULL faqat shu jadvallarda

_lock = threading.Lock()


def _vacuum(tables):
    # VACUUM tranzaksiya ichida ishlamaydi — alohida autocommit ulanish kerak
    conn = psycopg2.connect(config.DATABASE_URL, connect_timeout=15)
    try:
        conn.autocommit = True
        with conn.cursor() as cur:
            for table in tables:
                cur.execute(f"VACUUM FULL {table}")
    finally:
        conn.close()


def run_cleanup(reason):
    """Tozalashni bajaradi va hisobot qaytaradi. Bir vaqtda faqat bitta tozalash ishlaydi."""
    with _lock:
        before = db.db_size_bytes()
        keep = db.get_int("keep_days")
        deleted = db.cleanup_old_data(keep)
        db.set_setting("last_cleanup_at", str(int(time.time())))
        vacuum_ok = True
        try:
            _vacuum(CLEAN_TABLES)
        except Exception:  # noqa: BLE001
            vacuum_ok = False
            log.exception("VACUUM FULL xatosi")
        after = db.db_size_bytes()
    report = {"reason": reason, "before": before, "after": after, "keep": keep,
              "deleted": deleted, "vacuum_ok": vacuum_ok}
    log.info("Tozalash: %s", report)
    return report


def report_text(r):
    reasons = {"weekly": "haftalik avto tozalash", "threshold": f"hajm {config.DB_WARN_MB} MB ga yetdi",
               "manual": "admin tomonidan"}
    lines = [f"🧹 <b>Tozalash bajarildi</b> ({reasons.get(r['reason'], r['reason'])})", "",
             f"Hajm: <b>{r['before'] / MB:.1f} MB</b> → <b>{r['after'] / MB:.1f} MB</b>",
             f"Saqlash muddati: {r['keep']} kun (oldin {r['deleted']['cutoff']} dan eski)",
             f"O'chirildi: statistika {r['deleted']['daily_activity']} ta, "
             f"vaqtinchalik holat {r['deleted']['user_states']} ta",
             "" if r["vacuum_ok"] else "⚠️ Jadvallarni ixchamlashda xato bo'ldi (log'ga qarang).",
             "", "Foydalanuvchilar, kanallar va sozlamalarga tegilmadi ✅"]
    return "\n".join(l for l in lines if l is not None)


def _notify_admins(text):
    for admin_id in db.admin_ids():
        try:
            utils.send_message(admin_id, text)
        except Exception:  # noqa: BLE001
            log.exception("admin %s ga xabar yuborilmadi", admin_id)


def _tick():
    now_ts = int(time.time())
    size = db.db_size_bytes()
    warn = config.DB_WARN_MB * MB
    last_clean = int(db.get_setting("last_cleanup_at") or 0)
    last_alert = int(db.get_setting("last_alert_at") or 0)
    auto = db.get_setting("auto_cleanup") == "1"
    over = size >= warn

    if over and now_ts - last_alert >= DAY:
        db.set_setting("last_alert_at", str(now_ts))
        _notify_admins(f"⚠️ <b>Baza hajmi {size / MB:.0f} MB</b> ({config.DB_WARN_MB} MB chegarasidan oshdi, "
                       f"limit {config.DB_LIMIT_MB} MB).\n"
                       + ("Avto tozalash yoqilgan — tozalanmoqda." if auto
                          else "Avto tozalash o'chirilgan. Admin Panel → Xotira bo'limidan tozalang."))

    if not auto:
        return
    due_weekly = now_ts - last_clean >= WEEK
    due_threshold = over and now_ts - last_clean >= DAY
    if due_weekly or due_threshold:
        report = run_cleanup("threshold" if due_threshold and not due_weekly else "weekly")
        _notify_admins(report_text(report))


def loop():
    time.sleep(60)  # ilova to'liq ko'tarilishini kutish
    while True:
        try:
            _tick()
        except Exception:  # noqa: BLE001
            log.exception("maintenance xatosi")
        time.sleep(CHECK_EVERY)
