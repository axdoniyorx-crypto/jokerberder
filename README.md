# 🤖 BirBosBot (@BirBosBot)

Flask + Gunicorn + Webhook asosidagi Telegram bot va Mini App (Web App). Video/audio, rasm/stiker, hujjat → PDF, QR va Instagram yuklash; Button-First FSM va to'liq Admin Panel.

## Tez start (Render.com)

1. Kodni GitHub'ga yuklang, Render'da **New → Blueprint** (yoki Docker web service) tanlang.
2. Muhit o'zgaruvchilari:
   | Nomi | Izoh |
   |---|---|
   | `BOT_TOKEN` | @BotFather tokeni |
   | `BOT_USERNAME` | `BirBosBot` |
   | `ADMIN_IDS` | Admin Telegram ID'lari (vergul bilan) |
   | `WEBHOOK_SECRET` | tasodifiy matn (harf, raqam, `_`, `-`) |
   | `BASE_URL` | Render'da `RENDER_EXTERNAL_URL` avtomatik olinadi |
3. Deploy tugagach bot o'zi `setWebhook`, buyruqlar va Web App menyu tugmasini sozlaydi.
4. Botga `/start` yuboring. Admin ID bilan `/admin` yoki «🛠 Admin Panel» tugmasi ochiladi.

> Bazani saqlash uchun `DB_PATH=/data/birbosbot.db` va Render Disk ishlating. Diskisiz (bepul reja) har deployda baza tozalanadi.

## Lokal ishga tushirish

```bash
pip install -r requirements.txt
# tizimda ffmpeg va libreoffice o'rnatilgan bo'lishi kerak
cp .env.example .env   # qiymatlarni to'ldiring va eksport qiling
# lokal test uchun HTTPS tunnel (masalan ngrok) kerak: BASE_URL=https://xxxx.ngrok.app
gunicorn app:app --workers 1 --threads 8 --timeout 180 --bind 0.0.0.0:10000
```

**Muhim:** doim `--workers 1`. Fon navbati (`ThreadPoolExecutor(max_workers=2)`), band-foydalanuvchi qulfi va update dublikat filtri xotirada saqlanadi.

## Majburiy va majburiy bo'lmagan kanallar

- Admin Panel → 📢 Kanallar orqali ikki turdagi kanal qo'shiladi: `required` va `optional`.
- Botni **kanalga admin qilib** qo'shing, aks holda `getChatMember` ishlamaydi.
- Obuna bloki ikkala turni **bir xil tugmalar** bilan ko'rsatadi, turi aytilmaydi.
- «✅ Obunani tekshirish» faqat `required` kanallarni tekshiradi.
- Tasdiqlangan foydalanuvchi `SUB_CACHE_TTL` soniya davomida qayta tekshirilmaydi.
- Kanalni tekshirib bo'lmasa (masalan bot admin emas) `SUB_FAIL_OPEN=1` bo'lsa o'tkazib yuboriladi.

## Xavfsizlik

- Admin faqat Telegram ID (`ADMIN_IDS` va bazadagi `admins` jadvali) orqali aniqlanadi. Oddiy foydalanuvchi `/admin` yozsa oddiy menyu chiqadi.
- Web App `initData` HMAC imzosi bilan tekshiriladi (`user.id`). Web App ichida «Ulash» / Server URL sozlamasi yo'q: u o'z backendiga nisbiy yo'l orqali ulanadi.
- Webhook ikki qatlam bilan himoyalangan: URL'dagi `WEBHOOK_SECRET` va `X-Telegram-Bot-Api-Secret-Token` sarlavhasi.
- Bloklangan foydalanuvchi bot va Web App'dan foydalana olmaydi.

## Instagram

`yt-dlp` ochiq Reels/Post/TV'larni yuklaydi. Instagram ko'pincha kirishni talab qiladi: brauzerdan `cookies.txt` eksport qilib, `IG_COOKIES_FILE` ga yo'lini bering. Telegram bot orqali yuboriladigan fayl chegarasi 50 MB.

## Limitlar

Telegram Bot API orqali botga yuklanadigan fayl 20 MB dan oshmaydi. Admin Panel → ⚙️ Rejimlar / Limitlar orqali krujok, GIF, teskari video davomiyligi va hujjat/fayl hajmini boshqarasiz.

## Fayllar

`app.py` (Flask) · `config.py` · `database.py` · `keyboards.py` · `handlers_user.py` · `handlers_admin.py` · `services.py` · `utils.py` · `templates/webapp.html` · `Dockerfile` · `requirements.txt` · `render.yaml` · `Procfile` · `.env.example`

Qo'shimcha admin qo'shish (bazadan): `INSERT INTO admins(user_id) VALUES (123456789);`
