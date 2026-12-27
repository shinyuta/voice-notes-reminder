#!/usr/bin/env python3
"""Tests for bin/voice-rec: recording, and the microphone's mute state.

PipeWire and the notifications are replaced by small programs, so nothing is recorded or heard.
"""
import json
import os
import signal
import subprocess
import tempfile
import time
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "voice-rec")

# The microphone is the file "muted" ("0" or "1"); what is told to the user or voice-notes goes to "log".
PROGRAMS = {
    "wpctl": r'''
case "$1" in
    inspect) [ -e "$T/muted" ] || exit 1
             printf 'id 42, type PipeWire:Interface:Node\n    media.class = "Audio/Source"\n'
             printf '  * node.name = "mic"\n    node.description = "Test Mic"\n' ;;
    get-volume) [ -e "$T/muted" ] || exit 1
                if [ "$(cat "$T/muted")" = 1 ]; then echo "Volume: 1.00 [MUTED]"; else echo "Volume: 1.00"; fi ;;
    set-mute) printf %s "$3" > "$T/muted" ;;
esac''',
    "pw-record": r'''
for file; do :; done
[ ! -e "$T/refuse" ] || { echo "no such device" >&2; exit 1; }
echo sound > "$file"
trap 'exit 0' INT TERM
while [ ! -e "$T/crash" ]; do sleep 0.05; done
echo "device lost" >&2
exit 1''',
    # says that something changed all the time, so that the mute state is looked at
    "pactl": r'''while sleep 0.05; do echo "Event 'change' on source #42" || exit; done''',
    "notify-send": r'''
for a; do case "$a" in -p) echo 7 ;; esac; done
while [ $# -gt 0 ]; do case "$1" in -p) shift ;; -a|-u|-i|-A) shift 2 ;; *) break ;; esac; done
echo "notify: $1" >> "$T/log"''',
    "voice-notes": r'''echo "voice-notes: $1 $(basename "$2")" >> "$T/log"''',
}


class Recorder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="voice-rec-test-", ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.env = {**os.environ, "T": self.tmp, "PATH": f"{self.tmp}/bin:{os.environ['PATH']}",
                    "XDG_RUNTIME_DIR": f"{self.tmp}/run", "VOICE_REC_DIR": f"{self.tmp}/rec"}
        os.mkdir(f"{self.tmp}/bin")
        for name, text in PROGRAMS.items():
            self.program(name, "#!/bin/sh\n" + text.strip() + "\n")
        with open(SCRIPT) as f:                              # beside the stand-in for voice-notes
            self.program("voice-rec", f.read().replace("START_CHECK = 0.8", "START_CHECK = 0.3"))
        self.muted(False)
        self.addCleanup(self.rec, "stop")

    def program(self, name, text):
        with open(f"{self.tmp}/bin/{name}", "w") as f:
            f.write(text)
        os.chmod(f"{self.tmp}/bin/{name}", 0o755)

    def rec(self, *args):
        r = subprocess.run([f"{self.tmp}/bin/voice-rec", *args], env=self.env, capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr

    def muted(self, value=None):
        if value is not None:
            with open(f"{self.tmp}/muted", "w") as f:
                f.write(str(int(value)))
        with open(f"{self.tmp}/muted") as f:
            return f.read() == "1"

    def touch(self, name):
        open(f"{self.tmp}/{name}", "w").close()

    def files(self):
        return os.listdir(f"{self.tmp}/rec")

    def state(self):
        try:
            with open(f"{self.tmp}/run/voice-rec/state.json") as f:
                return json.load(f)
        except FileNotFoundError:
            return None

    def wait(self, test):
        deadline = time.monotonic() + 5
        while not test():
            self.assertLess(time.monotonic(), deadline, "it did not happen in time")
            time.sleep(0.02)

    def told(self, *lines):
        """The user and voice-notes are told exactly this, in any order (they are told in the background)."""
        def log():
            try:
                with open(f"{self.tmp}/log") as f:
                    return sorted(f.read().splitlines())
            except FileNotFoundError:
                return []
        self.wait(lambda: len(log()) >= len(lines))
        self.assertEqual(log(), sorted(lines))

    def test_start_and_stop(self):
        code, out = self.rec("start")
        self.assertEqual((code, out.split(" to ")[0]), (0, "Recording Test Mic"))
        file, = self.files()
        self.assertRegex(file, r"^\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d\.ogg$")
        self.assertEqual(self.rec("status")[1].splitlines()[0], f"recording: {self.tmp}/rec/{file}")
        code, out = self.rec("stop")
        self.assertEqual((code, out[:6]), (0, "Saved "))
        self.assertEqual((self.files(), self.state()), ([file], None))
        self.assertEqual(self.rec("status"), (1, "not recording\n"))
        self.told("notify: Recording started", "notify: Recording saved", f"voice-notes: add {file}")

    def test_toggle(self):
        self.assertEqual(self.rec("toggle")[0], 0)
        self.assertIsNotNone(self.state())
        self.assertEqual(self.rec("toggle")[0], 0)
        self.assertIsNone(self.state())

    def test_only_one_at_a_time(self):
        self.rec("start")
        code, out = self.rec("start")
        self.assertEqual((code, out[:20], len(self.files())), (1, "Already recording to", 1))

    def test_stop_without_a_recording(self):
        self.assertEqual(self.rec("stop"), (1, "Not recording\n"))

    def test_muted_microphone_is_unmuted_meanwhile(self):
        self.muted(True)
        self.assertIn("(microphone unmuted for it)", self.rec("start")[1])
        self.assertFalse(self.muted())
        self.rec("stop")
        self.assertTrue(self.muted())

    def test_microphone_that_was_on_stays_on(self):
        self.rec("start")
        self.rec("stop")
        self.assertFalse(self.muted())

    def test_mute_changed_by_the_user_is_left_alone(self):
        self.muted(True)
        self.rec("start")
        self.muted(True)                                     # muted, noticed, and on again
        time.sleep(0.4)
        self.muted(False)
        self.rec("stop")
        self.assertFalse(self.muted())

    def test_mute_changes_are_noticed_without_pactl(self):
        self.program("pactl", "#!/bin/sh\n")                 # it ends at once
        self.muted(True)
        self.rec("start")
        self.muted(True)
        time.sleep(1.2)
        self.muted(False)
        self.rec("stop")
        self.assertFalse(self.muted())

    def test_recorder_does_not_start(self):
        self.touch("refuse")
        self.muted(True)
        code, out = self.rec("start")
        self.assertEqual((code, out), (1, "voice-rec: pw-record failed to start: no such device\n"))
        self.assertEqual((self.files(), self.state(), self.muted()), ([], None, True))

    def test_recorder_ends_by_itself(self):
        self.muted(True)
        self.rec("start")
        self.touch("crash")
        self.wait(lambda: self.state() is None)
        file, = self.files()                                 # kept, and transcribed
        self.told("notify: Recording started", "notify: Recording stopped unexpectedly", f"voice-notes: add {file}")
        self.assertTrue(self.muted())

    def test_nothing_was_recorded(self):
        self.rec("start")
        os.remove(f"{self.tmp}/rec/{self.files()[0]}")
        self.touch("crash")
        self.wait(lambda: self.state() is None)
        self.told("notify: Recording started", "notify: Recording stopped unexpectedly")

    def test_supervisor_is_terminated(self):
        self.muted(True)
        self.rec("start")
        os.kill(self.state()["supervisor"], signal.SIGTERM)
        self.wait(lambda: self.state() is None)
        self.assertEqual((len(self.files()), self.muted()), (1, True))

    def test_supervisor_is_killed(self):
        self.muted(True)
        self.rec("start")
        os.kill(self.state()["supervisor"], signal.SIGKILL)
        self.wait(lambda: "cleaned up" in self.rec("status")[1])
        self.assertEqual((self.state(), len(self.files()), self.muted()), (None, 1, True))

    def test_no_microphone(self):
        os.remove(f"{self.tmp}/muted")
        code, out = self.rec("start")
        self.assertEqual((code, out), (1, "voice-rec: no default microphone: PipeWire has no default audio source\n"))

    def test_usage(self):
        for args in ((), ("bogus",), ("start", "now")):
            self.assertEqual(self.rec(*args)[0], 2, args)


if __name__ == "__main__":
    unittest.main()
