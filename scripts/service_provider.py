"""Owner-approved, isolated optional provider lifecycle using pinned overlay builders.

No automatic network publication, public fallback, or customer data deletion.
Incomplete builds retain their private journal and require explicit review.
"""
import importlib.util
import json
import os
import re
import subprocess
from pathlib import Path
from types import SimpleNamespace
from active_instance import env
from recovery_fs import read_record, atomic_record
from service_disabled import PROVIDERS, read as disabled, write as set_disabled
import service_retained as retained

ROOT=Path(__file__).resolve().parent
PENDING='.service-provider-pending.json'


def state(i):
    try:result=json.loads(read_record(i/PENDING,private=True))
    except FileNotFoundError:return None
    if set(result)!={'group','phase'} or result['group'] not in PROVIDERS or result['phase'] not in ('prepared','review'):
        raise ValueError('Invalid provider transaction')
    return result


def write(i,group,phase):
    atomic_record(i/PENDING,json.dumps({'group':group,'phase':phase}).encode(),0o600)


def eligible(i,e,cfg):
    # Dedicated loopback appliance, original operator and approved music
    # profile. Explicitly refuse a live routed or restored provider transition.
    return (os.geteuid()!=0 and e.get('INSTANCE_DIR')==str(i) and e.get('BIND_IP')=='127.0.0.1' and e.get('OWNER_UID')==str(os.getuid()) and
            'music' in e['COMPOSE_PROFILES'].split(',') and 'music' not in disabled(i) and
            e.get('MUSIC_HTTPS')=='false' and not any(a.get('url') for a in cfg['apps']) and
            not cfg.get('prowlarr_url') and not any((i/n).exists() or (i/n).is_symlink() for n in
            ('.private-serve.json','.private-origins','.pilot-lan-client.json','deployment/recovery-images.json',
             'deployment/pilot-network.json','.optional-recovery.json','.production-hold.json','.service-install-pending.json')))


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
    except (OSError,ValueError,KeyError,TypeError):
        services={};allowed=False
    stopped=disabled(i);removed=retained.read(i)
    return [{'id':group,'provider':True,'provider_allowed':allowed,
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
    from pilot_options import http_ready
    config=overlay(i,allow_pending=True)
    binding=config['services']['invidious']['ports'][0]
    if binding!='127.0.0.1:18091:3000':raise ValueError('Unexpected Invidious binding')
    return http_ready(18091,'/')


def install(i,e,group):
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
    manifest=i/'deployment/invidious-pilot.json'
    if group=='invidious' and (manifest.is_symlink() or not manifest.is_file()):raise ValueError('Frozen provider pin missing')
    spec=importlib.util.spec_from_file_location('managed_provider_builder',ROOT/'pilot-media.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    write(i,group,'prepared')
    try:
        module.apply_provider(i,e,SimpleNamespace(soulseek=group=='soulseek',
                             invidious_manifest=manifest if group=='invidious' else None),None)
        result=overlay(i,allow_pending=True)
        if not PROVIDERS[group]<=result['services'].keys() or not probe(i,group):
            raise ValueError('Provider connection not verified')
        after=rows(i)
        if any(n not in after or after[n]['id']!=r['id'] for n,r in before.items() if n!='jobbi-music'):
            raise ValueError('Unexpected existing container change')
        (i/PENDING).unlink()
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):
        # Preserve every credential, source file and volume. No retry creates
        # a duplicate network account; an incomplete build is held for review.
        write(i,group,'review')
        set_disabled(i,disabled(i)|{group})
        try:
            existing=PROVIDERS[group]&rows(i).keys()
            if existing:execute(i,'stop','--timeout','20',*sorted(existing),timeout=180)
        except (OSError,ValueError,subprocess.SubprocessError):pass
        raise
    return {'state':'installed','group':group,'account_setup_required':False}


def resume(i,e,group):
    from service_lifecycle import execute, rows
    from pilot_options import wait_ready
    from provisioning_retry import run_network
    import sys
    p=state(i)
    if not p or p['group']!=group:raise ValueError('Select the pending provider transaction')
    config=overlay(i,allow_pending=True)
    members=PROVIDERS[group]
    if not members<=config['services'].keys():
        raise ValueError('Partial provider preparation requires review; credentials retained')
    ctl=['bash',str(ROOT/'ctl.sh'),str(i)]
    try:
        execute(i,'config','--quiet',timeout=120)
        set_disabled(i,disabled(i)-{group})
        if group=='soulseek':
            run_network(ctl+['build','slskd','jobbi-music'],phase='Resume pinned Soulseek build')
            run_network(ctl+['up','-d','--no-build','slskd','jobbi-music'],phase='Resume approved provider')
        else:
            run_network(ctl+['pull','invidious-companion'],phase='Resume pinned companion pull')
            run_network(ctl+['build','invidious','invidious-db'],phase='Resume pinned Invidious build')
            run_network(ctl+['up','-d','--no-build',*sorted(members)],phase='Resume approved provider')
        if not wait_ready(lambda:probe(i,group)):raise ValueError('Provider connection not verified')
        (i/PENDING).unlink()
    except (OSError,ValueError,subprocess.SubprocessError):
        write(i,group,'review')
        set_disabled(i,disabled(i)|{group})
        existing=members&rows(i).keys()
        if existing:execute(i,'stop','--timeout','20',*sorted(existing),timeout=180)
        raise
    return {'state':'installed','group':group,'account_setup_required':False}


def handle(i,q):
    from service_lifecycle import record, rows, execute, dependency_check, definitions, uninstall, reinstall
    if set(q)!={'action','group','consent'} and set(q)!={'action','group','consent','dns_password'}:
        raise ValueError('Invalid provider request')
    group=q['group'];action=q['action']
    if group not in PROVIDERS or q['consent'] is not True or action not in (
            'install-service','resume-service-install','retire-service','restore-service','uninstall-service','reinstall-service','test-service-connection') or q.get('dns_password','')!='':
        raise ValueError('Explicit provider consent required')
    e=env(i);cfg=record(i,'dashboard.json')
    if not eligible(i,e,cfg):raise ValueError('Provider requires isolated reviewed appliance state')
    if action=='resume-service-install':return resume(i,e,group)
    if state(i):raise ValueError('Resolve interrupted provider first')
    config=overlay(i);members=PROVIDERS[group]
    if action=='install-service':
        if members & config['services'].keys():raise ValueError('Existing provider state retained')
        return install(i,e,group)
    if not members<=config['services'].keys():raise ValueError('Provider is not installed')
    stopped=disabled(i)
    if action=='uninstall-service':return uninstall(i,group,cfg,members)
    if action=='reinstall-service':return reinstall(i,group,e,cfg,members)
    if group in retained.read(i):raise ValueError('Reinstall retained provider first')
    if action=='test-service-connection':
        if group in stopped:raise ValueError('Enable provider before testing')
        return {'state':'reachable' if probe(i,group) else 'unreachable','group':group}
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
            if not wait_ready(lambda:probe(i,group)):raise ValueError('Provider connection not verified')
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
