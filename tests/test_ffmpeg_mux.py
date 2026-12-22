"""Check shared FFmpeg packaging and the first-packet header path."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))


class HardwareMuxTests(unittest.TestCase):
    def test_both_recipes_apply_the_shared_diffs(self):
        import fedoralib

        for release in (44, 45):
            files = fedoralib.recipe_files(ROOT, 'ffmpeg', release)
            spec = files['ffmpeg.spec'].read_text()
            prep = spec.split('%autosetup -S git_am', 1)[1].split('%build', 1)[0]
            shared = ['ffmpeg-first-packet-headers.patch', 'ffmpeg-v4l2-early-eof.patch',
                      'ffmpeg-v4l2-output-color.patch']
            # FFmpeg 9.0.3 includes this fix, so only Fedora 44 still applies it.
            if release == 44:
                shared.append('ffmpeg-upstream-empty-flush.patch')
            else:
                self.assertNotIn('ffmpeg-upstream-empty-flush.patch', spec)
            for name in shared:
                with self.subTest(release=release, patch=name):
                    # FFmpeg 8.1.4 includes this fix, so Fedora 44 must not apply it again.
                    if release == 44 and name == 'ffmpeg-upstream-empty-flush.patch':
                        self.assertNotIn(name, spec)
                        continue
                    self.assertEqual(files[name], ROOT / 'packages' / 'ffmpeg' / name)
                    numbers = re.findall(rf'(?m)^Source(\d+):\s+{re.escape(name)}$', spec)
                    self.assertEqual(len(numbers), 1)
                    source = '%{SOURCE' + numbers[0] + '}'
                    commands = [line for line in prep.splitlines() if source in line]
                    self.assertEqual(len(commands), 1)
                    self.assertTrue(commands[0].startswith('%{__patch} -p1 --fuzz=0 '))
                    self.assertTrue(commands[0].endswith('< ' + source))

    @unittest.skipUnless(os.environ.get('V4L2_TEST_FFMPEG'), 'requires V4L2 H.264 and HEVC encoders')
    def test_mux_and_empty_input(self):
        ffmpeg = Path(os.environ['V4L2_TEST_FFMPEG']).resolve(strict=True)
        frame = bytes([64]) * (640 * 480) + bytes([128]) * (640 * 240)
        with tempfile.TemporaryDirectory() as tmp:
            for codec in ('h264', 'hevc'):
                for container in ('mp4', 'mkv'):
                    for count in (0, 1, 4):
                        with self.subTest(codec=codec, container=container, frames=count):
                            output = Path(tmp) / f'{codec}-{count}.{container}'
                            result = subprocess.run([
                                ffmpeg, '-nostdin', '-v', 'error', '-f', 'rawvideo',
                                '-pixel_format', 'nv12', '-video_size', '640x480',
                                '-framerate', '30', '-i', 'pipe:0', '-an', '-frames:v', str(count),
                                '-c:v', codec + '_v4l2m2m', '-b:v', '2M', '-bf', '0', output,
                            ], input=frame * max(count, 1), capture_output=True, timeout=15)
                            if not count:
                                self.assertGreater(result.returncode, 0, result.stderr)
                                self.assertIn(b'Encoder ended before producing global headers', result.stderr)
                                self.assertFalse(output.exists() and output.stat().st_size)
                                continue
                            self.assertEqual(result.returncode, 0, result.stderr)
                            # Count muxed packets even when the host lacks a software HEVC decoder.
                            info = subprocess.check_output([
                                'ffprobe', '-v', 'error', '-select_streams', 'v:0', '-count_packets',
                                '-show_entries', 'stream=codec_name,extradata_size,nb_read_packets',
                                '-of', 'json', output,
                            ], timeout=15)
                            stream, = json.loads(info)['streams']
                            self.assertEqual(stream['codec_name'], codec)
                            self.assertGreater(stream['extradata_size'], 0)
                            self.assertEqual(int(stream['nb_read_packets']), count)

    @unittest.skipUnless(os.environ.get('V4L2_TEST_FFMPEG'), 'requires V4L2 HEVC and trace_headers')
    def test_hevc_encoder_color_signaling(self):
        """Inspect the actual SPS so a correct container tag cannot hide a wrong VUI."""
        ffmpeg = Path(os.environ['V4L2_TEST_FFMPEG']).resolve(strict=True)
        frame = bytes([64]) * (640 * 480) + bytes([128]) * (640 * 240)
        bt709 = 'color_primaries=bt709:color_trc=bt709:colorspace=bt709:'
        for tags, color_range, full in ((bt709, 'tv', 0), (bt709, 'pc', 1), ('', 'pc', 1)):
            with self.subTest(tags=tags, color_range=color_range):
                result = subprocess.run([
                    ffmpeg, '-nostdin', '-hide_banner', '-loglevel', 'info',
                    '-f', 'rawvideo', '-pixel_format', 'nv12', '-video_size', '640x480',
                    '-framerate', '30', '-i', 'pipe:0', '-an', '-frames:v', '2',
                    '-vf', f'setparams={tags}range={color_range}', '-c:v', 'hevc_v4l2m2m',
                    '-b:v', '2M', '-bf', '0', '-bsf:v', 'trace_headers', '-f', 'hevc', 'pipe:1',
                ], input=frame * 2, capture_output=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(result.stdout)
                trace = result.stderr.decode(errors='replace')
                expected = {'video_full_range_flag': full}
                if tags:
                    expected.update(colour_primaries=1, transfer_characteristics=1, matrix_coefficients=1)
                for field, value in expected.items():
                    found = re.findall(rf'\b{field}\s+[01]+\s*=\s*(\d+)', trace)
                    self.assertEqual(set(found), {str(value)}, field)
