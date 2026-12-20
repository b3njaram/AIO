#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
INSTANCE="$(realpath "$1")"
if [[ "${2:-}" == "--resume" && -e "$INSTANCE/.production-cutover.json" ]]; then INSTANCE="$(python3 "$ROOT/scripts/active_instance.py" "$INSTANCE")"; fi
[[ ! -e "$INSTANCE/.production-hold.json" ]] || { echo "Retained production instance is held" >&2; exit 1; }
if [[ "${2:-}" != "--resume" ]]; then DEST="$(realpath "$2")"; else DEST=""; fi
[[ -f "$INSTANCE/.env" ]] || exit 1
python3 "$ROOT/scripts/storage_client.py" "$INSTANCE"
if [[ -n "$DEST" ]]; then python3 "$ROOT/scripts/storage_client.py" independent "$DEST"; fi
umask 077
PROJECT="$(sed -n 's/^COMPOSE_PROJECT_NAME=//p' "$INSTANCE/.env")"
[[ "$PROJECT" =~ ^jobbi-[a-z0-9-]+$ ]] || exit 1
# Serialize direct and scheduled backups before inspecting or stopping services.
exec {backup_lock}>"$INSTANCE/.backup.lock"
flock -n "$backup_lock" || { echo 'Backup already running for this instance' >&2; exit 1; }
ctl(){ bash "$ROOT/scripts/ctl.sh" "$INSTANCE" "$@"; }
JOURNAL="$INSTANCE/.backup-running-services"
resume_services(){
  if [[ -e "$INSTANCE/.upgrade-hold.json" ]]; then
    echo "Upgrade hold exists; refusing to resume source automatically" >&2
    return 1
  fi
  local -a services
  mapfile -t services < "$JOURNAL"
  (( ${#services[@]} )) || return 1
  for service in "${services[@]}"; do [[ "$service" =~ ^[a-z0-9][a-z0-9-]*$ ]] || return 1; done
  ctl start "${services[@]}" && rm -- "$JOURNAL"
}
if [[ "${2:-}" == "--resume" ]]; then
  [[ ! -e "$INSTANCE/.app-update-intent.json" ]] || { echo "Update pending; resume from owner tools" >&2; exit 1; }
  [[ -f "$JOURNAL" ]] || { echo 'No interrupted backup to resume'; exit 0; }
  resume_services
  exit
fi
[[ ! -e "$INSTANCE/.app-update-intent.json" || "${3:-}" == "--hold-for-update" ]] || { echo "Application update pending" >&2; exit 1; }
[[ ! -e "$INSTANCE/.upgrade-hold.json" ]] || { echo "Upgrade hold active; do not back up or restart original until reconciled" >&2; exit 1; }
# Validate generated optional configuration before Docker or downtime.
python3 "$ROOT/scripts/optional_recovery.py" "$INSTANCE"
if [[ -e "$INSTANCE/deployment/pilot-media.json" ]]; then
  if [[ $# -eq 2 ]]; then set -- "$1" "$2" --all-images; fi
  [[ "${3:-}" == "--all-images" || "${3:-}" == "--hold-for-update" ]] || { echo "Optional-service staging upgrade requires separate qualification" >&2; exit 1; }
fi
if [[ -e "$INSTANCE/.optional-recovery.json" ]]; then
  python3 - "$INSTANCE/.optional-recovery.json" <<'PY'
import json,sys
from pathlib import Path
p=Path(sys.argv[1])
if p.is_symlink() or json.loads(p.read_text()).get('state')!='production-active':raise SystemExit('Recovered media requires reviewed production activation')
PY
fi
[[ ! -e "$JOURNAL" ]] || { echo 'Interrupted backup. Inspect the instance, then run backup.sh INSTANCE --resume.' >&2; exit 1; }
[[ -d "$DEST" && "$DEST" != "$INSTANCE" && "$DEST" != "$INSTANCE/"* && "$INSTANCE" != "$DEST/"* ]] || { echo 'Separate backup directory required'; exit 1; }
# For a managed drive, retain and recheck its approved mount fingerprint.
# A disconnected disk must never turn into a directory on the OS filesystem.
managed_identity="$(python3 "$ROOT/scripts/backup_drive_client.py" "$DEST")"
check_destination(){
  if [[ -n "$managed_identity" ]]; then
    python3 "$ROOT/scripts/backup_drive_client.py" "$DEST" "$managed_identity" >/dev/null
  fi
}
check_destination
helper="$(python3 "$ROOT/scripts/offline_kit.py" "$INSTANCE")"
pull_flags=()
if [[ "$helper" == sha256:* ]]; then pull_flags=(--pull never); fi
OUT="$DEST/$PROJECT-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir "$OUT"
# Preserve the actual running/stopped image identities, not merely mutable tags.
python3 "$ROOT/scripts/release-inventory.py" "$INSTANCE" --record >/dev/null
# Capture non-pullable image IDs before interrupting customer services. Registry
# images are referenced by immutable digest in the backed-up inventory.
image_file=local-images.tar.gz
image_options=()
hold=false
if [[ "${3:-}" == "--hold-for-update" ]]; then
  [[ -f "$INSTANCE/.app-update-intent.json" ]] || { echo "Missing update transaction" >&2; exit 1; }
  hold=true
  image_file=all-images.tar.gz
  image_options=(--all-images)
elif [[ "${3:-}" == "--hold-for-upgrade" ]]; then
  python3 - "$INSTANCE" "$DEST" <<'PY'
import json,subprocess,sys
from pathlib import Path
i,b=map(Path,sys.argv[1:]);root=Path(subprocess.check_output(['docker','info','--format','{{.DockerRootDir}}'],text=True).strip())
if b.stat().st_dev in (i.stat().st_dev,root.stat().st_dev):sys.exit('Independent backup filesystem required for upgrade hold')
if (i/'.private-serve.json').exists() or any(a.get('url') for a in json.loads((i/'dashboard.json').read_text())['apps']):sys.exit('Disable private routes and restore local origins before holding source')
PY
  hold=true
  image_file=all-images.tar.gz
  image_options=(--all-images)
elif [[ "${3:-}" == "--all-images" ]]; then
  image_file=all-images.tar.gz
  image_options=(--all-images)
elif [[ $# -ne 2 ]]; then
  echo 'Usage: backup.sh INSTANCE DEST [--all-images|--hold-for-upgrade]' >&2; exit 2
fi
IMAGE_LIST="$(python3 "$ROOT/scripts/recovery_images.py" "$INSTANCE/image-inventory.json" "${image_options[@]}")"
if [[ -n "$IMAGE_LIST" ]]; then
  mapfile -t LOCAL_IMAGES <<< "$IMAGE_LIST"
  check_destination
  docker image save "${LOCAL_IMAGES[@]}" | gzip -1 > "$OUT/$image_file"
  check_destination
fi
SERVICES="$(ctl ps --status running --services)"
mapfile -t RUNNING <<< "$SERVICES"
PYTHONPATH="$ROOT/scripts" python3 - "$INSTANCE" "${RUNNING[@]}" <<'PY_GUARD'
import sys
from pathlib import Path
from service_disabled import read, ALL_GROUPS as GROUPS
if any(GROUPS[group] & set(sys.argv[2:]) for group in read(Path(sys.argv[1]))):
    sys.exit('Disabled application still running; reconcile disable before backup')
PY_GUARD
[[ -n "$SERVICES" ]] || { echo 'No running services'; exit 1; }
(( ${#RUNNING[@]} )) || { echo "No running services"; exit 1; }
restart_on_exit(){
  local status=$?
  trap - EXIT
  if [[ -e "$JOURNAL" ]] && ! resume_services; then
    echo 'Restart failed; inspect instance immediately' >&2
    exit 1
  fi
  exit "$status"
}
printf '%s\n' "${RUNNING[@]}" > "$JOURNAL.tmp"
mv "$JOURNAL.tmp" "$JOURNAL"
trap restart_on_exit EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
check_destination
if [[ "${3:-}" == "--hold-for-update" ]]; then
  python3 "$ROOT/scripts/release_updates.py" --hold-source "$INSTANCE" "${RUNNING[@]}"
fi
ctl stop "${RUNNING[@]}"
check_destination
docker run --rm "${pull_flags[@]}" --network none -v "$INSTANCE:/src:ro" -v "$OUT:/backup:rw" "$helper" sh -c 'cd /src; set -- .env dashboard.json data; for p in release.json deployment onboarding.json image-inventory.json .pilot-options.json .owner-console.json .service-disabled.json .service-uninstalled.json; do if test -e "$p"; then set -- "$@" "$p"; fi; done; tar czf /backup/instance.tar.gz "$@"'
VOLUMES="$(docker volume ls -q --filter "label=com.docker.compose.project=$PROJECT")"
while IFS= read -r volume; do
  [[ -n "$volume" ]] || continue
  [[ "$volume" == "$PROJECT"_* ]] || { echo "Unexpected volume"; exit 1; }
  check_destination
  docker run --rm "${pull_flags[@]}" --network none -v "$volume:/src:ro" -v "$OUT:/backup:rw" "$helper" sh -c 'tar czf "/backup/$1.tar.gz" -C /src .' sh "$volume"
done <<< "$VOLUMES"
python3 - "$ROOT" "$OUT" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0,str(Path(sys.argv[1]) / "scripts"))
from restore import validate_archive
out=Path(sys.argv[2])
# An archive with unsupported paths must never receive a completion manifest.
for path in out.glob("*.tar.gz"):
    if path.name in ("all-images.tar.gz","local-images.tar.gz"):continue
    validate_archive(path,path.name=="instance.tar.gz",optional=(out/"all-images.tar.gz").is_file())
PY
check_destination
(cd "$OUT" && sha256sum ./*.tar.gz > SHA256SUMS.tmp && sha256sum -c SHA256SUMS.tmp)
if [[ -n "$managed_identity" ]]; then sync -f "$OUT"; fi
check_destination
mv "$OUT/SHA256SUMS.tmp" "$OUT/SHA256SUMS"
if [[ -n "$managed_identity" ]]; then sync -f "$OUT"; check_destination; fi
if $hold; then
  # Record the exact originally running services and completed archive. Keep
  # the normal interrupted-backup journal until the hold is safely recorded.
  python3 - "$INSTANCE" "$OUT" "${3:-}" <<'PY'
import json,os,sys
from pathlib import Path
i=Path(sys.argv[1]);b=Path(sys.argv[2]);journal=i/'.backup-running-services'
p=i/'.upgrade-hold.json';tmp=i/'.upgrade-hold.tmp'
with tmp.open('x') as out:
    json.dump({'state':'held','backup':str(b),'services':journal.read_text().splitlines(),**({'update':True} if sys.argv[3]=='--hold-for-update' else {})},out)
    out.flush();os.fsync(out.fileno())
os.replace(tmp,p)
PY
  rm -- "$JOURNAL"
else
  resume_services
fi
echo "Backup: $OUT (contains secrets; encrypt and test restoration on separate host)"
