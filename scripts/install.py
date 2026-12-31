#!/usr/bin/env python3
"""Prepare and start a new isolated customer instance; never overwrite an existing one."""
import argparse, ipaddress, json, os, re, secrets, shutil, socket, subprocess, sys
from pathlib import Path
from customer_patches import apply, VERSION
from task_storage import initialize as initialize_task_storage
from music_stats_storage import initialize as initialize_music_stats
from provisioning_retry import run_network
ROOT=Path(__file__).resolve().parents[1]
PINS={'navidrome':'c97ca621823419f58d0f20e772dde5de5080c8c0','movies':'c69bc563008629c8858392d2ac518a7f2dca8f1a'}
DEFAULT='music,movies,photos,files,passwords,tasks,monitor,remote'
PORTS={'DASH_PORT':0,'MUSIC_PORT':1,'NAV_PORT':2,'MOVIE_PORT':3,'PROWLARR_PORT':4,'PHOTO_PORT':5,'CLOUD_PORT':6,'VAULT_PORT':7,'TASK_PORT':8,'DNS_WEB_PORT':9,'MONITOR_PORT':10}
APPS={
'music':('Jobbi Music','Personal music streaming','Tu música personal','MUSIC_PORT','http://jobbi-music:3131/api/status'),
'navidrome':('Navidrome','Music library and first admin setup','Biblioteca y primer administrador','NAV_PORT','http://navidrome:4533/'),
'movies':('StreamHub','Personal movie and TV library','Biblioteca de películas y series','MOVIE_PORT','http://frontend/'),
'photos':('Immich','Photos and videos','Fotos y videos','PHOTO_PORT','http://immich-server:2283/'),
'files':('Nextcloud','Private files','Archivos privados','CLOUD_PORT','http://nextcloud/status.php'),
'passwords':('Vaultwarden','Password manager','Gestor de contraseñas','VAULT_PORT','http://vaultwarden/'),
'tasks':('Vikunja','Tasks and projects','Tareas y proyectos','TASK_PORT','http://vikunja:3456/'),
'dns':('Pi-hole','Network DNS filtering','Filtrado DNS','DNS_WEB_PORT','http://pihole/admin/'),
'monitor':('Uptime Kuma','Service monitoring','Monitoreo de servicios','MONITOR_PORT','http://uptime-kuma:3001/'),
'remote':('Tailscale','Private remote access; configured on the host','Acceso remoto privado; se configura en el equipo',None,None)}
def run(*args):
    subprocess.run(args,check=True)
def reserve(ip,port,kind=socket.SOCK_STREAM):
    with socket.socket(socket.AF_INET,kind) as s: s.bind((ip,port))
def progress(instance,phase):
    path=instance/'install-progress.json'
    tmp=instance/'install-progress.tmp'
    tmp.write_text(json.dumps({'phase':phase},indent=2)+'\n')
    tmp.replace(path)
    print('Installation:',phase,flush=True)

def start_online(instance, apps):
    cmd=['bash',str(ROOT/'scripts/ctl.sh'),str(instance)]
    def online(*args):
        run_network([*cmd,*args],phase='Compose '+args[0],on_retry=lambda msg:progress(instance,msg))
    progress(instance,'building and starting services')
    # Build before creating resources so a failed dependency download leaves
    # the prepared deployment resumable and retains Docker's build cache.
    online('build')
    if apps&{'tasks','music'}:
        online('create','--no-build')
        initialize_task_storage(instance)
        initialize_music_stats(instance)
        online('up','-d','--no-build')
    else:online('up','-d','--no-build')
    run(*cmd,'ps')
    progress(instance,'services started; onboarding pending')
    (instance/'.install-prepared').unlink(missing_ok=True)

def validate_prepared(instance, release, expected):
    if instance.is_symlink() or not instance.is_dir():
        raise ValueError('Invalid prepared instance')
    marker=instance/'.install-prepared'
    if marker.is_symlink() or not marker.is_file() or marker.read_text().strip()!='1':
        raise ValueError('No resumable preparation checkpoint')
    saved=json.loads((instance/'release.json').read_text())
    if saved!=release:
        raise ValueError('Prepared instance release mismatch')
    env=dict(line.split('=',1) for line in (instance/'.env').read_text().splitlines() if '=' in line)
    if any(env.get(key)!=value for key,value in expected.items()):
        raise ValueError('Prepared instance configuration mismatch')

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--name',required=True)
    p.add_argument('--data-root',required=True)
    p.add_argument('--bind',default='127.0.0.1')
    p.add_argument('--base-port',type=int,default=18080)
    p.add_argument('--quote',type=Path,help='Optional exported quote configuration; prices are never trusted')
    p.add_argument('--apps',default=None,help='Comma separated: '+','.join(k for k in APPS if k!='navidrome'))
    p.add_argument('--music-admin',default='owner')
    p.add_argument('--vault-url',default='')
    p.add_argument('--task-url',default='')
    p.add_argument('--tz',default='Etc/UTC')
    p.add_argument('--offline-bundle',type=Path,help='Matching trusted private application bundle; host prerequisites must already exist')
    p.add_argument('--prepare-only',action='store_true')
    p.add_argument('--release-source-pins',type=Path,help='CI-only stable source release build')
    p.add_argument('--resume-prepared',action='store_true',help='Resume the same online release before any project resources exist')
    p.add_argument('--allow-private-bootstrap',action='store_true',help='Explicitly permit first-run setup on a trusted private network')
    p.add_argument('--local-dns-port',type=int,help='Loopback-only DNS pilot on an unprivileged port')
    a=p.parse_args()
    pins=PINS
    if a.release_source_pins:
        if os.environ.get('GITHUB_ACTIONS')!='true' or not a.prepare_only or a.offline_bundle or a.resume_prepared:p.error('Release source override is for fresh CI builds only')
        pins=json.loads(a.release_source_pins.read_text())
        if set(pins)!=set(PINS) or any(not isinstance(v,str) or not re.fullmatch('[a-f0-9]{40}',v) for v in pins.values()):p.error('Exact source commit pins required')
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,35}',a.name): p.error('Invalid name')
    if not re.fullmatch(r'[A-Za-z0-9_.-]{1,48}',a.music_admin): p.error('Invalid admin name')
    if not re.fullmatch(r'[A-Za-z0-9_+/-]+',a.tz): p.error('Invalid timezone')
    ip=ipaddress.IPv4Address(a.bind)
    if not (ip.is_loopback or any(ip in ipaddress.IPv4Network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16','100.64.0.0/10'))): p.error('Use explicit loopback, LAN or Tailscale IPv4, never public or wildcard')
    if not ip.is_loopback and not a.allow_private_bootstrap: p.error('First-run accounts must be set up on loopback. Use --allow-private-bootstrap only on an isolated trusted network.')
    if not 1024<=a.base_port<=65525: p.error('Invalid base port')
    selection=a.apps or DEFAULT
    if a.quote:
        q=json.loads(a.quote.read_text())
        if q.get('schema')!=1 or not isinstance(q.get('apps'),list) or any(not isinstance(x,str) for x in q['apps']): p.error('Invalid quote configuration')
        if a.apps is None: selection=','.join(q['apps'])
        print('Quoted storage, mirroring and RAM require separate hardware validation; this script never formats disks.')
    apps=set(filter(None,selection.split(',')))
    if apps-(set(APPS)-{'navidrome'}): p.error('Unknown app IDs')
    if 'music' in apps and (os.getuid()==0 or os.getgid()==0):p.error('Install music as the non-root appliance operator')
    if a.local_dns_port is not None and ('dns' not in apps or a.bind!='127.0.0.1' or not 1024<=a.local_dns_port<=65535 or a.local_dns_port in range(a.base_port,a.base_port+11)):
        p.error('Choose a separate unprivileged port for a loopback DNS pilot')
    if a.local_dns_port is None and 'dns' in apps and (ip.is_loopback or ip in ipaddress.IPv4Network('100.64.0.0/10')): p.error('Pi-hole requires an explicit LAN address; omit dns for now')
    parent=Path(a.data_root).expanduser().resolve()
    if not parent.is_dir(): p.error('Data root must already exist; verify disk is mounted')
    instance=parent/a.name
    if not re.fullmatch(r'/[A-Za-z0-9_./-]+',str(instance)): p.error('Path must not contain spaces or special characters')
    if instance.exists() and not a.resume_prepared: p.error('Instance already exists; refusing to overwrite')
    if a.resume_prepared and (a.offline_bundle or a.prepare_only or a.quote or not instance.exists()):p.error('Resume requires an existing online prepared instance and explicit original options')
    for u in (a.vault_url,a.task_url):
        if u and not re.fullmatch(r'https?://[A-Za-z0-9.-]+(?::[0-9]+)?/?',u): p.error('Use a simple origin URL')
    if a.vault_url and not a.vault_url.startswith('https://'): p.error('Vaultwarden requires HTTPS')
    run('docker','info','--format','{{.ServerVersion}}')
    run('docker','compose','version')
    project='jobbi-'+a.name
    for resource,command in [('containers',['ps','-a']),('volumes',['volume','ls']),('networks',['network','ls'])]:
        existing=subprocess.check_output(['docker',*command,'-q','--filter','label=com.docker.compose.project='+project],text=True)
        if existing.strip():p.error('Project '+resource+' already exist')
    ports={k:a.base_port+v for k,v in PORTS.items()}
    active={'DASH_PORT'}|{APPS[x][3] for x in apps if APPS[x][3]}
    if 'music' in apps: active.add('NAV_PORT')
    if 'movies' in apps: active.add('PROWLARR_PORT')
    for k in active: reserve('127.0.0.1' if k=='PROWLARR_PORT' else a.bind,ports[k])
    if 'dns' in apps:
        reserve(a.bind,a.local_dns_port or 53)
        reserve(a.bind,a.local_dns_port or 53,socket.SOCK_DGRAM)
    bundle=None
    release={'aio_commit':subprocess.check_output(['git','-C',str(ROOT),'rev-parse','HEAD'],text=True).strip(),'customer_patch_version':VERSION,'source_pins':{k:v for k,v in pins.items() if ('music' if k=='navidrome' else 'movies') in apps}}
    if a.resume_prepared:
        expected={'COMPOSE_PROJECT_NAME':project,'COMPOSE_PROFILES':','.join(sorted(apps-{'remote'})),
                  'INSTANCE_DIR':str(instance),'BIND_IP':a.bind,'TZ':a.tz,'OWNER_UID':str(os.getuid()),
                  'OWNER_GID':str(os.getgid()),'MUSIC_ADMIN':a.music_admin}
        expected.update({k:str(v) for k,v in ports.items()})
        expected.update(VAULT_DOMAIN=a.vault_url or 'http://'+a.bind+':'+str(ports['VAULT_PORT']),
                        TASK_URL=a.task_url or 'http://'+a.bind+':'+str(ports['TASK_PORT'])+'/')
        if 'dns' in apps:expected['DNS_LISTEN_PORT']=str(a.local_dns_port or 53)
        validate_prepared(instance,release,expected)
        run('bash',str(ROOT/'scripts/ctl.sh'),str(instance),'config','--quiet')
        print('Resuming prepared installation; keeping credentials and cached Docker images',flush=True)
        start_online(instance,apps)
        return
    if a.offline_bundle:
        from install_bundle import check
        from offline_kit import load_helper,retain_sources
        if 'dns' in apps or not ip.is_loopback:p.error('Offline bundle requires core loopback deployment')
        if subprocess.check_output(['git','-C',str(ROOT),'status','--porcelain'],text=True).strip():p.error('Use clean matching release checkout')
        bundle=a.offline_bundle.absolute();inventory,kit=check(bundle,release,apps)
        helper=load_helper(bundle/'kit',kit)
    os.umask(0o077)
    instance.mkdir()
    if bundle:retain_sources(instance,bundle/"kit",kit)
    progress(instance,"preparing instance")
    shutil.copytree(ROOT/'deploy',instance/'deployment')
    (instance/'release.json').write_text(json.dumps(release,indent=2)+'\n')
    data=instance/'data'
    data.mkdir()
    data.chmod(0o755)
    (instance/'sources').mkdir()
    for d in ('navidrome','music','movies','movies/media','prowlarr','torrserver','photos','vaultwarden','pihole','uptime','.dashboard-metrics'):
        folder=data/d
        folder.mkdir(parents=True,exist_ok=True)
        folder.chmod(0o2750 if d=='music' else 0o755)
    for repo,profile in [('navidrome','music'),('movies','movies')]:
        if profile in apps:
            progress(instance,'fetching '+repo)
            target=instance/'sources'/repo
            # Upstream Dockerfiles COPY source files without chown. A private
            # process umask would make application JS unreadable by container users.
            # Only public source files use normal permissions; .env stays private.
            old_umask=os.umask(0o022)
            try:
                if bundle:
                    from offline_kit import extract_source
                    target.mkdir()
                    extract_source(bundle/'kit'/(repo+'-source.tar.gz'),target)
                else:
                    run('git','init',str(target))
                    run('git','-C',str(target),'remote','add','origin','https://github.com/b3njaram/'+('jobbi-music' if repo=='navidrome' else repo)+'.git')
                    run_network(['git','-C',str(target),'fetch','--depth=1','origin',pins[repo]],phase='fetching '+repo,on_retry=lambda msg:progress(instance,msg))
                    run('git','-C',str(target),'checkout','--detach','FETCH_HEAD')
                    if subprocess.check_output(['git','-C',str(target),'rev-parse','HEAD'],text=True).strip()!=pins[repo]:raise ValueError('Source commit mismatch')
                apply(instance,repo)
            finally:
                os.umask(old_umask)
    config=[]
    for app,(name,en,es,port,probe) in APPS.items():
        if app not in apps and not (app=='navidrome' and 'music' in apps): continue
        e={'id':app,'name':name,'en':en,'es':es,'port':ports.get(port),'probe':probe}
        if app=='dns': e['path']='/admin/'
        if app=='passwords':
            e.update(note='Configure HTTPS and invite owner before use.',noteEs='Configura HTTPS e invita al propietario antes de usar.')
            if a.vault_url: e['url']=a.vault_url
        if app=='tasks' and a.task_url: e['url']=a.task_url
        config.append(e)
    cfg=instance/'dashboard.json'
    cfg.write_text(json.dumps({'name':'Jobbi Home · '+a.name,'apps':config},indent=2)+'\n')
    cfg.chmod(0o644)
    env={'COMPOSE_PROJECT_NAME':project,'COMPOSE_PROFILES':','.join(sorted(apps-{'remote'})),
         'INSTANCE_DIR':str(instance),'BIND_IP':a.bind,'TZ':a.tz,'OWNER_UID':str(os.getuid()),'OWNER_GID':str(os.getgid()),
         'MUSIC_ADMIN':a.music_admin,'MUSIC_HTTPS':'false','MOVIE_HTTPS':'false','VAULT_DOMAIN':a.vault_url or 'http://'+a.bind+':'+str(ports['VAULT_PORT']),
         'TASK_REGISTRATION':'false','TASK_URL':a.task_url or 'http://'+a.bind+':'+str(ports['TASK_PORT'])+'/','PROWLARR_API_KEY':'','TMDB_API_KEY':''}
    env.update(JOBBI_MUSIC_SCAN_SCHEDULE='@every 5m',JOBBI_PHOTO_LOG_LEVEL='log',
               JOBBI_VAULT_DISABLE_ICONS='false',JOBBI_TASK_PAGE_LIMIT='50',JOBBI_MONITOR_LOG_FORMAT='text')
    for k in ('MUSIC_DB_PASSWORD','MUSIC_QUARANTINE_SECRET','MOVIE_SECRET','IMMICH_DB_PASSWORD','CLOUD_DB_PASSWORD','VAULT_ADMIN_TOKEN','TASK_SECRET','TASK_DB_PASSWORD','DNS_PASSWORD'):
        env[k]=secrets.token_hex(32)
    if 'dns' in apps:env['DNS_LISTEN_PORT']=str(a.local_dns_port or 53)
    env.update({k:str(v) for k,v in ports.items()})
    (instance/'.env').write_text(''.join(k+'='+v+'\n' for k,v in env.items()))
    cmd=['bash',str(ROOT/'scripts/ctl.sh'),str(instance)]
    if bundle:
        from recovery_images import stage
        stage(inventory,bundle/'images.tar.gz',instance/'deployment',True)
    progress(instance,'checking Compose configuration')
    run(*cmd,'config','--quiet')
    progress(instance,'prepared')
    if not bundle:
        (instance/'.install-prepared').write_text('1\n')
    print('Prepared:',instance,flush=True)
    if not a.prepare_only:
        progress(instance,'building and starting services')
        if bundle:
            run(*cmd,'create','--no-build','--pull','never')
            (instance/'bundle-inventory.json').write_text(json.dumps(inventory))
            run(sys.executable,str(ROOT/'scripts/release-inventory.py'),str(instance),'--compare',str(instance/'bundle-inventory.json'))
            if 'tasks' in apps:initialize_task_storage(instance,helper=helper,offline=True)
            if 'music' in apps:initialize_music_stats(instance,helper=helper,offline=True)
            run(*cmd,'up','-d','--no-build','--pull','never')
            run(*cmd,'ps')
            progress(instance,'services started; onboarding pending')
        else:
            start_online(instance,apps)
    print('Dashboard: http://'+a.bind+':'+str(ports['DASH_PORT']))
    print('Complete docs/HANDOFF.md before exposing services or delivering to a customer.')
if __name__=='__main__':
    try: main()
    except (OSError,ValueError,subprocess.CalledProcessError) as e: sys.exit('Stopped: '+str(e)+'; inspect any newly prepared instance before retrying.')



