import hashlib
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class AuraStage1Tests(unittest.TestCase):
    def test_canonical_stage1_release_is_vendored_and_verified(self):
        release = json.loads((ROOT / 'sources.json').read_text())['aura']['extra_sources']['aura-stage1-release']
        self.assertEqual(release['release_tag'], 'v1.0.0b23')
        self.assertEqual(release['archive_file'], 'aura-1.0.0b23-stage1.zip')
        self.assertEqual(release['sha256'], '90902aa61de9605018638f7d6c4b18e8e8f1afc72775f70621278c319962a2e4')

        spec = (ROOT / 'packages/aura/aura.spec').read_text()
        self.assertIn(f"Source2: {release['archive_file']}\n", spec)
        self.assertIn('python3 -m zipfile -e %{SOURCE2} ../stage1-release\n', spec)
        self.assertIn('sha256sum -c -', spec)
        for member, name, macro in (
            ('aura.bin', 'aura-raw.bin', 'stage1_raw_sha256'),
            ('aura.macho', 'aura.macho', 'stage1_macho_sha256'),
            ('aura-boot.macho', 'aura-boot.macho', 'stage1_boot_macho_sha256'),
        ):
            expected = release['files'][name]
            self.assertEqual(expected['member'], member)
            with self.subTest(name=name):
                self.assertIn(f'%global {macro} {expected["sha256"]}\n', spec)
                self.assertIn(f'cp ../stage1-release/{member} ../aurora-stage1/{name}\n', spec)
                self.assertNotIn(f'cp build/{member} ../aurora-stage1/{name}\n', spec)
                self.assertIn(f'%{{{macro}}}  %{{buildroot}}%{{_datadir}}/aura/stage1/{name}', spec)

    def test_stage1_hash_check_rejects_mismatch_and_accepts_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage1_dir = Path(tmp) / 'usr/share/aura/stage1'
            stage1_dir.mkdir(parents=True)
            manifest_lines = []
            for name, payload in (('aura-raw.bin', b'raw'), ('aura.macho', b'macho'), ('aura-boot.macho', b'boot')):
                p = stage1_dir / name
                p.write_bytes(payload)
                manifest_lines.append(f'{hashlib.sha256(payload).hexdigest()}  {p}\n')
            manifest = ''.join(manifest_lines)
            ok = subprocess.run(['sha256sum', '-c', '-'], input=manifest, text=True, capture_output=True)
            self.assertEqual(ok.returncode, 0, ok.stderr)
            (stage1_dir / 'aura-raw.bin').write_bytes(b'rebuilt-mismatch')
            bad = subprocess.run(['sha256sum', '-c', '-'], input=manifest, text=True, capture_output=True)
            self.assertNotEqual(bad.returncode, 0)

    def test_owner_template_is_separate_and_label_matches_patch(self):
        spec = (ROOT / 'packages/aura/aura.spec').read_text()
        patch = (ROOT / 'packages/aura/0002-owner-template.patch').read_text()
        revision = re.match(r'From ([0-9a-f]{40}) ', patch).group(1)
        tag = re.search(r'^%global owner_release_tag (\S+)$', spec, re.M).group(1)
        self.assertTrue(tag.endswith('-g' + revision[:8]))
        version = re.search(r'^Version: (\S+)$', spec, re.M).group(1).replace('~', '')
        self.assertTrue(tag.startswith('v' + version + '-'))
        self.assertIn('SECBOOT=enforce SECBOOT_FLAVOUR=secure', spec)
        self.assertIn('AURA_VERSION_TAG=%{owner_release_tag}', spec)
        main, owner = spec.split('%files\n', 1)[1].split('%files owner-stage2\n')
        template = '/usr/lib/aurora-boot/aura-owner-template.bin'
        self.assertNotIn(template, main)
        self.assertIn(template, owner.split('%changelog', 1)[0])
        requires = spec.split('%package owner-stage2\n', 1)[1].split('%description', 1)[0]
        for dep in ('aura = %{version}-%{release}', 'aurora-secboot >= 0.1.13-23',
                    'uboot-aurora >= 2026.07-34', 'update-aura >= 20261124-33'):
            self.assertIn('Requires: ' + dep, requires.splitlines())
        config = (ROOT / 'packages/update-aura/update-aura.sysconfig').read_text()
        self.assertFalse(any(line.strip() and not line.lstrip().startswith('#')
                             for line in config.splitlines()))

    def test_stage2_label_is_clean_and_orderable_by_the_updater(self):
        spec = (ROOT / 'packages/aura/aura.spec').read_text()
        label = re.search(r'^%global release_tag (\S+)$', spec, re.M)
        patched = re.search(r'^Patch\d+:', spec, re.M)
        if label is None:
            self.assertIsNone(patched, 'a patched Stage 2 needs its own release_tag')
            return
        label = label.group(1)
        self.assertNotIn('dirty', label)
        path = ROOT / 'packages/update-aura/bootchain.py'
        module_spec = importlib.util.spec_from_file_location('aura_bootchain_label', path)
        bootchain = importlib.util.module_from_spec(module_spec)
        module_spec.loader.exec_module(bootchain)
        self.assertIsNotNone(bootchain.AURA_TAG.fullmatch(label), label)
        version = re.search(r'^Version: (\S+)$', spec, re.M).group(1).replace('~', '')
        self.assertTrue(label.startswith(f'v{version}'), label)
        if patched:
            self.assertNotEqual(label, f'v{version}', 'a patched Stage 2 must not claim the plain release')


if __name__ == '__main__':
    unittest.main()
