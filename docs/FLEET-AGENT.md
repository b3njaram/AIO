# JobbiSoft outbound management agent (phase 1)

This agent reports only an explicitly authorized health summary to https://fleet-api.jobbisoft.com.mx. It does not use SSH, customer Tailscale membership, customer port forwarding, or a remote command channel. It does not send file contents, usernames, passwords, or raw logs. It sends device hostname and configured service inventory on enrollment, then sanitized health reports every 15 minutes on the installed timer. The fixed HTTPS endpoint uses normal certificate verification and never follows redirects.

In the private Fleet dashboard generate a one-use invitation in Discovery, then enter it in the local first-boot wizard's optional JobbiSoft Support section. Customers may skip it. For an existing installation, as its original non-root operator, run:

    python3 /opt/jobbi-aio/scripts/fleet_agent.py /srv/jobbi-data/laptop-test enable --consent
    python3 /opt/jobbi-aio/scripts/fleet_agent.py /srv/jobbi-data/laptop-test status

Enter the code at the hidden prompt. The host must already have a recent health snapshot and a reachable management endpoint. New first-boot installations install a timer; for existing instances install the matching reviewed health units with the same arguments originally used or use an equivalent dedicated non-root timer. Do not replace differing existing units blindly. To stop reporting immediately and attempt server-side revocation:

    python3 /opt/jobbi-aio/scripts/fleet_agent.py /srv/jobbi-data/laptop-test disable

If the remote endpoint is unreachable, local reporting stops; ask the technician to revoke the server credential. The admin website remains private and only the receiver is published. No update execution or remote technician session is implemented by this phase. Physical and cross-network qualification are required.

## Temporary SSH support (pilot)
See [SSH-SUPPORT.md](SSH-SUPPORT.md). This is a separate customer-initiated session, not part of health enrollment. The appliance does not create a standing remote shell or automatically start SSH support after reboot.

Local maintenance approvals survive restarts. The appliance retains the original pilot ledger and checks it before reserving each new request. Each new approval or rejection gets a private receipt in the original instance's .fleet-maintenance-receipts directory. Preserve both records when migrating that instance. A lost claim response leaves the receipt consumed. Check the appliance and queue a new request with fresh customer approval if another attempt is required.

Fleet can request a service log summary or verification of an exact installed host revision. The local customer sees the selected service or commit before approving. Service summaries contain counts of errors, warnings and timeouts from a bounded recent sample. Verification compares the requested commit against the installed host pin and checks the current application inventory and probes. A service without a health probe is reported as unverified. Fleet can also request preparation of a rollback for an exact currently installed host revision. The customer approves that request in Owner Tools and separately initiates the reboot.

Under **Owner Tools → Fleet maintenance requests**, select routine checks and permitted maintenance and choose **Authorize for 30 days**. The appliance polls Fleet on its existing reporting timer and handles only the selected operations. The permission belongs to the current enrollment. Each operation has an individual receipt that records standing authorization and its result. Revoke the permission locally even when Fleet is unreachable. An operation already claimed may finish before revocation is recorded. Restart grants name each service. Backup grants use the existing independent disk and backup validation. Package update grants name one exact stable JobbiSoft application release tag. Vendor updates and host rollback retain individual customer approval.

New installations enable routine maintenance in the Fleet reporting service. Existing installations with the original short timeout continue polling for read-only operations. To enable long-running jobs on an existing appliance, an authorized local technician can add a systemd drop-in to its installed `jobbi-<instance>-fleet-agent.service` with `[Service]`, `TimeoutStartSec=infinity`, and `Environment=JOBBI_FLEET_ROUTINE=1`, then reload systemd. This setting allows the worker to finish a verified backup or cutover without the reporting timer killing it. It grants no operations until the customer configures them in Owner Tools.
