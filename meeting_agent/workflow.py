"""Durable meeting proposals with explicit consent and an inspectable outbox."""

import hashlib
import json
import sqlite3
import time
import uuid
from dataclasses import dataclass


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def nonempty(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 4000:
        raise ValueError("a nonempty string of at most 4000 characters is required")
    return value


@dataclass(frozen=True)
class Scope:
    tenant: str
    meeting: str
    actor: str


class TaskStore:
    """Independent SQLite adapter with compare-and-swap and idempotent writes."""

    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS tasks (
                tenant TEXT, id TEXT, owner TEXT, body TEXT, version INTEGER,
                PRIMARY KEY (tenant, id));
            CREATE TABLE IF NOT EXISTS commands (
                id TEXT PRIMARY KEY, digest TEXT, receipt TEXT);
        """)

    def seed(self, tenant, task, owner, body):
        with self.db:
            self.db.execute("INSERT INTO tasks VALUES (?, ?, ?, ?, 1)", (tenant, task, owner, body))

    def read(self, tenant, task):
        row = self.db.execute(
            "SELECT * FROM tasks WHERE tenant=? AND id=?", (tenant, task)
        ).fetchone()
        if row is None:
            raise KeyError("task not found")
        return dict(row)

    def apply(self, command):
        digest = hashlib.sha256(encoded(command).encode()).hexdigest()
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            previous = self.db.execute(
                "SELECT * FROM commands WHERE id=?", (command["id"],)
            ).fetchone()
            if previous:
                if previous["digest"] != digest:
                    raise ValueError("command ID reused with a different payload")
                return json.loads(previous["receipt"])
            changed = self.db.execute(
                "UPDATE tasks SET body=?, version=version+1 "
                "WHERE tenant=? AND id=? AND owner=? AND version=?",
                (
                    command["body"],
                    command["tenant"],
                    command["task"],
                    command["actor"],
                    command["version"],
                ),
            ).rowcount
            receipt = {"state": "written" if changed else "conflict"}
            self.db.execute(
                "INSERT INTO commands VALUES (?, ?, ?)", (command["id"], digest, encoded(receipt))
            )
            return receipt

    def lookup(self, command_id):
        row = self.db.execute("SELECT receipt FROM commands WHERE id=?", (command_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def close(self):
        self.db.close()


class MeetingWorkflow:
    """Trusted caller supplies authenticated Scope; the module is not an auth server."""

    def __init__(self, task_store, path=":memory:", clock=time.time):
        self.tasks, self.clock = task_store, clock
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS meetings (
                id TEXT PRIMARY KEY, tenant TEXT, series TEXT,
                participants TEXT, ended INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS proposals (
                id TEXT PRIMARY KEY, meeting TEXT, actor TEXT, command TEXT,
                expires REAL, state TEXT);
            CREATE TABLE IF NOT EXISTS events (
                meeting TEXT, id TEXT, actor TEXT, digest TEXT, result TEXT,
                PRIMARY KEY (meeting, id));
            CREATE TABLE IF NOT EXISTS outbox (
                id TEXT PRIMARY KEY, state TEXT, receipt TEXT);
            CREATE TABLE IF NOT EXISTS memories (
                tenant TEXT, series TEXT, actor TEXT, fact TEXT,
                UNIQUE (tenant, series, actor, fact));
        """)

    def start(self, meeting, tenant, series, participants):
        if (
            not isinstance(participants, (list, tuple))
            or not participants
            or any(not isinstance(p, str) or not p.strip() for p in participants)
        ):
            raise ValueError("participants must be a nonempty list of actor IDs")
        for value in (meeting, tenant, series):
            nonempty(value)
        with self.db:
            self.db.execute(
                "INSERT INTO meetings (id, tenant, series, participants) VALUES (?, ?, ?, ?)",
                (meeting, tenant, series, encoded(sorted(set(participants)))),
            )

    def _meeting(self, scope):
        row = self.db.execute("SELECT * FROM meetings WHERE id=?", (scope.meeting,)).fetchone()
        if (
            row is None
            or row["tenant"] != scope.tenant
            or scope.actor not in json.loads(row["participants"])
        ):
            raise PermissionError("meeting scope denied")
        if row["ended"]:
            raise ValueError("meeting ended")
        return row

    def _event(self, scope, event_id, payload, action):
        nonempty(event_id)
        digest = hashlib.sha256(encoded(payload).encode()).hexdigest()
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self._meeting(scope)
            row = self.db.execute(
                "SELECT * FROM events WHERE meeting=? AND id=?", (scope.meeting, event_id)
            ).fetchone()
            if row:
                if row["actor"] != scope.actor or row["digest"] != digest:
                    raise ValueError("conflicting event replay")
                return json.loads(row["result"])
            result = action()
            self.db.execute(
                "INSERT INTO events VALUES (?, ?, ?, ?, ?)",
                (scope.meeting, event_id, scope.actor, digest, encoded(result)),
            )
            return result

    def propose(self, scope, event_id, task, body, ttl=120):
        nonempty(task)
        nonempty(body)
        if type(ttl) is not int or not 1 <= ttl <= 600:
            raise ValueError("proposal TTL must be 1..600 seconds")

        def create():
            current = self.tasks.read(scope.tenant, task)
            if current["owner"] != scope.actor:
                raise PermissionError("only the task owner can propose a change")
            self.db.execute(
                "UPDATE proposals SET state='superseded' "
                "WHERE meeting=? AND actor=? AND state='pending'",
                (scope.meeting, scope.actor),
            )
            proposal = uuid.uuid4().hex
            command = dict(
                id=proposal,
                tenant=scope.tenant,
                actor=scope.actor,
                task=task,
                body=body,
                version=current["version"],
            )
            self.db.execute(
                "INSERT INTO proposals VALUES (?, ?, ?, ?, ?, 'pending')",
                (proposal, scope.meeting, scope.actor, encoded(command), self.clock() + ttl),
            )
            return dict(proposal=proposal, state="pending", accepted=False, written=False)

        return self._event(
            scope, event_id, dict(kind="propose", task=task, body=body, ttl=ttl), create
        )

    def confirm(self, scope, event_id, proposal):
        nonempty(proposal)

        def accept():
            row = self.db.execute("SELECT * FROM proposals WHERE id=?", (proposal,)).fetchone()
            if row is None or row["meeting"] != scope.meeting or row["actor"] != scope.actor:
                raise PermissionError("proposal scope denied")
            if row["state"] != "pending" or row["expires"] <= self.clock():
                raise ValueError("proposal is no longer awaiting consent")
            command = json.loads(row["command"])
            current = self.tasks.read(scope.tenant, command["task"])
            if current["version"] != command["version"] or current["owner"] != scope.actor:
                raise ValueError("task changed; a new proposal is required")
            self.db.execute("UPDATE proposals SET state='accepted' WHERE id=?", (proposal,))
            self.db.execute("INSERT INTO outbox VALUES (?, 'queued', NULL)", (proposal,))
            return dict(proposal=proposal, state="queued", accepted=True, written=False)

        return self._event(scope, event_id, dict(kind="confirm", proposal=proposal), accept)

    def cancel(self, scope, event_id, proposal):
        def cancel_pending():
            changed = self.db.execute(
                "UPDATE proposals SET state='cancelled' WHERE id=? AND meeting=? "
                "AND actor=? AND state='pending'",
                (proposal, scope.meeting, scope.actor),
            ).rowcount
            if not changed:
                raise ValueError("proposal cannot be cancelled")
            return dict(proposal=proposal, state="cancelled", accepted=False, written=False)

        return self._event(scope, event_id, dict(kind="cancel", proposal=proposal), cancel_pending)

    def status(self, scope, proposal):
        self._meeting(scope)
        row = self.db.execute(
            "SELECT p.*, o.state AS delivery FROM proposals p "
            "LEFT JOIN outbox o ON p.id=o.id "
            "WHERE p.id=? AND p.meeting=? AND p.actor=?",
            (proposal, scope.meeting, scope.actor),
        ).fetchone()
        if row is None:
            raise PermissionError("proposal scope denied")
        state = row["delivery"] or row["state"]
        return dict(proposal=proposal, state=state, written=state == "written")

    def dispatch_one(self):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            row = self.db.execute(
                "SELECT p.command FROM outbox o JOIN proposals p ON p.id=o.id "
                "WHERE o.state='queued' ORDER BY o.rowid LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            command = json.loads(row["command"])
            self.db.execute("UPDATE outbox SET state='running' WHERE id=?", (command["id"],))
        try:
            receipt = self.tasks.apply(command)
            return self._finish(command["id"], receipt)
        except (TimeoutError, OSError):
            with self.db:
                self.db.execute("UPDATE outbox SET state='uncertain' WHERE id=?", (command["id"],))
            return dict(state="uncertain", written=False)

    def _finish(self, proposal, receipt):
        if not isinstance(receipt, dict) or receipt.get("state") not in ("written", "conflict"):
            with self.db:
                self.db.execute("UPDATE outbox SET state='uncertain' WHERE id=?", (proposal,))
            return dict(state="uncertain", written=False)
        with self.db:
            self.db.execute(
                "UPDATE outbox SET state=?, receipt=? WHERE id=?",
                (receipt["state"], encoded(receipt), proposal),
            )
        return dict(state=receipt["state"], written=receipt["state"] == "written")

    def recover(self):
        """After a worker crash, never blindly retry an in-flight write."""
        with self.db:
            return self.db.execute(
                "UPDATE outbox SET state='uncertain' WHERE state='running'"
            ).rowcount

    def reconcile(self, proposal):
        row = self.db.execute("SELECT state FROM outbox WHERE id=?", (proposal,)).fetchone()
        if row is None or row["state"] != "uncertain":
            raise ValueError("only uncertain writes can be reconciled")
        receipt = self.tasks.lookup(proposal)
        if receipt is None:
            return dict(state="uncertain", written=False)
        return self._finish(proposal, receipt)

    def remember(self, scope, fact):
        nonempty(fact)
        meeting = self._meeting(scope)
        with self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO memories VALUES (?, ?, ?, ?)",
                (scope.tenant, meeting["series"], scope.actor, fact),
            )

    def recall(self, scope):
        meeting = self._meeting(scope)
        return [
            r[0]
            for r in self.db.execute(
                "SELECT fact FROM memories WHERE tenant=? AND series=? AND actor=? ORDER BY rowid",
                (scope.tenant, meeting["series"], scope.actor),
            )
        ]

    def end(self, scope):
        self._meeting(scope)
        with self.db:
            self.db.execute("UPDATE meetings SET ended=1 WHERE id=?", (scope.meeting,))

    def close(self):
        self.db.close()
