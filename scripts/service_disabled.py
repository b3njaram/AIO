"""Durable owner service disable intent, independent of container restart state.

This is an operator guard for the supported ctl entrypoint, not a boundary
against a host Docker administrator. No data, images or profiles are deleted.
"""
import json
import sys
from pathlib import Path
from recovery_fs import read_record, atomic_record

NAME = '.service-disabled.json'
GROUPS = {
    'music': {'navidrome', 'jobbi-music', 'jobbi-social-db', 'jobbi-storage-agent', 'jobbi-quarantine'},
    'movies': {'backend', 'frontend', 'prowlarr', 'torrserver'},
    'photos': {'immich-server', 'immich-machine-learning', 'immich-db', 'immich-redis'},
    'files': {'nextcloud', 'nextcloud-db'},
    'passwords': {'vaultwarden'},
    'tasks': {'vikunja', 'vikunja-db'},
    'dns': {'pihole'},
    'monitor': {'uptime-kuma'},
}

PROVIDERS={'soulseek':{'slskd'},'invidious':{'invidious','invidious-db','invidious-companion'}}
ALL_GROUPS={**GROUPS,**PROVIDERS}

def group_members(i,group):
    # Exact recovery of old ISO backups keeps their frozen four-service music
    # recipe. A new worker is introduced only by a reviewed staged migration.
    if group=='music':
        recipe=i/'deployment'/'compose.yaml'
        if recipe.is_file() and not recipe.is_symlink() and '  jobbi-quarantine:\n' not in recipe.read_text():
            return ALL_GROUPS[group]-{'jobbi-quarantine'}
    return ALL_GROUPS[group]


def read(i):
    try:
        data = json.loads(read_record(i / NAME, private=True))
    except FileNotFoundError:
        return set()
    if (not isinstance(data, dict) or set(data) != {'schema', 'groups'} or
            data['schema'] != 1 or not isinstance(data['groups'], list) or
            not all(isinstance(g, str) and g in ALL_GROUPS for g in data['groups']) or
            len(set(data['groups'])) != len(data['groups'])):
        raise ValueError('Invalid disabled service record')
    return set(data['groups'])


def write(i, groups):
    if not groups <= ALL_GROUPS.keys():
        raise ValueError('Invalid disabled service group')
    if groups:
        atomic_record(i / NAME, json.dumps({'schema': 1, 'groups': sorted(groups)}).encode(), 0o600)
    else:
        (i / NAME).unlink(missing_ok=True)


def denied_services(i):
    return {service for group in read(i) for service in ALL_GROUPS[group]}


def ready(i, rows, health=True):
    denied = denied_services(i)
    return bool(rows) and all(
        (not row['running']) if row['service'] in denied else
        (row['running'] and (not health or row.get('health', 'none') in ('none', 'healthy')))
        for row in rows)


def enabled_targets(i, config):
    services = config['services']
    denied = denied_services(i)
    if not isinstance(services, dict) or not all(
            isinstance(name, str) and __import__('re').fullmatch('[a-z0-9][a-z0-9_-]*', name) for name in services):
        raise ValueError('Invalid Compose service definitions')
    active = set(services) - denied
    if 'dashboard' not in active:
        raise ValueError('Dashboard must remain enabled')
    for name in active:
        if set(services[name].get('depends_on', {})) & denied:
            raise ValueError('An enabled service depends on a disabled service')
    return sorted(active)


def scoped_start(args):
    """Return explicitly selected start targets, or None for non-start commands."""
    args=list(args)
    while len(args)>=2 and args[0]=='--profile':
        args=args[2:]
    if not args:raise ValueError('Compose command required')
    command,*tail=args
    if command not in ('up','start','restart'):return None
    options={'-d','--detach','--no-recreate','--no-build','--no-deps','--force-recreate'}
    targets=[]
    while tail:
        arg=tail.pop(0)
        if arg in options:continue
        if arg in ('--timeout','--pull') and tail:
            value=tail.pop(0)
            if (arg=='--timeout' and value.isdigit()) or (arg=='--pull' and value in ('always','missing','never')):
                continue
        if not __import__('re').fullmatch('[a-z0-9][a-z0-9_-]*',arg):
            raise ValueError('Unreviewed Compose start option')
        targets.append(arg)
    return targets


def pending_start_guard(args):
    targets=scoped_start(args)
    if targets==[]:
        raise ValueError('Interrupted application transaction requires explicit targets')


def guard(i, args):
    groups=read(i)
    if not groups:return
    denied=denied_services(i)
    args=list(args)
    while len(args)>=2 and args[0]=='--profile':args=args[2:]
    if not args:raise ValueError('Compose command required')
    if args[0] in ('config','ps','logs','images','stop','create','pull','build','down','rm','exec'):
        return
    targets=scoped_start(args)
    if targets is None:raise ValueError('Command requires service lifecycle review')
    if not targets or set(targets)&denied:
        raise ValueError('Disabled services must be explicitly enabled before starting')


if __name__ == '__main__':
    try:
        if sys.argv[2:] == ['--enabled-targets']:
            print('\n'.join(enabled_targets(Path(sys.argv[1]), json.load(sys.stdin))))
        elif sys.argv[2:3]==['--pending-start-guard']:
            pending_start_guard(sys.argv[3:])
        else:
            guard(Path(sys.argv[1]), sys.argv[2:])
    except (OSError, ValueError, TypeError):
        sys.exit('Disabled service guard: select only enabled services or restore through owner tools')

