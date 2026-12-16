"""Loopback-only synthetic meeting demo. No models or external services."""

import argparse
import hmac
import json
import secrets
import tempfile
import uuid
from contextlib import contextmanager, suppress
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from .workflow import MeetingWorkflow, Scope, TaskStore

SCENARIOS = {
    "normal": "Confirm a change, write it, then replay consent without a second effect.",
    "conflict": "Another editor changes the task after consent. The worker must not overwrite it.",
    "lost_receipt": "The write commits but its reply is lost. Reconcile the receipt; do not retry.",
}
ORIGINAL = "Publish the release notes on Friday"
REVISED = "Publish the release notes on Monday"


class LostReplyStore(TaskStore):
    def apply(self, command):
        super().apply(command)
        raise TimeoutError("synthetic reply lost after commit")


class DemoSession:
    """One shared local walkthrough, with short-lived database connections."""

    def __init__(self):
        self.temp = tempfile.TemporaryDirectory(prefix="meeting-demo-")
        self.reset("normal")

    @contextmanager
    def opened(self, lost_reply=False):
        tasks = (LostReplyStore if lost_reply else TaskStore)(self.task_path)
        flow = MeetingWorkflow(tasks, self.flow_path)
        try:
            yield flow, tasks
        finally:
            flow.close()
            tasks.close()

    def reset(self, scenario):
        if scenario not in SCENARIOS:
            raise ValueError("unknown scenario")
        self.scenario = scenario
        generation = uuid.uuid4().hex
        self.task_path = Path(self.temp.name) / (generation + "-tasks.db")
        self.flow_path = Path(self.temp.name) / (generation + "-flow.db")
        self.scope = Scope("demo", "engineering-daily", "alex")
        self.proposal = None
        self.events = []
        self.replayed = False
        self.latest_ack = None
        with self.opened() as (flow, tasks):
            tasks.seed("demo", "release-notes", "alex", ORIGINAL)
            flow.start(self.scope.meeting, "demo", "engineering", ["alex", "sam"])
        self.note("Meeting input", "Alex: Move my release notes task to Monday.", "input")

    def note(self, title, text, kind="info"):
        self.events.append(dict(title=title, text=text, kind=kind))

    def snapshot(self):
        with self.opened() as (flow, tasks):
            status = flow.status(self.scope, self.proposal) if self.proposal else None
            task = tasks.read("demo", "release-notes")
            writes = tasks.db.execute(
                "SELECT COUNT(*) FROM commands WHERE json_extract(receipt, '$.state')='written'"
            ).fetchone()[0]
        state = status["state"] if status else "idle"
        return dict(
            scenario=self.scenario,
            description=SCENARIOS[self.scenario],
            state=state,
            proposal=self.proposal,
            proposed_body=REVISED if self.proposal else None,
            task=task,
            agent_writes=writes,
            latest_ack=self.latest_ack,
            events=self.events,
            controls=dict(
                propose=state == "idle",
                approve=state == "pending",
                cancel=state == "pending",
                dispatch=state == "queued",
                reconcile=state == "uncertain",
                replay=state in ("written", "conflict", "uncertain") and not self.replayed,
            ),
        )

    def action(self, action, scenario=None):
        if action == "reset":
            self.reset(scenario or "normal")
            return self.snapshot()
        allowed = self.snapshot()["controls"]
        if action not in allowed or not allowed[action]:
            raise ValueError("action is not available in the current state")
        with self.opened(lost_reply=self.scenario == "lost_receipt" and action == "dispatch") as (
            flow,
            tasks,
        ):
            if action == "propose":
                result = flow.propose(self.scope, "turn-1", "release-notes", REVISED, ttl=600)
                self.proposal = result["proposal"]
                self.note("Assistant asks", REVISED + ". Alex, do you approve?", "pending")
            elif action == "approve":
                self.latest_ack = flow.confirm(self.scope, "consent-1", self.proposal)
                self.note(
                    "Explicit consent",
                    "Alex approved this exact proposal. Accepted is true; written is still false.",
                    "queued",
                )
            elif action == "cancel":
                flow.cancel(self.scope, "cancel-1", self.proposal)
                self.note("Cancelled", "No write was queued or applied.", "cancelled")
            elif action == "dispatch":
                if self.scenario == "conflict":
                    # Simulate another editor outside the agent's command journal.
                    with tasks.db:
                        tasks.db.execute(
                            "UPDATE tasks SET body=?, version=version+1",
                            ("Publish the release notes on Tuesday",),
                        )
                    self.note(
                        "Concurrent edit",
                        "Another editor changed the task to Tuesday (version 2).",
                        "info",
                    )
                result = flow.dispatch_one()
                messages = {
                    "written": "The adapter receipt confirms the task update. One agent write.",
                    "conflict": "Version mismatch. The newer edit was preserved; no agent write.",
                    "uncertain": "Reply lost after commit. The workflow does not claim success or retry the write.",
                }
                self.note("Worker result", messages[result["state"]], result["state"])
            elif action == "reconcile":
                result = flow.reconcile(self.proposal)
                self.note(
                    "Receipt reconciliation",
                    "The existing command receipt confirms the write. No second update was attempted.",
                    result["state"],
                )
            elif action == "replay":
                self.latest_ack = flow.confirm(self.scope, "consent-1", self.proposal)
                self.replayed = True
                self.note(
                    "Consent replay",
                    "Returned the original queued acknowledgment, not a new command. Current delivery status is shown separately.",
                    "info",
                )
        return self.snapshot()

    def close(self):
        self.temp.cleanup()


class DemoServer(HTTPServer):
    def __init__(self, address=("127.0.0.1", 8766)):
        if address[0] != "127.0.0.1":
            raise ValueError("this demo only binds to IPv4 loopback")
        super().__init__(address, Handler)
        self.origin = "http://127.0.0.1:" + str(self.server_port)
        self.token = secrets.token_urlsafe(32)
        from .hub import RequestHub

        self.session = DemoSession()
        self.hub = RequestHub(DemoSession())

    def server_close(self):
        super().server_close()
        if hasattr(self, "session"):
            self.session.close()
        if hasattr(self, "hub"):
            self.hub.close()


class Handler(BaseHTTPRequestHandler):
    server_version = "MeetingDemo/1.0"

    def log_message(self, *_):
        pass

    def send(self, code, body, content_type="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        )
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.close_connection = True

    def trusted_host(self):
        return self.headers.get_all("Host") == [self.server.origin.removeprefix("http://")]

    def authorized(self):
        token = self.headers.get("X-Demo-Token", "")
        return hmac.compare_digest(token.encode("utf-8"), self.server.token.encode("ascii"))

    def do_GET(self):
        if not self.trusted_host():
            self.send(403, dict(error="untrusted host"))
            return
        if self.path in ("/api/state", "/api/hub/state"):
            if not self.authorized():
                self.send(403, dict(error="local session token required"))
            else:
                session = self.server.hub if self.path == "/api/hub/state" else self.server.session
                self.send(200, session.snapshot())
            return
        files = {
            "/": ("hub.html", "text/html; charset=utf-8"),
            "/action-lab": ("index.html", "text/html; charset=utf-8"),
            "/hub.js": ("hub.js", "text/javascript; charset=utf-8"),
            "/hub.css": ("hub.css", "text/css; charset=utf-8"),
            "/app.js": ("app.js", "text/javascript; charset=utf-8"),
            "/style.css": ("style.css", "text/css; charset=utf-8"),
        }
        if self.path not in files:
            self.send(404, dict(error="not found"))
            return
        name, content_type = files[self.path]
        body = (Path(__file__).parent / "web" / name).read_bytes()
        if name in ("index.html", "hub.html"):
            body = body.replace(b"__DEMO_TOKEN__", self.server.token.encode("ascii"))
        self.send(200, body, content_type)

    def do_POST(self):
        self.connection.settimeout(3)
        if (
            not self.trusted_host()
            or not self.authorized()
            or self.headers.get("Origin") != self.server.origin
            or self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin"
        ):
            self.send(403, dict(error="same-origin local session required"))
            return
        if self.path not in ("/api/action", "/api/hub/action"):
            self.send(404, dict(error="not found"))
            return
        lengths = self.headers.get_all("Content-Length", [])
        if (
            self.headers.get("Transfer-Encoding")
            or len(lengths) != 1
            or self.headers.get("Content-Type") != "application/json"
        ):
            self.send(400, dict(error="expected bounded JSON request"))
            return
        try:
            length = int(lengths[0])
            if not 0 < length <= 2048:
                raise ValueError("request body must be 1..2048 bytes")
            raw = self.rfile.read(length)
            if len(raw) != length:
                raise ValueError("incomplete request")
            data = json.loads(raw)
            if not isinstance(data, dict) or set(data) - {"action", "scenario"}:
                raise ValueError("expected action and optional scenario")
            if not isinstance(data.get("action"), str) or not isinstance(
                data.get("scenario", "normal"), str
            ):
                raise ValueError("action and scenario must be strings")
            session = self.server.hub if self.path == "/api/hub/action" else self.server.session
            result = session.action(data["action"], data.get("scenario"))
        except (ValueError, KeyError, TimeoutError) as exc:
            self.send(400, dict(error=str(exc)))
            return
        self.send(200, result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()
    with DemoServer(("127.0.0.1", args.port)) as server:
        print(server.origin, flush=True)
        print("Synthetic local demo. No external calls. Ctrl+C to stop.", flush=True)
        with suppress(KeyboardInterrupt):
            server.serve_forever()


if __name__ == "__main__":
    main()
