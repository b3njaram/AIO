"""CI-only test of the guided quote and preserved calculator/download workflow."""
import json,subprocess,sys,time,urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parent
def main():
    server=subprocess.Popen([sys.executable,'-m','http.server','18792','--bind','127.0.0.1','--directory',str(ROOT)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for _ in range(40):
            try:urllib.request.urlopen('http://127.0.0.1:18792/',timeout=1).close();break
            except OSError:time.sleep(.25)
        else:raise RuntimeError('Quote preview unavailable')
        with sync_playwright() as pw:
            browser=pw.chromium.launch()
            for width in (1280,390):
                page=browser.new_page(viewport={'width':width,'height':850},locale='en-US',accept_downloads=True,reduced_motion='reduce')
                errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                page.goto('http://127.0.0.1:18792/')
                expect(page.locator('#capacity')).to_have_text('8 TB')
                expect(page.locator('[data-page="1"]')).to_be_hidden()
                # A lower explicit RAM selection must change the price, not be
                # silently replaced by the workload recommendation.
                page.locator('#tb').fill('1')
                page.locator('#ram').select_option('32')
                price32=page.locator('#livePrice').inner_text()
                expect(page.locator('#liveConfig')).to_contain_text('2 TB · 32 GB')
                page.locator('#ram').select_option('16')
                expect(page.locator('#ramIncluded')).to_contain_text('16 GB')
                expect(page.locator('#liveConfig')).to_contain_text('2 TB · 16 GB')
                expect(page.locator('#livePrice')).not_to_have_text(price32)
                expect(page.locator('#liveWarning')).to_contain_text('below the recommended')
                expect(page.locator('#liveWarning')).to_contain_text('1 TB')
                page.locator('#reviewJump').click()
                expect(page.locator('#reviewPrice')).to_have_text(page.locator('#livePrice').inner_text())
                expect(page.locator('#reviewConfig')).to_contain_text('2 TB · 16 GB')
                expect(page.locator('#reviewWarning')).to_contain_text('below the recommended')
                with page.expect_download() as manual:page.locator('#export').click()
                manual_data=json.loads(Path(manual.value.path()).read_text())
                assert manual_data['ramGB']==16 and manual_data['ramMode']=='manual' and manual_data['recommendedHardware']['ram']==32
                page.locator('[data-step="0"]').click()
                page.locator('#ram').select_option('0')
                expect(page.locator('#ramIncluded')).to_contain_text('32 GB')
                expect(page.locator('#livePrice')).to_have_text(price32)
                page.locator('#tb').fill('8')
                initial=page.locator('#livePrice').inner_text()
                page.locator('#tb').fill('12')
                expect(page.locator('#livePrice')).not_to_have_text(initial)
                page.locator('#next').click()
                expect(page.locator('#apps')).to_be_visible()
                expect(page.locator('#appRecommendation')).to_contain_text('8 physical cores')
                full=page.locator('#livePrice').inner_text()
                for app in page.locator('[data-app]').all():app.uncheck()
                expect(page.locator('#appRecommendation')).to_contain_text('4 physical cores')
                expect(page.locator('#appRecommendation')).to_contain_text('8 GB')
                expect(page.locator('#livePrice')).not_to_have_text(full)
                page.locator('[data-app="photos"]').check()
                expect(page.locator('#appRecommendation')).to_contain_text('6 physical cores')
                expect(page.locator('#appRecommendation')).to_contain_text('16 GB')
                page.locator('[data-app="movies"]').check()
                expect(page.locator('#appRecommendation')).to_contain_text('8 physical cores')
                page.locator('[data-app="dns"]').check()
                page.locator('#next').click()
                page.locator('#subscriptionChoices > summary').click()
                expect(page.locator('#subs')).to_be_visible()
                page.locator('#subs input[type=checkbox]').first.check()
                page.locator('#support').select_option('12')
                page.locator('#next').click()
                expect(page.locator('#reviewPrice')).to_have_text(page.locator('#livePrice').inner_text())
                expect(page.locator('#stats')).to_be_visible()
                with page.expect_download() as d:page.locator('#export').click()
                data=json.loads(Path(d.value.path()).read_text())
                assert data['requestedTB']==12 and data['supportMonths']==12 and 'dns' in data['apps']
                assert data['recommendedHardware']['cores']==8 and data['recommendedHardware']['ssdGB']==512 and data['ramGB']==16
                assert page.locator('#request').get_attribute('href').startswith('mailto:')
                page.locator('#es').click()
                expect(page.locator('html')).to_have_attribute('lang','es')
                expect(page.locator('#reviewPrice')).to_be_visible()
                page.locator('[data-step="0"]').click()
                expect(page.locator('#capacity')).to_have_text('12 TB')
                assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')
                assert not errors,errors
                page.close()
            browser.close()
        print('PASS: responsive guided quote, live pricing, app choices, support, JSON export, Spanish and state preservation')
    finally:server.terminate();server.wait(timeout=5)
if __name__=='__main__':main()
