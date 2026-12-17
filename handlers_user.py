"""Foydalanuvchi handlerlari: /start, menyu, obuna bloki va Button-First FSM."""
import os
import re
import threading
import time

import config
import database as db
import handlers_admin
import keyboards as kb
import services
import utils
from utils import esc

log = utils.log
_user_locks = {}
_user_locks_guard = threading.Lock()


def _user_lock(user_id):
    with _user_locks_guard:
        return _user_locks.setdefault(user_id, threading.Lock())


# ---------------------------------------------------------------- ruxsat va obuna
def _get_member(ch, user_id):
    """getChatMember: vaqtinchalik xatoda bir marta qayta urinadi."""
    params = {"chat_id": utils.chat_id_value(ch["chat_ref"]), "user_id": user_id}
    resp = utils.tg("getChatMember", params, timeout=10)
    if not resp.get("ok"):
        time.sleep(0.5)
        resp = utils.tg("getChatMember", params, timeout=10)
    return resp


def is_subscribed(user_id, force=False):
    """Faqat `required` kanallar tekshiriladi. Har safar Telegramdan JONLI tekshiriladi (keshsiz):
    foydalanuvchi kanaldan chiqsa, keyingi harakatidayoq obuna so'raladi. `force` — eski imzo uchun."""
    if db.get_setting("force_sub_enabled") != "1":
        return True
    required = db.list_channels("required")
    if not required:
        return True
    for ch in required:
        resp = _get_member(ch, user_id)
        if resp.get("ok"):
            result = resp["result"]
            status = result.get("status")
            member = status in ("creator", "administrator", "member") or (
                status == "restricted" and result.get("is_member"))
            if not member:
                return False
        else:
            log.warning("getChatMember xato (%s): %s", ch["chat_ref"], resp.get("description"))
            if not config.SUB_FAIL_OPEN:
                return False
    return True


def access_status(user_id):
    """'ok' | 'banned' | 'maintenance' | 'subscribe' (bot va Web App uchun umumiy)."""
    if db.is_admin(user_id):
        return "ok"
    if db.is_banned(user_id):
        return "banned"
    if db.get_setting("maintenance_mode") == "1":
        return "maintenance"
    if not is_subscribed(user_id):
        return "subscribe"
    return "ok"


def send_sub_block(chat_id, message_id=None, warn=False, left=False):
    channels = db.list_channels()  # required + optional — BIR XIL ro'yxat, farqlanmaydi
    text = ("📢 <b>Botdan foydalanish uchun quyidagi kanallarga obuna bo'ling</b>, "
            "so'ng «✅ Obunani tekshirish» tugmasini bosing.")
    if left:
        text = ("⚠️ <b>Siz majburiy kanaldan chiqib ketdingiz.</b>\n\n"
                "Botdan foydalanishni davom ettirish uchun quyidagi kanallarga qayta obuna bo'ling, "
                "so'ng «✅ Obunani tekshirish» tugmasini bosing.")
    if warn:
        text += "\n\n⚠️ Hali barcha kanallarga obuna bo'lmadingiz."
    utils.show(chat_id, message_id, text, kb.sub_kb(channels))


def _blocked_message(chat_id, code):
    if code == "banned":
        utils.send_message(chat_id, "🚫 Siz bloklangansiz. Botdan foydalana olmaysiz.")
    elif code == "maintenance":
        utils.send_message(chat_id, "🛠 Hozir texnik ishlar olib borilmoqda. Birozdan so'ng qayta urinib ko'ring.")
    elif code == "subscribe":
        send_sub_block(chat_id)


# ---------------------------------------------------------------- menyu
def welcome_text(name):
    return (f"👋 Salom, <b>{esc(name or 'do`st')}</b>!\n\n"
            f"Men <b>{config.BOT_HANDLE}</b> — video, audio, rasm, hujjat va QR bilan ishlaydigan "
            "ko'p funksiyali yordamchi bot.\n\nKerakli bo'limni tanlang 👇")


def show_main_menu(chat_id, user_id, name="", message_id=None):
    utils.show(chat_id, message_id, welcome_text(name), kb.main_menu(db.is_admin(user_id)))


# ---------------------------------------------------------------- kiruvchi ma'lumotlar
def extract_media(msg, kind):
    doc = msg.get("document") or {}
    mime = (doc.get("mime_type") or "").lower()
    fname = doc.get("file_name") or ""
    ext = os.path.splitext(fname)[1].lower().lstrip(".")

    def pack(obj, default):
        return {"file_id": obj["file_id"], "size": obj.get("file_size") or 0,
                "name": obj.get("file_name") or fname or default}

    if kind == "video":
        for key in ("video", "video_note", "animation"):
            if msg.get(key):
                return pack(msg[key], "video.mp4")
        if doc and (mime.startswith("video/") or ext in config.VIDEO_EXT):
            return pack(doc, "video.mp4")
    elif kind == "voice":
        if msg.get("voice"):
            return pack(msg["voice"], "voice.ogg")
    elif kind == "audio":
        if msg.get("audio"):
            return pack(msg["audio"], "audio.mp3")
        if doc and (mime.startswith("audio/") or ext in config.AUDIO_EXT):
            return pack(doc, "audio.mp3")
    elif kind in ("image", "images", "image_fmt"):
        if msg.get("photo"):
            return pack(msg["photo"][-1], "photo.jpg")
        if doc and (mime.startswith("image/") or ext in config.IMAGE_EXT):
            return pack(doc, "image.jpg")
    elif kind == "doc":
        if doc and ext in config.DOC_EXT:
            return pack(doc, "document." + ext)
    return None


# ---------------------------------------------------------------- ishlarni ishga tushirish
def _run_bot_job(chat_id, user_id, key, files, text=None, fmt=None):
    workdir = services.begin(user_id)
    if not workdir:
        utils.send_message(chat_id, "⏳ Oldingi so'rovingiz hali bajarilmoqda. Tugashini kuting.")
        return False

    def loader(wd):
        return [utils.download_file(f["file_id"], wd, f"in_{i}_{f['name']}") for i, f in enumerate(files)]

    services.queue_job(chat_id, user_id, key, loader if files else None, text, fmt, clear_state=True)
    return True


def _wrong(chat_id, key, note=None):
    text = "⚠️ " + (note or "Noto'g'ri ma'lumot yuborildi.") + "\n\n" + kb.func_prompt(key)
    utils.send_message(chat_id, text, reply_markup=kb.cancel_kb())


def activate_function(chat_id, message_id, user_id, key):
    spec = config.FUNCS.get(key)
    if not spec:
        return
    data = {"files": []} if spec["kind"] == "images" else {}
    db.set_state(user_id, "await:" + key, data)
    utils.show(chat_id, message_id, kb.func_prompt(key), kb.cancel_kb())


def handle_function_input(msg, user_id, chat_id, state, data):
    key = state.split(":", 1)[1]
    spec = config.FUNCS.get(key)
    if not spec:
        db.clear_state(user_id)
        show_main_menu(chat_id, user_id)
        return
    kind = spec["kind"]

    if kind in ("text", "ig"):
        text = (msg.get("text") or "").strip()
        if not text or text.startswith("/"):
            return _wrong(chat_id, key)
        if kind == "text" and len(text) > config.MAX_QR_LEN:
            return _wrong(chat_id, key, f"Matn juda uzun ({len(text)} belgi). Maksimal {config.MAX_QR_LEN}.")
        if kind == "ig" and not config.IG_URL_RE.search(text):
            return _wrong(chat_id, key, "Instagram havolasi topilmadi.")
        _run_bot_job(chat_id, user_id, key, [], text=text)
        return

    media = extract_media(msg, kind)
    if not media:
        return _wrong(chat_id, key)
    limit_mb = db.get_int("limit_doc_mb") if kind == "doc" else db.get_int("max_file_mb")
    if media["size"] and media["size"] > limit_mb * 1024 * 1024:
        return _wrong(chat_id, key, f"Fayl juda katta. Maksimal hajm: {limit_mb} MB.")

    if kind == "images":
        with _user_lock(user_id):
            _state, cur = db.get_state(user_id)
            files = list((cur or {}).get("files") or [])
            if len(files) >= config.MAX_PDF_IMAGES:
                utils.send_message(chat_id, f"⚠️ Maksimal {config.MAX_PDF_IMAGES} ta rasm qo'shish mumkin.",
                                   reply_markup=kb.pdf_kb(len(files)))
                return
            files.append({"file_id": media["file_id"], "name": media["name"]})
            db.set_state(user_id, state, {"files": files})
        utils.send_message(
            chat_id,
            f"✅ {len(files)}-rasm qo'shildi (maks. {config.MAX_PDF_IMAGES}).\n"
            "Yana rasm yuboring yoki tugmani bosing.", reply_markup=kb.pdf_kb(len(files)))
        return

    if kind == "image_fmt":
        db.set_state(user_id, state, {"file": {"file_id": media["file_id"], "name": media["name"]}})
        utils.send_message(chat_id, "🔄 Qaysi formatga o'giray?", reply_markup=kb.format_kb())
        return

    _run_bot_job(chat_id, user_id, key, [media])


# ---------------------------------------------------------------- xabarlar
def handle_message(msg):
    chat = msg.get("chat") or {}
    user = msg.get("from") or {}
    user_id = user.get("id")
    if chat.get("type") != "private" or not user_id:
        return
    chat_id = chat["id"]
    db.upsert_user(user_id, user.get("first_name", ""), user.get("username"))

    code = access_status(user_id)
    if code != "ok":
        _blocked_message(chat_id, code)
        return

    text = (msg.get("text") or "").strip()
    command = text.split()[0].split("@")[0].lower() if text.startswith("/") else ""

    if command in ("/start", "/help", "/menu"):
        db.clear_state(user_id)
        show_main_menu(chat_id, user_id, user.get("first_name", ""))
        return
    if command == "/cancel":
        db.clear_state(user_id)
        show_main_menu(chat_id, user_id, user.get("first_name", ""))
        return
    if command == "/admin" and db.is_admin(user_id):
        db.clear_state(user_id)
        handlers_admin.open_panel(chat_id)
        return

    state, data = db.get_state(user_id)
    if state and state.startswith("adm:") and db.is_admin(user_id):
        handlers_admin.handle_input(msg, state, data)
        return
    if state and state.startswith("await:"):
        handle_function_input(msg, user_id, chat_id, state, data)
        return

    if text and config.IG_URL_RE.search(text):  # holatsiz link — avtomatik yuklash
        _run_bot_job(chat_id, user_id, "instagram", [], text=text)
        return

    utils.send_message(chat_id, "Kerakli bo'limni tanlang 👇", reply_markup=kb.main_menu(db.is_admin(user_id)))


# ---------------------------------------------------------------- callbacklar
def _on_check(cb, user_id, chat_id, message_id):
    cb_id = cb["id"]
    if not db.is_admin(user_id):
        if db.is_banned(user_id):
            utils.answer_cb(cb_id, "🚫 Siz bloklangansiz.", True)
            return
        if db.get_setting("maintenance_mode") == "1":
            utils.answer_cb(cb_id, "🛠 Texnik ishlar olib borilmoqda.", True)
            return
    if is_subscribed(user_id, force=True):
        utils.answer_cb(cb_id, "✅ Rahmat! Obuna tasdiqlandi.")
        db.clear_state(user_id)
        show_main_menu(chat_id, user_id, cb["from"].get("first_name", ""), message_id)
    else:
        utils.answer_cb(cb_id, "❌ Hali barcha kanallarga obuna bo'lmagansiz.", True)
        send_sub_block(chat_id, message_id, warn=True)


def _start_pdf(cb, user_id, chat_id):
    state, data = db.get_state(user_id)
    files = (data or {}).get("files") or []
    if state != "await:img2pdf" or not files:
        utils.answer_cb(cb["id"], "Avval kamida bitta rasm yuboring.", True)
        return
    utils.answer_cb(cb["id"], "⏳ PDF tayyorlanmoqda...")
    _run_bot_job(chat_id, user_id, "img2pdf", files)


def _start_convert(cb, user_id, chat_id, fmt):
    state, data = db.get_state(user_id)
    file = (data or {}).get("file")
    if state != "await:convert" or not file:
        utils.answer_cb(cb["id"], "Avval rasm yuboring.", True)
        return
    utils.answer_cb(cb["id"], "⏳ O'girilmoqda...")
    _run_bot_job(chat_id, user_id, "convert", [file], fmt=fmt)


def handle_callback(cb):
    user = cb.get("from") or {}
    user_id = user.get("id")
    msg = cb.get("message") or {}
    chat_id = (msg.get("chat") or {}).get("id")
    message_id = msg.get("message_id")
    data = cb.get("data") or ""
    if not user_id or not chat_id:
        utils.answer_cb(cb["id"])
        return
    db.upsert_user(user_id, user.get("first_name", ""), user.get("username"))

    if data == "chk":
        _on_check(cb, user_id, chat_id, message_id)
        return

    code = access_status(user_id)
    if code != "ok":
        alert = {"banned": "🚫 Siz bloklangansiz.", "maintenance": "🛠 Texnik ishlar olib borilmoqda."}.get(code, "")
        utils.answer_cb(cb["id"], alert, bool(alert))
        if code == "subscribe":
            send_sub_block(chat_id)
        return

    if data.startswith("adm:"):
        if db.is_admin(user_id):
            handlers_admin.handle_callback(cb)
        else:
            utils.answer_cb(cb["id"])
        return

    if data == "menu:main" or data == "cancel":
        utils.answer_cb(cb["id"], "Bekor qilindi" if data == "cancel" else "")
        db.clear_state(user_id)
        show_main_menu(chat_id, user_id, user.get("first_name", ""), message_id)
    elif data.startswith("sec:"):
        utils.answer_cb(cb["id"])
        section = data.split(":", 1)[1]
        if section in config.SECTIONS:
            utils.show(chat_id, message_id, f"<b>{config.SECTIONS[section]}</b>\n\nFunksiyani tanlang 👇",
                       kb.section_menu(section))
    elif data.startswith("fn:"):
        utils.answer_cb(cb["id"])
        activate_function(chat_id, message_id, user_id, data.split(":", 1)[1])
    elif data == "pdfmk":
        _start_pdf(cb, user_id, chat_id)
    elif data.startswith("fmt:"):
        _start_convert(cb, user_id, chat_id, data.split(":", 1)[1])
    else:
        utils.answer_cb(cb["id"])


def _same_chat(ref, chat):
    ref = str(ref).strip()
    if re.fullmatch(r"-?\d+", ref):
        return ref == str(chat.get("id"))
    return ref.lstrip("@").lower() == (chat.get("username") or "").lower()


def handle_chat_member(upd):
    """Foydalanuvchi majburiy kanaldan chiqsa — darhol qayta obuna so'raladi
    (bot kanalda admin bo'lsa Telegram shu update'ni yuboradi)."""
    chat = upd.get("chat") or {}
    new = upd.get("new_chat_member") or {}
    user = new.get("user") or {}
    user_id = user.get("id")
    if not user_id or user.get("is_bot"):
        return
    status = new.get("status")
    if not (status in ("left", "kicked") or (status == "restricted" and not new.get("is_member"))):
        return
    if db.get_setting("force_sub_enabled") != "1":
        return
    if not any(_same_chat(ch["chat_ref"], chat) for ch in db.list_channels("required")):
        return
    if db.is_admin(user_id) or db.is_banned(user_id) or db.get_setting("maintenance_mode") == "1":
        return
    if not db.get_user(user_id):  # botdan hech foydalanmagan odamga yozmaymiz
        return
    send_sub_block(user_id, left=True)


def handle_update(update):
    if update.get("chat_member"):
        handle_chat_member(update["chat_member"])
    elif update.get("message"):
        handle_message(update["message"])
    elif update.get("callback_query"):
        handle_callback(update["callback_query"])
