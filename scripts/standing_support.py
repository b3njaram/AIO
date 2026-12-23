#!/usr/bin/env python3
"""Standing administrative support, explicitly enabled by the local owner."""
import argparse, datetime as dt, json, os, pwd, re, signal, stat, subprocess, sys, tempfile, time
from pathlib import Path
from provision_ssh_support import ROOT, UNIT as LISTENER, USER, operator, key, wait_listener_ready
from host_update import atomic, secure
from maintenance_alerts import private_read

INSTANCE=Path('/srv/jobbi-data/laptop-test')
CHECKOUT=Path('/opt/jobbi-aio')
UNIT=Path('/etc/systemd/system/jobbi-standing-support.service')
MARKER=ROOT/'standing-enabled'
BACKUP=ROOT/'standing-backup'
SUDO=Path('/etc/sudoers.d/jobbi-standing-support')
CONFIG=ROOT/'sshd_config'
KEYS=ROOT/'authorized_keys'
SHELL=str(ROOT/'support-shell')

def enabled():
    try:
        secure(MARKER,stat.S_ISREG)
        return True
    except (OSError,ValueError):return False

def system(*args,check=True):
    return subprocess.run(['/usr/bin/systemctl',*args],check=check,timeout=30,
                          stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)

def running():
    return system('is-active','--quiet',UNIT.name,check=False).returncode==0

def stop_support_sessions():
    """Drain only the dedicated support account before changing its policy.

    PAM can move SSH sessions into logind scopes outside the sshd service.
    Stopping sshd alone therefore does not guarantee those sessions are gone.
    The caller must have withdrawn sudo before invoking this on revocation.
    """
    account=pwd.getpwnam(USER)
    if account.pw_uid==0 or account.pw_dir!='/nonexistent' or account.pw_shell not in (SHELL,'/bin/bash'):
        raise ValueError('Unexpected dedicated support account')
    system('stop',LISTENER.name)
    uid=str(account.pw_uid)
    def logged_in():
        result=subprocess.run(['/usr/bin/loginctl','list-users','--no-legend','--no-pager'],
                              check=True,timeout=10,stdout=subprocess.PIPE,text=True)
        return any(line.split()[:1]==[uid] for line in result.stdout.splitlines())
    if logged_in():
        result=subprocess.run(['/usr/bin/loginctl','terminate-user',uid],
                              check=False,timeout=15)
        # The last session may have exited between listing and termination.
        if result.returncode and logged_in():
            raise ValueError('Could not terminate support login scopes')
    result=subprocess.run(['/usr/bin/pkill','-KILL','-u',uid],check=False,timeout=10)
    if result.returncode not in (0,1):
        raise ValueError('Could not terminate support processes')
    deadline=time.monotonic()+35
    while logged_in():
        if time.monotonic()>=deadline:
            raise ValueError('Support login scopes did not drain; listener remains stopped')
        time.sleep(0.25)

def replace_policy(config,keys):
    if config.count('PermitTTY no\n')!=1 or config.count('ForceCommand '+str(ROOT/'report.sh')+'\n')!=1:
        raise ValueError('Unexpected diagnostic listener policy')
    if 'Subsystem ' in config or 'PermitTTY yes' in config:raise ValueError('Unexpected listener policy')
    lines=keys.strip().splitlines()
    if len(lines)!=1 or not lines[0].startswith('restrict '):raise ValueError('Unexpected technician key')
    tech=key(lines[0][len('restrict '):])
    config=config.replace('PermitTTY no\n','PermitTTY yes\n').replace('ForceCommand '+str(ROOT/'report.sh')+'\n','')
    return config+'Subsystem sftp internal-sftp\n','restrict,pty '+tech+'\n'

def write_keys(data):
    group=pwd.getpwnam(USER).pw_gid
    atomic(KEYS,data,0o640)
    os.chown(KEYS,0,group)

def validate_local(instance):
    if os.geteuid()!=0 or instance!=INSTANCE:raise ValueError('Local dedicated appliance required')
    u=operator(instance)
    if not re.fullmatch(r'[a-z_][a-z0-9_-]{0,31}',u.pw_name):raise ValueError('Invalid operator')
    import ssh_support
    c=ssh_support.validate(private_read(instance/ssh_support.CONFIG,u.pw_uid))
    a=private_read(instance/'.fleet-agent.json',u.pw_uid)
    if c.get('transport')!='cloudflare' or c['support_user']!=USER or a.get('state')!='enabled':
        raise ValueError('Verified Cloudflare assignment and Fleet enrollment required')
    # Verify the unprivileged process can use its private files and fixed proxy.
    subprocess.run(['/usr/sbin/runuser','-u',u.pw_name,'--','/usr/bin/python3',str(CHECKOUT/'scripts/standing_support.py'),'probe'],check=True,timeout=10)
    return u

def enable(instance=INSTANCE):
    u=validate_local(instance)
    # Local CLI and broker share the same guard against overlapping workers.
    status=subprocess.run(['/usr/sbin/runuser','-u',u.pw_name,'--','/usr/bin/python3','-c',
        'import ssh_support; raise SystemExit(1 if ssh_support.unit_active() else 0)'],
        cwd=CHECKOUT/'scripts',stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10)
    if status.returncode!=0:raise ValueError('End the temporary session first')
    if any(p.exists() or p.is_symlink() for p in (MARKER,BACKUP,SUDO,UNIT)):
        raise ValueError('Existing standing configuration; revoke or inspect before retry')
    for p in (CONFIG,KEYS,LISTENER):secure(p,stat.S_ISREG)
    account=pwd.getpwnam(USER)
    if account.pw_shell!=SHELL or account.pw_dir!='/nonexistent' or account.pw_uid==0:
        raise ValueError('Unexpected diagnostic account')
    if os.getgrouplist(USER,account.pw_gid)!=[account.pw_gid]:raise ValueError('Unexpected support groups')
    old_cfg=CONFIG.read_bytes();old_keys=KEYS.read_bytes()
    cfg,keys=replace_policy(old_cfg.decode(),old_keys.decode())
    BACKUP.mkdir(mode=0o700)
    atomic(BACKUP/'sshd_config',old_cfg)
    atomic(BACKUP/'authorized_keys',old_keys)
    atomic(MARKER,b'owner-authorized full administrator access\n',0o644)
    try:
        stop_support_sessions()
        atomic(CONFIG,cfg.encode())
        write_keys(keys.encode())
        subprocess.run(['/usr/sbin/usermod','--shell','/bin/bash',USER],check=True,timeout=15)
        atomic(SUDO,(USER+' ALL=(ALL:ALL) NOPASSWD: ALL\n').encode(),0o440)
        subprocess.run(['/usr/sbin/visudo','-cf',str(SUDO)],check=True,timeout=10)
        subprocess.run(['/usr/sbin/visudo','-c'],check=True,timeout=10)
        subprocess.run(['/usr/sbin/sshd','-t','-f',str(CONFIG)],check=True,timeout=10)
        unit=f"""[Unit]
Description=Owner-authorized standing JobbiSoft administrator relay
After=network-online.target {LISTENER.name}
Wants=network-online.target
Requires={LISTENER.name}
RequiresMountsFor={INSTANCE}
[Service]
Type=simple
User={u.pw_name}
UMask=0077
ExecStart=/usr/bin/python3 {CHECKOUT}/scripts/standing_support.py worker
Restart=on-failure
RestartSec=30
KillMode=control-group
TimeoutStopSec=20
NoNewPrivileges=true
[Install]
WantedBy=multi-user.target
"""
        atomic(UNIT,unit.encode(),0o644)
        system('daemon-reload')
        system('start',LISTENER.name)
        wait_listener_ready()
        system('enable','--now',UNIT.name)
    except BaseException:
        disable()
        raise

def disable():
    if os.geteuid()!=0:raise ValueError('Local administrator required')
    if not enabled():raise ValueError('No standing authorization; inspect partial records locally')
    secure(BACKUP,stat.S_ISDIR)
    for p in (BACKUP/'sshd_config',BACKUP/'authorized_keys'):secure(p,stat.S_ISREG)
    # Withdraw new privilege first, then terminate the managed tunnel/listener.
    if SUDO.exists() or SUDO.is_symlink():
        secure(SUDO,stat.S_ISREG);SUDO.unlink()
    if UNIT.exists() or UNIT.is_symlink():
        secure(UNIT,stat.S_ISREG)
        system('disable','--now',UNIT.name)
        UNIT.unlink()
        system('daemon-reload')
    stop_support_sessions()
    subprocess.run(['/usr/sbin/usermod','--shell',SHELL,USER],check=True,timeout=15)
    atomic(CONFIG,(BACKUP/'sshd_config').read_bytes())
    write_keys((BACKUP/'authorized_keys').read_bytes())
    subprocess.run(['/usr/sbin/sshd','-t','-f',str(CONFIG)],check=True,timeout=10)
    system('start',LISTENER.name)
    wait_listener_ready()
    MARKER.unlink()
    for p in (BACKUP/'sshd_config',BACKUP/'authorized_keys'):p.unlink()
    BACKUP.rmdir()

def reconnect():
    """Retry the fixed relay only under existing local standing consent."""
    if os.geteuid()!=0 or not enabled():raise ValueError('Standing authorization required')
    secure(UNIT,stat.S_ISREG)
    secure(LISTENER,stat.S_ISREG)
    # The caller explicitly requested a reconnect. Preserve the enrolled
    # identity, listener policy, user account, keys and owner authorization.
    system('reset-failed',UNIT.name,LISTENER.name)
    system('--no-block','restart',UNIT.name)


def probe():
    import ssh_support, fleet_agent
    c=ssh_support.configured(INSTANCE)
    a=fleet_agent.read(INSTANCE)
    if not c or c.get('transport')!='cloudflare' or c['support_user']!=USER or not a or a['state']!='enabled':
        raise ValueError('Standing relay configuration unavailable')
    return c,ssh_support.command(INSTANCE,c)

def worker():
    import ssh_support, fleet_agent
    if os.geteuid()==0 or not enabled():raise ValueError('Standing authorization required')
    print('Standing relay: checking local configuration and pinned client',flush=True)
    c,argv=probe()
    # A current authenticated Fleet report is required before opening access.
    def renew():
        if not enabled():raise ValueError('Standing authorization withdrawn')
        a=fleet_agent.read(INSTANCE)
        if not a or a['state']!='enabled':raise ValueError('Fleet enrollment withdrawn')
        ssh_support.report(INSTANCE,c,True,(ssh_support.now()+dt.timedelta(minutes=8)).isoformat(),mode='admin')
    # Confirm eligibility over the authenticated enrollment channel before
    # initiating the tunnel. Only report it online after sshd accepts -R.
    print('Standing relay: checking authenticated Fleet enrollment',flush=True)
    ssh_support.guided_request(INSTANCE,'status')
    child=None
    heartbeat=INSTANCE/'.standing-relay-health.json'
    def stop(signum,frame):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM,stop)
    signal.signal(signal.SIGINT,stop)
    with tempfile.TemporaryDirectory(prefix='jobbi-support-',dir='/tmp') as tmp:
        socket=Path(tmp)/'control'
        at=argv.index('-R')
        forward=argv[at+1]
        destination=argv[-1]
        master=[*argv[:at],'-M','-S',str(socket),destination]
        control=['/usr/bin/ssh','-F','/dev/null','-S',str(socket)]
        try:
            heartbeat.unlink(missing_ok=True)
            print('Standing relay: connecting using existing verified host keys',flush=True)
            child=subprocess.Popen(master,stdin=subprocess.DEVNULL)
            deadline=time.monotonic()+45
            while not socket.exists():
                if child.poll() is not None or time.monotonic()>=deadline:raise ValueError('Relay handshake failed')
                time.sleep(0.5)
            print('Standing relay: requesting assigned reverse port',flush=True)
            subprocess.run([*control,'-O','forward','-R',forward,destination],check=True,timeout=15,stdin=subprocess.DEVNULL)
            def online():
                subprocess.run([*control,'-O','check',destination],check=True,timeout=10,
                               stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                renew()
                atomic(heartbeat,json.dumps({'boot':Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
                    'at':time.time()}).encode())
            online()
            print('Standing relay: reverse forward confirmed and Fleet notified',flush=True)
            deadline=time.monotonic()+120
            while child.poll() is None:
                time.sleep(2)
                if not enabled():return
                if time.monotonic()>=deadline:
                    online();deadline=time.monotonic()+120
            raise ValueError('Relay disconnected')
        finally:
            heartbeat.unlink(missing_ok=True)
            if child is not None and child.poll() is None:
                child.terminate()
                try:child.wait(timeout=5)
                except subprocess.TimeoutExpired:child.kill();child.wait(timeout=5)
            try:ssh_support.report(INSTANCE,c,False)
            except Exception:pass

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=['enable','disable','probe','worker','status'])
    p.add_argument('--confirm',action='store_true')
    a=p.parse_args()
    if a.action=='probe':probe()
    elif a.action=='worker':worker()
    elif a.action=='status':print('authorized' if enabled() else 'disabled')
    elif a.action=='disable':disable()
    elif a.confirm:enable()
    else:p.error('Explicit standing full administrator authorization required')
if __name__=='__main__':
    try:main()
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as exc:
        sys.exit('Standing support stopped: '+type(exc).__name__)
