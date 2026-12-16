import tempfile
import unittest
from pathlib import Path

from meeting_agent.workflow import MeetingWorkflow, Scope, TaskStore


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store_path = Path(self.temp.name) / "tasks.db"
        self.journal_path = Path(self.temp.name) / "meeting.db"
        self.store = TaskStore(self.store_path)
        self.store.seed("a", "task", "alex", "Original plan")
        self.store.seed("b", "task", "alex", "Other tenant")
        self.now = 1000
        self.flow = MeetingWorkflow(self.store, self.journal_path, lambda: self.now)
        self.flow.start("m1", "a", "daily", ["alex", "sam"])
        self.scope = Scope("a", "m1", "alex")
        self.addCleanup(lambda: self.store.close())
        self.addCleanup(lambda: self.flow.close())

    def propose(self, event="proposal", body="Revised plan", **kw):
        return self.flow.propose(self.scope, event, "task", body, **kw)["proposal"]

    def accept(self):
        proposal = self.propose()
        self.flow.confirm(self.scope, "consent", proposal)
        return proposal

    def test_proposal_and_consent_do_not_write(self):
        proposal = self.propose()
        result = self.flow.confirm(self.scope, "consent", proposal)
        self.assertTrue(result["accepted"])
        self.assertFalse(result["written"])
        self.assertEqual(self.store.read("a", "task")["body"], "Original plan")
        self.assertEqual(self.flow.status(self.scope, proposal)["state"], "queued")

    def test_dispatch_writes_once_and_replay_returns_original_ack(self):
        proposal = self.accept()
        self.assertEqual(self.flow.dispatch_one(), dict(state="written", written=True))
        self.assertIsNone(self.flow.dispatch_one())
        replay = self.flow.confirm(self.scope, "consent", proposal)
        self.assertFalse(replay["written"])
        self.assertTrue(self.flow.status(self.scope, proposal)["written"])
        self.assertEqual(self.store.read("a", "task")["version"], 2)

    def test_duplicate_proposal_has_same_id(self):
        first = self.propose()
        self.assertEqual(self.propose(), first)
        self.assertEqual(self.flow.db.execute("SELECT COUNT(*) FROM proposals").fetchone()[0], 1)

    def test_reused_event_with_changed_payload_is_rejected(self):
        self.propose()
        with self.assertRaises(ValueError):
            self.propose(body="Different plan")

    def test_event_cannot_be_replayed_by_another_actor(self):
        self.propose()
        with self.assertRaises(ValueError):
            self.flow.propose(Scope("a", "m1", "sam"), "proposal", "task", "Revised plan")

    def test_other_participant_cannot_confirm_proposal(self):
        proposal = self.propose()
        with self.assertRaises(PermissionError):
            self.flow.confirm(Scope("a", "m1", "sam"), "consent", proposal)

    def test_other_tenant_and_nonparticipant_cannot_propose(self):
        for scope in (Scope("b", "m1", "alex"), Scope("a", "m1", "unknown")):
            with self.subTest(scope=scope), self.assertRaises(PermissionError):
                self.flow.propose(scope, "e", "task", "Injected change")

    def test_other_participant_cannot_inspect_proposal(self):
        proposal = self.propose()
        with self.assertRaises(PermissionError):
            self.flow.status(Scope("a", "m1", "sam"), proposal)

    def test_other_participants_task_cannot_be_changed(self):
        with self.assertRaises(PermissionError):
            self.flow.propose(Scope("a", "m1", "sam"), "e", "task", "Injected change")

    def test_proposal_cannot_be_confirmed_in_another_meeting(self):
        proposal = self.propose()
        self.flow.start("m2", "a", "daily", ["alex"])
        with self.assertRaises(PermissionError):
            self.flow.confirm(Scope("a", "m2", "alex"), "consent", proposal)

    def test_expired_consent_is_rejected_at_boundary(self):
        proposal = self.propose(ttl=1)
        self.now += 1
        with self.assertRaises(ValueError):
            self.flow.confirm(self.scope, "consent", proposal)
        self.assertIsNone(self.flow.dispatch_one())

    def test_new_proposal_supersedes_old_one(self):
        old = self.propose()
        self.propose(event="next", body="Newer plan")
        with self.assertRaises(ValueError):
            self.flow.confirm(self.scope, "consent", old)

    def test_cancelled_proposal_cannot_write(self):
        proposal = self.propose()
        self.flow.cancel(self.scope, "cancel", proposal)
        with self.assertRaises(ValueError):
            self.flow.confirm(self.scope, "consent", proposal)
        self.assertIsNone(self.flow.dispatch_one())

    def test_consent_is_bound_to_an_exact_proposal(self):
        with self.assertRaises(PermissionError):
            self.flow.confirm(self.scope, "yes-from-history", "unknown-proposal")

    def test_task_edited_before_consent_requires_new_proposal(self):
        proposal = self.propose()
        self.store.apply(
            dict(
                id="manual-edit",
                tenant="a",
                actor="alex",
                task="task",
                body="Manual change",
                version=1,
            )
        )
        with self.assertRaises(ValueError):
            self.flow.confirm(self.scope, "consent", proposal)

    def test_task_edited_after_consent_is_not_overwritten(self):
        self.accept()
        self.store.apply(
            dict(
                id="manual-edit",
                tenant="a",
                actor="alex",
                task="task",
                body="Manual change",
                version=1,
            )
        )
        self.assertEqual(self.flow.dispatch_one()["state"], "conflict")
        self.assertEqual(self.store.read("a", "task")["body"], "Manual change")

    def test_lost_receipt_is_uncertain_then_reconciled_without_second_write(self):
        proposal = self.accept()
        original = self.store.apply

        def timeout_after_commit(command):
            original(command)
            raise TimeoutError("receipt lost")

        self.store.apply = timeout_after_commit
        self.assertEqual(self.flow.dispatch_one()["state"], "uncertain")
        self.assertIsNone(self.flow.dispatch_one())
        self.assertEqual(self.flow.reconcile(proposal)["state"], "written")
        self.assertEqual(self.store.read("a", "task")["version"], 2)

    def test_timeout_without_receipt_never_claims_written(self):
        proposal = self.accept()

        def fail(command):
            raise TimeoutError("offline")

        self.store.apply = fail
        self.assertEqual(self.flow.dispatch_one()["state"], "uncertain")
        self.assertEqual(self.flow.reconcile(proposal)["state"], "uncertain")
        self.assertFalse(self.flow.status(self.scope, proposal)["written"])

    def test_worker_crash_recovers_as_uncertain_after_restart(self):
        proposal = self.accept()
        with self.flow.db:
            self.flow.db.execute("UPDATE outbox SET state='running'")
        self.flow.close()
        self.flow = MeetingWorkflow(self.store, self.journal_path, lambda: self.now)
        self.assertEqual(self.flow.recover(), 1)
        self.assertEqual(self.flow.status(self.scope, proposal)["state"], "uncertain")
        self.assertIsNone(self.flow.dispatch_one())

    def test_queued_write_survives_restart(self):
        proposal = self.accept()
        self.flow.close()
        self.flow = MeetingWorkflow(self.store, self.journal_path, lambda: self.now)
        self.assertEqual(self.flow.dispatch_one()["state"], "written")
        self.assertTrue(self.flow.status(self.scope, proposal)["written"])

    def test_memory_is_scoped_by_tenant_series_and_actor(self):
        self.flow.remember(self.scope, "Launch follows the review")
        self.flow.remember(self.scope, "Launch follows the review")
        self.assertEqual(len(self.flow.recall(self.scope)), 1)
        cases = [
            ("m2", "a", "other", "alex"),
            ("m3", "b", "daily", "alex"),
            ("m4", "a", "daily", "sam"),
        ]
        for meeting, tenant, series, actor in cases:
            self.flow.start(meeting, tenant, series, [actor])
            self.assertEqual(self.flow.recall(Scope(tenant, meeting, actor)), [])
        self.flow.start("m5", "a", "daily", ["alex"])
        self.assertEqual(len(self.flow.recall(Scope("a", "m5", "alex"))), 1)

    def test_ended_meeting_cannot_accept_new_events(self):
        proposal = self.propose()
        self.flow.end(self.scope)
        with self.assertRaises(ValueError):
            self.flow.confirm(self.scope, "consent", proposal)

    def test_new_confirmation_event_cannot_enqueue_a_second_write(self):
        proposal = self.accept()
        with self.assertRaises(ValueError):
            self.flow.confirm(self.scope, "another-consent", proposal)
        self.assertEqual(self.flow.db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0], 1)

    def test_command_payload_mismatch_rejected(self):
        command = dict(id="one", tenant="a", task="task", actor="alex", body="New", version=1)
        self.store.apply(command)
        with self.assertRaises(ValueError):
            self.store.apply(dict(command, body="Different"))

    def test_command_replay_does_not_increment_version(self):
        command = dict(id="one", tenant="a", task="task", actor="alex", body="New", version=1)
        self.assertEqual(self.store.apply(command), self.store.apply(command))
        self.assertEqual(self.store.read("a", "task")["version"], 2)
        self.assertEqual(self.store.read("b", "task")["version"], 1)

    def test_invalid_inputs_are_rejected(self):
        for ttl in (True, 0, 601, "120"):
            with self.subTest(ttl=ttl), self.assertRaises(ValueError):
                self.propose(ttl=ttl)
        for body in ("", " ", "x" * 4001):
            with self.subTest(length=len(body)), self.assertRaises(ValueError):
                self.propose(body=body)
        for participants in ("alex", [], [""]):
            with self.subTest(participants=participants), self.assertRaises(ValueError):
                self.flow.start("new", "a", "daily", participants)

    def test_malformed_adapter_receipt_is_not_success(self):
        proposal = self.accept()
        self.store.apply = lambda command: {"state": "probably_written"}
        self.assertEqual(self.flow.dispatch_one()["state"], "uncertain")
        self.assertFalse(self.flow.status(self.scope, proposal)["written"])


if __name__ == "__main__":
    unittest.main()
