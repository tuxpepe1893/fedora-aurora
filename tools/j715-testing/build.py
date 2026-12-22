#!/usr/bin/python3
# SPDX-License-Identifier: MIT
"""Sign a reviewed collection of binary RPMs and corresponding SRPMs offline."""
import argparse
import hashlib
import html
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def check(*args):
    return subprocess.check_output(args)


def digest(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def package_info(p, db=None):
    require(p.is_file() and not p.is_symlink(), 'expected an ordinary RPM')
    require(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+~-]+\.rpm', p.name), 'bad filename')
    return check('rpm', *(['--dbpath', db] if db else []), '-qp', '--qf', '%{NAME} %{SOURCERPM} %{SHA256HEADER}', p).decode().split()


def sign(file, fingerprint):
    check('gpg', '--batch', '-u', fingerprint, '--armor', '--detach-sign', file)
    check('gpgv', '--keyring', str(file.parents[0] / '.verify-key.gpg'),
          str(file) + '.asc', file)


def sign_file(p, fp, key):
    pub = p.parent / '.verify-key.gpg'
    pub.write_bytes(key)
    try:
        sign(p, fp)
    finally:
        pub.unlink()


def reuse_signed(previous, dest, relative, pins):
    """Reassemble the previously pinned signed package, if this path existed."""
    parts = sorted(name for name in pins if name.startswith(relative + '.part'))
    if relative in pins:
        require(not parts, 'ambiguous prior package')
        parts = [relative]
    elif parts:
        require(parts == [relative + '.part%03d' % i for i in range(len(parts))],
                'nonconsecutive source parts')
    else:
        return False
    # Copy only the exact bytes whose hashes were pinned in the checkout.
    # The caller checks the signer and compares the RPM header with the
    # newly reviewed input, including the payload digest.
    with dest.open('wb') as out:
        for part in parts:
            src = previous / part
            require(src.is_file() and not src.is_symlink(), 'missing prior package')
            data = src.read_bytes()
            require(hashlib.sha256(data).hexdigest() == pins[part], 'prior package mismatch')
            out.write(data)
    return True


def require_prores(report):
    """Limit publication to the matched GStreamer pair from one build."""
    name = 'gstreamer1-plugins-good'
    packages = report['packages']
    require(len(packages) == 2 and {p['name'] for p in packages} == {name, name + '-qt6'},
            'expected only the ProRes plugin and its matching Qt6 package')
    require(len({p['evr'] for p in packages}) == 1
            and all(p['arch'] == 'aarch64' and p['source'] == name for p in packages),
            'expected matching aarch64 builds from the GStreamer source')


def build(args, work):
    fp = args.fingerprint.upper()
    require(re.fullmatch('[A-F0-9]{40}', fp), 'expected full signing fingerprint')
    require(re.fullmatch(r'https://[a-zA-Z0-9.-]+', args.origin), 'use an HTTPS origin')
    src = args.inputs
    binary = sorted((src / 'binary').glob('*.rpm'))
    sources = sorted((src / 'source').glob('*.src.rpm'))
    baseline = json.loads(args.review.read_text())
    require(baseline['status'] == 'ready', 'build baseline has not passed review')
    require_prores(baseline)
    pins = {item['name']: item['sha256'] for item in baseline['packages']}
    require(pins and len(binary) == len(pins), 'unexpected package count')
    expected = set()
    for rpm in binary:
        name, source, _ = package_info(rpm)
        require(pins.pop(name, None) == digest(rpm), 'unreviewed package: ' + name)
        expected.add(source)
    require({p.name for p in sources} == expected, 'supply exactly the matching source RPMs')
    require({p.name: digest(p) for p in sources} == json.loads(args.source_hashes.read_text()),
            'source checksums differ from review')
    # Recheck immediately before signing. Hold on a changed recipe or superseding EVR.
    fresh = check('/usr/bin/python3', '-I', HERE / 'track.py', '--manifest', args.review.resolve())
    site = work / 'site'
    repo = site / 'fedora' / '45' / 'aarch64'
    pkgs = repo / 'Packages'
    pkgs.mkdir(parents=True)
    srpms = site / 'sources'
    srpms.mkdir()
    key = check('gpg', '--batch', '--export', fp)
    require(key == check('gpg', '--batch', '--dearmor', '--output', '-',
                         HERE / 'RPM-GPG-KEY-j715-testing'), 'key differs from the reviewed pin')
    require(key, 'missing signing key')
    pub = site / 'RPM-GPG-KEY-j715-testing'
    pub.write_bytes(check('gpg', '--batch', '--armor', '--export', fp))
    db = work / 'rpmdb'
    db.mkdir()
    check('rpmkeys', '--dbpath', db, '--import', pub)
    prior_hashes = {}
    if args.previous_site:
        for line in (HERE / 'release.sha256').read_text().splitlines():
            checksum, path = line.split('  ', 1)
            require(path not in prior_hashes, 'duplicate path in release.sha256')
            prior_hashes[path] = checksum
    for p in binary + sources:
        require(re.fullmatch('gstreamer1-plugins-good(?:-qt6)?-[0-9].*', p.name),
                'unexpected ProRes package filename')
        dest = (pkgs if p in binary else srpms) / p.name
        shutil.copyfile(p, dest)
        info = package_info(dest)
        with subprocess.Popen(['rpm2cpio', dest], stdout=subprocess.PIPE) as stream:
            previous = b''
            while data := stream.stdout.read(1 << 20):
                block = previous + data
                require(not re.search(rb'/home/[^/\x00\s]+/\.(cargo|rustup)/|BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY', block),
                        'check local paths and key material in ' + p.name)
                previous = block[-512:]
            require(stream.wait() == 0, 'could not inspect payload')
        if p in binary:
            require(digest(dest) == next(x['sha256'] for x in baseline['packages']
                                        if x['name'] == info[0]), 'input changed')
        else:
            require(digest(dest) == json.loads(args.source_hashes.read_text())[p.name], 'source changed')
        if not reuse_signed(args.previous_site, dest, dest.relative_to(site).as_posix(), prior_hashes):
            check('rpmsign', '--define', '_openpgp_sign_id ' + fp, '--addsign', dest)
        result = check('rpmkeys', '--dbpath', db, '--checksig', '--verbose', dest).decode()
        require('fingerprint: ' + fp.lower() + ': OK' in result, 'signer mismatch')
        require(info == package_info(dest, db), 'RPM header changed')
        # Keep source RPMs retrievable through the static asset size limit.
        if dest.stat().st_size > 24 * 1024**2:
            require(dest.parent == srpms, 'binary exceeds hosting limit')
            with dest.open('rb') as stream:
                i = 0
                while chunk := stream.read(20 * 1024**2):
                    dest.with_suffix('.rpm.part%03d' % i).write_bytes(chunk)
                    i += 1
            dest.unlink()
    check('createrepo_c', '--checksum', 'sha256', '--unique-md-filenames', repo)
    sign_file(repo / 'repodata/repomd.xml', fp, key)
    (site / 'upstream.json').write_bytes(fresh)
    (site / 'j715-testing.repo').write_text(f"""[j715-testing]
name=J715 ProRes encoder testing - Fedora 45 aarch64
baseurl={args.origin}/fedora/45/aarch64/
enabled=0
priority=1
gpgcheck=1
repo_gpgcheck=1
gpgkey={args.origin}/{pub.name}
sslverify=1
skip_if_unavailable=0
metadata_expire=1h
includepkgs={' '.join(sorted(item['name'] for item in baseline['packages']))}
""")
    links = [p.relative_to(site).as_posix() for p in sorted(site.rglob('*')) if p.is_file()]
    links += ['SHA256SUMS', 'SHA256SUMS.asc']
    page = (HERE / 'index.html').read_text()
    page = page.replace('@FP@', fp).replace('@RELEASE@', html.escape(json.loads(fresh)['release']))
    groups = {tag: [] for tag in ['TRUST', 'BIN', 'SRC', 'META']}
    for link in links:
        if '/Packages/' in link:
            group = 'BIN'
        elif link.startswith('sources/'):
            group = 'SRC'
        elif '/repodata/' in link or link == 'upstream.json':
            group = 'META'
        else:
            group = 'TRUST'
        groups[group].append(f'<li><a href="{html.escape(link)}">{html.escape(Path(link).name)}</a></li>')
    for group, items in groups.items():
        page = page.replace('@' + group + '@', '<ul>' + ''.join(items) + '</ul>')
    (site / 'index.html').write_text(page)
    sums = site / 'SHA256SUMS'
    sums.write_text(''.join(digest(p) + '  ' + p.relative_to(site).as_posix() + '\n'
                            for p in sorted(site.rglob('*')) if p.is_file()))
    sign_file(sums, fp, key)
    require(not args.output.exists(), 'choose a fresh output path')
    site.rename(args.output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fingerprint', required=True)
    parser.add_argument('--origin', required=True)
    parser.add_argument('--previous-site', type=Path,
                        help='preserve signed RPMs matching the pinned release.sha256')
    for name in ['review', 'source-hashes', 'inputs', 'output']:
        parser.add_argument('--' + name, required=True, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir=args.output.resolve().parent) as scratch:
        build(args, Path(scratch))
