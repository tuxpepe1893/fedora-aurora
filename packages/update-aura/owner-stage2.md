# Owner-signed Stage 2 trials

The default Aura package and the enforcing profile have different inputs.
An existing Stage 1 that enforces image signatures still needs a working
signer even with a legacy Aura package.

The optional `aura-owner-stage2` package supplies a separate, unprovisioned
executable. Installing it does not change the active boot profile or generate
a key. For an isolated test with a working recovery path, the two settings
in `/etc/sysconfig/update-aura` are

```sh
AURA=/usr/lib/aurora-boot/aura-owner-template.bin
AURA_OWNER_PUBLIC_KEY=/var/lib/aurora/secboot/keys/stage2.pub
```

Use only the raw, 32-byte public half of the existing owner key. The updater
provisions a temporary copy of the RPM template. It checks every other byte
against the original and refuses a missing or inconsistent input. Never place
a private key in these settings. A custom executable with an embedded key
still works with `AURA` alone. Keep that input current with firmware and DT
compatibility changes. Neither mode changes the Stage 1 policy.

## Dependencies

- Aura tools with `sign_enforced_payloads` and `verify_enforced_payloads`.
  A packaged Stage 1 tools directory can be older than the Stage 2 sources.
- An aurora-secboot hook that fills the UEFI seed before signing and
  supports `stage2 hook --require-payloads` and `stage2 verify --require-payloads`. Keep the Stage 2 signing key
  and the EFI signing key separate. Use a signed unified kernel image at
  `EFI/BOOT/BOOTAA64.EFI` that the seeded U-Boot authenticates.
- An existing fallback and a measurement-capable trial loader. Keep a
  working independent unlock and Recovery path. Do not enable strict SEP
  unlock as part of an update.
- Keep `STAGE2_SECVER` in the signer configuration at or above the version
  verified at boot. See `aurora-secboot status` for that version. The
  updater checks it again on retry. `--allow-downgrade` applies only to
  release comparisons. The enrolled Stage 1 minimum and any existing
  recovery images stay unchanged.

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
The Stage 1 image and Stage 2 payload measurements must both report the
signed candidate's security version.

Never reboot based on a package transaction alone. Check for an explicitly
armed trial and allow an existing trial to finish. Check
`journalctl -b -u aurora-stage2-commit.service` after a trial boot.
A successful offline test gives no evidence of physical machine recovery.
