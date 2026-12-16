"""Og'ir ishlov berish: FFmpeg, yt-dlp, Pillow, img2pdf, LibreOffice + fon navbati."""
import glob
import os
import shutil
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import img2pdf
import qrcode
from PIL import Image, ImageOps

import config
import database as db
import keyboards as kb
import utils
from utils import ProcessingError, UserError, has_audio, probe_duration, run_cmd

log = utils.log
CAPTION = f"✅ {config.BOT_HANDLE} orqali tayyorlandi"

# Og'ir ishlar (ffmpeg, yt-dlp, LibreOffice) va yengil ishlar alohida navbatda:
# Instagram/video yuklash qr yoki rasm konvertatsiyasini kutib qolmasin.
_heavy = ThreadPoolExecutor(max_workers=2, thread_name_prefix="birbos-heavy")
_light = ThreadPoolExecutor(max_workers=4, thread_name_prefix="birbos-light")
_LIGHT_KEYS = {"qr", "convert", "img2pdf"}
_lock = threading.Lock()
_busy = set()


# ---------------------------------------------------------------- navbat va papkalar
def user_dir(user_id):
    return os.path.join(config.TEMP_DIR, str(user_id))


def begin(user_id):
    """Foydalanuvchi uchun ish boshlaydi: band qiladi va toza papka tayyorlaydi. Band bo'lsa None."""
    with _lock:
        if user_id in _busy:
            return None
        _busy.add(user_id)
    path = user_dir(user_id)
    shutil.rmtree(path, ignore_errors=True)
    os.makedirs(path, exist_ok=True)
    return path


def abort(user_id):
    shutil.rmtree(user_dir(user_id), ignore_errors=True)
    with _lock:
        _busy.discard(user_id)


def queue_job(chat_id, user_id, func_key, loader, text=None, fmt=None, clear_state=False):
    """begin() dan keyin chaqiriladi. Ishni fon oqimiga topshiradi."""
    pool = _light if func_key in _LIGHT_KEYS else _heavy
    pool.submit(run_job, chat_id, user_id, func_key, loader, text, fmt, clear_state)


def run_job(chat_id, user_id, func_key, loader, text, fmt, clear_state):
    workdir = user_dir(user_id)
    status_id = None
    try:
        os.makedirs(workdir, exist_ok=True)
        resp = utils.send_message(chat_id, "⏳ Ishlanmoqda, biroz kuting...")
        status_id = (resp.get("result") or {}).get("message_id")
        inputs = loader(workdir) if loader else []
        results = process(func_key, workdir, inputs, text, fmt)
        deliver(chat_id, results)
        db.log_action(user_id, config.FUNCS[func_key]["feature"])
        if clear_state:
            db.clear_state(user_id)
        utils.send_message(chat_id, "✅ Tayyor!", reply_markup=kb.done_kb())
    except UserError as exc:
        markup = kb.cancel_kb() if clear_state else kb.done_kb()
        utils.send_message(chat_id, f"⚠️ {utils.esc(exc)}", reply_markup=markup)
    except ProcessingError:
        markup = kb.cancel_kb() if clear_state else kb.done_kb()
        utils.send_message(
            chat_id, "❌ Faylni qayta ishlab bo'lmadi. Fayl buzilgan yoki qo'llab-quvvatlanmaydigan bo'lishi mumkin.",
            reply_markup=markup)
    except Exception:  # noqa: BLE001
        log.exception("Job xatosi (%s, user=%s)", func_key, user_id)
        utils.send_message(chat_id, "❌ Kutilmagan xato yuz berdi. Keyinroq qayta urinib ko'ring.",
                           reply_markup=kb.done_kb())
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
        with _lock:
            _busy.discard(user_id)
        utils.delete_message(chat_id, status_id)


# ---------------------------------------------------------------- yuborish
_FALLBACK = {"sendVideoNote": "sendVideo"}


def deliver(chat_id, results):
    for res in results:
        method, field, path = res["method"], res["field"], res["path"]
        params = dict(res.get("params") or {})
        resp = utils.send_file(chat_id, method, field, path, params)
        if not resp.get("ok") and method == "sendVideoNote":
            resp = utils.send_file(chat_id, "sendVideo", "video", path, {"caption": CAPTION})
        if not resp.get("ok") and method != "sendDocument":
            resp = utils.send_file(chat_id, "sendDocument", "document", path, {"caption": CAPTION})
        if not resp.get("ok"):
            raise UserError("Natijani yuborib bo'lmadi: " + str(resp.get("description") or "noma'lum xato"))


def _res(method, field, path, **params):
    return {"method": method, "field": field, "path": path, "params": params}


# ---------------------------------------------------------------- rasm yordamchilari
def _open_image(path):
    try:
        img = Image.open(path)
        img.load()
    except Exception as exc:  # noqa: BLE001
        raise UserError("Rasmni o'qib bo'lmadi. Boshqa fayl yuboring.") from exc
    return ImageOps.exif_transpose(img)


def _flatten_rgb(img):
    if img.mode in ("RGBA", "LA") or "transparency" in img.info:
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.split()[-1])
        return bg
    return img.convert("RGB")


# ---------------------------------------------------------------- video & audio
def _check_duration(path, limit_key):
    limit = db.get_int(limit_key)
    dur = probe_duration(path)
    if dur <= 0:
        raise UserError("Videoni o'qib bo'lmadi. Boshqa fayl yuboring.")
    if dur > limit + 0.5:
        raise UserError(f"Video juda uzun ({int(dur)} s). Maksimal davomiylik: {limit} soniya.")
    return dur, limit


def _circle(wd, inputs, **_):
    src = inputs[0]
    dur, limit = _check_duration(src, "limit_circle")
    out = os.path.join(wd, "circle.mp4")
    # -t kirishdan oldin: ffmpeg faqat kerakli qismini o'qiydi; 480px va superfast — CPU tejaydi
    run_cmd(["ffmpeg", "-y", "-t", str(limit), "-i", src, "-threads", "2",
             "-vf", "crop='min(iw,ih)':'min(iw,ih)',scale=480:480,fps=30,setsar=1",
             "-c:v", "libx264", "-preset", "superfast", "-crf", "27", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", out], timeout=240)
    return [_res("sendVideoNote", "video_note", out, length=480, duration=int(min(dur, limit)))]


def _to_mp3(src, wd, title):
    if not has_audio(src):
        raise UserError("Bu faylda ovoz topilmadi.")
    out = os.path.join(wd, "audio.mp3")
    run_cmd(["ffmpeg", "-y", "-i", src, "-vn", "-c:a", "libmp3lame", "-q:a", "2", out])
    return [_res("sendAudio", "audio", out, caption=CAPTION, title=title[:60] or "Audio",
                 performer=config.BOT_HANDLE, duration=int(probe_duration(out)))]


def _mp3(wd, inputs, **_):
    return _to_mp3(inputs[0], wd, "MP3")


def _voice2mp3(wd, inputs, **_):
    return _to_mp3(inputs[0], wd, "Golos")


def _gif(wd, inputs, **_):
    src = inputs[0]
    _check_duration(src, "limit_gif")
    out = os.path.join(wd, "animation.gif")
    run_cmd(["ffmpeg", "-y", "-i", src, "-t", str(db.get_int("limit_gif")), "-an",
             "-vf", "fps=12,scale=480:-1:flags=lanczos,split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse",
             out])
    return [_res("sendAnimation", "animation", out, caption=CAPTION)]


def _reverse(wd, inputs, **_):
    src = inputs[0]
    _check_duration(src, "limit_reverse")
    out = os.path.join(wd, "reversed.mp4")
    cmd = ["ffmpeg", "-y", "-i", src, "-vf", "reverse,scale=trunc(iw/2)*2:trunc(ih/2)*2"]
    if has_audio(src):
        cmd += ["-af", "areverse", "-c:a", "aac", "-b:a", "128k"]
    else:
        cmd += ["-an"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", out]
    run_cmd(cmd)
    return [_res("sendVideo", "video", out, caption=CAPTION, supports_streaming=True)]


def _mute(wd, inputs, **_):
    src = inputs[0]
    out = os.path.join(wd, "muted.mp4")
    try:
        run_cmd(["ffmpeg", "-y", "-i", src, "-c:v", "copy", "-an", "-movflags", "+faststart", out])
    except ProcessingError:  # konteyner mos kelmasa — qayta kodlash
        run_cmd(["ffmpeg", "-y", "-i", src, "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
                 "-pix_fmt", "yuv420p", "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-movflags", "+faststart", out])
    return [_res("sendVideo", "video", out, caption=CAPTION, supports_streaming=True)]


def _mp32voice(wd, inputs, **_):
    src = inputs[0]
    if not has_audio(src):
        raise UserError("Bu faylda ovoz topilmadi.")
    out = os.path.join(wd, "voice.ogg")
    run_cmd(["ffmpeg", "-y", "-i", src, "-vn", "-c:a", "libopus", "-b:a", "48k", "-ar", "48000", "-ac", "1",
             "-application", "voip", out])
    return [_res("sendVoice", "voice", out, caption=CAPTION, duration=int(probe_duration(out)))]


# ---------------------------------------------------------------- rasm & stiker
def _sticker(wd, inputs, **_):
    img = _open_image(inputs[0]).convert("RGBA")
    w, h = img.size
    scale = 512.0 / max(w, h)
    img = img.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS)
    webp = os.path.join(wd, "sticker.webp")
    png = os.path.join(wd, "sticker.png")
    for quality in (95, 85, 70, 50):
        img.save(webp, "WEBP", quality=quality)
        if os.path.getsize(webp) <= 512 * 1024:
            break
    img.save(png, "PNG", optimize=True)
    return [_res("sendDocument", "document", webp, caption=CAPTION, disable_content_type_detection=True),
            _res("sendDocument", "document", png, disable_content_type_detection=True)]


def _img2pdf(wd, inputs, **_):
    if not inputs:
        raise UserError("Avval rasm yuboring.")
    pages = []
    for idx, src in enumerate(inputs[: config.MAX_PDF_IMAGES]):
        page = os.path.join(wd, f"page_{idx:02d}.jpg")
        _flatten_rgb(_open_image(src)).save(page, "JPEG", quality=92)
        pages.append(page)
    out = os.path.join(wd, "images.pdf")
    with open(out, "wb") as fh:
        fh.write(img2pdf.convert(pages))
    return [_res("sendDocument", "document", out, caption=f"{CAPTION} • {len(pages)} sahifa")]


def _convert(wd, inputs, fmt=None, **_):
    fmt = (fmt or "jpg").lower()
    if fmt not in ("jpg", "png", "webp"):
        raise UserError("Noto'g'ri format tanlandi.")
    img = _open_image(inputs[0])
    out = os.path.join(wd, f"image.{fmt}")
    if fmt == "jpg":
        _flatten_rgb(img).save(out, "JPEG", quality=95)
    elif fmt == "png":
        img.save(out, "PNG", optimize=True)
    else:
        img.convert("RGBA").save(out, "WEBP", quality=95)
    return [_res("sendDocument", "document", out, caption=CAPTION, disable_content_type_detection=True)]


# ---------------------------------------------------------------- hujjat, QR
def _doc2pdf(wd, inputs, **_):
    src = inputs[0]
    ext = Path(src).suffix.lower().lstrip(".")
    if ext not in config.DOC_EXT:
        raise UserError("Faqat .docx, .xlsx va .txt fayllar qabul qilinadi.")
    limit_mb = db.get_int("limit_doc_mb")
    if os.path.getsize(src) > limit_mb * 1024 * 1024:
        raise UserError(f"Fayl juda katta. Maksimal hajm: {limit_mb} MB.")
    if ext == "txt":  # LibreOffice UTF-8 ni to'g'ri taniy olishi uchun BOM bilan qayta yozamiz
        raw = Path(src).read_bytes()
        for enc in ("utf-8-sig", "cp1251", "latin-1"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        Path(src).write_text(text, encoding="utf-8-sig")
    outdir = os.path.join(wd, "pdf_out")
    os.makedirs(outdir, exist_ok=True)
    profile = Path(os.path.join(wd, "lo_profile")).resolve().as_uri()
    run_cmd(["soffice", f"-env:UserInstallation={profile}", "--headless", "--norestore",
             "--convert-to", "pdf", "--outdir", outdir, src], timeout=180)
    out = os.path.join(outdir, Path(src).stem + ".pdf")
    if not os.path.exists(out):
        raise UserError("PDF yaratib bo'lmadi. Fayl buzilgan bo'lishi mumkin.")
    return [_res("sendDocument", "document", out, caption=CAPTION)]


def _qr(wd, inputs, text=None, **_):
    text = (text or "").strip()
    if not text:
        raise UserError("Matn bo'sh.")
    if len(text) > config.MAX_QR_LEN:
        raise UserError(f"Matn juda uzun. Maksimal {config.MAX_QR_LEN} belgi.")
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=12, border=3)
    qr.add_data(text)
    qr.make(fit=True)
    out = os.path.join(wd, "qr.png")
    qr.make_image(fill_color="black", back_color="white").save(out)
    return [_res("sendPhoto", "photo", out, caption=CAPTION)]


# ---------------------------------------------------------------- Instagram
def _instagram(wd, inputs, text=None, **_):
    match = config.IG_URL_RE.search(text or "")
    if not match:
        raise UserError("Instagram havolasi topilmadi.")
    link = match.group(0).rstrip(").,;")
    # Bitta oldindan birlashtirilgan fayl (ffmpeg merge kerak emas) — tezroq va yengilroq
    cmd = [sys.executable, "-m", "yt_dlp", "--no-warnings", "--no-progress", "--restrict-filenames",
           "--playlist-end", "10", "--max-filesize", "50M", "--socket-timeout", "15", "--retries", "2",
           "--no-part", "--ignore-config",
           "-f", "b[ext=mp4]/bv*[ext=mp4]+ba[ext=m4a]/b",
           "-o", os.path.join(wd, "ig_%(autonumber)02d.%(ext)s")]
    if config.IG_COOKIES_FILE and os.path.exists(config.IG_COOKIES_FILE):
        cmd += ["--cookies", config.IG_COOKIES_FILE]
    cmd.append(link)
    try:
        run_cmd(cmd, timeout=150)
    except ProcessingError as exc:
        low = str(exc).lower()
        if any(w in low for w in ("login", "private", "cookie", "rate-limit", "not available")):
            raise UserError("Post yopiq yoki Instagram kirishni talab qilmoqda. Havolani tekshiring.") from exc
        raise UserError("Instagramdan yuklab bo'lmadi. Havola to'g'riligini tekshiring.") from exc
    results = []
    for path in sorted(glob.glob(os.path.join(wd, "ig_*"))):
        ext = Path(path).suffix.lower().lstrip(".")
        if ext in ("mp4", "mov", "webm", "mkv"):
            if os.path.getsize(path) > 49 * 1024 * 1024:
                continue
            results.append(_res("sendVideo", "video", path, caption=CAPTION, supports_streaming=True))
        elif ext in ("jpg", "jpeg", "png", "webp"):
            results.append(_res("sendPhoto", "photo", path, caption=CAPTION))
    if not results:
        raise UserError("Yuklab olingan fayl topilmadi yoki hajmi 50 MB dan katta.")
    return results


_HANDLERS = {
    "circle": _circle, "mp3": _mp3, "gif": _gif, "reverse": _reverse, "mute": _mute,
    "voice2mp3": _voice2mp3, "mp32voice": _mp32voice, "sticker": _sticker, "img2pdf": _img2pdf,
    "convert": _convert, "doc2pdf": _doc2pdf, "qr": _qr, "instagram": _instagram,
}


def process(func_key, workdir, inputs, text=None, fmt=None):
    handler = _HANDLERS.get(func_key)
    if not handler:
        raise UserError("Noma'lum funksiya.")
    return handler(workdir, inputs, text=text, fmt=fmt)
