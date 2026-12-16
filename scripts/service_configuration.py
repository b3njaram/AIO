"""Fixed native application connection checks and transactional DNS settings."""
import json
import re
import subprocess
import time
import urllib.error
import urllib.request
from recovery_fs import read_record
from private_origins import atomic_write

PENDING = '.service-config-pending.json'
PROBES = {
    'music': ('MUSIC_PORT','/api/status'), 'movies': ('MOVIE_PORT','/'),
    'photos': ('PHOTO_PORT','/api/server/ping'), 'files': ('CLOUD_PORT','/status.php'),
    'passwords': ('VAULT_PORT','/alive'), 'tasks': ('TASK_PORT','/'),
    'dns': ('DNS_WEB_PORT','/admin/'), 'monitor': ('MONITOR_PORT','/'),
}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


def opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())


def local_url(e,key,path):
    port=int(e[key])
    if not 1024<=port<=65535 or e.get('BIND_IP')!='127.0.0.1':
        raise ValueError('Require loopback application port')
    return 'http://127.0.0.1:'+str(port)+path


def test(e,group):
    key,path=PROBES[group]
    try:
        with opener().open(local_url(e,key,path),timeout=8) as response:
            status=response.status
    except urllib.error.HTTPError as exc:
        status=exc.code
        exc.close()
    except OSError:
        return {'state':'unreachable','group':group}
    if 200<=status<300:return {'state':'reachable','group':group}
    if 300<=status<400 or status in (401,403):return {'state':'login-required','group':group}
    return {'state':'unreachable','group':group}


def dns_authenticated(e,password):
    url=local_url(e,'DNS_WEB_PORT','/api/auth')
    try:
        request=urllib.request.Request(url,data=json.dumps({'password':password}).encode(),
                                       headers={'Content-Type':'application/json'},method='POST')
        with opener().open(request,timeout=8) as response:
            if response.status!=200:return False
            data=json.loads(response.read(8192))
        # Revoke the test session immediately, without exposing the token.
        session=data.get('session',{})
        if session.get('valid') is not True or not isinstance(session.get('sid'),str):return False
        logout=urllib.request.Request(url,headers={'X-FTL-SID':session['sid']},method='DELETE')
        with opener().open(logout,timeout=8) as response:
            return 200<=response.status<300
    except (OSError,ValueError,TypeError):
        return False


def verify_dns(e,password):
    for attempt in range(30):
        if dns_authenticated(e,password):return
        if attempt<29:time.sleep(2)
    raise ValueError('Pi-hole login could not be verified')


def rotate_dns(i,e,password,execute):
    if not isinstance(password,str) or not re.fullmatch(r'[A-Za-z0-9_.!@%+\-]{12,128}',password):
        raise ValueError('Use an independent 12–128 character Pi-hole password')
    before=read_record(i/'.env',private=True)
    lines=before.decode().splitlines(keepends=True)
    matches=[n for n,line in enumerate(lines) if line.startswith('DNS_PASSWORD=')]
    if len(matches)!=1 or (i/PENDING).exists() or (i/PENDING).is_symlink():
        raise ValueError('Existing credential transaction requires review')
    old=lines[matches[0]].partition('=')[2].rstrip('\n')
    if old!=e['DNS_PASSWORD']:raise ValueError('DNS settings changed')
    verify_dns(e,old)
    lines[matches[0]]='DNS_PASSWORD='+password+'\n'
    atomic_write(i/PENDING,before,0o600)
    command=('up','-d','--no-deps','--force-recreate','--no-build','--pull','never','pihole')
    try:
        atomic_write(i/'.env',''.join(lines).encode(),0o600)
        execute(i,*command,timeout=180)
        verify_dns(e,password)
        (i/PENDING).unlink()
    except (OSError,ValueError,subprocess.SubprocessError):
        atomic_write(i/'.env',before,0o600)
        execute(i,*command,timeout=180)
        verify_dns(e,old)
        (i/PENDING).unlink()
        raise
    return {'state':'settings-saved','group':'dns'}
