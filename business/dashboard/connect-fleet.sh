#!/usr/bin/env bash
# Link real Fleet records to the authenticated local Business service only.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
[[ "$ROOT" =~ ^/[a-zA-Z0-9_./-]+$ ]] || { echo 'Use a checkout without spaces.' >&2; exit 1; }
mapfile -t fleet < <(docker ps -q --filter publish=8795)
[[ ${#fleet[@]} == 1 ]] || { echo 'Expected one running Fleet container on 8795.' >&2; exit 1; }
[[ "$(docker inspect -f '{{index .Config.Labels "com.docker.compose.service"}}' "${fleet[0]}")" == fleet ]] || { echo 'This is not the Fleet container.' >&2; exit 1; }
directory="$(docker inspect -f '{{range .Mounts}}{{if and (eq .Type "bind") (eq .Destination "/data")}}{{.Source}}{{end}}{{end}}' "${fleet[0]}")"
db="$directory/fleet.sqlite3"
[[ -n "$directory" && "$db" =~ ^/[a-zA-Z0-9_./-]+$ && -f "$db" && -r "$db" ]] || { echo 'Fleet database must be readable by the authenticated Business service account. No permissions changed.' >&2; exit 1; }
host="$(tailscale status --json | python3 -c 'import json,re,sys; n=json.load(sys.stdin).get("Self",{}).get("DNSName","").rstrip("."); assert re.fullmatch(r"[a-z0-9.-]+\.ts\.net",n),"Missing private DNS name"; print(n)')"
port=8790
origin="https://$host:$port"
fleet_origin="https://$host:8795"
# Refuse to overwrite an unrelated Serve rule or any public Funnel listener.
tailscale serve status --json | python3 -c '
import json,sys
d=json.load(sys.stdin) or {}; host=sys.argv[1]; port=sys.argv[2]
for h,enabled in (d.get("AllowFunnel") or {}).items():
    if enabled and h.endswith(":"+port):sys.exit("Disable public Funnel on the Business port first.")
for h,entry in (d.get("Web") or {}).items():
    if h.endswith(":"+port):
        handlers=entry.get("Handlers",{})
        if h!=host+":"+port or set(handlers)!={"/"} or handlers["/"].get("Proxy")!="http://127.0.0.1:"+port:
            sys.exit("Existing Serve route on Business port is not the expected private service. No changes made.")
if port in (d.get("TCP") or {}) and not (d.get("TCP") or {})[port].get("HTTPS"):
    sys.exit("Existing non-HTTPS Serve listener on Business port. No changes made.")
' "$host" "$port"
py="$HOME/.local/share/jobbi-business/sourcing-venv/bin/python"
[[ -x "$py" ]] || { echo 'Install the authenticated Business service dependencies first.' >&2; exit 1; }
"$py" -c 'import reportlab' || "$py" -m pip install 'reportlab==4.4.9'
"$py" - "$db" "$ROOT/business/dashboard" <<'PY'
import sys
sys.path.insert(0,sys.argv[2])
import fleet_sync
fleet_sync.inventory(sys.argv[1])
print("Verified read-only Fleet inventory.")
PY
# Never copy the no-login demo ledger or its credentials; initialize only the actual service.
if ! systemctl --user cat jobbi-business.service >/dev/null 2>&1; then
    bash "$ROOT/business/dashboard/install-service.sh"
fi
bash "$ROOT/business/dashboard/start.sh" --init
umask 077
drop="$HOME/.config/systemd/user/jobbi-business.service.d"
mkdir -p "$drop"
cat > "$drop/60-fleet-sync.conf" <<EOF
[Service]
Environment="JOBBI_FLEET_DB=$db"
Environment="JOBBI_FLEET_ORIGIN=$fleet_origin"
ExecStart=
ExecStart=/bin/bash $ROOT/business/dashboard/start.sh --port $port --allow-origin $origin
EOF
systemctl --user daemon-reload
systemctl --user enable --now jobbi-business.service
systemctl --user restart jobbi-business.service
for i in {1..20}; do
    code="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$port/api/workspace" || true)"
    [[ "$code" == 401 ]] && break
    sleep 1
done
[[ "$code" == 401 ]] || { echo 'Authenticated Business did not return 401 without credentials; no Serve changes made.' >&2; exit 1; }
# Verify private authenticated synchronization without printing credentials.
"$py" - "$port" <<'PY'
import base64,json,sys,urllib.request
from pathlib import Path
p=(Path.home()/'.config/jobbi-business/dashboard-password').read_text().strip()
auth='Basic '+base64.b64encode(('owner:'+p).encode()).decode()
url='http://127.0.0.1:'+sys.argv[1]+'/api/workspace'
with urllib.request.urlopen(urllib.request.Request(url,headers={'Authorization':auth}),timeout=15) as r:
    data=json.load(r)
if data['fleet_status']!='connected':sys.exit('Fleet synchronization failed; no Serve changes made.')
print(f"Fleet synchronized: {len([x for x in data['fleet'] if not x['removed']])} active appliance(s).")
PY
sudo tailscale serve --bg --https="$port" "http://127.0.0.1:$port"
echo "Open authenticated Business: $origin/"
echo "Username: owner. Existing password remains in ~/.config/jobbi-business/dashboard-password."
echo "The isolated no-login preview on 8791 was not connected or deleted."
