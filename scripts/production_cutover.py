"""Same-appliance, exact-image production recovery handoff and retained rollback."""
import contextlib,fcntl,hashlib,json,os,re,subprocess,sys,time
from pathlib import Path
from urllib.parse import urlsplit
from active_instance import env,sibling,read,save,resolve
from private_origins import atomic_write
from recovery_fs import read_record, directory, lock_record, directory_info, optional_record, owned_child, member_exists, write_cutover_history
from restore import verified_archives,metadata
from optional_recovery import validate
from service_disabled import read as disabled, denied_services, ready as lifecycle_ready
from service_retained import read as retained, remove_stopped
ROOT=Path(__file__).resolve().parents[1]
MARK='.cutover-candidate.json'
HOLD='.production-hold.json'
PORT_KEYS=('DASH_PORT','MUSIC_PORT','NAV_PORT','MOVIE_PORT','PROWLARR_PORT','PHOTO_PORT','CLOUD_PORT','VAULT_PORT','TASK_PORT','DNS_WEB_PORT','MONITOR_PORT','DNS_LISTEN_PORT')
ORIGINS=('MUSIC_HTTPS','MOVIE_HTTPS','VAULT_DOMAIN','TASK_URL')
def private_json(p):
    return json.loads(read_record(p,private=True))
def write(p,value):
    atomic_write(p,json.dumps(value,indent=2).encode(),0o600)
def ctl(i,*args):return ['bash',str(ROOT/'scripts/ctl.sh'),str(i),*args]
def checked_command(cmd):
    # Reconstruct commands from fixed executables and approved argument shapes.
    # No user-controlled executable, shell string, option, or mutable image tag.
    if not isinstance(cmd,list) or not all(isinstance(x,str) and '\0' not in x for x in cmd):
        raise ValueError('Invalid recovery command')
    if cmd[:4]==['docker','ps','-aq','--filter'] and len(cmd)==5 and re.fullmatch(r'label=com\.docker\.compose\.project=jobbi-[a-z0-9-]+',cmd[4]):
        return ['docker','ps','-aq','--filter',cmd[4]]
    fmt='{{.Id}}|{{index .Config.Labels "com.docker.compose.service"}}|{{.State.Running}}|{{.HostConfig.RestartPolicy.Name}}|{{.HostConfig.RestartPolicy.MaximumRetryCount}}|{{json .State}}'
    if cmd[:4]==['docker','inspect','--format',fmt] and len(cmd)==5 and re.fullmatch('[a-f0-9]{12,64}',cmd[4]):
        return ['docker','inspect','--format',fmt,cmd[4]]
    if cmd[:3]==['docker','update','--restart'] and len(cmd)==5 and re.fullmatch(r'(?:no|always|unless-stopped|on-failure(?::[1-9][0-9]*)?)',cmd[3]) and re.fullmatch('[a-f0-9]{64}',cmd[4]):
        return ['docker','update','--restart',cmd[3],cmd[4]]
    if cmd==['docker','info','--format','{{.DockerRootDir}}']:
        return ['docker','info','--format','{{.DockerRootDir}}']
    if cmd[:5]==['docker','image','inspect','--format','{{.Id}}'] and len(cmd)==6:
        # Inspection only; release_updates separately authenticates the approved
        # registry before any pull. The local registry is the disposable CI fixture.
        if re.fullmatch(r'(?:ghcr\.io|docker\.io|quay\.io|127\.0\.0\.1:15000)/[a-z0-9][a-z0-9._/-]{1,200}@sha256:[a-f0-9]{64}',cmd[5]):
            return ['docker','image','inspect','--format','{{.Id}}',cmd[5]]
    if len(cmd)>=4 and cmd[:2]==['bash',str(ROOT/'scripts/ctl.sh')]:
        instance=Path(cmd[2])
        directory_info(instance)
        env(instance)
        args=cmd[3:]
        fixed=(('stop',),('--cutover-start',),('start',),('config','--format','json'),('config','--quiet'),('create','--no-build','--pull','never','--force-recreate'),('create','--force-recreate','--no-build','--pull','never'))
        for allowed in fixed:
            if args==list(allowed):return ['bash',str(ROOT/'scripts/ctl.sh'),str(instance),*allowed]
        for prefix in (('start',),('--resume-held','start')):
            names=args[len(prefix):]
            if args[:len(prefix)]==list(prefix) and names and all(re.fullmatch('[a-z0-9][a-z0-9_-]*',x) for x in names):
                return ['bash',str(ROOT/'scripts/ctl.sh'),str(instance),*prefix,*names]
    if len(cmd) in (4,5) and cmd[:2]==[sys.executable,str(ROOT/'scripts/release-inventory.py')]:
        instance=Path(cmd[2])
        directory_info(instance)
        env(instance)
        if cmd[3:]==['--record']:return [sys.executable,str(ROOT/'scripts/release-inventory.py'),str(instance),'--record']
        if cmd[3:]==['--compare',str(instance/'image-inventory.json')]:return [sys.executable,str(ROOT/'scripts/release-inventory.py'),str(instance),'--compare',str(instance/'image-inventory.json')]
    if len(cmd)==10 and cmd[:2]==[sys.executable,str(ROOT/'scripts/restore.py')] and cmd[3:5]==['--require-exact-images','--data-root'] and cmd[6]=='--name' and cmd[8:]==['--base-port','19080']:
        archive=Path(cmd[2]);parent=Path(cmd[5]);name=cmd[7]
        directory_info(archive)
        if re.fullmatch(r'jobbi-[a-z0-9-]+-\d{8}T\d{6}Z',archive.name) and re.fullmatch(r'recovered-update-[0-9]{16}',name):
            with directory(parent) as fd:
                if name not in os.listdir(fd):
                    return [sys.executable,str(ROOT/'scripts/restore.py'),str(archive),'--require-exact-images','--data-root',str(parent),'--name',name,'--base-port','19080']
    raise ValueError('Unsupported recovery command')
def execute(cmd,timeout,capture):
    """Fixed host executables; no shell string or caller-controlled program."""
    args=checked_command(cmd)
    options={'check':True,'timeout':timeout,'stderr':subprocess.DEVNULL,
             'stdout':subprocess.PIPE if capture else subprocess.DEVNULL,'text':capture}
    if args[0]=='docker':
        result=subprocess.run(['/usr/bin/docker',*args[1:]],**options)
    elif args[0]=='bash':
        result=subprocess.run(['/usr/bin/bash',str(ROOT/'scripts/ctl.sh'),*args[2:]],**options)
    elif args[0]==sys.executable and args[1]==str(ROOT/'scripts/release-inventory.py'):
        result=subprocess.run([sys.executable,str(ROOT/'scripts/release-inventory.py'),*args[2:]],**options)
    elif args[0]==sys.executable and args[1]==str(ROOT/'scripts/restore.py'):
        result=subprocess.run([sys.executable,str(ROOT/'scripts/restore.py'),*args[2:]],**options)
    else:
        raise ValueError('Unsupported recovery executable')
    return result.stdout.strip() if capture else None
def run(cmd,timeout=600):execute(cmd,timeout,False)
def out(cmd):return execute(cmd,60,True)
def snapshot(i):
    ids=out(['docker','ps','-aq','--filter','label=com.docker.compose.project=jobbi-'+i.name]).split()
    rows=[]
    for cid in ids:
        if not re.fullmatch('[a-f0-9]{12,64}',cid):raise ValueError('Invalid container identity')
        fields=out(['docker','inspect','--format','{{.Id}}|{{index .Config.Labels "com.docker.compose.service"}}|{{.State.Running}}|{{.HostConfig.RestartPolicy.Name}}|{{.HostConfig.RestartPolicy.MaximumRetryCount}}|{{json .State}}',cid]).split('|',5)
        ident,service,running,policy,retries,rawstate=fields
        health=(json.loads(rawstate).get("Health") or {}).get("Status","none")
        if not re.fullmatch('[a-f0-9]{64}',ident) or not re.fullmatch('[a-z0-9][a-z0-9_-]*',service) or policy not in ('no','always','unless-stopped','on-failure') or running not in ('true','false') or not retries.isdigit():raise ValueError('Invalid container state')
        rows.append({'id':ident,'service':service,'running':running=='true','health':health,'restart':policy+(':'+retries if policy=='on-failure' and int(retries)>0 else '')})
    if not rows or len({x['service'] for x in rows})!=len(rows):raise ValueError('Require one existing container per service')
    return rows
def policies(i,rows,disable=False):
    current={x['id'] for x in snapshot(i)}
    if current!={x['id'] for x in rows}:raise ValueError('Container identities changed; stop for review')
    for row in rows:run(['docker','update','--restart','no' if disable else row['restart'],row['id']],60)
def stop(i):
    rows=snapshot(i)
    policies(i,rows,True)
    if any(x['running'] for x in rows):run(ctl(i,'stop'),180)
    if any(x['running'] for x in snapshot(i)):raise ValueError('Project did not stop')
def compare(i):
    run([sys.executable,str(ROOT/'scripts/release-inventory.py'),str(i),'--compare',str(i/'image-inventory.json')],90)
def ready(i):
    deadline=time.monotonic()+540
    while deadline-time.monotonic()>=80:
        if subprocess.run(['bash',str(ROOT/'scripts/verify.sh'),str(i)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=80).returncode==0:
            rows=snapshot(i)
            if lifecycle_ready(i, rows):
                try:
                    verify_vendor_readiness(i)
                    return
                except (ValueError,OSError,KeyError,TypeError):pass
        time.sleep(5)
    raise ValueError('Restored services did not reach ready state')
def verify_vendor_readiness(i):
    """Read-only application checks for direct images without our health probes."""
    release=json.loads((i/'release.json').read_text()) if (i/'release.json').is_file() else {}
    selected=release.get('upstream_image_refs',{})
    if not selected:return
    from urllib.request import build_opener,ProxyHandler,HTTPRedirectHandler
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):return None
    opener=build_opener(ProxyHandler({}),NoRedirect())
    settings=env(i)
    probes={'nextcloud':('CLOUD_PORT','/status.php'),'immich-server':('PHOTO_PORT','/api/server/ping'),'vaultwarden':('VAULT_PORT','/alive'),'prowlarr':('PROWLARR_PORT','/ping')}
    for name,(key,path) in probes.items():
        if name not in selected or name in denied_services(i):continue
        port=int(settings[key])
        if not 1024<=port<=65535:raise ValueError('Invalid application port')
        with opener.open('http://127.0.0.1:'+str(port)+path,timeout=5) as response:
            if response.status!=200:raise ValueError('Upstream application not ready')
            if name=='nextcloud':
                status=json.loads(response.read(65536))
                if status.get('installed') is not True or status.get('maintenance') is not False or status.get('needsDbUpgrade') is not False:raise ValueError('Nextcloud migration incomplete')
            elif name=='immich-server':
                status=json.loads(response.read(65536))
                if status.get('res')!='pong':raise ValueError('Immich not ready')
def routes(cfg):
    return {x['id']:x.get('url','') for x in cfg['apps']}

def verify_disabled_state(source,target,source_rows):
    source_state=disabled(source)
    if source_state!=disabled(target):
        raise ValueError('Backup disabled profile selection differs from production')
    if source_state and not lifecycle_ready(source,source_rows,health=False):
        raise ValueError('Source enabled/disabled service state differs')
    return source_state

def rebind(source,target,archived_env,archived_cfg):
    """Preserve archived secrets and active host endpoints; change only network identity."""
    live=env(source);restored=env(target)
    current=json.loads((source/'dashboard.json').read_text())
    if set(live.get('COMPOSE_PROFILES','').split(','))!=set(restored.get('COMPOSE_PROFILES','').split(',')) or routes(current)!=routes(archived_cfg) or current.get('owner_url')!=archived_cfg.get('owner_url') or current.get('prowlarr_url')!=archived_cfg.get('prowlarr_url'):raise ValueError('Backup app selection or private routes differ from production')
    if any(live.get(k)!=archived_env.get(k) for k in PORT_KEYS+ORIGINS):raise ValueError('Backup network origins differ from production')
    if any(restored.get(k)!=live.get(k) for k in ('OWNER_UID','OWNER_GID','BIND_IP')):raise ValueError('Backup operator or binding differs')
    for k in PORT_KEYS+ORIGINS:
        if k in live:restored[k]=live[k]
    restored['TASK_REGISTRATION']='false'
    media=validate(source)
    target_media=target/'deployment/pilot-media.json'
    recovered_media=optional_record(target_media,private=True)
    if bool(media)!=(recovered_media is not None):raise ValueError('Provider selections differ')
    if media:
        recovered=json.loads(recovered_media);old=media['services'];new=recovered['services']
        if set(old)!=set(new):raise ValueError('Provider selections differ')
        for service in ('slskd','invidious'):
            if service in new:new[service]['ports']=old[service]['ports']
        if 'invidious' in new:
            orig=json.loads(old['invidious']['environment']['INVIDIOUS_CONFIG'])
            cfg=json.loads(new['invidious']['environment']['INVIDIOUS_CONFIG'])
            for k in ('domain','external_port','https_only'):
                cfg.pop(k,None)
                if k in orig:cfg[k]=orig[k]
            new['invidious']['environment']['INVIDIOUS_CONFIG']=json.dumps(cfg)
            m=new.get('jobbi-music',{}).get('environment',{})
            if m.get('JOBBI_LOCAL_INVIDIOUS')=='true':
                m['JOBBI_INVIDIOUS_PUBLIC_ORIGIN']=old['jobbi-music']['environment']['JOBBI_INVIDIOUS_PUBLIC_ORIGIN']
        write(target_media,recovered)
    atomic_write(target/'.env',''.join(k+'='+v+'\n' for k,v in restored.items()).encode(),0o600)
    atomic_write(target/'dashboard.json',json.dumps(archived_cfg,indent=2).encode(),0o644)
    # Same physical appliance, not a clone across devices: carry current local
    # owner access and selected backup destination. Fleet is intentionally not copied.
    for name in ('.owner-console.json','.owner-backup.json'):
        p=source/name
        content=optional_record(p,private=True)
        if content is not None:atomic_write(target/name,content,0o600)
def record_candidate(source,target,archive):
    if target.parent!=source.parent or owned_child(source.parent,target.name,directory_info(source))!=target:raise ValueError('Invalid restored candidate')
    if optional_record(target/'deployment/recovery-images.json',limit=1048576) is None:raise ValueError('Exact recovery required')
    compare(target)
    if any(x['running'] for x in snapshot(target)):raise ValueError('Candidate already running')
    write(target/MARK,{'source':source.name,'archive':archive.name,'manifest':hashlib.sha256(read_record(archive/'SHA256SUMS',limit=1048576)).hexdigest(),'state':'ready'})
def candidates(anchor,source):
    rows=[]
    for p in source.parent.glob('recovered-*'):
        try:
            t=sibling(anchor,p.name);m=private_json(t/MARK)
            if m.get('source')==source.name and m.get('state')=='ready':rows.append({'name':t.name,'archive':m['archive']})
        except (OSError,ValueError,KeyError):continue
    return sorted(rows,key=lambda r:r['name'],reverse=True)
def state(anchor,j,value):
    j['state']=value;save(anchor,j)
def set_candidate(t,value):
    m=private_json(t/MARK);m['state']=value;write(t/MARK,m)
def start_candidate(t):
    run(ctl(t,'--cutover-start'))
def hold_source(s,j):
    write(s/HOLD,{'anchor':j['anchor'],'target':j['target']})
    policies(s,j['source_rows'],True)
    if any(x['running'] for x in snapshot(s)):run(ctl(s,'stop'),180)
    if any(x['running'] for x in snapshot(s)):raise ValueError('Original still running')
def restore_source(anchor,j,s,t):
    # Never re-enable old restart policy until all candidate containers are stopped.
    if j.get('state') in ('prepared','held','trial'):
        j['safe_auto_rollback']=True
    state(anchor,j,'rolling-back');stop(t)
    set_candidate(t,'retained')
    policies(s,j['source_rows'],True)
    if j.get('update'):
        hold=s/'.upgrade-hold.json'
        if hold.exists():
            if private_json(hold).get('update') is not True:raise ValueError('Unexpected upgrade hold')
            hold.unlink()
        (s/'.app-update-intent.json').unlink(missing_ok=True)
    (s/HOLD).unlink(missing_ok=True)
    names=[x['service'] for x in j['source_rows'] if x['running']]
    try:
        if names:run(ctl(s,'start',*names),300)
        current={x['service'] for x in snapshot(s) if x['running']}
        if not set(names)<=current:raise ValueError('Original restart incomplete')
        policies(s,j['source_rows'])
        state(anchor,j,'rolled-back')
    except BaseException:
        write(s/HOLD,{'anchor':anchor.name,'target':t.name})
        state(anchor,j,'review');raise
def lock(i,stack):
    f=stack.enter_context(lock_record(i/'.backup.lock'))
    fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
def promote(anchor,source,name,b,confirmed,update_rows=None):
    if confirmed is not True:raise ValueError('Explicit restore-point and downtime approval required')
    if resolve(anchor)!=source:raise ValueError('Production instance changed')
    target=sibling(anchor,name)
    if target==source or target==anchor:raise ValueError('Select separate restored project')
    with contextlib.ExitStack() as stack:
        lock(anchor,stack) if anchor!=source else None
        lock(source,stack);lock(target,stack)
        mark=private_json(target/MARK)
        if mark.get('source')!=source.name or mark.get('state')!='ready':raise ValueError('Select a completed restored candidate')
        if any(member_exists(x/n) for x in (source,target) for n in ('.backup-running-services',HOLD,'.owner-tmdb-pending','.pilot-dns-native-pending','.service-install-pending.json','.service-route-pending.json','.service-config-pending.json','.service-provider-pending.json')) or member_exists(target/'.upgrade-hold.json'):raise ValueError('Resolve existing maintenance')
        if retained(source)!=retained(target):raise ValueError('Backup retained service image inventory differs from production')
        if disabled(source)!=disabled(target):raise ValueError('Backup disabled profile selection differs from production')
        update=update_rows is not None
        hold=source/'.upgrade-hold.json'
        if update:
            h=private_json(hold)
            if h.get('update') is not True or h.get('state')!='held' or sorted(h['services'])!=sorted(x['service'] for x in update_rows if x['running']):raise ValueError('Fresh update hold required')
        elif hold.exists() or (source/'.app-update-intent.json').exists() or 'update_tag' in mark:raise ValueError('Resolve existing update')
        archive=b/mark['archive']
        if archive.parent!=b or archive.is_symlink() or not re.fullmatch(re.escape('jobbi-'+source.name)+r'-\d{8}T\d{6}Z',archive.name) or hashlib.sha256(read_record(archive/'SHA256SUMS',limit=1048576)).hexdigest()!=mark['manifest']:raise ValueError('Recovery archive changed')
        files=verified_archives(archive)
        if 'all-images.tar.gz' not in files:raise ValueError('Production recovery requires an all-images backup')
        ae,ac,ar=metadata(files['instance.tar.gz'])
        target_release=json.loads(read_record(target/'release.json'))
        if update:
            from release_updates import contract,release_after,upstream_after
            actual_images={k:v['id'] for k,v in json.loads(read_record(target/'image-inventory.json',limit=1048576))['services'].items()}
            if 'update_services' in mark:
                selected=set(mark['update_services'])
                if not selected or not selected<=set(actual_images):raise ValueError('Invalid update selection')
                if 'upstream_images' in mark:
                    if mark['update_tag']!='upstream' or set(mark['upstream_images'])!=selected:raise ValueError('Invalid upstream update record')
                    expected=upstream_after(ar,set(actual_images),mark['upstream_images'])
                else:expected=release_after(ar,set(actual_images),selected,mark['update_tag'])
                release_valid=target_release==expected==mark.get('release_state')
            else:release_valid=target_release.get('image_release')==mark.get('update_tag')
            if h['backup']!=str(archive) or contract(ar)!=mark.get('base_release') or contract(target_release)!=contract(ar) or not release_valid or actual_images!=mark.get('images'):raise ValueError('Updated candidate identity mismatch')
        elif ar!=target_release:raise ValueError('Recovery archive release mismatch')
        if ae['INSTANCE_DIR']!=str(source) or ae['COMPOSE_PROJECT_NAME']!='jobbi-'+source.name:raise ValueError('Recovery archive identity mismatch')
        compare(target)
        current_source=snapshot(source);tr=snapshot(target)
        sr=update_rows if update else current_source
        verify_disabled_state(source,target,sr)
        if any(x['running'] for x in tr) or (update and (any(x['running'] or x['restart']!='no' for x in current_source) or {x['id'] for x in current_source}!={x['id'] for x in sr})) or (not update and not any(x['running'] for x in sr)):raise ValueError('Source/candidate runtime state differs')
        # Preflight production origin compatibility before any service interruption.
        live=env(source);cfg=json.loads((source/'dashboard.json').read_text())
        if routes(cfg)!=routes(ac) or cfg.get('owner_url')!=ac.get('owner_url') or cfg.get('prowlarr_url')!=ac.get('prowlarr_url') or any(live.get(k)!=ae.get(k) for k in PORT_KEYS+ORIGINS):raise ValueError('Archive has different private routes; restore-point handoff requires review')
        validate(source)
        # Inspect actual compose bindings, not only .env. All trial ports must
        # be loopback and disjoint from the live project's production ports.
        def bindings(i):
            raw=json.loads(out(ctl(i,'config','--format','json')))
            result=set()
            for row in raw['services'].values():
                for p in row.get('ports',[]):
                    if p.get('host_ip')!='127.0.0.1' or not str(p.get('published','')).isdigit():raise ValueError('Require explicit loopback trial bindings')
                    result.add((int(p['published']),p.get('protocol','tcp')))
            return result
        if bindings(source)&bindings(target):raise ValueError('Trial shares a production port')
        # Keep the same per-service storage on a stopped verified candidate.
        from storage_client import inherit
        inherit(source,target)
        prior=read(anchor)
        if prior:
            write_cutover_history(anchor,json.dumps(prior,indent=2).encode())
        j={'schema':1,'anchor':anchor.name,'source':source.name,'target':target.name,'archive':archive.name,'source_rows':sr,'target_rows':tr,'state':'prepared','update':update}
        save(anchor,j)
        try:
            hold_source(source,j)
            if update:hold.unlink()
            state(anchor,j,'held')
            # Isolated trial: use restored loopback ports, never production ports.
            policies(target,tr,True);set_candidate(target,'trial');state(anchor,j,'trial')
            start_candidate(target);ready(target);compare(target)
            stop(target)
            rebind(source,target,ae,ac)
            run(ctl(target,'config','--quiet'),90)
            run(ctl(target,'create','--no-build','--pull','never','--force-recreate'))
            compare(target)
            remove_stopped(target)
            tr=snapshot(target);policies(target,tr,True);j['target_rows']=tr
            # Once production traffic can reach the restored data, automatic rollback
            # could discard customer writes. Persist the exposure boundary first.
            set_candidate(target,'publishing');state(anchor,j,'publishing')
            start_candidate(target);ready(target);compare(target)
            set_candidate(target,'active')
            optional=target/'.optional-recovery.json'
            content=optional_record(optional,private=True)
            if content is not None:
                m=json.loads(content);m['state']='production-active';write(optional,m)
            state(anchor,j,'active')
            policies(target,tr)
            j['restart_restored']=True;save(anchor,j)
        except BaseException:
            if j.get('state') in ('prepared','held','trial'):
                try:restore_source(anchor,j,source,target)
                except BaseException:state(anchor,j,'review')
            else:
                try:stop(target)
                finally:state(anchor,j,'review')
            raise
    return {'state':'active','instance':target.name}
def rollback(anchor,confirmed):
    if confirmed is not True:raise ValueError('Confirm no new customer writes will be lost or reconcile them first')
    j=read(anchor)
    if not j or j['state']=='rolled-back':raise ValueError('No cutover to roll back')
    s=sibling(anchor,j['source']);t=sibling(anchor,j['target'])
    with contextlib.ExitStack() as stack:
        if anchor!=s:lock(anchor,stack)
        lock(s,stack);lock(t,stack)
        restore_source(anchor,j,s,t)
    return {'state':'rolled-back','instance':s.name}
def recover_boot(anchor):
    j=read(anchor)
    if not j:return False
    if j['state'] in ('prepared','held','trial') or (j['state']=='rolling-back' and j.get('safe_auto_rollback') is True):
        # A durable publishing state is written BEFORE a candidate can serve
        # production traffic. Only pre-publication interruption is safe to undo.
        s=sibling(anchor,j['source']);t=sibling(anchor,j['target'])
        with contextlib.ExitStack() as stack:
            if anchor!=s:lock(anchor,stack)
            lock(s,stack);lock(t,stack)
            restore_source(anchor,j,s,t)
        return False
    if j['state'] not in ('active','rolled-back'):return True
    if j['state']=='rolled-back' or j.get('restart_restored') is True:return False
    i=resolve(anchor)
    with contextlib.ExitStack() as stack:
        lock(i,stack)
        if (i/'.backup-running-services').exists():raise ValueError('Interrupted backup requires recovery')
        compare(i);policies(i,j['target_rows'])
        if not lifecycle_ready(i,snapshot(i),health=False):run(ctl(i,'start'),300)
        if not lifecycle_ready(i,snapshot(i),health=False):raise ValueError('Boot activation differs from disabled intent')
        j['restart_restored']=True;save(anchor,j)
    return True
