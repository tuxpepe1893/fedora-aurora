# Offline J715 binary feed audit

The public Fedora 45 aarch64 baseline has SHA256SUMS digest
`557516b998818ae10505034f1b74fb2be92bf0fed9ccd32fb63cb75897353d2d`.
It lists 27 signed binaries, including kernel-aurora
`7.4.0-95.fc45.aurora.sprr`, and no SRPM. The [historical ProRes
snapshot](../j715-testing/README.md) has its own manifest and format.
The existing scheduled check still targets that snapshot.

Supply a stable, local copy of the public site containing SHA256SUMS,
SHA256SUMS.asc and exactly the listed files. Preserve relative paths.
For index.html use the bytes served at the site root after the same-origin
redirect. Keep private writable temporary storage outside both inputs.
Run unprivileged without networking on Fedora 45 with Python, GnuPG,
rpmkeys, rpm and zstd. From this directory run

```sh
python3 -B -m unittest -v
python3 -B audit.py "$baseline"
python3 -B audit.py "$baseline" --site "$candidate" --sha256 "$reviewed_digest"
```

Obtain the candidate digest independently. Never derive trust from the
candidate itself. Each site is copied into separate temporary storage.
The audit checks the pinned checkout certificate, detached manifest and
repomd signatures, all file digests, metadata and signed RPM headers.
A different digest always fails comparison, even for a valid newer
release with unchanged packages. Review such releases separately.
The check establishes identity with a snapshot, not freshness.

Keep the public repository disabled. Compare its existing `includepkgs`
with the exact package names from the verified index and RPM headers.
Reject extras, missing names, duplicates and wildcards. Never widen the
list or enable the repository to resolve a discrepancy. The audit does
not install, configure, sign, upload or authorize a release.
