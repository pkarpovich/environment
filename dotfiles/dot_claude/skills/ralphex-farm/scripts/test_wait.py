import io
import json
import subprocess
import unittest
import urllib.error
from unittest import mock

import wait


def run_row(run_id, started_at, status="running", repo="tuclaw", branch="feat/x", **extra):
    return {"id": run_id, "repo_slug": repo, "branch": branch, "started_at": started_at, "status": status, **extra}


class FakeFarm:
    """Answers each path from a list of responses, the last one repeating."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def get(self, path):
        self.calls.append(path)
        key = path.split("?")[0]
        answers = self.routes[key]
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, bytes):
            return answer
        return json.dumps(answer).encode()


class Clock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


def waiter(farm):
    clock = Clock()
    lines = []
    w = wait.Waiter(get=farm.get, sleep=clock.sleep, now=clock.now, out=lines.append, interval=20)
    return w, lines


def args(*argv):
    return wait.parse_arguments(list(argv))


class TestCursor(unittest.TestCase):
    def test_latest_matching_run(self):
        farm = FakeFarm({"/runs": [[
            run_row("a", 300, repo="other"),
            run_row("b", 200),
            run_row("c", 100),
            run_row("d", 400, branch="feat/y"),
        ]]})
        w, lines = waiter(farm)
        self.assertEqual(wait.run(args("cursor", "tuclaw", "feat/x"), w), wait.EXIT_DONE)
        self.assertEqual(lines, ["200"])
        self.assertIn("repo=tuclaw", farm.calls[0])
        self.assertIn("branch=feat%2Fx", farm.calls[0])

    def test_no_runs_is_zero(self):
        w, lines = waiter(FakeFarm({"/runs": [[]]}))
        wait.run(args("cursor", "tuclaw", "feat/x"), w)
        self.assertEqual(lines, ["0"])


class TestWait(unittest.TestCase):
    def test_follows_new_run_to_done(self):
        farm = FakeFarm({
            "/runs": [[run_row("old", 100, "error")], [run_row("old", 100, "error"), run_row("new", 200)]],
            "/runs/new": [run_row("new", 200, phase="task"), run_row("new", 200, "done", pr_url="https://pr/1")],
        })
        w, lines = waiter(farm)
        status = wait.run(args("wait", "tuclaw", "feat/x", "--after", "100"), w)
        self.assertEqual(status, wait.EXIT_DONE)
        self.assertIn("pr         https://pr/1", lines)
        self.assertNotIn("/runs/old", farm.calls)

    def test_error_prints_reason_and_log_tail(self):
        log = "\n".join(f"line {i}" for i in range(50)).encode()
        farm = FakeFarm({
            "/runs": [[run_row("r", 200)]],
            "/runs/r": [run_row("r", 200, "error", fail_reason="nonzero_exit")],
            "/runs/r/log": [log],
        })
        w, lines = waiter(farm)
        self.assertEqual(wait.run(args("wait", "tuclaw", "feat/x", "--after", "0"), w), wait.EXIT_ERROR)
        self.assertTrue(any("reason nonzero_exit" in line for line in lines))
        self.assertEqual(lines[-30], "line 20")
        self.assertEqual(lines[-1], "line 49")

    def test_error_with_missing_log(self):
        farm = FakeFarm({
            "/runs": [[run_row("r", 200)]],
            "/runs/r": [run_row("r", 200, "error")],
            "/runs/r/log": [wait.NotFound("log")],
        })
        w, lines = waiter(farm)
        self.assertEqual(wait.run(args("wait", "tuclaw", "feat/x", "--after", "0"), w), wait.EXIT_ERROR)
        self.assertEqual(lines[-1], "log       unavailable")

    def test_no_run_before_claim_timeout(self):
        farm = FakeFarm({"/runs": [[run_row("old", 100, "done")]]})
        w, lines = waiter(farm)
        status = wait.run(args("wait", "tuclaw", "feat/x", "--after", "100", "--claim-timeout", "2m"), w)
        self.assertEqual(status, wait.EXIT_NO_RUN)
        self.assertIn("no run", lines[-1])

    def test_several_new_runs_are_ambiguous(self):
        farm = FakeFarm({"/runs": [[run_row("b", 300), run_row("a", 200), run_row("old", 100)]]})
        w, lines = waiter(farm)
        self.assertEqual(wait.run(args("wait", "tuclaw", "feat/x", "--after", "100"), w), wait.EXIT_AMBIGUOUS)
        self.assertIn("--run-id", lines[0])
        self.assertTrue(lines[1].strip().startswith("a "))
        self.assertTrue(lines[2].strip().startswith("b "))

    def test_still_running_at_deadline(self):
        farm = FakeFarm({"/runs/r": [run_row("r", 200)]})
        w, lines = waiter(farm)
        status = wait.run(args("wait", "--run-id", "r", "--deadline", "5m"), w)
        self.assertEqual(status, wait.EXIT_STILL_RUNNING)
        self.assertIn("--run-id r", lines[-1])

    def test_prints_one_line_per_change(self):
        farm = FakeFarm({"/runs/r": [
            run_row("r", 1, phase="task"),
            run_row("r", 1, phase="task"),
            run_row("r", 1, phase="review"),
            run_row("r", 1, "done", phase="review"),
        ]})
        w, lines = waiter(farm)
        wait.run(args("wait", "--run-id", "r"), w)
        changes = [line for line in lines if line.startswith("run r:")]
        self.assertEqual(len(changes), 3)


class TestFailures(unittest.TestCase):
    def test_transient_errors_are_retried(self):
        farm = FakeFarm({"/runs/r": [wait.TransientError("503"), wait.TransientError("503"), run_row("r", 1, "done")]})
        w, _ = waiter(farm)
        self.assertEqual(wait.run(args("wait", "--run-id", "r"), w), wait.EXIT_DONE)

    def test_unreachable_past_budget_is_farm_error(self):
        w, _ = waiter(FakeFarm({"/runs/r": [wait.TransientError("connection refused")]}))
        with self.assertRaises(wait.FarmError):
            wait.run(args("wait", "--run-id", "r"), w)

    def test_pinned_run_missing_is_farm_error(self):
        w, _ = waiter(FakeFarm({"/runs/r": [wait.NotFound("r")]}))
        with self.assertRaises(wait.FarmError):
            wait.run(args("wait", "--run-id", "r"), w)

    def test_main_maps_farm_error_to_exit_3(self):
        with mock.patch("sys.argv", ["wait.py", "cursor", "tuclaw", "feat/x"]), \
                mock.patch.object(wait.Waiter, "cursor", side_effect=wait.FarmError("HTTP 401")), \
                mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            self.assertEqual(wait.main(), wait.EXIT_FARM)
        self.assertIn("HTTP 401", err.getvalue())


class TestHTTP(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(wait, "farm_header", return_value="Authorization: Bearer t")
        patcher.start()
        self.addCleanup(patcher.stop)

    def http_error(self, code):
        return urllib.error.HTTPError("u", code, "x", {}, io.BytesIO())

    def test_auth_refusal_is_farm_error(self):
        for code in (401, 403):
            with self.subTest(code=code), mock.patch("urllib.request.urlopen", side_effect=self.http_error(code)):
                with self.assertRaises(wait.FarmError):
                    wait.http_get("/runs")

    def test_not_found(self):
        with mock.patch("urllib.request.urlopen", side_effect=self.http_error(404)):
            with self.assertRaises(wait.NotFound):
                wait.http_get("/runs/x")

    def test_server_and_network_errors_are_transient(self):
        for exc in (self.http_error(502), urllib.error.URLError("refused"), TimeoutError()):
            with self.subTest(exc=exc), mock.patch("urllib.request.urlopen", side_effect=exc):
                with self.assertRaises(wait.TransientError):
                    wait.http_get("/runs")

    def test_header_reaches_the_request(self):
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = b"[]"
        with mock.patch("urllib.request.urlopen", return_value=response) as urlopen:
            wait.http_get("/runs")
        request = urlopen.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer t")
        self.assertTrue(request.full_url.endswith("/external/runs"))


class TestToken(unittest.TestCase):
    def completed(self, code, stdout=""):
        return subprocess.CompletedProcess([], code, stdout=stdout, stderr="")

    def test_sign_in_needed(self):
        with mock.patch("subprocess.run", return_value=self.completed(3)):
            with self.assertRaises(wait.FarmError):
                wait.farm_header()

    def test_other_failure_is_transient(self):
        with mock.patch("subprocess.run", return_value=self.completed(4)):
            with self.assertRaises(wait.TransientError):
                wait.farm_header()

    def test_header_line(self):
        with mock.patch("subprocess.run", return_value=self.completed(0, "Authorization: Bearer t\n")):
            self.assertEqual(wait.farm_header(), "Authorization: Bearer t")


class TestArguments(unittest.TestCase):
    def test_wait_needs_cursor_or_run_id(self):
        for argv in (["wait", "tuclaw", "feat/x"], ["wait"]):
            with self.subTest(argv=argv), mock.patch("sys.stderr", new_callable=io.StringIO):
                with self.assertRaises(SystemExit) as caught:
                    wait.parse_arguments(argv)
                self.assertEqual(caught.exception.code, wait.EXIT_USAGE)

    def test_bad_duration(self):
        with mock.patch("sys.stderr", new_callable=io.StringIO), self.assertRaises(SystemExit) as caught:
            wait.parse_arguments(["wait", "--run-id", "r", "--deadline", "soon"])
        self.assertEqual(caught.exception.code, wait.EXIT_USAGE)

    def test_durations(self):
        parsed = wait.parse_arguments(["wait", "--run-id", "r", "--claim-timeout", "90s", "--deadline", "2h"])
        self.assertEqual((parsed.claim_timeout, parsed.deadline), (90, 7200))


if __name__ == "__main__":
    unittest.main()
