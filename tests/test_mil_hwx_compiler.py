"""mil-hwx-compiler recipe regression tests for ARMv9 BTI/GCS compatibility."""
from pathlib import Path
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / 'packages' / 'mil-hwx-compiler'


class MilHwxCompilerTests(unittest.TestCase):
    def test_spec_requires_binutils_for_readelf_gate(self):
        spec = (PKG / 'mil-hwx-compiler.spec').read_text(encoding='utf-8')
        self.assertRegex(spec, r'(?m)^BuildRequires:.*\bbinutils\b')
        self.assertIn('Source4: build-runtime.sh', spec)
        self.assertIn('Source5: install-runtime.sh', spec)

    def test_build_runtime_strips_branch_protection_flags(self):
        script = (PKG / 'build-runtime.sh').read_text(encoding='utf-8')
        self.assertIn('-DCMAKE_ASM_FLAGS="-mbranch-protection=none"', script)
        match = re.search(
            r'disable_branch_protection\(\)\s*\{.*?^\}',
            script,
            re.MULTILINE | re.DOTALL,
        )
        self.assertIsNotNone(match, 'disable_branch_protection helper missing')
        helper = match.group(0)

        cases = [
            (
                '-O2 --config=/usr/lib/rpm/redhat/redhat-hardened-clang.cfg '
                '-fstack-protector-strong   -mbranch-protection=standard -fno-omit-frame-pointer',
                '-O2 --config=/usr/lib/rpm/redhat/redhat-hardened-clang.cfg '
                '-fstack-protector-strong   -fno-omit-frame-pointer -mbranch-protection=none',
            ),
            (
                '-mbranch-protection=standard -mbranch-protection=bti',
                '-mbranch-protection=none',
            ),
            (
                '',
                '-mbranch-protection=none',
            ),
        ]
        for raw, expected in cases:
            result = subprocess.run(
                ['bash', '-c', f'{helper}\ndisable_branch_protection "$1"', '_', raw],
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.stdout.strip(), expected)
            self.assertNotIn('-mbranch-protection=standard', result.stdout)

    def test_install_runtime_bti_gcs_note_regex(self):
        script = (PKG / 'install-runtime.sh').read_text(encoding='utf-8')
        self.assertIn('readelf -n "$elf"', script)
        match = re.search(r"grep -Eq '([^']+)'", script)
        self.assertIsNotNone(match, 'readelf BTI/GCS grep pattern missing')
        pattern = match.group(1)

        must_reject = [
            '      Properties: AArch64 feature: BTI, PAC, GCS\n',
            '      Properties: AArch64 feature: BTI\n',
            '      Properties: AArch64 feature: PAC, BTI\n',
            '      Properties: AArch64 feature: GCS\n',
        ]
        for sample in must_reject:
            rc = subprocess.run(
                ['grep', '-Eq', pattern],
                input=sample,
                text=True,
            ).returncode
            self.assertEqual(rc, 0, f'expected rejection for {sample!r}')

        must_allow = [
            'Displaying notes found in: .note.gnu.build-id\n',
            '      Properties: AArch64 feature: PAC\n',
        ]
        for sample in must_allow:
            rc = subprocess.run(
                ['grep', '-Eq', pattern],
                input=sample,
                text=True,
            ).returncode
            self.assertNotEqual(rc, 0, f'unexpected rejection for {sample!r}')


if __name__ == '__main__':
    unittest.main()
