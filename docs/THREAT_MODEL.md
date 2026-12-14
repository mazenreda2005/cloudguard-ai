# Threat model

**Assets:** uploaded IaC (may contain secrets), LLM and AWS credentials, approval integrity, the audit log.

**Trust boundaries:** browser → API; uploaded files → scanners; our data → LLM provider; LLM output → our system.

| # | Threat | Control | Where |
|---|---|---|---|
| T1 | Path traversal, symlinks or zip bombs in uploads | Name allowlist, normalized relative paths, size, count and ratio limits, symlinks rejected | `services/ingest.py` |
| T2 | Uploaded code is executed | Static scanners only; no `init`, `plan`, `apply`; module download disabled; argument lists, never a shell | `scanners/` |
| T3 | Vulnerable or tampered scanner exfiltrates data | Digest-pinned images, no internet route, no credentials in the environment, read-only root, all capabilities dropped | `Dockerfile`, `docker-compose.yml` |
| T4 | Secrets reach the LLM | Values redacted before prompt construction; a second check refuses to send if a known secret pattern remains | `ai/redaction.py` |
| T5 | Prompt injection in comments or names | File content is delimited as data; the model has no tools; output is schema-validated; patch guardrails; human approval; independent rescan | `ai/`, `services/patching.py` |
| T6 | A "fix" deletes the resource or silences the scanner | Guardrails block resource removal and suppression comments | `services/patching.py` |
| T7 | The diff changes after approval | Approval is bound to the diff hash and re-checked when applied | `services/remediation.py` |
| T8 | Unauthorized approval | Server-side roles on every route; optional four-eyes rule (`REQUIRE_FOUR_EYES`) | `api/deps.py` |
| T9 | Session theft, CSRF, password guessing | HttpOnly SameSite=Strict cookie, custom header, login throttling, scrypt | `security.py` |
| T10 | Stored XSS through file content or LLM text | React escaping, no raw HTML rendering, HTML report escapes everything, strict CSP | `frontend/`, `services/reports.py` |
| T11 | Audit log tampering | Append-only trigger and hash chain | `services/audit.py` |
| T12 | Over-privileged AWS access | Role limited to one bucket folder, two models through EU profiles, one log group; local Bedrock use gets 8-hour credentials for the models only | `infra/terraform`, `scripts/start-with-bedrock.ps1` |
| T13 | Runaway model cost | Daily token limit, output limit per call, no automatic retry of evaluations | `ai/gateway.py` |
| T14 | Vulnerable dependencies | Pinned versions and image digests; the audit result is in [TESTING.md](TESTING.md) | lock files |

## Residual risks

- Redaction is pattern-based. An unusual secret format can be missed, so do not upload files with live secrets.
- A database superuser can rewrite the audit log, including the chain. Ship logs to separate storage if that matters.
- Redaction hides values, not names. Resource names, account numbers and the structure of your files do reach the model.
- Scanner agreement is evidence, not proof. A change can satisfy every scanner and still be wrong for your system.
- Local Compose serves plain HTTP on localhost. Any other deployment needs TLS in front and `COOKIE_SECURE=true`.
