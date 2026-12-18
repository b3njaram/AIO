#!/usr/bin/env bash
# Official scoped APT repository; no tunnel credentials or daemon enrollment.
set -euo pipefail
# APT timers/cloud-init may still hold the package lists lock.
# Retry only lock conflicts; never delete lock files or bypass signatures.
apt_jobbi() {
  local log attempt status
  log=$(mktemp)
  for attempt in 1 2 3 4; do
    if apt-get -o DPkg::Lock::Timeout=45 "$@" >"$log" 2>&1; then
      cat "$log"; rm -f "$log"; return 0
    else
      status=$?
    fi
    cat "$log" >&2
    if [[ $attempt -eq 4 ]] || ! grep -Eqi 'Could not get lock|Unable to lock directory|Unable to acquire the dpkg frontend lock' "$log"; then
      rm -f "$log"; return "$status"
    fi
    sleep $((attempt * 10))
  done
}
[[ "$(id -u)" == 0 ]] || exit 1
if [[ -x /usr/bin/cloudflared ]]; then exit 0; fi
umask 077
tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT
curl --proto '=https' --tlsv1.2 --fail --silent --show-error --max-time 30 https://pkg.cloudflare.com/cloudflare-main.gpg -o "$tmp"
test -s "$tmp"
install -d -m 0755 /usr/share/keyrings
key=/usr/share/keyrings/jobbi-cloudflare.gpg
source=/etc/apt/sources.list.d/jobbi-cloudflared.list
# Resume a prior interrupted, identical repository configuration without
# replacing any unrelated trust material.
source_tmp="$(mktemp)"
trap 'rm -f "$tmp" "$source_tmp"' EXIT
printf '%s\n' 'deb [signed-by=/usr/share/keyrings/jobbi-cloudflare.gpg] https://pkg.cloudflare.com/cloudflared any main' > "$source_tmp"
for target in "$key" "$source"; do
  [[ ! -L "$target" ]] || exit 1
  if [[ -e "$target" ]]; then
    [[ -f "$target" && "$(stat -c %u "$target")" = 0 ]] || exit 1
    mode=$(stat -c %a "$target")
    (( (8#$mode & 022) == 0 )) || exit 1
    expected="$source_tmp"; [[ "$target" != "$key" ]] || expected="$tmp"
    cmp -s "$target" "$expected" || exit 1
  fi
done
[[ -e "$key" ]] || install -m 0644 "$tmp" "$key"
[[ -e "$source" ]] || install -m 0644 "$source_tmp" "$source"
apt_jobbi -o Acquire::Retries=2 -o APT::Update::Error-Mode=any update
DEBIAN_FRONTEND=noninteractive apt_jobbi install -y --no-install-recommends cloudflared
test -x /usr/bin/cloudflared

