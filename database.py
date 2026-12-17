"""PostgreSQL qatlami: foydalanuvchilar, statistika, kanallar, sozlamalar, holatlar."""
import json
import threading
import time
from datetime import datetime, timedelta, timezone

import psycopg2
import psycopg2.extras
from psycopg2 import pool as pgpool

import config
import utils

log = utils.log

STATE_TTL = 6 * 3600
_pool = None
_sem = None  # pool bo'sh bo'lguncha kutish uchun (psycopg2 pool o'zi kutmaydi, xato beradi)
_pool_lock = threading.Lock()

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS users(
        user_id BIGINT PRIMARY KEY, first_name TEXT DEFAULT '', username TEXT DEFAULT '',
        joined_at BIGINT, joined_day TEXT, last_active BIGINT,
        actions_total BIGINT DEFAULT 0, banned INTEGER DEFAULT 0)""",
    """CREATE TABLE IF NOT EXISTS daily_activity(
        day TEXT, user_id BIGINT, actions BIGINT DEFAULT 0, PRIMARY KEY(day, user_id))""",
    """CREATE TABLE IF NOT EXISTS feature_stats(
        day TEXT, feature TEXT, count BIGINT DEFAULT 0, PRIMARY KEY(day, feature))""",
    """CREATE TABLE IF NOT EXISTS channels(
        id SERIAL PRIMARY KEY, chat_ref TEXT UNIQUE, title TEXT, invite_link TEXT,
        kind TEXT NOT NULL CHECK (kind IN ('required','optional')))""",
    "CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT)",
    "CREATE TABLE IF NOT EXISTS admins(user_id BIGINT PRIMARY KEY)",
    """CREATE TABLE IF NOT EXISTS user_states(
        user_id BIGINT PRIMARY KEY, state TEXT, data TEXT, updated_at BIGINT)""",
    "CREATE INDEX IF NOT EXISTS idx_users_last_active ON users(last_active DESC)",
]
TABLES = ["users", "daily_activity", "feature_stats", "channels", "settings", "admins", "user_states"]
BACKUP_FORMAT = "birbosbot-backup"
BACKUP_VERSION = 1


# ---------------------------------------------------------------- ulanish
def _get_pool():
    global _pool, _sem
    if _pool is None:
        with _pool_lock:
            if _pool is None:
                if not config.DATABASE_URL:
                    raise RuntimeError(
                        "DATABASE_URL sozlanmagan. Render: birbosbot-db → Internal Database URL ni kiriting.")
                _pool = pgpool.ThreadedConnectionPool(
                    1, config.DB_POOL_SIZE, dsn=config.DATABASE_URL, connect_timeout=15,
                    keepalives=1, keepalives_idle=30, keepalives_interval=10, keepalives_count=5,
                    cursor_factory=psycopg2.extras.RealDictCursor)
                _sem = threading.BoundedSemaphore(config.DB_POOL_SIZE)
    return _pool


def _run(fn, retries=1):
    """fn(cursor) ni bitta tranzaksiyada bajaradi. Ulanish bo'sh bo'lguncha kutadi,
    uzilgan ulanishda bir marta qayta urinadi."""
    pool = _get_pool()
    for attempt in range(retries + 1):
        if not _sem.acquire(timeout=30):
            raise RuntimeError("DB ulanishlari band (navbat to'ldi)")
        conn = None
        broken = False
        try:
            conn = pool.getconn()
            with conn.cursor() as cur:
                result = fn(cur)
            conn.commit()
            return result
        except (psycopg2.OperationalError, psycopg2.InterfaceError):
            broken = True
            if attempt >= retries:
                raise
            log.warning("DB ulanishi uzildi, qayta urinilmoqda")
        except Exception:
            if conn is not None:
                try:
                    conn.rollback()
                except Exception:  # noqa: BLE001
                    broken = True
            raise
        finally:
            if conn is not None:
                pool.putconn(conn, close=broken or bool(conn.closed))
            _sem.release()


def _exec(sql, params=()):
    def fn(cur):
        cur.execute(sql, params)
        return cur.rowcount
    return _run(fn)


def _all(sql, params=()):
    def fn(cur):
        cur.execute(sql, params)
        return [dict(r) for r in cur.fetchall()]
    return _run(fn)


def _one(sql, params=()):
    def fn(cur):
        cur.execute(sql, params)
        row = cur.fetchone()
        return dict(row) if row else None
    return _run(fn)


def _scalar(sql, params=()):
    row = _one(sql, params)
    return int(next(iter(row.values())) or 0) if row else 0


def now():
    return int(time.time())


def today():
    return (datetime.now(timezone.utc) + timedelta(hours=config.TZ_OFFSET_HOURS)).strftime("%Y-%m-%d")


def init_db():
    def fn(cur):
        for stmt in SCHEMA:
            cur.execute(stmt)
        for key, value in config.DEFAULT_SETTINGS.items():
            cur.execute("INSERT INTO settings(key, value) VALUES(%s, %s) ON CONFLICT (key) DO NOTHING",
                        (key, value))
    _run(fn)


# ---------------------------------------------------------------- foydalanuvchilar
def upsert_user(user_id, first_name, username):
    """Foydalanuvchini yozadi/yangilaydi va bugungi faollikni belgilaydi. Yangi bo'lsa True."""
    ts, day = now(), today()

    def fn(cur):
        cur.execute(
            "INSERT INTO users(user_id, first_name, username, joined_at, joined_day, last_active)"
            " VALUES(%s,%s,%s,%s,%s,%s)"
            " ON CONFLICT (user_id) DO UPDATE SET first_name=EXCLUDED.first_name,"
            " username=EXCLUDED.username, last_active=EXCLUDED.last_active"
            " RETURNING (xmax = 0) AS inserted",
            (user_id, first_name or "", username or "", ts, day, ts))
        inserted = bool(cur.fetchone()["inserted"])
        cur.execute("INSERT INTO daily_activity(day, user_id, actions) VALUES(%s,%s,0)"
                    " ON CONFLICT (day, user_id) DO NOTHING", (day, user_id))
        return inserted
    return _run(fn)


def get_user(user_id):
    return _one("SELECT * FROM users WHERE user_id=%s", (user_id,))


def recent_users(limit=15):
    return _all("SELECT * FROM users ORDER BY last_active DESC NULLS LAST LIMIT %s", (limit,))


def all_user_ids():
    return [r["user_id"] for r in _all("SELECT user_id FROM users WHERE banned=0")]


def is_banned(user_id):
    row = _one("SELECT banned FROM users WHERE user_id=%s", (user_id,))
    return bool(row and row["banned"])


def set_banned(user_id, banned):
    def fn(cur):
        cur.execute(
            "INSERT INTO users(user_id, first_name, username, joined_at, joined_day, last_active)"
            " VALUES(%s,'','',%s,%s,%s) ON CONFLICT (user_id) DO NOTHING",
            (user_id, now(), today(), now()))
        cur.execute("UPDATE users SET banned=%s WHERE user_id=%s", (1 if banned else 0, user_id))
    _run(fn)


def user_actions_today(user_id):
    return _scalar("SELECT actions FROM daily_activity WHERE day=%s AND user_id=%s", (today(), user_id))


# ---------------------------------------------------------------- adminlar
def is_admin(user_id):
    if user_id in config.ADMIN_IDS:
        return True
    return _one("SELECT 1 AS x FROM admins WHERE user_id=%s", (user_id,)) is not None


def add_admin(user_id):
    _exec("INSERT INTO admins(user_id) VALUES(%s) ON CONFLICT (user_id) DO NOTHING", (user_id,))


def remove_admin(user_id):
    _exec("DELETE FROM admins WHERE user_id=%s", (user_id,))


# ---------------------------------------------------------------- statistika
def log_action(user_id, feature):
    day = today()

    def fn(cur):
        cur.execute("UPDATE users SET actions_total=actions_total+1, last_active=%s WHERE user_id=%s",
                    (now(), user_id))
        cur.execute("INSERT INTO daily_activity(day, user_id, actions) VALUES(%s,%s,1)"
                    " ON CONFLICT (day, user_id) DO UPDATE SET actions=daily_activity.actions+1", (day, user_id))
        cur.execute("INSERT INTO feature_stats(day, feature, count) VALUES(%s,%s,1)"
                    " ON CONFLICT (day, feature) DO UPDATE SET count=feature_stats.count+1", (day, feature))
    _run(fn)


def get_stats():
    day = today()
    total_rows = _all("SELECT feature, COALESCE(SUM(count),0)::bigint AS c FROM feature_stats GROUP BY feature")
    today_rows = _all("SELECT feature, count AS c FROM feature_stats WHERE day=%s", (day,))
    features_total = {r["feature"]: int(r["c"] or 0) for r in total_rows}
    features_today = {r["feature"]: int(r["c"] or 0) for r in today_rows}
    return {
        "total_users": _scalar("SELECT COUNT(*) FROM users"),
        "active_today": _scalar("SELECT COUNT(*) FROM daily_activity WHERE day=%s", (day,)),
        "new_today": _scalar("SELECT COUNT(*) FROM users WHERE joined_day=%s", (day,)),
        "banned": _scalar("SELECT COUNT(*) FROM users WHERE banned=1"),
        "actions_total": sum(features_total.values()),
        "actions_today": sum(features_today.values()),
        "features_total": features_total,
        "features_today": features_today,
    }


# ---------------------------------------------------------------- kanallar
def add_channel(chat_ref, title, invite_link, kind):
    _exec(
        "INSERT INTO channels(chat_ref, title, invite_link, kind) VALUES(%s,%s,%s,%s)"
        " ON CONFLICT (chat_ref) DO UPDATE SET title=EXCLUDED.title,"
        " invite_link=EXCLUDED.invite_link, kind=EXCLUDED.kind",
        (str(chat_ref), title, invite_link, kind))


def list_channels(kind=None):
    if kind:
        return _all("SELECT * FROM channels WHERE kind=%s ORDER BY id", (kind,))
    return _all("SELECT * FROM channels ORDER BY id")


def get_channel(channel_id):
    return _one("SELECT * FROM channels WHERE id=%s", (channel_id,))


def toggle_channel_kind(channel_id):
    _exec("UPDATE channels SET kind=CASE kind WHEN 'required' THEN 'optional' ELSE 'required' END WHERE id=%s",
          (channel_id,))


def delete_channel(channel_id):
    _exec("DELETE FROM channels WHERE id=%s", (channel_id,))


# ---------------------------------------------------------------- sozlamalar
def get_setting(key, default=None):
    row = _one("SELECT value FROM settings WHERE key=%s", (key,))
    if row:
        return row["value"]
    return config.DEFAULT_SETTINGS.get(key, default)


def set_setting(key, value):
    _exec("INSERT INTO settings(key, value) VALUES(%s,%s)"
          " ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value", (key, str(value)))


def get_int(key):
    try:
        return int(get_setting(key))
    except (TypeError, ValueError):
        return int(config.DEFAULT_SETTINGS.get(key, 0))


# ---------------------------------------------------------------- holatlar (FSM)
def set_state(user_id, state, data=None):
    _exec(
        "INSERT INTO user_states(user_id, state, data, updated_at) VALUES(%s,%s,%s,%s)"
        " ON CONFLICT (user_id) DO UPDATE SET state=EXCLUDED.state, data=EXCLUDED.data,"
        " updated_at=EXCLUDED.updated_at",
        (user_id, state, json.dumps(data or {}, ensure_ascii=False), now()))


def get_state(user_id):
    row = _one("SELECT state, data, updated_at FROM user_states WHERE user_id=%s", (user_id,))
    if not row or not row["state"] or now() - (row["updated_at"] or 0) > STATE_TTL:
        return None, {}
    try:
        return row["state"], json.loads(row["data"] or "{}")
    except ValueError:
        return row["state"], {}


def clear_state(user_id):
    _exec("DELETE FROM user_states WHERE user_id=%s", (user_id,))


# ---------------------------------------------------------------- eksport / tiklash
def export_snapshot():
    """Barcha jadvallarni bitta tranzaksiyada (izchil holatda) JSON-mos lug'at sifatida qaytaradi."""
    def fn(cur):
        tables = {}
        for table in TABLES:
            cur.execute(f"SELECT * FROM {table}")
            tables[table] = [dict(r) for r in cur.fetchall()]
        return {"format": BACKUP_FORMAT, "version": BACKUP_VERSION,
                "created_at": now(), "tables": tables}
    return _run(fn)


def import_snapshot(data):
    """Eksport qilingan nusxani tiklaydi: jadvallarni tozalab, qatorlarni qayta yozadi.
    Faqat CLI (restore.py) orqali ishlatiladi — bot ichidan emas, chunki bu ma'lumotni almashtiradi."""
    if data.get("format") != BACKUP_FORMAT:
        raise ValueError("Bu BirBosBot zaxira fayli emas")
    if int(data.get("version", 0)) > BACKUP_VERSION:
        raise ValueError("Zaxira yangiroq versiyada yaratilgan")
    init_db()

    def fn(cur):
        for table in TABLES:
            rows = data.get("tables", {}).get(table, [])
            cur.execute(f"DELETE FROM {table}")
            for row in rows:
                cols = list(row.keys())
                cur.execute(
                    f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})",
                    [row[c] for c in cols])
        # channels.id SERIAL: qo'lda kiritilgan id'lardan keyin ketma-ketlikni to'g'rilaymiz
        cur.execute("SELECT setval(pg_get_serial_sequence('channels','id'),"
                    " COALESCE((SELECT MAX(id) FROM channels), 1),"
                    " (SELECT MAX(id) FROM channels) IS NOT NULL)")
    _run(fn)


# ---------------------------------------------------------------- xotira / tozalash
def db_size_bytes():
    return _scalar("SELECT pg_database_size(current_database())")


def cleanup_old_data(keep_days):
    """Faqat eskirgan statistika va vaqtinchalik FSM holatlarini o'chiradi.
    users, channels, settings, admins, feature_stats jadvallariga tegilmaydi."""
    cutoff = (datetime.now(timezone.utc) + timedelta(hours=config.TZ_OFFSET_HOURS)
              - timedelta(days=keep_days)).strftime("%Y-%m-%d")
    stale = now() - STATE_TTL

    def fn(cur):
        cur.execute("DELETE FROM daily_activity WHERE day < %s", (cutoff,))
        da = cur.rowcount
        cur.execute("DELETE FROM user_states WHERE updated_at < %s", (stale,))
        us = cur.rowcount
        return {"daily_activity": da, "user_states": us, "cutoff": cutoff}
    return _run(fn)


def admin_ids():
    ids = set(config.ADMIN_IDS)
    ids.update(r["user_id"] for r in _all("SELECT user_id FROM admins"))
    return sorted(ids)
