#!/usr/bin/env python3
"""15-update-aura.install lets Aurora's kernels become the default after a move from Asahi."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / 'packages/update-aura/15-update-aura.install'
ASAHI = 'UPDATEDEFAULT=yes\n\n# default kernel package\nDEFAULTKERNEL=kernel-16k-core\n'
AURORA = ASAHI.replace('kernel-16k-core', 'kernel-aurora-core')


class DefaultKernelHook(unittest.TestCase):
    def run_hook(self, settings, action='add', version='7.4.0-aurora2', updater_rc=0):
        """Run the hook with its paths in a temp dir; return (settings after, exit code, updater's view)."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            path = tmp / 'kernel'
            if settings is not None:
                path.write_text(settings)
            seen = tmp / 'seen'
            updater = tmp / 'update-aura'
            updater.write_text(f'#!/bin/sh\ncat "{path}" > "{seen}" 2>/dev/null\nexit {updater_rc}\n')
            updater.chmod(0o755)
            uname = tmp / 'uname'
            uname.write_text('#!/bin/sh\necho aarch64\n')
            uname.chmod(0o755)
            text = HOOK.read_text()
            for old, new in (('/etc/sysconfig/kernel', path), ('/usr/sbin/update-aura', updater)):
                self.assertIn(old, text)
                text = text.replace(old, str(new))
            run = subprocess.run(['sh', '-c', text, 'hook', action, version],
                                 env=dict(os.environ, PATH=f'{tmp}:{os.environ["PATH"]}'))
            after = path.read_text() if path.exists() else None
            return after, run.returncode, seen.read_text() if seen.exists() else None

    def test_asahi_setting_is_changed_before_the_updater_and_grub_read_it(self):
        for settings in (ASAHI, ASAHI.replace('kernel-16k-core', '"kernel-16k-core"')):
            for version in ('7.4.0-aurora2', '7.3.0-86.fc45.aurora.aarch64'):
                with self.subTest(settings=settings, version=version):
                    self.assertEqual(self.run_hook(settings, version=version), (AURORA, 0, AURORA))

    def test_other_settings_stay(self):
        for settings in (AURORA, 'UPDATEDEFAULT=no\nDEFAULTKERNEL=kernel-core\n', '#DEFAULTKERNEL=kernel-16k-core\n', ''):
            with self.subTest(settings=settings):
                self.assertEqual(self.run_hook(settings)[0], settings)
        self.assertEqual(self.run_hook(None)[:2], (None, 0))

    def test_only_when_an_aurora_kernel_is_added(self):
        self.assertEqual(self.run_hook(ASAHI, action='remove')[0], ASAHI)
        self.assertEqual(self.run_hook(ASAHI, version='6.17.7-400.asahi.fc42.aarch64+16k')[0], ASAHI)

    def test_the_updaters_refusal_still_counts(self):
        self.assertEqual(self.run_hook(ASAHI, updater_rc=1)[1], 1)


if __name__ == '__main__':
    unittest.main()
