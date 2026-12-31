"""Approved app-image releases, independent of root-owned host software updates.

Supports both published appliance bundles and explicitly chosen upstream vendor
images. The browser supplies only a fixed application ID, never a registry,
command or URL. Vendor tags are resolved to immutable digests before staging.
"""
import contextlib, fcntl, hashlib, json, os, platform, re, shutil, subprocess, sys, time, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from active_instance import env,resolve,read
from private_origins import atomic_write
from restore import verified_archives,metadata
from provisioning_retry import run_network
import production_cutover as cutover
import backup_drive_client
from service_disabled import denied_services
ROOT=Path(__file__).resolve().parents[1]
API='https://api.github.com/repos/b3njaram/AIO/releases?per_page=100'
TAG=re.compile(r'jobbi-home-v(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})')
SHA=re.compile(r'[a-f0-9]{40}')
DIGEST=re.compile(r'(?:ghcr\.io|docker\.io|quay\.io)/[a-z0-9][a-z0-9._/-]{1,200}@sha256:[a-f0-9]{64}')
SERVICE=re.compile(r'[a-z0-9][a-z0-9_-]{0,63}')
ASSET='jobbi-update.json'
JOB='.app-update-job.json'
PENDING='.app-update-pending.json'
def version(tag):
    if not isinstance(tag,str) or not (m:=TAG.fullmatch(tag)):raise ValueError('Invalid stable release tag')
    return tuple(map(int,m.groups()))
def validate_manifest(m,tag):
    if not isinstance(m,dict) or set(m)!={'schema','tag','compatible','images'} or type(m['schema']) is not int or m['schema']!=1 or m['tag']!=tag:raise ValueError('Invalid application release manifest')
    version(tag)
    if not isinstance(m['compatible'],list) or not 1<=len(m['compatible'])<=100:raise ValueError('Invalid compatibility list')
    for c in m['compatible']:
        if not isinstance(c,dict) or set(c)!={'aio_commit','customer_patch_version','source_pins'} or not SHA.fullmatch(c['aio_commit']) or type(c['customer_patch_version']) is not int or c['customer_patch_version'] not in (1,2,3,4,5,6,7,8) or not isinstance(c['source_pins'],dict) or any(k not in ('navidrome','movies') or not SHA.fullmatch(v) for k,v in c['source_pins'].items()):raise ValueError('Invalid deployment compatibility contract')
    if not isinstance(m['images'],dict) or not 1<=len(m['images'])<=64 or any(not SERVICE.fullmatch(k) or not isinstance(v,str) or not DIGEST.fullmatch(v) for k,v in m['images'].items()):raise ValueError('Invalid immutable image map')
    return m
def fetch_json(url,limit,token=None):
    # Only call with the fixed GitHub API or a fixed repository asset URL.
    req=urllib.request.Request(url,headers={'User-Agent':'JobbiSoft-Home-Update/1','Accept':'application/json'})
    if token:
        from update_credentials import open_asset
        req.add_unredirected_header('Authorization','Bearer '+token)
        response=open_asset(req)
    else:response=urllib.request.urlopen(req,timeout=20)
    with response as r:
        if not r.geturl().startswith('https://'):raise ValueError('HTTPS required')
        data=r.read(limit+1)
        if len(data)>limit:raise ValueError('Oversized release response')
        return json.loads(data)
def select_app_release(rows):
    if not isinstance(rows,list):raise ValueError('Invalid release list')
    candidates=[r for r in rows if isinstance(r,dict) and r.get('draft') is False and r.get('prerelease') is False
        and isinstance(r.get('tag_name'),str) and TAG.fullmatch(r['tag_name'])
        and any(isinstance(a,dict) and a.get('name')==ASSET and a.get('state')=='uploaded' for a in (r.get('assets') or []))]
    return max(candidates,key=lambda r:version(r['tag_name']),default=None)

def fetch_manifest():
    from update_credentials import read_token,open_asset
    token=read_token()
    try:rows=fetch_json(API,2097152,token) if token else fetch_json(API,2097152)
    except urllib.error.HTTPError as e:
        if e.code==404:return None
        raise
    r=select_app_release(rows)
    if r is None:return None
    tag=r['tag_name'];version(tag)
    assets=[a for a in r.get('assets',[]) if a.get('name')==ASSET and a.get('state')=='uploaded']
    if len(assets)!=1:raise ValueError('Release has no unique update manifest')
    url='https://github.com/b3njaram/AIO/releases/download/'+tag+'/'+ASSET
    a=assets[0]
    if a.get('browser_download_url')!=url or not 0<a['size']<=131072:raise ValueError('Invalid release asset')
    # Fetch only the fixed repository asset, never a manifest-supplied URL.
    req=urllib.request.Request(url,headers={'User-Agent':'JobbiSoft-Home-Update/1'})
    if token:
        if type(a.get('id')) is not int or a['id']<=0:raise ValueError('Invalid release asset ID')
        req=urllib.request.Request('https://api.github.com/repos/b3njaram/AIO/releases/assets/'+str(a['id']),
            headers={'User-Agent':'JobbiSoft-Home-Update/1','Accept':'application/octet-stream'})
        req.add_unredirected_header('Authorization','Bearer '+token)
        stream=open_asset(req)
    else:stream=urllib.request.urlopen(req,timeout=20)
    with stream as response:
        if not response.geturl().startswith('https://'):raise ValueError('HTTPS required')
        raw=response.read(131073)
    if len(raw)!=a['size'] or len(raw)>131072:raise ValueError('Release asset size mismatch')
    digest=a.get('digest')
    if not isinstance(digest,str) or digest!='sha256:'+hashlib.sha256(raw).hexdigest():raise ValueError('Release asset checksum mismatch')
    return validate_manifest(json.loads(raw),tag)
def contract(release):
    return {k:release[k] for k in ('aio_commit','customer_patch_version','source_pins')}
APP_GROUPS={
    'home':('JobbiSoft Home',{'dashboard','jobbi-storage-agent'}),
    'music':('Jobbi Music',{'navidrome','jobbi-music','jobbi-social-db','jobbi-quarantine','slskd','invidious','invidious-db','invidious-companion'}),
    'movies':('StreamHub / Prowlarr',{'backend','frontend','prowlarr','torrserver'}),
    'photos':('Immich',{'immich-server','immich-machine-learning','immich-redis','immich-db'}),
    'files':('Nextcloud',{'nextcloud','nextcloud-db'}),
    'passwords':('Vaultwarden',{'vaultwarden'}),
    'tasks':('Vikunja',{'vikunja','vikunja-db'}),
    'dns':('Pi-hole',{'pihole'}),
    'monitor':('Uptime Kuma',{'uptime-kuma'}),
}
def selected_services(names,group):
    if group is None:return set(names)
    if group not in APP_GROUPS:raise ValueError('Unknown application group')
    selected=set(names)&APP_GROUPS[group][1]
    if not selected:raise ValueError('Application is not installed')
    return selected
def installed_tag(release,name):
    if name in release.get('upstream_image_refs',{}):return None
    return release.get('app_image_releases',{}).get(name,release.get('image_release'))
def release_after(release,all_names,selected,tag):
    updated={**release}
    versions={k:installed_tag(release,k) for k in all_names if installed_tag(release,k)}
    for k in selected:versions[k]=tag
    if set(versions)==set(all_names) and all(version(v)>=version(tag) for v in versions.values()):
        updated['image_release']=min(versions.values(),key=version)
    updated['app_image_releases']=versions
    upstream={k:v for k,v in release.get('upstream_image_refs',{}).items() if k not in selected}
    if upstream:updated['upstream_image_refs']=upstream;updated.pop('image_release',None)
    else:updated.pop('upstream_image_refs',None)
    return updated
# Read-only upstream release discovery, independent of installation.
UPSTREAM={
    'photos':('immich-app/immich','immich-server'),
    'files':('nextcloud/server','nextcloud'),
    'passwords':('dani-garcia/vaultwarden','vaultwarden'),
    'monitor':('louislam/uptime-kuma','uptime-kuma'),
    'movies':('b3njaram/movies','frontend'),
    'dns':('pi-hole/pi-hole','pihole'),
    'tasks':('vikunja/vikunja','vikunja'),
}
# Fixed vendor repositories and stable channels; intentionally exclude databases,
# custom JobbiSoft source builds, and infrastructure requiring schema migration.
# Update Immich server and ML together on the same stable channel.
VENDOR_IMAGES={
    'music':{'navidrome':'docker.io/navidrome/navidrome:latest','slskd':'ghcr.io/slskd/slskd:latest'},
    'movies':{'prowlarr':'docker.io/linuxserver/prowlarr:latest','torrserver':'docker.io/yourok/torrserver:latest'},
    'photos':{'immich-server':'ghcr.io/immich-app/immich-server:release','immich-machine-learning':'ghcr.io/immich-app/immich-machine-learning:release'},
    'files':{'nextcloud':'docker.io/library/nextcloud:apache'},
    'passwords':{'vaultwarden':'docker.io/vaultwarden/server:alpine'},
    'tasks':{'vikunja':'docker.io/vikunja/vikunja:latest'},
    'dns':{'pihole':'docker.io/pihole/pihole:latest'},
    'monitor':{'uptime-kuma':'docker.io/louislam/uptime-kuma:2'},
}
def vendor_selection(names,group):
    if group is not None and group not in VENDOR_IMAGES:raise ValueError('No direct vendor channel for this application')
    mapping={k:v for key,images in VENDOR_IMAGES.items() if group is None or key==group for k,v in images.items() if k in names}
    if not mapping:raise ValueError('No installed vendor applications selected')
    if ('immich-server' in mapping)!=('immich-machine-learning' in mapping):raise ValueError('Immich requires both application images')
    return mapping
def canonical_repo(repo):
    registry, separator, _ = repo.partition('/')
    if separator and registry in {'docker.io', 'ghcr.io', 'quay.io'}:
        return repo
    if not separator:
        return 'docker.io/library/' + repo
    return 'docker.io/' + repo

def vendor_digest(tag,repo_digests):
    repo=tag.rsplit(':',1)[0]
    matches=set()
    for value in repo_digests:
        if not isinstance(value,str) or '@' not in value:continue
        name,digest=value.rsplit('@',1)
        if canonical_repo(name)==repo and re.fullmatch('sha256:[a-f0-9]{64}',digest):matches.add(repo+'@'+digest)
    if len(matches)!=1:raise ValueError('Vendor image digest could not be uniquely resolved')
    return matches.pop()
def vendor_tag_allowed(tag):
    if tag in {v for mapping in VENDOR_IMAGES.values() for v in mapping.values()}:return True
    if not isinstance(tag,str) or ':' not in tag:return False
    repo,version_tag=tag.rsplit(':',1)
    if repo=='docker.io/library/nextcloud':return bool(re.fullmatch(r'[1-9][0-9]{0,2}-apache',version_tag))
    return repo in {v.rsplit(':',1)[0] for v in VENDOR_IMAGES.get('photos',{}).values()} and bool(re.fullmatch(r'v[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}',version_tag))
def vendor_manifest_digest(document,arch):
    if arch not in ('amd64','arm64'):raise ValueError('Unsupported appliance architecture')
    rows=document if isinstance(document,list) else [document]
    matches=set()
    for row in rows:
        if not isinstance(row,dict):continue
        descriptor=row.get('Descriptor') or {}
        if not isinstance(descriptor,dict):continue
        target=descriptor.get('platform') or {}
        if target and (target.get('os')!='linux' or target.get('architecture')!=arch):continue
        if not target and isinstance(document,list):continue
        digest=descriptor.get('digest','')
        if isinstance(digest,str) and re.fullmatch('sha256:[a-f0-9]{64}',digest):matches.add(digest)
    if len(matches)!=1:raise ValueError('Vendor platform manifest could not be uniquely resolved')
    return matches.pop()
def platform_ref(ref,repo):
    arch={'x86_64':'amd64','aarch64':'arm64','amd64':'amd64','arm64':'arm64'}.get(platform.machine())
    raw=subprocess.check_output(['docker','manifest','inspect','--verbose',ref],text=True,stderr=subprocess.DEVNULL,timeout=18)
    if len(raw)>2*1024*1024:raise ValueError('Oversized manifest')
    return repo+'@'+vendor_manifest_digest(json.loads(raw),arch)
def remote_vendor_ref(tag):
    if not vendor_tag_allowed(tag):raise ValueError('Unknown vendor image')
    return platform_ref(tag,tag.rsplit(':',1)[0])

def vendor_baselines(i,release,mapping):
    # Use explicit installed upstream overrides first, otherwise the actual
    # frozen Compose declaration. A qualified image from a different registry
    # has no known vendor baseline; don't guess from its build recipe.
    services=json.loads(cutover.out(cutover.ctl(i,'config','--format','json')))['services']
    result={}
    for name,tag in mapping.items():
        repo=tag.rsplit(':',1)[0]
        ref=release.get('upstream_image_refs',{}).get(name)
        if not ref:
            spec=services.get(name,{})
            ref=spec.get('image') or (spec.get('build') or {}).get('args',{}).get('BASE_IMAGE')
        if not isinstance(ref,str) or '@' not in ref:continue
        image,digest=ref.rsplit('@',1)
        name_repo=image.rsplit(':',1)[0] if ':' in image.rsplit('/',1)[-1] else image
        if canonical_repo(name_repo)!=repo or not re.fullmatch(r'sha256:[a-f0-9]{64}',digest):continue
        try:result[name]=platform_ref(repo+'@'+digest,repo)
        except (OSError,ValueError,TypeError,subprocess.SubprocessError):continue
    return result

def pull_vendor(tag):
    ref=remote_vendor_ref(tag)
    if not DIGEST.fullmatch(ref) or ref.split('@')[0]!=tag.rsplit(':',1)[0]:raise ValueError('Invalid vendor image reference')
    run_network(['docker','pull',ref],phase='Downloading upstream vendor image')
    return ref,cutover.out(['docker','image','inspect','--format','{{.Id}}',ref])
def latest_release(repo):
    if repo not in {r for r,_ in UPSTREAM.values()}:raise ValueError('Unknown upstream repository')
    req=urllib.request.Request('https://api.github.com/repos/'+repo+'/releases/latest',headers={'User-Agent':'JobbiSoft-Home-VersionCheck/1','Accept':'application/json'})
    with urllib.request.urlopen(req,timeout=5) as response:
        raw=response.read(65537)
        if len(raw)>65536:raise ValueError('Oversized version response')
        data=json.loads(raw)
    tag=data.get('tag_name')
    return tag if data.get('draft') is False and data.get('prerelease') is False and numeric_version(tag) else None
def nextcloud_version(i):
    port=int(env(i)['CLOUD_PORT'])
    if not 1024<=port<=65535:raise ValueError('Invalid Nextcloud port')
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):return None
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    with opener.open('http://127.0.0.1:'+str(port)+'/status.php',timeout=5) as response:
        status=json.loads(response.read(65536))
    match=re.fullmatch(r'([1-9][0-9]{0,2})\.[0-9]+\.[0-9]+(?:\.[0-9]+)?',status.get('version',''))
    if not match or status.get('installed') is not True or status.get('maintenance') is not False or status.get('needsDbUpgrade') is not False:raise ValueError('Nextcloud must be healthy before updating')
    return '.'.join(status['version'].split('.')[:3])
def nextcloud_major(i):return int(nextcloud_version(i).split('.')[0])
def nextcloud_channel(current,latest,already_current):
    if type(current) is not int or type(latest) is not int or not 1<=current<=latest<=999:raise ValueError('Invalid Nextcloud version sequence')
    return str(min(current+int(already_current),latest))+'-apache'
def matched_vendor_tags(mapping,i=None,release=None):
    mapping=dict(mapping)
    if 'immich-server' in mapping:
        tag=latest_release('immich-app/immich')
        if not tag:raise ValueError('Could not confirm a matching stable Immich version')
        version_tag='v'+tag.lstrip('v')
        for k in ('immich-server','immich-machine-learning'):mapping[k]=mapping[k].rsplit(':',1)[0]+':'+version_tag
    if 'nextcloud' in mapping:
        if i is None:raise ValueError('Nextcloud requires an installed version check')
        current=nextcloud_major(i);latest=numeric_version(latest_release('nextcloud/server'))
        if not latest:raise ValueError('Could not confirm a stable Nextcloud release')
        same=remote_vendor_ref('docker.io/library/nextcloud:'+str(current)+'-apache')
        already_current=vendor_baselines(i,release or {},{'nextcloud':mapping['nextcloud']}).get('nextcloud')==same
        mapping['nextcloud']='docker.io/library/nextcloud:'+nextcloud_channel(current,latest[0],already_current)
    return mapping
def vendor_check(key,names,release,i,info=None):
    if not (names&set(VENDOR_IMAGES.get(key,{}))):return {}
    try:
        mapping=matched_vendor_tags(vendor_selection(names,key),i,release)
        refs={k:remote_vendor_ref(v) for k,v in mapping.items()}
        previous=vendor_baselines(i,release,mapping)
        state='unknown' if set(previous)!=set(refs) else 'current' if all(previous[k]==v for k,v in refs.items()) else 'available'
        # An independently reported newer version plus checked immutable vendor
        # refs can be offered to the owner even if a qualified image has no known
        # upstream digest. Never silently choose this path on a scheduled run.
        review=state=='unknown' and bool((info or {}).get('upstream_newer')) and key!='files'
        return {'vendor_state':'available' if review else state,'vendor_candidates':refs,'vendor_requires_review':review}
    except (OSError,ValueError,TypeError,KeyError,subprocess.SubprocessError):
        return {'vendor_state':'unknown','vendor_candidates':{}}
def upstream_after(release,all_names,images):
    if not images or not set(images)<=set(all_names):raise ValueError('Invalid upstream selection')
    allowed={k:v.rsplit(':',1)[0] for group in VENDOR_IMAGES.values() for k,v in group.items()}
    if any(k not in allowed or not DIGEST.fullmatch(v) or v.split('@')[0]!=allowed[k] for k,v in images.items()):raise ValueError('Invalid upstream digest map')
    updated={**release}
    updated['app_image_releases']={k:installed_tag(release,k) for k in all_names if k not in images and installed_tag(release,k)}
    updated.pop('image_release',None)
    updated['upstream_image_refs']={**release.get('upstream_image_refs',{}),**images}
    return updated
VERSION_TEXT=re.compile(r'v?[0-9]+\.[0-9]+\.[0-9]+')
def numeric_version(value):
    if isinstance(value,str) and VERSION_TEXT.fullmatch(value):
        return tuple(map(int,value.lstrip('v').split('.')))
    return None
def upstream_info(key,rows,i=None):
    if key not in UPSTREAM:return {}
    repo,service=UPSTREAM[key]
    row=next((r for r in rows if r['service']==service),None)
    if not row:return {}
    current=None;latest=None
    try:
        cid=row['id']
        if not re.fullmatch('[a-f0-9]{64}',cid):raise ValueError('Invalid container identity')
        label=subprocess.check_output(['docker','inspect','--format','{{index .Config.Labels "org.opencontainers.image.version"}}',cid],text=True,stderr=subprocess.DEVNULL,timeout=5).strip()
        if numeric_version(label):current=label
        if not current and key=='files' and i is not None:current=nextcloud_version(i)
    except (OSError,KeyError,ValueError,subprocess.SubprocessError):pass
    try:
        latest=latest_release(repo)
    except (OSError,ValueError,TypeError):pass
    return {'upstream_installed':current,'upstream_latest':latest,'upstream_newer':bool(current and latest and numeric_version(latest)>numeric_version(current))}
def groups(i,manifest=None,running_only=False):
    r=json.loads((i/'release.json').read_text())
    rows=cutover.snapshot(i)
    names={x['service'] for x in rows if not running_only or x['running'] and x['service'] not in denied_services(i)}
    with ThreadPoolExecutor(max_workers=4) as pool:
        keys=[k for k,(_,services) in APP_GROUPS.items() if names&services]
        def status(k):
            info=upstream_info(k,rows,i)
            return {**info,**vendor_check(k,names,r,i,info)}
        upstream=dict(zip(keys,pool.map(status,keys)))
    result=[]
    for key,(label,services) in APP_GROUPS.items():
        chosen=names&services
        if not chosen:continue
        versions={installed_tag(r,k) or r['aio_commit'][:12] for k in chosen}
        p=plan(i,manifest,key,rows=rows,running_only=running_only) if manifest else {'state':'no_release'}
        source_pin=r.get('source_pins',{}).get({'music':'navidrome','movies':'movies'}.get(key,''))
        primary={'home':'dashboard','music':'jobbi-music','movies':'frontend','photos':'immich-server','files':'nextcloud','passwords':'vaultwarden','tasks':'vikunja','dns':'pihole','monitor':'uptime-kuma'}[key]
        version_label=installed_tag(r,primary) if key in ('home','music','movies') else None
        vendor_ref=r.get('upstream_image_refs',{}).get(primary)
        if not version_label and vendor_ref:version_label='sha256:'+vendor_ref.rsplit(':',1)[-1][:12]
        if not version_label and source_pin:version_label=source_pin[:12]
        if key=='home' and not version_label:version_label=r['aio_commit'][:12]
        if not version_label:
            try:
                ident=json.loads((i/'image-inventory.json').read_text())['services'][primary]['id']
                if re.fullmatch(r'sha256:[a-f0-9]{64}',ident):version_label=ident[:19]
            except (OSError,ValueError,KeyError,TypeError):pass
        result.append({'app_version':version_label,'id':key,'name':label,'installed':', '.join(sorted(versions)),'state':p['state'],'services':sorted(chosen),'available':p.get('available'),'vendor_services':sorted(chosen&set(VENDOR_IMAGES.get(key,{}))),'vendor_images':{k:v for k,v in r.get('upstream_image_refs',{}).items() if k in chosen},**upstream.get(key,{})})
    return result
def plan(i,m,group=None,rows=None,running_only=False):
    r=json.loads((i/'release.json').read_text())
    installed=r.get('image_release')
    if installed and not r.get('upstream_image_refs') and version(installed)>=version(m['tag']):return {'state':'current','installed':installed,'available':m['tag'],'services':[]}
    if contract(r) not in m['compatible']:return {'state':'incompatible','installed':installed or r['aio_commit'][:12],'available':m['tag'],'services':[]}
    rows=cutover.snapshot(i) if rows is None else rows;names={x['service'] for x in rows}
    selected=selected_services({x['service'] for x in rows if x['running'] and x['service'] not in denied_services(i)} if running_only else names,group)
    if running_only:
        selected-=set(r.get('upstream_image_refs',{}))
        if not selected:return {'state':'current','installed':installed or r['aio_commit'][:12],'available':m['tag'],'services':[]}
    tags=[installed_tag(r,n) for n in selected]
    if tags and all(t and version(t)>=version(m['tag']) for t in tags):return {'state':'current','installed':installed or r['aio_commit'][:12],'available':m['tag'],'services':[]}
    if any(t and version(t)>version(m['tag']) for t in tags):return {'state':'incompatible','installed':installed or r['aio_commit'][:12],'available':m['tag'],'services':[]}
    if running_only:selected={n for n in selected if not (installed_tag(r,n) and version(installed_tag(r,n))==version(m['tag']))}
    if names-set(m['images']):return {'state':'incompatible','installed':installed or r['aio_commit'][:12],'available':m['tag'],'services':[]}
    if not cutover.lifecycle_ready(i,rows):return {'state':'services_unhealthy','installed':installed or r['aio_commit'][:12],'available':m['tag'],'services':[]}
    return {'state':'available','installed':installed or r['aio_commit'][:12],'available':m['tag'],'services':sorted(selected),'all_services':sorted(names)}
def job(anchor):
    p=anchor/JOB
    if not p.exists():return {'state':'idle'}
    return cutover.private_json(p)
def write_job(anchor,state,tag=None,detail=None,services=None,service_state=None):
    previous={} if state=='queued' else job(anchor)
    rows=dict(previous.get('services',{}))
    if services is not None:
        for name in services:rows[name]='waiting'
    if detail and state=='downloading':rows[detail]='downloading'
    if service_state:
        name,status=service_state
        rows[name]=status
    phase={'backing_up':'downloaded','restoring':'downloaded','installing':'installing',
           'activating':'verifying','complete':'complete','rolled_back':'rolled_back',
           'failed':'failed','review':'review','current':'current'}.get(state)
    if phase:
        for name,status in rows.items():
            if status not in ('complete','current','rolled_back','failed','review'):rows[name]=phase
    d={'state':state,'services':rows,'updated_at':int(time.time())}
    if tag:d['tag']=tag
    if detail:d['detail']=detail
    cutover.write(anchor/JOB,d)
def check(anchor):
    i=resolve(anchor);m=fetch_manifest()
    if m is None:return {'state':'no_release','installed':json.loads((i/'release.json').read_text()).get('image_release') or json.loads((i/'release.json').read_text())['aio_commit'][:12],'services':[]}
    return plan(i,m)
def pull_image(reference):
    run_network(['docker','pull',reference],phase='Downloading approved image')
    ident=cutover.out(['docker','image','inspect','--format','{{.Id}}',reference])
    if not re.fullmatch(r'sha256:[a-f0-9]{64}',ident):raise ValueError('Invalid downloaded image identity')
    return ident
def apply_images(target,images,identities,tag,upstream=False):
    # All original bind mounts, environment, credentials, named volumes and
    # service definitions remain untouched. Only the exact image overlay changes.
    previous=json.loads((target/'image-inventory.json').read_text())
    if not images or not set(images)<=set(previous['services']) or set(images)!=set(identities):raise ValueError('Image coverage mismatch')
    overlay=json.loads((target/'deployment/recovery-images.json').read_text())
    if set(overlay['services'])!=set(previous['services']):raise ValueError('Restored image coverage mismatch')
    expected={k:v['id'] for k,v in previous['services'].items()};expected.update(identities)
    from service_retained import rows as retained_rows, remove_stopped
    if set(images)&retained_rows(target).keys():raise ValueError('Reinstall retained services before updating their images')
    for name,ref in images.items():
        identity=identities[name]
        if cutover.out(['docker','image','inspect','--format','{{.Id}}',ref])!=identity:raise ValueError('Downloaded image identity changed')
        overlay['services'][name]={'image':ref,'pull_policy':'never'}
    cutover.write(target/'deployment/recovery-images.json',overlay)
    cutover.run(cutover.ctl(target,'config','--quiet'),90)
    cutover.run(cutover.ctl(target,'create','--force-recreate','--no-build','--pull','never'),900)
    cutover.run([sys.executable,str(ROOT/'scripts/release-inventory.py'),str(target),'--record'],120)
    current=json.loads((target/'image-inventory.json').read_text())
    if {k:v['id'] for k,v in current['services'].items()}!=expected:raise ValueError('Candidate image set differs from selected update and retained images')
    remove_stopped(target)
    before=json.loads((target/'release.json').read_text())
    release=upstream_after(before,set(expected),images) if upstream else release_after(before,set(expected),set(images),tag)
    cutover.write(target/'release.json',release)
    mark=cutover.private_json(target/cutover.MARK)
    cutover.write(target/cutover.MARK,{**mark,'update_tag':tag,'base_release':contract(release),'images':expected,'update_services':sorted(images),'release_state':release,**({'upstream_images':images} if upstream else {})})
def preflight(i,b):
    backup_drive_client.check(b)
    root=Path(cutover.out(['docker','info','--format','{{.DockerRootDir}}']))
    if b.stat().st_dev in (i.stat().st_dev,root.stat().st_dev):raise ValueError('Independent verified backup drive required')
    if shutil.disk_usage(b).free<10*1024**3 or shutil.disk_usage(i).free<10*1024**3 or shutil.disk_usage(root).free<5*1024**3:raise ValueError('Insufficient free space for backup and staging')
    if any((i/n).exists() for n in ('.production-hold.json','.upgrade-hold.json','.backup-running-services','.owner-tmdb-pending','.pilot-dns-native-pending')):raise ValueError('Existing maintenance requires review')
def pending(anchor):
    p=anchor/PENDING
    return cutover.private_json(p) if p.exists() else None
def clear_pending(anchor):
    (anchor/PENDING).unlink(missing_ok=True)
def resume_original(anchor):
    """Explicitly recover an interrupted pre-cutover update; never erase data."""
    p=pending(anchor)
    if not p:raise ValueError('No interrupted update')
    from active_instance import sibling
    i=sibling(anchor,p['source'])
    j=read(anchor)
    if j and j['state'] not in ('active','rolled-back'):
        raise ValueError('Use production rollback for the pending handoff')
    if j and j['state']=='active' and j['target']==p.get('candidate'):
        (i/'.app-update-intent.json').unlink(missing_ok=True)
        clear_pending(anchor);write_job(anchor,'complete',p['tag']);return
    with contextlib.ExitStack() as stack:
        cutover.lock(i,stack)
        if (i/'.production-hold.json').exists():raise ValueError('Use production rollback')
        names=[x['service'] for x in p['source_rows'] if x['running']]
        current=cutover.snapshot(i)
        if {(x['service'],x['id']) for x in current}!={(x['service'],x['id']) for x in p['source_rows']}:
            raise ValueError('Original container identities changed; cannot recover automatically')
        journal=i/'.backup-running-services'
        if journal.exists() or journal.is_symlink():
            from recovery_fs import read_record
            if sorted(read_record(journal,private=True).decode().splitlines())!=sorted(names):
                raise ValueError('Interrupted backup service set differs')
        hold=i/'.upgrade-hold.json'
        if hold.exists():
            h=cutover.private_json(hold)
            if h.get('update') is not True:raise ValueError('Unrelated upgrade hold')
            if h.get('state')!='held' or sorted(h['services'])!=sorted(names):raise ValueError('Source hold mismatch')
            # backup.sh can be interrupted between publishing the hold and
            # deleting its exact duplicate journal. The hold remains durable.
            journal.unlink(missing_ok=True)
            if names:cutover.run(cutover.ctl(i,'--resume-held','start',*names),300)
            hold.unlink()
        else:
            if names:cutover.run(cutover.ctl(i,'start',*names),300)
        cutover.policies(i,p['source_rows'])
        cutover.ready(i)
        (i/'.backup-running-services').unlink(missing_ok=True)
        (i/'.app-update-intent.json').unlink(missing_ok=True)
    clear_pending(anchor);write_job(anchor,'rolled_back',p['tag'])
def apply(anchor,b,tag,confirmed,manifest=None,group=None,upstream=False,running_only=False,vendor_refs=None,allow_local_vendor=False):
    if confirmed is not True:raise ValueError('Approve update downtime')
    if pending(anchor):raise ValueError('Previous update needs reconciliation')
    i=resolve(anchor)
    if os.path.lexists(i/'.service-install-pending.json') or os.path.lexists(i/'.service-route-pending.json') or os.path.lexists(i/'.service-config-pending.json') or os.path.lexists(i/'.service-provider-pending.json'):
        raise ValueError('Resume interrupted service installation first')
    if upstream:
        if tag!='upstream' or manifest is not None:raise ValueError('Invalid vendor request')
        current=cutover.snapshot(i);names={x['service'] for x in current}
        if not cutover.lifecycle_ready(i,current):raise ValueError('Restore service health first')
        selected={x['service'] for x in current if not running_only or x['running'] and x['service'] not in denied_services(i)}
        if vendor_refs is None:
            vendor=matched_vendor_tags(vendor_selection(selected,group),i,json.loads((i/'release.json').read_text()))
        else:
            # Use exactly the checked immutable references. Only the explicit
            # owner-confirmed route may replace a locally built vendor image.
            specs=json.loads(cutover.out(cutover.ctl(i,'config','--format','json')))['services']
            allowed={k:v for g,images in VENDOR_IMAGES.items() if group is None or group==g for k,v in images.items() if k in selected}
            if not vendor_refs or not set(vendor_refs)<=set(allowed):raise ValueError('Invalid automatic vendor selection')
            if ('immich-server' in vendor_refs)!=('immich-machine-learning' in vendor_refs):raise ValueError('Immich images must update together')
            for name,ref in vendor_refs.items():
                if (specs.get(name,{}).get('build') and not allow_local_vendor) or not DIGEST.fullmatch(ref) or ref.split('@')[0]!=allowed[name].rsplit(':',1)[0]:
                    raise ValueError('Automatic update cannot replace a local build')
            vendor=vendor_refs
        p={'services':sorted(vendor),'all_services':sorted(names)}
        images={}
    else:
        m=manifest if manifest is not None else fetch_manifest()
        if m is None or m['tag']!=tag:raise ValueError('Release changed; check again')
        validate_manifest(m,tag);p=plan(i,m,group,running_only=running_only)
        if p['state']!='available':raise ValueError('No compatible newer release')
        images={k:m['images'][k] for k in p['services']}
    preflight(i,b)
    from backup_mount import mount_identity
    backup_identity=mount_identity(b)
    def check_disk():
        if mount_identity(b)!=backup_identity:raise ValueError('Backup disk changed or disconnected')
        backup_drive_client.check(b,backup_identity)
    write_job(anchor,'downloading',tag,services=p['services'])
    identities={}
    try:
        if upstream:
            resolved={}
            for name,vendor_tag in vendor.items():
                write_job(anchor,'downloading',tag,name)
                if vendor_refs is not None:ref,identity=vendor_tag,pull_image(vendor_tag)
                else:ref,identity=pull_vendor(vendor_tag)
                if not re.fullmatch('sha256:[a-f0-9]{64}',identity):raise ValueError('Invalid vendor image identity')
                cid=next(x['id'] for x in current if x['service']==name)
                if not re.fullmatch('[a-f0-9]{64}',cid):raise ValueError('Invalid container ID')
                old=subprocess.check_output(['docker','inspect','--format','{{.Image}}',cid],text=True,timeout=15).strip()
                resolved[name]=(ref,identity)
                if old!=identity:images[name]=ref;identities[name]=identity
                write_job(anchor,'downloading',tag,service_state=(name,'downloaded' if old!=identity else 'current'))
            if set(images)&{'immich-server','immich-machine-learning'}:
                for name in ('immich-server','immich-machine-learning'):images[name],identities[name]=resolved[name]
            if not images:
                write_job(anchor,'current',tag);return job(anchor)
        else:
            for name,ref in images.items():
                write_job(anchor,'downloading',tag,name)
                identities[name]=pull_image(ref)
                write_job(anchor,'downloading',tag,service_state=(name,'downloaded'))
        preflight(i,b);check_disk()
        # Hold an exact fresh snapshot, so no production writes occur between
        # the point-in-time backup and the new version taking over.
        sr=cutover.snapshot(i)
        if {x['service'] for x in sr}!=set(p['all_services']) or not cutover.lifecycle_ready(i,sr):raise ValueError('Service set changed while downloading')
        candidate='recovered-update-'+str(time.time_ns())[-16:]
        journal={'source':i.name,'candidate':candidate,'tag':tag,'source_rows':sr}
        cutover.write(anchor/PENDING,journal)
        cutover.write(i/'.app-update-intent.json',journal)
        write_job(anchor,'backing_up',tag)
        result=subprocess.run(['bash',str(ROOT/'scripts/backup.sh'),str(i),str(b),'--hold-for-update'],check=True,stdout=subprocess.PIPE,text=True,stderr=subprocess.DEVNULL)
        rows=[line.removeprefix('Backup: ').split(' (',1)[0] for line in result.stdout.splitlines() if line.startswith('Backup: ')]
        if len(rows)!=1:raise ValueError('Expected one fresh completed backup')
        archive=Path(rows[0])
        if archive.parent!=b or not re.fullmatch(re.escape('jobbi-'+i.name)+r'-\d{8}T\d{6}Z',archive.name):raise ValueError('Backup identity mismatch')
        check_disk();backup_drive_client.check(archive,backup_identity)
        files=verified_archives(archive)
        if 'all-images.tar.gz' not in files:raise ValueError('Exact backup missing')
        ae,ac,ar=metadata(files['instance.tar.gz'])
        if ae['INSTANCE_DIR']!=str(i) or contract(ar)!=contract(json.loads((i/'release.json').read_text())):raise ValueError('Backup release mismatch')
        write_job(anchor,'restoring',tag)
        target=i.parent/candidate
        cutover.run([sys.executable,str(ROOT/'scripts/restore.py'),str(archive),'--require-exact-images','--data-root',str(i.parent),'--name',candidate,'--base-port','19080'],3600)
        cutover.record_candidate(i,target,archive)
        write_job(anchor,'installing',tag)
        apply_images(target,images,identities,tag,upstream=upstream)
        check_disk();backup_drive_client.check(archive,backup_identity)
        write_job(anchor,'activating',tag)
        cutover.promote(anchor,i,candidate,b,True,update_rows=sr)
        (i/'.app-update-intent.json').unlink(missing_ok=True)
        clear_pending(anchor);write_job(anchor,'complete',tag)
        return job(anchor)
    except BaseException:
        # If the production cutover already started, its journal owns rollback.
        # Never blindly return to old data after new production writes.
        if pending(anchor):
            try:resume_original(anchor)
            except BaseException:write_job(anchor,'review',tag)
        else:write_job(anchor,'failed',tag)
        raise

def hold_for_backup(i,names):
    """Called only inside backup.sh while holding that instance's backup lock."""
    record=cutover.private_json(i/'.app-update-intent.json')
    rows=record['source_rows']
    if record['source']!=i.name or sorted(names)!=sorted(x['service'] for x in rows if x['running']):raise ValueError('Update service set changed')
    current=cutover.snapshot(i)
    if {x['id'] for x in current}!={x['id'] for x in rows} or not cutover.lifecycle_ready(i,current):raise ValueError('Update container identities changed')
    cutover.policies(i,rows,True)
if __name__=='__main__':
    if len(sys.argv)<4 or sys.argv[1]!='--hold-source':sys.exit('Internal backup hold only')
    hold_for_backup(Path(sys.argv[2]).resolve(),sys.argv[3:])

