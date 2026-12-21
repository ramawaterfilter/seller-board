#!/usr/bin/env bash
# Pull-based deploy for the office WSL server (docs/runbooks/server-wsl.md, "Pipeline").
# Run by deploy/rci-deploy.timer every 2 minutes. Redeploys only when origin/<branch> moved;
# idle runs exit in well under a second. Health gate on /api/v1/healthz; on failure the previous
# commit is restored and redeployed (migrations are additive-only, so old code runs on the new
# schema). No GitHub runner, no inbound ports: the server pulls.
#
# Environment (set in the systemd unit or when running by hand):
#   DEPLOY_DIR      repository checkout (default: $HOME/rci)
#   DEPLOY_BRANCH   branch to follow (default: main)
#   HEALTH_URL      URL checked after start (default: http://127.0.0.1:8080/api/v1/healthz)
#   HEALTH_TIMEOUT  seconds to wait for a healthy answer (default: 90)
#   FORCE=1         deploy even when already at origin/<branch> (e.g. after editing server.env)
set -euo pipefail

cd "${DEPLOY_DIR:-$HOME/rci}"
BRANCH="${DEPLOY_BRANCH:-main}"
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:8080/api/v1/healthz}"
HEALTH_TIMEOUT="${HEALTH_TIMEOUT:-90}"
COMPOSE=(docker compose --env-file deploy/server.env -f deploy/docker-compose.server.yml)

log() { echo "$(date -Is) $*"; }

git fetch --quiet origin "$BRANCH"
current="$(git rev-parse @)"
target="$(git rev-parse "origin/$BRANCH")"
if [ "$current" = "$target" ] && [ "${FORCE:-0}" != "1" ]; then
  exit 0
fi
# A commit that failed the health gate is not retried every 2 minutes; it waits for main to
# move (or FORCE=1). .tmp/ is git-ignored, so git reset --hard leaves the marker alone.
FAILED_MARK=.tmp/deploy-failed-sha
if [ -f "$FAILED_MARK" ] && [ "$(cat "$FAILED_MARK")" = "$target" ] && [ "${FORCE:-0}" != "1" ]; then
  exit 0
fi

[ -f deploy/server.env ] || { log "ERROR deploy/server.env missing; see deploy/server.env.example"; exit 1; }

up_and_check() {
  "${COMPOSE[@]}" up -d --build --remove-orphans
  local waited=0
  until curl -fsS -m 3 "$HEALTH_URL" >/dev/null 2>&1; do
    sleep 5; waited=$((waited + 5))
    if [ "$waited" -ge "$HEALTH_TIMEOUT" ]; then
      return 1
    fi
  done
}

log "deploying $(git rev-parse --short "$target") (from $(git rev-parse --short "$current"))"
git reset --hard --quiet "$target"            # deploy/server.env is git-ignored, untouched

if up_and_check; then
  rm -f "$FAILED_MARK"
  log "deployed $(git rev-parse --short @): $(curl -fsS -m 3 "$HEALTH_URL")"
else
  log "HEALTH GATE FAILED for $(git rev-parse --short @); last api log lines:"
  "${COMPOSE[@]}" logs --tail 30 api migrate 2>&1 | sed 's/^/    /' || true
  mkdir -p .tmp && echo "$target" > "$FAILED_MARK"
  log "rolling back to $(git rev-parse --short "$current") (will not retry $(git rev-parse --short "$target") until main moves)"
  git reset --hard --quiet "$current"
  if up_and_check; then
    log "ROLLED BACK to $(git rev-parse --short @) and healthy"
  else
    log "ROLLBACK ALSO UNHEALTHY; manual action needed"
  fi
  exit 1
fi

# Keep disk in check without touching other projects' running images: dangling layers and the
# build cache beyond 10 GB only.
docker image prune -f >/dev/null
docker builder prune -f --keep-storage 10GB >/dev/null
log "deploy done"
