#!/usr/bin/env bash
# Run all checks in containers. No local Python or Node is needed.
#   scripts/test.sh              backend linters, types, unit and integration tests
#   scripts/test.sh --scanners   the real scanners on the benchmark (about 20 minutes)
#   scripts/test.sh --frontend   frontend linter, types, tests and build
set -euo pipefail
cd "$(dirname "$0")/.."
export MSYS_NO_PATHCONV=1

case "${1:-}" in
  --frontend)
    exec docker build --target build frontend ;;
  --scanners)
    docker build -q -f backend/Dockerfile --target scanner-test -t cloudguard-scanner-test . >/dev/null
    exec docker run --rm --network none --read-only --tmpfs /tmp -e HOME=/tmp cloudguard-scanner-test ;;
esac

pgvector=$(grep -o 'pgvector/pgvector@sha256:[0-9a-f]*' docker-compose.yml)
docker build -q -f backend/Dockerfile --target test -t cloudguard-test . >/dev/null
trap 'docker rm -f cg-test-db >/dev/null 2>&1; docker network rm cg-test >/dev/null 2>&1' EXIT
docker network create cg-test >/dev/null
docker run -d --name cg-test-db --network cg-test -e POSTGRES_HOST_AUTH_METHOD=trust -e POSTGRES_USER=cloudguard \
  -e POSTGRES_DB=cloudguard "$pgvector" >/dev/null
until docker exec cg-test-db pg_isready -q -U cloudguard -h 127.0.0.1; do sleep 1; done
docker run --rm --network cg-test -e COVERAGE_FILE=/tmp/coverage \
  -e TEST_DATABASE_URL=postgresql+psycopg://cloudguard@cg-test-db/cloudguard cloudguard-test sh -c '
    ruff check --no-cache . && ruff format --no-cache --check . && mypy --cache-dir /tmp/mypy &&
    pytest -p no:cacheprovider --cov=app --cov-report=term "$@"' sh "$@"
