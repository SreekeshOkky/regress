#!/usr/bin/env bash
# Bring up one Nirman version from its git worktree (cwd = $WORKTREE).
# Called by regress/provision/git_target.py with REGRESS_USER / REGRESS_PASS set.
#
# The worktree is patched (never committed) so this stack does not collide with other
# local projects:
#   - Supabase runs on its own port range (SUPABASE_PORT_BASE, default 55320..55329)
#     instead of the default 54321..54329.
#   - The API container's host port 8000 is not published (nginx proxies /api inside compose).
#   - The web app is published on WEB_PORT (default 8080).
set -euo pipefail
cd "$WORKTREE"

BASE="${SUPABASE_PORT_BASE:-55320}"
WEB_PORT="${WEB_PORT:-8080}"
API_PORT=$((BASE + 1))
PROJECT_ID="$(sed -n 's/^project_id *= *"\(.*\)"/\1/p' supabase/config.toml)"

# One version at a time: stop the stack left by the previous version so this
# worktree's migrations are the ones applied.
supabase stop --no-backup --project-id "$PROJECT_ID" >/dev/null 2>&1 || true
for p in "$WEB_PORT" "$API_PORT" "$((BASE + 2))"; do
  if lsof -iTCP:"$p" -sTCP:LISTEN >/dev/null 2>&1; then
    echo "Port $p is busy. Free it or set WEB_PORT / SUPABASE_PORT_BASE in apps/nirman/profile.yaml (git.env)." >&2
    exit 1
  fi
done

# --- move Supabase to its own ports (patch supabase/config.toml in the worktree) ---
python3 - "$BASE" <<'PY'
import re, sys
base = int(sys.argv[1])
want = {
    "api": {"port": base + 1},
    "db": {"port": base + 2, "shadow_port": base},
    "studio": {"port": base + 3},
    "inbucket": {"port": base + 4},
    "analytics": {"port": base + 7},
    "db.pooler": {"port": base + 9},
}
path = "supabase/config.toml"
text = open(path).read()
for section, keys in want.items():
    header = re.search(rf"^\[{re.escape(section)}\]\s*$", text, re.M)
    if not header:
        text += f"\n[{section}]\n" + "".join(f"{k} = {v}\n" for k, v in keys.items())
        continue
    start = header.end()
    nxt = re.search(r"^\[", text[start:], re.M)
    end = start + nxt.start() if nxt else len(text)
    body = text[start:end]
    for k, v in keys.items():
        if re.search(rf"^{k}\s*=", body, re.M):
            body = re.sub(rf"^{k}\s*=.*$", f"{k} = {v}", body, flags=re.M)
        else:
            body = f"\n{k} = {v}" + body
    text = text[:start] + body + text[end:]
open(path, "w").write(text)
PY

# --- compose override: API talks to the moved Supabase; don't publish :8000 ---
cat > docker-compose.override.yml <<YML
services:
  web:
    ports: !override
      - "${WEB_PORT}:80"
  api:
    ports: !reset []
    environment:
      SUPABASE_URL: http://host.docker.internal:${API_PORT}
YML

# Turn every feature on so all pages exist in both versions; deploy-local.sh keeps these lines.
cat > .env <<ENV
VITE_BRAND_NAME=Nirmanam
FEATURE_FLAGS={"audit_log": true, "categories": true, "notes": true, "signup": true, "scan": true}
ENV

BUILDER_EMAIL="$REGRESS_USER" BUILDER_PASSWORD="$REGRESS_PASS" BUILDER_NAME="Regression Builder" \
  ./scripts/deploy-local.sh
