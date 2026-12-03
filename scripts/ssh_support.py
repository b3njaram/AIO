"""Customer-initiated, bounded OpenSSH relay session; never accepts remote commands."""
import datetime as dt, fcntl, http.client, json, os, re, stat, subprocess
from pathlib import Path
import fleet_agent
from maintenance_alerts import atomic, private_read
UNIT='jobbi-ssh-support.service'
CONFIG='.ssh-support-config.json'
STATE='.ssh-support-state.json'
LOCAL_PORT=17995
MAX_MINUTES=60
def now():return dt.datetime.now(dt.timezone.utc)
def private_file(p):
    s=p.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.getuid() or s.st_mode&0o077:raise ValueError('Use private operator-owned SSH files')
    return p
def validate(c):
    if not isinstance(c,dict) or set(c)!={'relay','relay_user','relay_port','forward_port','support_user'}:raise ValueError('Invalid relay configuration')
    if not isinstance(c['relay'],str) or not re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]{1,250})',c['relay']) or '..' in c['relay']:raise ValueError('Invalid relay host')
    for k in ('relay_user','support_user'):
        if not isinstance(c[k],str) or not re.fullmatch(r'[a-z_][a-z0-9_-]{0,31}',c[k]) or c[k]=='root':raise ValueError('Use a dedicated non-root account')
    if type(c['relay_port']) is not int or not 1<=c['relay_port']<=65535 or type(c['forward_port']) is not int or not 20000<=c['forward_port']<=59999:raise ValueError('Invalid relay port')
    return c
def files(i):
    return private_file(i/'.ssh-support-key'),private_file(i/'.ssh-support-known-hosts')
def configured(i):
    try:
        c=validate(private_read(i/CONFIG,os.getuid()));files(i);return c
    except (OSError,ValueError,KeyError,TypeError):return None
def command(i,c):
    key,known=files(i)
    return ['/usr/bin/ssh','-F','/dev/null','-N','-T','-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(known),'-o','GlobalKnownHostsFile=/dev/null','-o','UpdateHostKeys=no','-o','ForwardAgent=no','-o','ForwardX11=no','-o','ExitOnForwardFailure=yes','-o','ConnectTimeout=15','-o','ServerAliveInterval=15','-o','ServerAliveCountMax=2','-i',str(key),'-p',str(c['relay_port']),'-R',f"127.0.0.1:{c['forward_port']}:127.0.0.1:{LOCAL_PORT}",c['relay_user']+'@'+c['relay']]
def user_bus():
    runtime='/run/user/'+str(os.getuid())
    return {**os.environ,'XDG_RUNTIME_DIR':runtime,'DBUS_SESSION_BUS_ADDRESS':'unix:path='+runtime+'/bus'}
def unit_active():
    return subprocess.run(['systemctl','--user','is-active','--quiet',UNIT],env=user_bus(),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5).returncode==0
def stop_unit():
    subprocess.run(['systemctl','--user','stop',UNIT],env=user_bus(),check=True,timeout=20)
    if unit_active():raise ValueError('Support session did not stop')
def state(i):
    c=configured(i)
    if unit_active():
        try:s=private_read(i/STATE,os.getuid());expires=s['expires']
        except (OSError,ValueError,KeyError,TypeError):expires=None
        return {'state':'active','relay':c['relay'] if c else None,'expires':expires}
    return {'state':'ready','relay':c['relay']} if c else {'state':'not_configured'}
def report(i,c,active,expires=None):
    a=fleet_agent.read(i)
    if not a or a['state']!='enabled':raise ValueError('Enroll with Fleet first')
    data={'id':a['id'],'state':'active' if active else 'closed'}
    if active:data.update(relay=c['relay'],relay_port=c['relay_port'],forward_port=c['forward_port'],support_user=c['support_user'],expires=expires)
    fleet_agent.request('/v1/agent/ssh-support',a['token'],data)
def audit(i,event):
    fd=os.open(i/'.ssh-support-audit.jsonl',os.O_WRONLY|os.O_APPEND|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
    with os.fdopen(fd,'a') as out:
        s=os.fstat(out.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.getuid() or s.st_mode&0o077:raise ValueError('Unsafe audit file')
        out.write(json.dumps({'at':now().isoformat(),'event':event})+'\n')
def operate(i,q):
    fleet_agent.identity(i)
    if q=={'action':'status'}:return state(i)
    with (i/'.ssh-support.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        c=configured(i)
        if q=={'action':'stop'}:
            stop_unit()
            (i/STATE).unlink(missing_ok=True)
            audit(i,'stopped')
            try:report(i,c,False)
            except (OSError,ValueError,KeyError,TypeError,http.client.HTTPException):pass
            return state(i)
        if not isinstance(q,dict) or set(q)!={'action','minutes','consent'} or q['action']!='start' or q['consent'] is not True or type(q['minutes']) is not int or not 5<=q['minutes']<=MAX_MINUTES:raise ValueError('Explicit temporary support approval required')
        if not c:raise ValueError('Relay is not provisioned')
        if unit_active():raise ValueError('Support session already active')
        a=fleet_agent.read(i)
        if not a or a['state']!='enabled':raise ValueError('Enroll with Fleet first')
        # Separate loopback-only support SSH server, never forward general LAN SSH.
        # The owner must provision its public-key-only policy before granting access.
        import socket
        with socket.create_connection(('127.0.0.1',LOCAL_PORT),timeout=3) as sock:
            if not sock.recv(64).startswith(b'SSH-'):raise ValueError('Support SSH server unavailable')
        expires=(now()+dt.timedelta(minutes=q['minutes'])).isoformat()
        audit(i,'customer_approved')
        try:
            subprocess.run(['systemd-run','--user','--unit='+UNIT,'--collect','--property=Type=exec','--property=RuntimeMaxSec='+str(q['minutes']*60)+'s','--property=KillMode=control-group','--property=Restart=no','--property=TimeoutStopSec=5s','--',*command(i,c)],env=user_bus(),check=True,timeout=15,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            if not unit_active():raise ValueError('SSH worker failed to start')
            atomic(i/STATE,{'expires':expires})
            report(i,c,True,expires)
        except BaseException:
            try:stop_unit()
            finally:(i/STATE).unlink(missing_ok=True)
            raise
        audit(i,'started')
        return state(i)
