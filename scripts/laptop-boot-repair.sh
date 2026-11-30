set -eu
# The installer must have mounted the selected target, not the USB filesystem.
mountpoint -q /target || { echo 'Jobbi boot check: target root is not mounted' >&2; exit 1; }
test -s /target/boot/grub/grub.cfg || { echo 'Jobbi boot check: installed GRUB configuration missing' >&2; exit 1; }
found=false
for kernel in /target/boot/vmlinuz-*; do
    if [ -s "$kernel" ] && [ -s "/target/boot/initrd.img-${kernel##*/vmlinuz-}" ]; then found=true; break; fi
done
[ "$found" = true ] || { echo 'Jobbi boot check: installed kernel/initramfs missing' >&2; exit 1; }
if [ -d /sys/firmware/efi ]; then
    mountpoint -q /target/boot/efi || { echo 'Jobbi boot check: target EFI partition not mounted' >&2; exit 1; }
    [ "$(findmnt -n -o FSTYPE --mountpoint /target/boot/efi)" = vfat ] || { echo 'Jobbi boot check: target EFI partition not FAT' >&2; exit 1; }
    test -s /target/boot/efi/EFI/ubuntu/shimx64.efi || { echo 'Jobbi boot check: Ubuntu EFI shim missing' >&2; exit 1; }
    test -s /target/boot/efi/EFI/ubuntu/grubx64.efi || { echo 'Jobbi boot check: Ubuntu EFI GRUB missing' >&2; exit 1; }
    # Only modify the mounted ESP belonging to the installed root disk.
    rootdev=$(findmnt -n -o SOURCE --mountpoint /target)
    espdev=$(findmnt -n -o SOURCE --mountpoint /target/boot/efi)
    disks() { lsblk -s -n -r -p -o NAME,TYPE "$1" | awk '$2=="disk"{print $1}' | sort -u; }
    rootdisk=$(disks "$rootdev")
    espdisk=$(disks "$espdev")
    [ -n "$rootdisk" ] && [ "$rootdisk" = "$espdisk" ] && [ "$(printf '%s\n' "$rootdisk" | wc -l)" -eq 1 ] || { echo 'Jobbi boot repair: target root and EFI partition must be on the same single disk' >&2; exit 1; }
    [ "$(lsblk -dn -o RM "$espdisk" | tr -d ' ')" = 0 ] || { echo 'Jobbi boot repair: refusing removable target' >&2; exit 1; }
    # Avoid writing to the booted installer medium.
    media=$(findmnt -n -o SOURCE --mountpoint /cdrom || true)
    if [ -b "$media" ] && [ "$(disks "$media")" = "$espdisk" ]; then
        echo 'Jobbi boot repair: refusing installer media' >&2; exit 1
    fi
    # Copy the installed Ubuntu signed shim and GRUB into the standard fallback
    # path. Retain original Ubuntu entry and preserve unrelated EFI loaders.
    ubuntu=/target/boot/efi/EFI/ubuntu
    fallback=/target/boot/efi/EFI/BOOT
    test -s "$ubuntu/grub.cfg"
    test -s "$ubuntu/shimx64.efi"
    test -s "$ubuntu/grubx64.efi"
    mkdir -p "$fallback"
    for pair in 'shimx64.efi:BOOTX64.EFI' 'grubx64.efi:grubx64.efi' 'grub.cfg:grub.cfg' 'mmx64.efi:mmx64.efi'; do
        src=$ubuntu/${pair%:*}
        dst=$fallback/${pair#*:}
        if [ ! -s "$src" ]; then
            [ "${pair%:*}" = mmx64.efi ] && continue
            exit 1
        fi
        if [ -e "$dst" ] && ! cmp -s "$src" "$dst"; then
            # The guided install may reuse an ESP. Never clobber a different OS's fallback.
            echo "Jobbi boot repair: conflicting EFI fallback file $dst; review selected disk" >&2; exit 1
        fi
    done
    for pair in 'shimx64.efi:BOOTX64.EFI' 'grubx64.efi:grubx64.efi' 'grub.cfg:grub.cfg' 'mmx64.efi:mmx64.efi'; do
        src=$ubuntu/${pair%:*}
        dst=$fallback/${pair#*:}
        [ -s "$src" ] || continue
        if [ ! -e "$dst" ]; then cp "$src" "$dst"; fi
        cmp -s "$src" "$dst"
    done
    sync -f "$fallback"
    # If the installer failed to register Ubuntu, try the exact ESP's partition
    # number. A firmware refusing writes still has the standard fallback path.
    if command -v efibootmgr >/dev/null; then
        partuuid=$(lsblk -dn -o PARTUUID "$espdev" | tr -d ' ')
        partnum=$(cat "/sys/class/block/$(basename "$(readlink -f "$espdev")")/partition" 2>/dev/null || true)
        if [ -n "$partuuid" ] && printf '%s' "$partnum" | grep -Eq '^[1-9][0-9]*$'; then
            if ! efibootmgr -v 2>/dev/null | grep -iF "$partuuid" | grep -qiF '\EFI\ubuntu\shimx64.efi'; then
                efibootmgr -c -d "$espdisk" -p "$partnum" -L ubuntu -l '\EFI\ubuntu\shimx64.efi' || echo 'Jobbi: NVRAM write unavailable; signed EFI fallback installed' >&2
            fi
        fi
        efibootmgr -v || true
    fi
    echo 'Jobbi boot repair: installed signed UEFI fallback on target disk'
else
    # Dedicated appliance installation: derive the exact OS disk from the
    # mounted target, never from device enumeration order or a fixed /dev/sda.
    disks() { lsblk -s -n -r -p -o NAME,TYPE "$1" | awk '$2=="disk"{print $1}' | sort -u; }
    rootdev=$(findmnt -n -o SOURCE --mountpoint /target)
    rootdisk=$(disks "$rootdev")
    [ -b "$rootdisk" ] && [ "$(lsblk -dn -o TYPE "$rootdisk")" = disk ] || { echo 'Jobbi BIOS repair: expected one target disk' >&2; exit 1; }
    bootdev=$(findmnt -n -o SOURCE --target /target/boot)
    [ "$(disks "$bootdev")" = "$rootdisk" ] || { echo 'Jobbi BIOS repair: /boot is on another disk' >&2; exit 1; }
    [ "$(lsblk -dn -o RM "$rootdisk" | tr -d ' ')" = 0 ] || { echo 'Jobbi BIOS repair: refusing removable target' >&2; exit 1; }
    [ "$(lsblk -dn -o TRAN "$rootdisk" | tr -d ' ')" != usb ] || { echo 'Jobbi BIOS repair: refusing USB target' >&2; exit 1; }
    media=$(findmnt -n -o SOURCE --mountpoint /cdrom || true)
    if [ -b "$media" ] && [ "$(disks "$media")" = "$rootdisk" ]; then
        echo 'Jobbi BIOS repair: refusing installer media' >&2; exit 1
    fi
    # Do not create a BIOS boot partition or force blocklists on existing disks.
    table=$(lsblk -dn -o PTTYPE "$rootdisk" | tr -d ' ')
    case "$table" in
        gpt)
            lsblk -nr -o PARTTYPE "$rootdisk" | grep -ixq '21686148-6449-6e6f-744e-656564454649' || { echo 'Jobbi BIOS repair: GPT disk lacks BIOS boot partition; use guided LVM on dedicated OS disk' >&2; exit 1; }
            ;;
        dos) ;;
        *) echo 'Jobbi BIOS repair: unsupported partition table' >&2; exit 1 ;;
    esac
    test -s /target/usr/lib/grub/i386-pc/modinfo.sh
    # Curtin already installed GRUB for this BIOS installation. Reinstall it
    # explicitly to the verified whole disk, without formatting or --force.
    curtin in-target --target=/target -- grub-install --target=i386-pc --recheck "$rootdisk"
    curtin in-target --target=/target -- update-grub
    # Some old BIOS firmware ignores GPT disks without an active protective
    # MBR. Set the compatibility flag ONLY for a Legacy BIOS installation.
    if [ "$table" = gpt ]; then
        parted -s "$rootdisk" disk_set pmbr_boot on
    fi
    sync
    echo 'Jobbi BIOS repair: GRUB installed to verified internal OS disk'
fi
