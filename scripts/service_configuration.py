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
from service_disabled import GROUPS, PROVIDERS, read as disabled
PROBES = {
    'music': ('MUSIC_PORT','/api/status'), 'movies': ('MOVIE_PORT','/'),
    'photos': ('PHOTO_PORT','/api/server/ping'), 'files': ('CLOUD_PORT','/status.php'),
    'passwords': ('VAULT_PORT','/alive'), 'tasks': ('TASK_PORT','/'),
    'dns': ('DNS_WEB_PORT','/admin/'), 'monitor': ('MONITOR_PORT','/'),
}
CONFIGURATION = {
    'music': {'jobbi-music': {'ENABLE_ACCOUNT_MANAGEMENT': 'false'}},
    'movies': {},
    'photos': {},
    'files': {},
    'passwords': {'vaultwarden': {'SIGNUPS_ALLOWED': 'false'}},
    'tasks': {'vikunja': {'VIKUNJA_SERVICE_ENABLEREGISTRATION': 'false'}},
    'dns': {'pihole': {'FTLCONF_dhcp_active': 'false'}},
    'monitor': {},
    'soulseek': {'slskd': {'SLSKD_NO_HTTPS': 'true',
                           'SLSKD_REMOTE_CONFIGURATION': 'false',
                           'SLSKD_SHARED_DIR': '/shares'}},
    'invidious': {},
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


def _environment(service):
        values = service.get('environment') or {}
        if isinstance(values, dict):
            return {key: str(value) for key, value in values.items()}
        if isinstance(values, list):
            result = {}
            for item in values:
                if isinstance(item, str) and '=' in item:
                    key, value = item.split('=', 1)
                    result[key] = value
            return result
        return {}


def configuration_issues(e, group, services, runtime, disabled_groups=()):
        """Return sanitized issue codes for a fixed service's runtime contract."""
        members = GROUPS.get(group, PROVIDERS.get(group))
        if members is None:
            raise ValueError('Unsupported application')
        issues = set()
        if e.get('BIND_IP') != '127.0.0.1':
            issues.add('non-loopback-instance')
        if not isinstance(services, dict) or not isinstance(runtime, dict):
            raise ValueError('Application configuration unavailable')
        if not members <= services.keys():
            issues.add('missing-service-definition')
        if not members <= runtime.keys():
            issues.add('missing-container')
        is_disabled = group in disabled_groups
        for name in members & services.keys():
            definition = services[name]
            if not isinstance(definition, dict):
                issues.add('invalid-service-definition')
                continue
            for binding in definition.get('ports') or []:
                if not isinstance(binding, dict) or binding.get('host_ip') != '127.0.0.1':
                    issues.add('non-loopback-port')
            settings = _environment(definition)
            for key, expected in CONFIGURATION.get(group, {}).get(name, {}).items():
                if settings.get(key) != expected:
                    issues.add('security-setting')
            if group=='soulseek' and name=='slskd' and any(
                    not settings.get(key) for key in
                    ('SLSKD_SLSK_USERNAME','SLSKD_SLSK_PASSWORD','SLSKD_API_KEY')):
                issues.add('provider-credentials')
            if group=='invidious' and name=='invidious':
                try:
                    provider_config=json.loads(settings['INVIDIOUS_CONFIG'])
                except (KeyError,TypeError,ValueError):
                    issues.add('invalid-service-definition')
                else:
                    if (provider_config.get('registration_enabled') is not False or
                            provider_config.get('statistics_enabled') is not False or
                            provider_config.get('invidious_companion') !=
                            [{'private_url':'http://invidious-companion:8282/companion'}] or
                            not provider_config.get('hmac_key') or
                            not provider_config.get('invidious_companion_key')):
                        issues.add('security-setting')
            if group=='invidious' and name=='invidious-companion':
                if definition.get('read_only') is not True or 'ALL' not in definition.get('cap_drop',[]):
                    issues.add('security-setting')
            if group == 'music' and name == 'jobbi-music':
                if e.get('MUSIC_HTTPS') == 'true' and settings.get('PUBLIC_HTTPS') != 'true':
                    issues.add('https-setting')
            if group == 'movies' and name == 'backend':
                if e.get('MOVIE_HTTPS') == 'true' and settings.get('JOBBI_PRIVATE_HTTPS') != 'true':
                    issues.add('https-setting')
            if group == 'passwords' and name == 'vaultwarden':
                if settings.get('DOMAIN') != e.get('VAULT_DOMAIN'):
                    issues.add('origin-setting')
            if group == 'tasks' and name == 'vikunja':
                if settings.get('VIKUNJA_SERVICE_PUBLICURL') != e.get('TASK_URL'):
                    issues.add('origin-setting')
        for name in members & runtime.keys():
            row = runtime[name]
            if not isinstance(row, dict):
                issues.add('invalid-runtime-state')
                continue
            if is_disabled:
                if row.get('running') is not False:
                    issues.add('disabled-service-running')
            elif row.get('running') is not True:
                issues.add('service-not-running')
            elif row.get('health', 'none') not in ('none', 'healthy'):
                issues.add('service-unhealthy')
            if row.get('restart') not in (None, 'unless-stopped'):
                issues.add('restart-policy')
        return sorted(issues)


def validate(instance, e, group):
        from service_lifecycle import checked_call
        from production_cutover import snapshot
        services = json.loads(checked_call(instance, 'config', '--format', 'json'))['services']
        runtime = {row['service']: row for row in snapshot(instance)}
        issues = configuration_issues(e, group, services, runtime, disabled(instance))
        return {'state': 'validated' if not issues else 'needs-review',
                'group': group, 'issues': issues}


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
