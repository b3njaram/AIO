"""Read-only host update information for the owner console."""
import json,stat
from pathlib import Path
STATUS=Path('/var/lib/jobbi-host-update/status.json')
KEY=Path('/etc/jobbi/host-update.pub')
PIN=Path('/etc/jobbi/pilot-revision')
def status():
    try:
        s=STATUS.lstat()
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=0 or s.st_mode&0o022 or s.st_size>4096:raise ValueError()
        d=json.loads(STATUS.read_text())
        k=KEY.lstat() if KEY.exists() else None
        d['trust_configured']=bool(k and stat.S_ISREG(k.st_mode) and k.st_uid==0 and not k.st_mode&0o022)
        inbox = STATUS.parent / 'incoming'
        d['package_available'] = all((inbox / name).is_file() for name in
                                     ('host-update.json', 'host-update.sig', 'host-update.bundle'))
        return d
    except (OSError,ValueError,TypeError):return {'phase':'not_installed','trust_configured':False}


def verification(instance, expected_revision=None):
    """Check the active management pin and the current production service probes."""
    from diagnostics import inspect
    import re
    release = status()
    phase = release['phase']
    expected = release.get('target' if phase == 'installed' else 'previous')
    if phase not in ('installed', 'rolled_back') or not isinstance(expected, str) or not re.fullmatch('[0-9a-f]{40}', expected):
        raise ValueError('A completed host activation is required')
    revision_ok = PIN.read_text().strip() == expected == release.get('installed')
    if expected_revision is not None:
        revision_ok = revision_ok and expected == expected_revision
    report = inspect(instance)
    counts = {'healthy': 0, 'failed': 0, 'unverified': 0}
    for service in report['services']:
        if service['State'] != 'running' or service['Health'] == 'unhealthy':
            counts['failed'] += 1
        elif service['Health'] == 'healthy':
            counts['healthy'] += 1
        else:
            counts['unverified'] += 1
    inventory_ok = bool(report['services']) and not any(
        alert.startswith(('Missing container:', 'Cannot verify expected service list',
                          'Compose status unavailable', 'Compose status unreadable'))
        for alert in report['alerts'])
    return {'at': report['at'], 'revision_matches': revision_ok, 'inventory_complete': inventory_ok,
            'services': counts}
