"""End-to-end test against the running Compose stack, with the real scanners.

    python scripts/e2e.py            # local stack, sign-in read from .env
    python scripts/e2e.py --demo     # also load the Kubernetes sample and allow a paid model
    python scripts/e2e.py --env-file other.env   # a second stack, see docs/TESTING.md
    python scripts/e2e.py --evaluate     # also run the benchmark evaluation (about 20 minutes)

With REQUIRE_FOUR_EYES=true it creates a temporary reviewer to approve the fixes, then disables it.

Uses only the standard library. It never prints credentials.
"""

import argparse
import http.cookiejar
import json
import secrets
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

ROOT = Path(__file__).parents[1]
PENDING = {"queued", "running", "generating", "applied"}


def settings(env_file: Path) -> dict[str, str]:
    lines = env_file.read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))


class Client:
    def __init__(self, base: str) -> None:
        self.base = base
        jar = urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        self.opener = urllib.request.build_opener(jar)

    def call(
        self, method: str, path: str, body: Any = None, *, raw: tuple[bytes, str] | None = None
    ) -> tuple[int, Any]:
        data, kind = raw or (json.dumps(body).encode() if body is not None else None, "application/json")
        request = urllib.request.Request(f"{self.base}/api/v1{path}", data, method=method)  # noqa: S310
        request.add_header("X-Requested-With", "cloudguard")
        if data is not None:
            request.add_header("Content-Type", kind)
        try:
            with self.opener.open(request, timeout=60) as response:
                return response.status, self._read(response)
        except urllib.error.HTTPError as error:
            return error.code, self._read(error)

    @staticmethod
    def _read(response: Any) -> Any:
        content = response.read()
        return json.loads(content) if "json" in response.headers.get("Content-Type", "") else content

    def ok(self, method: str, path: str, body: Any = None, **kwargs: Any) -> Any:
        status, result = self.call(method, path, body, **kwargs)
        if status >= 300:
            sys.exit(f"FAILED: {method} {path} returned {status}: {result}")
        return result

    def wait(self, path: str, seconds: int = 420) -> Any:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            result = self.ok("GET", path)
            if result["status"] not in PENDING:
                return result
            time.sleep(2)
        sys.exit(f"FAILED: {path} did not finish in {seconds} seconds")

    def upload(self, name: str, folder: Path) -> dict[str, str]:
        boundary = uuid.uuid4().hex
        parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="name"\r\n\r\n{name}\r\n'.encode()]
        for file in sorted(p for p in folder.rglob("*") if p.is_file()):
            header = f'Content-Disposition: form-data; name="files"; filename="{file.relative_to(folder).as_posix()}"'
            parts.append(f"--{boundary}\r\n{header}\r\n\r\n".encode() + file.read_bytes() + b"\r\n")
        body = b"".join(parts) + f"--{boundary}--\r\n".encode()
        result: dict[str, str] = self.ok("POST", "/projects", raw=(body, f"multipart/form-data; boundary={boundary}"))
        return result


def check(condition: bool, text: str) -> None:
    print(("ok      " if condition else "FAILED  ") + text)
    if not condition:
        sys.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--evaluate", action="store_true")
    parser.add_argument("--url", help="Base address, for example the load balancer. Default: this machine.")
    options = parser.parse_args()
    env = settings(options.env_file)
    client = Client(options.url or f"http://127.0.0.1:{env.get('WEB_PORT', '5173')}")

    check(client.call("GET", "/projects")[0] == 401, "requests without a session are refused")
    client.ok(
        "POST", "/auth/login", {"email": env["BOOTSTRAP_ADMIN_EMAIL"], "password": env["BOOTSTRAP_ADMIN_PASSWORD"]}
    )
    system = client.ok("GET", "/system")
    check(all(w["online"] for w in system["workers"]), "both workers are online")
    print(f"        language model provider: {system['llm_provider']}")
    if not system["llm_is_mock"] and not options.demo:
        sys.exit("This would call a paid model. Set LLM_PROVIDER=mock first.")

    project = client.upload("Online shop", ROOT / "samples" / "online-shop")
    scan = client.wait(f"/scans/{project['scan_id']}")
    check(scan["status"] == "completed", "Checkov, KICS and Trivy all finished")
    found = {i["control_id"]: i for i in scan["issues"] if i["control_id"]}
    expected = {"rds.public_access", "rds.encryption", "kms.rotation", "s3.versioning", "network.open_ingress"}
    check(expected <= found.keys(), f"expected controls are reported ({len(scan['issues'])} findings in total)")
    path = found["network.open_ingress"]["file_path"]
    check(path == "modules/network/main.tf", "folder structure survives the upload")

    issue = found["rds.public_access"]
    client.ok("POST", f"/issues/{issue['id']}/analyze")
    while (analysis := client.ok("GET", f"/issues/{issue['id']}")["analyses"][0])["status"] in PENDING:
        time.sleep(1)
    check(analysis["status"] == "done" and bool(analysis["sources"]), "the explanation cites its sources")

    fixes = []
    for control in sorted(expected):
        created = client.ok("POST", "/remediations", {"issue_ids": [found[control]["id"]]})[0]
        fix = client.wait(f"/remediations/{created['id']}", 120)
        if fix["status"] != "proposed":
            print(f"        no fix for {control}: {fix['status']}, {fix['error'] or fix['guardrail_errors']}")
            continue
        check("Not-A-Real-Password-42" not in fix["rationale"] + fix["summary"], f"fix proposed for {control}")
        fixes.append(fix)
    check(len(fixes) >= 3, f"{len(fixes)} fixes passed the safety checks")

    status, _ = client.call("POST", f"/projects/{project['project_id']}/apply", {"remediation_ids": [fixes[0]["id"]]})
    check(status == 409, "a fix cannot be applied without approval")
    status, _ = client.call("POST", f"/remediations/{fixes[0]['id']}/approve", {"diff_sha256": "0" * 64})
    check(status == 409, "approval of a different diff is refused")
    approver, reviewer_id = client, None
    if system["require_four_eyes"]:
        own = {"diff_sha256": fixes[0]["diff_sha256"]}
        status, _ = client.call("POST", f"/remediations/{fixes[0]['id']}/approve", own)

        check(status == 409, "people cannot approve fixes they requested")
        # A throwaway reviewer. Its password exists only in this process and the account is disabled afterwards.
        email, password = f"e2e-reviewer-{uuid.uuid4().hex[:8]}@cloudguard.local", secrets.token_urlsafe(24)
        reviewer_id = client.ok("POST", "/users", {"email": email, "password": password, "role": "reviewer"})["id"]
        approver = Client(client.base)
        approver.ok("POST", "/auth/login", {"email": email, "password": password})
    for fix in fixes:
        approver.ok("POST", f"/remediations/{fix['id']}/approve", {"diff_sha256": fix["diff_sha256"]})
    if reviewer_id:
        client.ok("PATCH", f"/users/{reviewer_id}", {"is_active": False})
    applied = client.ok(
        "POST", f"/projects/{project['project_id']}/apply", {"remediation_ids": [f["id"] for f in fixes]}
    )
    check(client.wait(f"/scans/{applied['id']}")["status"] == "completed", "the working copy was scanned again")
    outcomes = {f["issues"][0]["control_id"]: client.ok("GET", f"/remediations/{f['id']}")["status"] for f in fixes}
    print(f"        outcomes: {outcomes}")
    check("applied" not in outcomes.values(), "every applied fix has a verified outcome")
    comparison = client.ok("GET", f"/snapshots/{applied['snapshot_id']}/comparison")
    counts = {k: len(comparison[k]) for k in ("fixed", "unresolved", "regressions", "minor", "unverified")}
    check(counts["fixed"] >= len([o for o in outcomes.values() if o == "verified"]), f"before and after: {counts}")

    files = {f["path"]: f["content"] for f in client.ok("GET", f"/snapshots/{scan['snapshot_id']}/files")}
    original = (ROOT / "samples/online-shop/database.tf").read_text(encoding="utf-8")
    check(files["database.tf"].replace("\r\n", "\n") == original, "the original upload is unchanged")
    report = client.ok("GET", f"/projects/{project['project_id']}/report?format=json")
    check(bool(report), "the report can be exported")
    check(client.ok("GET", "/audit/verify")["ok"], "the audit log is intact")
    export = client.ok("POST", f"/projects/{project['project_id']}/exports")
    print(f"        exported to {export['backend']}: {', '.join(export['locations'])}")
    if options.evaluate:
        run = client.ok("POST", "/evaluations", {"include_ai": True})
        run = client.wait(f"/evaluations/{run['id']}", 3600)
        check(run["status"] == "done", f"the evaluation finished ({run['error'] or 'no error'})")
        detectors = run["results"]["detectors"]
        for name, metrics in detectors.items():
            print(f"        {name}: found {metrics['tp']}, false alarms {metrics['fp']}, missed {metrics['fn']}")
        repair = run["results"]["repair"]
        print(f"        mock repair: {repair['verified']} verified of {repair['attempted']} attempted")

        print(f"        dataset sha256 {run['dataset']['sha256'][:12]}, provider {run['provider'] or 'none'}")
    if options.demo:
        client.upload("Orders service", ROOT / "samples" / "orders-k8s")
        print("        the Kubernetes sample is being scanned")

    print("All end-to-end checks passed.")


if __name__ == "__main__":
    main()
