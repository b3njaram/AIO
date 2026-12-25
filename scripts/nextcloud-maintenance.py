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


@contextlib.contextmanager
def phase(name, diagnostic):
    """Identify the failed fixed stage without logging command args or secrets."""
    try:
        yield
    except (OSError, KeyError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        suffix = f' (exit {error.returncode})' if isinstance(error, subprocess.CalledProcessError) else f' ({type(error).__name__})'
        diagnostic(f'Nextcloud maintenance: {name} failed{suffix}')
        raise


def run(anchor, diagnostic=lambda _reason: None):
    with contextlib.ExitStack() as stack:
        with phase('operation and storage guard', diagnostic):
            stack.enter_context(operation_lock(anchor))
            if busy() or release_updates.pending(anchor):
                diagnostic('storage or application update pending')
                return 'skipped'
            i=resolve(anchor)
            if 'nextcloud' in denied_services(i) or any(os.path.lexists(i/n) for n in PENDING):
                diagnostic('Nextcloud disabled or maintenance transaction pending')
                return 'skipped'
            cutover.lock(i,stack)
        with phase('container health inspection', diagnostic):
            rows=cutover.snapshot(i)
        if not any(r['service']=='nextcloud' and r['running'] and r.get('health','none') in ('none','healthy') for r in rows):
            diagnostic('Nextcloud container not yet healthy')
            return 'skipped'
        php=cutover.ctl(i,'exec','-T','-u','www-data','nextcloud','php')
        with phase('installation status', diagnostic):
            raw=subprocess.check_output([*php,'/var/www/html/occ','status','--output=json'],timeout=20)
            status=json.loads(raw)
        if (status.get('installed') is not True or status.get('maintenance') is not False
                or status.get('needsDbUpgrade') is not False):
            diagnostic('Nextcloud installation or database not ready')
            return 'skipped'
        # A new or migrated installation may not yet have a stored mode.
        # The supported idempotent setter must run before reading it.
        with phase('select cron mode', diagnostic):
            subprocess.run([*php,'/var/www/html/occ','background:cron'],check=True,timeout=20,stdout=subprocess.DEVNULL)
        with phase('verify cron mode', diagnostic):
            mode=subprocess.check_output([*php,'/var/www/html/occ','config:app:get','core','backgroundjobs_mode'],timeout=20).decode().strip()
            if mode!='cron':
                raise RuntimeError('Nextcloud cron mode was not applied')
        with phase('execute background jobs', diagnostic):
            subprocess.run([*php,'-f','/var/www/html/cron.php'],check=True,timeout=210,stdout=subprocess.DEVNULL)
        return 'complete'


if __name__=='__main__':
    try:
        print(run(Path(sys.argv[1]).resolve(),lambda reason:print(reason,file=sys.stderr)))
    except (BlockingIOError,ValueError):
        # Contending with a backup or lifecycle operation is normal. Retry
        # on the next timer tick without starting or restarting any app.
        print('Nextcloud background job deferred')
    except (OSError,KeyError,RuntimeError,subprocess.SubprocessError):
        sys.exit('Nextcloud background job failed; retry scheduled')
