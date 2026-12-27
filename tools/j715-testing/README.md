# Historical J715 Fedora 45 ProRes release

**Do not publish or restore this snapshot over a newer package set.** The instructions below document the two-package release only. Its immutable `release.sha256` has SHA-256 `74504138d6e909d5686b2d78834721d4ea79aaa1e9072fff1c4eaed25ab39682`. Both aarch64 packages are version `1.28.10-2.fc45.aurora3~local1`. The manifest also lists one source RPM.

The separately reviewed [public baseline](../j715-feed-audit/README.md) contains 27 signed binaries including kernel release 95 and no source RPM. Keep the releases separate. A mismatch with this historical pin is expected for that baseline. Never refresh the historical pin to silence a check.

This historical overlay packaged one GStreamer change for the Apple ProRes encoder. The driver finalizes the coded buffer size after the raw input format is selected. The patch refreshes that size before GStreamer allocates its pool. Only **gstreamer1-plugins-good** and **gstreamer1-plugins-good-qt6** are in the binary index. The Qt6 subpackage requires the exact main package release. This snapshot excluded all boot components.

The submitted recipe is [26e6ec5b](https://github.com/tuxpepe1893/fedora-aurora/commit/26e6ec5b963ea81834815e2c817db55b4374e8d7). The local source RPM adds `~local1` to the release so a subsequent official `.aurora3` sorts higher. The definition uses the same priority as Aurora on this Fedora 45 installation. It pins the package names and enables both package and metadata signature verification. Other installations must opt in. For a package rollback, disable this repository and reinstall the matching pair from the signed Aurora repository or a verified offline copy. Republishing older repository contents cannot revert installed software.

The [scheduled readback](check-live.py) compares the public service's key, signed manifest and repository index with this historical release. Preserve the original manifest and its input baseline together. Review each later release against its own independently recorded digest and disabled repository definition.

## Verify the inputs

Use Fedora 45 with git, python3-rpm, GnuPG, zstd, createrepo_c and rpm-sign. From this directory, check the signed Aurora testing feed and official source recipes. The fork runs this check daily and on demand. It never builds or deploys in CI.

    /usr/bin/python3 -B -m unittest discover
    /usr/bin/python3 track.py --manifest baseline.json

A check exits 0 when the builds are newer and their source recipes match, 2 when review or a rebuild is needed, and 1 on a verification error. The baseline records the **unsigned** binary inputs from a reviewed local build. The distribution manifest SHA256SUMS covers the **signed** files. The Aurora signing key verifies only the official feed. The separate J715 key signs the overlay.

For a new build, use an empty input folder with binary/ containing the selected binary RPMs and source/ containing the exact corresponding source RPMs. Review source correspondence, provenance, licenses and the results of the package and guest tests. Use the official commit the builds were based on.

    /usr/bin/python3 track.py --base "$BASE" --previous baseline.json "$INPUT"/binary/*.rpm > candidate.json
    (cd "$INPUT/source" && sha256sum *.src.rpm)

Review the report and refresh baseline.json and the filename-to-SHA256 map in sources.json together. A failing check must never replace the previous baseline. The tracker never automatically accepts or re-signs upstream code.

## Prepare a signed release

Use a dedicated GNUPGHOME outside this checkout. Verify the public key fingerprint independently before trusting any RPMs. The initial test key is D53CCE68B2E685C7B80CC56568F0AFA60BE3B332 and expires on 21 March 2027. Replace it through a reviewed key rotation before expiry. Use an isolated keyring for verification. Check the fingerprint before allowing DNF to trust the signing key on a machine that opts in.

    /usr/bin/python3 build.py --review baseline.json --source-hashes sources.json \
      --fingerprint "$FINGERPRINT" --origin "$HTTPS_ORIGIN" --inputs "$INPUT" --output "$SITE"
    /usr/bin/python3 publish.py "$SITE" --worker "$WORKER" --fingerprint "$FINGERPRINT"

When refreshing the same signing key, pass `--previous-site DIR` to build.py with the previous release directory. It reuses the exact signed bytes of packages with unchanged paths, including split sources. Every part must match the checkout's pinned release.sha256. Every RPM must pass signature checks and match the reviewed header. A mismatch stops the build. Bump the RPM release when changing package contents. This lets DNF use cached metadata for unchanged packages.

The second command checks the signed manifests, repeats upstream comparison and asks the Cloudflare CLI to validate an assets-only deployment. Its default is a dry run. The HTTPS origin must match the chosen deployment. The repo file is disabled and limited to the two matched GStreamer packages. Test with an isolated DNF cache. Record the printed manifest digest for rollback.

## Publish and roll back

Only use the public deploy mode for approved public builds. Use a dedicated GCS bucket with uniform access and enforced public access prevention, and a dedicated Cloudflare Worker with the matching name and address. No cloud credentials belong inside the release. The authenticated gcloud and cf CLIs use the operator's own configuration.

    /usr/bin/python3 publish.py "$SITE" --worker "$WORKER" --fingerprint "$FINGERPRINT" \
      --bucket "$BUCKET" --publish

This creates a new private snapshots/<manifest-digest>.tar object with a generation precondition, reads it back, compares the bytes and rechecks every signed file before deployment. Deployments replace the Worker version as one unit. Public files include the corresponding sources. Verify SHA256SUMS and its detached signature first and check the source RPM signature too.

To redeploy an earlier trusted release from the same bucket, use its independently recorded manifest digest and original key. This explicit rollback skips the current upstream freshness comparison.

    /usr/bin/python3 publish.py "$SITE" --worker "$WORKER" --fingerprint "$FINGERPRINT" \
      --bucket "$BUCKET" --restore "$OLD_DIGEST"

Restoring repository contents does not downgrade any installed system. The previous boot-package archive is kept privately for recovery. Do not re-publish it as a ProRes release. This project never uploads private keys, mutable device recovery material, macOS content or live system images.
