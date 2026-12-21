"""Validate every Vulkan mirror and transpose against the corresponding CPU transform."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))


class VulkanFilterTests(unittest.TestCase):
    def test_f45_applies_the_upstream_vulkan_fixes(self):
        import fedoralib

        files = fedoralib.recipe_files(ROOT, 'ffmpeg', 45)
        spec = files['ffmpeg.spec'].read_text()
        self.assertIn('%autosetup -S git_am', spec)
        for name, commit in (
            ('ffmpeg-vulkan-flip.patch', '7b7b8e1b172efb605cf3ccc79455c1b8945e403c'),
            ('ffmpeg-vulkan-transpose.patch', '851bbd4dae609fae766a06a9569cae829821a825'),
            ('ffmpeg-vulkan-legacy-directions.patch', '653b18f0ccededfeb3b7a7e0fb4f83792969cee8'),
        ):
            with self.subTest(patch=name):
                self.assertEqual(files[name].parent.name, 'f45')
                self.assertTrue(files[name].read_text().startswith(f'From {commit} '))
                self.assertRegex(spec, rf'(?m)^Patch[0-9]+:\s+{re.escape(name)}$')

    @unittest.skipUnless(os.environ.get('VULKAN_TEST_FFMPEG'), 'requires a Vulkan device and FFmpeg with Vulkan filters')
    def test_vulkan_matches_software(self):
        ffmpeg = Path(os.environ['VULKAN_TEST_FFMPEG']).resolve(strict=True)
        for width, height in ((128, 96), (96, 128)):
            with self.subTest(size=(width, height)):
                self.check_frame(ffmpeg, width, height)

    def check_frame(self, ffmpeg, width, height):
        # An asymmetric frame with distinct rows, columns and chroma planes catches
        # missing edge pixels and dispatches using the wrong width or height.
        frame = bytes((3 * x + 5 * y + 17 * plane) % 251 + 1
                      for plane, div in enumerate((1, 2, 2))
                      for y in range(height // div) for x in range(width // div))
        cases = [('hflip_vulkan', 'hflip'), ('vflip_vulkan', 'vflip'), ('flip_vulkan', 'hflip,vflip')]
        cases.extend((f'transpose_vulkan={direction}', f'transpose={direction}')
                     for direction in ('clock', 'cclock', 'clock_flip', 'cclock_flip'))
        # FFmpeg also accepts legacy directions 4–7, which preserve landscape input.
        cases.extend((f'transpose_vulkan={direction}', f'transpose={direction}') for direction in range(4, 8))

        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'input.yuv'
            src.write_bytes(frame)

            def filtered(name, hardware):
                args = [ffmpeg, '-nostdin', '-v', 'error', '-y']
                if hardware:
                    args += ['-init_hw_device', 'vulkan=vk:0', '-filter_hw_device', 'vk']
                    name = f'hwupload,{name},hwdownload,format=yuv420p'
                out = Path(tmp) / ('gpu.yuv' if hardware else 'cpu.yuv')
                args += ['-f', 'rawvideo', '-pixel_format', 'yuv420p', '-video_size', f'{width}x{height}',
                         '-i', src, '-frames:v', '1', '-vf', name, '-f', 'rawvideo', out]
                result = subprocess.run(args, capture_output=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)
                output = out.read_bytes()
                self.assertEqual(len(output), len(frame))
                return output

            for gpu, cpu in cases:
                with self.subTest(filter=gpu):
                    expected = filtered(cpu, False)
                    actual = filtered(gpu, True)
                    self.assertEqual(actual, expected)


if __name__ == '__main__':
    unittest.main()
