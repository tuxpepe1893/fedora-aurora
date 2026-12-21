#!/usr/bin/bash
# SPDX-License-Identifier: MIT
set -euo pipefail
umask 077
# Usage: bash dracut-luks-vm.sh /path/to/extracted-firstboot-rpm /path/to/unpatched-unit
# Requires a trusted Fedora 45 ARM64 build, matching kernel, KVM and dracut 111.
# Disposable GPT, ext4 Boot and LUKS2 Btrfs root. No host disk passed to QEMU.
export PATH=/usr/bin:/usr/sbin
[[ $EUID != 0 && $(uname -m) == aarch64 && -r /dev/kvm && -w /dev/kvm ]]
wait_seconds=${WAIT_SECONDS:-245}
if [[ ! $wait_seconds =~ ^[1-9][0-9]{0,2}$ ]] || (( wait_seconds < 240 )); then
    echo "Wait at least 240 seconds" >&2
    exit 1
fi
test "$#" -eq 2
rpmroot=$(realpath -e "$1")
baseline=$(realpath -e "$2")
printf '%s  %s\n' f84ddfc7f359792f1ea2f40f1d886b9f9401fa5fe8f12026c9be6ea7a12fec8a "$baseline" | sha256sum --check --quiet
(cd "$rpmroot" && sha256sum --check --quiet - <<'SUMS'
fc4ed71b33125a80313a91fa995c067b5dc5dc4543f4ee8010f3bef80849f889  usr/lib/aurora/initrd/aurora-initrd-root.service
9b76effb09614bece108ab879243f18004183c987197ca10ddd2c5c824ee5544  usr/lib/aurora/initrd/aurora-root-sysroot.conf
6f778b670497dd3703da26b4689231e83d42b9b101d8a0a03eb5ed6de0ea91f8  usr/lib/aurora/initrd/aurora-root-mapper.conf
fe82f9c320b50b9b01dab62309672ea27be7837d52af96651b1b52524629a776  usr/lib/aurora/aurora-initrd-root
1b0b9cbbe71f86b6f4a6233a817f95828a767f7fcbbd284b750ab86d3bddfc01  usr/lib/aurora/vendor/omarchy-mac-encrypt
716ab77519d5f6ad74902407dd1343c1601f144d9b2c7cbee3f972551c66c360  usr/lib/dracut/modules.d/97aurora-root/module-setup.sh
SUMS
)
temp=$(mktemp -d /tmp/aurora-dracut.XXXXXXXX)
trap 'rm -rf -- "$temp"' EXIT
bwrap --bind "$temp" /out --ro-bind "$baseline" /baseline \
    --unshare-all --die-with-parent --ro-bind /usr /usr \
    --symlink usr/bin /bin --symlink usr/sbin /sbin \
    --symlink usr/lib64 /lib64 --symlink usr/lib /lib \
    --proc /proc --dev /dev --tmpfs /run --tmpfs /sys --tmpfs /tmp --tmpfs /var --tmpfs /etc \
    --ro-bind /etc/os-release /etc/os-release \
    --ro-bind "$rpmroot/usr/lib/aurora" /usr/lib/aurora \
    --ro-bind "$rpmroot/usr/lib/dracut/modules.d/97aurora-root" /usr/lib/dracut/modules.d/97aurora-root \
    --clearenv --setenv PATH /usr/bin:/usr/sbin:/bin:/sbin --setenv HOME /tmp --setenv LANG C.UTF-8 \
    /bin/bash -eu <<'INNER'
cd /tmp
echo "root:x:0:0:root:/root:/bin/bash" >/etc/passwd
echo "root:x:0:" >/etc/group
mkdir -p /etc/aurora /etc/dracut.conf.d /var/tmp
printf 'format=1\nroot_uuid=5b3ccad8-7145-4d61-a30a-14cd68e586ff\nboot_uuid=2025cecd-807c-5835-9ad4-e547cfdeb279\nroot_subvolume=root\n' >/etc/aurora/image-layout
dracut --no-hostonly --no-hostonly-cmdline --no-kernel --no-compress --modules 'systemd systemd-initrd dracut-systemd base initqueue aurora-root' --conf /dev/null --confdir /etc/dracut.conf.d /tmp/guest.img
mkdir tmp-root; cd tmp-root
lsinitrd --unpack /tmp/guest.img
unit=usr/lib/systemd/system
for s in aurora-initrd-root dracut-initqueue; do test -f "$unit/$s.service"; test -L "$unit/initrd.target.wants/$s.service"; done
cmp "$unit/aurora-initrd-root.service" /usr/lib/aurora/initrd/aurora-initrd-root.service
grep '^Before=dracut-initqueue.service$' "$unit/aurora-initrd-root.service"
echo "PASS packaged unit and both initrd dependencies"
systemd-analyze --root="$PWD" --man=no verify aurora-initrd-root.service dracut-initqueue.service
echo "PASS systemd verify"
for path in aurora-initrd-root vendor/omarchy-mac-encrypt; do
    cmp "usr/lib/aurora/$path" "/usr/lib/aurora/$path"
done
release=$(uname -r)
modules=/usr/lib/modules/$release
/usr/lib/dracut/dracut-install -D "$PWD" --kerneldir "$modules" -m virtio_pci dm_crypt btrfs
cp "$modules"/modules.{order,builtin,builtin.modinfo} "usr/lib/modules/$release/"
depmod -b "$PWD" "$release"
# Watch the real mapper without substituting the unlock helper.
mkdir -p usr/lib/dracut/hooks/initqueue/finished
touch usr/lib/dracut/need-initqueue
cat >usr/lib/dracut/hooks/initqueue/finished/01-wait.sh <<'CHECK'
if test -b /dev/mapper/root; then
    echo QUEUE-READY >/dev/console
    true
else
    echo QUEUE-EARLY-$main_loop-$RDRETRY >/dev/console
    false
fi
CHECK
cat >"$unit/timing.target" <<'GOAL'
[Unit]
Description=Boot test
DefaultDependencies=no
Requires=timing.service systemd-ask-password-console.path
After=timing.service
GOAL
cat >"$unit/timing.service" <<'TARGET'
[Unit]
Description=Testing encrypted initqueue
DefaultDependencies=no
Requires=aurora-initrd-root.service dracut-initqueue.service
After=aurora-initrd-root.service dracut-initqueue.service
[Service]
Type=oneshot
ExecStart=/verify
StandardOutput=tty
StandardError=tty
TARGET
cat >verify <<'VERIFY'
#!/bin/bash
set -eu
grep -qx 'What=/dev/mapper/root' /run/systemd/system/sysroot.mount.d/omarchy-mac-encrypt.conf
[[ $(blkid -c /dev/null -s UUID -o value /dev/mapper/root) == 5b3ccad8-7145-4d61-a30a-14cd68e586ff ]]
mkdir -p /run/fixture
mount -o subvol=root,ro -t btrfs /dev/mapper/root /run/fixture
grep -qx FRESH /run/fixture/check
umount /run/fixture
echo PASS-ENCRYPTED-ROOT
systemctl --force --force poweroff
VERIFY
chmod +x verify
for test in patched control; do
    if test "$test" = control; then cat /baseline > "$unit/aurora-initrd-root.service"; fi
    find . -print0 | cpio --quiet --null -o -H newc --owner=0:0 > "/out/$test.img"
done
/usr/lib/dracut/dracut-install -D "$PWD" -l -a mkfs.btrfs
# Only the provisioning initrd gets a filesystem creator and setup script.
cat >provision <<'PROVISION'
#!/bin/bash
set -eu
[[ $$ == 1 ]]
export PATH=/usr/bin:/usr/sbin
mount -t devtmpfs devtmpfs /dev
mount -t proc proc /proc
mount -t sysfs sys /sys
mount -t tmpfs tmpfs /run
exec </dev/console >/dev/console 2>&1
grep -qw disposable_provision=1 /proc/cmdline
modprobe virtio_pci
modprobe dm_crypt
modprobe btrfs
[[ $(< /sys/block/vda/serial) == test-root && $(< /sys/block/vda/size) == 655360 ]]
[[ $(blkid -s PARTUUID -o value /dev/vda2) == 506e25b4-620c-4649-a87a-520353869e40 ]]
[[ $(< /sys/block/vdb/serial) == disposable && $(< /sys/block/vdb/size) == 1 && $(< /sys/block/vdb/ro) == 1 ]]
cryptsetup luksFormat --batch-mode --type luks2 --pbkdf-memory 65536 --iter-time 200 --keyfile-size 32 --key-file /dev/vdb /dev/vda2
cryptsetup open --keyfile-size 32 --key-file /dev/vdb /dev/vda2 scratch
[[ $(< /sys/block/dm-0/dm/name) == scratch ]]
mkfs.btrfs -q -U 5b3ccad8-7145-4d61-a30a-14cd68e586ff /dev/dm-0
mkdir -p /run/data
mount -t btrfs /dev/dm-0 /run/data
btrfs subvolume create /run/data/root
echo FRESH >/run/data/root/check
umount /run/data
cryptsetup close scratch
sync
echo PASS-PROVISION
systemctl --force --force poweroff
PROVISION
chmod +x provision
find . -print0 | cpio --quiet --null -o -H newc --owner=0:0 > /out/setup.img
INNER
cd "$temp"
export TMPDIR="$temp"
# Set up only a new regular file. The provisioning guest formats partition 2.
mkdir -p boot/omarchy
printf 'format=1\nphase=finished\npartition=506e25b4-620c-4649-a87a-520353869e40\n' >boot/omarchy/encrypt.state
truncate -s 320M disk.raw
printf 'label: gpt\nstart=2048,size=65536,name="Boot"\nstart=67584,name="AURORA_ROOT",uuid=506e25b4-620c-4649-a87a-520353869e40\n' | sfdisk --no-reread --no-tell-kernel disk.raw >/dev/null
mkfs.ext4 -q -d boot -U 2025cecd-807c-5835-9ad4-e547cfdeb279 -E offset=1048576 disk.raw 32M
python3 -IB -c 'import secrets,pathlib; pathlib.Path("key").write_bytes(secrets.token_hex(16).encode().ljust(512))'
vm=(
    qemu-system-aarch64 -nodefaults -no-reboot -display none -serial stdio -nic none
    -machine 'virt,accel=kvm' -cpu host -m 1280 -smp 2 -kernel "/boot/vmlinuz-$(uname -r)"
    -drive 'if=none,file=disk.raw,format=raw,id=disk'
    -device 'virtio-blk-pci,drive=disk,serial=test-root'
)
if ! timeout -k 2s 30s "${vm[@]}" -initrd setup.img \
        -append 'console=ttyAMA0 rdinit=/provision disposable_provision=1 panic=1' \
        -drive if=none,file=key,format=raw,id=key,readonly=on \
        -device virtio-blk-pci,drive=key,serial=disposable >setup.log 2>&1 ||
        ! grep PASS-PROVISION setup.log; then
    tail -30 setup.log
    exit 1
fi
python3 -IB - "$wait_seconds" "${vm[@]}" <<'PY'
import os, re, selectors, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
delay=int(sys.argv[1])
answer=Path('key').read_bytes()[:32]
Path('key').unlink()


def boot(name):
    # Each concurrent guest gets its own copy-on-write view of the GPT disk.
    command=sys.argv[2:]+['-snapshot','-initrd',name+'.img','-append',
        'console=ttyAMA0 rd.systemd.unit=timing.target rd.luks=0 rd.shell=0 rd.emergency=poweroff systemd.log_target=console systemd.journald.forward_to_console=1 ro']
    with subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT) as vm,selectors.DefaultSelector() as sel:
        sel.register(vm.stdout,selectors.EVENT_READ)
        log=bytearray()
        start=time.monotonic()
        prompt=sent=None
        measures=[]
        try:
            while time.monotonic()-start < 45+delay:
                if sel.select(0.2):
                    data=os.read(vm.stdout.fileno(),65536)
                    if not data:
                        break
                    log+=data
                if prompt is None and b'Unlock Aurora root' in log:
                    prompt=time.monotonic()
                    first=len(log)
                    print(name,'real Aurora password prompt',flush=True)
                if prompt and not sent and time.monotonic()-prompt>=delay:
                    assert b'QUEUE-READY' not in log
                    measures=re.findall(rb'QUEUE-EARLY-([0-9]+)-([0-9]+)', log[first:])
                    vm.stdin.write(answer+b'\r')
                    vm.stdin.flush()
                    sent=time.monotonic()
                    print(name,'provided guest-only passphrase after %.2f seconds'%(sent-prompt),flush=True)
                if not prompt and time.monotonic()-start>32:
                    break
            assert vm.wait(timeout=2)==0
            assert prompt and b'Power down' in log
            assert sent and sent-prompt>=delay and b'dracut-initqueue: timeout' not in log
            early=log.count(b'QUEUE-EARLY-')
            if name=='control':
                ticks=[int(count) for count,limit in measures]
                assert len(ticks)>2 and all(limit==b'360' for count,limit in measures)
                print('Control polls while awaiting input',len(ticks),'retry counter range',min(ticks),max(ticks),flush=True)
                assert max(ticks)==min(ticks)
            else:
                assert early==0 and not measures
            assert log.index(b'Unlock Aurora root')<log.index(b'QUEUE-READY')<log.index(b'PASS-ENCRYPTED-ROOT')
            print(name,'PASS authentic unlock, mapper UUID, sysroot configuration, mounted Btrfs subvolume and marker. Early polls',early,flush=True)
        except BaseException:
            print('\n'.join(s for s in log.replace(answer,b'<test>').decode(errors='replace').splitlines() if 'QUEUE-EARLY-' not in s)[-4500:])
            raise
        finally:
            if vm.poll() is None:
                vm.kill()


with ThreadPoolExecutor(2) as pool:
    list(pool.map(boot,['control','patched']))
PY
