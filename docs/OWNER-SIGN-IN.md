# Owner Tools sign-in and release handoff

The initial setup wizard generates a unique one-time password for username
`owner`. No shared password is embedded in the ISO and the operating-system
account is separate. On first sign-in the customer must choose an Owner Tools
username and a new password (12–128 characters). The original code is then
invalid. Existing installations with a management code follow the same
first-sign-in transition.

Owner Tools uses a salted password verifier and an opaque, origin-scoped browser
session token rather than saving the password. Remember this device remembers the
session in that browser; without it, the session survives navigation within that
tab only. Tokens expire after seven days or 24 hours of inactivity, and all
sessions are revoked on credential changes or a service restart. Sign out on a
shared device. Service-specific credentials (for example Navidrome and Immich
administrator credentials for their native APIs) remain separate.

Owner Tools remains available only through its existing private HTTPS origin.
Signing in does not grant Fleet access, change remote support authorization or
bypass the existing explicit confirmation for destructive operations.
The dedicated SSH listener now creates its required runtime directory on every
start, including cold boot. The signed-update migration repairs the original
listener without changing host keys or enabling disabled services.

If the credentials are lost, the original local OS operator can invalidate the
existing Owner Tools credentials and sessions and generate a new one-time password:

    python3 /opt/jobbi-aio/scripts/owner_console.py /srv/jobbi-data/laptop-test --reset-code --confirm

Use this only from the appliance's trusted local operator terminal; it does not
change application accounts or SSH credentials.

## Release status

Build the connected AMD64 installer from the exact reviewed source revision.
The connected-installer workflow produces SHA256SUMS and REVISION, verifies BIOS
and UEFI boot, and requires installed-disk VM boot before publishing the tested
candidate artifact. The installer prompts for target disk and local OS identity
instead of selecting a customer's disk automatically; provisioning needs network
access. Do not relabel a failed or unfinished artifact as verified. Physical
hardware acceptance, customer network/provider and mobile device validation,
backup/recovery acceptance and the distribution decisions in
COMMERCIAL-RELEASE-REVIEW.md remain separate gates.
