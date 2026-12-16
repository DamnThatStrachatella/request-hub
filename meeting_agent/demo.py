"""Run synthetic meeting and council scenarios without network access."""

import argparse
import json
from dataclasses import asdict

from .council import Answer, Council
from .workflow import MeetingWorkflow, Scope, TaskStore


def show(event, value):
    print(json.dumps(dict(event=event, **value), ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=("meeting", "council"), default="meeting")
    args = parser.parse_args()
    if args.scenario == "council":
        run_council()
        return
    tasks = TaskStore()
    workflow = MeetingWorkflow(tasks)
    try:
        tasks.seed("demo", "launch", "alex", "Publish the release notes")
        workflow.start("daily-1", "demo", "engineering", ["alex", "sam"])
        scope = Scope("demo", "daily-1", "alex")
        show("transcript", dict(speaker="alex", text="Move release notes to tomorrow."))
        proposal = workflow.propose(
            scope, "utterance-1", "launch", "Publish release notes tomorrow"
        )
        show("proposal", proposal)
        show("assistant", dict(text="Publish release notes tomorrow. Do you approve?"))
        show("confirmation", workflow.confirm(scope, "consent-1", proposal["proposal"]))
        show("background_write", workflow.dispatch_one())
        show("replayed_confirmation", workflow.confirm(scope, "consent-1", proposal["proposal"]))
        show("current_status", workflow.status(scope, proposal["proposal"]))
        show("task", tasks.read("demo", "launch"))
    finally:
        workflow.close()
        tasks.close()


def run_council():
    def research(question):
        return Answer(
            "Separate accepted and written states; use an idempotent command journal.",
            ("fixture:action-journal",),
        )

    def review(question, reviewer_id, others):
        return list(others)

    def synthesize(question, answers, ranking):
        return Answer(
            "Accept consent, enqueue the update, then report the confirmed write.",
            ("fixture:action-journal",),
        )

    council = Council(
        dict(planner=research, reliability=research, reviewer=research), review, synthesize
    )
    result = council.run("How should meeting updates survive a timeout?", public=True)
    result["answers"] = {name: asdict(answer) for name, answer in result["answers"].items()}
    if result["synthesis"]:
        result["synthesis"] = asdict(result["synthesis"])
    show("offline_council_fixture", result)


if __name__ == "__main__":
    main()
