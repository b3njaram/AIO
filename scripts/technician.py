#!/usr/bin/env python3
"""Local administrator's supported JobbiSoft maintenance command."""
import argparse, fcntl, getpass, json, os, re, stat, subprocess, sys, uuid
from pathlib import Path

ROOT=Path('/opt/jobbi-aio')
ANCHOR=Path('/srv/jobbi-data/laptop-test')
GROUPS=('home','music','movies','photos','files','passwords','tasks','dns','monitor','soulseek','invidious')
ACTIONS={'install':'install-service','resume-install':'resume-service-install','pause-install':'pause-service-install',
    'retire':'retire-service','restore-service':'restore-service','uninstall':'uninstall-service','reinstall':'reinstall-service',
    'start':'start-application','stop':'stop-application'}
PENDING=('.upgrade-hold.json','.backup-running-services','.production-hold.json','.app-update-intent.json',
    '.service-install-pending.json','.service-provider-pending.json','.service-route-pending.json','.service-config-pending.json')

def preflight():
    from owner_recovery import operation_lock
    from active_instance import resolve
    from recovery_fs import lock_record
    from release_updates import pending
    if not ANCHOR.parent.is_mount():raise ValueError('Approved data volume not mounted')
    with operation_lock(ANCHOR):
        i=resolve(ANCHOR)
        with lock_record(i/'.backup.lock') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            if pending(ANCHOR) or any(os.path.lexists(i/n) for n in PENDING):
                raise ValueError('Resolve unfinished application work before reboot')
def worker(data):
    from owner_console import operate
    if not ANCHOR.parent.is_mount():raise ValueError('Approved data volume not mounted')
    if data=={'action':'technician-status'}:
        from active_instance import resolve
        from storage_manager import snapshot
        result={k:operate(ANCHOR,v) for k,v in (
            ('recovery',{'action':'recovery','request':{'operation':'status'}}),
            ('updates',{'action':'updates','request':{'action':'status'}}),
            ('host',{'action':'host_update_status'}),
            ('ssh',{'action':'ssh_support','request':{'action':'status'}}))}
        try:
            result['storage']=snapshot(resolve(ANCHOR))
            result['services']=operate(ANCHOR,{'action':'management','request':{'action':'service-catalog'}})
        except (OSError,ValueError,subprocess.SubprocessError):result['services']='Pending recovery; inspect recovery and updates above.'
        return result
    if data=={'action':'technician-resume-backup'}:
        from owner_recovery import operation_lock
        with operation_lock(ANCHOR):
            subprocess.run(['/bin/bash',str(ROOT/'scripts/backup.sh'),str(ANCHOR),'--resume'],check=True)
        return {'resumed':True}
    return operate(ANCHOR,data)
def request(a):
    op=a.command
    if op=='status':return {'action':'technician-status'}
    if op in ('check-updates','app-update','vendor-update','resume-update'):
        q={'action':{'check-updates':'check','app-update':'apply','vendor-update':'upstream','resume-update':'resume'}[op]}
        if op!='check-updates':q['consent']=True
        if op=='app-update':
            if not a.tag or not re.fullmatch(r'[A-Za-z0-9_.-]{1,128}',a.tag):raise ValueError('Exact release tag required')
            q['tag']=a.tag
            if a.group:q['group']=a.group
        if op=='vendor-update':q['group']=a.group
        return {'action':'updates','request':q}
    if op=='resume-backup':return {'action':'technician-resume-backup'}
    if op in ('backup','rollback-cutover'):
        return {'action':'recovery','request':{'operation':'backup' if op=='backup' else 'rollback','consent':True}}
    if op in ('recover-route','recover-config'):
        return {'action':'management','request':{'action':'recover-service-route' if op=='recover-route' else 'recover-service-configuration','consent':True}}
    if op in ACTIONS:
        if not a.group:raise ValueError('Select an application group')
        q={'action':ACTIONS[op],'group':a.group,'consent':True}
        if op in ('install','resume-install'):
            q['dns_password']=getpass.getpass('DNS admin password (blank only if already set): ') if a.group=='dns' else ''
            if a.group=='soulseek' and op=='install':
                q.update(network_username=input('Soulseek username: '),network_password=getpass.getpass('Soulseek password: '))
        return {'action':'management','request':q}
    raise ValueError('Unsupported maintenance operation')
def install_cli():
    import host_update as h, host_update_guard as guard
    h.secure(ROOT, stat.S_ISDIR)
    h.secure(ROOT/'scripts/technician.py',stat.S_ISREG)
    guard.install()
    import storage_pool
    storage_pool.install()
    h.atomic(Path('/usr/local/bin/jobbi-maintain'),b'#!/bin/sh\nexec /usr/bin/python3 /opt/jobbi-aio/scripts/technician.py "$@"\n',0o755)
def failure(e,data):
    # Validation errors contain actionable preflight conditions. Do not dump
    # subprocess arguments or request passwords into the permanent journal.
    message=str(e)[:500] if isinstance(e,ValueError) else type(e).__name__
    request=data.get('request',{}) if isinstance(data,dict) else {}
    for k in ('password','dns_password','network_password'):
        secret=request.get(k)
        if isinstance(secret,str) and secret:message=message.replace(secret,'[redacted]')
    return 'Maintenance stopped: '+message+'; inspect Owner Tools and the saved transaction state.'
def read_only_report(data):
    # The foreground CLI never needs arbitrary owner-console actions such
    # as retrieving provider credentials. Select only fixed status queries.
    if data=={'action':'technician-status'}:
        result=worker({'action':'technician-status'})
    elif data=={'action':'updates','request':{'action':'check'}}:
        result=worker({'action':'updates','request':{'action':'check'}})
    else:
        raise ValueError('Only status and update checks are available in the foreground')
    return public_report(result)

def public_report(value):
    """Project diagnostics onto non-credential status fields, not raw API results."""
    fields={'recovery','updates','host','ssh','storage','services','groups','sources','plan',
            'job','cutover','redundancy','state','phase','status','configured','pending',
            'running','operation_running','trust_configured','package_available','total_bytes',
            'free_bytes','expected','missing','level','sync_action','filesystem','id',
            'installed','latest','newer','available','enabled','disabled','uninstalled','listed',
            'vendor_state','account','last_attempt','last_success','tag','version','route_pending',
            'config_pending','provider_pending'}
    if isinstance(value,dict):
        return {k:public_report(v) for k,v in value.items() if k in fields}
    if isinstance(value,list):
        return [public_report(v) for v in value]
    if isinstance(value,(bool,int,float)) or value is None:return value
    # Strings in error/detail fields could contain credentials or URLs.
    # Keep only short enum-like status and exact revision/version identifiers.
    if isinstance(value,str) and re.fullmatch(r'(?:[a-z][a-z0-9_-]{0,30}|[0-9a-f]{40}|v?[0-9]+(?:\.[0-9]+){1,3}|jobbi-home-v[0-9]+(?:\.[0-9]+){2})',value):
        return value
    return '[see Owner Tools]'

def main():
    if sys.argv[1:]==['--preflight']:preflight();return
    if sys.argv[1:]==['--worker']:
        # The root dispatcher switches to the original appliance operator.
        if os.geteuid()==0:raise ValueError('Original operator required')
        data=json.load(sys.stdin)
        try:print(json.dumps(read_only_report(data),indent=2))
        except (OSError,ValueError,KeyError,subprocess.SubprocessError):sys.exit('Status request stopped. Inspect Owner Tools for details.')
        return
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('command',choices=('install-cli','status','check-updates','app-update','vendor-update','resume-update','backup','rollback-cutover','resume-backup','recover-route','recover-config','network-try','registry-login','registry-logout','github-login','github-logout',*ACTIONS))
    p.add_argument('--registry',choices=('ghcr.io','docker.io','quay.io'),default='ghcr.io');p.add_argument('--group',choices=GROUPS);p.add_argument('--tag');p.add_argument('--confirm',action='store_true');a=p.parse_args()
    if os.geteuid()!=0:p.error('Run with sudo from the authorized admin terminal')
    if a.command=='install-cli':install_cli();return
    from provision_ssh_support import operator
    u=operator(ANCHOR)
    if a.command not in ('status','check-updates') and not a.confirm:p.error('Confirm maintenance action and possible downtime with --confirm')
    if a.command=='network-try':
        if not sys.stdin.isatty():p.error('Use an interactive terminal; unconfirmed changes roll back')
        subprocess.run(['/usr/sbin/netplan','try','--timeout','120'],check=True);return
    prefix=['/usr/sbin/runuser','-u',u.pw_name,'--']
    if a.command in ('registry-login','registry-logout'):
        if a.command=='registry-login':
            name=input('Registry username: ').strip()
            secret=getpass.getpass('Read-only registry token: ')
            subprocess.run([*prefix,'/usr/bin/docker','login',a.registry,'--username',name,'--password-stdin'],input=(secret+'\n').encode(),check=True)
        else:subprocess.run([*prefix,'/usr/bin/docker','logout',a.registry],check=True)
        return
    if a.command in ('github-login','github-logout'):
        command='store' if a.command=='github-login' else 'remove'
        secret=getpass.getpass('Fine-grained read-only GitHub token: ') if command=='store' else ''
        subprocess.run([*prefix,'/usr/bin/python3',str(ROOT/'scripts/update_credentials.py'),command],input=secret.encode(),check=True)
        return
    payload=json.dumps(request(a)).encode()
    python=['/usr/bin/python3',str(ROOT/'scripts/technician.py'),'--worker']
    if a.command in ('status','check-updates'):
        subprocess.run(['/usr/sbin/runuser','-u',u.pw_name,'--',*python],input=payload,check=True);return
    # Pipe the request straight to the service. systemd-run --pipe stays
    # attached, so instead use a private root-prepared file under /run and
    # transfer ownership to the operator; the worker removes it before acting.
    job='jobbi-technician-'+uuid.uuid4().hex[:12]
    directory=Path('/run')/job
    directory.mkdir(mode=0o700);path=directory/'request.json'
    try:
        path.write_bytes(payload);path.chmod(0o600)
        os.chown(path,u.pw_uid,u.pw_gid);os.chown(directory,u.pw_uid,u.pw_gid)
        subprocess.run(['/usr/bin/systemd-run','--unit='+job,'--collect','--no-block',
            '--uid='+str(u.pw_uid),'--gid='+str(u.pw_gid),'--setenv=HOME='+u.pw_dir,
            '--property=RuntimeDirectory='+job,'--property=RuntimeDirectoryMode=0700',
            '--property=UMask=0077','--property=Type=oneshot','--property=TimeoutStartSec=infinity',
            '/usr/bin/python3',str(ROOT/'scripts/technician.py'),'--job',str(path)],check=True)
    except BaseException:
        path.unlink(missing_ok=True)
        if directory.exists():directory.rmdir()
        raise
    print('Started '+job+'\nFollow: sudo journalctl -fu '+job)
def run_job():
    path=Path(sys.argv[2])
    if os.geteuid()==0 or not re.fullmatch(r'/run/jobbi-technician-[a-f0-9]{12}/request\.json',str(path)):
        raise ValueError('Invalid technician job')
    from maintenance_alerts import private_read
    data=private_read(path,os.getuid())
    # systemd removes the private runtime directory at service termination.
    path.unlink()
    try:
        worker(data)
        print('Maintenance completed. Run sudo jobbi-maintain status for current state.')
    except (OSError,ValueError,KeyError,subprocess.SubprocessError) as e:
        sys.exit(failure(e,data))
if __name__=='__main__':
    try:
        if len(sys.argv)==3 and sys.argv[1]=='--job':run_job()
        else:main()
    except (OSError,ValueError,KeyError,subprocess.SubprocessError) as e:sys.exit('Maintenance stopped: '+str(e))
