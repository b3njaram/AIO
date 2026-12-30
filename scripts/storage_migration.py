"""Journaled cold copy, bind mounts and exact restart of an appliance project."""
import contextlib, fcntl, hashlib, json, os, re, shutil, stat, subprocess
from pathlib import Path
import storage_pool as p
from service_disabled import ALL_GROUPS
from production_cutover import snapshot
from active_instance import resolve
from restore import verified_archives,metadata
from backup_mount import mount_identity

def safe_path(path):
    path=Path(path)
    if not path.is_absolute() or path.resolve()!=path or not path.is_dir():raise ValueError('Storage directory missing or contains a symlink')
    return path
def roots(config):
    return Path(config['data']),Path(config['docker'])
def targets(config,i):
    """Read only actual container mounts with fixed owner/project scope."""
    safe_path(i)
    group_for={service:group for group,services in ALL_GROUPS.items() for service in services}
    project='jobbi-'+i.name
    data,docker=roots(config);result={}
    ids=p.output('docker','ps','-aq','--filter','label=com.docker.compose.project='+project).split()
    for cid in ids:
        if not re.fullmatch(r'[a-f0-9]{12,64}',cid):raise ValueError('Unexpected Docker container identity')
        service=p.output('docker','inspect','--format','{{index .Config.Labels "com.docker.compose.service"}}',cid).strip()
        group=group_for.get(service)
        if not group:continue # Host telemetry and launcher stay on the appliance disk.
        mounts=json.loads(p.output('docker','inspect','--format','{{json .Mounts}}',cid))
        for m in mounts:
            source=Path(m['Source']) if m.get('Source') else None
            if not source:continue
            if m['Type']=='bind' and i/'data' in source.parents:
                rel=source.relative_to(i/'data')
                # Root-owned storage only accepts actual app data folders;
                # no mounts of source code, Docker socket, or secret configuration.
                if any(not re.fullmatch(r'[A-Za-z0-9_.-]+',x) or x in ('.','..') for x in rel.parts):
                    raise ValueError('Unsupported application data path')
                name='data-'+str(rel).replace('/','--')
            elif m['Type']=='volume':
                volume=m.get('Name','')
                if not re.fullmatch(re.escape(project)+r'_[a-z0-9-]+',volume):raise ValueError('Unsupported volume identity')
                info=json.loads(p.output('docker','volume','inspect',volume))
                if len(info)!=1 or info[0]['Driver']!='local' or info[0].get('Options') or info[0].get('Labels',{}).get('com.docker.compose.project')!=project:
                    raise ValueError('Unsupported Docker volume driver or ownership')
                expected=docker/'volumes'/volume/'_data'
                if source!=expected or info[0]['Mountpoint']!=str(expected):raise ValueError('Unexpected Docker volume location')
                name='volume-'+volume[len(project)+1:]
            else:continue
            safe_path(source)
            key=p.path_id([project,str(source)])
            row=result.setdefault(key,{'key':key,'project':project,'target':str(source),'name':name,'groups':[]})
            if group not in row['groups']:row['groups'].append(group)
    # No partially overlapping or nested bind targets; normalize shared data
    # to its outermost actual mount, combining the affected application groups.
    normalized={}
    for k,t in sorted(result.items(),key=lambda kv:len(Path(kv[1]['target']).parts)):
        parent=next((x for x in normalized.values() if Path(x['target']) in Path(t['target']).parents),None)
        if parent:parent['groups']=sorted(set(parent['groups'])|set(t['groups']))
        else:normalized[k]={**t,'groups':sorted(t['groups'])}
    return normalized

def local_stage(config,t,jid):
    data,docker=roots(config)
    root=docker if docker in Path(t['target']).parents else data
    folder=root/'.jobbi-storage-retained'
    p.directory(folder);sub=folder/jid;p.directory(sub)
    return sub/t['key']
def external_stage(config,s,volume,t,jid):
    v=s['volumes'][volume];p.mount_volume(config,v);folder=p.volume_data_root(v)/jid
    p.directory(folder)
    return folder/t['key']
def boot_bind(config,s,b):
    v=s['volumes'][b['volume']]
    mount=p.mount_volume(config,v)
    source=safe_path(Path(b['external']))
    if p.volume_data_root(v) not in source.parents:raise ValueError('Invalid assigned external path')
    target=safe_path(Path(b['target']))
    if p.mounted_row(target):
        if not source.samefile(target):raise ValueError('Assigned service mount differs from registry')
    else:
        if any(target.iterdir()):raise ValueError('Assigned mountpoint is not empty; refusing to hide files')
        p.run('/usr/bin/mount','--bind',str(source),str(target))
    if not p.mounted_row(target) or not source.samefile(target):raise ValueError('Service bind mount not verified')
def bind(config,s,b):boot_bind(config,s,b)
def tree_digest(path):
    """Metadata, file bytes, symlink text, hardlink topology, ACLs/xattrs."""
    path=safe_path(path)
    device=path.stat().st_dev;digest=hashlib.sha256();links={}
    def visit(current,rel):
        st=current.lstat()
        if st.st_dev!=device:raise ValueError('Nested foreign filesystem in application data')
        mode=st.st_mode
        attrs=[(k,os.getxattr(current,k,follow_symlinks=False).hex()) for k in sorted(os.listxattr(current,follow_symlinks=False))]
        record=[rel,mode,st.st_uid,st.st_gid,st.st_mtime_ns,attrs]
        if stat.S_ISDIR(mode):
            digest.update(json.dumps(record,ensure_ascii=True).encode()+b'\n')
            for entry in sorted(os.scandir(current),key=lambda e:e.name):
                visit(Path(entry.path),rel+'/'+entry.name)
        elif stat.S_ISLNK(mode):
            digest.update(json.dumps(record+[os.readlink(current)],ensure_ascii=True).encode()+b'\n')
        elif stat.S_ISREG(mode):
            first=links.setdefault(st.st_ino,rel)
            fd=os.open(current,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
            with os.fdopen(fd,'rb') as f:
                observed=os.fstat(f.fileno())
                if not stat.S_ISREG(observed.st_mode) or observed.st_ino!=st.st_ino:raise ValueError('File changed during copy verification')
                checksum=hashlib.file_digest(f,'sha256').hexdigest()
            digest.update(json.dumps(record+[st.st_size,first,checksum],ensure_ascii=True).encode()+b'\n')
        else:raise ValueError('Unsupported special file in application data; stop service and review')
    visit(path,'.')
    return digest.hexdigest()
def no_nested_mounts(path):
    rows=json.loads(p.output('findmnt','--json','--list','--output','TARGET')).get('filesystems') or []
    if any(path in Path(x['target']).parents for x in rows):raise ValueError('Nested mount in application data; review')

def copy_verified(src,dest):
    safe_path(src)
    no_nested_mounts(src)
    if dest.exists() or dest.is_symlink():
        safe_path(dest)
        if p.mounted_row(dest):raise ValueError('Staging destination unexpectedly mounted')
        # This directory is a transaction's private NEW copy, never a
        # registered active or retained original.
        no_nested_mounts(dest)
        shutil.rmtree(dest)
    before=tree_digest(src)
    p.run('/usr/bin/cp','-a','-x','--reflink=auto','--',str(src),str(dest),timeout=86400)
    if tree_digest(dest)!=before or tree_digest(src)!=before:raise ValueError('Copied files or metadata differ; original retained')
    p.run('/usr/bin/sync','-f',str(dest),timeout=1800)
    return dest.stat().st_ino
def plan(config,q):
    groups=q['groups'];volume=q['volume'];s=p.layout()
    if not isinstance(groups,list) or not groups or not all(isinstance(g,str) and g in ALL_GROUPS for g in groups) or len(set(groups))!=len(groups):
        raise ValueError('Choose one or more installed applications')
    if volume!='default' and (not isinstance(volume,str) or volume not in s['volumes']):raise ValueError('Attach a destination volume first')
    i=p.active(config);available=targets(config,i)
    if not set(groups)<=set(g for t in available.values() for g in t['groups']):raise ValueError('Selected application has no installed storage')
    selected=[t for t in available.values() if set(groups)&set(t['groups'])]
    affected=set(g for t in selected for g in t['groups'])
    if not affected<=set(groups):raise ValueError('Some applications share storage; select together: '+', '.join(sorted(affected)))
    items=[]
    for t in selected:
        old=s['bindings'].get(t['key'])
        if (old['volume'] if old else 'default')!=volume:items.append({**t,'old':old,'volume':volume})
    if not items:raise ValueError('Selected apps are already on this storage')
    return {'project':i.name,'items':items}

def maintenance(config,i):
    for name in ('.backup-running-services','.upgrade-hold.json','.production-hold.json','.app-update-intent.json',
                 '.service-install-pending.json','.service-provider-pending.json','.service-route-pending.json','.service-config-pending.json'):
        if os.path.lexists(i/name):raise ValueError('Finish existing application maintenance first')
    anchor=Path(config['data'])/'laptop-test'
    if os.path.lexists(anchor/'.app-update-pending.json'):raise ValueError('Finish the existing application update first')
@contextlib.contextmanager
def maintenance_locks(config,i):
    anchor=Path(config['data'])/'laptop-test'
    with contextlib.ExitStack() as stack:
        for file in (anchor/'.owner-operation.lock',i/'.backup.lock'):
            fd=os.open(file,os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
            stack.callback(os.close,fd)
            st=os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_uid not in (config['uid'],0):raise ValueError('Unexpected maintenance lock')
            if st.st_uid==0:os.fchown(fd,config['uid'],config['gid'])
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield
def same_rows(i,rows):
    current=snapshot(i)
    if {(x['id'],x['service']) for x in current}!={(x['id'],x['service']) for x in rows}:raise ValueError('Project containers changed during storage migration')
    return current
def stop_rows(i,rows):
    current=same_rows(i,rows)
    for x in current:p.run('docker','update','--restart','no',x['id'])
    for x in current:
        if x['running']:p.run('docker','stop','--time','30',x['id'],timeout=180)
    if any(x['running'] for x in same_rows(i,rows)):raise ValueError('An application is still running')
def restart_rows(i,rows):
    current=same_rows(i,rows)
    if any(x['running'] and not next(y['running'] for y in rows if y['id']==x['id']) for x in current):
        raise ValueError('An originally stopped service started; review')
    for x in sorted(rows,key=lambda x:0 if x['service'].endswith(('-db','-redis')) else 1):
        if x['running']:p.run('docker','start',x['id'],timeout=180)
    for x in rows:p.run('docker','update','--restart',x['restart'],x['id'])
    if any(x['running']!=next(y['running'] for y in rows if y['id']==x['id']) for x in same_rows(i,rows)):
        raise ValueError('Original service set did not restart')
def prepare(config,j):
    s=p.layout()
    for t in j['items']:
        if t.get('dest'):continue
        if t['volume']=='default':
            dest=local_stage(config,t,j['id'])
        else:
            dest=external_stage(config,s,t['volume'],t,j['id'])
        t['dest']=str(dest)
        if not t['old']:t['retained']=str(local_stage(config,t,j['id']))
    p.save_job(j)
    for t in j['items']:
        source=Path(t['target']);dest=Path(t['dest'])
        if t['old']:bind(config,s,t['old'])
        elif p.mounted_row(source):raise ValueError('Unmanaged mount on source data; review')
        if dest==source or source in dest.parents or dest in source.parents:raise ValueError('Overlapping storage copy')
        t['inode']=copy_verified(source,dest)
        p.save_job(j)
    j['phase']='switching';j['message']='Copy verified. Applying persistent mounts.';p.save_job(j)
def switch(config,j):
    """Repeatable after power interruption; all destinations have verified copies."""
    s=p.layout()
    for t in j['items']:
        target=Path(t['target']);dest=Path(t['dest']);old=t['old']
        if t['volume']!='default':
            p.mount_volume(config,s['volumes'][t['volume']])
            if not dest.is_dir() or dest.stat().st_ino!=t['inode']:raise ValueError('Verified destination missing')
        # Mounts updated in reverse direction are recognized before touching the path.
        if p.mounted_row(target):
            if t['volume']!='default' and dest.samefile(target):pass
            elif old:
                p.mount_volume(config,s['volumes'][old['volume']])
                if not Path(old['external']).samefile(target):raise ValueError('Unexpected old service mount')
                p.run('/usr/bin/umount',str(target))
            else:raise ValueError('Unexpected mount at migration target')
        if not old:
            retained=Path(t['retained'])
            if not retained.exists():
                safe_path(target)
                if p.mounted_row(target):raise ValueError('Original not retained')
                os.rename(target,retained)
            if not target.exists():target.mkdir(mode=0o700)
        if t['volume']=='default':
            if dest.exists():
                if p.mounted_row(target) or target.exists() and any(target.iterdir()):raise ValueError('Default target is not an empty mountpoint')
                if target.exists():target.rmdir()
                os.rename(dest,target)
            if not target.is_dir() or target.stat().st_ino!=t['inode'] or p.mounted_row(target):raise ValueError('Returned default directory not verified')
            s['bindings'].pop(t['key'],None)
        else:
            b={k:t[k] for k in ('key','project','target','name','groups','volume')};b['external']=str(dest)
            bind(config,s,b);s['bindings'][t['key']]=b
        retained_path=old['external'] if old else t['retained']
        rid=p.path_id([j['id'],t['key'],retained_path])
        s['retained'][rid]={'id':rid,'path':retained_path,'project':t['project'],'name':t['name'],
            'volume':old['volume'] if old else 'default','target':t['target'],'created':p.now()}
        p.save_layout(s)
    j['phase']='restart';j['message']='Storage mounted. Restarting original services.';p.save_job(j)
def execute(config,j):
    i=Path(config['data'])/j['project']
    if p.active(config)!=i:raise ValueError('Production project changed')
    with maintenance_locks(config,i):
        if j['phase']=='queued':
            maintenance(config,i)
            current=targets(config,i)
            if any(current.get(t['key'])!={k:t[k] for k in ('key','project','target','name','groups')} for t in j['items']):
                raise ValueError('Service storage changed; refresh plan')
            j['rows']=snapshot(i);j['phase']='copying';j['message']='Stopping apps and copying storage; originals retained.';p.save_job(j)
        if j['phase']=='copying':
            stop_rows(i,j['rows']);prepare(config,j)
        if j['phase']=='switching':
            stop_rows(i,j['rows']);switch(config,j)
        if j['phase']=='restart':
            restart_rows(i,j['rows'])
            return {'message':'Storage assigned. Original copies retained until you release them.'}
        raise ValueError('Unexpected storage transaction phase')
def cancel_copy(config,j):
    i=p.active(config)
    if i.name!=j['project']:raise ValueError('Production project changed')
    with maintenance_locks(config,i):
        for t in j['items']:
            if t['old']:bind(config,p.layout(),t['old'])
            elif p.mounted_row(Path(t['target'])):raise ValueError('Unexpected mount on original path')
        restart_rows(i,j['rows'])

def release_retained(config,j):
    i=p.active(config)
    with maintenance_locks(config,i):
        return _release_retained(config,j)

def _release_retained(config,j):
    rid=j['request']['id'];s=p.layout();r=s['retained'].get(rid)
    if not r or j['request']['confirm']!='RELEASE '+rid[-8:]:raise ValueError('Invalid retained copy confirmation')
    i=p.active(config)
    if r['project']!='jobbi-'+i.name:raise ValueError('Retained recovery project; review separately')
    # Independent current backup must exist and be newer than the migration.
    from recovery_fs import read_record
    # The owner API provides the selected independent mount, but this runs as
    # root. Read only its fixed record and resolve the approved backup drive.
    cfg=json.loads(read_record(i/'.owner-backup.json',private=True))
    from backup_drive_broker import TARGET, reconcile
    if reconcile(config)!='mounted' or cfg.get('mount')!=mount_identity(TARGET):raise ValueError('Mount the approved independent backup disk first')
    b=TARGET/'JobbiSoft-backups'
    copies=sorted(x for x in b.iterdir() if x.is_dir() and not x.is_symlink() and re.fullmatch(re.escape(r['project'])+r'-\d{8}T\d{6}Z',x.name)
                  and (x/'SHA256SUMS').is_file() and (x/'SHA256SUMS').stat().st_mtime>r['created'])
    if not copies:raise ValueError('Create a new verified backup after the storage move')
    files=verified_archives(copies[-1]);old,_,_=metadata(files['instance.tar.gz'])
    expected={r['project']+'_'+t['name'][7:]+'.tar.gz' for t in targets(config,i).values() if t['name'].startswith('volume-')}
    if not expected<=files.keys():raise ValueError('Backup does not cover all installed application volumes')
    if old['COMPOSE_PROJECT_NAME']!=r['project']:raise ValueError('Backup belongs to a different project')
    path=Path(r['path'])
    if any(path==Path(x['external']) or path in Path(x['external']).parents or Path(x['external']) in path.parents for x in s['bindings'].values()) or p.mounted_row(path):raise ValueError('Retained path is an active mount')
    if r['volume']!='default':
        v=s['volumes'].get(r['volume'])
        if not v:raise ValueError('Reconnect the retained volume before releasing its copy')
        p.mount_volume(config,v);base=p.volume_data_root(v)
    else:
        base=(Path(config['docker']) if Path(config['docker']) in Path(r['target']).parents else Path(config['data']))/'.jobbi-storage-retained'
    if base not in path.parents:raise ValueError('Retained path outside managed storage')
    if not path.exists() and not path.is_symlink():
        del s['retained'][rid];p.save_layout(s)
        return {'message':'Previously released copy reconciled.'}
    safe_path(path)
    # This is the only intentionally destructive file operation, limited to a
    # recorded old copy and a newer independently verified backup.
    no_nested_mounts(path)
    shutil.rmtree(path);del s['retained'][rid];p.save_layout(s)
    return {'message':'Old copy released. Current service data was not removed.'}

def inherit_plan(config,q):
    source=p.active(config)
    if q['source']!=source.name or not isinstance(q['target'],str) or not p.NAME.fullmatch(q['target']) or q['target']==source.name:
        raise ValueError('Unexpected storage handoff source or candidate')
    target=Path(config['data'])/q['target']
    safe_path(target)
    if target.stat().st_uid!=config['uid']:raise ValueError('Restored project owner differs')
    from recovery_fs import read_record
    mark=json.loads(read_record(target/'.cutover-candidate.json',private=True))
    if mark.get('source')!=source.name or mark.get('state')!='ready':raise ValueError('Candidate not ready for storage inheritance')
    s=p.layout();old=[x for x in s['bindings'].values() if x['project']=='jobbi-'+source.name]
    if not old:return None
    target_rows=snapshot(target)
    if any(x['running'] for x in target_rows):raise ValueError('Candidate must be stopped')
    actual={t['name']:t for t in targets(config,target).values()}
    items=[]
    for b in old:
        t=actual.get(b['name'])
        if not t or set(t['groups'])!=set(b['groups']):raise ValueError('Candidate service storage differs; review placement before handoff')
        existing=s['bindings'].get(t['key'])
        if existing:
            if existing['volume']!=b['volume']:raise ValueError('Candidate storage assignment differs')
        else:items.append({**t,'old':None,'volume':b['volume']})
    if not items:return None
    import uuid
    return {'phase':'copying','operation':'inherit','id':uuid.uuid4().hex,'project':target.name,'items':items,
            'rows':target_rows,'source':source.name,'message':'Copying stopped recovery candidate to assigned storage.'}
def inherit_execute(config,j):
    i=Path(config['data'])/j['project']
    if p.active(config).name!=j['source']:raise ValueError('Production source changed')
    if any(x['running'] for x in same_rows(i,j['rows'])):raise ValueError('Candidate started unexpectedly')
    if j['phase']=='copying':prepare(config,j)
    if j['phase']=='switching':switch(config,j)
    if j['phase']!='restart':raise ValueError('Unexpected candidate storage transaction')
    # Candidate remains stopped. Production cutover will handle policy and starts.
    return {'message':'Stopped recovery candidate inherited storage placement.'}
