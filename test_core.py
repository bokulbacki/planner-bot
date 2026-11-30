"""Run with:  python -m unittest test_core.py"""
import datetime as dt
import unittest

from core import Store, handle_message, parse_date, extract_meta, recap

MON = dt.date(2026, 11, 30)   # a Monday
CHAT = 1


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
        self.s = Store(":memory:")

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
        self.assertIn("⚠️ Overdue", r)
        self.assertIn("pay rent · Mon", r)

    def test_slash_and_noop(self):
        self.assertIn("Here's what I understand", self.say("/help@MyPlannerBot"))
        self.assertEqual(self.say("thanks!"), "👍")

    def test_llm_fallback(self):
        self.say("add call mom, gym")
        fake = lambda text, listing, today: "done 2\nadd buy milk tomorrow"
        r = handle_message(self.s, CHAT, "hit the gym this morning, also need milk tmrw?", MON, llm=fake)
        self.assertIn("✅ gym", r)
        self.assertIn("➕ buy milk", r)


if __name__ == "__main__":
    unittest.main()
