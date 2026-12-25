import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch,Mock
import service_preferences as pref
import service_retained as retained

class PreferencesTests(unittest.TestCase):
    def test_only_fixed_choices_and_recipe_compatible(self):
        with tempfile.TemporaryDirectory() as root:
            i=Path(root);(i/'deployment').mkdir()
            f=i/'deployment'/'compose.yaml'
            f.write_text('environment: {ND_SCANSCHEDULE: 1h}')
            with self.assertRaises(ValueError):pref.recipe(i,'music')
            f.write_text('ND_SCANNER_SCHEDULE: "${JOBBI_MUSIC_SCAN_SCHEDULE:-1h}"')
            self.assertEqual(pref.recipe(i,'music')[0],'navidrome')
            self.assertEqual(pref.recipe(i,'music')[3],'1h')
            f.write_text('ND_SCANNER_SCHEDULE: "${JOBBI_MUSIC_SCAN_SCHEDULE:-@every 5m}"')
            self.assertEqual(pref.recipe(i,'music')[3],'@every 5m')
            self.assertIn('@every 5m',pref.recipe(i,'music')[4])
            for x in ['0','${PASSWORD}','1h\nSECRET=test',{},None]:
                with self.assertRaises(ValueError):pref.configure(i,'music',x)
            with self.assertRaises(ValueError):pref.select('dashboard','1h')

    def test_no_recreate_when_live_image_or_unrelated_containers_changed(self):
        with tempfile.TemporaryDirectory() as root:
            i=Path(root);(i/'.env').write_text('COMPOSE_PROFILES=music\nBIND_IP=127.0.0.1\nJOBBI_MUSIC_SCAN_SCHEDULE=1h\n')
            (i/'.env').chmod(0o600)
            previous=(i/'.env').read_text()
            state={'schema':1,'group':'app-preference','app':'music','old':previous,
                   'new':pref.patched(previous,'JOBBI_MUSIC_SCAN_SCHEDULE','6h'),
                   'image':'sha256:'+'a'*64,'mounts':[],'others':{'dashboard':['b'*64,True]}}
            with patch.object(pref,'recipe',return_value=pref.PREFERENCES['music']),patch.object(pref,'rows',return_value={'navidrome':{'id':'c'*64},'dashboard':{'id':'d'*64,'running':True}}),patch.object(pref,'execute') as execute:
                with self.assertRaises(ValueError):pref.apply(i,state)
                execute.assert_not_called()
            self.assertEqual((i/'.env').read_text(),previous)
            with patch.object(pref,'recipe',return_value=pref.PREFERENCES['music']),patch.object(pref,'rows',return_value={'navidrome':{'id':'c'*64},'dashboard':{'id':'b'*64,'running':True}}),patch.object(pref,'container_details',return_value=({},'sha256:'+'d'*64,[],[])),patch.object(pref,'execute') as execute:
                with self.assertRaises(ValueError):pref.apply(i,state)
                execute.assert_not_called()
            self.assertEqual((i/'.env').read_text(),previous)

    def test_recreate_is_scoped_and_recovery_restores_previous_environment(self):
        with tempfile.TemporaryDirectory() as root:
            i=Path(root);f=i/'.env'
            old='COMPOSE_PROJECT_NAME=jobbi-test\nCOMPOSE_PROFILES=photos\nBIND_IP=127.0.0.1\nJOBBI_PHOTO_LOG_LEVEL=log\nPRIVATE_PASSWORD=secret\n'
            new=pref.patched(old,'JOBBI_PHOTO_LOG_LEVEL','warn')
            f.write_text(old);f.chmod(0o600)
            state={'schema':1,'group':'app-preference','app':'photos','old':old,'new':new,'image':'sha256:'+'a'*64,'mounts':[],'others':{'dashboard':['b'*64,True]}}
            def definitions(_):
                return {'immich-server':{'environment':{'IMMICH_LOG_LEVEL':pref._env_lines(f.read_text())['JOBBI_PHOTO_LOG_LEVEL']}}}
            with patch.object(pref,'recipe',return_value=pref.PREFERENCES['photos']),patch.object(pref,'rows',return_value={'immich-server':{'id':'c'*64},'dashboard':{'id':'b'*64,'running':True}}),patch.object(pref,'container_details',return_value=({},state['image'],[],[])),patch.object(pref,'definitions',side_effect=definitions),patch.object(pref,'local_image',return_value=state['image']),patch.object(pref,'verify') as verify,patch.object(pref,'execute') as execute:
                pref.apply(i,state)
                self.assertEqual(f.read_text(),new)
                execute.assert_called_once_with(i,'up','-d','--no-deps','--force-recreate','--no-build','--pull','never','immich-server',timeout=240)
                self.assertEqual(verify.call_args.args[-1],'warn')
                pref.apply(i,state,restore=True)
                self.assertEqual(f.read_text(),old)
                self.assertEqual(verify.call_args.args[-1],'log')

    def test_failed_rollback_leaves_private_journal(self):
        with tempfile.TemporaryDirectory() as root:
            i=Path(root);state={'old':'x','new':'y'}
            with patch.object(pref,'env',return_value={}),patch.object(pref,'snapshot',return_value=state),patch.object(pref,'apply',side_effect=[ValueError('change failed'),ValueError('rollback failed')]):
                with self.assertRaises(ValueError):pref.configure(i,'photos','warn')
            journal=i/pref.PENDING
            self.assertEqual(json.loads(journal.read_text()),state)
            self.assertEqual(journal.stat().st_mode&0o777,0o600)

    def test_navidrome_direct_app_probe_avoids_root_redirect(self):
        identity='sha256:'+'a'*64
        row={'id':'b'*64,'running':True,'health':'healthy'}
        response=Mock(status=200)
        response.__enter__=Mock(return_value=response)
        response.__exit__=Mock(return_value=False)
        with patch.object(pref,'definitions',return_value={'navidrome':{'environment':{'ND_SCANNER_SCHEDULE':'1h'}}}),patch.object(pref,'rows',return_value={'navidrome':row}),patch.object(pref,'container_details',return_value=(row,identity,[],['ND_SCANNER_SCHEDULE=1h'])),patch.object(pref,'test',return_value={'state':'login-required'}),patch.object(pref,'opener') as make:
            make.return_value.open.return_value=response
            pref.verify(Path('/fixture'),{'NAV_PORT':'18602','BIND_IP':'127.0.0.1'},'music',identity,[],{},'1h')
            make.return_value.open.assert_called_once_with('http://127.0.0.1:18602/app/',timeout=5)

    def test_immich_only_known_readonly_timezone_mount_can_be_retained(self):
        row={'id':'a'*64,'service':'immich-server'}
        mount={'Type':'bind','Source':'/etc/localtime','Destination':'/etc/localtime','RW':False}
        with patch.object(retained.subprocess,'check_output',return_value=json.dumps([mount])):
            retained.verify_storage(Path('/fixture'),row)
            with self.assertRaises(ValueError):retained.verify_storage(Path('/fixture'),{**row,'service':'dashboard'})
        with patch.object(retained.subprocess,'check_output',return_value=json.dumps([{**mount,'RW':True}])):
            with self.assertRaises(ValueError):retained.verify_storage(Path('/fixture'),row)
