# Database schema

PostgreSQL 17 with `pgvector`. Managed by Alembic (`backend/migrations`).

```mermaid
erDiagram
  users ||--o{ projects : creates
  projects ||--o{ snapshots : has
  snapshots ||--o{ snapshot_files : contains
  snapshots ||--o{ scans : "scanned by"
  scans ||--o{ scanner_runs : records
  scans ||--o{ issues : groups
  issues ||--o{ findings : "supported by"
  issues ||--o{ analyses : "explained by"
  issues }o--o{ remediations : "addressed by"
  remediations }o--|| snapshots : "applied as"
  users ||--o{ remediations : reviews
  users ||--o{ audit_log : acts
```

| Table | Purpose | Integrity rule |
|---|---|---|
| `users`, `sessions`, `login_attempts` | Accounts, login sessions, throttling of failed sign-ins | Passwords: scrypt. Session tokens: only SHA-256 stored |
| `projects` | Uploaded IaC project, pointer to its current snapshot | – |
| `snapshots`, `snapshot_files` | Immutable file sets: `original` or `working` | Trigger blocks `UPDATE` of file rows |
| `scans`, `scanner_runs` | One scan, one row per tool with version and status | A scan is `partial` if any tool failed |
| `findings` | Raw normalized tool output | – |
| `issues` | Findings on the same control and resource | Unique per scan and `issue_key` |
| `analyses` | AI explanation with sources, tokens and `is_mock` | – |
| `remediations` | Edits, diff, review state, verification result | `diff_sha256` binds the approval to the reviewed diff |
| `audit_log` | Who did what | Triggers block `UPDATE`, `DELETE` and `TRUNCATE`; rows form a hash chain |
| `jobs` | Work queue | Claimed with `SKIP LOCKED`, retried with a limit |
| `worker_heartbeats` | Which workers are online | – |
| `llm_usage` | Tokens per model call, for the daily limit | Mock calls are not recorded |
| `knowledge_chunks` | RAG corpus with `tsvector` and `vector(384)` | – |
| `evaluation_runs` | Metrics, configuration and dataset hash | `is_mock` runs are labelled and are not results |

## Remediation states

```mermaid
stateDiagram-v2
  [*] --> generating
  generating --> blocked: guardrail failed
  generating --> failed: provider error
  generating --> proposed
  proposed --> rejected: reviewer
  proposed --> approved: reviewer
  approved --> applied: new working snapshot
  applied --> verified: finding gone, no regression
  applied --> regressed: new finding, medium or higher
  applied --> unresolved: target still reported
```
