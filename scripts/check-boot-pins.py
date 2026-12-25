#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Refuse an image whose boot chain is not the one this repository pins.

  check-boot-pins.py --root ROOT --fedora-release 45 [--edge]
  check-boot-pins.py --boot-bin ESP/m1n1/boot.bin [--boot-bin ...]

--root compares the installed uboot-aurora and kernel-aurora-core versions
(the image's rpm database) with the version and release their specs build
for that Fedora release (packages/<name>/f45/<name>.spec for Fedora 45 when
present, as build-rpm uses it). An image built from a repository that does
not carry the pinned packages yet installs the older ones without an error
from dnf; this check turns that into a failed build. --edge skips the kernel:
an Edge image installs the kernel of its Edge snapshot, and
scripts/edge-image-proof.py records exactly that kernel.

--boot-bin reads the U-Boot banner from a composed Stage 2 (the gzip members
after aura and the device trees) and requires its -g<commit> to be the
uboot-aurora commit in sources.json.
"""
import argparse
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
# Installed package -> the recipe whose version and release it must carry.
PINNED_PACKAGES = {
    'uboot-aurora': 'uboot-aurora',
    'kernel-aurora-core': 'kernel-aurora',
}
KERNEL_PACKAGES = {'kernel-aurora-core'}
# Where an image keeps its rpm database (Fedora 36 and later, then the old place).
RPMDB_PATHS = ('usr/lib/sysimage/rpm', 'var/lib/rpm')
UBOOT_COMMIT = re.compile(r'-g([0-9a-f]{7,40})(?![0-9a-zA-Z])')


class Mismatch(Exception):
    pass


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def bootchain(repo=ROOT):
    return load('bootchain', repo / 'packages/update-aura/bootchain.py')


def recipe_spec(name, release, repo=ROOT):
    """The spec build-rpm builds NAME from for Fedora RELEASE."""
    spec = repo / 'packages' / name / f'{name}.spec'
    overlay = repo / 'packages' / name / f'f{release}' / f'{name}.spec'
    return overlay if str(release) != '44' and overlay.is_file() else spec


def recipe_evr(name, release, repo=ROOT):
    """(epoch, version, release) the recipe builds for Fedora RELEASE."""
    evr = load('check_published_evr', repo / 'scripts/check-published-evr.py')
    epoch, version, rel = evr.spec_evr(recipe_spec(name, release, repo), str(release))
    if not version or not rel or '%' in version + rel:
        raise ValueError(f'packages/{name}: cannot read the version its spec builds')
    return epoch or '0', version, rel


def pinned_uboot_commit(repo=ROOT):
    return json.loads((repo / 'sources.json').read_text())['uboot-aurora']['commit']


def rpm_query(root, packages):
    """`NAME EPOCHNUM VERSION RELEASE` lines for PACKAGES in ROOT's rpm database.

    The database is queried from a copy: the image root is mounted read-only
    and its filesystems are already sealed.
    """
    database = next((Path(root) / path for path in RPMDB_PATHS if (Path(root) / path).is_dir()), None)
    if database is None:
        raise Mismatch(f'{root} has no rpm database')
    with tempfile.TemporaryDirectory() as scratch:
        copy = Path(scratch) / 'rpm'
        shutil.copytree(database, copy)
        result = subprocess.run(
            ['rpm', '--dbpath', str(copy), '-q', '--qf', '%{NAME} %{EPOCHNUM} %{VERSION} %{RELEASE}\n', *packages],
            capture_output=True, text=True)
    # rpm -q exits 1 when a package is missing and says so on stdout.
    return result.stdout


def installed_versions(root, packages):
    """{package: [(epoch, version, release), ...]} of PACKAGES installed in ROOT."""
    found = {}
    for line in rpm_query(root, packages).splitlines():
        fields = line.split()
        if len(fields) == 4 and fields[0] in packages:
            found.setdefault(fields[0], []).append(tuple(fields[1:]))
    return found


def check_packages(root, fedora_release, edge=False, repo=ROOT):
    wanted = [package for package in PINNED_PACKAGES if not (edge and package in KERNEL_PACKAGES)]
    installed = installed_versions(root, wanted)
    problems = []
    for package in wanted:
        recipe = PINNED_PACKAGES[package]
        want = recipe_evr(recipe, fedora_release, repo)
        have = installed.get(package, [])
        if not have:
            problems.append(f'{package} is not installed (pinned {want[1]}-{want[2]})')
        for evr in have:
            if evr != want:
                problems.append(f'{package} {evr[1]}-{evr[2]} is installed, but '
                                f'{recipe_spec(recipe, fedora_release, repo).relative_to(repo)} '
                                f'builds {want[1]}-{want[2]}')
    if problems:
        raise Mismatch('; '.join(problems))
    return {package: '{1}-{2}'.format(*installed[package][0]) for package in wanted}


def gzip_members(data, start):
    """Every gzip member from `start` on, decompressed, until the data ends."""
    out = []
    while data[start:start + 2] == b'\x1f\x8b':
        stream = zlib.decompressobj(wbits=31)
        try:
            out.append(stream.decompress(data[start:]))
        except zlib.error:
            break
        if not stream.eof:
            break
        start = len(data) - len(stream.unused_data)
    return out


def stage2_uboot_version(image, chain=None):
    """The U-Boot banner version in a composed Stage 2, or None."""
    chain = chain or bootchain()
    trees = chain.stage2_dtbs(image)
    if not trees:
        return None
    blob = b''.join(trees)
    offset = image.find(blob)
    if offset < 0:
        return None
    for member in gzip_members(image, offset + len(blob)):
        version = chain.uboot_version(member)
        if version:
            return version
    return None


def check_boot_bin(path, repo=ROOT, chain=None):
    pinned = pinned_uboot_commit(repo)
    version = stage2_uboot_version(Path(path).read_bytes(), chain)
    if version is None:
        raise Mismatch(f'{path} carries no U-Boot banner after its device trees')
    match = UBOOT_COMMIT.search(version)
    if not match:
        raise Mismatch(f'{path}: U-Boot {version} names no source commit')
    if not pinned.startswith(match[1]):
        raise Mismatch(f'{path}: U-Boot {version} was built from {match[1]}, '
                       f'but sources.json pins uboot-aurora {pinned[:12]}')
    return version


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--root', help='the image root (its rpm database)')
    parser.add_argument('--fedora-release', help='Fedora release of the image (selects the f45 specs)')
    parser.add_argument('--edge', action='store_true', help='Edge image: its kernel is the Edge snapshot one')
    parser.add_argument('--boot-bin', action='append', default=[], help="a Stage 2 on the image's ESP")
    args = parser.parse_args(argv)
    if not args.root and not args.boot_bin:
        parser.error('--root or --boot-bin required')
    if args.root and not args.fedora_release:
        parser.error('--root needs --fedora-release')
    try:
        if args.root:
            for package, version in check_packages(args.root, args.fedora_release, args.edge).items():
                print(f'boot pins: {package} {version} matches its spec')
        for path in args.boot_bin:
            print(f'boot pins: {path} carries U-Boot {check_boot_bin(path)}')
    except (Mismatch, OSError, KeyError, ValueError, subprocess.SubprocessError) as error:
        print(f'boot pins: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
