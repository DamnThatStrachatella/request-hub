import json
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from meeting_agent.dashboard import DemoServer, DemoSession
from meeting_agent.hub import RequestHub, delivery_agent, review_agent


class HubTests(unittest.TestCase):
    def setUp(self):
        self.hub = RequestHub(DemoSession())
        self.addCleanup(self.hub.close)

    def test_request_reads_memory_and_collects_both_specialists_before_consent(self):
        result = self.hub.action("start")
        self.assertEqual(result["state"], "pending")
        self.assertEqual(set(result["answers"]), {"delivery", "review"})
        self.assertEqual(result["writes"], 0)
        self.assertIn(
            "Alex owns", next(e["detail"] for e in result["events"] if e["source"] == "memory")
        )
        self.assertEqual(
            [e["id"] for e in result["events"]], list(range(1, len(result["events"]) + 1))
        )

    def test_specialists_actually_overlap(self):
        barrier = threading.Barrier(2, timeout=3)

        def delivery(context):
            barrier.wait()
            return delivery_agent(context)

        def review(context):
            barrier.wait()
            return review_agent(context)

        self.hub.specialists = {"delivery": delivery, "review": review}
        self.assertEqual(self.hub.action("start")["state"], "pending")

    def test_lost_reply_is_recovered_without_second_write(self):
        self.hub.action("start")
        self.assertEqual(self.hub.action("approve")["writes"], 0)
        result = self.hub.action("dispatch")
        self.assertEqual((result["state"], result["writes"]), ("uncertain", 1))
        self.assertFalse(result["controls"]["dispatch"])
        result = self.hub.action("reconcile")
        self.assertEqual((result["state"], result["writes"]), ("written", 1))
        result = self.hub.action("replay")
        self.assertEqual((result["writes"], result["task"]["version"]), (1, 2))
        self.assertFalse(result["controls"]["replay"])

    def test_normal_and_conflict_use_real_workflow(self):
        for scenario, expected, writes in (("normal", "written", 1), ("conflict", "conflict", 0)):
            with self.subTest(scenario=scenario):
                self.hub.action("reset", scenario)
                self.hub.action("start")
                self.hub.action("approve")
                result = self.hub.action("dispatch")
                self.assertEqual((result["state"], result["writes"]), (expected, writes))
                if scenario == "conflict":
                    self.assertIn("Tuesday", result["task"]["body"])

    def test_failure_and_invalid_result_fail_closed(self):
        def failed(context):
            raise TimeoutError("fixture unavailable")

        for adapter in (
            failed,
            lambda context: {},
            lambda context: {"agent": "review", "text": "", "source": "x"},
        ):
            with self.subTest(adapter=adapter):
                self.hub.action("reset")
                self.hub.specialists["review"] = adapter
                result = self.hub.action("start")
                self.assertEqual(result["state"], "blocked")
                self.assertIsNone(result["proposal"])
                self.assertEqual(result["writes"], 0)
                self.assertFalse(result["controls"]["approve"])

    def test_cancel_and_invalid_transitions_do_not_write(self):
        for action in ("approve", "dispatch", "reconcile", "unknown"):
            with self.subTest(action=action), self.assertRaises(ValueError):
                self.hub.action(action)
        self.hub.action("start")
        result = self.hub.action("cancel")
        self.assertEqual((result["state"], result["writes"]), ("cancelled", 0))

    def test_bad_reset_preserves_state_and_specialists_are_bounded(self):
        before = self.hub.snapshot()
        with self.assertRaises(ValueError):
            self.hub.action("reset", "unknown")
        self.assertEqual(self.hub.snapshot(), before)
        session = DemoSession()
        self.addCleanup(session.close)
        with self.assertRaises(ValueError):
            RequestHub(session, {})


class HubHttpTests(unittest.TestCase):
    def setUp(self):
        self.server = DemoServer(("127.0.0.1", 0))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)

    def stop(self):
        self.server.shutdown()
        self.thread.join(timeout=3)
        self.server.server_close()

    def request(self, route, action=None, **headers):
        headers = {"X-Demo-Token": self.server.token, **headers}
        body = None
        if action:
            headers.setdefault("Origin", self.server.origin)
            headers["Content-Type"] = "application/json"
            body = json.dumps({"action": action}).encode()
        return urlopen(Request(self.server.origin + route, data=body, headers=headers), timeout=5)

    def test_hub_assets_token_and_action_lab_still_available(self):
        for route in ("/", "/hub.js", "/hub.css", "/action-lab"):
            with self.subTest(route=route), self.request(route) as response:
                self.assertEqual(response.status, 200)
                body = response.read().decode()
                if route in ("/", "/action-lab"):
                    self.assertIn(self.server.token, body)
                    self.assertNotIn("__DEMO_TOKEN__", body)

    def test_hub_route_requires_token_and_same_origin(self):
        for route, action, headers in (
            ("/api/hub/state", None, {"X-Demo-Token": "wrong"}),
            ("/api/hub/action", "start", {"Origin": "http://evil.test"}),
        ):
            with self.subTest(route=route), self.assertRaises(HTTPError) as error:
                self.request(route, action, **headers)
            self.assertEqual(error.exception.code, 403)
            error.exception.close()
        self.assertEqual(self.server.hub.snapshot()["state"], "idle")

    def test_hub_roundtrip_and_action_lab_are_isolated(self):
        for action in ("start", "approve", "dispatch", "reconcile", "replay"):
            with self.request("/api/hub/action", action) as response:
                result = json.load(response)
        self.assertEqual(result["writes"], 1)
        self.assertEqual(result["state"], "written")
        self.assertEqual(self.server.session.snapshot()["state"], "idle")
