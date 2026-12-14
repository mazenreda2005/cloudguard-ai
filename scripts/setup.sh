#!/usr/bin/env bash
# Create .env with random secrets on Linux or macOS. Does not overwrite an existing file.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ -e .env ]; then
  echo '.env already exists; nothing was changed.'
  exit 0
fi
umask 077
# URL-safe, because the database password becomes part of a connection URL.
secret() { head -c 24 /dev/urandom | base64 | tr '+/' '-_'; }
while IFS= read -r line || [ -n "$line" ]; do
  case "$line" in
    POSTGRES_PASSWORD= | BOOTSTRAP_ADMIN_PASSWORD=) printf '%s%s\n' "$line" "$(secret)" ;;
    *) printf '%s\n' "$line" ;;
  esac
done < <(tr -d '\r' < .env.example) > .env
echo 'Created .env. The administrator sign-in is under BOOTSTRAP_ADMIN_EMAIL and BOOTSTRAP_ADMIN_PASSWORD.'
echo 'Next: docker compose up -d --build'
