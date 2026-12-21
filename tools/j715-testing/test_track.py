# SPDX-License-Identifier: MIT
"""Offline tracker tests. Run with python3 -m unittest discover -s tools/j715-testing."""

from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import track


def package(version="2", digest="a", release="testing-f45-20261221.6"):
    return f"""<package type="rpm">
  <name>aura</name><arch>aarch64</arch>
  <version epoch="0" ver="1.0~b23" rel="{version}.fc45"/>
  <checksum type="sha256">{digest * 64}</checksum>
  <location xml:base="{track.PROJECT}/releases/download/{release}/" href="aura.rpm"/>
  <format><rpm:sourcerpm>aura-1.0~b23-{version}.fc45.src.rpm</rpm:sourcerpm></format>
</package>"""


def primary(*entries):
    return (f'<metadata xmlns="{track.COMMON[1:-1]}" xmlns:rpm="{track.RPM[1:-1]}" '
            f'packages="{len(entries)}">' + "".join(entries) + '</metadata>').encode()


class SignedSnapshot(unittest.TestCase):
    def test_wrong_fingerprint(self):
        with patch.object(track, "command", return_value="[GNUPG:] VALIDSIG AABB 123"):
            with self.assertRaisesRegex(ValueError, "signing key"):
                track.verify_index(b"input", b"signature")

    def test_unverified_index_is_never_parsed(self):
        with patch.object(track, "fetch", return_value=b"invalid") as fetch, \
                patch.object(track, "verify_index", side_effect=ValueError("bad signature")):
            with self.assertRaisesRegex(ValueError, "bad signature"):
                track.snapshot()
        self.assertEqual(fetch.call_count, 2)

    def test_authenticated_index_and_primary_digests(self):
        data = primary(package())
        compressed = subprocess.check_output(["zstd", "-qc"], input=data)
        for change, expected in (("none", None), ("packed", "checksum"),
                                 ("open", "open-checksum"), ("path", "primary path")):
            with self.subTest(change):
                href = "../primary" if change == "path" else f"repodata/{track.sha(compressed)}-primary.xml.zst"
                index = f"""<repomd xmlns="{track.REPO[1:-1]}">
<revision>1797852352</revision><data type="primary">
  <location href="{href}"/>
  <checksum type="sha256">{track.sha(compressed) if change != 'packed' else 'bad'}</checksum>
  <open-checksum type="sha256">{track.sha(data) if change != 'open' else 'bad'}</open-checksum>
  <size>{len(compressed)}</size><open-size>{len(data)}</open-size>
</data></repomd>""".encode()
                with patch.object(track, "verify_index"), \
                        patch.object(track, "fetch", side_effect=[index, b"signature", compressed]):
                    if expected:
                        with self.assertRaisesRegex(ValueError, expected):
                            track.snapshot()
                    else:
                        meta, official = track.snapshot()
                        self.assertEqual(meta["repomd_sha256"], track.sha(index))
                        self.assertIn(("aura", "aarch64"), official)

    def test_highest_evr_wins(self):
        _, repo = track.parse_primary(primary(package("10"), package("2")))
        self.assertEqual(repo["aura", "aarch64"]["evr"], "1.0~b23-10.fc45")

    def test_mixed_release_or_ambiguous_digest(self):
        for other in (package(release="testing-f45-20261221.7"), package(digest="c")):
            with self.subTest(other), self.assertRaises(ValueError):
                track.parse_primary(primary(package(), other))


class Overlay(unittest.TestCase):
    def setUp(self):
        self.build = dict(name="aura", arch="aarch64", source="aura", evr="1.0~b23-3.fc45", sha256="a"*64)
        self.meta = dict(release="testing-f45-20261221.6", revision=track.MIN_REVISION, repomd_sha256="c"*64)
        _, self.official = track.parse_primary(primary(package()))
        self.src = {"aura": {"recipe": "tree1", "pin": "v1"}}

    def report(self, old=None, latest=None):
        sources = ("base", "main", self.src, latest or self.src)
        return track.evaluate([self.build], old, self.meta, self.official, sources)

    def test_epoch_and_prerelease(self):
        self.assertGreater(track.compare("1:0.1-1.fc45", "9-1.fc45"), 0)
        self.assertLess(track.compare("1.0~b23-5.fc45", "1.0-1.fc45"), 0)

    def test_upstream_catchup(self):
        self.assertEqual(self.report()["status"], "ready")
        for v in ("1.0~b23-2.fc45", "1.0~b23-1.fc45"):
            self.build["evr"] = v
            self.assertEqual(self.report()["packages"][0]["reasons"], ["upstream-caught-up"])

    def test_owner_template_tracks_parent(self):
        self.build["name"] = "aura-owner-stage2"
        report = self.report()
        self.assertEqual(report["status"], "ready")
        self.assertEqual(report["packages"][0]["compared_to"], "aura")
        self.official["aura-owner-stage2", "aarch64"] = dict(
            self.official["aura", "aarch64"], evr=self.build["evr"])
        self.assertEqual(self.report()["status"], "hold")

    def test_removed_package(self):
        self.official.clear()
        self.assertEqual(self.report()["status"], "hold")

    def test_recipe_and_pin_changes(self):
        for field in ("recipe", "pin"):
            src = {"aura": {**self.src["aura"], field: "new"}}
            self.assertIn("source-changed", self.report(latest=src)["packages"][0]["reasons"])

    def test_snapshot_rollback(self):
        accepted = self.report()
        self.meta["revision"] -= 1
        self.assertIn("upstream-rollback", self.report(accepted)["reasons"])

    def test_immutable_release(self):
        accepted = self.report()
        self.meta["repomd_sha256"] = "b" * 64
        self.assertIn("republished-snapshot", self.report(accepted)["reasons"])

    def test_malformed_inventory(self):
        for builds in ([], [self.build, self.build], [dict(self.build, arch="x86_64")],
                       [dict(self.build, evr="1-2.fc44")], [dict(self.build, source="../foo")]):
            with self.subTest(builds=builds), self.assertRaises(ValueError):
                track.validate(builds)

    def test_read_recipe_from_commit_only(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            track.git(d, "init", "--quiet")
            (folder / "packages/aura").mkdir(parents=True)
            (folder / "packages/aura/aura.spec").write_text("Version: 1")
            pins = folder / "sources.json"
            pins.write_text('{"aura":{"commit":"stable"}}')
            track.git(d, "add", ".")
            track.git(d, "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
                      "-c", "commit.gpgSign=false", "commit", "-qm", "fixture")
            pins.write_text('{"aura":{"commit":"edited"}}')
            data = track.recipes(folder, "HEAD", ["aura", "absent"])
            self.assertEqual(data["aura"]["pin"], "stable")
            self.assertIsNone(data["absent"]["recipe"])


if __name__ == "__main__":
    unittest.main()
