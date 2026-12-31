"""Authenticated recovery tools for already-mounted private independent disks."""
import contextlib,fcntl,json,os,re,shutil,subprocess,sys,threading
import backup_drive_client as drives
from pathlib import Path
from backup_mount import mount_identity
from private_origins import atomic_write
from recovery_fs import lock_record
from restore import verified_archives,metadata
ROOT=Path(__file__).resolve().parents[1]
def mounts(i):
    docker=Path(subprocess.check_output(['docker','info','--format','{{.DockerRootDir}}'],text=True).strip())
    rows=json.loads(subprocess.check_output(['findmnt','--json','--list','--output','TARGET,FSTYPE'],text=True))['filesystems']
    result={}
    for r in rows:
        p=Path(r['target'])
        if r['fstype'] not in ('ext4','xfs','btrfs') or not any(root in p.parents for root in map(Path,('/mnt','/media','/run/media'))):continue
        if p.is_symlink() or p.resolve()!=p or not p.is_dir() or not os.access(p,os.W_OK|os.X_OK):continue
        if p.stat().st_dev in (i.stat().st_dev,docker.stat().st_dev):continue
        if p==drives.TARGET:
            try:drives.check(p)
            except (OSError,ValueError,KeyError):continue
        result[mount_identity(p)]=p
    return result
def destination(i):
    p=i/'.owner-backup.json'
    if p.is_symlink() or not p.is_file() or p.stat().st_mode&0o077:return None
    d=json.loads(p.read_text());m=mounts(i).get(d['mount'])
    if m is None:return None
    b=m/'JobbiSoft-backups'
    if b.is_symlink() or not b.is_dir() or b.stat().st_mode&0o077 or b.stat().st_uid!=os.getuid():return None
    if mount_identity(b)!=d['mount']:return None
    try:drives.check(b,d['mount'])
    except (OSError,ValueError,KeyError):return None
    return b
def project(i):
    return 'jobbi-'+i.name
def catalog(i,b):
    if not b:return []
    regex=re.compile(re.escape(project(i))+r'-\d{8}T\d{6}Z')
    return [{'name':p.name,'bytes':sum(f.stat().st_size for f in p.glob('*.tar.gz') if f.is_file() and not f.is_symlink())} for p in sorted(b.iterdir(),reverse=True) if regex.fullmatch(p.name) and p.is_dir() and not p.is_symlink() and (p/'SHA256SUMS').is_file()][:100]
def status(anchor):
    from active_instance import resolve,read,sibling
    from production_cutover import candidates
    journal=read(anchor)
    pending=bool(journal and journal['state'] not in ('active','rolled-back'))
    i=sibling(anchor,journal['source']) if pending else resolve(anchor)
    b=destination(i)
    state={}
    try:
        p=i/'.owner-recovery-job.json'
        if not p.is_symlink():state=json.loads(p.read_text())
    except (OSError,ValueError):pass
    return {'mounts':[{'id':k,'label':str(v),'free':shutil.disk_usage(v).free} for k,v in mounts(i).items()],'configured':bool(b),'backups':catalog(i,b),'job':state,'cutover':{'state':journal['state'],'source':journal['source'],'target':journal['target']} if journal else None,'production':i.name,'operation_running':operation_running(anchor),'drive_management':drives.status(),'candidates':[] if pending else candidates(anchor,i)}
def write_job(i,kind,state):
    atomic_write(i/'.owner-recovery-job.json',json.dumps({'kind':kind,'state':state}).encode(),0o600)
# Serialize requests across HTTP threads. Operations survive the browser closing,
# not a host reboot; incomplete backups retain their existing recovery journal.
guard=threading.Lock()

@contextlib.contextmanager
def operation_lock(anchor):
    if not guard.acquire(blocking=False):raise ValueError('Recovery operation already running')
    try:
        with lock_record(anchor/'.owner-operation.lock') as lock:
            try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:raise ValueError('Recovery operation already running in another process') from None
            yield
    finally:guard.release()

def operation_running(anchor):
    try:
        with operation_lock(anchor):return False
    except (ValueError,BlockingIOError):return True

def request(anchor,data):
    from active_instance import resolve
    from production_cutover import promote,rollback,record_candidate
    op=data.get('operation')
    if op=='status' and set(data)=={'operation'}:return status(anchor)
    if op=='updates' and data.get('request')=={'action':'status'}:
        from release_updates import job,pending
        return {**job(anchor),'pending':bool(pending(anchor)),'running':operation_running(anchor)}
    if op=='updates' and set(data)=={'operation','request'} and data['request']=={'action':'update-all','consent':True}:
        from update_center import launch
        return launch(anchor,destination)
    if op=='updates' and set(data)=={'operation','request'}:
        q=data['request']
        if isinstance(q,dict) and set(q)=={'action','group','consent'} and q['action']=='update-group' and q['consent'] is True:
            from release_updates import APP_GROUPS
            from update_center import launch
            if not isinstance(q['group'],str) or q['group'] not in APP_GROUPS:raise ValueError('Unknown application')
            return launch(anchor,destination,q['group'])
    with operation_lock(anchor):
        if op=='updates' and set(data)=={'operation','request'}:
            import release_updates as updates
            q=data['request']
            import update_center as center
            if q=={'action':'center'}:return center.state(anchor)
            if isinstance(q,dict) and set(q)=={'action','enabled'} and q['action']=='schedule':return center.preference(anchor,q['enabled'])
            if isinstance(q,dict) and set(q)=={'action','enabled'} and q['action']=='auto-install':return center.install_preference(anchor,q['enabled'])
            if q=={'action':'check-all'}:return center.check_now(anchor)
            # Operations already owns an authenticated, claimed maintenance
            # request. Use the identical transactional update engine, but wait
            # for the verified terminal outcome before recording its receipt.
            if isinstance(q,dict) and set(q)=={'action','group','consent'} and q['action']=='update-sync' and q['consent'] is True:
                group=q['group']
                if group is not None and (not isinstance(group,str) or group not in updates.APP_GROUPS):raise ValueError('Unknown application')
                from storage_client import busy
                if busy():raise ValueError('Storage maintenance pending')
                updates.write_job(anchor,'queued')
                try:
                    result=center.update_all(anchor,destination,group=group)
                except BaseException:
                    if updates.job(anchor)['state'] not in ('review','failed','rolled_back'):updates.write_job(anchor,'failed')
                    raise
                finally:
                    try:center.check_now(anchor)
                    except Exception:pass
                return result
            if q=={'action':'check'}:return updates.check(anchor)
            if q=={'action':'groups'}:
                try:manifest=updates.fetch_manifest()
                except (OSError,ValueError,TypeError,KeyError):manifest=None
                return {'groups':updates.groups(resolve(anchor),manifest)}
            if isinstance(q,dict) and set(q)=={'action','group','consent'} and q['action']=='upstream' and q['consent'] is True:
                i=resolve(anchor);b=destination(i)
                if b is None:raise ValueError('Select independent backup drive before updating')
                return updates.apply(anchor,b,'upstream',True,group=q['group'],upstream=True)
            if q=={'action':'resume','consent':True}:updates.resume_original(anchor);return updates.job(anchor)
            if isinstance(q,dict) and set(q) in ({'action','tag','consent'},{'action','tag','consent','group'}) and q['action']=='apply' and q['consent'] is True:
                i=resolve(anchor);b=destination(i)
                if b is None:raise ValueError('Select independent backup drive before updating')
                return updates.apply(anchor,b,q['tag'],True,group=q.get('group'))
            raise ValueError('Invalid update request')
        if op=='rollback' and set(data)=={'operation','consent'}:
            rollback(anchor,data['consent'])
            from release_updates import pending,resume_original
            if pending(anchor):resume_original(anchor)
            return status(anchor)
        from release_updates import pending
        if pending(anchor):raise ValueError('Reconcile the interrupted application update first')
        i=resolve(anchor)
        if os.path.lexists(i/'.service-install-pending.json'):
            raise ValueError('Resume interrupted service installation first')
        if op=='promote' and set(data)=={'operation','candidate','consent'}:
            b=destination(i)
            if b is None:raise ValueError('Original approved backup disk required')
            promote(anchor,i,data['candidate'],b,data['consent']);return status(anchor)
        if op in ('approve-drive','eject-drive'):
            expected={'operation','id','consent'} if op=='approve-drive' else {'operation','consent'}
            if set(data)!=expected or data['consent'] is not True:raise ValueError('Explicit drive approval required')
            # Share the lock used by direct/scheduled backups and cutover.
            with lock_record(i/'.backup.lock') as lock:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                if any((i/n).exists() for n in ('.backup-running-services','.upgrade-hold.json','.production-hold.json')):raise ValueError('Maintenance in progress')
                if op=='approve-drive':
                    old=destination(i)
                    if old and old.parent!=drives.TARGET:raise ValueError('Existing different backup destination; review first')
                    d=drives.call({'operation':'approve','id':data['id'],'consent':True})
                    if d['state']=='mounted':
                        b=drives.TARGET/'JobbiSoft-backups'
                        if b.is_symlink() or not b.is_dir() or b.stat().st_uid!=os.getuid() or b.stat().st_mode&0o077 or not os.access(b,os.W_OK|os.X_OK):raise ValueError('Private backup folder is not accessible')
                        drives.check(b,d['mount'])
                        atomic_write(i/'.owner-backup.json',json.dumps({'mount':d['mount']}).encode(),0o600)
                    elif d.get('selected')==data['id'] and d.get('selected_mount'):
                        # Approval persists while the intended disk is absent; the
                        # existing identity check will make it usable on reconnection.
                        atomic_write(i/'.owner-backup.json',json.dumps({'mount':d['selected_mount']}).encode(),0o600)
                else:
                    # Normal unmount only. Do not remove another selected mounted destination.
                    d=drives.status();old=destination(i)
                    drives.call({'operation':'eject','consent':True})
                    cfg=i/'.owner-backup.json'
                    if old and old.parent==drives.TARGET or cfg.is_file() and not cfg.is_symlink() and json.loads(cfg.read_text()).get('mount')==d.get('selected_mount'):
                        cfg.unlink(missing_ok=True)
            return status(anchor)
        if op=='select' and set(data)=={'operation','mount'}:
            m=mounts(i).get(data['mount'])
            if m is None:raise ValueError('Select an available independent disk')
            b=m/'JobbiSoft-backups'
            drives.check(m,data['mount'])
            b.mkdir(mode=0o700,exist_ok=True)
            if b.is_symlink() or b.stat().st_uid!=os.getuid() or b.stat().st_mode&0o077:raise ValueError('Backup directory must be private and owned by operator')
            atomic_write(i/'.owner-backup.json',json.dumps({'mount':data['mount']}).encode(),0o600)
            return status(anchor)
        b=destination(i)
        if b is None:raise ValueError('Select the same mounted backup disk')
        if op=='stage-replacement' and set(data)=={'operation','backup','manifest','consent'} and data['consent'] is True:
            from replacement_recovery import stage
            with lock_record(i/'.backup.lock') as lock:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                if any(os.path.lexists(i/n) for n in ('.backup-running-services','.upgrade-hold.json','.production-hold.json','.app-update-intent.json')):
                    raise ValueError('Maintenance in progress')
                return stage(i,b,data['backup'],data['manifest'])
        if op=='backup' and set(data)=={'operation','consent'} and data['consent'] is True:
            if shutil.disk_usage(b).free<10*1024**3:raise ValueError('Insufficient backup space')
            if not i.is_absolute() or i.resolve()!=i or not b.is_absolute() or b.resolve()!=b:raise ValueError('Invalid backup path')
        elif op in ('verify','restore') and set(data)==({'operation','backup'} if op=='verify' else {'operation','backup','consent'}) and (op=='verify' or data['consent'] is True):
            name=data['backup']
            if name not in {x['name'] for x in catalog(i,b)}:raise ValueError('Select an exact completed backup')
            path=b/name
            drives.check(path)
            from replacement_recovery import manifest_digest
            fingerprint=manifest_digest(path)
            files=verified_archives(path);e,_,_=metadata(files['instance.tar.gz'])
            if manifest_digest(path)!=fingerprint:raise ValueError('Backup manifest changed during verification')
            if e['COMPOSE_PROJECT_NAME']!=project(i) or e['INSTANCE_DIR']!=str(i):raise ValueError('Backup belongs to another appliance instance')
            if op=='verify':
                drives.check(path)
                return {'verified':True,'name':name,'manifest':fingerprint}
            # Fresh name, fixed loopback range. Never restore over a running instance.
            candidate='recovered-'+name.rsplit('-',1)[-1].lower()
            if not re.fullmatch(r'recovered-\d{8}t\d{6}z',candidate) or path.resolve()!=path:raise ValueError('Invalid restore path')
        else:raise ValueError('Invalid recovery operation')
        # Retain previous completed backup state and detect a disappeared mount.
        before={x['name'] for x in catalog(i,b)}
        write_job(i,op,'running')
        try:
            if op=='backup':
                subprocess.run(['bash',str(ROOT/'scripts/backup.sh'),str(i),str(b),'--all-images'],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            else:
                subprocess.run([sys.executable,str(ROOT/'scripts/restore.py'),str(path),'--require-exact-images','--data-root',str(i.parent),'--name',candidate,'--base-port','19080'],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            if destination(i)!=b:raise ValueError('Backup mount changed during operation')
            if op=='backup':
                new={x['name'] for x in catalog(i,b)}-before
                if len(new)!=1:raise ValueError('Expected one new completed backup')
                newest=new.pop();verified_archives(b/newest)
                path=i/'maintenance.json'
                prior=json.loads(path.read_text()) if path.is_file() and not path.is_symlink() else {}
                prior.update(verified_backup=newest)
                atomic_write(path,json.dumps(prior).encode(),0o600)
            if op=='restore':record_candidate(i,i.parent/candidate,path)
            write_job(i,op,'complete')
        except BaseException:
            write_job(i,op,'review');raise
        return status(anchor)
