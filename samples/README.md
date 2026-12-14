# Sample projects

These files are insecure on purpose, for demos and the end-to-end test. Never deploy them.
The password in `online-shop/database.tf` is invented; it shows that secrets are hidden before
anything reaches a language model.

| Folder | Content |
|---|---|
| `online-shop` | Terraform: storage, database, network and IAM with typical mistakes |
| `orders-k8s` | Kubernetes: a deployment with weak container settings |
