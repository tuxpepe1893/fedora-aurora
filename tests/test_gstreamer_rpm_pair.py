#!/usr/bin/env python3
"""GStreamer consumers build after base and upload separate canonical archives."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import gstreamer_rpm_pair as pair  # noqa: E402

BASE, BAD, GOOD = pair.PRODUCER, pair.CONSUMER, pair.GOOD


class GroupRowsTests(unittest.TestCase):
    available = {BASE, BAD, GOOD, 'mutter'}

    def test_other_rows_are_kept(self):
        rows = [{'release': '44', 'package': 'mutter'}, {'release': '45', 'package': 'mutter'}]
        self.assertEqual(pair.group_native_rows(rows, self.available), rows)

    def test_either_package_becomes_one_ordered_job_per_release(self):
        for chosen in ([BASE], [BAD], [BASE, BAD], [BAD, BASE]):
            with self.subTest(chosen=chosen):
                rows = [{'release': r, 'package': n} for r in ('44', '45') for n in chosen + ['mutter']]
                grouped = pair.group_native_rows(rows, self.available)
                self.assertEqual([row for row in grouped if row['package'] != 'mutter'],
                                 [{'release': '44', 'package': BAD, 'producer': BASE},
                                  {'release': '45', 'package': BAD, 'producer': BASE}])
                self.assertEqual(sum(row['package'] == 'mutter' for row in grouped), 2)

    def test_an_incomplete_pair_is_refused(self):
        with self.assertRaises(ValueError):
            pair.group_native_rows([{'release': '44', 'package': BAD}], {BAD})

    def test_good_alone_builds_after_base(self):
        rows = [{'release': '44', 'package': GOOD}]
        self.assertEqual(pair.group_native_rows(rows, {BASE, GOOD}),
                         [{'release': '44', 'package': GOOD, 'producer': BASE}])
        with self.assertRaises(ValueError):
            pair.group_native_rows(rows, {GOOD})

    def test_each_release_shares_base_between_selected_consumers(self):
        for first, second in ((GOOD, BAD), (BAD, GOOD), (BASE, GOOD)):
            with self.subTest(first=first, second=second):
                rows = [{'release': release, 'package': package}
                        for release in ('44', '45') for package in (first, 'mutter', second)]
                expected = []
                for release in ('44', '45'):
                    expected.extend([
                        {'release': release, 'package': BAD, 'producer': BASE,
                         'additional_consumer': GOOD},
                        {'release': release, 'package': 'mutter'},
                    ])
                self.assertEqual(pair.group_native_rows(rows, self.available), expected)

    def test_the_workflow_groups_the_producer_rows(self):
        workflow = (ROOT / '.github/workflows/rpms.yml').read_text()
        self.assertIn('from gstreamer_rpm_pair import group_native_rows', workflow)
        self.assertIn('rows = group_native_rows(rows, set(all_names))', workflow)
        # The pool step cannot build the producer first; paired rows stay hosted.
        self.assertIn('!matrix.producer &&', workflow)


class SplitUploadsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.out = self.root / 'out'
        for package in (BASE, BAD):
            self.build(package)

    def build(self, package, fedora=45):
        artifacts = []
        for kind, name in (('rpms', f'{package}-1.28.9-1.fc{fedora}.aurora1.aarch64.rpm'),
                           ('srpms', f'{package}-1.28.9-1.fc{fedora}.aurora1.src.rpm')):
            path = self.out / kind / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(name.encode())
            artifacts.append({'filename': name, 'bytes': path.stat().st_size,
                              'sha256': hashlib.sha256(path.read_bytes()).hexdigest()})
        receipt = self.out / 'manifests' / f'{package}.json'
        receipt.parent.mkdir(parents=True, exist_ok=True)
        receipt.write_text(json.dumps({'package': package, 'fedora': fedora, 'succeeded': True,
                                       'architecture': 'aarch64', 'artifacts': artifacts}))

    def split(self, fedora=45):
        pair.split_uploads(self.out, self.out / 'paired', (BASE, BAD), fedora)

    def test_each_package_gets_its_canonical_archive(self):
        self.split()
        for package in (BASE, BAD):
            archive = self.out / 'paired' / f'rpm-f45-{package}' / 'out'
            self.assertEqual(sorted(p.relative_to(archive).as_posix() for p in archive.rglob('*') if p.is_file()),
                             [f'manifests/{package}.json',
                              f'rpms/{package}-1.28.9-1.fc45.aurora1.aarch64.rpm',
                              f'srpms/{package}-1.28.9-1.fc45.aurora1.src.rpm'])

    def test_fedora_44_archives_use_the_plain_prefix(self):
        for package in (BASE, BAD):
            self.build(package, 44)
        for path in self.out.rglob('*fc45*'):
            path.unlink()
        self.split(44)
        self.assertTrue((self.out / 'paired' / f'rpm-{BASE}').is_dir())

    def test_a_changed_rpm_is_refused(self):
        path = next((self.out / 'rpms').glob(f'{BASE}-*.rpm'))
        path.write_bytes(b'x' * path.stat().st_size)
        with self.assertRaisesRegex(ValueError, 'digest'):
            self.split()

    def test_an_unclaimed_rpm_is_refused(self):
        (self.out / 'rpms' / 'stray-1-1.aarch64.rpm').write_bytes(b'stray')
        with self.assertRaisesRegex(ValueError, 'inventory'):
            self.split()

    def test_a_wrong_release_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'receipt'):
            self.split(44)

    def test_a_missing_receipt_is_refused(self):
        (self.out / 'manifests' / f'{BAD}.json').unlink()
        with self.assertRaises(FileNotFoundError):
            self.split()

    def test_cli_stages_all_three_canonical_archives(self):
        self.build(GOOD)
        subprocess.run([sys.executable, str(ROOT / 'scripts/gstreamer_rpm_pair.py'),
                        str(self.out), '45', BASE, BAD, GOOD], check=True)
        staged = self.out / 'paired'
        self.assertEqual({path.name for path in staged.iterdir()},
                         {f'rpm-f45-{package}' for package in (BASE, BAD, GOOD)})
        for package in (BASE, BAD, GOOD):
            self.assertTrue((staged / f'rpm-f45-{package}' / 'out' / 'manifests' /
                             f'{package}.json').is_file())

    def test_an_invalid_good_receipt_leaves_no_uploads(self):
        self.build(GOOD)
        binary = next((self.out / 'rpms').glob(f'{GOOD}-*.rpm'))
        binary.write_bytes(b'x' * binary.stat().st_size)
        with self.assertRaisesRegex(ValueError, 'digest'):
            pair.split_uploads(self.out, self.out / 'paired', (BASE, BAD, GOOD), 45)
        self.assertFalse((self.out / 'paired').exists())


class P210PatchTests(unittest.TestCase):
    def test_p210_chroma_v_offset_is_two_bytes(self):
        patch = (ROOT / 'packages' / BASE / '0001-gstvideo-p210.diff').read_text()
        self.assertRegex(patch, r'\+#define OFFS002\s+\{\s*0,\s*0,\s*2,\s*0\s*\}')
        self.assertIn('PSTR244, PLANE011, OFFS002, SUB422, PACK_P010_10LE', patch)
        self.assertNotIn('PSTR244, PLANE011, OFFS001, SUB422, PACK_P010_10LE', patch)

    def test_matroska_prores_header_includes_eight_byte_prefix(self):
        patch = (ROOT / 'packages' / GOOD / '0005-matroska-preserve-ProRes-profile-tags.patch').read_text()
        self.assertIn('+  frame_size = gst_buffer_get_size (*buf) + 8;', patch)
        self.assertIn("case GST_MAKE_FOURCC ('a', 'p', '4', 'x'):", patch)
        self.assertIn('context->codec_priv = g_strdup ("ap4x");', patch)

    def test_v4l2_prores_alpha_patch_is_wired_in_spec(self):
        spec = (ROOT / 'packages' / GOOD / f'{GOOD}.spec').read_text()
        patch = (ROOT / 'packages' / GOOD / '0006-v4l2-decode-ProRes-alpha-planes.patch').read_text()
        self.assertIn('Patch906:       0006-v4l2-decode-ProRes-alpha-planes.patch', spec)
        self.assertIn('gst_v4l2_prores_decode_alpha', patch)
        self.assertIn('gst_pad_check_reconfigure (decoder->srcpad)', patch)


if __name__ == '__main__':
    unittest.main()
