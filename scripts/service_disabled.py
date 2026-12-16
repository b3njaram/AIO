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
    'music': {'navidrome', 'jobbi-music', 'jobbi-social-db', 'jobbi-storage-agent'},
    'movies': {'backend', 'frontend', 'prowlarr', 'torrserver'},
    'photos': {'immich-server', 'immich-machine-learning', 'immich-db', 'immich-redis'},
    'files': {'nextcloud', 'nextcloud-db'},
    'passwords': {'vaultwarden'},
    'tasks': {'vikunja', 'vikunja-db'},
    'dns': {'pihole'},
    'monitor': {'uptime-kuma'},
}


def read(i):
    try:
        data = json.loads(read_record(i / NAME, private=True))
    except FileNotFoundError:
        return set()
    if (not isinstance(data, dict) or set(data) != {'schema', 'groups'} or
            data['schema'] != 1 or not isinstance(data['groups'], list) or
            not all(isinstance(g, str) and g in GROUPS for g in data['groups']) or
            len(set(data['groups'])) != len(data['groups'])):
        raise ValueError('Invalid disabled service record')
    return set(data['groups'])


def write(i, groups):
    if not groups <= GROUPS.keys():
        raise ValueError('Invalid disabled service group')
    if groups:
        atomic_record(i / NAME, json.dumps({'schema': 1, 'groups': sorted(groups)}).encode(), 0o600)
    else:
        (i / NAME).unlink(missing_ok=True)


def guard(i, args):
    groups = read(i)
    if not groups:
        return
    denied = set.union(*(GROUPS[g] for g in groups))
    # Only fixed, known argument forms are accepted when there are disabled
    # services. In particular, an empty target list would target all profiles.
    args = list(args)
    while len(args) >= 2 and args[0] == '--profile':
        args = args[2:]
    if not args:
        raise ValueError('Compose command required')
    command, *tail = args
    if command in ('config', 'ps', 'logs', 'images', 'stop', 'create', 'pull', 'build', 'down', 'rm', 'exec'):
        return
    if command not in ('up', 'start', 'restart'):
        raise ValueError('Command requires service lifecycle review')
    options = {'-d', '--detach', '--no-recreate', '--no-build', '--no-deps', '--force-recreate'}
    targets = []
    while tail:
        arg = tail.pop(0)
        if arg in options:
            continue
        if arg in ('--timeout', '--pull') and tail:
            value = tail.pop(0)
            if (arg == '--timeout' and value.isdigit()) or (arg == '--pull' and value in ('always', 'missing', 'never')):
                continue
        if arg.startswith('-'):
            raise ValueError('Unreviewed Compose start option')
        targets.append(arg)
    if not targets or set(targets) & denied:
        raise ValueError('Disabled services must be explicitly enabled before starting')


if __name__ == '__main__':
    try:
        guard(Path(sys.argv[1]), sys.argv[2:])
    except (OSError, ValueError, TypeError):
        sys.exit('Disabled service guard: select only enabled services or restore through owner tools')
