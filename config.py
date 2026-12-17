"""BirBosBot — sozlamalar va funksiyalar reyestri."""
import hashlib
import os
import re
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _env_int(name, default):
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


BOT_NAME = "BirBosBot"
BOT_USERNAME = (os.getenv("BOT_USERNAME") or "BirBosBot").strip().lstrip("@") or "BirBosBot"
BOT_HANDLE = "@" + BOT_USERNAME
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
WEBHOOK_SECRET = re.sub(r"[^A-Za-z0-9_-]", "", os.getenv("WEBHOOK_SECRET", "birbosbot")) or "birbosbot"
BASE_URL = (os.getenv("BASE_URL") or os.getenv("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
SECRET_TOKEN = hashlib.sha256(f"{BOT_TOKEN}:{WEBHOOK_SECRET}".encode()).hexdigest()[:48]


def _parse_ids(raw):
    return {int(x) for x in re.split(r"[\s,;]+", raw or "") if x.strip().isdigit()}


# Adminlar faqat Telegram ID orqali tanlanadi (muhit o'zgaruvchisi + bazadagi adminlar jadvali)
ADMIN_IDS = _parse_ids(os.getenv("ADMIN_IDS") or os.getenv("ADMIN_ID") or "")

# PostgreSQL ulanish manzili (Render: birbosbot-db -> Internal Database URL)
DATABASE_URL = (os.getenv("DATABASE_URL") or "").strip()
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = "postgresql://" + DATABASE_URL[len("postgres://"):]
if DATABASE_URL and "sslmode=" not in DATABASE_URL:
    DATABASE_URL += ("&" if "?" in DATABASE_URL else "?") + "sslmode=" + os.getenv("DB_SSLMODE", "require")
DB_POOL_SIZE = _env_int("DB_POOL_SIZE", 8)
TEMP_DIR = os.getenv("TEMP_DIR") or str(BASE_DIR / "temp_files")
TZ_OFFSET_HOURS = _env_int("TZ_OFFSET_HOURS", 5)
IG_COOKIES_FILE = os.getenv("IG_COOKIES_FILE", "").strip()
SUB_FAIL_OPEN = os.getenv("SUB_FAIL_OPEN", "0") == "1"  # 0: tekshiruv xato bersa — o'tkazilmaydi
# Obuna har safar jonli tekshiriladi (kesh yo'q) — SUB_CACHE_TTL endi ishlatilmaydi
DB_LIMIT_MB = _env_int("DB_LIMIT_MB", 1024)   # Render bepul Postgres hajmi
DB_WARN_MB = _env_int("DB_WARN_MB", 700)      # shu hajmga yetganda avto tozalash + ogohlantirish

TG_API = f"https://api.telegram.org/bot{BOT_TOKEN}"
TG_FILE_API = f"https://api.telegram.org/file/bot{BOT_TOKEN}"

MAX_PDF_IMAGES = 20
MAX_QR_LEN = 500
MAX_UPLOAD_MB = 60  # Web App orqali yuklash uchun qattiq chegara

# kalit: (nomi, standart qiymat, min, max)
LIMITS = {
    "limit_circle": ("Krujok davomiyligi (soniya)", 60, 1, 60),
    "limit_gif": ("GIF davomiyligi (soniya)", 15, 1, 60),
    "limit_reverse": ("Teskari video davomiyligi (soniya)", 20, 1, 60),
    "limit_doc_mb": ("Hujjat hajmi (MB)", 20, 1, 20),
    "max_file_mb": ("Maksimal fayl hajmi (MB)", 20, 1, 20),
    "keep_days": ("Statistika saqlash muddati (kun)", 90, 30, 365),
}

DEFAULT_SETTINGS = {"force_sub_enabled": "1", "maintenance_mode": "0", "auto_cleanup": "1"}
DEFAULT_SETTINGS.update({k: str(v[1]) for k, v in LIMITS.items()})

SECTIONS = {
    "video": "🎬 Video & Audio",
    "image": "🖼 Rasm & Stiker",
    "doc": "📄 Hujjat & PDF",
    "qr": "📱 QR & Matn",
    "ig": "📥 Instagram Yuklash",
}

VIDEO_EXT = {"mp4", "mov", "mkv", "avi", "webm", "m4v", "3gp", "gif"}
AUDIO_EXT = {"mp3", "ogg", "oga", "opus", "wav", "m4a", "aac", "flac"}
IMAGE_EXT = {"jpg", "jpeg", "png", "webp", "bmp", "gif", "tif", "tiff"}
DOC_EXT = {"docx", "xlsx", "txt"}

IG_URL_RE = re.compile(
    r"https?://(?:www\.|m\.)?instagram\.com/(?:[\w.]+/)?(?:reels?|p|tv|share)/[^\s]+", re.I
)

# kind: video | voice | audio | image | images | image_fmt | doc | text | ig
FUNCS = {
    "circle": dict(title="⭕ Krujok qilish", section="video", kind="video", feature="Krujok",
                   limit="limit_circle",
                   hint="Video yuboring (≤ {limit} soniya). Men uni 480×480 dumaloq video xabarga aylantiraman."),
    "mp3": dict(title="🎵 MP3 ajratish", section="video", kind="video", feature="MP3",
                hint="Video yuboring — undan ovozni .mp3 qilib ajratib beraman."),
    "gif": dict(title="🎞 GIF qilish", section="video", kind="video", feature="GIF", limit="limit_gif",
                hint="Video yuboring (≤ {limit} soniya). 12 fps, 480 px li GIF qilib beraman."),
    "reverse": dict(title="⏪ Teskari video", section="video", kind="video", feature="Reverse",
                    limit="limit_reverse",
                    hint="Video yuboring (≤ {limit} soniya). Tasvir va ovozni teskari qilib beraman."),
    "mute": dict(title="🔇 Ovozsiz video", section="video", kind="video", feature="Mute",
                 hint="Video yuboring — ovozini o'chirib beraman."),
    "voice2mp3": dict(title="🎙 Golos -> MP3", section="video", kind="voice", feature="Golos->MP3",
                      hint="Telegram golos (ovozli xabar) yuboring — MP3 qilib beraman."),
    "mp32voice": dict(title="🎵 MP3 -> Golos", section="video", kind="audio", feature="MP3->Golos",
                      hint="MP3 / audio fayl yuboring — golos (ovozli xabar) qilib beraman."),
    "sticker": dict(title="✨ Stiker qilish", section="image", kind="image", feature="Stiker",
                    hint="Rasm yuboring (rasm yoki fayl ko'rinishida). 512 px li .webp va .png stiker fayl qilib beraman."),
    "img2pdf": dict(title="📄 Rasm -> PDF", section="image", kind="images", feature="Rasm->PDF",
                    hint="1 tadan 20 tagacha rasm yuboring (ketma-ket). Tayyor bo'lgach «✅ PDF tayyorlash» tugmasini bosing."),
    "convert": dict(title="🔄 JPG/PNG/WEBP", section="image", kind="image_fmt", feature="Format",
                    hint="Rasm yuboring, so'ng kerakli formatni (JPG / PNG / WEBP) tanlang."),
    "doc2pdf": dict(title="📑 Hujjat -> PDF", section="doc", kind="doc", feature="Hujjat->PDF",
                    limit="limit_doc_mb",
                    hint="DOCX, XLSX yoki TXT fayl yuboring (≤ {limit} MB) — PDF qilib beraman."),
    "qr": dict(title="📱 QR-kod yaratish", section="qr", kind="text", feature="QR",
               hint="Matn yoki havola yuboring (≤ 500 belgi) — QR-kod rasm qilib beraman."),
    "instagram": dict(title="📥 Instagram Yuklash", section="ig", kind="ig", feature="Instagram yuklash",
                      hint="Instagram Reels / Post / TV havolasini yuboring."),
}
