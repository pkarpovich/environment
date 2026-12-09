import io
import json
import subprocess
import unittest
import urllib.error
from unittest import mock

import farm


def run_row(run_id, status="running", repo="tuclaw", branch="feat/x", **extra):
    return {"id": run_id, "repo_slug": repo, "branch": branch, "status": status, **extra}


class FakeFarm:
    """Answers each path from a list of responses, the last one repeating."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def get(self, path):
        self.calls.append(path)
        answers = self.routes[path]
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


def waiter(fake):
    clock = Clock()
    lines = []
    w = farm.Waiter(get=fake.get, sleep=clock.sleep, now=clock.now, out=lines.append, interval=20)
    return w, lines


def args(*argv):
    return farm.parse_arguments(list(argv))


class TestQueue(unittest.TestCase):
    def queue(self, answer, *extra):
        posted = []

        def post(path, body):
            posted.append((path, body))
            return answer

        w, lines = waiter(FakeFarm({}))
        status = farm.run(args("queue", "tuclaw", "docs/plans/p.md", "feat/x", *extra), w, post)
        return status, lines, posted

    def test_queued_prints_the_run_id(self):
        status, lines, posted = self.queue((201, run_row("abc", "queued")))
        self.assertEqual(status, farm.EXIT_DONE)
        self.assertEqual(lines, ["abc"])
        self.assertEqual(posted, [("/runs", {"repo": "tuclaw", "plan": "docs/plans/p.md", "branch": "feat/x"})])

    def test_mode_and_title_are_sent(self):
        _, _, posted = self.queue((201, run_row("abc", "queued")), "--mode", "review", "--title", "T")
        self.assertEqual(posted[0][1]["mode"], "review")
        self.assertEqual(posted[0][1]["title"], "T")

    def test_live_run_conflict(self):
        status, lines, _ = self.queue((409, {"error": "e", "run": run_row("live", "queued")}))
        self.assertEqual(status, farm.EXIT_CONFLICT)
        self.assertIn("live", lines[0])
        self.assertIn("status queued", lines[0])

    def test_rejected(self):
        for code in (400, 422):
            with self.subTest(code=code):
                status, lines, _ = self.queue((code, {"error": "unknown repo"}))
                self.assertEqual(status, farm.EXIT_ERROR)
                self.assertIn("unknown repo", lines[0])


class TestWait(unittest.TestCase):
    def test_follows_queued_run_to_done(self):
        fake = FakeFarm({"/runs/r": [
            run_row("r", "queued"),
            run_row("r", phase="task"),
            run_row("r", "done", pr_url="https://pr/1"),
        ]})
        w, lines = waiter(fake)
        self.assertEqual(farm.run(args("wait", "r"), w), farm.EXIT_DONE)
        self.assertIn("pr         https://pr/1", lines)
        self.assertTrue(lines[0].startswith("run r: status queued"))

    def test_canceled(self):
        w, lines = waiter(FakeFarm({"/runs/r": [run_row("r", "canceled")]}))
        self.assertEqual(farm.run(args("wait", "r"), w), farm.EXIT_CANCELED)
        self.assertTrue(any("status     canceled" in line for line in lines))

    def test_error_prints_reason_and_log_tail(self):
        log = "\n".join(f"line {i}" for i in range(50)).encode()
        fake = FakeFarm({
            "/runs/r": [run_row("r", "error", fail_reason="nonzero_exit")],
            "/runs/r/log": [log],
        })
        w, lines = waiter(fake)
        self.assertEqual(farm.run(args("wait", "r"), w), farm.EXIT_ERROR)
        self.assertTrue(any("reason nonzero_exit" in line for line in lines))
        self.assertEqual(lines[-30], "line 20")
        self.assertEqual(lines[-1], "line 49")

    def test_error_with_missing_log(self):
        fake = FakeFarm({"/runs/r": [run_row("r", "error")], "/runs/r/log": [farm.NotFound("log")]})
        w, lines = waiter(fake)
        self.assertEqual(farm.run(args("wait", "r"), w), farm.EXIT_ERROR)
        self.assertEqual(lines[-1], "log       unavailable")

    def test_still_running_at_deadline(self):
        w, lines = waiter(FakeFarm({"/runs/r": [run_row("r")]}))
        self.assertEqual(farm.run(args("wait", "r", "--deadline", "5m"), w), farm.EXIT_STILL_RUNNING)
        self.assertIn("wait for r again", lines[-1])

    def test_prints_one_line_per_change(self):
        fake = FakeFarm({"/runs/r": [
            run_row("r", phase="task"),
            run_row("r", phase="task"),
            run_row("r", phase="review"),
            run_row("r", "done", phase="review"),
        ]})
        w, lines = waiter(fake)
        farm.run(args("wait", "r"), w)
        self.assertEqual(len([line for line in lines if line.startswith("run r:")]), 3)


class TestFailures(unittest.TestCase):
    def test_transient_errors_are_retried(self):
        fake = FakeFarm({"/runs/r": [farm.TransientError("503"), farm.TransientError("503"), run_row("r", "done")]})
        w, _ = waiter(fake)
        self.assertEqual(farm.run(args("wait", "r"), w), farm.EXIT_DONE)

    def test_unreachable_past_budget_is_farm_error(self):
        w, _ = waiter(FakeFarm({"/runs/r": [farm.TransientError("connection refused")]}))
        with self.assertRaises(farm.FarmError):
            farm.run(args("wait", "r"), w)

    def test_missing_run_is_farm_error(self):
        w, _ = waiter(FakeFarm({"/runs/r": [farm.NotFound("r")]}))
        with self.assertRaises(farm.FarmError):
            farm.run(args("wait", "r"), w)

    def test_main_maps_farm_error_to_exit_3(self):
        with mock.patch("sys.argv", ["farm.py", "wait", "r"]), \
                mock.patch.object(farm.Waiter, "follow", side_effect=farm.FarmError("HTTP 401")), \
                mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            self.assertEqual(farm.main(), farm.EXIT_FARM)
        self.assertIn("HTTP 401", err.getvalue())


class TestHTTP(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(farm, "farm_header", return_value="Authorization: Bearer t")
        patcher.start()
        self.addCleanup(patcher.stop)

    def http_error(self, code, body=b""):
        return urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(body))

    def response(self, status, body):
        response = mock.MagicMock()
        response.__enter__.return_value.status = status
        response.__enter__.return_value.read.return_value = body
        return response

    def test_get_auth_refusal_is_farm_error(self):
        for code in (401, 403):
            with self.subTest(code=code), mock.patch("urllib.request.urlopen", side_effect=self.http_error(code)):
                with self.assertRaises(farm.FarmError):
                    farm.http_get("/runs/r")

    def test_get_not_found(self):
        with mock.patch("urllib.request.urlopen", side_effect=self.http_error(404)):
            with self.assertRaises(farm.NotFound):
                farm.http_get("/runs/x")

    def test_get_server_and_network_errors_are_transient(self):
        for exc in (self.http_error(502), urllib.error.URLError("refused"), TimeoutError()):
            with self.subTest(exc=exc), mock.patch("urllib.request.urlopen", side_effect=exc):
                with self.assertRaises(farm.TransientError):
                    farm.http_get("/runs/r")

    def test_get_header_reaches_the_request(self):
        with mock.patch("urllib.request.urlopen", return_value=self.response(200, b"{}")) as urlopen:
            farm.http_get("/runs/r")
        request = urlopen.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer t")
        self.assertTrue(request.full_url.endswith("/external/runs/r"))

    def test_post_created(self):
        with mock.patch("urllib.request.urlopen", return_value=self.response(201, b'{"id": "abc"}')) as urlopen:
            self.assertEqual(farm.http_post("/runs", {"repo": "x"}), (201, {"id": "abc"}))
        request = urlopen.call_args.args[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(json.loads(request.data), {"repo": "x"})
        self.assertEqual(request.get_header("Content-type"), "application/json")

    def test_post_answers_with_a_body(self):
        for code in (400, 409, 422):
            error = self.http_error(code, b'{"error": "e"}')
            with self.subTest(code=code), mock.patch("urllib.request.urlopen", side_effect=error):
                self.assertEqual(farm.http_post("/runs", {}), (code, {"error": "e"}))

    def test_post_refused_or_unreachable_is_farm_error(self):
        for exc in (self.http_error(401), self.http_error(403), self.http_error(503, b'{"error": "stash"}'),
                    urllib.error.URLError("refused")):
            with self.subTest(exc=exc), mock.patch("urllib.request.urlopen", side_effect=exc):
                with self.assertRaises(farm.FarmError):
                    farm.http_post("/runs", {})


class TestToken(unittest.TestCase):
    def completed(self, code, stdout=""):
        return subprocess.CompletedProcess([], code, stdout=stdout, stderr="")

    def test_sign_in_needed(self):
        with mock.patch("subprocess.run", return_value=self.completed(3)):
            with self.assertRaises(farm.FarmError):
                farm.farm_header()

    def test_other_failure_is_transient(self):
        with mock.patch("subprocess.run", return_value=self.completed(4)):
            with self.assertRaises(farm.TransientError):
                farm.farm_header()

    def test_header_line(self):
        with mock.patch("subprocess.run", return_value=self.completed(0, "Authorization: Bearer t\n")):
            self.assertEqual(farm.farm_header(), "Authorization: Bearer t")


class TestArguments(unittest.TestCase):
    def assert_usage(self, argv):
        with mock.patch("sys.stderr", new_callable=io.StringIO), self.assertRaises(SystemExit) as caught:
            farm.parse_arguments(argv)
        self.assertEqual(caught.exception.code, farm.EXIT_USAGE)

    def test_queue_needs_repo_plan_branch(self):
        self.assert_usage(["queue", "tuclaw", "docs/plans/p.md"])

    def test_queue_mode_is_review_only(self):
        self.assert_usage(["queue", "tuclaw", "p.md", "feat/x", "--mode", "full"])

    def test_wait_needs_a_run_id(self):
        self.assert_usage(["wait"])

    def test_bad_duration(self):
        self.assert_usage(["wait", "r", "--deadline", "soon"])

    def test_deadline(self):
        self.assertEqual(farm.parse_arguments(["wait", "r", "--deadline", "2h"]).deadline, 7200)


if __name__ == "__main__":
    unittest.main()
