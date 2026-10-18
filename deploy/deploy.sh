#!/usr/bin/env bash
# Deploy the API stack to EC2: the pushed commit is checked out, the API image rebuilt and
# api, prometheus and grafana recreated. MLflow, Postgres and Redis are left running.
# Prometheus, Grafana and API volumes are copied to ~/antara-predeploy first; if the new API
# fails its health check, the previous image and commit are restored.
#
#   deploy/deploy.sh [--ref BRANCH] [--add-user EMAIL] [--dry-run]
#
# Needs ANTARA_DEPLOY_HOST, ANTARA_DEPLOY_KEY, ANTARA_DEPLOY_DIR and ANTARA_PUBLIC_API
# (see .env.example); deploy/.env is read when present and is git-ignored.
# --add-user takes the password from ANTARA_NEW_USER_PASSWORD, or prompts.
set -euo pipefail

if [[ -f "$(dirname "$0")/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  . "$(dirname "$0")/.env"
  set +a
fi

HOST="${ANTARA_DEPLOY_HOST:?set ANTARA_DEPLOY_HOST, e.g. user@server}"
KEY="${ANTARA_DEPLOY_KEY:?set ANTARA_DEPLOY_KEY to the SSH key path}"
DIR="${ANTARA_DEPLOY_DIR:?set ANTARA_DEPLOY_DIR to the checkout path under the server home}"
PUBLIC="${ANTARA_PUBLIC_API:?set ANTARA_PUBLIC_API to the public API URL}"
MIN_FREE_GB=4

ref="$(git rev-parse --abbrev-ref HEAD)"
add_user=""
dry=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --ref) ref="$2"; shift 2 ;;
    --add-user) add_user="$2"; shift 2 ;;
    --dry-run) dry=1; shift ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done

say() { printf '\033[1m==> %s\033[0m\n' "$*"; }
die() { printf '\033[31merror:\033[0m %s\n' "$*" >&2; exit 1; }

say "Checking $ref is pushed"
sha="$(git ls-remote origin "refs/heads/$ref" | cut -f1)"
[[ -n "$sha" ]] || die "origin has no branch $ref; push it first"
if [[ "$ref" == "$(git rev-parse --abbrev-ref HEAD)" && "$sha" != "$(git rev-parse HEAD)" ]]; then
  die "local $ref differs from origin/$ref; push or pull first"
fi
echo "deploying ${sha:0:7} ($ref) to $HOST"

ssh_() { ssh -i "$KEY" -o BatchMode=yes -o ConnectTimeout=15 "$HOST" "$@"; }

ssh_ bash -s -- "$DIR" "$ref" "$sha" "$MIN_FREE_GB" "$dry" <<'REMOTE'
set -euo pipefail
dir="$1" ref="$2" sha="$3" min_free="$4" dry="$5"
cd "$HOME/$dir"
compose() { sudo -n docker compose -f docker-compose.yml -f docker-compose.prod.yml "$@"; }
health() {
  for _ in $(seq 60); do
    curl -sf http://127.0.0.1:8100/health >/dev/null && return 0
    sleep 3
  done
  return 1
}

[[ -z "$(git status --porcelain --untracked-files=no)" ]] || { echo "tracked files changed on the server; aborting"; git status --short; exit 1; }
free=$(df -BG --output=avail / | tail -1 | tr -dc 0-9)
echo "disk free: ${free} GB"
(( free >= min_free )) || { echo "need ${min_free} GB free to build; aborting"; exit 1; }
prev=$(git rev-parse HEAD)
echo "server is on ${prev:0:7}"

if ! grep -q '^ANTARA_JWT_SECRET=' .env; then
  if [[ "$dry" == 1 ]]; then
    echo "would add ANTARA_JWT_SECRET to .env"
  else
    echo "ANTARA_JWT_SECRET=$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')" >> .env
    echo "added ANTARA_JWT_SECRET to .env"
  fi
fi
[[ "$dry" == 1 ]] && { echo "dry run: stopping before any change"; exit 0; }

git fetch -q origin "$ref"
[[ "$(git rev-parse FETCH_HEAD)" == "$sha" ]] || { echo "origin/$ref moved during deploy; rerun"; exit 1; }
snap="$HOME/antara-predeploy/$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$snap"
sudo -n docker exec antara-prometheus tar czf - -C /prometheus . > "$snap/prometheus-data.tgz"
sudo -n docker exec antara-grafana tar czf - -C /var/lib/grafana . > "$snap/grafana-data.tgz"
sudo -n docker exec antara-api tar czf - -C /outputs . > "$snap/api-outputs.tgz"
echo "volumes copied to $snap ($(du -sh "$snap" | cut -f1))"

sudo -n docker tag antara-api:latest antara-api:rollback
git checkout -q --detach "$sha"

echo "building API image"
compose build -q api
# Recreated every time: git replaces the files they bind-mount, so old mounts would go stale.
compose up -d --no-deps api
compose up -d --no-deps --force-recreate prometheus grafana

if health; then
  echo "API healthy on ${sha:0:7}"
  echo "previous image kept as antara-api:rollback"
else
  echo "API failed its health check; rolling back to ${prev:0:7}"
  sudo -n docker logs --tail 40 antara-api || true
  git checkout -q "$prev"
  sudo -n docker tag antara-api:rollback antara-api:latest
  compose up -d --no-deps api prometheus grafana
  health && echo "rolled back" || echo "rollback also unhealthy; check the server"
  exit 1
fi
REMOTE

[[ "$dry" == 1 ]] && exit 0

if [[ -n "$add_user" ]]; then
  say "Creating account $add_user"
  if [[ -n "${ANTARA_NEW_USER_PASSWORD:-}" ]]; then
    printf '%s\n%s\n' "$ANTARA_NEW_USER_PASSWORD" "$ANTARA_NEW_USER_PASSWORD" |
      ssh_ "sudo -n docker exec -i antara-api uv run --no-dev antara user add '$add_user'"
  else
    ssh -t -i "$KEY" "$HOST" "sudo -n docker exec -it antara-api uv run --no-dev antara user add '$add_user'"
  fi
fi

say "Checking $PUBLIC"
curl -sf "$PUBLIC/health" && echo
curl -sf "$PUBLIC/v1/config" -o /dev/null && echo "config ok"
code=$(curl -s -o /dev/null -w '%{http_code}' "$PUBLIC/v1/model/info")
[[ "$code" == 401 ]] && echo "auth on: /v1/model/info answers 401 without a token" || echo "warning: /v1/model/info answered $code without a token"
