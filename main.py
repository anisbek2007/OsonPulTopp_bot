import os
import json
import time
import hmac
import hashlib
import sqlite3
import threading
import random
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl

import requests
from flask import Flask, jsonify, request, send_from_directory

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "0") or 0)
WEBAPP_URL = os.getenv("WEBAPP_URL", "").strip()
DB_PATH = os.getenv("DB_PATH", "oson_pul_top.db")
PORT = int(os.getenv("PORT", "10000"))

# Loyihaning mukofot va yechib olish qoidalari
REFERRAL_REQUIRED = 11
MIN_WITHDRAWAL = 300000
DAILY_BONUS = 100
SPIN_COOLDOWN_DAYS = 7

app = Flask(__name__, static_folder="static")


def now_utc():
    return datetime.now(timezone.utc)


def iso_now():
    return now_utc().isoformat()


def parse_dt(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def db():
    con = sqlite3.connect(DB_PATH, timeout=20)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def add_column_if_missing(con, table, column, definition):
    columns = {row["name"] for row in con.execute(f"PRAGMA table_info({table})")}
    if column not in columns:
        con.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def init_db():
    with db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT,
            balance INTEGER NOT NULL DEFAULT 0, referrals INTEGER NOT NULL DEFAULT 0,
            referred_by INTEGER, last_spin TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS withdrawals (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, amount INTEGER,
            card TEXT, status TEXT DEFAULT 'pending', created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, description TEXT,
            reward INTEGER NOT NULL DEFAULT 0, url TEXT, active INTEGER NOT NULL DEFAULT 1
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS task_claims (
            user_id INTEGER, task_id INTEGER, status TEXT DEFAULT 'pending',
            PRIMARY KEY(user_id, task_id)
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL, kind TEXT NOT NULL, amount INTEGER NOT NULL,
            description TEXT, created_at TEXT NOT NULL
        )""")
        # Eski bazani o'chirmasdan yangi maydonlarni qo'shish.
        add_column_if_missing(con, "users", "last_spin_at", "TEXT")
        add_column_if_missing(con, "users", "spin_extra", "INTEGER NOT NULL DEFAULT 0")
        add_column_if_missing(con, "users", "last_daily_bonus", "TEXT")
        add_column_if_missing(con, "users", "full_name", "TEXT")
        con.execute("CREATE INDEX IF NOT EXISTS idx_transactions_user ON transactions(user_id, id DESC)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_users_balance ON users(balance DESC)")


def record_transaction(con, user_id, kind, amount, description):
    con.execute(
        "INSERT INTO transactions(user_id,kind,amount,description,created_at) VALUES(?,?,?,?,?)",
        (user_id, kind, int(amount), description, iso_now())
    )


def telegram_api(method, payload):
    if not BOT_TOKEN:
        return None
    try:
        response = requests.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/{method}",
            json=payload, timeout=15
        )
        return response.json()
    except requests.RequestException:
        return None


def verify_init_data(init_data):
    if not BOT_TOKEN or not init_data:
        return None
    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True))
        received_hash = pairs.pop("hash", "")
        auth_date = int(pairs.get("auth_date", "0"))
        if not received_hash or time.time() - auth_date > 86400 or auth_date > time.time() + 60:
            return None
        data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
        secret_key = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
        calculated = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calculated, received_hash):
            return None
        user = json.loads(pairs.get("user", "{}"))
        return user if user.get("id") else None
    except (ValueError, TypeError, json.JSONDecodeError):
        return None


def get_user():
    init_data = request.headers.get("X-Telegram-Init-Data", "")
    telegram_user = verify_init_data(init_data)
    if not telegram_user:
        return None
    uid = int(telegram_user["id"])
    first_name = telegram_user.get("first_name", "Do‘st")
    username = telegram_user.get("username", "")
    with db() as con:
        con.execute(
            "INSERT OR IGNORE INTO users(user_id,username,first_name,full_name) VALUES(?,?,?,?)",
            (uid, username, first_name, first_name)
        )
        con.execute(
            "UPDATE users SET username=?, first_name=?, full_name=? WHERE user_id=?",
            (username, first_name, first_name, uid)
        )
        row = con.execute("SELECT * FROM users WHERE user_id=?", (uid,)).fetchone()
    return dict(row)


def unauthorized():
    return jsonify(error="Telegram ilovasini bot ichidan oching. Foydalanuvchi tasdiqlanmadi."), 401


@app.get("/")
def home():
    return send_from_directory("static", "index.html")


@app.get("/<path:path>")
def static_files(path):
    return send_from_directory("static", path)


@app.get("/api/me")
def me():
    user = get_user()
    if not user:
        return unauthorized()
    uid = user["user_id"]
    with db() as con:
        rank = con.execute(
            "SELECT COUNT(*) + 1 AS rank FROM users WHERE balance > (SELECT balance FROM users WHERE user_id=?)",
            (uid,)
        ).fetchone()["rank"]
    last_daily = user.get("last_daily_bonus")
    daily_claimed = bool(last_daily and last_daily[:10] == now_utc().date().isoformat())
    last_spin = parse_dt(user.get("last_spin_at"))
    if last_spin:
        next_spin = last_spin + timedelta(days=SPIN_COOLDOWN_DAYS)
        spin_available = now_utc() >= next_spin or bool(user.get("spin_extra"))
        spin_wait = max(0, int((next_spin - now_utc()).total_seconds())) if now_utc() < next_spin and not user.get("spin_extra") else 0
    else:
        spin_available, spin_wait = True, 0
    return jsonify({
        "id": uid, "name": user.get("first_name") or "Do‘st",
        "balance": user["balance"], "referrals": user["referrals"],
        "referral_required": REFERRAL_REQUIRED, "min_withdrawal": MIN_WITHDRAWAL,
        "rank": rank, "daily_bonus": DAILY_BONUS, "daily_claimed": daily_claimed,
        "spin_available": spin_available, "spin_extra": bool(user.get("spin_extra")),
        "spin_wait_seconds": spin_wait
    })


@app.get("/api/tasks")
def tasks():
    user = get_user()
    if not user:
        return unauthorized()
    with db() as con:
        rows = con.execute(
            "SELECT id,title,description,reward,url FROM tasks WHERE active=1 ORDER BY id DESC"
        ).fetchall()
    return jsonify([dict(row) for row in rows])


@app.post("/api/tasks/<int:task_id>/claim")
def claim_task(task_id):
    user = get_user()
    if not user:
        return unauthorized()
    with db() as con:
        task = con.execute("SELECT * FROM tasks WHERE id=? AND active=1", (task_id,)).fetchone()
        if not task:
            return jsonify(error="Vazifa topilmadi"), 404
        try:
            con.execute(
                "INSERT INTO task_claims(user_id,task_id) VALUES(?,?)",
                (user["user_id"], task_id)
            )
        except sqlite3.IntegrityError:
            return jsonify(error="Bu vazifa uchun oldin so‘rov yuborgansiz"), 409
    return jsonify(message="Vazifa tekshiruvga yuborildi. Admin tasdiqlagach balansga qo‘shiladi.")


@app.post("/api/daily-bonus")
def daily_bonus():
    user = get_user()
    if not user:
        return unauthorized()
    today = now_utc().date().isoformat()
    with db() as con:
        row = con.execute(
            "SELECT last_daily_bonus FROM users WHERE user_id=?", (user["user_id"],)
        ).fetchone()
        if row["last_daily_bonus"] and row["last_daily_bonus"][:10] == today:
            return jsonify(error="Bugungi kunlik bonusni olib bo‘lgansiz."), 409
        con.execute(
            "UPDATE users SET balance=balance+?, last_daily_bonus=? WHERE user_id=?",
            (DAILY_BONUS, iso_now(), user["user_id"])
        )
        record_transaction(con, user["user_id"], "bonus", DAILY_BONUS, "Kunlik bonus")
    return jsonify(message=f"{DAILY_BONUS:,} so‘m kunlik bonus balansingizga qo‘shildi!".replace(",", " "),
                    reward=DAILY_BONUS)


def choose_spin_result():
    # Ehtimollar jami 100%: katta sovrin 3%, qayta aylantirish 7%.
    outcomes = [
        ("50", 50, 30),
        ("100", 100, 25),
        ("200", 200, 20),
        ("500", 500, 15),
        ("5000", 5000, 3),
        ("extra", 0, 7),
    ]
    picked = random.choices(outcomes, weights=[x[2] for x in outcomes], k=1)[0]
    return picked[0], picked[1]


@app.post("/api/spin")
def spin():
    user = get_user()
    if not user:
        return unauthorized()
    uid = user["user_id"]
    with db() as con:
        # Transaction lock: parallel requests cannot spend the same spin twice.
        con.execute("BEGIN IMMEDIATE")
        row = con.execute(
            "SELECT last_spin_at,spin_extra FROM users WHERE user_id=?", (uid,)
        ).fetchone()
        last_spin = parse_dt(row["last_spin_at"])
        now = now_utc()
        has_extra = bool(row["spin_extra"])
        weekly_available = last_spin is None or now >= last_spin + timedelta(days=SPIN_COOLDOWN_DAYS)
        if not weekly_available and not has_extra:
            next_spin = last_spin + timedelta(days=SPIN_COOLDOWN_DAYS)
            seconds = max(1, int((next_spin - now).total_seconds()))
            con.rollback()
            return jsonify(error="Haftalik aylantirish imkoniyati tugagan.", next_spin_seconds=seconds), 409

        if has_extra:
            # Avval yutilgan qo‘shimcha aylantirish ishlatiladi.
            con.execute("UPDATE users SET spin_extra=0 WHERE user_id=?", (uid,))
        else:
            con.execute(
                "UPDATE users SET last_spin_at=?,spin_extra=0 WHERE user_id=?",
                (now.isoformat(), uid)
            )

        result, reward = choose_spin_result()
        if result == "extra":
            con.execute("UPDATE users SET spin_extra=1 WHERE user_id=?", (uid,))
            message = "🎡 Yana aylantirish imkoniyati yutdingiz! Yana bir marta aylantiring."
        else:
            con.execute("UPDATE users SET balance=balance+? WHERE user_id=?", (reward, uid))
            record_transaction(con, uid, "spin", reward, f"Baraban mukofoti: {reward} so‘m")
            message = f"Tabriklaymiz! {reward:,} so‘m balansingizga qo‘shildi!".replace(",", " ")
        con.commit()
    return jsonify(result=result, reward=reward, extra=(result == "extra"), message=message)



@app.get("/api/referral")
def referral():
    user = get_user()
    if not user:
        return unauthorized()

    bot_username = os.getenv("BOT_USERNAME", "OsonPulTopp_bot").lstrip("@")
    user_id = user["user_id"]

    link = f"https://t.me/{bot_username}?start=ref_{user_id}"
    return jsonify(link=link)



@app.get("/api/leaderboard")
def leaderboard():
    user = get_user()
    if not user:
        return unauthorized()
    with db() as con:
        rows = con.execute(
            """SELECT user_id,username,first_name,balance,referrals
               FROM users ORDER BY balance DESC, referrals DESC, user_id ASC LIMIT 100"""
        ).fetchall()
        rank = con.execute(
            "SELECT COUNT(*)+1 AS rank FROM users WHERE balance > (SELECT balance FROM users WHERE user_id=?)",
            (user["user_id"],)
        ).fetchone()["rank"]
    items = []
    for index, row in enumerate(rows, 1):
        if row["user_id"] == user["user_id"]:
            name = row["first_name"] or "Siz"
        else:
            name = row["first_name"] or (("@" + row["username"]) if row["username"] else "Foydalanuvchi")
        items.append({
            "rank": index, "name": name, "balance": row["balance"],
            "referrals": row["referrals"], "is_me": row["user_id"] == user["user_id"]
        })
    return jsonify(items=items, my_rank=rank)


@app.get("/api/transactions")
def transactions():
    user = get_user()
    if not user:
        return unauthorized()
    with db() as con:
        rows = con.execute(
            """SELECT kind,amount,description,created_at FROM transactions
               WHERE user_id=? ORDER BY id DESC LIMIT 100""",
            (user["user_id"],)
        ).fetchall()
        withdrawals = con.execute(
            """SELECT amount,status,created_at FROM withdrawals
               WHERE user_id=? ORDER BY id DESC LIMIT 100""",
            (user["user_id"],)
        ).fetchall()
    items = [dict(row) for row in rows]
    for row in withdrawals:
        items.append({
            "kind": "withdrawal", "amount": -int(row["amount"]),
            "description": "Pul yechish — " + str(row["status"]),
            "created_at": row["created_at"]
        })
    items.sort(key=lambda item: item.get("created_at") or "", reverse=True)
    return jsonify(items=items[:100])


@app.post("/api/withdraw")
def withdraw():
    user = get_user()
    if not user:
        return unauthorized()
    data = request.get_json(silent=True) or {}
    try:
        amount = int(data.get("amount", 0))
    except (ValueError, TypeError):
        return jsonify(error="Miqdor noto‘g‘ri"), 400
    card = str(data.get("card", "")).replace(" ", "").replace("-", "")
    if amount < MIN_WITHDRAWAL:
        return jsonify(error=f"Eng kam yechish miqdori {MIN_WITHDRAWAL:,} so‘m".replace(",", " ")), 400
    if not card.isdigit() or len(card) not in (16, 19):
        return jsonify(error="Karta raqamini tekshiring"), 400
    with db() as con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute(
            "SELECT balance,referrals FROM users WHERE user_id=?", (user["user_id"],)
        ).fetchone()
        if row["referrals"] < REFERRAL_REQUIRED:
            con.rollback()
            return jsonify(error=f"Pul yechish uchun kamida {REFERRAL_REQUIRED} ta taklif kerak."), 403
        if amount > row["balance"]:
            con.rollback()
            return jsonify(error="Balans yetarli emas"), 400
        con.execute("UPDATE users SET balance=balance-? WHERE user_id=?", (amount, user["user_id"]))
        cur = con.execute(
            "INSERT INTO withdrawals(user_id,amount,card) VALUES(?,?,?)",
            (user["user_id"], amount, card)
        )
        wid = cur.lastrowid
        con.commit()
    if ADMIN_ID:
        telegram_api("sendMessage", {
            "chat_id": ADMIN_ID,
            "text": f"💳 Yangi pul yechish so‘rovi #{wid}\nUser: {user['user_id']}\nMiqdor: {amount:,} so‘m\nKarta: {card}\nHolat: pending".replace(",", " ")
        })
    return jsonify(message="So‘rov adminga yuborildi. To‘lov admin tekshiruvidan keyin amalga oshiriladi.",
                    request_id=wid)


def bot_polling():
    if not BOT_TOKEN:
        print("BOT_TOKEN kiritilmagan: bot polling ishga tushmadi.")
        return
    offset = None
    while True:
        try:
            params = {"timeout": 25}
            if offset is not None:
                params["offset"] = offset
            response = requests.get(
                f"https://api.telegram.org/bot{BOT_TOKEN}/getUpdates",
                params=params, timeout=35
            ).json()
            for update in response.get("result", []):
                offset = update["update_id"] + 1
                msg = update.get("message") or update.get("edited_message")
                if not msg or not msg.get("text", "").startswith("/start"):
                    continue
                chat_id = msg["chat"]["id"]
                parts = msg["text"].split(maxsplit=1)
                referrer = None
                if len(parts) > 1 and parts[1].startswith("ref_"):
                    try:
                        referrer = int(parts[1][4:])
                    except ValueError:
                        pass
                tg_user = msg.get("from", {})
                uid = tg_user.get("id")
                if not uid:
                    continue
                with db() as con:
                    con.execute(
                        "INSERT OR IGNORE INTO users(user_id,username,first_name,full_name) VALUES(?,?,?,?)",
                        (uid, tg_user.get("username", ""), tg_user.get("first_name", "Do‘st"),
                         tg_user.get("first_name", "Do‘st"))
                    )
                    if referrer and referrer != uid:
                        new_user = con.execute(
                            "SELECT referred_by FROM users WHERE user_id=?", (uid,)
                        ).fetchone()
                        exists = con.execute(
                            "SELECT user_id FROM users WHERE user_id=?", (referrer,)
                        ).fetchone()
                        if new_user and new_user["referred_by"] is None and exists:
                            con.execute("UPDATE users SET referred_by=? WHERE user_id=?", (referrer, uid))
                            con.execute("UPDATE users SET referrals=referrals+1 WHERE user_id=?", (referrer,))
                keyboard = None
                if WEBAPP_URL:
                    keyboard = {"inline_keyboard": [[{
                        "text": "🚀 OsonPulTopp ilovasini ochish",
                        "web_app": {"url": WEBAPP_URL}
                    }]]}
                telegram_api("sendMessage", {
                    "chat_id": chat_id,
                    "text": "Assalomu alaykum! 💰 OsonPulTopp ilovasiga xush kelibsiz.",
                    "reply_markup": keyboard
                })
        except Exception as exc:
            print("Bot polling xatosi:", exc)
            time.sleep(3)


init_db()
# Render/Gunicorn bir nechta worker ishga tushirsa, har bir workerda polling boshlanmasligi uchun
# pollingni faqat alohida BOT_POLLING=1 qilib yoqish mumkin. Eski sozlama saqlanadi.
if BOT_TOKEN and os.getenv("BOT_POLLING", "1") == "1":
    threading.Thread(target=bot_polling, daemon=True).start()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=PORT)
