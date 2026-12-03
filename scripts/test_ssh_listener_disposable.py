#!/usr/bin/env python3
"""Real loopback support listener test. Run only on disposable CI as root."""
import os,pwd,json,subprocess,tempfile,unittest
from pathlib import Path
import provision_ssh_support as p
def run(*args,**kwargs):
    return subprocess.run(args,check=True,timeout=30,stdout=subprocess.PIPE,stderr=subprocess.PIPE,**kwargs)
class Tests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get('GITHUB_ACTIONS')=='true' and os.environ.get('JOBBI_SSH_DISPOSABLE')=='yes' and os.geteuid()==0,'Dedicated disposable runner only')
    def test_actual_listener(self):
        self.assertFalse(p.ROOT.exists() or p.UNIT.exists())
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);identity=root/'tech';unknown=root/'unknown'
            for key in (identity,unknown):run('/usr/bin/ssh-keygen','-q','-t','ed25519','-N','','-f',str(key))
            host=p.ensure_host()
            try:
                p.install_listener(identity.with_suffix('.pub').read_text())
                known=root/'known_hosts';known.write_text('[127.0.0.1]:17995 '+host+'\n')
                def ssh(key):
                    return ['/usr/bin/ssh','-F','/dev/null','-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(known),'-o','ConnectTimeout=5','-p','17995','-i',str(key),'jobbi-support@127.0.0.1','echo fixture-arbitrary-command']
                result=run(*ssh(identity))
                self.assertIn(b'JobbiSoft temporary support connection established',result.stdout)
                self.assertNotIn(b'fixture-arbitrary-command',result.stdout)
                denied=subprocess.run(ssh(unknown),stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=10)
                self.assertNotEqual(denied.returncode,0)
                u=pwd.getpwnam(p.USER);self.assertNotEqual(u.pw_uid,0);self.assertEqual(set(os.getgrouplist(p.USER,u.pw_gid)),{u.pw_gid})
                listeners=run('/usr/bin/ss','-ltn').stdout.decode()
                self.assertIn('127.0.0.1:17995',listeners);self.assertNotIn('0.0.0.0:17995',listeners)
            finally:subprocess.run(['/usr/bin/systemctl','stop',p.UNIT.name],check=False)
if __name__=='__main__':unittest.main()
