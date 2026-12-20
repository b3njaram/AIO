# JobbiSoft Home: adding a storage drive

Use a disk supported by the installed machine and Ubuntu kernel. Shut down before
installing an internal SATA/NVMe drive unless the hardware explicitly supports
hot swapping. External USB storage can be connected while the machine runs.

1. Open the private Home dashboard, then **Storage → Manage drives and app storage**,
   or **Owner Tools → Storage**. Unlock with the normal owner management code.
2. Refresh drives. System/Docker/data/backup and mounted unmanaged disks are protected.
   Drives without a reliable hardware identity remain unavailable for writable operations.
3. Inspect the directory tree of an eligible filesystem. Inspection lists names and
   sizes only; unregistered filesystems are mounted read-only in a separate namespace
   without filesystem journal replay. Dirty or unsupported filesystems may refuse inspection.
4. On a blank drive, choose **Format** and enter the displayed ERASE code. This
   creates ext4 directly on the selected blank disk or existing simple partition.
   Formatting destroys its old contents. On an existing clean ext4/XFS volume, **Use
   without erasing** keeps existing files; the filesystem root must be root-owned
   and not writable by other users. The new volume gets a separate JobbiSoft-data folder.
5. Select individual installed applications or **Select all apps**, choose the volume
   and confirm. The current production project is stopped (including unrelated apps
   to protect shared data). A verified cold copy includes regular files, symlinks,
   hardlinks within each tree, mode, ownership, mtime and xattrs. Original directories
   are retained; persistent bind mounts preserve application paths and databases.
   Shared directories must be migrated together. The job runs on the host after
   the browser closes. Large libraries can take hours; allow space for both copies.
6. Confirm services work, then create/verify a newer independent backup before using
   **Release old copy**. Use **Built-in storage** to move active data back, and
   **Safe eject** only after all assignments and retained copies are cleared.
7. Each installed app reports current placements. New applications installed later
   use their normal default paths until assigned. This does not change the
   appliance OS, Docker image location or container logs.

## Maintenance and recovery

- Missing or changed assigned disks prevent Docker startup rather than allowing empty
  fallback directories. Reconnect the original disk and, if necessary, run
  `sudo systemctl start docker.service jobbi-owner-console.service` locally.
  Never replace the mountpoint with a normal directory.
- A stopped job is journaled. Select Resume for a retry. A failed copy before the
  mount switch can be cancelled to restart the original app set. Interrupted
  format operations are not automatically rerun: inspect before acknowledging.
- Independent backups may not reside on a physical disk registered for app storage.
  The existing backup/restore archive formats are unchanged. A restored candidate
  initially needs staging space on built-in storage, then inherits the matching
  active application's placement at production handoff. Recovery projects and
  their original copies are retained for rollback; do not manually delete their mounts.
- Storage must not be disconnected while assigned. Loss of a running drive can cause
  application I/O errors; this is not RAID or failover. Restore from independent backup
  if a drive fails. Multiple separate volumes do not form one giant pooled filesystem.
- No graphical repartitioning, encryption unlocking, LVM or RAID reshaping is
  performed by this workflow. Existing RAID/mirror planning remains separate.
  No arbitrary NTFS/exFAT filesystem is used for database storage.
- A host support revision must include the storage manager while assignments are
  active. Do not roll back to a revision predating this feature with the storage
  boot guard installed; move data back and involve the administrator before doing so.
- Existing appliances: after verifying/activating the reviewed signed host revision,
  run `sudo python3 /opt/jobbi-aio/scripts/technician.py install-cli`, then
  `sudo systemctl restart jobbi-backup-drive.service jobbi-owner-console.service`.
  Rebuild the dashboard through the existing app-release path for the direct Home
  Storage shortcut; Owner Tools has its own Storage tab immediately.
  No reinstall or reflash is inherently necessary.

## Qualification

`cd scripts && python3 -m unittest test_storage_pool test_storage_manager test_backup_drive_broker test_production_cutover test_owner_console test_backup_resume test_backup_destination test_backup_manifest`

This exercises disposable files/fixtures (including actual copy, file hashes, hardlinks,
xattrs, protected disk rules, review states and persistent mount guards). Full disk,
Docker, reboot, backup/cutover integration and hardware hot-plug require an isolated VM
with disposable virtual disks before enabling this feature in a commercial release.
There is no claim of physical hardware or new ISO qualification.
