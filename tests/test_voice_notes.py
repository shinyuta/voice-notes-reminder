#!/usr/bin/env python3
"""Tests for bin/voice-notes and lib/voice-notes (transcripts, reminders, search).

Run from the repository's folder:  python3 -m unittest discover -s tests
Files go to a temporary directory; no notifications, no speech engine.
"""
import contextlib
import datetime
import importlib.machinery
import importlib.util
import io
import json
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import wave
from unittest import mock

SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "voice-notes")
TODAY = datetime.date(2026, 1, 10)
NOW = datetime.datetime(2026, 1, 10, 9, 0)          # a Saturday
NOTE = "2026-01-10_09-00-00"


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="voice-notes-test-")
        self.addCleanup(tmp.cleanup)
        self.dir, self.data = f"{tmp.name}/rec", f"{tmp.name}/data"
        os.makedirs(self.dir)
        env = {"VOICE_REC_DIR": self.dir, "VOICE_NOTES_DIR": self.data, "XDG_RUNTIME_DIR": tmp.name,
               "TZ": "America/Chicago"}
        patcher = mock.patch.dict(os.environ, env)
        self.addCleanup(time.tzset)
        self.addCleanup(patcher.stop)
        patcher.start()
        time.tzset()
        loader = importlib.machinery.SourceFileLoader("voice_notes", SCRIPT)
        self.v = importlib.util.module_from_spec(importlib.util.spec_from_loader("voice_notes", loader))
        loader.exec_module(self.v)
        self.phrases = sys.modules["phrases"]                # which it has loaded
        self.v.notify = self.notify = mock.Mock()
        self.v.start_worker = self.start_worker = mock.Mock()

    def recording(self, note=NOTE, text=None):
        with open(f"{self.dir}/{note}.ogg", "wb") as f:
            f.write(b"audio " + note.encode())
        if text is not None:
            with open(f"{self.dir}/{note}.txt", "w") as f:
                f.write(text + "\n")
        return note

    def hear(self, words):
        """Run the worker with the speech engine returning (or raising) words."""
        effect = words if isinstance(words, (list, Exception)) else [words]
        with mock.patch.object(self.v, "recognize", side_effect=effect), contextlib.redirect_stdout(io.StringIO()):
            self.v.work()

    def reminders(self):
        return self.v.read_json(self.v.REMINDERS, [])

    def store(self, *items):
        """Reminders as (date, text[, more fields])."""
        out = []
        for n, (date, text, *more) in enumerate(items):
            out.append({"id": f"r{n}", "date": date, "text": text, "problem": None if date else "no date was heard",
                        "heard": "", "note": NOTE, "source": n, "done": False, "created": f"2026-01-0{n + 1}",
                        **(more[0] if more else {})})
        with self.v.changing(self.v.REMINDERS, []) as r:
            r[:] = out
        return out


class Dates(Base):
    def find(self, text):
        return [(r["date"], r["text"]) for r in self.phrases.find_reminders(text, NOW)]

    def problem(self, text):
        found = self.phrases.find_reminders(text, NOW)
        self.assertEqual(len(found), 1, text)
        self.assertIsNone(found[0]["date"], text)
        return found[0]["problem"]

    def test_ways_to_say_a_date(self):
        for said in ("March 5th 2026", "march 5, 2026", "MARCH FIFTH, 2026", "Mar. 5th, 2026", "the 5th of March 2026",
                     "March the fifth, twenty twenty-six", "3/5/2026", "03/05/2026", "3-5-2026", "3.5.2026", "3/5/26",
                     "3, 5, 2026", "3, 5, 2,026", "3 5 20 26", "03052026", "0305 2026", "2026-03-05",
                     "three five twenty twenty-six", "Three, five, twenty twenty six",
                     "oh three oh five two thousand twenty six", "three five two thousand and twenty six",
                     "Thursday, March 5th, 2026", "um, March 5th 2026"):
            for text in (f"Reminder for {said}, call the dentist.", f"reminder for {said} call the dentist",
                         f"REMINDER FOR: {said}. To call the dentist"):
                with self.subTest(text):
                    self.assertEqual(self.find(text),
                                     [("2026-03-05", "Call the dentist")])

    def test_two_word_numbers(self):
        self.assertEqual(self.find("Reminder for three twenty twenty twenty six buy eggs"), [("2026-03-20", "Buy eggs")])
        self.assertEqual(self.find("Reminder for twelve thirty-one twenty twenty-six party"), [("2026-12-31", "Party")])
        self.assertEqual(self.find("Reminder for October twentieth 2026 party"), [("2026-10-20", "Party")])

    def test_misheard_for(self):
        for text in ("Reminder four March 5th 2026 call", "Reminder 4 3/5/2026 call", "Remainder for 3/5/2026 call"):
            self.assertEqual(self.find(text), [("2026-03-05", "Call")], text)
        self.assertEqual(self.find("Reminder 4/3/2026 call"), [("2026-04-03", "Call")])

    def test_impossible_dates(self):
        self.assertIn("February 30, 2026 does not exist", self.problem("Reminder for February 30th 2026 pay rent"))
        self.assertIn("February 29, 2027 does not exist", self.problem("Reminder for 2/29/2027 pay rent"))
        self.assertIn("no month 13", self.problem("Reminder for 13/5/2026 pay rent"))
        self.assertIn("is a Thursday, not a Friday", self.problem("Reminder for Friday March 5th 2026 pay rent"))
        self.assertEqual(self.find("Reminder for 2/29/2028 leap"), [("2028-02-29", "Leap")])

    def test_missing_parts_are_filled_in(self):
        self.assertEqual(self.find("Reminder for buy milk"), [("2026-01-10", "Buy milk")])
        self.assertEqual(self.find("Reminder for tomorrow buy milk"), [("2026-01-11", "Buy milk")])
        self.assertEqual(self.find("Reminder for March 5th buy milk"), [("2026-03-05", "Buy milk")])
        self.assertEqual(self.find("Reminder for March 2026 buy milk"), [("2026-03-01", "Buy milk")])
        self.assertEqual(self.find("Reminder for 5 people"), [("2026-01-10", "5 people")])

    def test_text_after_the_date_is_kept(self):
        r = self.phrases.find_reminders("Reminder for March 5th, 26 eggs", NOW)[0]
        self.assertEqual((r["date"], r["text"], r["heard"]), ("2026-03-05", "26 eggs", "March 5th"))

    def test_past_and_today(self):
        self.assertIn("in the past", self.problem("Reminder for January 9th 2026 pay rent"))
        self.assertEqual(self.find("Reminder for January 10th 2026 pay rent"), [("2026-01-10", "Pay rent")])

    def test_no_text(self):
        r = self.phrases.find_reminders("Reminder for March 5th 2026.", NOW)[0]
        self.assertEqual((r["date"], r["text"]), ("2026-03-05", ""))
        self.assertIn("nothing was said", r["problem"])

    def test_several_in_one_recording(self):
        text = ("Okay, reminder for March 5th 2026, call the dentist. And another reminder for 4/1/2026 pay taxes, "
                "and reminder for buy milk. Reminder for three five twenty twenty-six water plants.")
        self.assertEqual(self.find(text), [("2026-03-05", "Call the dentist"), ("2026-04-01", "Pay taxes"),
                                           ("2026-01-10", "Buy milk"), ("2026-03-05", "Water plants")])
        r, = self.phrases.find_reminders("Reminder for 3/5/2026 call at 3 p.m.", NOW)
        self.assertEqual((r["date"], r["time"], r["text"]), ("2026-03-05", "15:00", "Call"))

    def test_ordinary_notes(self):
        for text in ("The kitchen paint is called Harbor Blue.", "I told her the reminder for my team was late.",
                     "Send me a reminder about March 5th.", "The remainder for this sum is three.", "", "Reminder."):
            self.assertEqual(self.find(text), [], text)


def at(text):
    return datetime.datetime.fromisoformat(text)


AFTERNOON = at("2026-12-22T15:00")                  # a Tuesday
MORNING = at("2026-12-22T07:00")
NIGHT = at("2026-12-22T22:00")


class When(Base):
    """Typed lines, against a fixed now."""

    def check(self, now, cases):
        for said, date, time_, text in cases:
            with self.subTest(said, now=str(now)):
                r = self.phrases.understand(said, now)
                self.assertEqual((r["date"], r["time"], r["text"], r["problem"]), (date, time_, text, None))
                if time_:
                    self.assertGreater(self.v.due(r), now.timestamp())

    def field(self, text, now=AFTERNOON):
        d = self.phrases.read_field(text, now)
        return d["date"], d["time"]

    def test_am_or_pm_is_whichever_comes_next(self):
        for said in ("reminder for today at 8:30 call", "call today at 8:30", "8:30 call", "call at 8.30", "at 8:30 call"):
            self.check(MORNING, [(said, "2026-12-22", "08:30", "Call")])
            self.check(AFTERNOON, [(said, "2026-12-22", "20:30", "Call")])
            self.check(NIGHT, [(said, "2026-12-23", "08:30", "Call")])
        self.assertEqual(self.field("8:30", at("2026-12-22T08:30:20")), ("2026-12-22", "20:30"))
        self.assertEqual(self.field("8:30", at("2026-12-22T08:29:59")), ("2026-12-22", "08:30"))
        self.assertEqual(self.field("tomorrow 8:30"), ("2026-12-23", "08:30"))

    def test_what_is_said_wins(self):
        self.check(AFTERNOON, [
            ("call at 8:30am", "2026-12-23", "08:30", "Call"), ("call at 4 a.m.", "2026-12-23", "04:00", "Call"),
            ("call at 20:30", "2026-12-22", "20:30", "Call"), ("call at 08:30", "2026-12-23", "08:30", "Call"),
            ("call 3/4/2028 at 9pm", "2028-03-04", "21:00", "Call"), ("call tomorrow at 14:00", "2026-12-23", "14:00", "Call")])

    def test_ways_to_say_a_time(self):
        for said, time_ in (("8", "20:00"), ("8:30", "20:30"), ("8:30pm", "20:30"), ("8:30 P.M.", "20:30"), ("8p", "20:00"),
                            ("20:30", "20:30"), ("830pm", "20:30"), ("8 30 pm", "20:30"), ("eight thirty pm", "20:30"),
                            ("at eight oh five", "20:05"), ("half past 8", "20:30"), ("quarter to nine", "20:45"),
                            ("8 o'clock", "20:00"), ("@ 8", "20:00"), ("8 at night", "20:00"), ("this evening at 8", "20:00"),
                            ("tonight", "20:00"), ("in 20 minutes", "15:20"), ("20 min", "15:20"), ("in an hour", "16:00"),
                            ("in an hour and a half", "16:30"), ("in 1.5 hours", "16:30"), ("2h30m", "17:30"),
                            ("two hours from now", "17:00"), ("in half an hour", "15:30")):
            with self.subTest(said):
                self.assertEqual(self.field(said), ("2026-12-22", time_))
        for said in ("noon", "NOON  tomorrow", "tomorrow at 12", "12pm tomorrow"):
            self.assertEqual(self.field(said), ("2026-12-23", "12:00"), said)

    def test_ways_to_say_a_day(self):
        for said, date in (("today", "2026-12-22"), ("tmrw", "2026-12-23"), ("day after tomorrow", "2026-12-24"),
                           ("tuesday", "2026-12-22"), ("fri", "2026-12-25"), ("this friday", "2026-12-25"),
                           ("next friday", "2027-01-01"), ("friday next week", "2027-01-01"), ("in 2 days", "2026-12-24"),
                           ("in a week", "2026-12-29"), ("next month", "2027-01-22"), ("a week from friday", "2027-01-01"),
                           ("the 31st", "2026-12-31"), ("the 15th", "2027-01-15"), ("Dec 25", "2026-12-25"),
                           ("25 december", "2026-12-25"), ("12/25", "2026-12-25"), ("12-25", "2026-12-25"),
                           ("3/4", "2027-03-04"), ("march", "2027-03-01"), ("december", "2026-12-22"),
                           ("2027-03-04", "2027-03-04"), ("Friday, December 25th", "2026-12-25")):
            with self.subTest(said):
                self.assertEqual(self.field(said), (date, None))

    def test_any_order_case_and_spacing(self):
        for said in ("tomorrow at 5pm call mom", "at 5pm tomorrow call mom", "call mom tomorrow at 5pm", "call mom at 5pm tomorrow",
                     "tomorrow call mom at 5pm", "  CALL mom   TOMORROW  at 5 PM ", "Remind me to call mom tomorrow at 5pm.",
                     "set a reminder for tomorrow, 5pm: call mom", "remind me at 5pm tomorrow to call mom"):
            with self.subTest(said):
                r = self.phrases.understand(said, AFTERNOON)
                self.assertEqual((r["date"], r["time"], r["text"].lower()), ("2026-12-23", "17:00", "call mom"))

    def test_other_numbers_stay_in_the_text(self):
        day = "2026-12-22"
        self.check(AFTERNOON, [(t, day, None, t) for t in (
            "Buy 12 eggs and 2 milks", "5 people", "Meet at 8 Main Street", "Buy 3/4 inch plywood", "24/7 support renewal",
            "Call 555-1234", "Parking valid until 5pm", "Prepare for the 5pm meeting", "Finish Friday's report", "Sun screen",
            "May be late", "Midnight snack", "Read John 3:16 aloud", "Pay $8", "Look at 90 pages")])
        self.check(AFTERNOON, [
            ("call 555-1234 at 20:30", day, "20:30", "Call 555-1234"),
            ("pick up 5 pizzas at 6:15 with Bob", day, "18:15", "Pick up 5 pizzas with Bob"),
            ("5th grade play tomorrow", "2026-12-23", None, "5th grade play"),
            ("tomorrow one. two", "2026-12-23", None, "One. two"),
            ("email bob tomorrow about the 3pm call", "2026-12-23", None, "Email bob about the 3pm call"),
            ("read John 3:16 tomorrow at 9am", "2026-12-23", "09:00", "Read John 3:16"),
            ("tomorrow, confirm flight at 6pm Friday", "2026-12-23", None, "Confirm flight at 6pm Friday")])

    def test_what_has_passed_moves_on_and_says_so(self):
        for said, now, date, moved in (
                ("today at 8:30", NIGHT, "2026-12-23", "today"), ("today at 8am", AFTERNOON, "2026-12-23", "today"),
                ("12/22 at 8am", AFTERNOON, "2026-12-23", "today"), ("tuesday at 8am", AFTERNOON, "2026-12-29", "today"),
                ("march 5", AFTERNOON, "2027-03-05", "this year"), ("the 15th", AFTERNOON, "2027-01-15", "this month")):
            with self.subTest(said):
                d = self.phrases.read_field(said, now)
                self.assertEqual(d["date"], date)
                self.assertIn(moved, d["moved"])
        self.assertEqual(self.phrases.read_field("8:30pm", AFTERNOON)["moved"], "")
        # during the evening, "this evening" is still today
        self.assertEqual(self.field("this evening", at("2026-12-22T21:00")), ("2026-12-22", None))

    def test_a_full_date_in_the_past_is_refused(self):
        for said in ("1/1/2020", "12/21/2026", "12/22/2026 at 8am", "yesterday"):
            with self.assertRaisesRegex(self.v.Problem, "is in the past.*Try", msg=said):
                self.field(said)

    def test_noon_midnight_and_rollover(self):
        self.assertEqual(self.field("midnight"), ("2026-12-23", "00:00"))
        self.assertEqual(self.field("tonight at midnight"), ("2026-12-23", "00:00"))
        self.assertEqual(self.field("tomorrow at midnight"), ("2026-12-24", "00:00"))
        self.assertEqual(self.field("12am"), ("2026-12-23", "00:00"))
        self.assertEqual(self.field("noon", MORNING), ("2026-12-22", "12:00"))
        self.assertEqual(self.field("tonight at 1"), ("2026-12-23", "01:00"))
        eve = at("2026-12-31T23:50")
        self.assertEqual(self.field("in 20 minutes", eve), ("2027-01-01", "00:10"))
        self.assertEqual(self.field("tomorrow at 9am", eve), ("2027-01-01", "09:00"))
        self.assertEqual(self.field("8:30", eve), ("2027-01-01", "08:30"))
        self.assertEqual(self.field("the 31st", at("2026-04-30T12:00")), ("2026-05-31", None))
        self.assertEqual(self.field("in a month", at("2027-01-31T12:00")), ("2027-02-28", None))

    def test_leap_days_and_impossible_dates(self):
        self.assertEqual(self.field("feb 29"), ("2028-02-29", None))
        self.assertEqual(self.field("tomorrow", at("2028-02-28T12:00")), ("2028-02-29", None))
        for said, why in (("feb 30", "February 30 does not exist"), ("2/29/2027", "February 29, 2027 does not exist"),
                          ("13/5", "no month 13"), ("8:75", "8:75 is not a time"), ("in 9999999999 years", "too far"),
                          ("Thursday 12/25", "is a Friday, not a Thursday")):
            with self.assertRaisesRegex(self.v.Problem, why, msg=said):
                self.field(said)

    def test_clock_changes(self):
        # 2:30 is skipped on March 14, 2027
        self.assertEqual(self.field("3/14/2027 at 2:30am"), ("2027-03-14", "03:30"))
        self.assertEqual(self.field("in 2 hours", at("2027-03-14T01:00")), ("2027-03-14", "04:00"))
        # 1:00 to 2:00 comes twice on November 7, 2027
        first = at("2027-11-07T01:50")
        d = self.phrases.read_field("in 20 minutes", first)
        self.assertEqual((d["time"], d["fold"], self.v.due(d) - first.timestamp()), ("01:10", 1, 1200))
        d = self.phrases.read_field("1:30am", first)
        self.assertEqual((d["date"], d["time"], self.v.due(d) - first.timestamp()), ("2027-11-07", "01:30", 2400))
        self.assertEqual(self.field("tomorrow at 9am", at("2027-03-13T12:00")), ("2027-03-14", "09:00"))

    def test_not_understood(self):
        for said in ("soon", "", "tomorrow at 8 xyz", "whenever"):
            with self.assertRaisesRegex(self.v.Problem, 'Try "tomorrow 8:30am"', msg=said):
                self.field(said)

    def test_odd_input_never_crashes(self):
        words = ("in at on the 8 : 30 . / 3 5th march friday next a half and from now tomorrow pm am 2026 99999999999999999999 "
                 "to past quarter hours week @ - , 's 0 24:00 every morning of this 12 ' two thousand").split()
        rnd = random.Random(1)
        for _ in range(6000):
            said = " ".join(rnd.choice(words) for _ in range(rnd.randint(1, 6)))
            r = self.phrases.understand(said, AFTERNOON)
            if not r["date"]:
                self.assertTrue(r["problem"], said)
            elif r["time"]:
                self.assertGreater(self.v.due(r), AFTERNOON.timestamp(), said)
            else:
                self.assertGreaterEqual(r["date"], "2026-12-22", said)

    def test_spoken_forms(self):
        def find(text, now=AFTERNOON):
            return [(r["date"], r["time"], r["text"]) for r in self.phrases.find_reminders(text, now)]
        self.assertEqual(find("Reminder for Tuesday, November 17th, Maple Street Owls game at 6.45.", at("2026-11-17T15:00")),
                         [("2026-11-17", "18:45", "Maple Street Owls game")])
        self.assertEqual(find("Remind me to call mom at 5 p.m. The weather is nice. Reminder four tomorrow, buy milk."),
                         [("2026-12-22", "17:00", "Call mom. The weather is nice"), ("2026-12-23", None, "Buy milk")])
        self.assertEqual(find("Remind me in 20 minutes to check the oven."), [("2026-12-22", "15:20", "Check the oven")])
        self.assertEqual(find("Reminder 4:30 pm, call."), [("2026-12-22", "16:30", "Call")])
        self.assertEqual(find("These songs remind me of tomorrow. He said to remind me to call."), [])


class Alerts(Base):
    def test_once_when_its_time_comes(self):
        self.store(("2026-01-10", "call", {"time": "09:30"}), ("2026-01-10", "all day"), ("2026-01-09", "old"),
                   ("2026-01-10", "finished", {"time": "08:00", "done": True}), ("2026-01-10", "later", {"time": "20:00"}))
        soon = self.v.alert_due(NOW)
        self.notify.assert_not_called()
        self.assertEqual(soon, at("2026-01-10T09:30").timestamp())
        self.assertEqual(self.v.alert_due(at("2026-01-10T09:30")), at("2026-01-10T20:00").timestamp())
        self.v.alert_due(at("2026-01-10T09:31"))
        self.notify.assert_called_once_with("call", "Reminder for Today 9:30 AM", "r0", "due")

    def test_snooze(self):
        self.store(("2026-01-10", "call", {"time": "09:00"}), ("2026-01-09", "all day"))
        self.v.alert_due(NOW)
        self.v.snooze("r0", now=at("2026-01-10T09:03"))
        self.v.snooze("r1", "60", at("2026-01-10T09:03"))
        self.assertEqual([self.v.snoozed_label(r) for r in self.reminders()], ["9:13 AM", "10:03 AM"])
        self.assertEqual(self.v.state_of(self.reminders()[0], at("2026-01-10T09:05")), "overdue")
        self.assertEqual(self.v.alert_due(at("2026-01-10T09:12")), at("2026-01-10T09:13").timestamp())
        self.assertEqual(self.notify.call_count, 1)
        self.v.alert_due(at("2026-01-10T09:13"))
        self.v.alert_due(at("2026-01-10T09:20"))
        self.assertEqual([c.args[2] for c in self.notify.call_args_list], ["r0", "r0"])       # once more, not twice
        self.v.alert_due(at("2026-01-10T10:03"))
        self.assertEqual(self.notify.call_args.args[:2], ("all day", "Reminder for Jan 9"))
        self.assertEqual([self.v.snoozed_label(r) for r in self.reminders()], ["", ""])

    def test_snooze_ends_when_it_is_done_or_moved(self):
        for end in (["done", "r0"], ["edit", "r0", "1/1/2099", "call"]):
            self.store(("2026-01-09", "call", {"alerted": True}))
            with contextlib.redirect_stdout(io.StringIO()):
                self.v.main(["", "snooze", "r0"])
                self.v.main(["", *end])
                self.v.main(["", "undo", "r0"])
            self.v.alert_due(datetime.datetime(2098, 1, 1))
        self.notify.assert_not_called()

    def test_snooze_refuses_what_makes_no_sense(self):
        self.store(("2026-01-09", "call"), ("2099-01-09", "later"))
        for args in (("r1",), ("r0", "0"), ("r0", "-5"), ("r0", "soon"), ("r0", "9999"), ("nope",)):
            with self.assertRaises(self.v.Problem):
                self.v.snooze(*args)

    def test_moving_it_alerts_again(self):
        self.store(("2026-01-10", "call", {"time": "08:30", "alerted": True}))
        self.v.edit("r0", "10am", "call", NOW)
        self.v.alert_due(at("2026-01-10T10:00"))
        self.notify.assert_called_once()

    def test_bar_order_and_labels(self):
        r = self.store(("2026-01-10", "all day"), ("2026-01-10", "tonight", {"time": "20:30"}),
                       ("2026-01-10", "passed", {"time": "08:30"}), ("2026-01-11", "b", {"time": "00:00"}))
        o = self.v.overview(r, NOW)
        self.assertEqual((o["next"]["text"], o["label"], o["more"]), ("tonight", "Today 8:30 PM", 1))
        self.assertEqual([x["text"] for x in o["overdue"]], ["passed"])
        self.assertEqual(self.v.label(r[3], NOW), "Tomorrow 12:00 AM")

    def test_label_in_the_tooltip(self):
        def bar(date, now, time_=None):
            return self.v.tip_label({"date": date, "time": time_}, at(now))
        noon = "2026-12-22T12:00"
        for date, time_, shown in (
                ("2026-12-22", None, ""), ("2026-12-22", "20:30", "8H"), ("2026-12-23", None, "12/23"),
                ("2026-12-23", "08:30", "20H"), ("2026-12-23", "12:00", "12/23"), ("2026-12-31", None, "12/31"),
                ("2027-01-05", None, "1/5/2027"), ("2027-12-22", "09:00", "12/22/2027"),
                # passed
                ("2026-12-22", "08:30", "3H ago"), ("2026-12-21", None, "12/21"), ("2025-12-22", None, "12/22/2025")):
            self.assertEqual(bar(date, noon, time_), shown)

    def test_label_in_the_tooltip_goes_by_the_calendar_day(self):
        def bar(date, now, time_=None):
            return self.v.tip_label({"date": date, "time": time_}, at(now))
        self.assertEqual(bar("2027-01-01", "2026-12-31T23:59"), "1/1/2027")
        self.assertEqual(bar("2027-01-01", "2027-01-01T00:00"), "")
        self.assertEqual(bar("2027-01-02", "2027-01-01T00:00"), "1/2")
        self.assertEqual(bar("2026-12-31", "2027-01-01T00:00"), "12/31/2026")
        # in the user's time zone: 11 PM in Chicago is already the 23rd in UTC
        now = datetime.datetime.fromtimestamp(at("2026-12-23T05:00+00:00").timestamp())
        self.assertEqual(self.v.tip_label({"date": "2026-12-22"}, now), "")

    def test_days_on_the_bar(self):
        def bar(date, time_=None, now="2026-12-22T15:00"):
            return self.v.bar_label({"date": date, "time": time_}, at(now))
        self.assertEqual([bar("2026-12-22"), bar("2026-12-22", "20:30")], ["", "5H"])
        self.assertEqual([bar("2026-12-23"), bar("2026-12-25", "20:30"), bar("2027-01-12")], ["1D", "3D", "21D"])
        self.assertEqual([bar("2026-12-21"), bar("2026-12-19", "20:30")], ["1D ago", "3D ago"])
        self.assertEqual([bar("2026-12-25", None, n) for n in ("2026-12-22T23:59", "2026-12-23T00:00")], ["3D", "2D"])
        self.assertEqual(bar("2027-03-15", None, "2027-03-13T23:30"), "2D")          # over a clock change

    def test_hours_and_minutes_on_the_bar(self):
        def bar(date, time_, now="2026-12-22T15:00"):
            return self.v.bar_label({"date": date, "time": time_}, at(now))
        for date, time_, shown in (
                ("2026-12-22", "15:00", "Now"), ("2026-12-22", "15:01", "1M"), ("2026-12-22", "15:59", "59M"),
                ("2026-12-22", "16:00", "1H"), ("2026-12-22", "17:59", "2H"), ("2026-12-23", "00:01", "9H"),
                ("2026-12-23", "14:59", "23H"), ("2026-12-23", "15:00", "1D"), ("2026-12-24", "00:30", "2D"),
                ("2026-12-22", "14:15", "45M ago"), ("2026-12-21", "15:01", "23H ago"), ("2026-12-21", "15:00", "1D ago")):
            self.assertEqual(bar(date, time_), shown, (date, time_))
        self.assertEqual(bar("2026-11-01", "23:59", "2026-11-01T00:00"), "1D")       # a 25-hour day

    def test_no_time_of_day_on_the_bar(self):
        for hours in range(-60, 61):
            when = at("2026-12-22T15:00") + datetime.timedelta(hours=hours, minutes=7)
            r = {"date": f"{when:%Y-%m-%d}", "time": f"{when:%H:%M}"}
            for label in (self.v.bar_label, self.v.tip_label):
                self.assertNotRegex(label(r, at("2026-12-22T15:00")), r":|AM|PM")

    def test_only_the_bar_drops_today(self):
        today = datetime.date.today()
        self.store((today.isoformat(), "x"), ("2099-03-05", "y"))
        a, b = self.v.snapshot()["coming"]
        self.assertEqual((a["bar"], a["label"], a["today"]), ("", "Today", True))
        self.assertEqual((b["tip"], b["label"], b["today"]), ("3/5/2099", "Mar 5, 2099", False))

    def test_typed_reminder(self):
        r = self.v.remind("call mom today at 8:30", NIGHT)
        self.assertEqual(self.v.describe(r, NIGHT),
                         "Tomorrow, Wed Dec 23, 8:30 AM: Call mom (that time has already passed today)")
        stored, = self.reminders()
        self.assertEqual((stored["date"], stored["time"], stored["note"], "moved" in stored), ("2026-12-23", "08:30", "", False))
        for words in ("feb 30 pay", "tomorrow at 5", ""):
            with self.assertRaises(self.v.Problem):
                self.v.remind(words, NIGHT)
        self.assertEqual(len(self.reminders()), 1)
        self.assertEqual(self.v.search("mom")["results"][0]["note"], "")

    def test_the_boxes_take_back_what_they_show(self):
        self.store(("2099-03-05", "x", {"time": "20:30"}), ("2099-03-05", "y"))
        rows = self.v.snapshot()["coming"]
        self.assertEqual([(r["date_input"], r["time_input"]) for r in rows], [("3/5/2099", "8:30 PM"), ("3/5/2099", "")])
        self.assertEqual([self.phrases.read_fields(r["date_input"], r["time_input"], NOW)["time"] for r in rows], ["20:30", None])


class Overview(Base):
    def test_picks_the_next(self):
        r = self.store(("2026-04-01", "later"), ("2026-02-01", "next"), ("2026-02-01", "same day"),
                       ("2026-01-15", "finished", {"done": True}), (None, "no date"), ("2026-01-09", "late"))
        o = self.v.overview(r, NOW)
        self.assertEqual((o["next"]["text"], o["label"], o["more"]), ("next", "Feb 1", 1))
        self.assertEqual([x["text"] for x in o["overdue"]], ["late"])
        self.assertEqual([x["text"] for x in o["fix"]], ["no date"])

    def test_the_day_rolls_over(self):
        r = self.store(("2026-01-11", "a"), ("2026-01-12", "b"))
        day = datetime.datetime
        self.assertEqual(self.v.overview(r, day(2026, 1, 10))["label"], "Tomorrow")
        self.assertEqual(self.v.overview(r, day(2026, 1, 11))["label"], "Today")
        o = self.v.overview(r, day(2026, 1, 12))
        self.assertEqual((o["next"]["text"], len(o["overdue"])), ("b", 1))

    def test_none(self):
        for items in ((), (("2026-02-01", "x", {"done": True}),)):
            o = self.v.overview(self.store(*items), NOW)
            self.assertEqual((o["next"], o["overdue"], o["fix"], o["more"]), (None, [], [], 0))

    def test_state_of_a_reminder(self):
        for r, state in (
                ({"date": "2026-01-10", "time": "09:01"}, "coming"), ({"date": "2026-01-10", "time": "09:00"}, "overdue"),
                ({"date": "2026-01-10"}, "coming"), ({"date": "2026-01-09"}, "overdue"),
                ({"date": "2026-01-09", "done": True}, "done"), ({"date": None, "done": True}, "done"),
                ({"date": None}, "fix"), ({"date": "2026-01-09", "problem": "no"}, "fix")):
            self.assertEqual(self.v.state_of(r, NOW), state, r)

    def test_overdue_until_it_is_moved_done_or_removed(self):
        def overdue():
            rows = self.v.snapshot()
            listed = {r["id"]: r["overdue"] for key in ("fix", "overdue", "coming", "done") for r in rows[key]}
            self.assertEqual(listed, {r["id"]: r["overdue"] for r in self.v.search("call")["results"]})
            return listed
        old = ("2026-01-09", "call")
        self.store(old, ("2099-01-01", "call later"), (None, "call"))
        self.assertEqual(overdue(), {"r0": True, "r1": False, "r2": False})
        self.v.change("r0", done=True)
        self.assertFalse(overdue()["r0"])
        self.v.change("r0", done=False)
        self.assertTrue(overdue()["r0"])
        self.v.edit("r0", "1/1/2099", "call")
        self.assertFalse(overdue()["r0"])
        self.store(old)
        self.v.delete("r0")
        self.assertEqual(overdue(), {})

    def test_label_has_the_year_when_it_differs(self):
        self.assertEqual(self.v.day_label("2027-03-05", TODAY), "Mar 5, 2027")

    def test_watch_notices_changes_and_new_days(self):
        first = self.v.fingerprint()
        self.assertEqual(first, self.v.fingerprint())
        self.store(("2026-02-01", "x"))
        second = self.v.fingerprint()
        self.assertNotEqual(first, second)
        with mock.patch.object(self.v.datetime, "date", mock.Mock(today=lambda: datetime.date(2030, 1, 1))):
            self.assertNotEqual(second, self.v.fingerprint())


class TimeLeft(Base):
    def left(self, date, time_=None, now=AFTERNOON, fold=0):
        return self.v.relative_label({"date": date, "time": time_, "fold": fold}, now)

    def test_minutes_hours_and_days(self):
        for date, time_, expected in (
                ("2026-12-22", "15:00", "Now"), ("2026-12-22", "15:01", "In 1 minute"),
                ("2026-12-22", "15:59", "In 59 minutes"), ("2026-12-22", "16:00", "In 1 hour"),
                ("2026-12-22", "16:59", "In 1 hour 59 minutes"), ("2026-12-22", "20:20", "In 5 hours 20 minutes"), ("2026-12-22", "17:00", "In 2 hours"),
                ("2026-12-23", "00:00", "In 9 hours"), ("2026-12-23", "14:59", "In 23 hours 59 minutes"),
                ("2026-12-23", "15:00", "In 1 day"), ("2026-12-24", "00:30", "In 2 days"),
                ("2027-01-01", "09:00", "In 10 days"),
                ("2026-12-22", "14:59", "1 minute ago"), ("2026-12-22", "14:00", "1 hour ago"),
                ("2026-12-21", "15:01", "23 hours 59 minutes ago"), ("2026-12-21", "15:00", "1 day ago"),
                ("2026-12-19", "23:00", "3 days ago")):
            with self.subTest(date=date, time=time_):
                self.assertEqual(self.left(date, time_), expected)

    def test_without_a_time_only_days_count(self):
        for now in (at("2026-12-22T00:00"), at("2026-12-22T23:59:59")):
            self.assertEqual([self.left(d, None, now) for d in
                              ("2026-12-22", "2026-12-23", "2026-12-25", "2027-01-12", "2026-12-21", "2026-12-20")],
                             ["Today", "In 1 day", "In 3 days", "In 21 days", "1 day ago", "2 days ago"])

    def test_the_minute_that_has_begun_counts_as_the_time(self):
        self.assertEqual(self.left("2026-12-22", "15:30", at("2026-12-22T15:00:59")), "In 30 minutes")
        self.assertEqual(self.left("2026-12-22", "15:30", at("2026-12-22T15:30:59")), "Now")

    def test_clock_changes(self):
        spring, autumn = at("2027-03-13T09:00"), at("2026-10-31T09:00")
        self.assertEqual(self.left("2027-03-14", "09:00", spring), "In 23 hours")       # the night is an hour shorter
        self.assertEqual(self.left("2027-03-14", "10:00", spring), "In 1 day")
        self.assertEqual(self.left("2026-11-01", "08:30", autumn), "In 1 day")          # 24 1/2 hours
        self.assertEqual(self.left("2026-11-01", "23:59", at("2026-11-01T00:00")), "In 1 day")   # 25-hour day
        self.assertEqual(self.left("2026-11-01", "01:30", at("2026-11-01T01:30"), fold=1), "In 1 hour")
        self.assertEqual([self.left(d, None, at("2027-03-13T23:30")) for d in ("2027-03-14", "2027-03-15")],
                         ["In 1 day", "In 2 days"])
        self.assertEqual(self.left("2026-11-02", None, at("2026-10-31T23:30")), "In 2 days")

    def test_other_time_zones(self):
        for zone in ("Asia/Kolkata", "Pacific/Auckland", "UTC"):
            os.environ["TZ"] = zone
            time.tzset()
            self.assertEqual((self.left("2026-12-22", "20:30"), self.left("2026-12-25")), ("In 5 hours 30 minutes", "In 3 days"))

    def test_the_exact_date_stays_available(self):
        self.assertEqual(self.v.exact_label({"date": "2026-12-25", "time": "20:30"}), "Fri, Dec 25, 2026, 8:30 PM")
        self.assertEqual(self.v.exact_label({"date": "2027-01-12"}), "Tue, Jan 12, 2027, all day")

    def test_watch_prints_again_when_only_the_time_left_changed(self):
        clock, printed = [1000 * 60.0], []

        def sleep(seconds):
            clock[0] += seconds
        poll = mock.Mock(poll=lambda _: clock[0] > 1005 * 60)
        with mock.patch.object(self.v.time, "time", lambda: clock[0]), \
             mock.patch.object(self.v.time, "sleep", sleep), \
             mock.patch.object(self.v.select, "poll", return_value=poll), \
             mock.patch.object(self.v.signal, "signal"), \
             mock.patch.object(self.v, "playing", return_value=None), \
             mock.patch.object(self.v, "snapshot", lambda: {"left": int(clock[0] // 120)}), \
             mock.patch("builtins.print", lambda line, **_: printed.append(json.loads(line))):
            self.v.watch()
        self.assertEqual([p["left"] for p in printed if "left" in p], [500, 501, 502])   # not every minute


class Kinds(Base):
    def test_whole_words_in_any_case_and_plural(self):
        for text, kind in (("Otters game", "game"), ("GAMES at the arcade", "game"), ("Game: bring snacks", "game"),
                           ("Chemistry exam", "exam"), ("EXAMS!", "exam"), ("the exam's room", "exam"),
                           ("History assignment", "assignment"), ("Assignments due", "assignment"),
                           ("Work at the office", "work"), ("WORK: send the report", "work"), ("Work's party", "work"),
                           ("see if it works", ""), ("homework", ""), ("workout", ""), ("coworker lunch", ""), ("network", ""),
                           ("for example, call", ""), ("examine the car", ""), ("gamers meet", ""), ("endgame", ""),
                           ("reassignment form", ""), ("Call mom", ""), ("", ""), ("Prüfungsexam", "")):
            self.assertEqual(self.phrases.kind_of(text), kind, text)

    def test_with_several_the_most_important_counts(self):
        self.assertEqual(self.phrases.kind_of("Finish the game design assignment before the exam"), "exam")
        self.assertEqual(self.phrases.kind_of("Video game assignment"), "assignment")
        self.assertEqual(self.phrases.kind_of("Work on the history assignment"), "assignment")
        self.assertEqual(self.phrases.kind_of("Game after work"), "game")

    def kinds(self):
        s = self.v.snapshot()
        self.assertEqual(s["error"], "")
        return {r["text"]: r["kind"] for g in s["groups"] for r in g["rows"]}

    def test_every_way_to_make_one(self):
        self.v.remind("math EXAM in 3 days")                                   # typed
        self.recording(text=None)
        self.v.queue([NOTE])
        self.hear("Reminder for November 3rd 2099, Otters game.")           # spoken
        self.assertEqual(self.kinds(), {"Math EXAM": "exam", "Otters game": "game"})
        rid = self.reminders()[0]["id"]                                        # edited
        self.v.edit(rid, "in 4 days", "essay assignment")
        self.assertEqual(self.kinds(), {"essay assignment": "assignment", "Otters game": "game"})
        self.v.edit(rid, "in 4 days", "call mom")
        self.assertEqual(self.kinds()["call mom"], "reminder")
        self.v.edit(rid, "in 4 days", "work meeting")
        self.assertEqual(self.kinds()["work meeting"], "work")

    def test_spoken_with_about_or_nothing_before_the_type(self):
        for said, text in (("Remind me about the exam on March 5th.", "The exam"),
                           ("Remind me of my assignment due March 5th", "My assignment due"),
                           ("Reminder, exam on March 5th.", "Exam"), ("Remind me about work on March 5th.", "Work"),
                           ("Remind me I have an exam on March 5th", "I have an exam"),
                           ("Reminder. Reminder for exam on March 5th.", "Exam")):
            self.assertEqual([(r["date"], r["text"]) for r in self.phrases.find_reminders(said, NOW)], [("2026-03-05", text)], said)
        for said in ("Remind me about the example on March 5th.", "Remind me about the exam.",
                     "I told her the reminder about the game on March 5th was late."):
            self.assertEqual(self.phrases.find_reminders(said, NOW), [], said)

    def test_a_type_and_a_day_are_enough(self):
        def found(said):
            return [(r["date"], r["time"], r["text"]) for r in self.phrases.find_reminders(said, NOW)]
        for said, *want in (
                ("Work meeting at 9am to 5pm on Thursday the 29th.", ("2026-01-29", "09:00", "Work meeting")),
                ("Work on November 9th at 9 a.m.", ("2026-11-09", "09:00", "Work")),
                ("The exam is on March 5th.", ("2026-03-05", None, "The exam")),
                ("Okay, so I have a math exam on March 5th at 9.", ("2026-03-05", "09:00", "I have a math exam")),
                ("On March 5th I work from 8 to 4.", ("2026-03-05", "08:00", "I work")),
                ("Maple Street Owls game tomorrow at 7 pm", ("2026-01-11", "19:00", "Maple Street Owls game")),
                ("It was a long day. Work tomorrow. Essay assignment due March 5th.",
                 ("2026-01-11", None, "Work"), ("2026-03-05", None, "Essay assignment due")),
                ("Game tomorrow. Reminder for March 5th, exam.", ("2026-01-11", None, "Game"), ("2026-03-05", None, "Exam"))):
            self.assertEqual(found(said), want, said)
        for said in ("The game on Friday was fun.", "Work was hard on Monday.", "I don't have work on Friday.", "No work tomorrow.",
                     "Is there work on Friday?", "Homework due tomorrow.", "It works on Friday.", "The exam is hard.",
                     "He thinks that we should all work on Friday.", "We lost the game on Friday.", "Call mom tomorrow."):
            self.assertEqual(found(said), [], said)
        r, = self.phrases.find_reminders("Exam on Monday the 27th.", NOW)
        self.assertIn("is a Tuesday, not a Monday", r["problem"])

    def test_time_ranges(self):
        for said, time, end, text in (
                ("work 3-5 pm tomorrow", "15:00", "17:00", "Work"), ("work 8 to 4 tomorrow", "08:00", "16:00", "Work"),
                ("work tomorrow from 4 to 10", "16:00", "22:00", "Work"), ("work 10 to 6am tomorrow", "22:00", "06:00", "Work"),
                ("lunch tomorrow 11 to 1 pm, with Bob", "11:00", "13:00", "Lunch, with Bob"),
                ("lunch tomorrow at 10 to 4", "03:50", None, "Lunch"), ("lunch 10 to 12 pm tomorrow", "10:00", "12:00", "Lunch"),
                ("shop tomorrow 9:30 a.m. to 5 p.m.", "09:30", "17:00", "Shop"), ("sale tomorrow 08:00 to 16:30", "08:00", "16:30", "Sale"),
                ("tomorrow at 8am to 4pm, call the bank", "08:00", "16:00", "Call the bank"),
                ("tomorrow at 8am to 12 call the bank", "08:00", None, "12 call the bank"),
                ("call tomorrow 8am to 4:75", "08:00", None, "Call until 4:75"), ("call tomorrow at 8pm", "20:00", None, "Call"),
                ("read 3 to 5 pages tomorrow", None, None, "Read 3 to 5 pages")):
            r = self.phrases.understand(said, NOW)
            self.assertEqual((r["date"], r["time"], r["end"], r["text"]), ("2026-01-11", time, end, text), said)

    def test_edit_a_range(self):
        self.store(("2099-03-05", "work", {"time": "08:00", "end": "16:00"}), ("2099-03-06", "all day"), ("2099-03-07", "old", {"time": "20:30"}))
        rows = [r for g in self.v.snapshot()["groups"] for r in g["rows"]]
        self.assertEqual([(r["hours"], r["time_input"]) for r in rows],
                         [("8:00 AM – 4:00 PM", "8:00 AM to 4:00 PM"), ("", ""), ("8:30 PM", "8:30 PM")])
        self.assertIn("8:00 AM – 4:00 PM", rows[0]["exact"])
        for time, want in ((rows[0]["time_input"], ("08:00", "16:00")), ("9-5", ("09:00", "17:00")), ("10pm to 6am", ("22:00", "06:00")),
                           ("8pm", ("20:00", None)), ("", (None, None))):
            self.v.edit("r0", "3/5/2099", "work", NOW, time=time)
            self.assertEqual((self.reminders()[0]["time"], self.reminders()[0]["end"]), want, time)
        for time in ("8am to 4:75", "8am to 30", "8am to soon"):
            with self.assertRaises(self.v.Problem, msg=time):
                self.v.edit("r0", "3/5/2099", "work", NOW, time=time)

    def test_saved_reminders_are_only_read(self):
        old = {"id": "a", "date": "2099-12-25", "text": "Old game", "note": "", "done": False}     # no newer fields
        with self.v.changing(self.v.REMINDERS, []) as r:
            r.append(old)
        with open(self.v.REMINDERS) as f:
            before = f.read()
        self.assertEqual(self.kinds(), {"Old game": "game"})
        with open(self.v.REMINDERS) as f:
            self.assertEqual(f.read(), before)


class Priority(Base):
    def groups(self, r, now=NOW):
        return [(title, [x["text"] for x in g]) for title, g in self.v.grouped(self.v.overview(r, now)["coming"], now)]

    def test_order_of_the_groups(self):
        r = self.store(("2026-02-20", "call"), ("2026-01-31", "exam"), ("2026-01-30", "game"), ("2026-02-05", "assignment"),
                       ("2026-01-18", "dentist"), ("2026-03-01", "work meeting"), ("2026-01-17", "week off"), ("2026-01-11", "bins"),
                       ("2026-01-12", "early exam"), ("2026-01-10", "party", {"time": "20:00"}),
                       ("2026-01-09", "past exam"), ("2026-01-12", "finished", {"done": True}), (None, "broken game"))
        self.assertEqual(self.groups(r), [
            ("Today", ["party"]),
            ("This week", ["bins", "early exam", "week off"]),
            ("Later", ["exam", "assignment"]),
            ("Later", ["work meeting"]),
            ("Later", ["game"]),
            ("Later", ["dentist", "call"])])

    def test_empty_groups_are_left_out(self):
        self.assertEqual(self.groups([]), [])
        self.assertEqual(self.groups(self.store(("2026-03-01", "call"))), [("Later", ["call"])])

    def test_moves_up_at_midnight_as_its_day_comes_closer(self):
        r = self.store(("2026-01-18", "exam", {"time": "23:00"}))
        self.assertEqual(self.groups(r, at("2026-01-10T23:59"))[0][0], "Later")
        self.assertEqual(self.groups(r, at("2026-01-11T00:00"))[0][0], "This week")
        self.assertEqual(self.groups(r, at("2026-01-17T23:59"))[0][0], "This week")
        self.assertEqual(self.groups(r, at("2026-01-18T00:00"))[0][0], "Today")
        self.assertEqual(self.v.relative_label(r[0], at("2026-01-11T00:00")), "In 7 days")

    def test_the_bar_still_shows_the_soonest(self):
        r = self.store(("2026-02-20", "exam"), ("2026-02-01", "call"))
        self.assertEqual(self.v.overview(r, NOW)["next"]["text"], "call")


class Editing(Base):
    def test_fix_done_delete(self):
        self.store((None, "call"), ("2026-02-01", "other"))
        self.v.edit("r0", "March 5th 2026", " call  Bob ", NOW)
        r = self.reminders()[0]
        self.assertEqual((r["date"], r["text"], r["problem"], r["note"]), ("2026-03-05", "call Bob", None, NOTE))
        self.v.change("r0", done=True)
        self.assertTrue(self.reminders()[0]["done"])
        self.v.delete("r0")
        self.assertEqual([r["id"] for r in self.reminders()], ["r1"])

    def test_time_box(self):
        self.store(("2026-03-05", "call", {"time": "20:30"}))
        for time, want in (("9:15 AM", "09:15"), ("9pm", "21:00"), ("at 7:05 p.m.", "19:05"), ("14:30", "14:30"), ("noon", "12:00"),
                           ("830pm", "20:30"), ("half past 8 pm", "20:30"), ("", None), ("  ", None), ("12:00 AM", "00:00")):
            self.v.edit("r0", "3/5/2026", "call", NOW, time=time)
            r = self.reminders()[0]
            self.assertEqual((r["date"], r["time"], r["alerted"]), ("2026-03-05", want, False), time)

    def test_time_in_the_date_box_still_works(self):
        self.store(("2026-03-05", "call"))
        self.v.edit("r0", "March 5th 2026 at 8:30pm", "call", NOW, time="")
        self.assertEqual(self.reminders()[0]["time"], "20:30")

    def test_bad_time_changes_nothing(self):
        before = self.store(("2026-03-05", "call", {"time": "20:30"}))
        for date, time in (("3/5/2026", "soon"), ("3/5/2026", "25:00"), ("3/5/2026", "tomorrow"), ("3/5/2026", "8pm tomorrow"),
                           ("3/5/2026", "in 2 hours"), ("3/5/2026", "8:30 PM xyz"), ("3/5/2026 9pm", "8pm"), ("soon", "8pm")):
            with self.assertRaises(self.v.Problem, msg=(date, time)):
                self.v.edit("r0", date, "call", NOW, time=time)
        self.assertEqual(self.reminders(), before)

    def test_bad_input_changes_nothing(self):
        before = self.store((None, "call"))
        for date, text in (("", "x"), ("soon", "x"), ("2/30/2026", "x"), ("1/1/2020", "x"), ("25:00", "x"),
                           ("3/5/2026 at noon xyz", "x"), ("3/5/2026", "  ")):
            with self.assertRaises(self.v.Problem, msg=date):
                self.v.edit("r0", date, text, NOW)
        with self.assertRaises(self.v.Problem):
            self.v.delete("nope")
        self.assertEqual(self.reminders(), before)

    def test_delete_and_restore(self):
        self.store(("2026-02-01", "one", {"time": "08:30"}), ("2026-02-02", "two"))
        before = self.reminders()
        gone = json.dumps(self.v.delete("r0"))
        self.assertEqual(self.reminders(), before[1:])
        self.v.restore(gone)
        self.assertEqual(self.reminders(), [before[1], before[0]])
        for bad in (gone, "", "[]", "{}", "5", '{"id": "x"}', '{"id": "x", "text": "a", "note": "", "date": "soon"}'):
            with self.assertRaises(self.v.Problem):
                self.v.restore(bad)
        self.assertEqual(len(self.reminders()), 2)

    def test_damaged_file_is_not_replaced(self):
        os.makedirs(self.data)
        with open(self.v.REMINDERS, "w") as f:
            f.write("[{broken")
        with self.assertRaises(self.v.Problem):
            self.v.change("r0", done=True)
        self.assertIn("reminders.json", self.v.snapshot()["error"])
        with open(self.v.REMINDERS) as f:
            self.assertEqual(f.read(), "[{broken")


class Transcribing(Base):
    def audio_bytes(self):
        with open(f"{self.dir}/{NOTE}.ogg", "rb") as f:
            return f.read()

    def test_recording_to_reminder(self):
        self.recording()
        audio = self.audio_bytes()
        self.v.queue([NOTE])
        self.start_worker.assert_called_once()
        self.hear("Reminder for March 5th, 2026, call the dentist.")
        with open(f"{self.dir}/{NOTE}.txt") as f:
            self.assertEqual(f.read(), "Reminder for March 5th, 2026, call the dentist.\n")
        r, = self.reminders()
        self.assertEqual((r["date"], r["text"], r["note"]), ("2026-03-05", "Call the dentist", NOTE))
        self.assertEqual(self.v.read_json(self.v.STATUS, {}), {})
        self.assertEqual(self.audio_bytes(), audio)

    def test_plain_note(self):
        self.recording()
        self.v.queue([NOTE])
        self.hear("The kitchen paint is Harbor Blue.")
        self.assertEqual(self.reminders(), [])
        self.notify.assert_not_called()

    def test_problem_is_announced(self):
        self.recording()
        self.v.queue([NOTE])
        self.hear("Reminder for February 30th at 8:30, buy milk")
        self.assertEqual((self.reminders()[0]["heard"], self.reminders()[0]["text"]), ("February 30th at 8:30", "Buy milk"))
        self.assertEqual(self.notify.call_args.args[0], "Reminder needs fixing")

    def test_failure_then_retry(self):
        self.recording()
        self.v.queue([NOTE])
        self.hear(self.v.Problem("whisper failed: boom"))
        self.assertEqual(self.v.read_json(self.v.STATUS, {})[NOTE], {"state": "failed", "message": "whisper failed: boom"})
        self.assertEqual(self.notify.call_args.args[0], "Transcription failed")
        self.assertTrue(os.path.exists(f"{self.dir}/{NOTE}.ogg"))
        self.assertFalse(os.path.exists(f"{self.dir}/{NOTE}.txt"))
        self.assertEqual(self.v.search("")["results"][0]["state"], "failed")
        self.v.main(["voice-notes", "retry", NOTE])
        self.hear("All good now")
        self.assertEqual(self.v.read_json(self.v.STATUS, {}), {})

    def test_silent(self):
        self.recording()
        self.v.queue([NOTE])
        self.hear("")
        self.assertEqual(self.v.read_json(self.v.STATUS, {})[NOTE]["state"], "silent")
        self.assertEqual(self.notify.call_args.args[0], "No speech found")

    def test_one_failure_does_not_stop_the_rest(self):
        a, b = self.recording(), self.recording("2026-01-10_10-00-00")
        self.v.queue([a, b])
        self.hear([self.v.Problem("no"), "second"])
        self.assertTrue(os.path.exists(f"{self.dir}/{b}.txt"))

    def test_existing_transcript_is_never_overwritten(self):
        self.recording(text="mine")
        self.v.queue([NOTE])
        self.hear("other")
        with open(f"{self.dir}/{NOTE}.txt") as f:
            self.assertEqual(f.read(), "mine\n")

    def test_interrupted_between_reminders_and_transcript(self):
        self.recording()
        self.v.queue([NOTE])
        said = "Reminder for 3/5/2026 one. Reminder for 3/5/2026 two."
        with mock.patch.object(self.v, "write_file", side_effect=self.v.write_file) as write:
            real = write.side_effect

            def stop(path, text):
                if path.endswith(".txt"):
                    raise KeyboardInterrupt
                real(path, text)
            write.side_effect = stop
            with self.assertRaises(KeyboardInterrupt):
                self.hear(said)
        self.hear(said)
        self.assertEqual([r["text"] for r in self.reminders()], ["One", "Two"])

    def test_missing_skips_the_running_recording(self):
        self.recording(text="done")
        old, now = self.recording("2026-01-09_08-00-00"), self.recording("2026-01-10_11-00-00")
        os.makedirs(f"{self.v.RUN}/voice-rec")
        with open(f"{self.v.RUN}/voice-rec/state.json", "w") as f:
            json.dump({"file": f"{self.dir}/{now}.ogg"}, f)
        self.assertEqual(self.v.missing(), [old])

    def test_past_is_judged_from_the_day_it_was_recorded(self):
        note = self.recording("2025-02-01_08-00-00")
        self.v.queue([note])
        self.hear("Reminder for March 5th 2025, call.")
        self.assertEqual((self.reminders()[0]["date"], self.reminders()[0]["problem"]), ("2025-03-05", None))

    def test_silence_and_sound_notes(self):
        self.assertEqual(self.v.tidy(" [BLANK_AUDIO]\n (wind blowing) *music* "), "")
        path = f"{self.dir}/x.wav"
        for loud, silent in ((3, True), (8000, False)):
            with wave.open(path, "wb") as w:
                w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
                w.writeframes(struct.pack("<2h", loud, -loud) * 8000)
            self.assertEqual(self.v.loudest(path) < self.v.SILENCE_DB, silent)

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_unreadable_audio(self):
        self.recording()
        with mock.patch.object(self.v.shutil, "which", return_value="/x"), mock.patch.object(self.v, "MODEL", SCRIPT):
            with self.assertRaisesRegex(self.v.Problem, "audio cannot be read"):
                self.v.recognize(f"{self.dir}/{NOTE}.ogg")

    def test_missing_engine_is_explained(self):
        with mock.patch.object(self.v.shutil, "which", side_effect=lambda t: None if t == "whisper-cli" else t):
            with self.assertRaisesRegex(self.v.Problem, "whisper-cli is not installed"):
                self.v.recognize("x.ogg")


class Search(Base):
    def setUp(self):
        super().setUp()
        self.recording("2026-01-01_08-00-00", "The kitchen paint is called Harbor Blue. Don't forget the café.")
        self.recording("2026-01-02_08-00-00", "Reminder for March 5th 2026, call the dentist.")
        self.recording("2026-01-03_08-00-00")
        self.store(("2026-03-05", "Call the dentist."))

    def hits(self, query):
        return [(r["kind"], r["note"][:10]) for r in self.v.search(query)["results"]]

    def test_words_parts_and_case(self):
        for q in ("harbor", "HARB", "blue kitch", "dont", "don't", "cafe", "Café"):
            self.assertEqual(self.hits(q), [("note", "2026-01-01")], q)
        self.assertEqual(self.hits("harbor dentist"), [])
        self.assertEqual(self.hits("("), [])

    def test_finds_reminders_by_text_and_date(self):
        self.assertEqual(self.hits("DENT"), [("reminder", "2026-01-10"), ("note", "2026-01-02")])     # not linked
        self.assertIn(("reminder", "2026-01-10"), self.hits("3/5/2026"))

    def test_empty_lists_everything_newest_first(self):
        res = self.v.search("  ")["results"]
        self.assertEqual([(r["note"][:10], r["state"]) for r in res],
                         [("2026-01-10", "done"), ("2026-01-03", "missing"), ("2026-01-02", "done"), ("2026-01-01", "done")])
        self.assertEqual(res[2]["when"], "Jan 2, 2026 8:00 AM")

    def test_empty_lists_typed_reminders_too(self):
        self.store(("2026-03-05", "typed", {"note": ""}), ("2026-03-04", "its recording is gone"), (None, "no date"))
        self.assertEqual([r["snippet"] for r in self.v.search("")["results"] if r["kind"] == "reminder"],
                         ["no date", "typed", "its recording is gone"])

    def test_snippet_shows_the_match(self):
        self.recording("2026-01-04_08-00-00", "word " * 200 + "Pineapple " + "word " * 200)
        s = self.v.search("pineap")["results"][0]["snippet"]
        self.assertIn("Pineapple", s)
        self.assertTrue(s.startswith("…") and s.endswith("…") and len(s) < 120, s)

    def test_fast_with_thousands(self):
        for i in range(3000):
            with open(f"{self.dir}/2025-01-01_{i:06}.txt", "w") as f:
                f.write("some words that were said in a note " * 15 + str(i))
        start = time.monotonic()
        self.assertEqual(self.v.search("note 2999")["total"], 1)
        self.assertLess(time.monotonic() - start, 1)


class LinkedRecordings(Base):
    """A recording with reminders is listed only as those."""

    def setUp(self):
        super().setUp()
        self.recording(text="Reminder for tomorrow, call the dentist. The weather is lovely.")
        self.recording("2026-01-02_08-00-00", "The dentist is on Main Street.")
        self.store(("2026-01-11", "Call the dentist"))

    def hits(self, query):
        res = self.v.search(query)
        self.assertEqual(res["total"], len(res["results"]))
        return [(r["kind"], r["note"][:10]) for r in res["results"]]

    ONCE = [("reminder", "2026-01-10"), ("note", "2026-01-02")]

    def test_only_the_reminder_is_listed(self):
        self.assertEqual(self.hits("dentist"), self.ONCE)
        self.assertEqual(self.hits(""), self.ONCE)

    def test_found_by_the_rest_of_the_transcript(self):
        self.assertEqual(self.hits("weather"), [("reminder", "2026-01-10")])

    def test_several_reminders_of_one_recording(self):
        self.store(("2026-01-11", "Call the dentist"), ("2026-01-12", "Buy milk", {"done": True}))
        self.assertEqual([r["snippet"] for r in self.v.search("milk")["results"]], ["Buy milk"])
        self.assertEqual([r["snippet"] for r in self.v.search("weather")["results"]], ["Buy milk", "Call the dentist"])

    def test_delete_a_recording(self):
        other = self.recording("2026-01-11_10-00-00", "keep me")
        self.recording(text="call")
        self.store(("2026-02-01", "call"))
        def trash(cmd, **_):
            self.assertEqual(cmd, ["gio", "trash", "--", f"{self.dir}/{NOTE}.ogg", f"{self.dir}/{NOTE}.txt"])
            for f in cmd[3:]:
                os.remove(f)
            return subprocess.CompletedProcess(cmd, 0, "", "")
        failed = subprocess.CompletedProcess([], 1, "", "no trash here")
        with mock.patch.object(self.v.subprocess, "run", return_value=failed), self.assertRaises(self.v.Problem):
            self.v.delete_recording(NOTE)
        self.assertEqual(self.reminders()[0]["note"], NOTE)                    # nothing changed
        self.v.set_status(NOTE, "pending")
        with self.assertRaises(self.v.Problem):
            self.v.delete_recording(NOTE)
        self.v.set_status(NOTE)
        with mock.patch.object(self.v.subprocess, "run", trash):
            self.v.delete_recording(NOTE)
        self.assertIn(other, [n for n, _ in self.v.all_notes()])
        self.assertNotIn(NOTE, [n for n, _ in self.v.all_notes()])
        self.assertEqual([(r["text"], r["note"]) for r in self.reminders()], [("call", "")])
        for name in (NOTE, "", "../x"):
            with self.assertRaises(self.v.Problem):
                self.v.delete_recording(name)

    def test_deleted_or_unlinked_brings_the_recording_back(self):
        both = [("note", "2026-01-10"), ("note", "2026-01-02")]
        self.v.change("r0", note="")
        self.assertEqual(self.hits("dentist"), [("reminder", "")] + both)
        self.v.change("r0", note=NOTE)
        self.assertEqual(self.hits("dentist"), self.ONCE)
        self.v.delete("r0")
        self.assertEqual(self.hits("dentist"), both)
        self.assertEqual(self.hits(""), both)

    def test_missing_recording(self):
        os.remove(f"{self.dir}/{NOTE}.ogg")
        self.assertEqual(self.hits("dentist"), self.ONCE)
        os.remove(f"{self.dir}/{NOTE}.txt")
        self.assertEqual(self.hits("dentist"), self.ONCE)
        self.assertEqual(self.v.snapshot()["overdue"][0]["text"], "Call the dentist")

    def test_nothing_is_changed(self):
        before = {f: os.stat(f"{self.dir}/{f}").st_mtime_ns for f in os.listdir(self.dir)}, self.reminders()
        self.hits(""), self.hits("dentist")
        self.assertEqual(before, ({f: os.stat(f"{self.dir}/{f}").st_mtime_ns for f in os.listdir(self.dir)},
                                  self.reminders()))

    def test_saved_notification_gives_way_to_the_reminder(self):
        self.recording("2026-01-10_11-00-00"), self.recording("2026-01-10_12-00-00")
        self.v.queue(["2026-01-10_11-00-00", "2026-01-10_12-00-00"])
        with mock.patch.object(self.v, "close_saved_notification") as close:
            self.hear(["Reminder for tomorrow, call.", "Just a note."])
        close.assert_called_once_with("2026-01-10_11-00-00")


@unittest.skipUnless(shutil.which("mpv") and shutil.which("ffmpeg"), "needs mpv and ffmpeg")
class Playback(Base):
    """The real player, with its sound going nowhere."""

    def setUp(self):
        super().setUp()
        self.v.MPV.append("--ao=null")
        self.v.run_apart = lambda cmd, *_: self.addCleanup(self.ended, subprocess.Popen(cmd))

    def ended(self, process):
        self.v.stop()
        self.assertEqual(process.wait(5), 0)

    def sound(self, note=NOTE, seconds=20, codec="libvorbis"):
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=duration={seconds}", "-c:a", codec,
                        f"{self.dir}/{note}.ogg"], check=True)
        return note

    def wait(self, check):
        for _ in range(60):
            if check(self.v.playing()):
                return True
            time.sleep(0.05)
        return False

    def test_play_pause_stop(self):
        self.store(("2026-01-11", "Call the dentist"))
        self.v.play(self.sound())
        p = self.v.playing()
        self.assertEqual((p["note"], p["title"], p["paused"], p["length"]), (NOTE, "Call the dentist", False, 20))
        self.v.pause()
        self.assertTrue(self.v.playing()["paused"])
        self.v.pause()
        self.assertFalse(self.v.playing()["paused"])
        self.v.stop()
        self.assertTrue(self.wait(lambda p: p["note"] == ""))
        with self.assertRaisesRegex(self.v.Problem, "nothing is playing"):
            self.v.pause()

    def test_a_second_one_replaces_the_first(self):
        a, b = self.sound(), self.sound("2026-01-11_09-00-00", codec="libopus")
        self.v.play(a)
        self.v.pause()
        with mock.patch.object(self.v, "run_apart", side_effect=AssertionError("a second player")):
            self.v.play(b)
        p = self.v.playing()
        self.assertEqual((p["note"], p["paused"], p["title"]), (b, False, "Recording from Jan 11, 2026 9:00 AM"))

    def test_ends_with_the_recording(self):
        self.v.play(self.sound(seconds=0.3))
        self.assertTrue(self.wait(lambda p: p["note"] == ""))

    def test_what_cannot_be_played_says_why(self):
        for content, why in ((None, "is missing"), (b"", "is empty"), (b"not sound at all" * 99, "unrecognized file format"),
                             (b"OggS" + bytes(5000), "cannot be played")):
            if content is not None:
                with open(f"{self.dir}/{NOTE}.ogg", "wb") as f:
                    f.write(content)
            with self.subTest(why), self.assertRaisesRegex(self.v.Problem, why):
                self.v.play(NOTE)
            self.assertEqual(self.v.playing()["note"], "")

    def test_stops_when_the_bar_is_gone(self):
        self.v.play(self.sound())
        self.v.pause()                              # nothing to print any more, but still noticed
        for end in (lambda w: w.stdout.close(), lambda w: w.terminate()):
            self.v.play(NOTE)
            with subprocess.Popen([SCRIPT, "watch"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as w:
                lines = [json.loads(w.stdout.readline()) for _ in range(2)]
                self.assertEqual(lines[1]["player"]["note"], NOTE)
                end(w)
                w.wait(5)
            self.assertTrue(self.wait(lambda p: p["note"] == ""))

    def test_nothing_opens_the_default_app(self):
        with mock.patch.object(self.v, "launch") as launch:
            self.v.main(["voice-notes", "play", f"{self.dir}/{self.sound()}.ogg"])
        launch.assert_not_called()


class Notices(Base):
    """What a click on a notification runs, with a stand-in for notify-send that prints the click."""

    def click(self, kind, choice):
        loader = importlib.machinery.SourceFileLoader("voice_notes_2", SCRIPT)
        v = importlib.util.module_from_spec(importlib.util.spec_from_loader("voice_notes_2", loader))
        loader.exec_module(v)
        bin_ = f"{self.dir}/bin"
        os.makedirs(bin_, exist_ok=True)
        for name, text in (("notify-send", f'printf "%s\\n" "$@" > "{bin_}/shown"; echo "{choice}"'),
                           ("voice-notes", f'echo "$@" > "{bin_}/ran"'), ("voice-rec", f'echo "voice-rec $@" > "{bin_}/ran"')):
            with open(f"{bin_}/{name}", "w") as f:
                f.write(f"#!/bin/sh\n{text}\n")
            os.chmod(f"{bin_}/{name}", 0o755)
        env = {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}"}
        with mock.patch.object(v, "run_apart", lambda cmd: subprocess.run(cmd, env=env, check=True)), \
             mock.patch.object(v, "__file__", f"{bin_}/voice-notes"):
            v.notify("-title", "a \"body\"", "ID", kind)
        with open(f"{bin_}/shown") as f:
            shown = f.read().splitlines()
        self.assertEqual(shown[-3:], ["--", "-title", 'a "body"'])
        ran = f"{bin_}/ran"
        if not os.path.exists(ran):
            return ""
        with open(ran) as f:
            text = f.read().strip()
        os.remove(ran)
        return text

    def test_clicks(self):
        for kind, choice, runs in (
                ("due", "default", "show-reminder ID"), ("due", "done", "done ID"), ("due", "snooze", "snooze ID"),
                ("due", "", ""), ("added", "default", "show ID"), ("added", "notify-play", "notify-play ID"),
                ("added", "folder", "voice-rec open"), ("failed", "default", "retry ID"), ("fix", "default", "fix ID")):
            self.assertEqual(self.click(kind, choice), runs, (kind, choice))

    def test_every_button_is_a_command(self):
        for _, _, buttons in self.v.NOTICES.values():
            for _, command in buttons:
                self.assertTrue(command == "folder" or command in self.v.COMMANDS, command)


class Commands(Base):
    def run_it(self, *args):
        return subprocess.run([SCRIPT, *args], capture_output=True, text=True)

    def test_from_the_shell(self):
        self.recording(text="hello world")
        self.store(("2099-02-01", "x"))
        self.assertEqual(json.loads(self.run_it("search", "--json", "wor").stdout)["total"], 1)
        self.assertEqual(self.run_it("done", "r0").returncode, 0)
        self.assertTrue(self.reminders()[0]["done"])
        r = self.run_it("add", "/nope.ogg")
        self.assertEqual((r.returncode, r.stderr), (1, "voice-notes: there is no recording nope\n"))
        self.assertEqual(self.run_it("bogus").returncode, 2)

    def test_number_of_arguments(self):
        for args in ((), ("done",), ("done", "a", "b"), ("edit", "a", "b"), ("edit", *"abcde"), ("remind",),
                     ("reminders", "a"), ("panel", "a"), ("show",)):
            r = self.run_it(*args)
            self.assertEqual((r.returncode, r.stderr[:12]), (2, "voice-notes:"), args)

    def test_edit_with_the_time_in_either_place(self):
        self.store(("2099-02-01", "x"))
        for args in (("3/5/2099 8:30pm", "Call"), ("3/5/2099", "8:30pm", "Call")):
            self.assertEqual(self.run_it("edit", "r0", *args).stdout, "Thu Mar 5, 2099, 8:30 PM: Call\n")


if __name__ == "__main__":
    unittest.main()
