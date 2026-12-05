# Host management update pilot

This mechanism updates the root-owned management checkout at /opt/jobbi-aio independently of /srv/jobbi-data. It does not run apt, rebuild apps, update customer deployment files, replace the bootloader or modify customer SSH permissions. The owner can stage a delivered signed package, request a reboot and prepare a rollback in the graphical Updates panel. Activation is on a normal reboot before Docker starts; the former checkout is kept in a versioned sibling slot. A second reboot can activate the retained previous checkout after owner rollback approval. No automatic remote root execution or arbitrary update URL is offered.

## Release signing

Create a dedicated offline release signing key using OpenSSL, retain its private part offline, and install only the verified public key at /etc/jobbi/host-update.pub (root-owned, not group/world writable) during trusted provisioning. Never use the Fleet enrollment credential or a shared appliance SSH key as a signing key.

From a clean complete reviewed checkout, create a self-contained Git bundle containing HEAD (git bundle create host-update.bundle HEAD). Construct host-update.json with schema: 1, sequence: a strictly increasing positive integer, base: the exact compatible installed 40-character commit, target: the exact candidate 40-character commit, and bundle_sha256: the SHA-256 of the bundle. Sign the exact manifest bytes with openssl dgst -sha256 -sign OFFLINE_PRIVATE_KEY -out host-update.sig host-update.json. Distribute these three files together using a trusted channel. Never commit the private key or use a key provided inside the package as trust.

## Stage and activate

New installer first boot installs the independent root bootstrap and boot unit. Existing appliances need the bootstrap copied/installed once from an independently verified release by the local administrator. For graphical installation, deliver the three package files into the root-owned directory `/var/lib/jobbi-host-update/incoming`. Make the directory traversable and the filenames visible to the owner-console service. In **Updates → JobbiSoft host software**, refresh the version and choose **Stage signed package**. Once staging succeeds, choose **Restart appliance**. After reconnecting, refresh and compare the installed revision with the signed target. Choose **Verify after reboot** to compare the published revision with the host pin, check the expected Compose inventory, and count healthy, failed and unverified service probes. Inspect any failures under Management. To revert, choose **Prepare rollback** and then **Restart appliance**. The owner console checks for conflicting maintenance and the broker binds each approval to the displayed host revision and sequence. Automatic package delivery and unattended post-boot acceptance still require qualification.

For local recovery or administrative staging from another directory, use:

    sudo python3 /usr/local/lib/jobbi/host_update.py stage /path/to/package --confirm
    sudo python3 /usr/local/lib/jobbi/host_update.py status

Complete any app update, backup, or recovery operation first, verify independent backups and schedule a normal reboot. The host status card shows the installed management commit and pending reboot. A signed package is not an app release. Only packages compatible with the exact current host commit are accepted. A rollback does not reset the highest accepted sequence.

After reboot, verify Owner Tools, health and Fleet timers, existing app access and data. If the new management code fails, use local console:

    sudo python3 /usr/local/lib/jobbi/host_update.py rollback --confirm
    sudo reboot

The stable bootstrap is independent of the active checkout and does not change automatically. Replacing the signing trust or bootstrap requires a separate local administrative procedure. Root-owned service unit changes, new OS packages, and container deployment migrations are not supported by this first version. Existing retained host checkouts occupy OS disk space; review before deleting. No customer data is restored or overwritten by host rollback.

## Qualification required

Verify signed update success, bad signature rejection, bad digest rejection, exact base mismatch, anti-rollback sequence, power interruption around atomic checkout exchange, installed revision after reboot, previous revision rollback, and preserved application data. The regression suite includes a real signed Git bundle, atomic filesystem activation and rollback, preserving a separate fixture data directory. Unit fixtures are not a substitute for a full installed-appliance boot test. A release signing public key and actual signed production package have not been provisioned by the pilot.

On a trusted offline signing workstation, run `python3 scripts/sign_host_release.py generate NEW_PRIVATE_DIRECTORY`. Enter a passphrase at the OpenSSL prompts and record the displayed public key fingerprint. Back up the encrypted private key in your approved key store. Transfer the public key and verify its fingerprint independently before installing it on appliances. No private key belongs on Fleet, appliances, GitHub, or the installer.

Use `python3 scripts/sign_host_release.py package --help` for the signing command. It requires explicit base and target commit SHAs, a release sequence, the encrypted private key and its pinned public key. It verifies the signature before publishing the bundle files.

After staging through the Fleet technician dialog, the Fleet website can request activation of the exact pending host revision. The customer approves in Owner Tools. The same request can activate a prepared rollback by naming the retained revision. Review the reboot request separately from post-reboot verification. If connectivity drops during reboot, check the observed revision and health before issuing another request.
