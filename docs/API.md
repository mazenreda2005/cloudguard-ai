# REST API

Base path `/api/v1`. Interactive reference: `/api/docs` (disabled when `APP_ENV=production`).

Authentication is an HttpOnly, SameSite=Strict session cookie. Every
state-changing request must also send `X-Requested-With: cloudguard`.

| Roles | May |
|---|---|
| `viewer` | Read everything except users |
| `analyst` | Also upload, scan, request AI analysis and fixes, run evaluations |
| `reviewer` | Also approve, reject, apply and revert |
| `admin` | Also manage users |

| Method and path | Role | Purpose |
|---|---|---|
| `POST /auth/login`, `POST /auth/logout`, `GET /auth/me` | – | Session |
| `GET/POST /users`, `PATCH /users/{id}` | admin | Accounts |
| `GET /overview` | viewer | Dashboard statistics |
| `GET /projects`, `GET /projects/{id}` | viewer | Projects with snapshots and scans |
| `POST /projects` | analyst | Upload files or a zip; starts the first scan |
| `POST /projects/{id}/scans` | analyst | Rescan the current snapshot |
| `POST /projects/{id}/apply` | reviewer | Apply approved fixes to a new working copy and rescan |
| `POST /projects/{id}/revert` | reviewer | Point the project back at the parent snapshot |
| `GET /projects/{id}/report?format=html\|json\|csv` | viewer | Report export |
| `POST /projects/{id}/exports` | analyst | Store a report in the artifact store (local or S3) |
| `GET /snapshots/{id}/files`, `GET /snapshots/{id}/archive` | viewer | File contents, zip download |
| `GET /snapshots/{id}/comparison` | viewer | Before-and-after result |
| `GET /scans`, `GET /scans/{id}` | viewer | Scan history, issues and tool runs |
| `POST /scans/{id}/ai-review` | analyst | Independent AI detection pass |
| `GET /issues/{id}` | viewer | Findings, code, analyses, fixes |
| `POST /issues/{id}/analyze` | analyst | Queue an AI explanation |
| `GET /remediations`, `GET /remediations/{id}` | viewer | Review queue |
| `POST /remediations` | analyst | Queue a fix for one or more issues |
| `POST /remediations/{id}/approve`, `.../reject` | reviewer | Decision, bound to `diff_sha256` |
| `GET/POST /evaluations`, `GET /evaluations/{id}` | viewer / analyst | Evaluation runs |
| `GET /audit`, `GET /audit/verify` | viewer / reviewer | Audit trail and hash-chain check |
| `GET /health`, `GET /system` | – / viewer | Liveness; provider, worker and scanner status |
