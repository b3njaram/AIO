"""Loopback-only native Vaultwarden account administration. No vault keys."""
import hashlib
import http.client
import json
import re
import threading
import time
from urllib.parse import urlencode
from http.cookies import SimpleCookie

from account_email import valid as valid_email
from active_instance import env

# The owner console manages one active instance. Cache at most one native
# session in process memory to respect Vaultwarden's admin login rate limit.
_session = None
_guard = threading.Lock()


def operate(instance, request):
    from owner_management import call
    settings = env(instance)
    token = settings.get('VAULT_ADMIN_TOKEN')
    if ('passwords' not in settings['COMPOSE_PROFILES'].split(',') or settings['BIND_IP'] != '127.0.0.1'
            or not token or token.startswith('$argon2')):
        raise ValueError('Native vault admin unavailable on this installation')
    action = request.get('action')
    fields = {'app','action'}
    if action != 'list':fields |= {'email','consent'}
    if action in ('enable','disable'):fields.add('id')
    if action not in ('list','invite','enable','disable') or set(request) != fields:
        raise ValueError('Unsupported vault account operation')
    if action != 'list':
        email = request['email']
        if request['consent'] is not True or not valid_email(email):
            raise ValueError('Confirm the vault email address')
    if action in ('enable','disable') and (not isinstance(request['id'],str) or not re.fullmatch(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}',request['id'])):
        raise ValueError('Invalid vault identity')
    port = int(settings['VAULT_PORT'])
    if not 1024 <= port <= 65535 or call(instance,['port','vaultwarden','80']).strip() != f'127.0.0.1:{port}':
        raise ValueError('Private vault binding changed')
    headers = {'Origin':f'http://127.0.0.1:{port}'}
    def exchange(method, path, body=None):
        identity=r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}'
        if (method,path) not in {('POST','/admin/'),('GET','/admin/users'),('POST','/admin/invite')} and not (
                (method=='GET' and re.fullmatch(r'/admin/users/'+identity,path)) or
                (method=='POST' and re.fullmatch(r'/admin/users/'+identity+r'/(enable|disable)',path))):
            raise ValueError('Invalid native vault endpoint')
        conn = http.client.HTTPConnection('127.0.0.1',port,timeout=15)
        try:
            conn.request(method,path,body,headers)
            response=conn.getresponse()
            if not 200<=response.status<300:
                if response.status in (401,403) and path!='/admin/':
                    global _session
                    with _guard:
                        if _session and _session[2]==headers.get('Cookie'):_session=None
                raise ValueError('Vault administration refused')
            if path=='/admin/':
                # The native settings HTML contains sensitive configuration.
                # Never read, return or log it. Require the native session cookie.
                cookies=SimpleCookie()
                for cookie in response.headers.get_all('Set-Cookie',[]):cookies.load(cookie)
                if 'VW_ADMIN' not in cookies:raise ValueError('Vault admin login refused')
                headers['Cookie']='VW_ADMIN='+cookies['VW_ADMIN'].value
                return
            raw=response.read(1024*1024+1)
            if len(raw)>1024*1024:raise ValueError('Vault account response too large')
            return json.loads(raw) if raw else None
        finally:conn.close()
    global _session
    identity = (str(instance),port,hashlib.sha256(token.encode()).digest())
    with _guard:
        if _session and _session[0]==identity and time.monotonic()<_session[1]:
            headers['Cookie']=_session[2]
        else:
            headers['Content-Type']='application/x-www-form-urlencoded'
            exchange('POST','/admin/',urlencode({'token':token}))
            _session=(identity,time.monotonic()+240,headers['Cookie'])
    headers['Content-Type']='application/json'
    if action=='list':
        return {'users':[{'id':u['id'],'email':u['email'],'enabled':u['userEnabled']} for u in exchange('GET','/admin/users')]}
    if action=='invite':exchange('POST','/admin/invite',json.dumps({'email':email}))
    else:
        matches=[u for u in exchange('GET','/admin/users') if u.get('id')==request['id'] and u.get('email')==email]
        if len(matches)!=1:raise ValueError('Vault identity changed')
        path='/admin/users/'+matches[0]['id']
        user=exchange('GET',path)
        if user['id'] != request['id'] or user['email'] != email:raise ValueError('Vault identity changed')
        exchange('POST',path+('/enable' if action=='enable' else '/disable'),'{}')
    return {'ok':True}
