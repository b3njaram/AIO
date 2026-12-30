#!/usr/bin/env python3
"""Dedicated owner operations: fixed instance, fixed commands, no Docker socket in UI."""
import argparse, fcntl, hashlib, hmac, http.server, http.client, ipaddress, json, os, re, secrets, subprocess, threading, time, urllib.request, urllib.parse
from pathlib import Path
from private_origins import atomic_write
from provisioning_retry import run_network
import owner_auth
ROOT=Path(__file__).resolve().parents[1]
PORT=18093
KEYFILE='.owner-console.json'
TOKEN=re.compile(r'[A-Za-z0-9_-]{43}')
TMDB=re.compile(r'[0-9a-fA-F]{32}')
def environment(i):
    if i!=i.resolve() or (i/'.env').is_symlink() or os.geteuid()==0:raise ValueError('Original operator required')
    e=dict(x.split('=',1) for x in (i/'.env').read_text().splitlines() if '=' in x)
    if e.get('INSTANCE_DIR')!=str(i) or e.get('OWNER_UID')!=str(os.getuid()) or e.get('BIND_IP')!='127.0.0.1' or e.get('COMPOSE_PROJECT_NAME')!='jobbi-'+i.name:raise ValueError('Invalid instance')
    return e
def enabled(i):
    try:return bool(owner_auth.record(i))
    except (OSError,ValueError,KeyError,TypeError):return False
def create_code(i):
    environment(i)
    p=i/KEYFILE
    if p.exists() or p.is_symlink():raise ValueError('Owner code already configured')
    token=secrets.token_urlsafe(32)
    atomic_write(p,json.dumps(owner_auth.bootstrap_record(token)).encode(),0o600)
    return token
def reset_code(i):
    # Local original OS operator only; never reachable from the HTTP API.
    environment(i);owner_auth.record(i)
    token=secrets.token_urlsafe(32)
    atomic_write(i/KEYFILE,json.dumps(owner_auth.bootstrap_record(token)).encode(),0o600)
    return token
def valid_token(i,token):
    # Legacy bootstrap code is never an API bearer credential.
    try:
        d=owner_auth.record(i)
        return owner_auth.bootstrap(d) and isinstance(token,str) and bool(TOKEN.fullmatch(token)) and owner_auth.verify(d,'owner',token)
    except (OSError,ValueError,KeyError,TypeError):return False
def allowed_host(host):
    try:
        h,p=host.rsplit(':',1)
        if not p.isdigit() or not 1024<=int(p)<=65535:return False
        try:
            ip=ipaddress.IPv4Address(h)
            return any(ip in ipaddress.IPv4Network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))
        except ValueError:
            return bool(re.fullmatch(r'[a-z0-9][a-z0-9.-]{1,250}\.ts\.net',h))
    except (AttributeError,ValueError):return False
def tmdb_env(before,key):
    if not isinstance(key,str) or not TMDB.fullmatch(key):raise ValueError('Use the 32-character TMDB v3 API key')
    lines=before.decode().splitlines(keepends=True)
    matches=[n for n,line in enumerate(lines) if line.startswith('TMDB_API_KEY=')]
    if len(matches)!=1:raise ValueError('Missing or duplicate TMDB setting')
    lines[matches[0]]='TMDB_API_KEY='+key+'\n'
    return ''.join(lines).encode()
def verify_key(key):
    if not TMDB.fullmatch(key):raise ValueError('Invalid TMDB v3 key')
    # Fixed official HTTPS endpoint. Do not send credentials via redirects.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):return None
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    url='https://api.themoviedb.org/3/configuration?'+urllib.parse.urlencode({'api_key':key})
    try:
        with opener.open(url,timeout=15) as response:
            data=json.loads(response.read(262144))
            if response.status!=200 or 'images' not in data:raise ValueError('TMDB key verification failed')
    except (OSError,ValueError):raise ValueError('TMDB verification failed; check the key and internet connection') from None
def ctl(i,*args):
    return ['bash',str(ROOT/'scripts/ctl.sh'),str(i),*args]
def quiet(cmd,timeout=300):
    subprocess.run(cmd,check=True,timeout=timeout,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
def update_tmdb(i,key):
    e=environment(i)
    if 'movies' not in e['COMPOSE_PROFILES'].split(','):raise ValueError('StreamHub not installed')
    from service_disabled import read as disabled
    if 'movies' in disabled(i):raise ValueError('Enable StreamHub before configuring its key')
    verify_key(key)
    if (i/'.owner-tmdb-pending').exists() or (i/'.owner-tmdb-pending').is_symlink():
        raise ValueError('Previous change requires review')
    from service_configuration import rotate_tmdb
    from service_lifecycle import execute
    rotate_tmdb(i,e,key,execute)
def refresh_images(i):
    # This installation is digest-pinned. Do NOT silently substitute mutable
    # tags, rebuild application sources, or migrate customer databases.
    e=environment(i)
    config=json.loads(subprocess.check_output(ctl(i,'config','--format','json'),text=True))
    services=config['services']
    running=subprocess.check_output(ctl(i,'ps','--status','running','--services'),text=True).split()
    selected=[n for n in running if n in services and not services[n].get('build') and re.search(r'@sha256:[a-f0-9]{64}$',services[n].get('image',''))]
    if selected:
        run_network(ctl(i,'pull',*selected),phase='Owner approved pinned image refresh')
        quiet(ctl(i,'up','-d','--no-deps','--no-build','--pull','never',*selected),timeout=900)
    return {'refreshed':len(selected),'skipped':len(running)-len(selected)}
def soulseek(i):
    p=i/'data/pilot-media/soulseek.json'
    if p.is_symlink() or p.stat().st_mode&0o077 or p.stat().st_size>4096:raise ValueError('Provider credential file unavailable')
    data=json.loads(p.read_text())
    if not re.fullmatch('[a-z0-9-]{16,80}',data['ui_password']):raise ValueError('Invalid provider credential')
    return {'username':'jobbi-local','password':data['ui_password']}
def operate(i,data):
    # Share a stable anchor lock across the GUI, scheduled requests and
    # detached technician jobs. Read-only status remains available.
    action=data.get('action') if isinstance(data,dict) else None
    if action=='storage' and set(data)=={'action','request'}:
        environment(i)
        from storage_client import request
        try:return request(data['request'])
        except (OSError,ValueError) as exc:return {'error':str(exc)[:400]}
    if action in ('management','indexers','tmdb','refresh','host_update','updates','recovery'):
        from storage_client import busy
        q=data.get('request',{})
        readonly=q in ({'action':'status'},{'operation':'status'},{'action':'service-catalog'},{'action':'service-progress'},{'action':'capabilities'})
        if not readonly and busy():raise ValueError('Storage maintenance pending')
    q=data.get('request',{}) if isinstance(data,dict) else {}
    read_only=action=='management' and q in ({'action':'service-catalog'},{'action':'service-progress'},{'action':'capabilities'})
    if action in ('management','indexers','tmdb','refresh','host_update') and not read_only:
        from owner_recovery import operation_lock
        with operation_lock(i):return _operate(i,data)
    return _operate(i,data)
def _operate(i,data):
    environment(i)
    if not isinstance(data,dict):raise ValueError('Invalid request')
    action=data.get('action')
    if action=='recovery' and set(data)=={'action','request'} and isinstance(data['request'],dict):
        from owner_recovery import request
        return request(i,data['request'])
    if action=='host_update_status' and set(data)=={'action'}:
        from host_update_status import status
        return status()
    if action=='fleet_maintenance' and set(data)=={'action','request'} and isinstance(data['request'],dict):
        from fleet_maintenance import handle
        return handle(i,data['request'],operate)
    if action=='ssh_support' and set(data)=={'action','request'} and isinstance(data['request'],dict):
        import ssh_support
        return ssh_support.operate(i,data['request'])
    from active_instance import resolve,read
    if action=='updates' and set(data)=={'action','request'} and isinstance(data['request'],dict):
        from owner_recovery import request as recovery_request
        return recovery_request(i,{'operation':'updates','request':data['request']})
    anchor=i
    try:i=resolve(i)
    except ValueError:
        if action=='status' and set(data)=={'action'}:return {'tmdb':False,'soulseek':False,'prowlarr':False,'cutover_pending':True}
        raise
    environment(i)
    if action == 'host_update_verify' and set(data) in ({'action'}, {'action','expected'}):
        from host_update_status import verification
        return verification(i, data.get('expected'))
    if data == {'action': 'management', 'request': {'action': 'service-progress'}}:
        from service_lifecycle import progress
        return progress(i)
    if action=='soulseek' and set(data)=={'action'}:return soulseek(i)
    if action=='status' and set(data)=={'action'}:
        import fleet_agent
        try: fleet=fleet_agent.status(anchor)
        except (OSError,ValueError,TypeError): fleet='review'
        return {'tmdb':bool(environment(i).get('TMDB_API_KEY')),'soulseek':(i/'data/pilot-media/soulseek.json').is_file(),'prowlarr':'movies' in environment(i)['COMPOSE_PROFILES'].split(','),'fleet_agent':fleet}
    if action=='fleet' and set(data)=={'action','request'} and isinstance(data['request'],dict):
        import fleet_agent
        q=data['request']
        if q=={'action':'disable'}:
            import ssh_support
            from standing_support import enabled
            if ssh_support.unit_active() or enabled():ssh_support.operate(anchor,{'action':'stop'})
            return {'state':fleet_agent.operate(i,'disable',credential_instance=anchor)}
        if set(q)=={'action','code','consent'} and q['action']=='enable' and q['consent'] is True:
            return {'state':fleet_agent.operate(i,'enable',q['code'],True,credential_instance=anchor)}
        raise ValueError('Invalid enrollment request')
    if action=='indexers' and set(data)=={'action','request'} and isinstance(data['request'],dict):
        from prowlarr_setup import client,handle
        with (i/'.backup.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            if any((i/n).exists() for n in ('.upgrade-hold.json','.backup-running-services','.production-hold.json','.app-update-intent.json','.service-provider-pending.json','.service-config-pending.json','.service-route-pending.json','.service-install-pending.json')):raise ValueError('Maintenance in progress')
            return handle(client(i,environment(i)),data['request'])
    with (i/'.backup.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        request=data.get('request')
        route_action=action=='management' and request in (
            {'action':'service-catalog'},{'action':'recover-service-route','consent':True})
        config_action=action=='management' and request in (
            {'action':'service-catalog'},{'action':'recover-service-configuration','consent':True})
        if any((i/n).exists() or (i/n).is_symlink() for n in ('.upgrade-hold.json','.backup-running-services','.pilot-dns-native-pending','.production-hold.json','.owner-tmdb-pending','.app-update-intent.json')):raise ValueError('Resolve maintenance or recovery before making changes')
        if ((i/'.service-config-pending.json').exists() or (i/'.service-config-pending.json').is_symlink()) and not config_action:
            raise ValueError('Recover interrupted application configuration before other changes')
        if any((i/n).exists() or (i/n).is_symlink() for n in ('.service-route-pending.json',)) and not route_action:
            raise ValueError('Recover the interrupted private route before other changes')
        if (i/'.service-provider-pending.json').exists() or (i/'.service-provider-pending.json').is_symlink():
            q=data.get('request',{})
            if action!='management' or not isinstance(q,dict) or not (q=={'action':'service-catalog'} or q=={'action':'recover-service-route','consent':True} or (q.get('action') in ('resume-service-install','pause-service-install') and q.get('group') in ('soulseek','invidious'))):
                raise ValueError('Resume or review the provider installation first')
        if (i/'.service-install-pending.json').exists() or (i/'.service-install-pending.json').is_symlink():
            if action != 'management' or data.get('request',{}).get('action') not in ('service-catalog','resume-service-install','pause-service-install','recover-service-route','configure-service'):
                raise ValueError('Resume the interrupted service installation first')
        if action == 'host_update' and set(data) == {'action', 'request'}:
            from backup_drive_client import call
            request = data['request']
            if not isinstance(request, dict) or set(request) != {'command', 'sequence', 'installed', 'consent'}:
                raise ValueError('Invalid host update request')
            return call({**request, 'operation': 'host-update'})
        if action=='management' and set(data)=={'action','request'} and isinstance(data['request'],dict):
            from owner_management import handle
            return handle(i,data['request'])
        if action=='tmdb' and set(data)=={'action','key'}:
            update_tmdb(i,data['key']);return {'saved':True}
        if action=='refresh' and set(data)=={'action','consent'} and data['consent'] is True:
            if (i/'deployment/recovery-images.json').exists():raise ValueError('Exact restored release requires a reviewed upgrade')
            return refresh_images(i)
    raise ValueError('Unsupported action')
class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def setup(self):
        super().setup();self.connection.settimeout(20)
    def send(self,status,data,mime='application/json'):
        raw=data if isinstance(data,bytes) else json.dumps(data).encode()
        self.send_response(status)
        for k,v in {'Content-Type':mime,'Content-Length':str(len(raw)),'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','X-Frame-Options':'DENY','Referrer-Policy':'no-referrer','Content-Security-Policy':"default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; form-action 'none'; frame-ancestors 'none'; base-uri 'none'"}.items():self.send_header(k,v)
        self.end_headers();self.wfile.write(raw)
    def do_GET(self):
        if self.path=='/healthz':self.send(200,b'ok','text/plain');return
        if not allowed_host(self.headers.get('Host','')):self.send(403,{'error':'Private HTTPS only'});return
        files={'/account':('owner-console.html','text/html; charset=utf-8'),'/':('owner-console.html','text/html; charset=utf-8'),'/updates':('owner-console.html','text/html; charset=utf-8'),'/management':('owner-console.html','text/html; charset=utf-8'),'/storage.js':('storage-ui.js','application/javascript; charset=utf-8'),'/storage.css':('storage-ui.css','text/css; charset=utf-8'),'/storage':('owner-console.html','text/html; charset=utf-8'),'/owner.js':('owner-console.js','application/javascript; charset=utf-8'),'/owner.css':('setup-web.css','text/css; charset=utf-8')}
        if urllib.parse.urlsplit(self.path).path not in files:self.send(404,{'error':'Not found'});return
        name,mime=files[urllib.parse.urlsplit(self.path).path];self.send(200,(ROOT/'scripts'/name).read_bytes(),mime)
    def do_POST(self):
        host=self.headers.get('Host','')
        if self.path not in ('/api/action','/api/auth') or not allowed_host(host) or self.headers.get_all('Origin',[])!=['https://'+host] or self.headers.get_all('X-Jobbi-Owner',[])!=['1'] or self.headers.get('Content-Type')!='application/json' or self.headers.get('Transfer-Encoding'):
            self.send(403,{'error':'Exact private HTTPS origin required'});return
        auth=self.headers.get_all('Authorization',[])
        token=auth[0][7:] if len(auth)==1 and auth[0].startswith('Bearer ') else None
        try:
            lengths=self.headers.get_all('Content-Length',[])
            if len(lengths)!=1 or not 0<int(lengths[0])<=4096:raise ValueError('Invalid request')
            data=json.loads(self.rfile.read(int(lengths[0])))
            if not isinstance(data,dict):raise ValueError('Invalid request')
            sessions=self.server.sessions
            if self.path=='/api/auth':
                action=data.get('action')
                if action=='login' and set(data)=={'action','username','password'}:
                    result=sessions.login(data['username'],data['password'])
                elif action=='session' and set(data)=={'action'}:
                    result=sessions.info(token)
                elif action=='change' and set(data)=={'action','username','password'}:
                    result=sessions.change(token,data['username'],data['password'])
                elif action=='logout' and set(data)=={'action'}:
                    sessions.logout(token);result={'signed_out':True}
                else:raise ValueError('Invalid authentication request')
                self.send(200,result);return
            sessions.info(token,require_ready=True)
            self.send(200,operate(self.server.instance,data))
        except owner_auth.AuthError as exc:
            self.send(401,{'error':str(exc) if self.path=='/api/auth' else 'Sign in required'})
        except (ValueError,OSError,KeyError,TypeError,subprocess.SubprocessError,http.client.HTTPException):
            self.send(409,{'error':'Operation failed or maintenance is busy. Check settings or contact support.'})
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('instance',type=Path);m=p.add_mutually_exclusive_group();m.add_argument('--create-code',action='store_true');m.add_argument('--reset-code',action='store_true');p.add_argument('--confirm',action='store_true');a=p.parse_args()
    i=a.instance.resolve();environment(i)
    if a.create_code:
        print(create_code(i));return
    if a.reset_code:
        if not a.confirm:p.error('Confirm invalidating all Owner Tools sessions and credentials')
        print(reset_code(i));return
    server=http.server.ThreadingHTTPServer(('127.0.0.1',PORT),Handler);server.instance=i;server.sessions=owner_auth.Sessions(i);server.serve_forever()
if __name__=='__main__':main()
