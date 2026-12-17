"""Exact, stopped recovery of supported optional-service overlays."""
import argparse, json, os, re
from pathlib import Path
from urllib.parse import urlsplit
from pilot_media import soulseek, invidious, merge_services, local_transfer_source, local_fallback_source, public_origin
from private_origins import atomic_write

MEDIA='deployment/pilot-media.json'
DNS='deployment/pilot-network.json'
STATE='data/pilot-media'
def read(i,name,limit=65536):
    p=i/name
    if p.is_symlink() or not p.is_file() or p.stat().st_size>limit:raise ValueError('Invalid optional recovery metadata')
    return json.loads(p.read_text())
def present(i,name):
    return (i/name).exists() or (i/name).is_symlink()
def validate(i,source=None,provider_pending=False,native_pending=False):
    """Compare against generated schema; do not accept arbitrary Compose mounts."""
    source=Path(source or i)
    e=dict(x.split('=',1) for x in (i/'.env').read_text().splitlines() if '=' in x)
    if present(i,'.pilot-dns-native-pending') or present(i,'.owner-tmdb-pending') or present(i,'.service-route-pending.json') or present(i,'.service-config-pending.json'):raise ValueError('Incomplete provider or credential transaction')
    if present(i,'.service-install-pending.json'):
        if not native_pending:raise ValueError('Incomplete native application transaction')
        # Only the lifecycle's validated transaction may coexist with an
        # existing media overlay. Backup/restore callers never opt in.
        from service_lifecycle import pending
        if pending(i) is None:raise ValueError('Missing native application transaction')
    if not provider_pending and present(i,'.service-provider-pending.json'):raise ValueError('Incomplete optional provider transaction')
    if present(i,DNS) or present(i,'data/pilot-pihole'):
        raise ValueError('Legacy experimental DNS requires migration to native Pi-hole')
    if not present(i,MEDIA):
        if present(i,STATE):raise ValueError('Incomplete optional media setup')
        return None
    if not present(i,STATE) or (i/STATE).is_symlink() or 'music' not in e['COMPOSE_PROFILES'].split(','):raise ValueError('Incomplete media state')
    actual=read(i,MEDIA);services=actual['services'];expected={'services':{}}
    if not services or not ({'slskd','invidious'}&set(services)) or set(services)-{'slskd','jobbi-music','invidious','invidious-db','invidious-companion'}:raise ValueError('Unknown optional services')
    if 'slskd' in services:
        c=read(i,STATE+'/soulseek.json')
        if set(c)!={'username','password','api_key','ui_password'}:raise ValueError('Invalid provider credentials')
        for folder in ('slskd','shares','downloads','incomplete'):
            p=i/STATE/folder
            if not p.is_dir() or p.is_symlink():raise ValueError('Missing Soulseek state')
        if not (i/STATE/'soulseek-adapter.before').is_file():raise ValueError('Missing Soulseek adapter')
        merge_services(expected,soulseek(source,int(e['OWNER_UID']),int(e['OWNER_GID']),c))
    iv={'invidious','invidious-db','invidious-companion'}
    if iv&set(services):
        if not iv<=set(services):raise ValueError('Incomplete Invidious services')
        pins=read(i,'deployment/invidious-pilot.json')['images']
        cfg=json.loads(services['invidious']['environment']['INVIDIOUS_CONFIG'])
        secret={'db':cfg['db']['password'],'hmac':cfg['hmac_key'],'companion':cfg['invidious_companion_key']}
        upstream=i/STATE/'invidious-source'
        for path in ('docker/init-invidious-db.sh','config/sql'):
            if not (upstream/path).exists() or (upstream/path).is_symlink():raise ValueError('Missing Invidious initialization files')
        spec=invidious(source,pins,source/STATE/'invidious-source',secret)
        merge_services(expected,spec['services']);expected['volumes']=spec['volumes']
        music=services.get('jobbi-music',{}).get('environment',{})
        if music.get('JOBBI_LOCAL_INVIDIOUS')=='true':
            origin=public_origin(music['JOBBI_INVIDIOUS_PUBLIC_ORIGIN'])
            u=urlsplit(origin)
            new=json.loads(expected['services']['invidious']['environment']['INVIDIOUS_CONFIG'])
            new.update(domain=u.hostname,external_port=u.port,https_only=True)
            expected['services']['invidious']['environment']['INVIDIOUS_CONFIG']=json.dumps(new)
            merge_services(expected,{'jobbi-music':{'environment':{'JOBBI_LOCAL_INVIDIOUS':'true','JOBBI_INVIDIOUS_PUBLIC_ORIGIN':origin,'INVIDIOUS_URL':'disabled','INVIDIOUS_BACKUPS':''}}})
            if not (i/STATE/'invidious-adapter.before').is_file():raise ValueError('Missing Invidious adapter')
    for candidate in (actual,expected):
        if 'invidious' in candidate['services']:
            env=candidate['services']['invidious']['environment'];env['INVIDIOUS_CONFIG']=json.loads(env['INVIDIOUS_CONFIG'])
    if actual!=expected:raise ValueError('Optional overlay differs from supported generated configuration')
    if 'invidious' in services:
        env=services['invidious']['environment'];env['INVIDIOUS_CONFIG']=json.dumps(env['INVIDIOUS_CONFIG'])
    return actual
def relocate(i,source,base,config):
    """Translate only known mounts and host ports; keep all provider secrets."""
    if config is None:return
    services=config['services']
    if 'slskd' in services:
        services['slskd']['ports']=['127.0.0.1:'+str(base+13)+':5030']
        services['slskd']['volumes']=[v.replace(str(source)+'/',str(i)+'/',1) for v in services['slskd']['volumes']]
    if 'invidious' in services:
        iv=services['invidious'];iv['ports']=['127.0.0.1:'+str(base+12)+':3000']
        services['invidious-db']['volumes']=[v.replace(str(source)+'/',str(i)+'/',1) if v.startswith(str(source)+'/') else v for v in services['invidious-db']['volumes']]
        settings=json.loads(iv['environment']['INVIDIOUS_CONFIG'])
        for k in ('domain','external_port','https_only'):settings.pop(k,None)
        settings.update(domain='127.0.0.1',external_port=base+12,https_only=False)
        iv['environment']['INVIDIOUS_CONFIG']=json.dumps(settings)
        music=services.get('jobbi-music',{}).get('environment',{})
        if music.get('JOBBI_LOCAL_INVIDIOUS')=='true':
            music['JOBBI_INVIDIOUS_PUBLIC_ORIGIN']='http://127.0.0.1:'+str(base+12)
    atomic_write(i/MEDIA,json.dumps(config).encode(),0o600)
    atomic_write(i/'.optional-recovery.json',json.dumps({'schema':1,'source':str(source),'source_project':'jobbi-'+source.name,'base':base,'state':'stopped-awaiting-approval'}).encode(),0o600)
def adapters(i,root,config):
    if config is None:return
    s=config['services'];directory=i/'sources/navidrome/jobbi-music/server'
    if 'slskd' in s:
        p=directory/'index.js';before=(i/STATE/'soulseek-adapter.before').read_bytes()
        if p.read_bytes()!=before:raise ValueError('Soulseek source differs from archived adapter baseline')
        atomic_write(p,local_transfer_source(before.decode()).encode(),0o644)
        atomic_write(directory/'jobbi-local-transfers.mjs',(root/'scripts/pilot-soulseek-transfers.mjs').read_bytes(),0o644)
    if s.get('jobbi-music',{}).get('environment',{}).get('JOBBI_LOCAL_INVIDIOUS')=='true':
        p=directory/'invidious.js';before=(i/STATE/'invidious-adapter.before').read_bytes()
        if p.read_bytes()!=before:raise ValueError('Invidious source differs from archived adapter baseline')
        atomic_write(p,local_fallback_source(before.decode()).encode(),0o644)
def main():
    p=argparse.ArgumentParser();p.add_argument('instance',type=Path);a=p.parse_args()
    try:validate(a.instance.resolve())
    except (OSError,ValueError,KeyError,TypeError):p.exit(1,'Optional-service backup/restore qualification required: incomplete or unsupported provider configuration\n')
if __name__=='__main__':main()
