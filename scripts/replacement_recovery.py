"""Stage a trusted exact backup as a stopped project on a replacement appliance."""
import hashlib
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from recovery_fs import read_record
from restore import metadata, verified_archives

BACKUP_NAME = re.compile(r'jobbi-[a-z0-9][a-z0-9-]{0,35}-(\d{8}T\d{6}Z)')


def manifest_digest(folder):
    return hashlib.sha256(read_record(folder / 'SHA256SUMS', limit=1048576)).hexdigest()


def stage(instance, disk, name, expected):
    match = BACKUP_NAME.fullmatch(name) if isinstance(name, str) else None
    if not match or not isinstance(expected, str) or not re.fullmatch('[0-9a-f]{64}', expected):
        raise ValueError('Enter the backup name and manifest fingerprint from the original appliance')
    # Select an existing direct child; never join an unchecked request path.
    matches=[p for p in disk.iterdir() if p.name==name and not p.is_symlink() and p.is_dir()]
    if len(matches)!=1:raise ValueError('Backup not found on the approved disk')
    source=matches[0]
    if source.resolve() != source or disk.stat().st_dev != source.stat().st_dev:
        raise ValueError('Backup must be on the approved disk')
    manifest = read_record(source / 'SHA256SUMS', limit=1048576)
    if hashlib.sha256(manifest).hexdigest() != expected:
        raise ValueError('Backup fingerprint differs')
    import datetime as dt
    timestamp=dt.datetime.strptime(match[1],'%Y%m%dT%H%M%SZ')
    target = timestamp.strftime('recovered-%Y%m%dt%H%M%Sz')
    if os.path.lexists(instance.parent / target):
        raise ValueError('Recovery target already exists')
    # Docker reads only our private verified copy. Removing or changing the
    # external disk cannot substitute content between validation and extraction.
    with tempfile.TemporaryDirectory(prefix='.migration-', dir=instance.parent) as tmp:
        copy = Path(tmp)
        fd=os.open(copy/'SHA256SUMS',os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'wb') as manifest_file:manifest_file.write(manifest)
        archives = verified_archives(source)
        if 'all-images.tar.gz' not in archives or 'local-images.tar.gz' in archives:
            raise ValueError('A complete image backup is required')
        if shutil.disk_usage(copy).free <= sum(p.stat().st_size for p in archives.values()):
            raise ValueError('Insufficient temporary space for backup verification')
        for filename, path in archives.items():
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, 'rb') as inp:
                if not stat.S_ISREG(os.fstat(inp.fileno()).st_mode):
                    raise ValueError('Invalid backup file')
                outfd=os.open(copy/filename,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
                with os.fdopen(outfd,'wb') as out:shutil.copyfileobj(inp, out, 1024 * 1024)
        checked = verified_archives(copy)
        env, _, _ = metadata(checked['instance.tar.gz'])
        if env.get('COMPOSE_PROJECT_NAME') != name.rsplit('-', 1)[0]:
            raise ValueError('Source project differs from backup name')
        subprocess.run([sys.executable, str(Path(__file__).with_name('restore.py')), str(copy),
                        '--require-exact-images', '--data-root', str(instance.parent),
                        '--name', target, '--base-port', '19080'], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        from production_cutover import compare, snapshot
        restored = instance.parent / target
        compare(restored)
        if any(row['running'] for row in snapshot(restored)):
            raise ValueError('Replacement copy requires review')
    return {'candidate': target, 'state': 'stopped', 'manifest': expected}
