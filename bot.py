"""
bot.py - Telegram planner bot.

Sends your task list every morning and a check-in every evening, and lets you
add / complete / move / edit tasks by replying in plain English.

Run:  python bot.py      (settings come from .env - see .env.example)
"""
import datetime as dt
import logging
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from core import HELP, Store, agenda, handle_message, ollama_rewriter, recap


def load_env(path=".env"):
    """Tiny .env loader so we don't need an extra dependency."""
    p = Path(path)
    if p.exists():
        for line in p.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_env()
logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO)
log = logging.getLogger("planner")

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
TZ = ZoneInfo(os.getenv("TIMEZONE", "America/Chicago"))
MORNING = os.getenv("MORNING_TIME", "07:00")
EVENING = os.getenv("EVENING_TIME", "20:00")          # set empty to disable
ALLOWED = {int(x) for x in os.getenv("ALLOWED_USER_IDS", "").replace(" ", "").split(",") if x}
store = Store(os.getenv("DB_PATH", "tasks.db"))
llm = (ollama_rewriter(os.getenv("OLLAMA_URL", "http://localhost:11434"), os.environ["OLLAMA_MODEL"])
       if os.getenv("OLLAMA_MODEL") else None)


def today() -> dt.date:
    return dt.datetime.now(TZ).date()


def allowed(update: Update) -> bool:
    uid = update.effective_user.id if update.effective_user else None
    if ALLOWED and uid not in ALLOWED:
        log.warning("Ignoring message from user %s (not in ALLOWED_USER_IDS)", uid)
        return False
    return True


async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not allowed(update):
        return
    store.subscribe(update.effective_chat.id, True)
    await update.message.reply_text(
        f"👋 You're set up! I'll message you at {MORNING}"
        + (f" and check in at {EVENING}" if EVENING else "")
        + f" ({TZ.key}).\nYour Telegram user id is {update.effective_user.id}.\n"
        "Send 'stop' or /stop to pause daily messages.\n\n" + HELP)


async def cmd_stop(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not allowed(update):
        return
    store.subscribe(update.effective_chat.id, False)
    await update.message.reply_text("⏸ Daily messages paused. Send /start to turn them back on.")


async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not allowed(update) or not update.message or not update.message.text:
        return
    text = update.message.text
    if text.strip().lower() in ("stop", "/stop", "pause"):
        return await cmd_stop(update, ctx)
    reply = handle_message(store, update.effective_chat.id, text, today(), llm=llm)
    await update.message.reply_text(reply)


async def morning(ctx: ContextTypes.DEFAULT_TYPE):
    for chat in store.subscribers():
        try:
            await ctx.bot.send_message(chat, "☀️ Good morning! Here's today:\n\n" + agenda(store, chat, today()))
        except Exception:
            log.exception("Morning message to %s failed", chat)


async def evening(ctx: ContextTypes.DEFAULT_TYPE):
    for chat in store.subscribers():
        try:
            await ctx.bot.send_message(chat, recap(store, chat, today()))
        except Exception:
            log.exception("Evening message to %s failed", chat)


def at(hhmm: str) -> dt.time:
    h, m = map(int, hhmm.split(":"))
    return dt.time(h, m, tzinfo=TZ)


def main():
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("stop", cmd_stop))
    # Every other message, including /list, /help, /add ..., goes to the parser.
    app.add_handler(MessageHandler(filters.TEXT, on_text))

    app.job_queue.run_daily(morning, time=at(MORNING), name="morning")
    if EVENING:
        app.job_queue.run_daily(evening, time=at(EVENING), name="evening")

    log.info("Planner bot running. Morning %s, evening %s, tz %s, LLM: %s",
             MORNING, EVENING or "off", TZ.key, os.getenv("OLLAMA_MODEL") or "off")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
