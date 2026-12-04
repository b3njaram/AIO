"""Paired owner setup for customer-authorized Prowlarr indexers."""
import hashlib,json,re,urllib.request,urllib.error
from pathlib import Path

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def client(i,env):
    if env.get('BIND_IP')!='127.0.0.1' or 'movies' not in env['COMPOSE_PROFILES'].split(','):
        raise ValueError('Require isolated movie service')
    port=int(env['PROWLARR_PORT']);key=env['PROWLARR_API_KEY']
    if not 1024<=port<=65535 or not re.fullmatch('[A-Za-z0-9]{24,128}',key):
        raise ValueError('Local API connection not ready')
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    def call(path,data=None):
        if path not in ('/api/v1/indexer/schema','/api/v1/indexer','/api/v1/indexer/test','/api/v1/appprofile'):
            raise ValueError('Unsupported API operation')
        if path=='/api/v1/appprofile' and data is not None:
            raise ValueError('Application profiles are read-only')
        req=urllib.request.Request('http://127.0.0.1:'+str(port)+path,
            data=None if data is None else json.dumps(data).encode(),
            headers={'X-Api-Key':key,'Accept':'application/json','Content-Type':'application/json'})
        try:
            with opener.open(req,timeout=45) as res:
                raw=res.read(8*1024*1024+1)
                if len(raw)>8*1024*1024:raise ValueError('Response too large')
                return json.loads(raw) if raw.strip() else None
        except urllib.error.HTTPError as exc:
            raise ValueError('Prowlarr HTTP '+str(exc.code)) from None
        except TimeoutError:
            raise ValueError('Provider request timed out') from None
        except (OSError,ValueError):
            raise ValueError('Local Prowlarr operation failed') from None
    return call

def identity(row):
    return hashlib.sha256(json.dumps([row.get(k,'') for k in ('implementation','definitionName','name')],ensure_ascii=True).encode()).hexdigest()[:32]

def catalog(call):
    rows=call('/api/v1/indexer/schema')
    if not isinstance(rows,list) or len(rows)>3000:raise ValueError('Invalid schema catalog')
    result={}
    for row in rows:
        if not isinstance(row,dict) or not isinstance(row.get('name'),str) or not isinstance(row.get('implementation'),str):continue
        k=identity(row)
        if k in result:raise ValueError('Ambiguous indexer schema')
        result[k]=row
    return result

def editable(row):
    fields={}
    for f in row.get('fields',[]):
        name=f.get('name','');kind=f.get('type','')
        if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,100}',name):continue
        if f.get('hidden') or kind not in ('textbox','password','number','checkbox','select','url','tag'):continue
        if kind=='tag':continue
        item={'name':name,'label':str(f.get('label') or name)[:160],'type':kind,
              'required':f['required'] if type(f.get('required')) is bool else None,
              'has_default':f.get('value') is not None and f.get('value')!='',
              'help':str(f.get('helpText') or '')[:400]}
        # Never return raw default values, password fields, or credential contents.
        if kind=='select':
            choices=[{'value':o['value'],'label':str(o.get('name',''))[:160]}
                     for o in f.get('selectOptions') or [] if isinstance(o,dict) and type(o.get('value')) in (str,int)]
            if not choices:continue
            item['choices']=choices[:100]
        fields[name]=item
    return fields

def privacy(row):
    value=str(row.get('privacy','')).lower()
    return value if value in ('public','private','semiPrivate'.lower()) else 'unknown'

def app_profile(call,row):
    # Prowlarr schema templates can carry appProfileId=0. Resolve against
    # the live instance, never assume the default profile has ID 1.
    profiles=call('/api/v1/appprofile')
    if not isinstance(profiles,list):
        raise ValueError('Invalid Prowlarr application profiles')
    valid={p['id']:p for p in profiles if isinstance(p,dict) and type(p.get('id')) is int and p['id']>0}
    if not valid:
        raise ValueError('No Prowlarr application profile; configure one in Prowlarr')
    current=row.get('appProfileId')
    if type(current) is int and current in valid:
        return current
    standard=[k for k,p in valid.items() if str(p.get('name','')).casefold()=='standard']
    if standard:
        return min(standard)
    if len(valid)==1:
        return next(iter(valid))
    raise ValueError('No unambiguous Prowlarr application profile; configure a Standard profile')

def handle(call,request):
    action=request.get('action')
    if action=='test-installed' and set(request)=={'action','indexer_id'} and type(request['indexer_id']) is int:
        row=next((x for x in call('/api/v1/indexer') if x.get('id')==request['indexer_id']),None)
        if row is None:raise ValueError('Installed indexer not found')
        try:call('/api/v1/indexer/test',row)
        except ValueError:return {'tested':False,'name':str(row.get('name',''))[:160]}
        return {'tested':True,'name':str(row.get('name',''))[:160]}
    if action=='list' and set(request)=={'action'}:
        rows=catalog(call)
        existing=call('/api/v1/indexer')
        return {'templates':sorted([{'id':k,'name':v['name'][:160],'protocol':str(v.get('protocol',''))[:24],'privacy':privacy(v)} for k,v in rows.items()],key=lambda x:x['name'].casefold()),
                'installed':[{'id':v.get('id'),'name':str(v.get('name',''))[:160],'enabled':v.get('enable') is True} for v in existing]}
    if action not in ('fields','add') or set(request)!=({'action','id'} if action=='fields' else {'action','id','name','values','consent'}):
        raise ValueError('Invalid indexer operation')
    row=catalog(call).get(request['id'])
    if row is None:raise ValueError('Unknown current indexer schema')
    fields=editable(row)
    if action=='fields':return {'fields':list(fields.values())}
    name=request['name'];values=request['values']
    if request['consent'] is not True or not isinstance(name,str) or not 1<=len(name.strip())<=100 or not isinstance(values,dict) or set(values)-set(fields):
        raise ValueError('Explicit authorized indexer configuration required')
    name=name.strip()
    if any(str(x.get('name','')).casefold()==name.casefold() for x in call('/api/v1/indexer')):
        raise ValueError('Indexer name already exists; no duplicate created')
    for key,field in fields.items():
        if field['required'] is True and not field['has_default'] and (key not in values or values[key]==''):
            raise ValueError('A required provider field is missing')
    for key,v in values.items():
        field=fields[key];kind=field['type']
        if kind=='checkbox':
            valid=type(v) is bool
        elif kind=='number':
            valid=type(v) is int and abs(v)<=2147483647
        elif kind=='select':
            valid=any(type(v) is type(o['value']) and v==o['value'] for o in field['choices'])
        else:
            valid=isinstance(v,str) and len(v)<=1024 and not any(ord(c)<32 for c in v)
        if not valid:raise ValueError('Invalid indexer field')
    # Only an exact current vendor schema can be submitted; no caller-supplied
    # endpoints, API keys, implementation classes or arbitrary fields.
    payload={**row,'name':name,'enable':True,'appProfileId':app_profile(call,row)}
    payload.pop('id',None)
    payload['fields']=[{**f,**({'value':values[f['name']]} if f.get('name') in values else {})} for f in row.get('fields',[])]
    try:call('/api/v1/indexer/test',payload)
    except ValueError as exc:
        reason=str(exc)
        if not re.fullmatch(r'Prowlarr HTTP [0-9]{3}|Provider request timed out|Local Prowlarr operation failed',reason):reason='Provider rejected the test or did not respond'
        return {'created':False,'tested':False,'state':'test_failed','reason':reason}
    try:created=call('/api/v1/indexer',payload)
    except ValueError:return {'created':False,'tested':True,'state':'creation_unconfirmed'}
    if not isinstance(created,dict) or not isinstance(created.get('id'),int):
        raise ValueError('Creation not confirmed; refresh installed indexers before retry')
    confirmed=next((x for x in call('/api/v1/indexer') if x.get('id')==created['id'] and x.get('name')==name),None)
    return {'created':confirmed is not None,'tested':True,'name':name,'state':'added' if confirmed is not None else 'creation_unconfirmed'}
