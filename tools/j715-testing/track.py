#!/usr/bin/python3
# SPDX-License-Identifier: MIT
"""Check a Fedora 45 aarch64 testing overlay against Aurora Silicon.

Run track.py --base OFFICIAL_BUILD_BASE *.rpm [--previous last.json] on the
actual binary RPMs. Recheck with track.py --manifest last.json (freshness
only, with no local package verification). Save stdout separately and keep
the last trusted baseline if the check fails. Exit 0 means ahead of upstream,
2 requires a rebuild or review, and 1 means verification could not complete.
No key import, installation, signing, publication or branch updates.
"""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.request import urlopen
import xml.etree.ElementTree as ET

import rpm


ROOT = Path(__file__).resolve().parents[2]
KEY = "D6C974933C41AACE00AE3C4591B639B8C6A77AC1"
FEED = "https://aurorasilicon.org/fedora-aurora/45/testing/aarch64/"
PROJECT = "https://github.com/aurora-silicon/fedora-aurora"
MIN_REVISION = 1797852352  # Signed testing-f45-20261221.6
REPO = "{http://linux.duke.edu/metadata/repo}"
COMMON = "{http://linux.duke.edu/metadata/common}"
RPM = "{http://linux.duke.edu/metadata/rpm}"
XML_BASE = "{http://www.w3.org/XML/1998/namespace}base"
TAG = r"testing-f45-([0-9]{8})\.([0-9]+)"
FIELDS = ("name", "arch", "evr", "source", "sha256")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def command(*args, **kwargs):
    return subprocess.run(args, check=True, capture_output=True, timeout=120, **kwargs).stdout


def fetch(path, limit):
    url = FEED + path
    with urlopen(url, timeout=30) as response:
        require(response.url == url, "unexpected repository redirect")
        raw = response.read(limit + 1)
    require(0 < len(raw) <= limit, "unexpected size for " + path)
    return raw


def verify_index(index, signature):
    require((ROOT / "keys/fingerprint.txt").read_text().strip() == KEY, "Aurora key pin changed")
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        (tmp / "index").write_bytes(index)
        (tmp / "signature").write_bytes(signature)
        keyring = tmp / "aurora.gpg"
        command("gpg", "--homedir", tmp, "--batch", "--no-options", "--output", keyring,
                "--dearmor", ROOT / "keys/RPM-GPG-KEY-aurora")
        status = command("gpgv", "--homedir", tmp, "--keyring", keyring, "--status-fd=1",
                         tmp / "signature", tmp / "index", text=True)
    signers = re.findall(r"^\[GNUPG:\] VALIDSIG (\S+) ", status, re.M)
    require(signers == [KEY], "unexpected Aurora signing key")


def check_data(record, data, prefix=""):
    digest = record.find(REPO + prefix + "checksum")
    require(digest is not None and digest.get("type") == "sha256" and digest.text == sha(data),
            "invalid " + prefix + "checksum for primary metadata")
    require(record.findtext(REPO + prefix + "size") == str(len(data)), "primary size mismatch")


def version(evr):
    epoch, _, rest = evr.rpartition(":")
    ver, rel = rest.rsplit("-", 1)
    require((epoch or "0").isdigit() and ver and rel, "invalid RPM version")
    return epoch or "0", ver, rel


def compare(left, right):
    return rpm.labelCompare(version(left), version(right))


def parse_primary(data):
    root = ET.fromstring(data)
    packages = root.findall(COMMON + "package")
    require(packages and root.get("packages") == str(len(packages)), "invalid package count")
    releases = set()
    official = {}
    for pkg in packages:
        location = pkg.find(COMMON + "location")
        url = location.attrib[XML_BASE]
        match = re.fullmatch(re.escape(PROJECT) + "/releases/download/(" + TAG + ")/", url)
        require(match, "unexpected package release URL")
        releases.add(match[1])
        key = pkg.findtext(COMMON + "name"), pkg.findtext(COMMON + "arch")
        v = pkg.find(COMMON + "version").attrib
        evr = f"{v['ver']}-{v['rel']}"
        if v.get("epoch", "0") != "0":
            evr = v["epoch"] + ":" + evr
        digest = pkg.find(COMMON + "checksum")
        require(digest.get("type") == "sha256" and re.fullmatch("[a-f0-9]{64}", digest.text),
                "invalid RPM digest")
        srpm = pkg.findtext(COMMON + "format/" + RPM + "sourcerpm")
        source = srpm.rsplit("-", 2)[0]
        prev = official.get(key)
        order = compare(evr, prev["evr"]) if prev else 1
        if order == 0:
            require(prev["sha256"] == digest.text, "ambiguous official build for " + key[0])
        elif order > 0:
            official[key] = {"evr": evr, "sha256": digest.text, "source": source}
    require(len(releases) == 1, "mixed Aurora snapshots")
    return releases.pop(), official


def snapshot():
    raw = fetch("repodata/repomd.xml", 2 << 20)
    verify_index(raw, fetch("repodata/repomd.xml.asc", 65536))
    repo = ET.fromstring(raw)
    revision = int(repo.findtext(REPO + "revision"))
    records = repo.findall(REPO + "data[@type='primary']")
    require(len(records) == 1, "expected one primary record")
    record = records[0]
    href = record.find(REPO + "location").attrib["href"]
    require(re.fullmatch(r"repodata/[a-f0-9]{64}-primary\.xml\.zst", href), "invalid primary path")
    compressed = fetch(href, 32 << 20)
    check_data(record, compressed)
    require(int(record.findtext(REPO + "open-size")) <= 128 << 20, "oversized primary metadata")
    data = command("zstd", "-dc", input=compressed)
    check_data(record, data, "open-")
    release, official = parse_primary(data)
    return {"release": release, "revision": revision, "repomd_sha256": sha(raw)}, official


def read_build(path):
    require(path.is_file() and not path.is_symlink() and path.suffix == ".rpm", "expected binary RPM")
    with path.open("rb") as f:
        header = rpm.TransactionSet().hdrFromFdno(f)
        f.seek(0)
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    epoch = str(header["epoch"] or 0)
    evr = (epoch + ":" if epoch != "0" else "") + header["version"] + "-" + header["release"]
    require(header["sourcerpm"], "source RPMs cannot be published as binary packages")
    return {"name": header["name"], "arch": header["arch"], "evr": evr,
            "source": header["sourcerpm"].rsplit("-", 2)[0], "sha256": digest}


def validate(builds):
    names = set()
    require(builds, "empty inventory")
    for row in builds:
        name = row["name"]
        require(all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9+_.-]*", row[k]) for k in ("name", "source")),
                "invalid RPM name")
        require(re.fullmatch("[0-9a-f]{64}", row["sha256"]), "invalid local digest")
        require(name not in names, "duplicate build for " + name)
        require(row["arch"] in ("aarch64", "noarch") and
                re.search(r"\.fc45(?:\.|$)", version(row["evr"])[2]), "expected Fedora 45 ARM64 build")
        names.add(name)


def git(repo, *args):
    return command("git", "-C", repo, "--no-replace-objects", *args, text=True).strip()


def recipes(repo, commit, sources):
    pins = json.loads(git(repo, "show", commit + ":sources.json"))
    result = {}
    for src in sources:
        entry = git(repo, "ls-tree", commit, "--", "packages/" + src).split()
        tree = entry[2] if entry and entry[1] == "tree" else None
        pin = pins.get(src)
        result[src] = {"recipe": tree, "pin": pin.get("commit") if pin else None,
                       "pin_sha256": sha(json.dumps(pin, sort_keys=True).encode()) if pin else None}
    return result


def sources_at_head(base, sources):
    require(re.fullmatch("[0-9a-f]{7,40}", base), "expected an official Fedora commit SHA")
    url = PROJECT + ".git"
    head = git(ROOT, "ls-remote", "--exit-code", url, "refs/heads/main").split()[0]
    require(re.fullmatch("[0-9a-f]{40}", head), "invalid upstream main SHA")
    with tempfile.TemporaryDirectory() as tmp:
        repo = ROOT
        try:
            git(repo, "merge-base", "--is-ancestor", base, head)
        except subprocess.CalledProcessError:
            # CI may only have the fork's tip. Fetch upstream history separately.
            git(tmp, "init", "--bare", "--quiet")
            git(tmp, "fetch", "--quiet", "--no-tags", url, head)
            repo = tmp
            git(repo, "merge-base", "--is-ancestor", base, head)
        full = git(repo, "rev-parse", "--verify", base + "^{commit}")
        return full, head, recipes(repo, full, sources), recipes(repo, head, sources)


def release_number(tag):
    return tuple(int(x) for x in re.fullmatch(TAG, tag).groups())


def evaluate(builds, baseline, metadata, official, sources):
    base, head, original, latest = sources
    reasons = []
    if metadata["revision"] < MIN_REVISION:
        reasons.append("snapshot-before-minimum")
    if baseline:
        require(baseline["schema"] == 1 and baseline["status"] == "ready",
                "expected a previously accepted report")
        if metadata["revision"] < baseline["revision"] or (
                release_number(metadata["release"]) < release_number(baseline["release"])):
            reasons.append("upstream-rollback")
        if metadata["revision"] == baseline["revision"] or metadata["release"] == baseline["release"]:
            if metadata["repomd_sha256"] != baseline["repomd_sha256"]:
                reasons.append("republished-snapshot")
    packages = []
    for build in sorted(builds, key=lambda b: b["name"]):
        name, arch, src = build["name"], build["arch"], build["source"]
        failures = []
        peer = name
        # The optional owner template is shipped from the same SRPM as aura.
        if name == "aura-owner-stage2" and src == "aura" and (name, arch) not in official:
            peer = "aura"
        current = official.get((peer, arch))
        if not current:
            failures.append("missing-official-package")
        elif current["source"] != src:
            failures.append("official-source-mismatch")
        elif compare(current["evr"], build["evr"]) >= 0:
            failures.append("upstream-caught-up")
        if not latest[src]["recipe"] or not original[src]["recipe"]:
            failures.append("missing-recipe")
        elif original[src] != latest[src]:
            failures.append("source-changed")
        packages.append({**build, "compared_to": peer,
                         "official_evr": current["evr"] if current else None,
                         "official_sha256": current["sha256"] if current else None,
                         "reasons": failures})
    hold = reasons or any(p["reasons"] for p in packages)
    return {"schema": 1, "status": "hold" if hold else "ready", "base": base,
            "upstream": head, **metadata, "sources": latest, "packages": packages,
            "reasons": reasons}


def track(args):
    previous = args.manifest or args.previous
    baseline = json.loads(previous.read_bytes()) if previous else None
    if args.manifest:
        base = baseline["base"]
        builds = [{k: p[k] for k in FIELDS} for p in baseline["packages"]]
    else:
        base = args.base
        builds = [read_build(path) for path in args.rpms]
    validate(builds)
    metadata, official = snapshot()
    sources = sources_at_head(base, sorted({b["source"] for b in builds}))
    return evaluate(builds, baseline, metadata, official, sources)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--base", help="official fedora-aurora base commit for these builds")
    mode.add_argument("--manifest", type=Path, help="recheck an accepted JSON report without RPMs")
    parser.add_argument("--previous", type=Path, help="prior accepted JSON to detect release regression")
    parser.add_argument("rpms", type=Path, nargs="*")
    args = parser.parse_args()
    if args.manifest and (args.previous or args.rpms):
        parser.error("--manifest must be used alone")
    if args.base and not args.rpms:
        parser.error("--base needs at least one binary RPM")
    try:
        report = track(args)
    except (ValueError, OSError, TypeError, KeyError, IndexError, AttributeError,
            ET.ParseError, rpm.error, subprocess.SubprocessError) as exc:
        report = {"schema": 1, "status": "error", "reasons": [str(exc)]}
    print(json.dumps(report, sort_keys=True, indent=2))
    return {"ready": 0, "hold": 2, "error": 1}[report["status"]]


if __name__ == "__main__":
    sys.exit(main())
