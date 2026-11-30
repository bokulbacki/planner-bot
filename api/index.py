"""
Vercel entry point. Every URL is routed here (see vercel.json).

  POST /api/telegram        Telegram delivers messages here (checked with a secret header)
  GET  /api/tick?key=...    cron-job.org calls this every minute
  GET  /api/setup?key=...   open once in your browser, with key = your APP_SECRET
  GET  /                    health check
"""
import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from flask import Flask, jsonify, request  # noqa: E402

import webhook  # noqa: E402

app = Flask(__name__)
log = logging.getLogger("planner")
_store = None


def with_store(fn):
    """Reuse the database connection between requests; reconnect once if it dropped."""
    global _store
    for attempt in (1, 2):
        try:
            if _store is None:
                _store = webhook.make_store()
            return fn(_store)
        except Exception:
            _store = None
            if attempt == 2:
                raise


def env(name):
    return os.environ.get(name, "")


@app.get("/")
def health():
    ready = all(env(k) for k in ("TELEGRAM_BOT_TOKEN", "DATABASE_URL", "APP_SECRET"))
    return jsonify({"ok": True, "service": "planner-bot",
                    "configured": ready,
                    "hint": None if ready else "Set TELEGRAM_BOT_TOKEN, DATABASE_URL and APP_SECRET in Vercel"})


@app.post("/api/telegram")
def telegram_webhook():
    if not webhook.check(request.headers.get("X-Telegram-Bot-Api-Secret-Token"),
                         webhook.webhook_key(env("APP_SECRET"))):
        return jsonify({"ok": False}), 401
    update = request.get_json(silent=True) or {}
    try:
        reply = with_store(lambda s: webhook.handle_update(s, update, webhook.allowed_ids()))
    except Exception:
        log.exception("Failed to handle update")
        # Answer 200 so Telegram doesn't keep re-sending the same message.
        chat = ((update.get("message") or {}).get("chat") or {}).get("id")
        reply = chat and {"method": "sendMessage", "chat_id": chat,
                          "text": "⚠️ Something went wrong on my side. Please try again in a minute."}
    return (jsonify(reply), 200) if reply else ("", 200)


@app.route("/api/tick", methods=["GET", "POST"])
def tick():
    secret = env("APP_SECRET")
    given = request.args.get("key") or request.headers.get("Authorization", "").removeprefix("Bearer ")
    if not check_cron(given, secret):
        return jsonify({"ok": False}), 401
    return jsonify(with_store(lambda s: webhook.run_tick(s, env("TELEGRAM_BOT_TOKEN"))))


def check_cron(given, secret):
    return webhook.check(given, webhook.cron_key(secret))


@app.get("/api/setup")
def setup():
    secret, token = env("APP_SECRET"), env("TELEGRAM_BOT_TOKEN")
    if not webhook.check(request.args.get("key"), secret):
        return jsonify({"ok": False, "error": "Add ?key=<your APP_SECRET> to the URL"}), 401
    if not token or not env("DATABASE_URL"):
        return jsonify({"ok": False, "error": "Set TELEGRAM_BOT_TOKEN and DATABASE_URL in Vercel first"}), 400
    with_store(lambda s: None)        # creates the tables and proves the database connection works
    return jsonify(webhook.setup(token, f"https://{request.host}", secret))
