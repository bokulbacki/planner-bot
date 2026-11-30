"""Run with:  python -m unittest test_core.py"""
import datetime as dt
import os
import unittest

from core import (Store, extract_meta, handle_message, parse_clock, parse_date, plain, recap,
                  scheduled_messages, to_html)

MON = dt.date(2026, 11, 30)   # a Monday
CHAT = 1


def new_store():
    """In-memory SQLite by default. Set TEST_DATABASE_URL=postgresql://... to run
    the same tests against Postgres (tables are dropped and recreated)."""
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        return Store(":memory:")
    s = Store(url)
    for t in ("tasks", "shown", "chats"):
        s._x(f"DROP TABLE IF EXISTS {t}")
    return Store(url)


class DateTests(unittest.TestCase):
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


class FlowTests(unittest.TestCase):
    def setUp(self):
        self.s = new_store()
        self.addCleanup(getattr(self.s.db, "close", lambda: None))

    def say(self, text, day=MON):
        return handle_message(self.s, CHAT, text, day)

    def titles(self):
        return {t["title"]: t for t in self.s.open_tasks(CHAT)}

    def test_full_flow(self):
        r = self.say("add finish Q4 report today !, add call dentist today, add groceries")
        self.assertIn("➕ finish Q4 report", r)
        self.assertIn("1. 🔴 finish Q4 report", r)
        t = self.titles()
        self.assertEqual(t["finish Q4 report"]["priority"], 2)
        self.assertIsNone(t["groceries"]["due"])

        r = self.say("done 2, report is in progress, add pick up dry cleaning tomorrow")
        self.assertIn("✅ call dentist", r)
        self.assertIn("🔄 finish Q4 report: in progress", r)
        t = self.titles()
        self.assertNotIn("call dentist", t)
        self.assertEqual(t["finish Q4 report"]["status"], "doing")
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
        self.assertLess(r.index("Today"), r.index("pay rent"))          # overdue sits at the top of Today

    def test_slash_and_noop(self):
        self.assertIn("Here's what I understand", self.say("/help@MyPlannerBot"))
        self.assertEqual(self.say("thanks!"), "👍")

    def test_llm_fallback(self):
        self.say("add call mom, gym")
        fake = lambda text, listing, today, **kw: "done 2\nadd buy milk tomorrow"
        r = handle_message(self.s, CHAT, "hit the gym this morning, also need milk tmrw?", MON, llm=fake)
        self.assertIn("✅ gym", r)
        self.assertIn("➕ buy milk", r)


class LayoutTests(unittest.TestCase):
    def setUp(self):
        self.s = new_store()
        self.addCleanup(getattr(self.s.db, "close", lambda: None))

    def test_order_today_upcoming_anytime(self):
        handle_message(self.s, CHAT, "add fix window, add verse tomorrow, add report today, "
                                     "add donations fri, add trip 12/20", MON)
        r = plain(handle_message(self.s, CHAT, "list", MON))
        order = [r.index(x) for x in ("📅 Today · Mon, Nov 30", "1. report", "🔜 Upcoming",
                                      "Tomorrow · Tue, Dec 1", "2. verse", "Fri, Dec 4", "3. donations",
                                      "🗂 Anytime", "4. fix window", "+1 later")]
        self.assertEqual(order, sorted(order))
        self.assertIn("Sun, Dec 20\n4. trip", plain(handle_message(self.s, CHAT, "all", MON)))

    def test_empty_today_says_so(self):
        handle_message(self.s, CHAT, "add verse tomorrow", MON)
        self.assertIn("Nothing due today", plain(handle_message(self.s, CHAT, "list", MON)))

    def test_html_escapes_titles_and_bolds_headers(self):
        handle_message(self.s, CHAT, "add buy <milk> & eggs today", MON)
        h = to_html(handle_message(self.s, CHAT, "list", MON))
        self.assertIn("<b>📅 Today · Mon, Nov 30</b>", h)
        self.assertIn("buy &lt;milk&gt; &amp; eggs", h)


class SettingsAndScheduleTests(unittest.TestCase):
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

    def test_clock_parsing(self):
        self.assertEqual(parse_clock("7am"), "07:00")
        self.assertEqual(parse_clock("12pm"), "12:00")
        self.assertEqual(parse_clock("12am"), "00:00")
        self.assertEqual(parse_clock("18:45"), "18:45")
        self.assertIsNone(parse_clock("25:00"))
        self.assertIsNone(parse_clock("walk"))


if __name__ == "__main__":
    unittest.main()
