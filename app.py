"""BirBosBot — Flask + Gunicorn + Webhook + Telegram Mini App."""
import collections
import hmac
import logging
import os
import threading

from flask import Flask, abort, jsonify, make_response, render_template, request

import config
import database as db
import handlers_user
import keyboards as kb
import maintenance
import services
import utils
from utils import UserError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = utils.log

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = config.MAX_UPLOAD_MB * 1024 * 1024
os.makedirs(config.TEMP_DIR, exist_ok=True)
db.init_db()

_seen = collections.deque(maxlen=1000)
_seen_set = set()
_seen_lock = threading.Lock()


def _is_duplicate(update_id):
    if update_id is None:
        return False
    with _seen_lock:
        if update_id in _seen_set:
            return True
        if len(_seen) == _seen.maxlen:
            _seen_set.discard(_seen[0])
        _seen.append(update_id)
        _seen_set.add(update_id)
    return False


# ---------------------------------------------------------------- oddiy marshrutlar
@app.route("/")
def index():
    return jsonify({"ok": True, "service": config.BOT_NAME, "bot": config.BOT_HANDLE})


@app.route("/health")
def health():
    try:
        db.get_setting("maintenance_mode")
        return jsonify({"ok": True})
    except Exception:  # noqa: BLE001
        log.exception("health xato")
        return jsonify({"ok": False}), 500


@app.route("/webhook/<secret>", methods=["POST"])
def webhook(secret):
    if not hmac.compare_digest(secret, config.WEBHOOK_SECRET):
        abort(404)
    header = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not hmac.compare_digest(header, config.SECRET_TOKEN):
        abort(403)
    update = request.get_json(silent=True) or {}
    if _is_duplicate(update.get("update_id")):
        return "ok"
    try:
        handlers_user.handle_update(update)
    except Exception:  # noqa: BLE001
        log.exception("Update xatosi")
    return "ok"  # Telegram qayta yubormasligi uchun doim 200


# ---------------------------------------------------------------- Web App
def _build_meta():
    funcs = []
    for key, spec in config.FUNCS.items():
        funcs.append({
            "key": key, "title": spec["title"], "section": spec["section"], "kind": spec["kind"],
            "hint": kb.func_hint(key),
        })
    return {
        "sections": [{"key": k, "title": v} for k, v in config.SECTIONS.items()],
        "funcs": funcs,
        "maxQr": config.MAX_QR_LEN,
        "maxPdf": config.MAX_PDF_IMAGES,
    }


@app.route("/webapp")
def webapp():
    resp = make_response(render_template("webapp.html", meta=_build_meta(), handle=config.BOT_HANDLE))
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _auth():
    init_data = request.headers.get("X-Telegram-Init-Data") or request.form.get("initData") or ""
    user = utils.validate_init_data(init_data)
    if user:
        db.upsert_user(user["id"], user.get("first_name", ""), user.get("username"))
    return user


def _err(code, message, status=200):
    return jsonify({"ok": False, "code": code, "error": message}), status


@app.route("/api/webapp/stats", methods=["POST", "GET"])
def api_stats():
    user = _auth()
    if not user:
        return _err("auth", "Avtorizatsiya xatosi. Web Appni Telegram ichida oching.", 401)
    uid = user["id"]
    code = handlers_user.access_status(uid)
    row = db.get_user(uid)
    result = {
        "ok": True, "status": code,
        "name": user.get("first_name", ""),
        "actions": row["actions_total"] if row else 0,
        "today": db.user_actions_today(uid),
        "is_admin": db.is_admin(uid),
    }
    if code == "subscribe":
        result["channels"] = [{"title": ch["title"] or "Kanalga o'tish", "url": kb.channel_url(ch)}
                              for ch in db.list_channels() if kb.channel_url(ch)]
    if result["is_admin"]:  # umumiy statistika faqat tasdiqlangan admin uchun
        s = db.get_stats()
        result["global"] = {k: s[k] for k in ("total_users", "active_today", "new_today",
                                              "actions_today", "actions_total")}
    return jsonify(result)


def _save_uploads(spec, files, workdir):
    kind = spec["kind"]
    allowed = {"video": config.VIDEO_EXT, "voice": config.AUDIO_EXT, "audio": config.AUDIO_EXT,
               "image": config.IMAGE_EXT, "image_fmt": config.IMAGE_EXT, "images": config.IMAGE_EXT,
               "doc": config.DOC_EXT}[kind]
    if not files:
        raise UserError("Avval fayl tanlang.")
    if kind != "images" and len(files) > 1:
        files = files[:1]
    if len(files) > config.MAX_PDF_IMAGES:
        raise UserError(f"Maksimal {config.MAX_PDF_IMAGES} ta rasm.")
    limit_mb = db.get_int("limit_doc_mb") if kind == "doc" else db.get_int("max_file_mb")
    paths = []
    for idx, storage in enumerate(files):
        ext = os.path.splitext(storage.filename or "")[1].lower().lstrip(".")
        if ext not in allowed:
            raise UserError("Fayl turi mos kelmaydi: ." + (ext or "?"))
        path = os.path.join(workdir, f"in_{idx:02d}.{ext}")
        storage.save(path)
        if os.path.getsize(path) > limit_mb * 1024 * 1024:
            raise UserError(f"Fayl juda katta. Maksimal hajm: {limit_mb} MB.")
        paths.append(path)
    return paths


@app.route("/api/webapp/process", methods=["POST"])
def api_process():
    user = _auth()
    if not user:
        return _err("auth", "Avtorizatsiya xatosi. Web Appni Telegram ichida oching.", 401)
    uid = user["id"]
    key = request.form.get("func", "")
    spec = config.FUNCS.get(key)
    if not spec:
        return _err("bad", "Noma'lum funksiya.", 400)

    code = handlers_user.access_status(uid)
    if code == "banned":
        return _err("banned", "Siz bloklangansiz.")
    if code == "maintenance":
        return _err("maintenance", "Texnik ishlar olib borilmoqda. Keyinroq urinib ko'ring.")
    if code == "subscribe":
        handlers_user.send_sub_block(uid)
        return _err("subscribe", "Avval kanallarga obuna bo'ling. Botga obuna xabari yuborildi.")

    if not utils.tg("sendChatAction", {"chat_id": uid, "action": "typing"}).get("ok"):
        return _err("start", f"Avval {config.BOT_HANDLE} ga /start yuboring, so'ng qayta urinib ko'ring.")

    text = (request.form.get("text") or "").strip()
    fmt = (request.form.get("fmt") or "jpg").lower()
    kind = spec["kind"]
    if kind == "text" and (not text or len(text) > config.MAX_QR_LEN):
        return _err("bad", f"Matn 1–{config.MAX_QR_LEN} belgi bo'lishi kerak.")
    if kind == "ig" and not config.IG_URL_RE.search(text):
        return _err("bad", "Instagram havolasi topilmadi.")

    workdir = services.begin(uid)
    if not workdir:
        return _err("busy", "Oldingi so'rovingiz hali bajarilmoqda.")
    try:
        paths = [] if kind in ("text", "ig") else _save_uploads(spec, request.files.getlist("files"), workdir)
        services.queue_job(uid, uid, key, (lambda wd, p=paths: p), text, fmt, clear_state=False)
    except UserError as exc:
        services.abort(uid)
        return _err("bad", str(exc))
    except Exception:  # noqa: BLE001
        log.exception("Web App process xatosi")
        services.abort(uid)
        return _err("server", "Server xatosi. Keyinroq urinib ko'ring.", 500)
    return jsonify({"ok": True, "message": f"Qabul qilindi! Natija {config.BOT_HANDLE} chatiga yuboriladi."})


# ---------------------------------------------------------------- ishga tushirish
def _startup():
    if not config.BOT_TOKEN:
        log.warning("BOT_TOKEN sozlanmagan — bot ishga tushmadi")
        return
    log.info("setWebhook: %s", utils.set_webhook())
    base = [{"command": "start", "description": "Botni ishga tushirish"},
            {"command": "cancel", "description": "Bekor qilish"}]
    utils.tg("setMyCommands", {"commands": base})
    for admin_id in config.ADMIN_IDS:
        utils.tg("setMyCommands", {"commands": base + [{"command": "admin", "description": "Admin panel"}],
                                   "scope": {"type": "chat", "chat_id": admin_id}})
    if config.BASE_URL:
        utils.tg("setChatMenuButton", {"menu_button": {
            "type": "web_app", "text": "🌐 Web App", "web_app": {"url": config.BASE_URL + "/webapp"}}})


threading.Thread(target=_startup, daemon=True, name="startup").start()
threading.Thread(target=maintenance.loop, daemon=True, name="maintenance").start()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "10000")))
