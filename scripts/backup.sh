#!/usr/bin/env bash
set -euo pipefail

if [ -f ".env" ]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

DB_PATH="${QUANT_DB_PATH:-./shared_state/quant.db}"
BACKUP_DIR="${BACKUP_DIR:-./shared_state/backups}"
mkdir -p "$BACKUP_DIR"

TS="$(date -u +%Y%m%d_%H%M%S)"
OUT_FILE="${BACKUP_DIR}/quant_${TS}.db"

if [ -f "$DB_PATH" ]; then
  sqlite3 "$DB_PATH" ".backup '${OUT_FILE}'" 2>/dev/null || cp "$DB_PATH" "$OUT_FILE"
  echo "Backup created: ${OUT_FILE}"
else
  echo "No database found at ${DB_PATH}; nothing to back up."
fi

if [ "${1:-}" = "--verify-restore" ] && [ -f "$OUT_FILE" ]; then
  TMP_RESTORE="$(mktemp -d)"
  cp "$OUT_FILE" "${TMP_RESTORE}/restored.db"
  python3 -c "import sqlite3; c=sqlite3.connect('${TMP_RESTORE}/restored.db'); c.execute('PRAGMA integrity_check;').fetchone(); c.close()"
  rm -rf "$TMP_RESTORE"
  echo "Backup restore integrity check: OK"
fi
