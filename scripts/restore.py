#!/usr/bin/env python3
"""Restore a trusted AIO cold backup into a NEW, loopback-only instance.
Never points at an existing instance or starts services automatically.
"""
import argparse,hashlib,json,os,re,shutil,stat,subprocess,sys,tarfile
from pathlib import Path,PurePosixPath
from install import PORTS, reserve, APPS
from customer_patches import apply
from recovery_images import stage
from offline_kit import HELPER,verify as verify_kit,extract_source,load_helper,retain_sources
ROOT=Path(__file__).resolve().parents[1]
ALLOWED_REPOS={'navidrome','movies'}
def run(*args):subprocess.run(args,check=True)
def output(*args):return subprocess.check_output(args,text=True).strip()
def open_regular(path, *, dir_fd=None):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=dir_fd)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):raise ValueError('Backup member is not a regular file')
        return os.fdopen(fd,'rb')
    except BaseException:
        os.close(fd)
        raise

def stream_checksum(f):
    h=hashlib.sha256()
    for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()

def checksum(p):
    with open_regular(p) as f:return stream_checksum(f)

def verified_archives(root):
    # Resolve filenames from the approved directory, not from manifest-derived
    # paths. Use a pinned directory descriptor and no-follow regular opens.
    root=Path(root)
    fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        try:
            with open_regular('SHA256SUMS',dir_fd=fd) as f:raw=f.read(1048577)
        except (OSError,ValueError) as exc:
            raise ValueError('Missing or invalid backup checksum list') from exc
        if not raw or len(raw)>1048576:raise ValueError('Invalid backup checksum list')
        expected={}
        for line in raw.decode('ascii').splitlines():
            m=re.fullmatch(r'([0-9a-f]{64}) [ *](?:\./)?([A-Za-z0-9_-]+\.tar\.gz)',line)
            if not m or m[2] in expected:raise ValueError('Malformed or duplicate backup checksum')
            expected[m[2]]=m[1]
        if 'instance.tar.gz' not in expected:raise ValueError('No instance archive')
        actual={n for n in os.listdir(fd) if n.endswith('.tar.gz')}
        if actual-expected.keys():raise ValueError('Backup contains an archive missing from SHA256SUMS')
        if expected.keys()-actual:raise ValueError('Backup archive missing')
        result={}
        for name in actual:
            try:
                with open_regular(name,dir_fd=fd) as f:
                    if stream_checksum(f)!=expected[name]:raise ValueError('Backup archive checksum differs')
            except OSError as exc:raise ValueError('Invalid backup archive') from exc
            result[name]=root/name
        return result
    finally:os.close(fd)
def validate_archive(path,instance=False,optional=False):
    with tarfile.open(path,'r:gz') as tar:
        seen=set()
        for m in tar:
            n=PurePosixPath(m.name)
            if n.is_absolute() or '..' in n.parts or m.name.startswith('/'):raise ValueError('Unsafe archive path')
            name=str(n)
            if name in seen:raise ValueError('Duplicate archive member')
            seen.add(name)
            if instance and n.parts and n.parts[0] not in ('.env','dashboard.json','release.json','deployment','data','onboarding.json','image-inventory.json','.pilot-options.json','.owner-console.json','.service-disabled.json','.service-uninstalled.json'):raise ValueError('Unexpected instance member')
            if instance and (n.parts[:2] in (('deployment','pilot-network.json'),('data','pilot-pihole')) or (not optional and n.parts[:2] in (('deployment','pilot-media.json'),('data','pilot-media')))):raise ValueError('Optional-service archive requires reviewed migration; no destination created')
            # Reject links escaping their own archive; no device files or FIFOs.
            if m.issym() or m.islnk():
                target=PurePosixPath(m.linkname)
                if instance or target.is_absolute() or '..' in target.parts:raise ValueError('Unsafe or unsupported archive link')
            elif not (m.isfile() or m.isdir()):raise ValueError('Unsupported archive member')
        if instance and not {'.env','dashboard.json','release.json','deployment/compose.yaml'}<=seen:raise ValueError('Backup predates frozen deployment; manual restore required')
def metadata(path):
    with tarfile.open(path,'r:gz') as t:
        def read(n):
            m=t.getmember(n)
            if not m.isfile() or m.size>1024*1024:raise ValueError('Invalid metadata')
            return t.extractfile(m).read().decode()
        env=dict(x.split('=',1) for x in read('.env').splitlines() if '=' in x and not x.startswith('#'))
        cfg=json.loads(read('dashboard.json'))
        release=json.loads(read('release.json'))
        return env,cfg,release
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('backup',type=Path);p.add_argument('--data-root',type=Path,required=True);p.add_argument('--name',required=True);p.add_argument('--base-port',type=int,default=19080);p.add_argument('--require-exact-images',action='store_true',help='Stop before volume restore if recorded image IDs differ')
    p.add_argument('--offline-kit',type=Path,help='Trusted matching recovery kit; requires full image archive')
    a=p.parse_args()
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,35}',a.name) or not 1024<=a.base_port<=65525:p.error('Invalid name or port')
    backup=a.backup.resolve();parent=a.data_root.expanduser().resolve();dest=parent/a.name;project='jobbi-'+a.name
    if not parent.is_dir() or dest.exists() or not re.fullmatch(r'/[A-Za-z0-9_./-]+',str(dest)) or not re.fullmatch(r'/[A-Za-z0-9_./-]+',str(backup)):p.error('Use existing data root, new instance path and paths without spaces')
    if dest==backup or dest in backup.parents or backup in dest.parents:p.error('Backup and restore location must be separate')
    archives=verified_archives(backup)
    all_images=archives.pop("all-images.tar.gz",None)
    local_images=archives.pop("local-images.tar.gz",None)
    if all_images and local_images:p.error('Conflicting image archives')
    image_archive=all_images or local_images
    for n,path in archives.items():validate_archive(path,n=='instance.tar.gz',optional=bool(all_images))
    env,cfg,release=metadata(archives['instance.tar.gz'])
    source=Path(env['INSTANCE_DIR'])
    if not source.is_absolute() or not re.fullmatch(r'/[A-Za-z0-9_./-]+',str(source)):p.error('Invalid archived source path')
    with tarfile.open(archives['instance.tar.gz'],'r:gz') as archive:
        optional=any(PurePosixPath(x.name).parts[:2]==('deployment','pilot-media.json') for x in archive)
    if optional:
        if not all_images or a.base_port+13>65535:p.error('Exact optional recovery requires all images and separate ports')
        for offset in (12,13):reserve('127.0.0.1',a.base_port+offset)
        a.require_exact_images=True
    old=env.get('COMPOSE_PROJECT_NAME','')
    if not re.fullmatch(r'jobbi-[a-z0-9-]+',old) or old!='jobbi-'+source.name or old==project:p.error('Restore must have a new project name')
    dns='dns' in env.get('COMPOSE_PROFILES','').split(',')
    if dns:
        if 'DNS_LISTEN_PORT' not in env or a.base_port+11>65535:p.error('Legacy DNS installation requires a manual private restore')
        reserve('127.0.0.1',a.base_port+11)
        import socket
        reserve('127.0.0.1',a.base_port+11,socket.SOCK_DGRAM)
        env['DNS_LISTEN_PORT']=str(a.base_port+11)
    if env.get('OWNER_UID')!=str(os.getuid()) or env.get('OWNER_GID')!=str(os.getgid()):p.error('Restore using the original installation UID/GID; manual ownership migration otherwise')
    version=release.get('customer_patch_version',0)
    if version not in (0,1,2,3,4,5,6,7,8):p.error('Unknown customer patch version')
    pins=release.get('source_pins',{})
    if any(k not in ALLOWED_REPOS or not re.fullmatch('[0-9a-f]{40}',v) for k,v in pins.items()):p.error('Unsupported source pins')
    kit=None;kit_info=None;helper=HELPER
    if a.offline_kit:
        if not all_images:p.error('Offline restore requires an all-images backup')
        kit=a.offline_kit.absolute();kit_info=verify_kit(kit,release)
        a.require_exact_images=True
    volumes={}
    for n,path in archives.items():
        if n=='instance.tar.gz':continue
        if not n.startswith(old+'_'):p.error('Unexpected volume archive')
        suffix=n[len(old)+1:-7]
        if not re.fullmatch(r'[a-z0-9-]+',suffix):p.error('Invalid volume name')
        volumes[suffix]=path
    for cmd in [('docker','ps','-a'),('docker','volume','ls'),('docker','network','ls')]:
        if output(*cmd,'-q','--filter','label=com.docker.compose.project='+project):p.error('Destination Docker project already exists')
    for port in PORTS.values():reserve('127.0.0.1',a.base_port+port)
    if kit:helper=load_helper(kit,kit_info)
    os.umask(0o077);dest.mkdir()
    # Docker preserves original numeric ownership; archive already validated.
    run('docker','run','--rm',*(['--pull','never'] if kit else []),'--network','none','-v',str(backup)+':/backup:ro','-v',str(dest)+':/dst:rw',helper,'tar','xzf','/backup/instance.tar.gz','-C','/dst')
    from optional_recovery import validate as validate_optional, relocate, adapters
    config=validate_optional(dest,source)
    if bool(config)!=optional:raise ValueError('Optional recovery metadata mismatch')
    from service_disabled import read as disabled, PROVIDERS
    available_profiles=set(env['COMPOSE_PROFILES'].split(','))|{k for k,v in PROVIDERS.items() if config and v<=config['services'].keys()}
    if not disabled(dest) <= available_profiles:
        raise ValueError('Disabled service state does not match archived profiles')
    from service_retained import read as retained, remove_stopped
    retained_groups=retained(dest)
    if retained_groups and not (dest/'image-inventory.json').is_file():raise ValueError('Retained services require exact inventory')
    relocate(dest,source,a.base_port,config)
    # Rewrite only non-secret installation identity and network values.
    oldports={int(env[k]):a.base_port+n for k,n in PORTS.items() if k in env}
    env.update({'INSTANCE_DIR':str(dest),'COMPOSE_PROJECT_NAME':project,'BIND_IP':'127.0.0.1','MUSIC_HTTPS':'false','MOVIE_HTTPS':'false',
                'VAULT_DOMAIN':'http://127.0.0.1:'+str(a.base_port+PORTS['VAULT_PORT']),
                'TASK_REGISTRATION':'false','TASK_URL':'http://127.0.0.1:'+str(a.base_port+PORTS['TASK_PORT'])+'/'})
    env.update({k:str(a.base_port+n) for k,n in PORTS.items()})
    (dest/'.env').write_text(''.join(k+'='+v+'\n' for k,v in env.items()));(dest/'.env').chmod(0o600)
    cfg['name']='Jobbi Home · '+a.name
    cfg.pop('owner_url',None)
    cfg.pop('prowlarr_url',None)
    # Do not carry host-specific enrollment tokens or private routes to a clone.
    for app in cfg['apps']:
        app.pop('url',None)
        if app.get('port') in oldports:app['port']=oldports[app['port']]
        if app['id']=='soulseek':app['port']=a.base_port+13
        if app['id']=='invidious':app['port']=a.base_port+12
    (dest/'dashboard.json').write_text(json.dumps(cfg,indent=2)+'\n');(dest/'dashboard.json').chmod(0o644)
    # Clone only known source repositories from the captured release.
    if kit:retain_sources(dest,kit,kit_info)
    (dest/'sources').mkdir()
    oldmask=os.umask(0o022)
    try:
        for repo,sha in pins.items():
            folder=dest/'sources'/repo
            if kit:
                folder.mkdir()
                extract_source(kit/(repo+'-source.tar.gz'),folder)
            else:
                run('git','init',str(folder))
                run('git','-C',str(folder),'remote','add','origin','https://github.com/b3njaram/'+('jobbi-music' if repo=='navidrome' else repo)+'.git')
                run('git','-C',str(folder),'fetch','--depth=1','origin',sha)
                run('git','-C',str(folder),'checkout','--detach','FETCH_HEAD')
            if version:apply(dest,repo,version)
    finally:os.umask(oldmask)
    adapters(dest,ROOT,config)
    ctl=['bash',str(ROOT/'scripts/ctl.sh'),str(dest)]
    inventory=dest/'image-inventory.json'
    if kit and not inventory.is_file():raise ValueError('Offline restore requires exact image inventory')
    exact=inventory.is_file() and (image_archive is not None or a.require_exact_images)
    if retained_groups and not exact:raise ValueError('Retained services require exact image recovery')
    if exact:
        stage(json.loads(inventory.read_text()),image_archive,dest/'deployment',bool(all_images))
    run(*ctl,'config','--quiet')
    # Compose creates named volumes; no service starts before recovery is complete.
    run(*ctl,'create',*(['--no-build','--pull','never'] if exact else ['--build']))
    available=set(output('docker','volume','ls','-q','--filter','label=com.docker.compose.project='+project).splitlines())
    expected_volumes={project+'_'+suffix for suffix in volumes}
    if available!=expected_volumes:raise ValueError('Backup volume set does not match destination; inspect before recovery')
    inventory=dest/'image-inventory.json'
    if inventory.exists():
        result=subprocess.run([sys.executable,str(ROOT/'scripts/release-inventory.py'),str(dest),'--compare',str(inventory)])
        if result.returncode:
            if exact:raise ValueError('Image identity differs or cannot be verified; no named volume restored')
            print('WARNING: image identity differs or could not be verified. Do not start until reviewed.')
    elif a.require_exact_images:raise ValueError('Backup lacks image inventory; strict recovery cannot continue')
    for suffix,path in volumes.items():
        volume=project+'_'+suffix
        if volume not in available:raise ValueError('Backup volume not defined in new project: '+suffix)
        run('docker','run','--rm',*(['--pull','never'] if kit else []),'--network','none','-v',str(backup)+':/backup:ro','-v',volume+':/dst:rw',helper,'sh','-c','find /dst -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +; tar xzf "/backup/$1" -C /dst','sh',path.name)
    if retained_groups:remove_stopped(dest)
    if optional:print('Optional provider data and credentials restored. Explicit activation and private route handoff required; original account must be offline.')
    print('Restored into stopped project: '+project)
    print('Inspect release, image versions, ports, credentials and domains. Then explicitly start with ctl.sh INSTANCE up -d.')
    print('Never expose a recovered copy while the original is serving users. Verify application data and customer ownership.')
if __name__=='__main__':
    try:main()
    except (OSError,ValueError,KeyError,tarfile.TarError,subprocess.CalledProcessError) as e:sys.exit('Restore stopped safely: '+str(e)+'; inspect the new destination, never overwrite the original.')
