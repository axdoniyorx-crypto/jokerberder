"""Barcha inline klaviaturalar va matn yordamchilari."""
import config
import database as db


def _b(text, cb):
    return {"text": text, "callback_data": cb}


def _kb(rows):
    return {"inline_keyboard": rows}


def func_hint(key):
    spec = config.FUNCS[key]
    limit = db.get_int(spec["limit"]) if spec.get("limit") else ""
    return spec["hint"].format(limit=limit)


def func_prompt(key):
    return f"<b>{config.FUNCS[key]['title']}</b>\n\n{func_hint(key)}"


# ---------------------------------------------------------------- foydalanuvchi
def main_menu(is_admin=False):
    rows = [
        [_b(config.SECTIONS["video"], "sec:video"), _b(config.SECTIONS["image"], "sec:image")],
        [_b(config.SECTIONS["doc"], "sec:doc"), _b(config.SECTIONS["qr"], "sec:qr")],
        [_b(config.SECTIONS["ig"], "fn:instagram")],
    ]
    if config.BASE_URL:
        rows.append([{"text": "🌐 Web Appni ochish", "web_app": {"url": config.BASE_URL + "/webapp"}}])
    if is_admin:
        rows.append([_b("🛠 Admin Panel", "adm:home")])
    return _kb(rows)


def section_menu(section):
    keys = [k for k, v in config.FUNCS.items() if v["section"] == section]
    rows, row = [], []
    for key in keys:
        row.append(_b(config.FUNCS[key]["title"], f"fn:{key}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([_b("⬅️ Orqaga", "menu:main")])
    return _kb(rows)


def cancel_kb():
    return _kb([[_b("❌ Bekor qilish", "cancel")]])


def done_kb():
    return _kb([[_b("🏠 Menyu", "menu:main")]])


def pdf_kb(count):
    return _kb([[_b(f"✅ PDF tayyorlash ({count})", "pdfmk")], [_b("❌ Bekor qilish", "cancel")]])


def format_kb():
    return _kb([
        [_b("JPG", "fmt:jpg"), _b("PNG", "fmt:png"), _b("WEBP", "fmt:webp")],
        [_b("❌ Bekor qilish", "cancel")],
    ])


def channel_url(ch):
    link = (ch["invite_link"] or "").strip()
    if link:
        return link
    ref = str(ch["chat_ref"])
    return "https://t.me/" + ref.lstrip("@") if ref.startswith("@") else None


def sub_kb(channels):
    """Majburiy va majburiy bo'lmagan kanallar BIR XIL ko'rinishda (tur ko'rsatilmaydi)."""
    rows = []
    for ch in channels:
        url = channel_url(ch)
        if url:
            rows.append([{"text": "📢 " + (ch["title"] or "Kanalga o'tish"), "url": url}])
    rows.append([_b("✅ Obunani tekshirish", "chk")])
    return _kb(rows)


# ---------------------------------------------------------------- admin
def admin_menu():
    return _kb([
        [_b("📊 Statistika", "adm:stats"), _b("👥 Foydalanuvchilar", "adm:users")],
        [_b("📢 Kanallar", "adm:ch"), _b("📨 Broadcast", "adm:bc")],
        [_b("🔌 Webhook", "adm:wh"), _b("⚙️ Rejimlar / Limitlar", "adm:cfg")],
        [_b("💾 Baza eksporti", "adm:export"), _b("🧹 Xotira", "adm:mem")],
        [_b("🏠 Asosiy menyu", "menu:main")],
    ])


def admin_memory_kb(auto_on, keep_days):
    return _kb([
        [_b("🧹 Hozir tozalash", "adm:memclean")],
        [_b("🔁 Avto tozalash: " + ("YOQILGAN ✅" if auto_on else "o'chirilgan ⛔️"), "adm:memauto")],
        [_b(f"✏️ Saqlash muddati: {keep_days} kun", "adm:lim:keep_days")],
        [_b("♻️ Yangilash", "adm:mem"), _b("⬅️ Admin Panel", "adm:home")],
    ])


def admin_back():
    return _kb([[_b("⬅️ Admin Panel", "adm:home")]])


def admin_users_menu():
    return _kb([
        [_b("🕒 Oxirgi faollar", "adm:recent"), _b("🔎 Profil", "adm:profile")],
        [_b("🚫 Ban", "adm:ban"), _b("✅ Unban", "adm:unban")],
        [_b("⬅️ Admin Panel", "adm:home")],
    ])


def admin_profile_kb(user_id, banned):
    action = _b("✅ Unban", f"adm:dounban:{user_id}") if banned else _b("🚫 Ban", f"adm:doban:{user_id}")
    return _kb([[action], [_b("⬅️ Foydalanuvchilar", "adm:users")]])


def admin_channels_kb(channels, force_on):
    rows = [
        [_b("🔔 Obuna tekshiruvi: " + ("YOQILGAN ✅" if force_on else "O'CHIRILGAN ⛔️"), "adm:fs")],
        [_b("➕ Majburiy kanal", "adm:addreq"), _b("➕ Majburiy bo'lmagan", "adm:addopt")],
    ]
    for ch in channels:
        icon = "🔒" if ch["kind"] == "required" else "🔓"
        title = (ch["title"] or ch["chat_ref"])[:22]
        rows.append([_b(f"{icon} {title} ⇄", f"adm:chkind:{ch['id']}"), _b("🗑", f"adm:chdel:{ch['id']}")])
    rows.append([_b("⬅️ Admin Panel", "adm:home")])
    return _kb(rows)


def admin_broadcast_kb():
    return _kb([[_b("🚀 Yuborish", "adm:bcgo")], [_b("⬅️ Bekor qilish", "adm:home")]])


def admin_webhook_kb():
    return _kb([
        [_b("🔄 Webhookni qayta ulash", "adm:whset")],
        [_b("♻️ Yangilash", "adm:wh"), _b("⬅️ Admin Panel", "adm:home")],
    ])


def admin_settings_kb(maintenance_on):
    rows = [[_b("🛠 Texnik ishlar: " + ("YOQILGAN ✅" if maintenance_on else "o'chirilgan"), "adm:mnt")]]
    for key, (label, _default, _lo, _hi) in config.LIMITS.items():
        rows.append([_b(f"✏️ {label}: {db.get_int(key)}", f"adm:lim:{key}")])
    rows.append([_b("⬅️ Admin Panel", "adm:home")])
    return _kb(rows)
