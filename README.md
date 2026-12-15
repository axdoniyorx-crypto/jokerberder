# 🤖 BirBosBot (@BirBosBot)

Flask + Gunicorn + Webhook asosidagi Telegram bot va Mini App (Web App). Baza: **Supabase (PostgreSQL)**. Video/audio, rasm/stiker, hujjat → PDF, QR va Instagram yuklash; Button-First FSM va to'liq Admin Panel.

## 1. Supabase'ni sozlash

1. [supabase.com](https://supabase.com) → **New project** yarating (parolni eslab qoling).
2. Loyiha ichida yuqoridagi **Connect** tugmasini bosing → **Session pooler** havolasini nusxalang:
   `postgresql://postgres.PROJECTREF:[YOUR-PASSWORD]@aws-0-REGION.pooler.supabase.com:5432/postgres`
3. `[YOUR-PASSWORD]` o'rniga parolni qo'ying. Parolda `@ # / : ? %` kabi belgilar bo'lsa, ularni URL-kodlang (masalan `@` → `%40`) yoki oddiyroq parol tanlang.
4. Jadvallarni yaratish shart emas: bot ishga tushganda ularni o'zi yaratadi. Xohlasangiz `supabase_schema.sql` ni **SQL Editor**'da qo'lda ishga tushirishingiz mumkin.

> **Nima uchun Session pooler?** Render (bepul reja) IPv4 ishlatadi, Supabase'ning "Direct connection" manzili esa IPv6. Direct manzil Render'da ulanmaydi. Pooler IPv4 bilan ishlaydi.

> **Xavfsizlik:** barcha jadvallarda RLS yoqiladi, shuning uchun Supabase REST API (anon kalit) orqali ma'lumotlarga kirib bo'lmaydi. Bot to'g'ridan-to'g'ri Postgres'ga ulanadi.

## 2. Render'ga joylash

1. Kodni GitHub'ga yuklang, Render'da **New → Blueprint** (yoki Docker Web Service) tanlang.
2. Muhit o'zgaruvchilari:

| Nomi | Izoh |
|---|---|
| `BOT_TOKEN` | @BotFather tokeni |
| `BOT_USERNAME` | `BirBosBot` |
| `ADMIN_IDS` | Admin Telegram ID'lari (vergul bilan) |
| `DATABASE_URL` | Supabase **Session pooler** havolasi |
| `WEBHOOK_SECRET` | tasodifiy matn (Blueprint o'zi yaratadi) |
| `BASE_URL` | Render'da `RENDER_EXTERNAL_URL` avtomatik olinadi |

3. Deploy tugagach bot o'zi `setWebhook`, buyruqlar va Web App menyu tugmasini sozlaydi.
4. Botga `/start` yuboring. Admin ID bilan «🛠 Admin Panel» tugmasi ochiladi.

Disk kerak emas: ma'lumotlar Supabase'da saqlanadi va deploylardan keyin ham yo'qolmaydi.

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
- Tasdiqlangan foydalanuvchi `SUB_CACHE_TTL` soniya davomida qayta tekshirilmaydi.
- Kanalni tekshirib bo'lmasa (masalan bot admin emas) `SUB_FAIL_OPEN=1` bo'lsa o'tkazib yuboriladi.

## Xavfsizlik

- Admin faqat Telegram ID (`ADMIN_IDS` va bazadagi `admins` jadvali) orqali aniqlanadi. Oddiy foydalanuvchi `/admin` yozsa oddiy menyu chiqadi.
- Web App `initData` HMAC imzosi bilan tekshiriladi (`user.id`). Web App ichida «Ulash» / Server URL sozlamasi yo'q.
- Webhook ikki qatlam bilan himoyalangan: URL'dagi `WEBHOOK_SECRET` va `X-Telegram-Bot-Api-Secret-Token` sarlavhasi.
- Bloklangan foydalanuvchi bot va Web App'dan foydalana olmaydi.

## Instagram

`yt-dlp` ochiq Reels/Post/TV'larni yuklaydi. Instagram ko'pincha kirishni talab qiladi: brauzerdan `cookies.txt` eksport qilib, `IG_COOKIES_FILE` ga yo'lini bering. Telegram orqali yuboriladigan fayl chegarasi 50 MB.

## Limitlar

Telegram Bot API orqali botga yuklanadigan fayl 20 MB dan oshmaydi. Admin Panel → ⚙️ Rejimlar / Limitlar orqali krujok, GIF, teskari video davomiyligi va hujjat/fayl hajmini boshqarasiz.

## Fayllar

`app.py` · `config.py` · `database.py` (Supabase/Postgres) · `keyboards.py` · `handlers_user.py` · `handlers_admin.py` · `services.py` · `utils.py` · `templates/webapp.html` · `supabase_schema.sql` · `Dockerfile` · `requirements.txt` · `render.yaml` · `Procfile` · `.env.example`

Qo'shimcha admin qo'shish (Supabase SQL Editor'da): `INSERT INTO admins(user_id) VALUES (123456789);`
