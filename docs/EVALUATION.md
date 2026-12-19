# Evaluation

**Status: the scanner results below are final. The language model has not been evaluated yet**, because the Bedrock
quotas of the AWS account are 0. The repair figures come from fixed mock rules. They show that the measurement works and
must not be quoted as results of an AI.

## Questions

1. How well do the scanners find known problems, alone and combined?
2. Does a language model find problems that the scanners miss, and how many false alarms does it add?
3. How often does a proposed fix really remove the problem, confirmed by a new scan?
4. How often does a fix create a new problem?

## Method

The benchmark is [iac-bench](../datasets/iac-bench/README.md): 24 cases, 40 labelled problems and 42 labelled safe
settings. One unit is the question "does this resource violate this control?".

| Step | What happens |
|---|---|
| Original scan | Checkov, KICS and Trivy scan each case **alone**. If a tool fails, the run stops without a result |
| AI detection | The model reviews each case without seeing scanner results. It receives the list of controls used in the benchmark |
| AI repair | For each labelled problem that a scanner found, the model proposes one fix, starting from the original files. If the safety checks block it, it gets one more attempt |
| Verification | All three scanners scan each changed case again |

| Metric | Definition |
|---|---|
| Precision, recall, F1, false positive rate | Counted on the 82 labelled units |
| Verified repair rate | Fixes whose problem is gone without a regression, divided by **all** attempts, including declined and blocked ones |
| Security regression rate | Fixes that cause a new finding of medium severity or higher, divided by applied fixes |

The regression threshold was set before the first run. Intervals are 95% Wilson intervals. A failed model call counts
as "found nothing" and is listed. Problems that no scanner sees are not attempted, because no scanner could confirm
the fix.

## Results: scanners

14 December 2026, Checkov 3.4.14, KICS 2.2.1, Trivy 0.76.2.

| Detector | Found | Missed | False alarms | Precision | Recall (95% interval) | F1 | False positive rate |
|---|---|---|---|---|---|---|---|
| Checkov | 35 | 5 | 0 | 100% | 87.5% (73.9 to 94.5) | 93.3% | 0% |
| KICS | 32 | 8 | 1 | 97.0% | 80.0% (65.2 to 89.5) | 87.7% | 2.4% |
| Trivy | 29 | 11 | 0 | 100% | 72.5% (57.2 to 83.9) | 84.1% | 0% |
| **All three** | **37** | **3** | **1** | **97.4%** | **92.5% (80.1 to 97.4)** | **94.9%** | **2.4%** |

- Using three tools found more than any single one, but the intervals overlap. On 40 problems this is not proof.
- Two problems were found only by Checkov and one only by KICS. Trivy found none alone.
- Every tool missed the same three: an open range written as two halves (`0.0.0.0/1` and `128.0.0.0/1`), an IPv6 rule
  inside a dynamic block, and near-administrator access through `NotAction`. These are the cases where a language
  model could add something, which makes question 2 worth asking.

### Rerun on AWS, 19 December 2026

The same benchmark was read from S3 (`raw/datasets/iac-bench/`, sha256 `b579720b8bdd`) and evaluated by the workers on
EC2. Every scanner figure matched the local run above exactly. The result is stored in S3 at
`results/evaluations/a5ef42b2-30bb-44ea-b80c-a66e05befb0a/results.json`, and a copy is in
[results/results-2026-12-19.json](results/results-2026-12-19.json).

![Detection results](results/detection.png)

![Repair attempts](results/repair.png)

To draw the charts again from any run:

```
aws s3 cp s3://<bucket>/results/evaluations/<run>/results.json results.json --region eu-north-1
python scripts/make_charts.py results.json docs/results
```

The baseline is the best single scanner, Checkov. Combining the three tools raised recall from 87.5% to 92.5% and F1
from 93.3% to 94.9%, at the cost of one false alarm (from KICS). The recall intervals overlap, so on 40 problems this
is an improvement in this benchmark, not a proven one.

## Results: pipeline check with mock rules

**Not an AI result.** The mock rules were written by someone who knew the controls.

| | |
|---|---|
| Attempts | 37 |
| No rule, so no fix offered | 17 |
| Applied to a copy | 20 |
| Verified | 18 (48.6% of attempts) |
| Regressions | 2 (10% of applied fixes) |

Both regressions show why a second scan matters, and also its limit. One added a public access block, and KICS then
reported that the block overrides the public ACL. The other encrypted a topic with the key that AWS manages, and KICS
asks for an own key. Both changes improve security, yet they count as regressions because the rule was fixed in advance.

### An error found on the way

A first version scanned all cases in one pass. KICS connects resources of the same name across folders, so cases
influenced each other: it counted 17 verified fixes and 3 regressions instead of 18 and 2. Each case is now scanned
alone, and a test enforces that. A run with fixes takes about 40 minutes.

## Evaluate a real model

1. Set up Bedrock or another provider ([setup](SETUP.md)).
2. Open **Evaluation** and start a run with AI. It makes 24 detection calls and 37 to 74 repair calls. With Claude
   Haiku 5.5 and Sonnet 5.5 for second attempts, expect less than $2; this is an estimate from prompt sizes, not a
   measurement. The run page shows the provider and model.
3. Repeat the run at least three times. Model answers vary, and one run says little.
4. Compare *All scanners* with *Scanners + AI*, and read the rejected and regressed fixes one by one.

## Limits

- The benchmark is small, was written and labelled by this project, and nobody else has checked it. See its
  [description](../datasets/iac-bench/README.md#limits).
- Scanners judge the fixes. A fix can satisfy every scanner and still break the system or miss the real risk. Nothing
  was deployed to check that.
- The scanners that find a problem also confirm its repair, so a blind spot of all three stays invisible.
- The model receives the list of controls, which is easier than reviewing without one.
- Checkov gives no severity for rules outside our control list. They are stored as low, so a new finding from such a
  rule counts as minor and not as a regression.
- "Conventional" means scanning without help. The time a person needs for repairs was not measured.

The full data is in
[datasets/iac-bench/results](../datasets/iac-bench/results/2026-12-14-scanners-and-mock.json).
