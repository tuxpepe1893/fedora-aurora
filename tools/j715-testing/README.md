# J715 Fedora 45 testing repository

Independent experimental ARM64 packages for recoverable test machines. This overlay carries the owner Stage 2 prototype and its matched dependencies. The profile is inactive by default. No boot policy is enrolled by the publisher. A working fallback, independent LUKS unlock and tested recovery are required before a real trial. Keep macOS.

The [public repository](https://j715-fedora-testing.tatikashvilid.workers.dev/) and its [disabled repository definition](https://j715-fedora-testing.tatikashvilid.workers.dev/j715-testing.repo) are served by Cloudflare. Compare release.sha256 with the signed manifest from the public service. The scheduled workflow runs check-live.py to compare the key, manifest, package inventory and signed repository index against the pinned release. After a reviewed publication or rollback, update release.sha256 and the input baseline together. Keep the previous manifest digest for recovery.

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

Use a dedicated GNUPGHOME outside this checkout. Verify the public key fingerprint independently before trusting any RPMs. The initial test key is D53CCE68B2E685C7B80CC56568F0AFA60BE3B332 and expires on 21 March 2027. Replace it through a reviewed key rotation before expiry. Do not import it into the system database for testing.

    /usr/bin/python3 build.py --review baseline.json --source-hashes sources.json \
      --fingerprint "$FINGERPRINT" --origin "$HTTPS_ORIGIN" --inputs "$INPUT" --output "$SITE"
    /usr/bin/python3 publish.py "$SITE" --worker "$WORKER" --fingerprint "$FINGERPRINT"

When refreshing the same signing key, pass `--previous-site DIR` to build.py with the previous release directory. It reuses the exact signed bytes of packages with unchanged paths, including split sources. Every part must match the checkout's pinned release.sha256. Every RPM must pass signature checks and match the reviewed header. A mismatch stops the build. Bump the RPM release when changing package contents. This lets DNF use cached metadata for unchanged packages.

The second command checks the signed manifests, repeats upstream comparison and asks the Cloudflare CLI to validate an assets-only deployment. Its default is a dry run. The HTTPS origin must match the chosen deployment. The repo file is disabled and limited to the five selected packages. Test with an isolated DNF cache. Record the printed manifest digest for rollback.

## Publish and roll back

Only use the public deploy mode for approved public builds. Use a dedicated GCS bucket with uniform access and enforced public access prevention, and a dedicated Cloudflare Worker with the matching name and address. No cloud credentials belong inside the release. The authenticated gcloud and cf CLIs use the operator's own configuration.

    /usr/bin/python3 publish.py "$SITE" --worker "$WORKER" --fingerprint "$FINGERPRINT" \
      --bucket "$BUCKET" --publish

This creates a new private snapshots/<manifest-digest>.tar object with a generation precondition, reads it back, compares the bytes and rechecks every signed file before deployment. Deployments replace the Worker version as one unit. Public files include the corresponding sources. Reassemble large sources in numeric order with cat *.src.rpm.part* only when exactly one set of parts is present. Verify SHA256SUMS and its detached signature first and verify the reassembled SRPM signature too.

To redeploy an earlier trusted release from the same bucket, use its independently recorded manifest digest and original key. This explicit rollback skips the current upstream freshness comparison.

    /usr/bin/python3 publish.py "$SITE" --worker "$WORKER" --fingerprint "$FINGERPRINT" \
      --bucket "$BUCKET" --restore "$OLD_DIGEST"

Restoring repository contents does not downgrade any installed system. Backup and test the device boot chain separately. This project never uploads private keys, mutable device recovery material, macOS content or live system images.
