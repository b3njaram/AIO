"""Scoped private HTTPS route changes for an already approved native tailnet.

Never enable Funnel or touch unrelated listeners. All ports are derived from
the existing host-bound Serve journal and the appliance's fixed port map.
A durable pending record blocks maintenance if process-level recovery fails.
"""
from service_disabled import group_members
import hashlib
import json
import importlib.util
import subprocess
from pathlib import Path
from private_origins import atomic_write
from recovery_fs import read_record
from private_routes import serve_status, verify_backends, verify_vault_admin_disabled

ROOT = Path(__file__).resolve().parent
JOURNAL = '.private-serve.json'
PENDING = '.service-route-pending.json'
ORIGINS = '.private-origins'
ROUTED_NEW_GROUPS={'dns','photos','monitor','tasks','files','music','movies','passwords'}


def adapter():
    spec = importlib.util.spec_from_file_location('service_private_access', ROOT / 'private-access.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def read(i, name):
    return json.loads(read_record(i / name, private=True))


def write(i, name, value):
    atomic_write(i / name, (json.dumps(value, indent=2)+'\n').encode(), 0o600)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def _env_lines(raw):
    lines=raw.splitlines(keepends=True)
    result={}
    for line in lines:
        k,sep,v=line.rstrip('\n').partition('=')
        if not sep or k in result or '\r' in v:
            raise ValueError('Unsupported private environment format')
        result[k]=v
    return result


def _dns_profile_patch(raw,values):
    old=_env_lines(raw)
    keys={'COMPOSE_PROFILES','DNS_PASSWORD','DNS_LISTEN_PORT'}
    if not keys<=old.keys() or set(values)!=keys:
        raise ValueError('Frozen DNS profile fields unavailable')
    return ''.join(k+'='+values.get(k,v)+'\n' for k,v in old.items())


def _profile_patch(raw,values):
    old=_env_lines(raw)
    if not values.keys()<=old.keys() or not values.keys()<={'COMPOSE_PROFILES','DNS_PASSWORD','DNS_LISTEN_PORT','TASK_URL','TASK_REGISTRATION','MUSIC_HTTPS','MOVIE_HTTPS','VAULT_DOMAIN','VAULT_ADMIN_TOKEN','PROWLARR_API_KEY'}:
        raise ValueError('Frozen native profile fields unavailable')
    return ''.join(k+'='+values.get(k,v)+'\n' for k,v in old.items())


def profile_values(group,e,target):
    result={'COMPOSE_PROFILES':e['COMPOSE_PROFILES']}
    baseline=dict(result)
    if group=='dns':
        result.update(DNS_PASSWORD=e['DNS_PASSWORD'],DNS_LISTEN_PORT=e['DNS_LISTEN_PORT'])
        baseline.update(result)
    elif group=='tasks':
        result.update(TASK_URL=target['tasks']['url']+'/',TASK_REGISTRATION='false')
    return result,baseline


def staged_values(mode,group,e,target):
    if mode=='profile':
        return profile_values(group,e,target)
    if mode=='key' and group=='movies':
        import re
        key=e['PROWLARR_API_KEY']
        if not re.fullmatch('[A-Za-z0-9]{24,128}',key):
            raise ValueError('Invalid local Prowlarr key')
        return {'PROWLARR_API_KEY':key},{'PROWLARR_API_KEY':key}
    if mode=='origin':
        if group=='music':return {'MUSIC_HTTPS':'true'},{}
        if group=='movies':return {'MOVIE_HTTPS':'true'},{}
        if group=='passwords':return {'VAULT_DOMAIN':target['passwords']['url'],'VAULT_ADMIN_TOKEN':''},{}
    raise ValueError('Unsupported staged origin transaction')


def prepare_staged_env(i,e,cfg,state,mode='profile'):
    """Journal only the selected profile's fixed private-origin fields."""
    from active_instance import env
    from service_lifecycle import save,PENDING as INSTALL_PENDING,entries
    a,before,manifest,_=check(i,env(i),cfg)
    group=state['group']
    if group not in ROUTED_NEW_GROUPS or ids_present(group,before):
        raise ValueError('Unsupported or already published routed installation')
    if mode!='profile' and state['phase']!='onboarding':
        raise ValueError('Owner onboarding must precede origin preparation')
    _,target=desired(i,e,cfg,group,True,entries(group,e),a,before)
    old=read_record(i/'.env',private=True).decode()
    base=read_record(i/ORIGINS/'.env',private=True).decode()
    values,baseline_values=staged_values(mode,group,e,target)
    new=_profile_patch(old,values);new_base=_profile_patch(base,baseline_values)
    if new==old and new_base==base:return _env_lines(new)
    state['route_env']={'old':old,'new':new,'base':base,'new_base':new_base,'manifest':manifest,'mode':mode}
    save(i,INSTALL_PENDING,state)
    reconcile_dns_install_env(i,state)
    return _env_lines(new)


def ids_present(group,before):
    from service_lifecycle import ids
    return bool(ids(group)&before['routes'].keys())


def prepare_dns_install_env(i,e,cfg,state):
    return prepare_staged_env(i,e,cfg,state)


def reconcile_dns_install_env(i,state):
    from service_lifecycle import save,PENDING as INSTALL_PENDING
    journal=state.get('route_env')
    if journal is None:return
    group=state.get('group')
    fields={'old','new','base','new_base','manifest'}
    mode=journal.get('mode','profile')
    if (group not in ROUTED_NEW_GROUPS or state.get('routed') is not True or
            set(journal) not in (fields,fields|{'mode'}) or
            mode not in ('profile','key','origin') or
            mode!='profile' and state['phase']!='onboarding'):
        raise ValueError('Invalid routed native installation journal')
    old,new,base,new_base=(journal[k] for k in ('old','new','base','new_base'))
    if not all(isinstance(x,str) for x in (old,new,base,new_base)):
        raise ValueError('Invalid routed native environment bytes')
    environment=_env_lines(new)
    if (set(environment['COMPOSE_PROFILES'].split(','))!=set(state['profiles'])|{group}
            or group=='dns' and environment['DNS_LISTEN_PORT']!='1053'):
        raise ValueError('Routed native environment change differs from the selected profile')
    previous=journal['manifest']
    if (not isinstance(previous,dict) or set(previous)!={'.env','dashboard.json'}
            or previous['.env']!=digest(old.encode())
            or previous['dashboard.json']!=digest(read_record(i/'dashboard.json'))):
        raise ValueError('Routed native origin baseline differs')
    target={**previous,'.env':digest(new.encode())}
    if (read_record(i/'.env',private=True).decode() not in (old,new)
            or read_record(i/ORIGINS/'.env',private=True).decode() not in (base,new_base)
            or read(i/ORIGINS,'manifest.json') not in (previous,target)):
        raise ValueError('Routed native files changed outside the transaction')
    # Never resume origin writes on a different host or an altered Serve plan.
    a=adapter();before=read(i,JOURNAL)
    cfg=json.loads(read_record(i/'dashboard.json'))
    if group in ('tasks','passwords'):
        from service_lifecycle import entries
        _,new_plan=desired(i,environment,cfg,group,True,entries(group,environment),a,before)
    else:new_plan={}
    if ids_present(group,before):raise ValueError('Staged application already published')
    values,base_values=staged_values(mode,group,environment,new_plan)
    if mode=='key' and any(_env_lines(raw).get('PROWLARR_API_KEY') not in ('',values['PROWLARR_API_KEY']) for raw in (old,base)):
        raise ValueError('Existing Prowlarr key differs')
    if mode=='origin':
        from service_lifecycle import account_status
        if account_status(i).get(group) not in (('invited','verified') if group=='passwords' else ('verified',)):
            raise ValueError('Verify owner setup before private origin preparation')
    if new!=_profile_patch(old,values) or new_base!=_profile_patch(base,base_values):
        raise ValueError('Unexpected private profile or origin change')
    plan=route_plan(i,environment,cfg,before,a)
    if plan!=before['routes']:raise ValueError('Private route inventory changed')
    host=json.loads(a.output('tailscale','status','--json'))
    if host.get('BackendState')!='Running' or a.hostname(host['Self']['DNSName'])!=before['host']:
        raise ValueError('Private tailnet identity changed')
    a.verify_config(serve_status(),plan,before['host'])
    atomic_write(i/'.env',new.encode(),0o600)
    atomic_write(i/ORIGINS/'.env',new_base.encode(),0o600)
    write(i/ORIGINS,'manifest.json',target)
    state['route_env']=None
    save(i,INSTALL_PENDING,state)


def route_plan(i, e, cfg, before, a):
    host = a.hostname(before['host'])
    base = before['routes']['dashboard']['port']
    if type(base) is not int:
        raise ValueError('Invalid private HTTPS base')
    app_ids={row.get('id') for row in cfg.get('apps', [])}
    plan = a.routes(e, cfg, host, base,
                    invidious='invidious' in app_ids,
                    soulseek='soulseek' in app_ids,
                    owner='owner' in before['routes'])
    if before['instance'] != str(i):
        raise ValueError('Private Serve journal belongs to another instance')
    return plan


def check(i, e, cfg, a=None, provider_recovery_group=None):
    a = a or adapter()
    before = read(i, JOURNAL)
    if set(before) != {'instance', 'host', 'routes'}:
        raise ValueError('Invalid private Serve journal')
    if any((i/n).exists() or (i/n).is_symlink() for n in (
            'deployment/pilot-network.json','.optional-recovery.json',
            '.pilot-lan-client.json',PENDING)):
        raise ValueError('Private routing needs prior lifecycle reconciliation')
    app_ids={row.get('id') for row in cfg.get('apps', [])}
    if provider_recovery_group is not None:
        # During a crashed install, the new overlay can be only partly written.
        # Use its pre-mutation (validated at capture) private journal solely for
        # checking the old routes. Never approve an unpublished new listener.
        from service_provider import state
        transaction=state(i)
        if (not transaction or transaction['group']!=provider_recovery_group or
                provider_recovery_group in app_ids or 'music' not in transaction):
            raise ValueError('Provider rollback requires an unpublished pending transaction')
        media=transaction['music']['overlay']
    elif app_ids & {'invidious','soulseek'} or any((i/n).exists() or (i/n).is_symlink() for n in ('deployment/pilot-media.json','data/pilot-media')):
        from optional_recovery import validate
        media=validate(i,provider_pending=(i/'.service-provider-pending.json').exists(),native_pending=True)
    else:media=None
    services=(media or {}).get('services',{})
    if 'invidious' in app_ids and not {'invidious','invidious-db','invidious-companion'}<=services.keys():
        raise ValueError('Invidious route requires its complete private provider')
    if 'soulseek' in app_ids:
        slskd=services.get('slskd',{})
        settings=slskd.get('environment',{})
        if slskd.get('ports')!=['127.0.0.1:18092:5030'] or not settings.get('SLSKD_USERNAME') or not settings.get('SLSKD_PASSWORD'):
            raise ValueError('Soulseek route requires its verified private UI')
    expected = route_plan(i, e, cfg, before, a)
    if before['routes'] != expected:
        raise ValueError('Existing private routes differ from fixed native plan')
    for app in cfg['apps']:
        if app['id'] in expected and app.get('url') != expected[app['id']]['url'] + ('/admin/' if app['id']=='dns' else ''):
            raise ValueError('Launcher origin differs from approved private route')
    if expected.get('prowlarr') and cfg.get('prowlarr_url') != expected['prowlarr']['url']+'/':
        raise ValueError('Prowlarr origin differs')
    if expected.get('owner') and cfg.get('owner_url') != expected['owner']['url']+'/':
        raise ValueError('Owner origin differs')
    host_state=json.loads(a.output('tailscale','status','--json'))
    if host_state.get('BackendState')!='Running' or a.hostname(host_state['Self']['DNSName'])!=before['host']:
        raise ValueError('Customer tailnet host identity differs')
    a.verify_config(serve_status(), expected, before['host'])
    # The original private-origin rollback journal is part of the contract.
    manifest = read(i / ORIGINS, 'manifest.json')
    if set(manifest) != {'.env','dashboard.json'}:
        raise ValueError('Unsupported origin rollback manifest')
    for name in manifest:
        if digest(read_record(i/name)) != manifest[name]:
            raise ValueError('Origin journal differs from current files')
    baseline = read(i / ORIGINS, 'dashboard.json')
    return a, before, manifest, baseline


def desired(i, e, cfg, group, show, app_rows, a, before):
    from service_lifecycle import ids
    apps = [x for x in cfg['apps'] if x['id'] not in ids(group)]
    proposed = {**cfg, 'apps': apps + (app_rows if show else [])}
    if group == 'movies':
        proposed.pop('prowlarr_url', None)
    plan = route_plan(i,e,proposed,before,a)
    if show:
        for app in proposed['apps']:
            if app['id'] in ids(group):
                app['url'] = plan[app['id']]['url'] + ('/admin/' if app['id']=='dns' else '')
        if group == 'movies':
            proposed['prowlarr_url'] = plan['prowlarr']['url']+'/'
    # No unrelated route may change, even if the generated config is malformed.
    allowed = ids(group) | ({'prowlarr'} if group=='movies' else set())
    old = before['routes']
    if any(old.get(k)!=plan.get(k) for k in (old.keys()|plan.keys()) - allowed):
        raise ValueError('Unrelated private route would change')
    return proposed, plan


def reconcile(a, host, previous, target):
    union = {**previous, **target}
    if any(k in previous and k in target and previous[k]!=target[k] for k in union):
        raise ValueError('Unexpected route target change')
    def actual():
        status = serve_status()
        tcp = status.get('TCP') or {}
        current = {k:r for k,r in union.items() if str(r['port']) in tcp}
        # Existing dashboard and owner routes always remain, so no empty state.
        a.verify_config(status,current,host)
        if not (previous.keys() & target.keys()) <= current.keys():raise ValueError('Unrelated private route disappeared')
        return current
    for key, row in previous.items():
        if key not in target and key in actual():
            subprocess.run(['tailscale','serve','--https='+str(row['port']),'off'],check=True,
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=60)
            actual()
    for key,row in target.items():
        if key not in actual():
            subprocess.run(['tailscale','serve','--bg','--https='+str(row['port']),row['target']],check=True,
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=60)
            actual()
    if actual()!=target:
        raise ValueError('Private route transition not verified')


def require_onboarded(i,group):
    from account_progress import read as accounts
    from service_lifecycle import ids
    from service_disabled import PROVIDERS
    if group in PROVIDERS or group=='dns':return
    statuses=accounts(i)
    try:manual=json.loads(read_record(i/'onboarding.json'))
    except FileNotFoundError:manual={}
    if not isinstance(manual,dict):raise ValueError('Invalid onboarding record')
    for app in ids(group):
        if app=='passwords':
            if statuses.get(app) not in ('verified','invited'):
                raise ValueError('Vault owner invitation required before routing')
        elif statuses.get(app)!='verified' and app not in manual:
            raise ValueError('Complete local onboarding before restoring private route')


def verify_selected(i,e,group,plan):
    from service_disabled import PROVIDERS
    if group in PROVIDERS:
        from service_provider import ready
        from pilot_options import wait_ready
        if not wait_ready(lambda:ready(i,group),attempts=60):raise ValueError('Provider connection not verified')
    elif group=='dns':
        from service_configuration import verify_dns
        verify_dns(e,e['DNS_PASSWORD'])
    if group=='passwords':verify_vault_admin_disabled(plan)
    if group=='files':
        import nextcloud_origin
        nextcloud_origin.verify(i,plan['files']['url'])
    if group not in PROVIDERS and group!='dns':
        from service_configuration import test
        from pilot_options import wait_ready
        if not wait_ready(lambda:test(e,group)['state'] in ('reachable','login-required')):
            raise ValueError('Private application connection not verified')


def transition(i,e,cfg,group,show,app_rows,power,publish):
    """Apply an existing-group transition with rollback to prior working state."""
    a, before, manifest, baseline = check(i,e,cfg)
    proposed, plan = desired(i,e,cfg,group,show,app_rows,a,before)
    old=before['routes'];host=before['host']
    from service_lifecycle import ids
    from service_disabled import ALL_GROUPS, group_members
    from service_disabled import read as disabled, write as set_disabled
    from service_lifecycle import rows
    prior=disabled(i)
    # Only a coherent disabled/active group can initiate a route transaction.
    if (group in prior)!=show:
        raise ValueError('Existing application state requires reconciliation')
    if show:require_onboarded(i,group)
    members=group_members(i,group)
    current=rows(i)
    if not members<=current.keys():
        raise ValueError('Application containers are incomplete')
    identities={name:current[name]['id'] for name in members}
    base_apps=[x for x in baseline['apps'] if x['id'] not in ids(group)]
    base_cfg={**baseline,'apps':base_apps+([{k:v for k,v in x.items() if k!='url'} for x in app_rows] if show else [])}
    # Save complete nonsecret rollback data before touching any route.
    write(i,PENDING,{'schema':1,'group':group,'before':before,'target':plan,
                     'dashboard':cfg,'baseline':baseline,'manifest':manifest,
                     'disabled':sorted(prior),'containers':identities})
    try:
        if not show:
            reconcile(a,host,old,plan)
        set_disabled(i,prior-{group} if show else prior|{group})
        power(show)
        if show:
            verify_backends(i,plan)
            verify_selected(i,e,group,plan)
            reconcile(a,host,old,plan)
        publish(proposed)
        write(i,JOURNAL,{**before,'routes':plan})
        write(i/ORIGINS,'dashboard.json',base_cfg)
        write(i/ORIGINS,'manifest.json',{**manifest,'dashboard.json':digest(read_record(i/'dashboard.json'))})
        (i/PENDING).unlink()
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):
        # Remove new route(s) before undoing a failed enable. Restore prior
        # application state and old routes only after validating exact backends.
        if show:
            reconcile(a,host,plan,old)
        set_disabled(i,prior)
        power(not show)
        if not show:
            verify_backends(i,old)
            reconcile(a,host,plan,old)
        publish(cfg)
        write(i,JOURNAL,before)
        write(i/ORIGINS,'dashboard.json',baseline)
        write(i/ORIGINS,'manifest.json',{**manifest,'dashboard.json':digest(read_record(i/'dashboard.json'))})
        (i/PENDING).unlink()
        raise
    return {'state':'restored' if show else 'retired','group':group}


def recover_pending(i):
    """Reconcile a crashed route transition back to its journaled prior state."""
    from active_instance import env
    from service_disabled import ALL_GROUPS, read as disabled, write as set_disabled
    from service_lifecycle import definitions, dependency_check, execute, ids, publish, rows
    from service_provider import APP_ROWS
    pending=read(i,PENDING)
    old_fields={'schema','group','before','target','dashboard','baseline','manifest'}
    new_fields=old_fields|{'disabled','containers'}
    if (not isinstance(pending,dict) or set(pending) not in (old_fields,new_fields) or
            pending.get('schema')!=1 or pending.get('group') not in ALL_GROUPS):
        raise ValueError('Invalid private route recovery journal')
    group=pending['group'];before=pending['before'];target=pending['target']
    if (not isinstance(before,dict) or set(before)!={'instance','host','routes'} or
            before.get('instance')!=str(i) or not isinstance(before.get('routes'),dict) or
            not isinstance(target,dict) or not isinstance(pending['dashboard'],dict) or
            not isinstance(pending['baseline'],dict) or
            not isinstance(pending['manifest'],dict) or
            set(pending['manifest'])!={'.env','dashboard.json'}):
        raise ValueError('Invalid private route recovery journal')
    environment=env(i)
    cfg=pending['dashboard']
    if not isinstance(cfg.get('apps'),list):
        raise ValueError('Invalid private route recovery dashboard')
    show=group in target
    app_rows=[row for row in cfg['apps'] if row.get('id') in ids(group)]
    if show and not app_rows:
        app_rows=[APP_ROWS[group]] if group in APP_ROWS else __import__('service_lifecycle').entries(group,environment)
    a=adapter()
    proposed,expected=desired(i,environment,cfg,group,show,app_rows,a,before)
    if expected!=target:
        raise ValueError('Private route recovery target differs from the frozen plan')
    manifest=pending['manifest']
    if (not all(isinstance(value,str) and len(value)==64 and
                all(char in '0123456789abcdef' for char in value)
                for value in manifest.values()) or
            digest(read_record(i/'.env'))!=manifest['.env'] or
            digest((json.dumps(cfg,indent=2)+'\n').encode())!=manifest['dashboard.json']):
        raise ValueError('Private route recovery origin journal differs')
    current_cfg=json.loads(read_record(i/'dashboard.json'))
    if current_cfg not in (cfg,proposed):
        raise ValueError('Dashboard changed during the interrupted route transition')
    if read(i/ORIGINS,'dashboard.json') not in (pending['baseline'],{
            **pending['baseline'],
            'apps':[row for row in pending['baseline'].get('apps',[]) if row.get('id') not in ids(group)]
                  +([{k:v for k,v in x.items() if k!='url'} for x in app_rows] if show else [])}):
        raise ValueError('Private route recovery baseline differs')
    current_manifest=read(i/ORIGINS,'manifest.json')
    restored_manifest={**manifest,'dashboard.json':digest(read_record(i/'dashboard.json'))}
    if current_manifest not in (manifest,restored_manifest):
        raise ValueError('Private route recovery manifest differs')
    expected_journals=(before,{**before,'routes':target})
    if read(i,JOURNAL) not in expected_journals:
        raise ValueError('Private Serve journal changed during the interrupted transition')
    status=json.loads(a.output('tailscale','status','--json'))
    if (status.get('BackendState')!='Running' or
            a.hostname(status['Self']['DNSName'])!=before['host']):
        raise ValueError('Private tailnet host identity differs')
    prior_active=group in before['routes']
    current_disabled=disabled(i)
    if 'disabled' in pending:
        if (not isinstance(pending['disabled'],list) or
                not all(isinstance(item,str) and item in ALL_GROUPS for item in pending['disabled']) or
                len(set(pending['disabled']))!=len(pending['disabled'])):
            raise ValueError('Private route recovery disable journal differs')
        prior=set(pending['disabled'])
        if not prior<=ALL_GROUPS.keys() or (group in prior)==prior_active:
            raise ValueError('Private route recovery disable state differs')
    else:
        prior=current_disabled-{group} if prior_active else current_disabled|{group}
    target_disabled=prior-{group} if show else prior|{group}
    if current_disabled not in (prior,target_disabled):
        raise ValueError('Private route recovery disabled state differs')
    members=group_members(i,group)
    current=rows(i)
    recorded=pending.get('containers')
    if recorded is not None and (not isinstance(recorded,dict) or set(recorded)!=members or any(
            not isinstance(value,str) or len(value)!=64 or
            any(char not in '0123456789abcdef' for char in value)
            for value in recorded.values())):
        raise ValueError('Private route recovery container journal differs')
    if not members<=current.keys() or (recorded and any(
            current[name]['id']!=recorded[name] for name in members)):
        raise ValueError('Private route recovery container identity differs')
    definitions_now=definitions(i)
    dependency_check(definitions_now,members,current,prior_active)
    union={**before['routes'],**target}
    safe_routes=target if prior_active else before['routes']
    safe_dashboard=proposed if prior_active else cfg
    try:
        if prior_active:
            set_disabled(i,prior)
            if any(not current[name]['running'] for name in members):
                execute(i,'start',*sorted(members),timeout=180)
            after=rows(i)
            if any(after[name]['id']!=current[name]['id'] or not after[name]['running'] for name in members):
                raise ValueError('Private route recovery could not restore the running application')
            verify_backends(i,before['routes'])
            if group=='passwords':verify_vault_admin_disabled(before['routes'])
            if group=='files':
                import nextcloud_origin
                nextcloud_origin.verify(i,before['routes']['files']['url'])
            reconcile(a,before['host'],union,before['routes'])
        else:
            reconcile(a,before['host'],union,before['routes'])
            set_disabled(i,prior)
            if any(current[name]['running'] for name in members):
                execute(i,'stop','--timeout','20',*sorted(members),timeout=180)
            after=rows(i)
            if any(after[name]['id']!=current[name]['id'] or after[name]['running'] for name in members):
                raise ValueError('Private route recovery could not stop the retired application')
        if current_cfg!=cfg:
            publish(i,cfg)
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as error:
        try:
            reconcile(a,before['host'],union,safe_routes)
            set_disabled(i,prior|{group})
            stopped=rows(i)
            if not members<=stopped.keys():
                raise ValueError('Provider containers disappeared during route recovery')
            if any(stopped[name]['running'] for name in members):
                execute(i,'stop','--timeout','20',*sorted(members),timeout=180)
            stopped=rows(i)
            if any(stopped[name]['id']!=current[name]['id'] or stopped[name]['running'] for name in members):
                raise ValueError('Application could not be held disabled after route recovery failure')
            if safe_dashboard!=current_cfg:
                publish(i,safe_dashboard)
            write(i,JOURNAL,{**before,'routes':safe_routes})
        except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):
            raise ValueError('Private route recovery failed; pending state is retained for local review') from error
        raise
    write(i,JOURNAL,before)
    write(i/ORIGINS,'dashboard.json',pending['baseline'])
    write(i/ORIGINS,'manifest.json',manifest)
    (i/PENDING).unlink()
    return {'state':'recovered','group':group}

