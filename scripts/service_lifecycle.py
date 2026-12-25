"""Owner-only lifecycle for frozen, local native application profiles.

Retirement retains containers; uninstall removes only stopped containers and
records exact retained image identities. Never delete customer data.
"""
import ast
import importlib.util
import json
import re
import shutil
import socket
import subprocess
import tempfile
import sys
import time
import urllib.request
from pathlib import Path

from account_progress import read as account_status
from active_instance import env
from install import APPS, reserve
from customer_patches import VERSION
from private_origins import atomic_write
from recovery_fs import read_record

ROOT = Path(__file__).resolve().parents[1]
PENDING = '.service-install-pending.json'
from service_disabled import group_members
from service_disabled import GROUPS, PROVIDERS, read as disabled, write as set_disabled
import service_retained as retained
SOURCE = {'music': 'navidrome', 'movies': 'movies'}
PHASES = ('prepared', 'created', 'initialized', 'started','onboarding')
MIN_DATA_FREE = 1024**3
MIN_DOCKER_FREE = 2 * 1024**3


def record(i, name):
    return json.loads(read_record(i / name, private=name != 'dashboard.json'))


def pending(i):
    try:
        state = record(i, PENDING)
    except FileNotFoundError:
        return None
    fields={'group','phase','profiles','existing','pin'}
    if (not isinstance(state, dict) or set(state) not in (fields,fields|{'routed','route_env'}) or
            state['group'] not in GROUPS or state['phase'] not in PHASES):
        raise ValueError('Invalid service transaction; review locally')
    from service_routes import ROUTED_NEW_GROUPS
    if 'routed' in state and (state['routed'] is not True or state['group'] not in ROUTED_NEW_GROUPS or
            state['route_env'] is not None and not isinstance(state['route_env'],dict)):
        raise ValueError('Invalid routed installation transaction')
    if state['phase']=='onboarding' and not state.get('routed'):
        raise ValueError('Invalid private onboarding transaction')
    if (not isinstance(state['profiles'], list) or
            not set(state['profiles']) <= GROUPS.keys() or state['group'] in state['profiles'] or
            not isinstance(state['existing'], dict) or
            not all(isinstance(k, str) and isinstance(v, str) and
                    re.fullmatch('[a-f0-9]{64}', v) for k, v in state['existing'].items()) or
            (state['group'] in SOURCE and not re.fullmatch('[a-f0-9]{40}', state['pin'] or '')) or
            (state['group'] not in SOURCE and state['pin'] is not None)):
        raise ValueError('Invalid service transaction; review locally')
    return state


def save(i, name, obj, mode=0o600):
    atomic_write(i / name, (json.dumps(obj, indent=2) + '\n').encode(), mode)


def profiles(e):
    result = set(filter(None, e['COMPOSE_PROFILES'].split(',')))
    if not result <= GROUPS.keys():
        raise ValueError('Unsupported frozen service profiles')
    return result


def ids(group):
    if group == 'music':
        return {group, 'navidrome'}
    if group in PROVIDERS:
        return {group}
    return {group}


def entries(group, e):
    result = []
    for app in sorted(ids(group)):
        name, en, es, port, probe = APPS[app]
        row = {'id': app, 'name': name, 'en': en, 'es': es,
               'port': int(e[port]), 'probe': probe}
        if app == 'dns':
            row['path'] = '/admin/'
        if app == 'passwords':
            row.update(note='Configure HTTPS and invite owner before use.',
                       noteEs='Configura HTTPS e invita al propietario antes de usar.')
        result.append(row)
    return result


def valid_media(i):
    # Existing optional media must be generated, not arbitrary Compose.
    # Permit the native lifecycle journal only within this operation;
    # ordinary backup/recovery remains fail-closed.
    from optional_recovery import validate
    try:
        if any((i/n).exists() or (i/n).is_symlink() for n in
               ('deployment/pilot-media.json','data/pilot-media')):
            validate(i,native_pending=True)
        return True
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):
        return False


def active_local_recovery(i):
    try:
        return (record(i,'.cutover-candidate.json').get('state')=='active' and
                record(i,'.optional-recovery.json').get('state')=='production-active' and
                (i/'deployment/recovery-images.json').is_file() and
                not (i/'deployment/recovery-images.json').is_symlink())
    except (OSError,ValueError,KeyError,TypeError):
        return False


def blocked(i, e, cfg, release):
    if e['BIND_IP'] != '127.0.0.1':
        return 'private-binding'
    if (any((i / name).exists() or (i / name).is_symlink() for name in
            ('.private-origins', '.private-serve.json', '.pilot-lan-client.json',
             '.nextcloud-origin.json', 'deployment/recovery-images.json',
             'deployment/pilot-network.json',
             '.optional-recovery.json', '.cutover-candidate.json')) or
            any(a.get('url') for a in cfg['apps']) or cfg.get('prowlarr_url')):
        return 'reviewed-network-or-recovery-required'
    if not valid_media(i):return 'reviewed-network-or-recovery-required'
    if (set(release) != {'aio_commit', 'customer_patch_version', 'source_pins'} or
            release['customer_patch_version'] != VERSION or
            not re.fullmatch('[a-f0-9]{40}', release['aio_commit'])):
        return 'reviewed-release-required'
    if e.get('MUSIC_HTTPS') != 'false' or e.get('MOVIE_HTTPS') != 'false':
        return 'reviewed-network-or-recovery-required'
    return None


def existing_native_allowed(i,e,cfg):
    if e.get('BIND_IP')!='127.0.0.1' or any(a.get('url') for a in cfg['apps']) or cfg.get('prowlarr_url'):
        return False
    if any((i/n).exists() or (i/n).is_symlink() for n in (
        '.private-origins','.private-serve.json','.pilot-lan-client.json','.nextcloud-origin.json',
        'deployment/pilot-network.json','.production-hold.json')):
        return False
    optional=i/'.optional-recovery.json'
    if (optional.exists() or optional.is_symlink()) and not active_local_recovery(i):return False
    if not valid_media(i):return False
    marker=i/'.cutover-candidate.json'
    if marker.exists() or marker.is_symlink():
        if record(i,'.cutover-candidate.json').get('state')!='active':
            return False
    return e.get('MUSIC_HTTPS')=='false' and e.get('MOVIE_HTTPS')=='false'


def existing_routed_allowed(i,e,cfg):
    # Only the instance's already approved, exact Tailscale route journal.
    if e.get('BIND_IP')!='127.0.0.1' or not (i/'.private-serve.json').is_file():return False
    try:
        from service_routes import check
        check(i,e,cfg)
        return True
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):return False


def routed_install_allowed(i,e,cfg,release,group):
    from service_routes import ROUTED_NEW_GROUPS
    if group not in ROUTED_NEW_GROUPS or set(release)!={'aio_commit','customer_patch_version','source_pins'} or release.get('customer_patch_version')!=VERSION or not re.fullmatch('[a-f0-9]{40}',release.get('aio_commit','')):
        return False
    if any((i/n).exists() or (i/n).is_symlink() for n in (
            'deployment/recovery-images.json',
            '.optional-recovery.json','.cutover-candidate.json','.production-hold.json')):
        return False
    return existing_routed_allowed(i,e,cfg)


def context(i):
    e = env(i)
    cfg = record(i, 'dashboard.json')
    release = record(i, 'release.json')
    return e, cfg, release, blocked(i, e, cfg, release)


def progress(i):
    # Only non-secret journal fields are returned; safe during an active lock.
    state = pending(i)
    if not state:
        from service_provider import state as provider_state
        state=provider_state(i)
    return {'group': state['group'], 'phase': state['phase']} if state else {'group': None, 'phase': None}


def catalog(i):
    e, cfg, release, reason = context(i)
    state = pending(i)
    installed = profiles(e)
    shown = {a['id'] for a in cfg['apps']}
    accounts = account_status(i)
    stopped = disabled(i)
    removed = retained.read(i)
    route_marker=i/'.service-route-pending.json'
    route_pending=route_marker.exists() or route_marker.is_symlink()
    config_marker=i/'.service-config-pending.json'
    config_pending=config_marker.exists() or config_marker.is_symlink()
    from service_provider import catalog as provider_catalog, state as provider_state
    providers=provider_catalog(i,e,cfg)
    provider_pending=provider_state(i)
    from service_routes import ROUTED_NEW_GROUPS
    routed_native=routed_install_allowed(i,e,cfg,release,'dns')
    from service_preferences import supported as preference_supported
    return {'blocked': reason, 'existing_allowed': existing_native_allowed(i,e,cfg) or existing_routed_allowed(i,e,cfg), 'pending': state['group'] if state else None,
            'phase': state['phase'] if state else provider_pending['phase'] if provider_pending else None,
            'provider_pending':provider_pending['group'] if provider_pending else None,'route_pending':route_pending,'config_pending':config_pending,
            'services': [{'id': k, 'installed': k in installed,
                          'listed': bool(ids(k) & shown), 'disabled': k in stopped, 'uninstalled': k in removed,
                          'account': accounts.get(k, 'pending') if k != 'dns' else 'native',
                          'configurable': k != 'dns',
                          'preference_supported': preference_supported(i,k),
                          'routed_install_allowed': k in ROUTED_NEW_GROUPS and (routed_native or bool(state and state.get('routed') and state['group']==k)),
                          'dns_password_needed': k == 'dns' and k not in installed}
                         for k in GROUPS]+providers}


def checked_call(i, *args, timeout=120):
    return subprocess.check_output(
        ['bash', str(ROOT / 'scripts/ctl.sh'), str(i), *args],
        text=True, stderr=subprocess.DEVNULL, timeout=timeout)


def execute(i, *args, timeout=3600):
    subprocess.run(['bash', str(ROOT / 'scripts/ctl.sh'), str(i), *args],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   check=True, timeout=timeout)


def definitions(i, group=None):
    args = tuple(v for name in sorted(profiles(env(i)) | {group})
                 for v in ('--profile', name)) if group else ()
    return json.loads(checked_call(i, *args, 'config', '--format', 'json'))['services']


def rows(i):
    from production_cutover import snapshot
    return {row['service']: row for row in snapshot(i)}


def verify_others(i, state):
    current = rows(i)
    for name, ident in state['existing'].items():
        if name not in current or current[name]['id'] != ident:
            raise ValueError('Existing container identity changed; review locally')
    if not set(current) <= set(state['existing']) | group_members(i,state['group']):
        raise ValueError('Unexpected container appeared; review locally')
    return current


def exact_pin(release, group):
    repo = SOURCE.get(group)
    if not repo:
        return None
    # Read the actual original installer literal, never execute historical code.
    original = subprocess.check_output(
        ['git', '-C', str(ROOT), 'show', release['aio_commit'] + ':scripts/install.py'],
        text=True, stderr=subprocess.DEVNULL, timeout=20)
    for node in ast.parse(original).body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == 'PINS' for t in node.targets):
            pin = ast.literal_eval(node.value)[repo]
            if isinstance(pin, str) and re.fullmatch('[a-f0-9]{40}', pin):
                return pin
    raise ValueError('Original source pin unavailable')


def capacity(i):
    # Minimum transaction headroom, not a hardware sizing recommendation.
    # Fail closed if the local Docker storage is not measurable.
    docker_root = subprocess.check_output(
        ['docker', 'info', '--format', '{{.DockerRootDir}}'],
        text=True, stderr=subprocess.DEVNULL, timeout=20).strip()
    root = Path(docker_root)
    if not root.is_absolute() or not root.is_dir():
        raise ValueError('Local Docker storage unavailable')
    if shutil.disk_usage(i).free < MIN_DATA_FREE:
        raise ValueError('Insufficient application storage')
    if shutil.disk_usage(root).free < MIN_DOCKER_FREE:
        raise ValueError('Insufficient Docker storage')


def dependency_check(defs, members, current, start):
    for name, definition in defs.items():
        dependencies = set(definition.get('depends_on', {}))
        if start and name in members and any(
                not current.get(dep, {}).get('running') for dep in dependencies - members):
            raise ValueError('A required external service is stopped')
        if not start and name not in members and dependencies & members and current.get(name, {}).get('running'):
            raise ValueError('Another running service depends on this application')


def preflight(i, group, e, cfg, release):
    installed = profiles(e)
    if group in installed or ids(group) & {a['id'] for a in cfg['apps']}:
        raise ValueError('Application already installed')
    if ids(group)&account_status(i).keys():
        raise ValueError('Existing owner-account record retained; review locally')
    current = rows(i)
    existing = definitions(i)
    proposed = definitions(i, group)
    members = group_members(i,group)
    if set(current) != set(existing) - retained.rows(i).keys() or set(proposed) - set(existing) != members:
        raise ValueError('Frozen service inventory differs; review locally')
    if any(set(proposed[n].get('depends_on', {})) - members for n in members):
        raise ValueError('New service depends on another application')
    if not current['dashboard']['running']:
        raise ValueError('Existing dashboard must be running')
    if group in SOURCE and ((i / 'sources' / SOURCE[group]).exists() or (i / 'sources' / SOURCE[group]).is_symlink()):
        raise ValueError('Existing source retained; review locally')
    capacity(i)
    # The original installer reserves these exact local application ports.
    for app in ids(group):
        reserve('127.0.0.1', int(e[APPS[app][3]]))
    if group == 'movies':
        reserve('127.0.0.1', int(e['PROWLARR_PORT']))
    if group == 'dns':
        reserve('127.0.0.1', 1053)
        reserve('127.0.0.1', 1053, socket.SOCK_DGRAM)
    # Refuse reusing pre-existing named volumes or bind data on a new install.
    volumes = set(subprocess.check_output(
        ['docker', 'volume', 'ls', '-q'],
        text=True, timeout=30).splitlines())
    for name in members:
        for mount in proposed[name].get('volumes', []):
            if mount.get('type') == 'volume':
                if e['COMPOSE_PROJECT_NAME'] + '_' + mount['source'] in volumes:
                    raise ValueError('Existing application volume retained; review locally')
            elif mount.get('type') == 'bind':
                path = Path(mount['source'])
                if path.is_relative_to(i / 'data') and path != i / 'data':
                    if path.is_symlink() or (path.exists() and
                            (not path.is_dir() or any(path.iterdir()))):
                        raise ValueError('Existing application data retained; review locally')
    return {'group': group, 'phase': 'prepared', 'profiles': sorted(installed),
            'existing': {k: v['id'] for k, v in current.items()}, 'pin': exact_pin(release, group)}


def prepare_source(i, group, pin):
    if group not in SOURCE:
        return
    repo = SOURCE[group]
    dest = i / 'sources' / repo
    if dest.is_symlink():
        raise ValueError('Source symlink requires review')
    if dest.exists():
        # Only a fully prepared directory is ever renamed into this location.
        head = subprocess.check_output(
            ['git', '-C', str(dest), 'rev-parse', 'HEAD'], text=True, timeout=15).strip()
        if dest.is_symlink() or head != pin:
            raise ValueError('Source revision differs; review locally')
        return
    with tempfile.TemporaryDirectory(prefix='.service-source-', dir=i / 'sources') as path:
        staging = Path(path)
        (staging / 'sources').mkdir(mode=0o755)
        target = staging / 'sources' / repo
        subprocess.run(['git', 'init', str(target)], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30, umask=0o022)
        subprocess.run(['git', '-C', str(target), 'remote', 'add', 'origin',
                        'https://github.com/b3njaram/' + ('jobbi-music' if repo=='navidrome' else repo) + '.git'],
                       check=True, timeout=30, umask=0o022)
        from update_credentials import read_token,git_args
        git=git_args() if read_token() else ['git']
        subprocess.run([*git, '-C', str(target), 'fetch', '--depth=1', 'origin', pin],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=600, umask=0o022, env={**os.environ,'GIT_TERMINAL_PROMPT':'0'})
        subprocess.run(['git', '-C', str(target), 'checkout', '--detach', pin],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=60, umask=0o022)
        subprocess.run([sys.executable, '-c',
                        'import sys; from pathlib import Path; from customer_patches import apply; apply(Path(sys.argv[1]), sys.argv[2])',
                        str(staging), repo], cwd=ROOT / 'scripts', check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=120, umask=0o022)
        if dest.exists() or dest.is_symlink():
            raise ValueError('Source appeared during preparation')
        target.rename(dest)


def launcher_ready(i, cfg):
    port = int(env(i)['DASH_PORT'])
    expected = [a['id'] for a in cfg['apps']]
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for _ in range(20):
        try:
            with opener.open('http://127.0.0.1:' + str(port) + '/api/config', timeout=3) as response:
                actual = json.loads(response.read(131073))
                if [a['id'] for a in actual['apps']] == expected:
                    return
        except (OSError, ValueError, KeyError, TypeError):
            pass
        time.sleep(2)
    raise ValueError('Launcher did not publish the expected service catalog')


def publish(i, cfg):
    previous = record(i, 'dashboard.json')
    before = rows(i)['dashboard']['id']
    if previous != cfg:
        save(i, 'dashboard.json', cfg, 0o644)
    try:
        # Restart the same launcher container, remounting the atomic config
        # file. Do not substitute a newly built or retagged launcher image.
        execute(i, 'restart', '--timeout', '20', 'dashboard', timeout=120)
        launcher_ready(i, cfg)
        for attempt in range(45):
            row=rows(i).get('dashboard',{})
            if row.get('id')!=before:
                raise ValueError('Launcher container identity changed')
            if row.get('running') is True and row.get('health') in ('healthy','none'):
                break
            if attempt==44:raise ValueError('Launcher health not verified')
            time.sleep(2)
    except (OSError, ValueError, subprocess.SubprocessError):
        if previous != cfg:
            save(i, 'dashboard.json', previous, 0o644)
            execute(i, 'restart', '--timeout', '20', 'dashboard', timeout=120)
            launcher_ready(i,previous)
        raise

def install(i, group, e, cfg, release, state, dns_password):
    if state is None:
        if group == 'dns' and not re.fullmatch(r'[A-Za-z0-9_.!@%+\-]{12,128}', dns_password):
            raise ValueError('Choose a separate DNS admin password')
        if group != 'dns' and dns_password:
            raise ValueError('Unexpected DNS password')
        state = preflight(i, group, e, cfg, release)
        if routed_install_allowed(i,e,cfg,release,group):
            state.update(routed=True,route_env=None)
        if group == 'dns':
            # Keep the original secret if interruption occurs before profile selection.
            # DNS password is written only as part of the explicit new configuration.
            e = {**e, 'DNS_PASSWORD': dns_password, 'DNS_LISTEN_PORT': '1053'}
        save(i, PENDING, state)
    elif state['group'] != group:
        raise ValueError('Resume the existing installation first')
    elif group == 'dns' and 'dns' not in profiles(e):
        if not re.fullmatch(r'[A-Za-z0-9_.!@%+\-]{12,128}', dns_password):
            raise ValueError('Re-enter the new DNS admin password to resume')
        e = {**e, 'DNS_PASSWORD': dns_password, 'DNS_LISTEN_PORT': '1053'}
    elif dns_password and not (state.get('routed') and dns_password==e.get('DNS_PASSWORD')):
        raise ValueError('Do not change an existing DNS password during resume')
    selected = set(state['profiles']) | {group}
    if profiles(e) not in (set(state['profiles']), selected):
        raise ValueError('Profile configuration changed during installation')
    current = verify_others(i, state)
    prepare_source(i, group, state['pin'])
    if group in SOURCE:
        pins = release['source_pins']
        repo = SOURCE[group]
        if repo in pins and pins[repo] != state['pin']:
            raise ValueError('Existing source pin differs')
        save(i, 'release.json', {**release, 'source_pins': {**pins, repo: state['pin']}})
    e = {**e, 'COMPOSE_PROFILES': ','.join(sorted(selected))}
    if state.get('routed'):
        from service_routes import prepare_dns_install_env
        if profiles(env(i))!=selected:
            e=prepare_dns_install_env(i,e,cfg,state)
        elif env(i)!=e:
            raise ValueError('Routed application environment differs from resumed profile')
    else:
        atomic_write(i / '.env', ''.join(k + '=' + v + '\n' for k, v in e.items()).encode(), 0o600)
    members = sorted(group_members(i,group))
    if set(definitions(i)) != set(state['existing']) | set(members) | retained.rows(i).keys():
        raise ValueError('Installed profile differs from planned service set')
    if state['phase'] == 'prepared':
        if any(current[n]['running'] for n in members if n in current):
            raise ValueError('Unexpected running service before storage initialization')
        if not set(members) <= current.keys():
            execute(i, 'create', '--build', '--no-recreate', *members)
        if not set(members) <= verify_others(i, state).keys():
            raise ValueError('Incomplete container creation')
        state['phase'] = 'created'
        save(i, PENDING, state)
    if state['phase'] == 'created':
        if group == 'tasks':
            from task_storage import initialize
            initialize(i)
        if group == 'music':
            from music_stats_storage import initialize
            initialize(i)
        state['phase'] = 'initialized'
        save(i, PENDING, state)
    if state['phase'] in ('initialized', 'started','onboarding'):
        # A paused incomplete install stays disabled across ordinary startup.
        set_disabled(i, disabled(i)-{group})
        execute(i, 'up', '-d', '--no-recreate', '--no-build', '--pull', 'never', *members)
        state['phase'] = 'started'
        save(i, PENDING, state)
    # A running process is not necessarily a ready application. The frozen
    # Compose contract may declare health checks for databases and workers.
    for attempt in range(60):
        after = verify_others(i, state)
        if all(n in after and after[n]['running'] and
               after[n].get('health') in ('none', 'healthy') for n in members):
            break
        if attempt == 59:
            raise ValueError('Application health not verified; resume after review')
        time.sleep(2)
    # Some frozen app images have no Docker healthcheck, so a running
    # process alone can race its listener or database migrations.
    wait_application_ready(e,group)
    proposed = {**cfg, 'apps': [a for a in cfg['apps'] if a['id'] not in ids(group)]
                + entries(group, e)}
    if state.get('routed'):
        if group!='dns':
            state['phase']='onboarding'
            save(i,PENDING,state)
            if not staged_account_ready(i,group):
                # Running only on loopback and absent from the private launcher.
                return {'state':'awaiting-owner','group':group,'account_setup_required':True}
        finish_routed_install(i,group,e,cfg,state)
    else:
        publish(i, proposed)
    verify_others(i, state)
    (i / PENDING).unlink()
    return {'state': 'installed', 'group': group, 'account_setup_required': group != 'dns' and not state.get('routed')}


def wait_application_ready(e,group):
    from service_configuration import test
    from pilot_options import wait_ready
    if not wait_ready(lambda:test(e,group)['state'] in ('reachable','login-required'),attempts=40):
        raise ValueError('Application endpoint not ready; resume after review')


def staged_account_ready(i,group):
    status=account_status(i).get(group)
    return status=='verified' or group=='passwords' and status=='invited'


def finish_routed_install(i,group,e,cfg,state):
    from service_routes import check, transition, desired, require_onboarded
    a,before,_,_=check(i,e,cfg)
    if ids(group)<={row['id'] for row in cfg['apps']}:
        if group in disabled(i):raise ValueError('Published application is disabled')
        return
    require_onboarded(i,group)
    _,plan=desired(i,e,cfg,group,True,entries(group,e),a,before)
    if group in ('music','movies','passwords'):
        from service_routes import prepare_staged_env
        target={'music':'jobbi-music','movies':'backend','passwords':'vaultwarden'}[group]
        e=prepare_staged_env(i,e,cfg,state,'origin')
        # Origin changes replace only the newly installed service, never its
        # dependencies or data. Reconcile after any interrupted recreation.
        current=verify_others(i,state)
        prior_image=retained.image_id(current[target]['id'])
        image_before={n:row['id'] for n,row in current.items() if n!=target}
        # Ensure the local image reference has not been retagged before any
        # recreation; do not migrate customer storage to an unexpected image.
        config=definitions(i)[target]
        image=config.get('image')
        if image is None:
            image=env(i)['COMPOSE_PROJECT_NAME']+'-'+target
        inspect=subprocess.check_output(['docker','image','inspect','--format','{{.Id}}',image],text=True,timeout=30).strip()
        if inspect!=prior_image:
            raise ValueError('Private origin image differs; retain the existing runtime')
        execute(i,'up','-d','--no-deps','--no-build','--pull','never',target,timeout=180)
        changed=verify_others(i,state)
        if (any(changed.get(n,{}).get('id')!=ident for n,ident in image_before.items()) or
                retained.image_id(changed[target]['id'])!=prior_image):
            raise ValueError('Private origin reconciliation changed an unexpected container or image')
    if group=='files':
        import nextcloud_origin
        name=i/'.nextcloud-origin.json'
        if not name.exists() and not name.is_symlink():
            try:nextcloud_origin.prepare(i,plan['files']['url'])
            except (OSError,ValueError,subprocess.SubprocessError):
                nextcloud_origin.rollback(i)
                raise
        else:nextcloud_origin.verify(i,plan['files']['url'])
    members=sorted(group_members(i,group));current=verify_others(i,state)
    if not set(members)<=current.keys():raise ValueError('Incomplete private application group')
    set_disabled(i,disabled(i)|{group})
    execute(i,'stop','--timeout','20',*members,timeout=180)
    def power(start):
        execute(i,'start' if start else 'stop',*members,timeout=180)
        for attempt in range(60 if start else 1):
            actual=rows(i)
            if any(n not in actual or actual[n]['id']!=current[n]['id'] or actual[n]['running']!=start for n in members):
                raise ValueError('Private application container state differs')
            if not start or all(actual[n]['health'] in ('none','healthy') for n in members):
                break
            if attempt==59:raise ValueError('Private application health not verified')
            time.sleep(2)
    transition(i,e,cfg,group,True,entries(group,e),power,lambda value:publish(i,value))


def pause_install(i, group, cfg, state):
    if state is None or state['group'] != group:
        raise ValueError('Select the interrupted installation')
    if state.get('routed') and (state.get('route_env') is not None or any(a['id']==group for a in cfg['apps'])):
        raise ValueError('Reconcile the committed origin transaction by resuming')
    current = verify_others(i, state)
    members = group_members(i,group) & current.keys()
    # Persist the stop before acting; normal boot cannot restart the incomplete group.
    set_disabled(i, disabled(i)|{group})
    if members:
        dependency_check(definitions(i), members, current, False)
        execute(i, 'stop', '--timeout', '20', *sorted(members), timeout=180)
        after = verify_others(i, state)
        if any(n not in after or after[n]['id'] != current[n]['id'] or after[n]['running'] for n in members):
            raise ValueError('Interrupted service did not stop; review locally')
    proposed = {**cfg, 'apps': [a for a in cfg['apps'] if a['id'] not in ids(group)]}
    if proposed != cfg:
        publish(i, proposed)
    # The pending journal intentionally stays present: partial images, sources
    # and volumes are not erased or silently adopted by a future installation.
    if state['phase'] in ('started','onboarding'):
        save(i, PENDING, {**state, 'phase': 'initialized'})
    return {'state': 'paused', 'group': group}


def visibility(i, group, e, cfg, show):
    current = rows(i)
    members = group_members(i,group)
    if not members <= current.keys():
        raise ValueError('Missing existing containers; review locally')
    dependency_check(definitions(i), members, current, show)
    if group=='music' and not show and any(
            current.get(name,{}).get('running') for provider in PROVIDERS.values() for name in provider):
        raise ValueError('Disable active optional music providers first')
    if (i/'.private-serve.json').exists():
        from service_routes import transition
        def power(start):
            if start:execute(i,'start',*sorted(members),timeout=180)
            else:execute(i,'stop','--timeout','20',*sorted(members),timeout=180)
            after=rows(i)
            if any(n not in after or after[n]['id']!=current[n]['id'] or after[n]['running']!=start for n in members):
                raise ValueError('Application state differs')
        if any(current[n]['running']==show for n in members):
            raise ValueError('Require coherent prior running state')
        return transition(i,e,cfg,group,show,entries(group,e),power,lambda value:publish(i,value))
    # Record disable before stopping any service; a crash cannot allow a
    # subsequent ordinary Compose start to silently re-enable the group.
    prior = disabled(i)
    if show:
        set_disabled(i, prior - {group})
    else:
        set_disabled(i, prior | {group})
    try:
        from owner_management import application_power
        application_power(i, {'action': 'start-application' if show else 'stop-application',
                              'group': group, 'consent': True})
        if group == 'music':
            execute(i, 'start' if show else 'stop', 'jobbi-storage-agent', timeout=90)
        after = rows(i)
        if any(after[n]['id'] != current[n]['id'] or after[n]['running'] != show for n in members):
            raise ValueError('Application state differs; review locally')
        apps = [a for a in cfg['apps'] if a['id'] not in ids(group)]
        publish(i, {**cfg, 'apps': apps + (entries(group, e) if show else [])})
    except (OSError, ValueError, subprocess.SubprocessError):
        # Restore a coherent previously active group after a failed retirement.
        # If recovery itself fails, fail closed with the durable disable guard.
        if not show and group not in prior and all(current[n]['running'] for n in members):
            try:
                set_disabled(i, prior)
                execute(i, 'start', *sorted(members), timeout=180)
                after=rows(i)
                if any(after[n]['id']!=current[n]['id'] or not after[n]['running'] for n in members):
                    raise ValueError('Retirement rollback could not be verified')
            except (OSError,ValueError,KeyError,subprocess.SubprocessError):
                set_disabled(i, prior | {group})
                execute(i, 'stop', '--timeout', '20', *sorted(members), timeout=180)
                raise
        else:
            set_disabled(i, prior | {group})
            execute(i, 'stop', '--timeout', '20', *sorted(members), timeout=180)
        raise
    return {'state': 'restored' if show else 'retired', 'group': group}


def uninstall(i, group, cfg, members=None):
    # Require explicit retirement first: no application writes, no route
    # activation, and launcher hidden before the first container is removed.
    if group not in disabled(i) or ids(group) & {app['id'] for app in cfg['apps']}:
        raise ValueError('Disable the application before uninstalling')
    current = rows(i)
    state = retained.read(i)
    members = group_members(i,group) if members is None else members
    dependency_check(definitions(i), members, current, False)
    if any(current[n]['running'] for n in members & current.keys()):
        raise ValueError('Application must be stopped before uninstall')
    first=group not in state
    if first:
        if not members <= current.keys():
            raise ValueError('Missing application containers; review locally')
        for n in members:
            retained.verify_storage(i, current[n])
        state[group] = {n: retained.retained_row(retained.image_id(current[n]['id'])) for n in members}
        retained.write(i, state)
    try:
        retained.remove_stopped(i, members)
    except (OSError,ValueError,KeyError,subprocess.SubprocessError):
        if first:
            # Restore the previous disabled/installed state using unchanged
            # images and volumes. If that cannot be verified, keep the record.
            reinstall(i,group,env(i),cfg,members)
        raise
    return {'state': 'uninstalled', 'group': group}


def reinstall(i, group, e, cfg, members=None):
    state = retained.read(i)
    if group not in state:
        raise ValueError('No retained application to reinstall')
    members = group_members(i,group) if members is None else members
    before = rows(i)
    if any(before[n]['running'] for n in members & before.keys()):
        raise ValueError('Unexpected running retained container')
    capacity(i)
    config = json.loads(checked_call(i, 'config', '--format', 'json'))
    for n in members:
        for mount in config['services'][n].get('volumes', []):
            if mount.get('type') == 'volume':
                name = config['volumes'][mount['source']]['name']
                label = subprocess.check_output(
                    ['docker', 'volume', 'inspect', '--format', '{{index .Labels "com.docker.compose.project"}}', name],
                    text=True, stderr=subprocess.DEVNULL, timeout=30).strip()
                if label != e['COMPOSE_PROJECT_NAME']:
                    raise ValueError('Retained application volume missing or replaced')
            elif mount.get('type') == 'bind':
                path = Path(mount['source'])
                if not path.exists() or not path.resolve().is_relative_to(i):
                    raise ValueError('Retained application bind data missing or replaced')
    try:
        execute(i, 'create', '--no-recreate', '--no-build', '--pull', 'never', *sorted(members))
        current = rows(i)
        if not members <= current.keys() or any(
                current[n]['running'] or retained.image_id(current[n]['id']) != state[group][n]['id'] for n in members):
            raise ValueError('Reinstall image identity differs; retained data untouched')
        if any(n not in current or current[n]['id'] != row['id'] for n,row in before.items() if n not in members):
            raise ValueError('Existing application identity changed')
        retained.write(i, {k:v for k,v in state.items() if k!=group})
    except (OSError, ValueError, subprocess.SubprocessError):
        # Do not remove mismatched containers automatically: leave them
        # stopped and guarded for review, rather than risk adopted data.
        raise
    return {'state': 'reinstalled', 'group': group}


def configure(i, group, request):
    from owner_management import username, password
    from account_email import valid
    email = request['email']
    if not valid(email) or group == 'dns':
        raise ValueError('Choose an eligible owner account and email')
    if account_status(i).get(group):
        raise ValueError('Owner setup already recorded; use native account management')
    spec = importlib.util.spec_from_file_location('service_setup_accounts', ROOT / 'scripts/setup-accounts.py')
    setup = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(setup)
    if group == 'passwords':
        if request['username'] or request['password']:
            raise ValueError('Vaultwarden requires only an invitation email')
        setup.invite_vault(i, email)
        return {'state': 'invited', 'group': group}
    setup.create(i, group, username(request['username']), email, password(request['password']))
    return {'state': 'configured', 'group': group}


def handle(i, request):
    if request == {'action': 'service-progress'}:
        return progress(i)
    if request == {'action': 'service-catalog'}:
        return catalog(i)
    action = request.get('action')
    group = request.get('group')
    from service_disabled import PROVIDERS
    if isinstance(group,str) and group in PROVIDERS:
        from service_provider import handle as provider_handle
        return provider_handle(i,request)
    fields = {'action', 'group', 'consent'}
    if action in ('install-service', 'resume-service-install'):
        fields.add('dns_password')
    if action == 'configure-dns-password':fields.add('password')
    if action == 'configure-dns-preferences':fields.update(('dnssec','privacy'))
    if action == 'configure-app-preference':fields.add('value')
    if action == 'configure-nextcloud':
        fields.update(('language','phone_region'))
        if 'locale' in request:fields.add('locale')
    if action == 'configure-service':
        fields.update(('username', 'email', 'password'))
    if (action not in ('install-service', 'resume-service-install', 'retire-service',
                      'restore-service', 'configure-service', 'pause-service-install', 'uninstall-service', 'reinstall-service', 'test-service-connection', 'validate-service-configuration', 'configure-dns-password','configure-nextcloud','read-service-settings','inspect-service-settings','configure-dns-preferences','read-app-preference','configure-app-preference') or not isinstance(group, str) or
            group not in GROUPS or set(request) != fields or request['consent'] is not True):
        raise ValueError('Select a fixed service and explicitly approve the operation')
    state = pending(i)
    if action=='resume-service-install' and state and state.get('routed') and state.get('route_env') is not None:
        if state['group']!=group:raise ValueError('Select the interrupted routed install')
        from service_routes import reconcile_dns_install_env
        reconcile_dns_install_env(i,state)
    e, cfg, release, reason = context(i)
    routed_new=action in ('install-service','resume-service-install','pause-service-install') and (
        routed_install_allowed(i,e,cfg,release,group) or bool(state and state.get('routed') and state['group']==group))
    if reason and not routed_new and not (action in ('retire-service','restore-service','uninstall-service','reinstall-service','configure-service','test-service-connection','validate-service-configuration','configure-nextcloud','configure-dns-password','read-service-settings','inspect-service-settings','configure-dns-preferences','read-app-preference','configure-app-preference') and (existing_native_allowed(i,e,cfg) or existing_routed_allowed(i,e,cfg))):
        raise ValueError('Reviewed network/release transition required')
    if action in ('install-service', 'resume-service-install'):
        if (action == 'install-service') != (state is None):
            raise ValueError('Select the pending transaction to resume')
        secret = request['dns_password']
        if not isinstance(secret, str) or len(secret) > 128:
            raise ValueError('Invalid DNS password')
        try:
            return install(i, group, e, cfg, release, state, secret)
        except (OSError,ValueError,KeyError,subprocess.SubprocessError):
            interrupted=pending(i)
            if (interrupted and interrupted['group']==group and
                    not interrupted.get('route_env') and
                    not (i/'.service-route-pending.json').exists()):
                pause_install(i,group,record(i,'dashboard.json'),interrupted)
            raise
    if action == 'pause-service-install':
        return pause_install(i, group, cfg, state)
    if (action=='configure-service' and state and state.get('routed') and
            state['group']==group and state['phase']=='onboarding'):
        if not all(isinstance(request[k],str) for k in ('username','email','password')):
            raise ValueError('Invalid account inputs')
        if group in disabled(i):raise ValueError('Resume the installation before onboarding')
        if not staged_account_ready(i,group):configure(i,group,request)
        try:
            finish_routed_install(i,group,env(i),cfg,state)
            verify_others(i,state)
        except (OSError,ValueError,KeyError,subprocess.SubprocessError):
            # Account creation is retained, but do not leave a failed new
            # application running or bypass a pending route/origin recovery.
            interrupted=pending(i)
            if (interrupted and not interrupted.get('route_env') and
                    not (i/'.service-route-pending.json').exists() and
                    not ids(group)&{a['id'] for a in record(i,'dashboard.json')['apps']}):
                pause_install(i,group,record(i,'dashboard.json'),interrupted)
            raise
        (i/PENDING).unlink()
        return {'state':'invited' if group=='passwords' else 'configured','group':group}
    if state or group not in profiles(e):
        raise ValueError('Complete installation before managing this service')
    if action == 'uninstall-service':
        return uninstall(i, group, cfg)
    if action == 'reinstall-service':
        return reinstall(i, group, e, cfg)
    if group in retained.read(i):
        raise ValueError('Reinstall the application before managing it')
    if action == 'validate-service-configuration':
        from service_configuration import validate
        return validate(i,e,group)
    if action == 'test-service-connection':
        if group in disabled(i):raise ValueError('Enable the application before connection testing')
        from service_configuration import test
        return test(e,group)
    if action == 'configure-dns-password':
        if group!='dns' or group in disabled(i):raise ValueError('Enable native DNS before password rotation')
        from service_configuration import rotate_dns
        return rotate_dns(i,e,request['password'],execute)
    if action=='read-app-preference':
        from service_preferences import read
        return read(i,group)
    if action=='configure-app-preference':
        from service_preferences import configure as configure_preference
        return configure_preference(i,group,request['value'])
    if action=='inspect-service-settings':
        from service_configuration import inspect_settings
        return inspect_settings(i,group)
    if action=='configure-dns-preferences':
        if group!='dns' or group in disabled(i):raise ValueError('Enable Pi-hole first')
        from service_configuration import rotate_dns_preferences
        return rotate_dns_preferences(i,e,{'dnssec':request['dnssec'],'privacy':request['privacy']})
    if action=='read-service-settings':
        if group=='dns' and group not in disabled(i):
            from service_configuration import dns_preferences
            return {'state':'settings','group':'dns','settings':dns_preferences(i)}
        if group!='files' or group in disabled(i):raise ValueError('Enable Nextcloud first')
        from service_configuration import nextcloud_values
        return {'state':'settings','group':'files','settings':nextcloud_values(i)}
    if action=='configure-nextcloud':
        if group!='files' or group in disabled(i):raise ValueError('Enable Nextcloud first')
        from service_configuration import rotate_nextcloud
        values={'default_language':request['language'],'default_phone_region':request['phone_region']}
        if 'locale' in request:values['default_locale']=request['locale']
        return rotate_nextcloud(i,values)
    if action == 'configure-service':
        if group in disabled(i):raise ValueError('Enable the application before configuration')
        if not all(isinstance(request[k], str) for k in ('username', 'email', 'password')):
            raise ValueError('Invalid account inputs')
        return configure(i, group, request)
    return visibility(i, group, e, cfg, action == 'restore-service')

