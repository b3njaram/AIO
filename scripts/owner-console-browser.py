"""Browser fixture for direct update navigation, consent and feed independence."""
import json,os
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parent
token='a'*43
session_token='b'*43
authenticated=False
changed=False
automatic=False
login_count=0
calls=[]
photo_installed=False
soulseek_installed=False
provider_recovered=False
provider_pending_fixture=False
validation_review=False
route_pending=False
config_pending=False
maintenance_fixture={'id':'d'*32,'operation':'restart','target':'backend','expires':'fixture expiry'}
ssh_setup_fixture={'schema':1,'agent':'a'*32,'relay_client_key':'fixture-client-public','appliance_host_key':'fixture-host-public'}
ssh_ready=True
ssh_standing=None
host={'phase':'idle','sequence':0,'installed':'c'*40,'trust_configured':True,'package_available':True}
group={'id':'photos','name':'Immich','installed':'old','state':'no_release','vendor_services':['immich-server','immich-machine-learning'],'vendor_state':'available','vendor_images':{},'upstream_installed':'v3.4.2','upstream_latest':'v3.4.3','upstream_newer':True}
center_fixture={'enabled':True,'auto_install':False,'last_attempt':0,'last_success':0,'status':'not_checked','groups':[group],'sources':[],'plan':{'state':'no_release','installed':'fixture','services':[]}}
update_fixture={'state':'idle','running':False,'pending':False}
def route(r):
    global automatic,ssh_ready,ssh_standing,photo_installed,soulseek_installed,validation_review,route_pending,config_pending,authenticated,changed,login_count
    path=r.request.url.split('jobbi-fixture.test',1)[1]
    assets={'/account':('owner-console.html','text/html'),'/storage':('owner-console.html','text/html'),'/storage.js':('storage-ui.js','application/javascript'),'/storage.css':('storage-ui.css','text/css'),'/':('owner-console.html','text/html'),'/updates':('owner-console.html','text/html'),'/management':('owner-console.html','text/html'),'/owner.js':('owner-console.js','application/javascript'),'/owner.css':('setup-web.css','text/css')}
    if path in assets:
        name,mime=assets[path];r.fulfill(status=200,content_type=mime,body=(ROOT/name).read_text());return
    if path=='/api/auth':
        data=r.request.post_data_json
        action=data['action']
        if action=='login':
            assert data==({'action':'login','username':'benjamin','password':'fixture-password-123'} if changed else {'action':'login','username':'owner','password':token})
            authenticated=True;login_count+=1
            payload={'token':session_token,'username':'benjamin' if changed else 'owner','setup_required':not changed}
        elif action=='session' and authenticated:
            assert r.request.headers['authorization']=='Bearer '+session_token
            payload={'username':'benjamin' if changed else 'owner','setup_required':not changed}
        elif action=='change' and authenticated:
            assert data=={'action':'change','username':'benjamin','password':'fixture-password-123'}
            changed=True;payload={'token':session_token,'username':'benjamin','setup_required':False}
        elif action=='logout':
            authenticated=False;payload={'signed_out':True}
        else:r.fulfill(status=401,content_type='application/json',body='{"error":"Sign in required"}');return
        r.fulfill(status=200,content_type='application/json',body=json.dumps(payload));return
    if path!='/api/action':r.fulfill(status=404);return
    assert authenticated and changed and r.request.headers['authorization']=='Bearer '+session_token
    data=r.request.post_data_json;calls.append(data)
    action=data['action'];q=data.get('request',{})
    if action=='status':payload={'tmdb':True,'soulseek':True,'prowlarr':True,'fleet_agent':'disabled'}
    elif action=='recovery':payload={'configured':True,'mounts':[],'backups':[],'production':'fixture','candidates':[]}
    elif action=='updates':
        if q['action']=='check':r.fulfill(status=503);return
        if q['action']=='groups':payload={'groups':[group]}
        elif q['action']=='status':payload=update_fixture
        elif q['action'] in ('center','check-all'):payload=center_fixture
        elif q['action']=='schedule':
            center_fixture['enabled']=q['enabled'];payload=center_fixture
        elif q['action']=='auto-install':
            center_fixture['auto_install']=q['enabled'];payload=center_fixture
        elif q['action'] in ('update-all','update-group'):
            assert q==({'action':'update-all','consent':True} if q['action']=='update-all' else {'action':'update-group','group':'photos','consent':True})
            update_fixture.update(state='complete',services={'immich-server':'complete','immich-machine-learning':'complete'});group.update(vendor_state='current',upstream_installed='v3.4.3',upstream_newer=False,last_updated=1798675200);payload=update_fixture
        elif q['action']=='upstream':payload={'state':'complete'}
        else:raise AssertionError(q)
    elif action=='fleet':payload={'state':'enabled'}
    elif action=='fleet_maintenance':
        if q=={'action':'list'}:payload={'request':maintenance_fixture}
        elif q['action'] in ('grant-status','revoke-grant'):payload={'operations':[]}
        elif q=={'action':'enable-grant','operations':['diagnostics'],'consent':True}:
            payload={'operations':['diagnostics'],'expires':'2030-01-01T00:00:00Z'}
        else:
            assert q=={'action':'approve','request':maintenance_fixture,'consent':True}
            payload={'state':'succeeded','reported':True}
    elif action=='management':
        if q['action']=='capabilities':payload={'account_apps':['files','movies'],'task_accounts':True,'vault_accounts':True,'music_accounts':True,'photo_accounts':True,'restartable':['backend']}
        elif q['action']=='service-catalog':payload={'blocked':None,'pending':None,'provider_pending':'soulseek' if provider_pending_fixture else None,'route_pending':route_pending,'config_pending':config_pending,'services':[{'id':'photos','installed':photo_installed,'listed':photo_installed,'disabled':False,'uninstalled':False,'account':'pending','configurable':True,'dns_password_needed':False},{'id':'soulseek','provider':True,'provider_allowed':not provider_recovered,'provider_existing_allowed':True,'installed':soulseek_installed,'listed':soulseek_installed,'disabled':False,'uninstalled':False,'account':'native','configurable':False,'dns_password_needed':False,'provider_pending':provider_pending_fixture},{'id':'files','installed':True,'listed':True,'disabled':False,'uninstalled':False,'account':'verified','configurable':True,'dns_password_needed':False},{'id':'dns','installed':True,'listed':True,'disabled':False,'uninstalled':False,'account':'native','configurable':False,'dns_password_needed':False}]}
        elif q['action']=='recover-service-configuration':
            assert q=={'action':'recover-service-configuration','consent':True}
            config_pending=False;payload={'state':'recovered','group':'dns'}
        elif q['action']=='recover-service-route':
            assert q=={'action':'recover-service-route','consent':True}
            route_pending=False;payload={'state':'recovered','group':'monitor'}
        elif q['action']=='pause-service-install':
            assert q=={'action':'pause-service-install','group':'soulseek','consent':True}
            payload={'state':'paused','group':'soulseek'}
        elif q['action']=='inspect-service-settings':
            assert q=={'action':'inspect-service-settings','group':'photos','consent':True}
            payload={'state':'settings','group':'photos','settings':{'local_machine_learning':True,'unrecognized':'must not render'}}
        elif q['action']=='read-app-preference':
            assert q=={'action':'read-app-preference','group':'photos','consent':True}
            payload={'state':'settings','group':'photos','settings':{'preference':'log'}}
        elif q['action']=='configure-app-preference':
            assert q=={'action':'configure-app-preference','group':'photos','consent':True,'value':'warn'}
            payload={'state':'settings-saved','group':'photos'}
        elif q['action']=='read-service-settings' and q['group']=='dns':
            assert q=={'action':'read-service-settings','group':'dns','consent':True}
            payload={'state':'settings','group':'dns','settings':{'dnssec':False,'privacy':0}}
        elif q['action']=='configure-dns-preferences':
            assert q=={'action':'configure-dns-preferences','group':'dns','consent':True,'dnssec':True,'privacy':2}
            payload={'state':'settings-saved','group':'dns'}
        elif q['action']=='read-service-settings':
            assert q=={'action':'read-service-settings','group':'files','consent':True}
            payload={'state':'settings','group':'files','settings':{'default_language':'de','default_phone_region':None,'default_locale':'de_DE'}}
        elif q['action']=='configure-nextcloud':
            assert q=={'action':'configure-nextcloud','group':'files','consent':True,'language':'','phone_region':'','locale':'es_MX'}
            payload={'state':'settings-saved','group':'files'}
        elif q['action']=='install-service' and q['group']=='soulseek':
            assert q=={'action':'install-service','group':'soulseek','consent':True,'dns_password':'','network_username':'fixture_owner','network_password':'fixture-network-secret'}
            soulseek_installed=True
            payload={'state':'installed','group':'soulseek','account_setup_required':False}
        elif q['action']=='configure-soulseek':
            assert q=={'action':'configure-soulseek','group':'soulseek','consent':True,'network_username':'fixture_owner','network_password':'fixture-new-secret'}
            payload={'state':'settings-saved','group':'soulseek'}
        elif q['action']=='install-service':
            assert q=={'action':'install-service','group':'photos','consent':True,'dns_password':''}
            photo_installed=True
            payload={'state':'installed','group':'photos','account_setup_required':True}
        elif q['action']=='validate-service-configuration':
            assert q=={'action':'validate-service-configuration','group':'photos','consent':True}
            payload=({'state':'needs-review','group':'photos','issues':['non-loopback-port']}
                     if validation_review else
                     {'state':'validated','group':'photos','issues':[]})
        elif q['action']=='status':payload={'data_free_percent':65,'ram_gib':{'MemAvailable':4},'alerts':[],'services':[{'Service':'backend','State':'running','Health':'healthy'}]}
        elif q['action']=='list':payload={'users':[{'id':2,'username':'fixture','isAdmin':False,'disabled':False}]}
        elif q['action']=='support-bundle':payload={'schema':1,'kind':'jobbi-owner-support'}
        elif q['action']=='create-accounts':
            assert sorted(q['passwords'])==['files','movies']
            assert q['passwords']['files']!=q['passwords']['movies']
            payload={'results':{'files':'created','movies':'needs_review'}}
        elif q.get('app')=='tasks' and q['action']=='create':
            assert q=={'app':'tasks','action':'create','consent':True,'username':'fixture_bulk','email':'bulk@example.test','password':'fixture-tasks-secret'}
            r.fulfill(status=503);return
        elif q.get('app')=='passwords' and q['action']=='invite':
            assert q=={'app':'passwords','action':'invite','consent':True,'email':'bulk@example.test'}
            payload={'ok':True}
        elif q['action']=='logs':
            assert q['service']=='backend' and q['minutes'] in (30,60)
            count=sum(1 for c in calls if c.get('request',{}).get('action')=='logs')
            payload={'entries':[{'at':'2026-12-03T18:00:00Z','level':'warning','message':'Fixture database reconnect <script>literal</script>'},{'at':'2026-12-03T18:00:01Z','level':'info','message':'Live fixture '+str(count)}],'truncated':False,'limit':q['limit'],'at':'2026-12-03T18:00:00Z'}
        elif q['action']=='timeline':payload={'events':[{'at':'2026-12-03T18:00:00Z','type':'warning'}]}
        elif q['action']=='restart':payload={'running':True,'health':'healthy'}
        else:raise AssertionError(q)
    elif action=='storage':
        drive={'id':'a'*64,'device':'/dev/sdb1','label':'Media disk','identity':{'size':200000000000,'filesystem':'ext4','uuid':'fixture'},'can_attach':True,'can_format':False,'can_inspect':False,'mounts':[],'protected':False,'kind':'part'}
        created=any(c.get('action')=='storage' and c.get('request',{}).get('operation')=='create-volume' for c in calls)
        if q['operation']=='status':
            payload={'available':True,'base':[{'kind':'data','device':1,'total':100000000000,'free':60000000000,'used':40000000000},{'kind':'docker','device':1,'total':100000000000,'free':60000000000,'used':40000000000}], 'drives':[],'builtin_destination':{'id':'builtin','free':60000000000,'filesystem':'ext4'},'volumes':[{'id':'a'*64,'label':'Media','kind':'allocated','backing':'builtin','path':'/mnt/jobbi-storage/volume-'+'a'*24+'/JobbiSoft-data/media','filesystem':'ext4','connected':True,'total':5000000000,'free':4500000000,'used':500000000}] if created else [],'groups':[{'group':'music','volumes':['default'],'paths':1}],'retained':[],'job':{'phase':'idle'}}
        elif q['operation']=='create-volume':
            assert q=={'operation':'create-volume','id':'builtin','label':'Media','folder':'media','minimum_gb':5,'confirm':True}
            payload={'accepted':True,'volume':'a'*64,'path':'/mnt/jobbi-storage/volume-'+'a'*24+'/JobbiSoft-data/media'}
        elif q['operation']=='assign':
            assert q=={'operation':'assign','groups':['music'],'volume':'a'*64,'confirm':True}
            payload={'accepted':True}
        else:raise AssertionError(q)
    elif action=='host_update_status':payload=host
    elif action=='host_update_verify':payload={'at':'fixture','revision_matches':True,'inventory_complete':True,'services':{'healthy':3,'failed':0,'unverified':1}}
    elif action=='host_update':
        assert q=={'command':q['command'],'sequence':host['sequence'],'installed':host['installed'],'consent':True}
        if q['command']=='stage':host.update(phase='staged',sequence=1)
        elif q['command']=='rollback':host.update(phase='rolling_back')
        elif q['command']=='reboot':host.update(phase='installed',installed='d'*40)
        else:raise AssertionError(q)
        payload={'accepted':True}
    elif action=='ssh_support':
        if q['action']=='automatic-status':payload={'enabled':automatic,'enrolled':True}
        elif q['action']=='automatic-consent':
            assert q['consent'] is True;automatic=q['enabled'];payload={'enabled':automatic,'enrolled':True}
        elif q['action']=='status':payload=ssh_standing or {'state':'ready' if ssh_ready else 'not_configured','relay':'relay.example.com'}
        elif q['action']=='guided-status':payload={'phase':'configured','relay':'relay.example.com','port':20000,'fingerprints':{k:'SHA256:'+'a'*64 for k in ('relay_host_key','appliance_host_key','technician_key')}}
        elif q['action']=='prepare':
            assert q=={'action':'prepare','consent':True};payload=ssh_setup_fixture
        elif q['action']=='apply':
            assert q=={'action':'apply','assignment':{'fixture':True},'consent':True};ssh_ready=True;payload={'state':'ready','relay':'relay.example.com'}
        elif q['action']=='standing-enable':
            assert q=={'action':'standing-enable','consent':True}
            ssh_standing=payload={'state':'standing','relay':'relay.example.com','running':False,'forward_confirmed':False}
        elif q['action']=='standing-reconnect':
            assert q=={'action':'standing-reconnect','consent':True}
            ssh_standing=payload={'state':'standing','relay':'relay.example.com','running':True,'forward_confirmed':True,'last_confirmed':'2026-12-19T20:00:00Z'}
        elif q['action']=='start':
            assert q=={'action':'start','minutes':30,'consent':True}
            payload={'state':'active','relay':'relay.example.com','expires':'fixture expiry'}
        elif q['action']=='stop':ssh_standing=None;payload={'state':'ready','relay':'relay.example.com'}
        else:raise AssertionError(q)
    else:raise AssertionError(action)
    r.fulfill(status=200,content_type='application/json',body=json.dumps(payload))
with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE") or None)
    page=browser.new_page(viewport={'width':1440,'height':900})
    errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    page.route('http://jobbi-fixture.test/**',route)
    page.goto('http://jobbi-fixture.test/updates')
    page.locator('#code').fill(token);page.locator('#login').click()
    expect(page.locator('#ownerCredentials')).to_be_visible()
    expect(page.locator('#tools')).to_be_hidden()
    page.locator('#newOwner').fill('benjamin')
    page.locator('#newOwnerPassword').fill('fixture-password-123')
    page.locator('#confirmOwnerPassword').fill('fixture-password-123')
    page.locator('#saveOwnerCredentials').click()
    expect(page.locator('#updateSummary')).to_contain_text('Immich')
    expect(page.locator('#monthlyUpdates')).to_be_checked()
    page.locator('#monthlyUpdates').uncheck()
    expect(page.locator('#monthlyStatus')).to_contain_text('Automatic checks off')
    page.reload();expect(page.locator('#monthlyUpdates')).not_to_be_checked()
    page.locator('#monthlyUpdates').check()
    expect(page.locator('#monthlyStatus')).to_contain_text('Automatic checks on')
    expect(page.locator('#autoInstallUpdates')).not_to_be_checked()
    page.locator('#autoInstallUpdates').check();expect(page.locator('#autoInstallUpdates')).to_be_checked()
    page.locator('#autoInstallUpdates').uncheck()
    expect(page.locator('#updateSummary .available-update')).to_be_enabled()
    page.once('dialog',lambda d:d.dismiss());page.locator('#updateSummary .available-update').click()
    assert not any(x.get('request',{}).get('action')=='update-group' for x in calls)
    page.once('dialog',lambda d:d.accept());page.locator('#updateSummary .available-update').click()
    expect(page.locator('#updateSummary .available-update')).to_have_count(0)
    assert {'action':'updates','request':{'action':'update-group','group':'photos','consent':True}} in calls
    group.update(vendor_state='available',upstream_installed='v3.4.2',upstream_newer=True)
    page.locator('#refresh').click();expect(page.locator('#updateSummary .available-update')).to_be_enabled()
    page.once('dialog',lambda d:d.accept());page.locator('#updateAll').click();expect(page.locator('#updateProgress')).to_contain_text('Update complete')
    expect(page.locator('#updateSummary .available-update')).to_have_count(0)
    for mode in ('dark','light'):
        page.evaluate("(mode)=>document.documentElement.dataset.theme=mode",mode)
        expect(page.locator('#updateActivity')).to_be_visible()
        expect(page.locator('#updateServiceRows')).to_contain_text('Immich')
        expect(page.locator('#updateServiceRows [data-stage=complete]')).to_have_count(2)
        expect(page.locator('#updateSpinner')).to_be_hidden()
    assert {'action':'updates','request':{'action':'update-all','consent':True}} in calls
    page.locator('#updateAdvanced summary').click()
    expect(page.locator('#appUpdateCards')).to_contain_text('Immich')
    expect(page.locator('#hostUpdateInfo')).to_contain_text('cccccccccccc')
    page.once('dialog',lambda d:d.dismiss());page.locator('#hostStage').click()
    assert not any(x['action']=='host_update' for x in calls)
    page.once('dialog',lambda d:d.accept());page.locator('#hostStage').click()
    expect(page.locator('#hostReboot')).to_be_visible()
    page.once('dialog',lambda d:d.accept());page.locator('#hostReboot').click()
    page.locator('#hostUpdateRefresh').click();expect(page.locator('#hostVerify')).to_be_visible()
    page.locator('#hostVerify').click();expect(page.locator('#hostVerification')).to_contain_text('1 unverified')
    page.once('dialog',lambda d:d.accept());page.locator('#hostRollback').click()
    expect(page.locator('#hostReboot')).to_be_visible()
    expect(page.locator('#fleetCard')).to_be_hidden()
    expect(page.locator('#appUpdateCards')).to_contain_text('v3.4.3')
    expect(page.locator('#appUpdateCards')).to_contain_text('Last updated:')
    expect(page.locator('#appUpdateCards .available-update')).to_have_count(0)
    expect(page.locator('#upstreamAll')).to_have_count(0)
    ssh_ready=False
    page.goto('http://jobbi-fixture.test/')
    expect(page.locator('#tools')).to_be_visible()
    assert login_count==1
    expect(page.locator('#fleetCard')).to_be_visible()
    expect(page.locator('#updates')).to_be_hidden()
    page.locator('#fleetCode').fill('b'*43);page.locator('#fleetConsent').check();page.locator('#fleetEnable').click()
    expect(page.locator('#fleetState')).to_have_text('Connected')
    expect(page.locator('#fleetMaintenance')).to_be_hidden()
    expect(page.locator('#sshProvision')).to_be_hidden()
    expect(page.locator('#sshAdmin')).to_be_hidden()
    page.locator('#editOwnerCredentials').click();expect(page).to_have_url('http://jobbi-fixture.test/account')
    expect(page.locator('#editOwnerCredentials')).to_have_attribute('aria-current','page')
    expect(page.locator('#ownerCredentials')).to_be_visible()
    expect(page.locator('#tmdb')).to_be_hidden()
    expect(page.locator('#fleetAutoSupport')).to_be_enabled()
    page.once('dialog',lambda d:d.dismiss());page.locator('#fleetAutoSupport').click()
    expect(page.locator('#fleetAutoSupport')).not_to_be_checked()
    page.once('dialog',lambda d:d.accept());page.locator('#fleetAutoSupport').click()
    expect(page.locator('#fleetAutoSupport')).to_be_checked()
    page.once('dialog',lambda d:d.accept());page.locator('#fleetAutoSupport').click()
    expect(page.locator('#fleetAutoSupport')).not_to_be_checked()
    expect(page.locator('#routinePermissions')).to_have_count(0)
    page.locator('#storageView').click();expect(page.locator('#ownerCredentials')).to_be_hidden()
    expect(page.locator('#stVolumes')).to_contain_text('60.0 GB')
    expect(page.locator('#stVolumes')).to_contain_text('40.0 GB')
    expect(page.locator('#stVolumes')).to_contain_text('100.0 GB')
    expect(page.locator('#stVolumes progress')).to_have_count(1)
    page.locator('#stAll').click()
    page.locator('#stCreateToggle').click()
    expect(page.locator('#stCreateDevice')).to_have_value('builtin')
    expect(page.locator('#stCreateDevice')).to_be_enabled()
    page.locator('#stCreateName').fill('Media');page.locator('#stCreateFolder').fill('media');page.locator('#stCreateCapacity').fill('5')
    page.once('dialog',lambda d:d.accept());page.locator('#stCreateSubmit').click()
    expect(page.locator('#stDestination')).to_have_value('a'*64)
    expect(page.locator('#stVolumes')).to_contain_text('5.0 GB')
    page.once('dialog',lambda d:d.accept());page.locator('#stAssign').click()
    expect(page.locator('#stNotice')).to_contain_text('Request accepted')
    for width in (1440,768,390):
        page.set_viewport_size({'width':width,'height':900})
        assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth+1'),width
    page.goto('http://jobbi-fixture.test/management')
    expect(page.locator('#tools')).to_be_visible()
    assert login_count==1
    expect(page.locator('#diagnosticsDrawer')).not_to_have_attribute('open','')
    page.locator('#diagnosticsDrawer summary').click()
    expect(page.locator('#diagnosticsRows')).to_contain_text('backend');expect(page.locator('#accountRows')).to_contain_text('fixture')
    for width in (1440,768,390):
        page.set_viewport_size({'width':width,'height':900})
        for selector in ('#musicAccounts','#photoAccounts','#taskAccounts','#standardAccounts','#vaultAccounts'):
            expect(page.locator(selector)).to_be_visible()
            assert page.locator(selector).evaluate("(el)=>el.classList.contains('account-card')"),selector
        assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth+1'),width
        assert page.locator('#standardAccounts').evaluate("(el)=>el.querySelector('#accountList').getBoundingClientRect().top-el.querySelector('#accountApp').getBoundingClientRect().bottom<40")
        expect(page.locator('#diagnosticsRows .service-glyph')).to_have_count(1)
        expect(page.locator('#diagnosticsRows .service-health')).to_contain_text('healthy')
        if width in (1440,390):
            out=Path('owner-management-screenshots');out.mkdir(exist_ok=True)
            page.locator('.accounts-card').screenshot(path=str(out/f'accounts-{width}.png'))
            page.locator('.diagnostics-card').screenshot(path=str(out/f'diagnostics-{width}.png'))
            page.emulate_media(color_scheme='dark')
            page.locator('.accounts-card').screenshot(path=str(out/f'accounts-dark-{width}.png'))
            page.locator('.diagnostics-card').screenshot(path=str(out/f'diagnostics-dark-{width}.png'))
            page.emulate_media(color_scheme='light')
    page.set_viewport_size({'width':1440,'height':900})
    page.once('dialog',lambda d:d.accept());page.get_by_role('button',name='Restart',exact=True).click()
    expect(page.locator('#diagnosticsRows')).to_contain_text('healthy');assert {'action':'management','request':{'action':'restart','service':'backend','consent':True}} in calls
    page.locator('#serviceCatalogRefresh').click()
    expect(page.locator('#serviceCatalogState')).to_have_text('Available to install')
    expect(page.locator('#serviceRetire')).to_be_disabled()
    page.once('dialog',lambda d:d.accept());page.locator('#serviceInstall').click()
    expect(page.locator('#serviceLifecycleResult')).to_contain_text('Installed; finish account setup')
    expect(page.locator('#diagnosticsRefresh')).to_be_enabled()
    page.once('dialog',lambda d:d.accept());page.locator('#serviceValidate').click()
    expect(page.locator('#serviceLifecycleResult')).to_contain_text('Configuration validated')
    assert {'action':'management','request':{'action':'validate-service-configuration','group':'photos','consent':True}} in calls
    page.locator('#serviceInspectSettings').click()
    expect(page.locator('#serviceSettingsSummary')).to_contain_text('Local machine learning')
    assert 'must not render' not in page.locator('#serviceSettingsSummary').inner_text()
    expect(page.locator('#serviceAppPreferenceApply')).to_be_disabled()
    page.locator('#serviceAppPreferenceRead').click()
    expect(page.locator('#serviceAppPreferenceValue')).to_have_value('log')
    page.locator('#serviceAppPreferenceValue').select_option('warn')
    page.once('dialog',lambda d:d.accept());page.locator('#serviceAppPreferenceApply').click()
    expect(page.locator('#serviceLifecycleResult')).to_have_text('Settings applied and verified.')
    expect(page.locator('#serviceAppPreferenceApply')).to_be_disabled()
    page.locator('#serviceGroup').select_option('dns')
    expect(page.locator('#serviceSettingsSummary')).to_be_empty()
    expect(page.locator('#serviceDnsPreferencesApply')).to_be_disabled()
    page.locator('#serviceDnsPreferencesRead').click()
    expect(page.locator('#serviceDnssec')).to_have_value('false')
    expect(page.locator('#serviceDnsPrivacy')).to_have_value('0')
    page.locator('#serviceDnssec').select_option('true')
    page.locator('#serviceDnsPrivacy').select_option('2')
    page.once('dialog',lambda d:d.accept());page.locator('#serviceDnsPreferencesApply').click()
    expect(page.locator('#serviceLifecycleResult')).to_have_text('Settings applied and verified.')
    expect(page.locator('#serviceDnsPreferencesApply')).to_be_disabled()
    page.locator('#serviceGroup').select_option('photos')
    validation_review=True
    page.locator('#lang').click()
    expect(page.locator('#serviceValidate')).to_have_text('Validar configuración')
    expect(page.get_by_role('button',name='Eventos recientes',exact=True)).to_be_visible()
    page.once('dialog',lambda d:d.accept());page.locator('#serviceValidate').click()
    expect(page.locator('#serviceLifecycleResult')).to_contain_text('La configuración requiere revisión: un puerto de servicio no está limitado a la interfaz local')
    page.locator('#lang').click()
    expect(page.locator('#serviceValidate')).to_have_text('Validate configuration')
    expect(page.get_by_role('button',name='Recent events',exact=True)).to_be_visible()
    page.locator('#serviceGroup').select_option('soulseek')
    page.locator('#serviceSoulseekUsername').fill('fixture_owner')
    page.locator('#serviceSoulseekPassword').fill('fixture-network-secret')
    page.once('dialog',lambda d:d.accept());page.locator('#serviceInstall').click()
    expect(page.locator('#serviceLifecycleResult')).to_contain_text('Provider installed')
    expect(page.locator('#serviceSoulseekPassword')).to_have_value('')
    expect(page.locator('#serviceSoulseekApply')).to_be_visible()
    page.locator('#serviceSoulseekUsername').fill('fixture_owner')
    page.locator('#serviceSoulseekPassword').fill('fixture-new-secret')
    page.once('dialog',lambda d:d.accept());page.locator('#serviceSoulseekApply').click()
    expect(page.locator('#serviceLifecycleResult')).to_contain_text('Settings applied and verified')
    expect(page.locator('#serviceSoulseekPassword')).to_have_value('')
    provider_pending_fixture=True
    page.locator('#serviceCatalogRefresh').click()
    expect(page.locator('#servicePause')).to_be_enabled()
    expect(page.locator('#serviceInstall')).to_be_disabled()
    expect(page.locator('#serviceRetire')).to_be_disabled()
    page.once('dialog',lambda d:d.accept());page.locator('#servicePause').click()
    expect(page.locator('#serviceLifecycleResult')).to_contain_text('Stopped; data retained')
    provider_pending_fixture=False
    provider_recovered=True
    page.locator('#serviceCatalogRefresh').click()
    expect(page.locator('#serviceSoulseekRow')).to_be_hidden()
    expect(page.locator('#serviceRetire')).to_be_enabled()
    provider_recovered=False
    page.locator('#serviceGroup').select_option('files')
    page.locator('#serviceNextcloudRead').click()
    expect(page.locator('#serviceNextcloudCurrent')).to_contain_text('de_DE')
    expect(page.locator('#serviceNextcloudLanguage')).to_have_value('')
    expect(page.locator('#serviceNextcloudRegion')).to_have_value('')
    page.locator('#serviceNextcloudLocale').select_option('es_MX')
    page.once('dialog',lambda d:d.accept());page.locator('#serviceNextcloudApply').click()
    expect(page.locator('#serviceLifecycleResult')).to_have_text('Settings applied and verified.')
    page.locator('#serviceGroup').select_option('photos')
    route_pending=True
    page.locator('#serviceCatalogRefresh').click()
    expect(page.locator('#serviceRouteRecover')).to_be_visible()
    expect(page.locator('#serviceCatalogState')).to_contain_text('interrupted private route')
    page.once('dialog',lambda d:d.dismiss());page.locator('#serviceRouteRecover').click()
    assert not any(c.get('request',{}).get('action')=='recover-service-route' for c in calls)
    page.once('dialog',lambda d:d.accept());page.locator('#serviceRouteRecover').click()
    expect(page.locator('#serviceLifecycleResult')).to_have_text('Private route and application state recovered.')
    assert {'action':'management','request':{'action':'recover-service-route','consent':True}} in calls
    route_pending=True;page.locator('#serviceCatalogRefresh').click();page.locator('#lang').click()
    expect(page.locator('#serviceRouteRecover')).to_have_text('Recuperar ruta privada interrumpida')
    expect(page.locator('#serviceCatalogState')).to_contain_text('ruta privada interrumpida')
    page.once('dialog',lambda d:d.accept());page.locator('#serviceRouteRecover').click()
    expect(page.locator('#serviceLifecycleResult')).to_have_text('Se recuperaron la ruta privada y el estado de la aplicación.')
    page.locator('#lang').click()
    config_pending=True;page.locator('#serviceCatalogRefresh').click()
    expect(page.locator('#serviceConfigRecover')).to_be_visible()
    expect(page.locator('#serviceInstall')).to_be_disabled()
    page.once('dialog',lambda d:d.accept());page.locator('#serviceConfigRecover').click()
    expect(page.locator('#serviceLifecycleResult')).to_have_text('Previous configuration restored.')
    expect(page.locator('#serviceConfigRecover')).to_be_hidden()
    page.locator('#accountUsername').fill('fixture_both')
    page.locator('#accountPassword').fill('fixture-files-password')
    page.locator('#accountIncludeOther').check()
    page.locator('#accountOtherPassword').fill('fixture-movies-password')
    page.once('dialog',lambda d:d.accept())
    page.locator('#accountAdd').click()
    expect(page.locator('#managementNotice')).to_contain_text('Check the account list before retrying')
    multi=page.locator('#multiAccounts')
    multi.get_by_label('Select all services').check()
    assert multi.locator('#multiTargets input[type=checkbox]:not(:checked)').count()==0
    assert multi.locator('#multiTargets input[type=password]').count()==0
    expect(page.locator('#multiSharedPassword')).to_be_visible()
    page.locator('#multiPerServiceRole').check();expect(page.locator('[data-app=files] select')).to_be_visible();page.locator('#multiPerServiceRole').uncheck()
    multi.get_by_label('Select all services').uncheck()
    multi.get_by_label('Vikunja',exact=True).check()
    multi.get_by_label('Vaultwarden',exact=True).check()
    page.locator('#multiUsername').fill('fixture_bulk')
    page.locator('#multiEmail').fill('bulk@example.test')
    multi.get_by_label('Initial password',exact=True).fill('fixture-tasks-secret')
    page.once('dialog',lambda d:d.accept());page.locator('#multiSubmit').click()
    expect(page.locator('#multiResults')).to_contain_text('Vaultwarden · Invited')
    expect(page.locator('#multiResults')).to_contain_text('Vikunja · Check the account list')
    expect(multi.get_by_label('Vaultwarden',exact=True)).not_to_be_checked()
    expect(page.locator('#multiSharedPassword')).to_have_value('')
    assert multi.locator('#multiTargets input[type=password]').count()==0
    page.get_by_role('button',name='Recent events',exact=True).click()
    expect(page.locator('#diagnosticsTimeline')).to_contain_text('Warning')
    page.locator('#diagnosticsFilter').fill('no result')
    expect(page.locator('#diagnosticsTimeline li')).to_have_count(0)
    page.get_by_role('button',name='View logs',exact=True).click()
    expect(page.locator('#logsRows')).to_contain_text('Fixture database reconnect')
    expect(page.locator('#logsRows script')).to_have_count(0)
    page.locator('#logsSearch').fill('reconnect')
    expect(page.locator('#logsRows li')).to_have_count(1)
    page.locator('#logsLevel').select_option('error')
    expect(page.locator('#logsRows li')).to_have_count(0)
    page.locator('#logsLevel').select_option('all')
    page.locator('#logsSearch').fill('')
    page.locator('#logsWindow').select_option('60')
    expect(page.locator('#logsRows')).to_contain_text('Fixture database reconnect')
    before=sum(1 for c in calls if c.get('request',{}).get('action')=='logs')
    page.locator('#logsLive').check()
    expect(page.locator('#logsRows')).to_contain_text('Live fixture '+str(before+2),timeout=12000)
    page.locator('#logsLive').uncheck()
    with page.expect_download() as bundle:
        page.locator('#diagnosticsDownload').click()
    assert json.loads(bundle.value.path().read_text())['kind']=='jobbi-owner-support'
    page.locator('#logout').click()
    expect(page.locator('#logsRows li')).to_have_count(0)
    expect(page.locator('#logsLive')).not_to_be_checked()
    expect(page.locator('#unlock')).to_be_visible()
    assert page.evaluate("localStorage.getItem('jobbi-owner-session-v1')") is None
    page.locator('#ownerUsername').fill('benjamin');page.locator('#code').fill('fixture-password-123')
    page.locator('#login').click();expect(page.locator('#tools')).to_be_visible()
    page.reload();expect(page.locator('#tools')).to_be_visible()
    assert login_count==2
    # Internal links preserve the actual authenticated document and session.
    page.evaluate("window.__workspaceProbe='same-document'")
    page.locator('#updateView').click()
    expect(page.locator('#updateView')).to_have_attribute('aria-current','page')
    expect(page.locator('#unlock')).to_be_hidden()
    expect(page.locator('#updates')).to_be_visible()
    assert page.evaluate('window.__workspaceProbe')=='same-document'
    page.locator('#ownerView').click()
    expect(page.locator('#ownerView')).to_have_attribute('aria-current','page')
    expect(page.locator('#unlock')).to_be_hidden()
    assert login_count==2
    assert not errors,errors
    browser.close()
print('PASS: independent upstream UI, owner consent, dedicated updates route, Fleet enrollment and responsive layout (mock external operations)')
