"""FFmpeg and gst-plugins-good are Fedora's recipes plus the V4L2 ProRes patches."""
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
import fedoralib  # noqa: E402

FFMPEG = ['0001-avcodec-v4l2_buffers-use-the-driver-s-strides-for-si.patch',
          '0002-avcodec-v4l2_context-pick-the-raw-V4L2-format-the-dr.patch',
          '0003-avcodec-v4l2_m2m-add-ProRes-decoder-and-encoder.patch',
          '0004-avcodec-v4l2_m2m-pass-ProRes-encoder-colour-tags.patch']

MJPEG = ['ffmpeg-v4l2-mjpeg-decoder.patch',
         'ffmpeg-v4l2-mjpeg-encoder.patch',
         'ffmpeg-v4l2-mjpeg-size-change.patch']


class ProResV4l2Tests(unittest.TestCase):
    def test_ffmpeg_applies_the_patches_and_builds_the_codecs(self):
        for fedora in (44, 45):
            files = fedoralib.recipe_files(ROOT, 'ffmpeg', fedora)
            spec = files['ffmpeg.spec'].read_text()
            with self.subTest(fedora=fedora):
                # test_fedora_releases.py compares the version and release with Fedora's.
                self.assertRegex(spec, r'(?m)^Release:\s+[1-9][0-9]*%\{\?dist\}\.aurora[1-9][0-9]*$')
                self.assertEqual(re.findall(r'(?m)^Patch90\d:\s+(\S+)$', spec), FFMPEG)
                for patch in FFMPEG:
                    self.assertIn(patch, files)
                self.assertIn('%autosetup -S git_am', spec)
                self.assertIn('    --enable-v4l2-m2m \\', spec)
                self.assertIn('grep -q "#define CONFIG_PRORES_V4L2M2M_${i} 1" config_components.h', spec)
                self.assertIn('grep -q "#define CONFIG_MJPEG_V4L2M2M_${i} 1" config_components.h', spec)
                self.assertIn('grep -Fxq "#define CONFIG_MJPEG_V4L2M2M_${direction} 1" config_components.h', spec)
                # The MJPEG and HEVC P010 patches build on the output colour patch, so they come after it.
                order = re.findall(r'(?m)^Source2\d:\s+(ffmpeg-v4l2-\S+)$', spec)
                self.assertEqual(order[-5:], ['ffmpeg-v4l2-output-color.patch', *MJPEG, 'ffmpeg-v4l2-hevc-p010.patch'])
                for number, patch in enumerate(MJPEG, 25):
                    self.assertIn(patch, files)
                    self.assertIn(f'< %{{SOURCE{number}}}', spec)
                for kind in ('enable_decoders', 'enable_encoders'):
                    names = [line.split()[0] for line in files[kind].read_text().splitlines() if line.strip()]
                    self.assertIn('prores_v4l2m2m', names)
                    self.assertIn('prores', names)
                    self.assertIn('mjpeg_v4l2m2m', names)
                    self.assertIn('mjpeg', names)
                pin = json.loads(files['distgit.json'].read_text())
                self.assertEqual(pin['branch'], f'f{fedora}')
                self.assertRegex(pin['commit'], r'^[0-9a-f]{40}$')

    @unittest.skipUnless(os.environ.get('PRORES_TEST_FFMPEG'), 'requires an apple-prores encoder')
    def test_prores_encoder_colour_tags(self):
        ffmpeg = Path(os.environ['PRORES_TEST_FFMPEG']).resolve(strict=True)
        ffprobe = ffmpeg.with_name('ffprobe')
        cases = (
            ('explicit BT.601',
             ('-vf', 'setparams=color_primaries=bt470bg:color_trc=smpte170m:colorspace=bt470bg'),
             '05 01 06', ('bt470bg', 'smpte170m', 'bt470bg')),
            ('unspecified', (), '01 01 01', ('bt709', 'bt709', 'bt709')),
        )
        fields = ('color_primaries', 'color_transfer', 'color_space')

        with tempfile.TemporaryDirectory() as tmp:
            for label, options, expected_header, expected_colours in cases:
                with self.subTest(case=label):
                    mov = Path(tmp) / f'{label}.mov'
                    subprocess.run([
                        ffmpeg, '-nostdin', '-v', 'error', '-f', 'lavfi',
                        '-i', 'testsrc2=size=1920x1080:rate=30', '-t', '0.2',
                        '-pix_fmt', 'nv16', *options, '-c:v', 'prores_v4l2m2m', mov,
                    ], check=True)
                    result = subprocess.check_output([
                        ffprobe, '-v', 'error', '-select_streams', 'v:0',
                        '-show_packets', '-show_streams',
                        '-show_entries', f'packet=pos,size:stream={",".join(fields)}',
                        '-of', 'json', mov,
                    ])
                    probe = json.loads(result)
                    headers = []
                    with mov.open('rb') as media:
                        for packet in probe['packets']:
                            self.assertGreaterEqual(int(packet['size']), 25)
                            media.seek(int(packet['pos']))
                            data = media.read(25)
                            self.assertEqual(data[4:8], b'icpf')
                            # The frame header follows the eight-byte frame prefix.
                            headers.append(data[8 + 14:8 + 17].hex(' '))

                    stream, = probe['streams']
                    colours = tuple(stream.get(field) for field in fields)
                    print(f'{label} ProRes frame header bytes 14..16: {", ".join(headers)}',
                          flush=True)
                    print(f'{label} ffprobe stream {"/".join(fields)}: {colours}', flush=True)
                    self.assertEqual(headers, [expected_header] * 6)
                    self.assertEqual(colours, expected_colours)

    @unittest.skipUnless(os.environ.get('PRORES_TEST_GST'), 'requires an apple-prores codec')
    def test_gst_prores_capture_size(self):
        gst = Path(os.environ['PRORES_TEST_GST']).resolve(strict=True)
        # Exercise coded buffers smaller and larger than the initial 1080p
        # queue as well as the case where the size does not change.
        for width, height in ((640, 480), (1920, 1080), (2560, 1440)):
            with self.subTest(width=width, height=height):
                size = f'width={width},height={height}'
                result = subprocess.check_output([
                    gst, '-q', 'videotestsrc', 'num-buffers=6', 'pattern=ball',
                    '!', f'video/x-raw,format=NV16,{size},framerate=30/1',
                    '!', 'v4l2proresenc', '!', 'v4l2proresdec',
                    '!', f'video/x-raw,{size}', '!', 'checksumsink',
                ], text=True, timeout=30)
                frames = [line.split()[-1] for line in result.splitlines() if line.strip()]
                self.assertEqual(len(frames), 6)
                self.assertEqual(len(set(frames)), 6)

    def test_gst_plugins_good_applies_the_patch(self):
        for fedora in (44, 45):
            files = fedoralib.recipe_files(ROOT, 'gstreamer1-plugins-good', fedora)
            spec = files['gstreamer1-plugins-good.spec'].read_text()
            with self.subTest(fedora=fedora):
                expected_release = r'2%\{\?dist\}\.aurora6' if fedora >= 45 else r'1%\{\?dist\}\.aurora6'
                self.assertRegex(spec, rf'(?m)^Release:\s+{expected_release}$')
                self.assertRegex(spec, r'(?m)^Patch900:\s+0001-v4l2-add-ProRes-decoder-and-encoder\.patch$')
                self.assertRegex(spec, r'(?m)^Patch901:\s+0002-v4l2videodec-switch-to-a-supported-capture-format-be\.patch$')
                self.assertRegex(spec, r'(?m)^Patch902:\s+0003-v4l2videoenc-offset-DTS-and-set-min-pts-when-B-frames\.patch$')
                self.assertRegex(spec, r'(?m)^Patch903:\s+0004-v4l2videodec-register-JPEG-decoders-at-secondary-rank\.patch$')
                self.assertRegex(spec, r'(?m)^Patch904:\s+gst-plugins-good-p216-p416\.patch$')
                self.assertRegex(spec, r'(?m)^Patch905:\s+0005-matroska-preserve-ProRes-profile-tags\.patch$')
                self.assertRegex(spec, r'(?m)^Patch906:\s+0006-v4l2-decode-ProRes-alpha-planes\.patch$')
                self.assertRegex(spec, r'(?m)^Patch907:\s+0007-v4l2-preserve-mplane-output-plane-offsets\.patch$')
                self.assertRegex(spec, r'(?m)^Patch908:\s+0008-v4l2proresenc-refresh-capture-size-after-output\.patch$')
                self.assertRegex(spec, r'(?m)^Patch909:\s+0009-v4l2-copy-ProRes-rows-out-of-the-capture-buffer-befo\.patch$')
                self.assertRegex(spec, r'(?m)^Patch910:\s+0010-matroska-keep-prores-timing\.patch$')
                self.assertRegex(spec, r'(?m)^Patch911:\s+0011-v4l2bufferpool-block-group-released-during-streamoff\.patch$')
                self.assertIn('0004-v4l2videodec-register-JPEG-decoders-at-secondary-rank.patch', files)
                self.assertIn('gst-plugins-good-p216-p416.patch', files)
                self.assertIn('0005-matroska-preserve-ProRes-profile-tags.patch', files)
                self.assertIn('0006-v4l2-decode-ProRes-alpha-planes.patch', files)
                self.assertIn('0007-v4l2-preserve-mplane-output-plane-offsets.patch', files)
                self.assertIn('0008-v4l2proresenc-refresh-capture-size-after-output.patch', files)
                self.assertIn('0009-v4l2-copy-ProRes-rows-out-of-the-capture-buffer-befo.patch', files)
                self.assertIn('0010-matroska-keep-prores-timing.patch', files)
                self.assertIn('0011-v4l2bufferpool-block-group-released-during-streamoff.patch', files)
                self.assertIn('%autosetup -p1 -n gst-plugins-good-%{version}', spec)


if __name__ == '__main__':
    unittest.main()
