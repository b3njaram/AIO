"""Owner-approved, exact Fleet maintenance requests. No arbitrary code or shell."""
import datetime as dt,fcntl,http.client,json,os,re,stat,subprocess
from pathlib import Path
import fleet_agent
from maintenance_alerts import atomic,private_read
from owner_management import RESTARTABLE
OPERATIONS={'diagnostics','restart','check-updates','vendor-update','backup','host-status'}
GROUPS={'all','music','movies','photos','files','passwords','tasks','dns','monitor'}
def validate(q):
    if not isinstance(q,dict) or set(q)!={'id','operation','target','expires'} or not isinstance(q['id'],str) or not re.fullmatch('[a-f0-9]{32}',q['id']):raise ValueError('Invalid maintenance request')
    op,target=q['operation'],q['target']
    if not isinstance(op,str) or not isinstance(target,str) or op not in OPERATIONS:raise ValueError('Unsupported request')
    if op=='restart' and target not in RESTARTABLE or op=='vendor-update' and target not in GROUPS or op not in ('restart','vendor-update') and target!='':raise ValueError('Invalid target')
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
    if op=='restart':
        d=operate(i,{'action':'management','request':{'action':'restart','service':target,'consent':True}})
        if not d['running'] or d['health']=='unhealthy':raise ValueError('Service did not recover')
        return 'Service running; health: '+('healthy' if d['health']=='healthy' else 'not verified')
    if op=='check-updates':
        d=operate(i,{'action':'updates','request':{'action':'check'}})
        state=d.get('state')
        return 'Package update: '+(state if state in ('current','available','incompatible','services_unhealthy','no_release') else 'review')
    if op=='vendor-update':
        d=operate(i,{'action':'updates','request':{'action':'upstream','group':None if target=='all' else target,'consent':True}})
        state=d.get('state')
        if state not in ('current','complete','completed','installed','succeeded','active','success','promoted','applied'):raise ValueError('Update outcome requires review')
        return 'Vendor update: '+state
    if op=='backup':
        d=operate(i,{'action':'recovery','request':{'operation':'backup','consent':True}})
        return 'Backup operation returned; review local verification'
    if op=='host-status':
        d=operate(i,{'action':'host_update_status'})
        return 'Host update state: '+(d.get('phase') if d.get('phase') in ('idle','staged','switching','installed','rolling_back','rolled_back','not_installed') else 'review')
    raise ValueError('Unsupported operation')
def journal(i):
    # Keep the original bounded journal for the first pilot; it fails closed
    # before exceeding the private reader's 16 KiB limit.
    p=i/'.fleet-maintenance.json'
    try:
        data=private_read(p,os.getuid())
        if not isinstance(data,dict) or len(data)>100 or any(not re.fullmatch('[a-f0-9]{32}',k) for k in data):raise ValueError('Invalid maintenance history')
        return data
    except FileNotFoundError:return {}
def handle(i,q,operate):
    fleet_agent.identity(i)
    if q=={'action':'list'}:
        return {'request':request(i)}
    if not isinstance(q,dict) or set(q)!={'action','request','consent'} or q['action'] not in ('approve','reject') or q['consent'] is not True:raise ValueError('Explicit local approval required')
    approved=validate(q['request'])
    with (i/'.fleet-maintenance.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if request(i)!=approved:raise ValueError('Request changed')
        body={k:approved[k] for k in ('id','operation','target')}
        if q['action']=='reject':
            contact(i,{'action':'reject',**body});return {'state':'rejected'}
        history=journal(i)
        ident=approved['id']
        if ident in history or len(history)>=100:raise ValueError('Request already handled or local history full')
        # Consume before claim; response loss never causes an automatic retry.
        history[ident]={'state':'claiming'};atomic(i/'.fleet-maintenance.json',history)
        claimed=contact(i,{'action':'claim',**body})
        if claimed!={'request':approved}:raise ValueError('Claim mismatch')
        result={'state':'failed','summary':'Operation requires local review'}
        try:
            summary=execute(i,approved,operate)
            result={'state':'succeeded','summary':summary}
        except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError,http.client.HTTPException):pass
        finally:
            history[ident]=result;atomic(i/'.fleet-maintenance.json',history)
        try:contact(i,{'action':'finish','id':ident,'result':result})
        except (OSError,ValueError,http.client.HTTPException):return {**result,'reported':False}
        return {**result,'reported':True}
