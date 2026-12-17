#!/usr/bin/env python3
"""Disposable CI only. Authenticate and verify persisted DNS, monitor and vault data."""
import base64
import http.cookiejar
import json
import os
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
import importlib.util
spec=importlib.util.spec_from_file_location('account_setup',Path(__file__).with_name('setup-accounts.py'))
account_setup=importlib.util.module_from_spec(spec);spec.loader.exec_module(account_setup)


def request(url,data=None,token=None,form=False,opener=None):
    headers={'Accept':'application/json'}
    if token:headers['Authorization']='Bearer '+token
    if data is not None:
        headers['Content-Type']='application/x-www-form-urlencoded' if form else 'application/json'
        data=(urllib.parse.urlencode(data) if form else json.dumps(data)).encode()
    q=urllib.request.Request(url,data=data,headers=headers)
    try:
        response=(opener or urllib.request.build_opener()).open(q,timeout=15)
    except urllib.error.HTTPError as error:
        return error.code,None
    with response:
        body=response.read()
        return response.status,json.loads(body) if body and 'application/json' in response.headers.get('Content-Type','') else None


def wait(fn,label='service'):
    for _ in range(90):
        try:
            if fn():return
        except (OSError,ValueError):pass
        time.sleep(2)
    raise RuntimeError(label+' readiness deadline exceeded')


def vault(instance,env,fixture,recover):
    base='http://127.0.0.1:'+env['VAULT_PORT']
    wait(lambda:request(base+'/alive')[0]==200)
    email='owner@example.invalid'
    def registration(email):
        return {'email':email,'name':'Synthetic owner','masterPasswordHash':fixture['password'],'key':fixture['cipher']}
    verify=base+'/identity/accounts/register/send-verification-email'
    assert request(verify,{'email':'other@example.invalid'})[0]==400
    if not recover:
        account_setup.invite_vault(instance,email)
        code,verification=request(verify,{'email':email})
        assert code==200 and isinstance(verification,str)
        payload={**registration(email),'emailVerificationToken':verification,'kdf':0,'kdfIterations':600000}
        code,_=request(base+'/identity/accounts/register/finish',payload)
        assert code==200,'Registration HTTP '+str(code)
    code,login=request(base+'/identity/connect/token',{'grant_type':'password','client_id':'web','scope':'api offline_access','username':email,'password':fixture['password'],'deviceIdentifier':fixture['device'],'deviceName':'Disposable CI','deviceType':'9'},form=True)
    assert code==200,'Vault login HTTP '+str(code)
    token=login['access_token']
    from owner_management import account
    def vault_users():return account(instance,{'app':'passwords','action':'list'})['users']
    member='fixture-member@example.invalid'
    if not recover:
        account(instance,{'app':'passwords','action':'invite','email':member,'consent':True})
        row=next(u for u in vault_users() if u['email']==member)
        for action, enabled in [('disable',False),('enable',True)]:
            account(instance,{'app':'passwords','action':action,'email':member,'id':row['id'],'consent':True})
            assert next(u['enabled'] for u in vault_users() if u['id']==row['id']) is enabled

    if not recover:
        code,row=request(base+'/api/folders',{'name':fixture['cipher']},token)
        assert code==200
        fixture['folder']=row['id']
    path=base+'/api/folders/'+fixture['folder']
    assert request(path)[0]==401
    code,item=request(path,token=token)
    assert code==200 and item['name']==fixture['cipher']
    print('PASS Vaultwarden owner login, closed signup, private encrypted folder bytes')
    if not recover:
        # The exact pinned server must actually disable admin after invitation.
        # Restore original configuration for the separate recovery fixture.
        from private_origins import atomic_write
        from private_routes import verify_vault_admin_disabled
        envfile=instance/'.env';original=envfile.read_bytes()
        disabled=b'\n'.join(b'VAULT_ADMIN_TOKEN=' if x.startswith(b'VAULT_ADMIN_TOKEN=') else x for x in original.split(b'\n'))
        ctl=['bash',str(Path(__file__).with_name('ctl.sh')),str(instance),'up','-d','--force-recreate','--no-deps','--no-build','--pull','never','vaultwarden']
        try:
            atomic_write(envfile,disabled,0o600);subprocess.run(ctl,check=True)
            verify_vault_admin_disabled({'passwords':{'target':base}})
            status,login=request(base+'/identity/connect/token',{'grant_type':'password','client_id':'web','scope':'api offline_access','username':email,'password':fixture['password'],'deviceIdentifier':fixture['device'],'deviceName':'Disposable CI','deviceType':'9'},form=True)
            assert status==200 and login.get('access_token')
            print('PASS disabled Vaultwarden admin with existing owner access retained')
        finally:
            atomic_write(envfile,original,0o600);subprocess.run(ctl,check=True)
        wait(lambda:request(base+'/alive')[0]==200)



def monitor(instance,env,fixture,recover):
    import socketio
    # Validate the installed package versions and retained embedded browser on
    # both source and exact-image recovery, not merely a rebuilt test image.
    ctl=['bash',str(Path(__file__).with_name('ctl.sh')),str(instance),'exec','-T','uptime-kuma']
    assert int(subprocess.check_output([*ctl,'id','-u'],text=True).strip())>0, 'Uptime Kuma must run as a non-root user'
    versions=[]
    for pkg in ('chromium','chromium-common'):
        version=subprocess.check_output([*ctl,'dpkg-query','-W','-f=${Version}',pkg],text=True).strip()
        subprocess.run([*ctl,'dpkg','--compare-versions',version,'ge','156.0.8078.108-1~deb12u1'],check=True)
        versions.append(version)
    assert len(set(versions))==1, 'Chromium packages must match'
    dom=subprocess.check_output([*ctl,'chromium','--headless','--no-sandbox','--disable-gpu','--disable-dev-shm-usage','--dump-dom','data:text/html,<p>jobbi-browser-fixture</p>'],text=True,timeout=60,stderr=subprocess.DEVNULL)
    assert 'jobbi-browser-fixture' in dom
    subprocess.run([*ctl,'/app/extra/healthcheck'],check=True,timeout=35)
    print('PASS patched Chromium package and embedded browser functionality')
    base='http://127.0.0.1:'+env['MONITOR_PORT']
    if not recover:
        wait(lambda:request(base+'/')[0]==200,'Kuma UI')
        from owner_management import handle
        assert handle(instance,{'action':'configure-service','group':'monitor','consent':True,
                                'username':'pilot','email':'pilot@example.invalid','password':fixture['password']})['state']=='configured'
    client=socketio.Client(reconnection=False)
    def connect():
        try:client.connect(base,transports=['websocket']);return True
        except socketio.exceptions.ConnectionError:return False
    wait(connect)
    try:
        from kuma_ready import setup_required
        assert setup_required(client,socketio) is False
        assert client.call('getMonitorList')['ok'] is False
        assert client.call('login',{'username':'pilot','password':fixture['password']})['ok']
        if not recover:
            row=client.call('add',{'name':'Local dashboard','type':'http','url':'http://dashboard:8080/healthz?pilot=manual','interval':60,'accepted_statuscodes':['200-299'],'notificationIDList':{},'active':False,'conditions':[],'kafkaProducerBrokers':[],'kafkaProducerSaslOptions':{},'rabbitmqNodes':[]})
            assert row['ok'],row.get('msg')
            fixture['monitor']=row['monitorID']
        row=client.call('getMonitor',fixture['monitor'])
        assert row['ok'] and row['monitor']['name']=='Local dashboard'
    finally:client.disconnect()
    import importlib.util
    spec=importlib.util.spec_from_file_location('configure_monitors',Path(__file__).with_name('configure-monitors.py'))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    e,desired=module.targets(instance)
    assert 'dashboard' in desired
    preview=module.configure(e,desired,'pilot',fixture['password'],False)
    assert preview['missing']==[], 'Default monitors were not provisioned or restored'
    assert module.configure(e,desired,'pilot',fixture['password'],True)['created']==[]
    # Read the actual pinned Kuma SQLite schema and real successful heartbeat,
    # not just a synthetic schema fixture or HTTP reachability.
    summary=instance/'data/.dashboard-metrics/monitoring.json'
    script=Path(__file__).with_name('monitor-summary.py')
    def monitoring_ready():
        result=subprocess.run([sys.executable,str(script),str(instance)],capture_output=True,text=True,timeout=20)
        if result.returncode:return False
        data=json.loads(summary.read_text())
        row=data.get('monitors',{}).get('dashboard',{})
        return data.get('state')=='available' and row.get('state')=='up' and row.get('samples',0)>0 and isinstance(row.get('avg_ms'),(int,float))
    wait(monitoring_ready,'actual Kuma SQLite monitor summary')
    code,data=request('http://127.0.0.1:'+env['DASH_PORT']+'/api/health')
    assert code==200 and data['monitoring']['monitors']['dashboard']['samples']>0
    assert 'Local dashboard' not in json.dumps(data['monitoring'])
    assert fixture['password'] not in json.dumps(data['monitoring'])
    print('PASS Uptime Kuma owner login, anonymous denial, saved monitor and actual sanitized heartbeat history')


def dns(instance,env,recover):
    base='http://127.0.0.1:'+env['DNS_WEB_PORT']+'/api'
    def api_ready():
        try:
            status,_=request(base+'/auth')
            if status in (200,401):return True
            print('Pi-hole authentication readiness HTTP',status,flush=True)
        except OSError as exc:
            print('Pi-hole connection readiness',type(exc).__name__,flush=True)
        return False
    wait(api_ready,'Pi-hole API')
    status,auth=request(base+'/auth',{'password':env['DNS_PASSWORD']})
    assert status==200 and auth['session']['valid'],'Pi-hole login HTTP '+str(status)
    name='jobbi-synthetic.example.test'
    if not recover:
        subprocess.run(['bash',str(Path(__file__).with_name('ctl.sh')),str(instance),'exec','-T','pihole','pihole','deny',name],check=True)
    lookup=['dig','+short','+time=2','+tries=1','@127.0.0.1','-p',env['DNS_LISTEN_PORT'],name,'A']
    wait(lambda:subprocess.check_output(lookup,text=True).strip()=='0.0.0.0','Pi-hole blocked DNS response')
    assert subprocess.check_output([*lookup,'+tcp'],text=True).strip()=='0.0.0.0'
    print('PASS Pi-hole authenticated administration and persisted UDP/TCP blocking rule')


def main():
    instance=Path(sys.argv[1]).resolve()
    if os.environ.get('GITHUB_ACTIONS')!='true' or instance.parent!=Path('/tmp/jobbi-infra') or instance.name not in ('source','recovered'):
        raise ValueError('Disposable infrastructure CI only')
    env=dict(line.split('=',1) for line in (instance/'.env').read_text().splitlines() if '=' in line)
    assert env['INSTANCE_DIR']==str(instance) and env['BIND_IP']=='127.0.0.1'
    recover=instance.name=='recovered'
    path=instance.parent/'fixture.json'
    if recover:fixture=json.loads(path.read_text())
    else:
        encoded=lambda n:base64.b64encode(secrets.token_bytes(n)).decode()
        fixture={'password':secrets.token_urlsafe(32),'device':str(uuid.uuid4()),'cipher':'2.'+'|'.join(encoded(n) for n in (16,32,32))}
    from owner_logs import read as read_logs
    sample=read_logs(instance,{'action':'logs','service':'dashboard','minutes':30,'limit':100})
    assert sample['limit']==100 and len(sample['entries'])<=100
    assert all(set(row)=={'at','level','message'} for row in sample['entries'])
    print('PASS actual installed dashboard Docker log retrieval (bounded, private)')
    vault(instance,env,fixture,recover)
    monitor(instance,env,fixture,recover)
    from owner_management import handle
    for group,value in (('passwords','true'),('monitor','json')):
        q={'action':'read-app-preference','group':group,'consent':True}
        if not recover:
            assert handle(instance,{**q,'action':'configure-app-preference','value':value})['state']=='settings-saved'
        assert handle(instance,q)['settings']=={'preference':value}
    if not recover:
        from owner_management import handle
        from production_cutover import snapshot
        before={r['service']:r['id'] for r in snapshot(instance)}
        assert handle(instance,{'action':'retire-service','group':'monitor','consent':True})['state']=='retired'
        retired={r['service']:r for r in snapshot(instance)}
        assert not retired['uptime-kuma']['running']
        assert all(retired[k]['id']==v for k,v in before.items())
        from service_disabled import read as disabled
        assert disabled(instance)=={'monitor'}
        import subprocess
        ctl=['bash',str(Path(__file__).resolve().parent/'ctl.sh'),str(instance)]
        for args in (['start','uptime-kuma'],):
            assert subprocess.run(ctl+args,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode!=0
        subprocess.run(ctl+['up','-d','--no-recreate','--no-build','--pull','never'],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        assert not next(r for r in snapshot(instance) if r['service']=='uptime-kuma')['running']
        assert handle(instance,{'action':'uninstall-service','group':'monitor','consent':True})['state']=='uninstalled'
        removed={r['service']:r for r in snapshot(instance)}
        assert 'uptime-kuma' not in removed and all(removed[k]['id']==v for k,v in before.items() if k!='uptime-kuma')
        assert handle(instance,{'action':'reinstall-service','group':'monitor','consent':True})['state']=='reinstalled'
        recreated={r['service']:r for r in snapshot(instance)}
        assert not recreated['uptime-kuma']['running']
        assert handle(instance,{'action':'restore-service','group':'monitor','consent':True})['state']=='restored'
        after={r['service']:r for r in snapshot(instance)}
        assert not disabled(instance)
        assert after['uptime-kuma']['running'] and all(after[k]['id']==v for k,v in before.items() if k!='uptime-kuma')
        monitor(instance,env,fixture,True)
        print('PASS graphical retirement and restoration preserve authenticated monitor data and container identities')
    dns(instance,env,recover)
    if recover:
        from service_configuration import dns_preferences
        assert dns_preferences(instance)==fixture['dns_preferences']
        print('PASS native DNS preferences retained after exact backup and recovery')
    if not recover:
        # Graphical settings use the exact real pinned Pi-hole API. Confirm
        # both the new credential and an existing block rule survive recreation.
        from owner_management import handle
        from service_configuration import dns_authenticated
        old=env['DNS_PASSWORD'];new=secrets.token_hex(24)
        assert handle(instance,{'action':'configure-dns-password','group':'dns','consent':True,'password':new})['state']=='settings-saved'
        assert dns_authenticated(env,new) and not dns_authenticated(env,old)
        dns(instance,{**env,'DNS_PASSWORD':new},True)
        print('PASS owner DNS credential rotation, revocation and retained DNS block rule')
        q={'action':'read-service-settings','group':'dns','consent':True}
        before=handle(instance,q)['settings']
        privacy=1 if before['privacy']!=1 else 2
        expected={'dnssec':before['dnssec'],'privacy':privacy}
        assert handle(instance,{'action':'configure-dns-preferences','group':'dns','consent':True,**expected})['state']=='settings-saved'
        assert handle(instance,q)['settings']==expected
        dns(instance,{**env,'DNS_PASSWORD':new},True)
        fixture['dns_preferences']=expected
        print('PASS Pi-hole native preferences, local resolver validation and retained DNS block rule')
        with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'w') as out:json.dump(fixture,out)


if __name__=='__main__':main()
