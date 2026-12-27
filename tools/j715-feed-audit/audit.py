#!/usr/bin/python3
# SPDX-License-Identifier: MIT
"""Offline comparison of complete, separately pinned J715 binary sites."""
import argparse
import configparser
import hashlib
from pathlib import Path
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET

BASE = "557516b998818ae10505034f1b74fb2be92bf0fed9ccd32fb63cb75897353d2d"
OLD = "74504138d6e909d5686b2d78834721d4ea79aaa1e9072fff1c4eaed25ab39682"
KEY = "RPM-GPG-KEY-j715-testing"
CERT = "d73387016d10382fc7cc486857ddaa9a403b05954368684fcab9a5092a6e073a"
FPR = "D53CCE68B2E685C7B80CC56568F0AFA60BE3B332"
ROOT = "fedora/45/aarch64/"
INDEX = ROOT + "repodata/repomd.xml"
SUMS = "SHA256SUMS"
TRUST = Path(__file__).resolve().parent.parent / "j715-testing" / KEY


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def manifest(data, pin):
    actual = sha(data)
    require(actual != OLD, "historical ProRes release, separate source-bearing format")
    require(actual == pin, f"manifest mismatch {actual}, review separately")
    entries = {}
    for line in data.decode("ascii").splitlines():
        digest, path = line.split("  ", 1)
        require(re.fullmatch("[a-f0-9]{64}", digest) and path not in entries
                and all(re.fullmatch(r"[a-zA-Z0-9_+~-][a-zA-Z0-9_+.~-]*", part)
                        for part in path.split("/")), "invalid manifest entry")
        entries[path] = digest
    return entries


def snapshot(site, dest, pin):
    require(site.is_dir() and not site.is_symlink(), "expected a site directory")
    files = set()
    for folder, dirs, names in site.walk(on_error=raise_error):
        for name in dirs + names:
            path = folder / name
            require(not path.is_symlink(), "link in site")
            if name in names:
                require(path.is_file(), "nonregular file")
                files.add(str(path.relative_to(site)))
    sums = (site / SUMS).read_bytes()
    entries = manifest(sums, pin)
    require(files == set(entries) | {SUMS, SUMS + ".asc"}, "site inventory mismatch")
    (dest / SUMS).write_bytes(sums)
    (dest / (SUMS + ".asc")).write_bytes((site / (SUMS + ".asc")).read_bytes())
    for name, digest in entries.items():
        data = (site / name).read_bytes()
        require(sha(data) == digest, "checksum mismatch " + name)
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return entries


def raise_error(error):
    raise error


def definition(text, names):
    cfg = configparser.ConfigParser(interpolation=None)
    cfg.read_string(text)
    require(cfg.sections() == ["j715-testing"] and not cfg.defaults(), "unexpected sections")
    repo = cfg["j715-testing"]
    for key, expected in dict(enabled="0", gpgcheck="1", repo_gpgcheck="1",
                              sslverify="1", skip_if_unavailable="0").items():
        require(repo[key] == expected, "unexpected " + key)
    require(not {"mirrorlist", "metalink", "exclude", "excludepkgs"} & repo.keys(),
            "unexpected source or filter")
    origin = repo["baseurl"].removesuffix(ROOT)
    require(re.fullmatch(r"https://[a-zA-Z0-9.-]+/", origin)
            and repo["baseurl"] == origin + ROOT and repo["gpgkey"] == origin + KEY,
            "unexpected base or key URL")
    require(sorted(repo["includepkgs"].split()) == sorted(names), "allowlist mismatch")
    return origin


def metadata(dest, entries):
    docs = {}
    expected = {KEY, INDEX, INDEX + ".asc", "index.html", "j715-testing.repo"}
    for row in ET.parse(dest / INDEX).findall("{*}data"):
        kind = row.attrib["type"]
        require(kind not in docs, "duplicate metadata")
        href = row.find("{*}location").attrib["href"]
        name = ROOT + href
        require(name in entries and href.startswith("repodata/"), "unknown metadata")
        expected.add(name)
        raw = (dest / name).read_bytes()
        xml = subprocess.check_output(["zstd", "-dc"], input=raw)
        for prefix, content in [("", raw), ("open-", xml)]:
            check = row.find("{*}" + prefix + "checksum")
            require(check.attrib["type"] == "sha256" and check.text == sha(content)
                    and int(row.findtext("{*}" + prefix + "size")) == len(content),
                    "metadata mismatch " + kind)
        doc = ET.fromstring(xml)
        docs[kind] = doc.findall("{*}package")
        require(len(docs[kind]) == int(doc.attrib["packages"]), "wrong package count")
    require(set(docs) == {"primary", "filelists", "other"}, "unexpected metadata set")
    packages = {}
    for p in docs["primary"]:
        name, arch = p.findtext("{*}name"), p.findtext("{*}arch")
        version = p.find("{*}version").attrib
        evr = [version[k] for k in ("epoch", "ver", "rel")]
        path = ROOT + p.find("{*}location").attrib["href"]
        check = p.find("{*}checksum")
        require(name not in packages and arch in {"aarch64", "noarch"}
                and path == ROOT + f"Packages/{name}-{evr[1]}-{evr[2]}.{arch}.rpm"
                and check.attrib["type"] == "sha256" and entries[path] == check.text
                and (dest / path).stat().st_size == int(p.find("{*}size").attrib["package"]),
                "invalid package " + name)
        expected.add(path)
        packages[name] = (path, arch, *evr)
    require(packages and expected == set(entries), "unexpected release files or sources")
    for kind in ("filelists", "other"):
        rows = sorted((p.attrib["name"], p.attrib["arch"], p.attrib["pkgid"]) for p in docs[kind])
        require(rows == sorted((n, v[1], entries[v[0]]) for n, v in packages.items()),
                "inventory mismatch " + kind)
    return packages


def audit(site, pin):
    scratch = Path(tempfile.gettempdir()).resolve()
    require(not scratch.is_relative_to(site.resolve()), "scratch must be outside the input")
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        home = Path(tmp)
        dest = home / "site"
        dest.mkdir()
        entries = snapshot(site, dest, pin)
        key = dest / KEY
        require(entries[KEY] == CERT and sha(TRUST.read_bytes()) == CERT, "certificate mismatch")

        def run(*args):
            return subprocess.check_output(args, env=dict(PATH="/usr/bin", HOME=tmp,
                                           GNUPGHOME=tmp, LC_ALL="C")).decode()

        ring = home / "trust.gpg"
        run("gpg", "--no-options", "--no-autostart", "--batch", "--dearmor", "-o", ring, key)
        for name in (SUMS, INDEX):
            status = run("gpgv", "--keyring", ring, "--status-fd", "1",
                         dest / (name + ".asc"), dest / name)
            require(re.findall(r"^\[GNUPG:\] VALIDSIG (\S+)", status, re.M) == [FPR],
                    "wrong signer " + name)
        packages = metadata(dest, entries)
        origin = definition((dest / "j715-testing.repo").read_text(), packages)
        db = home / "rpmdb"
        db.mkdir()
        run("rpmkeys", "--dbpath", db, "--import", key)
        for name, (path, *fields) in packages.items():
            result = run("rpmkeys", "--dbpath", db, "-Kv", dest / path)
            require("signature, key fingerprint: " + FPR.lower() + ": OK" in result,
                    "missing trusted RPM signature " + name)
            header = run("rpm", "--dbpath", db, "-qp", "--qf",
                         "%{NAME} %{ARCH} %{EPOCHNUM} %{VERSION} %{RELEASE}", dest / path)
            require(header.split() == [name, *fields], "RPM header mismatch " + name)
        print(pin, len(packages), "signed binaries, no SRPM, disabled exact allowlist")
        return origin, packages


def compare(reference, candidate, pin):
    origin, packages = reference
    other, inventory = candidate
    require(origin == other, "different origin")
    for name in sorted(packages.keys() | inventory.keys()):
        if packages.get(name) != inventory.get(name):
            print(name, packages.get(name), "->", inventory.get(name))
    require(pin == BASE and packages == inventory, "separate release, no substitution")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("--site", type=Path)
    parser.add_argument("--sha256")
    args = parser.parse_args()
    if (args.site is None) != (args.sha256 is None):
        parser.error("--site and its independent --sha256 must be supplied together")
    reference = audit(args.baseline, BASE)
    if args.site is not None:
        compare(reference, audit(args.site, args.sha256), args.sha256)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, AttributeError, ET.ParseError, configparser.Error,
            subprocess.CalledProcessError) as exc:
        raise SystemExit(f"audit failed: {exc}")
