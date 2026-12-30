import json
import contextlib
import threading
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock
import update_center as center
import release_updates as releases

class CenterTests(unittest.TestCase):
    def test_schedule_default_and_toggle_survive_reopen(self):
        with tempfile.TemporaryDirectory() as d:
            a=Path(d)
            self.assertTrue(center.state(a)['enabled'])
            self.assertTrue(center.due(center.state(a), 2*center.MONTH))
            center.preference(a,False)
            self.assertFalse(center.due(center.state(a),3*center.MONTH))
            self.assertEqual((a/center.NAME).stat().st_mode&0o777,0o600)
            with patch.object(center,'check_now') as check:
                self.assertFalse(center.scheduled(a,3*center.MONTH))
                check.assert_not_called()
            center.preference(a,True)
            center.save(a,{**center.state(a),'last_attempt':2*center.MONTH,'last_success':2*center.MONTH,'status':'checked'})
            self.assertFalse(center.due(center.state(a),3*center.MONTH-1))
            self.assertTrue(center.due(center.state(a),3*center.MONTH))
            with self.assertRaises(ValueError): center.preference(a,'false')

    def test_scope_never_starts_disabled_or_stopped(self):
        config={'backend':{'build':{}},'frontend':{'build':{'context':'local'}},
          'db':{'image':'docker.io/library/postgres@sha256:'+'a'*64},
          'disabled':{'build':{'context':'local'}},
          'stopped':{'image':'docker.io/library/alpine@sha256:'+'b'*64},
          'unknown':{'image':'example:latest'}}
        rows=[{'service':k,'running':k!='stopped'} for k in config]
        self.assertEqual(center.refresh_plan(config,rows,{'disabled'}),(['frontend'],['db'],['backend','unknown']))
        config['frontend']['image']='ghcr.io/jobbi/frontend@sha256:'+'f'*64
        self.assertEqual(center.refresh_plan(config,rows,{'disabled'}),([],['db','frontend'],['backend','unknown']))
        with self.assertRaises(ValueError): center.refresh_plan(config,[{'service':'--bad','running':True}],set())

    def test_no_package_does_not_rebuild_frozen_versions_or_backup(self):
        with tempfile.TemporaryDirectory() as d:
            anchor=Path(d)
            with patch.object(center,'resolve',return_value=anchor),patch.object(releases,'pending',return_value=None),patch.object(releases,'fetch_manifest',return_value=None),patch.object(center,'refresh_running') as refresh,patch.object(releases,'groups',return_value=[]),patch.object(center,'running_rows',return_value=[]),patch.object(center,'source_versions',return_value=[]):
                backup=MagicMock()
                self.assertEqual(center.update_all(anchor,backup)['state'],'current')
                backup.assert_not_called()
                refresh.assert_not_called()

    def test_stable_vendor_update_without_jobbi_package(self):
        anchor=Path('/test')
        ref='docker.io/navidrome/navidrome@sha256:'+'a'*64
        groups=[{'id':'music','vendor_state':'available','vendor_candidates':{'navidrome':ref}}]
        with patch.object(center,'resolve',return_value=anchor),patch.object(releases,'pending',return_value=False),patch.object(releases,'fetch_manifest',return_value=None),patch.object(releases,'groups',return_value=groups),patch.object(center,'running_rows',return_value=[{'service':'navidrome'}]),patch.object(center,'source_versions',return_value=[]),patch.object(center,'record_changed_images'),patch.object(center,'stable_vendor_candidates',return_value=({'navidrome':ref},False)),patch.object(releases,'apply',return_value={'state':'complete'}) as apply:
            self.assertEqual(center.update_all(anchor,lambda i:Path('/backup')),{'state':'complete'})
            apply.assert_called_once_with(anchor,Path('/backup'),'upstream',True,group=None,upstream=True,running_only=True,vendor_refs={'navidrome':ref})

    def test_automatic_vendor_plan_preserves_local_build(self):
        groups=[{'vendor_state':'available','vendor_candidates':{'navidrome':'ref','slskd':'ref2'}}]
        with patch.object(center.cutover,'out',return_value=json.dumps({'services':{'navidrome':{'image':'pinned'},'slskd':{'build':{'context':'local'}}}})),patch.object(center.cutover,'ctl'):
            self.assertEqual(center.stable_vendor_candidates(Path('/test'),groups),({'navidrome':'ref'},True))

    def test_approved_new_release_continues_to_vendor_updates(self):
        anchor=Path('/test');manifest={'tag':'jobbi-home-v1.2.3'}
        ref='docker.io/library/vaultwarden@sha256:'+'a'*64
        groups=[{'id':'passwords','vendor_state':'available','vendor_candidates':{'vaultwarden':ref}}]
        with patch.object(center,'resolve',return_value=anchor),patch.object(releases,'pending',return_value=None),patch.object(releases,'fetch_manifest',return_value=manifest),patch.object(releases,'plan',return_value={'state':'available'}),patch.object(releases,'groups',return_value=groups),patch.object(center,'source_versions',return_value=[]),patch.object(center,'running_rows',return_value=[{'service':'vaultwarden'}]),patch.object(center,'record_changed_images'),patch.object(center,'stable_vendor_candidates',return_value=({'vaultwarden':ref},False)),patch.object(releases,'apply',return_value={'state':'complete'}) as apply:
            self.assertEqual(center.update_all(anchor,lambda i:Path('/backup'),allow_local_vendor=True),{'state':'complete'})
            self.assertEqual(apply.call_count,2)
            self.assertEqual(apply.call_args_list[0].args,(anchor,Path('/backup'),manifest['tag'],True))
            self.assertTrue(apply.call_args_list[0].kwargs['running_only'])
            self.assertEqual(apply.call_args_list[1].kwargs['vendor_refs'],{'vaultwarden':ref})
            self.assertTrue(apply.call_args_list[1].kwargs['allow_local_vendor'])

    def test_update_date_only_tracks_changed_verified_image(self):
        with tempfile.TemporaryDirectory() as d:
            a=Path(d);old='sha256:'+'a'*64;new='sha256:'+'b'*64
            (a/'image-inventory.json').write_text(json.dumps({'services':{'dashboard':{'id':new},'backend':{'id':old}}}))
            with patch.object(center,'resolve',return_value=a),patch.object(center.time,'time',return_value=100):
                center.record_changed_images(a,{'dashboard':old,'backend':old})
            groups=center.group_update_dates(a,[{'id':'home','services':['dashboard']},{'id':'movies','services':['backend']}],center.state(a))
            self.assertEqual(groups[0]['last_updated'],100)
            self.assertIsNone(groups[1]['last_updated'])

    def test_check_without_feed_caches_sources_and_vendor_results(self):
        with tempfile.TemporaryDirectory() as d:
            a=Path(d)
            (a/'release.json').write_text(json.dumps({'aio_commit':'a'*40,'source_pins':{}}))
            rows=[{'service':'backend','running':True},{'service':'stopped','running':False}]
            with patch.object(center,'resolve',return_value=a),patch.object(center.cutover,'snapshot',return_value=rows),patch.object(center,'denied_services',return_value=set()),patch.object(releases,'fetch_manifest',return_value=None),patch.object(releases,'groups',return_value=[{'id':'movies','vendor_state':'current'}]) as groups,patch.object(center,'source_versions',return_value=[]):
                result=center.check_now(a,center.MONTH)
                self.assertEqual(result['plan']['state'],'no_release')
                self.assertEqual(result['running'],1)
                self.assertEqual(result['last_success'],center.MONTH)
                groups.assert_called_once_with(a,None,running_only=True)
                self.assertFalse(center.due(center.state(a),center.MONTH+1))

    def test_package_managed_source_does_not_report_stale_checkout_as_installed(self):
        with tempfile.TemporaryDirectory() as d:
            i=Path(d)
            (i/'release.json').write_text(json.dumps({'source_pins':{'movies':'a'*40},'app_image_releases':{'backend':'jobbi-home-v1.0.1','frontend':'jobbi-home-v1.0.1'}}))
            with patch.object(center.subprocess,'check_output') as lookup:
                self.assertEqual(center.source_versions(i,{'backend','frontend'}),[])
                lookup.assert_not_called()

    def test_scheduled_install_requires_explicit_opt_in(self):
        with tempfile.TemporaryDirectory() as d:
            a=Path(d)
            plan={'state':'available','available':'jobbi-home-v1.2.3'}
            with patch.object(center,'storage_busy',return_value=False),patch('owner_recovery.operation_lock',return_value=contextlib.nullcontext()),patch.object(center,'resolve',return_value=a),patch('owner_recovery.destination',return_value=Path('/backup')),patch.object(center,'update_all') as apply,patch.object(releases,'pending',return_value=False):
                with patch.object(center,'check_now',return_value={**center.state(a),'plan':plan}):
                    self.assertTrue(center.scheduled(a,center.MONTH))
                    apply.assert_not_called()
                center.install_preference(a,True)
                with patch.object(center,'check_now',return_value={**center.state(a),'plan':plan}):
                    self.assertTrue(center.scheduled(a,center.MONTH))
                    apply.assert_called_once();self.assertEqual(apply.call_args.args[0],a)

    def test_update_job_does_not_wait_for_browser_request(self):
        with tempfile.TemporaryDirectory() as d:
            a=Path(d);started=threading.Event();finish=threading.Event();done=threading.Event()
            def work(*args,**kwargs):
                started.set()
                finish.wait(5)
                done.set()
            with patch.object(center,'storage_busy',return_value=False),patch('owner_recovery.operation_lock',return_value=contextlib.nullcontext()),patch.object(releases,'write_job'),patch.object(releases,'job',return_value={'state':'queued'}),patch.object(center,'update_all',side_effect=work),patch.object(center,'check_now'),patch.object(releases,'pending',return_value=False):
                result=center.launch(a,lambda i:None)
                self.assertTrue(result['running'])
                self.assertTrue(started.wait(2))
                self.assertFalse(done.is_set())
                finish.set()
                self.assertTrue(done.wait(2))

if __name__=='__main__':unittest.main()
