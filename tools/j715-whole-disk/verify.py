from pathlib import Path
import rpm, sys, subprocess, re, hashlib
def check(cmd):
    return subprocess.check_output(cmd).decode()
root = Path(sys.argv[1])
dest = Path(sys.argv[2])
dest.mkdir()
v = "0.1.0"
rel = "2.fc45.j715.1"
key = lambda r: ("0", v, r)
assert rpm.labelCompare(key("2.fc45"), key(rel)) < 0
assert rpm.labelCompare(key(rel), key("3.fc45")) < 0
print("PASS Fedora RPM EVR ordering")
src = {p.name:p.read_bytes() for d in ("SPECS","SOURCES") for p in (root/d).iterdir()}
assert len(src)==10
lib = "usr/lib/aurora-whole-disk/"
dr = "usr/lib/dracut/modules.d/90aurora-whole-disk/"
files = {"usr/bin/aurora-whole-disk":b'#!/usr/bin/sh\nexec /usr/bin/python3 -I /usr/lib/aurora-whole-disk/aurora_whole_disk.py "$@"\n'}
for name,data in src.items():
    if name.endswith(".spec"): continue
    if name.endswith(".service"): path="usr/lib/systemd/system/"+name
    elif name.startswith("dracut-") or name.endswith("initramfs.sh"):
        path=dr+name.removeprefix("dracut-")
        data=data.replace(b"@PREFIX@",b"/usr").replace(b"@LIBDIR@",b"/usr/lib/aurora-whole-disk").replace(b"@PYTHON@",b"/usr/bin/python3")
    else: path=lib+name.removesuffix(".sh") if name=="initramfs-runner.sh" else lib+name
    if name.endswith(".sh") and not name.startswith("j715"):
        data=data.replace(b"#!/bin/bash\n",b"#!/usr/bin/bash\n",1)
    files[path]=data
for kind,pattern,expected in [("src","SRPMS/*.rpm",src),("noarch","RPMS/noarch/*.rpm",files)]:
    pkg, = root.glob(pattern)
    assert pkg.name==f"aurora-whole-disk-{v}-{rel}.{kind}.rpm"
    meta=check(["rpm","-qp","--xml",pkg])
    assert str(root.resolve().parent)+"/" not in meta
    assert check(["rpm","-qp","--qf","%{ARCH} %{BUILDHOST} %{BUILDTIME} %{RSAHEADER:pgpsig} %{SOURCEPACKAGE}",pkg])=="noarch j715.invalid 1798372563 (none) "+("1" if kind=="src" else "(none)")
    subprocess.run(["rpmkeys","--checksig","--nosignature",pkg],check=True,stdout=subprocess.PIPE)
    data=subprocess.check_output(["rpm2cpio",pkg])
    folder=dest/kind
    folder.mkdir()
    names=subprocess.check_output(["cpio","-it","--quiet"],input=data).decode().splitlines()
    allowed=set(expected)
    if kind=="noarch": allowed.update([lib.rstrip("/"),dr.rstrip("/")])
    assert len(names)==len(allowed) and {n.removeprefix("./") for n in names}==allowed
    subprocess.run(["cpio","-idm","--quiet","--no-absolute-filenames"],input=data,cwd=folder,check=True)
    for name,content in expected.items():
        f=folder/name
        assert f.is_file() and not f.is_symlink() and f.read_bytes()==content,name
        assert not content.startswith(b"\x7fELF")
        assert not re.search(rb"/(work|workspace|home|Users)/|-----BEGIN .*PRIVATE KEY-----",content)
        if name.endswith(".py"): compile(content,name,"exec")
        elif kind=="noarch" and content.startswith(b"#!"):
            subprocess.run(["bash","-n",f],check=True)
    print("PASS",kind,len(expected),"regular files, exact payload, no ELF, unsigned, digests, architecture and metadata")
    print(hashlib.sha256(pkg.read_bytes()).hexdigest(),pkg.name)
