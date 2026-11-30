"""
bot.py - Telegram planner bot.

Anyone who opens the bot and presses Start gets a personal to-do list:
a morning list and evening check-in in their own time zone, managed by
replying in plain English.

Run:  python bot.py      (settings come from environment variables or .env)
"""
import asyncio
import datetime as dt
import logging
import os
import threading
from collections import defaultdict
from pathlib import Path

from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler,
                          filters)

from core import (Store, claude_rewriter, fit, handle_button, handle_message, has_list, list_keyboard,
                  ollama_rewriter, scheduled_messages, to_html, welcome)


def load_env(path=".env"):
    """Tiny .env loader so we don't need an extra dependency."""
    p = Path(path)
    if p.exists():
        for line in p.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def db_path() -> str:
    if os.getenv("DB_PATH"):
        return os.environ["DB_PATH"]
    vol = os.getenv("RAILWAY_VOLUME_MOUNT_PATH")    # set automatically when a Railway volume is attached
    return os.path.join(vol, "tasks.db") if vol else "tasks.db"


load_env()
logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("planner")

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
# Blank = anyone can use the bot. Set to a comma-separated list of user ids to make it private.
ALLOWED = {int(x) for x in os.getenv("ALLOWED_USER_IDS", "").replace(" ", "").split(",") if x}
store = Store(os.getenv("DATABASE_URL") or db_path(),
              default_tz=os.getenv("TIMEZONE", "America/Chicago"),
              default_morning=os.getenv("MORNING_TIME", "07:00"),
              default_evening=os.getenv("EVENING_TIME", "20:00"))
if os.getenv("ANTHROPIC_API_KEY"):
    llm = claude_rewriter(os.environ["ANTHROPIC_API_KEY"], os.getenv("CLAUDE_MODEL") or "claude-haiku-5-5")
elif os.getenv("OLLAMA_MODEL"):
    llm = ollama_rewriter(os.getenv("OLLAMA_URL", "http://localhost:11434"), os.environ["OLLAMA_MODEL"])
else:
    llm = None

# The database and the AI are called from worker threads, so a slow AI answer for one person
# doesn't hold up everyone else or the scheduled messages. One lock guards the database;
# it's released while waiting on the AI. Messages from the same chat still run in order.
_db_lock = threading.Lock()
_chat_locks: dict[int, asyncio.Lock] = defaultdict(asyncio.Lock)


def _unlocked_llm(*args, **kwargs):
    """The AI interpreter, called without holding the database lock."""
    _db_lock.release()
    try:
        return llm(*args, **kwargs)
    finally:
        _db_lock.acquire()


async def in_thread(fn, *args, **kwargs):
    def locked():
        with _db_lock:
            return fn(*args, **kwargs)
    return await asyncio.to_thread(locked)


def html(text):
    return to_html(fit(text))


def allowed(update: Update) -> bool:
    uid = update.effective_user.id if update.effective_user else None
    if ALLOWED and uid not in ALLOWED:
        log.warning("Ignoring message from user %s (not in ALLOWED_USER_IDS)", uid)
        return False
    return True


def markup(rows):
    return InlineKeyboardMarkup([[InlineKeyboardButton(t, callback_data=d) for t, d in row] for row in rows])


def list_markup(chat, text):
    return markup(list_keyboard(store, chat)) if has_list(text) else None


async def on_button(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not allowed(update) or not q.message:
        return await q.answer()
    chat = q.message.chat.id
    async with _chat_locks[chat]:
        text, note, rows = await in_thread(handle_button, store, chat, q.data or "")
    try:
        await q.edit_message_text(html(text), parse_mode="HTML", reply_markup=markup(rows))
    except Exception as e:                     # e.g. "message is not modified"
        log.info("Edit skipped: %s", e)
    await q.answer(note or None)


async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if allowed(update) and update.message:
        chat = update.effective_chat.id
        async with _chat_locks[chat]:
            text = await in_thread(welcome, store, chat)
        await update.message.reply_text(html(text), parse_mode="HTML")


async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not allowed(update) or not update.message or not update.message.text:
        return
    chat = update.effective_chat.id
    async with _chat_locks[chat]:
        reply = await in_thread(handle_message, store, chat, update.message.text,
                                llm=_unlocked_llm if llm else None)
        keyboard = await in_thread(list_markup, chat, reply)
    await update.message.reply_text(html(reply), parse_mode="HTML", reply_markup=keyboard)


async def tick(ctx: ContextTypes.DEFAULT_TYPE):
    """Runs every minute; sends each user's morning/evening message at their local time."""
    due = await in_thread(scheduled_messages, store, dt.datetime.now(dt.timezone.utc))
    for chat, text in due:
        try:
            keyboard = await in_thread(list_markup, chat, text)
            await ctx.bot.send_message(chat, html(text), parse_mode="HTML", reply_markup=keyboard)
        except Exception as e:                    # e.g. user blocked the bot
            log.warning("Could not message %s: %s", chat, e)
            if "blocked" in str(e).lower() or "deactivated" in str(e).lower():
                await in_thread(store.subscribe, chat, False)


async def post_init(app: Application):
    await app.bot.set_my_commands([
        BotCommand("list", "Today's tasks"),
        BotCommand("all", "All tasks including upcoming"),
        BotCommand("recap", "What I finished today"),
        BotCommand("settings", "Time zone and message times"),
        BotCommand("help", "How to use the bot"),
        BotCommand("stop", "Pause daily messages"),
    ])
    await app.bot.set_my_description(
        "Your personal to-do list. I text you every morning, and you reply in plain English: "
        "'add call mom tomorrow', 'done 2', 'move 3 to friday'.")


def main():
    # Updates from different chats are handled side by side; _chat_locks keeps each chat in order.
    app = Application.builder().token(TOKEN).post_init(post_init).concurrent_updates(True).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CallbackQueryHandler(on_button))
    # Everything else, including /list, /help, /settings, /stop, goes to the parser.
    app.add_handler(MessageHandler(filters.TEXT, on_text))
    app.job_queue.run_repeating(tick, interval=60, first=5, name="tick")
    log.info("Planner bot running. Database: %s. Access: %s.",
             "Postgres (DATABASE_URL)" if os.getenv("DATABASE_URL") else db_path(),
             "private" if ALLOWED else "open to anyone")
    log.info("AI interpreter: %s", "Claude" if os.getenv("ANTHROPIC_API_KEY")
             else "Ollama" if os.getenv("OLLAMA_MODEL") else "off")
    app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=False)


if __name__ == "__main__":
    main()
