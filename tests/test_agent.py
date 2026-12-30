import os
import sqlite3
import unittest
from unittest.mock import patch

from app import app, lock
from scout.agent import records, run, validate
from scout.signals import domain, public_ip, related

DATA = {
    "site": {"text": "Developer tools", "url": "https://example.org"},
    "npm": {"text": "example-js", "url": "https://npmjs.com"},
}


def verdict(data):
    return validate(
        {
            "fit": "Fit",
            "confidence": 90,
            "reason": "Tools target developers",
            "question": "How is activation measured?",
            "evidence": [{"source": k, "quote": v["text"]} for k, v in data.items()],
        },
        data,
    )


class Rows:
    def __init__(self, *hosts):
        self.rows = [["Name", h] for h in hosts]

    def read(self):
        return self.rows

    def write(self, i, h, values):
        self.rows[i - 2][2:] = values


class Tests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)

    def test_duplicate_and_new(self):
        sheet = Rows("www.example.org", "EXAMPLE.ORG")
        self.assertEqual(run(sheet, self.db, lambda h: DATA, verdict)["processed"], 1)
        self.assertEqual(run(sheet, self.db)["synced"], 0)
        sheet.rows.append(["New", "other.org"])
        self.assertEqual(run(sheet, self.db, lambda h: DATA, verdict)["processed"], 1)
        self.assertEqual(len(records(self.db)), 2)

    def test_failure(self):
        sheet = Rows("bad.org", "ok.org", "invalid")
        stats = run(sheet, self.db, lambda h: DATA if h == "ok.org" else {}, verdict)
        self.assertEqual(stats["retries"], 1)
        self.assertEqual(stats["invalid"], 1)
        self.assertEqual(sheet.rows[1][2], "Done")

    def test_repair(self):
        sheet = Rows("example.org")
        with patch.object(sheet, "write", side_effect=TimeoutError):
            self.assertEqual(run(sheet, self.db, lambda h: DATA, verdict)["errors"], 1)
        self.assertEqual(run(sheet, self.db)["synced"], 1)

    def test_quota(self):
        sheet = Rows("example.org")

        def fail(data):
            raise TimeoutError()

        run(sheet, self.db, lambda h: DATA, fail)
        with patch(
            "scout.agent.time.time", return_value=records(self.db)["example.org"]["ts"] + 901
        ):
            run(sheet, self.db, lambda h: self.fail(), verdict)
        self.assertEqual(sheet.rows[0][2], "Done")

    def test_grounding(self):
        v = verdict({"site": DATA["site"]})
        self.assertEqual((v["fit"], v["confidence"]), ("Review", 45))
        v["evidence"][0]["quote"] = "invented"
        with self.assertRaises(ValueError):
            validate(v, DATA)

    def test_domains(self):
        for h in [
            "127.0.0.1",
            "http://bad.org",
            "evil.com@host.com",
            "a.com:80",
            "localhost",
            "hi.com/a",
        ]:
            with self.assertRaises(ValueError):
                domain(h)
        with patch("socket.gethostbyname", return_value="169.254.169.254"):
            with self.assertRaises(ValueError):
                public_ip("a.org")
        self.assertFalse(related("https://notexample.org", "example.org"))

    @patch.dict(os.environ, RUN_TOKEN="test")
    def test_access(self):
        c = app.test_client()
        self.assertEqual(c.get("/api/results").status_code, 401)
        self.assertEqual(c.get("/").status_code, 200)
        with lock:
            self.assertEqual(
                c.post(
                    "/api/run", headers={"Authorization": "Bearer test"}
                ).status_code,
                409,
            )


class Adapters(unittest.TestCase):
    def test_row_changed(self):
        from unittest.mock import Mock

        from scout.agent import Sheet

        sheet = Sheet.__new__(Sheet)
        sheet.url = "https://example.org/"
        sheet.api = Mock()
        sheet.api.get.return_value.json.return_value = {"values": [["other.org"]]}
        with self.assertRaises(RuntimeError):
            sheet.write(2, "example.org", ["Fit"])
        sheet.api.put.assert_not_called()
        sheet.write(2, "other.org", ["=literal"])
        self.assertEqual(
            sheet.api.put.call_args.kwargs["params"]["valueInputOption"], "RAW"
        )

    @patch.dict(os.environ, MODEL_KEY="example")
    @patch("scout.agent.requests.post")
    def test_model_adapter(self, post):
        import json

        from scout.agent import judge

        post.return_value.json.return_value = {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {**verdict(DATA), "evidence": ["site-1", "npm-1"]}
                        )
                    }
                }
            ]
        }
        self.assertEqual(judge(DATA)["fit"], "Fit")
        post.return_value.json.return_value = {
            "choices": [{"message": {"content": json.dumps({"evidence": ["site-99"]})}}]
        }
        with self.assertRaises(ValueError):
            judge(DATA)
        post.return_value.json.return_value = {
            "choices": [{"message": {"content": "not json"}}]
        }
        with self.assertRaises(ValueError):
            judge(DATA)


class Diagnostics(unittest.TestCase):
    def test_sheets_errors(self):
        from requests import HTTPError, Response

        from app import describe_failure

        r = Response()
        r.status_code = 403
        for body, expected in [
            (b"SERVICE_DISABLED", "Enable"),
            (b"private detail", "Share"),
        ]:
            r._content = body
            message = describe_failure(HTTPError(response=r))
            self.assertIn(expected, message)
            self.assertNotIn(body.decode(), message)

    def test_provider_failure_is_redacted(self):
        from requests import HTTPError, Response

        from scout.agent import model_error

        r = Response()
        r.status_code = 429
        r._content = b"private detail"
        msg = model_error(HTTPError(response=r))
        self.assertIn("429", msg)
        self.assertNotIn("private", msg)


class SchedulerTests(unittest.TestCase):
    def test_identity(self):
        from scout.scheduler import REPO, trusted

        claims = dict(
            repository_id="1516790554",
            repository_owner_id="128281817",
            repository=REPO,
            ref="refs/heads/main",
            workflow_ref=REPO + "/.github/workflows/run.yml@refs/heads/main",
            event_name="schedule",
        )
        self.assertTrue(trusted(claims))
        for key in claims:
            self.assertFalse(trusted({**claims, key: "other"}))

    @patch("app.authorized", return_value=True)
    def test_limited_access(self, verify):
        c = app.test_client()
        headers = {"Authorization": "GitHub signed"}
        self.assertEqual(c.get("/api/status", headers=headers).status_code, 200)
        self.assertEqual(c.get("/api/results", headers=headers).status_code, 401)


class Sources(unittest.TestCase):
    @patch("scout.signals.requests.get")
    def test_verified_profile(self, get):
        from scout.signals import search

        profile = {
            "login": "acme",
            "public_repos": 12,
            "blog": "https://acme.org",
            "is_verified": True,
        }
        get.return_value.json.return_value = profile
        result = search("acme.org", "github")
        self.assertIn("12 public repositories", result["text"])
        for changes in [{"is_verified": False}, {"blog": "https://wrong.org"}]:
            get.return_value.json.return_value = {**profile, **changes}
            with self.assertRaises(LookupError):
                search("acme.org", "github")

    def test_corroboration(self):
        self.assertEqual(
            verdict({"github": DATA["site"], "npm": DATA["npm"]})["fit"], "Fit"
        )
        self.assertEqual(
            verdict({"hn": DATA["site"], "npm": DATA["npm"]})["fit"], "Review"
        )

    def test_public_description(self):
        from scout.signals import HeadText

        p = HeadText()
        p.feed(
            '<title>Site</title><meta name="description" content="Example"><script>ignore</script>'
        )
        self.assertEqual(p.parts, ["Site", "Example"])

    @patch("scout.signals.search", side_effect=LookupError)
    @patch("scout.signals.metadata")
    @patch("scout.signals.homepage", side_effect=ValueError("blocked"))
    def test_block_is_respected(self, site, metadata, search):
        from scout.signals import collect

        self.assertEqual(collect("blocked.org"), {})
        metadata.assert_not_called()

    def test_timeout_reuses_evidence(self):
        from scout.agent import save

        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        records(db)
        save(
            db,
            "example.org",
            {
                "status": "Model retry",
                "ts": 1000,
                "collected": 1000,
                "checked": "then",
                "signals": DATA,
                "failure": "ReadTimeout",
                "source_version": 4,
            },
        )
        with patch("scout.agent.time.time", return_value=1121):
            stats = run(Rows("example.org"), db, lambda h: self.fail(), verdict)
        self.assertEqual(stats["processed"], 1)
        self.assertEqual(stats["retries"], 0)


class RefreshTimerTests(unittest.TestCase):
    def test_period(self):
        from scout.refresh_timer import due

        self.assertTrue(due({}, 100))
        self.assertFalse(due({"started": 100}, 699))
        self.assertTrue(due({"started": 100}, 700))

    @patch.dict(os.environ, DATABASE_URL="test")
    @patch("app.connect")
    @patch("app.Sheet")
    @patch("app.run")
    def test_timer_and_overlap(self, run_mock, sheet, connect):
        import app as service

        db = connect.return_value
        run_mock.return_value = {"processed": 0}
        with patch("app.timer.claim", return_value=False):
            lock.acquire()
            service.worker("timer")
            run_mock.assert_not_called()
        with (
            patch("app.timer.claim", return_value=True),
            patch("app.timer.latest", return_value={}),
            patch("app.timer.record") as record,
        ):
            lock.acquire()
            service.worker("timer")
            run_mock.assert_called_once_with(sheet.return_value, db)
            self.assertEqual(record.call_count, 2)
            self.assertEqual(service.state["status"], "finished")
            self.assertEqual(service.state["source"], "timer")
            with patch("app.timer.latest", return_value=service.state):
                lock.acquire()
                service.worker("timer")
                self.assertEqual(run_mock.call_count, 1)
        self.assertFalse(lock.locked())
