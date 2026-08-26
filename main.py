import os
import sqlite3
import secrets
import asyncio
from typing import Optional
from fastapi import FastAPI, Request, Depends, HTTPException, status, Form
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
from telegram.ext import Application, CommandHandler, ContextTypes

# ⚠️ ضع توكن البوت الخاص بك هنا
BOT_TOKEN = os.getenv("BOT_TOKEN", "8474806341:AAFfaMvXLLp0AkOR4c2rcAGqd7Qh9ZcXMM4")

DB_FILE = "casino.db"

def init_db():
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            telegram_id INTEGER PRIMARY KEY,
            username TEXT,
            balance REAL DEFAULT 0.0,
            daily_spent REAL DEFAULT 0.0,
            is_frozen INTEGER DEFAULT 0
        )
    ''')
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS scratch_cards (
            code TEXT PRIMARY KEY,
            game TEXT,
            spins INTEGER,
            is_used INTEGER DEFAULT 0
        )
    ''')
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT
        )
    ''')
    cursor.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('win_rate', '30')")
    conn.commit()
    conn.close()

init_db()

app = FastAPI()
templates = Jinja2Templates(directory="templates")
security = HTTPBasic()

def authenticate_admin(credentials: HTTPBasicCredentials = Depends(security)):
    correct_username = secrets.compare_digest(credentials.username, "admin")
    correct_password = secrets.compare_digest(credentials.password, "abode123")
    if not (correct_username and correct_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="بيانات الدخول غير صحيحة",
            headers={"WWW-Authenticate": "Basic"},
        )
    return credentials.username

# Web App Routes
@app.get("/", response_class=HTMLResponse)
async def serve_casino(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})

@app.get("/admin", response_class=HTMLResponse)
async def serve_admin(request: Request, username: str = Depends(authenticate_admin)):
    return templates.TemplateResponse("admin.html", {"request": request})

# API Routes
@app.get("/api/user/{user_id}")
def get_user(user_id: int):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT telegram_id, username, balance, daily_spent, is_frozen FROM users WHERE telegram_id = ?", (user_id,))
    row = c.fetchone()
    conn.close()
    if row:
        return {"telegram_id": row[0], "username": row[1], "balance": row[2], "daily_spent": row[3], "is_frozen": row[4]}
    return {"error": "User not found"}

# AUTO DEPOSIT API (إيداع تلقائي)
@app.post("/api/user/auto-deposit")
async def auto_deposit(user_id: int = Form(...), amount: float = Form(...)):
    if amount <= 0:
        return JSONResponse({"status": "error", "message": "المبلغ غير صالـح"}, status_code=400)
    
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT is_frozen FROM users WHERE telegram_id = ?", (user_id,))
    user = c.fetchone()
    if not user:
        conn.close()
        return JSONResponse({"status": "error", "message": "المستخدم غير موجود"}, status_code=404)
    if user[0] == 1:
        conn.close()
        return JSONResponse({"status": "error", "message": "الحساب مجمد، لا يمكن الإيداع"}, status_code=403)
    
    c.execute("UPDATE users SET balance = balance + ? WHERE telegram_id = ?", (amount, user_id))
    c.execute("SELECT balance FROM users WHERE telegram_id = ?", (user_id,))
    new_balance = c.fetchone()[0]
    conn.commit()
    conn.close()

    # إرسال إشعار تلقائي عبر التلجرام
    if bot_application:
        try:
            await bot_application.bot.send_message(
                chat_id=user_id,
                text=f"✅ **تم الإيداع التلقائي بنجاح!**\n💰 المبلغ المضاف: {amount} ليرة جديدة\n💵 رصيدك الحالي: {new_balance} ليرة جديدة",
                parse_mode="Markdown"
            )
        except Exception:
            pass

    return {"status": "success", "new_balance": new_balance}

# AUTO WITHDRAW API (سحب تلقائي)
@app.post("/api/user/auto-withdraw")
async def auto_withdraw(user_id: int = Form(...), amount: float = Form(...)):
    if amount <= 0:
        return JSONResponse({"status": "error", "message": "المبلغ غير صالـح"}, status_code=400)

    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT balance, is_frozen FROM users WHERE telegram_id = ?", (user_id,))
    user = c.fetchone()

    if not user:
        conn.close()
        return JSONResponse({"status": "error", "message": "المستخدم غير موجود"}, status_code=404)
    
    current_balance, is_frozen = user[0], user[1]

    if is_frozen == 1:
        conn.close()
        return JSONResponse({"status": "error", "message": "الحساب مجمد، لا يمكن السحب"}, status_code=403)

    if current_balance < amount:
        conn.close()
        return JSONResponse({"status": "error", "message": "رصيدك الحالي غير كافٍ للسحب"}, status_code=400)

    new_balance = current_balance - amount
    c.execute("UPDATE users SET balance = ? WHERE telegram_id = ?", (new_balance, user_id))
    conn.commit()
    conn.close()

    # إرسال إشعار تلقائي للسحب عبر التلجرام
    if bot_application:
        try:
            await bot_application.bot.send_message(
                chat_id=user_id,
                text=f"💸 **تم السحب التلقائي بنجاح!**\n🔻 المبلغ المسحوب: {amount} ليرة جديدة\n💵 الرصيد المتبقي: {new_balance} ليرة جديدة",
                parse_mode="Markdown"
            )
        except Exception:
            pass

    return {"status": "success", "new_balance": new_balance}

@app.post("/api/admin/charge")
def charge_user(target_id: int = Form(...), amount: float = Form(...), username: str = Depends(authenticate_admin)):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("UPDATE users SET balance = balance + ? WHERE telegram_id = ?", (amount, target_id))
    conn.commit()
    conn.close()
    return {"status": "success", "message": f"تم إضافة {amount} ليرة جديدة"}

# Telegram Bot Integration
async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("INSERT OR IGNORE INTO users (telegram_id, username, balance, daily_spent, is_frozen) VALUES (?, ?, 0, 0, 0)",
              (user.id, user.username or user.first_name))
    c.execute("SELECT balance FROM users WHERE telegram_id = ?", (user.id,))
    bal = c.fetchone()[0]
    conn.close()

    web_url = os.getenv("RENDER_EXTERNAL_URL", "https://casino-telegram-app.onrender.com")
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("🎰 دخول الكازينو", web_app=WebAppInfo(url=web_url))]
    ])
    await update.message.reply_text(
        f"أهلاً بك يا {user.first_name} في كازينو الفخامة 🎰\n"
        f"💳 رصيدك الحالي: {bal} ليرة سورية جديدة.\n"
        f"يمكنك الإيداع والسحب التلقائي مباشرة من داخل الكازينو!",
        reply_markup=keyboard
    )

bot_application = None

@app.on_event("startup")
async def startup():
    global bot_application
    if BOT_TOKEN and BOT_TOKEN != "8474806341:AAFfaMvXLLp0AkOR4c2rcAGqd7Qh9ZcXMM4":
        bot_application = Application.builder().token(BOT_TOKEN).build()
        bot_application.add_handler(CommandHandler("start", start_cmd))
        await bot_application.initialize()
        await bot_application.start()
        await bot_application.updater.start_polling()
