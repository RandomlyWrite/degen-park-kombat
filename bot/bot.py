"""
Minimal Telegram Bot stub for Degen Park Kombat Mini App.

Capabilities:
  - /start and /play  -> sends an inline button launching the Mini App (index.html)
  - /submit           -> sends an inline button launching the Fighter Submission Form (form.html)
  - Menu Button       -> configures Telegram's persistent bottom-left "PLAY" button on startup
  - web_app_data      -> captures JSON payloads sent by Telegram.WebApp.sendData() from form.html
                         and appends them to bot/submissions.jsonl

Environment variables:
  BOT_TOKEN  - Token from @BotFather (required)
  APP_URL    - Public HTTPS GitHub Pages root URL, e.g.
               https://randomlywrite.github.io/degen-park-kombat/
  FORM_URL   - Optional override for form.html (defaults to {APP_URL}form.html)
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    MenuButtonWebApp,
    ReplyKeyboardMarkup,
    Update,
    WebAppInfo,
)
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
log = logging.getLogger("degen_kombat_bot")

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
APP_URL = os.environ.get("APP_URL", "https://randomlywrite.github.io/degen-park-kombat/").rstrip("/") + "/"
FORM_URL = os.environ.get("FORM_URL", f"{APP_URL}form.html")
SUBMISSIONS_FILE = Path(__file__).parent / "submissions.jsonl"


# ---------------------------------------------------------------------------
# Optional helper: Verify raw initData HMAC-SHA256 if you add a FastAPI backend
# ---------------------------------------------------------------------------
def verify_telegram_init_data(init_data: str, bot_token: str, max_age_seconds: int = 3600) -> dict | None:
    """Validate Telegram Mini App initData string cryptographically.

    Returns the parsed dict on success, or None if invalid/expired.
    """
    if not init_data or not bot_token:
        return None
    pairs = dict(parse_qsl(init_data, keep_blank_values=True))
    received_hash = pairs.pop("hash", None)
    if not received_hash:
        return None

    auth_date = int(pairs.get("auth_date", "0") or 0)
    if abs(time.time() - auth_date) > max_age_seconds:
        return None

    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret_key = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    calc_hash = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()

    if not hmac.compare_digest(calc_hash, received_hash):
        return None
    return pairs


# ---------------------------------------------------------------------------
# Bot handlers
# ---------------------------------------------------------------------------
async def post_init(app: Application) -> None:
    """Set the persistent Telegram chat Menu Button to launch the game."""
    try:
        await app.bot.set_chat_menu_button(
            menu_button=MenuButtonWebApp(text="PLAY", web_app=WebAppInfo(url=APP_URL))
        )
        log.info("Configured Menu Button -> %s", APP_URL)
    except Exception as exc:
        log.warning("Could not set Menu Button: %s", exc)


async def cmd_play(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /start and /play with a WebApp launch button."""
    if not update.message:
        return
    kb = InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("⚡ PLAY DEGEN PARK KOMBAT", web_app=WebAppInfo(url=APP_URL))],
            [InlineKeyboardButton("📝 Submit a Fighter", web_app=WebAppInfo(url=FORM_URL))],
        ]
    )
    await update.message.reply_text(
        "🏔️ *Welcome to Degen Park Kombat!*\n"
        "Tap below to jump into the arena or submit a custom fighter.",
        parse_mode="Markdown",
        reply_markup=kb,
    )


async def cmd_submit(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Send a reply-keyboard WebApp button (required by Telegram for sendData())."""
    if not update.message:
        return
    kb = ReplyKeyboardMarkup(
        [[KeyboardButton("📝 Open Fighter Submission Form", web_app=WebAppInfo(url=FORM_URL))]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )
    await update.message.reply_text(
        "Tap the keyboard button below to open the submission form.\n"
        "_(Note: Telegram only delivers `sendData()` payloads from a reply-keyboard WebApp button.)_",
        parse_mode="Markdown",
        reply_markup=kb,
    )


async def handle_web_app_data(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Capture JSON fighter submissions sent via Telegram.WebApp.sendData()."""
    if not update.message or not update.message.web_app_data:
        return

    raw = update.message.web_app_data.data
    user = update.effective_user
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        payload = {"raw": raw}

    record = {
        "received_at": datetime.now(timezone.utc).isoformat(),
        "user_id": user.id if user else None,
        "username": user.username if user else None,
        "full_name": user.full_name if user else None,
        "payload": payload,
    }

    SUBMISSIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
    with SUBMISSIONS_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")

    fighter_name = (
        payload.get("name")
        or payload.get("fighterName")
        or payload.get("fighter_name")
        or "your fighter"
    ) if isinstance(payload, dict) else "your fighter"

    log.info("Saved fighter submission from %s (%s): %s", user.username if user else "?", user.id if user else "?", fighter_name)
    await update.message.reply_text(
        f"✅ Locked in! Received submission for *{fighter_name}*.\n"
        "You'll be notified once it's forged into the roster.",
        parse_mode="Markdown",
    )


def main() -> None:
    if not BOT_TOKEN:
        raise SystemExit("Missing BOT_TOKEN environment variable.")

    app = Application.builder().token(BOT_TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler(["start", "play"], cmd_play))
    app.add_handler(CommandHandler("submit", cmd_submit))
    app.add_handler(MessageHandler(filters.StatusUpdate.WEB_APP_DATA, handle_web_app_data))

    log.info("Starting Degen Park Kombat bot polling...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
