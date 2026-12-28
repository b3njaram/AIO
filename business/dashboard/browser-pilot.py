"""Run from CI with Playwright. All records and reports are synthetic and temporary."""
import json,os,secrets,subprocess,sys,tempfile,time,urllib.request,urllib.error,base64
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from test_fleet_sync import fixture
ROOT=Path(__file__).resolve().parents[2]
def main():
    assert os.environ.get('GITHUB_ACTIONS')=='true','CI only'
    with tempfile.TemporaryDirectory() as tmp:
        home=Path(tmp);env={**os.environ,'HOME':tmp}
        config=home/'.config/jobbi-business';config.mkdir(parents=True)
        password=secrets.token_urlsafe(32)
        reports=home/'.local/share/jobbi-business/sourcing/family-20260101T000000000000Z'
        reports.mkdir(parents=True)
        offers={'offers':[{'market':'US','part':'computer','supplier':'eBay','title':'Dell OptiPlex 7060 MT i5 16GB 256GB SSD','price':'150','shipping':'20','condition':'Used','currency':'USD','decision':'candidate','reason':'Check hardware','url':'https://www.ebay.com/itm/123456789','notes':'Synthetic fixture'}],'coverage':[['Fixture','No live data']],'bom':[]}
        (reports/'offers.json').write_text(json.dumps(offers))
        fixture(home/'fleet.sqlite3');env['JOBBI_FLEET_DB']=str(home/'fleet.sqlite3')
        rd,wr=os.pipe()
        try:
            with os.fdopen(wr,'w',encoding='utf-8') as credential:credential.write(password+'\n')
            proc=subprocess.Popen([sys.executable,str(ROOT/'business/dashboard/server.py'),'--port','18790','--allow-origin','http://macmini2012:18790','--allow-origin','https://macmini2012.demo.ts.net','--password-fd',str(rd)],env=env,pass_fds=(rd,),stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
        finally:os.close(rd)
        base='http://127.0.0.1:18790'
        try:
            auth='Basic '+base64.b64encode(('owner:'+password).encode()).decode()
            for _ in range(40):
                if proc.poll() is not None:raise RuntimeError('Dashboard failed to start')
                try:
                    with urllib.request.urlopen(urllib.request.Request(base+'/api/init',headers={'Authorization':auth}),timeout=2):break
                except OSError:time.sleep(.25)
            else:raise RuntimeError('Dashboard not reachable')
            def status(host,origin=None,authorized=True):
                headers={'Host':host}
                if authorized:headers['Authorization']=auth
                method='GET' if origin is None else 'POST'
                if origin is not None:headers.update({'Origin':origin,'Content-Type':'application/json','X-Jobbi-Request':'1'})
                req=urllib.request.Request(base+('/api/init' if origin is None else '/api/nonexistent'),headers=headers,method=method,data=None if origin is None else b'{}')
                try:
                    with urllib.request.urlopen(req,timeout=5) as response:return response.status
                except urllib.error.HTTPError as error:return error.code
            assert status('macmini2012:18790')==200
            assert status('macmini2012.demo.ts.net')==200
            assert status('macmini2012:18790',authorized=False)==401
            assert status('unapproved.example')==403
            assert status('macmini2012:18790','http://macmini2012:18790')==404
            assert status('macmini2012.demo.ts.net','https://macmini2012.demo.ts.net')==404
            assert status('macmini2012:18790','http://127.0.0.1:18790')==403
            assert status('127.0.0.1:18790','http://macmini2012:18790')==403
            assert status('macmini2012:18790','https://evil.example')==403
            assert status('macmini2012.demo.ts.net','http://macmini2012.demo.ts.net')==403
            with sync_playwright() as playwright:
                browser=playwright.chromium.launch(executable_path=os.environ.get("JOBBI_TEST_CHROMIUM"))
                page=browser.new_page(http_credentials={'username':'owner','password':password},accept_downloads=True)
                errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                page.goto(base)
                expect(page.locator('#overview')).to_be_visible()
                fleet=page.get_by_role('link',name='JobbiSoft Fleet')
                expect(fleet).to_be_visible()
                expect(fleet).to_have_attribute('href','http://127.0.0.1:8795/')
                expect(fleet).to_have_attribute('target','_blank')
                expect(fleet).to_have_attribute('rel','noopener noreferrer')
                assert page.evaluate("fleetUrl('http://example.tailnet.ts.net:8791')")=='https://example.tailnet.ts.net:8795/'
                assert page.evaluate("fleetUrl('https://example.tailnet.ts.net:8791')")=='https://example.tailnet.ts.net:8795/'
                assert page.evaluate("fleetUrl('http://localhost:8791')")=='http://localhost:8795/'
                expect(page.locator('.quick-actions')).to_have_count(0)
                expect(page.locator('#orderBreakdown progress')).to_have_count(3)
                expect(page.get_by_role('heading',name='Your business at a glance')).to_be_visible()
                expect(page.locator('#overviewMetrics .metric .tile-icon')).to_have_count(4)
                expect(page.locator('.order-ring')).to_be_visible()
                expect(page.locator('nav [data-tab=overview]')).to_have_attribute('aria-current','page')
                expect(page.locator('.business-location strong')).to_have_text('JobbiSoft Business')
                for mode in ('Light','Dark','Auto'):
                    page.locator('#businessAppearance').click()
                    expect(page.locator('#businessAppearance')).to_have_text('Appearance: '+mode)
                    if mode!='Auto':expect(page.locator('html')).to_have_attribute('data-theme',mode.lower())
                for width in (1440,390,320):
                    page.set_viewport_size({'width':width,'height':844})
                    expect(page.locator('.business-brand')).to_be_visible()
                    expect(page.locator('#orderBreakdown')).to_be_visible()
                    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1'),width
                page.set_viewport_size({'width':1440,'height':900})
                page.locator('#dashboardLanguage').click()
                expect(page.get_by_role('heading',name='Tu negocio de un vistazo')).to_be_visible()
                expect(page.locator('html')).to_have_attribute('lang','es')
                expect(page.locator('#businessAppearance')).to_have_text('Apariencia: automática')
                page.locator('#dashboardLanguage').click()
                expect(page.get_by_role('heading',name='Your business at a glance')).to_be_visible()
                expect(page.locator('html')).to_have_attribute('lang','en')

                assert page.locator('nav [data-tab=hardware],nav [data-tab=support]').count()==0
                assert page.get_by_text('Cash only · Private',exact=True).count()==0
                def fill(form,name,value):form.locator('[name="'+name+'"]').fill(str(value))
                def select(form,name,value):form.locator('[name="'+name+'"]').select_option(value)
                page.locator('nav [data-tab=costing]').click()
                c=page.locator('#cost')
                for k,v in {'hardware':'390','labor':'50','support':'20','shipping':'0','warranty':'20','overhead':'10'}.items():fill(c,k,v)
                c.get_by_role('button',name='Calculate').click()
                expect(page.get_by_text('Calculation complete; verify tax and final agreed amount.')).to_be_visible()
                page.get_by_role('button',name='Start order from calculated price').click()
                o=page.locator('#order');fill(o,'label','Synthetic order');o.get_by_role('button',name='Save order').click()
                expect(page.get_by_text('Order saved.',exact=True)).to_be_visible()
                expect(page.locator('#orderList')).to_contain_text('Synthetic order')
                expect(page.locator('#orderList')).to_contain_text('FLEET-1 · Fixture customer')
                expect(page.locator('#pendingFleet')).to_contain_text('Pending customer')
                page.locator('#paymentPanel > summary').click()
                p=page.locator('#payment');select(p,'id','FLEET-1');fill(p,'amount','100')
                assert p.locator('[name=transaction]').count()==0
                p.get_by_role('button',name='Record payment').click()
                expect(page.get_by_text('Payment recorded.',exact=True)).to_be_visible()
                page.locator('nav [data-tab=customers]').click()
                expect(page.locator('#applianceList')).to_contain_text('Fixture customer')
                expect(page.locator('#applianceList')).to_contain_text('Pending customer')
                page.locator('#fleetRefresh').click()
                expect(page.locator('#fleetCustomerStatus')).to_have_text('Fleet synchronized')
                expect(page.locator('#applianceList a').first).to_have_attribute('href','http://127.0.0.1:8795/?view=device&id=1')
                page.locator('nav [data-tab=installation]').click()
                page.locator('#planPanel > summary').click()
                q=page.locator('#planForm');select(q,'order_id','FLEET-1');fill(q,'name','demo1')
                q.get_by_role('button',name='Generate installation plan').click()
                expect(page.locator('#planOutput')).to_contain_text('--name demo1')
                with page.expect_download() as d:page.locator('#downloadProfile').click()
                profile=json.loads(Path(d.value.path()).read_text())
                assert profile['kind']=='jobbi-install-profile' and profile['name']=='demo1' and profile['base_port']==18080 and 'apps' in profile
                assert 'order_id' not in profile and 'note' not in profile
                page.locator('#eventPanel > summary').click()
                event=page.locator('#eventForm')
                select(event,'order_id','FLEET-1');select(event,'step','storage');select(event,'result','passed');fill(event,'note','Verified synthetic mount')
                event.get_by_role('button').click()
                expect(page.locator('#eventList')).to_contain_text('Verified synthetic mount')
                page.locator('nav [data-tab=orders]').click()
                page.locator('#componentPanel > summary').click()
                component=page.locator('#componentForm')
                select(component,'order_id','FLEET-1');fill(component,'component','Drive A');fill(component,'provider','Demo vendor');fill(component,'expires','2028-12-31')
                component.get_by_role('button').click()
                expect(page.locator('#componentList')).to_contain_text('Drive A')
                page.locator('nav [data-tab=documents]').click()
                documents=page.locator('#documentForm')
                select(documents,'lang','es');select(documents,'order_id','FLEET-1')
                for kind in ('quote','receipt','acceptance'):
                    select(documents,'kind',kind)
                    if kind=='receipt':expect(documents.locator('[name=transaction] option')).to_have_count(1)
                    with page.expect_download() as d:
                        documents.get_by_role('button').click()
                    assert Path(d.value.path()).read_bytes().startswith(b'%PDF-')
                page.reload()
                page.locator('nav [data-tab=orders]').click()
                expect(page.get_by_role('heading',name='FLEET-1 · Fixture customer')).to_be_visible()
                page.locator('#dashboardLanguage').click()
                expect(page.locator('nav [data-tab=orders]')).to_have_text('Pedidos y garantías')
                page.locator('#orderPanel > summary').click()
                expect(page.locator('#order').get_by_role('button',name='Guardar pedido')).to_be_visible()
                page.reload()
                expect(page.locator('html')).to_have_attribute('lang','es')
                page.set_viewport_size({'width':390,'height':844})
                page.locator('nav [data-tab=overview]').click()
                expect(page.locator('#overview')).to_be_visible()
                expect(page.locator('#recentPayments')).to_contain_text('FLEET-1')
                assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')
                assert not errors,errors
                browser.close()
            print('PASS: browser Fleet sync, generated order and payment, pricing, installation, warranty, documents and persistence')
        finally:
            proc.terminate();proc.wait(timeout=10)
def no_login_demo():
    with tempfile.TemporaryDirectory() as tmp:
        env={**os.environ,'HOME':tmp}
        fixture(Path(tmp)/'fleet.sqlite3');env['JOBBI_FLEET_DB']=str(Path(tmp)/'fleet.sqlite3')
        command=[sys.executable,str(ROOT/'business/dashboard/server.py'),'--preview-no-auth','--port','8791','--allow-origin','http://macmini2012:8791']
        proc=subprocess.Popen(command,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
        base='http://127.0.0.1:8791'
        def request(path,host='macmini2012:8791',origin=None):
            headers={'Host':host}
            if origin:headers.update({'Origin':origin,'X-Jobbi-Request':'1','Content-Type':'application/json'})
            req=urllib.request.Request(base+path,headers=headers,data=b'{}' if origin else None)
            try:
                with urllib.request.urlopen(req,timeout=3) as response:return response.status,response.read()
            except urllib.error.HTTPError as error:return error.code,error.read()
        try:
            for _ in range(40):
                if proc.poll() is not None:raise RuntimeError('Demo failed to start')
                try:
                    code,body=request('/api/init')
                    if code==200:break
                except OSError:time.sleep(.25)
            else:raise RuntimeError('Demo unavailable')
            assert json.loads(body)['preview'] is True
            code,body=request('/api/workspace');assert code==200 and json.loads(body)=={'fleet':[],'fleet_status':'demo','orders':[]}
            assert request('/api/init',host='unapproved.example')[0]==403
            assert request('/api/search',origin='http://macmini2012:8791')[0]==403
            assert request('/api/nonexistent',origin='http://evil.example')[0]==403
            assert request('/api/nonexistent',origin='http://macmini2012:8791')[0]==404
            assert (Path(tmp)/'.jobbi-no-login-demo/cash.sqlite3').exists()
            assert not (Path(tmp)/'.local/share/jobbi-business/cash.sqlite3').exists()
            with sync_playwright() as playwright:
                browser=playwright.chromium.launch(executable_path=os.environ.get("JOBBI_TEST_CHROMIUM"))
                page=browser.new_page()
                page.goto(base)
                expect(page).to_have_title('JobbiSoft Business — Demo')
                expect(page.locator('#demoNotice')).to_have_count(0)
                expect(page.locator('#overview')).to_be_visible()
                browser.close()
        finally:proc.terminate();proc.wait(timeout=10)
        denied=subprocess.run(command+['--port','8790'],env=env,capture_output=True,timeout=10)
        assert denied.returncode!=0
    print('PASS: no-login preview, separate data, offline sourcing, host/origin rejection and production-port refusal')
if __name__=='__main__':main();no_login_demo()

