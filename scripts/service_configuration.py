"""Fixed native application connection checks, settings and recoverable configuration."""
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
    'passwords': ('VAULT_PORT','/alive'), 'tasks': ('TASK_PORT','/api/v1/info'),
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
            if group=='files' and 200<=status<300:
                raw=response.read(65537)
                data=json.loads(raw) if len(raw)<=65536 else {}
                if (type(data.get('installed')) is not bool or data.get('maintenance') is not False
                        or data.get('needsDbUpgrade') is not False):
                    status=503
    except urllib.error.HTTPError as exc:
        status=exc.code
        exc.close()
    except (OSError,ValueError,AttributeError):
        return {'state':'unreachable','group':group}
    if 200<=status<300:return {'state':'reachable','group':group}
    if group!='files' and (300<=status<400 or status in (401,403)):return {'state':'login-required','group':group}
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
    if (i/'.private-serve.json').is_file():
        return rotate_routed_dns(i,e,password,execute)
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


def routed_dns_record(i,e,password):
    from service_routes import check,ORIGINS,_env_lines
    cfg=json.loads(read_record(i/'dashboard.json'))
    _,before,manifest,_=check(i,e,cfg)
    if 'dns' not in before['routes']:raise ValueError('DNS private route unavailable')
    old=read_record(i/'.env',private=True).decode()
    baseline=read_record(i/ORIGINS/'.env',private=True).decode()
    def patch(raw):
        values=_env_lines(raw)
        if values.get('DNS_PASSWORD')!=e['DNS_PASSWORD']:raise ValueError('DNS origin baseline differs')
        return ''.join(k+'='+ (password if k=='DNS_PASSWORD' else v)+'\n' for k,v in values.items())
    return {'schema':1,'group':'dns','old':old,'new':patch(old),
            'base':baseline,'new_base':patch(baseline),'manifest':manifest}


def apply_routed_dns(i,state,execute,restore=False):
    from service_routes import adapter,read,write,digest,route_plan,serve_status,ORIGINS,JOURNAL,_env_lines
    if set(state)!={'schema','group','old','new','base','new_base','manifest'} or state['schema']!=1 or state['group']!='dns':
        raise ValueError('Invalid private DNS settings recovery record')
    old,new,base,new_base=(state[k] for k in ('old','new','base','new_base'))
    old_values,new_values,base_values,new_base_values=map(_env_lines,(old,new,base,new_base))
    if (old_values.get('DNS_PASSWORD')!=base_values.get('DNS_PASSWORD') or
            new_values.get('DNS_PASSWORD')!=new_base_values.get('DNS_PASSWORD')
            or {**old_values,'DNS_PASSWORD':new_values['DNS_PASSWORD']}!=new_values
            or {**base_values,'DNS_PASSWORD':new_base_values['DNS_PASSWORD']}!=new_base_values
            or not re.fullmatch(r'[A-Za-z0-9_.!@%+\-]{12,128}',new_values['DNS_PASSWORD'])
            or 'dns' in disabled(i)):
        raise ValueError('Unexpected private DNS credential change')
    manifest=state['manifest'];target={**manifest,'.env':digest(new.encode())}
    if (set(manifest)!={'.env','dashboard.json'} or manifest['.env']!=digest(old.encode()) or
            manifest['dashboard.json']!=digest(read_record(i/'dashboard.json')) or
            read_record(i/'.env',private=True).decode() not in (old,new) or
            read_record(i/ORIGINS/'.env',private=True).decode() not in (base,new_base) or
            read(i/ORIGINS,'manifest.json') not in (manifest,target)):
        raise ValueError('DNS configuration changed outside the route transaction')
    a=adapter();journal=read(i,JOURNAL)
    cfg=json.loads(read_record(i/'dashboard.json'));plan=route_plan(i,old_values,cfg,journal,a)
    host=json.loads(a.output('tailscale','status','--json'))
    if (plan!=journal['routes'] or 'dns' not in plan or host.get('BackendState')!='Running'
            or a.hostname(host['Self']['DNSName'])!=journal['host']):
        raise ValueError('Private DNS route changed')
    a.verify_config(serve_status(),plan,journal['host'])
    env_bytes,baseline_bytes,final_manifest=(old,base,manifest) if restore else (new,new_base,target)
    atomic_write(i/'.env',env_bytes.encode(),0o600)
    atomic_write(i/ORIGINS/'.env',baseline_bytes.encode(),0o600)
    write(i/ORIGINS,'manifest.json',final_manifest)
    execute(i,'up','-d','--no-deps','--force-recreate','--no-build','--pull','never','pihole',timeout=180)
    verify_dns(old_values,_env_lines(env_bytes)['DNS_PASSWORD'])


def rotate_routed_dns(i,e,password,execute):
    state=routed_dns_record(i,e,password)
    verify_dns(e,e['DNS_PASSWORD'])
    atomic_write(i/PENDING,json.dumps(state).encode(),0o600)
    try:apply_routed_dns(i,state,execute)
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):
        apply_routed_dns(i,state,execute,restore=True)
        (i/PENDING).unlink()
        raise
    (i/PENDING).unlink()
    return {'state':'settings-saved','group':'dns'}


def recover_dns(i,before,execute):
    # Older DNS journal is the exact previous private .env; never restore it
    # over unrelated edits. This operation runs under the owner backup lock.
    from active_instance import env
    current=read_record(i/'.env',private=True)
    def parse(raw):
        lines=raw.decode().splitlines(keepends=True)
        matches=[n for n,line in enumerate(lines) if line.startswith('DNS_PASSWORD=')]
        if len(matches)!=1:raise ValueError('Invalid DNS credential journal')
        idx=matches[0]
        password=lines[idx].partition('=')[2].rstrip('\n')
        lines[idx]='DNS_PASSWORD=\n'
        return lines,password
    old_lines,old_password=parse(before)
    new_lines,_=parse(current)
    e=env(i)
    if (old_lines!=new_lines or not old_password or
            'dns' not in e['COMPOSE_PROFILES'].split(',') or 'dns' in disabled(i)):
        raise ValueError('DNS settings changed outside the credential transaction')
    atomic_write(i/'.env',before,0o600)
    execute(i,'up','-d','--no-deps','--force-recreate','--no-build','--pull','never','pihole',timeout=180)
    verify_dns(e,old_password)
    (i/PENDING).unlink()
    return {'state':'recovered','group':'dns'}


def tmdb_record(i,e,key):
    from owner_console import tmdb_env
    old=read_record(i/'.env',private=True).decode()
    state={'schema':1,'group':'movies','old':old,'new':tmdb_env(old.encode(),key).decode()}
    if (i/'.private-origins').exists() or (i/'.private-origins').is_symlink():
        from service_routes import check,ORIGINS,_env_lines
        cfg=json.loads(read_record(i/'dashboard.json'))
        _,journal,manifest,_=check(i,e,cfg)
        if 'movies' not in journal['routes']:raise ValueError('Movie private route unavailable')
        base=read_record(i/ORIGINS/'.env',private=True).decode()
        if _env_lines(base).get('TMDB_API_KEY')!=e.get('TMDB_API_KEY'):
            raise ValueError('Movie origin key baseline differs')
        state.update(base=base,new_base=tmdb_env(base.encode(),key).decode(),manifest=manifest)
    return state


def verify_tmdb_runtime(i,e,key):
    from service_lifecycle import rows
    for attempt in range(30):
        row=rows(i).get('backend')
        if row and row['running']:
            details=json.loads(subprocess.check_output(['docker','inspect',row['id']],text=True,stderr=subprocess.DEVNULL,timeout=30))[0]
            if 'TMDB_API_KEY='+key in details['Config']['Env']:
                try:
                    with opener().open(local_url(e,'MOVIE_PORT','/api/auth/me'),timeout=5) as response:
                        if response.status==200:return
                except urllib.error.HTTPError as exc:
                    if exc.code==401:
                        exc.close()
                        return
                    exc.close()
                except OSError:pass
        if attempt<29:time.sleep(2)
    raise ValueError('StreamHub backend configuration or readiness differs')


def apply_tmdb(i,state,execute,restore=False):
    from service_routes import _env_lines
    from owner_console import tmdb_env
    fields={'schema','group','old','new'}
    routed_fields={'base','new_base','manifest'}
    if (set(state) not in (fields,fields|routed_fields) or state['schema']!=1 or
            state['group']!='movies' or 'movies' in disabled(i)):
        raise ValueError('Invalid StreamHub configuration transaction')
    old,new=state['old'],state['new']
    prior,updated=map(_env_lines,(old,new))
    key=updated['TMDB_API_KEY']
    if ('movies' not in prior['COMPOSE_PROFILES'].split(',') or
            tmdb_env(old.encode(),key).decode()!=new or
            read_record(i/'.env',private=True).decode() not in (old,new)):
        raise ValueError('StreamHub settings changed outside the transaction')
    value=old if restore else new
    if routed_fields<=state.keys():
        from service_routes import adapter,read,write,digest,route_plan,serve_status,ORIGINS,JOURNAL
        base,new_base,manifest=(state[x] for x in ('base','new_base','manifest'))
        target={**manifest,'.env':digest(new.encode())}
        if (_env_lines(base).get('TMDB_API_KEY')!=prior['TMDB_API_KEY'] or
                tmdb_env(base.encode(),key).decode()!=new_base or
                set(manifest)!={'.env','dashboard.json'} or
                manifest['.env']!=digest(old.encode()) or
                manifest['dashboard.json']!=digest(read_record(i/'dashboard.json')) or
                read_record(i/ORIGINS/'.env',private=True).decode() not in (base,new_base) or
                read(i/ORIGINS,'manifest.json') not in (manifest,target)):
            raise ValueError('StreamHub origin state changed outside the transaction')
        a=adapter();journal=read(i,JOURNAL)
        cfg=json.loads(read_record(i/'dashboard.json'));plan=route_plan(i,prior,cfg,journal,a)
        host=json.loads(a.output('tailscale','status','--json'))
        if (plan!=journal['routes'] or 'movies' not in plan or host.get('BackendState')!='Running' or
                a.hostname(host['Self']['DNSName'])!=journal['host']):
            raise ValueError('StreamHub private route changed')
        a.verify_config(serve_status(),plan,journal['host'])
        atomic_write(i/'.env',value.encode(),0o600)
        atomic_write(i/ORIGINS/'.env',(base if restore else new_base).encode(),0o600)
        write(i/ORIGINS,'manifest.json',manifest if restore else target)
    else:
        if (i/'.private-origins').exists() or (i/'.private-origins').is_symlink():
            raise ValueError('StreamHub private origin appeared during configuration')
        atomic_write(i/'.env',value.encode(),0o600)
    execute(i,'up','-d','--no-deps','--force-recreate','--no-build','--pull','never','backend',timeout=180)
    verify_tmdb_runtime(i,prior,_env_lines(value)['TMDB_API_KEY'])


def rotate_tmdb(i,e,key,execute):
    if (i/PENDING).exists() or (i/PENDING).is_symlink():raise ValueError('Previous configuration requires recovery')
    state=tmdb_record(i,e,key)
    verify_tmdb_runtime(i,e,e['TMDB_API_KEY'])
    atomic_write(i/PENDING,json.dumps(state).encode(),0o600)
    try:apply_tmdb(i,state,execute)
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):
        apply_tmdb(i,state,execute,restore=True)
        (i/PENDING).unlink()
        raise
    (i/PENDING).unlink()
    return {'state':'settings-saved','group':'movies'}


def recover_pending(i):
    from service_lifecycle import execute
    previous=read_record(i/PENDING,private=True)
    if previous.lstrip().startswith(b'{'):
        state=json.loads(previous)
        if not isinstance(state,dict) or state.get('schema')!=1:
            raise ValueError('Invalid configuration recovery journal')
        if state.get('group')=='soulseek':
            from service_provider import recover_credentials
            return recover_credentials(i,state)
        if state.get('group')=='app-preference':
            from service_preferences import recover
            return recover(i,state)
        if state.get('group')=='dns-preferences':
            return recover_dns_preferences(i,state)
        if state.get('group')=='dns':
            apply_routed_dns(i,state,execute,restore=True)
            (i/PENDING).unlink()
            return {'state':'recovered','group':'dns'}
        if state.get('group')=='files':
            return recover_nextcloud(i,state)
        if state.get('group')=='movies':
            apply_tmdb(i,state,execute,restore=True)
            (i/PENDING).unlink()
            return {'state':'recovered','group':'movies'}
        raise ValueError('Unknown configuration recovery group')
    return recover_dns(i,previous,execute)


NEXTCLOUD_SETTINGS={'default_language':{'en','es'},'default_phone_region':{'MX','US'},
                    'default_locale':{'en_US','es_MX','es_ES','en_GB'}}
NEXTCLOUD_LEGACY={'default_language','default_phone_region'}


def nextcloud_keys(keys):
    # Accept previously persisted two-key transactions as well.
    return set(keys) in (NEXTCLOUD_LEGACY,set(NEXTCLOUD_SETTINGS))


def nextcloud_safe(value):
    return value is None or isinstance(value,str) and re.fullmatch('[A-Za-z_ -]{1,32}',value) is not None


def nextcloud_values(i):
    from nextcloud_origin import occ
    status=json.loads(occ(i,'status','--output=json'))
    if status.get('installed') is not True or status.get('maintenance') is True:
        raise ValueError('Nextcloud must be installed and operational')
    system=json.loads(occ(i,'config:list','system'))['system']
    # Select only nonsecret defaults. Other config values never leave the backend.
    result={key:system.get(key) for key in NEXTCLOUD_SETTINGS}
    if any(not nextcloud_safe(v) for v in result.values()):
        raise ValueError('Unsupported existing Nextcloud preference')
    return result


def nextcloud_apply(i,values):
    from nextcloud_origin import occ
    current=nextcloud_values(i)
    if not nextcloud_keys(values):raise ValueError('Invalid Nextcloud preference keys')
    for key in values:
        value=values[key]
        if current[key]==value:continue
        if value is None:occ(i,'config:system:delete',key)
        else:occ(i,'config:system:set',key,'--value='+value)
    actual=nextcloud_values(i)
    if {key:actual[key] for key in values}!=values:
        raise ValueError('Nextcloud preferences could not be verified')


def rotate_nextcloud(i,values):
    if not nextcloud_keys(values) or any(
            not isinstance(v,str) or v not in NEXTCLOUD_SETTINGS[key]|{''} for key,v in values.items()):
        raise ValueError('Select supported Nextcloud language, region and locale')
    pending=i/PENDING
    if pending.exists() or pending.is_symlink():raise ValueError('Existing configuration transaction')
    current=nextcloud_values(i)
    before={k:current[k] for k in values}
    values={k:v if v else before[k] for k,v in values.items()}
    if values==before:return {'state':'settings-saved','group':'files'}
    atomic_write(pending,json.dumps({'schema':1,'group':'files','before':before,'after':values}).encode(),0o600)
    try:nextcloud_apply(i,values)
    except (OSError,ValueError,KeyError,subprocess.SubprocessError):
        nextcloud_apply(i,before)
        pending.unlink()
        raise
    pending.unlink()
    return {'state':'settings-saved','group':'files'}


def recover_nextcloud(i,state):
    if set(state)!={'schema','group','before','after'}:
        raise ValueError('Invalid Nextcloud recovery journal')
    before=state['before'];after=state['after']
    if (not isinstance(before,dict) or not isinstance(after,dict) or
            not nextcloud_keys(before) or set(after)!=set(before)
            or any(not nextcloud_safe(v) for v in before.values())
            or any(v!=before[k] and (not isinstance(v,str) or v not in NEXTCLOUD_SETTINGS[k]) for k,v in after.items())):
        raise ValueError('Invalid Nextcloud recovery settings')
    now=nextcloud_values(i)
    if any(now[k] not in (before[k],after[k]) for k in before):
        raise ValueError('Nextcloud preferences changed outside the transaction')
    nextcloud_apply(i,before)
    (i/PENDING).unlink()
    return {'state':'recovered','group':'files'}


# Owner-facing observations are deliberately finite enums/booleans; never
# return compose environment values, authentication tokens or provider URLs.
def application_settings(group, services):
    def setting(service, key):
        return _environment(services.get(service, {})).get(key)
    def has(service, key):
        return bool(setting(service,key))
    def fixed(service, key, expected):
        return setting(service,key)==expected
    if group=='music':
        return {'catalog_scan_automatic':setting('navidrome','ND_SCANNER_ENABLED') not in ('false','0') and (setting('navidrome','ND_SCANNER_SCHEDULE') or setting('navidrome','ND_SCANSCHEDULE')) not in (None,'','0','0s'),
                'native_account_management_closed':fixed('jobbi-music','ENABLE_ACCOUNT_MANAGEMENT','false'),
                'soulseek_connected':has('jobbi-music','SLSKD_URL'),
                'invidious_connected':setting('jobbi-music','INVIDIOUS_URL') not in (None,'','disabled')}
    if group=='movies':
        return {'tmdb_configured':has('backend','TMDB_API_KEY'),
                'indexer_configured':has('backend','PROWLARR_API_KEY'),
                'private_https':fixed('backend','JOBBI_PRIVATE_HTTPS','true')}
    if group=='photos':
        return {'local_machine_learning':fixed('immich-server','IMMICH_MACHINE_LEARNING_URL','http://immich-machine-learning:3003')}
    if group=='files':
        return {'local_database':fixed('nextcloud','POSTGRES_HOST','nextcloud-db')}
    if group=='passwords':
        return {'registration_closed':fixed('vaultwarden','SIGNUPS_ALLOWED','false'),
                'admin_disabled':not has('vaultwarden','ADMIN_TOKEN')}
    if group=='tasks':
        return {'registration_closed':fixed('vikunja','VIKUNJA_SERVICE_ENABLEREGISTRATION','false'),
                'local_database':fixed('vikunja','VIKUNJA_DATABASE_HOST','vikunja-db')}
    if group=='dns':
        return {'dhcp_disabled':fixed('pihole','FTLCONF_dhcp_active','false')}
    if group=='monitor':
        return {'local_sqlite':fixed('uptime-kuma','UPTIME_KUMA_DB_TYPE','sqlite')}
    if group=='soulseek':
        return {'network_account_configured':has('slskd','SLSKD_SLSK_USERNAME') and has('slskd','SLSKD_SLSK_PASSWORD'),
                'remote_configuration_closed':fixed('slskd','SLSKD_REMOTE_CONFIGURATION','false')}
    if group=='invidious':
        try:
            config=json.loads(setting('invidious','INVIDIOUS_CONFIG') or '{}')
        except (TypeError,ValueError):
            config={}
        if not isinstance(config,dict):config={}
        return {'registration_closed':config.get('registration_enabled') is False,
                'statistics_disabled':config.get('statistics_enabled') is False,
                'companion_read_only':services.get('invidious-companion',{}).get('read_only') is True}
    raise ValueError('Unsupported application settings')


def inspect_settings(i,group):
    from service_lifecycle import definitions
    services=definitions(i)
    members=GROUPS.get(group,PROVIDERS.get(group))
    if members is None or not members<=services.keys():
        raise ValueError('Required application configuration unavailable')
    return {'state':'settings','group':group,'settings':application_settings(group,services)}


DNS_PREFERENCES={'dnssec':{True,False},'privacy':{0,1,2,3}}


def valid_dns_preferences(values):
    return (isinstance(values,dict) and set(values)==set(DNS_PREFERENCES)
            and type(values['dnssec']) is bool and type(values['privacy']) is int
            and values['privacy'] in DNS_PREFERENCES['privacy'])


def dns_preferences(i):
    import tomllib
    from owner_management import call
    # Query the native persisted config inside the selected container.
    # Only two nonsecret, typed values are returned to the browser.
    state=tomllib.loads(call(i,['exec','-T','pihole','cat','/etc/pihole/pihole.toml']))
    values={'dnssec':state['dns']['dnssec'],'privacy':state['misc']['privacylevel']}
    if not valid_dns_preferences(values):raise ValueError('Unsupported Pi-hole preferences')
    return values



def verify_dns_listener(e):
    """Check the actual local resolver, not just HTTP; no public queries."""
    import secrets
    import socket
    import struct
    port=int(e['DNS_LISTEN_PORT'])
    if e.get('BIND_IP')!='127.0.0.1' or not 1<=port<=65535:
        raise ValueError('Private DNS listener required')
    ident=secrets.randbits(16)
    query=struct.pack('!6H',ident,0x100,1,0,0,0)+b'\x09localhost\x00'+struct.pack('!HH',1,1)
    for attempt in range(15):
        try:
            with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
                sock.settimeout(2)
                sock.connect(('127.0.0.1',port))
                sock.send(query)
                response=sock.recv(4096)
            if len(response)>=12:
                received,flags,questions,answers,_,_=struct.unpack('!6H',response[:12])
                if received==ident and flags&0x8000 and not flags&0x020f and questions==1 and answers>0:return
        except OSError:pass
        if attempt<14:time.sleep(2)
    raise ValueError('Private DNS resolver did not answer the local test')

def apply_dns_preferences(i,e,values):
    from service_lifecycle import execute
    from owner_management import call
    if not valid_dns_preferences(values):raise ValueError('Invalid Pi-hole preferences')
    current=dns_preferences(i)
    if values['dnssec']!=current['dnssec']:
        call(i,['exec','-T','pihole','pihole-FTL','--config','dns.dnssec',
                'true' if values['dnssec'] else 'false'])
    if values['privacy']!=current['privacy']:
        call(i,['exec','-T','pihole','pihole-FTL','--config','misc.privacylevel',str(values['privacy'])])
    # Also restart after a partially applied journal so the observed
    # persisted settings are applied by the live resolver.
    execute(i,'restart','pihole',timeout=120)
    verify_dns(e,e['DNS_PASSWORD'])
    verify_dns_listener(e)
    if dns_preferences(i)!=values:raise ValueError('Pi-hole preferences could not be verified')


def rotate_dns_preferences(i,e,values):
    from service_lifecycle import definitions
    if not valid_dns_preferences(values):raise ValueError('Select valid DNS preferences')
    settings=_environment(definitions(i)['pihole'])
    if any(k in settings for k in ('FTLCONF_dns_dnssec','FTLCONF_misc_privacylevel')):
        raise ValueError('Pi-hole preferences are managed by the deployment')
    journal=i/PENDING
    if journal.exists() or journal.is_symlink():raise ValueError('Existing configuration transaction')
    before=dns_preferences(i)
    if before==values:return {'state':'settings-saved','group':'dns'}
    verify_dns(e,e['DNS_PASSWORD'])
    record={'schema':1,'group':'dns-preferences','before':before,'after':values}
    atomic_write(journal,json.dumps(record).encode(),0o600)
    try:
        apply_dns_preferences(i,e,values)
    except (OSError,ValueError,KeyError,subprocess.SubprocessError):
        recover_dns_preferences(i,record)
        raise
    journal.unlink()
    return {'state':'settings-saved','group':'dns'}


def recover_dns_preferences(i,record):
    from active_instance import env
    if (set(record)!={'schema','group','before','after'} or record['schema']!=1 or
            record['group']!='dns-preferences' or not valid_dns_preferences(record['before'])
            or not valid_dns_preferences(record['after'])):
        raise ValueError('Invalid DNS preference recovery record')
    current=dns_preferences(i)
    if any(current[k] not in (record['before'][k],record['after'][k]) for k in current):
        raise ValueError('DNS preferences changed outside the transaction')
    apply_dns_preferences(i,env(i),record['before'])
    (i/PENDING).unlink()
    return {'state':'recovered','group':'dns'}
