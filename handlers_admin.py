"""Admin panel: statistika, foydalanuvchilar, kanallar, broadcast, webhook, rejimlar."""
import json
import os
import threading
import time
from datetime import datetime

import config
import database as db
import maintenance
import keyboards as kb
import utils
from utils import esc

log = utils.log


# ---------------------------------------------------------------- matnlar
def _panel_text():
    return f"🛠 <b>Admin Panel</b> — {config.BOT_HANDLE}\n\nBo'limni tanlang 👇"


def _stats_text():
    s = db.get_stats()
    names = [spec["feature"] for spec in config.FUNCS.values()]
    rows = sorted(names, key=lambda n: s["features_total"].get(n, 0), reverse=True)
    lines = [
        f"📊 <b>Statistika</b> — {config.BOT_HANDLE}",
        "",
        f"👥 Jami foydalanuvchilar: <b>{s['total_users']}</b>",
        f"🟢 Bugungi faol: <b>{s['active_today']}</b>",
        f"🆕 Bugun qo'shilgan: <b>{s['new_today']}</b>",
        f"🚫 Bloklangan: <b>{s['banned']}</b>",
        f"⚙️ Amallar: bugun <b>{s['actions_today']}</b> | jami <b>{s['actions_total']}</b>",
        "",
        "🏆 <b>Funksiyalar reytingi</b> (jami / bugun):",
    ]
    for i, name in enumerate(rows, 1):
        lines.append(f"{i}. {esc(name)} — {s['features_total'].get(name, 0)} / {s['features_today'].get(name, 0)}")
    return "\n".join(lines)


def _user_line(row):
    name = esc(row["first_name"] or "—")
    uname = f" @{esc(row['username'])}" if row["username"] else ""
    return (f"• <a href=\"tg://user?id={row['user_id']}\">{name}</a>{uname} — "
            f"<code>{row['user_id']}</code> — {row['actions_total']} amal")


def _profile_text(row):
    uname = f"@{esc(row['username'])}" if row["username"] else "—"
    return (
        "👤 <b>Foydalanuvchi profili</b>\n\n"
        f"Ism: {esc(row['first_name'] or '—')}\n"
        f"Username: {uname}\n"
        f"ID: <code>{row['user_id']}</code>\n"
        f"Kirgan vaqti: {utils.fmt_ts(row['joined_at'])}\n"
        f"Oxirgi faollik: {utils.fmt_ts(row['last_active'])}\n"
        f"Bajargan amallari: <b>{row['actions_total']}</b>\n"
        f"Holati: {'🚫 Bloklangan' if row['banned'] else '✅ Faol'}"
    )


def _bot_status_text(chat_ref):
    """Bot kanalda admin ekanini tekshiradi — a'zolikni faqat admin ko'ra oladi."""
    resp = utils.tg("getChatMember", {"chat_id": utils.chat_id_value(chat_ref),
                                      "user_id": utils.bot_id()}, timeout=10)
    if not resp.get("ok"):
        return "⛔️ bot tekshira olmaydi: " + esc(resp.get("description"))
    status = (resp.get("result") or {}).get("status")
    if status in ("administrator", "creator"):
        return "✅ bot admin"
    return f"⛔️ bot admin emas ({esc(status)}) — a'zolik tekshirilmaydi"


def _channels_text():
    chans = db.list_channels()
    lines = ["📢 <b>Kanallar</b>", ""]
    if not chans:
        lines.append("Hali kanal qo'shilmagan.")
    for i, ch in enumerate(chans, 1):
        kind = "🔒 majburiy" if ch["kind"] == "required" else "🔓 majburiy emas"
        lines.append(f"{i}. {esc(ch['title'] or ch['chat_ref'])} — <code>{esc(ch['chat_ref'])}</code> — {kind}")
        if ch["kind"] == "required":
            lines.append("    " + _bot_status_text(ch["chat_ref"]))
    lines += ["", "«⇄» — turini almashtirish, «🗑» — o'chirish.",
              "ℹ️ Bot kanalda <b>admin</b> bo'lishi shart (a'zolikni tekshirish uchun)."]
    return "\n".join(lines)


def _show_channels(chat_id, mid):
    utils.show(chat_id, mid, _channels_text(),
               kb.admin_channels_kb(db.list_channels(), db.get_setting("force_sub_enabled") == "1"))


def _settings_text():
    lines = ["⚙️ <b>Rejimlar / Limitlar</b>", ""]
    lines.append("🛠 Texnik ishlar: " + ("<b>YOQILGAN</b>" if db.get_setting("maintenance_mode") == "1" else "o'chirilgan"))
    lines.append("")
    for key, (label, _d, lo, hi) in config.LIMITS.items():
        lines.append(f"• {label}: <b>{db.get_int(key)}</b> (ruxsat: {lo}–{hi})")
    lines.append("\nℹ️ Telegram Bot API orqali yuklab olinadigan fayl 20 MB dan oshmaydi.")
    return "\n".join(lines)


def _webhook_text(note=""):
    info = utils.tg("getWebhookInfo")
    if not info.get("ok"):
        return "🔌 <b>Webhook</b>\n\n❌ Ma'lumot olib bo'lmadi: " + esc(info.get("description"))
    r = info["result"]
    url = r.get("url") or ""
    lines = ["🔌 <b>Webhook holati</b>", ""]
    if note:
        lines += [note, ""]
    lines.append("Ulanish: " + ("✅ ulangan" if url else "❌ ulanmagan"))
    lines.append(f"URL: <code>{esc(url or '—')}</code>")
    lines.append(f"Kutilayotgan yangilanishlar: <b>{r.get('pending_update_count', 0)}</b>")
    err = r.get("last_error_message")
    if err:
        lines.append(f"Oxirgi xato: <code>{esc(err)}</code> ({utils.fmt_ts(r.get('last_error_date'))})")
    else:
        lines.append("Oxirgi xato: yo'q ✅")
    return "\n".join(lines)


# ---------------------------------------------------------------- kirish
def open_panel(chat_id, message_id=None):
    utils.show(chat_id, message_id, _panel_text(), kb.admin_menu())


def _ask(admin_id, chat_id, mid, state, text, data=None):
    db.set_state(admin_id, state, data or {})
    utils.show(chat_id, mid, text, kb.admin_back())


# ---------------------------------------------------------------- eksport
def _export(chat_id):
    """Bazaning to'liq JSON zaxirasini yaratib, admin chatiga yuboradi."""
    path = None
    try:
        snap = db.export_snapshot()
        counts = {k: len(v) for k, v in snap["tables"].items()}
        stamp = datetime.utcnow().strftime("%Y%m%d-%H%M%S")
        path = os.path.join(config.TEMP_DIR, f"birbosbot-backup-{stamp}.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(snap, fh, ensure_ascii=False, default=str)
        caption = ("💾 <b>BirBosBot zaxirasi</b>\n" +
                   "\n".join(f"• {k}: {v}" for k, v in counts.items()) +
                   "\n\nTiklash: <code>python restore.py fayl.json</code>")
        res = utils.send_file(chat_id, "sendDocument", "document", path,
                              {"caption": caption, "parse_mode": "HTML"})
        if not res.get("ok"):
            utils.send_message(chat_id, "❌ Eksport yuborilmadi: " + esc(res.get("description")),
                               reply_markup=kb.admin_back())
    except Exception as exc:  # noqa: BLE001
        log.exception("eksport xatosi")
        utils.send_message(chat_id, "❌ Eksport xatosi: " + esc(str(exc)), reply_markup=kb.admin_back())
    finally:
        if path and os.path.exists(path):
            os.remove(path)


# ---------------------------------------------------------------- xotira
def _memory_text():
    size = db.db_size_bytes() / (1024 * 1024)
    last = int(db.get_setting("last_cleanup_at") or 0)
    auto = db.get_setting("auto_cleanup") == "1"
    return "\n".join([
        "🧹 <b>Xotira va tozalash</b>", "",
        f"Baza hajmi: <b>{size:.1f} MB</b> / {config.DB_LIMIT_MB} MB",
        f"Ogohlantirish chegarasi: {config.DB_WARN_MB} MB",
        f"So'nggi tozalash: {utils.fmt_ts(last) if last else '—'}",
        "Avto tozalash: " + ("YOQILGAN (haftalik + chegarada)" if auto else "o'chirilgan"),
        f"Statistika saqlash muddati: {db.get_int('keep_days')} kun", "",
        "Tozalanadi: eski kunlik statistika va vaqtinchalik holatlar.",
        "Foydalanuvchilar, kanallar, sozlamalar va adminlarga tegilmaydi.",
    ])


def _manual_clean(chat_id):
    try:
        report = maintenance.run_cleanup("manual")
        utils.send_message(chat_id, maintenance.report_text(report), reply_markup=kb.admin_memory_kb(
            db.get_setting("auto_cleanup") == "1", db.get_int("keep_days")))
    except Exception as exc:  # noqa: BLE001
        log.exception("qo'lda tozalash xatosi")
        utils.send_message(chat_id, "❌ Tozalash xatosi: " + esc(str(exc)), reply_markup=kb.admin_back())


# ---------------------------------------------------------------- callbacklar
def handle_callback(cb):
    cb_id = cb["id"]
    admin_id = cb["from"]["id"]
    if not db.is_admin(admin_id):
        utils.answer_cb(cb_id)
        return
    msg = cb.get("message") or {}
    chat_id = (msg.get("chat") or {}).get("id")
    mid = msg.get("message_id")
    parts = (cb.get("data") or "").split(":")
    act = parts[1] if len(parts) > 1 else "home"
    arg = parts[2] if len(parts) > 2 else ""
    answered = False

    def ok(text="", alert=False):
        nonlocal answered
        answered = True
        utils.answer_cb(cb_id, text, alert)

    if act == "home":
        ok()
        db.clear_state(admin_id)
        open_panel(chat_id, mid)
    elif act == "stats":
        ok()
        utils.show(chat_id, mid, _stats_text(), kb.admin_back())
    elif act == "users":
        ok()
        db.clear_state(admin_id)
        utils.show(chat_id, mid, "👥 <b>Foydalanuvchilarni boshqarish</b>", kb.admin_users_menu())
    elif act == "recent":
        ok()
        rows = db.recent_users(15)
        text = "🕒 <b>Oxirgi faol foydalanuvchilar</b>\n\n" + ("\n".join(_user_line(r) for r in rows) or "Hali yo'q.")
        utils.show(chat_id, mid, text, kb.admin_users_menu())
    elif act in ("profile", "ban", "unban"):
        ok()
        prompts = {"profile": "🔎 Profilini ko'rish uchun foydalanuvchi <b>ID</b> raqamini yuboring:",
                   "ban": "🚫 Bloklash uchun foydalanuvchi <b>ID</b> raqamini yuboring:",
                   "unban": "✅ Blokdan chiqarish uchun foydalanuvchi <b>ID</b> raqamini yuboring:"}
        _ask(admin_id, chat_id, mid, "adm:" + act, prompts[act])
    elif act in ("doban", "dounban") and arg.isdigit():
        target = int(arg)
        if act == "doban" and db.is_admin(target):
            ok("Adminni bloklab bo'lmaydi.", True)
        else:
            db.set_banned(target, act == "doban")
            ok("🚫 Bloklandi" if act == "doban" else "✅ Blokdan chiqarildi")
            row = db.get_user(target)
            utils.show(chat_id, mid, _profile_text(row), kb.admin_profile_kb(target, bool(row["banned"])))
    elif act == "ch":
        ok()
        db.clear_state(admin_id)
        _show_channels(chat_id, mid)
    elif act in ("addreq", "addopt"):
        ok()
        kind = "required" if act == "addreq" else "optional"
        label = "majburiy" if kind == "required" else "majburiy bo'lmagan"
        _ask(admin_id, chat_id, mid, "adm:addch:" + kind,
             f"➕ <b>{label.capitalize()} kanal</b> qo'shish\n\nKanal <code>@username</code> yoki "
             "<code>-100...</code> ID sini yuboring.\n(Bot kanalda admin bo'lishi kerak.)")
    elif act == "chkind" and arg.isdigit():
        db.toggle_channel_kind(int(arg))
        utils.invalidate_sub_cache()
        ok("Tur almashtirildi")
        _show_channels(chat_id, mid)
    elif act == "chdel" and arg.isdigit():
        db.delete_channel(int(arg))
        utils.invalidate_sub_cache()
        ok("O'chirildi")
        _show_channels(chat_id, mid)
    elif act == "fs":
        new = "0" if db.get_setting("force_sub_enabled") == "1" else "1"
        db.set_setting("force_sub_enabled", new)
        utils.invalidate_sub_cache()
        ok("Obuna tekshiruvi " + ("yoqildi" if new == "1" else "o'chirildi"))
        _show_channels(chat_id, mid)
    elif act == "bc":
        ok()
        _ask(admin_id, chat_id, mid, "adm:bc",
             "📨 <b>Broadcast</b>\n\nBarcha foydalanuvchilarga yuboriladigan xabarni (matn, rasm, post...) "
             "yuboring. Yuborishdan oldin ko'rib chiqasiz.")
    elif act == "bcgo":
        state, data = db.get_state(admin_id)
        if state != "adm:bc" or not data.get("message_id"):
            ok("Avval xabar yuboring.", True)
        else:
            ok("🚀 Boshlandi")
            db.clear_state(admin_id)
            utils.show(chat_id, mid, "🚀 Broadcast boshlandi. Tugagach hisobot yuboriladi.", kb.admin_back())
            threading.Thread(target=_broadcast, args=(chat_id, data["chat_id"], data["message_id"]),
                             daemon=True).start()
    elif act == "wh":
        ok()
        utils.show(chat_id, mid, _webhook_text(), kb.admin_webhook_kb())
    elif act == "whset":
        res = utils.set_webhook()
        ok("Webhook ulandi ✅" if res.get("ok") else "Xato ❌", not res.get("ok"))
        note = "✅ Qayta ulandi." if res.get("ok") else "❌ Xato: " + esc(res.get("description"))
        utils.show(chat_id, mid, _webhook_text(note), kb.admin_webhook_kb())
    elif act == "mem":
        ok()
        utils.show(chat_id, mid, _memory_text(), kb.admin_memory_kb(
            db.get_setting("auto_cleanup") == "1", db.get_int("keep_days")))
    elif act == "memclean":
        ok("Tozalash boshlandi")
        utils.show(chat_id, mid, "🧹 Tozalash ketmoqda, tugagach hisobot yuboriladi...", kb.admin_back())
        threading.Thread(target=_manual_clean, args=(chat_id,), daemon=True).start()
    elif act == "memauto":
        new = "0" if db.get_setting("auto_cleanup") == "1" else "1"
        db.set_setting("auto_cleanup", new)
        ok("Avto tozalash " + ("yoqildi" if new == "1" else "o'chirildi"))
        utils.show(chat_id, mid, _memory_text(), kb.admin_memory_kb(new == "1", db.get_int("keep_days")))
    elif act == "export":
        ok("Zaxira tayyorlanmoqda...")
        threading.Thread(target=_export, args=(chat_id,), daemon=True).start()
    elif act == "cfg":
        ok()
        db.clear_state(admin_id)
        utils.show(chat_id, mid, _settings_text(), kb.admin_settings_kb(db.get_setting("maintenance_mode") == "1"))
    elif act == "mnt":
        new = "0" if db.get_setting("maintenance_mode") == "1" else "1"
        db.set_setting("maintenance_mode", new)
        ok("Texnik ishlar " + ("yoqildi" if new == "1" else "o'chirildi"))
        utils.show(chat_id, mid, _settings_text(), kb.admin_settings_kb(new == "1"))
    elif act == "lim" and arg in config.LIMITS:
        ok()
        label, _d, lo, hi = config.LIMITS[arg]
        _ask(admin_id, chat_id, mid, "adm:lim:" + arg,
             f"✏️ <b>{label}</b>\n\nJoriy qiymat: <b>{db.get_int(arg)}</b>\n"
             f"Yangi qiymatni yuboring ({lo}–{hi}):")
    if not answered:
        utils.answer_cb(cb_id)


# ---------------------------------------------------------------- matnli kiritishlar
def _parse_id(text):
    text = (text or "").strip()
    return int(text) if text.isdigit() else None


def handle_input(msg, state, data):
    admin_id = (msg.get("from") or {}).get("id")
    chat_id = msg["chat"]["id"]
    if not admin_id or not db.is_admin(admin_id):
        return
    text = (msg.get("text") or "").strip()
    parts = state.split(":")
    act = parts[1] if len(parts) > 1 else ""

    if act in ("profile", "ban", "unban"):
        target = _parse_id(text)
        if target is None:
            utils.send_message(chat_id, "⚠️ ID faqat raqamlardan iborat bo'lishi kerak. Qayta yuboring:",
                               reply_markup=kb.admin_back())
            return
        if act == "profile":
            row = db.get_user(target)
            if not row:
                utils.send_message(chat_id, "⚠️ Bunday foydalanuvchi topilmadi.", reply_markup=kb.admin_back())
                return
            db.clear_state(admin_id)
            utils.send_message(chat_id, _profile_text(row), reply_markup=kb.admin_profile_kb(target, bool(row["banned"])))
            return
        if act == "ban" and db.is_admin(target):
            utils.send_message(chat_id, "⚠️ Adminni bloklab bo'lmaydi.", reply_markup=kb.admin_back())
            return
        db.set_banned(target, act == "ban")
        db.clear_state(admin_id)
        row = db.get_user(target)
        utils.send_message(chat_id, ("🚫 Bloklandi.\n\n" if act == "ban" else "✅ Blokdan chiqarildi.\n\n")
                           + _profile_text(row), reply_markup=kb.admin_profile_kb(target, bool(row["banned"])))

    elif act == "addch" and len(parts) > 2:
        kind = parts[2]
        if not (text.startswith("@") or text.lstrip("-").isdigit()):
            utils.send_message(chat_id, "⚠️ <code>@username</code> yoki <code>-100...</code> ID yuboring:",
                               reply_markup=kb.admin_back())
            return
        info = utils.tg("getChat", {"chat_id": utils.chat_id_value(text)})
        if not info.get("ok"):
            utils.send_message(chat_id, "⚠️ Kanal topilmadi yoki bot unga kira olmaydi: "
                               + esc(info.get("description")), reply_markup=kb.admin_back())
            return
        title = info["result"].get("title") or text
        db.set_state(admin_id, "adm:addch2:" + kind, {"ref": text, "title": title})
        extra = "\n(@username kanallar uchun «-» yuborsangiz havola avtomatik olinadi.)" if text.startswith("@") \
            else "\n(«-» yuborsangiz bot havola yaratishga urinadi.)"
        utils.send_message(chat_id, f"✅ Kanal: <b>{esc(title)}</b>\n\nEndi taklif havolasini yuboring "
                           f"(<code>https://t.me/...</code>).{extra}", reply_markup=kb.admin_back())

    elif act == "addch2" and len(parts) > 2:
        kind, ref, title = parts[2], data.get("ref", ""), data.get("title", "")
        link = text
        if text == "-":
            if ref.startswith("@"):
                link = "https://t.me/" + ref.lstrip("@")
            else:
                res = utils.tg("exportChatInviteLink", {"chat_id": utils.chat_id_value(ref)})
                link = res.get("result") if res.get("ok") else ""
        if not link.startswith("http"):
            utils.send_message(chat_id, "⚠️ To'g'ri havola yuboring (<code>https://t.me/...</code>):",
                               reply_markup=kb.admin_back())
            return
        db.add_channel(ref, title, link, kind)
        utils.invalidate_sub_cache()
        db.clear_state(admin_id)
        utils.send_message(chat_id, "✅ Kanal qo'shildi.\n\n" + _channels_text(),
                           reply_markup=kb.admin_channels_kb(db.list_channels(),
                                                             db.get_setting("force_sub_enabled") == "1"))

    elif act == "bc":
        if text.startswith("/"):
            return
        db.set_state(admin_id, "adm:bc", {"chat_id": chat_id, "message_id": msg["message_id"]})
        total = len(db.all_user_ids())
        utils.tg("copyMessage", {"chat_id": chat_id, "from_chat_id": chat_id, "message_id": msg["message_id"]})
        utils.send_message(chat_id, f"👆 Shu xabar <b>{total}</b> ta foydalanuvchiga yuboriladi. Tasdiqlaysizmi?",
                           reply_markup=kb.admin_broadcast_kb())

    elif act == "lim" and len(parts) > 2 and parts[2] in config.LIMITS:
        key = parts[2]
        label, _d, lo, hi = config.LIMITS[key]
        value = _parse_id(text)
        if value is None or not lo <= value <= hi:
            utils.send_message(chat_id, f"⚠️ {lo} dan {hi} gacha butun son yuboring:", reply_markup=kb.admin_back())
            return
        db.set_setting(key, value)
        db.clear_state(admin_id)
        utils.send_message(chat_id, "✅ Saqlandi.\n\n" + _settings_text(),
                           reply_markup=kb.admin_settings_kb(db.get_setting("maintenance_mode") == "1"))


# ---------------------------------------------------------------- broadcast
def _broadcast(admin_chat, from_chat, message_id):
    sent = failed = 0
    for uid in db.all_user_ids():
        resp = utils.tg("copyMessage", {"chat_id": uid, "from_chat_id": from_chat, "message_id": message_id})
        if not resp.get("ok") and resp.get("error_code") == 429:
            time.sleep(((resp.get("parameters") or {}).get("retry_after") or 3) + 1)
            resp = utils.tg("copyMessage", {"chat_id": uid, "from_chat_id": from_chat, "message_id": message_id})
        if resp.get("ok"):
            sent += 1
        else:
            failed += 1
        time.sleep(0.05)
    utils.send_message(admin_chat, f"📨 <b>Broadcast tugadi</b>\n\n✅ Yuborildi: <b>{sent}</b>\n❌ Xato: <b>{failed}</b>",
                       reply_markup=kb.admin_back())
