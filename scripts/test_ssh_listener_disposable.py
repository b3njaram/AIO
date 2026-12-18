#!/usr/bin/env python3
"""Real loopback support listener test. Run only on disposable CI as root."""
import os,pwd,json,subprocess,tempfile,unittest,sys,select
from pathlib import Path
import provision_ssh_support as p
def run(*args,**kwargs):
    try:
        return subprocess.run(args,check=True,timeout=30,stdout=subprocess.PIPE,stderr=subprocess.PIPE,**kwargs)
    except (subprocess.TimeoutExpired,subprocess.CalledProcessError) as exc:
        for stream in (exc.stdout,exc.stderr):
            if stream:print(stream.decode(errors='replace'),file=sys.stderr)
        raise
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
                    return ['/usr/bin/ssh','-v','-n','-F','/dev/null','-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(known),'-o','ConnectTimeout=5','-p','17995','-i',str(key),'jobbi-support@127.0.0.1','echo fixture-arbitrary-command']
                result=run(*ssh(identity))
                self.assertIn(b'JobbiSoft temporary support connection established',result.stdout)
                self.assertNotIn(b'fixture-arbitrary-command',result.stdout)
                denied=subprocess.run(ssh(unknown),stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=10)
                self.assertNotEqual(denied.returncode,0)
                u=pwd.getpwnam(p.USER);self.assertNotEqual(u.pw_uid,0);self.assertEqual(set(os.getgrouplist(p.USER,u.pw_gid)),{u.pw_gid})
                # Exercise the real administrative policy with the same pinned host
                # and device-specific key. Only the outbound worker is substituted:
                # the CI runner has no customer Fleet credential or Cloudflare route.
                from unittest.mock import patch
                import standing_support as standing
                original_system=standing.system
                def system(*args,**kwargs):
                    if args[-1]==standing.UNIT.name and args[0] in ('enable','disable'):
                        return subprocess.CompletedProcess(args,0)
                    return original_system(*args,**kwargs)
                # Hosted disposable runners ship a root-owned 0644 sudoers
                # fixture that visudo flags. Normalize ONLY that CI fixture;
                # the production enable path continues to require visudo -c.
                runner_policy=Path('/etc/sudoers.d/runner')
                if runner_policy.exists():
                    import stat
                    st=runner_policy.lstat()
                    self.assertTrue(stat.S_ISREG(st.st_mode) and st.st_uid==0 and not st.st_mode&0o022)
                    runner_policy.chmod(0o440)
                owner=pwd.getpwnam('runner')
                with patch.object(standing,'validate_local',return_value=owner),patch.object(standing,'CHECKOUT',Path(__file__).resolve().parents[1]),patch.object(standing,'system',side_effect=system):
                    active=None
                    try:
                        standing.enable()
                        self.assertTrue(standing.enabled())
                        self.assertIn('Restart=on-failure',standing.UNIT.read_text())
                        self.assertIn('WantedBy=multi-user.target',standing.UNIT.read_text())
                        admin=ssh(identity)
                        admin[-1]='sudo -n /usr/bin/id -u'
                        self.assertEqual(run(*admin).stdout.strip(),b'0')
                        denied=subprocess.run(ssh(unknown),stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=10)
                        self.assertNotEqual(denied.returncode,0)
                        self.assertIn(b'fixture-arbitrary-command',run(*ssh(identity)).stdout)
                        # The exact signed package delivery uses SFTP.
                        transfer=root/'upload';transfer.write_text('fixture')
                        remote='/tmp/jobbi-standing-ci-'+str(os.getpid())
                        sftp=['/usr/bin/sftp','-b','-','-F','/dev/null','-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(known),'-P','17995','-i',str(identity),'jobbi-support@127.0.0.1']
                        run(*sftp,input=('put '+str(transfer)+' '+remote+'\nrm '+remote+'\n').encode())
                        # Revocation must close an already connected administrative
                        # session, not just prevent future privileged logins.
                        session=ssh(identity)
                        session[-1]='echo jobbi-session-ready; exec sleep 120'
                        active=subprocess.Popen(session,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
                        self.assertTrue(select.select([active.stdout],[],[],10)[0])
                        self.assertEqual(active.stdout.readline().strip(),b'jobbi-session-ready')
                    finally:
                        try:
                            if standing.enabled():standing.disable()
                            if active is not None:
                                active.communicate(timeout=10)
                                self.assertNotEqual(active.returncode,0)
                        finally:
                            if active is not None and active.poll() is None:
                                active.kill();active.communicate(timeout=5)
                self.assertFalse(standing.enabled())
                self.assertFalse(standing.SUDO.exists())
                self.assertEqual(pwd.getpwnam(p.USER).pw_shell,str(p.ROOT/'support-shell'))
                diagnostic=run(*ssh(identity)).stdout
                self.assertIn(b'JobbiSoft temporary support connection established',diagnostic)
                self.assertNotIn(b'fixture-arbitrary-command',diagnostic)
                denied=subprocess.run(ssh(unknown),stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=10)
                self.assertNotEqual(denied.returncode,0)
                listeners=run('/usr/bin/ss','-ltn').stdout.decode()
                self.assertIn('127.0.0.1:17995',listeners);self.assertNotIn('0.0.0.0:17995',listeners)
            except BaseException:
                subprocess.run(['/usr/bin/journalctl','-u',p.UNIT.name,'-u','systemd-logind','--no-pager','-n','150'],check=False,timeout=15)
                raise
            finally:subprocess.run(['/usr/bin/systemctl','stop',p.UNIT.name],check=False)
if __name__=='__main__':unittest.main()
