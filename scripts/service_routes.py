"""Scoped private HTTPS route changes for an already approved native tailnet.

Never enable Funnel or touch unrelated listeners. All ports are derived from
the existing host-bound Serve journal and the appliance's fixed port map.
A durable pending record blocks maintenance if process-level recovery fails.
"""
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


def check(i, e, cfg, a=None):
    a = a or adapter()
    before = read(i, JOURNAL)
    if set(before) != {'instance', 'host', 'routes'}:
        raise ValueError('Invalid private Serve journal')
    if any((i/n).exists() or (i/n).is_symlink() for n in (
            'deployment/pilot-network.json','.optional-recovery.json',
            '.pilot-lan-client.json',PENDING)):
        raise ValueError('Private routing needs prior lifecycle reconciliation')
    app_ids={row.get('id') for row in cfg.get('apps', [])}
    if app_ids & {'invidious','soulseek'}:
        from optional_recovery import validate
        from pilot_media import soulseek_ui_available
        media=validate(i,provider_pending=(i/'.service-provider-pending.json').exists())
        services=(media or {}).get('services',{})
        if 'invidious' in app_ids and not {'invidious','invidious-db','invidious-companion'}<=services.keys():
            raise ValueError('Invidious route requires its complete private provider')
        if 'soulseek' in app_ids and ('slskd' not in services or not soulseek_ui_available(i)):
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


def transition(i,e,cfg,group,show,app_rows,power,publish):
    """Apply an existing-group transition with rollback to prior working state."""
    a, before, manifest, baseline = check(i,e,cfg)
    proposed, plan = desired(i,e,cfg,group,show,app_rows,a,before)
    old=before['routes'];host=before['host']
    from service_lifecycle import ids
    from service_disabled import read as disabled, write as set_disabled
    prior=disabled(i)
    # Only a coherent disabled/active group can initiate a route transaction.
    if (group in prior)!=show:
        raise ValueError('Existing application state requires reconciliation')
    base_apps=[x for x in baseline['apps'] if x['id'] not in ids(group)]
    base_cfg={**baseline,'apps':base_apps+([{k:v for k,v in x.items() if k!='url'} for x in app_rows] if show else [])}
    # Save complete nonsecret rollback data before touching any route.
    write(i,PENDING,{'schema':1,'group':group,'before':before,'target':plan,
                     'dashboard':cfg,'baseline':baseline,'manifest':manifest})
    try:
        if not show:
            reconcile(a,host,old,plan)
        set_disabled(i,prior-{group} if show else prior|{group})
        power(show)
        if show:
            verify_backends(i,plan)
            if group=='passwords':verify_vault_admin_disabled(plan)
            if group=='files':
                import nextcloud_origin
                nextcloud_origin.verify(i,plan['files']['url'])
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
