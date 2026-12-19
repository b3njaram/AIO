import os, subprocess, unittest
from provisioning_retry import transient_failure, run_network

class ProvisioningRetryTests(unittest.TestCase):
    def test_actual_registry_failure(self):
        self.assertTrue(transient_failure('failed to copy: unexpected status from GET request to https://ghcr.io/v2/example/blobs/sha256:abc: 429 Too Many Requests'))
    def test_npm_reset_from_reported_install_failure(self):
        output=('#41 57.59 npm error code ECONNRESET\n'
                '#41 57.59 npm error syscall read\n'
                '#41 57.59 npm error network Invalid response body while trying to fetch https://registry.npmjs.org/@playwright%2ftest: read ECONNRESET\n'
                'failed to solve: process npm install --omit=dev did not complete successfully: exit code 1')
        self.assertTrue(transient_failure(output))
        self.assertFalse(transient_failure(output+'\nnpm error code EINTEGRITY'))
        responses=iter([(1,output),(0,'ok')])
        delays=[]; progress=[]
        run_network(['docker','compose','build'],phase='Compose build',delays=(1,),attempt=lambda c,e: next(responses),sleep=delays.append,on_retry=progress.append)
        self.assertEqual(delays,[1])
        self.assertIn('retry 1/1',progress[0])
    def test_temporary_network(self):
        for s in ('HTTP status 503','TLS handshake timeout','connection reset by peer','failed to send write: EOF','temporary failure resolving packages.example','RPC failed; curl 56'):
            self.assertTrue(transient_failure(s),s)
    def test_permanent_errors_are_not_retried(self):
        for s in ('digest mismatch','401 unauthorized','no space left on device','x509: certificate has expired','manifest unknown','address already in use','invalid reference format','no matching manifest','permission denied','compiler exit code 1'):
            self.assertFalse(transient_failure('429 previous warning\n'+s) if s!='compiler exit code 1' else transient_failure(s),s)
    def test_retries_same_command_and_retains_serial_limit(self):
        responses=iter([(1,'429 Too Many Requests'),(1,'connection reset by peer'),(0,'ok')])
        calls=[]; sleeps=[]; progress=[]
        def attempt(command,env):
            calls.append((list(command),env['COMPOSE_PARALLEL_LIMIT']))
            return next(responses)
        cmd=['bash','ctl.sh','/instance','create','--build']
        run_network(cmd,phase='build',on_retry=progress.append,delays=(1,2,4),attempt=attempt,sleep=sleeps.append)
        self.assertEqual(calls,[(cmd,'1')]*3)
        self.assertEqual(sleeps,[1,2]);self.assertEqual(len(progress),2)
    def test_exhaustion_and_permanent_failure(self):
        for output,expected in [('429 Too Many Requests',3),('digest mismatch',1)]:
            calls=[]
            def attempt(command,env):
                calls.append(command)
                return 1,output
            with self.assertRaises(subprocess.CalledProcessError):
                run_network(['docker','pull','pinned'],phase='pull',delays=(1,2),attempt=attempt,sleep=lambda n:None)
            self.assertEqual(len(calls),expected)

