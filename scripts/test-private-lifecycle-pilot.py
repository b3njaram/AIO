#!/usr/bin/env python3
"""Real Docker lifecycle with a simulated, isolated Serve control plane.

Never contacts Tailscale, changes a real route, or needs customer credentials.
The runtime, origin settings, onboarding, rollback, and data retention are
real; TLS and tailnet ACL qualification are separate physical-appliance gates.
"""
import json
import subprocess
import sys
import urllib.request
from pathlib import Path
from unittest.mock import patch

import service_routes as routes
import service_lifecycle as life
from active_instance import env
from account_progress import read as accounts
from private_origins import prepare
from service_disabled import read as disabled
from service_retained import read as retained

def main(i):
    i=i.resolve()
    e=env(i)
    assert i.name=='private-fixture' and e['COMPOSE_PROFILES']=='monitor'
    a=routes.adapter()
    host='fixture.example.ts.net'
    cfg=life.record(i,'dashboard.json')
    base=a.routes(e,cfg,host,21000)
    cfg={**cfg,'apps':[{**app,'url':base[app['id']]['url']} for app in cfg['apps']]}
    prepare(i,cfg,{})
    life.publish(i,cfg)
    routes.write(i,routes.JOURNAL,{'instance':str(i),'host':host,'routes':base})
    original={n:row['id'] for n,row in life.rows(i).items()}
    active={str(row['port']):row['target'] for row in base.values()}
    prior=dict(active)
    fail=[False]
    real_run=subprocess.run

    def status():
        return {'TCP':{p:{'HTTPS':True} for p in active},
                'Web':{host+':'+p:{'Handlers':{'/':{'Proxy':target}}} for p,target in active.items()}}
    def host_status(*args):
        assert args==('tailscale','status','--json')
        return json.dumps({'BackendState':'Running','Self':{'DNSName':host}})
    def run(cmd,*args,**kwargs):
        if not isinstance(cmd,list) or cmd[0]!='tailscale':
            return real_run(cmd,*args,**kwargs)
        assert cmd[1]=='serve' and len(cmd) in (4,5)
        https=next(x for x in cmd if x.startswith('--https='))
        port=https.split('=',1)[1]
        if cmd[-1]=='off':
            del active[port]
        else:
            assert cmd[2]=='--bg' and cmd[-1].startswith('http://127.0.0.1:')
            assert port not in active
            active[port]=cmd[-1]
            if fail[0]:
                fail[0]=False
                raise subprocess.CalledProcessError(1,cmd)
        return subprocess.CompletedProcess(cmd,0)

    def handle(action,**extra):
        return life.handle(i,{'action':action,'group':'tasks','consent':True,**extra})
    def original_intact():
        assert all(life.rows(i)[n]['id']==cid for n,cid in original.items())
    with patch.object(routes,'adapter',return_value=a),patch.object(a,'output',side_effect=host_status),patch.object(routes,'serve_status',side_effect=status),patch.object(routes.subprocess,'run',side_effect=run):
        assert handle('install-service',dns_password='')['state']=='awaiting-owner'
        assert active==prior and not any(x['id']=='tasks' for x in life.record(i,'dashboard.json')['apps'])
        assert life.pending(i)['phase']=='onboarding'
        original_intact()
        fail[0]=True
        try:
            handle('configure-service',username='fixtureowner',email='owner@example.test',password='Fixture-pass-12345')
        except subprocess.CalledProcessError:
            pass
        else:
            raise AssertionError('Injected Serve failure must roll back')
        assert active==prior and accounts(i)['tasks']=='verified'
        assert 'tasks' in disabled(i) and not life.rows(i)['vikunja']['running']
        original_intact()
        assert handle('resume-service-install',dns_password='')['state']=='installed'
        after=routes.read(i,routes.JOURNAL)['routes']
        assert set(after)==set(base)|{'tasks'}
        assert all(after[k]==v for k,v in base.items())
        assert env(i)['TASK_URL']==after['tasks']['url']+'/'
        assert 'tasks' not in disabled(i)
        before_routes=dict(active)
        assert handle('read-app-preference')['settings']=={'preference':'50'}
        assert handle('configure-app-preference',value='100')['state']=='settings-saved'
        assert handle('read-app-preference')['settings']=={'preference':'100'}
        assert active==before_routes
        assert routes._env_lines((i/routes.ORIGINS/'.env').read_text())['JOBBI_TASK_PAGE_LIMIT']=='100'
        routes.check(i,env(i),life.record(i,'dashboard.json'))
        original_intact()
        assert handle('retire-service')['state']=='retired'
        assert active==prior and 'tasks' in disabled(i)
        assert handle('uninstall-service')['state']=='uninstalled'
        assert 'tasks' in retained(i) and 'vikunja' not in life.rows(i)
        assert handle('reinstall-service')['state']=='reinstalled'
        assert not life.rows(i)['vikunja']['running']
        assert handle('restore-service')['state']=='restored'
        assert active=={str(row['port']):row['target'] for row in after.values()}
        assert accounts(i)['tasks']=='verified' and 'tasks' not in disabled(i)
        original_intact()
        routes.check(i,env(i),life.record(i,'dashboard.json'))
        # Verify the owner is present in the actual retained Vikunja database,
        # not only in Jobbi's account-progress metadata.
        url='http://127.0.0.1:'+env(i)['TASK_PORT']+'/api/v1/login'
        request=urllib.request.Request(url,data=json.dumps({'username':'fixtureowner','password':'Fixture-pass-12345'}).encode(),headers={'Content-Type':'application/json'})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request,timeout=15) as response:
            assert response.status==200 and json.load(response).get('token')
    print('PASS real Docker private lifecycle, staged onboarding, failed route rollback and retained reinstall; simulated Serve only')

if __name__=='__main__':
    main(Path(sys.argv[1]))
