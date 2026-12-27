# SPDX-License-Identifier: MIT
"""Compare the target plugin registry with each candidate's RPM provides."""

import io
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

from media import GOOD, SRPMS, VA


def inspect(package, work, scratch, flags, count):
    def query(*args):
        return subprocess.check_output(["rpm", "-qp", *args, package], text=True)

    if query("--qf", "%{ARCH} %{OPTFLAGS}") != "aarch64 " + flags:
        raise ValueError(f"architecture or OPTFLAGS mismatch: {package.name}")
    declared = {s for s in query("--provides").splitlines() if s.startswith("gstreamer1(")}
    actual = set()
    objects = 0
    with package.open("rb") as stream:
        data = subprocess.check_output(["rpm2archive", "-n", "-"], stdin=stream)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as archive:
        for member in archive:
            if not member.isfile():
                continue
            blob = archive.extractfile(member).read()
            if not blob.startswith(b"\x7fELF"):
                continue
            if blob[4:6] != b"\x02\x01" or blob[18:20] != b"\xb7\x00":
                raise ValueError(f"foreign ELF: {member.name}")
            objects += 1
            if count:
                plugin = scratch / Path(member.name).name
                with plugin.open("xb") as dest:
                    dest.write(blob)
                rows = subprocess.check_output([work / "gst-provides"],
                                               input=str(plugin) + "\n", text=True)
                actual.update(rows.splitlines())
    if actual != declared or len(actual) != count:
        raise ValueError(f"capability mismatch: {package.name} {actual ^ declared}")
    print(package.name, objects, "AArch64 ELF,", count, "capabilities")
    return objects


def main(directory, flags):
    work = Path(os.environ["J715_WORK"]).resolve()
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        objects = 0
        for suffix, count in [("", 390), ("-extras", 10), ("-gtk", 2), ("-qt", 3), ("-qt6", 5)]:
            rpm = directory / f"{GOOD}{suffix}-{SRPMS[GOOD]}.aarch64.rpm"
            objects += inspect(rpm, work, scratch, flags, count)
        driver = directory / f"{VA}-{SRPMS[VA]}.aarch64.rpm"
        if objects != 74 or inspect(driver, work, scratch, flags, 0) != 1:
            raise ValueError("unexpected ELF count")


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2])
