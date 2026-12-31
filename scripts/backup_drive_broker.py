#!/usr/bin/env python3
"""Dedicated appliance backup disk broker. No formatting, shell or arbitrary paths."""
import argparse, hashlib, json, os, pwd, re, socket, socketserver, stat, struct, subprocess, sys, time
from pathlib import Path
from storage_manager import topology, ancestry, source_for
from private_origins import atomic_write
from backup_mount import mount_identity

ROOT=Path(__file__).resolve().parents[1]
TARGET=Path('/mnt/jobbi-managed-backup')
STATE=Path('/var/lib/jobbi/backup-drive')
CONFIG=Path('/etc/jobbi/backup-drive.json')
SOCKET=Path('/run/jobbi-backup-drive/broker.sock')
FILESYSTEMS={'ext4','xfs'}
UUID=re.compile(r'[a-fA-F0-9-]{8,80}')
ALIAS=re.compile(r'/dev/disk/by-id/[A-Za-z0-9_.:+-]{1,220}')
IDENT=re.compile(r'[a-f0-9]{64}')
def cmd(*args):
    return subprocess.check_output(args,text=True,stderr=subprocess.DEVNULL,timeout=20)
def run(*args):
    subprocess.run(args,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30)
def root_record(p):
    s=p.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_uid!=0 or s.st_mode&0o077 or s.st_size>8192:raise ValueError('Unsafe root configuration')
    return json.loads(p.read_text())
def write(p,d):atomic_write(p,json.dumps(d).encode(),0o600)
def secure_dir(p,mode):
    p.mkdir(mode=mode,exist_ok=True)
    s=p.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid!=0 or s.st_mode&0o022:raise ValueError('Unsafe host directory')
def disk_parents(nodes,key):
    return {k for k in ancestry(nodes,key) if nodes[k]['type']=='disk'}
def fstab_devices():
    rows=json.loads(cmd('findmnt','--fstab','--evaluate','--json','--output','SOURCE')).get('filesystems',[]) or []
    result=set()
    for row in rows:
        src=(row.get('source') or '').split('[',1)[0]
        if src.startswith('/dev/'):result.add(str(Path(src).resolve()))
    return result
def identify_aliases():
    result={}
    for p in sorted(Path('/dev/disk/by-id').glob('*')):
        if ALIAS.fullmatch(str(p)) and p.is_symlink():
            try:result.setdefault(str(p.resolve(strict=True)),[]).append(str(p))
            except OSError:continue
    return result
def select_devices(nodes,aliases,protected,registered=(),allowed_target=str(TARGET)):
    """Pure discovery policy: only simple independent disk/partition filesystems."""
    result={}
    for key,d in nodes.items():
        if d['type'] not in ('disk','part') or d.get('ro') or d.get('fstype') not in FILESYSTEMS or not UUID.fullmatch(d.get('uuid') or '') or d.get('children'):continue
        disks=disk_parents(nodes,key)
        if len(disks)!=1 or disks&protected:continue
        disk=nodes[next(iter(disks))]
        hardware=disk.get('wwn') or disk.get('serial')
        if not isinstance(hardware,str) or not hardware.strip() or len(hardware)>256:continue
        members={k for k in nodes if disk_parents(nodes,k)&disks}
        if members&set(registered):continue
        if any(nodes[k]['type'] not in ('disk','part') or nodes[k].get('fstype') in ('swap','LVM2_member','linux_raid_member','crypto_LUKS','zfs_member','btrfs') for k in members):continue
        if any(m and not (k==key and m==allowed_target) for k in members for m in (nodes[k].get('mountpoints') or [])):continue
        if sum(1 for x in nodes.values() if (x.get('uuid') or '').lower()==d['uuid'].lower())!=1:continue
        for alias in aliases.get(key,[]):
            if not ALIAS.fullmatch(alias):continue
            identity={'uuid':d['uuid'],'fstype':d['fstype'],'alias':alias,'hardware':hardware}
            ident=hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()
            result[ident]={'identity':identity,'device':key,'size':int(d.get('size') or 0),'label':str(disk.get('model') or 'Backup drive').strip()[:100]}
            # One stable alias per filesystem; no duplicate choices.
            break
    return result
def inventory(config):
    # --tree retains the physical ancestry even for device-mapper volumes.
    raw=json.loads(cmd('lsblk','--json','--bytes','--paths','--tree','--output','NAME,KNAME,TYPE,SIZE,FSTYPE,UUID,MOUNTPOINTS,RO,MODEL,WWN,SERIAL'))['blockdevices']
    nodes={}
    def walk(rows,parent=None):
        for row in rows:
            k=row['kname'];entry=nodes.setdefault(k,{a:b for a,b in row.items() if a!='children'})
            entry.setdefault('parents',set());entry.setdefault('children',set())
            if parent:entry['parents'].add(parent);nodes[parent]['children'].add(k)
            walk(row.get('children',[]),k)
    walk(raw)
    protected=set()
    for p in ('/',config['data'],config['docker']):
        key=source_for(p)
        parents=disk_parents(nodes,key)
        if not parents:raise ValueError('Cannot identify protected physical disks')
        protected.update(parents)
    # A registered service drive is never eligible as an independent backup, even when disconnected.
    from storage_pool import layout
    reserved={v['identity']['hardware'] for v in layout()['volumes'].values() if v.get('kind') not in ('builtin','allocated')}
    protected|={k for k,d in nodes.items() if d['type']=='disk' and (d.get('wwn') or d.get('serial')) in reserved}
    return select_devices(nodes,identify_aliases(),protected,fstab_devices())
def mounted():
    result=subprocess.run(['findmnt','--json','--mountpoint',str(TARGET),'--output','TARGET,MAJ:MIN,FSTYPE,UUID,OPTIONS'],capture_output=True,text=True,timeout=10)
    if result.returncode==1:return None
    result.check_returncode()
    rows=json.loads(result.stdout)['filesystems']
    if len(rows)!=1 or rows[0]['target']!=str(TARGET):raise ValueError('Unexpected managed mount')
    return rows[0]
def matches(row,d):
    if row is None:return False
    alias=Path(d['identity']['alias'])
    if not alias.is_symlink() or str(alias.resolve(strict=True))!=d['device']:return False
    s=alias.stat()
    return stat.S_ISBLK(s.st_mode) and row['maj:min']==f'{os.major(s.st_rdev)}:{os.minor(s.st_rdev)}' and row['fstype']==d['identity']['fstype'] and (row.get('uuid') or '').lower()==d['identity']['uuid'].lower() and {'rw','nodev','nosuid','noexec'}<=set(row['options'].split(','))
def private_backup_directory(config):
    # Never chmod/chown existing customer files or the filesystem root. Use a
    # no-follow directory descriptor for the only directory we may create.
    fd=os.open(TARGET,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        created=False
        try:os.mkdir('JobbiSoft-backups',0o700,dir_fd=fd);created=True
        except FileExistsError:pass
        child=os.open('JobbiSoft-backups',os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
        try:
            if created:os.fchown(child,config['uid'],config['gid']);os.fchmod(child,0o700);os.fsync(child);os.fsync(fd)
            s=os.fstat(child)
            if s.st_uid!=config['uid'] or s.st_mode&0o077:raise ValueError('Existing backup folder ownership or privacy differs')
        finally:os.close(child)
    finally:os.close(fd)
def state():
    p=STATE/'approved.json'
    if not p.exists() and not p.is_symlink():return None
    d=root_record(p)
    if set(d)!={'id','identity','stale'} or not IDENT.fullmatch(d['id']) or type(d['stale']) is not bool:raise ValueError('Invalid approved disk record')
    return d
def store(d):
    write(STATE/'approved.json',d)
    fd=os.open(STATE,os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)
def reconcile(config):
    selected=state()
    row=mounted()
    if not selected:return 'review' if row else 'not_selected'
    choices=inventory(config);d=choices.get(selected['id'])
    if not d or d['identity']!=selected['identity']:
        if row and not selected['stale']:store({**selected,'stale':True})
        return 'review' if row else 'disconnected'
    if row:
        if selected['stale'] or not matches(row,d):
            if not selected['stale']:store({**selected,'stale':True})
            return 'review'
    else:
        # This directory is inaccessible to the operator while unmounted.
        secure_dir(TARGET,0o700)
        if TARGET.stat().st_mode&0o077 or any(TARGET.iterdir()):raise ValueError('Unmounted target must be empty and private')
        # Recheck UUID/alias/physical ancestry immediately before mount.
        fresh=inventory(config).get(selected['id'])
        if not fresh or fresh!=d:raise ValueError('Drive identity changed')
        run('/usr/bin/mount','-t',d['identity']['fstype'],'-o','rw,nodev,nosuid,noexec',d['identity']['alias'],str(TARGET))
        if not matches(mounted(),d):raise ValueError('Mounted device identity mismatch')
        if selected['stale']:store({**selected,'stale':False})
    private_backup_directory(config)
    return 'mounted'
def response(config,request):
    if not isinstance(request,dict):raise ValueError('Invalid request')
    op=request.get('operation')
    if op=='storage-pool' and set(request)=={'operation','request'}:
        import storage_pool
        if not storage_pool.PUBLIC.exists():return {'available':False,'message':'Install the storage manager on the appliance first.'}
        try:return storage_pool.response(config,request['request'])
        except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as e:
            return {'error':str(e)[:400] if isinstance(e,ValueError) else 'Storage unavailable or busy; refresh and check the disk.'}
    if request=={'operation':'ssh-listener-prepare','consent':True} and request['consent'] is True:
        from provision_ssh_support import ensure_host
        return {'host_key':ensure_host()}
    if op=='ssh-listener-apply' and set(request)=={'operation','consent','technician_key','host_key'} and request['consent'] is True:
        from provision_ssh_support import ensure_host,install_listener,key,ROOT as SUPPORT_ROOT,UNIT as SUPPORT_UNIT
        if key(request['host_key'])!=ensure_host():raise ValueError('Support host identity mismatch')
        from standing_support import enabled
        if enabled():raise ValueError('Revoke standing support before configuring diagnostics')
        # install_listener accepts only exact existing artifacts; conflicts remain fail-closed.
        install_listener(key(request['technician_key']))
        run('/usr/bin/loginctl','enable-linger',pwd.getpwuid(config['uid']).pw_name)
        return {'configured':True}
    if op in ('ssh-standing-enable','ssh-standing-disable','ssh-standing-reconnect') and set(request)=={'operation','consent'} and request['consent'] is True:
        from standing_support import enable,disable,reconnect
        instance=Path(config['data'])/'laptop-test'
        if instance.stat().st_uid!=config['uid']:raise ValueError('Unexpected operator')
        if op=='ssh-standing-enable':enable(instance)
        elif op=='ssh-standing-reconnect':reconnect()
        else:disable()
        return {'accepted':True}
    if op == 'host-update':
        from host_update import owner_operation,state as host_state,slot
        from storage_pool import layout,job,PENDING
        if job()['phase'] in PENDING or job()['phase']=='review':raise ValueError('Finish storage maintenance before a host update')
        if layout()['bindings'] and request.get('command') in ('rollback','reboot'):
            h=host_state()
            if h['phase'] in ('installed','staged','rolling_back') and not (slot(h['sequence'])/'scripts/storage_pool.py').is_file():
                raise ValueError('Move application storage back before activating a host revision without Storage Manager')
        return owner_operation(request)
    if op=='status' and set(request)=={'operation'}:
        selected=state()
        try:
            current=reconcile(config)
            choices=inventory(config)
        except (OSError,ValueError,KeyError,subprocess.SubprocessError):
            current='review';choices={}
        rows=[{'id':k,'label':v['label'],'size':v['size'],'filesystem':v['identity']['fstype'],'uuid_suffix':v['identity']['uuid'][-8:]} for k,v in choices.items()]
        result={'available':True,'state':current,'selected':selected['id'] if selected else None,'drives':rows}
        if selected:
            identity=selected['identity']
            result['selected_mount']=hashlib.sha256(json.dumps([str(TARGET),identity['fstype'],identity['uuid']]).encode()).hexdigest()
        if current=='mounted':result['mount']=mount_identity(TARGET)
        return result
    if op in ('approve','eject'):
        from storage_pool import job,PENDING
        if job()['phase'] in PENDING or job()['phase']=='review':raise ValueError('Finish application storage maintenance first')
    if op=='approve' and set(request)=={'operation','id','consent'} and request['consent'] is True and isinstance(request['id'],str) and IDENT.fullmatch(request['id']):
        d=inventory(config).get(request['id'])
        if not d:raise ValueError('Selected independent drive not available')
        previous=state()
        if previous and previous['id']!=request['id']:raise ValueError('Safely disconnect previous backup drive first')
        if not previous:
            if mounted():raise ValueError('Unexpected existing mount')
            store({'id':request['id'],'identity':d['identity'],'stale':False})
        return response(config,{'operation':'status'})
    if op=='eject' and set(request)=={'operation','consent'} and request['consent'] is True:
        selected=state()
        if not selected:raise ValueError('No approved backup disk')
        row=mounted()
        if row:
            d=inventory(config).get(selected['id'])
            # A stale disconnected mount is not silently replaced. A normal
            # unmount is still allowed for the fixed broker-owned mountpoint.
            if not d or not matches(row,d):
                if not selected['stale']:raise ValueError('Unexpected mount; inspect')
                if row['fstype']!=selected['identity']['fstype'] or (row.get('uuid') or '').lower()!=selected['identity']['uuid'].lower():raise ValueError('Unknown mounted filesystem')
            run('/usr/bin/umount',str(TARGET))
            if mounted():raise ValueError('Drive is still mounted')
        (STATE/'approved.json').unlink()
        fd=os.open(STATE,os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)
        return response(config,{'operation':'status'})
    raise ValueError('Unsupported operation')
class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(5)
        _,uid,_=struct.unpack('3i',self.connection.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize('3i')))
        if uid not in (0,self.server.config['uid']):return
        try:
            raw=self.rfile.readline(2049)
            if not raw.endswith(b'\n') or len(raw)>2048:raise ValueError('Request too large')
            request=json.loads(raw)
            if uid==0 and request!={'operation':'status'}:raise ValueError('Root monitoring is read-only')
            answer=response(self.server.config,request)
        except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):answer={'error':'Drive unavailable, in use or requires review'}
        try:self.wfile.write(json.dumps(answer).encode()+b'\n')
        except OSError:pass
def serve():
    config=root_record(CONFIG)
    if os.geteuid()!=0 or config['uid']==0:raise ValueError('Dedicated root service required')
    # Compatibility migration for older appliances: the signed host updater
    # swaps the checkout at boot but intentionally retains the original units.
    # This already-installed root service can repair the old SSH unit once,
    # even if the SSH service itself failed before its Python worker ran.
    try:
        from provision_ssh_support import migrate_listener_boot
        migrate_listener_boot()
    except (OSError,ValueError,subprocess.SubprocessError) as exc:
        print('SSH listener startup migration requires local review: '+str(exc),file=sys.stderr,flush=True)
    secure_dir(STATE,0o700)
    secure_dir(TARGET.parent,0o755)
    secure_dir(SOCKET.parent,0o755)
    if SOCKET.exists() or SOCKET.is_symlink():
        if not stat.S_ISSOCK(SOCKET.lstat().st_mode) or SOCKET.lstat().st_uid!=0:raise ValueError('Invalid broker socket')
        SOCKET.unlink()
    with socketserver.UnixStreamServer(str(SOCKET),Handler) as server:
        server.config=config;server.timeout=5
        os.chown(SOCKET,0,config['gid']);SOCKET.chmod(0o660)
        next_check=0
        while True:
            if time.monotonic()>=next_check:
                try:
                    reconcile(config)
                    from storage_pool import PUBLIC,reconcile_unused
                    if PUBLIC.exists():reconcile_unused(config)
                except (OSError,ValueError,KeyError,subprocess.SubprocessError):pass
                next_check=time.monotonic()+15
            server.handle_request()
def install(operator,data):
    if os.geteuid()!=0 or ROOT.stat().st_uid!=0 or ROOT.stat().st_mode&0o022 or (ROOT/'scripts').stat().st_uid!=0 or (ROOT/'scripts').stat().st_mode&0o022 or any(p.is_symlink() or p.stat().st_uid!=0 or p.stat().st_mode&0o022 for p in (ROOT/'scripts').glob('*.py')):raise ValueError('Root-owned reviewed source required')
    user=pwd.getpwnam(operator)
    if user.pw_uid==0:raise ValueError('Non-root owner required')
    docker=Path(cmd('docker','info','--format','{{.DockerRootDir}}').strip()).resolve(strict=True)
    data=Path(data).resolve(strict=True)
    if not data.is_dir() or not docker.is_dir():raise ValueError('Existing data and Docker roots required')
    secure_dir(CONFIG.parent,0o755)
    secure_dir(STATE.parent,0o700);secure_dir(STATE,0o700)
    cfg={'uid':user.pw_uid,'gid':user.pw_gid,'data':str(data),'docker':str(docker)}
    if CONFIG.exists() or CONFIG.is_symlink():
        if root_record(CONFIG)!=cfg:raise ValueError('Existing drive broker identity differs')
    else:write(CONFIG,cfg)
    unit=Path('/etc/systemd/system/jobbi-backup-drive.service')
    body='[Unit]\nDescription=Jobbi approved backup drive broker\nAfter=local-fs.target\nRequiresMountsFor='+str(data)+' '+str(docker)+'\n[Service]\nType=simple\nUMask=0077\nRuntimeDirectory=jobbi-backup-drive\nRuntimeDirectoryMode=0755\nExecStart=/usr/bin/python3 '+str(ROOT/'scripts/backup_drive_broker.py')+'\nRestart=on-failure\nRestartSec=5\n[Install]\nWantedBy=multi-user.target\n'
    if unit.is_symlink() or unit.exists() and unit.read_text()!=body:raise ValueError('Existing drive broker unit differs')
    if not unit.exists():atomic_write(unit,body.encode(),0o644)
    run('systemctl','daemon-reload');run('systemctl','enable','--now',unit.name)
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--install',action='store_true');p.add_argument('--operator');p.add_argument('--data',type=Path);a=p.parse_args()
    if a.install:
        if not a.operator or not a.data:p.error('Provide existing operator and data root')
        install(a.operator,a.data)
    else:serve()
if __name__=='__main__':main()
