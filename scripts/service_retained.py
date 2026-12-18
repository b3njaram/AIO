"""Container-removing uninstall with retained, exact image and storage contract.

The frozen profile remains in Compose so named volume recovery is complete.
No volume removal, prune, source deletion, or database initialization is allowed.
"""
import json
import re
import subprocess
from pathlib import Path
from recovery_fs import read_record, atomic_record
from service_disabled import ALL_GROUPS as GROUPS, group_members, read as disabled

NAME = '.service-uninstalled.json'
ID = re.compile(r'sha256:[a-f0-9]{64}')
ROOT = Path(__file__).resolve().parents[1]


def read(i):
    try:
        state = json.loads(read_record(i / NAME, private=True))
    except FileNotFoundError:
        return {}
    if not isinstance(state, dict) or set(state) != {'schema', 'groups'} or state['schema'] != 1 or not isinstance(state['groups'], dict):
        raise ValueError('Invalid retained service record')
    groups = state['groups']
    if not groups.keys() <= GROUPS.keys() or not groups.keys() <= disabled(i):
        raise ValueError('Retained services must be disabled')
    for group, images in groups.items():
        if not isinstance(images, dict) or set(images) != group_members(i,group):
            raise ValueError('Incomplete retained service image inventory')
        for row in images.values():
            if (not isinstance(row, dict) or set(row) != {'id', 'reference', 'repo_digests'} or
                not isinstance(row['id'], str) or not ID.fullmatch(row['id']) or
                row['reference'] != 'jobbi-recovery/image:' + row['id'][7:] or row['repo_digests'] != []):
                raise ValueError('Require exact local retained images')
    return groups


def write(i, groups):
    if groups:
        atomic_record(i / NAME, json.dumps({'schema': 1, 'groups': groups}, sort_keys=True).encode(), 0o600)
    else:
        (i / NAME).unlink(missing_ok=True)


def rows(i):
    return {name: row for members in read(i).values() for name, row in members.items()}


def retained_row(identity):
    if not isinstance(identity, str) or not ID.fullmatch(identity):
        raise ValueError('Invalid retained image identity')
    return {'id': identity, 'reference': 'jobbi-recovery/image:' + identity[7:], 'repo_digests': []}


def image_id(cid):
    if not re.fullmatch('[a-f0-9]{64}', cid):
        raise ValueError('Invalid container identity')
    return subprocess.check_output(['docker', 'inspect', '--format', '{{.Image}}', cid], text=True,
                                   stderr=subprocess.DEVNULL, timeout=30).strip()


def verify_storage(i, container):
    """Reject anonymous volumes and mounts outside this appliance's data root."""
    cid = container['id']
    if not re.fullmatch('[a-f0-9]{64}', cid):
        raise ValueError('Invalid container identity')
    mounts = json.loads(subprocess.check_output(['docker', 'inspect', '--format', '{{json .Mounts}}', cid],
                                               text=True, stderr=subprocess.DEVNULL, timeout=30))
    project = 'jobbi-' + i.name
    for mount in mounts:
        kind = mount.get('Type')
        if kind == 'volume':
            name = mount.get('Name', '')
            if not re.fullmatch(re.escape(project) + r'_[a-zA-Z0-9_.-]+', name):
                raise ValueError('Anonymous or external volume requires reviewed migration')
            label = subprocess.check_output(['docker', 'volume', 'inspect', '--format',
                                             '{{index .Labels "com.docker.compose.project"}}', name],
                                            text=True, stderr=subprocess.DEVNULL, timeout=30).strip()
            if label != project:
                raise ValueError('Volume does not belong to this appliance')
        elif kind == 'bind':
            path = Path(mount['Source'])
            # Immich has exactly one host-only, read-only time-zone bind.
            if (container.get('service')=='immich-server' and path==Path('/etc/localtime')
                    and mount.get('Destination')=='/etc/localtime' and mount.get('RW') is False):
                continue
            if not path.is_relative_to(i) or not path.resolve().is_relative_to(i):
                raise ValueError('External bind requires reviewed migration')
        elif kind != 'tmpfs':
            raise ValueError('Unsupported application mount')


def remove_stopped(i, selected=None):
    """Remove only stopped placeholders matching recorded exact identities."""
    from production_cutover import snapshot
    state = rows(i)
    if selected is not None:
        state = {k: v for k, v in state.items() if k in selected}
    if not state:
        return
    current = {r['service']: r for r in snapshot(i)}
    present = set(current) & state.keys()
    for name in present:
        if current[name]['running'] or image_id(current[name]['id']) != state[name]['id']:
            raise ValueError('Retained container is running or has changed image')
        verify_storage(i, current[name])
    if present:
        subprocess.run(['bash', str(ROOT / 'scripts/ctl.sh'), str(i), 'rm', '-f', *sorted(present)],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180)
    after = {r['service']: r for r in snapshot(i)}
    if set(after) != set(current) - present or any(after[k]['id'] != current[k]['id'] for k in after):
        raise ValueError('Unexpected container inventory after uninstall')

