# Testing

All checks run in containers. On Windows, run the shell script from Git Bash.

| Command | What it checks |
|---|---|
| `bash scripts/test.sh` | Backend: linter, format, strict types, unit and integration tests on a real PostgreSQL |
| `bash scripts/test.sh --scanners` | The real Checkov, KICS and Trivy on the benchmark, without network. About 20 minutes |
| `bash scripts/test.sh --frontend` | Frontend: linter, types, component tests, production build |
| `python scripts/e2e.py` | The whole workflow over HTTP against the running stack |
| `python scripts/security_check.py` | Container isolation, network limits, sign-in throttling |

The last two need a running stack and Python 3.12 or later, and they read the sign-in from `.env`. To leave your own
data alone, use a second stack: copy `.env` to another file, change `WEB_PORT`, and run
`docker compose -p cloudguard-test --env-file <file> up -d`. Then pass `--env-file <file>` to the scripts, and
`--project cloudguard-test` to the security check.

## What the end-to-end test proves

It uploads the Online shop sample, waits for the real scanners, requests fixes, and confirms that:

- applying an unapproved fix is refused, and so is an approval for a different diff;
- approved fixes create a working copy, and the original files stay byte for byte the same;
- a new scan no longer reports the fixed problems;
- the audit log contains each step and its hash chain is intact.

It refuses to run against a paid model unless you pass `--demo`.

## Security tests

| Risk | Test |
|---|---|
| Missing authorization | `tests/integration/test_security.py` checks every route against every role |
| Malicious uploads | Path traversal, links, zip bombs, oversized and wrongly typed files |
| Secrets sent to a model | Redaction, and the second check that refuses to send |
| Prompt injection and harmful fixes | Each guardrail has a test with a harmful edit |
| Uploaded code being run | A scanner test uploads a program call and checks that it never ran |
| Audit log changes | The database refuses edits, and the chain check detects them |
| Container isolation | `scripts/security_check.py` tries the forbidden connections from inside |

## What is not tested

- **No real language model has been called.** Tests for the Bedrock, Anthropic and OpenAI-compatible providers use
  hand-written stand-in responses.
- The Terraform was validated, planned and scanned, but never applied.
- There was no external penetration test, no load test, and no test with a screen reader.

## Dependency audit, 14 December 2026

`npm audit` and `pip-audit` report nothing for the dashboard, the API and the AI worker. Checkov's separate
environment, which runs without network access or credentials, has these advisories:

| Package | Status |
|---|---|
| `asteval` | **Fixed by an override.** Checkov 3.4.14 and 3.4.15 pin a version with sandbox escapes. Checkov evaluates uploaded expressions with it, although without numpy, which the published memory attack needs. The lock file uses 1.0.10, and a scanner test proves that expressions still work |
| `orjson` | No fixed release exists. Checkov's dependency only uses it to read its own data files |
| `ecdsa` | No fixed release exists. Checkov only uses it to verify external check packages, which are not used |
