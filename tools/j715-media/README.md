# J715 media trial (opt in)

Run from this directory on Fedora 45 x86_64. Nothing here is used by the
default recipes. The only packaging change is `libva-trial.patch` in a
separate stage. It selects the public fork and release
`8%{?dist}.aurora.j715.1`. Good stays at 1.28.10-2.fc45.aurora5 including
the Matroska timing fix. FFmpeg is an input check only.

## Inputs

Use a private scratch directory in a disposable rootless container. Prepare
inputs first, then disconnect networking. Run the tools as an unprivileged
builder. Keep scratch paths simple and outside all checkouts. Use a reviewed
checkout including the Fedora parent in `pins.json` (depth two for the
integration commit). Put clean public companion checkouts under `$repos`
in directories named `libva-v4l2_request`, `gstreamer` and `FFmpeg`.
Use the same fork owner as the trial patch, branch `j715/cloud-build-20261227`
for discovery and the manifest commits for detached checkout. Put the three
upstream tar.xz files named in the manifest in `$archives` from the GStreamer
release directories and FFmpeg releases. Use HTTPS. No downloads by the tools.

Set `stage` to a nonexistent directory. `reviewed` is a directory containing
the two already authenticated reference SRPMs. Omit `--srpms` for standalone
reconstruction. The comparison covers every source item by name and bytes,
not the RPM envelope. Use Git, Python 3, patch and rpm2archive.

```sh
export PYTHONDONTWRITEBYTECODE=1
python3 test_media.py
python3 media.py "$repos" "$archives" --stage "$stage" --srpms "$reviewed"
python3 media.py "$repos" "$archives" --verify "$stage"
```

The libva archive is produced by `git archive --format=tar.gz` with
`--prefix=libva-v4l2_request-<commit>/` on the pinned commit. Use stock Git
archive settings. Neither checkout contents nor a moving branch supply the
tar stream. A different digest fails staging.

## Offline cross setup

Use signed Fedora 45 packages. Provide rpm-build, redhat-rpm-config,
gcc, gcc-c++, clang, llvm, lld, binutils-aarch64-linux-gnu, cpio, diffutils,
make, pkgconf-pkg-config, meson, ninja-build, gettext, nasm, orc-compiler,
Qt 5 and 6 development tools and linguist, qt6-qtshadertools, libtsan,
libva-devel, libdrm-devel, kernel-headers and native GStreamer core/Base
development packages. Match the target Qt versions. For native Good tests
also provide the spec's native library dependencies and patched Base video.

Before disconnecting, populate `$packages` from signed Fedora repositories.
Use the exact package names in `fedora45.lock` with
`dnf --forcearch=aarch64 --repo=fedora --repo=updates download --destdir="$packages" $(cat fedora45.lock)`.
Use a matching Fedora archive if versions have rotated. Do not substitute
newer RPMs. The manifest pins the sorted SHA256, two spaces, filename and
newline sequence for the complete set. Use a Fedora-only RPM trust database
in the builder. Put the two additional `runtime` inputs from the manifest
in `$runtime` (signed Fedora static QEMU and Aurora Base from
`testing-f45-20261227.2`). Supply `$public_db` as an isolated RPM database
with the independently verified Aurora public certificate. The tool checks
signer fingerprints and content before extracting. Never install target RPMs.

```sh
export J715_WORK="$scratch/cross"
python3 sysroot.py "$J715_WORK" "$packages" "$runtime" "$public_db"
./cross.sh video "$stage" "$repos" "$archives"
./cross.sh good "$stage" "$repos" "$archives"
./cross.sh libva "$stage" "$repos" "$archives"
./cross.sh audit "$candidates"
```

Use a fresh work directory. The video step only builds the Base video
dependency. Cross builds use the staged specs with separate RPM directories,
Clang, LLD and target-only pkg-config. The architecture rpmrc entry expands
the same hardening flags used for compilation. Dependency resolution is
external to the native RPM database. The libva check compares test names and
runs the complete native suite. For audit, put the six trusted unsigned
production candidates from the package RPMS directories in `$candidates`.
Exclude debug outputs. The audit loads plugins under user-mode QEMU, so run
only in isolation without hardware. It checks ARM ELF and compares all
capabilities with RPM provides. The PipeWire JACK loader directory matters.
This does not exercise device-specific factories or establish hardware support.

## Separate FLV regression

`flvmux-test-only.patch` is the second test hunk adapted from
[GStreamer a8814ca](https://github.com/GStreamer/gstreamer/commit/a8814ca6377067dd0e6ee92a64038b8898a0506e)
under LGPL-2.0-or-later. Keep upstream notices. It retains the 40 ms delay
and all assertions. Timestamped buffers require one clock crank. The original
test waits for a clock event before supplying the data that schedules it.

Use only a disposable native Good test copy prepared with the spec's patches
and Meson options. Include multifile, FLV, audioconvert and audiotestsrc.
Set `src` to that source root and `B` to its configured native build directory.
Run the focused case before patching to reproduce the 20 second timeout.
Then run the following without changing timeout settings.

```sh
file="$src/tests/check/elements/flvmux.c"
python3 media.py "$repos" "$archives" --flv "$file" "$file.fixed"
mv "$file.fixed" "$file"
ninja -C "$B"
GST_CHECKS=test_video_caps_late meson test -C "$B" --no-rebuild --num-processes 1 --repeat 20 --print-errorlogs elements_flvmux
meson test -C "$B" --no-rebuild --print-errorlogs elements_flvmux
meson test -C "$B" --no-rebuild --num-processes 3 --print-errorlogs
```

Keep the corrected copy outside all packaging trees. The test patch never
enters either SRPM. Other inputs retain their respective project licenses.
