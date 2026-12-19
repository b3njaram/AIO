"""Regression for recovering interrupted online first boot before containers exist."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import install
spec=importlib.util.spec_from_file_location('laptop_first_boot',Path(__file__).with_name('laptop-first-boot.py'))
boot=importlib.util.module_from_spec(spec)
spec.loader.exec_module(boot)

class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name)
        self.instance=root/'laptop-test'
        self.checkpoint=root/'pilot-install-attempt.json'
        self.identity={'revision':'a'*40,'uid':1000,'operator':'owner'}

    def test_resume_preserves_prepared_configuration(self):
        self.assertFalse(boot.recovery_mode(self.instance,self.checkpoint,self.identity))
        self.instance.mkdir()
        (self.instance/'.install-prepared').write_text('1\n')
        (self.instance/'.env').write_text('PASSWORD=keep-me\n')
        self.assertTrue(boot.recovery_mode(self.instance,self.checkpoint,self.identity))
        self.assertEqual((self.instance/'.env').read_text(),'PASSWORD=keep-me\n')
        self.assertEqual(self.checkpoint.stat().st_mode&0o777,0o600)

    def test_partial_preparation_is_archived_not_deleted(self):
        boot.recovery_mode(self.instance,self.checkpoint,self.identity)
        self.instance.mkdir()
        (self.instance/'partial').write_text('retained')
        self.assertFalse(boot.recovery_mode(self.instance,self.checkpoint,self.identity))
        self.assertFalse(self.instance.exists())
        self.assertEqual(next(self.instance.parent.glob('laptop-test-incomplete-*')).joinpath('partial').read_text(),'retained')

    def test_unknown_existing_instance_refused(self):
        self.instance.mkdir()
        with self.assertRaises(ValueError):
            boot.recovery_mode(self.instance,self.checkpoint,self.identity)
        self.assertTrue(self.instance.exists())

    def test_mismatched_root_checkpoint_refused(self):
        boot.recovery_mode(self.instance,self.checkpoint,self.identity)
        with self.assertRaises(ValueError):
            boot.recovery_mode(self.instance,self.checkpoint,{**self.identity,'revision':'b'*40})

    def test_resume_validates_release_and_configuration(self):
        self.instance.mkdir()
        (self.instance/'.install-prepared').write_text('1\n')
        (self.instance/'release.json').write_text(json.dumps(self.identity))
        (self.instance/'.env').write_text('BIND_IP=127.0.0.1\nPASSWORD=keep-me\n')
        install.validate_prepared(self.instance,self.identity,{'BIND_IP':'127.0.0.1'})
        with self.assertRaises(ValueError):
            install.validate_prepared(self.instance,self.identity,{'BIND_IP':'192.168.1.1'})
        with self.assertRaises(ValueError):
            install.validate_prepared(self.instance,{}, {'BIND_IP':'127.0.0.1'})
        (self.instance/'.install-prepared').unlink()
        with self.assertRaises(ValueError):
            install.validate_prepared(self.instance,self.identity,{'BIND_IP':'127.0.0.1'})

    def test_failed_build_never_creates_resources_and_retains_marker(self):
        import subprocess
        self.instance.mkdir()
        (self.instance/'.install-prepared').write_text('1\n')
        with patch.object(install,'run_network',side_effect=subprocess.CalledProcessError(1,['build'])) as network, patch.object(install,'initialize_music_stats') as initialize:
            with self.assertRaises(subprocess.CalledProcessError):
                install.start_online(self.instance,{'music'})
            self.assertEqual(network.call_args.args[0][-1],'build')
            self.assertEqual(network.call_count,1)
            initialize.assert_not_called()
        self.assertTrue((self.instance/'.install-prepared').exists())

    def test_successful_build_and_init_order(self):
        self.instance.mkdir()
        (self.instance/'.install-prepared').write_text('1\n')
        calls=[]
        with patch.object(install,'run_network',side_effect=lambda cmd,**kw:calls.append(cmd[3:])), patch.object(install,'initialize_task_storage',side_effect=lambda i:calls.append('tasks')), patch.object(install,'initialize_music_stats',side_effect=lambda i:calls.append('music')), patch.object(install,'run',side_effect=lambda *cmd:calls.append(cmd[3:])):
            install.start_online(self.instance,{'tasks','music'})
        self.assertEqual(calls,[['build'],['create','--no-build'],'tasks','music',['up','-d','--no-build'],('ps',)])
        self.assertFalse((self.instance/'.install-prepared').exists())

if __name__=='__main__':
    unittest.main()
