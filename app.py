"""
Vercel entry point (Vercel runs the Flask `app` in this file automatically).

  POST /api/telegram        Telegram delivers messages here (checked with a secret header)
  GET  /api/tick?key=...    cron-job.org calls this every minute
  GET  /api/setup?key=...   open once in your browser, with key = your APP_SECRET
  GET  /                    health check
"""
import logging
import os

from flask import Flask, jsonify, request

import webhook

app = Flask(__name__)
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
log = logging.getLogger("planner")
_store = None


def connection_lost(e: Exception) -> bool:
    """True for errors that mean the database connection itself is gone."""
    try:
        import psycopg
    except ImportError:
        return False
    return isinstance(e, (psycopg.OperationalError, psycopg.InterfaceError))


def with_store(fn):
    """Reuse the database connection between requests; reconnect once if it dropped.
    Other errors are not retried: the request may already have changed something, and
    running it again would apply it twice."""
    global _store
    for attempt in (1, 2):
        try:
            if _store is None:
                _store = webhook.make_store()
            return fn(_store)
        except Exception as e:
            if not connection_lost(e):
                raise
            _store = None
            if attempt == 2:
                raise


def env(name):
    return webhook.env(name)


@app.get("/")
def health():
    missing = [k for k in ("TELEGRAM_BOT_TOKEN", "APP_SECRET") if not env(k)]
    if not webhook.database_url():
        missing.append("DATABASE_URL")
    return jsonify({"ok": True, "service": "planner-bot", "configured": not missing,
                    "missing": missing,
                    "ai_interpreter": "claude" if webhook.anthropic_key() else "off",
                    "hint": f"Add {', '.join(missing)} in Vercel, then redeploy" if missing else None})


@app.post("/api/telegram")
def telegram_webhook():
    if not webhook.check(request.headers.get("X-Telegram-Bot-Api-Secret-Token"),
                         webhook.webhook_key(env("APP_SECRET"))):
        return jsonify({"ok": False}), 401
    update = request.get_json(silent=True) or {}
    try:
        reply = with_store(lambda s: webhook.handle_update(s, update, webhook.allowed_ids(), webhook.make_llm(),
                                                        env("TELEGRAM_BOT_TOKEN")))
    except Exception:
        log.exception("Failed to handle update")
        # Answer 200 so Telegram doesn't keep re-sending the same message.
        if update.get("callback_query"):
            return jsonify({"method": "answerCallbackQuery",
                            "callback_query_id": update["callback_query"].get("id"),
                            "text": "Something went wrong. Try again in a minute."}), 200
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
    if not token or not webhook.database_url():
        return jsonify({"ok": False, "error": "Set TELEGRAM_BOT_TOKEN and a database (DATABASE_URL) in Vercel first"}), 400
    with_store(lambda s: None)        # creates the tables and proves the database connection works
    return jsonify(webhook.setup(token, f"https://{request.host}", secret))
