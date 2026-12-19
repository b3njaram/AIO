# Guided Fleet SSH support

Requires a Fleet receiver and relay worker supporting guided SSH. In Fleet,
request setup for the enrolled appliance. In Owner Tools unlock, navigate to
remote support, and check guided setup. Approve public-key exchange, check again,
compare relay fingerprints with the technician, and approve the configuration.
Decline if the values are unexpected. Configuration does not start any session.
Start a temporary diagnostic session separately and stop it when finished.
No private key is transferred. Existing manual assignments are preserved;
a technician private key stored elsewhere cannot be used by the Fleet host.
