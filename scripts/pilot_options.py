"""Explicit, bounded optional-service operations for the authenticated physical setup."""
import json,os,re,socket,struct,subprocess,sys,time,urllib.request
from pathlib import Path
from urllib.parse import urlsplit
from private_origins import atomic_write
from pilot_media import SOULSEEK_LOGIN_PROBE
ROOT=Path(__file__).resolve().parents[1]
IDS=('soulseek','invidious','dns')
def validate(data):
    if not isinstance(data,dict) or set(data)!={'services','consent','dns_password'}:raise ValueError('Invalid optional setup request')
    selected=data['services'];pw=data['dns_password']
    if not isinstance(selected,list) or not selected or not all(isinstance(x,str) and x in IDS for x in selected) or len(set(selected))!=len(selected) or data['consent'] is not True:raise ValueError('Explicit service consent required')
    if not isinstance(pw,str) or ('dns' in selected and (not re.fullmatch(r'[A-Za-z0-9_.!@%+\-]{12,128}',pw))) or ('dns' not in selected and pw):raise ValueError('Invalid independent DNS admin password')
    return selected,pw
def read(i):
    try:
        p=i/'.pilot-options.json'
        if p.is_symlink() or p.stat().st_size>4096:return {}
        d=json.loads(p.read_text())
        return {k:v for k,v in d.items() if k in IDS and v in ('ready','review','starting')}
    except (OSError,ValueError,AttributeError):return {}
def http_ready(port,path):
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open('http://127.0.0.1:'+str(port)+path,timeout=5) as response:return 200<=response.status<400
    except OSError:return False
def dns_ready():
    # Query a known local Pi-hole record over the isolated listener; no household DNS changes.
    query=struct.pack('!6H',0x4a42,0x0100,1,0,0,0)+b'\x02pi\x04hole\x00'+struct.pack('!2H',1,1)
    try:
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
            s.settimeout(4);s.connect(('127.0.0.1',1053));s.send(query);answer=s.recv(4096)
        if len(answer)<12:return False
        ident,flags,qd,an,_,_=struct.unpack('!6H',answer[:12])
        return ident==0x4a42 and bool(flags&0x8000) and not(flags&15) and an>0
    except OSError:return False
def wait_ready(probe,attempts=20):
    for n in range(attempts):
        if probe():return True
        if n+1<attempts:time.sleep(3)
    return False
def provision(i,address,selected,pw):
    result=read(i)
    if any(k in result for k in selected):raise ValueError('Existing provider state retained; do not create duplicate accounts')
    def save():
        atomic_write(i/'.pilot-options.json',json.dumps(result).encode(),0o600)
    def run(cmd,stdin=None):
        try:
            return subprocess.run(cmd,input=stdin,text=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=3600,check=False).returncode==0
        except (OSError,subprocess.TimeoutExpired):return False
    for k in selected:result[k]='starting'
    save()
    media=[k for k in selected if k in ('soulseek','invidious')]
    if media:
        cmd=[sys.executable,str(ROOT/'scripts/pilot-media.py'),str(i),'--apply']
        if 'soulseek' in media:cmd+=['--soulseek']
        if 'invidious' in media:cmd+=['--invidious','--invidious-public-url','https://'+address+':18091']
        # Do not echo subprocess output or credentials into the browser or logs.
        ok=run(cmd)
        if 'soulseek' in media:
            probe=['bash',str(ROOT/'scripts/ctl.sh'),str(i),'exec','-T','jobbi-music','node','--input-type=module','-e',SOULSEEK_LOGIN_PROBE]
            result['soulseek']='ready' if ok and run(probe) else 'review'
            save()
        if 'invidious' in media:
            result['invidious']='ready' if ok and wait_ready(lambda:http_ready(18091,'/')) else 'review'
        save()
    if 'dns' in selected:
        ok=run([sys.executable,str(ROOT/'scripts/pilot-dns.py'),str(i),'--apply','--password-stdin','--native'],pw+'\n')
        result['dns']='ready' if ok and wait_ready(lambda:http_ready(18089,'/admin/') and dns_ready()) else 'review'
        save()
    return result
def reconcile(i):
    """Recheck existing provider states without building, creating or resetting accounts."""
    result=read(i)
    def soulseek_ready():
        try:
            return subprocess.run(['bash',str(ROOT/'scripts/ctl.sh'),str(i),'exec','-T','jobbi-music','node','--input-type=module','-e',SOULSEEK_LOGIN_PROBE],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=15).returncode==0
        except (OSError,subprocess.TimeoutExpired):return False
    for k in list(result):
        # Probe only explicitly selected services with their persisted overlay.
        # A missing or partial overlay never becomes ready based on another process.
        path=i/'deployment'/('pilot-network.json' if k=='dns' else 'pilot-media.json')
        try:
            if path.is_symlink() or path.stat().st_size>65536:raise ValueError('Invalid overlay')
            services=json.loads(path.read_text())['services']
            ready=(k=='soulseek' and 'slskd' in services and soulseek_ready()) or (k=='invidious' and {'invidious','invidious-db','invidious-companion'}<=set(services) and http_ready(18091,'/')) or (k=='dns' and 'pilot-pihole' in services and http_ready(18089,'/admin/') and dns_ready())
        except (OSError,ValueError,TypeError,KeyError):ready=False
        if k=='dns' and not ready:
            try:
                env=dict(x.split('=',1) for x in (i/'.env').read_text().splitlines() if '=' in x)
                ready='dns' in env['COMPOSE_PROFILES'].split(',') and env['DNS_WEB_PORT']=='18089' and env['DNS_LISTEN_PORT']=='1053' and not (i/'.pilot-dns-native-pending').exists() and http_ready(18089,'/admin/') and dns_ready()
            except (OSError,ValueError,KeyError):ready=False
        result[k]='ready' if ready else 'review'
    if result:atomic_write(i/'.pilot-options.json',json.dumps(result).encode(),0o600)
    return result
def valid_tailnet_url(url):
    return isinstance(url,str) and len(url)<=512 and re.fullmatch(r'https://login\.tailscale\.com/a/[A-Za-z0-9_-]+',url) is not None

def tailnet_status():
    # Only return a bounded, sanitized state and the official short-lived login URL.
    try:
        raw=subprocess.run(['tailscale','status','--json'],capture_output=True,text=True,timeout=10)
        d=json.loads(raw.stdout);state=d.get('BackendState','Unknown')
    except (OSError,ValueError,subprocess.TimeoutExpired):return {'state':'Unavailable'}
    if state not in ('Running','NeedsLogin','NoState','Stopped','Starting','NeedsMachineAuth'):state='Unknown'
    result={'state':state}
    if state=='Running':
        from pilot_tailnet import hostname
        try:result['host']=hostname(d.get('Self',{}).get('DNSName'))
        except (ValueError,AttributeError):pass
    url=d.get('AuthURL','')
    if valid_tailnet_url(url):result['url']=url
    return result
def tailnet_connect():
    status=tailnet_status()
    if status['state']=='Running':return status
    if status['state'] not in ('NeedsLogin','NoState','Stopped','Starting'):raise ValueError('Tailscale unavailable or awaiting administrator approval')
    # Never switch an existing account, accept routes/DNS or use an auth key.
    if 'url' in status:return status
    raw=''
    try:
        completed=subprocess.run(['tailscale','up','--json','--timeout=8s','--accept-dns=false','--accept-routes=false'],capture_output=True,text=True,timeout=12)
        raw=completed.stdout
    except subprocess.TimeoutExpired as exc:raw=exc.stdout or ''
    except OSError:pass
    result=tailnet_status()
    # Some CLI versions report the short-lived URL in the enrollment result
    # before the status response includes it. Return only the official URL.
    if result['state'] in ('NeedsLogin','NoState','Starting','Stopped') and 'url' not in result:
        try:url=json.loads(raw).get('AuthURL','')
        except (ValueError,TypeError,AttributeError):url=''
        if valid_tailnet_url(url):result['url']=url
    return result
