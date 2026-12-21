#!/usr/bin/python3
# SPDX-License-Identifier: MIT
"""Verify a signed release, archive it privately, then deploy its static assets."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def run(*cmd, cwd=None):
    return subprocess.run(cmd, cwd=cwd, check=True, stdout=subprocess.PIPE).stdout


def sha(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def verify(site, trust, work):
    sums = site / 'SHA256SUMS'
    require(not any(p.is_symlink() for p in site.rglob('*')), 'links are not allowed')
    key = site / 'RPM-GPG-KEY-j715-testing'
    fingerprints = [row.split(':')[9] for row in run('gpg', '--batch', '--with-colons',
                    '--show-keys', key).decode().splitlines() if row.startswith('fpr:')]
    require(fingerprints == [trust], 'unexpected key')
    ring = work / 'verified.gpg'
    ring.write_bytes(run('gpg', '--dearmor', '--output', '-', key))
    for p in [sums, site / 'fedora/45/aarch64/repodata/repomd.xml']:
        run('gpgv', '--keyring', ring, str(p) + '.asc', p)
    listed = set()
    for line in sums.read_text().splitlines():
        digest, path = line.split('  ', 1)
        require(re.fullmatch(r'[a-zA-Z0-9~+_./-]+', path) and '..' not in path
                and not path.startswith('/') and path not in listed, 'invalid path')
        require(sha(site / path) == digest, 'bad checksum: ' + path)
        listed.add(path)
    actual = {p.relative_to(site).as_posix() for p in site.rglob('*') if p.is_file()}
    require(actual == listed | {'SHA256SUMS', 'SHA256SUMS.asc'}, 'extra files in site')
    require('enabled=0\n' in (site / 'j715-testing.repo').read_text(), 'must be opt-in')
    return sha(sums)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('site', type=Path)
    ap.add_argument('--fingerprint', required=True, help='trusted signing fingerprint from outside the site')
    ap.add_argument('--worker', required=True)
    ap.add_argument('--bucket', help='existing dedicated private GCS bucket name')
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument('--publish', action='store_true')
    mode.add_argument('--restore', metavar='SHA256', help='restore this archived manifest digest to Cloudflare')
    args = ap.parse_args()
    require(re.fullmatch('[a-z0-9-]{3,63}', args.worker), 'invalid worker name')
    if args.publish or args.restore:
        require(args.bucket and re.fullmatch('[a-z0-9-]{3,63}', args.bucket), 'specify a GCS bucket')
    if args.restore:
        require(re.fullmatch('[a-f0-9]{64}', args.restore), 'expected a manifest digest')
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        site = work / 'site'
        archive = work / 'release.tar'
        if not args.restore:
            shutil.copytree(args.site, site, symlinks=True)
            digest = verify(site, args.fingerprint, work)
            run('/usr/bin/python3', '-I', HERE / 'track.py', '--manifest', site / 'upstream.json')
            with tarfile.open(archive, 'w') as f:
                for p in sorted(site.rglob('*')):
                    if p.is_file():
                        f.add(p, arcname=p.relative_to(site), recursive=False)
        else:
            digest = args.restore
        print('Manifest:', digest, flush=True)
        if args.publish or args.restore:
            bucket = 'gs://' + args.bucket
            remote = bucket + '/snapshots/' + digest + '.tar'
            info = json.loads(run('gcloud', 'storage', 'buckets', 'describe', bucket, '--format=json'))
            require(info.get('public_access_prevention') == 'enforced', 'enforce bucket privacy first')
            if args.publish:
                require('example.invalid' not in (site / 'j715-testing.repo').read_text(),
                        'replace the rehearsal origin before publishing')
                run('gcloud', 'storage', 'cp', '--if-generation-match=0', archive, remote)
            received = work / 'received.tar'
            run('gcloud', 'storage', 'cp', remote, received)
            if args.publish:
                require(sha(received) == sha(archive), 'archive readback differs')
            site = work / 'restored'
            with tarfile.open(received) as f:
                require(all(m.isfile() for m in f), 'unexpected archive contents')
                f.extractall(site, filter='data')
            proof = work / 'proof'
            proof.mkdir()
            require(verify(site, args.fingerprint, proof) == digest, 'wrong release')
        # Cloudflare consumes this control file and never serves it as an asset.
        (site / '_headers').write_text('/*\n  Cache-Control: no-store\n  X-Content-Type-Options: nosniff\n')
        runner = work / args.worker
        runner.mkdir()
        (runner / 'package.json').write_text(json.dumps({'name': args.worker, 'private': True}))
        cmd = ['cf', 'deploy', str(site)]
        subprocess.run(cmd + ['--dry-run'], cwd=runner, check=True)
        if args.publish or args.restore:
            subprocess.run(cmd, cwd=runner, check=True)


if __name__ == '__main__':
    main()
