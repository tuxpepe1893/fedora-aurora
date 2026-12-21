# Owner-signed Stage 2 trials

The default Aura package and the enforcing profile have different inputs.
An existing Stage 1 that enforces image signatures still needs a working
signer even with a legacy Aura package.

For a test installation, build the enforcing ESP Stage 2 from a trusted
Aura revision using the public half of the owner's Stage 2 key. Follow
the matching Aura secure boot guide. Keep the unpopulated head separate
from the ESP and select it with the existing AURA setting in
`/etc/sysconfig/update-aura`. The RPM does not generate an owner key or
replace the active profile. An absent or outdated custom head can stop
updates, so track firmware and DT compatibility when updating this input.

## Dependencies

- Aura tools with `sign_enforced_payloads` and `verify_enforced_payloads`.
  A packaged Stage 1 tools directory can be older than the Stage 2 sources.
- An aurora-secboot hook that fills the UEFI seed before signing and
  supports `stage2 verify --require-payloads`. Keep the Stage 2 signing key
  and the EFI signing key separate. Use a signed unified kernel image at
  `EFI/BOOT/BOOTAA64.EFI` that the seeded U-Boot authenticates.
- An existing fallback and a measurement-capable trial loader. Keep a
  working independent unlock and Recovery path. Do not enable strict SEP
  unlock as part of an update.

## Acceptance

The updater compares every byte of the executable, DTBs, seeded U-Boot
and configuration with its own composition. The signing tool verifies
both signature records. The receipt records the SHA-256 of the complete
candidate and the DTB offset after the payload signature.

A temporary candidate can become permanent only when the normal trial
checks pass and the live measurements match the signed payloads, DTB,
decompressed U-Boot, and installed EFI loader. Both stages must report a
secure build. A signed rehearsal under an audit Stage 1 reports partial.
An enforcing Stage 1 must report a verified chain. A missing measurement
or mismatched file leaves the fallback in place.

Never reboot based on a package transaction alone. Check for an explicitly
armed trial and allow an existing trial to finish. Check
`journalctl -b -u aurora-stage2-commit.service` after a trial boot.
A successful offline test gives no evidence of physical machine recovery.
