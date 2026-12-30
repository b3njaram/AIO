"""Private owner-only service diagnostics and account management."""
import json,re,subprocess
from pathlib import Path
from diagnostics import inspect
from account_email import valid as valid_email
from active_instance import env
from production_cutover import snapshot
ROOT=Path(__file__).resolve().parents[1]
RESTARTABLE={'dashboard','frontend','backend','prowlarr','torrserver','navidrome','jobbi-music','jobbi-quarantine','immich-server','immich-machine-learning','nextcloud','vaultwarden','vikunja','uptime-kuma','slskd','invidious','invidious-companion','pihole'}
MOVIES="""import fs from 'node:fs';
import {listAccounts,createAccount,updateAccount} from './admin.js';
import {db} from './db.js';
const q=JSON.parse(fs.readFileSync(0,'utf8'));
if(q.action==='list'){
 console.log(JSON.stringify(listAccounts().map(({id,username,isAdmin,disabled})=>({id,username,isAdmin,disabled}))));
}else if(q.action==='create'){
 db.transaction(()=>{
  const id=createAccount(q.username,q.password);
  if(q.role==='admin'){
   const result=db.prepare('UPDATE users SET is_admin=1 WHERE id=? AND is_admin=0').run(id);
   if(result.changes!==1)throw Error('Account role could not be assigned');
  }
 }).immediate();
 console.log(JSON.stringify({ok:true}));
}else{
 db.transaction(()=>{
  const u=listAccounts().find(x=>x.id===q.id);
  if(!u||u.isAdmin)throw Error('Only ordinary accounts');
  updateAccount(0,q.id,q.action,q.password);
 }).immediate();
 console.log(JSON.stringify({ok:true}));
}
"""
def call(i,args,payload=None):
    result=subprocess.run(['bash',str(ROOT/'scripts/ctl.sh'),str(i),*args],input=payload,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT if args[0]=='logs' else subprocess.DEVNULL,timeout=90,check=True)
    if len(result.stdout)>262144:raise ValueError('Response too large')
    return result.stdout
def installed(i):return set(env(i)['COMPOSE_PROFILES'].split(','))
def password(v):
    if not isinstance(v,str) or not 12<=len(v)<=128 or any(ord(c)<32 or ord(c)==127 for c in v):raise ValueError('Use 12–128 printable characters')
    return v
def account_role(q):
    role=q.get('role','user')
    if role not in ('user','admin'):raise ValueError('Choose a User or Admin role')
    return role
def username(v):
    if not isinstance(v,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{2,39}',v):raise ValueError('Invalid username')
    return v
def movie(i,q):
    return json.loads(call(i,['exec','-T','backend','node','--input-type=module','-e',MOVIES],json.dumps(q)))
NEXTCLOUD_OCC = ('exec', '-T', '-u', 'www-data', 'nextcloud', 'php', 'occ')
NEXTCLOUD_PASSWORD_RESET = (
    'IFS= read -r OC_PASS && export OC_PASS && '
    'exec php occ user:resetpassword --password-from-env -- "$1"'
)


def nextcloud_account(instance, request):
    action = request['action']
    name = username(request.get('username'))
    fields = {'app', 'action', 'username'}
    if action != 'inspect':
        fields.add('consent')
    if action == 'reset-password':
        fields.add('password')
    if set(request) != fields:
        raise ValueError('Invalid Nextcloud account request')
    info = json.loads(call(instance, [*NEXTCLOUD_OCC, 'user:info', '--output=json', '--', name]))
    if not isinstance(info, dict) or info.get('user_id') != name or type(info.get('enabled')) is not bool:
        raise ValueError('Unexpected Nextcloud user record')
    groups = info.get('groups')
    if not isinstance(groups, list) or any(not isinstance(group, str) for group in groups):
        raise ValueError('Unexpected Nextcloud group record')
    managed = not groups and info.get('backend') == 'Database'
    if action == 'inspect':
        return {'username': name, 'disabled': not info['enabled'], 'managed': managed}
    if not managed:
        raise ValueError('Use native administration for privileged or external accounts')
    if action == 'reset-password':
        secret = password(request['password'])
        call(instance, ['exec', '-T', '-u', 'www-data', 'nextcloud', 'sh', '-c',
                        NEXTCLOUD_PASSWORD_RESET, 'jobbi-account', name], secret + '\n')
    else:
        operation = {'enable': 'user:enable', 'disable': 'user:disable'}[action]
        call(instance, [*NEXTCLOUD_OCC, operation, '--', name])
    return {'ok': True}


def photo_accounts(instance, request):
    action = request.get('action')
    fields = {'app', 'action', 'admin_email', 'admin_password'}
    if action == 'create':
        fields.update(('name', 'email', 'password', 'consent'))
        if 'role' in request:fields.add('role');account_role(request)
    if action not in ('list', 'create') or set(request) != fields or 'photos' not in installed(instance):
        raise ValueError('Invalid Immich account request')
    for field in ('admin_email', 'email') if action == 'create' else ('admin_email',):
        value = request[field]
        if not valid_email(value):
            raise ValueError('Enter a valid email address')
    if not isinstance(request['admin_password'], str) or not 1 <= len(request['admin_password']) <= 256:
        raise ValueError('Enter the Immich administrator password')
    if action == 'create':
        if request['consent'] is not True or not isinstance(request['name'], str) or not 1 <= len(request['name'].strip()) <= 100:
            raise ValueError('A name and owner approval are required')
        password(request['password'])
    script = (ROOT / 'scripts/immich_accounts.cjs').read_text()
    return json.loads(call(instance, ['exec', '-T', 'immich-server', 'node', '-e', script], json.dumps(request)))


def account(i,q):
    app=q.get('app');action=q.get('action')
    if app == 'music':
        from music_accounts import operate
        return operate(i,q)
    if app == 'passwords':
        from vault_accounts import operate
        return operate(i,q)
    if app == 'tasks':
        from task_accounts import operate
        return operate(i,q)
    if app == 'photos':return photo_accounts(i, q)
    if app not in ('movies','files') or app not in installed(i):raise ValueError('Use native app administration')
    if action=='list' and set(q)=={'app','action'}:
        if app=='movies':return {'users':movie(i,{'action':'list'})}
        result=json.loads(call(i,['exec','-T','-u','www-data','nextcloud','php','occ','user:list','--output=json']))
        if not isinstance(result,dict):raise ValueError('Unexpected account response')
        return {'users':[{'username':name} for name in sorted(result)]}
    if app == 'files' and action == 'inspect':
        return nextcloud_account(i, q)
    if q.get('consent') is not True:raise ValueError('Explicit owner approval required')
    if action=='create' and set(q) in ({'app','action','username','password','consent'},{'app','action','username','password','consent','role'}):
        u=username(q['username']);pw=password(q['password']);role=account_role(q)
        if app=='movies':return movie(i,{'action':'create','username':u,'password':pw,**({'role':role} if 'role' in q else {})})
        call(i,['exec','-T','-u','www-data','nextcloud','sh','-c',('IFS= read -r OC_PASS && export OC_PASS && exec php occ user:add --password-from-env --group=admin -- "$1"' if role=='admin' else 'IFS= read -r OC_PASS && export OC_PASS && exec php occ user:add --password-from-env -- "$1"'),'jobbi-account',u],pw+'\n')
        return {'ok':True}
    if app == 'files' and action in ('enable', 'disable', 'reset-password'):
        return nextcloud_account(i, q)
    if app=='movies' and action in ('enable','disable','reset-password'):
        keys={'app','action','id','consent'}|({'password'} if action=='reset-password' else set())
        if set(q)!=keys or type(q['id']) is not int or not 1<=q['id']<=2147483647:raise ValueError('Invalid action')
        data={'action':action,'id':q['id']}
        if action=='reset-password':data['password']=password(q['password'])
        return movie(i,data)
    raise ValueError('Unsupported account operation')
def support_bundle(instance):
    report = inspect(instance)
    services = []
    for row in report['services']:
        name = row['Service']
        if name in RESTARTABLE:
            state = 'running' if row['State'] == 'running' else 'unavailable'
            health = row['Health']
            if health not in ('healthy', 'unhealthy', 'starting'):
                health = 'unverified'
            services.append({'service': name, 'state': state, 'health': health})
    return {
        'schema': 1,
        'kind': 'jobbi-owner-support',
        'at': report['at'],
        'data_free_percent': report['data_free_percent'],
        'docker_free_percent': report['docker_free_percent'],
        'ram_gib': report['ram_gib'],
        'temperatures_c': [item['celsius'] for item in report['thermal_zones']],
        'alert_count': len(report['alerts']),
        'services': services,
    }

EVENT_TYPES = (
    ('error', re.compile(r'\b(error|fatal|panic|exception)\b', re.I)),
    ('warning', re.compile(r'\b(warn|warning)\b', re.I)),
    ('timeout', re.compile(r'\b(timeout|timed out)\b', re.I)),
)
LOG_TIMESTAMP = re.compile(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?Z')


def diagnostic_events(instance, service, minutes):
    if type(minutes) is not int or minutes not in (5, 15, 30):
        raise ValueError('Select an available diagnostic window')
    raw = call(instance, ['logs', '--no-color', '--no-log-prefix', '--timestamps',
                          '--tail', '100', '--since', str(minutes) + 'm', service])
    events = []
    for line in raw.splitlines():
        timestamp, _, message = line.partition(' ')
        if not LOG_TIMESTAMP.fullmatch(timestamp):
            continue
        for name, pattern in EVENT_TYPES:
            if pattern.search(message):
                events.append({'at': timestamp, 'type': name})
    return {'events': events}


def diagnostics(i,q):
    if q == {'action': 'support-bundle'}:
        return support_bundle(i)
    if q=={'action':'status'}:
        d=inspect(i)
        return {k:d[k] for k in ('at','data_free_percent','docker_free_percent','ram_gib','load_average','thermal_zones','services','alerts')}
    if q.get('action')=='logs':
        from owner_logs import read
        return read(i,q)
    name=q.get('service')
    if not isinstance(name,str) or not re.fullmatch('[a-z0-9][a-z0-9_-]{0,63}',name):raise ValueError('Invalid service')
    row=next((x for x in snapshot(i) if x['service']==name),None)
    if not row:raise ValueError('Service not installed')
    if q=={'action':'restart','service':name,'consent':True} and q['consent'] is True:
        if name not in RESTARTABLE:raise ValueError('Unsupported service')
        call(i,['restart','--timeout','15',name])
        after=next((x for x in snapshot(i) if x['service']==name),None)
        if not after or after['id']!=row['id']:raise ValueError('Container identity changed')
        return {'running':after['running'],'health':after['health']}
    if set(q) == {'action', 'service', 'minutes'} and q['action'] == 'timeline':
        return diagnostic_events(i, name, q['minutes'])
    if q=={'action':'events','service':name}:
        raw=call(i,['logs','--no-color','--tail','100','--since','30m',name])
        counts={k:sum(bool(re.search(p,line,re.I)) for line in raw.splitlines()) for k,p in [('error',r'\b(error|fatal|panic|exception)\b'),('warning',r'\b(warn|warning)\b'),('timeout',r'\b(timeout|timed out)\b')]}
        return {'counts':counts,'sample_lines':len(raw.splitlines())}
    raise ValueError('Unsupported diagnostic operation')
def create_accounts(instance, request):
    if set(request) != {'action', 'username', 'passwords', 'consent'} or request['consent'] is not True:
        raise ValueError('Explicit owner approval required')
    name = username(request['username'])
    passwords = request['passwords']
    supported = installed(instance) & {'movies', 'files'}
    if not isinstance(passwords, dict) or not passwords or not passwords.keys() <= supported:
        raise ValueError('Select installed applications with managed accounts')
    validated = {app: password(value) for app, value in passwords.items()}
    if len(set(validated.values())) != len(validated):
        raise ValueError('Use a different password for each application')
    results = {}
    for app, secret in validated.items():
        try:
            result = account(instance, {'app': app, 'action': 'create', 'username': name,
                                        'password': secret, 'consent': True})
            results[app] = 'created' if result.get('ok') is True else 'needs_review'
        except (OSError, subprocess.SubprocessError, ValueError):
            results[app] = 'needs_review'
    return {'results': results}


def application_power(instance, request):
    from release_updates import APP_GROUPS
    group = request.get('group')
    if (set(request) != {'action', 'group', 'consent'} or request['consent'] is not True
            or not isinstance(group, str) or group == 'home' or group not in APP_GROUPS
            or group not in installed(instance)):
        raise ValueError('Select an installed optional application and confirm')
    definitions = json.loads(call(instance, ['config', '--format', 'json']))['services']
    members = APP_GROUPS[group][1].intersection(definitions)
    if not members:
        raise ValueError('Application configuration unavailable')
    before = {r['service']: r for r in snapshot(instance)}
    if not members <= before.keys() or any(before[name]['restart'] != 'unless-stopped' for name in members):
        raise ValueError('Existing application containers with ordinary restart policy required')
    start = request['action'] == 'start-application'
    for name, definition in definitions.items():
        dependencies = set(definition.get('depends_on', {}))
        if name in members and start:
            if any(not before.get(dep, {}).get('running') for dep in dependencies - members):
                raise ValueError('A required external service is stopped')
        if name not in members and not start and dependencies & members and before.get(name, {}).get('running'):
            raise ValueError('Another running service depends on this application')
    names = sorted(members)
    if any(before[name]['running'] != start for name in names):
        call(instance, ['start', *names] if start else ['stop', '--timeout', '20', *names])
    after = {r['service']: r for r in snapshot(instance)}
    for name in names:
        row = after.get(name)
        if not row or row['id'] != before[name]['id'] or row['running'] != start:
            raise ValueError('Application state changed during the operation')
    return {'running': start, 'services': names}


def handle(i,q):
    if q=={'action':'recover-service-route','consent':True}:
        from service_routes import recover_pending
        return recover_pending(i)
    if q=={'action':'recover-service-configuration','consent':True}:
        from service_configuration import recover_pending
        return recover_pending(i)
    if not isinstance(q,dict):raise ValueError('Invalid request')
    if q=={'action':'capabilities'}:return {'installed_apps':sorted(installed(i)&{'music','movies','photos','files','passwords','tasks','dns','monitor'}),'account_apps':sorted(installed(i)&{'movies','files'}),'music_accounts':'music' in installed(i),'vault_accounts':'passwords' in installed(i) and bool(env(i).get('VAULT_ADMIN_TOKEN')),'task_accounts':'tasks' in installed(i),'photo_accounts':'photos' in installed(i),'restartable':sorted(RESTARTABLE)}
    if q.get('action') in ('service-catalog','install-service','resume-service-install','retire-service','restore-service','configure-service','service-progress','pause-service-install','uninstall-service','reinstall-service','test-service-connection','validate-service-configuration','configure-dns-password','configure-soulseek','configure-nextcloud','read-service-settings','inspect-service-settings','configure-dns-preferences','read-app-preference','configure-app-preference'):
        from service_lifecycle import handle as lifecycle
        return lifecycle(i,q)
    if q.get('action') == 'create-accounts':
        return create_accounts(i, q)
    if q.get('action') in ('start-application', 'stop-application'):
        return application_power(i, q)
    if 'app' in q:return account(i,q)
    return diagnostics(i,q)

