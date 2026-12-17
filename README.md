# 🤖 BirBosBot (@BirBosBot)

Flask + Gunicorn + Webhook asosidagi Telegram bot va Mini App (Web App). Baza: **Render PostgreSQL**. Video/audio, rasm/stiker, hujjat → PDF, QR va Instagram yuklash; Button-First FSM va to'liq Admin Panel.

## 1. Render'da baza va servis

`render.yaml` Blueprint'i ikkalasini birga yaratadi:

- `birbosbot-db` — Render PostgreSQL. `DATABASE_URL` unga avtomatik bog'lanadi (qo'lda kiritish shart emas).
- `birbosbot` — Docker Web Service.

Jadvallarni yaratish shart emas: bot ishga tushganda ularni o'zi yaratadi.

> **Eslatma:** Render'ning bepul Postgres'i 30 kundan keyin muddati tugaydi. Ma'lumotlar uchun paid plan tanlang yoki muntazam zaxira oling (pastda).

## 2. Muhit o'zgaruvchilari

| Nomi | Izoh |
|---|---|
| `BOT_TOKEN` | @BotFather tokeni (qo'lda) |
| `ADMIN_IDS` | Admin Telegram ID'lari, vergul bilan (qo'lda) |
| `DATABASE_URL` | Blueprint orqali `birbosbot-db` dan avtomatik |
| `DB_SSLMODE` | `prefer` (Render ichki ulanishi uchun) |
| `WEBHOOK_SECRET` | tasodifiy matn (Blueprint o'zi yaratadi) |
| `BOT_USERNAME` | `BirBosBot` |
| `BASE_URL` | Render'da `RENDER_EXTERNAL_URL` avtomatik olinadi |

Deploy tugagach bot o'zi `setWebhook`, buyruqlar va Web App menyu tugmasini sozlaydi. Botga `/start` yuboring; admin ID bilan «🛠 Admin Panel» ochiladi.

## 3. Zaxira (eksport) va tiklash

- **Eksport:** Admin Panel → 💾 Baza eksporti. Bot barcha jadvallarning JSON zaxirasini tayyorlab, admin chatiga yuboradi.
- **Tiklash:** yangi bazaga yoki serverga o'tganda, `DATABASE_URL` yangi bazaga yo'naltirilgan holda:

```bash
python restore.py birbosbot-backup-XXXX.json
```

Skript tarkibni ko'rsatadi va tasdiqlashni so'raydi. Tiklash mavjud ma'lumotlarni zaxira bilan almashtiradi.

Zaxira JSON formatda bo'lgani uchun Postgres versiyasiga yoki hosting provayderiga bog'liq emas.

## Lokal ishga tushirish

```bash
pip install -r requirements.txt     # tizimda ffmpeg va libreoffice ham kerak
# .env.example dagi qiymatlarni eksport qiling (DATABASE_URL ni ham)
# lokal test uchun HTTPS tunnel kerak: BASE_URL=https://xxxx.ngrok.app
gunicorn app:app --workers 1 --threads 8 --timeout 180 --bind 0.0.0.0:10000
```

**Muhim:** doim `--workers 1`. Fon navbati (`ThreadPoolExecutor(max_workers=2)`), band-foydalanuvchi qulfi va update dublikat filtri xotirada saqlanadi. Baza ulanishlari soni `DB_POOL_SIZE` (standart 8) bilan cheklanadi.

## Majburiy va majburiy bo'lmagan kanallar

- Admin Panel → 📢 Kanallar orqali `required` va `optional` kanallar qo'shiladi.
- Botni **kanalga admin qilib** qo'shing, aks holda `getChatMember` ishlamaydi.
- Obuna bloki ikkala turni **bir xil tugmalar** bilan ko'rsatadi, turi aytilmaydi.
- «✅ Obunani tekshirish» faqat `required` kanallarni tekshiradi.
- Obuna **har bir xabar, tugma va Web App so'rovida** Telegramdan jonli tekshiriladi (kesh yo'q). Foydalanuvchi kanaldan chiqsa — keyingi harakatidayoq qayta obuna so'raladi.
- Bot kanalda admin bo'lsa, foydalanuvchi kanaldan chiqqan zahoti (`chat_member` update) botga obuna xabari yuboriladi.
- Kanalni tekshirib bo'lmasa (masalan bot admin emas) `SUB_FAIL_OPEN=1` bo'lsa o'tkazib yuboriladi (tavsiya: `0`).

## Xavfsizlik

- Admin faqat Telegram ID (`ADMIN_IDS` va bazadagi `admins` jadvali) orqali aniqlanadi. Oddiy foydalanuvchi `/admin` yozsa oddiy menyu chiqadi.
- Web App `initData` HMAC imzosi bilan tekshiriladi (`user.id`). Web App ichida «Ulash» / Server URL sozlamasi yo'q.
- Webhook ikki qatlam bilan himoyalangan: URL'dagi `WEBHOOK_SECRET` va `X-Telegram-Bot-Api-Secret-Token` sarlavhasi.
- Bloklangan foydalanuvchi bot va Web App'dan foydalana olmaydi.
- Zaxira fayli foydalanuvchilar ma'lumotlarini o'z ichiga oladi. Uni xavfsiz joyda saqlang va ommaga ochiq joyga yuklamang.

## Instagram

`yt-dlp` ochiq Reels/Post/TV'larni yuklaydi. Instagram ko'pincha kirishni talab qiladi: brauzerdan `cookies.txt` eksport qilib, `IG_COOKIES_FILE` ga yo'lini bering. Telegram orqali yuboriladigan fayl chegarasi 50 MB.

## Xotira nazorati va tozalash

Render bepul Postgres'i 1 GB. Bot baza hajmini nazorat qiladi:

- **Ogohlantirish:** hajm `DB_WARN_MB` (standart 700 MB) ga yetsa, adminlarga xabar boradi (kuniga bir martadan ko'p emas).
- **Avto tozalash:** haftada bir marta, yoki hajm chegaraga yetganda ishlaydi. Admin Panel → 🧹 Xotira → «Avto tozalash» tugmasi bilan o'chirish/yoqish mumkin.
- **Qo'lda tozalash:** Admin Panel → 🧹 Xotira → «Hozir tozalash».
- **Nimalar tozalanadi:** `saqlash muddati` (standart 90 kun, 30–365 oralig'ida o'zgartiriladi) dan eski kunlik statistika (`daily_activity`) va eskirgan vaqtinchalik holatlar (`user_states`). Jadvallar keyin `VACUUM FULL` bilan ixchamlanadi, shunda hajm haqiqatan kamayadi.
- **Nimalarga tegilmaydi:** `users` (foydalanuvchilar), `channels`, `settings`, `admins`, `feature_stats` (umumiy statistika).

Muhit o'zgaruvchilari: `DB_WARN_MB=700`, `DB_LIMIT_MB=1024`.

> **Eslatma:** `VACUUM FULL` qisqa vaqtga kunlik statistika va holat jadvallarini bloklaydi (bir necha soniya). Foydalanuvchilar ma'lumotlariga ta'siri yo'q.
> **Eslatma:** avto tozalash bot ishlayotgan vaqtda tekshiriladi. Render bepul servisi uzoq vaqt so'rovsiz turganda uxlashi mumkin. Shu sababli tekshiruv bot faol bo'lganda bajariladi.

## Limitlar

Telegram Bot API orqali botga yuklanadigan fayl 20 MB dan oshmaydi. Admin Panel → ⚙️ Rejimlar / Limitlar orqali krujok, GIF, teskari video davomiyligi va hujjat/fayl hajmini boshqarasiz.

## Fayllar

`app.py` · `config.py` · `database.py` (PostgreSQL, eksport/import, tozalash) · `maintenance.py` (hajm nazorati, avto tozalash) · `restore.py` (zaxiradan tiklash) · `keyboards.py` · `handlers_user.py` · `handlers_admin.py` · `services.py` · `utils.py` · `templates/webapp.html` · `Dockerfile` · `requirements.txt` · `render.yaml` · `Procfile` · `.env.example`

Qo'shimcha admin qo'shish: `INSERT INTO admins(user_id) VALUES (123456789);` (Render → birbosbot-db → Connect → psql yoki External URL orqali).
