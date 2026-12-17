#!/usr/bin/env python3
"""Disposable full-stack CI only: check closed registration and actual task persistence."""
import json,os,secrets,subprocess,urllib.request,urllib.error,time
from pathlib import Path
import pilot_fixture as fixture
import importlib.util
spec=importlib.util.spec_from_file_location('account_setup',Path(__file__).with_name('setup-accounts.py'))
account_setup=importlib.util.module_from_spec(spec);spec.loader.exec_module(account_setup)
ROOT=Path(__file__).resolve().parents[1]
def main():
    i=fixture.location()
    recover=i.name=='recovered'
    env=dict(x.split('=',1) for x in (i/'.env').read_text().splitlines() if '=' in x)
    assert os.getenv('GITHUB_ACTIONS')=='true' and env['INSTANCE_DIR']==str(i) and env['COMPOSE_PROJECT_NAME']=='jobbi-'+i.name and env['BIND_IP']=='127.0.0.1'
    base='http://127.0.0.1:'+env['TASK_PORT']+'/api/v1'
    user='pilot'+secrets.token_hex(4);pw=secrets.token_urlsafe(24);email=user+'@example.invalid'
    def request(path,method='GET',data=None,token=None):
        h={'Accept':'application/json'}
        if token:h['Authorization']='Bearer '+token
        b=None
        if data is not None:h['Content-Type']='application/json';b=json.dumps(data).encode()
        try:r=urllib.request.urlopen(urllib.request.Request(base+path,data=b,headers=h,method=method),timeout=15)
        except urllib.error.HTTPError as e:return e.code,{}
        with r:return r.status,json.loads(r.read())
    last_status='connection unavailable'
    for n in range(90):
        try:
            code,info=request('/info')
            last_status=str(code)
            if code==200:break
        except (OSError,ValueError):pass
        time.sleep(2)
    else:raise AssertionError('Vikunja API unavailable after 180s; last HTTP status: '+last_status)
    if i.name=='full':
        from owner_management import handle
        q={'action':'read-app-preference','group':'tasks','consent':True}
        assert handle(i,{**q,'action':'configure-app-preference','value':'100'})['state']=='settings-saved'
        assert handle(i,q)['settings']=={'preference':'100'}
    assert info.get('auth',{}).get('local',{}).get('registration_enabled') is False, 'Registration not closed or unknown API schema'
    code,_=request('/register','POST',{'username':user,'password':pw,'email':email})
    assert code in (400,403,404,405),f'Registration unexpectedly returned {code}'
    if recover:
        user,pw,task=fixture.load('tasks')
    else:
        account_setup.create(i,'tasks',user,email,pw)
    code,login=request('/login','POST',{'username':user,'password':pw});assert code==200 and login.get('token')
    token=login['token']
    from owner_management import account
    ordinary = 'taskmember'
    listed = lambda: account(i,{'app':'tasks','action':'list'})['users']
    if not recover:
        first, replacement = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
        account(i,{'app':'tasks','action':'create','username':ordinary,'email':ordinary+'@example.invalid',
                   'password':first,'consent':True})
        row = next(u for u in listed() if u['username']==ordinary)
        assert row['managed']
        req = {'app':'tasks','username':ordinary,'id':row['id'],'consent':True}
        account(i,{**req,'action':'disable'})
        assert request('/login','POST',{'username':ordinary,'password':first})[0] >= 400
        account(i,{**req,'action':'enable'})
        account(i,{**req,'action':'reset-password','password':replacement})
        assert request('/login','POST',{'username':ordinary,'password':replacement})[0] == 200
        assert request('/login','POST',{'username':ordinary,'password':first})[0] >= 400
    else:
        assert any(u['username']==ordinary for u in listed())

    if not recover:
        code,project=request('/projects','PUT',{'title':'Jobbi pilot project'},token);assert code in (200,201) and project.get('id')
        code,task=request('/projects/'+str(project['id'])+'/tasks','PUT',{'title':'Jobbi synthetic task'},token);assert code in (200,201) and task.get('id')
    code,read=request('/tasks/'+str(task['id']),token=token);assert code==200 and read.get('title')=='Jobbi synthetic task'
    code,_=request('/tasks/'+str(task['id']));assert code==401
    print('PASS: closed registration, local user creation, login, project/task creation and unauthorized denial')
    if i.name=='source':fixture.save('tasks',[user,pw,task])
    if i.name!='full':return
    code,music=0,None
    with urllib.request.urlopen('http://127.0.0.1:'+env['MUSIC_PORT']+'/api/android/latest',timeout=10) as r:music=json.load(r)
    assert music.get('available') is False and 'compatible client' in music.get('reason','')
    print('PASS: commercial Android release feed disabled')
if __name__=='__main__':main()
