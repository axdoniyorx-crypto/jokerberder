"""Umumiy yordamchilar: Telegram API, initData tekshiruvi, ffprobe, subprocess."""
import hashlib
import hmac
import html
import json
import logging
import os
import re
import subprocess
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl

import requests

import config

log = logging.getLogger("birbosbot")
_session = requests.Session()

# user_id -> obuna tasdiqlangan vaqt (qayta-qayta tekshirmaslik uchun)
sub_cache = {}


class UserError(Exception):
    """Foydalanuvchiga ko'rsatiladigan xato."""


class ProcessingError(Exception):
    """Ichki ishlov berish xatosi (FFmpeg, yt-dlp...)."""


def esc(text):
    return html.escape(str(text if text is not None else ""), quote=False)


_bot_id = None


def bot_id():
    global _bot_id
    if _bot_id is None:
        _bot_id = (tg("getMe").get("result") or {}).get("id")
    return _bot_id


def invalidate_sub_cache():
    sub_cache.clear()


def fmt_ts(ts):
    if not ts:
        return "—"
    dt = datetime.fromtimestamp(ts, timezone.utc) + timedelta(hours=config.TZ_OFFSET_HOURS)
    return dt.strftime("%Y-%m-%d %H:%M")


def safe_name(name, default="file"):
    name = re.sub(r"[^\w.\-]+", "_", str(name or ""), flags=re.UNICODE).strip("._")
    return name[-80:] or default


def chat_id_value(ref):
    text = str(ref).strip()
    return int(text) if re.fullmatch(r"-?\d+", text) else text


# ---------------------------------------------------------------- Telegram API
def _norm(params):
    out = {}
    for key, val in (params or {}).items():
        if val is None:
            continue
        if isinstance(val, bool):
            out[key] = "true" if val else "false"
        elif isinstance(val, (dict, list)):
            out[key] = json.dumps(val, ensure_ascii=False)
        else:
            out[key] = val
    return out


def tg(method, params=None, files=None, timeout=30):
    url = f"{config.TG_API}/{method}"
    try:
        if files:
            resp = _session.post(url, data=_norm(params), files=files, timeout=timeout)
        else:
            body = {k: v for k, v in (params or {}).items() if v is not None}
            resp = _session.post(url, json=body, timeout=timeout)
        data = resp.json()
    except Exception as exc:  # noqa: BLE001
        log.warning("TG %s xato: %s", method, exc)
        return {"ok": False, "error_code": 0, "description": str(exc)}
    if not data.get("ok"):
        log.info("TG %s -> %s", method, data.get("description"))
    return data


def send_message(chat_id, text, reply_markup=None, parse_mode="HTML", **extra):
    params = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": parse_mode,
        "reply_markup": reply_markup,
        "link_preview_options": {"is_disabled": True},
    }
    params.update(extra)
    return tg("sendMessage", params)


def edit_message(chat_id, message_id, text, reply_markup=None, parse_mode="HTML"):
    return tg("editMessageText", {
        "chat_id": chat_id, "message_id": message_id, "text": text, "parse_mode": parse_mode,
        "reply_markup": reply_markup, "link_preview_options": {"is_disabled": True},
    })


def show(chat_id, message_id, text, reply_markup=None):
    """Xabarni tahrirlaydi, bo'lmasa yangisini yuboradi."""
    if message_id:
        resp = edit_message(chat_id, message_id, text, reply_markup)
        if resp.get("ok") or "not modified" in (resp.get("description") or ""):
            return resp
    return send_message(chat_id, text, reply_markup)


def delete_message(chat_id, message_id):
    if message_id:
        tg("deleteMessage", {"chat_id": chat_id, "message_id": message_id})


def answer_cb(cb_id, text="", alert=False):
    return tg("answerCallbackQuery", {
        "callback_query_id": cb_id, "text": text or None, "show_alert": bool(alert),
    })


def send_file(chat_id, method, field, path, params=None, timeout=300):
    data = {"chat_id": chat_id}
    data.update(params or {})
    with open(path, "rb") as fh:
        return tg(method, data, files={field: (os.path.basename(path), fh)}, timeout=timeout)


def download_file(file_id, dest_dir, name):
    info = tg("getFile", {"file_id": file_id})
    if not info.get("ok"):
        raise UserError("Faylni olib bo'lmadi. Hajmi 20 MB dan oshmaganini tekshiring.")
    file_path = info["result"]["file_path"]
    path = os.path.join(dest_dir, safe_name(name))
    try:
        with _session.get(f"{config.TG_FILE_API}/{file_path}", stream=True, timeout=120) as resp:
            if resp.status_code != 200:
                raise UserError("Faylni yuklab olishda xato yuz berdi.")
            with open(path, "wb") as fh:
                for chunk in resp.iter_content(1024 * 256):
                    fh.write(chunk)
    except requests.RequestException as exc:
        raise UserError("Faylni yuklab olishda tarmoq xatosi.") from exc
    return path


def set_webhook():
    if not (config.BOT_TOKEN and config.BASE_URL):
        return {"ok": False, "description": "BOT_TOKEN yoki BASE_URL sozlanmagan"}
    return tg("setWebhook", {
        "url": f"{config.BASE_URL}/webhook/{config.WEBHOOK_SECRET}",
        "secret_token": config.SECRET_TOKEN,
        "allowed_updates": ["message", "callback_query", "chat_member"],
        "max_connections": 20,
    })


# ---------------------------------------------------------------- Web App initData
def validate_init_data(init_data, max_age=86400):
    """Telegram initData imzosini tekshiradi. To'g'ri bo'lsa user dict, aks holda None."""
    if not init_data or not config.BOT_TOKEN:
        return None
    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True))
        got_hash = pairs.pop("hash", None)
        if not got_hash:
            return None
        check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
        secret = hmac.new(b"WebAppData", config.BOT_TOKEN.encode(), hashlib.sha256).digest()
        calc = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calc, got_hash):
            return None
        if time.time() - int(pairs.get("auth_date", "0")) > max_age:
            return None
        user = json.loads(pairs.get("user", "{}"))
        return user if user.get("id") else None
    except (ValueError, TypeError):
        return None


# ---------------------------------------------------------------- subprocess / ffprobe
def run_cmd(cmd, timeout=300):
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise UserError("Jarayon juda uzoq davom etdi. Kichikroq fayl yuboring.") from exc
    except FileNotFoundError as exc:
        raise ProcessingError(f"Dastur topilmadi: {cmd[0]}") from exc
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "")[-600:]
        log.warning("CMD xato (%s): %s", cmd[0], tail)
        raise ProcessingError(tail)
    return proc


def probe_duration(path):
    try:
        proc = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", path],
            capture_output=True, text=True, timeout=30)
        return float(proc.stdout.strip() or 0)
    except Exception:  # noqa: BLE001
        return 0.0


def has_audio(path):
    try:
        proc = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
             "stream=codec_type", "-of", "csv=p=0", path],
            capture_output=True, text=True, timeout=30)
        return "audio" in proc.stdout
    except Exception:  # noqa: BLE001
        return False
