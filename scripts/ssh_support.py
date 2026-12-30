"""Customer-initiated, bounded OpenSSH relay session; never accepts remote commands."""
import datetime as dt, fcntl, http.client, json, os, re, stat, subprocess, time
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
    required={'relay','relay_user','relay_port','forward_port','support_user'}
    if not isinstance(c,dict) or set(c) not in (required,required|{'transport'}) or c.get('transport','direct') not in ('direct','cloudflare'):raise ValueError('Invalid relay configuration')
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
    c=validate(c)
    proxy=[]
    if c.get('transport')=='cloudflare':
        # Fixed executable and validated literal DNS name. No interactive login,
        # arbitrary proxy command, or fallback to a publicly reachable SSH port.
        binary=Path('/usr/bin/cloudflared')
        if not binary.is_file():raise ValueError('Cloudflare SSH client not installed')
        proxy=['-o','ProxyCommand=/usr/bin/cloudflared access ssh --hostname '+c['relay']]
    return ['/usr/bin/ssh','-F','/dev/null','-N','-T','-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(known),'-o','GlobalKnownHostsFile=/dev/null','-o','UpdateHostKeys=no','-o','ForwardAgent=no','-o','ForwardX11=no','-o','ExitOnForwardFailure=yes','-o','ConnectTimeout=15',*proxy,'-o','ServerAliveInterval=15','-o','ServerAliveCountMax=2','-i',str(key),'-p',str(c['relay_port']),'-R',f"127.0.0.1:{c['forward_port']}:127.0.0.1:{LOCAL_PORT}",c['relay_user']+'@'+c['relay']]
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
    from standing_support import enabled, running
    if enabled():
        worker_running=running()
        verified=None
        if worker_running:
            try:
                h=private_read(i/'.standing-relay-health.json',os.getuid())
                if (h.get('boot')==Path('/proc/sys/kernel/random/boot_id').read_text().strip()
                        and type(h.get('at')) in (int,float) and 0<=time.time()-h['at']<=180):
                    verified=dt.datetime.fromtimestamp(h['at'],dt.timezone.utc).isoformat()
            except (OSError,ValueError,TypeError,KeyError):pass
        return {'state':'standing','relay':c['relay'] if c else None,'running':worker_running,
                'forward_confirmed':bool(verified),'last_confirmed':verified}
    if unit_active():
        try:s=private_read(i/STATE,os.getuid());expires=s['expires']
        except (OSError,ValueError,KeyError,TypeError):expires=None
        return {'state':'active','relay':c['relay'] if c else None,'expires':expires}
    return {'state':'ready','relay':c['relay']} if c else {'state':'not_configured'}
def report(i,c,active,expires=None,mode=None):
    a=fleet_agent.read(i)
    if not a or a['state']!='enabled':raise ValueError('Enroll with Fleet first')
    data={'id':a['id'],'state':'active' if active else 'closed'}
    if active:data.update(relay=c['relay'],relay_port=c['relay_port'],forward_port=c['forward_port'],support_user=c['support_user'],expires=expires)
    if active and mode is not None:data['mode']=mode
    fleet_agent.request('/v1/agent/ssh-support',a['token'],data)
def audit(i,event):
    fd=os.open(i/'.ssh-support-audit.jsonl',os.O_WRONLY|os.O_APPEND|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
    with os.fdopen(fd,'a') as out:
        s=os.fstat(out.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.getuid() or s.st_mode&0o077:raise ValueError('Unsafe audit file')
        out.write(json.dumps({'at':now().isoformat(),'event':event})+'\n')
def prepare_assignment(i):
    from backup_drive_client import call
    from provision_ssh_support import key
    a=fleet_agent.read(i)
    if not a or a['state']!='enabled':raise ValueError('Enroll with Fleet first')
    p=i/'.ssh-support-key'
    if not p.exists() and not p.is_symlink():
        subprocess.run(['/usr/bin/ssh-keygen','-q','-t','ed25519','-N','','-f',str(p)],check=True,timeout=15,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    private_file(p)
    public=subprocess.check_output(['/usr/bin/ssh-keygen','-y','-f',str(p)],text=True,timeout=10)
    host=call({'operation':'ssh-listener-prepare','consent':True})
    return {'schema':1,'agent':a['id'],'relay_client_key':key(public),'appliance_host_key':key(host['host_key'])}
def apply_assignment(i,assignment):
    from backup_drive_client import call
    from provision_ssh_support import key,validate_assignment,write
    from standing_support import enabled
    if unit_active() or enabled():raise ValueError('End active or standing support before setup')
    p=prepare_assignment(i);d=validate_assignment(assignment,p)
    known='['+d['relay']+']:'+str(d['relay_port'])+' '+key(d['relay_host_key'])+'\n'
    config={k:d[k] for k in ('relay','relay_user','relay_port','forward_port','support_user','transport') if k in d}
    # Verify any partial local files before the privileged operation.
    kpath=i/'.ssh-support-known-hosts';cpath=i/CONFIG
    if (kpath.exists() or kpath.is_symlink()) and private_file(kpath).read_text()!=known:raise ValueError('Existing relay host key differs')
    if (cpath.exists() or cpath.is_symlink()) and private_read(cpath,os.getuid())!=config:raise ValueError('Existing relay configuration differs')
    call({'operation':'ssh-listener-apply','consent':True,'technician_key':key(d['technician_key']),'host_key':p['appliance_host_key']})
    if not kpath.exists():write(kpath,known)
    if not cpath.exists():atomic(cpath,config)
    audit(i,'listener_provisioned')
    return state(i)

def guided_request(i,action,**fields):
    a=fleet_agent.read(i)
    if not a or a['state']!='enabled':raise ValueError('Enroll with Fleet first')
    return fleet_agent.request('/v1/agent/ssh-setup',a['token'],{'agent':a['id'],'action':action,**fields})

def guided_status(i):
    import base64,hashlib
    r=guided_request(i,'status')
    if not isinstance(r,dict) or r.get('phase') not in ('none','requested','prepared','assigned','configured','denied'):raise ValueError('Invalid Fleet setup status')
    d=r.get('assignment')
    out={k:r[k] for k in ('phase','request','message') if k in r}
    if d:
        from provision_ssh_support import key,validate_assignment
        if r['phase']=='assigned':validate_assignment(d,prepare_assignment(i))
        def fp(k):return 'SHA256:'+base64.b64encode(hashlib.sha256(base64.b64decode(key(d[k]).split()[1])).digest()).decode().rstrip('=')
        out.update(relay=d['relay'],port=d['forward_port'],fingerprints={k:fp(k) for k in ('relay_host_key','appliance_host_key','technician_key')},
                   digest=hashlib.sha256(json.dumps(d,sort_keys=True).encode()).hexdigest(),
                   verification='authenticated-assignment')
    return out

def guided(i,q):
    import hashlib,hmac
    action=q.get('action')
    if q=={'action':'guided-status'}:return guided_status(i)
    if q.get('consent') is not True or not isinstance(q.get('request'),str):raise ValueError('Explicit owner approval required')
    current=guided_request(i,'status')
    if current.get('request')!=q['request']:raise ValueError('Setup request changed; refresh')
    if action=='guided-prepare' and set(q)=={'action','request','consent'}:
        if current['phase'] not in ('requested','prepared'):raise ValueError('No pending key request; refresh')
        from standing_support import enabled
        if unit_active() or enabled():raise ValueError('End active or standing support first')
        guided_request(i,'prepare',request=q['request'],prepared=prepare_assignment(i))
    elif action=='guided-apply' and set(q)=={'action','request','digest','consent'}:
        if current['phase'] not in ('assigned','configured'):raise ValueError('Assignment not ready; refresh')
        d=current['assignment']
        digest=hashlib.sha256(json.dumps(d,sort_keys=True).encode()).hexdigest()
        if not isinstance(q['digest'],str) or not hmac.compare_digest(q['digest'],digest):raise ValueError('Assignment changed; review fingerprints again')
        apply_assignment(i,d)
        guided_request(i,'configured',request=q['request'])
    elif action=='guided-deny' and set(q)=={'action','request','consent'}:
        guided_request(i,'deny',request=q['request'])
    else:raise ValueError('Invalid guided setup action')
    return guided_status(i)

AUTO_CONSENT='.fleet-automatic-ssh.json'

def automatic_status(i):
    from fleet_maintenance import enrolled_identity
    from standing_support import enabled
    identity=enrolled_identity(i)
    try:record=private_read(i/AUTO_CONSENT,os.getuid())
    except FileNotFoundError:record=None
    return {'enrolled':bool(identity),'enabled':bool(identity and record=={'identity':identity}) or enabled()}

def automatic_settings(i,q):
    from fleet_maintenance import enrolled_identity
    if q=={'action':'automatic-status'}:return automatic_status(i)
    if set(q)!={'action','enabled','consent'} or q['action']!='automatic-consent' or type(q['enabled']) is not bool or q['consent'] is not True:
        raise ValueError('Explicit owner approval required')
    with (i/'.ssh-support.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if q['enabled']:
            identity=enrolled_identity(i)
            if not identity:raise ValueError('Enroll with Fleet first')
            atomic(i/AUTO_CONSENT,{'identity':identity})
            audit(i,'automatic_administrator_access_authorized')
        else:
            (i/AUTO_CONSENT).unlink(missing_ok=True)
            audit(i,'automatic_administrator_access_revoked')
    if not q['enabled']:
        operate(i,{'action':'stop'})
    return automatic_status(i)

def poll_authorized(i):
    """Only poll and apply a verified Fleet assignment after separate local consent.
    No health-only enrollment, arbitrary command, or expired maintenance grant
    can implicitly enable standing administrator access.
    """
    from fleet_maintenance import enrolled_identity
    from standing_support import enabled
    fleet_agent.identity(i)
    with (i/'.ssh-support.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        identity=enrolled_identity(i)
        try:record=private_read(i/AUTO_CONSENT,os.getuid())
        except FileNotFoundError:return
        if not identity or record!={'identity':identity} or enabled() or unit_active():return
        status=guided_status(i);phase=status['phase']
        if phase=='requested':
            guided(i,{'action':'guided-prepare','request':status['request'],'consent':True})
            return
        if phase=='assigned':
            guided(i,{'action':'guided-apply','request':status['request'],'digest':status['digest'],'consent':True})
        elif phase!='configured':return
        config=configured(i)
        if config and config.get('transport')=='cloudflare':
            from backup_drive_client import call
            call({'operation':'ssh-standing-enable','consent':True})
            audit(i,'administrator_access_authorized')

def operate(i,q):
    fleet_agent.identity(i)
    if q=={'action':'status'}:return state(i)
    if isinstance(q,dict) and q.get('action') in ('automatic-status','automatic-consent'):return automatic_settings(i,q)
    with (i/'.ssh-support.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        c=configured(i)
        if isinstance(q,dict) and q.get('action') in ('guided-status','guided-prepare','guided-apply','guided-deny'):
            try:return guided(i,q)
            except (OSError,ValueError,KeyError,TypeError,http.client.HTTPException,subprocess.SubprocessError):
                return {'phase':'error','message':'Guided setup could not finish. Check Fleet request, enrollment and relay worker; refresh and retry. Existing keys were not replaced.'}
        if q=={'action':'prepare','consent':True} and q['consent'] is True:
            if c or unit_active():raise ValueError('Support already configured')
            return prepare_assignment(i)
        if isinstance(q,dict) and set(q)=={'action','assignment','consent'} and q['action']=='apply' and q['consent'] is True:return apply_assignment(i,q['assignment'])
        if q=={'action':'standing-enable','consent':True} and q['consent'] is True:
            from backup_drive_client import call
            if not c or unit_active():raise ValueError('Provision relay and end temporary session first')
            if c.get('transport')!='cloudflare':raise ValueError('Standing support requires Cloudflare relay')
            call({'operation':'ssh-standing-enable','consent':True})
            audit(i,'administrator_access_authorized')
            return state(i)
        if q=={'action':'standing-reconnect','consent':True} and q['consent'] is True:
            from standing_support import enabled
            from backup_drive_client import call
            if not c or not enabled():raise ValueError('Standing authorization required')
            call({'operation':'ssh-standing-reconnect','consent':True})
            audit(i,'administrator_reconnect_requested')
            return state(i)
        if q=={'action':'stop'}:
            (i/AUTO_CONSENT).unlink(missing_ok=True)
            from standing_support import enabled
            if enabled():
                from backup_drive_client import call
                call({'operation':'ssh-standing-disable','consent':True})
                audit(i,'administrator_access_revoked')
                try:report(i,c,False)
                except (OSError,ValueError,KeyError,TypeError,http.client.HTTPException):pass
                return state(i)
            stop_unit()
            (i/STATE).unlink(missing_ok=True)
            audit(i,'stopped')
            try:report(i,c,False)
            except (OSError,ValueError,KeyError,TypeError,http.client.HTTPException):pass
            return state(i)
        if not isinstance(q,dict) or set(q)!={'action','minutes','consent'} or q['action']!='start' or q['consent'] is not True or type(q['minutes']) is not int or not 5<=q['minutes']<=MAX_MINUTES:raise ValueError('Explicit temporary support approval required')
        from standing_support import enabled
        if enabled():raise ValueError('Revoke standing access before temporary support')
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

