"""Read-only host update information for the owner console."""
import json,stat
from pathlib import Path
STATUS=Path('/var/lib/jobbi-host-update/status.json')
KEY=Path('/etc/jobbi/host-update.pub')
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
