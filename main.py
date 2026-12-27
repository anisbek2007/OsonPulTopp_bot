import os
import json
import time
import hmac
import hashlib
import sqlite3
import threading
from urllib.parse import parse_qsl

import requests
from flask import Flask, jsonify, request, send_from_directory

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "0") or 0)
WEBAPP_URL = os.getenv("WEBAPP_URL", "").strip()
DB_PATH = os.getenv("DB_PATH", "oson_pul_top.db")
PORT = int(os.getenv("PORT", "10000"))
REFERRAL_REQUIRED = 10
MIN_WITHDRAWAL = 10000  # so'm; adjust after funding/business rules are finalized
SPIN_REWARD_MIN = 100
SPIN_REWARD_MAX = 500

app = Flask(__name__, static_folder="static")


def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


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


def telegram_api(method, payload):
    if not BOT_TOKEN:
        return None
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/{method}",
            json=payload, timeout=15
        )
        return r.json()
    except requests.RequestException:
        return None


def verify_init_data(init_data):
    if not BOT_TOKEN or not init_data:
        return None
    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True))
        received_hash = pairs.pop("hash", "")
        auth_date = int(pairs.get("auth_date", "0"))
        if not received_hash or time.time() - auth_date > 86400:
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
    user = verify_init_data(init_data)
    if not user:
        return None
    with db() as con:
        con.execute(
            "INSERT OR IGNORE INTO users(user_id, username, first_name) VALUES(?,?,?)",
            (user["id"], user.get("username", ""), user.get("first_name", "Do‘st"))
        )
        con.execute(
            "UPDATE users SET username=?, first_name=? WHERE user_id=?",
            (user.get("username", ""), user.get("first_name", "Do‘st"), user["id"])
        )
        row = con.execute("SELECT * FROM users WHERE user_id=?", (user["id"],)).fetchone()
    return dict(row)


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
        return jsonify(error="Telegram orqali oching. Mini App ma'lumotlari tasdiqlanmadi."), 401
    return jsonify({
        "id": user["user_id"], "name": user["first_name"] or "Do‘st",
        "balance": user["balance"], "referrals": user["referrals"],
        "referral_required": REFERRAL_REQUIRED, "min_withdrawal": MIN_WITHDRAWAL
    })


@app.get("/api/tasks")
def tasks():
    user = get_user()
    if not user:
        return jsonify(error="Unauthorized"), 401
    with db() as con:
        rows = con.execute("SELECT id,title,description,reward,url FROM tasks WHERE active=1 ORDER BY id DESC").fetchall()
    return jsonify([dict(r) for r in rows])


@app.post("/api/tasks/<int:task_id>/claim")
def claim_task(task_id):
    user = get_user()
    if not user:
        return jsonify(error="Unauthorized"), 401
    with db() as con:
        task = con.execute("SELECT * FROM tasks WHERE id=? AND active=1", (task_id,)).fetchone()
        if not task:
            return jsonify(error="Vazifa topilmadi"), 404
        try:
            con.execute("INSERT INTO task_claims(user_id,task_id) VALUES(?,?)", (user["user_id"], task_id))
        except sqlite3.IntegrityError:
            return jsonify(error="Bu vazifa uchun so‘rov yuborilgansiz"), 409
    return jsonify(message="Vazifa tekshiruvga yuborildi. Admin tasdiqlagach balansga qo‘shiladi.")


@app.post("/api/spin")
def spin():
    user = get_user()
    if not user:
        return jsonify(error="Unauthorized"), 401
    from datetime import date
    today = date.today().isoformat()
    import random
    reward = random.choice([100, 150, 200, 250, 300, 400, 500])
    with db() as con:
        row = con.execute("SELECT last_spin FROM users WHERE user_id=?", (user["user_id"],)).fetchone()
        if row["last_spin"] == today:
            return jsonify(error="Bugungi bonusni olib bo‘lgansiz."), 409
        con.execute("UPDATE users SET balance=balance+?, last_spin=? WHERE user_id=?",
                    (reward, today, user["user_id"]))
    return jsonify(reward=reward, message=f"{reward} so‘m balansingizga qo‘shildi!")


@app.post("/api/withdraw")
def withdraw():
    user = get_user()
    if not user:
        return jsonify(error="Unauthorized"), 401
    data = request.get_json(silent=True) or {}
    try:
        amount = int(data.get("amount", 0))
    except (ValueError, TypeError):
        return jsonify(error="Miqdor noto‘g‘ri"), 400
    card = str(data.get("card", "")).replace(" ", "")
    if amount < MIN_WITHDRAWAL:
        return jsonify(error=f"Eng kam yechish miqdori {MIN_WITHDRAWAL:,} so‘m".replace(",", " ")), 400
    if not card.isdigit() or len(card) not in (16, 19):
        return jsonify(error="Karta raqamini tekshiring"), 400
    with db() as con:
        row = con.execute("SELECT balance,referrals FROM users WHERE user_id=?", (user["user_id"],)).fetchone()
        if row["referrals"] < REFERRAL_REQUIRED:
            return jsonify(error=f"Pul yechish uchun {REFERRAL_REQUIRED} ta do‘st taklif qilishingiz kerak."), 403
        if amount > row["balance"]:
            return jsonify(error="Balans yetarli emas"), 400
        con.execute("UPDATE users SET balance=balance-? WHERE user_id=?", (amount, user["user_id"]))
        cur = con.execute(
            "INSERT INTO withdrawals(user_id,amount,card) VALUES(?,?,?)",
            (user["user_id"], amount, card)
        )
        wid = cur.lastrowid
    if ADMIN_ID:
        telegram_api("sendMessage", {
            "chat_id": ADMIN_ID,
            "text": f"💳 Yangi pul yechish so‘rovi #{wid}\nUser: {user['user_id']}\nMiqdor: {amount:,} so‘m\nKarta: {card}\nHolat: pending".replace(",", " ")
        })
    return jsonify(message="So‘rov adminga yuborildi. Tekshiruvdan so‘ng to‘lov amalga oshiriladi.", request_id=wid)


@app.get("/api/referral")
def referral():
    user = get_user()
    if not user:
        return jsonify(error="Unauthorized"), 401
    bot_username = os.getenv("BOT_USERNAME", "OsonPulTopp_bot").lstrip("@")
    return jsonify(link=f"https://t.me/{bot_username}?start=ref_{user['id']}")


def bot_polling():
    """Minimal /start handler. Telegram bot polling runs alongside the Flask web server."""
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
                with db() as con:
                    con.execute(
                        "INSERT OR IGNORE INTO users(user_id,username,first_name) VALUES(?,?,?)",
                        (uid, tg_user.get("username", ""), tg_user.get("first_name", "Do‘st"))
                    )
                    if referrer and referrer != uid:
                        new_user = con.execute("SELECT referred_by FROM users WHERE user_id=?", (uid,)).fetchone()
                        if new_user and new_user["referred_by"] is None:
                            exists = con.execute("SELECT user_id FROM users WHERE user_id=?", (referrer,)).fetchone()
                            if exists:
                                con.execute("UPDATE users SET referred_by=? WHERE user_id=?", (referrer, uid))
                                con.execute("UPDATE users SET referrals=referrals+1 WHERE user_id=?", (referrer,))
                keyboard = None
                if WEBAPP_URL:
                    keyboard = {"inline_keyboard": [[{
                        "text": "🚀 Oson pul top ilovasini ochish",
                        "web_app": {"url": WEBAPP_URL}
                    }]]}
                telegram_api("sendMessage", {
                    "chat_id": chat_id,
                    "text": "Assalomu alaykum! 💰 Oson pul top ilovasiga xush kelibsiz.",
                    "reply_markup": keyboard
                })
        except Exception as exc:
            print("Bot polling xatosi:", exc)
            time.sleep(3)


init_db()
if BOT_TOKEN:
    threading.Thread(target=bot_polling, daemon=True).start()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=PORT)
