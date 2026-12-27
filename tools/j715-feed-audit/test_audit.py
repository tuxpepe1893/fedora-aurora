# SPDX-License-Identifier: MIT
import tempfile
import unittest
from pathlib import Path

import audit


class Checks(unittest.TestCase):
    def test_historical_release(self):
        data = audit.TRUST.with_name("release.sha256").read_bytes()
        self.assertEqual(audit.sha(data), audit.OLD)
        self.assertNotEqual(audit.OLD, audit.BASE)
        self.assertEqual(data.count(b"/Packages/"), 2)
        self.assertEqual(data.count(b".src.rpm"), 1)
        with self.assertRaisesRegex(ValueError, "historical"):
            audit.manifest(data, audit.OLD)

    def test_newer_release_even_with_same_packages(self):
        reference = ("origin", {"kernel": ("kernel-95",)})
        audit.compare(reference, reference, audit.BASE)
        with self.assertRaisesRegex(ValueError, "separate release"):
            audit.compare(reference, reference, audit.sha(b"new metadata"))
        with self.assertRaisesRegex(ValueError, "separate release"):
            audit.compare(reference, ("origin", {"kernel": ("kernel-96",)}), audit.sha(b"new"))

    def test_manifest(self):
        data = (audit.sha(b"x") + "  index.html\n").encode()
        with self.assertRaisesRegex(ValueError, "manifest mismatch"):
            audit.manifest(data, audit.BASE)
        for bad in (data + data, data.replace(b"index.html", b"../escape")):
            with self.assertRaisesRegex(ValueError, "invalid manifest"):
                audit.manifest(bad, audit.sha(bad))

    def test_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "input"
            site.mkdir()
            sums = (audit.sha(b"x") + "  index.html\n").encode()
            (site / audit.SUMS).write_bytes(sums)
            (site / (audit.SUMS + ".asc")).write_bytes(b"fixture")
            file = site / "index.html"
            file.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "checksum mismatch"):
                audit.snapshot(site, Path(tmp), audit.sha(sums))
            file.unlink()
            with self.assertRaisesRegex(ValueError, "inventory mismatch"):
                audit.snapshot(site, Path(tmp), audit.sha(sums))
            file.symlink_to(site / audit.SUMS)
            with self.assertRaisesRegex(ValueError, "link"):
                audit.snapshot(site, Path(tmp), audit.sha(sums))

    def test_disabled_exact_names(self):
        text = f"""[j715-testing]
enabled=0
gpgcheck=1
repo_gpgcheck=1
sslverify=1
skip_if_unavailable=0
baseurl=https://example.invalid/{audit.ROOT}
gpgkey=https://example.invalid/{audit.KEY}
includepkgs=a b
"""
        audit.definition(text, {"a", "b"})
        for bad in ("a", "a b c", "a b b", "*"):
            with self.assertRaisesRegex(ValueError, "allowlist"):
                audit.definition(text.replace("a b", bad), {"a", "b"})
        for flag in ("enabled=0", "repo_gpgcheck=1", "sslverify=1"):
            with self.assertRaises(ValueError):
                audit.definition(text.replace(flag, flag[:-1] + "2"), {"a", "b"})
