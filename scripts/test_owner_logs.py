import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import owner_logs as m

class Tests(unittest.TestCase):
    def test_boundaries_and_isolation(self):
        q={'action':'logs','service':'backend','minutes':30,'limit':100}
        instance=Path('/fixture')
        with patch.object(m,'env',return_value={'APP_PASSWORD':'fixture-secret'}), patch.object(m,'snapshot',return_value=[{'service':'backend','id':'a'*64}]), patch.object(m,'capture',return_value=('2026-12-03T18:00:00Z INFO ready\n2026-12-03T18:00:01Z ERROR fixture-secret\n',False)) as capture:
            for bad in ({'service':'--follow'},{'service':'other'},{'minutes':True},{'minutes':9999},{'limit':10000},{'extra':1}):
                with self.assertRaises(ValueError):m.read(instance,{**q,**bad})
            capture.assert_not_called()
            result=m.read(instance,q)
            self.assertEqual(capture.call_args.args[0],['docker','logs','--timestamps','--since','30m','--tail','100','--','a'*64])
            self.assertEqual(result['entries'][0]['message'],'INFO ready')
            self.assertNotIn('fixture-secret',str(result))
            m.read(instance,{**q,'service':'host-docker'})
            self.assertEqual(capture.call_args.args[0][-1],'docker.service')
            self.assertNotIn('sudo',capture.call_args.args[0])

    def test_redaction_and_line_limit(self):
        prefix='2026-12-03T18:00:00Z '
        raw='\n'.join(prefix+x for x in ['WARN password = hunter2','info https://a.example/?key=private','INFO opaque-credential','INFO \x1b[31mhello','INFO -----BEGIN PRIVATE KEY-----','sensitive-material','-----END PRIVATE KEY-----','INFO '+('x'*4000)])
        entries=m.rows(raw,('opaque-credential',),100)
        self.assertEqual(entries[0]['level'],'warning')
        text=str(entries)
        for secret in ('hunter2','a.example','opaque-credential','sensitive-material','\x1b'):
            self.assertNotIn(secret,text)
        self.assertIn('hello',text)
        self.assertLessEqual(len(entries[-1]['message']),m.MAX_LINE+1)
        self.assertEqual(len(m.rows(raw,(),1)),1)
        self.assertEqual(m.rows('unframed secret',(),100),[])

    def test_capture_bounded_and_timeout(self):
        out,truncated=m.capture([sys.executable,'-c',"print('x'*10000);print('last')"],maximum=128)
        self.assertTrue(truncated)
        self.assertEqual(out,'last\n')
        with self.assertRaises(subprocess.TimeoutExpired):
            m.capture([sys.executable,'-c','import time; time.sleep(10)'],timeout=.1)
        with self.assertRaises(ValueError):
            m.capture([sys.executable,'-c','raise SystemExit(1)'])
