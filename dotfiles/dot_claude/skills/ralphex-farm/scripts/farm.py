"""Queue a plan on ralphex-farm and follow its run to the end."""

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
EXIT_CANCELED = 2
EXIT_FARM = 3
EXIT_STILL_RUNNING = 4
EXIT_CONFLICT = 5
EXIT_USAGE = 64

FARM_URL = os.environ.get("FARM_URL", "https://ralphex-farm.pkarpovich.space")
OAUTH_TOKEN = Path.home() / "Projects/environment/scripts/oauth_token.py"
OAUTH_SIGN_IN_NEEDED = 3
LOG_TAIL_LINES = 30
REQUEST_TIMEOUT = 30
OUTCOMES = {"done": EXIT_DONE, "error": EXIT_ERROR, "canceled": EXIT_CANCELED}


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


def farm_request(path: str, body: dict | None = None) -> urllib.request.Request:
    name, _, value = farm_header().partition(":")
    headers = {name.strip(): value.strip()}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode()
    return urllib.request.Request(FARM_URL + "/external" + path, data=data, headers=headers)


def http_get(path: str) -> bytes:
    request = farm_request(path)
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


def http_post(path: str, body: dict) -> tuple[int, dict]:
    """Answers 201, 400, 409 and 422 with their JSON body. Anything else means the farm cannot take the request."""
    try:
        with urllib.request.urlopen(farm_request(path, body), timeout=REQUEST_TIMEOUT) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as err:
        if err.code in (400, 409, 422):
            return err.code, json.loads(err.read() or b"{}")
        detail = (err.read() or b"").decode("utf-8", "replace").strip()
        raise FarmError(f"the farm refused the request: HTTP {err.code} {detail}".strip()) from None
    except (urllib.error.URLError, TimeoutError, ConnectionError) as err:
        raise FarmError(f"the farm is unreachable: {getattr(err, 'reason', err)}") from None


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
            if run.get("status") in OUTCOMES:
                return OUTCOMES[run["status"]], run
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


def queue(post: Callable[[str, dict], tuple[int, dict]], args: argparse.Namespace, out: Callable[[str], None]) -> int:
    body = {"repo": args.repo, "plan": args.plan, "branch": args.branch}
    if args.mode:
        body["mode"] = args.mode
    if args.title:
        body["title"] = args.title
    code, answer = post("/runs", body)
    if code == 201:
        out(answer["id"])
        return EXIT_DONE
    if code == 409:
        live = answer.get("run") or {}
        out(f"a live run already holds {args.repo} {args.plan}: {live.get('id')}   "
            f"status {live.get('status')}   branch {live.get('branch') or '-'}")
        return EXIT_CONFLICT
    out(f"the farm rejected the request (HTTP {code}): {answer.get('error', '-')}")
    return EXIT_ERROR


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
        prog="farm.py",
        description="Queue a plan on ralphex-farm, or follow a run to its end.",
        epilog="queue exit status: 0 queued (prints the run id), 1 rejected, 3 farm unreachable or refused, "
        "5 a live run holds the plan. wait exit status: 0 done, 1 error, 2 canceled, 3 farm unreachable or refused, "
        "4 still running at the deadline. 64 wrong arguments",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    queue_cmd = commands.add_parser("queue", help="queue a plan and print the new run id")
    queue_cmd.add_argument("repo")
    queue_cmd.add_argument("plan", help="repo-relative path of the plan on the default branch")
    queue_cmd.add_argument("branch")
    queue_cmd.add_argument("--mode", choices=["review"], help="re-run only the review pipeline on an existing branch")
    queue_cmd.add_argument("--title", help="default: the plan's file name")
    wait = commands.add_parser("wait", help="follow a run to its end")
    wait.add_argument("run_id")
    wait.add_argument("--deadline", type=duration, default="12h")
    return parser.parse_args(argv)


def run(args: argparse.Namespace, waiter: Waiter, post: Callable[[str, dict], tuple[int, dict]] = http_post) -> int:
    if args.command == "queue":
        return queue(post, args, waiter.out)

    status, last = waiter.follow(args.run_id, args.deadline, waiter.now())
    for line in describe(last):
        waiter.out(line)
    if status == EXIT_STILL_RUNNING:
        waiter.out(f"still running at the deadline: wait for {args.run_id} again")
    if status == EXIT_ERROR:
        tail = waiter.log_tail(args.run_id)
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
        print(f"farm.py: {err}", file=sys.stderr)
        return EXIT_FARM


if __name__ == "__main__":
    sys.exit(main())
