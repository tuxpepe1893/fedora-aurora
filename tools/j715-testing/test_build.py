# SPDX-License-Identifier: MIT
"""Offline tests for reuse of previously published signed package bytes."""
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import build


class MediaScope(unittest.TestCase):
    def setUp(self):
        name = 'gstreamer1-plugins-good'
        self.main = dict(name=name, source=name, arch='aarch64', evr='1.28.10-2.fc45.aurora3~local1')
        self.qt = dict(self.main, name=name + '-qt6')

    def test_both_orders(self):
        for pair in ([self.main, self.qt], [self.qt, self.main]):
            build.require_prores({'packages': pair})

    def test_only_matching_pair(self):
        for rows in ([], [self.main], [self.qt], [self.main, self.main],
                     [self.main, self.qt, dict(self.main, name='aura')],
                     [self.main, dict(self.qt, name='update-aura')],
                     [self.main, dict(self.qt, evr='1.28.10-2.fc45.aurora2')],
                     [self.main, dict(self.qt, arch='x86_64')],
                     [self.main, dict(self.qt, source='unrelated')]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                build.require_prores({'packages': rows})


class PackageReuse(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.name = 'sources/owner.src.rpm'
        (self.base / 'sources').mkdir()
        self.dest = self.base / 'out.rpm'
        self.dest.write_bytes(b'unsigned')
        self.pins = {}

    def pin(self, suffix='', data=b'signed'):
        name = self.name + suffix
        (self.base / name).write_bytes(data)
        self.pins[name] = hashlib.sha256(data).hexdigest()

    def reuse(self):
        return build.reuse_signed(self.base, self.dest, self.name, self.pins)

    def test_new_version_needs_signature(self):
        self.assertFalse(self.reuse())
        self.assertEqual(self.dest.read_bytes(), b'unsigned')

    def test_whole(self):
        self.pin()
        self.assertTrue(self.reuse())
        self.assertEqual(self.dest.read_bytes(), b'signed')

    def test_parts_in_order(self):
        self.pin('.part001', b'B')
        self.pin('.part000', b'A')
        self.assertTrue(self.reuse())
        self.assertEqual(self.dest.read_bytes(), b'AB')

    def test_part_gap(self):
        self.pin('.part001')
        with self.assertRaisesRegex(ValueError, 'nonconsecutive'):
            self.reuse()

    def test_ambiguous(self):
        self.pin()
        self.pin('.part000')
        with self.assertRaisesRegex(ValueError, 'ambiguous'):
            self.reuse()

    def test_changed_content(self):
        self.pin()
        (self.base / self.name).write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'mismatch'):
            self.reuse()

    def test_missing_or_linked(self):
        self.pin()
        path = self.base / self.name
        path.unlink()
        with self.assertRaisesRegex(ValueError, 'missing'):
            self.reuse()
        path.symlink_to(self.dest)
        with self.assertRaisesRegex(ValueError, 'missing'):
            self.reuse()
