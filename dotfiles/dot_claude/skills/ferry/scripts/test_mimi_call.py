import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import mimi_call

SCRIPT = Path(__file__).with_name("mimi_call.py")
MAC_PATH = "~/Recordings/mimi/2026-01-02T10-00-00-app.live.jsonl"
STEM = "2026-01-02T10-00-00-app"


def phrase(lane, pid, start, text, end=None):
    return {"kind": "phrase", "lane": lane, "id": pid, "start_ms": start, "end_ms": end if end is not None else start + 200, "text": text}


def jsonl(events):
    return "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events)


START = {"kind": "start", "started_at": "2026-01-02T10:00:00+01:00", "lanes": ["microphone", "system"]}
READY = {"kind": "ready", "engine": "test", "rate": 24000}
END = {"kind": "end", "outcome": "complete"}


class Turns(unittest.TestCase):
    def render(self, events):
        return [mimi_call.render_turn(t) for t in mimi_call.build_turns(events)]

    def test_continuation_sticks_to_its_lane_across_a_speaker_switch(self):
        events = [
            phrase("system", 0, 1000, " I need the"),
            phrase("microphone", 1, 1300, " right"),
            phrase("system", 2, 1250, " co", end=1400),
            phrase("system", 3, 1450, "re"),
            phrase("system", 4, 1700, " of it."),
        ]
        self.assertEqual(
            self.render(events),
            ["[00:00:01] them: I need the core of it.", "[00:00:01] me: right"],
        )

    def test_pause_longer_than_the_limit_starts_a_new_turn(self):
        events = [
            phrase("microphone", 0, 0, " one", end=500),
            phrase("microphone", 1, 1900, " two", end=2100),
            phrase("microphone", 2, 3700, " three"),
        ]
        self.assertEqual(self.render(events), ["[00:00:00] me: one two", "[00:00:03] me: three"])

    def test_gap_breaks_turns_and_is_shown(self):
        events = [
            phrase("system", 0, 0, " before"),
            {"kind": "gap", "start_ms": 300, "end_ms": 61000},
            phrase("system", 1, 61100, "after"),
        ]
        self.assertEqual(
            self.render(events),
            [
                "[00:00:00] them: before",
                "[00:00:00] [gap 00:00:00-00:01:01, not transcribed]",
                "[00:01:01] them: after",
            ],
        )

    def test_hours_in_the_clock(self):
        self.assertEqual(mimi_call.clock(3_723_400), "01:02:03")


class FakeFerryCase(unittest.TestCase):
    """Runs the CLI with a fake `ferry` that plays one shell script per call."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.cache = self.tmp / "cache"
        fake = self.bin / "ferry"
        fake.write_text(
            "#!/bin/sh\n"
            'n=$(cat "$FAKE/count" 2>/dev/null || echo 0); n=$((n + 1)); echo "$n" > "$FAKE/count"\n'
            'printf "%s\\n" "$*" >> "$FAKE/args"\n'
            'exec sh "$FAKE/call-$n.sh"\n'
        )
        fake.chmod(0o755)
        self.env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}", FAKE=str(self.tmp), XDG_CACHE_HOME=str(self.cache))

    def call(self, n, body):
        (self.tmp / f"call-{n}.sh").write_text(body)

    def data(self, name, text):
        path = self.tmp / name
        path.write_text(text)
        return path

    def cli(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, env=self.env, timeout=30)

    def local(self):
        return (self.cache / "mimi-call" / f"{STEM}.live.jsonl").read_text()

    def status(self):
        return json.loads((self.cache / "mimi-call" / f"{STEM}.status").read_text())


class Follow(FakeFerryCase):
    def test_finished_call_is_copied_and_shown_complete(self):
        body = jsonl([START, READY, phrase("microphone", 0, 0, " hello"), END])
        src = self.data("a.jsonl", body)
        self.call(1, f'cat "{src}"\n')
        result = self.cli("follow", MAC_PATH)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.local(), body)
        self.assertEqual((self.tmp / "args").read_text(), f"call mimi-read {MAC_PATH}\n")
        self.assertEqual(self.status()["state"], "done")
        shown = self.cli("show", MAC_PATH)
        self.assertEqual(
            shown.stdout,
            f"# {STEM} | started 2026-01-02T10:00:00+01:00 | complete\n[00:00:00] me: hello\n",
        )

    def test_incomplete_end_reports_its_reason(self):
        body = jsonl([START, {"kind": "end", "outcome": "incomplete", "reason": "no model"}])
        src = self.data("a.jsonl", body)
        self.call(1, f'cat "{src}"\n')
        self.cli("follow", MAC_PATH)
        self.assertIn("incomplete: no model", self.cli("show", f"{STEM}.live.jsonl").stdout)

    def test_link_loss_keeps_the_old_copy_until_the_replay_catches_up(self):
        first = jsonl([START, READY, phrase("system", 0, 0, " one"), phrase("system", 1, 300, " two")])
        whole = first + jsonl([phrase("system", 2, 600, " three"), END])
        src_first = self.data("first.jsonl", first)
        src_whole = self.data("whole.jsonl", whole)
        head = jsonl([START])
        self.call(1, f'cat "{src_first}"; exit 255\n')
        self.call(
            2,
            f"printf '%s\\n' '{head.strip()}'\n"
            f'touch "$FAKE/replaying"\n'
            f'while [ ! -e "$FAKE/go" ]; do sleep 0.05; done\n'
            f'tail -n +2 "{src_whole}"\n',
        )
        follower = subprocess.Popen([sys.executable, str(SCRIPT), "follow", MAC_PATH], env=self.env, stderr=subprocess.PIPE, text=True)
        try:
            deadline = time.monotonic() + 15
            while not (self.tmp / "replaying").exists():
                self.assertLess(time.monotonic(), deadline, "the second call never started")
                time.sleep(0.05)
            self.assertEqual(self.local(), first)
            during = self.cli("show", MAC_PATH).stdout
            self.assertIn("stale since", during)
            self.assertIn("one two", during)
            (self.tmp / "go").touch()
            _, err = follower.communicate(timeout=15)
            self.assertEqual(follower.returncode, 0, err)
        finally:
            follower.kill()
            follower.wait()
        self.assertEqual(self.local(), whole)
        self.assertFalse((self.cache / "mimi-call" / f"{STEM}.live.jsonl.new").exists())
        self.assertEqual(self.status()["state"], "done")
        self.assertIn("them: one two three", self.cli("show", MAC_PATH).stdout)

    def test_idle_stops_and_says_the_recording_may_still_run(self):
        src = self.data("a.jsonl", jsonl([START, READY]))
        self.call(1, f'cat "{src}"; echo "mimi-read: idle, no end observed" >&2; exit 4\n')
        result = self.cli("follow", MAC_PATH)
        self.assertEqual(result.returncode, 4)
        self.assertEqual(self.status()["state"], "idle")
        self.assertIn("may still be running", self.cli("show", MAC_PATH).stdout)

    def test_refused_path_stops_with_the_handler_code(self):
        for code in (2, 3, 127):
            with self.subTest(code=code):
                (self.tmp / "count").unlink(missing_ok=True)
                self.call(1, f'echo "refused {code}" >&2; exit {code}\n')
                result = self.cli("follow", MAC_PATH)
                self.assertEqual(result.returncode, code)
                self.assertEqual(self.status()["state"], "error")
                self.assertIn(f"refused {code}", self.cli("show", MAC_PATH).stdout)

    def test_show_before_follow(self):
        self.assertIn("not followed", self.cli("show", MAC_PATH).stdout)

    def test_tail_keeps_the_last_turns(self):
        events = [START]
        for i in range(5):
            events.append(phrase("system", i, i * 10_000, f" t{i}"))
        events.append(END)
        src = self.data("a.jsonl", jsonl(events))
        self.call(1, f'cat "{src}"\n')
        self.cli("follow", MAC_PATH)
        out = self.cli("show", MAC_PATH, "--tail", "2").stdout.splitlines()
        self.assertEqual(out[1:], ["[00:00:30] them: t3", "[00:00:40] them: t4"])


if __name__ == "__main__":
    unittest.main()
