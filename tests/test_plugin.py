#!/usr/bin/env python3
"""Tests for the plugin's widget and panel: which icon a reminder has, and that its buttons work.

They run the real files with a stand-in for Noctalia (noctalia.lua), in plain Lua. Skipped without it.
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.join(os.path.dirname(HERE), "plugin")


def to_lua(source):
    """Luau as plain Lua, for the two things the plugin uses that Lua lacks: `text {value}` and += (or -=)."""
    def text(m):
        parts = re.split(r"\{([^{}]*)\}", m[1])
        return "(" + " .. ".join(f"tostring({p})" if n % 2 else f"[==[{p}]==]" for n, p in enumerate(parts)) + ")"
    source = re.sub(r"^(\s*)(\w+) ([+-])= ", r"\1\2 = \2 \3 ", source, flags=re.M)
    return re.sub(r"`([^`\n]*)`", text, source)


def lua(value):
    """A Python value as a Lua literal."""
    if isinstance(value, dict):
        return "{" + ",".join(f"[{lua(k)}]={lua(v)}" for k, v in value.items()) + "}"
    if isinstance(value, (list, tuple)):
        return "{" + ",".join(map(lua, value)) + "}"
    if value is None:
        return "nil"
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, str):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
    return repr(value)


def run(entry, script, plugin=PLUGIN):
    """The lines that script prints after entry was started."""
    with tempfile.TemporaryDirectory(prefix="voice-notes-test-") as tmp:
        for name in os.listdir(plugin):
            if name.endswith(".luau"):
                with open(f"{plugin}/{name}") as f, open(f"{tmp}/{name}", "w") as out:
                    out.write(to_lua(f.read()))
        with open(f"{tmp}/script.lua", "w") as f:
            f.write(script)
        r = subprocess.run(["lua", f"{HERE}/noctalia.lua", tmp, entry, f"{tmp}/script.lua"],
                           capture_output=True, text=True)
        if r.returncode:
            raise AssertionError(r.stderr)
        return r.stdout.splitlines()


def reminder(rid, text, **more):
    """A reminder as voice-notes gives it."""
    return {"id": rid, "text": text, "note": "", "done": False, "overdue": False, "snoozed": "", "problem": "", "label": "Jan 13",
            "kind": "reminder", "relative": "In 3 days", "exact": "Tue, Jan 13, 2026, all day", "bar": "3D",
            "tip": "1/13", "today": False, "date_input": "1/13/2026", "hours": "", "time_input": "", **more}


def late(rid, text, **more):
    return reminder(rid, text, **{"overdue": True, "bar": "1H ago", "relative": "1 hour ago", **more})


def state(coming=(), overdue=(), fix=(), done=()):
    return {"next": coming[0] if coming else None, "more": 0, "coming": coming, "overdue": overdue, "fix": fix,
            "groups": [{"title": "Later", "rows": coming}] if coming else [], "done": done, "pending": 0,
            "missing": 0, "error": ""}


CALL, EXAM = reminder("a", "Call mom"), reminder("b", "Chemistry exam", kind="exam")
LATE, LATE_EXAM = late("a", "Call mom"), late("b", "Chemistry exam", kind="exam")
BELL, ALARM, QUIET = "bell:on_surface", "alarm:error", "bell:on_surface_variant"


@unittest.skipUnless(shutil.which("lua"), "needs lua")
class WidgetIcon(unittest.TestCase):
    def shows(self, *states, before=""):
        """The icons and words after each state."""
        script = before + "".join(f"set('notes', {lua(s)}) print(icons()) print(words())\n" for s in states)
        out = run("widget.luau", script)
        return list(zip(out[::2], out[1::2]))

    def test_one_icon_in_every_state(self):
        fix = reminder("c", "Pay", problem="no date was heard", kind="")
        self.assertEqual(self.shows(
            state(), state([CALL]), state([{**CALL, "today": True}]), state([], [LATE]), state([EXAM], [LATE]),
            state([], [LATE, LATE_EXAM]), state([], [], [fix])), [
            (QUIET, ""), (BELL, "3D · Call mom"), ("bell:primary", "3D · Call mom"), (ALARM, "1H ago · Call mom"),
            (ALARM, "1|3D · Chemistry exam"), (ALARM, "1H ago · Call mom  +1"), ("alert-triangle:error", "1")])

    def test_follows_the_reminder(self):
        """It becomes overdue, then is moved, done or removed."""
        self.assertEqual([icon for icon, _ in self.shows(
            state([CALL]), state([], [LATE]), state([CALL]),
            state([], [LATE]), state(done=[{**CALL, "done": True}]),
            state([EXAM], [LATE]), state([EXAM]), state([], [LATE]), state())],
            [BELL, ALARM, BELL, ALARM, QUIET, ALARM, BELL, ALARM, QUIET])

    def test_on_a_vertical_bar(self):
        self.assertEqual(self.shows(state([EXAM], [LATE]), state([], [LATE]), state([EXAM]), before="vertical = true\n"),
                         [(ALARM, "1"), (ALARM, ""), (BELL, "")])

    def test_tooltip_and_click_with_an_overdue_one(self):
        tip, toggled = run("widget.luau", f"set('notes', {lua(state([EXAM], [LATE]))}) "
                           "print(tip[1].value .. '|' .. tip[2].key .. '|' .. tip[2].value) onClick() print(toggled)")
        self.assertEqual((tip, toggled), ("Chemistry exam|Overdue|1", "local/voice-notes:panel"))


@unittest.skipUnless(shutil.which("lua"), "needs lua")
class PanelIcon(unittest.TestCase):
    def test_overdue_ones_have_the_alarm_clock_whatever_their_type(self):
        out = run("panel.luau", "".join(f"set('notes', {lua(s)}) print(icons())\n" for s in (
            state([CALL, EXAM]), state([EXAM], [LATE]), state([], [LATE, LATE_EXAM]), state([CALL]), state())))
        self.assertEqual(out, ["bell:on_surface_variant school:tertiary", "alarm:error school:tertiary",
                               "alarm:error alarm:error", "bell:on_surface_variant", "bell:on_surface_variant"])

    def test_done_ones_have_their_own(self):
        out = run("panel.luau", f"set('notes', {lua(state(done=[{**EXAM, 'done': True}]))}) "
                  "click('Show done (1)') print(all('glyph')[2].props.name)")
        self.assertEqual(out, ["school"])

    def test_search(self):
        def result(**more):
            return {"kind": "reminder", "id": "a", "note": "", "done": False, "overdue": False, "when": "Today",
                    "snippet": "Call mom", "state": "done", **more}
        found = {"total": 4, "results": [result(overdue=True), result(), result(done=True),
                                         result(kind="note", note="2026-01-10_09-00-00")]}
        out = run("panel.luau", f"set('notes', {lua(state([], [LATE]))}) replies.search = {lua(found)} "
                  "onOpen('search') print(icons()) print(words())")
        self.assertEqual(out[0], "alarm:error bell:primary bell:primary microphone:on_surface_variant")
        self.assertEqual([w for w in out[1].split("|") if "Today" in w], [
            "Reminder · Today · overdue", "Reminder · Today", "Reminder · Today · done", "Today"])

    def test_searches_once_the_typing_stops(self):
        out = run("panel.luau", "onOpen('search') calls = {}\n"
                  "local function type(v) all('input')[1].props.onChange(v) end\n"
                  "local function show() print(#calls .. ' ' .. (calls[1] or '')) end\n"
                  "type('d') update() type('de') update() type('den') show() update() show() update() show()\n"
                  "update() show() print(interval)")
        self.assertEqual(out, ["0 ", "0 ", "1 search --json den", "1 search --json den", "60000"])

    def test_others_change_while_one_is_edited(self):
        out = run("panel.luau", f"set('notes', {lua(state([CALL, EXAM]))}) click('Edit · Tue, Jan 13, 2026, all day') "
                  "all('input')[4].props.onChange('Call dad') print(icons())\n"
                  f"set('notes', {lua(state([CALL], [LATE_EXAM]))}) print(icons())\n"
                  "print(all('input')[4].props.value) click('Save') print(calls[1])")
        self.assertEqual(out, ["school:tertiary", "alarm:error", "Call dad", "edit a 1/13/2026  Call dad"])

    def test_snooze(self):
        out = run("panel.luau", f"set('notes', {lua(state([CALL]))}) print((pcall(click, 'Notify again in 10 minutes')))\n"
                  f"set('notes', {lua(state([], [LATE]))}) click('Notify again in 10 minutes') print(calls[1])\n"
                  f"set('notes', {lua(state([], [{**LATE, 'snoozed': '8:40 PM'}]))}) print(words())")
        self.assertEqual(out[:2], ["false", "snooze a"])
        self.assertIn("|1 hour ago · again at 8:40 PM", out[2])

    def test_undo_a_delete(self):
        for start, ask in (("", "Delete"), ("onOpen('search') ", "Reminder only"), ("onOpen('search') ", "Recording too")):
            found = {"total": 1, "results": [{"kind": "reminder", "id": "a", "note": "N", "done": False, "overdue": False,
                                              "when": "Today", "snippet": "Call mom", "state": "done"}]}
            out = run("panel.luau", f"set('notes', {lua(state([CALL]))}) replies.search = {lua(found)} replies.delete = 'RECORD' "
                      f"{start}click('Delete the reminder') click('{ask}') print(words()) click('Undo') print(words())\n"
                      "print(table.concat(calls, '|'))")
            self.assertIn("Deleted: Call mom", out[0])
            self.assertNotIn("Deleted", out[1])
            self.assertIn("|delete a|" if start else "delete a|", out[2])
            self.assertIn("restore RECORD", out[2])
            self.assertEqual("delete-recording N" in out[2], ask == "Recording too")

    def test_buttons_of_an_overdue_one(self):
        out = run("panel.luau", f"set('notes', {lua(state([], [LATE]))}) click('Done') "
                  "click('Edit · Tue, Jan 13, 2026, all day') click('Save') "
                  "click('Delete the reminder') click('Delete') print(table.concat(calls, '|'))")
        self.assertEqual(out, ["done a|edit a 1/13/2026  Call mom|delete a"])


if __name__ == "__main__":
    unittest.main()
