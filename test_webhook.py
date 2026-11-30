"""Tests for Vercel/serverless mode. Run with:  python -m unittest test_webhook.py
The Flask endpoint tests are skipped automatically if Flask isn't installed."""
import datetime as dt
import importlib
import itertools
import json
import os
import unittest
from unittest import mock

import core
import webhook
from core import Store

SECRET = "test-secret-123"
_ids = itertools.count(1000)      # every Telegram update has its own id


def upd(text, chat=42, uid=42):
    return {"update_id": next(_ids), "message": {"message_id": 1, "chat": {"id": chat, "type": "private"},
                                         "from": {"id": uid}, "text": text}}



class CaseInsensitive:
    """Titles are capitalized by the bot, so compare reply text without caring about case."""
    def assertIn(self, member, container, msg=None):
        if isinstance(member, str) and isinstance(container, str):
            member, container = member.lower(), container.lower()
        super().assertIn(member, container, msg)

    def assertNotIn(self, member, container, msg=None):
        if isinstance(member, str) and isinstance(container, str):
            member, container = member.lower(), container.lower()
        super().assertNotIn(member, container, msg)

class WebhookLogicTests(CaseInsensitive, unittest.TestCase):
    def setUp(self):
        self.s = Store(":memory:")
        self.addCleanup(self.s.db.close)

    def test_start_and_reply_shape(self):
        r = webhook.handle_update(self.s, upd("/start"))
        self.assertEqual(r["method"], "sendMessage")
        self.assertEqual(r["parse_mode"], "HTML")
        self.assertEqual(r["chat_id"], 42)
        self.assertIn("Welcome", r["text"])
        r = webhook.handle_update(self.s, upd("add call mom tomorrow"))
        self.assertIn("➕ call mom", r["text"])

    def test_ignores_non_text_and_disallowed(self):
        self.assertIsNone(webhook.handle_update(self.s, {"update_id": 2, "message": {"chat": {"id": 1}}}))
        self.assertIsNone(webhook.handle_update(self.s, upd("hi", uid=7), allowed={1}))

    def test_database_url_fallbacks(self):
        with mock.patch.dict(os.environ, {"POSTGRES_URL": "postgres://u:p@h:6543/postgres?sslmode=require&supa=base-pooler.x"}, clear=True):
            self.assertEqual(webhook.database_url(), "postgres://u:p@h:6543/postgres?sslmode=require")
        with mock.patch.dict(os.environ, {"DATABASE_URL": "postgresql://a@b/c", "POSTGRES_URL": "postgres://x"}, clear=True):
            self.assertEqual(webhook.database_url(), "postgresql://a@b/c")
        with mock.patch.dict(os.environ, {"Supabase_Key": "postgresql://q@r/s"}, clear=True):
            self.assertEqual(webhook.database_url(), "postgresql://q@r/s")
        with mock.patch.dict(os.environ, {"Supabase_Key": "sb_publishable_abc"}, clear=True):
            self.assertEqual(webhook.database_url(), "")
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(webhook.database_url(), "")

    def test_setting_names_ignore_case(self):
        with mock.patch.dict(os.environ, {"Telegram_Bot_Token": " abc "}, clear=True):
            self.assertEqual(webhook.env("TELEGRAM_BOT_TOKEN"), "abc")
        with mock.patch.dict(os.environ, {"database_url": "postgresql://x"}, clear=True):
            self.assertEqual(webhook.database_url(), "postgresql://x")

    def test_edited_messages_are_ignored(self):
        webhook.handle_update(self.s, upd("add milk"))
        edit = upd("add milk")
        edit["edited_message"] = edit.pop("message")
        self.assertIsNone(webhook.handle_update(self.s, edit))
        self.assertEqual([t["title"] for t in self.s.open_tasks(42)], ["Milk"])

    def test_redelivered_update_is_applied_once(self):
        u = upd("add milk")
        self.assertIsNotNone(webhook.handle_update(self.s, u))
        self.assertIsNone(webhook.handle_update(self.s, u))          # Telegram retried it
        self.assertEqual(len(self.s.open_tasks(42)), 1)
        tap_once = tap("pause")
        self.assertIsNotNone(webhook.handle_update(self.s, tap_once, token="T", send=lambda *a: {"ok": True}))
        self.assertIsNone(webhook.handle_update(self.s, tap_once, token="T", send=lambda *a: {"ok": True}))

    def test_old_update_ids_are_pruned(self):
        webhook.handle_update(self.s, upd("list"))
        self.s._x("UPDATE seen_updates SET at='2000-01-01T00:00:00+00:00'")
        webhook.run_tick(self.s, "T", send=lambda *a: {"ok": True})
        self.assertEqual(self.s._one("SELECT COUNT(*) AS n FROM seen_updates")["n"], 0)

    def test_long_reply_is_trimmed(self):
        self.assertLessEqual(len(webhook.fit("x\n" * 5000)), webhook.TELEGRAM_LIMIT)

    def test_keys_are_derived_and_distinct(self):
        w, c = webhook.webhook_key(SECRET), webhook.cron_key(SECRET)
        self.assertNotEqual(w, c)
        self.assertNotIn(SECRET, w + c)
        self.assertTrue(webhook.check(c, webhook.cron_key(SECRET)))
        self.assertFalse(webhook.check("", ""))
        self.assertFalse(webhook.check(None, c))

    def test_tick_sends_once_and_unsubscribes_blocked(self):
        webhook.handle_update(self.s, upd("add pay rent today", chat=1, uid=1))
        webhook.handle_update(self.s, upd("add stuff", chat=2, uid=2))
        calls = []

        def fake_send(token, method, payload):
            calls.append(payload["chat_id"])
            return {"ok": False, "error_code": 403} if payload["chat_id"] == 2 else {"ok": True}

        seven_central = dt.datetime(2026, 11, 30, 13, 0, tzinfo=dt.timezone.utc)
        r = webhook.run_tick(self.s, "T", seven_central, send=fake_send)
        self.assertEqual((r["sent"], r["failed"]), (1, 1))
        self.assertNotIn(2, self.s.subscribers())
        r = webhook.run_tick(self.s, "T", seven_central + dt.timedelta(minutes=1), send=fake_send)
        self.assertEqual(r["sent"], 0)                      # never twice in one day

    def test_setup_registers_webhook_with_secret(self):
        seen = {}

        def fake_send(token, method, payload):
            seen[method] = payload
            return {"ok": True, "result": {"username": "my_planner_bot"}}

        r = webhook.setup("T", "https://x.vercel.app/", SECRET, send=fake_send)
        self.assertEqual(seen["setWebhook"]["url"], "https://x.vercel.app/api/telegram")
        self.assertEqual(seen["setWebhook"]["secret_token"], webhook.webhook_key(SECRET))
        self.assertEqual(r["bot_link"], "https://t.me/my_planner_bot")
        self.assertEqual(r["cron_url"], f"https://x.vercel.app/api/tick?key={webhook.cron_key(SECRET)}")


class FakeResponse:
    def __init__(self, payload): self.payload = payload
    def read(self): return json.dumps(self.payload).encode()
    def __enter__(self): return self
    def __exit__(self, *a): return False


class ClaudeInterpreterTests(CaseInsensitive, unittest.TestCase):
    def setUp(self):
        self.s = Store(":memory:")
        self.addCleanup(self.s.db.close)
        webhook.handle_update(self.s, upd("add fix passenger left window, add drop off donations"))

    def claude_says(self, text, sent=None):
        def fake_urlopen(req, timeout=None):
            if sent is not None:
                sent.append((req.full_url, dict(req.header_items()), json.loads(req.data)))
            return FakeResponse({"content": [{"type": "text", "text": text}]})
        return mock.patch("urllib.request.urlopen", fake_urlopen)

    def test_messy_message_is_translated_and_applied(self):
        sent = []
        llm = core.claude_rewriter("sk-test")
        with self.claude_says("done 1\nmove 2 to saturday", sent):
            r = webhook.handle_update(self.s, upd("knocked out the window thing and the donations can wait til the weekend"), llm=llm)
        self.assertIn("✅ fix passenger left window", r["text"])
        self.assertIn("📅 drop off donations → Sat", r["text"])
        url, headers, body = sent[0]
        self.assertEqual(url, "https://api.anthropic.com/v1/messages")
        self.assertEqual(headers.get("X-api-key"), "sk-test")
        self.assertEqual(body["model"], "claude-haiku-5-5")
        self.assertNotIn("temperature", body)               # Haiku 5.5 rejects it with HTTP 400
        self.assertIn("1. fix passenger left window", body["messages"][0]["content"])

    def test_clear_messages_never_call_claude(self):
        calls = []
        llm = core.claude_rewriter("sk-test")
        with self.claude_says("done 2", calls):
            webhook.handle_update(self.s, upd("done 1"), llm=llm)
        self.assertEqual(calls, [])

    def test_not_a_task_is_not_saved(self):
        llm = core.claude_rewriter("sk-test")
        with self.claude_says("NONE"):
            r = webhook.handle_update(self.s, upd("haha nice, how's your day"), llm=llm)
        self.assertIn("didn't catch", r["text"])
        self.assertEqual(len(self.s.open_tasks(42)), 2)

    def test_failures_fall_back_to_rules(self):
        llm = core.claude_rewriter("sk-test")
        def boom(req, timeout=None): raise OSError("network down")
        with mock.patch("urllib.request.urlopen", boom):
            r = webhook.handle_update(self.s, upd("call the bank"), llm=llm)
        self.assertIn("➕ call the bank", r["text"])

    def test_every_natural_message_goes_to_claude(self):
        """The real messages that were saved badly: Claude now reads all of them."""
        sent = []
        llm = core.claude_rewriter("sk-test")
        reply = ("add Memorize the verse 2026-12-01\n"
                 "add 6:30am workout before group 2026-12-01\n"
                 "add Workout this afternoon 2026-11-30")
        msg = "add I need to memorize the verse for tomorrow morning, 6:30 workout before group, workout for this afternoon"
        with self.claude_says(reply, sent):
            r = webhook.handle_update(self.s, upd(msg), llm=llm)
        self.assertEqual(len(sent), 1)
        tasks = {t["title"]: t["due"] for t in self.s.open_tasks(42)}
        self.assertEqual(tasks["Memorize the verse"], "2026-12-01")
        self.assertEqual(tasks["6:30am workout before group"], "2026-12-01")
        self.assertEqual(tasks["Workout this afternoon"], "2026-11-30")
        prompt = sent[0][2]["messages"][0]["content"]
        self.assertIn("Today is ", prompt)
        self.assertIn("1. fix passenger left window", prompt)

    def test_exact_commands_skip_claude(self):
        calls = []
        llm = core.claude_rewriter("sk-test")
        with self.claude_says("list", calls):
            for m in ("list", "done 1", "move 2 to friday", "delete 1, 2", "thanks", "settings"):
                webhook.handle_update(self.s, upd(m), llm=llm)
        self.assertEqual(calls, [])

    def test_unclear_message_gets_a_question_then_uses_the_answer(self):
        sent = []
        llm = core.claude_rewriter("sk-test")
        with self.claude_says("ASK: Do you mean the window repair or the donations?", sent):
            r = webhook.handle_update(self.s, upd("finished that thing"), llm=llm)
        self.assertEqual(r["text"], "❓ Do you mean the window repair or the donations?")
        self.assertEqual(len(self.s.open_tasks(42)), 2)              # nothing changed yet
        with self.claude_says("done 1", sent):
            r = webhook.handle_update(self.s, upd("the window"), llm=llm)
        self.assertIn("✅ fix passenger left window", r["text"])
        second_prompt = sent[1][2]["messages"][0]["content"]
        self.assertIn("Earlier they wrote: finished that thing", second_prompt)
        self.assertIn("You asked them: Do you mean the window repair", second_prompt)
        self.assertIsNone(self.s.pending(42))                       # question is cleared

    def test_off_topic_question_gets_an_answer(self):
        llm = core.claude_rewriter("sk-test")
        with self.claude_says("REPLY: I can't check live weather from here. A weather app will have today's forecast."):
            r = webhook.handle_update(self.s, upd("what is the weather today"), llm=llm)
        self.assertIn("can't check live weather", r["text"])
        self.assertEqual(len(self.s.open_tasks(42)), 2)

    def test_task_plus_reply_together(self):
        llm = core.claude_rewriter("sk-test")
        with self.claude_says("add Buy an umbrella 2026-12-01\nREPLY: Good idea, I can't check the forecast though."):
            r = webhook.handle_update(self.s, upd("buy an umbrella tomorrow, will it rain?"), llm=llm)
        self.assertTrue(r["text"].startswith("Good idea"))
        self.assertIn("➕ Buy an umbrella", r["text"])

    def test_prompt_mentions_no_live_data_and_timezone(self):
        sent = []
        llm = core.claude_rewriter("sk-test")
        with self.claude_says("REPLY: hi", sent):
            webhook.handle_update(self.s, upd("hello there"), llm=llm)
        self.assertIn("no internet or live data", sent[0][2]["system"])
        self.assertIn("Their time zone: America/Chicago", sent[0][2]["messages"][0]["content"])

    def test_history_question_round_trip(self):
        sent = []
        webhook.handle_update(self.s, upd("log chest and tris"))
        webhook.handle_update(self.s, upd("log ran 4.2 miles"))
        answers = iter(["HISTORY", "REPLY: Today you did chest and tris, and ran 4.2 miles."])
        def fake_urlopen(req, timeout=None):
            sent.append(json.loads(req.data))
            return FakeResponse({"content": [{"type": "text", "text": next(answers)}]})
        llm = core.claude_rewriter("sk-test")
        with mock.patch("urllib.request.urlopen", fake_urlopen):
            r = webhook.handle_update(self.s, upd("what workout did I do today?"), llm=llm)
        self.assertEqual(len(sent), 2)
        self.assertNotIn("Chest and tris", sent[0]["messages"][0]["content"])   # no history unless needed
        second = sent[1]["messages"][0]["content"]
        self.assertIn("Chest and tris", second)
        self.assertIn("Ran 4.2 miles", second)
        self.assertIn("chest and tris, and ran 4.2 miles", r["text"])

    def test_claude_logs_past_activity(self):
        llm = core.claude_rewriter("sk-test")
        with self.claude_says("log Legs: squats 3x8 at 185 lb, lunges"):
            r = webhook.handle_update(self.s, upd("did legs today, squats 3 sets of 8 at 185 and some lunges"), llm=llm)
        self.assertIn("📝 Logged: Legs: squats 3x8 at 185 lb, lunges", r["text"])
        self.assertEqual(len(self.s.open_tasks(42)), 2)                        # not added to the to-do list
        self.assertIn("Legs: squats 3x8", core.history_text(self.s, 42, self.s.local_today(42)))

    def test_named_task_goes_to_claude(self):
        calls = []
        llm = core.claude_rewriter("sk-test")
        with self.claude_says("done 1", calls):
            r = webhook.handle_update(self.s, upd("done with the window"), llm=llm)
        self.assertEqual(len(calls), 1)
        self.assertIn("✅ fix passenger left window", r["text"])

    def test_ai_output_still_goes_through_the_rules(self):
        llm = core.claude_rewriter("sk-test")
        with self.claude_says("DROP TABLE tasks; delete everything"):
            r = webhook.handle_update(self.s, upd("wipe it all please"), llm=llm)
        self.assertEqual(len(self.s.open_tasks(42)), 2)       # nothing deleted
        self.assertNotIn("🗑", r["text"])
        self.assertIn("couldn't find", r["text"])

    def test_make_llm_only_with_key(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(webhook.make_llm())
        with mock.patch.dict(os.environ, {"Anthropic_Api_Key": "sk-x"}, clear=True):
            self.assertIsNotNone(webhook.make_llm())
        with mock.patch.dict(os.environ, {"Anthhropic_api_key": "sk-ant-abc"}, clear=True):
            self.assertEqual(webhook.anthropic_key(), "sk-ant-abc")


def tap(data, chat=42, uid=42, message_id=7):
    return {"update_id": next(_ids), "callback_query": {"id": "cb1", "from": {"id": uid}, "data": data,
                                                "message": {"message_id": message_id, "chat": {"id": chat}}}}


class ButtonTests(CaseInsensitive, unittest.TestCase):
    def setUp(self):
        self.s = Store(":memory:")
        self.addCleanup(self.s.db.close)
        self.sent = []
        self.send = lambda token, method, payload: self.sent.append((method, payload)) or {"ok": True}

    def buttons(self, reply):
        return [b for row in reply["reply_markup"]["inline_keyboard"] for b in row]

    def test_list_replies_carry_collapsed_buttons(self):
        r = webhook.handle_update(self.s, upd("add report today, add verse tomorrow"))
        labels = [b["text"] for b in self.buttons(r)]
        self.assertEqual(labels, ["✅ Complete a task ▾", "📋 Show all", "⚙️ Settings"])
        self.assertNotIn("reply_markup", webhook.handle_update(self.s, upd("help")))

    def test_dropdown_opens_completes_and_hides(self):
        webhook.handle_update(self.s, upd("add report today, add verse tomorrow"))
        webhook.handle_update(self.s, tap("pick:list"), token="T", send=self.send)
        opened = [b for row in self.sent[-1][1]["reply_markup"]["inline_keyboard"] for b in row]
        self.assertEqual([b["text"] for b in opened],
                         ["✅ 1. Report", "✅ 2. Verse", "▴ Hide", "📋 Show all", "⚙️ Settings"])
        ans = webhook.handle_update(self.s, tap(opened[0]["callback_data"]), token="T", send=self.send)
        self.assertEqual(ans, {"method": "answerCallbackQuery", "callback_query_id": "cb1", "text": "✅ Report"})
        method, payload = self.sent[-1]
        self.assertEqual(method, "editMessageText")
        self.assertEqual(payload["message_id"], 7)
        still = [b["text"] for row in payload["reply_markup"]["inline_keyboard"] for b in row]
        self.assertEqual(still[0], "✅ 1. Verse")                    # stays open for more
        ans = webhook.handle_update(self.s, tap(opened[0]["callback_data"]), token="T", send=self.send)
        self.assertEqual(ans["text"], "Already done.")
        webhook.handle_update(self.s, tap("hide:list"), token="T", send=self.send)
        closed = [b["text"] for row in self.sent[-1][1]["reply_markup"]["inline_keyboard"] for b in row]
        self.assertEqual(closed, ["✅ Complete a task ▾", "📋 Show all", "⚙️ Settings"])

    def test_last_task_done_collapses(self):
        webhook.handle_update(self.s, upd("add report today"))
        webhook.handle_update(self.s, tap("pick:list"), token="T", send=self.send)
        data = self.sent[-1][1]["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
        webhook.handle_update(self.s, tap(data), token="T", send=self.send)
        labels = [b["text"] for row in self.sent[-1][1]["reply_markup"]["inline_keyboard"] for b in row]
        self.assertEqual(labels, ["📋 Show all", "⚙️ Settings"])

    def test_show_all_and_back(self):
        webhook.handle_update(self.s, upd("add trip 12/31"))
        webhook.handle_update(self.s, tap("all"), token="T", send=self.send)
        payload = self.sent[-1][1]
        self.assertIn("trip", payload["text"])
        self.assertIn("📅 Today view", json.dumps(payload["reply_markup"], ensure_ascii=False))

    def test_settings_pause_and_resume(self):
        webhook.handle_update(self.s, upd("list"))
        webhook.handle_update(self.s, tap("settings"), token="T", send=self.send)
        self.assertIn("Your settings", self.sent[-1][1]["text"])
        ans = webhook.handle_update(self.s, tap("pause"), token="T", send=self.send)
        self.assertEqual(ans["text"], "Daily messages paused")
        self.assertNotIn(42, self.s.subscribers())
        self.assertIn("Resume", json.dumps(self.sent[-1][1]["reply_markup"], ensure_ascii=False))
        webhook.handle_update(self.s, tap("resume"), token="T", send=self.send)
        self.assertIn(42, self.s.subscribers())

    def test_cannot_finish_someone_elses_task(self):
        webhook.handle_update(self.s, upd("add secret plan today", chat=1, uid=1))
        tid = self.s.open_tasks(1)[0]["id"]
        ans = webhook.handle_update(self.s, tap(f"done:{tid}:list", chat=2, uid=2), token="T", send=self.send)
        self.assertEqual(ans["text"], "That task was removed.")
        self.assertEqual(len(self.s.open_tasks(1)), 1)

    def test_disallowed_user_tap_is_ignored(self):
        ans = webhook.handle_update(self.s, tap("pause", uid=5), allowed={42}, token="T", send=self.send)
        self.assertEqual(ans, {"method": "answerCallbackQuery", "callback_query_id": "cb1"})
        self.assertEqual(self.sent, [])

    def test_morning_message_has_buttons(self):
        webhook.handle_update(self.s, upd("add report today"))
        seven_central = dt.datetime(2026, 11, 30, 13, 0, tzinfo=dt.timezone.utc)
        sent = []
        webhook.run_tick(self.s, "T", seven_central, send=lambda t, m, p: sent.append(p) or {"ok": True})
        self.assertIn("reply_markup", sent[0])

    def test_setup_asks_telegram_for_button_taps(self):
        seen = {}
        webhook.setup("T", "https://x", SECRET,
                      send=lambda t, m, p: seen.setdefault(m, p) or {"ok": True, "result": {}})
        self.assertIn("callback_query", seen["setWebhook"]["allowed_updates"])
        self.assertNotIn("edited_message", seen["setWebhook"]["allowed_updates"])


try:
    import flask  # noqa: F401
    HAVE_FLASK = True
except ImportError:
    HAVE_FLASK = False


@unittest.skipUnless(HAVE_FLASK, "Flask not installed")
class EndpointTests(CaseInsensitive, unittest.TestCase):
    def setUp(self):
        env = {"APP_SECRET": SECRET, "TELEGRAM_BOT_TOKEN": "T", "DATABASE_URL": "postgresql://unused"}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        m = mock.patch.object(webhook, "make_store", lambda: self.store)
        m.start()
        self.addCleanup(m.stop)
        import app as index
        self.index = importlib.reload(index)
        self.c = self.index.app.test_client()

    def test_health(self):
        self.assertTrue(self.c.get("/").get_json()["configured"])

    def test_webhook_requires_secret(self):
        self.assertEqual(self.c.post("/api/telegram", json=upd("list")).status_code, 401)
        r = self.c.post("/api/telegram", json=upd("add buy milk"),
                        headers={"X-Telegram-Bot-Api-Secret-Token": webhook.webhook_key(SECRET)})
        self.assertEqual(r.status_code, 200)
        self.assertIn("buy milk", r.get_json()["text"])

    def test_tick_requires_key(self):
        self.assertEqual(self.c.get("/api/tick").status_code, 401)
        self.assertEqual(self.c.get(f"/api/tick?key={SECRET}").status_code, 401)   # raw secret isn't the cron key
        r = self.c.get(f"/api/tick?key={webhook.cron_key(SECRET)}")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json()["ok"])

    def test_setup_requires_secret(self):
        self.assertEqual(self.c.get("/api/setup").status_code, 401)
        with mock.patch.object(webhook, "telegram",
                               lambda t, m, p: {"ok": True, "result": {"username": "b"}}):
            r = self.c.get(f"/api/setup?key={SECRET}", base_url="https://planner.vercel.app")
        body = r.get_json()
        self.assertTrue(body["webhook_connected"])
        self.assertTrue(body["cron_url"].startswith("https://planner.vercel.app/api/tick?key="))

    def test_other_errors_are_not_retried(self):
        """A retry could apply the message twice, so only lost connections are retried."""
        calls = []

        def fails(*a, **k):
            calls.append(1)
            raise RuntimeError("bug")
        with mock.patch.object(webhook, "handle_update", fails):
            r = self.c.post("/api/telegram", json=upd("add milk"),
                            headers={"X-Telegram-Bot-Api-Secret-Token": webhook.webhook_key(SECRET)})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(calls), 1)

    def test_lost_connection_is_retried_once(self):
        import psycopg
        calls = []

        def flaky(store, *a, **k):
            calls.append(1)
            if len(calls) == 1:
                raise psycopg.OperationalError("server closed the connection")
            return None
        with mock.patch.object(webhook, "handle_update", flaky):
            r = self.c.post("/api/telegram", json=upd("list"),
                            headers={"X-Telegram-Bot-Api-Secret-Token": webhook.webhook_key(SECRET)})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(calls), 2)

    def test_error_still_returns_200(self):
        with mock.patch.object(webhook, "handle_update", side_effect=RuntimeError("db down")):
            r = self.c.post("/api/telegram", json=upd("list"),
                            headers={"X-Telegram-Bot-Api-Secret-Token": webhook.webhook_key(SECRET)})
        self.assertEqual(r.status_code, 200)
        self.assertIn("went wrong", r.get_json()["text"])


if __name__ == "__main__":
    unittest.main()
