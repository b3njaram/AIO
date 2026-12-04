#!/usr/bin/env bash
# Official scoped APT repository; no tunnel credentials or daemon enrollment.
set -euo pipefail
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
if [[ -e "$key" || -L "$key" || -e "$source" || -L "$source" ]]; then
    # Never overwrite a prior trust configuration; review locally.
    exit 1
fi
install -m 0644 "$tmp" "$key"
printf '%s\n' 'deb [signed-by=/usr/share/keyrings/jobbi-cloudflare.gpg] https://pkg.cloudflare.com/cloudflared any main' > "$source"
chmod 0644 "$source"
apt-get -o Acquire::Retries=2 update
DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends cloudflared
test -x /usr/bin/cloudflared
