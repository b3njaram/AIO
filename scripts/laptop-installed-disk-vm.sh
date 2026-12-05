#!/usr/bin/env bash
# Install from a CI-only derivative of the exact candidate ISO, then boot the
# installed disk with no installation medium; UEFI uses blank NVRAM.
set -euo pipefail
iso=$(realpath "$1")
firmware=${3:-UEFI}
[[ "$firmware" == UEFI || "$firmware" == BIOS ]] || exit 2
mkdir "$2"
cd "$2"
install_fw=()
reboot_fw=()
if [[ "$firmware" == UEFI ]]; then
code=$(dpkg -L ovmf | awk '/\/OVMF_CODE_4M[.]fd$/ {print; exit}')
vars=$(dpkg -L ovmf | awk '/\/OVMF_VARS_4M[.]fd$/ {print; exit}')
test -r "$code" && test -r "$vars"
cp "$vars" install-vars.fd
cp "$vars" reboot-vars.fd
install_fw=(-drive "if=pflash,format=raw,readonly=on,file=$code" -drive if=pflash,format=raw,file=install-vars.fd)
reboot_fw=(-drive "if=pflash,format=raw,readonly=on,file=$code" -drive if=pflash,format=raw,file=reboot-vars.fd)
fi
xorriso -osirrox on -indev "$iso" -extract /autoinstall.yaml original.json
python3 - <<'PY'
import json, pathlib, secrets, subprocess
p=pathlib.Path('original.json')
cfg=json.loads(p.read_text())
a=cfg['autoinstall']
a.pop('interactive-sections',None)
a['identity']={'hostname':'jobbi-ci','username':'jobbi','password':subprocess.check_output(['openssl','passwd','-6',secrets.token_urlsafe(32)],text=True).strip()}
a['storage']={'layout':{'name':'lvm','match':{'path':'/dev/sda'}}}
a['refresh-installer']={'update':False}
a['apt']={'fallback':'offline-install','geoip':False}
a['packages']=[]
# This isolated offline bootloader test does not qualify network provisioning.
a['ssh']={'install-server':False,'allow-pw':False}
a['updates']='security'
a['shutdown']='poweroff'
a['error-commands']=[
    'echo JOBBI_TARGET_INSTALL_FAILED > /dev/ttyS0',
    "timeout 30 sh -c 'tail -n 220 /var/log/installer/curtin-install.log /var/log/installer/subiquity-server-debug.log > /dev/ttyS0 2>&1' || true",
    'systemctl poweroff --no-block || true']
# The first-boot app stack needs internet and is covered separately. Keep the
# production boot repair command exactly as-is; replace only nginx/provisioning.
a.pop('user-data',None)
repair=a['late-commands'][-1]
assert 'BOOTX64.EFI' in repair and 'refusing installer media' in repair
a['late-commands']=[repair,
    "printf '[Unit]\\nDescription=Jobbi installed disk boot proof\\n[Service]\\nType=oneshot\\nExecStart=/bin/sh -c \"echo JOBBI_INSTALLED_DISK_BOOTED > /dev/ttyS0\"\\n[Install]\\nWantedBy=multi-user.target\\n' > /target/etc/systemd/system/jobbi-ci-boot.service",
    'curtin in-target -- systemctl enable jobbi-ci-boot.service',
    'echo JOBBI_TARGET_INSTALL_COMPLETE > /dev/ttyS0']
pathlib.Path('autoinstall.yaml').write_text(json.dumps(cfg))
# The upstream GRUB file may chain-load a different configuration, so it
# is not a reliable place to search for literal linux commands.
# Only the disposable CI derivative receives this deterministic menu.
pathlib.Path('ci-grub.cfg').write_text("""set default=0
set timeout=2
menuentry 'Jobbi CI installed-disk regression' {
    search --no-floppy --file --set=root /casper/vmlinuz
    linux /casper/vmlinuz autoinstall console=ttyS0,115200 ---
    initrd /casper/initrd
}
""")
PY
xorriso -indev "$iso" -outdev ci-only.iso -map autoinstall.yaml /autoinstall.yaml -map ci-grub.cfg /boot/grub/grub.cfg -boot_image any replay -commit -end
truncate -s 96G disk.img
accel=tcg
cpu=max
if [[ -r /dev/kvm && -w /dev/kvm ]]; then accel=kvm; cpu=host; fi
echo "Testing $firmware, SATA disk, accelerator $accel"
common=(-machine "q35,accel=$accel" -cpu "$cpu" -smp 4 -m 4096 -display none -nic none -no-reboot -drive "file=disk.img,format=raw,if=ide")
# Show progress in Actions while retaining the complete serial log.
touch install.log
tail -n 0 -F install.log &
log_pid=$!
trap 'kill "$log_pid" 2>/dev/null || true' EXIT
set +e
timeout --kill-after=20s 55m qemu-system-x86_64 "${common[@]}" "${install_fw[@]}" -serial file:install.log -cdrom ci-only.iso -boot order=d
result=$?
set -e
kill "$log_pid" 2>/dev/null || true
wait "$log_pid" 2>/dev/null || true
trap - EXIT
if [[ "$result" != 0 ]] || grep -q JOBBI_TARGET_INSTALL_FAILED install.log || ! grep -q JOBBI_TARGET_INSTALL_COMPLETE install.log; then
    echo "Installer did not complete (QEMU status $result)" >&2
    tail -n 120 install.log || true
    exit 1
fi
# A blank variable store intentionally discards the installer's Ubuntu NVRAM
# entry, exercising the fallback path on the target disk instead.
qemu-system-x86_64 "${common[@]}" "${reboot_fw[@]}" -serial file:disk-boot.log -boot order=c &
vm=$!
trap 'kill "$vm" 2>/dev/null || true' EXIT
for attempt in {1..180}; do
    if grep -q JOBBI_INSTALLED_DISK_BOOTED disk-boot.log; then
        kill "$vm" 2>/dev/null || true;wait "$vm" 2>/dev/null || true
        trap - EXIT
        rm -f disk.img ci-only.iso install-vars.fd reboot-vars.fd
        echo "Installed $firmware internal SATA disk booted without ISO"
        exit 0
    fi
    kill -0 "$vm" || break
    sleep 5
done
echo 'Installed disk failed to reach multi-user boot' >&2
tail -n 120 disk-boot.log || true
exit 1
