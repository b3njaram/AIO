"""Constrained filesystem operations for privileged appliance recovery records."""
import contextlib
import os
import re
import secrets
import stat
import time
from pathlib import Path

@contextlib.contextmanager
def directory(path):
    path=Path(path)
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError('Require an absolute directory without traversal')
    flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC
    fd=os.open('/',flags)
    try:
        for part in path.parts[1:]:
            nxt=os.open(part,flags,dir_fd=fd)
            os.close(fd)
            fd=nxt
        yield fd
    finally:
        os.close(fd)

def member(path):
    path=Path(path)
    if not path.is_absolute() or '..' in path.parts or not re.fullmatch(r'[A-Za-z0-9_.-]{1,255}',path.name) or path.name in ('.','..'):
        raise ValueError('Invalid record path')
    return path

# Only application-owned record names may reach a file-open or replace sink.
# The supplied basename is used to select a constant, never as the sink argument.
RECORD_NAMES=(
    '.env','compose.yaml','dashboard.json','pilot-media.json','manifest.json',
    '.production-cutover.json','.cutover-candidate.json','.production-hold.json',
    '.upgrade-hold.json','.backup-running-services','.optional-recovery.json','.owner-console.json',
    '.owner-backup.json','.owner-recovery-job.json','.owner-tmdb-pending',
    '.private-serve.json','.pilot-lan-client.json','.app-update-job.json',
    '.app-update-pending.json','.app-update-intent.json','.update-center.json','maintenance.json',
    'release.json','image-inventory.json','recovery-images.json','SHA256SUMS',
    'soulseek.json','index.js','invidious.js','jobbi-local-transfers.mjs',
    '.pilot-options.json','.pilot-tailnet-approval.json','.nextcloud-origin.json',
    'monitoring.json','onboarding.json','backup-drive.json','approved.json','jobbi-backup-drive.service',
    'env.before','dashboard.before','pilot-network.json','.service-install-pending.json','.service-disabled.json','.service-uninstalled.json','.service-route-pending.json','.service-config-pending.json','.service-provider-pending.json','service-provider-rollback.json',
)
def record_name(path):
    for approved in RECORD_NAMES:
        if path.name==approved:
            return approved
    raise ValueError('Unexpected recovery record name')

def read_record(path,private=False,limit=131072):
    path=member(path)
    with directory(path.parent) as parent:
        name=record_name(path)
        fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=parent)
        with os.fdopen(fd,'rb') as stream:
            info=os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size>limit:
                raise ValueError('Invalid recovery record')
            if private and (info.st_mode&0o077 or info.st_uid!=os.fstat(parent).st_uid):
                raise ValueError('Recovery record must be private and owned by the instance operator')
            data=stream.read(limit+1)
            if len(data)>limit:
                raise ValueError('Oversized recovery record')
            return data

def atomic_record(path,data,mode):
    path=member(path)
    if mode not in (0o600,0o644):
        raise ValueError('Unexpected record mode')
    with directory(path.parent) as parent:
        _atomic_at(parent,record_name(path),data,mode)

def write_cutover_history(anchor,data):
    # The journal never supplies a history filename. Preserve the existing
    # timestamped format without accepting arbitrary destination names.
    with directory(anchor) as parent:
        _atomic_at(parent,'.cutover-history-'+str(time.time_ns())+'.json',data,0o600)

def _atomic_at(parent,destination,data,mode):
    name='.jobbi-write-'+secrets.token_hex(16)
    fd=os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o600,dir_fd=parent)
    try:
        with os.fdopen(fd,'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fchmod(stream.fileno(),mode)
            os.fsync(stream.fileno())
        os.replace(name,destination,src_dir_fd=parent,dst_dir_fd=parent)
        os.fsync(parent)
    finally:
        try:os.unlink(name,dir_fd=parent)
        except FileNotFoundError:pass

@contextlib.contextmanager
def lock_record(path):
    path=member(path)
    with directory(path.parent) as parent:
        if path.name not in ('.backup.lock','.owner-operation.lock'):raise ValueError('Unexpected lock member')
        fd=os.open(path.name,os.O_WRONLY|os.O_CREAT|os.O_APPEND|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,0o600,dir_fd=parent)
        with os.fdopen(fd,'a') as stream:
            info=os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_uid!=os.fstat(parent).st_uid:
                raise ValueError('Invalid instance lock')
            yield stream

def directory_info(path):
    with directory(path) as fd:
        return os.fstat(fd)

def owned_child(parent,name,expected):
    """Select an existing same-owner, same-device instance from the trusted parent."""
    if not isinstance(name,str) or not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,35}',name):
        raise ValueError('Invalid instance name')
    with directory(parent) as fd:
        with os.scandir(fd) as entries:
            for entry in entries:
                if entry.name!=name or not entry.is_dir(follow_symlinks=False):
                    continue
                info=entry.stat(follow_symlinks=False)
                if (info.st_uid,info.st_dev)!=(expected.st_uid,expected.st_dev):
                    break
                child=Path(parent)/entry.name
                actual=directory_info(child)
                if (actual.st_dev,actual.st_ino)!=(info.st_dev,info.st_ino):
                    raise ValueError('Instance directory changed')
                return child
    raise ValueError('Invalid recovery instance path')

def optional_record(path,private=False,limit=131072):
    try:
        return read_record(path,private=private,limit=limit)
    except FileNotFoundError:
        return None

def member_exists(path):
    path=member(path)
    with directory(path.parent) as fd:
        return path.name in os.listdir(fd)
