# Architecture

## Consent and execution

A proposal captures the actor, meeting, exact new task text, expected task version, and expiry. New pending proposals supersede older ones for the same participant in a meeting. Confirmation requires a new explicit event referencing the proposal ID.

Accepted proposals and queued writes are committed together in the meeting journal. The immediate acknowledgement contains accepted=true and written=false. The worker claims a command, leaves the journal transaction, and calls the task adapter with an idempotency key.

The independent task store atomically checks the owner/version, updates the task, and records the command receipt. Reusing the same key with the same payload returns that receipt; changing the payload is rejected.

## State transitions

~~~text
pending -> cancelled / superseded / accepted
accepted -> queued -> running -> written / conflict / uncertain
uncertain -> written / conflict, after a known receipt is reconciled
~~~

Expired proposals remain historical pending records but cannot be confirmed. A queued write is not cancelled merely because its meeting ends: consent has already been accepted.

A worker crash leaves running records. Explicit recovery marks them uncertain. The worker never automatically replays uncertain writes. If the adapter cannot establish a receipt, the state stays uncertain and requires operational intervention.

Confirmation replay returns its original acknowledgement. Read current status separately to learn whether the write has since completed. An acknowledgement is not a live materialized status.

## Scope and memory

Scope contains a trusted tenant, meeting, and participant identity. Every conversational operation checks meeting membership and tenant. Proposal confirmation also checks proposal ownership. Memory queries require an exact tenant/series/participant match; they do not broaden across series or participants when no fact is found.

The domain does not authenticate callers. A deployed gateway must bind Scope to verified identity and prevent clients from forging it.

## Council

Researchers return bounded answer/source objects. Reviewers receive only the other answers under rotated labels. Votes must rank each supplied label exactly once; malformed and self-invented labels are rejected. A score requires two peer votes.

A single successful researcher is reported as a single opinion, not consensus. Failure of synthesis preserves the individual answers. Synthesis may only cite source IDs present in those answers; source validation does not establish factual truth.

The call counter covers failed attempts and does not reset between runs on the same instance. There are no automatic retries or provider fallback. Adapters are trusted synchronous callables: this module does not enforce provider timeouts, cancel them, or sandbox them. A public flag is explicit caller permission, not an automated privacy classifier.

## Request Hub visualization

The default screen runs a fixed synthetic plan through RequestHub: scoped memory,
two specialist callables submitted concurrently to a two-worker pool, validated
results, then the existing proposal/consent/outbox path. Missing specialist
evidence blocks the proposal. The coordinator emits ordered event records; the
browser animates their playback after the transition completes. This is not a
live event stream or execution-latency measurement. UI replay cannot authorize
a write. The original Action Lab uses a separate session at /action-lab.

[Full demo contract and optional browser checks](HUB-DEMO.md).

## Operational limits

The local dashboard drives the same workflow through short-lived connections to two temporary SQLite files. HTTP requests are handled serially; no background loop automatically dispatches writes. The Run worker button explicitly executes one queued command, making the consent/execution boundary observable. Each scenario reset creates fresh synthetic stores; all session files are removed when the server closes.

The lost-receipt adapter commits through TaskStore before raising a synthetic timeout. Reconciliation reads the existing receipt. The conflict fixture injects a separate editor update after consent and before dispatch. The UI inspects the adapter journal as ground truth, independently of the workflow state. It does not interpret speech or generate proposals with a model.

SQLite, a single local worker, plaintext synthetic memory, and explicit recovery are deliberate scope choices. Distributed leases, auth, retention policy, model evaluation, live audio, and external-provider reconciliation need separate implementations and tests. The check runner executes trusted local commands; it is not an OS sandbox.
