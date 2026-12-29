import configparser
import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / 'packages/waydroid'


class WaydroidPackageTests(unittest.TestCase):
    def test_sources_pin_waydroid_and_spec_declares_apple_silicon_patches(self):
        pins = json.loads((ROOT / 'sources.json').read_text())
        self.assertIn('waydroid', pins)
        pin = pins['waydroid']
        self.assertEqual(pin['version'], '1.6.3')
        self.assertEqual(pin['archive_file'], '1.6.3.tar.gz')
        self.assertEqual(pin['archive_root'], 'waydroid-1.6.3')
        self.assertRegex(pin['commit'], r'^[0-9a-f]{40}$')
        self.assertRegex(pin['sha256'], r'^[0-9a-f]{64}$')

        spec = (PKG / 'waydroid.spec').read_text()
        self.assertRegex(spec, r'(?m)^Name:\s+waydroid$')
        self.assertRegex(spec, r'(?m)^Version:\s+1\.6\.3$')
        self.assertRegex(spec, r'(?m)^BuildArch:\s+noarch$')
        self.assertRegex(spec, r'(?m)^Requires:\s+aurora-userpages$')
        self.assertIn('python3 -I %{SOURCE100} .', spec)
        self.assertNotIn('ExecStartPre=/usr/bin/ln -sf /dev/binderfs/', spec)
        for patch in (
            'setup-firewalld.patch',
            'mount-secontext.patch',
            'no-apparmor.patch',
            '0001-gpu-map-apple-silicon-aurora-vulkan-drivers.patch',
            '0002-lxc-run-4k-containers-under-userpages.patch',
            '0003-images-support-system-vendor-overlays.patch',
            '0004-drivers-symlink-only-allocated-binderfs-nodes.patch',
        ):
            self.assertIn(patch, spec)
            self.assertTrue((PKG / patch).is_file(), f'missing {patch}')
        self.assertTrue((PKG / 'test-waydroid.py').is_file())

    def test_selinux_policy_permits_rootfs_symlinks_and_binderfs_management(self):
        te = (PKG / 'waydroid.te').read_text()
        self.assertIn('read_lnk_files_pattern(waydroid_t, waydroid_rootfs_t, waydroid_rootfs_t)', te)
        self.assertIn('allow waydroid_t binderfs_t:chr_file { getattr setattr ioctl map open read write };', te)
        self.assertIn('manage_lnk_files_pattern(waydroid_t, device_t, device_t)', te)

    def test_aurora_forks_excludes_fedora_waydroid_builds(self):
        override = configparser.ConfigParser(interpolation=None)
        override.read(ROOT / 'packages/aurora-repos/aurora-forks.repo')
        for section in ('fedora', 'updates*'):
            names = override[section]['excludepkgs'].split()
            self.assertIn('waydroid', names)
            self.assertIn('waydroid-selinux', names)


if __name__ == '__main__':
    unittest.main()
