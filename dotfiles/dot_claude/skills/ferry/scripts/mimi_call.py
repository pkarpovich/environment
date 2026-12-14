#!/usr/bin/env python3
"""Follow a mimi call transcript on the Mac through ferry and render it as turns."""

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

SUFFIX = ".live.jsonl"
TURN_PAUSE_MS = 1500
BACKOFF_MAX = 30
LANE_NAMES = {"microphone": "me", "system": "them"}


def cache_dir():
    root = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    path = Path(root) / "mimi-call"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def stem_of(path):
    name = path.rstrip("/").rsplit("/", 1)[-1]
    if name.endswith(SUFFIX):
        return name[: -len(SUFFIX)]
    return name


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def write_status(path, state, since, detail=""):
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps({"state": state, "since": since, "detail": detail}) + "\n")
    os.replace(tmp, path)


def follow(mac_path):
    base = cache_dir()
    stem = stem_of(mac_path)
    cache = base / f"{stem}{SUFFIX}"
    fresh = base / f"{stem}{SUFFIX}.new"
    status = base / f"{stem}.status"
    proc = None

    def stop(signum, frame):
        if proc is not None and proc.poll() is None:
            proc.terminate()
        sys.exit(128 + signum)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    delay = 1
    stale_since = None
    while True:
        if stale_since is None:
            write_status(status, "following", now())
        old_size = cache.stat().st_size if cache.exists() else 0
        fd = os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        replaced = False
        with os.fdopen(fd, "wb") as out:
            proc = subprocess.Popen(
                ["ferry", "call", "mimi-read", mac_path],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            if old_size == 0:
                os.replace(fresh, cache)
                replaced = True
            for line in proc.stdout:
                out.write(line)
                out.flush()
                if not replaced and out.tell() >= old_size:
                    os.replace(fresh, cache)
                    replaced = True
                if replaced and stale_since is not None:
                    stale_since = None
                    write_status(status, "following", now())
            err = proc.stderr.read().decode(errors="replace").strip()
            code = proc.wait()
        if code in (0, 4) and not replaced:
            os.replace(fresh, cache)
            replaced = True
        if not replaced:
            fresh.unlink(missing_ok=True)
        if code == 0:
            write_status(status, "done", now())
            return 0
        if code == 4:
            write_status(status, "idle", now(), err)
            print(err, file=sys.stderr)
            return 4
        if code == 255:
            if stale_since is None:
                stale_since = now()
            write_status(status, "stale", stale_since, err)
            time.sleep(delay)
            delay = min(delay * 2, BACKOFF_MAX)
            continue
        write_status(status, "error", now(), f"exit {code}: {err}")
        print(err, file=sys.stderr)
        return code


def read_events(cache):
    events = []
    with open(cache, "rb") as f:
        for line in f:
            if not line.endswith(b"\n"):
                break
            try:
                events.append(json.loads(line))
            except ValueError:
                continue
    return events


def clock(ms):
    seconds = int(ms) // 1000
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def build_turns(events):
    units = []
    open_unit = {}
    for seq, event in enumerate(events):
        kind = event.get("kind")
        if kind == "gap":
            units.append({"gap": True, "start": event["start_ms"], "end": event["end_ms"], "seq": seq})
            open_unit.clear()
            continue
        if kind != "phrase":
            continue
        lane = event["lane"]
        text = event["text"]
        unit = open_unit.get(lane)
        if unit is not None and not text.startswith(" "):
            unit["text"] += text
            unit["end"] = max(unit["end"], event["end_ms"])
            continue
        unit = {"gap": False, "lane": lane, "start": event["start_ms"], "end": event["end_ms"], "text": text, "seq": seq}
        units.append(unit)
        open_unit[lane] = unit

    units.sort(key=lambda u: (u["start"], u["seq"]))
    turns = []
    open_turn = {}
    for unit in units:
        if unit["gap"]:
            turns.append(dict(unit))
            open_turn.clear()
            continue
        last = open_turn.get(unit["lane"])
        if last is not None and unit["start"] - last["end"] <= TURN_PAUSE_MS:
            last["text"] += unit["text"]
            last["end"] = max(last["end"], unit["end"])
            continue
        turn = dict(unit)
        turns.append(turn)
        open_turn[unit["lane"]] = turn
    return turns


def render_turn(turn):
    if turn["gap"]:
        return f"[{clock(turn['start'])}] [gap {clock(turn['start'])}-{clock(turn['end'])}, not transcribed]"
    name = LANE_NAMES.get(turn["lane"], turn["lane"])
    return f"[{clock(turn['start'])}] {name}: {turn['text'].strip()}"


def describe(events, status):
    for event in events:
        if event.get("kind") == "end":
            if event.get("outcome") == "complete":
                return "complete"
            return f"incomplete: {event.get('reason', 'no reason')}"
    if status is None:
        return "not followed: run `follow` first"
    state = status["state"]
    since = status["since"]
    if state == "following":
        return "recording in progress, the last turn may still grow"
    if state == "stale":
        return f"stale since {since}: the link to the Mac is down, follow keeps retrying, the text may be behind"
    if state == "idle":
        return f"idle since {since}: no end line for 10 min, the recording may still be running or mimi stopped"
    if state == "error":
        return f"error: {status['detail']}"
    return f"{state} since {since}"


def show(mac_path, tail):
    base = cache_dir()
    stem = stem_of(mac_path)
    cache = base / f"{stem}{SUFFIX}"
    status_path = base / f"{stem}.status"
    status = json.loads(status_path.read_text()) if status_path.exists() else None
    events = read_events(cache) if cache.exists() else []
    started = ""
    for event in events:
        if event.get("kind") == "start":
            started = f" | started {event.get('started_at', '?')}"
            break
    lines = [render_turn(turn) for turn in build_turns(events)]
    if tail is not None:
        lines = lines[-tail:] if tail > 0 else []
    print(f"# {stem}{started} | {describe(events, status)}")
    for line in lines:
        print(line)
    return 0


def main(argv):
    parser = argparse.ArgumentParser(prog="mimi_call.py", description=__doc__)
    verbs = parser.add_subparsers(dest="verb", required=True)
    follow_cmd = verbs.add_parser("follow", help="copy the transcript to the local cache until its end line")
    follow_cmd.add_argument("path", help="the .live.jsonl path on the Mac, ~/... or absolute")
    show_cmd = verbs.add_parser("show", help="render the local copy as turns")
    show_cmd.add_argument("path", help="the same path, or just the file name")
    show_cmd.add_argument("--tail", type=int, help="print only the last N turns")
    args = parser.parse_args(argv)
    if args.verb == "follow":
        return follow(args.path)
    return show(args.path, args.tail)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
