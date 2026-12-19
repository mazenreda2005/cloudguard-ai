# CloudGuard AI: reviewed and verified security fixes for infrastructure as code

CS489 Cloud Computing, Phase 2. Draft, 19 December 2026.

Team: _names and IDs_

> This is a draft to copy into the course template. Every number comes from a file in this repository, named where it is
> used. Sections marked **To complete** need a result that does not exist yet.

## Abstract

Misconfigured cloud resources, such as public buckets, open security groups and unencrypted databases, are a common
cause of cloud breaches, and they are written in infrastructure-as-code (IaC) files long before they are deployed.
CloudGuard AI scans Terraform and Kubernetes files with three open-source scanners, merges their results, explains each
problem, proposes a fix, lets a person approve the exact change, and scans again to check whether the fix worked and
whether it broke anything else. It runs on AWS in `eu-north-1`. On a labelled benchmark of 40 problems and 42 safe
configurations, combining the three scanners raised recall from 87.5% (best single scanner) to 92.5%, with one false
alarm. The language-model part was tested only in a labelled mock mode, because the Bedrock quota of the account was 0.

## 1. Problem statement

Teams describe their cloud in IaC files and deploy them automatically. A single wrong line, such as
`cidr_blocks = ["0.0.0.0/0"]` on SSH, reaches production as fast as a correct one. Static scanners such as Checkov,
KICS and Trivy find many of these problems, but each covers different rules, they report the same problem in different
words, and they do not fix anything. Language models can propose fixes, but recent studies show that a fix which makes
the scanner warning disappear is often not a correct fix: it may fail to deploy, remove a needed resource or introduce a
new problem (see section 3).

The problem this project addresses: **how to use a language model to repair IaC security problems without trusting it**,
so that every change is approved by a person and checked by independent tools, and the system itself runs securely in
the cloud.

## 2. Objectives

1. Detect problems with three scanners and merge duplicate findings into one list.
2. Explain each problem and propose a minimal fix with a language model, with strict checks that reject harmful or
   out-of-scope edits before a person sees them.
3. Require human approval of the exact diff (optionally by a second person), apply it only to a copy, and never run the
   uploaded files or touch the user's cloud.
4. Verify each approved fix by scanning again, and report regressions.
5. Measure detection and repair on a labelled benchmark instead of claiming them.
6. Deploy on AWS with least-privilege IAM, private storage, monitoring and automatic shutdown when idle.

## 3. Related work

**Security smells in IaC.** Rahman, Parnin and Williams identified seven security smells (such as hard-coded secrets
and admin by default) in Puppet scripts and built the SLIC linter (ICSE 2019) [1]. A replication on Ansible and Chef
found 46,600 smell occurrences in 50,323 scripts, including 7,849 hard-coded passwords [2]. CloudGuard relies on
maintained rule sets (Checkov, KICS, Trivy) rather than its own linter, and adds repair.

**Language models for IaC repair.** Reyes, Ampel and Chen fine-tuned small code models with LoRA on 6,149 Terraform
scripts and Trivy findings, and reported that fine-tuning improved remediation as measured by BLEU and ROUGE [3]. Text
similarity does not show that a fix is secure, which is why CloudGuard scans every fix again.

**Verified versus claimed repairs.** TerraRepair (ESEM 2026) gives an agent the Terraform dependency context and the
provider schema and re-runs the scanner before returning a fix; scanner-verified fixes on Checkov rose from 26.6% to
78.4% against a one-shot baseline, and the gap between claimed and verified repairs fell below 5 points [4]. TerraProbe
(preprint, 2026) shows the size of that gap: for one model, 83.3% of targeted Checkov findings disappeared, but only
10.4% of repairs were clean under the full scanner and 39.6% produced a valid Terraform plan [5].

**Regressions.** Agyekum and Santos studied iterative LLM repair on IaC-Eval and found that 3.3% of scenarios (strict
detection) to 13.8% (standard detection) contained a check that passed before a repair and failed after it [6].
CloudGuard reports this regression rate for every evaluation.

**What this project adds.** A complete workflow rather than a model study: three scanners merged, safety checks before
review, human approval with an optional second reviewer, verification and regression checks on a copy, an audit log,
and a cloud deployment with its own security controls. It is evaluated on a small benchmark, so it does not compete with
the results above on scale.

## 4. System design

```
upload → validate → scan → explain → propose → safety checks → human approval → working copy → scan again → compare
```

| Part | Technology | Role |
|---|---|---|
| `web` | React, TypeScript, nginx | Dashboard: projects, findings, diffs, approvals, evaluation, reports |
| `api` | Python, FastAPI | Accounts and roles, uploads, approvals, reports, audit log |
| `scan-worker` | Checkov, KICS, Trivy | Scans uploads and fixed copies. No network at all |
| `ai-worker` | Bedrock, Anthropic API or mock | Explanations, fixes, evaluations |
| `db` | PostgreSQL 17 with pgvector | Data, job queue, security guidance for the model |

Design decisions are in [ARCHITECTURE.md](ARCHITECTURE.md) and threats and controls in
[THREAT_MODEL.md](THREAT_MODEL.md). The main safety properties:

- The model never decides. Before a person sees a proposed fix, guardrails block it if it touches other files, leaves
  a file that does not parse, removes or disables a resource, adds blocks that can run code, widens IAM or network
  access, hides findings or writes a secret.
- Uploaded files are never executed. The scanner container has no network, so a malicious file cannot reach the
  instance's AWS credentials or the internet.
- Secrets found in uploaded files are replaced by placeholders before any text goes to the model, and the model has no
  tools. The system's own credentials come from the instance role, Secrets Manager and Parameter Store, never from
  files in the repository.

## 5. AWS architecture

![CloudGuard on AWS](architecture/cloudguard-aws.png)

The first design ran on one EC2 instance. It was deployed and tested end to end on 19 December 2026. The second design
(shown above) adds high availability and a private network; it was applied and tested the same day. The
details, costs and steps are in [AWS_DEPLOYMENT.md](AWS_DEPLOYMENT.md).

| Requirement | How it is met | State |
|---|---|---|
| Compute | EC2 `t3.medium` from a launch template, in an Auto Scaling group (1 to 3) | Deployed |
| Scaling and availability | Target tracking at 60% CPU, internal Application Load Balancer, two Availability Zones | Deployed; scale-out and scale-in observed |
| Network | VPC with a public subnet for the NAT gateway only and two private subnets; no inbound access from the internet; S3 gateway endpoint | Deployed |
| Storage | S3 bucket with `raw/`, `processed/`, `results/` and `release/`, Block Public Access, versioning, encryption, TLS only | Deployed, with objects from the test runs |
| Database | RDS PostgreSQL 17, encrypted, private, password managed by Secrets Manager | Deployed |
| IAM | Instance role and Lambda role with least privilege; one IAM user per team member in group `cloudguard-team`, without keys | Deployed (3 users) |
| Monitoring | CloudWatch log group for all containers, 5 metric filters, dashboard, 4 alarms | Deployed |
| Serverless | Lambda, run by EventBridge every 15 minutes, scales the group to zero and stops RDS after 60 idle minutes | Deployed and observed; 15 unit tests |
| Infrastructure as code | Terraform, `infra/terraform`; nothing applies it automatically | Deployed |
| Source control | Private GitHub repository | Done |

## 6. Evaluation

### Method

The benchmark `iac-bench` has 24 cases with 40 labelled problems and 42 labelled safe configurations
([EVALUATION.md](EVALUATION.md)). Detection is measured as precision, recall and F1 with Wilson 95% intervals. Repair is
measured as the share of attempts verified by a second scan, and the share of applied fixes that caused a new finding
(regression). The baseline is the best single scanner.

The run used here was made on AWS: the benchmark was read from S3, the workers on EC2 evaluated it, and the result was
written to `results/evaluations/a5ef42b2-30bb-44ea-b80c-a66e05befb0a/results.json` (copy:
[results/results-2026-12-19.json](results/results-2026-12-19.json)). The numbers matched the local run exactly.

### Detection

| Detector | Found | Missed | False alarms | Precision | Recall | F1 |
|---|---|---|---|---|---|---|
| Checkov | 35 | 5 | 0 | 100.0% | 87.5% | 93.3% |
| KICS | 32 | 8 | 1 | 97.0% | 80.0% | 87.7% |
| Trivy | 29 | 11 | 0 | 100.0% | 72.5% | 84.1% |
| All three | 37 | 3 | 1 | 97.4% | 92.5% | 94.9% |

![Detection results](results/detection.png)

Combining the scanners raised recall by 5 points over Checkov alone, at the cost of one false alarm. With 40 problems
the confidence intervals overlap, so this is an improvement on this benchmark, not a proven general one.

### Repair pipeline (mock rules, not a language model)

| | |
|---|---|
| Attempts | 37 |
| No rule, so no fix offered | 17 |
| Applied to a copy | 20 |
| Verified by a second scan | 18 (48.6% of attempts) |
| Regressions | 2 (10% of applied fixes) |

![Repair attempts](results/repair.png)

These fixes come from fixed rules written by someone who knew the controls, so they test the pipeline (apply, rescan,
compare), not a model. Both regressions are informative: one fix added a public access block, after which KICS reported
the block overriding the public ACL; the other encrypted a topic with an AWS-managed key, which KICS flags because it
asks for a customer key. Both changes improve security, yet the second scan counts them as new findings. This is the
gap that [4] and [5] describe from the other side: a scanner result is evidence, not proof.

**To complete:** the same evaluation with a real model (Bedrock once the quota is granted, or the Anthropic API),
repeated three times, and compared with the scanner-only baseline.

### Cloud tests

- End to end on the first deployment: upload, scan, AI proposal (mock), approval by two people, verification and
  export all passed; 5 fixes verified, 0 regressions; the scan worker could not reach the instance metadata service.
- Backend: ruff, mypy and 173 tests passed (4 skipped); Lambda: 15 tests passed.
- End to end on the second design, through the internal load balancer with data in RDS: all checks passed (5 fixes
  verified, 0 regressions); the scan worker could reach neither the metadata service nor the internet.
- The evaluation repeated on the second design (run `8c485644`) gave exactly the same numbers.
- Scaling, from the Auto Scaling activity history (UTC): at 12:48 the CPU alarm raised the group from 1 to 2 instances
  during the evaluation; at 13:31 it scaled back to 1; at 14:28 the idle-stop Lambda scaled it to 0 and stopped RDS.
- Found by this test: scale-in removed the instance the test client ran on, and one evaluation was reported as
  interrupted. The run was marked failed instead of hanging, but busy instances should be protected from scale-in.

## 7. Cost

Prices from the AWS Price List API for `eu-north-1`. The first design costs $0.048 per hour while running and $2.51 a
month when stopped. The second design costs about $0.134 per hour with one instance and about $0.078 per hour when
scaled to zero, because the NAT gateway and the load balancer keep running. It should be removed with
`terraform destroy` after the course. Full table: [AWS_DEPLOYMENT.md](AWS_DEPLOYMENT.md#cost).

## 8. Limitations

- The language model was not tested with a real model; all AI results are from mock mode and say so.
- The benchmark is small (40 problems) and was labelled by this project only.
- Scanners judge the fixes. A fix can satisfy every scanner and still break the system or miss the real risk; the
  project does not run `terraform plan` on fixed files, which [5] shows is a useful extra check.
- One NAT gateway and a single-AZ database: a failure of one zone stops outbound access and the database.
- Images are built on each instance instead of pulled from a container registry, so scale-out is slower.
- Scale-in can stop a job in progress; the job is marked failed and must be started again.

## 9. Conclusion and future work

CloudGuard shows a workflow in which a language model can help repair IaC security problems without being trusted:
safety checks, human approval and independent verification decide what is applied. The scanner part is measured; the
model part is ready but untested. Next steps: evaluate a real model three times on the benchmark, add a
`terraform validate` and `plan` check on fixed files, publish images to ECR for faster scale-out, and enlarge the
benchmark with cases labelled by someone outside the project.

## References

1. A. Rahman, C. Parnin, L. Williams. *The Seven Sins: Security Smells in Infrastructure as Code Scripts.* ICSE 2019.
   <https://akondrahman.github.io/publication/icse2019>
2. A. Rahman, M. R. Rahman, C. Parnin, L. Williams. *Security Smells in Ansible and Chef Scripts: A Replication Study.*
   ACM TOSEM. arXiv:1907.07159. <https://arxiv.org/abs/1907.07159>
3. R. Y. Reyes, B. M. Ampel, H. Chen. *Large Language Models for Infrastructure as Code Vulnerability Remediation.*
   WISP 2025 Proceedings. <https://aisel.aisnet.org/wisp2025/1>
4. M. M. Mengistu, J. Di Rocco, P. T. Nguyen, D. Di Ruscio. *TerraRepair: A Tool-Grounded LLM Agent for
   Infrastructure-As-Code Repair.* ESEM 2026, LIPIcs 394. doi:10.4230/LIPIcs.ESEM.2026.68
5. M. Alsaid, C. Nebolisa, F. Abbas. *TerraProbe: A Layered-Oracle Framework for Detecting Deceptive Fixes in
   LLM-Assisted Terraform.* Preprint, arXiv:2606.26590, 2026.
6. B. Agyekum, F. Santos. *Does Fixing Break Security? An Empirical Study of Security Degradation in Iterative
   LLM-Driven Infrastructure-As-Code Repair.* ESEM 2026, LIPIcs 394. doi:10.4230/LIPIcs.ESEM.2026.50
