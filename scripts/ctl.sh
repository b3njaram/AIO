#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
INSTANCE="$(realpath "$1")"; shift
test -f "$INSTANCE/.env" || { echo "Instance .env not found" >&2; exit 1; }
PROJECT="$(sed -n 's/^COMPOSE_PROJECT_NAME=//p' "$INSTANCE/.env")"
[[ "$PROJECT" =~ ^jobbi-[a-z0-9-]+$ ]] || { echo "Invalid project" >&2; exit 1; }
[[ "$(sed -n 's/^INSTANCE_DIR=//p' "$INSTANCE/.env")" == "$INSTANCE" ]] || { echo "Instance path mismatch" >&2; exit 1; }
# Do not write to an unmounted application directory or run a conflicting
# operation during a storage migration. Read/stop commands remain available.
case "${1:-}" in ps|config|logs|images|stop) ;; *)
  if [[ -f "$ROOT/scripts/storage_client.py" ]]; then
    python3 "$ROOT/scripts/storage_client.py" "$INSTANCE"
  fi ;;
esac
# Production handoff never restarts the retained original.
if [[ -e "$INSTANCE/.production-hold.json" || -L "$INSTANCE/.production-hold.json" ]]; then
  case "${1:-}" in ps|config|logs|images|stop) ;; *) echo 'Retained production project is held; use recovery rollback' >&2; exit 1;; esac
fi
CUTOVER=false
if [[ -e "$INSTANCE/.cutover-candidate.json" ]]; then
  candidate_state="$(python3 - "$INSTANCE/.cutover-candidate.json" <<'PY'
import json,sys
from pathlib import Path
p=Path(sys.argv[1])
if p.is_symlink() or p.stat().st_size>131072:raise SystemExit('Invalid candidate record')
print(json.loads(p.read_text())['state'])
PY
)"
  if [[ "${1:-}" == --cutover-start ]]; then
    [[ "$#" == 1 && "$candidate_state" =~ ^(trial|publishing|active)$ && -f "$INSTANCE/deployment/recovery-images.json" ]] || exit 1
    CUTOVER=true
    set -- up -d --no-recreate --no-build --pull never
  elif [[ "$candidate_state" != active ]]; then
    case "${1:-}" in config|ps|images|logs|create|stop) ;;
      rm) [[ "${2:-}" == -f && -f "$INSTANCE/.service-uninstalled.json" ]] || exit 1 ;; *) echo 'Restored candidate is held; use production cutover' >&2; exit 1;; esac
  fi
elif [[ "${1:-}" == --cutover-start ]]; then
  echo 'Missing cutover candidate' >&2; exit 1
fi
# The held source is not an ordinary running appliance. Read/stop/cleanup
# remain available, but normal start or recreation is blocked. This is an
# operator safety guard, not a security boundary against Docker administrators.
if [[ -e "$INSTANCE/.upgrade-hold.json" ]]; then
  case "${1:-}" in
    ps|config|logs|images|stop) ;;
    --resume-held)
      shift
      [[ "${1:-}" == start && $# -gt 1 ]] || { echo 'Explicit held-source recovery requires the original service set' >&2; exit 1; }
      python3 - "$INSTANCE" "${@:2}" <<'PY'
import json,sys
from pathlib import Path
i=Path(sys.argv[1]);h=json.loads((i/'.upgrade-hold.json').read_text())
if h.get('state')!='held' or (i/'.backup-running-services').exists() or sorted(h.get('services',[]))!=sorted(sys.argv[2:]):
    sys.exit('Held source recovery service set or journal mismatch')
PY
      ;;
    *) echo 'Source held for an update; use recovery-center.py rollback after reconciliation' >&2; exit 1 ;;
  esac
fi
# A wholesale start during an interrupted lifecycle may recreate the new
# service before its origin, credentials or retained image can be verified.
# Reconciliation uses explicitly targeted commands. Keep read/stop and the
# owner recovery tools available; never implicitly complete a transaction.
for journal in .service-install-pending.json .service-provider-pending.json .service-route-pending.json .service-config-pending.json; do
  if [[ -e "$INSTANCE/$journal" || -L "$INSTANCE/$journal" ]]; then
    python3 "$ROOT/scripts/service_disabled.py" "$INSTANCE" --pending-start-guard "$@" || {
      echo 'Interrupted application transaction; resume or recover through owner tools before whole-stack startup' >&2
      exit 1
    }
    break
  fi
done
# Prevent a shell variable from accidentally overriding the customer configuration.
while IFS= read -r line; do
  key="$(printf '%s' "$line" | cut -d= -f1)"
  if [[ "$key" =~ ^[A-Z_][A-Z0-9_]*$ ]]; then unset "$key"; fi
done < "$INSTANCE/.env"
unset JOBBI_MUSIC_SCAN_SCHEDULE JOBBI_PHOTO_LOG_LEVEL JOBBI_VAULT_DISABLE_ICONS JOBBI_TASK_PAGE_LIMIT JOBBI_MONITOR_LOG_FORMAT
COMPOSE="$INSTANCE/deployment/compose.yaml"
if [[ ! -f "$COMPOSE" ]]; then
  echo "Legacy pilot: using repository deployment file; freeze it before updating." >&2
  COMPOSE="$ROOT/deploy/compose.yaml"
fi
FILES=(-f "$COMPOSE")
# Explicit opt-in experimental extension, never silently used by exact recovery.
if [[ -e "$INSTANCE/deployment/service-provider-rollback.json" || -L "$INSTANCE/deployment/service-provider-rollback.json" ]]; then
  python3 "$ROOT/scripts/service_provider.py" --verify-rollback-overlay "$INSTANCE"
  FILES+=(-f "$INSTANCE/deployment/service-provider-rollback.json")
elif [[ -f "$INSTANCE/deployment/pilot-media.json" ]]; then
  if [[ -e "$INSTANCE/deployment/recovery-images.json" ]]; then
    [[ -f "$INSTANCE/.optional-recovery.json" && ! -L "$INSTANCE/.optional-recovery.json" ]] || { echo "Missing exact optional recovery journal" >&2; exit 1; }
    if [[ "$CUTOVER" != true && "${candidate_state:-}" != active ]]; then
      case "${1:-}" in
        config|ps|images|logs|create|stop|down) ;;
        rm) [[ "${2:-}" == -f && -f "$INSTANCE/.service-uninstalled.json" ]] || exit 1 ;;
        --activate-recovered)
          shift
          [[ "$#" == 3 && "$1" == up && "$2" == -d && "$3" == --no-build ]] || exit 1
          set -- up -d --no-build --pull never
          ;;
        *) echo "Recovered optional accounts require explicit activation through activate-recovery.py" >&2; exit 1 ;;
      esac
    fi
  fi
  FILES+=(-f "$INSTANCE/deployment/pilot-media.json")
fi
if [[ -f "$INSTANCE/deployment/pilot-network.json" ]]; then
  [[ ! -e "$INSTANCE/deployment/recovery-images.json" ]] || { echo 'Experimental DNS extension is not exact-recovery qualified' >&2; exit 1; }
  FILES+=(-f "$INSTANCE/deployment/pilot-network.json")
fi
if [[ -f "$INSTANCE/deployment/recovery-images.json" ]]; then
  FILES+=(-f "$INSTANCE/deployment/recovery-images.json")
fi
profile_list="$(sed -n 's/^COMPOSE_PROFILES=//p' "$INSTANCE/.env")"
IFS=',' read -r -a profile_names <<< "$profile_list"
PROFILE_ARGS=()
for profile in "${profile_names[@]}"; do
  [[ -z "$profile" ]] && continue
  case "$profile" in
    music|movies|photos|files|passwords|tasks|dns|monitor) ;;
    *) echo "Unsupported Compose profile" >&2; exit 1 ;;
  esac
  PROFILE_ARGS+=(--profile "$profile")
done
if [[ -e "$INSTANCE/.service-disabled.json" || -L "$INSTANCE/.service-disabled.json" ]]; then
  # The normal recovery and boot command selects only enabled services.
  # Explicitly targeted starts still pass through the deny guard.
  case "$*" in
    'up -d'|'up -d --no-recreate --no-build --pull never'|'up -d --no-build --pull never'|'start')
      enabled="$(docker compose --env-file "$INSTANCE/.env" -p "$PROJECT" "${FILES[@]}" "${PROFILE_ARGS[@]}" config --format json | python3 "$ROOT/scripts/service_disabled.py" "$INSTANCE" --enabled-targets)"
      mapfile -t targets <<< "$enabled"
      [[ "${#targets[@]}" -gt 0 && -n "${targets[0]}" ]] || exit 1
      if [[ "$1" == up ]]; then set -- "$@" --no-deps "${targets[@]}"; else set -- "$@" "${targets[@]}"; fi
      ;;
  esac
  python3 "$ROOT/scripts/service_disabled.py" "$INSTANCE" "$@"
fi
exec docker compose --env-file "$INSTANCE/.env" -p "$PROJECT" "${FILES[@]}" "${PROFILE_ARGS[@]}" "$@"
