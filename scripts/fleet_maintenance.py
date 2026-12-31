"""Owner-approved, exact Fleet maintenance requests. No arbitrary code or shell."""
import datetime as dt,fcntl,hashlib,http.client,json,os,re,stat,subprocess
from pathlib import Path
import fleet_agent
from maintenance_alerts import atomic,private_read
from owner_management import RESTARTABLE
OPERATIONS={'diagnostics','restart','check-updates','vendor-update','package-update','backup','host-status','host-verify','host-activate','host-prepare-rollback','service-events'}
PACKAGE_TAG=re.compile(r'jobbi-home-v(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}')
GROUPS={'all','music','movies','photos','files','passwords','tasks','dns','monitor'}
def validate(q):
    if not isinstance(q,dict) or set(q)!={'id','operation','target','expires'} or not isinstance(q['id'],str) or not re.fullmatch('[a-f0-9]{32}',q['id']):raise ValueError('Invalid maintenance request')
    op,target=q['operation'],q['target']
    if not isinstance(op,str) or not isinstance(target,str) or op not in OPERATIONS:raise ValueError('Unsupported request')
    if op in ('restart','service-events'):
        valid_target = target in RESTARTABLE
    elif op=='package-update':
        valid_target = bool(PACKAGE_TAG.fullmatch(target))
    elif op=='vendor-update':
        valid_target = target in GROUPS
    elif op in ('host-verify','host-activate','host-prepare-rollback'):
        valid_target = bool(re.fullmatch('[0-9a-f]{40}',target))
    else:
        valid_target = target==''
    if not valid_target:raise ValueError('Invalid target')
    if not isinstance(q['expires'],str) or len(q['expires'])>64:raise ValueError('Invalid expiration')
    expires=dt.datetime.fromisoformat(q['expires'])
    now=dt.datetime.now(dt.timezone.utc)
    if expires.tzinfo is None or not now<expires<=now+dt.timedelta(minutes=31):raise ValueError('Request expired or invalid')
    return q
def contact(i,q):
    c=fleet_agent.read(i)
    if not c or c['state']!='enabled':raise ValueError('Fleet is not enrolled')
    return fleet_agent.request('/v1/agent/maintenance',c['token'],{**q,'agent':c['id']})
def request(i):
    data=contact(i,{'action':'list'})
    if not isinstance(data,dict) or set(data)!={'request'}:raise ValueError('Invalid Fleet response')
    return validate(data['request']) if data['request'] is not None else None
def execute(i,q,operate):
    op,target=q['operation'],q['target']
    if op=='diagnostics':
        d=operate(i,{'action':'management','request':{'action':'status'}})
        return 'Services: '+str(len(d['services']))+'; alerts: '+str(len(d['alerts']))
    if op=='service-events':
        data=operate(i,{'action':'management','request':{'action':'events','service':target}})
        counts=data['counts']
        return ('Recent service log sample: '+str(data['sample_lines'])+' lines, '+str(counts['error'])+
                ' errors, '+str(counts['warning'])+' warnings, '+str(counts['timeout'])+' timeouts')
    if op=='host-activate':
        state=operate(i,{'action':'host_update_status'})
        phase=state.get('phase')
        if phase not in ('staged','rolling_back'):
            raise ValueError('No pending signed host transaction')
        destination=state.get('previous' if phase=='rolling_back' else 'target')
        if destination!=target or type(state.get('sequence')) is not int:
            raise ValueError('Pending host revision has changed')
        result=operate(i,{'action':'host_update','request':{'command':'reboot','sequence':state['sequence'],
                       'installed':state['installed'],'consent':True}})
        if result.get('accepted') is not True:
            raise ValueError('Host restart requires review')
        return 'Restart requested for '+target+'. Verify after boot.'
    if op=='host-prepare-rollback':
        state=operate(i,{'action':'host_update_status'})
        if state.get('phase') != 'installed' or state.get('installed') != target or type(state.get('sequence')) is not int:
            raise ValueError('Installed host revision has changed')
        result=operate(i,{'action':'host_update','request':{'command':'rollback','sequence':state['sequence'],
                       'installed':target,'consent':True}})
        if result.get('accepted') is not True:
            raise ValueError('Rollback preparation requires review')
        return 'Rollback prepared for '+target+'. Owner restart required.'
    if op=='host-verify':
        # The helper checks that the pinned revision and observed status agree.
        data=operate(i,{'action':'host_update_verify','expected':target})
        checks=data['services']
        if not data['revision_matches'] or not data['inventory_complete'] or checks['failed'] or not checks['healthy']:
            raise ValueError('Host verification needs review')
        return ('Installed revision '+target+': '+str(checks['healthy'])+' healthy, '+
                str(checks['unverified'])+' unverified')
    if op=='restart':
        d=operate(i,{'action':'management','request':{'action':'restart','service':target,'consent':True}})
        if not d['running'] or d['health']=='unhealthy':raise ValueError('Service did not recover')
        return 'Service running; health: '+('healthy' if d['health']=='healthy' else 'not verified')
    if op=='check-updates':
        d=operate(i,{'action':'updates','request':{'action':'check'}})
        state=d.get('state')
        return 'Package update: '+(state if state in ('current','available','incompatible','services_unhealthy','no_release') else 'review')
    if op=='package-update':
        data=operate(i,{'action':'updates','request':{'action':'apply','tag':target,'consent':True}})
        if data.get('state') not in ('current','complete') or data.get('tag') != target:
            raise ValueError('Package update outcome requires review')
        return 'Package '+target+': '+data['state']
    if op=='vendor-update':
        d=operate(i,{'action':'updates','request':{'action':'update-sync','group':None if target=='all' else target,'consent':True}})
        state=d.get('state')
        if state=='complete_with_remaining':return 'Application updates installed; remaining versions require review'
        if state not in ('current','complete','completed','installed','succeeded','active','success','promoted','applied'):raise ValueError('Update outcome requires review')
        return 'Application updates: '+state
    if op=='backup':
        d=operate(i,{'action':'recovery','request':{'operation':'backup','consent':True}})
        if d.get('job',{}).get('state') != 'complete':
            raise ValueError('Backup outcome requires local verification')
        return 'Independent backup complete'
    if op=='host-status':
        d=operate(i,{'action':'host_update_status'})
        phase=d.get('phase')
        if phase not in ('idle','staged','switching','installed','rolling_back','rolled_back','not_installed'):
            return 'Host update state: review'
        key={'staged':'target','rolling_back':'previous','installed':'installed','rolled_back':'installed'}.get(phase)
        revision=d.get(key)
        if key and isinstance(revision,str) and re.fullmatch('[a-f0-9]{40}',revision):
            return 'Host update state: '+phase+' '+revision
        return 'Host update state: '+phase
    raise ValueError('Unsupported operation')
def journal(i):
    # Old appliances retain their bounded JSON ledger as read-only replay evidence.
    p=i/'.fleet-maintenance.json'
    try:
        data=private_read(p,os.getuid())
        if not isinstance(data,dict) or len(data)>60 or any(not re.fullmatch('[a-f0-9]{32}',k) for k in data):raise ValueError('Invalid maintenance history')
        return data
    except FileNotFoundError:return {}
def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def reserve_receipt(instance, approved, decision):
    ident = approved['id']
    if not isinstance(ident,str) or not re.fullmatch('[a-f0-9]{32}',ident):
        raise ValueError('Invalid maintenance receipt identity')
    # Canonical hex round-trip ensures the filesystem component is a fixed
    #-length identifier, even if this helper is called outside handle().
    ident=bytes.fromhex(ident).hex()
    if ident in journal(instance):
        raise ValueError('Request already handled')
    directory = instance / '.fleet-maintenance-receipts'
    directory.mkdir(mode=0o700, exist_ok=True)
    metadata = directory.lstat()
    if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
        raise ValueError('Unsafe maintenance history')
    sync_directory(instance)
    path = directory / ident
    # An interrupted or incomplete receipt still consumes the identifier.
    dirfd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        pinned=os.fstat(dirfd)
        if pinned.st_ino!=metadata.st_ino or pinned.st_dev!=metadata.st_dev:
            raise ValueError('Maintenance history changed')
        fd = os.open(ident, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600,dir_fd=dirfd)
    except FileExistsError:
        raise ValueError('Request already handled') from None
    finally:os.close(dirfd)
    record = {**approved, 'decision': decision, 'at': dt.datetime.now(dt.timezone.utc).isoformat()}
    with os.fdopen(fd, 'w') as stream:
        json.dump({**record, 'state': 'rejecting' if decision == 'reject' else 'claiming'}, stream)
        stream.flush()
        os.fsync(stream.fileno())
    sync_directory(directory)
    return path, record


STANDING = frozenset({'diagnostics','service-events','check-updates','host-status','host-verify'})
GRANT = '.fleet-maintenance-grant.json'


def enrolled_identity(instance):
    enrollment = fleet_agent.read(instance)
    if enrollment and enrollment['state'] == 'enabled':
        return hashlib.sha256((enrollment['id'] + ':' + enrollment['token']).encode()).hexdigest()
    return None


def standing_grant(instance):
    try:
        record = private_read(instance / GRANT, os.getuid())
    except FileNotFoundError:
        return None
    if (not isinstance(record,dict) or set(record) != {'identity','expires','operations'}
            or not isinstance(record['identity'],str) or record['identity'] != enrolled_identity(instance)
            or not valid_scope(record['operations'])):
        return None
    expires = dt.datetime.fromisoformat(record['expires'])
    return record if expires.tzinfo and expires > dt.datetime.now(dt.timezone.utc) else None


def valid_scope(operations):
    if not isinstance(operations,list) or not 0 < len(operations) <= 32 or not all(isinstance(op,str) for op in operations):
        return False
    for rule in operations:
        kind, _, target = rule.partition(':')
        if rule in STANDING or rule=='backup':
            continue
        if kind=='restart' and target in RESTARTABLE:
            continue
        if kind=='package-update' and PACKAGE_TAG.fullmatch(target):
            continue
        return False
    return len(set(operations)) == len(operations)


def covered(grant, approved, allow_mutation):
    op=approved['operation']
    if op in STANDING:
        return op in grant['operations']
    if not allow_mutation:
        return False
    rule = op if op=='backup' else op+':'+approved['target']
    return rule in grant['operations']


def poll(instance, operate, *, allow_mutation=False):
    fleet_agent.identity(instance)
    with (instance/'.fleet-maintenance.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if not standing_grant(instance):
            return None
        approved = request(instance)
        if not approved:
            return None
        with (instance/'.fleet-grant.lock').open('a') as grant_lock:
            fcntl.flock(grant_lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            grant = standing_grant(instance)
            if not grant or not covered(grant,approved,allow_mutation):
                return None
            path, record = claim(instance,approved,'standing')
        return complete(instance, approved, path, record, operate)


def handle(i,q,operate):
    fleet_agent.identity(i)
    if not isinstance(q,dict):raise ValueError('Invalid request')
    if q=={'action':'list'}:
        return {'request':request(i)}
    if q.get('action') in ('grant-status','revoke-grant','enable-grant'):
        with (i/'.fleet-grant.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            return change_grant(i,q)
    with (i/'.fleet-maintenance.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if set(q)!={'action','request','consent'} or q['action'] not in ('approve','reject') or q['consent'] is not True:
            raise ValueError('Explicit local approval required')
        approved=validate(q['request'])
        if request(i)!=approved:
            raise ValueError('Request changed')
        return finish(i, approved, q['action'], operate)


def change_grant(i,q):
    if q=={'action':'grant-status'}:
        record=standing_grant(i)
        return {'operations':record['operations'],'expires':record['expires']} if record else {'operations':[]}
    if q=={'action':'revoke-grant','consent':True}:
        (i/GRANT).unlink(missing_ok=True)
        sync_directory(i)
        return {'operations':[]}
    if set(q)=={'action','operations','consent'} and q['action']=='enable-grant' and q['consent'] is True:
        scope=q['operations']
        identity=enrolled_identity(i)
        if not identity or not valid_scope(scope):
            raise ValueError('Select authorized routine operations on an enrolled appliance')
        now=dt.datetime.now(dt.timezone.utc)
        record={'identity':identity,'operations':sorted(scope),'expires':(now+dt.timedelta(days=30)).isoformat()}
        atomic(i/GRANT,record)
        sync_directory(i)
        return {'operations':record['operations'],'expires':record['expires']}
    raise ValueError('Invalid grant request')


def claim(i,approved,decision):
    body={k:approved[k] for k in ('id','operation','target')}
    path, record=reserve_receipt(i, approved, decision)
    if decision=='reject':
        contact(i,{'action':'reject',**body})
        atomic(path, {**record, 'state':'rejected'})
        sync_directory(path.parent)
    else:
        claimed=contact(i,{'action':'claim',**body})
        if claimed!={'request':approved}:
            raise ValueError('Claim mismatch')
    return path, record


def finish(i, approved, decision, operate):
    path, record = claim(i,approved,decision)
    if decision=='reject':
        return {'state':'rejected'}
    return complete(i,approved,path,record,operate)


def complete(i, approved, path, record, operate):
    result={'state':'failed','summary':'Operation requires local review'}
    try:
        summary=execute(i,approved,operate)
        if record['decision']=='standing':
            summary='Standing approval: '+summary
        result={'state':'succeeded','summary':summary}
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError,http.client.HTTPException):
        pass
    finally:
        atomic(path, {**record, **result})
        sync_directory(path.parent)
    try:
        contact(i,{'action':'finish','id':approved['id'],'result':result})
    except (OSError,ValueError,http.client.HTTPException):
        return {**result,'reported':False}
    return {**result,'reported':True}
