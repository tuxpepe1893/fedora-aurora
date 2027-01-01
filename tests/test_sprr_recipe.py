"""Check separation between the shared Fedora payload and the local owner build."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / 'packages/kernel-aurora'
SPEC = PKG / 'kernel-aurora.spec'


def expanded(*args):
    command = ['rpmspec', '--define', 'fedora 45', '--define', 'dist .fc45',
               '--define', '_sourcedir /source', *args, '-P', str(SPEC)]
    return subprocess.check_output(command, text=True).partition('\n%changelog')[0]


@unittest.skipUnless(shutil.which('rpmspec'), 'requires RPM spec parser')
class SprrBuild(unittest.TestCase):
    def test_fedora_stays_on_the_shared_build(self):
        pin = json.loads((ROOT / 'sources.json').read_text())['kernel-aurora']
        spec = expanded()
        self.assertEqual(spec, expanded('--without', 'sprr_eval'))
        self.assertIn(f"Source0: kernel-dist-{pin['payload_release']}.tar.xz", spec)
        self.assertIn(f"Source1: kernel-aurora-{pin['commit']}.tar.gz", spec)
        self.assertNotIn('sprr-eval.config', spec)
        self.assertNotIn('private-bindgen', spec)

    def test_owner_release_guard_rejects_decorated_names(self):
        spec = expanded('--with', 'sprr_eval')
        command = next(line for line in spec.splitlines()
                       if line.startswith("printf '%s\\n' ") and 'aurora' in line and 'grep -Eq ' in line)
        pattern = re.search(r"grep -Eq '([^']+)'", command)[1]
        good = '7.4.0-102.fc45.aurora.sprr.aarch64'
        for text, expected in [(good, 0), (good.replace('-102.', '-103.'), 0),
                               (good.replace('-102.', '-102.j715trial1.'), 1),
                               (good + '.trial', 1), (good + '-dirty', 1),
                               (good.replace('.sprr', ''), 1),
                               (good.replace('aarch64', 'x86_64'), 1)]:
            with self.subTest(release=text):
                result = subprocess.run(['grep', '-Eq', pattern], input=text + '\n', text=True)
                self.assertEqual(result.returncode, expected)

    def test_owner_source_pin_config_and_kernel_paths(self):
        spec = expanded('--with', 'sprr_eval')
        self.assertNotIn('kernel-dist-', spec)
        version = re.search(r'^Version: (\S+)$', spec, re.M)[1]
        release = re.search(r'^Release: (\S+)$', spec, re.M)[1]
        krel = f'{version}-{release}.aarch64'
        self.assertRegex(krel, r'^[0-9]+\.[0-9]+\.[0-9]+-[1-9][0-9]*\.fc45\.aurora\.sprr\.aarch64$')
        self.assertIn(f'Provides: kernel-uname-r = {krel}', spec)
        self.assertIn(f'kernel-install remove {krel} ||', spec)
        self.assertIn(f'kernel-install add {krel} /usr/lib/modules/{krel}/vmlinuz', spec)
        self.assertEqual(set(re.findall(r'LOCALVERSION=-(\S+)', spec)), {release + '.aarch64'})
        commit = re.search(r'^Source0: kernel-aurora-([a-f0-9]{40})\.tar\.gz$', spec, re.M)[1]
        self.assertIn(f"cd 'linux-{commit}'", spec)
        apfs = re.search(r'^Source7: apfs-([a-f0-9]{40})\.tar\.gz$', spec, re.M)[1]
        self.assertIn(f'tar -xzf /source/apfs-{apfs}.tar.gz', spec)
        self.assertIn(f'make -C apfs-{apfs}/kmod', spec)
        self.assertIn(f'LOCALVERSION=-{release}.aarch64', spec)
        self.assertIn(f'kernel-install add {version}-{release}.aarch64 ', spec)
        self.assertIn('arch/arm64/configs/asahi.config /source/fedora.config /source/sprr-eval.config', spec)
        self.assertIn('validate-config.py arch/arm64/configs/asahi.config /source/fedora.config '
                      '/source/sprr-eval.config .config', spec)


class OwnerConfig(unittest.TestCase):
    def test_missing_read_only_efi_snapshot_fails_validation(self):
        fragment = PKG / 'sprr-eval.config'
        value = 'CONFIG_EFI_RO_VARS_SNAPSHOT=y'
        self.assertIn(value, fragment.read_text().splitlines())
        self.assertIn('CONFIG_EFI_PARAMS_FROM_FDT=y', (PKG / 'config').read_text().splitlines())
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / '.config'
            command = [sys.executable, str(PKG / 'validate-config.py'), str(fragment), str(config)]
            config.write_text(fragment.read_text())
            subprocess.run(command, check=True)
            config.write_text(fragment.read_text().replace(value, '# CONFIG_EFI_RO_VARS_SNAPSHOT is not set'))
            result = subprocess.run(command, text=True, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('CONFIG_EFI_RO_VARS_SNAPSHOT: wanted y, got n', result.stderr)


if __name__ == '__main__':
    unittest.main()
