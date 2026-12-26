# -*- coding: utf-8 -*-
"""
====================================================================
بوت روليت بلاك & مسابقات بلاك (Roulette Black Bot)
نسخة متكاملة أحادية الملف جاهزة للعمل على Render مع دعم:
- Telegram Bot API 9.4+ (أزرار ملونة style: primary / success / danger)
- قاعدة بيانات Neon (PostgreSQL) مع fallback تلقائي لـ SQLite
- خادم Flask مدمج للتحقق من الجوال (Device / IP) ومنع التعدد + UptimeRobot
- لوحة تحكم المدير الأساسي + المدير العام
====================================================================
"""

import os
import json
import time
import random
import string
import sqlite3
import logging
import hashlib
import threading
import urllib.parse
from datetime import datetime, timedelta, timezone

import requests
from flask import Flask, request, jsonify, render_template_string

# دعم PostgreSQL (Neon) بشكل اختياري وتلقائي
try:
    import psycopg2
    import psycopg2.extras
    HAS_PSYCOPG2 = True
except ImportError:
    HAS_PSYCOPG2 = False

# ====================================================================
# الإعدادات الأساسية المدمجة (يمكن تجاوزها بمتغيرات البيئة في Render)
# ====================================================================
BOT_TOKEN = os.environ.get("BOT_TOKEN", "9168650346:AAEBAOQBNmJ_rECmGv8RfFc8GKpJ9fkmdNA")
MAIN_ADMIN_ID = int(os.environ.get("MAIN_ADMIN_ID", "8577656131"))
GENERAL_ADMIN_ID = int(os.environ.get("GENERAL_ADMIN_ID", "6888287010"))
DEVELOPER_CHANNEL_URL = os.environ.get("DEVELOPER_CHANNEL_URL", "https://t.me/lerafree")

# رابط قاعدة بيانات Neon (PostgreSQL) - ضعه في متغيرات البيئة DATABASE_URL أو هنا مباشرة
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

# رابط تطبيق Render (مهم لصفحة تحقق الجوال) - يُحدّث تلقائياً من RENDER_EXTERNAL_URL
RENDER_EXTERNAL_URL = os.environ.get("RENDER_EXTERNAL_URL", "").rstrip("/")
PORT = int(os.environ.get("PORT", "10000"))

API_BASE = f"https://api.telegram.org/bot{BOT_TOKEN}"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)
logger = logging.getLogger("RouletteBlack")

# Cache لاسم مستخدم البوت
BOT_USERNAME = ""

# حالات المستخدمين المؤقتة في الذاكرة (User States)
USER_STATES = {}
STATE_LOCK = threading.Lock()

# تتبع ضغط المستخدم على زر الدخول إلى البوت الإجباري
BOT_CLICK_TRACKER = {}

# ====================================================================
# طبقة قاعدة البيانات (تدعم Neon PostgreSQL و SQLite تلقائياً)
# ====================================================================
USE_PG = bool(DATABASE_URL and HAS_PSYCOPG2 and DATABASE_URL.startswith(("postgres://", "postgresql://")))

def get_db_conn():
    if USE_PG:
        url = DATABASE_URL
        if url.startswith("postgres://"):
            url = url.replace("postgres://", "postgresql://", 1)
        if "sslmode=" not in url:
            sep = "&" if "?" in url else "?"
            url = f"{url}{sep}sslmode=require"
        return psycopg2.connect(url)
    conn = sqlite3.connect("roulette_black.db", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def db_execute(query, params=(), fetchone=False, fetchall=False):
    """تنفيذ استعلام متوافق مع PostgreSQL و SQLite"""
    q = query.replace("?", "%s") if USE_PG else query
    conn = get_db_conn()
    try:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) if USE_PG else conn.cursor()
        cur.execute(q, params)
        res = None
        if fetchone:
            row = cur.fetchone()
            res = dict(row) if row else None
        elif fetchall:
            rows = cur.fetchall()
            res = [dict(r) for r in rows]
        conn.commit()
        cur.close()
        return res
    except Exception as e:
        conn.rollback()
        logger.error(f"DB Error: {e} | Query: {q}")
        raise
    finally:
        conn.close()

def init_db():
    pk = "SERIAL PRIMARY KEY" if USE_PG else "INTEGER PRIMARY KEY AUTOINCREMENT"
    bigint = "BIGINT" if USE_PG else "INTEGER"

    queries = [
        f"""CREATE TABLE IF NOT EXISTS users (
            user_id {bigint} PRIMARY KEY,
            first_name TEXT,
            username TEXT,
            boost_points INTEGER DEFAULT 0,
            joined_at TEXT
        )""",
        f"""CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT
        )""",
        f"""CREATE TABLE IF NOT EXISTS custom_buttons (
            id {pk},
            text TEXT,
            url TEXT,
            style TEXT DEFAULT 'primary'
        )""",
        f"""CREATE TABLE IF NOT EXISTS force_channels (
            id {pk},
            chat_id {bigint} UNIQUE,
            title TEXT,
            username TEXT,
            invite_link TEXT
        )""",
        f"""CREATE TABLE IF NOT EXISTS known_channels (
            chat_id {bigint} PRIMARY KEY,
            title TEXT,
            username TEXT,
            invite_link TEXT,
            is_admin INTEGER DEFAULT 1
        )""",
        f"""CREATE TABLE IF NOT EXISTS banned_channels (
            id {pk},
            channel_ref TEXT UNIQUE,
            chat_id {bigint},
            banned_at TEXT
        )""",
        f"""CREATE TABLE IF NOT EXISTS contests (
            id TEXT PRIMARY KEY,
            type TEXT,
            creator_id {bigint},
            channel_id {bigint},
            channel_title TEXT,
            channel_link TEXT,
            message_id {bigint},
            max_participants INTEGER,
            winners_count INTEGER,
            force_bot_link TEXT,
            duration_minutes INTEGER DEFAULT 0,
            ends_at REAL DEFAULT 0,
            status TEXT DEFAULT 'active',
            winners_json TEXT DEFAULT '[]',
            created_at TEXT
        )""",
        f"""CREATE TABLE IF NOT EXISTS participants (
            id {pk},
            contest_id TEXT,
            user_id {bigint},
            first_name TEXT,
            username TEXT,
            votes INTEGER DEFAULT 0,
            joined_at TEXT,
            UNIQUE(contest_id, user_id)
        )""",
        f"""CREATE TABLE IF NOT EXISTS votes_log (
            id {pk},
            contest_id TEXT,
            target_user_id {bigint},
            voter_user_id {bigint},
            ip_address TEXT,
            device_hash TEXT,
            user_agent TEXT,
            location TEXT,
            voted_at TEXT
        )""",
        f"""CREATE TABLE IF NOT EXISTS pending_votes (
            token TEXT PRIMARY KEY,
            contest_id TEXT,
            target_user_id {bigint},
            voter_user_id {bigint},
            created_at REAL,
            verified INTEGER DEFAULT 0
        )""",
        f"""CREATE TABLE IF NOT EXISTS bot_clicks (
            contest_id TEXT,
            user_id {bigint},
            clicked_at REAL,
            PRIMARY KEY (contest_id, user_id)
        )"""
    ]
    for q in queries:
        db_execute(q)

    # رسالة البداية الافتراضية
    row = db_execute("SELECT value FROM settings WHERE key = ?", ("start_message",), fetchone=True)
    if not row:
        default_msg = (
            "اهلاً بك في بوت <b>روليت بلاك & مسابقات بلاك</b> 🖤✨\n\n"
            "يمكنك إنشاء روليت سريع أو مسابقة تصويت متطورة لقناتك بكل سهولة، "
            "مع نظام حماية ضد التعدد وإشعارات فورية.\n\n"
            "اختر من القائمة أدناه:"
        )
        db_execute("INSERT INTO settings (key, value) VALUES (?, ?)", ("start_message", default_msg))

    logger.info(f"Database initialized successfully (Engine: {'Neon PostgreSQL' if USE_PG else 'SQLite'})")

# ====================================================================
# دوال مساعدة لـ Telegram Bot API (مع دعم الأزرار الملونة style)
# ====================================================================
def tg_call(method, payload=None):
    try:
        r = requests.post(f"{API_BASE}/{method}", json=payload or {}, timeout=20)
        data = r.json()
        if not data.get("ok"):
            # إذا رفض تيليجرام خاصية style في إصدار قديم أو حقل معين، نعيد الإرسال بدون style
            desc = str(data.get("description", ""))
            if "style" in desc.lower() and payload and "reply_markup" in payload:
                clean_markup = strip_button_styles(payload["reply_markup"])
                payload["reply_markup"] = clean_markup
                r2 = requests.post(f"{API_BASE}/{method}", json=payload, timeout=20)
                return r2.json()
            logger.warning(f"TG API [{method}] Error: {desc}")
        return data
    except Exception as e:
        logger.error(f"TG Call Exception [{method}]: {e}")
        return {"ok": False, "description": str(e)}

def strip_button_styles(markup):
    if not isinstance(markup, dict):
        return markup
    kb = markup.get("inline_keyboard", [])
    new_kb = []
    for row in kb:
        new_row = []
        for btn in row:
            nb = {k: v for k, v in btn.items() if k != "style"}
            new_row.append(nb)
        new_kb.append(new_row)
    return {"inline_keyboard": new_kb}

def btn(text, callback_data=None, url=None, style="primary", web_app_url=None):
    """بناء زر ملون في الخلفية (primary=أزرق, success=أخضر, danger=أحمر)"""
    b = {"text": text}
    if style in ("primary", "success", "danger"):
        b["style"] = style
    if url:
        b["url"] = url
    elif web_app_url:
        b["web_app"] = {"url": web_app_url}
    elif callback_data is not None:
        b["callback_data"] = callback_data
    return b

def send_msg(chat_id, text, reply_markup=None, parse_mode="HTML", disable_preview=True):
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": parse_mode,
        "disable_web_page_preview": disable_preview,
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup
    return tg_call("sendMessage", payload)

def edit_msg(chat_id, message_id, text, reply_markup=None, parse_mode="HTML", disable_preview=True):
    payload = {
        "chat_id": chat_id,
        "message_id": message_id,
        "text": text,
        "parse_mode": parse_mode,
        "disable_web_page_preview": disable_preview,
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup
    return tg_call("editMessageText", payload)

def answer_cb(callback_query_id, text="", show_alert=False):
    tg_call("answerCallbackQuery", {
        "callback_query_id": callback_query_id,
        "text": text,
        "show_alert": show_alert
    })

def now_str():
    return datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M:%S")

def gen_id(length=8):
    return "".join(random.choices(string.ascii_lowercase + string.digits, k=length))

def normalize_channel_link(text):
    t = text.strip()
    if t.startswith("@"):
        return f"https://t.me/{t[1:]}"
    if t.startswith("t.me/"):
        return f"https://{t}"
    return t

def extract_username_from_link(text):
    t = text.strip()
    if t.startswith("@"):
        return t
    if "t.me/" in t:
        part = t.split("t.me/")[-1].split("?")[0].strip("/")
        if part and not part.startswith("+") and not part.startswith("joinchat"):
            return f"@{part}"
    return None

def is_admin(user_id):
    return user_id in (MAIN_ADMIN_ID, GENERAL_ADMIN_ID)

def is_main_admin(user_id):
    return user_id == MAIN_ADMIN_ID

def get_start_message():
    row = db_execute("SELECT value FROM settings WHERE key = ?", ("start_message",), fetchone=True)
    return row["value"] if row else "مرحباً بك في بوت روليت بلاك!"

def save_user(user):
    uid = user.get("id")
    fname = user.get("first_name", "مستخدم")
    uname = user.get("username", "")
    existing = db_execute("SELECT user_id FROM users WHERE user_id = ?", (uid,), fetchone=True)
    if existing:
        db_execute("UPDATE users SET first_name = ?, username = ? WHERE user_id = ?", (fname, uname, uid))
    else:
        db_execute("INSERT INTO users (user_id, first_name, username, boost_points, joined_at) VALUES (?, ?, ?, 0, ?)",
                   (uid, fname, uname, now_str()))

def get_base_url():
    if RENDER_EXTERNAL_URL:
        return RENDER_EXTERNAL_URL
    return f"http://127.0.0.1:{PORT}"

# ====================================================================
# القوائم ولوحات الأزرار
# ====================================================================
def main_menu_kb(user_id):
    kb = [
        [btn("⚡ إنشاء روليت سريع", "menu:quick_roulette", style="primary")],
        [btn("🎡 إنشاء روليت", "menu:roulette", style="primary"),
         btn("🗳 إنشاء مسابقة تصويت", "menu:vote_contest", style="success")],
        [btn("📋 المسابقات المشارك بها", "menu:my_contests", style="primary"),
         btn("🔥 تعزيز فرصة فوزك", "menu:boost", style="danger")],
        [btn("📢 قناة المبرمج", url=DEVELOPER_CHANNEL_URL, style="success")]
    ]
    # أزرار مخصصة أضافها المدير الأساسي
    custom_btns = db_execute("SELECT * FROM custom_buttons ORDER BY id ASC", fetchall=True) or []
    for cb in custom_btns:
        kb.append([btn(cb["text"], url=cb["url"], style=cb["style"] or "primary")])

    if is_admin(user_id):
        kb.append([btn("⚙️ لوحة الإدارة", "admin:panel", style="danger")])
    return {"inline_keyboard": kb}

def admin_panel_kb(user_id):
    kb = []
    if is_main_admin(user_id):
        kb.append([btn("🎨 تخصيص الأزرار (المدير الأساسي)", "admin:custom_btns", style="primary")])
        kb.append([btn("✏️ تغيير رسالة البداية", "admin:edit_start_msg", style="success")])

    # صلاحيات المدير العام والأساسي معاً
    kb.extend([
        [btn("➕ إضافة قناة اشتراك إجباري", "admin:add_force_ch", style="success"),
         btn("➖ حذف قناة اشتراك", "admin:del_force_ch", style="danger")],
        [btn("📢 إرسال منشور لقناة", "admin:post_to_ch", style="primary")],
        [btn("📊 إحصائيات البوت وقنوات المشرف", "admin:stats", style="primary")],
        [btn("🔥 المسابقات الجارية الآن", "admin:active_contests", style="success")],
        [btn("🚫 إقصاء قناة من المسابقات", "admin:ban_ch", style="danger"),
         btn("✅ إلغاء الإقصاء", "admin:unban_ch", style="success")],
        [btn("🔙 رجوع للقائمة الرئيسية", "menu:home", style="primary")]
    ])
    return {"inline_keyboard": kb}

# ====================================================================
# التحقق من الاشتراك الإجباري في القنوات
# ====================================================================
def check_force_channels(user_id):
    channels = db_execute("SELECT * FROM force_channels", fetchall=True) or []
    missing = []
    for ch in channels:
        res = tg_call("getChatMember", {"chat_id": ch["chat_id"], "user_id": user_id})
        if res.get("ok"):
            status = res["result"].get("status", "")
            if status in ("left", "kicked"):
                missing.append(ch)
        else:
            # إذا تعذر التحقق نعتبره غير مشترك فقط إذا كان هناك خطأ عضو
            missing.append(ch)
    return missing

def is_channel_banned(channel_ref, chat_id=None):
    ref_clean = normalize_channel_link(channel_ref).lower()
    rows = db_execute("SELECT * FROM banned_channels", fetchall=True) or []
    for r in rows:
        if r["channel_ref"].lower() == ref_clean:
            return True
        if chat_id and r.get("chat_id") and int(r["chat_id"]) == int(chat_id):
            return True
    return False

# ====================================================================
# تنسيق وعرض منشورات الروليت ومسابقات التصويت في القنوات
# ====================================================================
def build_contest_message(contest_id):
    c = db_execute("SELECT * FROM contests WHERE id = ?", (contest_id,), fetchone=True)
    if not c:
        return None, None
    parts = db_execute(
        "SELECT * FROM participants WHERE contest_id = ? ORDER BY votes DESC, id ASC",
        (contest_id,), fetchall=True
    ) or []
    total_parts = len(parts)
    winners = json.loads(c.get("winners_json") or "[]")

    if c["type"] in ("quick", "roulette"):
        title = "🖤 <b>روليت بلاك</b> 🖤"
        text = f"{title}\n\n"
        text += f"👥 عدد المشاركين: <b>{total_parts} / {c['max_participants']}</b>\n"
        text += f"🏆 عدد الرابحين: <b>{c['winners_count']}</b>\n"
        if c["force_bot_link"]:
            text += f"🤖 اشتراك إجباري: <a href='{c['force_bot_link']}'>اضغط هنا للدخول</a>\n"
        text += "\n"

        if c["status"] == "finished" and winners:
            text += "🎉 <b>الرابحون في الروليت:</b>\n"
            for idx, w in enumerate(winners, 1):
                uname = f"@{w['username']}" if w.get("username") else "بدون معرف"
                text += f"{idx}. <a href='tg://user?id={w['user_id']}'>{w['first_name']}</a> ({uname})\n"
        elif c["status"] == "stopped":
            text += "⛔ <b>تم إيقاف الروليت من قِبل المنشئ.</b>\n"
        else:
            text += "📝 <b>آخر 5 مشاركين:</b>\n"
            last5 = parts[-5:] if parts else []
            if not last5:
                text += "<i>لا يوجد مشاركون بعد... كن أول مشارك!</i>\n"
            else:
                for idx, p in enumerate(last5, 1):
                    uname = f"@{p['username']}" if p.get("username") else ""
                    text += f"{idx}. {p['first_name']} {uname}\n"

        kb = []
        if c["status"] == "active":
            join_url = f"https://t.me/{BOT_USERNAME}?start=join_{contest_id}"
            kb.append([btn("🎯 مشاركة", url=join_url, style="success")])
            kb.append([
                btn("⏹ إيقاف الروليت", f"contest:stop:{contest_id}", style="danger"),
                btn("🚀 بدء الروليت", f"contest:start:{contest_id}", style="primary")
            ])
        elif c["status"] == "finished" and winners:
            for w in winners:
                wurl = f"https://t.me/{w['username']}" if w.get("username") else f"tg://user?id={w['user_id']}"
                kb.append([btn(f"💬 مراسلة الفائز: {w['first_name']}", url=wurl, style="success")])
        return text, {"inline_keyboard": kb}

    else:
        # مسابقة تصويت (مسابقات بلاك)
        title = "🖤 <b>مسابقات بلاك (تصويت)</b> 🖤"
        text = f"{title}\n\n"
        text += f"👥 عدد المشاركين: <b>{total_parts} / {c['max_participants']}</b>\n"
        text += f"🏆 عدد الرابحين: <b>{c['winners_count']}</b>\n"
        if c.get("ends_at", 0) > 0 and c["status"] == "active":
            rem = max(0, int((c["ends_at"] - time.time()) / 60))
            text += f"⏳ الوقت المتبقي: <b>{rem} دقيقة</b>\n"
        if c["force_bot_link"]:
            text += f"🤖 اشتراك إجباري: <a href='{c['force_bot_link']}'>اضغط هنا للدخول</a>\n"
        text += "\n"

        if c["status"] == "finished" and winners:
            text += "🎉 <b>الفائزون بأعلى الأصوات:</b>\n"
            for idx, w in enumerate(winners, 1):
                uname = f"@{w['username']}" if w.get("username") else "بدون معرف"
                text += f"{idx}. <a href='tg://user?id={w['user_id']}'>{w['first_name']}</a> ({uname}) — <b>{w.get('votes', 0)} صوت</b>\n"
        elif c["status"] == "stopped":
            text += "⛔ <b>تم إيقاف المسابقة.</b>\n"
        else:
            text += "📊 <b>قائمة المتصدرين (الأسماء والأصوات):</b>\n"
            if not parts:
                text += "<i>لا يوجد مشاركون بعد... اضغط مشاركة للانضمام!</i>\n"
            else:
                for idx, p in enumerate(parts[:15], 1):
                    uname = f"@{p['username']}" if p.get("username") else ""
                    text += f"{idx}. {p['first_name']} {uname} — <b>{p['votes']} صوت</b>\n"

        kb = []
        if c["status"] == "active":
            join_url = f"https://t.me/{BOT_USERNAME}?start=vjoin_{contest_id}"
            kb.append([btn("🎯 مشاركة", url=join_url, style="success")])
            for p in parts[:10]:
                vote_url = f"https://t.me/{BOT_USERNAME}?start=vote_{contest_id}_{p['user_id']}"
                kb.append([btn(f"🗳 تصويت لـ {p['first_name']} ({p['votes']})", url=vote_url, style="primary")])
            kb.append([
                btn("⏹ إيقاف المسابقة", f"contest:stop:{contest_id}", style="danger"),
                btn("🏆 اختيار الرابحين", f"contest:pick_winners:{contest_id}", style="success")
            ])
        elif c["status"] == "finished" and winners:
            for w in winners:
                wurl = f"https://t.me/{w['username']}" if w.get("username") else f"tg://user?id={w['user_id']}"
                kb.append([btn(f"💬 مراسلة الفائز: {w['first_name']}", url=wurl, style="success")])
        return text, {"inline_keyboard": kb}

def refresh_contest_message(contest_id):
    c = db_execute("SELECT * FROM contests WHERE id = ?", (contest_id,), fetchone=True)
    if not c or not c.get("message_id"):
        return
    text, markup = build_contest_message(contest_id)
    if text:
        edit_msg(c["channel_id"], c["message_id"], text, reply_markup=markup)

def finish_contest_randomly(contest_id):
    c = db_execute("SELECT * FROM contests WHERE id = ?", (contest_id,), fetchone=True)
    if not c or c["status"] != "active":
        return False, "المسابقة منتهية مسبقاً."
    parts = db_execute("SELECT * FROM participants WHERE contest_id = ?", (contest_id,), fetchall=True) or []
    if not parts:
        return False, "لا يوجد مشاركون لاختيار فائزين."
    k = min(c["winners_count"], len(parts))
    if c["type"] == "vote":
        sorted_p = sorted(parts, key=lambda x: x["votes"], reverse=True)
        winners = sorted_p[:k]
    else:
        winners = random.sample(parts, k)
    db_execute("UPDATE contests SET status = 'finished', winners_json = ? WHERE id = ?",
               (json.dumps(winners, ensure_ascii=False), contest_id))
    refresh_contest_message(contest_id)
    return True, winners

# ====================================================================
# معالجة أمر /start والروابط العميقة (Deep Links)
# ====================================================================
def handle_start(chat_id, user, args):
    uid = user["id"]
    save_user(user)

    if args:
        # 1) الانضمام لروليت
        if args.startswith("join_"):
            contest_id = args.replace("join_", "", 1)
            return process_contest_join(chat_id, user, contest_id)
        # 2) الانضمام لمسابقة تصويت
        if args.startswith("vjoin_"):
            contest_id = args.replace("vjoin_", "", 1)
            return process_contest_join(chat_id, user, contest_id)
        # 3) التصويت لشخص في مسابقة تصويت
        if args.startswith("vote_"):
            parts = args.split("_")
            if len(parts) >= 3:
                contest_id = parts[1]
                target_id = int(parts[2])
                return process_vote_request(chat_id, user, contest_id, target_id)

    text = get_start_message()
    send_msg(chat_id, text, reply_markup=main_menu_kb(uid))

def send_force_channels_prompt(chat_id, missing, retry_cb):
    kb = []
    for ch in missing:
        link = ch.get("invite_link") or (f"https://t.me/{ch['username'].lstrip('@')}" if ch.get("username") else DEVELOPER_CHANNEL_URL)
        kb.append([btn(f"📢 اشترك في: {ch['title']}", url=link, style="primary")])
    kb.append([btn("✅ تحقق من الاشتراك", retry_cb, style="success")])
    send_msg(chat_id, "⚠️ <b>يجب الاشتراك في القنوات التالية أولاً للمتابعة:</b>", reply_markup={"inline_keyboard": kb})

def process_contest_join(chat_id, user, contest_id):
    uid = user["id"]
    c = db_execute("SELECT * FROM contests WHERE id = ?", (contest_id,), fetchone=True)
    if not c or c["status"] != "active":
        return send_msg(chat_id, "❌ هذه المسابقة غير متاحة أو انتهت.")

    # 1. التحقق من قنوات الاشتراك الإجباري الخاصة بالبوت
    missing = check_force_channels(uid)
    if missing:
        return send_force_channels_prompt(chat_id, missing, f"retry_join:{contest_id}")

    # 2. التحقق من الاشتراك الإجباري للبوت المضاف من قِبل المنشئ
    if c.get("force_bot_link"):
        clicked = db_execute("SELECT * FROM bot_clicks WHERE contest_id = ? AND user_id = ?", (contest_id, uid), fetchone=True)
        if not clicked:
            # رابط التتبع الذي يفتح عبر خادمنا ثم يحوّل فوراً إلى البوت الإجباري ويسجل الضغط
            track_url = f"{get_base_url()}/go_bot?cid={contest_id}&uid={uid}&dest={urllib.parse.quote(c['force_bot_link'])}"
            kb = [
                [btn("🤖 الدخول إلى البوت", url=track_url, style="primary")],
                [btn("✅ تحقق الآن", f"check_bot:{contest_id}", style="success")]
            ]
            return send_msg(
                chat_id,
                "🔔 <b>خطوة أخيرة للتسجيل!</b>\n\nاضغط على زر <b>الدخول إلى البوت</b> وقم بتشغيله أولاً، ثم عد واضغط <b>تحقق الآن</b>:",
                reply_markup={"inline_keyboard": kb}
            )

    # 3. التحقق من اكتمال العدد
    parts = db_execute("SELECT COUNT(*) as cnt FROM participants WHERE contest_id = ?", (contest_id,), fetchone=True)
    if parts and parts["cnt"] >= c["max_participants"]:
        return send_msg(chat_id, "⚠️ اكتمل العدد المطلوب لهذه المسابقة!")

    # 4. تسجيل المشارك
    already = db_execute("SELECT * FROM participants WHERE contest_id = ? AND user_id = ?", (contest_id, uid), fetchone=True)
    if already:
        if c["type"] == "vote":
            share_link = f"https://t.me/{BOT_USERNAME}?start=vote_{contest_id}_{uid}"
            kb = [[btn("📋 نسخ رابطي للتصويت", url=f"https://t.me/share/url?url={urllib.parse.quote(share_link)}", style="primary")]]
            return send_msg(chat_id, f"✅ أنت مسجل بالفعل في المسابقة!\n\n🔗 رابط التصويت الخاص بك:\n<code>{share_link}</code>", reply_markup={"inline_keyboard": kb})
        return send_msg(chat_id, "✅ أنت مسجل بالفعل في هذا الروليت!")

    db_execute(
        "INSERT INTO participants (contest_id, user_id, first_name, username, votes, joined_at) VALUES (?, ?, ?, ?, 0, ?)",
        (contest_id, uid, user.get("first_name", "مستخدم"), user.get("username", ""), now_str())
    )
    refresh_contest_message(contest_id)

    # إشعار لمنشئ المسابقة فقط
    uname = f"@{user.get('username')}" if user.get("username") else "بدون معرف"
    notif = (
        f"🆕 <b>مشارك جديد في مسابقتك!</b>\n"
        f"👤 الاسم: {user.get('first_name', '')}\n"
        f"🔗 المعرف: {uname}\n"
        f"✅ الحالة: تم تسجيله بنجاح."
    )
    send_msg(c["creator_id"], notif)

    if c["type"] == "vote":
        share_link = f"https://t.me/{BOT_USERNAME}?start=vote_{contest_id}_{uid}"
        kb = [[btn("📋 نسخ رابطي لإرساله لرفاقك", url=f"https://t.me/share/url?url={urllib.parse.quote(share_link)}", style="success")]]
        return send_msg(
            chat_id,
            f"🎉 <b>تم التسجيل بنجاح في مسابقة التصويت!</b>\n\n🔗 رابط التصويت الخاص بك (انسخه وأرسله لأصدقائك):\n<code>{share_link}</code>",
            reply_markup={"inline_keyboard": kb}
        )
    return send_msg(chat_id, "🎉 <b>تم التسجيل بنجاح في الروليت! حظاً موفقاً 🍀</b>")

def process_vote_request(chat_id, user, contest_id, target_id):
    uid = user["id"]
    c = db_execute("SELECT * FROM contests WHERE id = ?", (contest_id,), fetchone=True)
    if not c or c["status"] != "active":
        return send_msg(chat_id, "❌ هذه المسابقة غير متاحة أو انتهت.")

    missing = check_force_channels(uid)
    if missing:
        return send_force_channels_prompt(chat_id, missing, f"retry_vote:{contest_id}:{target_id}")

    token = gen_id(16)
    db_execute(
        "INSERT INTO pending_votes (token, contest_id, target_user_id, voter_user_id, created_at, verified) VALUES (?, ?, ?, ?, ?, 0)",
        (token, contest_id, target_id, uid, time.time())
    )
    verify_url = f"{get_base_url()}/verify?token={token}"
    kb = [[btn("📱 تحقق من جوالك الآن", web_app_url=verify_url if verify_url.startswith("https://") else None,
              url=None if verify_url.startswith("https://") else verify_url, style="success")]]
    send_msg(
        chat_id,
        "🛡 <b>حماية ضد التعدد:</b>\n\nاضغط على زر <b>تحقق من جوالك الآن</b> لإتمام التصويت بأمان.",
        reply_markup={"inline_keyboard": kb}
    )

# ====================================================================
# معالجة الـ Callback Queries (الأزرار)
# ====================================================================
def handle_callback(cb):
    cb_id = cb["id"]
    user = cb["from"]
    uid = user["id"]
    msg = cb.get("message", {})
    chat_id = msg.get("chat", {}).get("id", uid)
    message_id = msg.get("message_id")
    data = cb.get("data", "")

    save_user(user)

    # --- القائمة الرئيسية ---
    if data == "menu:home":
        answer_cb(cb_id)
        return edit_msg(chat_id, message_id, get_start_message(), reply_markup=main_menu_kb(uid))

    if data == "menu:my_contests":
        answer_cb(cb_id)
        rows = db_execute(
            """SELECT c.id, c.type, c.channel_title, c.channel_link, c.status, p.votes
               FROM participants p JOIN contests c ON p.contest_id = c.id
               WHERE p.user_id = ? ORDER BY p.id DESC LIMIT 15""",
            (uid,), fetchall=True
        ) or []
        if not rows:
            txt = "📋 أنت لم تشارك في أي مسابقة بعد."
        else:
            txt = "📋 <b>المسابقات المشارك بها:</b>\n\n"
            for r in rows:
                t = "روليت" if r["type"] in ("quick", "roulette") else f"تصويت ({r['votes']} صوت)"
                st = "🟢 جارية" if r["status"] == "active" else "🔴 منتهية"
                txt += f"• <a href='{r['channel_link']}'>{r['channel_title']}</a> — {t} [{st}]\n"
        return edit_msg(chat_id, message_id, txt, reply_markup={"inline_keyboard": [[btn("🔙 رجوع", "menu:home", style="primary")]]})

    if data == "menu:boost":
        answer_cb(cb_id)
        ref = f"https://t.me/{BOT_USERNAME}?start=ref_{uid}"
        txt = (
            "🔥 <b>تعزيز فرصة فوزك!</b>\n\n"
            "شارك رابط المسابقات أو ادعُ أصدقاءك لاستخدام البوت لزيادة تفاعلك وحظك:\n"
            f"<code>{ref}</code>"
        )
        kb = [
            [btn("📤 مشاركة الرابط", url=f"https://t.me/share/url?url={urllib.parse.quote(ref)}", style="success")],
            [btn("🔙 رجوع", "menu:home", style="primary")]
        ]
        return edit_msg(chat_id, message_id, txt, reply_markup={"inline_keyboard": kb})

    # --- إنشاء روليت سريع ---
    if data == "menu:quick_roulette":
        answer_cb(cb_id)
        kb = [
            [btn("25 مشارك", "new:quick:25", style="primary"),
             btn("50 مشارك", "new:quick:50", style="success")],
            [btn("🔙 رجوع", "menu:home", style="danger")]
        ]
        return edit_msg(chat_id, message_id, "⚡ <b>روليت سريع</b>\n\nاختر عدد المشاركين:", reply_markup={"inline_keyboard": kb})

    if data.startswith("new:quick:"):
        count = int(data.split(":")[-1])
        answer_cb(cb_id)
        with STATE_LOCK:
            USER_STATES[uid] = {
                "step": "ask_force_bot",
                "type": "quick",
                "max_participants": count,
                "winners_count": 1,
                "duration_minutes": 0,
                "force_bot_link": ""
            }
        kb = [
            [btn("🤖 إضافة بوت اشتراك إجباري", "flow:add_bot", style="primary")],
            [btn("⏭ تخطي", "flow:skip_bot", style="success")],
            [btn("❌ إلغاء", "menu:home", style="danger")]
        ]
        return edit_msg(chat_id, message_id, "هل تريد وضع اشتراك إجباري بوت للمسابقة؟", reply_markup={"inline_keyboard": kb})

    # --- إنشاء روليت عادي ---
    if data == "menu:roulette":
        answer_cb(cb_id)
        with STATE_LOCK:
            USER_STATES[uid] = {"step": "ask_participants", "type": "roulette", "force_bot_link": "", "duration_minutes": 0}
        return edit_msg(chat_id, message_id, "🎡 <b>إنشاء روليت</b>\n\nأرسل الآن <b>عدد المشاركين</b> المطلوب (رقم فقط):",
                        reply_markup={"inline_keyboard": [[btn("❌ إلغاء", "menu:home", style="danger")]]})

    # --- إنشاء مسابقة تصويت ---
    if data == "menu:vote_contest":
        answer_cb(cb_id)
        with STATE_LOCK:
            USER_STATES[uid] = {"step": "ask_participants", "type": "vote", "force_bot_link": "", "duration_minutes": 0}
        return edit_msg(chat_id, message_id, "🗳 <b>إنشاء مسابقة تصويت</b>\n\nأرسل الآن <b>عدد المشاركين</b> المطلوب (رقم فقط):",
                        reply_markup={"inline_keyboard": [[btn("❌ إلغاء", "menu:home", style="danger")]]})

    # --- خطوات إضافة/تخطي بوت إجباري ---
    if data == "flow:add_bot":
        answer_cb(cb_id)
        with STATE_LOCK:
            if uid in USER_STATES:
                USER_STATES[uid]["step"] = "wait_bot_link"
        return edit_msg(chat_id, message_id, "أرسل الآن <b>رابط البوت أو رابط الإحالة</b> (سيظهر كما هو للمشاركين):")

    if data == "flow:skip_bot":
        answer_cb(cb_id)
        st = USER_STATES.get(uid)
        if not st:
            return
        st["force_bot_link"] = ""
        if st["type"] == "vote":
            st["step"] = "wait_duration"
            return edit_msg(chat_id, message_id, "⏱ أرسل الآن <b>وقت المسابقة بالدقائق</b> لتنتهي تلقائياً (مثال: 60):")
        st["step"] = "wait_channel"
        return edit_msg(chat_id, message_id, "📢 أضف البوت <b>مشرفاً في قناتك</b> أولاً، ثم أرسل الآن <b>رابط قناتك</b>:")

    if data == "flow:publish_contest":
        answer_cb(cb_id)
        st = USER_STATES.get(uid)
        if not st or not st.get("channel_id"):
            return send_msg(chat_id, "❌ حدث خطأ، أعد المحاولة من البداية.")
        contest_id = gen_id(8)
        ends_at = (time.time() + st["duration_minutes"] * 60) if st.get("duration_minutes", 0) > 0 else 0
        db_execute(
            """INSERT INTO contests
               (id, type, creator_id, channel_id, channel_title, channel_link, message_id,
                max_participants, winners_count, force_bot_link, duration_minutes, ends_at, status, winners_json, created_at)
               VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, 'active', '[]', ?)""",
            (contest_id, st["type"], uid, st["channel_id"], st["channel_title"], st["channel_link"],
             st["max_participants"], st["winners_count"], st.get("force_bot_link", ""),
             st.get("duration_minutes", 0), ends_at, now_str())
        )
        text, markup = build_contest_message(contest_id)
        sent = send_msg(st["channel_id"], text, reply_markup=markup)
        if sent.get("ok"):
            mid = sent["result"]["message_id"]
            db_execute("UPDATE contests SET message_id = ? WHERE id = ?", (mid, contest_id))
            with STATE_LOCK:
                USER_STATES.pop(uid, None)
            kb = [[btn("📢 الذهاب إلى القناة", url=st["channel_link"], style="success")],
                  [btn("🏠 القائمة الرئيسية", "menu:home", style="primary")]]
            return edit_msg(chat_id, message_id, "✅ <b>تم نشر المسابقة في قناتك بنجاح!</b>", reply_markup={"inline_keyboard": kb})
        else:
            return send_msg(chat_id, "❌ تعذر النشر في القناة! تأكد من أن البوت مشرف وله صلاحية النشر.")

    # --- التحقق من الضغط على البوت الإجباري ---
    if data.startswith("check_bot:"):
        contest_id = data.split(":", 1)[1]
        clicked = db_execute("SELECT * FROM bot_clicks WHERE contest_id = ? AND user_id = ?", (contest_id, uid), fetchone=True)
        if not clicked:
            return answer_cb(cb_id, "⚠️ يجب تشغيل البوت أولاً! اضغط على زر (الدخول إلى البوت) ثم عد واضغط تحقق الآن.", show_alert=True)
        answer_cb(cb_id, "✅ تم التحقق بنجاح!")
        return process_contest_join(chat_id, user, contest_id)

    if data.startswith("retry_join:"):
        contest_id = data.split(":", 1)[1]
        answer_cb(cb_id)
        return process_contest_join(chat_id, user, contest_id)

    if data.startswith("retry_vote:"):
        _, contest_id, target_id = data.split(":")
        answer_cb(cb_id)
        return process_vote_request(chat_id, user, contest_id, int(target_id))

    # --- أزرار المنشئ داخل منشور القناة ---
    if data.startswith("contest:stop:"):
        contest_id = data.split(":")[-1]
        c = db_execute("SELECT * FROM contests WHERE id = ?", (contest_id,), fetchone=True)
        if not c or (uid != c["creator_id"] and not is_admin(uid)):
            return answer_cb(cb_id, "⛔ هذا الزر خاص بمنشئ المسابقة فقط!", show_alert=True)
        db_execute("UPDATE contests SET status = 'stopped' WHERE id = ?", (contest_id,))
        refresh_contest_message(contest_id)
        return answer_cb(cb_id, "⏹ تم إيقاف المسابقة.", show_alert=True)

    if data.startswith("contest:start:") or data.startswith("contest:pick_winners:"):
        contest_id = data.split(":")[-1]
        c = db_execute("SELECT * FROM contests WHERE id = ?", (contest_id,), fetchone=True)
        if not c or (uid != c["creator_id"] and not is_admin(uid)):
            return answer_cb(cb_id, "⛔ هذا الزر خاص بمنشئ المسابقة فقط!", show_alert=True)
        ok, res = finish_contest_randomly(contest_id)
        if not ok:
            return answer_cb(cb_id, f"⚠️ {res}", show_alert=True)
        return answer_cb(cb_id, "🎉 تم اختيار الرابحين وإعلان النتائج في القناة!", show_alert=True)

    # --- لوحة الإدارة ---
    if data == "admin:panel":
        if not is_admin(uid):
            return answer_cb(cb_id, "⛔ غير مصرح لك.", show_alert=True)
        answer_cb(cb_id)
        return edit_msg(chat_id, message_id, "⚙️ <b>لوحة الإدارة</b>\n\nاختر الإجراء المطلوب:", reply_markup=admin_panel_kb(uid))

    if data == "admin:edit_start_msg" and is_main_admin(uid):
        answer_cb(cb_id)
        with STATE_LOCK:
            USER_STATES[uid] = {"step": "admin_wait_start_msg"}
        return edit_msg(chat_id, message_id, "✏️ أرسل الآن <b>رسالة البداية الجديدة</b>:")

    if data == "admin:custom_btns" and is_main_admin(uid):
        answer_cb(cb_id)
        btns = db_execute("SELECT * FROM custom_buttons ORDER BY id ASC", fetchall=True) or []
        kb = [[btn("➕ إضافة زر جديد", "admin:add_custom_btn", style="success")]]
        for b in btns:
            kb.append([btn(f"🗑 حذف: {b['text']}", f"admin:del_custom_btn:{b['id']}", style="danger")])
        kb.append([btn("🔙 رجوع", "admin:panel", style="primary")])
        return edit_msg(chat_id, message_id, "🎨 <b>تخصيص أزرار القائمة الرئيسية:</b>", reply_markup={"inline_keyboard": kb})

    if data == "admin:add_custom_btn" and is_main_admin(uid):
        answer_cb(cb_id)
        with STATE_LOCK:
            USER_STATES[uid] = {"step": "admin_cbtn_text"}
        return edit_msg(chat_id, message_id, "أرسل الآن <b>اسم الزر الجديد</b>:")

    if data.startswith("admin:del_custom_btn:") and is_main_admin(uid):
        bid = int(data.split(":")[-1])
        db_execute("DELETE FROM custom_buttons WHERE id = ?", (bid,))
        answer_cb(cb_id, "✅ تم حذف الزر.")
        return edit_msg(chat_id, message_id, "✅ تم الحذف بنجاح.", reply_markup=admin_panel_kb(uid))

    if data == "admin:add_force_ch" and is_admin(uid):
        answer_cb(cb_id)
        with STATE_LOCK:
            USER_STATES[uid] = {"step": "admin_wait_force_forward"}
        return edit_msg(chat_id, message_id, "➕ <b>إضافة قناة اشتراك إجباري</b>\n\nقم بـ <b>تحويل أي منشور</b> من القناة إلى هنا (يجب أن يكون البوت مشرفاً فيها):")

    if data == "admin:del_force_ch" and is_admin(uid):
        answer_cb(cb_id)
        chs = db_execute("SELECT * FROM force_channels", fetchall=True) or []
        kb = [[btn(f"🗑 {c['title']}", f"admin:rm_fch:{c['chat_id']}", style="danger")] for c in chs]
        kb.append([btn("🔙 رجوع", "admin:panel", style="primary")])
        return edit_msg(chat_id, message_id, "اختر القناة المراد حذفها من الاشتراك الإجباري:", reply_markup={"inline_keyboard": kb})

    if data.startswith("admin:rm_fch:") and is_admin(uid):
        cid = int(data.split(":")[-1])
        db_execute("DELETE FROM force_channels WHERE chat_id = ?", (cid,))
        answer_cb(cb_id, "✅ تم حذف القناة.")
        return edit_msg(chat_id, message_id, "✅ تم الحذف.", reply_markup=admin_panel_kb(uid))

    if data == "admin:post_to_ch" and is_admin(uid):
        answer_cb(cb_id)
        chs = db_execute("SELECT * FROM force_channels", fetchall=True) or []
        if not chs:
            return edit_msg(chat_id, message_id, "⚠️ لا توجد قنوات اشتراك إجباري مضافة حالياً.", reply_markup=admin_panel_kb(uid))
        kb = [[btn(c["title"], f"admin:post_sel:{c['chat_id']}", style="primary")] for c in chs]
        kb.append([btn("🔙 رجوع", "admin:panel", style="danger")])
        return edit_msg(chat_id, message_id, "📢 اختر قناة الاشتراك الإجباري لإرسال المنشور لها:", reply_markup={"inline_keyboard": kb})

    if data.startswith("admin:post_sel:") and is_admin(uid):
        cid = int(data.split(":")[-1])
        answer_cb(cb_id)
        with STATE_LOCK:
            USER_STATES[uid] = {"step": "admin_post_content", "target_ch": cid, "btn_text": "", "btn_color": "primary", "btn_url": ""}
        return edit_msg(chat_id, message_id, "أرسل الآن <b>المنشور</b> (نص، أو صورة مع نص، أو فيديو مع نص):")

    if data == "admin:post_add_btn" and is_admin(uid):
        answer_cb(cb_id)
        USER_STATES[uid]["step"] = "admin_post_btn_text"
        return edit_msg(chat_id, message_id, "أرسل الآن <b>اسم الزر</b>:")

    if data.startswith("admin:post_btn_color:") and is_admin(uid):
        color = data.split(":")[-1]
        USER_STATES[uid]["btn_color"] = color
        USER_STATES[uid]["step"] = "admin_post_btn_url"
        answer_cb(cb_id)
        return edit_msg(chat_id, message_id, "أرسل الآن <b>رابط الزر</b> (مثال: https://t.me/lerafree):")

    if data == "admin:post_publish_now" and is_admin(uid):
        answer_cb(cb_id)
        st = USER_STATES.pop(uid, None)
        if not st:
            return
        markup = None
        if st.get("btn_text") and st.get("btn_url"):
            markup = {"inline_keyboard": [[btn(st["btn_text"], url=st["btn_url"], style=st.get("btn_color", "primary"))]]}
        target_ch = st["target_ch"]
        if st.get("photo"):
            tg_call("sendPhoto", {"chat_id": target_ch, "photo": st["photo"], "caption": st.get("caption", ""), "parse_mode": "HTML", "reply_markup": markup})
        elif st.get("video"):
            tg_call("sendVideo", {"chat_id": target_ch, "video": st["video"], "caption": st.get("caption", ""), "parse_mode": "HTML", "reply_markup": markup})
        else:
            send_msg(target_ch, st.get("text", ""), reply_markup=markup)
        return edit_msg(chat_id, message_id, "✅ <b>تم نشر المنشور في القناة بنجاح!</b>", reply_markup=admin_panel_kb(uid))

    if data == "admin:stats" and is_admin(uid):
        answer_cb(cb_id)
        u_cnt = (db_execute("SELECT COUNT(*) as c FROM users", fetchone=True) or {}).get("c", 0)
        c_cnt = (db_execute("SELECT COUNT(*) as c FROM contests", fetchone=True) or {}).get("c", 0)
        act_cnt = (db_execute("SELECT COUNT(*) as c FROM contests WHERE status='active'", fetchone=True) or {}).get("c", 0)
        known = db_execute("SELECT * FROM known_channels ORDER BY title ASC LIMIT 30", fetchall=True) or []
        txt = (
            f"📊 <b>إحصائيات البوت:</b>\n\n"
            f"👥 عدد المستخدمين: <b>{u_cnt}</b>\n"
            f"🎯 إجمالي المسابقات: <b>{c_cnt}</b>\n"
            f"🔥 المسابقات الجارية: <b>{act_cnt}</b>\n\n"
            f"📢 <b>القنوات المشرف بها (للعرض فقط):</b>\n"
        )
        if not known:
            txt += "<i>لا توجد قنوات مسجلة بعد.</i>"
        else:
            for ch in known:
                txt += f"• {ch['title']}\n"
        return edit_msg(chat_id, message_id, txt, reply_markup={"inline_keyboard": [[btn("🔙 رجوع", "admin:panel", style="primary")]]})

    if data == "admin:active_contests" and is_admin(uid):
        answer_cb(cb_id)
        rows = db_execute("SELECT * FROM contests WHERE status = 'active' ORDER BY created_at DESC LIMIT 25", fetchall=True) or []
        if not rows:
            txt = "🔥 لا توجد مسابقات جارية الآن."
        else:
            txt = "🔥 <b>المسابقات الجارية الآن:</b>\n\n"
            for r in rows:
                txt += f"• <a href='{r['channel_link']}'>{r['channel_title']}</a> ({r['type']})\n"
        return edit_msg(chat_id, message_id, txt, reply_markup={"inline_keyboard": [[btn("🔙 رجوع", "admin:panel", style="primary")]]})

    if data == "admin:ban_ch" and is_admin(uid):
        answer_cb(cb_id)
        with STATE_LOCK:
            USER_STATES[uid] = {"step": "admin_wait_ban_ch"}
        return edit_msg(chat_id, message_id, "🚫 أرسل الآن <b>رابط القناة</b> المراد إقصاؤها من إنشاء المسابقات:")

    if data == "admin:unban_ch" and is_admin(uid):
        answer_cb(cb_id)
        with STATE_LOCK:
            USER_STATES[uid] = {"step": "admin_wait_unban_ch"}
        return edit_msg(chat_id, message_id, "✅ أرسل الآن <b>رابط القناة</b> لإلغاء إقصائها:")

# ====================================================================
# معالجة الرسائل النصية والوسائط والتحويل
# ====================================================================
def handle_message(msg):
    user = msg.get("from", {})
    uid = user.get("id")
    chat_id = msg.get("chat", {}).get("id", uid)
    text = (msg.get("text") or "").strip()

    if not uid:
        return
    save_user(user)

    if text.startswith("/start"):
        args = text.split(" ", 1)[1].strip() if " " in text else ""
        return handle_start(chat_id, user, args)

    st = USER_STATES.get(uid)
    if not st:
        return

    step = st.get("step")

    # 1. عدد المشاركين
    if step == "ask_participants":
        if not text.isdigit() or int(text) < 2:
            return send_msg(chat_id, "⚠️ أرسل رقماً صحيحاً أكبر من 1:")
        st["max_participants"] = int(text)
        st["step"] = "ask_winners"
        return send_msg(chat_id, "🏆 أرسل الآن <b>عدد الرابحين</b> (رقم فقط):")

    # 2. عدد الرابحين
    if step == "ask_winners":
        if not text.isdigit() or int(text) < 1:
            return send_msg(chat_id, "⚠️ أرسل رقماً صحيحاً لعدد الرابحين:")
        st["winners_count"] = int(text)
        st["step"] = "ask_force_bot"
        kb = [
            [btn("🤖 إضافة بوت اشتراك إجباري", "flow:add_bot", style="primary")],
            [btn("⏭ تخطي", "flow:skip_bot", style="success")],
            [btn("❌ إلغاء", "menu:home", style="danger")]
        ]
        return send_msg(chat_id, "هل تريد وضع اشتراك إجباري بوت للمسابقة؟", reply_markup={"inline_keyboard": kb})

    # 3. رابط البوت الإجباري
    if step == "wait_bot_link":
        st["force_bot_link"] = normalize_channel_link(text)
        if st["type"] == "vote":
            st["step"] = "wait_duration"
            return send_msg(chat_id, "⏱ أرسل الآن <b>وقت المسابقة بالدقائق</b> لتنتهي تلقائياً (مثال: 60):")
        st["step"] = "wait_channel"
        return send_msg(chat_id, "✅ تم حفظ رابط البوت!\n\nالآن أضف البوت <b>مشرفاً في قناتك</b> ثم أرسل <b>رابط قناتك</b>:")

    # 4. مدة مسابقة التصويت
    if step == "wait_duration":
        if not text.isdigit() or int(text) < 1:
            return send_msg(chat_id, "⚠️ أرسل عدد الدقائق كرقم صحيح:")
        st["duration_minutes"] = int(text)
        st["step"] = "wait_channel"
        return send_msg(chat_id, "📢 أضف البوت <b>مشرفاً في قناتك</b> ثم أرسل الآن <b>رابط قناتك</b>:")

    # 5. رابط القناة
    if step == "wait_channel":
        link = normalize_channel_link(text)
        if is_channel_banned(link):
            USER_STATES.pop(uid, None)
            return send_msg(chat_id, "🚫 <b>هذه القناة ما عاد فيها تعمل مسابقات (تم إقصاؤها من الإدارة).</b>")

        uname = extract_username_from_link(link)
        if not uname:
            return send_msg(chat_id, "⚠️ يرجى إرسال معرف أو رابط قناة عام (مثال: @channel أو https://t.me/channel).")

        chat_info = tg_call("getChat", {"chat_id": uname})
        if not chat_info.get("ok"):
            return send_msg(chat_id, "❌ لم أتمكن من الوصول للقناة. تأكد من الرابط وأن البوت مشرف فيها!")

        ch = chat_info["result"]
        ch_id = ch["id"]
        if is_channel_banned(link, ch_id):
            USER_STATES.pop(uid, None)
            return send_msg(chat_id, "🚫 <b>هذه القناة ما عاد فيها تعمل مسابقات.</b>")

        st["channel_id"] = ch_id
        st["channel_title"] = ch.get("title", uname)
        st["channel_link"] = link
        db_execute(
            "INSERT OR REPLACE INTO known_channels (chat_id, title, username, invite_link, is_admin) VALUES (?, ?, ?, ?, 1)"
            if not USE_PG else
            "INSERT INTO known_channels (chat_id, title, username, invite_link, is_admin) VALUES (?, ?, ?, ?, 1) ON CONFLICT (chat_id) DO UPDATE SET title=EXCLUDED.title",
            (ch_id, st["channel_title"], uname, link)
        )
        kb = [[btn(f"📢 {st['channel_title']}", "flow:publish_contest", style="success")],
              [btn("❌ إلغاء", "menu:home", style="danger")]]
        return send_msg(chat_id, "✅ تم التعرف على القناة بنجاح!\nاضغط على زر القناة أدناه لنشر المسابقة:", reply_markup={"inline_keyboard": kb})

    # --- حالات الإدارة ---
    if step == "admin_wait_start_msg" and is_main_admin(uid):
        db_execute("UPDATE settings SET value = ? WHERE key = ?", (msg.get("text", ""), "start_message"))
        USER_STATES.pop(uid, None)
        return send_msg(chat_id, "✅ تم تحديث رسالة البداية بنجاح!", reply_markup=admin_panel_kb(uid))

    if step == "admin_cbtn_text" and is_main_admin(uid):
        st["cbtn_text"] = text
        st["step"] = "admin_cbtn_url"
        return send_msg(chat_id, "أرسل الآن <b>رابط الزر</b>:")

    if step == "admin_cbtn_url" and is_main_admin(uid):
        db_execute("INSERT INTO custom_buttons (text, url, style) VALUES (?, ?, 'primary')", (st["cbtn_text"], normalize_channel_link(text)))
        USER_STATES.pop(uid, None)
        return send_msg(chat_id, "✅ تمت إضافة الزر للقائمة الرئيسية!", reply_markup=admin_panel_kb(uid))

    if step == "admin_wait_force_forward" and is_admin(uid):
        fchat = msg.get("forward_from_chat")
        if not fchat:
            return send_msg(chat_id, "⚠️ يرجى <b>تحويل منشور</b> من القناة مباشرة!")
        cid = fchat["id"]
        title = fchat.get("title", "قناة")
        uname = fchat.get("username", "")
        link = f"https://t.me/{uname}" if uname else ""
        if not link:
            exp = tg_call("exportChatInviteLink", {"chat_id": cid})
            if exp.get("ok"):
                link = exp["result"]
        if USE_PG:
            db_execute("INSERT INTO force_channels (chat_id, title, username, invite_link) VALUES (?, ?, ?, ?) ON CONFLICT (chat_id) DO NOTHING",
                       (cid, title, uname, link))
        else:
            db_execute("INSERT OR IGNORE INTO force_channels (chat_id, title, username, invite_link) VALUES (?, ?, ?, ?)",
                       (cid, title, uname, link))
        USER_STATES.pop(uid, None)
        return send_msg(chat_id, f"✅ تمت إضافة القناة <b>{title}</b> للاشتراك الإجباري!", reply_markup=admin_panel_kb(uid))

    if step == "admin_post_content" and is_admin(uid):
        if msg.get("photo"):
            st["photo"] = msg["photo"][-1]["file_id"]
            st["caption"] = msg.get("caption", "")
        elif msg.get("video"):
            st["video"] = msg["video"]["file_id"]
            st["caption"] = msg.get("caption", "")
        else:
            st["text"] = text
        kb = [
            [btn("➕ إضافة زر للمنشور", "admin:post_add_btn", style="primary")],
            [btn("🚀 نشر الآن (بدون زر)", "admin:post_publish_now", style="success")]
        ]
        return send_msg(chat_id, "هل تريد إضافة زر تحت المنشور؟", reply_markup={"inline_keyboard": kb})

    if step == "admin_post_btn_text" and is_admin(uid):
        st["btn_text"] = text
        kb = [
            [btn("🔵 أزرق", "admin:post_btn_color:primary", style="primary"),
             btn("🟢 أخضر", "admin:post_btn_color:success", style="success"),
             btn("🔴 أحمر", "admin:post_btn_color:danger", style="danger")]
        ]
        return send_msg(chat_id, "اختر <b>لون الزر</b>:", reply_markup={"inline_keyboard": kb})

    if step == "admin_post_btn_url" and is_admin(uid):
        st["btn_url"] = normalize_channel_link(text)
        kb = [[btn("🚀 نشر الآن", "admin:post_publish_now", style="success")]]
        return send_msg(chat_id, "تم تجهيز المنشور والزر! اضغط نشر الآن:", reply_markup={"inline_keyboard": kb})

    if step == "admin_wait_ban_ch" and is_admin(uid):
        ref = normalize_channel_link(text)
        if USE_PG:
            db_execute("INSERT INTO banned_channels (channel_ref, banned_at) VALUES (?, ?) ON CONFLICT (channel_ref) DO NOTHING", (ref, now_str()))
        else:
            db_execute("INSERT OR IGNORE INTO banned_channels (channel_ref, banned_at) VALUES (?, ?)", (ref, now_str()))
        USER_STATES.pop(uid, None)
        return send_msg(chat_id, f"🚫 تم إقصاء القناة: {ref}", reply_markup=admin_panel_kb(uid))

    if step == "admin_wait_unban_ch" and is_admin(uid):
        ref = normalize_channel_link(text)
        db_execute("DELETE FROM banned_channels WHERE LOWER(channel_ref) = ?", (ref.lower(),))
        USER_STATES.pop(uid, None)
        return send_msg(chat_id, f"✅ تم إلغاء إقصاء القناة: {ref}", reply_markup=admin_panel_kb(uid))

# ====================================================================
# خادم الويب المدمج (Flask) لـ Render + UptimeRobot + تحقق الجوال
# ====================================================================
app = Flask(__name__)

VERIFY_HTML = """<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>التحقق من الجوال - مسابقات بلاك</title>
<style>
body { background:#0d0f14; color:#fff; font-family:Tahoma,Arial,sans-serif; display:flex; align-items:center; justify-content:center; min-height:100vh; margin:0; padding:16px; }
.card { background:#181c24; border:1px solid #2b3140; border-radius:16px; padding:28px 22px; max-width:380px; width:100%; text-align:center; box-shadow:0 12px 30px rgba(0,0,0,0.45); }
h2 { margin-top:0; color:#4da6ff; }
button { background:#1f8b4c; color:#fff; border:none; padding:14px 24px; border-radius:10px; font-size:16px; font-weight:bold; cursor:pointer; width:100%; margin-top:16px; }
button:disabled { background:#444; }
.msg { margin-top:16px; font-size:15px; line-height:1.6; }
.ok { color:#3ddc84; }
.err { color:#ff5c5c; }
</style>
</head>
<body>
<div class="card">
  <h2>🛡 التحقق من الجوال</h2>
  <p>اضغط أدناه لتأكيد تصويتك ومنع التعدد من نفس الجهاز.</p>
  <button id="btn" onclick="verifyNow()">✅ تأكيد التصويت</button>
  <div id="status" class="msg"></div>
</div>
<script>
async function verifyNow() {
  const b = document.getElementById('btn');
  const s = document.getElementById('status');
  b.disabled = true;
  s.textContent = "جاري التحقق...";
  const info = {
    token: "{{ token }}",
    ua: navigator.userAgent || "",
    platform: navigator.platform || "",
    screen: window.screen.width + "x" + window.screen.height,
    lang: navigator.language || "",
    tz: Intl.DateTimeFormat().resolvedOptions().timeZone || ""
  };
  try {
    const res = await fetch('/api/verify_vote', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(info)
    });
    const data = await res.json();
    if (data.ok) {
      s.className = "msg ok";
      s.textContent = data.message;
    } else {
      s.className = "msg err";
      s.textContent = data.message;
    }
  } catch (e) {
    s.className = "msg err";
    s.textContent = "حدث خطأ في الاتصال، حاول مجدداً.";
    b.disabled = false;
  }
}
</script>
</body>
</html>"""

@app.route("/", methods=["GET"])
def home():
    return jsonify({"status": "running", "bot": "Roulette Black Bot", "db": "Neon PostgreSQL" if USE_PG else "SQLite"})

@app.route("/health", methods=["GET"])
def health():
    return "OK", 200

@app.route("/go_bot", methods=["GET"])
def go_bot():
    cid = request.args.get("cid", "")
    uid = request.args.get("uid", "")
    dest = request.args.get("dest", DEVELOPER_CHANNEL_URL)
    if cid and uid.isdigit():
        if USE_PG:
            db_execute("INSERT INTO bot_clicks (contest_id, user_id, clicked_at) VALUES (?, ?, ?) ON CONFLICT (contest_id, user_id) DO NOTHING",
                       (cid, int(uid), time.time()))
        else:
            db_execute("INSERT OR IGNORE INTO bot_clicks (contest_id, user_id, clicked_at) VALUES (?, ?, ?)",
                       (cid, int(uid), time.time()))
    return f"<html><head><meta http-equiv='refresh' content='0;url={dest}'></head><body>جاري تحويلك إلى البوت...</body></html>"

@app.route("/verify", methods=["GET"])
def verify_page():
    token = request.args.get("token", "")
    return render_template_string(VERIFY_HTML, token=token)

@app.route("/api/verify_vote", methods=["POST"])
def api_verify_vote():
    data = request.get_json(silent=True) or {}
    token = data.get("token", "")
    pv = db_execute("SELECT * FROM pending_votes WHERE token = ?", (token,), fetchone=True)
    if not pv or pv.get("verified"):
        return jsonify({"ok": False, "message": "رابط التحقق غير صالح أو مستخدم مسبقاً."})

    ip = request.headers.get("X-Forwarded-For", request.remote_addr or "").split(",")[0].strip()
    raw_fp = f"{data.get('ua','')}|{data.get('platform','')}|{data.get('screen','')}|{data.get('lang','')}"
    device_hash = hashlib.sha256(raw_fp.encode("utf-8")).hexdigest()

    # منع التصويت مرتين من نفس الجوال أو نفس الآيبي في نفس المسابقة
    dup = db_execute(
        "SELECT id FROM votes_log WHERE contest_id = ? AND (device_hash = ? OR ip_address = ?)",
        (pv["contest_id"], device_hash, ip), fetchone=True
    )
    if dup:
        return jsonify({"ok": False, "message": "مابصير تصوت من نفس الجوال مرتين! ⛔"})

    db_execute("UPDATE pending_votes SET verified = 1 WHERE token = ?", (token,))
    db_execute(
        "INSERT INTO votes_log (contest_id, target_user_id, voter_user_id, ip_address, device_hash, user_agent, location, voted_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (pv["contest_id"], pv["target_user_id"], pv["voter_user_id"], ip, device_hash, data.get("ua", ""), data.get("tz", ""), now_str())
    )
    db_execute(
        "UPDATE participants SET votes = votes + 1 WHERE contest_id = ? AND user_id = ?",
        (pv["contest_id"], pv["target_user_id"])
    )
    refresh_contest_message(pv["contest_id"])
    return jsonify({"ok": True, "message": "✅ تم التحقق وحساب تصويتك بنجاح!"})

# ====================================================================
# مراقبة انتهاء مسابقات التصويت التلقائي + Polling
# ====================================================================
def contest_timer_loop():
    while True:
        try:
            now_t = time.time()
            expired = db_execute(
                "SELECT id FROM contests WHERE status = 'active' AND ends_at > 0 AND ends_at <= ?",
                (now_t,), fetchall=True
            ) or []
            for row in expired:
                finish_contest_randomly(row["id"])
        except Exception as e:
            logger.error(f"Timer error: {e}")
        time.sleep(20)

def bot_polling_loop():
    global BOT_USERNAME
    me = tg_call("getMe")
    if me.get("ok"):
        BOT_USERNAME = me["result"].get("username", "")
        logger.info(f"Bot started as @{BOT_USERNAME}")

    offset = 0
    while True:
        try:
            res = requests.get(f"{API_BASE}/getUpdates", params={"offset": offset, "timeout": 25}, timeout=35).json()
            if res.get("ok"):
                for upd in res.get("result", []):
                    offset = upd["update_id"] + 1
                    if "message" in upd:
                        handle_message(upd["message"])
                    elif "callback_query" in upd:
                        handle_callback(upd["callback_query"])
        except Exception as e:
            logger.error(f"Polling error: {e}")
            time.sleep(3)

if __name__ == "__main__":
    init_db()
    threading.Thread(target=bot_polling_loop, daemon=True).start()
    threading.Thread(target=contest_timer_loop, daemon=True).start()
    app.run(host="0.0.0.0", port=PORT, threaded=True)
