#!/usr/bin/env python3
"""Run Nextcloud background work only on the active, healthy appliance."""
import contextlib
import json
import os
from pathlib import Path
import subprocess
import sys
from active_instance import resolve
from owner_recovery import operation_lock
from storage_client import busy
from service_disabled import denied_services
from update_center import PENDING
import release_updates
import production_cutover as cutover


def run(anchor, diagnostic=lambda _reason: None):
    with operation_lock(anchor):
        if busy() or release_updates.pending(anchor):
            diagnostic('storage or application update pending')
            return 'skipped'
        i=resolve(anchor)
        if 'nextcloud' in denied_services(i) or any(os.path.lexists(i/n) for n in PENDING):
            diagnostic('Nextcloud disabled or maintenance transaction pending')
            return 'skipped'
        with contextlib.ExitStack() as stack:
            cutover.lock(i,stack)
            rows=cutover.snapshot(i)
            if not any(r['service']=='nextcloud' and r['running'] and r.get('health','none') in ('none','healthy') for r in rows):
                diagnostic('Nextcloud container not yet healthy')
                return 'skipped'
            php=cutover.ctl(i,'exec','-T','-u','www-data','nextcloud','php')
            raw=subprocess.check_output([*php,'/var/www/html/occ','status','--output=json'],timeout=20)
            status=json.loads(raw)
            if (status.get('installed') is not True or status.get('maintenance') is not False
                    or status.get('needsDbUpgrade') is not False):
                diagnostic('Nextcloud installation or database not ready')
                return 'skipped'
            mode=subprocess.check_output([*php,'/var/www/html/occ','config:app:get','core','backgroundjobs_mode'],timeout=20).decode().strip()
            if mode!='cron':
                subprocess.run([*php,'/var/www/html/occ','background:cron'],check=True,timeout=20)
            subprocess.run([*php,'-f','/var/www/html/cron.php'],check=True,timeout=210)
            return 'complete'


if __name__=='__main__':
    try:
        print(run(Path(sys.argv[1]).resolve(),lambda reason:print(reason,file=sys.stderr)))
    except (BlockingIOError,ValueError):
        # Contending with a backup or lifecycle operation is normal. Retry
        # on the next timer tick without starting or restarting any app.
        print('Nextcloud background job deferred')
    except (OSError,KeyError,subprocess.SubprocessError):
        sys.exit('Nextcloud background job failed; retry scheduled')
