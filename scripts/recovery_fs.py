"""Constrained filesystem operations for privileged appliance recovery records."""
import contextlib
import os
import secrets
import stat
from pathlib import Path

@contextlib.contextmanager
def directory(path):
    path=Path(path)
    if '..' in path.parts:
        raise ValueError('Parent traversal is not allowed')
    path=path.absolute()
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
    if path.name in ('','.','..') or '..' in path.parts:
        raise ValueError('Invalid record path')
    return path

def read_record(path,private=False,limit=131072):
    path=member(path)
    with directory(path.parent) as parent:
        fd=os.open(path.name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=parent)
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
        name='.jobbi-write-'+secrets.token_hex(16)
        fd=os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o600,dir_fd=parent)
        try:
            with os.fdopen(fd,'wb') as stream:
                stream.write(data)
                stream.flush()
                os.fchmod(stream.fileno(),mode)
                os.fsync(stream.fileno())
            os.replace(name,path.name,src_dir_fd=parent,dst_dir_fd=parent)
            os.fsync(parent)
        finally:
            try:os.unlink(name,dir_fd=parent)
            except FileNotFoundError:pass

@contextlib.contextmanager
def lock_record(path):
    path=member(path)
    with directory(path.parent) as parent:
        fd=os.open(path.name,os.O_WRONLY|os.O_CREAT|os.O_APPEND|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,0o600,dir_fd=parent)
        with os.fdopen(fd,'a') as stream:
            info=os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_uid!=os.fstat(parent).st_uid:
                raise ValueError('Invalid instance lock')
            yield stream
