import importlib.util,subprocess,unittest
from pathlib import Path
spec=importlib.util.spec_from_file_location('laptop_iso',Path(__file__).with_name('make-laptop-iso.py'));m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class Tests(unittest.TestCase):
    def test_interactive_no_disk_selection_or_credentials(self):
        cfg=m.config('a'*40)['autoinstall']
        self.assertEqual(cfg['interactive-sections'],['storage','identity'])
        self.assertNotIn('storage',cfg);self.assertNotIn('identity',cfg)
        self.assertTrue(cfg['ssh']['install-server'])
        self.assertTrue(cfg['ssh']['allow-pw'])
        self.assertNotIn('authorized-keys',cfg['ssh'])
        self.assertIn('a'*40,str(cfg))
        self.assertNotIn('password_hash',str(cfg))
    def test_serial_marker_is_best_effort(self):
        cmd=m.config('a'*40)['autoinstall']['early-commands'][0]
        self.assertIn('timeout --kill-after=1s 3s',cmd)
        self.assertIn('JOBBI_RC_INSTALLER_READY',cmd)
        for path in ('/dev/null','/dev/full','/nonexistent-jobbi-serial'):
            with self.subTest(path=path):
                subprocess.run(['sh','-c',cmd.replace('/dev/ttyS0',path)],check=True,timeout=6)
    def test_launcher_uses_single_root_controlled_revision(self):
        for rev in ('a'*40,'b'*40):
            files=m.config(rev)['autoinstall']['user-data']['write_files']
            contents={f['path']:f for f in files}
            pin=contents['/etc/jobbi/pilot-revision']
            launcher=contents['/usr/local/sbin/jobbi-laptop-first-boot']['content']
            self.assertEqual(pin['content'],rev+'\n')
            self.assertEqual(pin['owner'],'root:root')
            self.assertEqual(pin['permissions'],'0644')
            self.assertNotIn(rev,launcher)
            self.assertIn('revision=$(cat "$revision_file")',launcher)
            self.assertIn('origin "$revision"',launcher)
            self.assertIn('HEAD)" = "$revision"',launcher)
            subprocess.run(['bash','-n'],input=launcher,text=True,check=True)
    def test_git_fetch_retries_are_bounded_and_resume(self):
        launcher=next(f['content'] for f in m.config('a'*40)['autoinstall']['user-data']['write_files'] if f['path'].endswith('jobbi-laptop-first-boot'))
        retry=launcher[launcher.index(' export GIT_TERMINAL_PROMPT'):launcher.index(' test "$(git -C "$root" rev-parse --verify FETCH_HEAD)')]
        for failures,expected in ((2,0),(9,1)):
            mock='set -euo pipefail\nroot=/fixture\nrevision='+'a'*40+'\ncount=0\ntimeout(){ count=$((count+1)); (( count > '+str(failures)+' )); }\nsleep(){ :; }\n'
            result=subprocess.run(['bash','-c',mock+retry+'\necho "$count"'],capture_output=True,text=True)
            self.assertEqual(result.returncode,expected)
            if expected==0:self.assertEqual(result.stdout.strip(),'3')
            else:self.assertIn('after six attempts',result.stderr)

    def test_bad_revision(self):
        with self.assertRaises(ValueError):m.config('main')

    def test_installed_disk_check_repairs_only_validated_uefi_target(self):
        import shlex
        cfg=m.config('a'*40)['autoinstall']
        cmd=shlex.split(cfg['late-commands'][-1])
        self.assertEqual(cmd[:2],['bash','-c'])
        self.assertEqual(cmd[2],m.BOOT_CHECK)
        subprocess.run(['bash','-n'],input=cmd[2],text=True,check=True)
        for required in ('mountpoint -q /target','/target/boot/grub/grub.cfg','/target/boot/efi/EFI/ubuntu/shimx64.efi','/target/boot/efi/EFI/ubuntu/grubx64.efi','efibootmgr -v'):
            self.assertIn(required,cmd[2])
        for forbidden in ('mkfs','wipefs','grub-install --force'):
            self.assertNotIn(forbidden,cmd[2])

    def test_fallback_scope_and_signed_loader(self):
        script=m.BOOT_CHECK
        for required in ('rootdisk=$(disks','espdisk=$(disks','refusing installer media','refusing removable target','shimx64.efi:BOOTX64.EFI','grubx64.efi:grubx64.efi','grub.cfg:grub.cfg','conflicting EFI fallback','cmp -s','efibootmgr -c -d "$espdisk" -p "$partnum"'):
            self.assertIn(required,script)
        self.assertLess(script.index('target root and EFI partition'),script.index('mkdir -p "$fallback"'))

    def test_boot_repair_script_single_legacy_branch(self):
        self.assertEqual(m.BOOT_CHECK.count('Jobbi BIOS repair: GRUB installed'),1)
        self.assertIn("grep -Eq '^[1-9][0-9]*$'; then",m.BOOT_CHECK)
        subprocess.run(['bash','-n',str(Path(__file__).with_name('laptop-boot-repair.sh'))],check=True)

    def test_legacy_repair_is_scoped_to_target_disk(self):
        s=m.BOOT_CHECK.rsplit('\nelse\n',1)[1]
        for required in ('findmnt -n -o SOURCE --mountpoint /target','--target /target/boot','refusing USB target','refusing removable target','refusing installer media','21686148-6449-6e6f-744e-656564454649','grub-install --target=i386-pc --recheck "$rootdisk"','parted -s "$rootdisk" disk_set pmbr_boot on'):
            self.assertIn(required,s)
        self.assertLess(s.index('refusing installer media'),s.index('grub-install --target=i386-pc'))
        self.assertNotIn(' --force ',s)
        self.assertNotIn('mkfs',s)
