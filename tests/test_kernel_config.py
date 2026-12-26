"""Keep the pinned hardware fragment in both configuration and validation."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

KERNEL = Path(__file__).resolve().parents[1] / 'packages/kernel-aurora'


class UniversalKernelConfig(unittest.TestCase):
    def test_single_hardware_fragment_is_merged_and_validated(self):
        recipe = (KERNEL / 'kernel-aurora.spec').read_text()
        merge = next(line for line in recipe.splitlines() if line.startswith('scripts/kconfig/merge_config.sh'))
        validation = next(line for line in recipe.splitlines() if line.startswith('python3 %{SOURCE5}'))
        for line in (merge, validation):
            self.assertIn('arch/arm64/configs/asahi.config', line)
            self.assertIn('%{SOURCE4}', line)
        for name in ('neo.config', 'common.config'):
            self.assertNotIn(name, recipe)
            self.assertFalse((KERNEL / name).exists())

    def test_shared_radio_driver_cannot_be_silently_dropped(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'shared').write_text('CONFIG_MT7932_FULLMAC=m\n')
            (root / 'policy').write_text('CONFIG_SECURITY_SELINUX=y\n')
            (root / 'resolved').write_text('CONFIG_SECURITY_SELINUX=y\n')
            result = subprocess.run([sys.executable, str(KERNEL / 'validate-config.py'),
                                     str(root / 'shared'), str(root / 'policy'), str(root / 'resolved')],
                                    capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('CONFIG_MT7932_FULLMAC', result.stderr)

    def test_tpm_and_ima_are_available_before_module_loading(self):
        # IMA needs the TPM during initialization. The EFI policy depends
        # on checking signatures for the file-based kexec interface.
        fragment = (KERNEL / 'fedora.config').read_text().splitlines()
        for option in ('TCG_TPM', 'TCG_TIS', 'INTEGRITY', 'IMA', 'KEXEC_SIG',
                       'IMA_ARCH_POLICY', 'IMA_SECURE_AND_OR_TRUSTED_BOOT',
                       'IMA_NG_TEMPLATE', 'IMA_DEFAULT_HASH_SHA256', 'IMA_READ_POLICY'):
            with self.subTest(option=option):
                self.assertIn(f'CONFIG_{option}=y', fragment)
        self.assertIn('CONFIG_IMA_MEASURE_PCR_IDX=10', fragment)

    def test_kernel_refuses_the_speakerguardd_it_breaks(self):
        # linux#3212 needs the speakerguardd-v2 self-check of speakerguardd#269 (0.69).
        core = (KERNEL / 'kernel-aurora.spec').read_text().split('%package core\n', 1)[1].split('%package ', 1)[0]
        self.assertRegex(core, r'(?m)^Conflicts: speakerguardd-v2 < 1\.0\.0~alpha\.2-0\.69$')
        spec = (KERNEL.parent / 'speakerguardd-v2/speakerguardd-v2.spec').read_text()
        if 'Version: 1.0.0~alpha.2\n' in spec:
            self.assertGreaterEqual(int(re.search(r'(?m)^Release: 0\.(\d+)\.', spec)[1]), 69)


    def test_default_mmap_min_addr_matches_lsm_floor(self):
        # Without CONFIG_COMPAT, CONFIG_LSM_MMAP_MIN_ADDR defaults to 65536.
        # Keep DEFAULT_MMAP_MIN_ADDR at 65536 in both base config and fedora.config.
        self.assertIn('CONFIG_DEFAULT_MMAP_MIN_ADDR=65536', (KERNEL / 'fedora.config').read_text().splitlines())
        self.assertIn('CONFIG_DEFAULT_MMAP_MIN_ADDR=65536', (KERNEL / 'config').read_text().splitlines())


if __name__ == '__main__':
    unittest.main()
