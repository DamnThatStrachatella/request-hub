# Business case and executable coverage

The historical product was a multi-agent voice assistant for a CEO and teams.
This repository extracts meeting-to-action coordination. It is not a voice
assistant that can currently join a meeting or use the historical tool catalog.

| Business requirement | Current implementation | Behavioral evidence |
| --- | --- | --- |
| Propose a task change without immediately writing it | MeetingWorkflow.propose, then confirm | test_proposal_and_consent_do_not_write |
| Bind consent to the exact participant and proposal | Actor, meeting, payload and expiry checks | test_consent_is_bound_to_an_exact_proposal; test_other_participant_cannot_confirm_proposal |
| Apply asynchronously without overwriting a newer edit | Durable outbox and TaskStore version check | test_queued_write_survives_restart; test_task_edited_after_consent_is_not_overwritten |
| Resolve a lost reply after a committed action | recover/reconcile against adapter command journal | test_lost_receipt_is_uncertain_then_reconciled_without_second_write |
| Keep meeting memory scoped | remember/recall by tenant, series and actor | test_memory_is_scoped_by_tenant_series_and_actor |
| Compare independent research and preserve partial results | Council research/review/synthesis protocol with seven-call ceiling | test_reviewer_does_not_receive_own_answer; test_two_successful_answers_do_not_claim_consensus |

## Not represented yet

Audio capture, STT/TTS, meeting connection, speaker/turn management during a
standup, interruptions and corrections, voice-versus-written response rendering,
the 51-tool configuration and live model/provider behavior are not implemented.
The council uses trusted callables and offline fixtures; the seven-call ceiling
is not a timeout, monetary budget or validated consensus mechanism.

The default Request Hub visualizes executed orchestration events: scoped context,
two parallel offline specialists, exact consent, durable dispatch and lost-reply
reconciliation. It is an interactive hub slice, not the full voice system. The
original Action Lab remains available separately. Standup interaction is outside
the current portfolio scope, not the next implementation requirement.

[Hub behavior, boundaries and reproduction](HUB-DEMO.md) ·
[Hub regressions](../tests/test_hub.py)

[Workflow](../meeting_agent/workflow.py) · [Council](../meeting_agent/council.py) ·
[Workflow regressions](../tests/test_workflow.py) · [Council regressions](../tests/test_council.py)
