#!/usr/bin/env python3
"""Local provisioning for opt-in SSH support on a dedicated installed appliance.

No customer passwords, root SSH or unrestricted command execution. Public
assignment is exchanged via a trusted channel, never auto-trusted from DNS.
"""
import argparse,base64,json,os,pwd,re,socket,stat,struct,subprocess,sys,time
from pathlib import Path
ROOT=Path('/etc/jobbi/ssh-support')
UNIT=Path('/etc/systemd/system/jobbi-support-listener.service')
USER='jobbi-support'
PORT=17995
ID=re.compile('[a-f0-9]{32}')
HOST=re.compile('[a-z0-9][a-z0-9.-]{1,250}')
def key(value):
    if not isinstance(value,str) or len(value)>256:raise ValueError('Invalid public key')
    parts=value.strip().split()
    if len(parts)<2 or parts[0]!='ssh-ed25519':raise ValueError('Use Ed25519 public keys')
    raw=base64.b64decode(parts[1],validate=True)
    prefix=struct.pack('>I',11)+b'ssh-ed25519'+struct.pack('>I',32)
    if len(raw)!=len(prefix)+32 or not raw.startswith(prefix):raise ValueError('Invalid public key')
    return 'ssh-ed25519 '+base64.b64encode(raw).decode()
def run(*args):
    subprocess.run(args,check=True,timeout=45,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
def directory(p,uid=0,mode=0o700):
    p.mkdir(mode=mode,parents=False,exist_ok=True)
    s=p.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid!=uid or s.st_mode&0o022:raise ValueError('Unsafe directory')
    if p in (ROOT,ROOT.parent):p.chmod(mode)
def write(p,data,mode=0o600,uid=None,gid=None):
    if mode not in (0o600, 0o640, 0o644, 0o750) or (uid is not None and mode != 0o600):
        raise ValueError('Unexpected SSH artifact permissions')
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'w') as out:
        out.write(data)
        out.flush()
        if gid is not None:os.fchown(out.fileno(),uid if uid is not None else -1,gid)
        os.fchmod(out.fileno(),mode)
        os.fsync(out.fileno())
def write_exact(p,data,mode=0o600,gid=None):
    # Idempotent only for byte-identical root-owned artifacts, never overwrite.
    if not p.exists() and not p.is_symlink():
        write(p,data,mode,gid=gid)
        return
    s=p.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_uid!=0 or stat.S_IMODE(s.st_mode)!=mode or (gid is not None and s.st_gid!=gid) or p.read_text()!=data:
        raise ValueError('Existing listener configuration differs; review locally')

def read_json(p):
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as inp:
        s=os.fstat(inp.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_size>16384:raise ValueError('Invalid public assignment')
        return json.load(inp)
def operator(instance):
    if not instance.is_absolute() or instance.resolve()!=instance:raise ValueError('Use exact installed instance')
    s=instance.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid==0 or s.st_mode&0o022:raise ValueError('Invalid operator directory')
    u=pwd.getpwuid(s.st_uid)
    e=dict(x.split('=',1) for x in (instance/'.env').read_text().splitlines() if '=' in x)
    if e.get('INSTANCE_DIR')!=str(instance) or e.get('OWNER_UID')!=str(u.pw_uid):raise ValueError('Invalid operator identity')
    return u
def ensure_host():
    directory(ROOT.parent,mode=0o755)
    directory(ROOT,mode=0o755)
    host=ROOT/'host_ed25519'
    if not host.exists():run('/usr/bin/ssh-keygen','-q','-t','ed25519','-N','','-f',str(host))
    if host.is_symlink() or host.stat().st_uid!=0 or host.stat().st_mode&0o077:raise ValueError('Invalid host key')
    return key((ROOT/'host_ed25519.pub').read_text())
def prepare(instance):
    u=operator(instance)
    # The enrollment record is operator-owned, read as that operator, not as root.
    from maintenance_alerts import private_read
    c=private_read(instance/'.fleet-agent.json',u.pw_uid)
    if c.get('state')!='enabled' or not isinstance(c.get('id'),str) or not ID.fullmatch(c['id']):raise ValueError('Enroll with Fleet first')
    p=instance/'.ssh-support-key'
    if not p.exists():
        run('/usr/sbin/runuser','-u',u.pw_name,'--','/usr/bin/ssh-keygen','-q','-t','ed25519','-N','','-f',str(p))
    s=p.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_uid!=u.pw_uid or s.st_mode&0o077:raise ValueError('Invalid client key')
    # Derive public key from private key with operator privileges; no private data printed.
    public=subprocess.check_output(['/usr/sbin/runuser','-u',u.pw_name,'--','/usr/bin/ssh-keygen','-y','-f',str(p)],text=True,timeout=15)
    return {'schema':1,'agent':c['id'],'relay_client_key':key(public),'appliance_host_key':ensure_host()}
def validate_assignment(d,p):
    required={'schema','agent','relay','relay_port','forward_port','relay_user','jump_user','support_user','relay_host_key','relay_client_key','appliance_host_key','technician_key'}
    if not isinstance(d,dict) or set(d) not in (required,required|{'transport'}) or d.get('transport','direct') not in ('direct','cloudflare') or d['schema']!=1 or d['agent']!=p['agent']:raise ValueError('Assignment identity mismatch')
    if not isinstance(d['relay'],str) or not HOST.fullmatch(d['relay']) or '..' in d['relay']:raise ValueError('Invalid relay host')
    if type(d['relay_port']) is not int or not 1024<=d['relay_port']<=65535 or type(d['forward_port']) is not int or not 20000<=d['forward_port']<=59999:raise ValueError('Invalid port')
    if d['relay_user']!='jbr_'+p['agent'][:24] or d['jump_user']!='jbj_'+p['agent'][:24] or d['support_user']!=USER:raise ValueError('Unexpected account assignment')
    for field in ('relay_client_key','appliance_host_key'):
        if key(d[field])!=p[field]:raise ValueError('Public key mismatch')
    key(d['relay_host_key']);key(d['technician_key'])
    return d
# /run is recreated on boot. The dedicated listener must not depend on
# Ubuntu's regular SSH service being started first.
RUNTIME_FIX = """[Service]
ExecStartPre=/usr/bin/install -d -m 0755 -o root -g root /run/sshd
RestartSec=5s
"""

def listener_unit():
    return f"""[Unit]
Description=JobbiSoft loopback-only SSH support listener
After=network.target
[Service]
Type=simple
ExecStart=/usr/sbin/sshd -D -e -f {ROOT/'sshd_config'}
Restart=on-failure
[Install]
WantedBy=multi-user.target
"""

def install_listener_runtime_fix():
    """Install the fixed startup prerequisite without replacing local policy."""
    dropin=UNIT.with_name(UNIT.name+'.d')
    directory(dropin,mode=0o755)
    path=dropin/'runtime.conf'
    created=not path.exists() and not path.is_symlink()
    write_exact(path,RUNTIME_FIX,0o644)
    return created

def service_state(command,name):
    return subprocess.run(['/usr/bin/systemctl',command,name],timeout=15,
                          stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True).stdout.strip()

def migrate_listener_boot():
    """Repair pre-fix installations after a signed checkout update.

    Only an existing, recognized listener is migrated. No account, key,
    authorization or service enablement is created by this compatibility hook.
    """
    if not UNIT.exists() and not UNIT.is_symlink():return
    s=UNIT.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_uid!=0 or s.st_mode&0o022 or UNIT.read_text()!=listener_unit():
        raise ValueError('Existing SSH listener unit differs; review locally')
    created=install_listener_runtime_fix()
    failed=service_state('is-failed',UNIT.name)=='failed'
    if not (created or failed):return
    run('/usr/bin/systemctl','daemon-reload')
    if service_state('is-enabled',UNIT.name)!='enabled':return
    if service_state('is-active',UNIT.name)=='active':return
    # Repair a failed cold boot, not a deliberate stop of an already-fixed unit.
    names=[UNIT.name]
    standing='jobbi-standing-support.service'
    if service_state('is-enabled',standing)=='enabled':names.append(standing)
    run('/usr/bin/systemctl','reset-failed',*names)
    run('/usr/bin/systemctl','--no-block','start',*names)

def wait_listener_ready(timeout=15):
    """A Type=simple unit can be active before OpenSSH binds its socket."""
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        if service_state('is-active',UNIT.name)=='active':
            try:
                with socket.create_connection(('127.0.0.1',PORT),timeout=1) as connection:
                    if connection.recv(256).startswith(b'SSH-2.0-OpenSSH'):
                        return
            except OSError:pass
        time.sleep(.2)
    raise ValueError('Support listener did not become ready')

def install_listener(tech_key):
    try:u=pwd.getpwnam(USER)
    except KeyError:
        run('/usr/sbin/useradd','--system','--no-create-home','--home-dir','/nonexistent','--shell','/usr/sbin/nologin',USER)
        u=pwd.getpwnam(USER)
    if u.pw_uid==0 or u.pw_shell not in ('/usr/sbin/nologin',str(ROOT/'support-shell')) or u.pw_dir!='/nonexistent' or os.getgrouplist(USER,u.pw_gid)!=[u.pw_gid]:raise ValueError('Existing support account differs')
    # A dedicated executable is the login shell. It ignores arguments and
    # runs only the fixed diagnostic, never a requested shell command.
    report=ROOT/'report.sh'
    body='#!/bin/sh\nprintf "JobbiSoft temporary support connection established\\n"\n/usr/bin/uptime\n/usr/bin/uname -r\n'
    if not report.exists():write(report,body,0o750,gid=u.pw_gid)
    elif report.is_symlink() or report.read_text()!=body or report.stat().st_uid!=0 or report.stat().st_mode&0o022:raise ValueError('Existing support command differs')
    # OpenSSH executes the login shell with -c; this shell ignores all arguments
    # and executes only the fixed diagnostic commands. It never evaluates input.
    shell=ROOT/'support-shell'
    script='#!/bin/sh\nexec /etc/jobbi/ssh-support/report.sh\n'
    if not shell.exists():write(shell,script,0o750,gid=u.pw_gid)
    elif shell.is_symlink() or shell.read_text()!=script or shell.stat().st_uid!=0 or shell.stat().st_mode&0o022:raise ValueError('Existing support shell differs')
    run('/usr/sbin/usermod','--shell',str(shell),USER)
    keys=ROOT/'authorized_keys'
    write_exact(keys,'restrict '+key(tech_key)+'\n',0o640,gid=u.pw_gid)
    cfg=ROOT/'sshd_config'
    config=f"""Port {PORT}
ListenAddress 127.0.0.1
HostKey {ROOT}/host_ed25519
PidFile /run/jobbi-support-listener.pid
AuthorizedKeysFile {keys}
AllowUsers {USER}
PermitRootLogin no
AuthenticationMethods publickey
PubkeyAuthentication yes
PasswordAuthentication no
KbdInteractiveAuthentication no
UsePAM yes
PermitTTY no
AllowTcpForwarding no
AllowAgentForwarding no
X11Forwarding no
PermitTunnel no
PermitUserRC no
PermitUserEnvironment no
StrictModes yes
ForceCommand {report}
LogLevel VERBOSE
"""
    write_exact(cfg,config)
    directory(Path('/run/sshd'),mode=0o755)
    run('/usr/sbin/sshd','-t','-f',str(cfg))
    write_exact(UNIT,listener_unit(),0o644)
    install_listener_runtime_fix()
    run('/usr/bin/systemctl','daemon-reload')
    run('/usr/bin/systemctl','enable','--now',UNIT.name)
    wait_listener_ready()
def apply(instance,assignment):
    u=operator(instance);p=prepare(instance);d=validate_assignment(assignment,p)
    cfg=instance/'.ssh-support-config.json';known=instance/'.ssh-support-known-hosts'
    if any(x.exists() or x.is_symlink() for x in (cfg,known,UNIT,ROOT/'authorized_keys',ROOT/'sshd_config')):raise ValueError('Existing support configuration: review locally before changing')
    install_listener(d['technician_key'])
    host='['+d['relay']+']:'+str(d['relay_port'])
    write(known,host+' '+key(d['relay_host_key'])+'\n',uid=u.pw_uid,gid=u.pw_gid)
    c={k:d[k] for k in ('relay','relay_user','relay_port','forward_port','support_user','transport') if k in d}
    write(cfg,json.dumps(c)+'\n',uid=u.pw_uid,gid=u.pw_gid)
    run('/usr/bin/loginctl','enable-linger',u.pw_name)
    return {'configured':True,'agent':p['agent'],'support':'customer-initiated only'}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('instance',type=Path);p.add_argument('action',choices=['prepare','apply']);p.add_argument('--assignment',type=Path);p.add_argument('--confirm',action='store_true');a=p.parse_args()
    if os.geteuid()!=0 or not a.confirm:p.error('Local root administrator and explicit --confirm required')
    os.umask(0o077)
    if a.action=='prepare' and not a.assignment:result=prepare(a.instance)
    elif a.action=='apply' and a.assignment:result=apply(a.instance,read_json(a.assignment))
    else:p.error('Invalid action')
    print(json.dumps(result,indent=2))
if __name__=='__main__':
    try:main()
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):sys.exit('Support provisioning stopped; inspect local configuration before retry.')
