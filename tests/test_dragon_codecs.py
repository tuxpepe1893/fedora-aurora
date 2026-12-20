"""Dragon Player looks up the native FFmpeg decoder by name, even for SFTP URLs."""

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import fedoralib


class DragonCodecTests(unittest.TestCase):
    def test_dragon_gets_a_decoder_even_without_weak_dependencies(self):
        for release in (44, 45):
            with self.subTest(release=release):
                files = fedoralib.recipe_files(ROOT, 'aurora-platform', release)
                spec = files['aurora-platform.spec'].read_text()
                core = spec.split('\n%package core\n', 1)[1].split('\n%description core\n', 1)[0]
                requires = re.findall(r'(?m)^Requires:\s+(.+)$', core)
                self.assertIn('((libavcodec-freeworld or ffmpeg-libs) if dragon)', requires)
                # No new unconditional player or codec requirement on minimal installs.
                for line in requires:
                    if not line.startswith('('):
                        self.assertTrue({'dragon', 'libavcodec-freeworld', 'ffmpeg-libs'}.isdisjoint(line.split()))

    def test_overlay_builds_and_installs_the_named_h264_decoder(self):
        for release in (44, 45):
            with self.subTest(release=release):
                files = fedoralib.recipe_files(ROOT, 'ffmpeg', release)
                spec = files['ffmpeg.spec'].read_text()
                self.assertIn('%package -n libavcodec-freeworld', spec)
                self.assertIn('for codec in H264 HEVC VP9; do', spec)
                self.assertIn('grep -q "#define CONFIG_${codec}_DECODER 1" config_components.h', spec)
                overlay = spec.split('%files -n libavcodec-freeworld\n', 1)[1].split('%endif', 1)[0]
                self.assertIn('%{_sysconfdir}/ld.so.conf.d/', overlay)
                self.assertIn('%{_libdir}/%{name}/libavcodec.so.', overlay)
