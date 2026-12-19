# CloudGuard AI

Finds security problems in Terraform and Kubernetes files, explains them with a language model, proposes fixes, and
proves with a second scan whether an approved fix worked.

```
upload → validate → scan → explain → propose → safety checks → human approval → working copy → scan again → compare
```

- **Three scanners, one list.** Checkov, KICS and Trivy results for the same problem are merged.
- **The model proposes, it never decides.** Strict checks block harmful edits, a person approves the exact diff, and
  the scanners verify the result.
- **Your files are never executed and your upload is never changed.** CloudGuard does not run Terraform and does not
  touch your cloud.
- **Measured, not claimed.** A labelled benchmark gives precision, recall, F1, false positive rate, verified repair rate
  and security regression rate.

## Status

| Part | State |
|---|---|
| Upload, scanning, approval, verification, dashboard, reports, audit log | Working and tested with the real scanners |
| Language model | **Not yet tested with a real model.** Mock mode, with fixed rules, drives the tests and is always labelled |
| Amazon Bedrock, Anthropic and OpenAI-compatible providers | Written and tested with stand-in responses only |
| AWS infrastructure | Deployed in `eu-north-1` on 19 December 2026 and tested end to end: private subnets in two zones, NAT gateway, internal load balancer, Auto Scaling group (scale-out and scale-in observed), RDS PostgreSQL, S3, CloudWatch, idle-stop Lambda, team IAM users. See the [architecture diagram](docs/architecture/cloudguard-aws.png) ([draw.io source](docs/architecture/cloudguard-aws.drawio)) |

## Start

You need Docker. The first build takes 10 to 20 minutes.

```powershell
powershell -ExecutionPolicy Bypass -File scripts/setup.ps1
docker compose up -d --build
```

Open <http://localhost:5173> and sign in with the account from `.env`. The [demo](docs/DEMO.md) shows the whole
workflow in 10 minutes.

## Documents

| | |
|---|---|
| [Setup](docs/SETUP.md) | Installation, language models, problems |
| [Demo](docs/DEMO.md) | A guided tour |
| [Architecture](docs/ARCHITECTURE.md) | Parts, decisions, safety checks |
| [Evaluation](docs/EVALUATION.md) | Method, results, limits |
| [Report draft](docs/REPORT.md) | Problem, related work, design, results, cost, limits |
| [Testing](docs/TESTING.md) | How to run the checks, and what is not covered |
| [Threat model](docs/THREAT_MODEL.md) | Threats, controls, remaining risks |
| [AWS deployment](docs/AWS_DEPLOYMENT.md) | Resources, choices, cost, steps, accepted findings |
| [Database](docs/DATABASE.md), [API](docs/API.md) | Reference |

## Folders

| | |
|---|---|
| `backend/` | API, workers, scanners, AI and evaluation code in Python |
| `frontend/` | Dashboard in React and TypeScript |
| `knowledge/` | Security guidance that the model receives, with sources |
| `datasets/iac-bench/` | The labelled benchmark |
| `samples/` | Insecure example projects for the demo |
| `infra/terraform/` | AWS resources |
| `infra/lambda/` | The Lambda function that scales the group to zero and stops the database when idle, with its tests |
| `docs/architecture/` | AWS architecture diagram (draw.io) and the script that draws it |
| `docs/results/` | Evaluation results from the AWS run, with charts |
| `scripts/` | Setup, tests, end-to-end and security checks, AWS start and dashboard tunnel, charts |
