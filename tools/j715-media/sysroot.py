# SPDX-License-Identifier: MIT
"""Offline F45 sysroot setup. Only data extraction, never target transactions."""

import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile

from media import HERE, PINS, read

FEDORA = "4f50a6114cd5c6976a7f1179655a4b02f577861e"
AURORA = "d6c974933c41aace00ae3c4591b639b8c6a77ac1"


def check_set(packages):
    lock = read(HERE / "fedora45.lock", PINS["fedora45_lock"]).decode().splitlines()
    if [f.stem for f in sorted(packages)] != lock:
        raise ValueError("unexpected target RPM names")
    digest = hashlib.sha256()
    for rpm in sorted(packages):
        if rpm.is_symlink() or not rpm.is_file():
            raise ValueError(rpm.name)
        with rpm.open("rb") as stream:
            value = hashlib.file_digest(stream, "sha256").hexdigest()
        digest.update(f"{value}  {rpm.name}\n".encode())
    if digest.hexdigest() != PINS["sysroot_sha256"]:
        raise ValueError("target RPM set differs from pinned Fedora inputs")


def signatures(packages, fingerprint, *opts):
    report = subprocess.check_output(
        ["rpmkeys", *opts, "-Kv", *packages], text=True, env=dict(os.environ, LC_ALL="C"))
    if report.lower().count(f"fingerprint: {fingerprint}: ok") != len(packages):
        raise ValueError("unexpected RPM signer")


def unpack(package, dest, *patterns):
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryFile() as raw:
        subprocess.run(["rpm2cpio", package], stdout=raw, check=True)
        raw.seek(0)
        subprocess.run(["cpio", "--quiet", "-idmu", "--no-absolute-filenames", *patterns],
                       cwd=dest, stdin=raw, check=True)


def setup(work, packages, runtime, db):
    if os.getuid() == 0 or work.exists() or not str(work).isascii():
        raise ValueError("use an unprivileged builder and a fresh ASCII work directory")
    if any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_/." for c in str(work)):
        raise ValueError("use a simple work directory name")
    target = sorted(packages.glob("*.rpm"))
    check_set(target)
    signatures(target, FEDORA)
    base, qemu = sorted(runtime / name for name in PINS["runtime"])
    for rpm in (base, qemu):
        read(rpm, PINS["runtime"][rpm.name])
    signatures([base], AURORA, "--dbpath", db)
    signatures([qemu], FEDORA)
    work.mkdir(mode=0o700)
    root = work / "sys"
    for rpm in target:
        unpack(rpm, root, "./usr/include/*", "./usr/lib64/*", "./usr/lib/gcc/*",
               "./usr/lib/ld-linux*", "./usr/share/pkgconfig/*", "./usr/share/qt*/*")
        if rpm.name.startswith("libgcc-"):
            unpack(rpm, root / "usr", "./lib64/libgcc*")
        if rpm.name.startswith("gstreamer1-1."):
            unpack(rpm, work / "inspector", "./usr/bin/gst-inspect-1.0")
    for lib in ("lib", "lib64"):
        (root / lib).symlink_to(Path("usr") / lib)
    libdir = Path(subprocess.check_output(["rpm", "--eval", "%{_libdir}"], text=True).strip())
    for qt in ("qt5", "qt6"):
        for sub in ("bin", "libexec"):
            path = root / "usr/lib64" / qt / sub
            if path.exists():
                path.rename(work / f"target-{qt}-{sub}")
            path.symlink_to(libdir / qt / sub)
    unpack(base, work / "runtime", "./usr/lib64/*")
    unpack(qemu, work / "native", "./usr/bin/qemu-aarch64-static")
    for name in ("cross-clang", "cross-clang++", "target-pkg-config", "cross-meson",
                 "gst-provides"):
        (work / name).symlink_to(HERE / "cross.sh")
    (work / "target.rpmrc").write_text("optflags: aarch64 %{j715_optflags}\n")
    (work / "arm.ini").write_text(f"""[binaries]
c = '{work}/cross-clang'
cpp = '{work}/cross-clang++'
ar = 'llvm-ar'
strip = 'llvm-strip'
pkg-config = '{work}/target-pkg-config'
[properties]
needs_exe_wrapper = true
sys_root = '{root}'
pkg_config_libdir = ['{root}/usr/lib64/pkgconfig', '{root}/usr/share/pkgconfig']
[host_machine]
system = 'linux'
cpu_family = 'aarch64'
cpu = 'aarch64'
endian = 'little'
""")
    print(f"Checked and extracted {len(target)} Fedora RPMs plus Aurora Base and native QEMU")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("work", "packages", "runtime", "aurora_db"):
        parser.add_argument(arg, type=Path)
    opts = parser.parse_args()
    os.umask(0o077)
    setup(opts.work.resolve(), opts.packages.resolve(), opts.runtime.resolve(),
          opts.aurora_db.resolve())
