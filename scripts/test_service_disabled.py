import tempfile
import unittest
from pathlib import Path
import service_disabled as disabled


class DisabledGuardTests(unittest.TestCase):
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
