#!/usr/bin/env bash
# Nightly backup of the RCI server stack (docs/runbooks/server-wsl.md, "Pipeline").
# Run by deploy/rci-backup.timer. Writes a compressed pg_dump and a tarball of the secrets
# volume (auth key, encrypted Shopify credentials) to BACKUP_DIR and keeps KEEP_DAYS days.
# BACKUP_DIR should be outside the WSL VM, i.e. on the Windows drive (/mnt/c/...), so a broken
# VM or Docker volume does not take the backups with it. Restore test monthly (runbook).
#
#   DEPLOY_DIR   repository checkout (default: $HOME/rci)
#   BACKUP_DIR   target folder (default: /mnt/c/Backups/rci)
#   KEEP_DAYS    retention in days (default: 14)
set -euo pipefail

cd "${DEPLOY_DIR:-$HOME/rci}"
BACKUP_DIR="${BACKUP_DIR:-/mnt/c/Backups/rci}"
KEEP_DAYS="${KEEP_DAYS:-14}"
STAMP="$(date +%Y%m%d-%H%M%S)"
COMPOSE=(docker compose --env-file deploy/server.env -f deploy/docker-compose.server.yml)

mkdir -p "$BACKUP_DIR"

# Database: custom format (pg_restore), compressed, run inside the postgres container.
"${COMPOSE[@]}" exec -T postgres pg_dump -U rci -d rci -Fc > "$BACKUP_DIR/rci-db-$STAMP.dump"

# Secrets volume (/app/.tmp of the api container): auth-secrets.json, connector-secrets/.
"${COMPOSE[@]}" exec -T api tar -C /app -czf - .tmp > "$BACKUP_DIR/rci-secrets-$STAMP.tgz"
chmod 600 "$BACKUP_DIR/rci-secrets-$STAMP.tgz"

echo "$(date -Is) wrote $BACKUP_DIR/rci-db-$STAMP.dump ($(du -h "$BACKUP_DIR/rci-db-$STAMP.dump" | cut -f1)) and rci-secrets-$STAMP.tgz"

# Retention.
find "$BACKUP_DIR" -name 'rci-db-*.dump' -type f -mtime "+$KEEP_DAYS" -delete
find "$BACKUP_DIR" -name 'rci-secrets-*.tgz' -type f -mtime "+$KEEP_DAYS" -delete

# Restore (fresh database): see docs/runbooks/server-wsl.md section 3; the dump replaces the
# pg_dump taken on the PC there.
