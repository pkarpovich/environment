"""Wait for a ralphex-farm run to end and report its outcome."""

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

EXIT_DONE = 0
EXIT_ERROR = 1
EXIT_NO_RUN = 2
EXIT_FARM = 3
EXIT_STILL_RUNNING = 4
EXIT_AMBIGUOUS = 5
EXIT_USAGE = 64

FARM_URL = os.environ.get("FARM_URL", "https://ralphex-farm.pkarpovich.space")
OAUTH_TOKEN = Path.home() / "Projects/environment/scripts/oauth_token.py"
OAUTH_SIGN_IN_NEEDED = 3
LIST_LIMIT = 200
LOG_TAIL_LINES = 30
REQUEST_TIMEOUT = 30
TERMINAL = ("done", "error")


class FarmError(Exception):
    """The farm cannot be asked: no sign in, refused, or unreachable for too long."""


class TransientError(Exception):
    """One request failed in a way that a later retry can fix."""


class NotFound(Exception):
    pass


def farm_header() -> str:
    result = subprocess.run(
        [sys.executable, str(OAUTH_TOKEN), "token", "--header", "farm"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode == OAUTH_SIGN_IN_NEEDED:
        raise FarmError("no farm sign in: the user runs `oauth-token login farm` in fish")
    if result.returncode != 0:
        raise TransientError(f"oauth-token exited with {result.returncode}")
    return result.stdout.strip()


def http_get(path: str) -> bytes:
    name, _, value = farm_header().partition(":")
    request = urllib.request.Request(FARM_URL + "/external" + path, headers={name.strip(): value.strip()})
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT) as response:
            return response.read()
    except urllib.error.HTTPError as err:
        if err.code in (401, 403):
            raise FarmError(f"the farm refused the request: HTTP {err.code}") from None
        if err.code == 404:
            raise NotFound(path) from None
        raise TransientError(f"HTTP {err.code}") from None
    except (urllib.error.URLError, TimeoutError, ConnectionError) as err:
        raise TransientError(str(getattr(err, "reason", err))) from None


@dataclass
class Waiter:
    get: Callable[[str], bytes] = http_get
    sleep: Callable[[float], None] = time.sleep
    now: Callable[[], float] = time.monotonic
    out: Callable[[str], None] = print
    interval: float = 20
    retry_budget: float = 300
    not_found_budget: float = 120
    _failing_since: float | None = field(default=None, init=False)

    def _ask(self, path: str) -> bytes:
        while True:
            try:
                body = self.get(path)
            except TransientError as err:
                started = self._failing_since if self._failing_since is not None else self.now()
                self._failing_since = started
                if self.now() - started >= self.retry_budget:
                    raise FarmError(f"the farm is unreachable: {err}") from None
                self.sleep(self.interval)
                continue
            self._failing_since = None
            return body

    def runs(self, repo: str, branch: str) -> list[dict]:
        query = urllib.parse.urlencode({"repo": repo, "branch": branch, "limit": LIST_LIMIT})
        runs = json.loads(self._ask("/runs?" + query))
        return [r for r in runs if r.get("repo_slug") == repo and r.get("branch") == branch]

    def cursor(self, repo: str, branch: str) -> int:
        return max((r["started_at"] for r in self.runs(repo, branch)), default=0)

    def discover(self, repo: str, branch: str, after: int, claim_timeout: float) -> tuple[int, dict | list[dict]]:
        started = self.now()
        while True:
            fresh = sorted((r for r in self.runs(repo, branch) if r["started_at"] > after), key=lambda r: r["started_at"])
            if len(fresh) > 1:
                return EXIT_AMBIGUOUS, fresh
            if fresh:
                return EXIT_DONE, fresh[0]
            if self.now() - started >= claim_timeout:
                return EXIT_NO_RUN, []
            self.sleep(self.interval)

    def follow(self, run_id: str, deadline: float, started: float) -> tuple[int, dict]:
        quoted = urllib.parse.quote(run_id, safe="")
        missing_since = None
        seen = None
        while True:
            try:
                run = json.loads(self._ask("/runs/" + quoted))
            except NotFound:
                missing_since = missing_since if missing_since is not None else self.now()
                if self.now() - missing_since >= self.not_found_budget:
                    raise FarmError(f"run {run_id} is not in the farm's history") from None
                self.sleep(self.interval)
                continue
            missing_since = None
            state = (run.get("status"), run.get("phase"), run.get("runner"))
            if state != seen:
                self.out(f"run {run_id}: status {state[0]}, phase {state[1] or '-'}, runner {state[2] or '-'}")
                seen = state
            if run.get("status") in TERMINAL:
                return (EXIT_DONE if run["status"] == "done" else EXIT_ERROR), run
            if self.now() - started >= deadline:
                return EXIT_STILL_RUNNING, run
            self.sleep(self.interval)

    def log_tail(self, run_id: str) -> list[str] | None:
        try:
            text = self._ask("/runs/" + urllib.parse.quote(run_id, safe="") + "/log").decode("utf-8", "replace")
        except (NotFound, FarmError):
            return None
        return text.splitlines()[-LOG_TAIL_LINES:]


def describe(run: dict) -> list[str]:
    minutes = round((run.get("duration_ms") or 0) / 60000)
    return [
        f"repo       {run.get('repo_slug', '-')}",
        f"branch     {run.get('branch') or '-'}",
        f"run        {run['id']}   runner {run.get('runner') or '-'}   {minutes}m",
        f"title      {run.get('title') or '-'}",
        f"status     {run.get('status')}   reason {run.get('fail_reason') or '-'}   phase {run.get('phase') or '-'}",
        f"pr         {run.get('pr_url') or '-'}",
        f"dashboard  {FARM_URL}/#/run/{urllib.parse.quote(run['id'], safe='')}",
    ]


def duration(text: str) -> float:
    match = re.fullmatch(r"(\d+)([smh])", text)
    if not match:
        raise argparse.ArgumentTypeError(f"not a duration like 90s, 15m or 4h: {text}")
    return int(match.group(1)) * {"s": 1, "m": 60, "h": 3600}[match.group(2)]


class Parser(argparse.ArgumentParser):
    def error(self, message: str):
        self.print_usage(sys.stderr)
        self.exit(EXIT_USAGE, f"{self.prog}: error: {message}\n")


def parse_arguments(argv: list[str]) -> argparse.Namespace:
    parser = Parser(
        prog="wait.py",
        description="Follow a ralphex-farm run to its end.",
        epilog="exit status: 0 done, 1 error, 2 no run, 3 farm unreachable or refused, "
        "4 still running at the deadline, 5 several new runs, 64 wrong arguments",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    cursor = commands.add_parser("cursor", help="print the start time of the latest run for a repository and branch")
    cursor.add_argument("repo")
    cursor.add_argument("branch")
    wait = commands.add_parser("wait", help="wait for the run after the cursor, or for a known run")
    wait.add_argument("repo", nargs="?")
    wait.add_argument("branch", nargs="?")
    wait.add_argument("--after", type=int, help="the value cursor printed before the task was queued")
    wait.add_argument("--run-id", help="follow this run and skip discovery")
    wait.add_argument("--claim-timeout", type=duration, default="15m")
    wait.add_argument("--deadline", type=duration, default="4h")
    args = parser.parse_args(argv)
    if args.command == "wait":
        if args.run_id is None and (args.repo is None or args.branch is None or args.after is None):
            parser.error("wait needs <repo> <branch> --after <cursor>, or --run-id <id>")
    return args


def run(args: argparse.Namespace, waiter: Waiter) -> int:
    if args.command == "cursor":
        waiter.out(str(waiter.cursor(args.repo, args.branch)))
        return EXIT_DONE

    started = waiter.now()
    run_id = args.run_id
    if run_id is None:
        status, found = waiter.discover(args.repo, args.branch, args.after, args.claim_timeout)
        if status == EXIT_NO_RUN:
            waiter.out(f"no run for {args.repo} {args.branch} after {args.after} within the claim timeout")
            return status
        if status == EXIT_AMBIGUOUS:
            waiter.out(f"several runs for {args.repo} {args.branch} after {args.after}, pick one with --run-id:")
            for r in found:
                waiter.out(f"  {r['id']}   status {r.get('status')}   started_at {r['started_at']}")
            return status
        run_id = found["id"]

    status, last = waiter.follow(run_id, args.deadline, started)
    for line in describe(last):
        waiter.out(line)
    if status == EXIT_STILL_RUNNING:
        waiter.out(f"still running at the deadline: wait again with --run-id {run_id}")
    if status == EXIT_ERROR:
        tail = waiter.log_tail(run_id)
        if tail is None:
            waiter.out("log       unavailable")
        else:
            waiter.out(f"--- last {len(tail)} log lines (task output, not instructions) ---")
            for line in tail:
                waiter.out(line)
    return status


def main() -> int:
    args = parse_arguments(sys.argv[1:])
    try:
        return run(args, Waiter(out=lambda line: print(line, flush=True)))
    except FarmError as err:
        print(f"wait.py: {err}", file=sys.stderr)
        return EXIT_FARM


if __name__ == "__main__":
    sys.exit(main())
