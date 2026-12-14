"""Check the isolation of the running Compose stack from the inside and the outside.

    python scripts/security_check.py [--project cloudguard] [--env-file .env]

Failed sign-ins made here lock only an invented account, for 15 minutes.
"""

import argparse
import json
import subprocess
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from e2e import ROOT, settings

failures = 0


def check(condition: bool, text: str) -> None:
    global failures
    failures += not condition
    print(("ok      " if condition else "FAILED  ") + text)


def docker(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=120, check=False)  # noqa: S607


def send(
    url: str, *, method: str = "GET", headers: dict[str, str] | None = None, body: bytes | None = None
) -> tuple[int, bytes]:
    request = urllib.request.Request(url, body, headers or {}, method=method)  # noqa: S310 - always our own address
    try:
        with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310
            return int(response.status), response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


CONNECT = """
import socket, sys
try:
    socket.create_connection((sys.argv[1], int(sys.argv[2])), 4).close()
    print("open")
except OSError:
    print("closed")
"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", default="cloudguard")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    options = parser.parse_args()
    base = f"http://127.0.0.1:{settings(options.env_file).get('WEB_PORT', '5173')}/api/v1"

    def container(service: str) -> str:
        return f"{options.project}-{service}-1"

    def reaches(service: str, host: str, port: int) -> bool:
        result = docker("exec", container(service), "python", "-c", CONNECT, host, str(port))
        if result.stdout.strip() not in {"open", "closed"}:
            sys.exit(f"Could not test from {service}: {result.stderr[:300]}")
        return result.stdout.strip() == "open"

    check(reaches("scan-worker", "db", 5432), "scan worker reaches the database (proves the next checks can fail)")
    check(not reaches("scan-worker", "1.1.1.1", 443), "scan worker has no internet access")
    check(not reaches("scan-worker", "169.254.169.254", 80), "scan worker cannot reach the cloud metadata service")
    check(reaches("ai-worker", "1.1.1.1", 443), "AI worker has internet access (needed for the model)")

    for service in ("api", "scan-worker", "ai-worker", "web"):
        info = json.loads(docker("inspect", container(service)).stdout)[0]
        host = info["HostConfig"]
        hardened = (
            host["ReadonlyRootfs"]
            and "ALL" in (host["CapDrop"] or [])
            and any("no-new-privileges" in option for option in host["SecurityOpt"] or [])
            and not host["Privileged"]
        )
        check(hardened, f"{service}: read-only files, no capabilities, no new privileges")
        user = docker("exec", container(service), "id", "-u").stdout.strip()
        check(user not in {"", "0"}, f"{service}: does not run as root")
        mounts = [m["Destination"] for m in info["Mounts"] if "docker.sock" in m["Source"]]
        check(not mounts, f"{service}: no access to Docker")

    environment = json.loads(docker("inspect", container("scan-worker")).stdout)[0]["Config"]["Env"]
    names = {entry.split("=", 1)[0] for entry in environment}
    secret = {n for n in names if n.startswith(("AWS_", "ANTHROPIC", "OPENAI", "LLM_", "BOOTSTRAP", "S3_"))}
    check(not secret, "scan worker holds no cloud, model or administrator settings")

    ports = json.loads(docker("inspect", container("db")).stdout)[0]["NetworkSettings"]["Ports"]
    check(not any(ports.values()), "database is not published on the host")
    bound = json.loads(docker("inspect", container("web")).stdout)[0]["NetworkSettings"]["Ports"]["8080/tcp"]
    check({b["HostIp"] for b in bound} == {"127.0.0.1"}, "dashboard listens on this computer only")

    json_type = {"Content-Type": "application/json"}
    ours = json_type | {"X-Requested-With": "cloudguard"}
    body = json.dumps({"email": f"{uuid.uuid4().hex}@example.com", "password": "wrong"}).encode()
    status, _ = send(f"{base}/auth/login", method="POST", headers=json_type, body=body)
    check(status == 403, "requests without the custom header are refused")
    answers = [
        send(f"{base}/auth/login", method="POST", body=body, headers=ours | {"X-Forwarded-For": f"203.0.113.{n}"})[0]
        for n in range(6)
    ]
    check(answers == [401] * 5 + [429], "sign-in throttling cannot be dodged with a forged address")
    for path in ("/../../etc/passwd", "/%2e%2e/%2e%2e/etc/passwd"):
        # Unknown paths get the dashboard's start page, so the content matters and not the status.
        check(b"root:" not in send(base + path)[1], f"path traversal returns no system file: {path}")
    print("All security checks passed." if not failures else f"{failures} checks failed.")
    sys.exit(bool(failures))


if __name__ == "__main__":
    main()
