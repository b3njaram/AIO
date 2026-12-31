"""Test the customer launcher with disposable status/config fixtures."""
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
import json,os
def main():
    html=Path(__file__).with_name('index.html').read_text()
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE") or None)
        for width in (1280,390):
            page=browser.new_page(viewport={'width':width,'height':800},reduced_motion='reduce')
            errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            page.route('http://jobbi.test/',lambda route:route.fulfill(content_type='text/html',body=html))
            page.route('**/api/config',lambda route:route.fulfill(json={'name':'Jobbi Home · Demo','apps':[{'id':'music','name':'Jobbi Music','en':'Personal music','es':'Música personal','port':18081},{'id':'passwords','name':'Vaultwarden','en':'Password manager','es':'Gestor de contraseñas','url':'https://demo.example.ts.net:19449','note':'HTTPS required','noteEs':'Requiere HTTPS'},{'id':'remote','name':'Tailscale','en':'Private access','es':'Acceso privado'}]}))
            page.route('**/api/status',lambda route:route.fulfill(json={'disk':{'free':4000000000,'total':8000000000,'used':4000000000},'apps':[{'id':'music','state':'reachable'},{'id':'passwords','state':'unavailable'},{'id':'remote','state':'manual'}]}))
            prefix='https://github.com/b3njaram/jobbi-music/releases/download/home-mobile-42-1/'
            page.route('**/api/mobile-releases',lambda route:route.fulfill(json={'state':'available','tag':'home-mobile-42-1','android':{'version':'2.0.2','url':prefix+'Jobbi-Home-Music-Android-2.0.2-PREVIEW.apk'},'ios':{'version':'1.2.1','url':prefix+'Jobbi-Home-Music-iOS-1.2.1-UNSIGNED.ipa'},'checksum':prefix+'SHA256SUMS.txt'}))
            from datetime import datetime,timezone
            page.route('**/api/health',lambda route:route.fulfill(json={'at':datetime.now(timezone.utc).isoformat(),'data_free_percent':50,'docker_free_percent':60,'temperature_c':[42],'drives':[{'state':'passed'}],'backup':{'state':'verified'},'updates':{'state':'current'},'monitoring':{'at':datetime.now(timezone.utc).isoformat(),'state':'available','monitors':{'music':{'success_percent':75,'avg_ms':21,'recent':[1,0,1,1]}}},'onboarding':['music'],'power':{'state':'on_battery','charge_percent':80},'notifications':{'active':['raid_degraded','backup_overdue','ups_on_battery']},'storage':{'total_bytes':8000000000000,'free_bytes':4000000000000,'redundancy':{'level':'raid1','state':'degraded','expected':2}}}))
            page.goto('http://jobbi.test/')
            expect(page.locator('#apps .app')).to_have_count(3)
            expect(page.locator('#summaryApps')).to_have_text('3')
            expect(page.locator('#summaryReachable')).to_have_text('1')
            expect(page.locator('#summaryStorage')).to_have_text('50%')
            expect(page.locator('#apps .badge').first).to_contain_text('Reachable')
            assert page.locator('[data-app=music] .badge').evaluate("(e)=>getComputedStyle(e,'::before').backgroundColor") == page.locator('.availability-row.reachable').evaluate("(e)=>getComputedStyle(e,'::before').backgroundColor")
            assert 'conic-gradient' in page.locator('#availabilityRing').evaluate('(e)=>getComputedStyle(e).backgroundImage')
            assert page.locator('#privateWorkspace').count()==0
            page.locator('#customizeHome').click()
            page.locator('#homeAccent').select_option('teal')
            assert page.locator('html').get_attribute('data-home-accent')=='teal'
            page.locator('#homeWidgetChoices input').nth(1).uncheck()
            expect(page.locator('.health-overview')).to_be_hidden()
            page.get_by_role('button',name='Move down Jobbi Music').click()
            assert page.locator('#apps .app').first.get_attribute('data-app')=='passwords'
            page.reload();expect(page.locator('#apps .app')).to_have_count(3)
            assert page.locator('#apps .app').first.get_attribute('data-app')=='passwords'
            expect(page.locator('.health-overview')).to_be_hidden()
            page.locator('#customizeHome').click();page.locator('#resetHome').click();page.locator('#customizeHome').click()
            expect(page.locator('.health-overview')).to_be_visible()
            if width==1280:
                brand=page.locator('.rail-brand').bounding_box();nav=page.locator('#workspaceNavLabel').bounding_box()
                assert nav['y']-(brand['y']+brand['height'])<44
                assert page.locator('#apps').evaluate('(e)=>getComputedStyle(e).columnCount')=='2'
                page.set_viewport_size({'width':1280,'height':410});page.evaluate('window.scrollTo(0,document.body.scrollHeight)')
                assert abs(page.locator('.home-rail').bounding_box()['y'])<=2
                assert abs(page.locator('header').bounding_box()['y'])<=2
                page.set_viewport_size({'width':1280,'height':800});page.evaluate('window.scrollTo(0,0)')

            expect(page.locator('#statusPage')).to_be_hidden()
            expect(page.locator('#ownerTab')).to_be_visible()
            page.locator('#ownerTab').click();expect(page.locator('#ownerAccessNotice')).to_contain_text('not configured')
            expect(page.locator('#helpLabel')).to_have_count(0)
            expect(page.locator('header')).not_to_contain_text('Pilot 2')
            expect(page.locator('[data-app=passwords] a').first).to_have_attribute('href','https://demo.example.ts.net:19449')
            expect(page.get_by_role('link',name='Android APK 2.0.2 (preview)')).to_have_attribute('href',prefix+'Jobbi-Home-Music-Android-2.0.2-PREVIEW.apk')
            expect(page.get_by_role('link',name='iPhone IPA 1.2.1 (unsigned)')).to_have_attribute('href',prefix+'Jobbi-Home-Music-iOS-1.2.1-UNSIGNED.ipa')
            page.locator('#appSearch').fill('Vaultwarden')
            expect(page.locator('#apps .app:visible')).to_have_count(1)
            page.locator('#appSearch').fill('')
            page.locator('[data-app=music] .favorite').click()
            page.locator('#favoritesOnly').click()
            expect(page.locator('#apps .app:visible')).to_have_count(1)
            page.locator('#favoritesOnly').click()
            page.locator('#statusTab').click()
            expect(page.locator('#disk')).to_have_text('4.0 GB free of 8.0 GB')
            expect(page.locator('#meter')).to_have_attribute('value','50')
            page.locator('#maintenanceTab').click()
            expect(page.locator('#healthCards')).to_contain_text('42 °C')
            expect(page.locator('#healthCards')).to_contain_text('Degraded mirror')
            expect(page.locator('#healthCards')).to_contain_text('On battery')
            expect(page.locator('#healthCards')).to_contain_text('80% battery remaining')
            page.locator('#storageTab').click()
            expect(page.locator('#storageCards')).to_contain_text('Degraded')
            expect(page.locator('#storageCards')).to_contain_text('8.00 TB')
            page.locator('#recoveryTab').click()
            expect(page.locator('#recoveryCards')).to_contain_text('Verified')
            expect(page.locator('#setupTab')).to_have_count(0)
            page.locator('#monitoringTab').click()
            expect(page.locator('#monitoringRows')).to_contain_text('Jobbi Music')
            expect(page.locator('#monitorHistory')).to_contain_text('75%')
            expect(page.locator('#monitorHistory')).to_contain_text('21 ms')
            for theme in ('light','dark'):
                page.evaluate("(theme)=>document.documentElement.setAttribute('data-theme',theme)",theme)
                live=page.locator('#monitoringRows').bounding_box();history=page.locator('#monitorHistoryCard').bounding_box();advanced=page.locator('#advancedMonitoringCard').bounding_box()
                assert 0<=advanced['y']-live['y']-live['height']<=24,(theme,live,advanced)
                if width==1280:assert abs(live['y']-history['y'])<=2,(theme,live,history)
                else:assert history['y']>=advanced['y']+advanced['height']

            page.locator('#networkTab').click()
            expect(page.locator('#networkCards')).to_contain_text('Pi-hole')
            page.locator('#statusTab').click()
            page.locator('#lang').click()
            expect(page.locator('#statusLabel')).to_have_text('Estado del servidor')
            expect(page.locator('#ownerTab')).to_have_text('Herramientas del propietario')
            page.locator('#ownerTab').click();expect(page.locator('#ownerAccessNotice')).to_contain_text('no están configuradas')
            page.locator('#appsTab').click()
            expect(page.locator('#apps .badge').first).to_contain_text('Disponible')
            expect(page.get_by_role('link',name='IPA iPhone 1.2.1 (sin firmar)')).to_be_visible()
            assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth+1')
            assert not errors,errors
            page.close()
        browser.close()
    print('PASS: customer app launcher, private URLs, separate status page, Spanish and mobile layout')
if __name__=='__main__':main()

