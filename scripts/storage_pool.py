#!/usr/bin/env python3
"""Fixed-purpose storage administration for an installed JobbiSoft appliance.

No arbitrary path, device name, shell command or filesystem option is accepted
from the browser. All writable targets are re-derived from current hardware
identity and the dedicated appliance configuration.
"""
import argparse, contextlib, fcntl, hashlib, json, os, re, stat, subprocess, sys, time, uuid
from pathlib import Path
from backup_drive_broker import CONFIG, root_record, identify_aliases, fstab_devices, disk_parents
from storage_manager import ancestry, source_for
from host_update import atomic as atomic_write

STATE=Path('/var/lib/jobbi-storage')
MOUNTS=Path('/mnt/jobbi-storage')
LAYOUT=STATE/'layout.json'
JOB=STATE/'job.json'
PUBLIC=STATE/'status.json'
LOCK=STATE/'lock'
ROOT=Path(__file__).resolve().parents[1]
NAME=re.compile(r'[a-z0-9][a-z0-9-]{0,35}')
ID=re.compile(r'[a-f0-9]{64}')
FSUUID=re.compile(r'[A-Za-z0-9-]{8,80}')
DATA_FS={'ext4','xfs'}
PLAIN_FS={'ext2','ext3','ext4','xfs','ntfs','exfat','vfat','fat'}
PREVIEW_FS={'ext2','ext3','ext4','xfs','ntfs','exfat','vfat'}
PENDING={'queued','copying','switching','restart','formatting'}
def output(*args,timeout=30):
    return subprocess.check_output(args,text=True,stderr=subprocess.DEVNULL,timeout=timeout)
def run(*args,timeout=120):
    subprocess.run(args,check=True,timeout=timeout,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
def now():return int(time.time())
def path_id(value):return hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()
def directory(path,mode=0o700):
    path.mkdir(mode=mode,exist_ok=True)
    s=path.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid!=0 or s.st_mode&0o022:raise ValueError('Unsafe managed directory')
def write(path,data,mode=0o600):
    atomic_write(path,json.dumps(data,sort_keys=True).encode(),mode)
    fd=os.open(path.parent,os.O_DIRECTORY);os.fsync(fd);os.close(fd)
def record(path,default):
    try:
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    except FileNotFoundError:return default
    with os.fdopen(fd,'r') as f:
        s=os.fstat(f.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=0 or s.st_mode&0o077 or s.st_size>4*1024*1024:raise ValueError('Invalid storage journal')
        return json.load(f)
def layout():return record(LAYOUT,{'schema':1,'volumes':{},'bindings':{},'retained':{}})
def job():return record(JOB,{'phase':'idle'})
def save_job(j):
    write(JOB,j)
    publish()
def save_layout(s):
    write(LAYOUT,s)
    publish()
def publish():
    j=job();s=layout()
    # Non-secret mount identity and transaction status for unprivileged guards.
    b=[{'project':x['project'],'target':x['target'],'uuid':s['volumes'][x['volume']]['uuid'],
        'source':x['external'],'mount_root':s['volumes'][x['volume']].get('fsroot','/')} for x in s['bindings'].values()]
    write(PUBLIC,{'phase':j['phase'],'bindings':b,'volumes':list(s['volumes'].values())},0o644)
def ensure():
    directory(STATE,0o755);directory(MOUNTS,0o755)
    STATE.chmod(0o755);MOUNTS.chmod(0o755)
    if not PUBLIC.exists():publish()
@contextlib.contextmanager
def locked():
    ensure()
    fd=os.open(LOCK,os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield
    finally:os.close(fd)

def nodes():
    raw=json.loads(output('lsblk','--json','--bytes','--paths','--tree','--output',
        'NAME,KNAME,TYPE,SIZE,FSTYPE,UUID,LABEL,MOUNTPOINTS,RO,MODEL,WWN,SERIAL,ROTA,TRAN,PKNAME'))['blockdevices']
    result={}
    def visit(rows,parent=None):
        for row in rows:
            key=row['kname'];d=result.setdefault(key,{k:v for k,v in row.items() if k!='children'})
            d.setdefault('parents',set());d.setdefault('children',set())
            if parent:d['parents'].add(parent);result[parent]['children'].add(key)
            visit(row.get('children',[]),key)
    visit(raw);return result

def protected(config,n):
    out=set()
    for p in ('/',config['data'],config['docker']):
        disks=disk_parents(n,source_for(p))
        if not disks:raise ValueError('Cannot identify appliance system and data disks')
        out|=disks
    # Existing configured mounts (including swap and independent backup disks)
    # are not candidates for formatting or adoption.
    for key in fstab_devices():
        if key in n:out|=disk_parents(n,key)
    approved=Path('/var/lib/jobbi/backup-drive/approved.json')
    if approved.exists():
        identity=root_record(approved)['identity']
        for key,d in n.items():
            if d['type']=='disk' and (d.get('wwn') or d.get('serial'))==identity['hardware']:out.add(key)
    return out

def choices(n,aliases,protected_disks,s):
    """Read-only classification of physical devices and direct partitions."""
    result={}
    registered=s['volumes']
    for key,d in n.items():
        if d['type'] not in ('disk','part'):continue
        disks=disk_parents(n,key)
        disk=n[next(iter(disks))] if len(disks)==1 else {}
        hardware=disk.get('wwn') or disk.get('serial')
        members={k for k in n if disks & disk_parents(n,k)}
        fs=d.get('fstype') or ''
        alias=next(iter(aliases.get(key,[])),None)
        ident={'alias':alias,'hardware':hardware,'size':int(d.get('size') or 0),
               'uuid':d.get('uuid') or '', 'filesystem':fs}
        keyid=path_id(ident)
        known=next((v for v in registered.values() if v['identity']==ident),None)
        other_managed={v['identity']['hardware'] for v in registered.values() if v.get('kind')!='builtin'}
        simple=bool(alias and hardware and ident['size'] and len(disks)==1 and not d.get('ro') and not d['children']
            and not any(n[k]['type'] not in ('disk','part') or (n[k].get('fstype') or '') in
                        ('swap','LVM2_member','linux_raid_member','crypto_LUKS','zfs_member') for k in members))
        in_use=any(m for k in members for m in n[k].get('mountpoints') or [])
        safe=simple and not disks&protected_disks and not in_use and hardware not in other_managed
        # Several existing partitions of one drive may be enrolled separately,
        # provided their only active mounts are already managed by this pool.
        managed_targets={str(volume_mount(v)) for v in registered.values()}
        managed_targets.update(x['target'] for x in s.get('bindings',{}).values())
        siblings_ok=simple and not disks&protected_disks and all(
            not m or m in managed_targets for k in members for m in n[k].get('mountpoints') or [])
        valid_uuid=bool(FSUUID.fullmatch(ident['uuid']) and sum(
            str(x.get('uuid') or '').lower()==ident['uuid'].lower() for x in n.values())==1)
        result[keyid]={'id':keyid,'identity':ident,'device':key,'label':str(d.get('label') or disk.get('model') or Path(key).name)[:100],
            'model':str(disk.get('model') or '')[:100],'serial':str(disk.get('serial') or '')[-40:],
            'kind':d['type'],'media':'HDD' if disk.get('rota') in (True,1,'1') else 'SSD' if disk.get('rota') in (False,0,'0') else 'Unknown',
            'transport':str(disk.get('tran') or ''),'protected':bool(disks&protected_disks),
            'mounts':[str(m) for m in d.get('mountpoints') or [] if m], 'volume':known['id'] if known else None,
            'can_format':bool(safe and not known and (not fs or fs in PLAIN_FS)),
            'can_attach':bool(siblings_ok and not known and valid_uuid and fs in DATA_FS and not any(d.get('mountpoints') or [])),
            'can_inspect':bool((safe or siblings_ok) and fs in PREVIEW_FS and not any(d.get('mountpoints') or []) or known)}
    return result

def physical_drives(n,aliases,protected_disks,drives):
    """Presentation only. Keep all action IDs and authorization unchanged."""
    actions={d['device']:d['id'] for d in drives}
    result=[]
    for key,d in sorted(n.items()):
        if d['type']!='disk':continue
        hardware=d.get('wwn') or d.get('serial') or next(iter(aliases.get(key,[])),key)
        group={'id':str(hardware)+'|'+str(next(iter(aliases.get(key,[])),key)),
               'device':key,'label':str(d.get('model') or d.get('label') or Path(key).name),
               'size':int(d.get('size') or 0),'protected':key in protected_disks,
               'action_id':actions.get(key),'volumes':[]}
        for volume,v in sorted(n.items()):
            if volume==key or key not in disk_parents(n,volume):continue
            parents=disk_parents(n,volume)
            group['volumes'].append({'device':volume,'label':str(v.get('label') or Path(volume).name),
               'kind':v['type'],'size':int(v.get('size') or 0),'filesystem':v.get('fstype') or '',
               'mounts':[str(m) for m in v.get('mountpoints') or [] if m],
               'shared':len(parents)>1,'action_id':actions.get(volume)})
        result.append(group)
    return result

def inventory(config,s=None):
    n=nodes();return choices(n,identify_aliases(),protected(config,n),s or layout())
def safe_device(d):
    a=Path(d['identity']['alias'] or '/not-a-device')
    if not re.fullmatch(r'/dev/disk/by-id/[A-Za-z0-9_.:+-]+',str(a)) or not a.is_symlink() or str(a.resolve(strict=True))!=d['device']:
        raise ValueError('Drive identity changed; refresh disks')
    st=a.stat()
    if not stat.S_ISBLK(st.st_mode):raise ValueError('Selected device is not a block device')
    holders=Path('/sys/class/block')/Path(d['device']).name/'holders'
    if any(holders.iterdir()):raise ValueError('Drive is in use by another block device')
    return str(a)
def selected(config,ident,permission):
    if not isinstance(ident,str) or not ID.fullmatch(ident):raise ValueError('Refresh and select an exact device')
    d=inventory(config).get(ident)
    if not d or not d[permission]:raise ValueError('Drive changed, is mounted, reserved, or protected')
    return d
def signatures(d):
    return json.loads(output('wipefs','--no-act','--json',safe_device(d)))['signatures']
def format_disk(config,request):
    d=selected(config,request['id'],'can_format')
    if request['confirm']!='ERASE '+d['id'][-8:]:raise ValueError('Enter the exact erase confirmation')
    sig=signatures(d)
    fs=d['identity']['filesystem']
    if any(x.get('type') not in PLAIN_FS or x.get('type')!=fs for x in sig) or (fs and not sig):
        raise ValueError('Partition table, RAID, encryption or unknown signatures: specialist review required')
    # Re-read the actual disk identity and signature list immediately before write.
    fresh=selected(config,d['id'],'can_format')
    if fresh!=d or signatures(fresh)!=sig:raise ValueError('Drive changed; refresh and retry')
    run('/usr/sbin/mkfs.ext4','-F','-L','JobbiStorage',safe_device(fresh),timeout=1800)
    run('/usr/bin/udevadm','settle',timeout=30)
    return {'formatted':True,'message':'Formatted as ext4. Refresh and attach the new volume.'}

def volume_mount(v):return MOUNTS/('volume-'+v['id'][:24])
def volume_data_root(v):
    base=volume_mount(v)/'JobbiSoft-data'
    folder=v.get('folder')
    if folder is None:return base
    if not isinstance(folder,str) or not NAME.fullmatch(folder):raise ValueError('Invalid managed volume folder')
    return base/folder

def volume_parameters(q):
    name=q.get('label');folder=q.get('folder');minimum=q.get('minimum_gb')
    if not isinstance(name,str) or not 1<=len(name.strip())<=60 or any(ord(c)<32 or ord(c)==127 for c in name):raise ValueError('Enter a volume name (1–60 characters)')
    if not isinstance(folder,str) or not NAME.fullmatch(folder):raise ValueError('Use a safe folder slug: lowercase letters, numbers and hyphens')
    if type(minimum) is not int or not 0<=minimum<=1000000:raise ValueError('Enter a valid minimum free capacity in GB')
    return name.strip(),folder,minimum*1000000000

def capacity(path):
    f=os.statvfs(path);total=f.f_blocks*f.f_frsize;free=f.f_bavail*f.f_frsize
    return {'total':total,'free':free,'used':max(0,total-free)}

def mounted_row(p):
    result=subprocess.run(['findmnt','--json','--mountpoint',str(p),'--output','TARGET,MAJ:MIN,FSTYPE,UUID,FSROOT,OPTIONS'],capture_output=True,text=True,timeout=15)
    if result.returncode==1:return None
    result.check_returncode()
    rows=json.loads(result.stdout)['filesystems']
    if len(rows)!=1 or rows[0]['target']!=str(p):raise ValueError('Unexpected mount identity')
    return rows[0]
def mount_matches(p,v,device):
    row=mounted_row(p)
    if not row:return False
    st=Path(device).stat()
    return (stat.S_ISBLK(st.st_mode) and row['maj:min']==f'{os.major(st.st_rdev)}:{os.minor(st.st_rdev)}'
        and (row.get('uuid') or '').lower()==v['uuid'].lower() and row['fstype']==v['identity']['filesystem']
        and {'rw','nodev','nosuid'}<=set(row['options'].split(',')))
def verified_volume(config,v):
    # Confirm the exact alias, hardware, size and UUID even following a reboot.
    n=nodes();d=choices(n,identify_aliases(),protected(config,n),{'volumes':{v['id']:v}}).get(v['id'])
    if not d or d['identity']!=v['identity'] or d['protected']:raise ValueError('Approved drive missing or changed')
    allowed={str(volume_mount(v))}
    allowed.update(x['target'] for x in layout()['bindings'].values() if x['volume']==v['id'])
    # A switch may have mounted a verified target immediately before journaling it.
    j=job()
    if j['phase'] in ('switching','restart','review'):
        allowed.update(x['target'] for x in j.get('items',[]) if x['volume']==v['id'])
    if any(m not in allowed for m in d['mounts']):raise ValueError('Approved drive mounted elsewhere')
    return safe_device(d)
def builtin_info(config):
    """A logical destination on the existing data filesystem, never a raw disk."""
    data=Path(config['data'])
    if not data.is_absolute() or data.resolve()!=data:raise ValueError('Unsafe data root')
    rows=json.loads(output('findmnt','--json','--target',str(data),'--output','TARGET,UUID,FSTYPE,FSROOT,OPTIONS'))['filesystems']
    if len(rows)!=1:raise ValueError('Cannot identify built-in storage')
    row=rows[0];target=Path(row['target']);root=Path(row.get('fsroot') or '')
    if (row['fstype'] not in DATA_FS or not FSUUID.fullmatch(row.get('uuid') or '') or
        not root.is_absolute() or '..' in root.parts or 'rw' not in row['options'].split(',')):
        raise ValueError('Built-in storage is not a supported writable filesystem')
    base=data/'.jobbi-storage-volumes'
    if base.resolve()!=base:raise ValueError('Unsafe built-in volume directory')
    if base.exists():directory(base)
    return base,root/base.relative_to(target),row

def builtin_source(config,v):
    base,root,row=builtin_info(config)
    if not ID.fullmatch(v['id']) or row['uuid']!=v['uuid'] or row['fstype']!=v['identity']['filesystem']:
        raise ValueError('Built-in filesystem changed')
    source=base/v['id']
    if source.resolve()!=source or not source.is_dir() or str(root/v['id'])!=v['fsroot']:
        raise ValueError('Built-in volume missing or changed')
    directory(source)
    if source.stat().st_dev!=base.stat().st_dev or mounted_row(source):
        raise ValueError('Unexpected built-in filesystem')
    return source

def builtin_matches(p,v,source):
    row=mounted_row(p)
    return bool(row and row.get('uuid')==v['uuid'] and row.get('fsroot')==v['fsroot']
        and row.get('fstype')==v['identity']['filesystem']
        and {'rw','nodev','nosuid'}<=set(row['options'].split(',')) and p.samefile(source))

def create_builtin(config,name,folder,minimum):
    base,root,row=builtin_info(config)
    if capacity(Path(config['data']))['free']<minimum:raise ValueError('Not enough free space on built-in storage')
    directory(base)
    id=path_id({'kind':'builtin','uuid':row['uuid'],'folder':folder})
    s=layout()
    if id in s['volumes']:raise ValueError('Choose a new folder name')
    source=base/id
    source.mkdir(mode=0o700) # exclusive: never adopt or overwrite an existing directory
    v={'id':id,'kind':'builtin','uuid':row['uuid'],'identity':{'filesystem':row['fstype'],'uuid':row['uuid']},
       'fsroot':str(root/id),'label':name,'folder':folder}
    try:
        mount_volume(config,v)
        s['volumes'][id]=v;save_layout(s)
    except (OSError,ValueError,subprocess.SubprocessError):
        # Never remove a directory that may now contain data. A partial mount is
        # left for inspection if its identity cannot be proven.
        p=volume_mount(v)
        if builtin_matches(p,v,source):run('/usr/bin/umount',str(p))
        raise
    return {'accepted':True,'volume':id,'path':str(volume_data_root(v))}

def mount_volume(config,v):
    p=volume_mount(v)
    if v.get('kind')=='builtin':
        source=builtin_source(config,v)
        if not mounted_row(p):
            directory(p)
            if p.stat().st_mode&0o077 or any(p.iterdir()):raise ValueError('Unmounted target is not empty and private')
            run('/usr/bin/mount','--bind',str(source),str(p))
            try:run('/usr/bin/mount','-o','remount,bind,rw,nodev,nosuid',str(p))
            except subprocess.SubprocessError:
                run('/usr/bin/umount',str(p));raise
        if not builtin_matches(p,v,source):raise ValueError('Built-in mount verification failed')
        directory(p/'JobbiSoft-data');directory(volume_data_root(v))
        return p
    device=verified_volume(config,v)
    if mounted_row(p):
        if not mount_matches(p,v,device):raise ValueError('Managed mount identity mismatch')
    else:
        directory(p)
        if p.stat().st_mode&0o077 or any(p.iterdir()):raise ValueError('Unmounted target is not empty and private')
        run('/usr/bin/mount','-t',v['identity']['filesystem'],'-o','rw,nodev,nosuid',device,str(p))
        if not mount_matches(p,v,device):raise ValueError('Managed mount verification failed')
    directory(p,0o755)
    directory(p/'JobbiSoft-data')
    if v.get('folder'):directory(volume_data_root(v))
    return p
def attach(config,id):
    d=selected(config,id,'can_attach')
    v={'id':id,'identity':d['identity'],'uuid':d['identity']['uuid'],'label':d['label']}
    s=layout()
    if id in s['volumes']:raise ValueError('Already attached')
    s['volumes'][id]=v
    # The registry is durable before mounting: a retry will reconcile it.
    save_layout(s)
    mount_volume(config,v)
def create_volume(config,q):
    # Adopt a supported, unmounted filesystem; never format existing data here.
    # The requested folder is within the broker-managed mount, never a host path.
    name,folder,minimum=volume_parameters(q)
    if q['id']=='builtin':return create_builtin(config,name,folder,minimum)
    d=selected(config,q['id'],'can_attach')
    if d['identity']['size']<minimum:raise ValueError('Selected device is smaller than the requested free capacity')
    attach(config,q['id'])
    s=layout();v=s['volumes'][q['id']]
    try:
        mount=mount_volume(config,v)
        if capacity(mount)['free']<minimum:raise ValueError('Not enough free space on this volume')
        new={**v,'label':name,'folder':folder}
        destination=volume_data_root(new)
        if destination.exists() or destination.is_symlink():raise ValueError('Choose a new folder; existing files were left untouched')
        directory(destination)
        s['volumes'][q['id']]=new;save_layout(s)
    except (OSError,ValueError,subprocess.SubprocessError):
        detach(config,q['id'],True)
        raise
    return {'accepted':True,'volume':q['id'],'path':str(destination)}

def detach(config,id,confirm):
    s=layout();v=s['volumes'].get(id)
    if not v or confirm is not True:raise ValueError('Select an attached volume')
    if v.get('kind')=='builtin':raise ValueError('Built-in storage cannot be ejected')
    if any(x['volume']==id for x in s['bindings'].values()):raise ValueError('Move assigned services elsewhere before ejecting')
    if any(x['volume']==id for x in s['retained'].values()):raise ValueError('Release retained copies after a verified backup before ejecting')
    p=volume_mount(v)
    if mounted_row(p):
        device=verified_volume(config,v)
        if not mount_matches(p,v,device):raise ValueError('Unexpected mounted filesystem')
        run('/usr/bin/umount',str(p))
    if mounted_row(p):raise ValueError('Volume is busy')
    del s['volumes'][id];save_layout(s)

def preview_entries(path,parts=()):
    if not isinstance(parts,(list,tuple)) or len(parts)>16 or any(not isinstance(x,str) or not x or x in ('.','..') or '/' in x or '\x00' in x or len(os.fsencode(x))>255 for x in parts):raise ValueError('Invalid folder selection')
    # Resolve every component with no-follow descriptors, including concurrent
    # renames. Return only filenames and sizes, not arbitrary file contents.
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        for name in parts:
            nxt=os.open(name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
            os.close(fd);fd=nxt
        return preview_fd(fd)
    finally:os.close(fd)
def preview_fd(fd):
    rows=[]
    with os.scandir(fd) as it:
        for entry in it:
            if len(rows)>=100:break
            st=entry.stat(follow_symlinks=False)
            rows.append({'name':entry.name,'type':'folder' if stat.S_ISDIR(st.st_mode) else 'symlink' if stat.S_ISLNK(st.st_mode) else 'file','bytes':st.st_size if stat.S_ISREG(st.st_mode) else None})
    u=os.fstatvfs(fd)
    return {'entries':sorted(rows,key=lambda x:x['name'].lower()),'total':u.f_blocks*u.f_frsize,'free':u.f_bavail*u.f_frsize,'limited':len(rows)==100}
def inspect_drive(config,id,parts=()):
    d=selected(config,id,'can_inspect')
    if d['volume']:
        return preview_entries(mount_volume(config,layout()['volumes'][d['volume']]),parts)
    # Separate private mount namespace, read-only without journal replay.
    result=output('/usr/bin/unshare','--mount','--propagation','private','/usr/bin/python3',str(Path(__file__).resolve()),
                  'preview',id,json.dumps(parts),timeout=60)
    return json.loads(result)
def preview_child(config,id,parts=()):
    import tempfile
    d=selected(config,id,'can_inspect');fs=d['identity']['filesystem']
    if d['volume']:raise ValueError('Use managed inspection')
    opts='ro,nodev,nosuid,noexec'
    if fs in ('ext3','ext4'):opts+=',noload'
    if fs=='xfs':opts+=',norecovery'
    if fs=='ntfs':fs='ntfs3'
    with tempfile.TemporaryDirectory(prefix='jobbi-preview-') as tmp:
        run('/usr/bin/mount','-t',fs,'-o',opts,safe_device(d),tmp)
        try:
            row=mounted_row(tmp)
            if not row or 'ro' not in row['options'].split(','):raise ValueError('Read-only mount not verified')
            return preview_entries(tmp,parts)
        finally:run('/usr/bin/umount',tmp)

def active(config):
    from active_instance import resolve
    anchor=Path(config['data'])/'laptop-test'
    i=resolve(anchor)
    if i.parent!=Path(config['data']) or not NAME.fullmatch(i.name) or i.stat().st_uid!=config['uid']:raise ValueError('Unexpected production instance')
    return i

def storage_status(config):
    s=layout();j=job()
    n=nodes();aliases=identify_aliases();protected_disks=protected(config,n)
    drives=list(choices(n,aliases,protected_disks,s).values())
    physical=physical_drives(n,aliases,protected_disks,drives)
    volumes=[]
    for v in s['volumes'].values():
        p=volume_mount(v);row=mounted_row(p)
        try:matched=bool(row and (builtin_matches(p,v,builtin_source(config,v)) if v.get('kind')=='builtin' else mount_matches(p,v,verified_volume(config,v))))
        except (OSError,ValueError,subprocess.SubprocessError):matched=False
        try:space=capacity(p) if matched else {'total':None,'free':None,'used':None}
        except OSError:matched=False;space={'total':None,'free':None,'used':None}
        volumes.append({'id':v['id'],'label':v['label'],'uuid':v['uuid'],'filesystem':v['identity']['filesystem'],
            'kind':v.get('kind','physical'),'connected':matched,'path':str(volume_data_root(v)),**space})
    try:
        from storage_migration import targets
        i=active(config);paths=targets(config,i)
        groups={}
        for k,t in paths.items():
            b=s['bindings'].get(k);volume=b['volume'] if b else 'default'
            for g in t['groups']:
                row=groups.setdefault(g,{'group':g,'volumes':set(),'paths':0})
                row['volumes'].add(volume);row['paths']+=1
        groups=[{**x,'volumes':sorted(x['volumes'])} for x in groups.values()]
    except (OSError,ValueError,KeyError,subprocess.SubprocessError):groups=[]
    base=[]
    for name in ('data','docker'):
        base.append({'kind':name,'device':os.stat(config[name]).st_dev,'path':str(config[name]),**capacity(config[name])})
    try:
        _,_,row=builtin_info(config)
        builtin_destination={'id':'builtin','free':capacity(Path(config['data']))['free'],'filesystem':row['fstype']}
    except (OSError,ValueError,KeyError,subprocess.SubprocessError):builtin_destination=None
    return {'available':True,'base':base,'builtin_destination':builtin_destination,'drives':drives,'physical_drives':physical,'volumes':volumes,'groups':sorted(groups,key=lambda x:x['group']),
            'retained':[{'id':k,'project':r['project'],'volume':r.get('volume','default'),'name':r['name']} for k,r in s['retained'].items()],
            'job':{k:j[k] for k in ('phase','message','operation','resume_phase') if k in j}}
def enqueue(config,q):
    with locked():
        if job()['phase'] in PENDING:raise ValueError('Storage operation already pending; resume it first')
        if job()['phase']=='review':raise ValueError('Resolve the interrupted storage operation first')
        op=q['operation']
        j={'phase':'queued','operation':op,'id':uuid.uuid4().hex,'request':q,'message':'Queued'}
        if op=='assign':
            from storage_migration import plan
            j.update(plan(config,q))
        if op=='format':
            d=selected(config,q['id'],'can_format')
            if q['confirm']!='ERASE '+d['id'][-8:]:raise ValueError('Enter the exact erase confirmation')
        save_job(j)
        start_worker()
def start_worker():
    run('/usr/bin/systemctl','start','--no-block','jobbi-storage-task.service')
def response(config,q):
    if not isinstance(q,dict):raise ValueError('Invalid storage request')
    if q=={'operation':'status'}:return storage_status(config)
    if q.get('operation')=='inherit' and set(q)=={'operation','source','target'}:
        from storage_migration import inherit_plan,inherit_execute
        with locked():
            if job()['phase'] in PENDING or job()['phase']=='review':raise ValueError('Finish storage maintenance before production handoff')
            j=inherit_plan(config,q)
            if j:
                save_job(j)
                try:
                    inherit_execute(config,j)
                    save_job({**j,'phase':'complete','message':'Restored project inherited storage placement.'})
                except (OSError,ValueError,subprocess.SubprocessError):
                    save_job({**j,'phase':'review','resume_phase':j['phase'],'message':'Candidate storage copy interrupted; original production data retained.'})
                    raise
            return {'accepted':True}
    if set(q) in ({'operation','id'},{'operation','id','parts'}) and q['operation']=='inspect':return inspect_drive(config,q['id'],q.get('parts',[]))
    if q=={'operation':'acknowledge','confirm':True}:
        with locked():
            j=job()
            if j['phase']!='review' or j.get('resume_phase') not in ('queued','formatting'):raise ValueError('Only a pre-migration or interrupted-format review can be acknowledged')
            save_job({'phase':'idle','message':'Review acknowledged; refresh detected drives.'})
        return {'accepted':True}
    if q=={'operation':'cancel-copy','confirm':True}:
        from storage_migration import cancel_copy
        with locked():
            j=job()
            if j['phase']!='review' or j.get('resume_phase')!='copying' or j['operation']!='assign':raise ValueError('Only interrupted pre-switch copies can be cancelled')
            cancel_copy(config,j)
            save_job({'phase':'idle','message':'Original services restored. Partial staging copies retained for review.'})
        return {'accepted':True}
    if q=={'operation':'resume','confirm':True}:
        with locked():
            j=job()
            if j['phase']=='review' and j.get('resume_phase') in ('queued','copying','switching','restart'):
                j['phase']=j.pop('resume_phase');save_job(j)
            if j['phase'] not in PENDING or j['phase']=='formatting':raise ValueError('No resumable storage job; inspect interrupted format manually')
            start_worker()
        return {'accepted':True}
    if q.get('operation')=='create-volume' and set(q)=={'operation','id','label','folder','minimum_gb','confirm'} and q['confirm'] is True:
        with locked():
            if job()['phase'] in PENDING or job()['phase']=='review':raise ValueError('Finish storage maintenance first')
            return create_volume(config,q)
    if q.get('operation')=='assign' and set(q)=={'operation','groups','volume','confirm'} and q['confirm'] is True:
        enqueue(config,q);return {'accepted':True}
    if q.get('operation')=='format' and set(q)=={'operation','id','confirm'}:
        enqueue(config,q);return {'accepted':True}
    if q.get('operation') in ('attach','detach') and set(q)=={'operation','id','confirm'} and q['confirm'] is True:
        with locked():
            if job()['phase'] in PENDING or job()['phase']=='review':raise ValueError('Finish storage maintenance first')
            (attach(config,q['id']) if q['operation']=='attach' else detach(config,q['id'],True))
        return {'accepted':True}
    if q.get('operation')=='release' and set(q)=={'operation','id','confirm'}:
        if q['confirm']!='RELEASE '+str(q['id'])[-8:]:raise ValueError('Enter the exact release confirmation')
        enqueue(config,q);return {'accepted':True}
    raise ValueError('Unsupported storage request')
def work(config):
    with locked():
        j=job()
        if j['phase'] not in PENDING:return
        try:
            if j['operation']=='format':
                if j['phase']!='queued':raise ValueError('Interrupted format; inspect disk before any retry')
                j['phase']='formatting';save_job(j);result=format_disk(config,j['request'])
            elif j['operation']=='assign':
                from storage_migration import execute
                result=execute(config,j)
            elif j['operation']=='inherit':
                from storage_migration import inherit_execute
                result=inherit_execute(config,j)
            elif j['operation']=='release':
                from storage_migration import release_retained
                result=release_retained(config,j)
            else:raise ValueError('Unknown storage job')
            save_job({**j,'phase':'complete','message':result.get('message','Complete')})
        except (OSError,ValueError,KeyError,subprocess.SubprocessError) as exc:
            phase=j['phase']
            message=str(exc)[:400] if isinstance(exc,ValueError) else 'Command failed; check storage and retry'
            save_job({**j,'phase':'review','resume_phase':phase,'message':message})
            raise
def boot(config):
    with locked():
        from storage_migration import bind,switch
        s=layout();j=job()
        # Persisted active placements are strict; unattached/missing unused
        # volumes do not prevent startup of the appliance.
        switching=j['phase']=='switching' or (j['phase']=='review' and j.get('resume_phase')=='switching')
        changing={x['key'] for x in j.get('items',[])} if switching else set()
        for b in s['bindings'].values():
            if b['key'] not in changing:bind(config,s,b)
        if switching:
            j['phase']='switching';switch(config,j)
        for v in s['volumes'].values():
            if any(b['volume']==v['id'] for b in s['bindings'].values()):continue
            try:mount_volume(config,v)
            except (OSError,ValueError,subprocess.SubprocessError):pass

def reconcile_unused(config):
    try:
        with locked():
            if job()['phase'] in PENDING or job()['phase']=='review':return
            s=layout()
            for v in s['volumes'].values():
                if not mounted_row(volume_mount(v)):
                    try:mount_volume(config,v)
                    except (OSError,ValueError,subprocess.SubprocessError):pass
    except (OSError,ValueError,BlockingIOError):pass

def install():
    if os.geteuid()!=0 or ROOT.stat().st_uid!=0 or ROOT.stat().st_mode&0o022:raise ValueError('Reviewed root-owned checkout required')
    ensure()
    # An older revision may boot without this feature only before data is assigned.
    launcher=Path('/usr/local/lib/jobbi/storage-boot.py')
    launcher.parent.mkdir(mode=0o755,parents=True,exist_ok=True)
    body=b"import json,os,sys\nfrom pathlib import Path\nscript=Path('/opt/jobbi-aio/scripts/storage_pool.py')\nif script.is_file():\n    os.execv('/usr/bin/python3',['/usr/bin/python3',str(script),'boot'])\ns=json.loads(Path('/var/lib/jobbi-storage/status.json').read_text())\nif s['bindings'] or s['phase'] not in ('idle','complete'):\n    sys.exit('Installed host revision cannot manage assigned storage')\n"
    if launcher.is_symlink() or launcher.exists() and launcher.read_bytes()!=body:raise ValueError('Existing storage boot launcher differs')
    if not launcher.exists():atomic_write(launcher,body,0o644)
    units={
      '/etc/systemd/system/jobbi-storage-task.service':'[Unit]\nDescription=JobbiSoft durable storage task\nAfter=docker.service\nRequires=docker.service\n[Service]\nType=oneshot\nUMask=0077\nExecStart=/usr/bin/python3 /opt/jobbi-aio/scripts/storage_pool.py work\nTimeoutStartSec=infinity\n',
      '/etc/systemd/system/jobbi-storage-resume.service':'[Unit]\nDescription=Resume interrupted JobbiSoft storage task\nAfter=docker.service\nRequires=docker.service\n[Service]\nType=oneshot\nExecStart=/usr/bin/systemctl start --no-block jobbi-storage-task.service\n[Install]\nWantedBy=multi-user.target\n',
      '/etc/systemd/system/docker.service.d/91-jobbi-storage-pool.conf':'[Service]\nExecStartPre=/usr/bin/python3 /usr/local/lib/jobbi/storage-boot.py\n'}
    for name,body in units.items():
        p=Path(name);p.parent.mkdir(parents=True,exist_ok=True)
        if p.is_symlink() or p.exists() and p.read_text()!=body:raise ValueError('Existing storage unit differs')
        if not p.exists():atomic_write(p,body.encode(),0o644)
    run('/usr/bin/systemctl','daemon-reload');run('/usr/bin/systemctl','enable','jobbi-storage-resume.service')
def main():
    p=argparse.ArgumentParser();p.add_argument('command',choices=('install','boot','work','preview','status','resume'));p.add_argument('id',nargs='?');p.add_argument('parts',nargs='?',default='[]');a=p.parse_args()
    if os.geteuid()!=0:p.error('Dedicated local administrator required')
    if a.command=='install':install();return
    config=root_record(CONFIG)
    if a.command=='boot':boot(config)
    elif a.command=='work':work(config)
    elif a.command=='preview':print(json.dumps(preview_child(config,a.id,json.loads(a.parts))))
    elif a.command=='status':print(json.dumps(storage_status(config),indent=2))
    elif a.command=='resume':print(json.dumps(response(config,{'operation':'resume','confirm':True})))
if __name__=='__main__':
    try:main()
    except (OSError,ValueError,KeyError,subprocess.SubprocessError) as e:sys.exit('Storage operation stopped: '+str(e))
