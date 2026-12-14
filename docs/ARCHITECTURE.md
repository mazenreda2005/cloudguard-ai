# Architecture

## Overview

```mermaid
flowchart LR
  U[Browser] -->|same-origin HTTPS| W[web: nginx + React build]
  W -->|/api| A[api: FastAPI]
  A --> DB[(PostgreSQL + pgvector)]
  S[scan-worker<br/>Checkov, KICS, Trivy] --> DB
  I[ai-worker<br/>redaction, RAG, LLM] --> DB
  I -->|redacted text only| L[LLM provider<br/>Bedrock, Anthropic, OpenAI-compatible]
  A -.optional.-> S3[(S3 exports)]
  subgraph internal [internal network: no internet route]
    DB
    S
  end
```

| Process | Network | Credentials it holds | Job |
|---|---|---|---|
| `web` | edge | none | Serves the dashboard, proxies `/api` |
| `api` | edge + internal | DB, optional S3 | Validation, authorization, approvals, reports |
| `scan-worker` | **internal only** | DB | Runs scanners on untrusted files |
| `ai-worker` | edge + internal | DB, LLM | Redaction, retrieval, LLM calls, evaluation |
| `db` | internal only | – | State, job queue, RAG index |

The split follows one rule: **the process that touches untrusted files with
third-party binaries has no internet access and no cloud credentials.**

## Decisions

| Decision | Why | Alternative rejected |
|---|---|---|
| PostgreSQL table as job queue (`FOR UPDATE SKIP LOCKED`) | One datastore, transactional with the state it changes | SQS + Lambda: cost and moving parts without a scale need |
| IaC file contents stored in PostgreSQL | Files are small text; originals are made immutable by a trigger; the scan worker needs no S3 access | S3 as primary store: would force network and credentials on the scan worker |
| S3 only for exported archives and reports | Matches the durable-artifact use case, stays optional | – |
| LLM returns search/replace edits, not whole files | Small reviewable diffs; each edit must match exactly once or it is rejected | Whole-file rewrite: silent unrelated changes |
| Static scanning only | `terraform init/plan` downloads and runs providers and modules chosen by the uploader | Plan-based scanning |
| Resource addresses derived by our own block index | Three scanners name resources three ways; line ranges give one answer | Trusting each tool's resource field |
| Each evaluation case is scanned alone | KICS connects resources of the same name across folders, so one case could change the result of another | One combined scan: ten times faster, but wrong |
| Retrieval = PostgreSQL full-text + local embeddings | No API cost, works offline | Bedrock Knowledge Bases: standing cost for a corpus of this size |

## Workflow

1. **Upload.** `services/ingest.py` validates names, sizes, types and encoding, then stores an immutable `original` snapshot.
2. **Scan.** A `scan` job runs all three scanners; `scanners/` normalizes results to `Finding`.
3. **Group.** Findings about the same control on the same resource become one `Issue`.
4. **Analyze.** `ai/redaction.py` removes secrets, `rag/` retrieves guidance, the provider returns a structured explanation.
5. **Propose.** The provider returns edits. `services/patching.py` applies them in memory and runs the guardrails.
6. **Approve.** A reviewer or admin approves or rejects. The approval is bound to the SHA-256 of the diff.
7. **Apply.** Approved edits create a new `working` snapshot. Earlier snapshots are never modified.
8. **Verify.** A second scan runs on the new snapshot, and the result is compared with the first.

## Patch guardrails

The strict rules run before a person sees an approve button. A blocked proposal gets one more attempt with the
stronger model. A proposal is blocked if it:

- touches a file outside the snapshot or a file it was not asked about;
- contains an edit whose `old_text` is missing or ambiguous;
- leaves a file that no longer parses;
- removes, renames or disables a resource (deleting the resource is not a fix);
- adds a provisioner, module, provider or a resource type that can run code or read outside data;
- adds a comment that hides scanner findings;
- adds a wildcard IAM action or principal, or an address range that covers the internet;
- changes a container image repository;
- writes a secret, or a placeholder of a redacted one, into the code;
- changes more than 400 lines.

## What the model receives

For an explanation or a fix: the affected file, other files from the same folder (they can hold variables), the
finding, and the retrieved guidance. The independent AI review sends all files. Secrets are replaced by placeholders
first. The model has no tools and cannot read anything else.

## How a rescan is judged

`services/compare.py` matches problems by control and resource, not by line number.

| Result | Meaning |
|---|---|
| Fixed | Reported before, not reported after, and every tool that reported it ran again |
| Unresolved | Reported in both scans |
| Regression | New, with medium severity or higher |
| Minor | New, with low severity or information only |
| Unverified | A tool failed in one of the two scans, so the result is unknown |

A fix is *verified* if its finding is fixed and the change caused no regression. This threshold was set before any
evaluation ran.

## Backend layout

```
backend/app/
  api/         HTTP routes, one module per resource
  services/    use cases: ingest, scans, patching, remediation, compare, reports, audit
  scanners/    one adapter per tool + normalization + control mapping
  iac/         block index and syntax checks for HCL and YAML
  ai/          provider interface, providers, prompts, schemas, redaction
  rag/         corpus loader, embeddings, hybrid retrieval
  evaluation/  dataset loader, runner, metrics
  storage/     local and S3 artifact stores
  worker.py    job loop (--kinds scan | ai)
```

## Mock mode

`LLM_PROVIDER=mock` uses a deterministic rule-based provider so the whole
workflow can run offline. Every analysis, proposal and evaluation it produces is
stored with `is_mock = true` and carries a visible label in the interface and in reports.
Mock evaluation figures must not be reported as results.
