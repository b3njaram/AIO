# Remote administrator maintenance

This workflow uses the appliance's existing owner-authorized standing SSH connection.
It does not enroll new machines, change SSH keys, grant owner permission, or open a
session automatically. The customer can withdraw standing support. The Mac mini's
local helper verifies the appliance's pinned host key; no fingerprint comparison is
needed for an already authenticated and provisioned assignment.

## Install on an existing appliance

Use a signed host management package (see HOST-UPDATES.md), or install the reviewed
checkout by the existing trusted local administrator procedure. If the older
appliance already has the host update bootstrap and signing key, stage the package
from the Mac mini, request the initial normal reboot in the maintenance window,
then reconnect and run:

    sudo python3 /opt/jobbi-aio/scripts/technician.py install-cli
    sudo jobbi-maintain status

This installs the stable host-update guard and the maintenance CLI. Subsequent
signed updates can use guarded activation. No reinstallation or data disk
formatting is needed for these code changes. New installations install the helper
during first boot. If the existing appliance does not have the signing public key,
provision that independently verified public key once; never copy the signing
private key to the appliance or Fleet.

## Daily support

On the Mac mini, copy the appliance's administrator SSH command from Fleet. On
the appliance:

    sudo jobbi-maintain status
    sudo jobbi-maintain check-updates
    sudo jobbi-maintain backup --confirm
    sudo jobbi-maintain vendor-update --group photos --confirm
    sudo jobbi-maintain app-update --tag jobbi-home-v1.2.3 --group music --confirm
    sudo jobbi-maintain install --group photos --confirm
    sudo jobbi-maintain stop --group photos --confirm
    sudo jobbi-maintain start --group photos --confirm
    sudo jobbi-maintain retire --group photos --confirm
    sudo jobbi-maintain reinstall --group photos --confirm

Use the actual published compatible release tag, not the illustrative tag above.
The CLI has the same data-preserving rules as Owner Tools. It uses the original
appliance operator and detached systemd services for mutations; SSH disconnection
does not terminate the job. Follow the printed journal command. The technician's
confirmation is intentional acknowledgement of downtime, not another customer
approval. For install or resume of a provider requiring credentials, the CLI
prompts without putting passwords in command arguments or the service journal.
Rerun status after a job. Use `resume-update`, `resume-backup`,
`resume-install --group ...`, `recover-route` or `recover-config` with
`--confirm` for a corresponding interrupted transaction. `rollback-cutover`
requires reviewing customer writes; do not blindly use it after publication.

Applications require an independently mounted approved backup destination for
image updates. Existing service lifecycle support, dependency checks, immutable
image digests, compatibility contracts and retained data are preserved. The
pre-publication recovery path can restore the exactly journaled source service
set at boot; no automatic rollback after possible customer writes.

## Private artifacts

Public downloads need no credentials. If a repository or package is private,
use an appliance-specific read-only credential and keep it separate from
enrollment/SSH and the signing key:

    sudo jobbi-maintain github-login --confirm
    sudo jobbi-maintain registry-login --registry ghcr.io --confirm

GitHub credential scope is the three fixed JobbiSoft repositories for optional
pinned source fetches and the AIO release API. The token is kept in the original
operator's private home configuration; it is not embedded in Git URLs or release
bundles. Registry login uses Docker's own operator credential configuration
(which may be only base64 encoded unless a credential store is installed).
Remove credentials with `github-logout` and `registry-logout`. Connected first
boot with private source repositories still needs a pre-provisioned offline kit
or authenticated source provisioning; a post-install login cannot repair a
fresh disconnected installer.

## Guarded host activation

The Mac mini's `jobbi-deploy` command delivers signed management packages over the
existing tunnel. Retrying the same base, target and sequence resumes the staged
transaction rather than re-uploading. Use `--activate` only after the guard has
been installed and during a maintenance window. It checks the existing owner
console and backup broker, rejects unfinished application maintenance, requests
the reboot, then verifies the new management checkout over a sustained local
health window. If it remains unhealthy for ten minutes after the first post-boot
check, it reverts only the retained management checkout and requests one reboot.
Inspect `sudo python3 /usr/local/lib/jobbi/host_update_guard.py status`.
It never rolls back application data or treats a WAN outage alone as proof that
the new code is broken. The watchdog cannot run if Linux fails to boot.

The standing tunnel reports online only after the relay accepts the forward;
reconnects use the existing fixed endpoint, keys and host verification. Active
standing enrollment is renewed while authenticated and eligible. Revocation or
an expired/offline enrollment cannot be silently undone.

## Remaining physical / infrastructure constraints

* An offline appliance (no power, no internet, failed OS or failed hardware)
  cannot be repaired over SSH; arrange local recovery or independent out-of-band
  management. If Mac mini or Cloudflare is unavailable, the tunnel cannot work.
* Use `sudo jobbi-maintain network-try --confirm` on an interactive SSH terminal
  after editing the intended Netplan configuration. Unconfirmed changes are
  rolled back by Netplan; keep local fallback for a network-driver failure.
* The storage report is read-only. Do not automatically format, repartition, or
  grow a disk of unknown identity. The known appliance layout does not qualify
  arbitrary disk replacement/RAID expansion; operator must verify the disk and
  backup before changing storage remotely.
* Root SSH permits OS package maintenance and service debugging. OS/kernel,
  bootloader, root system units and disk changes are not covered by management
  checkout rollback. Schedule them separately.
* Build application images through the existing application release draft
  workflow, review and publish a compatible stable release manifest, and make
  the referenced immutable images available. A Git commit alone is not an app
  release.
