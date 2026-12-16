"""Inspectable offline request hub: parallel context, consent and durable execution."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from time import monotonic_ns


def delivery_agent(context):
    """Deterministic specialist fixture, not a model call."""
    return {
        "agent": "delivery",
        "text": "Move release notes to Monday; retain the owner.",
        "source": "fixture:release-plan",
    }


def review_agent(context):
    """Deterministic specialist fixture, not a model call."""
    if not context:
        raise ValueError("scoped context is required")
    return {
        "agent": "review",
        "text": "A write requires exact participant consent and a version check.",
        "source": "fixture:write-policy",
    }


class RequestHub:
    """One fixed synthetic request. Trusted adapters, not an arbitrary task executor.

    Thread count is bounded; callable duration is not. Never expose this local demo
    as a hosted service or inject untrusted adapters.
    """

    def __init__(self, session, specialists=None):
        self.session = session
        self.specialists = (
            specialists
            if specialists is not None
            else {"delivery": delivery_agent, "review": review_agent}
        )
        if set(self.specialists) != {"delivery", "review"} or not all(
            callable(fn) for fn in self.specialists.values()
        ):
            raise ValueError("delivery and review adapters are required")
        self.reset("lost_receipt")

    def emit(self, source, target, title, detail, kind="info"):
        self.events.append(
            dict(
                id=len(self.events) + 1,
                source=source,
                target=target,
                title=title,
                detail=detail,
                kind=kind,
                elapsed_ms=round((monotonic_ns() - self.started) / 1_000_000, 3),
            )
        )

    def reset(self, scenario):
        self.session.reset(scenario)
        self.state, self.events, self.answers = "idle", [], {}
        self.started = monotonic_ns()
        with self.session.opened() as (flow, _):
            flow.remember(
                self.session.scope,
                "Alex owns release notes. Do not change another participant's tasks.",
            )
        self.emit(
            "client",
            "hub",
            "Ready for a request",
            "Synthetic scope: demo / engineering / alex. No external calls.",
        )

    def snapshot(self):
        task = self.session.snapshot()
        return dict(
            state=self.state,
            scenario=self.session.scenario,
            events=list(self.events),
            answers=dict(self.answers),
            task=task["task"],
            writes=task["agent_writes"],
            proposal=task["proposal"],
            controls=dict(
                start=self.state == "idle",
                approve=self.state == "pending",
                cancel=self.state == "pending",
                dispatch=self.state == "queued",
                reconcile=self.state == "uncertain",
                replay=self.state in ("written", "conflict") and task["controls"]["replay"],
            ),
            mode="offline fixtures; actual workflow and SQLite adapter",
        )

    def action(self, action, scenario=None):
        if action == "reset":
            self.reset(scenario or "lost_receipt")
            return self.snapshot()
        if not self.snapshot()["controls"].get(action, False):
            raise ValueError("action is not available in the current hub state")
        if action == "start":
            self.emit(
                "client",
                "hub",
                "Request received",
                "Move my release notes task to Monday. Fixed synthetic input, not speech recognition.",
            )
            with self.session.opened() as (flow, _):
                context = tuple(flow.recall(self.session.scope))
            self.emit("memory", "hub", "Scoped memory read", " | ".join(context))
            for name in self.specialists:
                self.emit(
                    "hub",
                    name,
                    "Specialist dispatched",
                    "Read-only task; shared immutable scoped context. Two-worker ceiling.",
                )
            # Completion events are emitted by the coordinator in observed finish order.
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = {pool.submit(fn, context): name for name, fn in self.specialists.items()}
                for future in as_completed(futures):
                    name = futures[future]
                    try:
                        answer = future.result()
                        if (
                            not isinstance(answer, dict)
                            or set(answer) != {"agent", "text", "source"}
                            or answer["agent"] != name
                            or not all(
                                isinstance(v, str) and 0 < len(v) <= 2000 for v in answer.values()
                            )
                        ):
                            raise ValueError("invalid specialist result")
                        self.answers[name] = answer
                        self.emit(
                            name,
                            "hub",
                            "Specialist result",
                            answer["text"] + " [" + answer["source"] + "]",
                            "success",
                        )
                    except Exception:
                        # Failure is evidence, never permission to proceed with a write.
                        self.emit(
                            name,
                            "hub",
                            "Specialist unavailable",
                            "Missing or invalid evidence. No proposal or write created.",
                            "error",
                        )
            if len(self.answers) != 2:
                self.state = "blocked"
                self.emit(
                    "hub",
                    "human",
                    "Stopped for review",
                    "Both specialist results are required for this fixed demo plan.",
                    "error",
                )
            else:
                self.session.action("propose")
                self.state = "pending"
                self.emit(
                    "hub",
                    "human",
                    "Exact proposal needs consent",
                    "Publish the release notes on Monday. Bound to Alex, task version 1 and an expiry.",
                    "pending",
                )
        else:
            result = self.session.action(action)
            self.state = result["state"]
            if action == "approve":
                self.emit(
                    "human",
                    "hub",
                    "Human approved",
                    "Consent refers to this exact proposal, not general conversation history.",
                    "success",
                )
                self.emit(
                    "hub",
                    "queue",
                    "Durable command queued",
                    "Accepted does not mean written. No adapter write yet.",
                    "pending",
                )
            elif action == "cancel":
                self.emit(
                    "human", "hub", "Proposal declined", "No command queued. Zero writes.", "error"
                )
            elif action == "dispatch":
                self.emit(
                    "queue",
                    "tool",
                    "Worker dispatched",
                    "Idempotency key and expected task version sent to the SQLite adapter.",
                )
                if self.state == "uncertain":
                    self.emit(
                        "tool",
                        "journal",
                        "Write committed; reply lost",
                        "Synthetic fault after real local commit. The adapter journal contains a receipt.",
                        "error",
                    )
                    self.emit(
                        "tool",
                        "hub",
                        "Delivery uncertain",
                        "The hub does not claim success or repeat the write. Inspect the receipt next.",
                        "error",
                    )
                elif self.state == "conflict":
                    self.emit(
                        "tool",
                        "hub",
                        "Version conflict",
                        "The newer Tuesday edit was preserved. Zero agent writes.",
                        "error",
                    )
                else:
                    self.emit(
                        "tool",
                        "hub",
                        "Receipt received",
                        "The task changed once; adapter write counter = 1.",
                        "success",
                    )
            elif action == "reconcile":
                self.emit(
                    "hub",
                    "journal",
                    "Reconcile, not retry",
                    "Look up the existing command key in the adapter's receipt journal.",
                )
                self.emit(
                    "journal",
                    "hub",
                    "Existing receipt recovered",
                    "Written is now confirmed. Write counter remains 1.",
                    "success",
                )
                self.emit(
                    "hub",
                    "client",
                    "Result delivered",
                    "Confirmed task update, with evidence of a single effect.",
                    "success",
                )
            elif action == "replay":
                self.emit(
                    "human",
                    "hub",
                    "Consent replayed",
                    "Original acknowledgment returned. No new command or second write.",
                    "success",
                )
        return self.snapshot()

    def close(self):
        self.session.close()
