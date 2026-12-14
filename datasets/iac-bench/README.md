# iac-bench

24 small configurations written for this project: 21 Terraform, 3 Kubernetes. They carry 82 labels: 40 problems and
42 settings that are safe. The safe settings make it possible to measure false alarms.

Each case is a folder with its files and a `labels.yaml`:

```yaml
title: Privileged agent with host access
labels:
  - resource: Deployment.agent
    vulnerable: [k8s.privileged, k8s.host_path]
```

`secure:` lists controls the resource meets. Control names come from `backend/app/scanners/controls.yaml`. A wrong name
or resource stops the evaluation instead of being skipped. Each run stores a hash of the dataset.

## Limits

- **Small and written by the project itself.** It is not a random sample of real projects. The confidence intervals
  are wide, and they do not cover this selection effect.
- The labels were set from the AWS and Kubernetes documentation while writing the cases, by one author. Nobody else
  has checked them.
- Some cases are hard on purpose, for example an open address range split in two halves. This lowers recall compared
  with everyday code.
- Only labelled settings count. Other findings are reported as "not labelled" and are neither right nor wrong here.
