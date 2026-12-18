#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
INSTANCE="$(realpath "$1")"
ENV="$INSTANCE/.env"
test -f "$ENV"
read_key(){ sed -n "s/^$1=//p" "$ENV"; }
bash "$ROOT/scripts/ctl.sh" "$INSTANCE" config --quiet
bash "$ROOT/scripts/ctl.sh" "$INSTANCE" ps
BASE="http://$(read_key BIND_IP):$(read_key DASH_PORT)"
curl -fsS --retry 10 --retry-all-errors --retry-delay 1 "$BASE/healthz"
curl -fsS --max-time 30 "$BASE/api/status" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(json.dumps(d,indent=2)); sys.exit(any(a["state"]=="unavailable" for a in d["apps"]))'
# A fresh music installation is not ready for removal until its dedicated
# non-root worker can access the library and read the Navidrome index.
if [[ ",$(read_key COMPOSE_PROFILES)," == *,music,* ]] &&
   grep -qx '  jobbi-quarantine:' "$INSTANCE/deployment/compose.yaml" &&
   python3 - "$ROOT" "$INSTANCE" <<'PYCODE'
import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1]+'/scripts')
from service_disabled import read
sys.exit(1 if 'music' in read(Path(sys.argv[2])) else 0)
PYCODE
then
  worker="$(bash "$ROOT/scripts/ctl.sh" "$INSTANCE" ps -q jobbi-quarantine)"
  [[ "$worker" =~ ^[a-f0-9]{12,64}$ ]] || exit 1
  test "$(docker inspect --format '{{.State.Health.Status}}' "$worker")" = healthy
fi
echo "HTTP reachability and enabled music storage worker readiness only; complete docs/HANDOFF.md."
