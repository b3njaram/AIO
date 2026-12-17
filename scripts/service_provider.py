"""Owner-approved, isolated optional provider lifecycle using pinned overlay builders.

No automatic network publication, public fallback, or customer data deletion.
Incomplete builds retain their private journal and require explicit review.
"""
import importlib.util
import json
import os
import re
import subprocess
import copy
from pathlib import Path
from types import SimpleNamespace
from active_instance import env
from recovery_fs import read_record, atomic_record
from service_disabled import PROVIDERS, read as disabled, write as set_disabled
import service_retained as retained

ROOT=Path(__file__).resolve().parent
PENDING='.service-provider-pending.json'
ROLLBACK='deployment/service-provider-rollback.json'
MUSIC_KEYS=('SLSKD_URL','SLSKD_API_KEY','JOBBI_LOCAL_SOULSEEK',
            'JOBBI_LOCAL_INVIDIOUS','JOBBI_INVIDIOUS_PUBLIC_ORIGIN','INVIDIOUS_URL','INVIDIOUS_BACKUPS')
APP_ROWS={
    'soulseek':{'id':'soulseek','name':'Soulseek','en':'Messages, transfers and shared files',
                'es':'Mensajes, transferencias y archivos compartidos'},
    'invidious':{'id':'invidious','name':'Invidious','en':'Private video frontend',
                 'es':'Videos privados','port':18091,'probe':'http://invidious:3000/'},
}


def state(i):
    try:result=json.loads(read_record(i/PENDING,private=True))
    except FileNotFoundError:return None
    if (not isinstance(result,dict) or set(result) not in ({'group','phase'},{'group','phase','music'})
            or result['group'] not in PROVIDERS or result['phase'] not in ('prepared','review')):
        raise ValueError('Invalid provider transaction')
    if 'music' in result:
        music=result['music']
        if (not isinstance(music,dict) or set(music)!={'image','environment','overlay'}
                or not isinstance(music['image'],str) or not retained.ID.fullmatch(music['image'])
                or not isinstance(music['environment'],dict) or set(music['environment'])!=set(MUSIC_KEYS)
                or any(not isinstance(v,str) or len(v)>1024 or any(ord(c)<32 for c in v) for v in music['environment'].values())
                or not isinstance(music['overlay'],dict) or set(music['overlay']) not in ({'services'},{'services','volumes'})):
            raise ValueError('Invalid provider music recovery state')
    return result


def write(i,group,phase,music=None):
    if music is None:
        previous=state(i)
        if previous and previous['group']==group:music=previous.get('music')
    record={'group':group,'phase':phase}
    if music is not None:record['music']=music
    atomic_record(i/PENDING,json.dumps(record).encode(),0o600)


def music_runtime(row):
    ident=row['id']
    image=retained.image_id(ident)
    raw=json.loads(subprocess.check_output(
        ['docker','inspect','--format','{{json .Config.Env}}',ident],
        text=True,stderr=subprocess.DEVNULL,timeout=30))
    values=dict(x.split('=',1) for x in raw if '=' in x)
    return {'image':image,'environment':{key:values.get(key,'') for key in MUSIC_KEYS}}


def rollback_overlay(music):
    previous=copy.deepcopy(music['overlay'])
    definition=previous['services'].setdefault('jobbi-music',{})
    definition['image']='jobbi-provider-rollback:'+music['image'][7:]
    definition.setdefault('environment',{}).update({
        key:value.replace('$','$$') for key,value in music['environment'].items()})
    return previous


def retain_music_image(image):
    if not retained.ID.fullmatch(image):raise ValueError('Invalid original music image')
    tag='jobbi-provider-rollback:'+image[7:]
    subprocess.run(['docker','tag',image,tag],check=True,
                   stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30)
    if subprocess.check_output(['docker','image','inspect','--format','{{.Id}}',tag],text=True,timeout=30).strip()!=image:
        raise ValueError('Retained music image identity differs')


def verify_rollback_overlay(i):
    record=state(i)
    if not record or 'music' not in record or record['phase']!='review':
        raise ValueError('Provider rollback overlay has no matching transaction')
    actual=json.loads(read_record(i/ROLLBACK,private=True))
    if actual!=rollback_overlay(record['music']):
        raise ValueError('Provider rollback overlay differs from its private record')


def restore_music(i,group):
    """Restore the previous exact music image and provider environment.

    The failed provider's source, overlay and credentials are retained for resume.
    Ordinary ctl starts use the previous overlay until the owner resumes.
    """
    from service_lifecycle import rows,execute
    from service_configuration import test
    from pilot_options import wait_ready
    from private_origins import atomic_write
    record=state(i)
    if not record or record['group']!=group or 'music' not in record:return
    music=record['music']
    retain_music_image(music['image'])
    atomic_write(i/ROLLBACK,json.dumps(rollback_overlay(music)).encode(),0o600)
    current=rows(i)
    wanted={key:music[key] for key in ('image','environment')}
    if ('jobbi-music' not in current or not current['jobbi-music']['running'] or
            music_runtime(current['jobbi-music'])!=wanted):
        execute(i,'up','-d','--no-deps','--force-recreate','--no-build','--pull','never','jobbi-music',timeout=180)
    after=rows(i)
    if (not after.get('jobbi-music',{}).get('running') or
            music_runtime(after['jobbi-music'])!=wanted or
            any(name not in after or after[name]['id']!=row['id'] for name,row in current.items() if name!='jobbi-music') or
            not wait_ready(lambda:test(env(i),'music')['state']=='reachable')):
        raise ValueError('Previous Jobbi Music runtime could not be verified')


def stop_pending_provider(i,group):
    # A partial overlay might not parse. Stop only exact containers discovered
    # by the existing project/service snapshot, never arbitrary names or data.
    from service_lifecycle import rows
    before=rows(i)
    selected={k:before[k]['id'] for k in PROVIDERS[group]&before.keys() if before[k]['running']}
    if any(not re.fullmatch('[a-f0-9]{64}',ident) for ident in selected.values()):
        raise ValueError('Invalid provider container identity')
    if selected:subprocess.run(['docker','stop','--time','20',*sorted(selected.values())],
                               check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=180)
    after=rows(i)
    if any(k not in after or after[k]['id']!=ident or after[k]['running'] for k,ident in selected.items()):
        raise ValueError('Failed provider containers could not be stopped')


def eligible(i,e,cfg,existing=False,recovery_group=None):
    # Dedicated loopback appliance, original operator and approved music
    # profile. A previously approved exact Serve journal is also eligible.
    routed=(i/'.private-serve.json').is_file() and not (i/'.private-serve.json').is_symlink()
    if (os.geteuid()==0 or e.get('INSTANCE_DIR')!=str(i) or e.get('BIND_IP')!='127.0.0.1' or
            e.get('OWNER_UID')!=str(os.getuid()) or
            'music' not in e.get('COMPOSE_PROFILES','').split(',') or 'music' in disabled(i)):
        return False
    if not routed and (e.get('MUSIC_HTTPS')!='false' or any(a.get('url') for a in cfg['apps']) or cfg.get('prowlarr_url')):
        return False
    if routed:
        try:
            from service_routes import check
            if recovery_group is not None:check(i,e,cfg,provider_recovery_group=recovery_group)
            else:check(i,e,cfg)
        except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):
            return False
    if any((i/n).exists() or (i/n).is_symlink() for n in
           ('.pilot-lan-client.json','deployment/pilot-network.json',
            '.production-hold.json','.service-install-pending.json')):
        return False
    if any((i/n).exists() or (i/n).is_symlink() for n in
           ('deployment/recovery-images.json','.optional-recovery.json','.cutover-candidate.json')):
        # Changing builds or credentials invalidates an exact recovery
        # image set. Existing providers may be managed after local cutover.
        from service_lifecycle import active_local_recovery
        return existing and not routed and active_local_recovery(i)
    return True


def overlay(i,allow_pending=False):
    from optional_recovery import validate
    # The existing schema validator is the source of truth for generated
    # mount paths, independent credentials and pinned images.
    return validate(i,provider_pending=allow_pending) or {'services':{}}


def catalog(i,e,cfg):
    pending=state(i)
    try:
        services=overlay(i,allow_pending=True)['services']
        allowed=eligible(i,e,cfg) and pending is None
        existing_allowed=eligible(i,e,cfg,existing=True) and pending is None
    except (OSError,ValueError,KeyError,TypeError):
        services={};allowed=False;existing_allowed=False
    stopped=disabled(i);removed=retained.read(i)
    return [{'id':group,'provider':True,'provider_allowed':allowed,'provider_existing_allowed':existing_allowed,
             'installed':members<=services.keys(),'listed':members<=services.keys() and group not in stopped,
             'disabled':group in stopped,'uninstalled':group in removed,'account':'native','configurable':False,
             'dns_password_needed':False,'provider_pending':bool(pending and pending['group']==group)}
            for group,members in PROVIDERS.items()]


def probe(i,group):
    from service_lifecycle import checked_call
    if group=='soulseek':
        from pilot_media import SOULSEEK_LOGIN_PROBE
        try:
            checked_call(i,'exec','-T','jobbi-music','node','--input-type=module','-e',SOULSEEK_LOGIN_PROBE,timeout=15)
            return True
        except (OSError,subprocess.SubprocessError):return False
    import urllib.error
    from service_configuration import opener
    config=overlay(i,allow_pending=True)
    binding=config['services']['invidious']['ports'][0]
    if binding!='127.0.0.1:18091:3000':raise ValueError('Unexpected Invidious binding')
    try:
        with opener().open('http://127.0.0.1:18091/',timeout=5) as response:
            return 200<=response.status<300
    except urllib.error.HTTPError as exc:
        status=exc.code;exc.close()
        return 300<=status<400
    except OSError:return False


def ready(i,group):
    # A responding web endpoint is not sufficient: the provider database,
    # sidecars, and selected service must all have completed health checks.
    from service_lifecycle import rows
    members=PROVIDERS[group]
    current=rows(i)
    return members<=current.keys() and all(
        current[n]['running'] and current[n].get('health','none') in ('none','healthy')
        for n in members) and probe(i,group)


def validate_network_credentials(username,password):
    if not isinstance(username,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{2,39}',username):
        raise ValueError('Enter a valid Soulseek network username')
    if (not isinstance(password,str) or not 1<=len(password)<=128 or
            any(ord(char)<32 or ord(char)==127 for char in password)):
        raise ValueError('Enter a valid Soulseek network password')
    return {'username':username,'password':password}


def _power(i,group,start):
    from service_lifecycle import execute, rows
    before=rows(i);members=PROVIDERS[group]
    if not members<=before.keys():raise ValueError('Missing provider container')
    # Idempotent so a failure before the first transition can roll back.
    if any(before[name]['running']!=start for name in members):
        execute(i,'start' if start else 'stop',*sorted(members),timeout=180)
    after=rows(i)
    if any(name not in after or after[name]['id']!=before[name]['id'] or
           after[name]['running']!=start for name in members):
        raise ValueError('Provider state differs')


def publish_provider_route(i,e,group):
    from service_routes import check, transition
    from service_lifecycle import publish, record
    if not (i/'.private-serve.json').is_file():return
    cfg=record(i,'dashboard.json')
    check(i,e,cfg)
    if any(row.get('id')==group for row in cfg['apps']):
        # Crash after the route was committed but before clearing provider intent.
        from pilot_options import wait_ready
        if group in disabled(i) or not wait_ready(lambda:ready(i,group),attempts=60):raise ValueError('Provider route state differs')
        return
    set_disabled(i,disabled(i)|{group})
    _power(i,group,False)
    transition(i,e,cfg,group,True,[APP_ROWS[group]],
               lambda start:_power(i,group,start),lambda value:publish(i,value))


def rotate_soulseek(i,e,credentials):
    """Replace only network credentials; keep API/UI credentials and data."""
    from service_lifecycle import rows, execute
    from service_configuration import PENDING as CONFIG_PENDING
    from pilot_media import soulseek
    from pilot_options import wait_ready
    from private_origins import atomic_write
    from copy import deepcopy
    config=overlay(i)
    cred_path=i/'data/pilot-media/soulseek.json'
    media_path=i/'deployment/pilot-media.json'
    old_cred=read_record(cred_path,private=True)
    old_media=read_record(media_path,private=True)
    if json.loads(old_media)!=config:raise ValueError('Provider configuration changed')
    previous=json.loads(old_cred)
    new={**previous,**credentials}
    updated=deepcopy(config)
    updated['services']['slskd']=soulseek(i,int(e['OWNER_UID']),int(e['OWNER_GID']),new)['slskd']
    now=rows(i)
    if not now.get('slskd',{}).get('running'):raise ValueError('Enable Soulseek first')
    original_image=retained.image_id(now['slskd']['id'])
    old_reachable=probe(i,'soulseek')
    pending=i/CONFIG_PENDING
    if pending.exists() or pending.is_symlink():raise ValueError('Existing credential transaction')
    # Private recovery data; never return it to the browser.
    atomic_write(pending,json.dumps({'schema':1,'group':'soulseek',
        'credentials':previous,'media':config,'new_credentials':new,
        'image':original_image,'reachable':old_reachable,
        'containers':{name:row['id'] for name,row in now.items() if name!='slskd'}}).encode(),0o600)
    command=('up','-d','--no-deps','--force-recreate','--no-build','--pull','never','slskd')
    def apply(credential_bytes,media_bytes,require_auth):
        atomic_write(cred_path,credential_bytes,0o600)
        atomic_write(media_path,media_bytes,0o600)
        execute(i,'config','--quiet',timeout=120)
        execute(i,*command,timeout=180)
        after=rows(i)
        if (not after.get('slskd',{}).get('running') or
                retained.image_id(after['slskd']['id'])!=original_image or
                any(name not in after or after[name]['id']!=row['id'] for name,row in now.items() if name!='slskd')):
            raise ValueError('Unexpected provider container change')
        if require_auth and not wait_ready(lambda:probe(i,'soulseek')):
            raise ValueError('Soulseek network login not verified')
    try:
        apply(json.dumps(new).encode(),json.dumps(updated).encode(),True)
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):
        apply(old_cred,old_media,old_reachable)
        pending.unlink()
        raise
    pending.unlink()
    return {'state':'settings-saved','group':'soulseek'}


def recover_credentials(i,state):
    import copy
    from service_configuration import PENDING as CONFIG_PENDING
    from service_lifecycle import rows, execute
    from pilot_media import soulseek
    from pilot_options import wait_ready
    from private_origins import atomic_write
    required={'schema','group','credentials','media','new_credentials','image','reachable','containers'}
    if set(state)!=required or state['group']!='soulseek' or state['schema']!=1:
        raise ValueError('Invalid provider credential recovery record')
    e=env(i)
    previous,new,config=state['credentials'],state['new_credentials'],state['media']
    if (not isinstance(previous,dict) or not isinstance(new,dict) or
            set(previous)!=set(new) or set(previous)!={'username','password','api_key','ui_password'}
            or any(previous[k]!=new[k] for k in ('api_key','ui_password'))
            or not isinstance(state['reachable'],bool) or not isinstance(state['containers'],dict)
            or not isinstance(state['image'],str) or not retained.ID.fullmatch(state['image'])):
        raise ValueError('Invalid provider credential recovery settings')
    for credentials in (previous,new):
        validate_network_credentials(credentials['username'],credentials['password'])
    old_service=soulseek(i,int(e['OWNER_UID']),int(e['OWNER_GID']),previous)['slskd']
    if config['services'].get('slskd')!=old_service:
        raise ValueError('Provider recovery definition differs')
    updated=copy.deepcopy(config)
    updated['services']['slskd']=soulseek(i,int(e['OWNER_UID']),int(e['OWNER_GID']),new)['slskd']
    cp=i/'data/pilot-media/soulseek.json';mp=i/'deployment/pilot-media.json'
    if (json.loads(read_record(cp,private=True)) not in (previous,new) or
            json.loads(read_record(mp,private=True)) not in (config,updated)):
        raise ValueError('Provider files changed outside the credential transaction')
    current=rows(i)
    if ('soulseek' in disabled(i) or 'slskd' not in current or
            retained.image_id(current['slskd']['id'])!=state['image'] or
            {name:row['id'] for name,row in current.items() if name!='slskd'}!=state['containers']):
        raise ValueError('Provider recovery container identity differs')
    atomic_write(cp,json.dumps(previous).encode(),0o600)
    atomic_write(mp,json.dumps(config).encode(),0o600)
    execute(i,'config','--quiet',timeout=120)
    execute(i,'up','-d','--no-deps','--force-recreate','--no-build','--pull','never','slskd',timeout=180)
    after=rows(i)
    if (not after.get('slskd',{}).get('running') or
            retained.image_id(after['slskd']['id'])!=state['image'] or
            {name:row['id'] for name,row in after.items() if name!='slskd'}!=state['containers'] or
            state['reachable'] and not wait_ready(lambda:probe(i,'soulseek'))):
        raise ValueError('Previous provider state could not be verified')
    (i/CONFIG_PENDING).unlink()
    return {'state':'recovered','group':'soulseek'}


def install(i,e,group,network_credentials=None):
    from service_lifecycle import capacity, reserve, rows, execute
    from pilot_media import existing_media
    from customer_patches import VERSION
    from service_lifecycle import record
    release=record(i,'release.json')
    pin=release.get('source_pins',{}).get('navidrome','')
    source=i/'sources/navidrome'
    if (release.get('customer_patch_version')!=VERSION or not re.fullmatch('[a-f0-9]{40}',pin)
            or source.is_symlink() or not source.is_dir()
            or subprocess.check_output(['git','-C',str(source),'rev-parse','HEAD'],text=True,timeout=15).strip()!=pin):
        raise ValueError('Frozen music source and release patch required')
    capacity(i)
    reserve('127.0.0.1',18092 if group=='soulseek' else 18091)
    existing_media(i/'deployment/pilot-media.json',i/'data/pilot-media',group=='soulseek',group=='invidious')
    before=rows(i)
    if not before.get('jobbi-music',{}).get('running'):raise ValueError('Jobbi Music must be running')
    music={**music_runtime(before['jobbi-music']),'overlay':overlay(i)}
    retain_music_image(music['image'])
    routed=(i/'.private-serve.json').is_file()
    route_context=None;public_origin=None
    if routed:
        from service_routes import check, route_plan
        cfg=record(i,'dashboard.json')
        adapter,serve,_,_=check(i,e,cfg)
        proposed={**cfg,'apps':cfg['apps']+[APP_ROWS[group]]}
        target=route_plan(i,e,proposed,serve,adapter)
        route_context=(adapter,serve,target,cfg)
        if group=='invidious':public_origin=target['invidious']['url']
    manifest=i/'deployment/invidious-pilot.json'
    if group=='invidious' and (manifest.is_symlink() or not manifest.is_file()):raise ValueError('Frozen provider pin missing')
    spec=importlib.util.spec_from_file_location('managed_provider_builder',ROOT/'pilot-media.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    write(i,group,'prepared',music=music)
    try:
        module.apply_provider(i,e,SimpleNamespace(soulseek=group=='soulseek',
                             invidious_manifest=manifest if group=='invidious' else None),
                             public_origin,network_credentials)
        result=overlay(i,allow_pending=True)
        from pilot_options import wait_ready
        if not PROVIDERS[group]<=result['services'].keys() or not wait_ready(lambda:ready(i,group),attempts=60):
            raise ValueError('Provider connection not verified')
        after=rows(i)
        if any(n not in after or after[n]['id']!=r['id'] for n,r in before.items() if n!='jobbi-music'):
            raise ValueError('Unexpected existing container change')
        if route_context:publish_provider_route(i,e,group)
        (i/PENDING).unlink()
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):
        # Preserve every credential, source file and volume. No retry creates
        # a duplicate network account; an incomplete build is held for review.
        write(i,group,'review')
        set_disabled(i,disabled(i)|{group})
        try:stop_pending_provider(i,group)
        finally:restore_music(i,group)
        raise
    return {'state':'installed','group':group,'account_setup_required':False}


def resume(i,e,group):
    from service_lifecycle import execute, rows
    from pilot_options import wait_ready
    from provisioning_retry import run_network
    import sys
    p=state(i)
    if not p or p['group']!=group:raise ValueError('Select the pending provider transaction')
    try:config=overlay(i,allow_pending=True)
    except (OSError,ValueError,KeyError,TypeError):
        write(i,group,'review')
        set_disabled(i,disabled(i)|{group})
        try:stop_pending_provider(i,group)
        finally:restore_music(i,group)
        raise
    members=PROVIDERS[group]
    if not members<=config['services'].keys():
        write(i,group,'review')
        set_disabled(i,disabled(i)|{group})
        try:stop_pending_provider(i,group)
        finally:restore_music(i,group)
        raise ValueError('Partial provider preparation requires review; credentials retained')
    if (i/'.private-serve.json').is_file():
        from service_lifecycle import record
        cfg=record(i,'dashboard.json')
        if any(row.get('id')==group for row in cfg['apps']):
            # The route transition may have fully committed before a crash
            # prevented journal removal. Verify, never rebuild a live provider.
            if (i/ROLLBACK).exists() or (i/ROLLBACK).is_symlink():
                raise ValueError('Published provider has an unresolved rollback overlay')
            publish_provider_route(i,e,group)
            (i/PENDING).unlink()
            return {'state':'installed','group':group,'account_setup_required':False}
    ctl=['bash',str(ROOT/'ctl.sh'),str(i)]
    try:
        if (i/ROLLBACK).exists() or (i/ROLLBACK).is_symlink():
            verify_rollback_overlay(i)
            (i/ROLLBACK).unlink()
        execute(i,'config','--quiet',timeout=120)
        set_disabled(i,disabled(i)-{group})
        if group=='soulseek':
            run_network(ctl+['build','slskd','jobbi-music'],phase='Resume pinned Soulseek build')
            run_network(ctl+['up','-d','--no-build','slskd','jobbi-music'],phase='Resume approved provider')
        else:
            run_network(ctl+['pull','invidious-companion'],phase='Resume pinned companion pull')
            run_network(ctl+['build','invidious','invidious-db'],phase='Resume pinned Invidious build')
            app_env=config['services'].get('jobbi-music',{}).get('environment',{})
            targets=sorted(members)
            if app_env.get('JOBBI_LOCAL_INVIDIOUS')=='true':
                run_network(ctl+['build','jobbi-music'],phase='Resume pinned music adapter build')
                targets.append('jobbi-music')
            run_network(ctl+['up','-d','--no-build',*targets],phase='Resume approved provider')
        if not wait_ready(lambda:ready(i,group),attempts=60):raise ValueError('Provider connection not verified')
        publish_provider_route(i,e,group)
        (i/PENDING).unlink()
    except (OSError,ValueError,subprocess.SubprocessError):
        write(i,group,'review')
        set_disabled(i,disabled(i)|{group})
        try:stop_pending_provider(i,group)
        finally:restore_music(i,group)
        raise
    return {'state':'installed','group':group,'account_setup_required':False}


def pause(i,group):
    # Recover after a killed process as well as a caught exception. The
    # original music image and overlay must have been durably captured.
    transaction=state(i)
    if not transaction or transaction['group']!=group or 'music' not in transaction:
        raise ValueError('Previous provider state is unavailable; review locally')
    write(i,group,'review')
    set_disabled(i,disabled(i)|{group})
    try:stop_pending_provider(i,group)
    finally:restore_music(i,group)
    return {'state':'paused','group':group}


def handle(i,q):
    from service_lifecycle import record, rows, execute, dependency_check, definitions, uninstall, reinstall
    action=q.get('action')
    group=q.get('group')
    expected={'action','group','consent'}
    if action in ('install-service','resume-service-install'):
        expected.add('dns_password')
    if action in ('install-service','configure-soulseek') and group=='soulseek':
        expected.update(('network_username','network_password'))
    if set(q)!=expected:
        raise ValueError('Invalid provider request')
    if action in ('install-service','configure-soulseek') and group=='soulseek':
        network_credentials=validate_network_credentials(q['network_username'],q['network_password'])
    else:
        network_credentials=None
    if group not in PROVIDERS or q['consent'] is not True or action not in (
            'install-service','resume-service-install','pause-service-install','retire-service','restore-service','uninstall-service','reinstall-service','test-service-connection','validate-service-configuration','configure-soulseek','inspect-service-settings') or q.get('dns_password','')!='':
        raise ValueError('Explicit provider consent required')
    e=env(i);cfg=record(i,'dashboard.json')
    if action=='pause-service-install':
        if any(row.get('id')==group for row in cfg['apps']):
            raise ValueError('Provider route already published; resume to verify completion')
        if not eligible(i,e,cfg,recovery_group=group):
            raise ValueError('Provider rollback requires reviewed private appliance state')
        return pause(i,group)
    existing=action not in ('install-service','resume-service-install','configure-soulseek')
    if not eligible(i,e,cfg,existing=existing):raise ValueError('Provider requires isolated reviewed appliance state')
    if action=='resume-service-install':return resume(i,e,group)
    if state(i):raise ValueError('Resolve interrupted provider first')
    config=overlay(i);members=PROVIDERS[group]
    if action=='install-service':
        if members & config['services'].keys():raise ValueError('Existing provider state retained')
        return install(i,e,group,network_credentials)
    if not members<=config['services'].keys():raise ValueError('Provider is not installed')
    stopped=disabled(i)
    if action=='uninstall-service':return uninstall(i,group,cfg,members)
    if action=='reinstall-service':return reinstall(i,group,e,cfg,members)
    if group in retained.read(i):raise ValueError('Reinstall retained provider first')
    if action=='configure-soulseek':
        if group!='soulseek' or group in stopped:raise ValueError('Enable Soulseek first')
        return rotate_soulseek(i,e,network_credentials)
    if action=='test-service-connection':
        if group in stopped:raise ValueError('Enable provider before testing')
        return {'state':'reachable' if probe(i,group) else 'unreachable','group':group}
    if action=='inspect-service-settings':
        from service_configuration import inspect_settings
        return inspect_settings(i,group)
    if action=='validate-service-configuration':
        from service_configuration import validate
        return validate(i,e,group)
    if (i/'.private-serve.json').is_file():
        from service_routes import transition
        from service_lifecycle import publish
        show=action=='restore-service'
        app_rows=[row for row in cfg['apps'] if row.get('id')==group]
        if show and not app_rows:app_rows=[APP_ROWS[group]]
        if not show and not app_rows:raise ValueError('Provider is not listed in the launcher')
        return transition(i,e,cfg,group,show,app_rows,
                          lambda start:_power(i,group,start),
                          lambda value:publish(i,value))
    current=rows(i);show=action=='restore-service'
    if not members<=current.keys():raise ValueError('Missing provider container')
    dependency_check(definitions(i),members,current,show)
    set_disabled(i,stopped-{group} if show else stopped|{group})
    try:
        execute(i,'start' if show else 'stop',*sorted(members),timeout=180)
        after=rows(i)
        if any(after[n]['running']!=show or after[n]['id']!=current[n]['id'] for n in members):
            raise ValueError('Provider state differs')
        if show:
            from pilot_options import wait_ready
            if not wait_ready(lambda:ready(i,group),attempts=60):raise ValueError('Provider connection not verified')
    except (OSError,ValueError,subprocess.SubprocessError):
        if not show and group not in stopped and all(current[n]['running'] for n in members):
            try:
                set_disabled(i,stopped)
                execute(i,'start',*sorted(members),timeout=180)
                after=rows(i)
                if any(after[n]['id']!=current[n]['id'] or not after[n]['running'] for n in members):
                    raise ValueError('Provider rollback could not be verified')
            except (OSError,ValueError,KeyError,subprocess.SubprocessError):
                set_disabled(i,stopped|{group})
                execute(i,'stop',*sorted(members),timeout=180)
                raise
        else:
            set_disabled(i,stopped|{group})
            execute(i,'stop',*sorted(members),timeout=180)
        raise
    return {'state':'restored' if show else 'retired','group':group}


if __name__=='__main__':
    import sys
    try:
        if len(sys.argv)!=3 or sys.argv[1]!='--verify-rollback-overlay':
            raise ValueError('Unsupported provider command')
        verify_rollback_overlay(Path(sys.argv[2]))
    except (OSError,ValueError,KeyError,TypeError):
        sys.exit('Invalid provider rollback overlay; review locally')
