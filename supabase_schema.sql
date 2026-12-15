-- BirBosBot jadvallari. Bot ishga tushganda ularni o'zi yaratadi,
-- bu faylni Supabase SQL Editor'da qo'lda ishga tushirish ixtiyoriy.
CREATE TABLE IF NOT EXISTS users(
    user_id BIGINT PRIMARY KEY, first_name TEXT DEFAULT '', username TEXT DEFAULT '',
    joined_at BIGINT, joined_day TEXT, last_active BIGINT,
    actions_total BIGINT DEFAULT 0, banned INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS daily_activity(
    day TEXT, user_id BIGINT, actions BIGINT DEFAULT 0, PRIMARY KEY(day, user_id));
CREATE TABLE IF NOT EXISTS feature_stats(
    day TEXT, feature TEXT, count BIGINT DEFAULT 0, PRIMARY KEY(day, feature));
CREATE TABLE IF NOT EXISTS channels(
    id SERIAL PRIMARY KEY, chat_ref TEXT UNIQUE, title TEXT, invite_link TEXT,
    kind TEXT NOT NULL CHECK (kind IN ('required','optional')));
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS admins(user_id BIGINT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS user_states(
    user_id BIGINT PRIMARY KEY, state TEXT, data TEXT, updated_at BIGINT);
CREATE INDEX IF NOT EXISTS idx_users_last_active ON users(last_active DESC);

-- Xavfsizlik: Supabase REST API (anon kalit) orqali jadvallarga kirishni yopish.
-- Bot to'g'ridan-to'g'ri Postgres'ga ulanadi va RLS'ni chetlab o'tadi.
ALTER TABLE users ENABLE ROW LEVEL SECURITY;
ALTER TABLE daily_activity ENABLE ROW LEVEL SECURITY;
ALTER TABLE feature_stats ENABLE ROW LEVEL SECURITY;
ALTER TABLE channels ENABLE ROW LEVEL SECURITY;
ALTER TABLE settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE admins ENABLE ROW LEVEL SECURITY;
ALTER TABLE user_states ENABLE ROW LEVEL SECURITY;
