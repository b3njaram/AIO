"""Native Navidrome administration for the private Jobbi Music appliance."""
import http.client
import json
import re

from account_email import valid as valid_email
from active_instance import env


def operate(instance, request):
    from owner_management import call, username, password, account_role
    config = env(instance)
    if 'music' not in config['COMPOSE_PROFILES'].split(',') or config['BIND_IP'] != '127.0.0.1':
        raise ValueError('Private music installation required')
    action = request.get('action')
    fields = {'app','action','admin_password'}
    extras = {'list':set(), 'create':{'username','email','password','consent'},
              'reset-password':{'username','id','password','consent'}, 'remove':{'username','id','consent'}}
    if action=='create' and 'role' in request:fields.add('role');account_role(request)
    if action not in extras or set(request) != fields | extras[action]:
        raise ValueError('Unsupported music account operation')
    admin_password = request['admin_password']
    if not isinstance(admin_password,str) or not 1<=len(admin_password)<=256:
        raise ValueError('Music administrator password required')
    if action != 'list':
        if request['consent'] is not True:raise ValueError('Owner approval required')
        name=username(request['username'])
        if name.casefold()==config['MUSIC_ADMIN'].casefold():raise ValueError('Original owner is protected')
    if action=='create' and not valid_email(request['email']):raise ValueError('Invalid email')
    if 'password' in request:password(request['password'])
    if 'id' in request and (not isinstance(request['id'],str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',request['id'])):
        raise ValueError('Invalid music account identifier')
    port=int(config['NAV_PORT'])
    if not 1024<=port<=65535 or call(instance,['port','navidrome','4533']).strip()!=f'127.0.0.1:{port}':
        raise ValueError('Private music binding changed')
    headers={'Content-Type':'application/json','Accept':'application/json'}
    def exchange(method,path,data=None):
        if (method,path) not in {('POST','/auth/login'),('GET','/api/user'),('POST','/api/user')} and not (
                method in ('GET','PUT','DELETE') and re.fullmatch(r'/api/user/[A-Za-z0-9_-]{1,80}',path)):
            raise ValueError('Invalid native music endpoint')
        connection=http.client.HTTPConnection('127.0.0.1',port,timeout=15)
        try:
            connection.request(method,path,json.dumps(data) if data is not None else None,headers)
            response=connection.getresponse()
            if not 200<=response.status<300:raise ValueError('Navidrome refused the request')
            body=response.read(512*1024+1)
            if len(body)>512*1024:raise ValueError('Music account response too large')
            return json.loads(body) if body else {}
        finally:connection.close()
    auth=exchange('POST','/auth/login',{'username':config['MUSIC_ADMIN'],'password':admin_password})
    if auth.get('isAdmin') is not True or not isinstance(auth.get('token'),str):raise ValueError('Music administrator required')
    headers['X-ND-Authorization']='Bearer '+auth['token']
    if action=='list':
        users=exchange('GET','/api/user')
        return {'users':[{'username':u['userName'],'id':u['id'],'managed':u['isAdmin'] is False} for u in users]}
    if action=='create':
        exchange('POST','/api/user',{'userName':name,'name':name,'email':request['email'],
                                     'password':request['password'],'isAdmin':account_role(request)=='admin'})
    else:
        # Resolve the submitted identifier to an ordinary account from the
        # authenticated local list; never concatenate a request into an endpoint.
        matches=[u for u in exchange('GET','/api/user') if u.get('id')==request['id']
                 and u.get('userName')==name and u.get('isAdmin') is False]
        if len(matches)!=1:raise ValueError('Ordinary local music account required')
        path='/api/user/'+matches[0]['id']
        user=exchange('GET',path)
        if user.get('id')!=request['id'] or user.get('userName')!=name or user.get('isAdmin') is not False:
            raise ValueError('Ordinary local music account required')
        if action=='remove':exchange('DELETE',path)
        else:exchange('PUT',path,{**user,'password':request['password']})
    return {'ok':True}
