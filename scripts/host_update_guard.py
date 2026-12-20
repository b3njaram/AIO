#!/usr/bin/env python3
"""Stable, opt-in watchdog for signed management checkout activation (not app data)."""
import argparse, fcntl, json, os, pwd, stat, subprocess, sys, time, urllib.request
from pathlib import Path
import host_update as h

ANCHOR=Path('/srv/jobbi-data/laptop-test')
BOOT=Path('/proc/sys/kernel/random/boot_id')
GUARD=h.BOOTSTRAP.with_name('host_update_guard.py')
UNIT=Path('/etc/systemd/system/jobbi-host-update-guard.service')
TIMER=UNIT.with_suffix('.timer')
RECORD=h.STATE/'guard.json'
UNITS=('jobbi-owner-console.service','jobbi-backup-drive.service')
def boot_id():return BOOT.read_text().strip()
def save(d):h.atomic(RECORD,json.dumps(d).encode())
def record():
    if not RECORD.exists():return None
    h.secure(RECORD,stat.S_ISREG)
    return json.loads(RECORD.read_text())
def system(*args):return subprocess.run(['/usr/bin/systemctl',*args],timeout=30,check=True)
def active(name):
    return subprocess.run(['/usr/bin/systemctl','is-active','--quiet',name],timeout=10).returncode==0
def healthy(units):
    try:
        if not all(active(u) for u in units):return False
        with urllib.request.urlopen('http://127.0.0.1:18093/healthz',timeout=4) as r:
            return r.status==200 and r.read(8)==b'ok'
    except (OSError,subprocess.SubprocessError):return False
def preflight():
    # Run application-state checks as the original operator, never root.
    u=pwd.getpwuid(ANCHOR.stat().st_uid)
    if u.pw_uid==0:raise ValueError('Original operator required')
    subprocess.run(['/usr/sbin/runuser','-u',u.pw_name,'--','/usr/bin/python3',
        str(h.ROOT/'scripts/technician.py'),'--preflight'],check=True,timeout=30)
def reboot():system('--no-block','reboot')
def activate():
    d=h.state()
    if d['phase']!='staged' or h.revision(h.ROOT)!=d['base'] or h.revision(h.slot(d['sequence']))!=d['target']:
        raise ValueError('Exact staged release required')
    old=record()
    if old and old['phase'] in ('armed','rollback') and old['sequence']!=d['sequence']:
        raise ValueError('Prior guarded activation requires review')
    preflight()
    units=list(UNITS)
    if not healthy(units):raise ValueError('Existing management services must be healthy before activating')
    if not active(TIMER.name):raise ValueError('Install and start the guard timer first')
    save({'phase':'armed','sequence':d['sequence'],'base':d['base'],'target':d['target'],
          'boot':boot_id(),'units':units,'first_check':None,'healthy_since':None})
    reboot()
def tick():
    g=record()
    if not g or g['phase'] not in ('armed','rollback'):return
    d=h.state();boot=boot_id()
    if any(d.get(k)!=g[k] for k in ('sequence','base','target')):
        save({**g,'phase':'review'});return
    if g['phase']=='rollback':
        if d['phase']=='rolled_back' and h.revision(h.ROOT)==g['base']:
            save({**g,'phase':'rolled_back'});return
        if d['phase']=='rolling_back' and boot==g['rollback_boot']:
            reboot();return
        save({**g,'phase':'review'});return
    if boot==g['boot']:return
    if d['phase']=='rolling_back': # interrupted after durable rollback intent
        save({**g,'phase':'rollback','rollback_boot':boot});reboot();return
    if d['phase']!='installed' or h.revision(h.ROOT)!=g['target']:
        save({**g,'phase':'review'});return
    now=time.monotonic()
    if g.get('check_boot')!=boot:
        g.update(check_boot=boot,first_check=now,healthy_since=None)
    if healthy(g['units']):
        if g['healthy_since'] is None:g['healthy_since']=now
        if now-g['healthy_since']>=60:
            save({**g,'phase':'healthy'});return
    else:g['healthy_since']=None
    if now-g['first_check']>=600:
        # This rollback only swaps signed host code, never application data.
        # WAN failure alone is not a reason to revert management software.
        h.rollback()
        save({**g,'phase':'rollback','rollback_boot':boot});reboot()
    else:save(g)
def install():
    h.secure(h.ROOT,stat.S_ISDIR);h.secure(h.BOOTSTRAP,stat.S_ISREG)
    h.secure(Path(__file__),stat.S_ISREG)
    if not GUARD.exists():h.atomic(GUARD,Path(__file__).read_bytes(),0o644)
    else:h.secure(GUARD,stat.S_ISREG)
    for path,content in (
        (UNIT,'[Unit]\nDescription=Verify signed JobbiSoft host activation\nAfter=network-online.target\n[Service]\nType=oneshot\nExecStart=/usr/bin/python3 '+str(GUARD)+' tick\n'),
        (TIMER,'[Unit]\nDescription=JobbiSoft host activation watchdog\n[Timer]\nOnBootSec=180s\nOnUnitInactiveSec=60s\n[Install]\nWantedBy=timers.target\n')):
        if path.exists() or path.is_symlink():
            h.secure(path,stat.S_ISREG)
            if path.read_text()!=content:raise ValueError('Existing guard unit differs')
        else:h.atomic(path,content.encode(),0o644)
    system('daemon-reload');system('enable','--now',TIMER.name)
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=('install','activate','tick','status'));a=p.parse_args()
    if os.geteuid()!=0:p.error('Local administrator required')
    if a.action=='install':install();return
    h.secure(h.STATE,stat.S_ISDIR)
    with (h.STATE/'lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if a.action=='activate':activate()
        elif a.action=='tick':tick()
        else:print(json.dumps(record() or {'phase':'idle'},indent=2))
if __name__=='__main__':
    try:main()
    except (OSError,ValueError,KeyError,subprocess.SubprocessError) as exc:sys.exit('Host guard: '+str(exc))
