import concurrent.futures
import json
import os
import stat
import re
import threading
import time
import shutil
from urllib.parse import urlsplit
import urllib.request
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
CONFIG = json.loads(Path('/app/config.json').read_text())
HTML = Path('/app/index.html').read_bytes()
class NoProbeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

def probe(app):
    if not app.get('probe'):
        return {'id': app['id'], 'state': 'manual'}
    state='unavailable'
    try:
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoProbeRedirect())
        with opener.open(app['probe'], timeout=3) as r:
            if 200<=r.status<300:
                state='reachable'
                if app['id']=='files':
                    raw=r.read(65537)
                    data=json.loads(raw) if len(raw)<=65536 else {}
                    # An uninitialized instance still has a working setup page.
                    if (type(data.get('installed')) is not bool or
                        data.get('maintenance') is not False or data.get('needsDbUpgrade') is not False):
                        state='unavailable'
    except urllib.error.HTTPError as e:
        if app['id']!='files' and (e.code in (401,403) or 300<=e.code<400):
            state='reachable'
        e.close()
    except Exception:
        state='unavailable'
    return {'id':app['id'],'state':state}
def read_snapshot(path,limit):
    """Read a bounded regular snapshot through one descriptor; never follow links."""
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size>limit:raise ValueError('Invalid snapshot')
        raw=bytearray()
        while len(raw)<=limit:
            chunk=os.read(fd,limit+1-len(raw))
            if not chunk:break
            raw.extend(chunk)
        if len(raw)>limit:raise ValueError('Snapshot too large')
        try:data=json.loads(raw.decode('utf-8'))
        except RecursionError as exc:raise ValueError('Invalid snapshot') from exc
        if not isinstance(data,dict):raise ValueError('Invalid snapshot')
        # Bound nesting independently of the interpreter recursion limit, including
        # environments where a deeply nested JSON document parses successfully.
        stack=[(data,0)]
        while stack:
            item,depth=stack.pop()
            if depth>32:raise ValueError('Snapshot nesting exceeds limit')
            if isinstance(item,dict):stack.extend((v,depth+1) for v in item.values())
            elif isinstance(item,list):stack.extend((v,depth+1) for v in item)
        return data
    finally:os.close(fd)
def account_status():
    try:
        d=read_snapshot(Path('/storage/accounts.json'),4096)
        return {k:v for k,v in d.items() if k in 'music navidrome movies photos files passwords tasks monitor'.split() and v in ('verified','invited')}
    except (OSError,ValueError,AttributeError):return {}
def monitoring_status():
    try:
        return read_snapshot(Path('/storage/monitoring.json'),32768)
    except (OSError,ValueError):return {}

# Public metadata only. Never proxy binaries, accept arbitrary repositories,
# forward credentials, or perform downloads on behalf of the appliance.
MOBILE_API='https://api.github.com/repos/b3njaram/jobbi-music/releases?per_page=30'
MOBILE_REPO='https://github.com/b3njaram/jobbi-music/releases'
_mobile_cache=(0,{'state':'unavailable'})
_mobile_lock=threading.Lock()
class NoMobileRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

def select_mobile_release(releases):
    if not isinstance(releases,list):return {'state':'unavailable'}
    candidates=[]
    for release in releases:
        if not isinstance(release,dict) or release.get('draft') is not False or release.get('prerelease') is not True:continue
        tag=release.get('tag_name')
        if not isinstance(tag,str):continue
        match=re.fullmatch(r'home-mobile-(\d{1,12})-(\d{1,6})',tag)
        if not match:continue
        assets=release.get('assets')
        if not isinstance(assets,list):continue
        selected={}
        prefix=f'{MOBILE_REPO}/download/{tag}/'
        for asset in assets:
            if not isinstance(asset,dict) or asset.get('state')!='uploaded':continue
            name=asset.get('name')
            if not isinstance(name,str) or asset.get('browser_download_url')!=prefix+name:continue
            size=asset.get('size')
            if type(size) is not int or not 0<size<=1024**3:continue
            a=re.fullmatch(r'Jobbi-Home-Music-Android-(\d{1,5}\.\d{1,5}\.\d{1,5})-PREVIEW\.apk',name)
            i=re.fullmatch(r'Jobbi-Home-Music-iOS-(\d{1,5}\.\d{1,5}\.\d{1,5})-UNSIGNED\.ipa',name)
            if a:selected['android']={'version':a.group(1),'url':prefix+name}
            if i:selected['ios']={'version':i.group(1),'url':prefix+name}
            if name=='SHA256SUMS.txt':selected['checksum']=prefix+name
        if not all(k in selected for k in ('android','ios','checksum')):continue
        candidates.append((tuple(map(int,match.groups())),{'state':'available','tag':tag,**selected}))
    return max(candidates,key=lambda c:c[0])[1] if candidates else {'state':'not_published'}

def current_mobile_release():
    global _mobile_cache
    # One bounded request per five minutes; a two-minute backoff on failure.
    with _mobile_lock:
        now=time.monotonic()
        expiry,result=_mobile_cache
        if expiry>now:return result
        try:
            req=urllib.request.Request(MOBILE_API,headers={'Accept':'application/vnd.github+json','User-Agent':'Jobbi-Home-Mobile-Release'})
            opener=urllib.request.build_opener(NoMobileRedirect())
            with opener.open(req,timeout=5) as resp:
                raw=resp.read(512*1024+1)
            if len(raw)>512*1024:raise ValueError('Release metadata too large')
            result=select_mobile_release(json.loads(raw))
            _mobile_cache=(time.monotonic()+300,result)
        except (OSError,ValueError,RecursionError,TypeError):
            result={'state':'unavailable'}
            _mobile_cache=(time.monotonic()+120,result)
        return result

class Handler(BaseHTTPRequestHandler):
    def send(self, data, mime, status=200):
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    def do_GET(self):
        self.path=urlsplit(self.path).path
        if self.path == '/':
            self.send(HTML, 'text/html; charset=utf-8')
        elif self.path in ('/manifest.webmanifest','/home.svg'):
            name,mime={'/manifest.webmanifest':('manifest.webmanifest','application/manifest+json'),'/home.svg':('home.svg','image/svg+xml')}[self.path]
            self.send((Path('/app')/name).read_bytes(),mime)
        elif self.path == '/api/config':
            safe = {'name':CONFIG['name'], 'apps':[{k:v for k,v in a.items() if k!='probe'} for a in CONFIG['apps']]}
            if isinstance(CONFIG.get('owner_url'),str):safe['owner_url']=CONFIG['owner_url']
            if isinstance(CONFIG.get('prowlarr_url'),str):safe['prowlarr_url']=CONFIG['prowlarr_url']
            self.send(json.dumps(safe).encode(), 'application/json')
        elif self.path == '/api/mobile-releases':
            enabled=any(a.get('id') in ('music','navidrome') for a in CONFIG['apps'])
            result=current_mobile_release() if enabled else {'state':'disabled'}
            self.send(json.dumps(result).encode(),'application/json')
        elif self.path == '/api/status':
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                states = list(pool.map(probe, CONFIG['apps']))
            d = shutil.disk_usage('/storage')
            self.send(json.dumps({'apps':states,'disk':{'total':d.total,'used':d.used,'free':d.free}}).encode(), 'application/json')
        elif self.path == '/api/health':
            try:
                state=read_snapshot(Path('/storage/health.json'),65536)
                # Host writes a sanitized snapshot; this endpoint does not execute commands.
                self.send(json.dumps({**state,'accounts':account_status(),'monitoring':monitoring_status()}).encode(),'application/json')
            except (OSError,ValueError):self.send(json.dumps({'state':'not_configured','accounts':account_status(),'monitoring':monitoring_status()}).encode(),'application/json')
        elif self.path == '/healthz':
            self.send(b'ok\n','text/plain')
        else:
            self.send(b'Not found\n','text/plain',404)
ThreadingHTTPServer(('0.0.0.0',8080), Handler).serve_forever()
