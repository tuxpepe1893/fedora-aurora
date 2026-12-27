# SPDX-License-Identifier: MIT
"""The generic image initramfs leaves the PCIe eGPU DRM drivers and their firmware out."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'packages/aurora-platform'
CONF = PACKAGE / '90-aurora-egpu-initrd.conf'
SPEC = PACKAGE / 'aurora-platform.spec'
CONFIG = ROOT / 'packages/kernel-aurora/required-config'

# Kconfig symbol -> module of a PCIe GPU driver (an eGPU on Apple Silicon).
PCIE_GPU_DRIVERS = {
    'DRM_AMDGPU': 'amdgpu',
    'DRM_RADEON': 'radeon',
    'DRM_NOUVEAU': 'nouveau',
    'DRM_NOVA': 'nova_drm',
    'DRM_XE': 'xe',
    'DRM_I915': 'i915',
    'DRM_AST': 'ast',
}


def omitted():
    words = []
    for value in re.findall(r'^omit_drivers\+="([^"]*)"', CONF.read_text(), re.M):
        words += value.split()
    return set(words)


class InitrdEgpuOmit(unittest.TestCase):
    def test_every_pcie_gpu_driver_the_kernel_builds_is_omitted(self):
        config = CONFIG.read_text()
        built = {module for symbol, module in PCIE_GPU_DRIVERS.items()
                 if re.search(rf'^CONFIG_{symbol}=[ym]$', config, re.M)}
        self.assertTrue(built, 'the kernel builds no PCIe GPU driver; update this test')
        self.assertLessEqual(built, omitted())

    def test_no_apple_display_driver_is_omitted(self):
        early = (PACKAGE / 'early-kms-module-setup.sh').read_text()
        for module in omitted():
            self.assertNotRegex(early, rf'\b{module}\b')
        self.assertFalse({'appledrm', 'apple_drm', 'adpdrm', 'simpledrm'} & omitted())

    def test_the_package_installs_it_for_dracut(self):
        spec = SPEC.read_text()
        source = re.search(r'^(Source\d+):\s*90-aurora-egpu-initrd\.conf$', spec, re.M)
        self.assertIsNotNone(source)
        number = source.group(1)[len('Source'):]
        self.assertIn(f'install -Dpm0644 %{{SOURCE{number}}} %{{buildroot}}%{{_prefix}}/lib/dracut/dracut.conf.d/90-aurora-egpu-initrd.conf', spec)
        self.assertRegex(spec, r'(?m)^%\{_prefix\}/lib/dracut/dracut\.conf\.d/90-aurora-egpu-initrd\.conf$')


if __name__ == '__main__':
    unittest.main()
