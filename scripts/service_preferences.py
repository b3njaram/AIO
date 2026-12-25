"""Owner-approved, finite preferences for frozen native application recipes.

Only the selected existing container can be recreated, using its exact local
image, retaining every mount. Credential-bearing files stay in a private
recovery journal; never return their contents through the owner API.
"""
import json
import re
import subprocess
import time

from active_instance import env
from recovery_fs import read_record
from private_origins import atomic_write
from service_disabled import read as disabled
from service_configuration import PENDING, _environment, opener, local_url, test
from service_routes import _env_lines
from service_lifecycle import definitions, rows, execute
from service_retained import ID, image_id, verify_storage

# service, instance dotenv key, native environment key, default, allowed values
PREFERENCES={
    'music':('navidrome','JOBBI_MUSIC_SCAN_SCHEDULE','ND_SCANNER_SCHEDULE','@every 5m',('@every 5m','15m','1h','6h','24h')),
    'photos':('immich-server','JOBBI_PHOTO_LOG_LEVEL','IMMICH_LOG_LEVEL','log',('log','warn','error')),
    'passwords':('vaultwarden','JOBBI_VAULT_DISABLE_ICONS','DISABLE_ICON_DOWNLOAD','false',('false','true')),
    'tasks':('vikunja','JOBBI_TASK_PAGE_LIMIT','VIKUNJA_SERVICE_MAXITEMSPERPAGE','50',('50','100','200')),
    'monitor':('uptime-kuma','JOBBI_MONITOR_LOG_FORMAT','UPTIME_KUMA_LOG_FORMAT','text',('text','json')),
}
CONTAINER=re.compile(r'[a-f0-9]{64}')
REFERENCE=re.compile(r'[A-Za-z0-9][A-Za-z0-9_./:@-]{0,255}')


def select(group,value=None):
    if not isinstance(group,str) or group not in PREFERENCES:
        raise ValueError('Unsupported application preference')
    result=PREFERENCES[group]
    if value is not None and (not isinstance(value,str) or value not in result[4]):
        raise ValueError('Unsupported preference value')
    return result


def patched(raw,key,value):
    values=_env_lines(raw)
    values[key]=value
    return ''.join(k+'='+v+'\n' for k,v in values.items())


def recipe(i,group):
    service,key,native,default,options=select(group)
    # Older frozen releases must not be silently modified or upgraded here.
    source=read_record(i/'deployment'/'compose.yaml',limit=1024*1024).decode()
    if source.count(native+': "${'+key+':-'+default+'}"')!=1:
        # Existing installations retain the reviewed older default and remain
        # configurable; only fresh installations use the faster fallback.
        if group=='music' and source.count(native+': "${'+key+':-1h}"')==1:
            default='1h'
        else:
            raise ValueError('Preference requires a compatible reviewed frozen release')
    return service,key,native,default,options


def supported(i,group):
    try:recipe(i,group)
    except (ValueError,OSError):return False
    return True


def assert_enabled(i,e,group):
    if group in disabled(i) or group not in e['COMPOSE_PROFILES'].split(',') or e['BIND_IP']!='127.0.0.1':
        raise ValueError('Enable a private application before configuration')


def local_image(reference):
    if not isinstance(reference,str) or not REFERENCE.fullmatch(reference):
        raise ValueError('Unknown application image reference')
    return subprocess.check_output(['docker','image','inspect','--format','{{.Id}}','--',reference],
                                   text=True,stderr=subprocess.DEVNULL,timeout=30).strip()


def container_details(i,service):
    row=rows(i).get(service)
    if not row or not CONTAINER.fullmatch(row['id']):
        raise ValueError('Existing application container required')
    verify_storage(i,row)
    item=json.loads(subprocess.check_output(['docker','inspect',row['id']],text=True,
                                            stderr=subprocess.DEVNULL,timeout=30))[0]
    reference=item['Config']['Image']
    # Never allow a retagged or missing image to be selected for a preference.
    identity=image_id(row['id'])
    if not ID.fullmatch(identity) or local_image(reference)!=identity:
        raise ValueError('Exact application image required')
    mounts=sorted([[m['Type'],m['Source'],m['Destination'],m['RW']] for m in item['Mounts']])
    # Vault native administrator configuration can override environment settings.
    # Fail closed rather than claiming the preference is effective in that case.
    if service=='vaultwarden':
        probe=subprocess.run(['docker','exec',row['id'],'sh','-c',
                              'test ! -e /data/config.json && test ! -L /data/config.json'],
                             stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=20)
        if probe.returncode:raise ValueError('Vault native configuration requires reviewed settings migration')
    return row,identity,mounts,item['Config']['Env']


def read(i,group):
    service,key,native,default,options=recipe(i,group)
    e=env(i);assert_enabled(i,e,group)
    value=e.get(key,default)
    if value not in options or _environment(definitions(i)[service]).get(native)!=value:
        raise ValueError('Application preference differs from frozen configuration')
    row,_,_,actual=container_details(i,service)
    if not row['running'] or native+'='+value not in actual:
        raise ValueError('Application preference differs from running configuration')
    return {'state':'settings','group':group,'settings':{'preference':value}}


def verify(i,e,group,identity,mounts,others,value):
    service,key,native,default,options=select(group)
    if _environment(definitions(i)[service]).get(native)!=value:
        raise ValueError('Frozen application preference did not resolve')
    for attempt in range(30):
        all_rows=rows(i)
        if set(all_rows)!={service,*others} or any(
                [all_rows[k]['id'],all_rows[k]['running']]!=v for k,v in others.items()):
            raise ValueError('Unrelated services changed during configuration')
        row,actual,actual_mounts,environment=container_details(i,service)
        if actual!=identity or actual_mounts!=mounts:
            raise ValueError('Application image or storage changed')
        if row['running'] and row['health'] in ('none','healthy') and native+'='+value in environment:
            if test(e,group)['state'] in ('reachable','login-required'):
                if group!='music':return
                # The music frontend is independent of the actual catalog.
                try:
                    with opener().open(local_url(e,'NAV_PORT','/app/'),timeout=5) as response:
                        if response.status==200:return
                except OSError:pass
        if attempt<29:time.sleep(2)
    raise ValueError('Application preference or readiness could not be verified: '+service)


def snapshot(i,e,group,value):
    service,key,native,default,options=recipe(i,group)
    previous=read(i,group)['settings']['preference']
    old=read_record(i/'.env',private=True).decode()
    if _env_lines(old).get(key,default)!=previous:raise ValueError('Preference changed')
    _,identity,mounts,_=container_details(i,service)
    others={k:[v['id'],v['running']] for k,v in rows(i).items() if k!=service}
    verify(i,e,group,identity,mounts,others,previous)
    state={'schema':1,'group':'app-preference','app':group,'old':old,'new':patched(old,key,value),
           'image':identity,'mounts':mounts,'others':others}
    from service_routes import check,ORIGINS
    if (i/ORIGINS).exists() or (i/ORIGINS).is_symlink():
        cfg=json.loads(read_record(i/'dashboard.json'))
        _,journal,manifest,_=check(i,e,cfg)
        if group not in journal['routes']:raise ValueError('Application private route unavailable')
        base=read_record(i/ORIGINS/'.env',private=True).decode()
        if _env_lines(base).get(key,default)!=previous:raise ValueError('Preference origin baseline differs')
        state.update(base=base,new_base=patched(base,key,value),manifest=manifest)
    return state


def apply(i,state,restore=False):
    from service_routes import adapter,read as route_read,write,digest,route_plan,serve_status,ORIGINS,JOURNAL
    fields={'schema','group','app','old','new','image','mounts','others'}
    routed={'base','new_base','manifest'}
    if set(state) not in (fields,fields|routed) or state['schema']!=1 or state['group']!='app-preference':
        raise ValueError('Invalid application preference recovery journal')
    group=state['app'];service,key,native,default,options=recipe(i,group)
    old,new=state['old'],state['new'];prior,updated=map(_env_lines,(old,new))
    value=updated[key];previous=prior.get(key,default)
    assert_enabled(i,prior,group)
    if (value not in options or previous not in options or patched(old,key,value)!=new
            or not ID.fullmatch(state['image']) or read_record(i/'.env',private=True).decode() not in (old,new)):
        raise ValueError('Unexpected application preference change')
    # Refuse independent container changes before touching the environment.
    current=rows(i)
    if set(current)!={service,*state['others']} or any(
            [current[k]['id'],current[k]['running']]!=v for k,v in state['others'].items()):
        raise ValueError('Unrelated service state changed')
    _,identity,mounts,_=container_details(i,service)
    if identity!=state['image'] or mounts!=state['mounts']:
        raise ValueError('Application image or storage changed')
    target=old if restore else new
    if routed<=state.keys():
        base,new_base,manifest=(state[k] for k in ('base','new_base','manifest'))
        final={**manifest,'.env':digest(new.encode())}
        if (_env_lines(base).get(key,default)!=previous or patched(base,key,value)!=new_base or
                set(manifest)!={'.env','dashboard.json'} or manifest['.env']!=digest(old.encode()) or
                manifest['dashboard.json']!=digest(read_record(i/'dashboard.json')) or
                read_record(i/ORIGINS/'.env',private=True).decode() not in (base,new_base) or
                route_read(i/ORIGINS,'manifest.json') not in (manifest,final)):
            raise ValueError('Application origin state changed outside the transaction')
        a=adapter();journal=route_read(i,JOURNAL)
        cfg=json.loads(read_record(i/'dashboard.json'));plan=route_plan(i,prior,cfg,journal,a)
        host=json.loads(a.output('tailscale','status','--json'))
        if (plan!=journal['routes'] or group not in plan or host.get('BackendState')!='Running' or
                a.hostname(host['Self']['DNSName'])!=journal['host']):
            raise ValueError('Application private route changed')
        a.verify_config(serve_status(),plan,journal['host'])
        atomic_write(i/'.env',target.encode(),0o600)
        atomic_write(i/ORIGINS/'.env',(base if restore else new_base).encode(),0o600)
        write(i/ORIGINS,'manifest.json',manifest if restore else final)
    else:
        if (i/ORIGINS).exists() or (i/ORIGINS).is_symlink():
            raise ValueError('Private origin appeared during configuration')
        atomic_write(i/'.env',target.encode(),0o600)
    expected=previous if restore else value
    definition=definitions(i)[service]
    if _environment(definition).get(native)!=expected:
        raise ValueError('Frozen recipe did not resolve the approved preference')
    # Check the actual Compose-selected local image before allowing recreation.
    if local_image(definition.get('image') or (prior['COMPOSE_PROJECT_NAME']+'-'+service))!=state['image']:
        raise ValueError('Frozen recipe selected a different image')
    execute(i,'up','-d','--no-deps','--force-recreate','--no-build','--pull','never',service,timeout=240)
    verify(i,prior,group,identity,mounts,state['others'],expected)


def configure(i,group,value):
    if value is None:raise ValueError('Select an application preference')
    select(group,value)
    pending=i/PENDING
    if pending.exists() or pending.is_symlink():raise ValueError('Existing configuration transaction')
    state=snapshot(i,env(i),group,value)
    if state['old']==state['new']:return {'state':'settings-saved','group':group}
    atomic_write(pending,json.dumps(state).encode(),0o600)
    try:apply(i,state)
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):
        apply(i,state,restore=True)
        pending.unlink()
        raise
    pending.unlink()
    return {'state':'settings-saved','group':group}


def recover(i,state):
    apply(i,state,restore=True)
    (i/PENDING).unlink()
    return {'state':'recovered','group':state['app']}
