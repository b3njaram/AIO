#!/usr/bin/env bash
# Update an existing isolated Business Docker preview, retaining its bind mount.
# The private Fleet HTTPS address comes from the host's Tailscale identity.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
mapfile -t containers < <(docker ps -q --filter publish=8791)
if (( ${#containers[@]} != 1 )); then
  echo "Expected exactly one running Business preview container on port 8791." >&2
  exit 1
fi
container="${containers[0]}"
project="$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "$container")"
service="$(docker inspect -f '{{index .Config.Labels "com.docker.compose.service"}}' "$container")"
account="$(docker inspect -f '{{.Config.User}}' "$container")"
data="$(docker inspect -f '{{range .Mounts}}{{if and (eq .Type "bind") (eq .Destination "/demo/.jobbi-no-login-demo")}}{{.Source}}{{end}}{{end}}' "$container")"
if [[ -z "$project" || "$project" == '<no value>' || "$service" != dashboard || ! "$account" =~ ^[0-9]+:[0-9]+$ || ! -d "$data" ]]; then
  echo "The running container does not match the isolated Business preview. No changes made." >&2
  exit 1
fi
export PREVIEW_UID="${account%:*}" PREVIEW_GID="${account#*:}" PREVIEW_DATA="$data"
if [[ -z "${JOBBI_FLEET_ORIGIN:-}" ]]; then
  JOBBI_FLEET_ORIGIN="$(tailscale status --json | python3 -c '
import json, re, sys
name = json.load(sys.stdin).get("Self", {}).get("DNSName", "").rstrip(".")
if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)*\.ts\.net", name):
    sys.exit("Tailscale DNS name unavailable. Set JOBBI_FLEET_ORIGIN to the working private HTTPS origin.")
print("https://" + name + ":8795")
')"
fi
# Validate before recreating the running container, including explicit overrides.
python3 - "$JOBBI_FLEET_ORIGIN" <<'PY'
import re, sys
if not re.fullmatch(r"https://[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)*\.ts\.net:8795",sys.argv[1]):
    sys.exit("Expected the exact Fleet HTTPS Tailscale origin on port 8795.")
PY
export JOBBI_FLEET_ORIGIN
docker compose -p "$project" -f "$ROOT/business/dashboard/compose.preview.yaml" up -d --build --wait dashboard
curl -fsS http://127.0.0.1:8791/api/init | python3 -c '
import json, os, sys
origin = json.load(sys.stdin).get("fleet_origin")
if origin != os.environ["JOBBI_FLEET_ORIGIN"]:
    sys.exit("Business did not report the expected Fleet URL.")
print("Verified Fleet link: " + origin + "/")
'
