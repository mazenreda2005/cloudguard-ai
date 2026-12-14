# AWS deployment

Nothing here has been deployed. The Terraform was validated and planned against the account on 14 December 2026.
You run each step yourself; no script in this project runs `terraform apply`.

## What it creates

Everything is in `eu-north-1`.

| Resource | Setting |
|---|---|
| S3 bucket for reports | Private, encrypted, versioned, refuses unencrypted connections |
| CloudWatch log group | 30 days |
| IAM role `cloudguard-app` | Calls two models, writes to one folder of the bucket, reads the release folder, writes to one log group |
| Virtual machine, **off by default** | Own network, no open ports, access through Session Manager, encrypted disk, IMDSv2 only |

The plan has 10 resources, or 21 with the virtual machine.

## Cost

On-demand prices in `eu-north-1` on 14 December 2026, before tax and free tier.

| Item | Price | Month, always on |
|---|---|---|
| `t3.medium` | $0.0432 per hour | $31.54 |
| Public IPv4 address | $0.005 per hour | $3.65 |
| 30 GB disk | $0.0836 per GB-month | $2.51 |
| **Virtual machine total** | | **about $38** |
| Claude Haiku 5.5, EU profile | $0.11 in, $0.55 out per million tokens | by use |
| Claude Sonnet 5.5, EU profile | $2.20 in, $11 out per million tokens | by use |

Without the virtual machine, S3 and CloudWatch cost cents at this scale. A stopped machine still costs about $2.51 for
its disk. Create a budget alert before you start.

## Before you start

1. Submit the Claude use-case form and raise the Bedrock quotas, as described in [setup](SETUP.md). The quotas were 0.
   Without this step, the deployment only runs in mock mode.
2. Do not deploy with an administrator user that has no MFA. Turn on MFA first.
3. Install the Session Manager plugin for the AWS CLI.

## Deploy

```powershell
cd infra/terraform
copy terraform.tfvars.example terraform.tfvars
```

Enter the account number in `terraform.tfvars`, and set `create_instance = true` if you want the virtual machine.

```powershell
terraform init
```

```powershell
terraform plan -out cloudguard.tfplan
```

Read the plan. It must only add resources. This command creates them and starts the cost:

```powershell
terraform apply cloudguard.tfplan
```

### Install the application on the virtual machine

Commit your work first, because the archive contains committed files only. It never contains `.env`.

```powershell
git archive --format=zip -o cloudguard.zip HEAD
```

```powershell
aws s3 cp cloudguard.zip "s3://$(terraform -chdir=infra/terraform output -raw artifacts_bucket)/release/cloudguard.zip" --region eu-north-1
```

```powershell
aws ssm start-session --region eu-north-1 --target $(terraform -chdir=infra/terraform output -raw instance_id)
```

In that session, with your bucket name:

```bash
sudo -i
mkdir -p /opt/cloudguard && cd /opt/cloudguard
aws s3 cp s3://BUCKET/release/cloudguard.zip . && unzip -q cloudguard.zip
bash scripts/setup.sh
```

Edit `.env`:

```
APP_ENV=production
LLM_PROVIDER=bedrock
STORAGE_BACKEND=s3
S3_BUCKET=BUCKET
REQUIRE_FOUR_EYES=true
```

```bash
docker compose -f docker-compose.yml -f docker-compose.aws.yml up -d --build
```

### Open the dashboard

`terraform output -raw open_dashboard` prints the command. It opens an encrypted tunnel through Session Manager; then
open <http://localhost:5173>. The machine accepts no connections from the internet.

### Check it

- The scan worker must not reach the instance role. Run this on the machine; it must print `closed`:

```bash
docker exec cloudguard-scan-worker-1 python -c "
import socket
try: socket.create_connection(('169.254.169.254', 80), 4); print('OPEN')
except OSError: print('closed')"
```

- **System status** shows both workers online and Bedrock as the model.
- Scan a sample, export a report, and find it in the bucket under `cloudguard/`.
- Logs arrive in `/cloudguard/app`.

## Remove

Terraform does not delete a bucket that contains files. Empty it first, including old versions, if you no longer need
the reports. Then:

```powershell
terraform destroy
```

The database is on the machine's disk and is deleted with it. Export what you need first.

## Accepted findings

CloudGuard's own scanners report no critical or high problems in this Terraform. These medium and low ones are accepted:

| Finding | Reason |
|---|---|
| Public IP address | Needed for outbound traffic. No inbound port is open, and a NAT gateway would cost more than the machine |
| No flow logs, network firewall or detailed monitoring | One machine without inbound access; the extra cost brings little |
| AWS-managed instead of customer-managed keys | Data is encrypted. An own key costs $1 per month and adds separate access control; use one if your policy requires it |
| No bucket access logs, replication or events | Reports can be created again |
| Logs kept for 30 days | Raise `log_retention_days` if you have a retention rule |

## Limits

- One machine, no automatic recovery and no database backups. This suits a demo or a small team, not a critical service.
- On the machine, the `api`, `ai-worker` and `web` containers can reach the instance role. The scan worker cannot.
- The state file stays on your computer. It holds no secrets, but losing it makes later changes harder.
