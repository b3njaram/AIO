import tempfile,json,unittest
from pathlib import Path
from unittest.mock import patch
import release_updates as m
def manifest():
    return {'schema':1,'tag':'jobbi-home-v1.2.3','compatible':[{'aio_commit':'a'*40,'customer_patch_version':5,'source_pins':{}}],'images':{'dashboard':'ghcr.io/b3njaram/jobbi-dashboard@sha256:'+'b'*64,'uptime-kuma':'ghcr.io/b3njaram/jobbi-uptime-kuma@sha256:'+'c'*64}}
class UpdateTests(unittest.TestCase):
    def test_feed_selects_newest_stable_application_package_not_iso(self):
        def item(tag,draft=False,pre=False):
            return {'tag_name':tag,'draft':draft,'prerelease':pre,'assets':[{'name':m.ASSET,'state':'uploaded'}]}
        rows=[item('home-mobile-12-1'),item('jobbi-home-v1.2.10'),item('jobbi-home-v1.3.0',draft=True),item('jobbi-home-v1.2.9'),item('jobbi-home-v2.0.0',pre=True),item('jobbi-home-v1.0.0')]
        self.assertEqual(m.select_app_release(rows)['tag_name'],'jobbi-home-v1.2.10')
        self.assertIsNone(m.select_app_release([item('iso-rc')]))
    def test_validate_exact_digests_and_version(self):
        data=manifest();self.assertEqual(m.validate_manifest(data,data['tag']),data)
        for ref in ('ghcr.io/b3njaram/dashboard:latest','evil.example/foo@sha256:'+'a'*64,'https://ghcr.io/foo@sha256:'+'a'*64):
            data=manifest();data['images']['dashboard']=ref
            with self.assertRaises(ValueError):m.validate_manifest(data,data['tag'])
        with self.assertRaises(ValueError):m.version('jobbi-home-v1.2.3-rc')
    def test_security_patch_contracts_remain_backward_compatible(self):
        for revision in range(1,9):
            data=manifest()
            data['compatible'][0]['customer_patch_version']=revision
            self.assertEqual(m.validate_manifest(data,data['tag']),data)
        for revision in (0,9,True):
            data=manifest()
            data['compatible'][0]['customer_patch_version']=revision
            with self.assertRaises(ValueError):m.validate_manifest(data,data['tag'])
    def test_complete_coverage_compatibility_and_no_downgrade(self):
        with tempfile.TemporaryDirectory() as tmp:
            i=Path(tmp);data=manifest();r=data['compatible'][0];(i/'release.json').write_text(json.dumps(r))
            rows=[{'service':'dashboard','running':True},{'service':'uptime-kuma','running':True}]
            with patch.object(m.cutover,'snapshot',return_value=rows):
                self.assertEqual(m.plan(i,data)['state'],'available')
                data['images'].pop('uptime-kuma');self.assertEqual(m.plan(i,data)['state'],'incompatible')
                (i/'release.json').write_text(json.dumps({**r,'image_release':'jobbi-home-v2.0.0'}))
                self.assertEqual(m.plan(i,data)['state'],'current')
    def test_version_comparison_does_not_guess(self):
        self.assertEqual(m.numeric_version('v1.2.3'),(1,2,3))
        for value in ('latest','1.2.3-rc','v2',None,'sha256:abc'):self.assertIsNone(m.numeric_version(value))
    def test_group_selection_and_partial_version_tracking(self):
        r={'aio_commit':'a'*40,'customer_patch_version':7,'source_pins':{}}
        tag='jobbi-home-v1.2.3'
        names={'dashboard','uptime-kuma'}
        self.assertEqual(m.selected_services(names,'monitor'),{'uptime-kuma'})
        with self.assertRaises(ValueError):m.selected_services(names,'photos')
        partial=m.release_after(r,names,{'uptime-kuma'},tag)
        self.assertNotIn('image_release',partial)
        self.assertEqual(m.installed_tag(partial,'uptime-kuma'),tag)
        self.assertIsNone(m.installed_tag(partial,'dashboard'))
        complete=m.release_after(partial,names,{'dashboard'},tag)
        self.assertEqual(complete['image_release'],tag)
    def test_group_plan_does_not_mark_other_apps_current(self):
        with tempfile.TemporaryDirectory() as tmp:
            i=Path(tmp);data=manifest();r=data['compatible'][0]
            rows=[{'service':'dashboard','running':True},{'service':'uptime-kuma','running':True}]
            (i/'release.json').write_text(json.dumps(m.release_after(r,{'dashboard','uptime-kuma'},{'uptime-kuma'},data['tag'])))
            with patch.object(m.cutover,'snapshot',return_value=rows):
                self.assertEqual(m.plan(i,data,'monitor')['state'],'current')
                self.assertEqual(m.plan(i,data,'home')['services'],['dashboard'])
                self.assertEqual(m.plan(i,data)['state'],'available')
    def test_release_plan_preserves_disabled_runtime_and_rejects_enabled_mismatch(self):
        from service_disabled import write
        with tempfile.TemporaryDirectory() as tmp:
            i=Path(tmp);data=manifest();release=data['compatible'][0]
            (i/'release.json').write_text(json.dumps(release))
            write(i,{'monitor'})
            rows=[{'service':'dashboard','running':True,'health':'none'},
                  {'service':'uptime-kuma','running':False,'health':'none'}]
            with patch.object(m.cutover,'snapshot',return_value=rows):
                self.assertEqual(m.plan(i,data)['state'],'available')
                rows[1]['running']=True
                self.assertEqual(m.plan(i,data)['state'],'services_unhealthy')
    def test_vendor_selection_and_digest(self):
        self.assertEqual(m.vendor_selection({'immich-server','immich-machine-learning','immich-db'},'photos'),m.VENDOR_IMAGES['photos'])
        with self.assertRaises(ValueError):m.vendor_selection({'immich-server'},'photos')
        with self.assertRaises(ValueError):m.vendor_selection({'dashboard'},'home')
        digest='sha256:'+'f'*64
        self.assertEqual(m.vendor_digest('docker.io/library/nextcloud:apache',['nextcloud@'+digest]),'docker.io/library/nextcloud@'+digest)
        for source in ('evil/nextcloud', 'docker.io.invalid/library/nextcloud'):
            with self.assertRaises(ValueError):
                m.vendor_digest('docker.io/library/nextcloud:apache',[source+'@'+digest])
    def test_vendor_manifest_platform_and_matching_versions(self):
        a='sha256:'+'a'*64;b='sha256:'+'b'*64
        rows=[{'Descriptor':{'digest':a,'platform':{'os':'linux','architecture':'amd64'}}},{'Descriptor':{'digest':b,'platform':{'os':'linux','architecture':'arm64'}}}]
        self.assertEqual(m.vendor_manifest_digest(rows,'amd64'),a)
        self.assertEqual(m.vendor_manifest_digest(rows,'arm64'),b)
        with self.assertRaises(ValueError):m.vendor_manifest_digest(rows+ [{'Descriptor':{'digest':b,'platform':{'os':'linux','architecture':'amd64'}}}],'amd64')
        with patch.object(m,'latest_release',return_value='v3.4.3'):
            matching=m.matched_vendor_tags(m.VENDOR_IMAGES['photos'])
            self.assertTrue(all(x.endswith(':v3.4.3') and m.vendor_tag_allowed(x) for x in matching.values()))
        self.assertFalse(m.vendor_tag_allowed('ghcr.io/evil/immich-server:v3.4.3'))
    def test_vendor_check_uses_frozen_base_and_never_guesses(self):
        repo='docker.io/vikunja/vikunja';digest='sha256:'+'e'*64;ref=repo+'@'+digest
        config={'services':{'vikunja':{'image':'vikunja/vikunja:2.8.0@'+digest}}}
        with patch.object(m.cutover,'out',return_value=json.dumps(config)),patch.object(m,'remote_vendor_ref',return_value=ref),patch.object(m,'platform_ref',return_value=ref):
            self.assertEqual(m.vendor_check('tasks',{'vikunja'},{},Path('/fixture'))['vendor_state'],'current')
            config['services']['vikunja']['image']='ghcr.io/jobbi/vikunja@'+digest
            with patch.object(m.cutover,'out',return_value=json.dumps(config)):
                self.assertEqual(m.vendor_check('tasks',{'vikunja'},{},Path('/fixture'))['vendor_state'],'unknown')

    def test_checked_vendor_version_can_be_offered_for_explicit_review(self):
        ref='docker.io/vaultwarden/server@sha256:'+'a'*64
        with patch.object(m,'matched_vendor_tags',return_value={'vaultwarden':'docker.io/vaultwarden/server:latest'}),patch.object(m,'remote_vendor_ref',return_value=ref),patch.object(m,'vendor_baselines',return_value={}):
            checked=m.vendor_check('passwords',{'vaultwarden'},{},Path('/fixture'),{'upstream_newer':True})
            self.assertEqual(checked['vendor_state'],'available')
            self.assertTrue(checked['vendor_requires_review'])
            self.assertEqual(checked['vendor_candidates'],{'vaultwarden':ref})
            self.assertEqual(m.vendor_check('passwords',{'vaultwarden'},{},Path('/fixture'))['vendor_state'],'unknown')

    def test_nextcloud_updates_one_major_at_a_time(self):
        self.assertEqual(m.nextcloud_channel(33,35,False),'33-apache')
        self.assertEqual(m.nextcloud_channel(33,35,True),'34-apache')
        self.assertEqual(m.nextcloud_channel(35,35,True),'35-apache')
        self.assertTrue(m.vendor_tag_allowed('docker.io/library/nextcloud:34-apache'))
        with self.assertRaises(ValueError):m.nextcloud_channel(35,33,True)
    def test_vendor_tracking_never_claims_qualified_release(self):
        r={'aio_commit':'a'*40,'customer_patch_version':7,'source_pins':{},'image_release':'jobbi-home-v1.2.3'}
        refs={'nextcloud':'docker.io/library/nextcloud@sha256:'+'f'*64}
        changed=m.upstream_after(r,{'nextcloud','dashboard'},refs)
        self.assertNotIn('image_release',changed)
        self.assertIsNone(m.installed_tag(changed,'nextcloud'))
        self.assertEqual(m.installed_tag(changed,'dashboard'),r['image_release'])
        self.assertEqual(changed['upstream_image_refs'],refs)
        with self.assertRaises(ValueError):m.upstream_after(r,{'nextcloud'},{'nextcloud':'docker.io/evil/nextcloud@sha256:'+'f'*64})
        restored=m.release_after(changed,{'dashboard','nextcloud'},{'nextcloud'},r['image_release'])
        self.assertNotIn('upstream_image_refs',restored)
        self.assertEqual(restored['image_release'],r['image_release'])
    def test_update_requires_consent(self):
        with patch.object(m,'fetch_manifest') as fetch:
            with self.assertRaises(ValueError):m.apply(Path('/unused'),Path('/unused'),'jobbi-home-v1.2.3',False)
            fetch.assert_not_called()
    def test_no_release_returns_explicit_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            i=Path(tmp);(i/'release.json').write_text(json.dumps(manifest()['compatible'][0]))
            with patch.object(m,'resolve',return_value=i),patch.object(m,'fetch_manifest',return_value=None):
                self.assertEqual(m.check(i)['state'],'no_release')
