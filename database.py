"""SQLite qatlami: foydalanuvchilar, statistika, kanallar, sozlamalar, holatlar."""
import json
import os
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone

import config

_local = threading.local()
_wlock = threading.RLock()
STATE_TTL = 6 * 3600


def _conn():
    conn = getattr(_local, "conn", None)
    if conn is None:
        os.makedirs(os.path.dirname(config.DB_PATH) or ".", exist_ok=True)
        conn = sqlite3.connect(config.DB_PATH, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        _local.conn = conn
    return conn


def now():
    return int(time.time())


def today():
    return (datetime.now(timezone.utc) + timedelta(hours=config.TZ_OFFSET_HOURS)).strftime("%Y-%m-%d")


def _write(sql, params=()):
    with _wlock:
        conn = _conn()
        cur = conn.execute(sql, params)
        conn.commit()
        return cur


def _all(sql, params=()):
    return _conn().execute(sql, params).fetchall()


def _one(sql, params=()):
    return _conn().execute(sql, params).fetchone()


def _scalar(sql, params=()):
    row = _one(sql, params)
    return (row[0] or 0) if row else 0


def init_db():
    with _wlock:
        conn = _conn()
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users(
                user_id INTEGER PRIMARY KEY, first_name TEXT, username TEXT,
                joined_at INTEGER, joined_day TEXT, last_active INTEGER,
                actions_total INTEGER DEFAULT 0, banned INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS daily_activity(
                day TEXT, user_id INTEGER, actions INTEGER DEFAULT 0, PRIMARY KEY(day, user_id));
            CREATE TABLE IF NOT EXISTS feature_stats(
                day TEXT, feature TEXT, count INTEGER DEFAULT 0, PRIMARY KEY(day, feature));
            CREATE TABLE IF NOT EXISTS channels(
                id INTEGER PRIMARY KEY AUTOINCREMENT, chat_ref TEXT UNIQUE, title TEXT,
                invite_link TEXT, kind TEXT NOT NULL CHECK(kind IN ('required','optional')));
            CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE IF NOT EXISTS admins(user_id INTEGER PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS user_states(
                user_id INTEGER PRIMARY KEY, state TEXT, data TEXT, updated_at INTEGER);
            """
        )
        for k, v in config.DEFAULT_SETTINGS.items():
            conn.execute("INSERT OR IGNORE INTO settings(key, value) VALUES(?, ?)", (k, v))
        conn.commit()


# ---------------------------------------------------------------- foydalanuvchilar
def upsert_user(user_id, first_name, username):
    """Foydalanuvchini yozadi/yangilaydi va bugungi faollikni belgilaydi. Yangi bo'lsa True."""
    ts, day = now(), today()
    with _wlock:
        conn = _conn()
        exists = conn.execute("SELECT 1 FROM users WHERE user_id=?", (user_id,)).fetchone()
        if exists:
            conn.execute(
                "UPDATE users SET first_name=?, username=?, last_active=? WHERE user_id=?",
                (first_name or "", username or "", ts, user_id),
            )
        else:
            conn.execute(
                "INSERT INTO users(user_id, first_name, username, joined_at, joined_day, last_active)"
                " VALUES(?,?,?,?,?,?)",
                (user_id, first_name or "", username or "", ts, day, ts),
            )
        conn.execute("INSERT OR IGNORE INTO daily_activity(day, user_id, actions) VALUES(?,?,0)", (day, user_id))
        conn.commit()
    return not exists


def get_user(user_id):
    return _one("SELECT * FROM users WHERE user_id=?", (user_id,))


def recent_users(limit=15):
    return _all("SELECT * FROM users ORDER BY last_active DESC LIMIT ?", (limit,))


def all_user_ids():
    return [r["user_id"] for r in _all("SELECT user_id FROM users WHERE banned=0")]


def is_banned(user_id):
    row = _one("SELECT banned FROM users WHERE user_id=?", (user_id,))
    return bool(row and row["banned"])


def set_banned(user_id, banned):
    with _wlock:
        conn = _conn()
        conn.execute(
            "INSERT OR IGNORE INTO users(user_id, first_name, username, joined_at, joined_day, last_active)"
            " VALUES(?,?,?,?,?,?)",
            (user_id, "", "", now(), today(), now()),
        )
        conn.execute("UPDATE users SET banned=? WHERE user_id=?", (1 if banned else 0, user_id))
        conn.commit()


def user_actions_today(user_id):
    return _scalar("SELECT actions FROM daily_activity WHERE day=? AND user_id=?", (today(), user_id))


# ---------------------------------------------------------------- adminlar
def is_admin(user_id):
    if user_id in config.ADMIN_IDS:
        return True
    return _one("SELECT 1 FROM admins WHERE user_id=?", (user_id,)) is not None


def add_admin(user_id):
    _write("INSERT OR IGNORE INTO admins(user_id) VALUES(?)", (user_id,))


def remove_admin(user_id):
    _write("DELETE FROM admins WHERE user_id=?", (user_id,))


# ---------------------------------------------------------------- statistika
def log_action(user_id, feature):
    day = today()
    with _wlock:
        conn = _conn()
        conn.execute("UPDATE users SET actions_total=actions_total+1, last_active=? WHERE user_id=?",
                     (now(), user_id))
        conn.execute("INSERT OR IGNORE INTO daily_activity(day, user_id, actions) VALUES(?,?,0)", (day, user_id))
        conn.execute("UPDATE daily_activity SET actions=actions+1 WHERE day=? AND user_id=?", (day, user_id))
        conn.execute("INSERT OR IGNORE INTO feature_stats(day, feature, count) VALUES(?,?,0)", (day, feature))
        conn.execute("UPDATE feature_stats SET count=count+1 WHERE day=? AND feature=?", (day, feature))
        conn.commit()


def get_stats():
    day = today()
    total_rows = _all("SELECT feature, SUM(count) AS c FROM feature_stats GROUP BY feature")
    today_rows = _all("SELECT feature, count AS c FROM feature_stats WHERE day=?", (day,))
    features_total = {r["feature"]: r["c"] or 0 for r in total_rows}
    features_today = {r["feature"]: r["c"] or 0 for r in today_rows}
    return {
        "total_users": _scalar("SELECT COUNT(*) FROM users"),
        "active_today": _scalar("SELECT COUNT(*) FROM daily_activity WHERE day=?", (day,)),
        "new_today": _scalar("SELECT COUNT(*) FROM users WHERE joined_day=?", (day,)),
        "banned": _scalar("SELECT COUNT(*) FROM users WHERE banned=1"),
        "actions_total": sum(features_total.values()),
        "actions_today": sum(features_today.values()),
        "features_total": features_total,
        "features_today": features_today,
    }


# ---------------------------------------------------------------- kanallar
def add_channel(chat_ref, title, invite_link, kind):
    _write(
        "INSERT INTO channels(chat_ref, title, invite_link, kind) VALUES(?,?,?,?)"
        " ON CONFLICT(chat_ref) DO UPDATE SET title=excluded.title,"
        " invite_link=excluded.invite_link, kind=excluded.kind",
        (str(chat_ref), title, invite_link, kind),
    )


def list_channels(kind=None):
    if kind:
        return _all("SELECT * FROM channels WHERE kind=? ORDER BY id", (kind,))
    return _all("SELECT * FROM channels ORDER BY id")


def get_channel(channel_id):
    return _one("SELECT * FROM channels WHERE id=?", (channel_id,))


def toggle_channel_kind(channel_id):
    _write(
        "UPDATE channels SET kind=CASE kind WHEN 'required' THEN 'optional' ELSE 'required' END WHERE id=?",
        (channel_id,),
    )


def delete_channel(channel_id):
    _write("DELETE FROM channels WHERE id=?", (channel_id,))


# ---------------------------------------------------------------- sozlamalar
def get_setting(key, default=None):
    row = _one("SELECT value FROM settings WHERE key=?", (key,))
    if row:
        return row["value"]
    return config.DEFAULT_SETTINGS.get(key, default)


def set_setting(key, value):
    _write(
        "INSERT INTO settings(key, value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, str(value)),
    )


def get_int(key):
    try:
        return int(get_setting(key))
    except (TypeError, ValueError):
        return int(config.DEFAULT_SETTINGS.get(key, 0))


# ---------------------------------------------------------------- holatlar (FSM)
def set_state(user_id, state, data=None):
    _write(
        "INSERT INTO user_states(user_id, state, data, updated_at) VALUES(?,?,?,?)"
        " ON CONFLICT(user_id) DO UPDATE SET state=excluded.state, data=excluded.data,"
        " updated_at=excluded.updated_at",
        (user_id, state, json.dumps(data or {}, ensure_ascii=False), now()),
    )


def get_state(user_id):
    row = _one("SELECT state, data, updated_at FROM user_states WHERE user_id=?", (user_id,))
    if not row or not row["state"] or now() - (row["updated_at"] or 0) > STATE_TTL:
        return None, {}
    try:
        return row["state"], json.loads(row["data"] or "{}")
    except ValueError:
        return row["state"], {}


def clear_state(user_id):
    _write("DELETE FROM user_states WHERE user_id=?", (user_id,))
