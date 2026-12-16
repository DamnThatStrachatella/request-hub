"""A fixed local SQLite workload, not a production-capacity benchmark."""

import json
import tempfile
import time
from pathlib import Path

from meeting_agent.workflow import MeetingWorkflow, Scope, TaskStore


def main():
    started = time.monotonic()
    count, writes = 100, 0
    with tempfile.TemporaryDirectory(prefix="meeting-workload-") as temporary:
        root = Path(temporary)
        tasks = TaskStore(root / "tasks.db")
        workflow = MeetingWorkflow(tasks, root / "meeting.db")
        try:
            workflow.start("daily", "demo", "engineering", ["alex"])
            scope = Scope("demo", "daily", "alex")
            for i in range(count):
                task = "task-" + str(i)
                tasks.seed("demo", task, "alex", "Original")
                proposal = workflow.propose(scope, "proposal-" + str(i), task, "Updated")
                event = "consent-" + str(i)
                workflow.confirm(scope, event, proposal["proposal"])
                result = workflow.dispatch_one()
                workflow.confirm(scope, event, proposal["proposal"])
                persisted = tasks.read("demo", task)
                writes += bool(result["written"] and persisted["version"] == 2)
            empty = workflow.dispatch_one() is None
        finally:
            workflow.close()
            tasks.close()
    passed = writes == count and empty
    print(
        json.dumps(
            dict(
                scope="100 sequential local SQLite writes with consent replay",
                writes=writes,
                expected=count,
                queue_empty=empty,
                seconds=round(time.monotonic() - started, 3),
                passed=passed,
            )
        )
    )
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
