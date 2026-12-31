"""Read-only storage guard and exact broker requests from appliance owner."""
import json,os,stat,subprocess,sys
from pathlib import Path
from backup_drive_client import call
PUBLIC=Path('/var/lib/jobbi-storage/status.json')
def state():
    try:fd=os.open(PUBLIC,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    except FileNotFoundError:return {'phase':'idle','bindings':[],'volumes':[]}
    with os.fdopen(fd,'r') as f:
        s=os.fstat(f.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=0 or s.st_mode&0o022 or s.st_size>4*1024*1024:raise ValueError('Invalid managed storage status')
        return json.load(f)
def busy():
    return state()['phase'] in ('queued','copying','switching','restart','formatting','review')
def guard(instance):
    s=state()
    if s['phase'] in ('queued','copying','switching','restart','formatting','review'):raise ValueError('Storage maintenance pending; resume or inspect Storage Manager')
    for b in s['bindings']:
        if b['project']!='jobbi-'+Path(instance).name:continue
        raw=subprocess.check_output(['findmnt','--json','--mountpoint',b['target'],'--output','TARGET,UUID,FSROOT'],text=True,timeout=10)
        rows=json.loads(raw)['filesystems']
        # The mount UUID and path within that filesystem must agree, so a
        # different directory on the same disk is not accidentally accepted.
        source=Path(b['source']).relative_to('/mnt/jobbi-storage')
        if len(source.parts)<4 or not source.parts[0].startswith('volume-') or source.parts[1]!='JobbiSoft-data' or '..' in source.parts:raise ValueError('Invalid managed source path')
        root=Path(b.get('mount_root','/'))
        if not root.is_absolute() or '..' in root.parts:raise ValueError('Invalid managed filesystem root')
        rel=str(root/Path(*source.parts[1:]))
        if len(rows)!=1 or rows[0].get('uuid')!=b['uuid'] or rows[0].get('fsroot')!=rel:
            raise ValueError('Assigned application storage missing or changed')
def independent(path):
    s=state()
    physical=[v for v in s['volumes'] if v.get('kind') not in ('builtin','allocated')]
    if not physical:return
    from storage_manager import topology,source_for,ancestry
    n=topology();source=source_for(path)
    disks={k for k in ancestry(n,source) if n[k]['type']=='disk'}
    if not disks:raise ValueError('Cannot verify backup storage independence')
    hardware={n[k].get('wwn') or n[k].get('serial') for k in disks}
    if any(v['identity']['hardware'] in hardware for v in physical):
        raise ValueError('Backup destination overlaps managed application storage')
def request(q,timeout=90):
    return call({'operation':'storage-pool','request':q},timeout=timeout)
def inherit(source,target):
    if not any(b['project']=='jobbi-'+source.name for b in state()['bindings']):return
    request({'operation':'inherit','source':source.name,'target':target.name},timeout=86400)
if __name__=='__main__':
    try:
        if sys.argv[1]=='independent':independent(Path(sys.argv[2]))
        else:guard(Path(sys.argv[1]))
    except (OSError,ValueError,KeyError,subprocess.SubprocessError) as e:sys.exit('Storage guard: '+str(e))
