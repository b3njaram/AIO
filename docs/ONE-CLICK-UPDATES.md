# One-click application releases

Owner tools > Update all queries the newest stable published GitHub release with the tag `jobbi-home-vMAJOR.MINOR.PATCH`. Its single `jobbi-update.json` asset must match GitHub's SHA-256 digest and schema 1, with a compatible frozen deployment contract and an immutable registry digest for every installed container service. No arbitrary tags, registry URLs or shell commands can be submitted by a browser. A stable release that is incompatible or lacks a service is never installed partially. The current host/Compose contract remains unchanged; version information is tracked separately as `image_release` in release.json.

An owner chooses Update all applications once. The updater downloads every approved image with provisioning retries, then takes a new exact all-images backup on the approved independent disk. The original containers are held stopped with restart policies disabled before that snapshot; there is no production-write gap between backup and new service activation. It restores the archive into a separate project, substitutes all approved image digests, verifies actual container image identities, and tests the candidate on isolated ports before using the existing production ports. Original volumes, settings and files remain retained. Before publication, failure restores the original; after production writes become possible, the cutover journal requires reconciliation/explicit rollback. An interrupted earlier stage can be recovered from the owner tools. No backup or candidate deletion, operating-system upgrade, host-service upgrade, migration to a different Compose topology, or unreviewed database migration is automated.

## Publisher workflow

Enter the exact reviewed installer base commit SHA(s) in the manual GitHub workflow. Blank means only the workflow checkout. The generator reads each commit's literal source pins and customer patch version without executing historical code and produces the four supported source-pin selections. A generated entry looks like:

```json
[{"aio_commit":"<40-character installed base commit>","customer_patch_version":5,"source_pins":{"navidrome":"<installed source SHA>","movies":"<installed source SHA>"}}]
```

Select only installer revisions that have been reviewed for application image compatibility. The generated list includes each installed source-pin combination. The deployment contract must remain compatible: bind-mounted source files and provider adapters, database storage and schemas, networking, env keys, volume topology. Review compatibility on disposable restored customer fixtures before distributing. The manually dispatched Build application update release draft workflow builds all 24 services (including the optional providers without starting or logging into any), pushes GHCR image digests, and creates an unpublished draft with its generated manifest. Ensure images are accessible without customer registry credentials, and review package licensing, scan results and integration/physical qualification before publishing the GitHub draft. No release is automatically published on push. Customer installations only see the stable published feed. The first release must explicitly list the installation base commits it supports. Initial GHCR packages may need public visibility configured by the owner.

A real Docker integration fixture uses a disposable registry to verify image replacement, fresh held backup, production endpoint continuity, retained files and rollback. This is not qualification of all upstream database migrations, all optional service combinations or physical hardware.

## Direct vendor updates (owner-selected)

The Updates workspace offers a second installation path that does not depend on a JobbiSoft release being published. Check for updates reads vendor release metadata and registry manifests. The owner can install individual vendor application groups or update all supported vendor applications. The server resolves a stable vendor channel to an exact Linux platform digest before downloading it. Immich server and machine learning use the same explicit version; Nextcloud advances through current-major updates and then one major at a time. Existing database images, custom JobbiSoft source builds, and deployment configuration remain pinned. Invidious is not replaced independently because of its SQL and companion integration.

Direct images can remove JobbiSoft's image-level security patches or require migrations. This path therefore retains independent backup, isolated trial, application readiness checks and a retained original. If trial fails, do not force activation. Rollback after production writes requires reconciliation. The installed direct digests are tracked separately from JobbiSoft package versions. This is not a remote Fleet command or a claim that every future vendor release is compatible. A fresh ISO still installs the original tested image pins; owners may choose direct updates after setup.

## Host management updates

See [HOST-UPDATES.md](HOST-UPDATES.md). Host updates use a separate, offline-signed release and activate at boot; application images and frozen customer deployments are not changed. The owner can stage a locally delivered signed host package, request reboot, and prepare rollback in the host software card.
