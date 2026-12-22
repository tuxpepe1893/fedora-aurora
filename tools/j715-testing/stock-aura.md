# Using Fedora Aura b23.1 with the experimental owner extension

The stock Fedora 45 package provides Stage 1, the normal Stage 2 image and the standard Aura tools. Its Stage 2 lacks the enforcing descriptor. Its signer lacks owner key provisioning. The optional extension provides a separate enforcing image and an owner-aware signer. An owner installation still boots the custom Stage 2, even with the distribution RPM installed.

Use the separate `aura-owner-stage2.spec` here with the Fedora `aura` source archive pinned at `0941b16483614897eaa40525ea19d15421e9be48` and both patches from `packages/aura`. The first patch yields the J614s tree at `839d6986`. The second adds the empty owner template at `b7dfa1bc`. Build this spec instead of the combined testing build in `packages/aura/aura.spec`. The standalone extension has a distinct release number. Keep the builds in separate output directories and verify the requirements and file list before selecting a build.

| Component | Fedora 45 test input |
| --- | --- |
| aura | Fedora 1.0.0~b23.1-1 |
| aura-owner-stage2 | separate extension 1.0.0~b23.1-3 |
| aurora-secboot | testing 0.1.13-27 |
| update-aura | testing 20261124-35 |
| uboot-aurora | existing testing 2026.07-34 |

The extension ships only `/usr/lib/aurora-boot/aura-owner-template.bin` and `/usr/share/aura/tools/owner_secboot_sign.py`. The signer is separate from `secboot_sign.py`. The version dependency deliberately stops the next Aura update until the extension has been qualified with it. Keep the existing U-Boot pin. The testing repository publication remains separate.

## Offline verification

Extract the five binary RPMs into an empty directory. Verify the original Fedora image and signer byte for byte against the signed distribution package. Provide the matching Platform and Installer trees, Fedora kernel and board DTB to the Platform owner-boot offline verifier. Use `--packages` with the extracted files and `--post-commit` in a disposable environment. The Fedora 45 kernel 7.3.0-84 and J715 DTB passed owner-key provisioning, signature verification, a simulated CTXR commit with fallback retention, and rejection of incomplete measurements.

No hardware boot is implied. Package installation can trigger an actual trial and replace the EFI loader. Before any rollout, verify the signing key and package signatures, owner approval, current and fallback images, independent encrypted-root unlock, and a recoverable EFI backup. Preserve macOS and Recovery. Keep SEP in audit mode during the initial trial.

## Updating a kernel with the same Stage 2

The 0.1.13-28 owner checker handles a Fedora kernel update that leaves
the signed Stage 2 unchanged. A byte-identical Stage 2 needs no new trial.
The existing receipt and committed attempt identify the original trial
kernel. Keep both records unchanged.

On a later boot the checker requires a newer numeric kernel release,
one measured signed EFI image, the running kernel and initramfs from that
image, the measured board DTB and matching DT ABI. The ordinary checks on
the enforcing boot chain, firmware variables, fallback and trial markers
still apply. A boot with an outstanding trial cannot use this path.

The -28 RPM in this recipe is a separate owner build. The manifest on the
testing service identifies the versions actually published there. Check
the installed RPM and signed rollback before proceeding. A Stage 2 backup
cannot restore the EFI file. Use a separately tested EFI recovery path.

## Checking an existing strict installation

On the Fedora 45 J715 test system, the direct EFI image contains the kernel and its initramfs. A change to the root configuration or a rebuilt file in `/boot` alone does not demonstrate which policy reached early boot. The committed Stage 2 fallback loads the same EFI path. It cannot restore a failed replacement of that file.

After an independently authorized transition and a successful restart, review this checkout and run the read-only check from this directory.

```sh
sudo /usr/bin/python3 -IB check-sep-boot.py
```

The checker expects the owner version of `aurora-secboot`, Fedora's `ukify` and `lsinitrd`, the Aurora SEP tools and the direct, single-profile layout. It checks the signed active and fallback chain twice, binds the installed loader to the EFI measurement and inspects the signed initramfs digest before reading its early settings. The live and embedded policy and token plugin must agree. Missing or stale early key-store evidence blocks the check even when the installed helper exits successfully.

A pending image before restart should fail this check. Investigate failures before changing any other boot files. A pass does not demonstrate which unlock method was used at boot. Test the SEP token and independent disk passphrase separately. Keep a tested recovery path that does not depend on reading the encrypted root. This check cannot establish integrity of a writable root or qualify migration.

Run the regression tests without privileges.

```sh
/usr/bin/python3 -B -m unittest test_sep_boot
```
