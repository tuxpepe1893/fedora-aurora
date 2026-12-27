# Fedora 45 J715 owner inputs

This opt-in source staging tool prepares four RPM specs in a new directory. It leaves shared-release specs, kernel settings and the feed untouched. The regular aurora-firstboot source at 062c96e accepts strict verification but rejects the strict Stage 2 hook argument. The owner updater needs **both**. Keep the payload requirement enabled.

The staged inputs select Platform 11ba20ac for aurora-secboot, Aura e64e6513 for the unprovisioned enforcing template and its matching userspace tool, and U-Boot d417229f for Fedora 45. The updater is the reviewed Fedora tree identified by TREES in stage.py. The owner label increments the local owner sequence from 7 to 8. The shared ESP build, Stage 1 sources and three published Stage 1 binaries keep their existing pins. The owner package releases contain j715owner1 and require matching EVRs of the other owner components. The template already requires its exact parent. Other subpackages produced by the firstboot spec are outside this matched set.

## Offline staging and checks

Use a clean Fedora Git checkout with its committed trees available. BOOT must contain local aura, aurora-platform and u-boot Git repositories with the pinned commits. STOCK must contain the three original Aura archives whose digests are in sources.json. The filenames are aura-c4de841f0bb7688824ddddbe892be85ed1edf91e.tar.gz, aura-stage1-11f47bfdc777da4dbbc44524ffe83883099c4c5e.tar.gz and aura-1.0.0b23-stage1.zip. Use a fresh, absolute OUT path without spaces. Run as an unprivileged user in a disposable Fedora 45 aarch64 build environment.

    /usr/bin/python3 -ISB tools/j715-owner/stage.py "$BOOT" "$STOCK" "$OUT"
    (cd "$OUT" && sha256sum -c SHA256SUMS)
    for spec in "$OUT"/SPECS/*.spec; do
        rpmbuild --define "_topdir $OUT" -bp "$spec" || exit 1
    done
    J715_OWNER_ROOT="$OUT" /usr/bin/python3 -SB tools/j715-owner/test_stage.py -v

The tests inspect the prepared source, parse CLI arguments without invoking the selected commands, verify the stock binary hashes, check the owner dependency locks, and ensure incomplete tools and disabled GL2 are rejected. The correct runtime tool must occupy /usr/share/aura/tools/secboot_sign.py. An older owner_secboot_sign.py takes precedence if present. Verify the actual target image separately before deployment.

The scratch preparation is neither a full binary build nor a signing procedure. A full build needs the declared BuildRequires, the matching Rust source and all required vendored inputs. Keep the ordinary RPM checks, including U-Boot's seed check. This staging tool cannot establish trusted UKI, image and payload signatures, firmware pinning, permitted DTB transitions, package publication or physical recovery. A changed measured tree still blocks kernel-only replacement.
