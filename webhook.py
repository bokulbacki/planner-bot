"""
webhook.py - "serverless" mode, used by the Vercel deployment (app.py).

Instead of a program that runs all the time:
  * Telegram calls /api/telegram whenever someone messages the bot (a webhook)
  * cron-job.org calls /api/tick every minute to send morning/evening messages
  * You open /api/setup once to connect everything

Standard library only, so it can be tested without Telegram, Flask or Vercel.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import os
import re
import urllib.error
import urllib.request

from core import (TELEGRAM_LIMIT, Store, claude_rewriter, fit, handle_button, handle_message,  # noqa: F401
                  has_list, list_keyboard, scheduled_messages, to_html, welcome)


# ---------------------------------------------------------------- secrets
# You set ONE secret (APP_SECRET). Separate keys are derived from it, so the
# cron URL you paste into cron-job.org never reveals the webhook key or the secret.

def derive(secret: str, purpose: str, n: int = 40) -> str:
    return hmac.new(secret.encode(), purpose.encode(), hashlib.sha256).hexdigest()[:n]


def webhook_key(secret: str) -> str:
    return derive(secret, "telegram-webhook", 48)


def cron_key(secret: str) -> str:
    return derive(secret, "cron", 32)


def check(given: str | None, expected: str) -> bool:
    return bool(expected) and bool(given) and hmac.compare_digest(given, expected)


# ---------------------------------------------------------------- config
def env(name: str, default: str = "") -> str:
    """Read a setting, ignoring capitalization ("Telegram_Bot_Token" works too)."""
    if os.environ.get(name):
        return os.environ[name].strip()
    for k, v in os.environ.items():
        if k.upper() == name.upper() and v:
            return v.strip()
    return default

# Query options some tools add to Postgres URLs that the database driver doesn't understand.
_NON_LIBPQ = {"supa", "pgbouncer", "connection_limit", "pool_timeout", "schema"}


def database_url() -> str:
    """DATABASE_URL if set; otherwise the variable Vercel's Supabase integration adds."""
    url = next((env(n) for n in ("DATABASE_URL", "POSTGRES_URL", "POSTGRES_PRISMA_URL") if env(n)), "")
    if not url:
        # Accept a connection string saved under any other name (e.g. "Supabase_Key").
        url = next((v.strip() for k, v in sorted(os.environ.items())
                    if v.strip().startswith(("postgres://", "postgresql://"))), "")
    if not url:
        return ""
    base, _, query = url.partition("?")
    keep = [kv for kv in query.split("&") if kv and kv.split("=", 1)[0] not in _NON_LIBPQ]
    return base + ("?" + "&".join(keep) if keep else "")


def make_store() -> Store:
    url = database_url()
    if not url:
        raise RuntimeError("No database configured: set DATABASE_URL (Supabase's Transaction pooler "
                           "connection string) or connect Supabase to this Vercel project")
    return Store(url,
                 default_tz=env("TIMEZONE", "America/Chicago"),
                 default_morning=env("MORNING_TIME", "07:00"),
                 default_evening=env("EVENING_TIME", "20:00"))


def anthropic_key() -> str:
    """ANTHROPIC_API_KEY, or a Claude key saved under any other name (they start with sk-ant-)."""
    key = env("ANTHROPIC_API_KEY")
    if key:
        return key
    return next((v.strip() for k, v in sorted(os.environ.items()) if v.strip().startswith("sk-ant-")), "")


def make_llm():
    """The AI interpreter, if a Claude key is set; otherwise None (rules only)."""
    key = anthropic_key()
    return claude_rewriter(key, env("CLAUDE_MODEL") or "claude-haiku-5-5") if key else None


def allowed_ids() -> set[int]:
    return {int(x) for x in env("ALLOWED_USER_IDS").replace(" ", "").split(",") if x}


# ---------------------------------------------------------------- Telegram API
def telegram(token: str, method: str, payload: dict) -> dict:
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{method}",
        json.dumps(payload).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read())
        except Exception:
            return {"ok": False, "error_code": e.code, "description": str(e)}
    except Exception as e:
        return {"ok": False, "description": str(e)}


# ---------------------------------------------------------------- handlers
def keyboard_json(rows) -> dict:
    return {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row] for row in rows]}


def handle_update(store: Store, update: dict, allowed: set[int] | None = None, llm=None,
                  token: str = "", send=None) -> dict | None:
    """Turn one Telegram update into a reply. The reply is returned in the webhook
    response itself, so there's no second round trip to Telegram."""
    # Telegram re-sends an update if it doesn't get an answer in time; apply each one once.
    uid = update.get("update_id")
    if isinstance(uid, int) and not store.first_time_update(uid):
        return None
    if update.get("callback_query"):
        return handle_callback(store, update["callback_query"], allowed, token, send or telegram)
    # Edited messages are ignored: re-running an edited "add milk" or "done 2" would add a
    # duplicate or, once the list has been renumbered, complete the wrong task.
    msg = update.get("message")
    if not msg or not isinstance(msg.get("text"), str):
        return None
    chat = msg["chat"]["id"]
    uid = (msg.get("from") or {}).get("id")
    if allowed and uid not in allowed:
        return None
    text = msg["text"]
    if re.match(r"^/start(@\w+)?(\s|$)", text.strip()):
        reply = welcome(store, chat)
    else:
        reply = handle_message(store, chat, text, llm=llm)
    out = {"method": "sendMessage", "chat_id": chat, "text": to_html(fit(reply)), "parse_mode": "HTML"}
    if has_list(reply):
        out["reply_markup"] = keyboard_json(list_keyboard(store, chat))
    return out


def handle_callback(store: Store, cq: dict, allowed, token: str, send) -> dict | None:
    """A tapped button: update the message in place and show a short pop-up note."""
    uid = (cq.get("from") or {}).get("id")
    message = cq.get("message") or {}
    chat = (message.get("chat") or {}).get("id")
    answer = {"method": "answerCallbackQuery", "callback_query_id": cq.get("id")}
    if chat is None or (allowed and uid not in allowed):
        return answer
    text, note, rows = handle_button(store, chat, str(cq.get("data", "")))
    send(token, "editMessageText", {
        "chat_id": chat, "message_id": message.get("message_id"),
        "text": to_html(fit(text)), "parse_mode": "HTML", "reply_markup": keyboard_json(rows)})
    if note:
        answer["text"] = note[:200]
    return answer


def run_tick(store: Store, token: str, now_utc: dt.datetime | None = None, send=None) -> dict:
    """Send any morning/evening messages that are due right now."""
    send = send or telegram
    now_utc = now_utc or dt.datetime.now(dt.timezone.utc)
    sent, failed = 0, 0
    store.prune_updates()
    for chat, text in scheduled_messages(store, now_utc):
        payload = {"chat_id": chat, "text": to_html(fit(text)), "parse_mode": "HTML"}
        if has_list(text):
            payload["reply_markup"] = keyboard_json(list_keyboard(store, chat))
        res = send(token, "sendMessage", payload)
        if res.get("ok"):
            sent += 1
        else:
            failed += 1
            if res.get("error_code") == 403:          # user blocked the bot or deleted their account
                store.subscribe(chat, False)
    return {"ok": True, "sent": sent, "failed": failed, "at": now_utc.isoformat(timespec="seconds")}


def setup(token: str, base_url: str, secret: str, send=None) -> dict:
    """Point Telegram at this deployment and set the bot's menu and description."""
    send = send or telegram
    base_url = base_url.rstrip("/")
    hook = send(token, "setWebhook", {
        "url": f"{base_url}/api/telegram",
        "secret_token": webhook_key(secret),
        "allowed_updates": ["message", "callback_query"],
    })
    send(token, "setMyCommands", {"commands": [
        {"command": "list", "description": "Today's tasks"},
        {"command": "all", "description": "All tasks including upcoming"},
        {"command": "recap", "description": "What I finished today"},
        {"command": "settings", "description": "Time zone and message times"},
        {"command": "help", "description": "How to use the bot"},
        {"command": "stop", "description": "Pause daily messages"},
    ]})
    send(token, "setMyDescription", {"description":
        "Your personal to-do list. I text you every morning, and you reply in plain English: "
        "'add call mom tomorrow', 'done 2', 'move 3 to friday'."})
    me = send(token, "getMe", {})
    username = (me.get("result") or {}).get("username")
    return {
        "webhook_connected": bool(hook.get("ok")),
        "webhook_error": None if hook.get("ok") else hook.get("description"),
        "bot_link": f"https://t.me/{username}" if username else None,
        "cron_url": f"{base_url}/api/tick?key={cron_key(secret)}",
        "next_step": "Create a cron-job.org job that opens cron_url every minute, "
                     "then open bot_link in Telegram and press Start.",
    }
