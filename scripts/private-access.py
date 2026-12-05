#!/usr/bin/env python3
"""Plan private customer Tailscale HTTPS. Does not change tailnet or execute Serve."""
import argparse,fcntl,ipaddress,json,re,shlex,subprocess,sys
from pathlib import Path
from private_origins import prepare,rollback
from private_routes import manage,verify_vault_admin_disabled
import pilot_tailnet
import invidious_origin
import nextcloud_origin
ROOT=Path(__file__).resolve().parents[1]
APP_PORTS={'dashboard':'DASH_PORT','music':'MUSIC_PORT','navidrome':'NAV_PORT','movies':'MOVIE_PORT','photos':'PHOTO_PORT','files':'CLOUD_PORT','passwords':'VAULT_PORT','tasks':'TASK_PORT','monitor':'MONITOR_PORT','dns':'DNS_WEB_PORT'}
def output(*args):
    return subprocess.check_output(args,text=True,stderr=subprocess.DEVNULL,timeout=15)
def hostname(raw):
    host=str(raw).rstrip('.').lower()
    if len(host)>253 or not re.fullmatch(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.){2,}[a-z]{2,}',host) or not host.endswith('.ts.net'):
        raise ValueError('A customer-owned MagicDNS .ts.net name is required')
    return host
def routes(env,config,host,base,invidious=False,soulseek=False,owner=False):
    host=hostname(host)
    if not 1024<=base<=(65522 if 'movies' in {a['id'] for a in config['apps']} else 65523 if owner else 65524 if soulseek else 65525):raise ValueError('Use a dedicated HTTPS base port between 1024 and 65525')
    if env.get('BIND_IP')!='127.0.0.1':raise ValueError('Use loopback-only application bindings')
    selected={'dashboard'}|{a['id'] for a in config['apps']}
    if 'dns' in selected:
        if 'dns' not in env.get('COMPOSE_PROFILES','').split(',') or not 1024<=int(env.get('DNS_LISTEN_PORT','0'))<=65535:raise ValueError('Native isolated DNS profile required; only admin HTTP is routed')
    if 'invidious' in selected and not invidious:raise ValueError('Require approved Invidious overlay')
    if invidious and 'music' not in selected:raise ValueError('Invidious requires installed music')
    if 'soulseek' in selected and not soulseek:raise ValueError('Require approved Soulseek UI binding')
    if soulseek and 'music' not in selected:raise ValueError('Soulseek requires installed music')
    result={}
    for offset,(app,key) in enumerate(APP_PORTS.items()):
        if app not in selected:continue
        port=int(env[key])
        if not 1024<=port<=65535:raise ValueError('Invalid backend port')
        https=base+offset
        result[app]={'port':https,'target':'http://127.0.0.1:'+str(port),'url':'https://'+host+':'+str(https)}
    if invidious:result['invidious']={'port':base+10,'target':'http://127.0.0.1:18091','url':'https://'+host+':'+str(base+10)}
    if soulseek:result['soulseek']={'port':base+11,'target':'http://127.0.0.1:18092','url':'https://'+host+':'+str(base+11)}
    if owner:result['owner']={'port':base+12,'target':'http://127.0.0.1:18093','url':'https://'+host+':'+str(base+12)}
    if 'movies' in selected:
        port=int(env['PROWLARR_PORT'])
        if not 1024<=port<=65535:raise ValueError('Invalid Prowlarr port')
        result['prowlarr']={'port':base+13,'target':'http://127.0.0.1:'+str(port),'url':'https://'+host+':'+str(base+13)}
    if len({x['target'] for x in result.values()})!=len(result):raise ValueError('Duplicate backend ports')
    reserved={int(y['target'].rsplit(':',1)[1]) for y in result.values()}
    if 'dns' in selected:reserved.add(int(env['DNS_LISTEN_PORT']))
    if any(x['port'] in reserved for x in result.values()):raise ValueError('HTTPS and backend port ranges must be disjoint')
    return result
def existing_conflicts(status,ports):
    if status is None:status={}
    if not isinstance(status,dict):raise ValueError('Unrecognized Serve status')
    allowed={'TCP','Web','AllowFunnel','Foreground','Services','ETag'}
    if set(status)-allowed:raise ValueError('Unrecognized Serve status fields; inspect manually')
    # Only allow a dedicated host with no existing Serve/Funnel rules.
    if any(status.get(k) for k in ('TCP','Web','AllowFunnel','Foreground','Services')):
        raise ValueError('Existing Serve/Funnel configuration found; use a dedicated customer host or review manually. No reset is performed.')
def verify_config(status,planned,host):
    if not isinstance(status,dict):raise ValueError('Unrecognized Serve status')
    if set(status)-{'TCP','Web','AllowFunnel','Foreground','Services','ETag'}:
        raise ValueError('Unrecognized Serve status fields')
    if status.get('Foreground') or status.get('Services'):
        raise ValueError('Unexpected additional Serve configuration')
    if any(status.get('AllowFunnel',{}).values()):raise ValueError('Public Funnel is enabled; stop and review')
    expected_tcp={str(r['port']):{'HTTPS':True} for r in planned.values()}
    expected_web={host+':'+str(r['port']):{'Handlers':{'/':{'Proxy':r['target']}}} for r in planned.values()}
    if status.get('TCP')!=expected_tcp or status.get('Web')!=expected_web:
        raise ValueError('Actual Serve listeners or handlers differ from the private access plan')
    return True
def commands(planned):
    return {'enable':[shlex.join(['sudo','tailscale','serve','--bg','--https='+str(r['port']),r['target']]) for r in planned.values()],
      'disable':[shlex.join(['sudo','tailscale','serve','--https='+str(r['port']),'off']) for r in planned.values()]}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('instance',type=Path);p.add_argument('--https-base',type=int,default=19443);p.add_argument('--verify',action='store_true',help='Read-only verify actual Serve config after enabling')
    p.add_argument('--paired-setup',action='store_true',help='Fresh paired pilot only; explicit host-bound approval and verified accounts')
    mode=p.add_mutually_exclusive_group()
    mode.add_argument('--prepare-origins',action='store_true',help='Save previous settings and write proposed origins on this customer host')
    mode.add_argument('--rollback-origins',action='store_true',help='Restore saved settings after disabling all Serve routes')
    mode.add_argument('--enable-routes',action='store_true',help='Apply Serve on the dedicated host after customer ACL, account and origin checks')
    mode.add_argument('--rollback-routes',action='store_true',help='Remove exactly matching journaled private routes')
    a=p.parse_args()
    if a.verify and (a.prepare_origins or a.rollback_origins or a.enable_routes or a.rollback_routes):p.error('Choose one operation')
    i=a.instance.resolve();env=dict(x.split('=',1) for x in (i/'.env').read_text().splitlines() if '=' in x)
    if env.get('INSTANCE_DIR')!=str(i) or not re.fullmatch(r'jobbi-[a-z0-9-]+',env.get('COMPOSE_PROJECT_NAME','')):p.error('Invalid customer instance')
    lock=None
    if a.prepare_origins or a.rollback_origins or a.enable_routes or a.rollback_routes:
        lock=(i/'.private-origins.lock').open('a')
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    if a.rollback_origins:
        existing_conflicts(json.loads(output('tailscale','serve','status','--json')),set())
        nextcloud_origin.rollback(i)
        rollback(i)
        print('Previous files restored. Recreate the dashboard and affected services on this instance.')
        return
    config=json.loads((i/'dashboard.json').read_text())
    state=json.loads(output('tailscale','status','--json'))
    if state.get('BackendState')!='Running':p.error('Customer must enroll this device in their own tailnet first')
    host=hostname(state['Self']['DNSName'])
    if a.rollback_routes:
        manage(i,{},host,True,verify_config,existing_conflicts)
        print('Removed journaled private routes. Origin rollback is now available.')
        return
    from pilot_options import read as read_options
    options=read_options(i)
    iv=options.get('invidious')=='ready' and a.paired_setup
    if iv:invidious_origin.overlay(i)
    from pilot_media import soulseek_ui_available
    sl=options.get('soulseek')=='ready' and a.paired_setup and soulseek_ui_available(i)
    from owner_console import enabled
    plan=routes(env,config,host,a.https_base,iv,sl,a.paired_setup and enabled(i))
    # Manual onboarding confirmations must exist before even generating exposure instructions.
    selected={x['id'] for x in config['apps']}-{'remote','passwords','invidious','soulseek'}
    onboard=i/'onboarding.json'
    done=json.loads(onboard.read_text()) if onboard.is_file() else {}
    if a.paired_setup:
        from pilot_options import read as read_options
        pilot_tailnet.check_approval(i,env,config,host,read_options(i))
    elif not selected<=set(done):p.error('Complete local setup and mark all selected applications except remote and Vaultwarden (which needs HTTPS) first')
    status=json.loads(output('tailscale','serve','status','--json'))
    if a.verify:
        verify_config(status,plan,host)
        if iv:
            from private_routes import verify_backends
            verify_backends(i,plan)
        if a.paired_setup:verify_vault_admin_disabled(plan)
        if 'files' in plan:nextcloud_origin.verify(i,plan['files']['url'])
        print(json.dumps({'verified_serve_config':True,'urls':{k:v['url'] for k,v in plan.items()},'note':'Configuration check only. Verify TLS and app login from customer device, ACL denial from unauthorized account, and no public access.'},indent=2));return
    existing_conflicts(status,{x['port'] for x in plan.values()})
    c=commands(plan)
    # Output configuration proposals, never copy customer secrets or rewrite instance files.
    cfg={**config,'apps':[{**app,**({'url':plan[app['id']]['url']+('/admin/' if app['id']=='dns' else '')} if app['id'] in plan else {})} for app in config['apps']]}
    if iv and not any(app['id']=='invidious' for app in cfg['apps']):
        cfg['apps'].append({'id':'invidious','name':'Invidious','en':'Private video service','es':'Servicio privado de video','port':18091,'probe':'http://invidious:3000/','url':plan['invidious']['url']})
    if sl and not any(app['id']=='soulseek' for app in cfg['apps']):
        cfg['apps'].append({'id':'soulseek','name':'Soulseek','en':'Messages, transfers and shared files','es':'Mensajes, transferencias y archivos compartidos','url':plan['soulseek']['url']})
    if 'owner' in plan:cfg['owner_url']=plan['owner']['url']+'/'
    if 'prowlarr' in plan:cfg['prowlarr_url']=plan['prowlarr']['url']+'/'
    media=invidious_origin.desired(i,plan['invidious']['url']) if iv else None
    changes={}
    if 'movies' in plan:changes['MOVIE_HTTPS']='true'
    if 'music' in plan:changes['MUSIC_HTTPS']='true'
    if 'passwords' in plan:
        changes['VAULT_DOMAIN']=plan['passwords']['url']
        if a.paired_setup:changes['VAULT_ADMIN_TOKEN']=''
    if 'tasks' in plan:changes.update(TASK_URL=plan['tasks']['url']+'/',TASK_REGISTRATION='false')
    if a.enable_routes:
        if any(env.get(k)!=v for k,v in changes.items()) or cfg!=config or (iv and json.loads((i/'deployment/pilot-media.json').read_text())!=json.loads(media)):
            p.error('Prepare app origins before enabling routes')
        if 'files' in plan:nextcloud_origin.verify(i,plan['files']['url'])
        if a.paired_setup:verify_vault_admin_disabled(plan)
        manage(i,plan,host,False,verify_config,existing_conflicts)
        print('Private Serve configuration verified. Test TLS and ACLs from independent devices.')
        return
    if a.prepare_origins:
        prepare(i,cfg,changes,media=media)
        if 'files' in plan:nextcloud_origin.prepare(i,plan['files']['url'])
        print('Saved previous configuration and prepared private origins. Recreate dashboard and affected services before enabling Serve.')
    print(json.dumps({'host':host,'routes':plan,'proposed_origin_keys':sorted(changes),'dashboard_origins':{k:v['url'] for k,v in plan.items()},'enable_commands':c['enable'],'disable_commands':c['disable'],'note':'Preview only. Confirm Vaultwarden signups are closed and the intended owner invitation before serving; finish its acceptance after HTTPS. Configure app origins and verify ACLs before enabling routes. Never enable Funnel. Do not run on owner infrastructure.'},indent=2))
if __name__=='__main__':
    try:main()
    except (OSError,ValueError,KeyError,TypeError,subprocess.CalledProcessError,subprocess.TimeoutExpired) as e:sys.exit('Private access plan stopped: '+type(e).__name__+'; inspect local configuration without copying credentials.')
