"""Run with:  python -m unittest test_core.py"""
import datetime as dt
import json
import os
import unittest

from core import (B, TELEGRAM_LIMIT, _B, Store, bold, extract_meta, fit, handle_message, history_text,
                  parse_clock, parse_date, plain, recap, scheduled_messages, to_html)

MON = dt.date(2026, 11, 30)   # a Monday
CHAT = 1


def new_store():
    """In-memory SQLite by default. Set TEST_DATABASE_URL=postgresql://... to run
    the same tests against Postgres (tables are dropped and recreated)."""
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        return Store(":memory:")
    s = Store(url)
    for t in ("tasks", "shown", "chats", "task_events", "seen_updates"):
        s._x(f"DROP TABLE IF EXISTS {t}")
    return Store(url)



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

class DateTests(CaseInsensitive, unittest.TestCase):
    def test_dates(self):
        self.assertEqual(parse_date("tomorrow", MON), dt.date(2026, 12, 1))
        self.assertEqual(parse_date("fri", MON), dt.date(2026, 12, 4))
        self.assertEqual(parse_date("friday", MON), dt.date(2026, 12, 4))
        self.assertEqual(parse_date("monday", MON), dt.date(2026, 12, 7))   # not today
        self.assertEqual(parse_date("next fri", MON), dt.date(2026, 12, 11))
        self.assertEqual(parse_date("next week", MON), dt.date(2026, 12, 7))
        self.assertEqual(parse_date("in 3 days", MON), dt.date(2026, 12, 3))
        self.assertEqual(parse_date("12/15", MON), dt.date(2026, 12, 15))
        self.assertEqual(parse_date("1/5", MON), dt.date(2027, 1, 5))
        self.assertIsNone(parse_date("13/45", MON))

    def test_extract(self):
        self.assertEqual(extract_meta("call mom tomorrow !", MON), ("call mom", dt.date(2026, 12, 1), 2))
        self.assertEqual(extract_meta("finish report by fri high priority", MON),
                         ("finish report", dt.date(2026, 12, 4), 2))
        self.assertEqual(extract_meta("SAT prep book", MON), ("SAT prep book", None, None))
        self.assertEqual(extract_meta("today", MON), ("today", None, None))


class FlowTests(CaseInsensitive, unittest.TestCase):
    def setUp(self):
        self.s = new_store()
        self.addCleanup(getattr(self.s.db, "close", lambda: None))

    def say(self, text, day=MON):
        return handle_message(self.s, CHAT, text, day)

    def titles(self):
        return {t["title"].lower(): t for t in self.s.open_tasks(CHAT)}

    def test_full_flow(self):
        r = self.say("add finish Q4 report today !, add call dentist today, add groceries")
        self.assertIn("➕ finish Q4 report", r)
        self.assertIn("1. 🔴 finish Q4 report", r)
        t = self.titles()
        self.assertEqual(t["finish q4 report"]["priority"], 2)
        self.assertIsNone(t["groceries"]["due"])

        r = self.say("done 2, report is in progress, add pick up dry cleaning tomorrow")
        self.assertIn("✅ call dentist", r)
        self.assertIn("🔄 finish Q4 report: in progress", r)
        t = self.titles()
        self.assertNotIn("call dentist", t)
        self.assertEqual(t["finish q4 report"]["status"], "doing")
        self.assertEqual(t["pick up dry cleaning"]["due"], "2026-12-01")

    def test_multi_and_inherit(self):
        self.say("add a, b, c, d")
        self.assertEqual(len(self.titles()), 4)
        self.say("list")
        self.say("done 1, 3")
        self.assertEqual(set(self.titles()), {"b", "d"})

    def test_and_split_and_ranges(self):
        self.say("add one, two, three, four")
        self.say("done 1-2 and push 3 to friday")
        t = self.titles()
        self.assertEqual(set(t), {"three", "four"})
        self.assertEqual(t["three"]["due"], "2026-12-04")

    def test_numbers_resolve_before_changes(self):
        self.say("add aa, bb, cc")
        self.say("delete 1, done 2")   # 2 must still mean "bb"
        self.assertEqual(set(self.titles()), {"cc"})

    def test_text_refs_rename_undo_prio(self):
        self.say("add buy groceries, email landlord")
        r = self.say("rename groceries to buy groceries + wine")
        self.assertIn("✏️", r)
        self.say("prioritize landlord")
        self.assertEqual(self.titles()["email landlord"]["priority"], 2)
        self.say("finished the landlord")
        self.assertNotIn("email landlord", self.titles())
        self.say("undo email landlord")
        self.assertIn("email landlord", self.titles())

    def test_postfix_priority_needs_real_task(self):
        r = self.say("turn heat low")      # no such task -> becomes a new task
        self.assertIn("➕ turn heat low", r)

    def test_unknown_becomes_task_but_questions_dont(self):
        self.assertIn("➕ water plants", self.say("water plants"))
        self.assertIn("didn't catch", self.say("can you book my flight?"))

    def test_bad_number(self):
        self.say("add x1")
        self.assertIn("no #9", self.say("done 9"))

    def test_roll_and_recap(self):
        self.say("add a today, add b today")
        self.say("done 1")
        r = recap(self.s, CHAT, MON)
        self.assertIn("1 done today", r)
        self.say("roll")
        self.assertEqual(self.titles()["b"]["due"], "2026-12-01")

    def test_overdue_shows_next_day(self):
        self.say("add pay rent today")
        r = self.say("list", day=MON + dt.timedelta(days=2))
        self.assertIn("pay rent  ⚠️ was due Mon", r)
        self.assertLess(r.index("Today"), r.index("Pay rent"))          # overdue sits at the top of Today

    def test_slash_and_noop(self):
        self.assertIn("Here's what I understand", self.say("/help@MyPlannerBot"))
        self.assertEqual(self.say("thanks!"), "👍")

    def test_ai_numbers_match_the_list_the_user_saw(self):
        """After 'all', an anytime task's number differs from the Today view. The AI must be
        shown the user's numbering, or its "done 3" completes a different task."""
        self.say("add report today, add trip in 10 days, add read book")
        self.say("all")                         # 1 Report, 2 Trip, 3 Read book
        seen = {}

        def fake(text, listing, today, **kw):
            seen["listing"] = listing
            n = next(ln.split(".")[0] for ln in listing.splitlines() if "Read book" in ln)
            return f"done {n}"
        r = handle_message(self.s, CHAT, "finished that book", MON, llm=fake)
        self.assertIn("3. Read book", seen["listing"])
        self.assertIn("✅ read book", r)
        self.assertEqual(sorted(t["title"] for t in self.s.open_tasks(CHAT)), ["Report", "Trip"])

    def test_llm_fallback(self):
        self.say("add call mom, gym")
        fake = lambda text, listing, today, **kw: "done 2\nadd buy milk tomorrow"
        r = handle_message(self.s, CHAT, "hit the gym this morning, also need milk tmrw?", MON, llm=fake)
        self.assertIn("✅ gym", r)
        self.assertIn("➕ buy milk", r)


class HistoryTests(CaseInsensitive, unittest.TestCase):
    def setUp(self):
        self.s = new_store()
        self.addCleanup(getattr(self.s.db, "close", lambda: None))

    def say(self, text):
        return handle_message(self.s, CHAT, text, MON)

    def test_delete_keeps_the_task_and_undo_brings_it_back(self):
        self.say("add call the bank")
        tid = self.s.open_tasks(CHAT)[0]["id"]
        self.say("delete 1")
        self.assertEqual(self.s.open_tasks(CHAT), [])
        row = self.s.get(CHAT, tid)
        self.assertEqual(row["status"], "deleted")            # still in the database
        self.assertTrue(row["deleted_at"])
        self.assertNotIn("Call the bank", plain(self.say("list")))
        self.say("undo call the bank")
        self.assertEqual(self.s.get(CHAT, tid)["status"], "todo")

    def test_every_change_is_logged(self):
        self.say("add call the bank")
        tid = self.s.open_tasks(CHAT)[0]["id"]
        for m in ("move 1 to friday", "rename 1 to call the credit union", "prioritize 1",
                  "start 1", "done 1", "undo call the credit union", "delete 1"):
            self.say(m if not m.startswith("undo") else m)
            self.say("list")
        events = self.s.history(CHAT, tid)
        self.assertEqual([e["action"] for e in events],
                         ["added", "moved", "renamed", "priority", "started", "done", "reopened", "deleted"])
        renamed = json.loads(events[2]["detail"])
        self.assertEqual(renamed["title"], {"from": "Call the bank", "to": "Call the credit union"})

    def test_log_records_done_items_with_dates(self):
        r = self.say("log ran 3 miles, log chest and tris yesterday")
        self.assertIn("📝 Logged: Ran 3 miles", r)
        self.assertIn("📝 Logged: Chest and tris · yesterday", r)
        self.assertEqual(self.s.open_tasks(CHAT), [])
        done = {t["title"]: t["done_at"] for t in self.s.completed_since(CHAT, MON - dt.timedelta(days=7))}
        self.assertEqual(done, {"Ran 3 miles": "2026-11-30", "Chest and tris": "2026-11-29"})
        self.assertEqual(self.s.history(CHAT, self.s.recent_done(CHAT)[0]["id"])[-1]["action"], "done")
        self.assertIn("2026-11-29 Sun  Chest and tris", history_text(self.s, CHAT, MON))

    def test_titles_are_tidied(self):
        r = self.say("add   pick up   dry cleaning.  ")
        self.assertIn("➕ Pick up dry cleaning", r)
        self.assertEqual(self.s.open_tasks(CHAT)[0]["title"], "Pick up dry cleaning")
        self.say("rename 1 to get the suit too")
        self.assertEqual(self.s.open_tasks(CHAT)[0]["title"], "Get the suit too")
        self.say("add iPhone repair")
        self.assertIn("iPhone repair", [t["title"] for t in self.s.open_tasks(CHAT)])


class LayoutTests(CaseInsensitive, unittest.TestCase):
    def setUp(self):
        self.s = new_store()
        self.addCleanup(getattr(self.s.db, "close", lambda: None))

    def test_order_today_upcoming_anytime(self):
        handle_message(self.s, CHAT, "add fix window, add verse tomorrow, add report today, "
                                     "add donations fri, add trip 12/20", MON)
        r = plain(handle_message(self.s, CHAT, "list", MON)).lower()
        order = [r.index(x.lower()) for x in ("📅 Today · Mon, Nov 30", "1. report", "🔜 Upcoming",
                                      "Tomorrow · Tue, Dec 1", "2. verse", "Fri, Dec 4", "3. donations",
                                      "🗂 Anytime", "4. fix window", "+1 later")]
        self.assertEqual(order, sorted(order))
        self.assertIn("Sun, Dec 20\n4. trip", plain(handle_message(self.s, CHAT, "all", MON)))

    def test_empty_today_says_so(self):
        handle_message(self.s, CHAT, "add verse tomorrow", MON)
        self.assertIn("Nothing due today", plain(handle_message(self.s, CHAT, "list", MON)))

    def test_long_lists_fit_in_one_telegram_message(self):
        for i in range(400):
            self.s.add(CHAT, f"Item {i} & more <stuff> 🔴📅", MON)
        text = handle_message(self.s, CHAT, "list", MON)
        trimmed = fit(text)
        self.assertLessEqual(len(plain(trimmed).encode("utf-16-le")) // 2, TELEGRAM_LIMIT)
        self.assertEqual(trimmed.count(B), trimmed.count(_B))          # no bold left open
        self.assertIn("list trimmed", trimmed)
        huge = fit(bold("x" * 9000))                                    # one line too long by itself
        self.assertLessEqual(len(plain(huge)), TELEGRAM_LIMIT)
        self.assertEqual(huge.count(B), huge.count(_B))
        self.assertEqual(fit("short"), "short")

    def test_titles_cannot_carry_formatting_markers(self):
        self.s.add(CHAT, f"sneaky {B}bold", MON)
        self.assertEqual(self.s.open_tasks(CHAT)[0]["title"], "Sneaky bold")

    def test_html_escapes_titles_and_bolds_headers(self):
        handle_message(self.s, CHAT, "add buy <milk> & eggs today", MON)
        h = to_html(handle_message(self.s, CHAT, "list", MON))
        self.assertIn("<b>📅 Today · Mon, Nov 30</b>", h)
        self.assertIn("buy &lt;milk&gt; &amp; eggs", h)


class SettingsAndScheduleTests(CaseInsensitive, unittest.TestCase):
    def setUp(self):
        self.s = new_store()
        self.addCleanup(getattr(self.s.db, "close", lambda: None))

    def utc(self, y, mo, d, h, mi):
        return dt.datetime(y, mo, d, h, mi, tzinfo=dt.timezone.utc)

    def test_new_user_defaults_and_settings(self):
        r = handle_message(self.s, 5, "timezone eastern", MON)
        self.assertIn("America/New_York", r)
        self.assertIn("6:30 AM", handle_message(self.s, 5, "morning 6:30am", MON))
        self.assertEqual(self.s.chat(5)["morning"], "06:30")
        self.assertIn("off", handle_message(self.s, 5, "evening off", MON))
        self.assertFalse(self.s.chat(5)["evening"])          # "" or NULL both mean off
        self.assertIn("6:30 AM", handle_message(self.s, 5, "settings", MON))
        self.assertIn("don't know", handle_message(self.s, 5, "timezone narnia", MON))

    def test_evening_walk_is_a_task_not_a_setting(self):
        self.assertIn("➕ evening walk with dog", handle_message(self.s, 6, "evening walk with dog", MON))

    def test_start_bare_vs_start_n(self):
        self.assertIn("Welcome", handle_message(self.s, 7, "/start", MON))
        handle_message(self.s, 7, "add thing", MON)
        self.assertIn("🔄 thing", handle_message(self.s, 7, "start 1", MON))

    def test_stop_pauses(self):
        handle_message(self.s, 8, "add x", MON)
        handle_message(self.s, 8, "stop", MON)
        self.assertNotIn(8, self.s.subscribers())

    def test_schedule_per_timezone_once_per_day(self):
        handle_message(self.s, 1, "add call mom today", MON)       # Central, 7:00
        handle_message(self.s, 2, "timezone eastern", MON)         # Eastern, 7:00
        # 12:00 UTC = 7:00 Eastern = 6:00 Central
        sent = scheduled_messages(self.s, self.utc(2026, 11, 30, 12, 0))
        self.assertEqual([c for c, _ in sent], [2])
        # 13:01 UTC = 7:01 Central; Eastern already sent today
        sent = scheduled_messages(self.s, self.utc(2026, 11, 30, 13, 1))
        self.assertEqual([c for c, _ in sent], [1])
        self.assertIn("call mom", sent[0][1])
        self.assertEqual(scheduled_messages(self.s, self.utc(2026, 11, 30, 13, 2)), [])
        # Evening 20:00 Central = 02:00 UTC next day
        sent = scheduled_messages(self.s, self.utc(2026, 12, 1, 2, 0))
        self.assertIn((1, True), [(c, "Evening check-in" in t) for c, t in sent])

    def test_no_catch_up_after_grace(self):
        handle_message(self.s, 1, "add a", MON)
        # 11:00 Central, 4h after 7:00 -> too late, skip
        self.assertEqual(scheduled_messages(self.s, self.utc(2026, 11, 30, 17, 0)), [])

    def test_users_from_before_settings_get_defaults(self):
        """Rows created before per-user settings have NULL tz/morning/evening."""
        self.s._x("INSERT INTO chats(chat_id, subscribed) VALUES(77, 1)")
        self.s._x("UPDATE chats SET tz=NULL, morning=NULL, evening=NULL WHERE chat_id=77")
        self.assertIn("Nothing on your list", handle_message(self.s, 77, "list"))   # no crash
        self.assertEqual(scheduled_messages(self.s, self.utc(2026, 11, 30, 3, 0)), [])

    def test_backfill_on_open(self):
        import tempfile
        path = os.path.join(tempfile.mkdtemp(), "t.db")
        s = Store(path)
        s._x("INSERT INTO chats(chat_id, subscribed) VALUES(77, 1)")
        s._x("UPDATE chats SET tz=NULL, morning=NULL, evening=NULL WHERE chat_id=77")
        s.db.close()
        s = Store(path, default_tz="eastern")
        self.addCleanup(s.db.close)
        c = s.chat(77)
        self.assertEqual((c["tz"], c["morning"], c["evening"]), ("America/New_York", "07:00", "20:00"))

    def test_bad_timezone_doesnt_stop_other_users(self):
        handle_message(self.s, 1, "add a today", MON)
        handle_message(self.s, 2, "add b today", MON)
        self.s.set_chat(1, tz="Mars/Olympus")            # e.g. a typo in an old TIMEZONE setting
        sent = scheduled_messages(self.s, self.utc(2026, 11, 30, 13, 0))   # 7:00 Central
        self.assertEqual(sorted(c for c, _ in sent), [1, 2])               # 1 falls back to the default

    def test_unknown_default_timezone_falls_back_to_utc(self):
        s = Store(":memory:", default_tz="Narnia/Cair")
        self.addCleanup(s.db.close)
        self.assertEqual(s.chat(1)["tz"], "UTC")

    def test_clock_parsing(self):
        self.assertEqual(parse_clock("7am"), "07:00")
        self.assertEqual(parse_clock("12pm"), "12:00")
        self.assertEqual(parse_clock("12am"), "00:00")
        self.assertEqual(parse_clock("18:45"), "18:45")
        self.assertIsNone(parse_clock("25:00"))
        self.assertIsNone(parse_clock("walk"))


if __name__ == "__main__":
    unittest.main()
