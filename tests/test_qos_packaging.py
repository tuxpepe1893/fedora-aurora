"""Packaging and defaults checks for aurora-qos and battery-parity configs."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIRSTBOOT_SPEC = (ROOT / 'packages/aurora-firstboot/aurora-firstboot.spec').read_text()
PLATFORM_SPEC = (ROOT / 'packages/aurora-platform/aurora-platform.spec').read_text()
CONFIGURE = (ROOT / 'images/configure.py').read_text()


class QosAndBatteryPackagingTests(unittest.TestCase):
    def test_aurora_qos_subpackage_declared_and_installed(self):
        self.assertIn('%package -n aurora-qos', FIRSTBOOT_SPEC)
        sub = FIRSTBOOT_SPEC.split('%package -n aurora-qos', 1)[1].split('%description', 1)[0]
        self.assertRegex(sub, r'(?m)^Requires: python3 systemd$')
        install = FIRSTBOOT_SPEC.split('\n%install\n', 1)[1].split('\n%check\n', 1)[0]
        self.assertIn(
            'make install-qos DESTDIR=%{buildroot} PREFIX=%{_prefix} SYSCONFDIR=%{_sysconfdir}',
            install,
        )
        self.assertIn('90-aurora-qos.preset', install)
        self.assertIn('enable aurora-qos.service', install)

    def test_aurora_qos_scriptlets_and_files(self):
        post = FIRSTBOOT_SPEC.split('%post -n aurora-qos', 1)[1].split('%post -n aurora-secboot', 1)[0]
        self.assertIn('%systemd_post aurora-qos.service', post)
        self.assertIn('%systemd_preun aurora-qos.service', post)
        self.assertIn('%systemd_postun_with_restart aurora-qos.service', post)

        files = FIRSTBOOT_SPEC.split('%files -n aurora-qos', 1)[1].split('%files -n aurora-gamemode', 1)[0]
        for entry in (
            '%license LICENSE',
            '%{_libexecdir}/aurora/aurora-qos',
            '%{_libexecdir}/aurora/aurora_qos/',
            '%{_unitdir}/aurora-qos.service',
            '/usr/lib/systemd/system-preset/90-aurora-qos.preset',
            '%dir %{_sysconfdir}/aurora',
            '%config(noreplace) %{_sysconfdir}/aurora/qos.conf',
            '%{_datadir}/aurora/qos/',
            '%{_datadir}/doc/aurora-qos/',
        ):
            self.assertIn(entry, files)

    def test_firstboot_check_runs_power_and_qos_unit_tests(self):
        check = FIRSTBOOT_SPEC.split('\n%check\n', 1)[1].split('\n%post -n ', 1)[0]
        self.assertIn("python3 -B -m unittest discover -s tests -p 'test_power_*.py'", check)
        self.assertIn("python3 -B -m unittest discover -s tests -p 'test_qos_*.py'", check)

    def test_platform_core_recommends_aurora_qos_and_images_include_it(self):
        core = PLATFORM_SPEC.split('%package core', 1)[1].split('%description core', 1)[0]
        self.assertRegex(core, r'(?m)^Recommends: aurora-qos$')
        self.assertIn('"aurora-qos"', CONFIGURE)

    def test_kernel_source_configs_enable_pcieaspm_default(self):
        for rel in ('packages/kernel-aurora/config', 'packages/kernel-aurora/f44/config'):
            with self.subTest(config=rel):
                lines = (ROOT / rel).read_text().splitlines()
                self.assertIn('CONFIG_PCIEASPM=y', lines)
                self.assertIn('CONFIG_PCIEASPM_DEFAULT=y', lines)
                self.assertIn('# CONFIG_PCIEASPM_POWER_SUPERSAVE is not set', lines)
                self.assertNotIn('CONFIG_PCIEASPM_POWER_SUPERSAVE=y', lines)


if __name__ == '__main__':
    unittest.main()
