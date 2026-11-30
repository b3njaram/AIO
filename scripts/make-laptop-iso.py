#!/usr/bin/env python3
"""Build a reusable, no-secret connected laptop pilot ISO; does not flash devices."""
import argparse,hashlib,importlib.util,json,re,shlex,subprocess,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('usb',ROOT/'scripts/make-install-usb.py');usb=importlib.util.module_from_spec(spec);spec.loader.exec_module(usb)
BOOT_CHECK="set -eu\n# The installer must have mounted the selected target, not the USB filesystem.\nmountpoint -q /target || { echo 'Jobbi boot check: target root is not mounted' >&2; exit 1; }\ntest -s /target/boot/grub/grub.cfg || { echo 'Jobbi boot check: installed GRUB configuration missing' >&2; exit 1; }\nfound=false\nfor kernel in /target/boot/vmlinuz-*; do\n    if [ -s \"$kernel\" ] && [ -s \"/target/boot/initrd.img-${kernel##*/vmlinuz-}\" ]; then found=true; break; fi\ndone\n[ \"$found\" = true ] || { echo 'Jobbi boot check: installed kernel/initramfs missing' >&2; exit 1; }\nif [ -d /sys/firmware/efi ]; then\n    mountpoint -q /target/boot/efi || { echo 'Jobbi boot check: target EFI partition not mounted' >&2; exit 1; }\n    [ \"$(findmnt -n -o FSTYPE --mountpoint /target/boot/efi)\" = vfat ] || { echo 'Jobbi boot check: target EFI partition not FAT' >&2; exit 1; }\n    test -s /target/boot/efi/EFI/ubuntu/shimx64.efi || { echo 'Jobbi boot check: Ubuntu EFI shim missing' >&2; exit 1; }\n    test -s /target/boot/efi/EFI/ubuntu/grubx64.efi || { echo 'Jobbi boot check: Ubuntu EFI GRUB missing' >&2; exit 1; }\n    # Only modify the mounted ESP belonging to the installed root disk.\n    rootdev=$(findmnt -n -o SOURCE --mountpoint /target)\n    espdev=$(findmnt -n -o SOURCE --mountpoint /target/boot/efi)\n    disks() { lsblk -s -n -r -p -o NAME,TYPE \"$1\" | awk '$2==\"disk\"{print $1}' | sort -u; }\n    rootdisk=$(disks \"$rootdev\")\n    espdisk=$(disks \"$espdev\")\n    [ -n \"$rootdisk\" ] && [ \"$rootdisk\" = \"$espdisk\" ] && [ \"$(printf '%s\\n' \"$rootdisk\" | wc -l)\" -eq 1 ] || { echo 'Jobbi boot repair: target root and EFI partition must be on the same single disk' >&2; exit 1; }\n    [ \"$(lsblk -dn -o RM \"$espdisk\" | tr -d ' ')\" = 0 ] || { echo 'Jobbi boot repair: refusing removable target' >&2; exit 1; }\n    # Avoid writing to the booted installer medium.\n    media=$(findmnt -n -o SOURCE --mountpoint /cdrom || true)\n    if [ -b \"$media\" ] && [ \"$(disks \"$media\")\" = \"$espdisk\" ]; then\n        echo 'Jobbi boot repair: refusing installer media' >&2; exit 1\n    fi\n    # Copy the installed Ubuntu signed shim and GRUB into the standard fallback\n    # path. Retain original Ubuntu entry and preserve unrelated EFI loaders.\n    ubuntu=/target/boot/efi/EFI/ubuntu\n    fallback=/target/boot/efi/EFI/BOOT\n    test -s \"$ubuntu/grub.cfg\"\n    test -s \"$ubuntu/shimx64.efi\"\n    test -s \"$ubuntu/grubx64.efi\"\n    mkdir -p \"$fallback\"\n    for pair in 'shimx64.efi:BOOTX64.EFI' 'grubx64.efi:grubx64.efi' 'grub.cfg:grub.cfg' 'mmx64.efi:mmx64.efi'; do\n        src=$ubuntu/${pair%:*}\n        dst=$fallback/${pair#*:}\n        if [ ! -s \"$src\" ]; then\n            [ \"${pair%:*}\" = mmx64.efi ] && continue\n            exit 1\n        fi\n        if [ -e \"$dst\" ] && ! cmp -s \"$src\" \"$dst\"; then\n            # The guided install may reuse an ESP. Never clobber a different OS's fallback.\n            echo \"Jobbi boot repair: conflicting EFI fallback file $dst; review selected disk\" >&2; exit 1\n        fi\n    done\n    for pair in 'shimx64.efi:BOOTX64.EFI' 'grubx64.efi:grubx64.efi' 'grub.cfg:grub.cfg' 'mmx64.efi:mmx64.efi'; do\n        src=$ubuntu/${pair%:*}\n        dst=$fallback/${pair#*:}\n        [ -s \"$src\" ] || continue\n        if [ ! -e \"$dst\" ]; then cp \"$src\" \"$dst\"; fi\n        cmp -s \"$src\" \"$dst\"\n    done\n    sync -f \"$fallback\"\n    # If the installer failed to register Ubuntu, try the exact ESP's partition\n    # number. A firmware refusing writes still has the standard fallback path.\n    if command -v efibootmgr >/dev/null; then\n        partuuid=$(lsblk -dn -o PARTUUID \"$espdev\" | tr -d ' ')\n        partnum=$(cat \"/sys/class/block/$(basename \"$(readlink -f \"$espdev\")\")/partition\" 2>/dev/null || true)\n        if [ -n \"$partuuid\" ] && printf '%s' \"$partnum\" | grep -Eq '^[1-9][0-9]*\nelse\n    echo 'Jobbi boot check: BIOS target kernel and GRUB configuration present; disk boot still requires verification'\nfi; then\n            if ! efibootmgr -v 2>/dev/null | grep -iF \"$partuuid\" | grep -qiF '\\EFI\\ubuntu\\shimx64.efi'; then\n                efibootmgr -c -d \"$espdisk\" -p \"$partnum\" -L ubuntu -l '\\EFI\\ubuntu\\shimx64.efi' || echo 'Jobbi: NVRAM write unavailable; signed EFI fallback installed' >&2\n            fi\n        fi\n        efibootmgr -v || true\n    fi\n    echo 'Jobbi boot repair: installed signed UEFI fallback on target disk'\nelse\n    echo 'Jobbi boot check: BIOS target kernel and GRUB configuration present; disk boot still requires verification'\nfi"

def config(commit):
    if not re.fullmatch('[a-f0-9]{40}',commit):raise ValueError('Exact reviewed commit required')
    boot="""#!/bin/bash
set -euo pipefail
umask 022
root=/opt/jobbi-aio
revision_file=/etc/jobbi/pilot-revision
test -f "$revision_file" && test ! -L "$revision_file"
test "$(stat -c %u "$revision_file")" = 0
mode=$(stat -c %a "$revision_file")
(( (8#$mode & 022) == 0 ))
revision=$(cat "$revision_file")
[[ "$revision" =~ ^[a-f0-9]{40}$ ]]
test ! -e "$root" || test -d "$root/.git"
if [[ ! -d "$root/.git" ]]; then
 git init "$root"
 git -C "$root" remote add origin https://github.com/b3njaram/AIO.git
fi
test "$(git -C "$root" remote get-url origin)" = https://github.com/b3njaram/AIO.git
if ! git -C "$root" rev-parse --verify HEAD >/dev/null 2>&1; then
 git -C "$root" fetch --depth 1 origin "$revision"
 git -C "$root" checkout --detach FETCH_HEAD
fi
test "$(git -C "$root" rev-parse HEAD)" = "$revision"
exec python3 "$root/scripts/laptop-first-boot.py"
"""
    unit='[Unit]\nDescription=Jobbi connected laptop first boot\nWants=network-online.target\nAfter=network-online.target docker.service cloud-final.service\nRequires=docker.service\nConditionPathExists=!/var/lib/jobbi/pilot-provisioned\n[Service]\nType=oneshot\nExecStart=/usr/local/sbin/jobbi-laptop-first-boot\nTimeoutStartSec=infinity\nUMask=0077\n[Install]\nWantedBy=multi-user.target\n'
    def f(path,content,permissions='0644'):return dict(path=path,content=content,permissions=permissions,owner='root:root')
    return {'autoinstall':{'version':1,'interactive-sections':['storage','identity'],'early-commands':['if test -c /dev/ttyS0; then timeout --kill-after=1s 3s sh -c "echo JOBBI_RC_INSTALLER_READY > /dev/ttyS0" 2>/dev/null || true; fi'],'ssh':{'install-server':False,'allow-pw':False},'packages':['docker.io','docker-compose-v2','git','python3','curl','smartmontools','util-linux','python3-socketio','python3-websocket','mdadm','age','lvm2','openssl','nginx'],'late-commands':['curtin in-target -- systemctl mask nginx.service','bash -c '+shlex.quote(BOOT_CHECK)],'user-data':{'write_files':[f('/etc/jobbi/pilot-revision',commit+'\n'),f('/usr/local/sbin/jobbi-laptop-first-boot',boot,'0700'),f('/etc/systemd/system/jobbi-laptop-first-boot.service',unit)],'runcmd':[['systemctl','daemon-reload'],['systemctl','enable','--now','docker'],['systemctl','enable','jobbi-laptop-first-boot.service'],['systemctl','start','--no-block','jobbi-laptop-first-boot.service']]}}}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--ubuntu-iso',type=Path,required=True);p.add_argument('--iso-sha256',required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--release-candidate',action='store_true');a=p.parse_args()
    with a.ubuntu_iso.open('rb') as stream:digest=hashlib.file_digest(stream,'sha256').hexdigest()
    if digest!=a.iso_sha256.lower():p.error('Verified official ISO checksum mismatch')
    commit=subprocess.check_output(['git','-C',str(ROOT),'rev-parse','HEAD'],text=True).strip()
    if subprocess.check_output(['git','-C',str(ROOT),'status','--porcelain'],text=True).strip():p.error('Use clean committed checkout')
    a.out=a.out.expanduser().resolve()
    if a.out.exists() or a.out==ROOT or ROOT in a.out.parents:p.error('Use new output directory outside Git')
    a.out.mkdir(mode=0o700,parents=True)
    seed=a.out/'autoinstall.yaml';seed.write_text(json.dumps(config(commit),indent=2)+'\n')
    output=a.out/('JobbiSoft-Home-1.0-RC.iso' if a.release_candidate else 'jobbi-laptop.iso');usb.remaster_iso(a.ubuntu_iso,seed,output)
    with output.open('rb') as stream:checksum=hashlib.file_digest(stream,'sha256').hexdigest()
    (a.out/'SHA256SUMS').write_text(checksum+'  '+output.name+'\n')
    print('Pilot ISO created:',output,'; verify checksum, boot only isolated lab, select SSD and guided LVM, create the appliance operator.')
if __name__=='__main__':main()
