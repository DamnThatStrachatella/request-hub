import http.client
import json
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from meeting_agent.dashboard import DemoServer, DemoSession


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.demo = DemoSession()
        self.addCleanup(self.demo.close)

    def queued(self, scenario="normal"):
        self.demo.action("reset", scenario)
        self.demo.action("propose")
        return self.demo.action("approve")

    def test_ack_and_write_are_separate_and_replay_is_safe(self):
        queued = self.queued()
        self.assertEqual(queued["task"]["version"], 1)
        self.assertEqual(queued["state"], "queued")
        self.assertFalse(queued["latest_ack"]["written"])
        written = self.demo.action("dispatch")
        self.assertEqual(written["state"], "written")
        replay = self.demo.action("replay")
        self.assertEqual(replay["agent_writes"], 1)
        self.assertEqual(replay["task"]["version"], 2)
        self.assertEqual(replay["latest_ack"]["state"], "queued")
        self.assertFalse(replay["controls"]["replay"])

    def test_conflict_preserves_concurrent_edit(self):
        self.queued("conflict")
        state = self.demo.action("dispatch")
        self.assertEqual(state["state"], "conflict")
        self.assertIn("Tuesday", state["task"]["body"])
        self.assertEqual(state["agent_writes"], 0)
        self.assertEqual(state["task"]["version"], 2)
        self.assertFalse(state["controls"]["dispatch"])

    def test_lost_reply_is_uncertain_until_reconciliation(self):
        self.queued("lost_receipt")
        state = self.demo.action("dispatch")
        self.assertEqual(state["state"], "uncertain")
        self.assertEqual(state["agent_writes"], 1)
        self.assertTrue(state["controls"]["reconcile"])
        self.assertFalse(state["controls"]["dispatch"])
        with self.assertRaises(ValueError):
            self.demo.action("dispatch")
        state = self.demo.action("reconcile")
        self.assertEqual(state["state"], "written")
        self.assertEqual(state["task"]["version"], 2)
        self.assertEqual(state["agent_writes"], 1)

    def test_decline_has_no_effect(self):
        self.demo.action("propose")
        state = self.demo.action("cancel")
        self.assertEqual(state["state"], "cancelled")
        self.assertEqual(state["agent_writes"], 0)
        with self.assertRaises(ValueError):
            self.demo.action("approve")

    def test_reset_starts_clean_and_invalid_scenario_does_not_change_state(self):
        self.queued()
        self.demo.action("dispatch")
        self.demo.action("reset", "conflict")
        state = self.demo.snapshot()
        self.assertEqual(state["state"], "idle")
        self.assertEqual(state["agent_writes"], 0)
        self.assertEqual(state["task"]["version"], 1)
        with self.assertRaises(ValueError):
            self.demo.action("reset", "unknown")
        self.assertEqual(self.demo.snapshot(), state)

    def test_invalid_transitions_do_not_write(self):
        for action in ("approve", "dispatch", "reconcile", "replay", "unknown"):
            with self.subTest(action=action), self.assertRaises(ValueError):
                self.demo.action(action)
        self.assertEqual(self.demo.snapshot()["task"]["version"], 1)


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.server = DemoServer(("127.0.0.1", 0))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)

    def stop(self):
        self.server.shutdown()
        self.thread.join(timeout=3)
        self.server.server_close()

    def request(self, route="/api/state", body=None, headers=None):
        all_headers = {"X-Demo-Token": self.server.token}
        if body is not None:
            all_headers.update({"Origin": self.server.origin, "Content-Type": "application/json"})
        all_headers.update(headers or {})
        return urlopen(
            Request(self.server.origin + route, data=body, headers=all_headers), timeout=5
        )

    def test_assets_and_state_have_security_headers(self):
        for route in ("/", "/app.js", "/style.css", "/api/state"):
            with self.subTest(route=route), self.request(route) as response:
                self.assertEqual(response.status, 200)
                self.assertIn("frame-ancestors 'none'", response.headers["Content-Security-Policy"])
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                self.assertIsNone(response.headers.get("Access-Control-Allow-Origin"))
                if route == "/":
                    page = response.read().decode()
                    self.assertIn(self.server.token, page)
                    self.assertNotIn("__DEMO_TOKEN__", page)

    def test_full_workflow_over_http(self):
        for action in ("propose", "approve", "dispatch", "replay"):
            with self.request("/api/action", json.dumps({"action": action}).encode()) as response:
                state = json.load(response)
        self.assertEqual(state["state"], "written")
        self.assertEqual(state["agent_writes"], 1)

    def test_missing_token_and_untrusted_host_rejected(self):
        for headers in ({"X-Demo-Token": ""}, {"Host": "evil.test"}, {"X-Demo-Token": "wrong"}):
            with self.subTest(headers=headers), self.assertRaises(HTTPError) as error:
                self.request(headers=headers)
            self.assertEqual(error.exception.code, 403)
            error.exception.close()

    def test_cross_origin_post_rejected(self):
        for headers in (
            {"Origin": "http://evil.test"},
            {"Sec-Fetch-Site": "cross-site"},
            {"X-Demo-Token": ""},
        ):
            with self.subTest(headers=headers), self.assertRaises(HTTPError) as error:
                self.request("/api/action", b'{"action":"propose"}', headers)
            self.assertEqual(error.exception.code, 403)
            error.exception.close()
        self.assertEqual(self.server.session.snapshot()["state"], "idle")

    def test_invalid_json_and_bounded_body(self):
        for body in (
            b"not json",
            b"[]",
            b'{"action":[]}',
            b'{"action":"propose","extra":1}',
            b"x" * 2049,
        ):
            with self.subTest(body=body[:40]), self.assertRaises(HTTPError) as error:
                self.request("/api/action", body)
            self.assertEqual(error.exception.code, 400)
            error.exception.close()

    def test_invalid_transition_has_structured_error(self):
        with self.assertRaises(HTTPError) as error:
            self.request("/api/action", b'{"action":"dispatch"}')
        self.assertEqual(error.exception.code, 400)
        self.assertIn("not available", json.load(error.exception)["error"])
        error.exception.close()

    def test_arbitrary_paths_and_encoded_traversal_not_served(self):
        for route in ("/SECURITY.md", "/../SECURITY.md", "/%2e%2e/SECURITY.md", "/api/state?x=1"):
            with self.subTest(route=route), self.assertRaises(HTTPError) as error:
                self.request(route)
            self.assertEqual(error.exception.code, 404)
            error.exception.close()

    def test_transfer_encoding_and_duplicate_length_rejected(self):
        for extra in (("Transfer-Encoding", "chunked"), ("Content-Length", "2")):
            conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
            try:
                conn.putrequest("POST", "/api/action")
                for name, value in (
                    ("X-Demo-Token", self.server.token),
                    ("Origin", self.server.origin),
                    ("Content-Type", "application/json"),
                    ("Content-Length", "2"),
                    extra,
                ):
                    conn.putheader(name, value)
                conn.endheaders(b"{}")
                response = conn.getresponse()
                self.assertEqual(response.status, 400)
                response.read()
            finally:
                conn.close()

    def test_no_non_loopback_bind(self):
        with self.assertRaises(ValueError):
            DemoServer(("0.0.0.0", 0))
