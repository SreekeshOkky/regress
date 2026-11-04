#!/usr/bin/env bash
# Tear down the version started by up.sh (cwd = $WORKTREE).
set -uo pipefail
cd "$WORKTREE"
docker compose down --remove-orphans >/dev/null 2>&1 || true
PROJECT_ID="$(sed -n 's/^project_id *= *"\(.*\)"/\1/p' supabase/config.toml)"
supabase stop --no-backup --project-id "$PROJECT_ID" >/dev/null 2>&1 || true
echo "Stopped Nirman ($(basename "$WORKTREE"))"
