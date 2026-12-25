import contextlib
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('nextcloud_maintenance',Path(__file__).with_name('nextcloud-maintenance.py'))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

class Tests(unittest.TestCase):
    def test_only_runs_enabled_healthy_configured_nextcloud(self):
        with tempfile.TemporaryDirectory() as d:
            i=Path(d)
            with patch.object(m,'operation_lock',return_value=contextlib.nullcontext()),patch.object(m,'busy',return_value=False),patch.object(m.release_updates,'pending',return_value=False),patch.object(m,'resolve',return_value=i),patch.object(m.cutover,'lock'),patch.object(m,'denied_services',return_value={'nextcloud'}) as denied,patch.object(m.cutover,'snapshot',return_value=[]) as snapshot,patch.object(m.subprocess,'check_output') as output,patch.object(m.subprocess,'run') as run:
                self.assertEqual(m.run(i),'skipped');output.assert_not_called()
                denied.return_value=set()
                self.assertEqual(m.run(i),'skipped');output.assert_not_called()
                snapshot.return_value=[{'service':'nextcloud','running':True,'health':'healthy'}]
                output.return_value=json.dumps({'installed':True,'maintenance':True,'needsDbUpgrade':False}).encode()
                self.assertEqual(m.run(i),'skipped');run.assert_not_called()
                output.side_effect=[json.dumps({'installed':True,'maintenance':False,'needsDbUpgrade':False}).encode(),b'cron\n']
                self.assertEqual(m.run(i),'complete')
                self.assertEqual(run.call_args_list[0].args[0][-1],'background:cron')
                self.assertEqual(run.call_args_list[1].args[0][-2:],['-f','/var/www/html/cron.php'])
                self.assertIn('www-data',run.call_args_list[1].args[0])


    def test_missing_mode_is_initialized_before_read_and_run(self):
        with tempfile.TemporaryDirectory() as d:
            i=Path(d)
            ready={'installed':True,'maintenance':False,'needsDbUpgrade':False}
            commands=[]
            mode=None
            def read(args,**kwargs):
                commands.append(args[-1])
                if args[-1]=='--output=json':return json.dumps(ready).encode()
                if mode is None:
                    raise subprocess.CalledProcessError(1,args)
                return mode.encode()
            def execute(args,**kwargs):
                nonlocal mode
                commands.append(args[-1])
                if args[-1]=='background:cron':mode='cron'
                else:
                    self.assertEqual(mode,'cron')
                    self.assertEqual(args[-1],'/var/www/html/cron.php')
            with patch.object(m,'operation_lock',return_value=contextlib.nullcontext()),patch.object(m,'busy',return_value=False),patch.object(m.release_updates,'pending',return_value=False),patch.object(m,'resolve',return_value=i),patch.object(m.cutover,'lock'),patch.object(m,'denied_services',return_value=set()),patch.object(m.cutover,'snapshot',return_value=[{'service':'nextcloud','running':True,'health':'healthy'}]),patch.object(m.subprocess,'check_output',side_effect=read),patch.object(m.subprocess,'run',side_effect=execute):
                self.assertEqual(m.run(i),'complete')
                self.assertEqual(commands,['--output=json','background:cron','backgroundjobs_mode','/var/www/html/cron.php'])
                # Repeat on an already initialized installation.
                self.assertEqual(m.run(i),'complete')

    def test_reports_fixed_stage_without_command_details(self):
        reasons=[]
        with self.assertRaises(subprocess.CalledProcessError):
            with m.phase('execute background jobs',reasons.append):
                raise subprocess.CalledProcessError(1,['private-command','private-value'])
        self.assertEqual(reasons,['Nextcloud maintenance: execute background jobs failed (exit 1)'])
