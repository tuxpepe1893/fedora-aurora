# SPDX-License-Identifier: MIT
"""Reconstruct the F45 media sources in a new directory. No network or installs."""

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PINS = json.loads((HERE / "pins.json").read_text())
VA = "libva-v4l2-request-avd"
GOOD = "gstreamer1-plugins-good"
BASE = "gstreamer1-plugins-base"
SRPMS = {GOOD: "1.28.10-2.fc45.aurora5", VA: "1.3.r11-8.fc45.aurora.j715.1"}


def checked(data, digest, label):
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"SHA256 mismatch: {label}")
    return data


def read(path, digest):
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"expected a regular input: {path.name}")
    return checked(path.read_bytes(), digest, path.name)


def git(repo, *args):
    return subprocess.check_output(["git", "--no-replace-objects", "-C", repo, *args])


def check_tree(repo, pin):
    actual = git(repo, "rev-parse", "--verify", pin["commit"] + "^{tree}")
    if actual.decode().strip() != pin["tree"]:
        raise ValueError(f"wrong tree for {pin['commit']}")


def patched(data, patch, expected):
    diff = read(HERE / patch, PINS["patches"][patch])
    with tempfile.TemporaryDirectory() as scratch:
        target = Path(scratch) / "input"
        target.write_bytes(data)
        subprocess.run(["patch", "--batch", "--forward", "--fuzz=0", "-s", "input"],
                       input=diff, cwd=scratch, check=True)
        return read(target, expected)


def sources(inputs, archives):
    check_tree(ROOT, PINS["git"]["fedora-aurora"])
    for name, pin in PINS["git"].items():
        if name != "fedora-aurora":
            check_tree(inputs / name, pin)
            git(inputs / name, "diff", "--quiet", "--no-ext-diff", pin["commit"], "--")
    for name, digest in PINS["patches"].items():
        read(HERE / name, digest)

    groups = {name: {} for name in (GOOD, BASE, VA)}
    for name, digest in PINS["recipes"].items():
        data = read(ROOT / name, digest)
        path = Path(name)
        if path.parent.name in groups and path.name != "sources":
            groups[path.parent.name][path.name] = data

    spec = VA + ".spec"
    groups[VA][spec] = patched(groups[VA][spec], "libva-trial.patch", PINS["trial_spec"])
    repo = "libva-v4l2_request"
    commit = PINS["git"][repo]["commit"]
    archive = git(inputs / repo, "archive", "--format=tar.gz",
                  f"--prefix={repo}-{commit}/", commit)
    key = f"{VA}-{commit}.tar.gz"
    groups[VA][key] = checked(archive, PINS["archives"][key], key)
    for name, digest in PINS["archives"].items():
        if name == key:
            continue
        data = read(archives / name, digest)
        if name.startswith("gst-"):
            group = BASE if name.startswith("gst-plugins-base-") else GOOD
            groups[group][name] = data
    return groups


def verify_srpms(groups, directory):
    for name, evr in SRPMS.items():
        path = directory / f"{name}-{evr}.src.rpm"
        with path.open("rb") as stream:
            raw = subprocess.check_output(["rpm2archive", "-n", "-"], stdin=stream)
        remaining = groups[name].copy()
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
            for member in archive:
                key = member.name.removeprefix("./")
                if (not member.isfile() or key not in remaining
                        or archive.extractfile(member).read() != remaining.pop(key)):
                    raise ValueError(f"unexpected or changed item: {key}")
        if remaining:
            raise ValueError(f"missing items: {sorted(remaining)}")
        print(f"{path.name}: {len(groups[name])} source files identical")


def layout(groups):
    return {Path(group, "SPECS" if name.endswith(".spec") else "SOURCES", name): data
            for group, files in groups.items() for name, data in files.items()}


def stage(groups, out):
    out.mkdir(mode=0o700)
    for path, data in layout(groups).items():
        dest = out / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as stream:
            stream.write(data)


def verify_stage(groups, out):
    expected = layout(groups)
    if out.is_symlink() or not out.is_dir():
        raise ValueError("invalid stage")
    for path in out.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"symlink in stage: {path.name}")
        if path.is_dir():
            continue
        key = path.relative_to(out)
        if not path.is_file() or key not in expected or path.read_bytes() != expected.pop(key):
            raise ValueError(f"unexpected or altered stage file: {key}")
    if expected:
        raise ValueError("incomplete stage")


def test_copy(src, dest):
    data = read(src, PINS["flv_original"])
    fixed = patched(data, "flvmux-test-only.patch", PINS["flv_fixed"])
    with dest.open("xb") as stream:
        stream.write(fixed)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("repos", type=Path, help="parent of the three pinned companion repos")
    cli.add_argument("archives", type=Path, help="directory with the three upstream tar.xz files")
    cli.add_argument("--srpms", type=Path, help="compare both reference SRPM payloads")
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--stage", type=Path, help="create fresh source trees")
    mode.add_argument("--verify", type=Path, help="verify a previously created source stage")
    cli.add_argument("--flv", nargs=2, type=Path, metavar=("ORIGINAL", "NEW"),
                     help="produce a separate corrected test source, never overwrite")
    args = cli.parse_args()
    os.umask(0o077)
    groups = sources(args.repos, args.archives)
    if args.srpms:
        verify_srpms(groups, args.srpms)
    if args.flv:
        test_copy(*args.flv)
    if args.stage:
        stage(groups, args.stage)
    if args.verify:
        verify_stage(groups, args.verify)
    print("Media inputs verified")


if __name__ == "__main__":
    main()
