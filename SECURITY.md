# Security

Use synthetic input only. No production services or credentials are included.

The dashboard is a single shared loopback demo, not a multi-user server. It fixes the identity to a synthetic task owner, serves an explicit static-file allowlist, validates Host and POST Origin, requires a process-local token, rejects oversized/ambiguous JSON requests, and uses a restrictive Content Security Policy. It has no login or TLS and is not suitable for exposure through a public tunnel or reverse proxy. Other processes running as your local user are outside this boundary.

- Scope is a trusted caller context, not a user-supplied authorization token.
- Only the task owner can propose and approve a change in this reference workflow.
- Task updates use exact version checks and a command journal. Other adapters must preserve the same guarantees explicitly.
- An unknown result never means written; recovery and receipt reconciliation are separate operations.
- Memory is stored in plaintext and restricted to exact tenant/series/participant matches.
- Council adapters are trusted code. The public flag is not a sensitive-data detector, and a call-count ceiling is not a financial or wall-clock limit.
- Offline fixtures do not establish LLM factual accuracy, prompt-injection resistance, or production performance.
- The local check runner does not isolate files or network access. Run hostile code only in a disposable OS sandbox without private mounts or secrets.

Do not post secrets, personal data, or exploitable details in public issues. [Report a vulnerability privately](https://github.com/DamnThatStrachatella/request-hub/security/advisories/new) using GitHub private vulnerability reporting.
