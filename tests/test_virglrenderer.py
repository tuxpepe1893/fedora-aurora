import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class VirglrendererTest(unittest.TestCase):
    def test_f44_and_f45_specs_carry_aurora_drm_native_context_patch(self):
        patch_name = '0001-drm-match-aurora-driver-name-for-asahi-native-context.patch'
        patch = ROOT / 'packages/virglrenderer' / patch_name
        self.assertTrue(patch.is_file())
        patch_text = patch.read_text()
        self.assertIn('.name = "aurora"', patch_text)
        self.assertIn('active_backend', patch_text)
        self.assertIn('rsp->ret = -EINVAL', patch_text)

        f44 = (ROOT / 'packages/virglrenderer/virglrenderer.spec').read_text()
        f45 = (ROOT / 'packages/virglrenderer/f45/virglrenderer.spec').read_text()

        self.assertIn('Release:        1%{?dist}.aurora1', f44)
        self.assertIn('Release:        2%{?dist}.aurora2', f45)
        for text in (f44, f45):
            self.assertIn('Version:        1.3.0', text)
            self.assertIn('%global drm_renderers asahi,msm', text)
            self.assertIn(f'Patch0:         {patch_name}', text)
            self.assertIn('%{?drm_renderers:-Ddrm-renderers=%drm_renderers}', text)

    def test_sources_pin_virglrenderer_for_f44_and_f45(self):
        root_sources = json.loads((ROOT / 'sources.json').read_text())
        f45_sources = json.loads((ROOT / 'packages/virglrenderer/f45/sources.json').read_text())
        self.assertIn('virglrenderer', root_sources)
        self.assertEqual(root_sources['virglrenderer'], f45_sources['virglrenderer'])
        self.assertEqual(root_sources['virglrenderer']['version'], '1.3.0')


if __name__ == '__main__':
    unittest.main()
