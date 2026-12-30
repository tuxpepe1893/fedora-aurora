"""The shared kernel build must have what Fedora relies on."""
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

KERNEL = Path(__file__).resolve().parents[1] / 'packages/kernel-aurora'


class SharedKernel(unittest.TestCase):
    def prep(self, config, commit=None, release=None):
        """Run the spec's %prep checks on an unpacked archive."""
        spec = (KERNEL / 'kernel-aurora.spec').read_text()
        macros = dict(re.findall(r'(?m)^%global (commit|krel|ctxr_execmem) (\S+)$', spec))
        script = spec.split('\n%prep\n', 1)[1].split('\n%build\n', 1)[0].split('/COPYING\n', 1)[1]
        for name, value in {**macros, 'SOURCE2': str(KERNEL / 'required-config')}.items():
            script = script.replace('%{' + name + '}', value)
        self.assertNotIn('%{', script)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'config').write_text(config)
            (root / 'source.commit').write_text((commit or macros['commit']) + '\n')
            (root / 'kernel.release').write_text((release or macros['krel']) + '\n')
            return subprocess.run(['sh', '-e', '-c', script], cwd=root, capture_output=True, text=True)

    def test_the_archive_must_be_the_pinned_build_with_the_required_options(self):
        good = (KERNEL / 'required-config').read_text() + 'CONFIG_ARM64_CTXR_EXECMEM=y\n'
        done = self.prep(good)
        self.assertEqual(done.returncode, 0, done.stderr)
        for change, config, message in (
                ({'commit': 'f' * 40}, good, 'the archive holds'),
                ({'release': '1.0.0-aurora1'}, good, 'the archive holds'),
                ({}, good.replace('CONFIG_SECURITY_SELINUX=y\n', ''), 'CONFIG_SECURITY_SELINUX=y'),
                ({}, good.replace('CONFIG_ARM64_CTXR_EXECMEM=y\n', ''), 'set ctxr_execmem to 0')):
            with self.subTest(message=message, **change):
                done = self.prep(config, **change)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn(message, done.stderr)

    def test_tpm_and_ima_are_available_before_module_loading(self):
        # IMA needs the TPM during initialization. The EFI policy depends
        # on checking signatures for the file-based kexec interface.
        required = (KERNEL / 'required-config').read_text().splitlines()
        for option in ('TCG_TPM', 'TCG_TIS', 'INTEGRITY', 'IMA', 'KEXEC_SIG',
                       'IMA_ARCH_POLICY', 'IMA_SECURE_AND_OR_TRUSTED_BOOT',
                       'IMA_NG_TEMPLATE', 'IMA_DEFAULT_HASH_SHA256', 'IMA_READ_POLICY'):
            with self.subTest(option=option):
                self.assertIn(f'CONFIG_{option}=y', required)
        self.assertIn('CONFIG_IMA_MEASURE_PCR_IDX=10', required)

    def test_mglru_is_enabled_in_required_and_resolved_configs(self):
        for rel in ('required-config', 'fedora.config', 'config', 'f44/config'):
            lines = (KERNEL / rel).read_text().splitlines()
            with self.subTest(config=rel):
                self.assertIn('CONFIG_LRU_GEN=y', lines)
                self.assertIn('CONFIG_LRU_GEN_ENABLED=y', lines)

    def test_the_boot_entry_goes_with_the_last_package_of_a_kernel(self):
        # Fedora 44 and 45 package the same kernel under the same uname -r.
        spec = (KERNEL / 'kernel-aurora.spec').read_text()
        script = spec.split('\n%preun core\n', 1)[1].split('\n%posttrans', 1)[0]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            packages = root / 'modules/7.4.0-aurora1/packages'
            packages.mkdir(parents=True)
            log = root / 'log'
            (root / 'kernel-install').write_text(f'#!/bin/sh\necho "$@" >> {log}\n')
            (root / 'kernel-install').chmod(0o755)
            for before, after in (('/usr/lib/modules', str(root / 'modules')), ('/usr/bin/', f'{root}/'),
                                  ('%{krel}', '7.4.0-aurora1'), ('%{release}', 'aurora1.1.fc44')):
                script = script.replace(before, after)
            (packages / 'aurora1.1.fc44').touch()
            (packages / 'aurora1.1.fc45').touch()
            subprocess.run(['sh', '-c', script], check=True)
            self.assertFalse(log.exists())
            (packages / 'aurora1.1.fc45').unlink()
            subprocess.run(['sh', '-c', script], check=True)
            self.assertEqual(log.read_text(), 'remove 7.4.0-aurora1\n')

    def test_two_kernels_share_no_path(self):
        # Kernels are installed side by side: a path without the release conflicts once its content or mode changes.
        spec = (KERNEL / 'kernel-aurora.spec').read_text()
        files = spec.split('\n%files\n', 1)[1].split('\n%files -n aurora-userpages', 1)[0]
        for line in files.splitlines():
            if line and not line.startswith(('#', '%files')):
                self.assertIn('%{krel}', line)

    def test_kernel_refuses_the_speakerguardd_it_breaks(self):
        # linux#3212 needs the speakerguardd-v2 self-check of speakerguardd#269 (0.69).
        core = (KERNEL / 'kernel-aurora.spec').read_text().split('%package core\n', 1)[1].split('%package ', 1)[0]
        self.assertRegex(core, r'(?m)^Conflicts: speakerguardd-v2 < 1\.0\.0~alpha\.2-0\.69$')
        spec = (KERNEL.parent / 'speakerguardd-v2/speakerguardd-v2.spec').read_text()
        if 'Version: 1.0.0~alpha.2\n' in spec:
            self.assertGreaterEqual(int(re.search(r'(?m)^Release: 0\.(\d+)\.', spec)[1]), 69)


if __name__ == '__main__':
    unittest.main()
