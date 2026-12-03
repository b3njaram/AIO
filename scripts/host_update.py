#!/usr/bin/env python3
"""Offline-signed host management update. No app data, Docker or OS changes."""
import argparse, ctypes, fcntl, hashlib, json, os, re, shutil, stat, subprocess, sys, tempfile
from pathlib import Path
ROOT=Path('/opt/jobbi-aio')
STATE=Path('/var/lib/jobbi-host-update')
PUBLIC=Path('/etc/jobbi/host-update.pub')
PIN=Path('/etc/jobbi/pilot-revision')
SERVICE=Path('/etc/systemd/system/jobbi-host-update.service')
BOOTSTRAP=Path('/usr/local/lib/jobbi/host_update.py')
SHA=re.compile('[a-f0-9]{40}')
DIGEST=re.compile('[a-f0-9]{64}')
MAX_BUNDLE=100*1024*1024
GIT_ENV={'PATH':'/usr/bin:/bin','HOME':'/root','LANG':'C','GIT_CONFIG_NOSYSTEM':'1','GIT_CONFIG_GLOBAL':'/dev/null','GIT_TERMINAL_PROMPT':'0'}
def run(*args,**kw):
    return subprocess.run(args,check=True,timeout=120,env=GIT_ENV,**kw)
def git(path,*args):
    return run('/usr/bin/git','-c','core.hooksPath=/dev/null','-c','protocol.ext.allow=never','-C',str(path),*args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True).stdout.strip()
def secure(p,kind):
    s=p.lstat()
    if s.st_uid!=0 or s.st_mode&0o022 or not kind(s.st_mode):raise ValueError('Root-owned non-writable path required: '+str(p))
    return p
def atomic(p,data,mode=0o600):
    with tempfile.NamedTemporaryFile(dir=p.parent,delete=False) as out:
        tmp=Path(out.name)
        try:
            out.write(data);out.flush();os.fchmod(out.fileno(),mode);os.fsync(out.fileno());os.replace(tmp,p)
            sync_dir(p.parent)
        finally:tmp.unlink(missing_ok=True)
def sync_dir(p):
    fd=os.open(p,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)
def validate(m):
    if not isinstance(m,dict) or set(m)!={'schema','sequence','base','target','bundle_sha256'} or type(m['schema']) is not int or m['schema']!=1 or type(m['sequence']) is not int or not 1<=m['sequence']<=2147483647:raise ValueError('Invalid host release manifest')
    for k in ('base','target'):
        if not isinstance(m[k],str) or not SHA.fullmatch(m[k]):raise ValueError('Invalid revision')
    if m['base']==m['target'] or not isinstance(m['bundle_sha256'],str) or not DIGEST.fullmatch(m['bundle_sha256']):raise ValueError('Invalid host release identity')
    return m
def copy_input(src,dest,limit):
    # Untrusted source is copied once into root-owned staging; verification
    # and Git consume the same private bytes. Refuse symlinks and special files.
    fd=os.open(src,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as inp,dest.open('xb') as out:
        s=os.fstat(inp.fileno())
        if not stat.S_ISREG(s.st_mode) or not 0<s.st_size<=limit:raise ValueError('Invalid input size')
        total=0
        while chunk:=inp.read(65536):
            total+=len(chunk)
            if total>limit:raise ValueError('Oversized input')
            out.write(chunk)
        out.flush();os.fsync(out.fileno())
def verify(package,pub=PUBLIC):
    secure(pub,stat.S_ISREG)
    manifest=package/'host-update.json';sig=package/'host-update.sig';bundle=package/'host-update.bundle'
    run('/usr/bin/openssl','dgst','-sha256','-verify',str(pub),'-signature',str(sig),str(manifest),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    m=validate(json.loads(manifest.read_bytes()))
    with bundle.open('rb') as stream:actual=hashlib.file_digest(stream,'sha256').hexdigest()
    if actual!=m['bundle_sha256']:raise ValueError('Bundle checksum mismatch')
    return m
def revision(path):
    secure(path,stat.S_ISDIR)
    v=git(path,'rev-parse','HEAD')
    if not SHA.fullmatch(v):raise ValueError('Invalid checkout')
    return v
def state():
    p=STATE/'state.json'
    if not p.exists():return {'sequence':0,'phase':'idle'}
    secure(p,stat.S_ISREG)
    d=json.loads(p.read_text())
    if type(d.get('sequence')) is not int or d.get('phase') not in ('idle','staged','switching','installed','rolling_back','rolled_back'):raise ValueError('Invalid update state')
    return d
def save(d):
    atomic(STATE/'state.json',json.dumps(d).encode())
    public={'sequence':d['sequence'],'phase':d['phase'],'installed':revision(ROOT),'target':d.get('target'),'previous':d.get('base'),'trust_configured':PUBLIC.is_file()}
    atomic(STATE/'status.json',json.dumps(public).encode(),0o644)
def exchange(a,b):
    # Linux atomic exchange: at all times /opt/jobbi-aio names a complete tree.
    libc=ctypes.CDLL(None,use_errno=True);fn=libc.renameat2
    fn.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint]
    if fn(-100,os.fsencode(a),-100,os.fsencode(b),2):raise OSError(ctypes.get_errno(),'Atomic checkout exchange failed')
    sync_dir(a.parent)
def slot(sequence):
    if type(sequence) is not int or not 1<=sequence<=2147483647:raise ValueError('Invalid slot')
    return ROOT.parent/('.jobbi-host-slot-'+str(sequence))
def stage(package):
    d=state()
    if d['phase'] not in ('idle','installed','rolled_back'):raise ValueError('Resolve pending host transaction first')
    secure(ROOT,stat.S_ISDIR)
    with tempfile.TemporaryDirectory(dir=STATE) as tmp:
        work=Path(tmp)
        for name,limit in [('host-update.json',8192),('host-update.sig',16384),('host-update.bundle',MAX_BUNDLE)]:
            copy_input(package/name,work/name,limit)
        m=verify(work,PUBLIC)
        if m['sequence']<=d['sequence'] or m['base']!=revision(ROOT):raise ValueError('Stale or incompatible host update')
        dest=slot(m['sequence'])
        if dest.exists() or dest.is_symlink():raise ValueError('Existing update slot; review')
        dest.mkdir(mode=0o755)
        dest.chmod(0o755)
        try:
            git(dest,'init')
            git(dest,'fetch','--no-tags',str(work/'host-update.bundle'),'HEAD')
            if git(dest,'rev-parse','FETCH_HEAD')!=m['target']:raise ValueError('Signed target mismatch')
            # No symlink, gitlink or special-mode entry can escape the staged tree.
            listing=git(dest,'ls-tree','-r','FETCH_HEAD')
            if any(line.split(' ',1)[0] not in ('100644','100755') for line in listing.splitlines()):raise ValueError('Unsupported checkout entry')
            git(dest,'checkout','--detach','FETCH_HEAD')
            git(dest,'remote','add','origin','https://github.com/b3njaram/AIO.git')
            if revision(dest)!=m['target'] or git(dest,'status','--porcelain'):raise ValueError('Unclean candidate')
            for required in ('scripts/owner_console.py','scripts/install-health-service.py','scripts/backup_drive_broker.py','scripts/ctl.sh'):
                secure(dest/required,stat.S_ISREG)
            # Compile without importing or executing the candidate.
            run('/usr/bin/python3','-m','compileall','-q',str(dest/'scripts'))
            # Make the candidate available to the existing non-root services.
            # Git may have inherited a restrictive first-boot umask.
            for directory,dirs,files in os.walk(dest):
                if Path(directory)==dest/'.git' or dest/'.git' in Path(directory).parents:continue
                Path(directory).chmod(0o755)
                for name in files:
                    path=Path(directory)/name
                    secure(path,stat.S_ISREG)
                    path.chmod(0o755 if path.stat().st_mode&0o100 else 0o644)
            # Retain an existing staged slot if state publication was interrupted.
            save({**m,'phase':'staged'})
        except BaseException:
            try:recorded=state().get('sequence')==m['sequence']
            except (OSError,ValueError,KeyError,TypeError):recorded=True
            if not recorded:shutil.rmtree(dest)
            raise
def boot():
    d=state()
    if d['phase'] not in ('staged','switching','rolling_back'):return
    other=slot(d['sequence'])
    current=revision(ROOT);alternate=revision(other)
    reverse=d['phase']=='rolling_back'
    before,after=(d['target'],d['base']) if reverse else (d['base'],d['target'])
    if (current,alternate)==(before,after):
        save({**d,'phase':'rolling_back' if reverse else 'switching'})
        exchange(ROOT,other)
    elif (current,alternate)!=(after,before):raise ValueError('Host update identities differ')
    if revision(ROOT)!=after:raise ValueError('Unexpected active revision')
    atomic(PIN,(after+'\n').encode(),0o644)
    save({**d,'phase':'rolled_back' if reverse else 'installed'})
def rollback():
    d=state()
    if d['phase']!='installed' or revision(ROOT)!=d['target'] or revision(slot(d['sequence']))!=d['base']:raise ValueError('No verified previous checkout')
    save({**d,'phase':'rolling_back'})
def owner_operation(request):
    """Run one owner-confirmed operation on the displayed host transaction."""
    if (set(request) != {'operation', 'command', 'sequence', 'installed', 'consent'}
            or request['operation'] != 'host-update' or request['consent'] is not True
            or type(request['sequence']) is not int or not isinstance(request['installed'], str)
            or not SHA.fullmatch(request['installed'])):
        raise ValueError('Invalid host update approval')
    secure(STATE, stat.S_ISDIR)
    with (STATE / 'lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        record = state()
        if record['sequence'] != request['sequence'] or revision(ROOT) != request['installed']:
            raise ValueError('Host revision changed since approval')
        command = request['command']
        if command == 'stage':
            package = secure(STATE / 'incoming', stat.S_ISDIR)
            stage(package)
        elif command == 'rollback':
            rollback()
        elif command == 'reboot' and record['phase'] in ('staged', 'rolling_back'):
            reverse = record['phase'] == 'rolling_back'
            expected = record['target' if reverse else 'base']
            alternate = record['base' if reverse else 'target']
            if expected != request['installed'] or revision(slot(record['sequence'])) != alternate:
                raise ValueError('Host update slots changed')
            run('/usr/bin/systemctl', '--no-block', 'reboot')
        else:
            raise ValueError('Host operation unavailable')
        return {'accepted': True}


def install():
    secure(ROOT,stat.S_ISDIR)
    STATE.mkdir(mode=0o755,exist_ok=True);secure(STATE,stat.S_ISDIR);STATE.chmod(0o755)
    BOOTSTRAP.parent.mkdir(mode=0o755,parents=True,exist_ok=True);secure(BOOTSTRAP.parent,stat.S_ISDIR);BOOTSTRAP.parent.chmod(0o755)
    # Installer only installs a stable bootstrap. It is not overwritten by
    # future host packages; replacing trust/bootstrap requires local root.
    if not BOOTSTRAP.exists():atomic(BOOTSTRAP,Path(__file__).read_bytes(),0o644)
    else:secure(BOOTSTRAP,stat.S_ISREG)
    unit='[Unit]\nDescription=Activate staged JobbiSoft management revision\nDefaultDependencies=no\nAfter=local-fs.target\nBefore=docker.service sysinit.target\n[Service]\nType=oneshot\nExecStart=/usr/bin/python3 '+str(BOOTSTRAP)+' boot\n[Install]\nWantedBy=sysinit.target\n'
    if SERVICE.exists() or SERVICE.is_symlink():
        secure(SERVICE,stat.S_ISREG)
        if SERVICE.read_text()!=unit:raise ValueError('Existing host update unit differs')
    else:atomic(SERVICE,unit.encode(),0o644)
    run('/usr/bin/systemctl','daemon-reload')
    run('/usr/bin/systemctl','enable',SERVICE.name)
    save(state())
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=['install','stage','boot','rollback','status']);p.add_argument('package',type=Path,nargs='?');p.add_argument('--confirm',action='store_true');a=p.parse_args()
    if os.geteuid()!=0:p.error('Local administrator required')
    os.umask(0o022)
    if a.action=='install':install();return
    secure(STATE,stat.S_ISDIR)
    with (STATE/'lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if a.action=='status':save(state());print((STATE/'status.json').read_text());return
        if a.action=='boot':boot();return
        if not a.confirm:p.error('Explicit local administrator confirmation required')
        if a.action=='stage' and a.package:stage(a.package)
        elif a.action=='rollback' and a.package is None:rollback()
        else:p.error('Invalid operation')
        print('Staged for the next normal reboot; customer data and apps are unchanged.')
if __name__=='__main__':
    try:main()
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):sys.exit('Host update stopped; inspect the local transaction and retained revision.')
