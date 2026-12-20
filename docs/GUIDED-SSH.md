# Guided Fleet SSH support

Requires a Fleet receiver and relay worker supporting guided SSH. In Fleet,
request setup for the enrolled appliance. In Owner Tools unlock, navigate to
remote support, and check guided setup. Approve public-key exchange, check again,
approve the authenticated configuration (keys are checked automatically).
Decline if the values are unexpected. Configuration does not start any session.
Start a temporary diagnostic session separately and stop it when finished.
No private key is transferred. Existing manual assignments are preserved;
a technician private key stored elsewhere cannot be used by the Fleet host.

## Unattended maintenance
The authenticated enrollment channel delivers the initial public key assignment.
The appliance checks its local public keys and pins the relay host key; the
relay verifies the appliance host key on connection. No manual fingerprint
comparison is required. After approval of the assignment, the owner can select
**Allow remote administrator access** and explicitly authorize root access
without a prompt on every later connection. Revocation remains available in
Owner Tools. An enrolled appliance maintains its outbound relay automatically
while authorization, credentials, and connectivity remain valid. This grants
full administrator access, not just a diagnostic session; trust your technician.
