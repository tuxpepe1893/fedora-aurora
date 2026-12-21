# Timed encrypted-root check for Fedora 45 on ARM64

This optional test compares the unit before and after the [Fedora backport](https://github.com/aurora-silicon/fedora-aurora/pull/1045).
It measures whether dracut starts checking for the root mapping while
Aurora waits for a passphrase. It also checks that an encrypted Btrfs
root can be read after the prompt has been open for over four minutes.

Use an unprivileged account on a Fedora 45 ARM64 build host with KVM,
QEMU, bubblewrap, dracut 111, the running kernel and matching modules.
The build also uses cryptsetup, Btrfs and ext4 tools, systemd, util-linux,
cpio, Python 3 and the commands required by the Aurora dracut module.
Allow space for two 1,280 MiB guests and temporary files under `/tmp`.

Start with a trusted build of `aurora-firstboot` from
[`7e7ba009`](https://github.com/aurora-silicon/fedora-aurora/commit/7e7ba009883c277dc4ec6143efa863684e1da324)
and an Aurora Platform checkout containing the matching source pin.
Set `RPM` to the absolute path to the noarch firstboot RPM and
`PLATFORM` to the Platform checkout. Run from the Fedora checkout.

```bash
(
    set -euo pipefail
    umask 077
    temp=$(mktemp -d)
    trap 'rm -rf -- "$temp"' EXIT
    mkdir "$temp/extracted"
    (cd "$temp/extracted" && rpm2cpio "$RPM" | cpio -id --quiet)
    git -C "$PLATFORM" show 3ef4cd0df1703c17966f24f92a19431f85c492e9:systemd/aurora-initrd-root.service >"$temp/original"
    bash tests/firstboot-guest/dracut-luks-vm.sh "$temp/extracted" "$temp/original"
)
```

The script checks the expected input digests. It builds an initramfs in
a private namespace, examines the enabled units and verifies their systemd
ordering. A setup guest creates a disposable LUKS2 partition and Btrfs
subvolume. The boot partition represents a completed conversion. Two
guests get separate temporary snapshots of this disk. The original and
patched units use the same packaged Aurora unlock helper. The test
disables the generic dracut LUKS path with `rd.luks=0` to exercise the
Aurora path alone. No host storage device is attached to a guest.

The timer starts at the actual Aurora password prompt. After 245 seconds
the driver supplies a random disposable passphrase to each serial console.
A test hook records checks for the mapper. The original unit allows checks
during the wait. On this dracut version an outstanding systemd password
request pauses the retry counter. The patched unit must have zero early
checks. Both guests must open the expected filesystem, point sysroot at
the mapper, read a marker from the read-only root subvolume and shut down.

This check ends in a custom initrd target. It does not exercise Apple
firmware, an interrupted conversion, desktop login or a physical reboot.
