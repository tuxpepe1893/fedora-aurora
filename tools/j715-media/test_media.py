# SPDX-License-Identifier: MIT
import hashlib
import io
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import media
import sysroot


class SourceChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_recipe_pins(self):
        self.assertEqual(len(media.PINS["recipes"]), 54)
        for name, digest in media.PINS["recipes"].items():
            media.read(media.ROOT / name, digest)
        for name, digest in media.PINS["patches"].items():
            media.read(media.HERE / name, digest)

    def test_fedora_tree_and_wrong_pin(self):
        pin = media.PINS["git"]["fedora-aurora"]
        media.check_tree(media.ROOT, pin)
        with self.assertRaises(ValueError):
            media.check_tree(media.ROOT, dict(pin, tree="0" * 40))

    def test_trial_only(self):
        path = media.ROOT / "packages" / media.VA / (media.VA + ".spec")
        original = path.read_bytes()
        staged = media.patched(original, "libva-trial.patch", media.PINS["trial_spec"])
        self.assertIn(b"Release: 8%{?dist}.aurora.j715.1\n", staged)
        self.assertIn(media.PINS["git"]["libva-v4l2_request"]["commit"].encode(), staged)
        self.assertEqual(original.split(b"ExclusiveArch:")[1], staged.split(b"ExclusiveArch:")[1])
        self.assertEqual(path.read_bytes(), original)
        with self.assertRaises(ValueError):
            media.patched(original + b"\n", "libva-trial.patch", media.PINS["trial_spec"])

    def test_bad_flv_source(self):
        old, new = self.root / "old", self.root / "new"
        old.write_bytes(b"not the pinned source")
        with self.assertRaises(ValueError):
            media.test_copy(old, new)
        self.assertFalse(new.exists())

    def test_stage_fail_closed(self):
        groups = {"pkg": {"a.spec": b"spec", "source": b"archive"}}
        out = self.root / "stage"
        media.stage(groups, out)
        media.verify_stage(groups, out)
        with self.assertRaises(FileExistsError):
            media.stage(groups, out)
        path = out / "pkg/SOURCES/source"
        path.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            media.verify_stage(groups, out)
        path.unlink()
        with self.assertRaises(ValueError):
            media.verify_stage(groups, out)
        path.symlink_to(out / "pkg/SPECS/a.spec")
        with self.assertRaises(ValueError):
            media.verify_stage(groups, out)

    def test_srpm_rejects_extra_or_changed_payload(self):
        groups = {media.VA: {"input": b"expected"}}
        with patch.dict(media.SRPMS, {media.VA: "1"}, clear=True):
            path = self.root / f"{media.VA}-1.src.rpm"
            path.touch()
            for items in ([], [b"wrong"], [b"expected", b"expected"]):
                data = io.BytesIO()
                with tarfile.open(fileobj=data, mode="w") as archive:
                    for item in items:
                        info = tarfile.TarInfo("./input")
                        info.size = len(item)
                        archive.addfile(info, io.BytesIO(item))
                with patch.object(media.subprocess, "check_output", return_value=data.getvalue()):
                    with self.assertRaises(ValueError):
                        media.verify_srpms(groups, self.root)

    def test_sysroot_lock(self):
        names = media.read(media.HERE / "fedora45.lock", media.PINS["fedora45_lock"])
        self.assertEqual(len(names.splitlines()), 581)
        with self.assertRaises(ValueError):
            sysroot.check_set([])

    def test_corrupt_archive(self):
        f = self.root / "archive"
        f.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            media.read(f, hashlib.sha256(b"original").hexdigest())


if __name__ == "__main__":
    unittest.main()
