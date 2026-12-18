import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
import service_disabled as disabled


class DisabledGuardTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('docker'), 'Docker Compose is unavailable')
    def test_ctl_activates_instance_profiles_from_private_env_file(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            i = Path(tmp)
            deployment = i / 'deployment'
            deployment.mkdir()
            (i / '.env').write_text(
                f'INSTANCE_DIR={i}\nCOMPOSE_PROJECT_NAME=jobbi-profile-test\n'
                f'COMPOSE_PROFILES=monitor\nOWNER_UID={os.getuid()}\n'
                f'OWNER_GID={os.getgid()}\nBIND_IP=127.0.0.1\n')
            (deployment / 'compose.yaml').write_text(
                'services:\n'
                '  dashboard:\n'
                '    image: busybox:latest\n'
                '  uptime-kuma:\n'
                '    image: busybox:latest\n'
                '    profiles: [monitor]\n')
            result = subprocess.run(
                ['bash', str(root / 'scripts/ctl.sh'), str(i), 'config', '--format', 'json'],
                check=True, capture_output=True, text=True, timeout=30)
            services = json.loads(result.stdout)['services']
            self.assertEqual(set(services), {'dashboard', 'uptime-kuma'})

    def test_ordinary_stack_start_refuses_incomplete_lifecycle(self):
        root=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            i=Path(tmp);(i/'deployment').mkdir()
            (i/'.env').write_text(f'INSTANCE_DIR={i}\nCOMPOSE_PROJECT_NAME=jobbi-test\nCOMPOSE_PROFILES=monitor\n')
            for journal in ('.service-install-pending.json','.service-provider-pending.json',
                            '.service-route-pending.json','.service-config-pending.json'):
                marker=i/journal;marker.symlink_to(i/'missing')
                for args in (['up','-d'],['start'],['restart'],['up','-d','--no-build','--pull','never'],['--profile','monitor','up','-d','--build'],['up','--detach']):
                    result=subprocess.run(['bash',str(root/'scripts/ctl.sh'),str(i),*args],capture_output=True,text=True,timeout=15)
                    self.assertNotEqual(result.returncode,0)
                    self.assertIn('Interrupted application transaction',result.stderr)
                marker.unlink()
            for args in (['up','-d','--no-build','dashboard'],['start','dashboard'],['config'],['stop','dashboard']):
                disabled.pending_start_guard(args)

    def test_durable_intent_and_target_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            i = Path(tmp)
            disabled.write(i, {'monitor'})
            self.assertEqual(disabled.read(i), {'monitor'})
            self.assertEqual((i / disabled.NAME).stat().st_mode & 0o777, 0o600)
            for args in (['up', '-d'], ['start'], ['restart', 'uptime-kuma'],
                         ['--profile', 'monitor', 'up', '-d', 'uptime-kuma'],
                         ['up', '-d', '--remove-orphans', 'dashboard'], ['run', 'uptime-kuma']):
                with self.subTest(args=args), self.assertRaises(ValueError):
                    disabled.guard(i, args)
            for args in (['up', '-d', '--no-build', '--pull', 'never', 'dashboard'],
                         ['start', 'dashboard', 'vaultwarden'], ['restart', '--timeout', '20', 'dashboard'],
                         ['config'], ['create'], ['stop', 'uptime-kuma']):
                disabled.guard(i, args)
            disabled.write(i, set())
            disabled.guard(i, ['up', '-d'])

    def test_deletion_worker_is_disabled_with_music_and_legacy_remains_recoverable(self):
        with tempfile.TemporaryDirectory() as tmp:
            i=Path(tmp);(i/'deployment').mkdir()
            recipe=i/'deployment/compose.yaml'
            recipe.write_text('services:\n  navidrome:\n    profiles: [music]\n')
            self.assertNotIn('jobbi-quarantine',disabled.group_members(i,'music'))
            recipe.write_text('services:\n  jobbi-quarantine:\n    profiles: [music]\n')
            self.assertIn('jobbi-quarantine',disabled.group_members(i,'music'))
            disabled.write(i,{'music'})
            self.assertIn('jobbi-quarantine',disabled.denied_services(i))
            with self.assertRaises(ValueError):disabled.guard(i,['start','jobbi-quarantine'])
    def test_invalid_or_symlink_record_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            i = Path(tmp)
            (i / disabled.NAME).write_text('{"schema":1,"groups":["home"]}')
            (i / disabled.NAME).chmod(0o600)
            with self.assertRaises(ValueError):
                disabled.guard(i, ['up', '-d'])
            (i / disabled.NAME).unlink()
            (i / disabled.NAME).symlink_to(i / 'missing')
            with self.assertRaises(OSError):
                disabled.guard(i, ['up', '-d'])

    def test_selective_start_and_readiness(self):
        with tempfile.TemporaryDirectory() as tmp:
            i = Path(tmp)
            disabled.write(i, {'monitor'})
            config={'services':{'dashboard':{}, 'uptime-kuma':{}, 'vaultwarden':{}}}
            self.assertEqual(disabled.enabled_targets(i,config), ['dashboard','vaultwarden'])
            rows=[{'service':'dashboard','running':True,'health':'healthy'},
                  {'service':'uptime-kuma','running':False,'health':'none'}]
            self.assertTrue(disabled.ready(i,rows))
            rows[1]['running']=True
            self.assertFalse(disabled.ready(i,rows))
            config['services']['dashboard']['depends_on']={'uptime-kuma':{}}
            with self.assertRaises(ValueError):disabled.enabled_targets(i,config)

