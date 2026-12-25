"""scripts/check-boot-pins.py: an image must carry the pinned U-Boot and kernel.

On 20 Dec images were built from a repository that still served the previous
uboot-aurora (U-Boot g2b7cca5b) after the pin moved to e03891d1; nothing
failed. These cases pin that down for Fedora images.
"""
from pathlib import Path
import gzip
import importlib.util
import json
import os
import stat
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts/check-boot-pins.py'


def load():
    spec = importlib.util.spec_from_file_location('check_boot_pins', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pins = load()
COMMIT = pins.pinned_uboot_commit()


def evr(name, release):
    _, version, rel = pins.recipe_evr(name, release)
    return version, rel


def stage2(*members, trees=2):
    """aura, then FDTs, then gzip members: the shape update-aura composes."""
    fdt = b'\xd0\x0d\xfe\xed' + (64).to_bytes(4, 'big') + bytes(56)
    return b'aura' + bytes(60) + fdt * trees + b''.join(gzip.compress(m) for m in members)


def banner(commit):
    # uboot-aurora.spec's .scmversion: -aurora-src.<commit time>-g<12 hex>.
    return (b'\0junk\0U-Boot 2026.07-aurora-src.20261220101010-g' + commit[:12].encode() +
            b' (Dec 20 2026 - 10:10:10 +0000)\0more')


class Packages(unittest.TestCase):
    """The rpm database is read with the real rpm command line, from a fake rpm."""

    def root(self, packages):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        (base / 'root/usr/lib/sysimage/rpm').mkdir(parents=True)
        (base / 'root/usr/lib/sysimage/rpm/rpmdb.sqlite').write_text(
            ''.join(f'{name} 0 {version} {release}\n' for name, version, release in packages))
        # Answers `rpm --dbpath DB -q --qf FMT NAME...` from DB/rpmdb.sqlite.
        rpm = base / 'bin/rpm'
        rpm.parent.mkdir()
        rpm.write_text('''#!/bin/sh
[ "$1" = --dbpath ] && [ "$3" = -q ] && [ "$4" = --qf ] || exit 2
db=$2; shift 5
status=0
for name in "$@"; do
  grep "^$name " "$db/rpmdb.sqlite" || { echo "package $name is not installed"; status=1; }
done
exit $status
''')
        rpm.chmod(rpm.stat().st_mode | stat.S_IXUSR)
        path = os.environ.get('PATH', '')
        os.environ['PATH'] = f'{rpm.parent}:{path}'
        self.addCleanup(os.environ.__setitem__, 'PATH', path)
        return str(base / 'root')

    def pinned(self, release, **override):
        rows = {'uboot-aurora': evr('uboot-aurora', release),
                'kernel-aurora-core': evr('kernel-aurora', release)}
        rows.update(override)
        return [(name, *row) for name, row in rows.items()]

    def test_pinned_versions_pass(self):
        for release in ('44', '45'):
            with self.subTest(release=release):
                root = self.root(self.pinned(release))
                self.assertEqual(pins.check_packages(root, release), {
                    'uboot-aurora': '-'.join(evr('uboot-aurora', release)),
                    'kernel-aurora-core': '-'.join(evr('kernel-aurora', release))})
                self.assertEqual(pins.main(['--root', root, '--fedora-release', release]), 0)

    def test_dist_tag_is_part_of_the_pin(self):
        version, release = evr('uboot-aurora', '45')
        self.assertIn('.fc45', release)
        root = self.root(self.pinned('45', **{'uboot-aurora': (version, release.replace('.fc45', '.fc44'))}))
        with self.assertRaisesRegex(pins.Mismatch, 'uboot-aurora'):
            pins.check_packages(root, '45')

    def test_older_uboot_fails(self):
        version, release = evr('uboot-aurora', '45')
        older = str(int(release.split('.')[0]) - 1) + '.fc45'
        root = self.root(self.pinned('45', **{'uboot-aurora': (version, older)}))
        with self.assertRaisesRegex(pins.Mismatch, f'uboot-aurora {version}-{older} is installed'):
            pins.check_packages(root, '45')
        self.assertEqual(pins.main(['--root', root, '--fedora-release', '45']), 1)

    def test_older_kernel_fails_except_on_edge(self):
        root = self.root(self.pinned('45', **{'kernel-aurora-core': ('7.3.0', '1.fc45.aurora')}))
        with self.assertRaisesRegex(pins.Mismatch, 'kernel-aurora-core 7.3.0-1.fc45.aurora'):
            pins.check_packages(root, '45')
        # Edge installs its snapshot's kernel; edge-image-proof.py records it.
        self.assertEqual(pins.check_packages(root, '45', edge=True),
                         {'uboot-aurora': '-'.join(evr('uboot-aurora', '45'))})
        self.assertEqual(pins.main(['--root', root, '--fedora-release', '45', '--edge']), 0)

    def test_a_second_kernel_must_be_the_pinned_one_too(self):
        rows = self.pinned('45') + [('kernel-aurora-core', '7.3.0', '1.fc45.aurora')]
        with self.assertRaisesRegex(pins.Mismatch, 'kernel-aurora-core 7.3.0-1.fc45.aurora'):
            pins.check_packages(self.root(rows), '45')

    def test_missing_package_fails(self):
        root = self.root([row for row in self.pinned('45') if row[0] != 'uboot-aurora'])
        with self.assertRaisesRegex(pins.Mismatch, 'uboot-aurora is not installed'):
            pins.check_packages(root, '45')

    def test_no_rpm_database_fails(self):
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaisesRegex(pins.Mismatch, 'no rpm database'):
                pins.check_packages(root, '45')
            self.assertEqual(pins.main(['--root', root, '--fedora-release', '45']), 1)

    def test_fedora_45_reads_the_f45_spec(self):
        overlay = ROOT / 'packages/uboot-aurora/f45/uboot-aurora.spec'
        self.assertEqual(pins.recipe_spec('uboot-aurora', '45'), overlay if overlay.is_file()
                         else ROOT / 'packages/uboot-aurora/uboot-aurora.spec')
        self.assertEqual(pins.recipe_spec('uboot-aurora', '44'), ROOT / 'packages/uboot-aurora/uboot-aurora.spec')


class BootBin(unittest.TestCase):
    def path(self, data):
        tmp = tempfile.NamedTemporaryFile(delete=False)
        self.addCleanup(Path(tmp.name).unlink)
        tmp.write(data)
        tmp.close()
        return tmp.name

    def test_pinned_commit_passes(self):
        path = self.path(stage2(banner(COMMIT)))
        self.assertIn('-g' + COMMIT[:12], pins.check_boot_bin(path))
        self.assertEqual(pins.main(['--boot-bin', path]), 0)

    def test_banner_in_a_later_member(self):
        path = self.path(stage2(b'no banner here', banner(COMMIT)))
        self.assertIn(COMMIT[:12], pins.check_boot_bin(path))

    def test_old_uboot_fails(self):
        path = self.path(stage2(banner('2b7cca5bb0c80000000000000000000000000000')))
        with self.assertRaisesRegex(pins.Mismatch, 'built from 2b7cca5bb0c8'):
            pins.check_boot_bin(path)
        self.assertEqual(pins.main(['--boot-bin', path]), 1)

    def test_every_stage2_is_checked(self):
        good = self.path(stage2(banner(COMMIT)))
        old = self.path(stage2(banner('2b7cca5bb0c80000000000000000000000000000')))
        self.assertEqual(pins.main(['--boot-bin', good, '--boot-bin', old]), 1)

    def test_no_uboot_fails(self):
        with self.assertRaisesRegex(pins.Mismatch, 'no U-Boot banner'):
            pins.check_boot_bin(self.path(stage2(b'not u-boot')))
        with self.assertRaisesRegex(pins.Mismatch, 'no U-Boot banner'):
            pins.check_boot_bin(self.path(b'aura without trees'))

    def test_banner_without_commit_fails(self):
        data = stage2(b'U-Boot 2026.07 (Dec 20 2026 - 10:10:10 +0000)')
        with self.assertRaisesRegex(pins.Mismatch, 'names no source commit'):
            pins.check_boot_bin(self.path(data))


class Wiring(unittest.TestCase):
    def test_build_image_runs_both_checks(self):
        text = (ROOT / 'scripts/build-image').read_text()
        self.assertIn('check-boot-pins.py" --root "$basics_root" --fedora-release "$release" "${pin_args[@]}"', text)
        self.assertIn('[[ -z ${AURORA_EDGE_SNAPSHOT:-} ]] || pin_args=(--edge)', text)
        self.assertIn('check-boot-pins.py" --boot-bin "$installer/esp/m1n1/boot.bin" "${boot_bins[@]}"', text)
        # The ESP check runs after the CTXR copies are written.
        self.assertLess(text.index('prepare-ctxr-stage2.py'), text.index('--boot-bin "$installer/esp/m1n1/boot.bin"'))

    def test_spec_and_sources_agree(self):
        sources = json.loads((ROOT / 'sources.json').read_text())
        self.assertRegex(sources['uboot-aurora']['commit'], r'^[0-9a-f]{40}$')
        for spec in ROOT.glob('packages/uboot-aurora/**/uboot-aurora.spec'):
            self.assertIn(f'%global commit {COMMIT}\n', spec.read_text(), spec)
        # The banner names the commit only through .scmversion's -g<commit>.
        self.assertIn("-aurora-src.%%s-g%%.12s", (ROOT / 'packages/uboot-aurora/uboot-aurora.spec').read_text())


if __name__ == '__main__':
    unittest.main()
