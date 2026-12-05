import os
import sys
import importlib
import asyncio

os.environ["TZ"] = "Asia/Kolkata"

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

# --- REQUIREMENT CHECKER START ---
REQUIRED_MODULES = {
    "telebot": "pyTelegramBotAPI",
    "requests": "requests",
    "urllib3": "urllib3",
    "dotenv": "python-dotenv",
    "ddddocr": "ddddocr",
    "fitz": "pymupdf",
    "phonenumbers": "phonenumbers",
    "pymongo": "pymongo",
    "aiohttp": "aiohttp",
}

REQUIRED_FILES = {
    "database.py": "MongoDB database layer",
    "stats_manager.py": "Core stats registry manager",
    "aadhaar_engine.py": "Core backend engine",
    "retrive-eid.py": "Phase 1 bypass subprocess",
    "aadhar-downlaod.py": "Phase 2 download subprocess",
    "pdf_processor.py": "PDF processing engine",
    "firebase_batch.py": "Auto Firebase batch & IST location helper",
}


def check_startup_requirements():
    print("📋 ========================================================")
    print("        TELEGRAM BOT - STARTUP VERIFICATION (12H IST)       ")
    print("============================================================")

    base_dir = os.path.dirname(os.path.abspath(__file__))

    print("\n📦 Verifying Python Package Dependencies:")
    print("------------------------------------------------------------")
    missing_packages = []
    for module_name, pip_name in REQUIRED_MODULES.items():
        try:
            importlib.import_module(module_name)
            print(f"  🟢 {pip_name:<20} -> PRESENT")
        except ImportError:
            print(f"  🔴 {pip_name:<20} -> MISSING")
            missing_packages.append(pip_name)

    print("\n📂 Verifying Core Codebase Files:")
    print("------------------------------------------------------------")
    missing_files = []
    for file_name, desc in REQUIRED_FILES.items():
        full_path = os.path.join(base_dir, file_name)
        if os.path.exists(full_path):
            print(f"  🟢 {file_name:<22} -> PRESENT ({desc})")
        else:
            print(f"  🔴 {file_name:<22} -> MISSING ({desc})")
            missing_files.append(file_name)

    print("\n🔑 Verifying Environment Settings (.env / Railway Env):")
    print("------------------------------------------------------------")
    env_path = os.path.join(base_dir, ".env")
    env_exists = os.path.exists(env_path)
    if env_exists:
        print("  🟢 .env Configuration File -> FOUND")
        with open(env_path, "r", encoding="utf-8") as f:
            env_content = f.read()
    else:
        print("  🟡 .env Configuration File -> NOT FOUND (Using Railway/OS env)")
        env_content = ""

    token_found = bool(os.getenv("TELEGRAM_BOT_TOKEN", "").strip())
    admin_found = bool(os.getenv("ADMIN_IDS", "").strip())
    mongo_found = bool(os.getenv("MONGODB_URI", "").strip())

    for line in env_content.splitlines():
        line = line.strip()
        if line.startswith("TELEGRAM_BOT_TOKEN="):
            val = line.split("=", 1)[1].strip().replace("'", "").replace('"', "")
            if val:
                token_found = True
        elif line.startswith("ADMIN_IDS="):
            val = line.split("=", 1)[1].strip().replace("'", "").replace('"', "")
            if val:
                admin_found = True
        elif line.startswith("MONGODB_URI="):
            val = line.split("=", 1)[1].strip().replace("'", "").replace('"', "")
            if val:
                mongo_found = True

    if token_found:
        print("  🟢 TELEGRAM_BOT_TOKEN      -> CONFIGURED")
    else:
        print("  🔴 TELEGRAM_BOT_TOKEN      -> MISSING OR EMPTY")

    if admin_found:
        print("  🟢 ADMIN_IDS               -> CONFIGURED")
    else:
        print("  🟡 ADMIN_IDS               -> WARNING (Not set)")

    if mongo_found:
        print("  🟢 MONGODB_URI             -> CONFIGURED")
    else:
        print("  🔴 MONGODB_URI             -> MISSING OR EMPTY")

    print("============================================================\n")

    has_errors = (
        len(missing_packages) > 0
        or len(missing_files) > 0
        or not token_found
        or not mongo_found
    )

    if has_errors:
        print("❌ STARTUP ERROR: Critical requirements are missing!")
        sys.exit(1)
    else:
        print("✨ All requirements are met! Starting Telegram Bot...\n")


check_startup_requirements()
# --- REQUIREMENT CHECKER END ---

import telebot
import json
import threading
import time
import re
from telebot import types, apihelper
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"), override=True)

os.environ["TZ"] = "Asia/Kolkata"
if hasattr(time, "tzset"):
    time.tzset()

os.environ["PYTHONIOENCODING"] = "utf-8"

import aadhaar_engine
from aadhaar_engine import user_page_registry
import database as db_module
from firebase_batch import (
    DEFAULT_COUNTRY_IST,
    DEFAULT_LATITUDE_IST,
    DEFAULT_LOCATION_IST,
    DEFAULT_LONGITUDE_IST,
    IST,
    AutoFirebaseBatchRunner,
    ist_meta_line,
    now_ist_12h_str,
    parse_firebase_links,
)

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
if not TOKEN:
    print(f"[{now_ist_12h_str()}] ❌ Error: TELEGRAM_BOT_TOKEN is not defined in the environment or .env file.")
    sys.exit(1)

DEVELOPER_USERNAME = os.getenv("DEVELOPER_USERNAME", "mr_pbail")
LOCATION_IST = os.getenv("LOCATION_IST", DEFAULT_LOCATION_IST).strip() or DEFAULT_LOCATION_IST
LATITUDE_IST = os.getenv("LATITUDE_IST", DEFAULT_LATITUDE_IST).strip() or DEFAULT_LATITUDE_IST
LONGITUDE_IST = os.getenv("LONGITUDE_IST", DEFAULT_LONGITUDE_IST).strip() or DEFAULT_LONGITUDE_IST
COUNTRY_IST = os.getenv("COUNTRY_IST", DEFAULT_COUNTRY_IST).strip() or DEFAULT_COUNTRY_IST

ADMIN_IDS_RAW = os.getenv("ADMIN_IDS")
if not ADMIN_IDS_RAW:
    ADMIN_IDS = []
else:
    ADMIN_IDS = [int(x.strip()) for x in ADMIN_IDS_RAW.split(",") if x.strip().isdigit()]

REQUIRED_CHANNELS_RAW = os.getenv("REQUIRED_CHANNEL_IDS")
REQUIRED_GROUPS_RAW = os.getenv("REQUIRED_GROUP_IDS")


def _parse_chat_ids(raw_value):
    ids = []
    if not raw_value:
        return ids
    for x in raw_value.split(","):
        x = x.strip()
        if not x:
            continue
        if x.startswith("-") and x[1:].isdigit():
            ids.append(int(x))
        elif x.isdigit():
            ids.append(int(x))
        else:
            ids.append(x)
    return ids


REQUIRED_CHANNELS = _parse_chat_ids(REQUIRED_CHANNELS_RAW)
REQUIRED_GROUPS = _parse_chat_ids(REQUIRED_GROUPS_RAW)
FORCE_JOIN_TARGETS = REQUIRED_CHANNELS + REQUIRED_GROUPS
CHANNEL_INVITE_LINK = (os.getenv("CHANNEL_INVITE_LINK") or "").strip()
GROUP_INVITE_LINK = (os.getenv("GROUP_INVITE_LINK") or "").strip()

import stats_manager


class BotExceptionHandler(telebot.ExceptionHandler):
    def handle(self, exception):
        print(f"[{now_ist_12h_str()} | {LOCATION_IST}] ⚠️ [TELEBOT EXCEPTION] Handled seamlessly: {exception}")
        if "getaddrinfo failed" in str(exception) or "NewConnectionError" in str(exception) or "Max retries exceeded" in str(exception):
            time.sleep(5)
        return True


apihelper.SESSION_TIME_TO_LIVE = 5 * 60

bot = telebot.TeleBot(TOKEN, parse_mode="HTML", exception_handler=BotExceptionHandler())

orig_send_message = bot.send_message
orig_edit_message_text = bot.edit_message_text


def safe_send_message(*args, **kwargs):
    kwargs.pop("timeout", None)
    for attempt in range(3):
        try:
            return orig_send_message(*args, **kwargs)
        except Exception as e:
            err_str = str(e)
            if "blocked by the user" in err_str or "Forbidden" in err_str or "chat not found" in err_str or "403" in err_str:
                raise e
            if attempt == 2:
                raise e
            time.sleep(1)


def safe_edit_message_text(*args, **kwargs):
    kwargs.pop("timeout", None)
    for attempt in range(3):
        try:
            return orig_edit_message_text(*args, **kwargs)
        except Exception as e:
            err_str = str(e)
            if "message is not modified" in err_str:
                return True
            if "blocked by the user" in err_str or "Forbidden" in err_str or "chat not found" in err_str or "403" in err_str:
                raise e
            if attempt == 2:
                raise e
            time.sleep(1)


bot.send_message = safe_send_message
bot.edit_message_text = safe_edit_message_text

orig_send_photo = bot.send_photo
orig_send_document = bot.send_document


def safe_send_photo(*args, **kwargs):
    kwargs.pop("timeout", None)
    for attempt in range(3):
        try:
            return orig_send_photo(*args, **kwargs)
        except Exception as e:
            if attempt == 2:
                raise e
            time.sleep(2)


def safe_send_document(*args, **kwargs):
    kwargs.pop("timeout", None)
    for attempt in range(3):
        try:
            return orig_send_document(*args, **kwargs)
        except Exception as e:
            if attempt == 2:
                raise e
            time.sleep(2)


bot.send_photo = safe_send_photo
bot.send_document = safe_send_document

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
user_states = {}
loop = None

FB_BATCH_STATE = {
    "firebase_dbs": [],
    "batch_size": 5,
    "location": LOCATION_IST,
    "latitude": LATITUDE_IST,
    "longitude": LONGITUDE_IST,
    "country": COUNTRY_IST,
    "is_running": False,
    "future": None,
}


def meta_line() -> str:
    return ist_meta_line(
        FB_BATCH_STATE["location"],
        FB_BATCH_STATE["latitude"],
        FB_BATCH_STATE["longitude"],
        FB_BATCH_STATE["country"],
    )


def is_owner(chat_id):
    return chat_id in ADMIN_IDS


def is_member_of(chat_id, target_chat):
    try:
        member = bot.get_chat_member(chat_id=target_chat, user_id=chat_id)
        return member.status not in ["left", "kicked"]
    except apihelper.ApiTelegramException as e:
        err_msg = str(e).lower()
        if "user not found" in err_msg or "user_not_participant" in err_msg:
            return False
        return False
    except Exception:
        return False


def check_user_joined(chat_id):
    if chat_id < 0:
        return True
    if not FORCE_JOIN_TARGETS:
        return True
    for target in FORCE_JOIN_TARGETS:
        if not is_member_of(chat_id, target):
            return False
    return True


_invite_cache = {}


def _get_chat_invite_url(chat_id, fallback_url=None, fallback_title="Community"):
    if chat_id in _invite_cache:
        return _invite_cache[chat_id]
    if fallback_url:
        _invite_cache[chat_id] = (fallback_title, fallback_url)
        return _invite_cache[chat_id]
    try:
        chat_info = bot.get_chat(chat_id)
        title = chat_info.title or fallback_title
        url = None
        if chat_info.username:
            url = f"https://t.me/{chat_info.username}"
        elif chat_info.invite_link:
            url = chat_info.invite_link
        else:
            try:
                url = bot.export_chat_invite_link(chat_id)
            except Exception:
                url = f"https://t.me/c/{str(chat_id).replace('-100', '')}"
        _invite_cache[chat_id] = (title, url)
        return title, url
    except Exception:
        url = fallback_url or f"https://t.me/{DEVELOPER_USERNAME}"
        return fallback_title, url


def get_force_join_markup():
    markup = types.InlineKeyboardMarkup(row_width=1)
    channel_id = REQUIRED_CHANNELS[0] if REQUIRED_CHANNELS else None
    group_id = REQUIRED_GROUPS[0] if REQUIRED_GROUPS else None

    if channel_id:
        title, url = _get_chat_invite_url(channel_id, CHANNEL_INVITE_LINK or None, "Channel")
        markup.add(types.InlineKeyboardButton("📢 Join Channel", url=url))
    if group_id:
        title, url = _get_chat_invite_url(group_id, GROUP_INVITE_LINK or None, "Group")
        markup.add(types.InlineKeyboardButton("👥 Join Group", url=url))
    markup.add(types.InlineKeyboardButton("✅ Verify Membership", callback_data="verify_membership"))
    return markup


def send_force_join_welcome(chat_id, message_id=None, verification_failed=False):
    if verification_failed:
        text = (
            "😏 <b>Nice try kid, now join first!</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            "Aapne abhi tak required <b>Channel</b> aur <b>Group</b> dono join nahi kiye.\n\n"
            "👇 Pehle dono join karein, phir <b>Verify Membership</b> button dabayein.\n"
            f"{meta_line()}"
        )
    else:
        text = (
            "👋 <b>Welcome to Bot!</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            "Bot use karne ke liye pehle hamare official channel aur group join karein.\n\n"
            "1️⃣ Channel join karein\n"
            "2️⃣ Group join karein\n"
            "3️⃣ <b>Verify Membership</b> button dabayein\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            "⚡ Verification ke baad aap bot ke saare features use kar sakte hain.\n"
            f"{meta_line()}"
        )
    markup = get_force_join_markup()
    if message_id:
        try:
            bot.edit_message_text(chat_id=chat_id, message_id=message_id, text=text, reply_markup=markup, parse_mode="HTML")
            return
        except Exception:
            pass
    bot.send_message(chat_id, text, reply_markup=markup, parse_mode="HTML")


def prompt_join_channels(chat_id, message_id=None, verification_failed=False):
    send_force_join_welcome(chat_id, message_id=message_id, verification_failed=verification_failed)


def send_banned_notice(chat_id):
    bot.send_message(
        chat_id,
        "🚫 <b>Access Denied</b>\n━━━━━━━━━━━━━━━━━━━━━━\n"
        "Aap is bot se permanently banned hain.\n"
        "Contact owner agar ye galti lag rahi ho.\n"
        f"{meta_line()}",
        parse_mode="HTML",
    )


def send_maintenance_notice(chat_id):
    bot.send_message(
        chat_id,
        "🛠 <b>Maintenance Mode Active</b>\n━━━━━━━━━━━━━━━━━━━━━━\n"
        "Bot abhi maintenance me hai. Kripya thodi der baad try karein.\n"
        f"{meta_line()}",
        parse_mode="HTML",
    )


def guard_user_access(chat_id, owner_command=False):
    if owner_command and is_owner(chat_id):
        return True, None
    if not is_owner(chat_id) and stats_manager.is_user_banned(chat_id):
        return False, "banned"
    if not is_owner(chat_id) and stats_manager.is_maintenance_mode():
        return False, "maintenance"

    user_record = db_module.get_user(chat_id)
    if user_record and user_record.get("verified"):
        return True, None

    if not check_user_joined(chat_id):
        return False, "not_joined"
    return True, None


def enforce_user_access(chat_id, message_id=None):
    allowed, reason = guard_user_access(chat_id)
    if allowed:
        return True
    if reason == "banned":
        send_banned_notice(chat_id)
    elif reason == "maintenance":
        send_maintenance_notice(chat_id)
    elif reason == "not_joined":
        prompt_join_channels(chat_id, message_id=message_id)
    return False


def esc(s):
    return str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def get_ui_card(step_num, title, description, target=None, show_tip=True):
    body = ""
    if step_num:
        body += f"📱 <b>STEP {step_num}/4: {title}</b>\n\n"
    else:
        body += f"⭐ <b>{title}</b>\n\n"

    body += f"{description}\n"

    if target:
        body += "\n━━━━━━━━━━━━━━━━━━━━━━\n"
        body += f"📱 <b>Target Mobile:</b> <code>{target}</code>\n"

    if show_tip:
        body += (
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"{meta_line()}\n"
            "💡 <i>Tip: Send <b>/cancel</b> to abort.</i>"
        )
    else:
        body += f"━━━━━━━━━━━━━━━━━━━━━━\n{meta_line()}"

    return body


def send_zero_credits_dashboard(chat_id, message_id=None):
    try:
        bot_username = bot.get_me().username
    except Exception:
        bot_username = "bot"

    referral_link = f"https://t.me/{bot_username}?start=ref_{chat_id}"
    data = stats_manager.load_stats()

    user_record = None
    for u in data.get("users", []):
        if isinstance(u, dict) and str(u.get("chat_id")) == str(chat_id):
            user_record = u
            break

    join_date = user_record.get("joined", "N/A") if user_record else "N/A"
    history = data.get("cracked_history", [])
    success_count = sum(1 for r in history if str(r.get("chat_id")) == str(chat_id))

    referred_count = 0
    for u in data.get("users", []):
        if isinstance(u, dict):
            ref_by = u.get("referred_by")
            if ref_by is not None and str(ref_by) == str(chat_id):
                referred_count += 1

    zero_credits_text = (
        "⚠️ <b>NO CREDITS REMAINING!</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "Aapke paas credits khatam ho gaye hain. "
        "Naye credits lene ke liye niche diye gaye methods use karein:\n\n"
        "👤 <b>YOUR PROFILE STATS:</b>\n"
        f"  ├─ <b>Telegram ID:</b> <code>{chat_id}</code>\n"
        f"  ├─ <b>Joined Date:</b> <code>{join_date}</code>\n"
        f"  ├─ <b>Credit Balance:</b> <code>0 💳</code>\n"
        f"  ├─ <b>Success Checked:</b> <code>{success_count} ✅</code>\n"
        f"  └─ <b>Total Referrals:</b> <code>{referred_count} joined</code>\n\n"
        "🤝 <b>REFER & EARN CREDITS:</b>\n"
        "Apne dosto ko bot par invite karein aur har successful join par <b>1 Credit</b> payein!\n\n"
        "🔗 <b>Your Invite Link:</b>\n"
        f"<code>{referral_link}</code>\n\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"{meta_line()}\n"
        "💬 Admin/Developer se credits lene ke liye niche direct click karein."
    )

    markup = types.InlineKeyboardMarkup(row_width=2)
    btn_buy = types.InlineKeyboardButton("👨‍💻 Contact Admin", url=f"https://t.me/{DEVELOPER_USERNAME}")
    btn_refresh = types.InlineKeyboardButton("🔄 Refresh Credits", callback_data="refresh_zero_credits")
    markup.add(btn_buy, btn_refresh)

    if message_id:
        try:
            bot.edit_message_text(chat_id=chat_id, message_id=message_id, text=zero_credits_text, reply_markup=markup, parse_mode="HTML")
        except Exception:
            bot.send_message(chat_id, zero_credits_text, reply_markup=markup, parse_mode="HTML")
    else:
        bot.send_message(chat_id, zero_credits_text, reply_markup=markup, parse_mode="HTML")


def send_welcome_dashboard(chat_id, message_id=None):
    mode = stats_manager.get_bot_mode()
    if mode == "paid":
        credits = stats_manager.get_user_credits(chat_id)
        credits_info = f"\n💳 <b>Credits Left:</b> <code>{credits}</code>\n"
    else:
        credits_info = "\n💳 <b>Credits Left:</b> <code>Unlimited</code>\n"

    welcome_text = (
        "👋 <b>Welcome to the BOT!</b>\n"
        "Extract details and generate decrypted PDFs instantly.\n"
        f"{credits_info}\n"
        f"{meta_line()}\n\n"
        "⚡ <b>Select an option below to begin:</b>"
    )
    markup = types.InlineKeyboardMarkup(row_width=2)
    btn_dev = types.InlineKeyboardButton("👨‍💻 Developer", url=f"https://t.me/{DEVELOPER_USERNAME}")
    btn_start = types.InlineKeyboardButton("🚀 Start", callback_data="start_bypass")
    markup.add(btn_dev, btn_start)

    if message_id:
        try:
            bot.edit_message_text(chat_id=chat_id, message_id=message_id, text=welcome_text, reply_markup=markup, parse_mode="HTML")
        except Exception:
            bot.send_message(chat_id, welcome_text, reply_markup=markup, parse_mode="HTML")
    else:
        bot.send_message(chat_id, welcome_text, reply_markup=markup, parse_mode="HTML")


@bot.message_handler(commands=["start"])
def send_welcome(message):
    chat_id = message.chat.id
    parts = message.text.split()
    referrer_id = None
    if len(parts) > 1 and parts[1].startswith("ref_"):
        try:
            referrer_id = int(parts[1].split("_")[1])
        except Exception:
            pass

    is_new_user = not stats_manager.is_user_registered(chat_id)

    try:
        stats_manager.register_visit(chat_id, username=message.from_user.username, first_name=message.from_user.first_name)
    except Exception:
        pass

    if is_new_user and referrer_id and referrer_id != chat_id:
        try:
            stats_manager.add_user_credits(referrer_id, 1)
            stats_manager.set_user_referred_by(chat_id, referrer_id)
            new_user_name = message.from_user.first_name or "Someone"
            ref_notify = f"User named {new_user_name} joined through your link and you got 1 credit"
            bot.send_message(referrer_id, ref_notify)
        except Exception:
            pass

    if not is_owner(chat_id):
        if stats_manager.is_user_banned(chat_id):
            send_banned_notice(chat_id)
            return
        if stats_manager.is_maintenance_mode():
            send_maintenance_notice(chat_id)
            return

    user_record = db_module.get_user(chat_id)
    if user_record and user_record.get("verified"):
        send_welcome_dashboard(chat_id)
        return

    send_force_join_welcome(chat_id)


@bot.callback_query_handler(func=lambda call: call.data == "start_bypass")
def handle_start_bypass(call):
    chat_id = call.message.chat.id
    try:
        bot.answer_callback_query(call.id)
    except Exception:
        pass

    if not enforce_user_access(chat_id, message_id=call.message.message_id):
        return

    if stats_manager.get_bot_mode() == "paid":
        credits = stats_manager.get_user_credits(chat_id)
        if credits <= 0:
            send_zero_credits_dashboard(chat_id, message_id=call.message.message_id)
            return

    user_states[chat_id] = {"step": "AWAITING_MOBILE"}
    step1_text = get_ui_card(
        step_num="1",
        title="Mobile Verification",
        description="Please send the <b>10-digit Mobile Number</b> linked to the record.",
    )
    try:
        bot.edit_message_text(
            chat_id=chat_id,
            message_id=call.message.message_id,
            text=step1_text,
            parse_mode="HTML",
        )
    except Exception:
        bot.send_message(chat_id, step1_text, parse_mode="HTML")


def get_admin_dashboard_markup():
    markup = types.InlineKeyboardMarkup(row_width=2)
    mode = stats_manager.get_bot_mode()
    maintenance = stats_manager.is_maintenance_mode()

    mode_btn_text = "🔓 Mode: FREE" if mode == "free" else "🔒 Mode: PAID"
    maint_btn_text = "🛠 Maintenance: ON" if maintenance else "✅ Maintenance: OFF"
    fb_btn_text = "🛑 Stop FB Batch" if FB_BATCH_STATE["is_running"] else f"🔥 Auto FB Batch ({len(FB_BATCH_STATE['firebase_dbs'])})"

    btn_toggle_mode = types.InlineKeyboardButton(mode_btn_text, callback_data="admin_toggle_mode")
    btn_toggle_maint = types.InlineKeyboardButton(maint_btn_text, callback_data="admin_toggle_maintenance")
    btn_set_def_credits = types.InlineKeyboardButton("💳 Default Credits", callback_data="admin_set_default_credits")
    btn_sys_settings = types.InlineKeyboardButton("⚙️ System Settings", callback_data="admin_settings_menu")
    btn_view_recent_cracks = types.InlineKeyboardButton("👁 Recent Cracks", callback_data="admin_view_recent_cracks")
    btn_grant_credits = types.InlineKeyboardButton("➕ Grant Credits", callback_data="admin_grant_credits")
    btn_broadcast = types.InlineKeyboardButton("📢 Broadcast", callback_data="admin_broadcast")
    btn_ban_user = types.InlineKeyboardButton("🚫 Ban User", callback_data="admin_ban_user")
    btn_unban_user = types.InlineKeyboardButton("✅ Unban User", callback_data="admin_unban_user")
    btn_view_users = types.InlineKeyboardButton("👥 List Users", callback_data="admin_view_users_page_1")
    btn_export_users = types.InlineKeyboardButton("📥 Export Users", callback_data="admin_download_users")
    btn_view_logs = types.InlineKeyboardButton("👁 Error Logs", callback_data="admin_view_logs")
    btn_export_logs = types.InlineKeyboardButton("📥 Export Logs", callback_data="admin_download_logs")
    btn_cracked = types.InlineKeyboardButton("📂 Cracked DB", callback_data="admin_download_cracked")
    btn_ping = types.InlineKeyboardButton("🏓 Ping", callback_data="admin_ping")
    btn_stats = types.InlineKeyboardButton("🔄 Refresh Stats", callback_data="admin_stats")
    btn_add_fb = types.InlineKeyboardButton("🔗 Add Firebase URLs", callback_data="admin_add_firebase")
    btn_clear_fb = types.InlineKeyboardButton("🗑️ Clear Firebase", callback_data="admin_clear_firebase")
    btn_run_fb = types.InlineKeyboardButton(fb_btn_text, callback_data="admin_auto_fb_batch")
    btn_set_loc = types.InlineKeyboardButton("📍 Set IN Location", callback_data="admin_set_fb_location")

    markup.add(btn_toggle_mode, btn_toggle_maint)
    markup.add(btn_set_def_credits, btn_sys_settings)
    markup.add(btn_view_recent_cracks, btn_grant_credits)
    markup.add(btn_broadcast, btn_ban_user)
    markup.add(btn_unban_user, btn_view_users)
    markup.add(btn_export_users, btn_view_logs)
    markup.add(btn_export_logs, btn_cracked)
    markup.add(btn_add_fb, btn_clear_fb)
    markup.add(btn_run_fb, btn_set_loc)
    markup.add(btn_ping, btn_stats)
    return markup


def send_admin_dashboard(chat_id):
    summary = (
        f"{stats_manager.get_stats_summary(user_states)}\n"
        f"🔥 <b>Firebase Batch DBs:</b> <code>{len(FB_BATCH_STATE['firebase_dbs'])}</code> "
        f"(Batch: <code>{FB_BATCH_STATE['batch_size']}</code>)\n"
        f"{meta_line()}"
    )
    markup = get_admin_dashboard_markup()
    bot.send_message(chat_id, summary, reply_markup=markup, parse_mode="HTML")


@bot.callback_query_handler(func=lambda call: call.data.startswith("admin_"))
def handle_admin_callbacks(call):
    chat_id = call.message.chat.id
    if chat_id not in ADMIN_IDS:
        try:
            bot.answer_callback_query(call.id, "Access Denied!")
        except Exception:
            pass
        return

    try:
        bot.answer_callback_query(call.id)
    except Exception:
        pass

    action = call.data
    if action == "admin_stats":
        summary = (
            f"{stats_manager.get_stats_summary(user_states)}\n"
            f"🔥 <b>Firebase Batch DBs:</b> <code>{len(FB_BATCH_STATE['firebase_dbs'])}</code> "
            f"(Batch: <code>{FB_BATCH_STATE['batch_size']}</code>)\n"
            f"{meta_line()}"
        )
        markup = get_admin_dashboard_markup()
        try:
            bot.edit_message_text(chat_id=chat_id, message_id=call.message.message_id, text=summary, reply_markup=markup, parse_mode="HTML")
        except Exception:
            pass

    elif action == "admin_add_firebase":
        user_states[chat_id] = {"step": "AWAITING_ADMIN_FIREBASE_URLS"}
        cancel_markup = types.ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
        cancel_markup.add("Cancel")
        bot.send_message(
            chat_id,
            "🔗 <b>Add Firebase RTDB URLs</b>\n\n"
            "Send one or more <code>firebaseio.com</code> / <code>firebasedatabase.app</code> URLs.\n"
            f"{meta_line()}\n\n"
            "Type <b>Cancel</b> to abort.",
            reply_markup=cancel_markup,
            parse_mode="HTML",
        )

    elif action == "admin_clear_firebase":
        FB_BATCH_STATE["firebase_dbs"].clear()
        bot.send_message(
            chat_id,
            f"🗑️ <b>All Firebase batch URLs cleared.</b>\n{meta_line()}",
            parse_mode="HTML",
        )

    elif action == "admin_set_fb_location":
        user_states[chat_id] = {"step": "AWAITING_ADMIN_FB_LOCATION"}
        cancel_markup = types.ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
        cancel_markup.add("Cancel")
        bot.send_message(
            chat_id,
            "📍 <b>Set India Location / Coordinates</b>\n\n"
            "Send location (e.g. <code>India</code>) or <code>Location | Lat | Lon</code> (e.g. <code>India | 20.5937 | 78.9629</code>):\n\n"
            "Type <b>Cancel</b> to abort.",
            reply_markup=cancel_markup,
            parse_mode="HTML",
        )

    elif action == "admin_auto_fb_batch":
        if FB_BATCH_STATE["is_running"]:
            FB_BATCH_STATE["is_running"] = False
            fut = FB_BATCH_STATE.get("future")
            if fut and not fut.done():
                fut.cancel()
            bot.send_message(
                chat_id,
                f"🛑 <b>Auto Firebase Batch stopped.</b>\n{meta_line()}",
                parse_mode="HTML",
                reply_markup=get_admin_dashboard_markup(),
            )
            return

        if not FB_BATCH_STATE["firebase_dbs"]:
            bot.send_message(
                chat_id,
                f"❌ Please add at least one Firebase URL first via <b>Add Firebase URLs</b>.\n{meta_line()}",
                parse_mode="HTML",
            )
            return

        FB_BATCH_STATE["is_running"] = True
        status_msg = bot.send_message(
            chat_id,
            f"⚡ <b>Starting Auto Firebase Batch...</b>\n{meta_line()}",
            parse_mode="HTML",
            reply_markup=get_admin_dashboard_markup(),
        )

        async def _run_fb_batch():
            try:
                runner = AutoFirebaseBatchRunner(
                    bot_instance=bot,
                    chat_id=chat_id,
                    message_id=status_msg.message_id,
                    firebase_dbs=list(FB_BATCH_STATE["firebase_dbs"]),
                    batch_size=FB_BATCH_STATE["batch_size"],
                    location=FB_BATCH_STATE["location"],
                    latitude=FB_BATCH_STATE["latitude"],
                    longitude=FB_BATCH_STATE["longitude"],
                    country=FB_BATCH_STATE["country"],
                    reply_markup=get_admin_dashboard_markup(),
                )
                runner.worker_fn = runner._default_worker
                summary = await runner.run(lambda: FB_BATCH_STATE["is_running"])
                FB_BATCH_STATE["is_running"] = False
                processed = summary["processed"]
                sample = [
                    f"• <code>{esc(p['phone'])}</code> ({esc(p['cid'][:10])}) — {p['status']}"
                    for p in processed[:12]
                ]
                if len(processed) > 12:
                    sample.append(f"• <i>...and {len(processed) - 12} more</i>")
                body = "\n".join(sample) if sample else "<i>No online candidates matched.</i>"
                await asyncio.to_thread(
                    lambda: bot.send_message(
                        chat_id,
                        f"✅ <b>AUTO FIREBASE BATCH FINISHED</b>\n"
                        f"📦 <b>Batches Run:</b> <code>{summary['batches_run']}</code>\n"
                        f"📱 <b>Candidates Processed:</b> <code>{len(processed)}</code>\n"
                        f"━━━━━━━━━━━━━━━━━━━━\n"
                        f"{body}\n"
                        f"━━━━━━━━━━━━━━━━━━━━\n"
                        f"{meta_line()}",
                        parse_mode="HTML",
                        reply_markup=get_admin_dashboard_markup(),
                    )
                )
            except asyncio.CancelledError:
                FB_BATCH_STATE["is_running"] = False
            except Exception as exc:
                FB_BATCH_STATE["is_running"] = False
                await asyncio.to_thread(
                    lambda: bot.send_message(
                        chat_id,
                        f"❌ <b>Auto Firebase Batch Error:</b> <code>{esc(exc)}</code>\n{meta_line()}",
                        parse_mode="HTML",
                        reply_markup=get_admin_dashboard_markup(),
                    )
                )

        FB_BATCH_STATE["future"] = asyncio.run_coroutine_threadsafe(_run_fb_batch(), loop)

    elif action == "admin_settings_menu":
        cooldown = stats_manager.get_cooldown_seconds()
        max_concurrent = stats_manager.get_max_concurrent_tasks()
        settings_text = (
            "⚙️ <b>SYSTEM CONFIGURATION SETTINGS</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"⏳ Cooldown Timer:  <b>{cooldown}s</b>\n"
            f"⚡ Max Concurrency:  <b>{max_concurrent} tasks</b>\n"
            f"📦 FB Batch Size:   <b>{FB_BATCH_STATE['batch_size']}</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"{meta_line()}\n"
            "Choose a setting to adjust below:"
        )
        markup = types.InlineKeyboardMarkup(row_width=2)
        btn_cooldown = types.InlineKeyboardButton(f"⏳ Cooldown ({cooldown}s)", callback_data="admin_set_cooldown")
        btn_concurrency = types.InlineKeyboardButton(f"⚡ Max Concurrent ({max_concurrent})", callback_data="admin_set_concurrent")
        btn_back = types.InlineKeyboardButton("🔙 Back to Main", callback_data="admin_stats")
        markup.add(btn_cooldown, btn_concurrency)
        markup.add(btn_back)
        try:
            bot.edit_message_text(chat_id=chat_id, message_id=call.message.message_id, text=settings_text, reply_markup=markup, parse_mode="HTML")
        except Exception:
            pass

    elif action == "admin_set_cooldown":
        user_states[chat_id] = {"step": "AWAITING_ADMIN_COOLDOWN"}
        cancel_markup = types.ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
        cancel_markup.add("Cancel")
        bot.send_message(chat_id, "⏳ <b>Set Global Cooldown</b>\n\n👇 Please enter the global cooldown period in seconds:\n\nType <b>Cancel</b> to abort.", reply_markup=cancel_markup, parse_mode="HTML")

    elif action == "admin_set_concurrent":
        user_states[chat_id] = {"step": "AWAITING_ADMIN_MAX_CONCURRENT"}
        cancel_markup = types.ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
        cancel_markup.add("Cancel")
        bot.send_message(chat_id, "⚡ <b>Set Max Concurrency Limit</b>\n\n👇 Please enter the maximum number of concurrent tasks allowed:\n\nType <b>Cancel</b> to abort.", reply_markup=cancel_markup, parse_mode="HTML")

    elif action == "admin_view_recent_cracks":
        data = stats_manager.load_stats()
        history = data.get("cracked_history", [])
        recent = history[-5:]
        msg_text = "👁 <b>RECENT CRACKED DETAILS (Last 5)</b>\n"
        msg_text += "━━━━━━━━━━━━━━━━━━━━━━\n"
        if not recent:
            msg_text += "<i>No successful crack history found in database.</i>\n"
        else:
            for idx, record in enumerate(reversed(recent), 1):
                timestamp = record.get("timestamp", "N/A")
                fname = record.get("first_name", "N/A")
                uname = record.get("username", "N/A")
                hname = record.get("name", "N/A")
                mobile_num = record.get("mobile", "N/A")
                uid_num = record.get("uid", "N/A")
                pwd = record.get("password", "N/A")
                eid_num = record.get("eid", "N/A")
                uname_str = f" (@{uname})" if uname and uname != "N/A" else ""
                msg_text += (
                    f"🎯 <b>{idx}. {hname}</b>\n"
                    f"  ├─ 📅 Time: <code>{timestamp}</code>\n"
                    f"  ├─ 👤 User: {fname}{uname_str}\n"
                    f"  ├─ 📞 Mobile: <code>{mobile_num}</code>\n"
                    f"  ├─ 🆔 EID: <code>{eid_num}</code>\n"
                    f"  ├─ 🔑 ID: <code>{uid_num}</code>\n"
                    f"  └─ 🔓 Password: <code>{pwd}</code>\n"
                    f"──────────────────────\n"
                )
        msg_text += f"━━━━━━━━━━━━━━━━━━━━━━\n{meta_line()}"
        markup = types.InlineKeyboardMarkup(row_width=2)
        btn_refresh = types.InlineKeyboardButton("🔄 Refresh Feed", callback_data="admin_view_recent_cracks")
        btn_back = types.InlineKeyboardButton("🔙 Back to Dashboard", callback_data="admin_stats")
        markup.add(btn_refresh, btn_back)
        try:
            bot.edit_message_text(chat_id=chat_id, message_id=call.message.message_id, text=msg_text, reply_markup=markup, parse_mode="HTML")
        except Exception:
            pass

    elif action == "admin_toggle_mode":
        current_mode = stats_manager.get_bot_mode()
        new_mode = "paid" if current_mode == "free" else "free"
        stats_manager.set_bot_mode(new_mode)
        summary = f"{stats_manager.get_stats_summary(user_states)}\n{meta_line()}"
        markup = get_admin_dashboard_markup()
        try:
            bot.edit_message_text(chat_id=chat_id, message_id=call.message.message_id, text=summary, reply_markup=markup, parse_mode="HTML")
        except Exception:
            pass

    elif action == "admin_toggle_maintenance":
        new_state = not stats_manager.is_maintenance_mode()
        stats_manager.set_maintenance_mode(new_state)
        status = "ENABLED" if new_state else "DISABLED"
        try:
            bot.answer_callback_query(call.id, text=f"Maintenance mode {status}", show_alert=True)
        except Exception:
            pass
        summary = f"{stats_manager.get_stats_summary(user_states)}\n{meta_line()}"
        markup = get_admin_dashboard_markup()
        try:
            bot.edit_message_text(chat_id=chat_id, message_id=call.message.message_id, text=summary, reply_markup=markup, parse_mode="HTML")
        except Exception:
            pass

    elif action == "admin_ping":
        start = time.time()
        try:
            stats_manager.load_stats()
            db_ms = int((time.time() - start) * 1000)
            tg_start = time.time()
            bot.get_me()
            tg_ms = int((time.time() - tg_start) * 1000)
            ping_text = (
                "🏓 <b>PING REPORT</b>\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                f"  ├─ Telegram API:  <code>{tg_ms} ms</code>\n"
                f"  └─ MongoDB:       <code>{db_ms} ms</code>\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                f"{meta_line()}"
            )
        except Exception as e:
            ping_text = f"❌ Ping failed: <code>{esc(e)}</code>\n{meta_line()}"
        markup = types.InlineKeyboardMarkup()
        markup.add(types.InlineKeyboardButton("🔙 Back to Panel", callback_data="admin_stats"))
        try:
            bot.edit_message_text(chat_id=chat_id, message_id=call.message.message_id, text=ping_text, reply_markup=markup, parse_mode="HTML")
        except Exception:
            bot.send_message(chat_id, ping_text, reply_markup=markup, parse_mode="HTML")

    elif action == "admin_ban_user":
        user_states[chat_id] = {"step": "AWAITING_ADMIN_BAN_USER_ID"}
        cancel_markup = types.ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
        cancel_markup.add("Cancel")
        bot.send_message(chat_id, "🚫 <b>Ban User</b>\n\n👇 Enter the Telegram User ID to ban:\n\nType <b>Cancel</b> to abort.", reply_markup=cancel_markup, parse_mode="HTML")

    elif action == "admin_unban_user":
        user_states[chat_id] = {"step": "AWAITING_ADMIN_UNBAN_USER_ID"}
        cancel_markup = types.ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
        cancel_markup.add("Cancel")
        bot.send_message(chat_id, "✅ <b>Unban User</b>\n\n👇 Enter the Telegram User ID to unban:\n\nType <b>Cancel</b> to abort.", reply_markup=cancel_markup, parse_mode="HTML")

    elif action == "admin_set_default_credits":
        user_states[chat_id] = {"step": "AWAITING_ADMIN_DEFAULT_CREDITS"}
        cancel_markup = types.ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
        cancel_markup.add("Cancel")
        bot.send_message(chat_id, "💳 <b>Set Default Credits</b>\n\n👇 Please enter the default credits count for new users:\n\nType <b>Cancel</b> to abort.", reply_markup=cancel_markup, parse_mode="HTML")

    elif action == "admin_grant_credits":
        user_states[chat_id] = {"step": "AWAITING_ADMIN_GRANT_USER_ID"}
        cancel_markup = types.ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
        cancel_markup.add("Cancel")
        bot.send_message(chat_id, "➕ <b>Grant User Credits</b>\n\n👇 Please enter the Telegram User ID (Chat ID) of the target user:\n\nType <b>Cancel</b> to abort.", reply_markup=cancel_markup, parse_mode="HTML")

    elif action == "admin_broadcast":
        user_states[chat_id] = {"step": "AWAITING_BROADCAST_MSG"}
        cancel_markup = types.ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
        cancel_markup.add("Cancel")
        bot.send_message(chat_id, "📢 <b>Broadcast Command Triggered</b>\n\n👇 Kripya niche text, image, document ya forward message send karein jo aap saare bot users ko bhejna chahte hain.\n\nType <b>Cancel</b> to abort.", reply_markup=cancel_markup, parse_mode="HTML")

    elif action == "admin_download_cracked":
        bot.send_message(chat_id, "⏳ <b>Fetching Cracked Data Database Report...</b>", parse_mode="HTML")
        import shutil

        permanent_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cracked_history.txt")
        temp_report_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cracked_history_temp.txt")

        if os.path.exists(permanent_path) and os.path.getsize(permanent_path) > 0:
            try:
                shutil.copy(permanent_path, temp_report_path)
                report_path = temp_report_path
            except Exception:
                report_path = stats_manager.get_cracked_data_file_path()
        else:
            report_path = stats_manager.get_cracked_data_file_path()

        if report_path and os.path.exists(report_path):
            with open(report_path, "rb") as f:
                bot.send_document(chat_id, f, caption=f"📂 <b>Database Log</b>\n{meta_line()}")
            try:
                os.remove(report_path)
            except Exception:
                pass
        else:
            bot.send_message(chat_id, "❌ Failed to generate report or database is empty.", parse_mode="HTML")

    elif action == "admin_download_users":
        bot.send_message(chat_id, "⏳ <b>Generating User List...</b>", parse_mode="HTML")
        data = stats_manager.load_stats()
        users = data.get("users", [])
        def_credits = stats_manager.get_default_credits()
        if not users:
            bot.send_message(chat_id, "❌ No registered users found in the database.", parse_mode="HTML")
        else:
            users_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "users_list.txt")
            with open(users_file, "w", encoding="utf-8") as f:
                f.write(f"🔒 REGISTERED BOT USERS REPORT ({len(users)} total) | {now_ist_12h_str()} | {FB_BATCH_STATE['location']}\n")
                f.write("============================================================\n\n")
                for idx, u in enumerate(users, 1):
                    if isinstance(u, dict):
                        cid = u.get("chat_id", "N/A")
                        fname = u.get("first_name", "N/A")
                        uname = u.get("username", "N/A")
                        joined = u.get("joined", "N/A")
                        credits = u.get("credits", def_credits)
                        uname_str = f" (@{uname})" if uname and uname != "N/A" else ""
                        f.write(f"{idx}. 👤 {fname}{uname_str}\n   🆔 ID: {cid} | 💳 Credits: {credits} | 📅 Joined: {joined}\n\n")
                    else:
                        f.write(f"{idx}. 🆔 User ID: {u}\n\n")
            with open(users_file, "rb") as f:
                bot.send_document(chat_id, f, caption=f"👤 <b>Registered Bot Users List ({len(users)} users)</b>")
            try:
                os.remove(users_file)
            except Exception:
                pass

    elif action == "admin_download_logs":
        bot.send_message(chat_id, "⏳ <b>Fetching Secure Error Logs...</b>", parse_mode="HTML")
        log_path = stats_manager.get_error_log_file_path()
        if log_path and os.path.exists(log_path):
            with open(log_path, "rb") as f:
                bot.send_document(chat_id, f, caption=f"⚠️ <b>User Error Logs</b>\n{meta_line()}")
        else:
            bot.send_message(chat_id, "✅ No user errors have been logged yet or log file is empty.", parse_mode="HTML")

    elif action.startswith("admin_view_users_page_"):
        try:
            page = int(action.split("_")[-1])
        except Exception:
            page = 1

        data = stats_manager.load_stats()
        users = data.get("users", [])

        if not users:
            try:
                bot.edit_message_text(chat_id=chat_id, message_id=call.message.message_id, text="❌ No registered users found in the database.", reply_markup=get_admin_dashboard_markup(), parse_mode="HTML")
            except Exception:
                pass
            return

        PAGE_SIZE = 5
        total_users = len(users)
        total_pages = max(1, (total_users + PAGE_SIZE - 1) // PAGE_SIZE)
        page = max(1, min(page, total_pages))
        start_idx = (page - 1) * PAGE_SIZE
        end_idx = start_idx + PAGE_SIZE
        page_users = users[start_idx:end_idx]

        msg_text = f"👥 <b>USER MANAGEMENT DECK (Page {page}/{total_pages})</b>\n"
        msg_text += "━━━━━━━━━━━━━━━━━━━━━━\n"

        def_credits = stats_manager.get_default_credits()
        for idx, u in enumerate(page_users, start=start_idx + 1):
            if isinstance(u, dict):
                cid = u.get("chat_id", "N/A")
                fname = u.get("first_name", "N/A")
                uname = u.get("username", "N/A")
                joined = u.get("joined", "N/A")
                credits = u.get("credits", def_credits)
                banned = u.get("banned", False)

                uname_str = f" (@{uname})" if uname and uname != "N/A" else ""
                credit_status = f"<code>{credits} 💳</code>" if credits > 0 else "<code>0 💳</code> (Exhausted ❌)"
                ban_status = " 🚫 BANNED" if banned else ""

                msg_text += (
                    f"👤 <b>{idx}. {fname}</b>{uname_str}{ban_status}\n"
                    f"  ├─ 🆔 ID: <code>{cid}</code>\n"
                    f"  ├─ 💳 Balance: {credit_status}\n"
                    f"  └─ 📅 Joined: <code>{joined}</code>\n\n"
                )
            else:
                msg_text += f"🆔 User ID: <code>{u}</code>\n──────────────────────\n\n"

        msg_text += "━━━━━━━━━━━━━━━━━━━━━━\n"
        msg_text += f"Total registered users: <b>{total_users}</b>\n{meta_line()}"

        markup = types.InlineKeyboardMarkup(row_width=2)
        nav_buttons = []
        if page > 1:
            nav_buttons.append(types.InlineKeyboardButton("⬅️ Previous", callback_data=f"admin_view_users_page_{page-1}"))
        if page < total_pages:
            nav_buttons.append(types.InlineKeyboardButton("➡️ Next", callback_data=f"admin_view_users_page_{page+1}"))

        if nav_buttons:
            markup.add(*nav_buttons)

        btn_export = types.InlineKeyboardButton("📥 Export Users List", callback_data="admin_download_users")
        btn_back = types.InlineKeyboardButton("🔙 Back to Dashboard", callback_data="admin_stats")
        markup.add(btn_export, btn_back)

        try:
            bot.edit_message_text(chat_id=chat_id, message_id=call.message.message_id, text=msg_text, reply_markup=markup, parse_mode="HTML")
        except Exception:
            pass

    elif action == "admin_view_logs":
        log_path = stats_manager.get_error_log_file_path()
        if not log_path or not os.path.exists(log_path):
            msg_text = "✅ <b>No user errors have been logged yet or log file is empty.</b>"
        else:
            try:
                with open(log_path, "r", encoding="utf-8") as f:
                    lines = f.readlines()

                last_lines = [line.strip() for line in lines if line.strip()][-10:]

                msg_text = f"⚠️ <b>SYSTEM DIAGNOSTIC LOGS (Last {len(last_lines)})</b>\n"
                msg_text += "━━━━━━━━━━━━━━━━━━━━━━\n"

                for line in last_lines:
                    try:
                        timestamp_part, rest = line.split("] User: ", 1)
                        timestamp = timestamp_part.replace("[", "")
                        user_info_part, error_part = rest.split(" | Error: ", 1)

                        msg_text += (
                            f"📅 <code>{timestamp}</code>\n"
                            f"👤 <b>User:</b> <code>{user_info_part}</code>\n"
                            f"❌ <b>Error:</b> <code>{error_part}</code>\n"
                            f"──────────────────────\n"
                        )
                    except Exception:
                        msg_text += f"▪️ <code>{line}</code>\n──────────────────────\n"

                msg_text += f"━━━━━━━━━━━━━━━━━━━━━━\n{meta_line()}"
            except Exception as e:
                msg_text = f"❌ <b>Error reading log file:</b> <code>{e}</code>"

        markup = types.InlineKeyboardMarkup(row_width=2)
        btn_refresh = types.InlineKeyboardButton("🔄 Refresh Logs", callback_data="admin_view_logs")
        btn_export = types.InlineKeyboardButton("📥 Export Logs", callback_data="admin_download_logs")
        btn_back = types.InlineKeyboardButton("🔙 Back to Dashboard", callback_data="admin_stats")
        markup.add(btn_refresh, btn_export)
        markup.add(btn_back)

        try:
            bot.edit_message_text(chat_id=chat_id, message_id=call.message.message_id, text=msg_text, reply_markup=markup, parse_mode="HTML")
        except Exception:
            pass


@bot.callback_query_handler(func=lambda call: call.data.startswith("mp|"))
def handle_manual_pref_selection(call):
    chat_id = call.message.chat.id
    try:
        bot.answer_callback_query(call.id)
    except Exception:
        pass

    if not enforce_user_access(chat_id, message_id=call.message.message_id):
        return

    parts = call.data.split("|")
    action = parts[1]

    state = user_states.get(chat_id, {})
    number = state.get("num", "")

    if action == "manual":
        user_states[chat_id] = {"step": "AWAITING_NAME", "num": number, "prefix": ""}
        prompt_text = "Send me the <b>Holder Name</b> exactly as printed on the document."
        msg_text = get_ui_card(
            step_num="2",
            title="Holder Name",
            description=prompt_text,
            target=number,
        )
        try:
            bot.edit_message_text(
                chat_id=chat_id,
                message_id=call.message.message_id,
                text=msg_text,
                parse_mode="HTML",
            )
        except Exception:
            bot.send_message(chat_id, msg_text, parse_mode="HTML")
    else:
        name = "Mr" if action == "Mr." else "Mrs"
        dob = None

        status_msg = get_ui_card(
            step_num="3",
            title="EID Retrieval",
            description=f"⏳ <b>Initializing target {number}...</b>\n\nPlease wait...",
        )
        try:
            bot.edit_message_text(
                chat_id=chat_id,
                message_id=call.message.message_id,
                text=status_msg,
                parse_mode="HTML",
            )
        except Exception:
            bot.send_message(chat_id, status_msg, parse_mode="HTML")

        user_states[chat_id] = {"step": "PROCESSING"}

        user_info = {
            "username": call.from_user.username or "N/A",
            "first_name": call.from_user.first_name or "N/A",
        }

        asyncio.run_coroutine_threadsafe(execute_and_reset(chat_id, name, number, dob, user_info=user_info), loop)


@bot.callback_query_handler(func=lambda call: call.data == "refresh_zero_credits")
def handle_refresh_zero_credits(call):
    chat_id = call.message.chat.id
    try:
        bot.answer_callback_query(call.id, text="Checking credits...", show_alert=False)
    except Exception:
        pass

    if not enforce_user_access(chat_id, message_id=call.message.message_id):
        return

    is_admin = is_owner(chat_id)
    mode = stats_manager.get_bot_mode()

    if is_admin or mode == "free":
        send_welcome_dashboard(chat_id, message_id=call.message.message_id)
        return

    credits = stats_manager.get_user_credits(chat_id)
    if credits > 0:
        try:
            bot.send_message(chat_id, f"🎉 <b>Credits Received!</b> Aapke account me {credits} credits aa gaye hain.", parse_mode="HTML")
        except Exception:
            pass
        send_welcome_dashboard(chat_id, message_id=call.message.message_id)
    else:
        send_zero_credits_dashboard(chat_id, message_id=call.message.message_id)
        try:
            bot.answer_callback_query(call.id, text="Still 0 credits. Invite friends or contact admin.", show_alert=True)
        except Exception:
            pass


@bot.callback_query_handler(func=lambda call: call.data in ("verify_membership", "check_joined_status"))
def handle_verify_membership(call):
    chat_id = call.message.chat.id
    try:
        bot.answer_callback_query(call.id)
    except Exception:
        pass

    if not is_owner(chat_id):
        if stats_manager.is_user_banned(chat_id):
            send_banned_notice(chat_id)
            return
        if stats_manager.is_maintenance_mode():
            send_maintenance_notice(chat_id)
            return

    if check_user_joined(chat_id):
        stats_manager.mark_user_verified(chat_id)
        try:
            bot.delete_message(chat_id=chat_id, message_id=call.message.message_id)
        except Exception:
            pass
        user_states[chat_id] = {"step": "IDLE"}
        send_welcome_dashboard(chat_id)
    else:
        try:
            bot.answer_callback_query(call.id, text="Join channel & group first!", show_alert=True)
        except Exception:
            pass
        send_force_join_welcome(chat_id, message_id=call.message.message_id, verification_failed=True)


@bot.callback_query_handler(func=lambda call: True)
def callback_query(call):
    chat_id = call.message.chat.id
    if call.data in ("verify_membership", "check_joined_status"):
        return
    if call.data.startswith("admin_") or call.data.startswith("mp|") or call.data == "refresh_zero_credits" or call.data == "start_bypass":
        return
    try:
        bot.answer_callback_query(call.id)
    except Exception:
        pass

    if not enforce_user_access(chat_id, message_id=call.message.message_id):
        return


@bot.message_handler(commands=["profile"])
def handle_profile(message):
    chat_id = message.chat.id
    if not enforce_user_access(chat_id):
        return

    try:
        str_chat_id = int(chat_id)
    except Exception:
        str_chat_id = chat_id

    data = stats_manager.load_stats()
    user_record = None
    for u in data.get("users", []):
        if isinstance(u, dict) and u.get("chat_id") == str_chat_id:
            user_record = u
            break

    if not user_record:
        try:
            stats_manager.register_visit(chat_id, username=message.from_user.username, first_name=message.from_user.first_name)
            data = stats_manager.load_stats()
            for u in data.get("users", []):
                if isinstance(u, dict) and u.get("chat_id") == str_chat_id:
                    user_record = u
                    break
        except Exception:
            pass

    join_date = user_record.get("joined", "N/A") if user_record else "N/A"
    credits = stats_manager.get_user_credits(chat_id)
    mode = stats_manager.get_bot_mode()

    history = data.get("cracked_history", [])
    success_count = sum(1 for r in history if r.get("chat_id") == str_chat_id)
    credits_str = "Unlimited 💳" if mode == "free" else f"{credits} 💳"

    profile_text = (
        "👤 <b>USER PROFILE DASHBOARD</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"  ├─ <b>First Name:</b> {message.from_user.first_name}\n"
        f"  ├─ <b>Username:</b> @{message.from_user.username or 'N/A'}\n"
        f"  ├─ <b>Telegram ID:</b> <code>{chat_id}</code>\n"
        f"  ├─ <b>Joined Date:</b> <code>{join_date}</code>\n"
        f"  ├─ <b>Credit Balance:</b> <b>{credits_str}</b>\n"
        f"  └─ <b>Success Checked:</b> <code>{success_count} ✅</code>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"{meta_line()}"
    )
    bot.send_message(chat_id, profile_text, parse_mode="HTML")


@bot.message_handler(commands=["refer"])
def handle_refer(message):
    chat_id = message.chat.id
    if not enforce_user_access(chat_id):
        return

    try:
        bot_username = bot.get_me().username
    except Exception:
        bot_username = "bot"

    referral_link = f"https://t.me/{bot_username}?start=ref_{chat_id}"
    data = stats_manager.load_stats()
    referred_count = 0
    for u in data.get("users", []):
        if isinstance(u, dict) and u.get("referred_by") == chat_id:
            referred_count += 1

    refer_text = (
        "🤝 <b>REFERRAL & INVITE SYSTEM</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "Apne dosto ko bot par invite karein aur har successful join par <b>1 Credit</b> payein!\n\n"
        "🔗 <b>Your Invite Link:</b>\n"
        f"<code>{referral_link}</code>\n\n"
        f"👥 <b>Total Referrals:</b> <code>{referred_count} joined</code>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"{meta_line()}\n"
        "💡 <i>Tip: Click the link above to copy it and share.</i>"
    )
    bot.send_message(chat_id, refer_text, parse_mode="HTML")


@bot.message_handler(commands=["admin", "panel"])
def handle_admin(message):
    chat_id = message.chat.id
    if chat_id not in ADMIN_IDS:
        bot.send_message(chat_id, "❌ <b>Access Denied!</b>\nThis command is restricted to bot owners only.", parse_mode="HTML")
        return
    send_admin_dashboard(chat_id)


@bot.message_handler(commands=["ping"])
def handle_ping(message):
    chat_id = message.chat.id
    if chat_id not in ADMIN_IDS:
        bot.send_message(chat_id, "❌ Owner-only command.", parse_mode="HTML")
        return
    start = time.time()
    stats_manager.load_stats()
    db_ms = int((time.time() - start) * 1000)
    tg_start = time.time()
    bot.get_me()
    tg_ms = int((time.time() - tg_start) * 1000)
    bot.send_message(
        chat_id,
        f"🏓 <b>Pong!</b>\nTelegram: <code>{tg_ms} ms</code>\nMongoDB: <code>{db_ms} ms</code>\n{meta_line()}",
        parse_mode="HTML",
    )


@bot.message_handler(commands=["stats"])
def handle_stats(message):
    chat_id = message.chat.id
    if chat_id not in ADMIN_IDS:
        bot.send_message(chat_id, "❌ Owner-only command.", parse_mode="HTML")
        return
    send_admin_dashboard(chat_id)


def perform_broadcast(message):
    admin_chat_id = message.chat.id
    users = db_module.get_all_users(include_banned=False)

    success = 0
    failed = 0
    total = len(users)

    if total == 0:
        bot.send_message(admin_chat_id, "⚠️ Broadcast completed: No users found in database.")
        return

    start_time = time.time()
    for u in users:
        if isinstance(u, dict):
            user_id = u.get("chat_id")
        else:
            user_id = u
        if not user_id:
            continue
        try:
            bot.copy_message(chat_id=user_id, from_chat_id=admin_chat_id, message_id=message.message_id)
            success += 1
            time.sleep(0.05)
        except Exception:
            failed += 1

    elapsed = int(time.time() - start_time)
    report = (
        "📢 <b>Broadcast Completed!</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📊 <b>Total Targeted:</b> <code>{total}</code>\n"
        f"✅ <b>Successfully Sent:</b> <code>{success}</code>\n"
        f"❌ <b>Failed / Blocked:</b> <code>{failed}</code>\n"
        f"⏱ <b>Time Taken:</b> <code>{elapsed} sec</code>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"{meta_line()}"
    )
    bot.send_message(admin_chat_id, report, parse_mode="HTML")


@bot.message_handler(content_types=["text", "photo", "audio", "video", "document", "sticker", "voice", "location", "contact", "video_note", "animation"])
def handle_all(message):
    chat_id = message.chat.id
    try:
        stats_manager.register_visit(chat_id, username=message.from_user.username, first_name=message.from_user.first_name)
    except Exception:
        pass

    state = user_states.get(chat_id, {})
    owner_admin_steps = {
        "AWAITING_BROADCAST_MSG",
        "AWAITING_ADMIN_COOLDOWN",
        "AWAITING_ADMIN_MAX_CONCURRENT",
        "AWAITING_ADMIN_DEFAULT_CREDITS",
        "AWAITING_ADMIN_GRANT_USER_ID",
        "AWAITING_ADMIN_GRANT_AMOUNT",
        "AWAITING_ADMIN_BAN_USER_ID",
        "AWAITING_ADMIN_UNBAN_USER_ID",
        "AWAITING_ADMIN_FIREBASE_URLS",
        "AWAITING_ADMIN_FB_LOCATION",
    }
    if state.get("step") not in owner_admin_steps:
        if message.text and message.text.strip().startswith("/start"):
            pass
        elif not enforce_user_access(chat_id):
            return

    state = user_states.get(chat_id, {})
    str_chat_id = str(chat_id)

    if state.get("step") == "AWAITING_BROADCAST_MSG":
        text_val = message.text.strip() if message.text else ""
        if text_val.lower() == "cancel":
            user_states[chat_id] = {"step": "IDLE"}
            bot.send_message(chat_id, "❌ Broadcast cancelled.", reply_markup=types.ReplyKeyboardRemove())
            send_admin_dashboard(chat_id)
            return

        user_states[chat_id] = {"step": "IDLE"}
        bot.send_message(chat_id, "🚀 <b>Broadcast started in background...</b>\nUsers ko delivery messages report send ki jayegi.", parse_mode="HTML", reply_markup=types.ReplyKeyboardRemove())
        threading.Thread(target=perform_broadcast, args=(message,), daemon=True).start()
        return

    if not message.text:
        return
    text = message.text.strip()

    if state.get("step") == "AWAITING_ADMIN_FIREBASE_URLS":
        if text.lower() == "cancel":
            user_states[chat_id] = {"step": "IDLE"}
            bot.send_message(chat_id, "❌ Action cancelled.", reply_markup=types.ReplyKeyboardRemove())
            send_admin_dashboard(chat_id)
            return
        parsed_urls = parse_firebase_links(text)
        if not parsed_urls:
            bot.send_message(chat_id, "⚠️ No valid Firebase RTDB URLs found. Send valid URLs or type <b>Cancel</b>:", parse_mode="HTML")
            return
        added = 0
        for u in parsed_urls:
            if u not in FB_BATCH_STATE["firebase_dbs"]:
                FB_BATCH_STATE["firebase_dbs"].append(u)
                added += 1
        user_states[chat_id] = {"step": "IDLE"}
        bot.send_message(
            chat_id,
            f"✅ Added <b>{added}</b> Firebase DB(s). Total loaded: <b>{len(FB_BATCH_STATE['firebase_dbs'])}</b>\n{meta_line()}",
            parse_mode="HTML",
            reply_markup=types.ReplyKeyboardRemove(),
        )
        send_admin_dashboard(chat_id)
        return

    if state.get("step") == "AWAITING_ADMIN_FB_LOCATION":
        if text.lower() == "cancel":
            user_states[chat_id] = {"step": "IDLE"}
            bot.send_message(chat_id, "❌ Action cancelled.", reply_markup=types.ReplyKeyboardRemove())
            send_admin_dashboard(chat_id)
            return
        parts = [p.strip() for p in text.split("|")]
        FB_BATCH_STATE["location"] = parts[0] or DEFAULT_LOCATION_IST
        if len(parts) >= 2 and parts[1]:
            FB_BATCH_STATE["latitude"] = parts[1]
        if len(parts) >= 3 and parts[2]:
            FB_BATCH_STATE["longitude"] = parts[2]
        user_states[chat_id] = {"step": "IDLE"}
        bot.send_message(
            chat_id,
            f"✅ Location & coordinates updated.\n{meta_line()}",
            parse_mode="HTML",
            reply_markup=types.ReplyKeyboardRemove(),
        )
        send_admin_dashboard(chat_id)
        return

    if state.get("step") == "AWAITING_ADMIN_COOLDOWN":
        if text.lower() == "cancel":
            user_states[chat_id] = {"step": "IDLE"}
            bot.send_message(chat_id, "❌ Action cancelled.", reply_markup=types.ReplyKeyboardRemove())
            send_admin_dashboard(chat_id)
            return
        if not text.isdigit():
            bot.send_message(chat_id, "⚠️ Invalid number. Please send an integer value:")
            return
        val = int(text)
        stats_manager.set_cooldown_seconds(val)
        user_states[chat_id] = {"step": "IDLE"}
        bot.send_message(chat_id, f"✅ Global cooldown set to <b>{val}s</b> successfully!", parse_mode="HTML", reply_markup=types.ReplyKeyboardRemove())
        send_admin_dashboard(chat_id)
        return

    if state.get("step") == "AWAITING_ADMIN_MAX_CONCURRENT":
        if text.lower() == "cancel":
            user_states[chat_id] = {"step": "IDLE"}
            bot.send_message(chat_id, "❌ Action cancelled.", reply_markup=types.ReplyKeyboardRemove())
            send_admin_dashboard(chat_id)
            return
        if not text.isdigit():
            bot.send_message(chat_id, "⚠️ Invalid number. Please send an integer value:")
            return
        val = int(text)
        stats_manager.set_max_concurrent_tasks(val)
        user_states[chat_id] = {"step": "IDLE"}
        bot.send_message(chat_id, f"✅ Max concurrency limit set to <b>{val}</b> successfully!", parse_mode="HTML", reply_markup=types.ReplyKeyboardRemove())
        send_admin_dashboard(chat_id)
        return

    if state.get("step") == "AWAITING_ADMIN_DEFAULT_CREDITS":
        if text.lower() == "cancel":
            user_states[chat_id] = {"step": "IDLE"}
            bot.send_message(chat_id, "❌ Action cancelled.", reply_markup=types.ReplyKeyboardRemove())
            send_admin_dashboard(chat_id)
            return
        if not text.isdigit():
            bot.send_message(chat_id, "⚠️ Invalid number. Please send an integer value:")
            return
        count = int(text)
        stats_manager.set_default_credits(count)
        user_states[chat_id] = {"step": "IDLE"}
        bot.send_message(chat_id, f"✅ Default credits set to <b>{count}</b> successfully!", parse_mode="HTML", reply_markup=types.ReplyKeyboardRemove())
        send_admin_dashboard(chat_id)
        return

    if state.get("step") == "AWAITING_ADMIN_GRANT_USER_ID":
        if text.lower() == "cancel":
            user_states[chat_id] = {"step": "IDLE"}
            bot.send_message(chat_id, "❌ Action cancelled.", reply_markup=types.ReplyKeyboardRemove())
            send_admin_dashboard(chat_id)
            return
        if not text.isdigit():
            bot.send_message(chat_id, "⚠️ Invalid User ID. Please send a valid numeric Telegram Chat ID:")
            return
        target_id = int(text)
        user_states[chat_id] = {"step": "AWAITING_ADMIN_GRANT_AMOUNT", "target_user_id": target_id}
        cancel_markup = types.ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
        cancel_markup.add("Cancel")
        bot.send_message(chat_id, f"➕ <b>Grant User Credits to ID:</b> <code>{target_id}</code>\n\n👇 Please enter the number of credits to add:\n\nType <b>Cancel</b> to abort.", reply_markup=cancel_markup, parse_mode="HTML")
        return

    if state.get("step") == "AWAITING_ADMIN_GRANT_AMOUNT":
        if text.lower() == "cancel":
            user_states[chat_id] = {"step": "IDLE"}
            bot.send_message(chat_id, "❌ Action cancelled.", reply_markup=types.ReplyKeyboardRemove())
            send_admin_dashboard(chat_id)
            return
        is_negative = text.startswith("-")
        clean_val = text[1:] if is_negative else text
        if not clean_val.isdigit():
            bot.send_message(chat_id, "⚠️ Invalid amount. Please send a numeric integer value:")
            return
        amount = int(clean_val)
        if is_negative:
            amount = -amount
        target_id = state.get("target_user_id")
        new_bal = stats_manager.add_user_credits(target_id, amount)
        user_states[chat_id] = {"step": "IDLE"}
        bot.send_message(chat_id, f"✅ Successfully updated credits for user <code>{target_id}</code>.\n💳 Balance: <b>{new_bal}</b>", parse_mode="HTML", reply_markup=types.ReplyKeyboardRemove())
        send_admin_dashboard(chat_id)
        return

    if state.get("step") == "AWAITING_ADMIN_BAN_USER_ID":
        if text.lower() == "cancel":
            user_states[chat_id] = {"step": "IDLE"}
            bot.send_message(chat_id, "❌ Action cancelled.", reply_markup=types.ReplyKeyboardRemove())
            send_admin_dashboard(chat_id)
            return
        if not text.isdigit():
            bot.send_message(chat_id, "⚠️ Invalid User ID.")
            return
        stats_manager.ban_user(int(text))
        user_states[chat_id] = {"step": "IDLE"}
        bot.send_message(chat_id, f"🚫 User <code>{text}</code> banned.", parse_mode="HTML", reply_markup=types.ReplyKeyboardRemove())
        send_admin_dashboard(chat_id)
        return

    if state.get("step") == "AWAITING_ADMIN_UNBAN_USER_ID":
        if text.lower() == "cancel":
            user_states[chat_id] = {"step": "IDLE"}
            bot.send_message(chat_id, "❌ Action cancelled.", reply_markup=types.ReplyKeyboardRemove())
            send_admin_dashboard(chat_id)
            return
        if not text.isdigit():
            bot.send_message(chat_id, "⚠️ Invalid User ID.")
            return
        stats_manager.unban_user(int(text))
        user_states[chat_id] = {"step": "IDLE"}
        bot.send_message(chat_id, f"✅ User <code>{text}</code> unbanned.", parse_mode="HTML", reply_markup=types.ReplyKeyboardRemove())
        send_admin_dashboard(chat_id)
        return

    if text.lower() in ["/cancel", "cancel", "reset", "/reset"]:
        if str_chat_id in aadhaar_engine.user_page_registry:
            aadhaar_engine.user_page_registry[str_chat_id]["value"] = "__CANCEL__"
        aadhaar_engine.buffered_inputs.pop(str_chat_id, None)

        if str_chat_id in aadhaar_engine.active_engines:
            eng = aadhaar_engine.active_engines.pop(str_chat_id, None)
            if eng:
                try:
                    asyncio.run_coroutine_threadsafe(eng.close(), loop)
                except Exception:
                    pass
        if str_chat_id in aadhaar_engine.active_tasks:
            try:
                aadhaar_engine.active_tasks.remove(str_chat_id)
            except Exception:
                pass

        user_states[chat_id] = {"step": "IDLE"}
        bot.send_message(chat_id, "❌ <b>Process Cancelled!</b>", parse_mode="HTML")
        send_welcome_dashboard(chat_id)
        return

    is_group = chat_id < 0
    starts_with_cmd = text.lower().startswith(("/aadhaar", "/aadhar"))
    extracted_target = None

    if is_group:
        if starts_with_cmd:
            cmd_len = len("/aadhaar") if text.lower().startswith("/aadhaar") else len("/aadhar")
            number_part = text[cmd_len:].strip()
            clean_num = re.sub(r"\D", "", number_part)
            if len(clean_num) == 10 and clean_num[0] in "6789":
                extracted_target = clean_num
            elif len(clean_num) > 10 and (number_part.startswith("+91") or clean_num.startswith(("91", "0"))):
                possible_target = clean_num[-10:]
                if possible_target[0] in "6789":
                    extracted_target = possible_target
    else:
        if starts_with_cmd:
            cmd_len = len("/aadhaar") if text.lower().startswith("/aadhaar") else len("/aadhar")
            number_part = text[cmd_len:].strip()
            clean_num = re.sub(r"\D", "", number_part)
            if len(clean_num) == 10 and clean_num[0] in "6789":
                extracted_target = clean_num
            elif len(clean_num) > 10 and (number_part.startswith("+91") or clean_num.startswith(("91", "0"))):
                possible_target = clean_num[-10:]
                if possible_target[0] in "6789":
                    extracted_target = possible_target
        else:
            clean_num = re.sub(r"\D", "", text)
            if len(clean_num) == 10 and clean_num[0] in "6789":
                extracted_target = clean_num
            elif len(clean_num) > 10 and (text.startswith("+91") or clean_num.startswith(("91", "0"))):
                possible_target = clean_num[-10:]
                if possible_target[0] in "6789":
                    extracted_target = possible_target

    if extracted_target:
        if stats_manager.get_bot_mode() == "paid":
            credits = stats_manager.get_user_credits(chat_id)
            if credits <= 0:
                send_zero_credits_dashboard(chat_id)
                return

        existing_record = db_module.find_user_cracked_record(chat_id, extracted_target)
        if existing_record:
            if stats_manager.get_bot_mode() == "paid":
                stats_manager.deduct_user_credit(chat_id)

            name = existing_record.get("name", "N/A")
            uid = existing_record.get("uid", "N/A")
            password = existing_record.get("password", "N/A")
            eid = existing_record.get("eid", "N/A")

            cached_text = (
                "🎉 <b>Record Found in Your History! (Instant Retrieval)</b>\n\n"
                f"👤 <b>Name:</b> <code>{name}</code>\n"
                f"📞 <b>Mobile:</b> <code>{extracted_target}</code>\n"
                f"🆔 <b>EID:</b> <code>{eid}</code>\n"
                f"🔢 <b>Document ID:</b> <code>[Redacted]</code>\n"
                f"🔑 <b>Password:</b> <code>{password}</code>\n\n"
                f"{meta_line()}\n"
                "⚡ <i>Data and PDF retrieved instantly from your personal chat history without OTPs.</i>"
            )
            bot.send_message(chat_id, cached_text, parse_mode="HTML")

            try:
                clean_uid = uid.replace(" ", "")
                pdf_path = None
                for fname in os.listdir(aadhaar_engine.CRACKED_DIR):
                    if fname.endswith(".pdf") and clean_uid in fname.replace(" ", ""):
                        pdf_path = os.path.join(aadhaar_engine.CRACKED_DIR, fname)
                        break

                if pdf_path and os.path.exists(pdf_path):
                    with open(pdf_path, "rb") as f:
                        bot.send_document(chat_id, f, caption="📄 <b>PDF (Unlocked)</b>")
            except Exception as e_pdf:
                print(f"⚠️ [CACHE] Failed to send cached PDF: {e_pdf}")

            send_welcome_dashboard(chat_id)
            return

        aadhaar_engine.user_page_registry.pop(str_chat_id, None)
        aadhaar_engine.buffered_inputs.pop(str_chat_id, None)

        if str_chat_id in aadhaar_engine.active_engines:
            eng = aadhaar_engine.active_engines.pop(str_chat_id, None)
            if eng:
                try:
                    asyncio.run_coroutine_threadsafe(eng.close(), loop)
                except Exception:
                    pass
        if str_chat_id in aadhaar_engine.active_tasks:
            try:
                aadhaar_engine.active_tasks.remove(str_chat_id)
            except Exception:
                pass

        aadhaar_engine.prewarm_engine(bot, chat_id, extracted_target)

        markup = types.InlineKeyboardMarkup(row_width=2)
        btn_male = types.InlineKeyboardButton("👨 Male", callback_data="mp|Mr.")
        btn_female = types.InlineKeyboardButton("👩 Female", callback_data="mp|Mrs.")
        btn_manual = types.InlineKeyboardButton("✏️ Enter Name Manually", callback_data="mp|manual")
        markup.add(btn_male, btn_female)
        markup.add(btn_manual)

        msg_text = get_ui_card(
            step_num="2",
            title="Gender / Prefix Selection",
            description="👇 <b>Select the gender/prefix of the holder:</b>",
            target=extracted_target,
            show_tip=True,
        )

        bot.send_message(chat_id, msg_text, reply_markup=markup, parse_mode="HTML")
        user_states[chat_id] = {"step": "AWAITING_MANUAL_PREF_SELECTION", "num": extracted_target}
        return

    if str_chat_id in aadhaar_engine.user_page_registry and aadhaar_engine.user_page_registry[str_chat_id].get("value") is None:
        aadhaar_engine.user_page_registry[str_chat_id]["value"] = text
        if chat_id < 0:
            try:
                bot.delete_message(chat_id, message.message_id)
            except Exception:
                pass
        return
    elif state.get("step") == "PROCESSING":
        aadhaar_engine.buffered_inputs[str_chat_id] = text
        if chat_id < 0:
            try:
                bot.delete_message(chat_id, message.message_id)
            except Exception:
                pass
        return

    if state.get("step") == "AWAITING_NAME":
        prefix = state.get("prefix", "")
        name = f"{prefix}{text}".strip()
        num = state.get("num", "")

        status_msg = get_ui_card(
            step_num="3",
            title="EID Retrieval",
            description=f"⏳ <b>Initializing target {num}...</b>\n\nPlease wait...",
        )
        bot.send_message(chat_id, status_msg, parse_mode="HTML")
        user_states[chat_id]["step"] = "PROCESSING"
        user_info = {
            "username": message.from_user.username or "N/A",
            "first_name": message.from_user.first_name or "N/A",
        }

        dob = None
        asyncio.run_coroutine_threadsafe(execute_and_reset(chat_id, name, num, dob, user_info=user_info), loop)
        return

    if state.get("step") == "AWAITING_MOBILE":
        if re.match(r"^\d{10}$", text):
            mobile = text

            existing_record = db_module.find_user_cracked_record(chat_id, mobile)
            if existing_record:
                if stats_manager.get_bot_mode() == "paid":
                    stats_manager.deduct_user_credit(chat_id)

                name = existing_record.get("name", "N/A")
                uid = existing_record.get("uid", "N/A")
                password = existing_record.get("password", "N/A")
                eid = existing_record.get("eid", "N/A")

                cached_text = (
                    "🎉 <b>Record Found in Your History! (Instant Retrieval)</b>\n\n"
                    f"👤 <b>Name:</b> <code>{name}</code>\n"
                    f"📞 <b>Mobile:</b> <code>{mobile}</code>\n"
                    f"🆔 <b>EID:</b> <code>{eid}</code>\n"
                    f"🔢 <b>Document ID:</b> <code>[Redacted]</code>\n"
                    f"🔑 <b>Password:</b> <code>{password}</code>\n\n"
                    f"{meta_line()}\n"
                    "⚡ <i>Data and PDF retrieved instantly from your personal chat history without OTPs.</i>"
                )
                bot.send_message(chat_id, cached_text, parse_mode="HTML")

                try:
                    clean_uid = uid.replace(" ", "")
                    pdf_path = None
                    for fname in os.listdir(aadhaar_engine.CRACKED_DIR):
                        if fname.endswith(".pdf") and clean_uid in fname.replace(" ", ""):
                            pdf_path = os.path.join(aadhaar_engine.CRACKED_DIR, fname)
                            break

                    if pdf_path and os.path.exists(pdf_path):
                        with open(pdf_path, "rb") as f:
                            bot.send_document(chat_id, f, caption="📄 <b>PDF (Unlocked)</b>")
                except Exception as e_pdf:
                    print(f"⚠️ [CACHE] Failed to send cached PDF: {e_pdf}")

                user_states[chat_id] = {"step": "IDLE"}
                send_welcome_dashboard(chat_id)
                return

            user_states[chat_id] = {"step": "AWAITING_NAME", "num": mobile, "prefix": ""}
            prompt_text = "Send me the <b>Holder Name</b> exactly as printed on the document."
            msg_text = get_ui_card(
                step_num="2",
                title="Holder Name",
                description=prompt_text,
                target=mobile,
            )
            bot.send_message(chat_id, msg_text, parse_mode="HTML")
            return

    if state.get("step") == "AWAITING_AADHAAR":
        id_num = text.strip().replace(" ", "")
        if re.match(r"^\d{12}$", id_num):
            existing_record = db_module.find_user_cracked_record(chat_id, id_num)
            if existing_record:
                if stats_manager.get_bot_mode() == "paid":
                    stats_manager.deduct_user_credit(chat_id)

                name = existing_record.get("name", "N/A")
                uid = existing_record.get("uid", "N/A")
                password = existing_record.get("password", "N/A")
                eid = existing_record.get("eid", "N/A")

                cached_text = (
                    "🎉 <b>Record Found in Your History! (Instant Retrieval)</b>\n\n"
                    f"👤 <b>Name:</b> <code>{name}</code>\n"
                    f"📞 <b>ID Input:</b> <code>[Redacted]</code>\n"
                    f"🆔 <b>EID:</b> <code>{eid}</code>\n"
                    f"🔢 <b>Document ID:</b> <code>[Redacted]</code>\n"
                    f"🔑 <b>Password:</b> <code>{password}</code>\n\n"
                    f"{meta_line()}\n"
                    "⚡ <i>Data and PDF retrieved instantly from your personal chat history without OTPs.</i>"
                )
                bot.send_message(chat_id, cached_text, parse_mode="HTML")

                try:
                    clean_uid = uid.replace(" ", "")
                    pdf_path = None
                    for fname in os.listdir(aadhaar_engine.CRACKED_DIR):
                        if fname.endswith(".pdf") and clean_uid in fname.replace(" ", ""):
                            pdf_path = os.path.join(aadhaar_engine.CRACKED_DIR, fname)
                            break

                    if pdf_path and os.path.exists(pdf_path):
                        with open(pdf_path, "rb") as f:
                            bot.send_document(chat_id, f, caption="📄 <b>PDF (Unlocked)</b>")
                except Exception as e_pdf:
                    print(f"⚠️ [CACHE] Failed to send cached PDF: {e_pdf}")

                user_states[chat_id] = {"step": "IDLE"}
                send_welcome_dashboard(chat_id)
                return

    if state.get("step") == "AWAITING_EID_INPUT":
        eid_num = text.strip()
        if len(eid_num) >= 10:
            existing_record = db_module.find_user_cracked_record(chat_id, eid_num)
            if existing_record:
                if stats_manager.get_bot_mode() == "paid":
                    stats_manager.deduct_user_credit(chat_id)

                name = existing_record.get("name", "N/A")
                uid = existing_record.get("uid", "N/A")
                password = existing_record.get("password", "N/A")
                eid = existing_record.get("eid", "N/A")

                cached_text = (
                    "🎉 <b>Record Found in Your History! (Instant Retrieval)</b>\n\n"
                    f"👤 <b>Name:</b> <code>{name}</code>\n"
                    f"📞 <b>EID:</b> <code>{eid_num}</code>\n"
                    f"🔢 <b>Document ID:</b> <code>[Redacted]</code>\n"
                    f"🔑 <b>Password:</b> <code>{password}</code>\n\n"
                    f"{meta_line()}\n"
                    "⚡ <i>Data and PDF retrieved instantly from your personal chat history without OTPs.</i>"
                )
                bot.send_message(chat_id, cached_text, parse_mode="HTML")

                try:
                    clean_uid = uid.replace(" ", "")
                    pdf_path = None
                    for fname in os.listdir(aadhaar_engine.CRACKED_DIR):
                        if fname.endswith(".pdf") and clean_uid in fname.replace(" ", ""):
                            pdf_path = os.path.join(aadhaar_engine.CRACKED_DIR, fname)
                            break

                    if pdf_path and os.path.exists(pdf_path):
                        with open(pdf_path, "rb") as f:
                            bot.send_document(chat_id, f, caption="📄 <b>PDF (Unlocked)</b>")
                except Exception as e_pdf:
                    print(f"⚠️ [CACHE] Failed to send cached PDF: {e_pdf}")

                user_states[chat_id] = {"step": "IDLE"}
                send_welcome_dashboard(chat_id)
                return


async def execute_and_reset(chat_id, name, num, dob, user_info=None):
    task_started = False
    try:
        is_admin = is_owner(chat_id)
        if stats_manager.get_bot_mode() == "paid":
            credits = stats_manager.get_user_credits(chat_id)
            if credits <= 0:
                send_zero_credits_dashboard(chat_id)
                user_states[chat_id] = {"step": "IDLE"}
                return

        if not is_admin:
            allowed, remaining_seconds = stats_manager.check_global_cooldown()
            if not allowed:
                cooldown_msg = (
                    "⏳ <b>Bot Cooldown Active!</b>\n"
                    "━━━━━━━━━━━━━━━━━━━━━━\n"
                    "Server limit ki wajah se, bot abhi cooldown period me hai.\n\n"
                    f"🕒 Kripya <b>{remaining_seconds} seconds</b> ke baad phir se try karein.\n"
                    f"{meta_line()}"
                )
                bot.send_message(chat_id, cooldown_msg, parse_mode="HTML")
                user_states[chat_id] = {"step": "IDLE"}
                send_welcome_dashboard(chat_id)
                return

        if not is_admin:
            stats_manager.update_global_run_time()

        task_started = await aadhaar_engine.execute_task(bot, chat_id, name, num, dob, user_info=user_info)
    except Exception as e:
        try:
            stats_manager.log_error(chat_id, user_info, f"execute_and_reset: {e}")
        except Exception:
            pass
    finally:
        if task_started:
            user_states[chat_id] = {"step": "IDLE"}
            try:
                send_welcome_dashboard(chat_id)
            except Exception:
                pass


def cleanup_temp_files():
    print(f"[{now_ist_12h_str()}] 🧹 [CLEANUP] Sweeping residual temporary files...")
    import shutil

    prefixes = ["temp_captcha_", "cap_ui_", "cap_um_"]
    for file in os.listdir(BASE_DIR):
        if any(file.startswith(prefix) for prefix in prefixes):
            try:
                os.remove(os.path.join(BASE_DIR, file))
            except Exception:
                pass

    cracked_dir = os.path.join(BASE_DIR, "cracked_aadhar")
    os.makedirs(cracked_dir, exist_ok=True)

    bulk_dir = os.path.join(BASE_DIR, "BULK_USER_DATA")
    if os.path.exists(bulk_dir):
        try:
            shutil.rmtree(bulk_dir, ignore_errors=True)
        except Exception:
            pass


if __name__ == "__main__":
    cleanup_temp_files()

    loop = asyncio.new_event_loop()

    def run_loop(l):
        asyncio.set_event_loop(l)
        l.run_until_complete(aadhaar_engine.init_pool(bot))
        l.run_forever()

    threading.Thread(target=run_loop, args=(loop,), daemon=True).start()

    print(f"[{now_ist_12h_str()} | {LOCATION_IST}] 🔐 Verifying force-join targets (bot must be admin in both):")
    for label, target in [("Channel", REQUIRED_CHANNELS[0] if REQUIRED_CHANNELS else None), ("Group", REQUIRED_GROUPS[0] if REQUIRED_GROUPS else None)]:
        if not target:
            print(f"  🔴 {label} ID missing in .env")
            continue
        try:
            info = bot.get_chat(target)
            me = bot.get_me()
            member = bot.get_chat_member(target, me.id)
            print(f"  🟢 {label} {target} -> {info.title} | bot status: {member.status}")
            _get_chat_invite_url(target)
        except Exception as e:
            print(f"  🔴 {label} {target} unreachable: {e}")

    print(f"[{now_ist_12h_str()} | {LOCATION_IST}] 🤖 Bot is now LIVE.")

    while True:
        try:
            bot.remove_webhook()
            time.sleep(0.5)

            bot.infinity_polling(
                timeout=20,
                long_polling_timeout=20,
                allowed_updates=["message", "callback_query"],
                skip_pending=True,
            )
        except Exception as e:
            err_str = str(e)
            if "409" in err_str or "Conflict" in err_str:
                print(f"[{now_ist_12h_str()}] ⚠️ [CONFLICT 409]: Releasing socket conflict. Quick retry in 3s...")
                time.sleep(3)
            else:
                print(f"[{now_ist_12h_str()}] ⚠️ Polling Exception: {e}")
                time.sleep(2)
```[cite: 3]
