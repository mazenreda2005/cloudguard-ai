# Setup

You need Docker Desktop (or Docker Engine with Compose 2.24 or later), about 4 GB of free memory and 8 GB of
free disk space. Python, Node and the scanners run inside the containers.

## Start

```powershell
powershell -ExecutionPolicy Bypass -File scripts/setup.ps1
docker compose up -d --build
```

On Linux or macOS, use `bash scripts/setup.sh` for the first step. The first build takes 10 to 20 minutes.

Open <http://localhost:5173>. The sign-in is in `.env`, under `BOOTSTRAP_ADMIN_EMAIL` and
`BOOTSTRAP_ADMIN_PASSWORD`. These two values only create the first account. Add other people under **People**,
and then remove the password from `.env`.

Stop with `docker compose down`. Your data stays in Docker volumes; `docker compose down -v` deletes it.

## Choose a language model

CloudGuard starts in mock mode: fixed rules stand in for the model, and the interface labels everything they
produce. Scanner results are always real. After changing `.env`, run `docker compose up -d`.

| `LLM_PROVIDER` | What to set | Data goes to |
|---|---|---|
| `mock` | nothing | nowhere |
| `bedrock` | see below | Amazon Bedrock, EU regions |
| `anthropic` | `ANTHROPIC_API_KEY` | Anthropic |
| `openai_compatible` | `OPENAI_BASE_URL`, `LLM_MODEL`, `OPENAI_API_KEY` if needed | the server you name, for example a local one |

`LLM_DAILY_TOKEN_LIMIT` stops model calls after that many tokens in 24 hours. Automatic retries inside one
request are not counted separately, so also set an AWS budget.

### Bedrock on your own computer

1. In the Bedrock console, region Stockholm (`eu-north-1`), open a Claude model and submit the use-case form.
2. In Service Quotas, check the cross-region quotas for Claude Haiku 5.5 and Claude Sonnet 5.5 and request an
   increase if they are 0. On 14 December 2026 they were 0 in this project's account.
3. Run the start script. It needs an IAM user, not a role.

```powershell
powershell -ExecutionPolicy Bypass -File scripts/start-with-bedrock.ps1
```

The script asks AWS for credentials that expire after 8 hours and can only call the two models. Only the AI worker
gets them. Your own AWS credentials never enter a container.

## Settings

`.env.example` explains each setting. For use by more than one person, set `REQUIRE_FOUR_EYES=true`, so that nobody
approves a fix they requested. If the dashboard is reachable from other computers, put HTTPS in front of it and set
`COOKIE_SECURE=true`. By default it only listens on this computer.

## Problems

| Symptom | What to do |
|---|---|
| Port 5173 is in use | Set `WEB_PORT` in `.env` |
| A scan stays on "Waiting" | Open **System status**. If the scanner is offline: `docker compose logs scan-worker` |
| A scan is "Incomplete" | One scanner failed. The scan page names it and shows why |
| "Bedrock throttled the request" at once | The model quota is probably 0, see above |
| "Bedrock denied access" | The use-case form is missing, or the 8-hour credentials expired |
| The database password in `.env` was changed | It is set when the volume is created. Restore the old value, or delete the data with `docker compose down -v` |
