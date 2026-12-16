# Request Hub / Meeting Agent Core

[Business logic and executable coverage](docs/CASE-MAP.md) — what this reference implements, where it is tested, and what remains outside its scope.

**Route the request. Coordinate the agents. Prove the action happened.**

An interactive request hub for a synthetic CEO-assistant workflow: scoped context, parallel specialists, exact human consent and durable execution. The lost-reply scenario shows why **“accepted”** and **“written”** are different states.

Python · durable proposals · explicit consent · scoped memory · transactional outbox · bounded research council

## Animated overview

**[Watch the animated overview](https://damnthatstrachatella.github.io/request-hub/hub-animation.html)** · [Download the standalone HTML](https://raw.githubusercontent.com/DamnThatStrachatella/request-hub/main/docs/hub-animation.html)

No installation or credentials are needed. The downloaded HTML also works offline, without external requests.

The animation is an illustrative system overview, not a recording or a performance benchmark. For executable routing, consent and receipt recovery, run the Python Request Hub below. Specialist answers there are offline fixtures; the coordinator, memory, consent, queue and SQLite writes actually run.

![Request Hub: routing, consent and recovered execution receipt](docs/assets/hub-recovered.png)

![Request Hub animated flow: routing, consent and recovered receipt](docs/assets/hub-flow.gif)

The GIF (2,601,167 bytes, ~2.6 MB) is encoded from actual browser playback frames of the dashboard, cropped to the map, journal, controls and adapter evidence; rendering may vary across clients. The standalone HTML animation above is interactive and also works offline.

[Interactive walkthrough and boundaries](docs/HUB-DEMO.md)

## Run

Python 3.10+. No packages, credentials, or network access are required.

Start the interactive Request Hub, then open the loopback address printed in the terminal:

~~~console
python -B -X utf8 -m meeting_agent.dashboard
~~~

The dashboard only binds to 127.0.0.1 (default port 8766). Use --port 0 to choose a free port. It is not a hosted service. Stop with Ctrl+C; the temporary demo databases are discarded.

### Follow the request

1. **Run request:** read scoped memory and dispatch two read-only specialists in parallel. Inspect the nodes or pause the event replay.
2. **Approve proposal:** your approval queues the exact change. The write count is still zero.
3. **Run worker:** the default fault commits the local write, then loses the reply. The hub reports **uncertain**, not success.
4. **Recover receipt:** reconcile the existing operation. **One write**, including after consent replay.

Switch scenarios to compare a successful receipt with a concurrent edit that the worker must preserve. Export the real event journal as JSON. No automatic human approval is scripted.

The original **Action Lab** remains at `/action-lab`, with its separate synthetic session and more detailed proposal controls.

### Try the failure boundaries in the Action Lab

| Scenario | Steps | Expected evidence |
| --- | --- | --- |
| Safe write | Create proposal → approve → run worker → replay consent | One adapter write, task version 2. Replayed consent returns the original queued acknowledgment. |
| Concurrent edit | Select scenario → create proposal → approve → run worker | The newer Tuesday edit remains. Conflict, zero agent writes. |
| Lost receipt | Select scenario → create proposal → approve → run worker → reconcile | The update committed, but delivery stays uncertain until its existing receipt is recovered. No second write. |

The task panel and write counter inspect the adapter directly. They are ground truth for the demo, not information the workflow infers from a missing response. Transcript interpretation and fault injection are scripted; all consent, outbox, version checks and reconciliation use the actual Python core.

[Proposal](docs/assets/proposal.png) · [Conflict](docs/assets/conflict.png) · [Uncertain result](docs/assets/uncertain.png) · [Recovered receipt](docs/assets/reconciled.png)

For terminal-only scenarios:

~~~console
python -B -X utf8 -m meeting_agent.demo
python -B -X utf8 -m meeting_agent.demo --scenario council
~~~

The meeting scenario proposes a task change, asks for approval, queues the write, executes it against a separate SQLite task store, and replays the confirmation without another write.

The council scenario uses clearly labeled offline fixtures to exercise research, blind peer review, and synthesis. It does not call real models or demonstrate their answer quality.

## What the code demonstrates

- **Consent bound to an exact proposal:** meeting, participant, task version, and expiry are checked. Conversation history is not treated as fresh approval.
- **Durable execution:** accepted changes enter a SQLite outbox. A separate worker writes to the task-store adapter.
- **Uncertain outcomes:** a timeout after commit does not become a success or trigger a blind retry. Reconciliation checks the adapter's command journal.
- **Conflicting edits:** compare-and-swap prevents a queued change from overwriting a newer task version.
- **Scoped memory:** facts are isolated by tenant, meeting series, and participant. There is no cross-series fallback.
- **Bounded council:** up to three researchers, peer review without the reviewer's own answer, validated source IDs, preserved partial answers, and a seven-call ceiling per Council instance.

~~~mermaid
flowchart LR
    A[Meeting turn] --> B[Scoped proposal]
    B --> C[Explicit consent]
    C --> D[Durable outbox]
    D --> E[Idempotent task adapter]
    E --> F[Written or conflict]
    E --> G[Uncertain outcome]
    G --> H[Reconcile receipt]
~~~

## Inspect the implementation

| Concern | File |
| --- | --- |
| Meeting scope, consent, outbox, memory | [workflow.py](meeting_agent/workflow.py) |
| Independent task-store adapter | [TaskStore](meeting_agent/workflow.py) |
| Research/review/synthesis protocol | [council.py](meeting_agent/council.py) |
| Runnable scenarios | [demo.py](meeting_agent/demo.py) |
| Parallel context orchestration and event journal | [hub.py](meeting_agent/hub.py) |
| Animated hub interface and local server | [web/hub.js](meeting_agent/web/hub.js), [dashboard.py](meeting_agent/dashboard.py) |
| Failure and isolation tests | [tests](tests/) |

## Verify

~~~console
python -B -X utf8 -m unittest discover -s tests -t . -v
python -B -X utf8 -m eval.mutation
python -B -X utf8 -m eval.load
~~~

The mutation check deliberately breaks participant validation, expiry, version checks, and memory scope in disposable copies. Each corresponding regression must fail on behavior, not a syntax/import error.

The release gate passes on this code: 67 unit/integration tests, all four guard mutations detected, the 100-write workload completes with one version increment per task, Ruff and the application Bandit scan pass. CI runs the same gate on Windows and Linux with Python 3.10/3.12; the exact published commit's run is in the repository's Actions history. Dashboard regressions cover consent, conflicts, lost receipts, replay, origin/token checks and bounded JSON input. The optional headless browser check (`tools/check_hub_ui.cjs`) was exercised during the original author's local verification; it is not part of CI and was not independently re-run for this release.

The workload executes 100 sequential local writes and replays their confirmations. It is not a production-capacity benchmark.

For the shared local/CI pipeline:

~~~console
python -m pip install ruff==0.17.7 bandit==1.9.4
python tools/release_gate.py --project . --config release-checks.json --output .security/my-run --allow-local-execution
~~~

Use a new report directory for each run. CI runs on Windows/Linux with Python 3.10/3.12. [Architecture and failure handling](docs/ARCHITECTURE.md).

## Scope

This repository implements the orchestration core, not a voice client. Transcripts are synthetic inputs; live speech recognition, synthesis, meeting-platform connections, calendar/chat integrations, and model APIs are not included.

The caller must supply a trusted identity context. This is not an authentication service or a public API. The SQLite adapter models a real persistent write boundary locally, not exactly-once delivery to an arbitrary external provider. [Security boundaries](SECURITY.md).

## License

No license is granted to this code or its assets. All rights reserved. Contact the repository owner privately for any reuse request.
