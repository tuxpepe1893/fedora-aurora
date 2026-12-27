# Aurora Fedora Remix

This directory contains the Fedora image producer for the native Aurora installer. The default release is Fedora 45 (GNOME 51, `fedora-gnome`) with a pinned Fedora Asahi KIWI description, Aurora's hardware packages and Aurora's own release identity; KDE Plasma (`fedora-kde`) and minimal (`fedora-minimal`) follow the same package and boot contracts. Fedora 44 is frozen: `images.yml` no longer builds it, and `--fedora-release 44` only prepares its description locally. Follow [the release procedure](../RELEASING.md) to qualify and promote a compatible package, image, catalog and application set.

`configure.py` prepares the image description. It validates the source revision and repository signing key, replaces the upstream hardware and branding package selections, and keeps the Fedora partition layout. Native image builds retain filesystem bundles and package/initramfs inventories. Signed installer payload publication is a separate workflow with its own resource compatibility and hardware qualification gates.

## Prepare a description

Requirements: Python 3.9+, Git and GnuPG. The image worker additionally needs a native AArch64 Linux host with KIWI and its Fedora build dependencies.

```sh
git clone --branch f45 https://forge.fedoraproject.org/asahi/kiwi-descriptions.git upstream-kiwi
git -C upstream-kiwi checkout cfca689774f52563c6c3ce992b10a09d48e7663d
python3 images/configure.py \
  --upstream upstream-kiwi \
  --output out/fedora-kde \
  --profile fedora-kde \
  --repository-url 'https://aurorasilicon.org/fedora-aurora/$releasever/testing/aarch64' \
  --signing-key keys/RPM-GPG-KEY-aurora \
  --signing-key-fingerprint D6C974933C41AACE00AE3C4591B639B8C6A77AC1
```

The repository URL and public key must belong to the RPM set being tested. The script records their identities and produces the exact KIWI build command in `aurora-image.json`. The repository must provide all listed Aurora RPMs before that command can build an image. `fedora-gnome` and `fedora-minimal` select the other descriptions.

The upstream description and its GPL-3.0-or-later license are copied into the generated directory. `upstream-f45.json` records the exact Fedora 45 source revision, the default, and `upstream.json` the Fedora 44 one; `scripts/build-image` picks the lock that matches the builder's Fedora release. Fedora Asahi Remix moved its repositories from pagure.io to forge.fedoraproject.org; the pagure copy no longer receives changes. The producer leaves that checkout untouched and refuses to overwrite an existing output directory.

## Image and package contracts

| Component | Contract |
| --- | --- |
| Disk layout | EFI system partition, ext4 `/boot`, Btrfs root labeled `AURORA_ROOT` with `root` and `home` subvolumes |
| Boot | Aura Stage 1/Stage 2, Aurora U-Boot, Fedora GRUB/BLS and dracut |
| Kernel | `kernel-aurora` and `kernel-aurora-modules-extra`, with the same Aurora source/configuration across supported Macs; `aurora-userpages` (`userpages 4k COMMAND`) from the same source, which the kernel enables by default |
| Graphics | `mesa-aurora-dri-drivers` and `mesa-aurora-vulkan-drivers`; `aurora-flatpak-gl` gives Flatpak apps the same Mesa (GL.aurora for the 25.08 and 26.08 runtimes) |
| Platform | `aurora-platform`, `aurora-firmware`, `avd-fw`, `libva-v4l2-request-avd`, `upower` (Aurora fork), `alsa-ucm-conf-aurora`, `aurora-audio`, `speakerguardd-v2` (the only speaker stack), `aurora-speaker-upgrade`, `aurora-sep`, Aurora `libfprint` |
| Distribution | `aurora-release`, `aurora-logos`, `aurora-remix-scripts` |
| Updates | The Aurora RPM repository is retained in the installed image, with package signature checking and the signing key in the rpm database; refreshes need no key prompt ([updates](../docs/updates.md#installed-systems)) |

These are RPM contracts, not renamed Arch archives. Kernel RPMs must integrate with Fedora's kernel-install, dracut and BLS conventions. Bootloader RPMs must provide the paths consumed by `update-m1n1`. The release RPM must provide the Fedora release/identity capabilities required by the selected desktop groups; the scripts RPM must provide the first-boot service contracts inherited from the pinned image description. Device firmware and calibration continue to be extracted from the target Mac by the installer.

The native engine currently implements an Omarchy-specific full-OS payload contract. Fedora needs an explicit `fedora-btrfs-v1` adapter, its own volume icon and the Aurora Recovery app contract. The image producer records that intended layout; it does not make the existing live adapter accept a different filesystem implicitly.

## Distribution

Use the existing `aurora-silicon/aurora-installer` repository for native app source and release notes. The initial download can be a versioned native app ZIP/DMG on GitHub Releases. Public native builds use Developer ID signing and notarization; the current ad-hoc signed preview remains a development artifact. Signed per-profile catalogs should point to immutable, hashed OS payloads on object storage/CDN and to the corresponding native Recovery input. This keeps large desktop images independent of app updates and lets one app offer KDE, GNOME and minimal without downloading all three.

The RPM repository is a separate update channel: publish signed RPMs and signed `repodata`, retain older kernel/bootloader versions for rollback, and promote a tested set together. Native package CI, immutable GitHub release assets and the signed static testing feed implement this path. Public keys are committed under `keys/`; private signing material is held in repository secrets. `deploy-snapshot.yml` restores a retained, authenticated metadata snapshot.

For public branding, follow Fedora's [Remix guidance](https://fedoraproject.org/wiki/Remix), including replacing the Fedora release/logo packages. Aurora's release and logo packages supply that identity. Package snapshots, candidate images and installer deliveries have separate publication gates; physical installation qualification remains required.

## Checks

```sh
python3 images/test_configure.py
kiwi-ng --target-arch=aarch64 --type=oem --profile=Workstation-KDE image info \
  --description out/fedora-kde --print-xml
```

The first command tests profile selection, repository/key binding, source pinning and output preservation. The second runs KIWI's real description loader and schema checks. A successful description check is separate from resolving RPMs, building the image and installing it on Neo.


Current producer: `scripts/build-image fedora-minimal` (or `fedora-kde` / `fedora-gnome`) runs the pinned KIWI build on a disposable privileged native AArch64 worker. The manual **Native Fedora Aurora images** workflow supplies this environment and retains a compressed raw image, build log and source/repository receipt. Raw images are candidate artifacts; installer payload assembly and physical qualification remain separate gates.

The signed development feed is live at [the Aurora Fedora repository](https://aurorasilicon.org/fedora-aurora/). Its public key is committed under `keys/`. The kernel core RPM uses Fedora grubby's `20-grub.install` to copy its matching DTBs from `/usr/lib/modules/$version/dtb` into `/boot/dtb-$version`; `10-devicetree.install` selects that version for U-Boot. No separate DTB-copy hook is needed.

### Firmware for accessories

The installer provisions the target Mac's firmware. The Neo's built-in
MT7932 uses macOS-extracted firmware through `aurora-wifi-firmware`.
All profiles include Fedora's `linux-firmware` for BCM57766 Ethernet on Mac
mini and Thunderbolt adapters, and the firmware of USB Wi-Fi adapters with
MediaTek and Realtek chips. The other wireless firmware packages remain
optional. For another external Wi-Fi or Bluetooth adapter, install its
firmware package or run
`sudo dnf install aurora-extra-hardware-firmware` for the common adapter set.
Existing installs can keep the Fedora firmware packages they already have.
