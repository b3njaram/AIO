# Temporary SSH support pilot

The appliance can initiate a time-limited reverse OpenSSH connection to a separately provisioned, internet-reachable JobbiSoft relay. Fleet health enrollment does not grant SSH permission. The customer uses Owner Tools > Temporary SSH support and explicitly approves 15, 30 or 60 minutes. End support session stops the local tunnel. No boot startup or auto-reconnect is installed. Fleet receives session metadata only, not SSH keys, passwords, logs or shell commands.

## Provisioning prerequisites (manual, before a pilot)

- Provide a dedicated public SSH relay (not the Fleet dashboard or its HTTP receiver). Use a distinct account and key per appliance. Configure OpenSSH relay accounts to allow only remote forwarding, loopback listeners and the single assigned remote port; no shell, PTY, agent, X11 or local forwarding. Verify effective sshd policy with sshd -T and a denial test before authorizing access. Keep the technician jump account separate, with access limited to authorized listeners. Never publish reverse listener ports to the internet.
- On the appliance, provision a **separate** loopback-only SSH listener on 127.0.0.1:17995, with a dedicated non-root support account, only approved technician public keys, password and keyboard-interactive authentication disabled, forwarding disabled, and root login denied. Do not modify the customer's existing SSH keys or sudo policy. Scope any administrative permissions separately with the customer. A Docker-group account has effective root-level power; do not silently grant it.
- Provision the operator-owned files alongside the original instance: .ssh-support-key (unique relay authentication private key, mode 0600), .ssh-support-known-hosts (verified relay host key, mode 0600), and .ssh-support-config.json (mode 0600). The JSON contains relay (DNS name), relay_user (non-root relay account), relay_port (SSH port), forward_port (unique assigned port 20000–59999), support_user (non-root dedicated appliance SSH account). Never commit these files. The technician must verify the separate appliance SSH host key out of band and record it using the Fleet-provided HostKeyAlias; do not accept an unverified key.
- The support worker uses the original operator's systemd user manager. Ensure it is available to Owner Tools, and verify the configured relay port is reachable from a different network. The Fleet receiver and private dashboard must run the corresponding monitoring pilot revision and configure the same relay hostname. The relay is not automatically deployed by this ISO.

## Acceptance

Verify that the normal customer LAN SSH port is not forwarded; the relay listener binds only to loopback; an unrelated key cannot authenticate; the technician can connect with the approved key; stop/expiry terminates forwarding; reboot leaves support disabled. Verify actual cross-network access, then test denial for a second appliance. Session publication does not prove that SSH is reachable. If the receiver is unavailable during start the tunnel is stopped. If the receiver is unreachable during stop, local access still stops and the dashboard may show stale metadata until expiry. Fleet does not remotely terminate existing sessions in this pilot. Do not promise unattended access or arbitrary command execution from Fleet.

The operator's systemd user manager must already be running (a locally authorized administrator can enable user lingering if appropriate). The worker runs in a transient unit with a hard maximum runtime and no automatic restart; no support tunnel is enabled at boot. To verify the runtime or stop from the customer's local operator terminal, use systemctl --user status jobbi-ssh-support.service or systemctl --user stop jobbi-ssh-support.service. Local stop is effective even if Fleet reporting fails. A reported session can be stale; it is never a live connectivity assertion.

## Automated provisioning pilot

The dedicated VPS setup tool in the Fleet repository creates a separate OpenSSH service, restricted per-appliance device and technician jump accounts, and a public assignment. On the customer appliance, the local root administrator runs `sudo python3 /opt/jobbi-aio/scripts/provision_ssh_support.py INSTANCE prepare --confirm`, supplies the resulting public JSON to the relay administrator, and applies the returned assignment from a verified channel with `sudo python3 /opt/jobbi-aio/scripts/provision_ssh_support.py INSTANCE apply --assignment assignment.json --confirm`. Private relay and host keys are generated locally and never leave the appliance. The automated listener is deliberately limited to a read-only connection diagnostic under a dedicated account; it does not grant a general shell, Docker group membership or sudo. Authorized maintenance actions use the Fleet request interface. The original manually provisioned SSH pilot remains separate. Owner approval still starts the bounded tunnel, and no tunnel starts automatically at boot. VPS purchase, DNS, firewall and actual cross-network qualification remain external requirements. If provisioning fails partway, review the local files and service rather than blindly retrying or deleting customer data.

For the connected laptop ISO, the same setup is also available in Owner Tools > Temporary SSH support > Configure remote support. Generate the public request, have your technician assign it on the relay, and paste the independently verified public assignment. The local root broker only accepts fixed listener setup operations and public keys; the client key and instance files remain operator-owned. The owner does not need to run terminal commands. The session is still off until separately started.

## Cloudflare transport on the Fleet host

A new assignment may specify `transport: cloudflare`. The private customer configuration retains this field; legacy direct assignments are unchanged. OpenSSH uses the fixed `/usr/bin/cloudflared access ssh --hostname HOST` proxy with the validated relay DNS name and the existing pinned SSH host key. The relay port identifies the dedicated origin daemon and known-hosts entry, not a public TCP port. The connected installer attempts to install the official signed-APT Cloudflare client during first boot; installation failure does not prevent local operation. No Cloudflare account, tunnel enrollment, or shared secrets are installed on customer appliances. If unavailable, a local administrator must install the client using `sudo bash /opt/jobbi-aio/scripts/install-cloudflare-ssh-client.sh` after reviewing any partially created APT files. Use the same GUI public-assignment and explicit session authorization flow. If Cloudflare interrupts the WebSocket, the session can fail; the owner must explicitly start a new session. Existing session reporting is metadata, not proof of a live connection. Use a dedicated loopback SSH published application route on the Mac mini; the pilot does not support an interactive Cloudflare Access challenge or distribute Access service tokens. Real Cloudflare cross-network acceptance is still required. No direct public SSH fallback is attempted for a Cloudflare assignment.

## Standing administrative support (opt-in)

After importing the verified Cloudflare assignment, the owner may grant standing full administrative access in Owner Tools > SSH support. This is a separate, explicit authorization from health reporting and temporary diagnostics. It grants the dedicated, per-appliance technician key a normal shell and passwordless sudo, including access to all customer data. Root SSH and password authentication remain disabled, and the listener stays on 127.0.0.1. The customer does not need to approve each subsequent connection. The worker reconnects after network interruption and starts on reboot; it periodically renews the existing short Fleet reachability report, and stops if Fleet rejects authorization. Reports are not proof of a live connection. Fleet displays its existing verified-host-key SSH command during a current report. Keep the per-appliance technician private key on a trusted workstation, not the Fleet web server.

The owner can revoke standing support in Owner Tools or locally as root:
`sudo python3 /opt/jobbi-aio/scripts/standing_support.py disable`.
Revocation stops the worker, removes the dedicated sudo grant, stops listener sessions and restores the previous diagnostic policy. Relay administrators should also revoke that device's assignment and rotate its technician key when appropriate. A technician with unrestricted root can alter the system or create other credentials; revocation is not a security boundary against a malicious root administrator. Treat this mode as a high-trust managed-service arrangement, not as isolation from the service provider. The relay never stores customer passwords.

For a management hotfix, a standing-authorized technician can upload the three signed host-update files via SFTP using the same pinned SSH connection, then use the existing independent bootstrap to stage and activate the exact compatible release (see HOST-UPDATES.md). The verified offline public signing key must have been installed during trusted provisioning. Do not distribute the private signing key or bypass verification. Reboot is disruptive; schedule it with the customer. This mechanism does not update container releases or migrate data. No browser-based arbitrary remote shell or unsigned upload endpoint is introduced.

Physical testing must cover first opt-in, denial without consent, reboot, outage/reconnect, wrong key/other-device denial, root authorization, Fleet rejection, local revocation, signed update and rollback. This feature is not qualified for unattended production until those tests pass.

## Quick setup from the technician workstation

Fleet's monitoring repository now includes `quick_ssh.py`. Once Fleet and the
dedicated relay are initialized, the technician can use one command from a
trusted workstation with verified normal administrative SSH access to both
the appliance and the relay:

    python3 quick_ssh.py --appliance owner@192.168.1.214 --relay admin@macmini2012

Run in the updated monitoring checkout. The default installed instance is
/srv/jobbi-data/laptop-test; pass `--instance` for another exact instance path.
The appliance must be enrolled and customer authorization recorded in Fleet.
The tool exchanges the public data over the existing authenticated SSH
connections and imports the scoped assignment into Fleet; no JSON copying and
no new public provisioning endpoint. The customer still authorizes standing full
administrator support once in Owner Tools, after refreshing SSH status. This
keeps the owner consent, local revocation and existing strict host-key checks.
The technician private key stays on the workstation. Manual provisioning is
still available for independently managed relays. Qualification on the actual
customer network remains required.
