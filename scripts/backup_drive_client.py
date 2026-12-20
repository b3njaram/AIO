"""Unprivileged client of the dedicated fixed-purpose backup disk broker."""
import json,socket,struct,os,sys
from pathlib import Path
SOCKET=Path('/run/jobbi-backup-drive/broker.sock')
TARGET=Path('/mnt/jobbi-managed-backup')
def call(request,timeout=90):
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
        s.settimeout(timeout);s.connect(str(SOCKET))
        _,uid,_=struct.unpack('3i',s.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize('3i')))
        if uid!=0:raise ValueError('Invalid backup drive broker identity')
        s.sendall(json.dumps(request).encode()+b'\n')
        limit=1024*1024 if request.get('operation')=='storage-pool' else 65536
        with s.makefile('rb') as f:raw=f.readline(limit+1)
    if len(raw)>limit or not raw.endswith(b'\n'):raise ValueError('Invalid drive broker response')
    result=json.loads(raw)
    if 'error' in result:raise ValueError(result['error'])
    return result
def status():
    try:return call({'operation':'status'})
    except (OSError,ValueError):return {'available':False,'state':'unavailable','drives':[],'selected':None}
def check(path,expected=None):
    p=Path(path)
    if p!=TARGET and TARGET not in p.parents:return
    d=status()
    if d['state']!='mounted' or expected is not None and d.get('mount')!=expected:raise ValueError('Approved backup drive not mounted or identity changed')
    from backup_mount import mount_identity
    if mount_identity(p)!=d['mount']:raise ValueError('Backup path is not on the approved disk')
    return d['mount']
if __name__=='__main__':
    try:
        value=check(Path(sys.argv[1]),sys.argv[2] if len(sys.argv)>2 else None)
        if value:print(value)
    except (OSError,ValueError,KeyError):sys.exit('Approved backup drive missing or changed; no backup written')
