# SPDX-License-Identifier: MIT
"""A changing feed must satisfy both the signature and the pinned manifest."""
from collections import Counter
from contextlib import redirect_stdout
import io
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('feed', Path(__file__).with_name('check-live.py'))
feed = importlib.util.module_from_spec(spec)
spec.loader.exec_module(feed)


class Readback(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        here = Path(tmp.name)
        data = json.dumps({'packages': []}).encode()
        self.index = feed.PREFIX + 'repomd.xml'
        self.files = {self.index: b'current', feed.KEY: b'public', 'j715-testing.repo': b'config',
                      'upstream.json': data}
        sums = ''.join(hashlib.sha256(body).hexdigest() + '  ' + name + '\n'
                       for name, body in self.files.items()).encode()
        self.files.update({'SHA256SUMS': sums, 'SHA256SUMS.asc': b'signature',
                           self.index + '.asc': b'index signature'})
        (here / 'release.sha256').write_bytes(sums)
        (here / 'baseline.json').write_bytes(data)
        (here / feed.KEY).write_bytes(self.files[feed.KEY])
        self.enterContext(patch.object(feed, 'HERE', here))
        self.commands = self.enterContext(patch.object(feed.subprocess, 'run'))
        self.reads = Counter()

    def read(self, path):
        self.reads[path] += 1
        if path == self.index and self.reads[path] == 1:
            return self.first
        return self.files[path]

    def test_one_copy_of_each_object(self):
        self.first = self.files[self.index]
        with redirect_stdout(io.StringIO()):
            feed.check_release(self.read)
        self.assertEqual(self.reads, Counter(self.files.keys()))
        self.assertEqual(self.commands.call_count, 3)

    def test_previous_signed_index_mixed_with_new_manifest(self):
        # Both signatures can be valid in isolation during a rollout.
        self.first = b'previous'
        with self.assertRaisesRegex(ValueError, 'unexpected release file'):
            feed.check_release(self.read)
        self.assertEqual(self.reads[self.index], 1)
