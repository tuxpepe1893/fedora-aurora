%global toolchain clang
%global commit 736d15505c88232af8bbc165017e72ad9df75f41
%global debug_package %{nil}
%global __provides_exclude_from ^%{_prefix}/lib/mil-hwx-compiler/.*$
%global __requires_exclude ^(libobjc|libgnustep-base)\.so.*$
Name: mil-hwx-compiler
Version: 0.3.6
Release: 3%{?dist}
Summary: Open MIL to ANE HWX and ANEC compiler
License: MIT AND LGPL-2.1-or-later
URL: https://github.com/joshuaswarren/mil-hwx-compiler
Source0: mil-hwx-compiler-%{commit}.tar.gz
# The full upstream archive contains unrelated binary research inputs. Keep
# the verified URL/hash in sources.json; distribute only the recipe in SRPMs.
NoSource: 0
Source1: libobjc2-a1faad66cee79f29c4ca268b004111edc33a2ae2.tar.gz
Source2: gnustep-make-d0349cc83a23367acdc53df364f73504c281b26c.tar.gz
Source3: gnustep-base-3d7013e144b153abcd6c088dc8d6c64ebd43bc4b.tar.gz
Source4: build-runtime.sh
Source5: install-runtime.sh
Patch0: gnustep-base-block-ivar.patch
ExclusiveArch: aarch64
BuildRequires: clang lld cmake ninja-build make pkgconf-pkg-config
BuildRequires: libffi-devel libxml2-devel libicu-devel openssl-devel zlib-devel robin-map-devel
BuildRequires: gcc-c++ binutils python3 patchelf patch which git
# Libraries are private, not ABI-compatible with the system GNUstep runtime.
Provides: bundled(libobjc2)
Provides: bundled(gnustep-base)

%description
MIT-licensed mil-hwxc from upstream v0.3.6, with a private ARC-capable
GNUstep runtime (MIT / LGPL-2.1-or-later). Compiles open MIL input without
Apple frameworks, firmware, models or a device. Does not install a driver.

%prep
%autosetup -N -n mil-hwx-compiler-%{commit}
tar -xzf %{SOURCE1} -C ..
tar -xzf %{SOURCE2} -C ..
tar -xzf %{SOURCE3} -C ..
patch -d ../libs-base-3d7013e144b153abcd6c088dc8d6c64ebd43bc4b -p1 < %{PATCH0}

%build
JOBS=8 bash %{SOURCE4} ..
make build/mil-hwxc GNUSTEP_PREFIX="$PWD/.gnustep" CXX=clang++

%check
export LD_LIBRARY_PATH="$PWD/.gnustep/lib"
make test-h13 GNUSTEP_PREFIX="$PWD/.gnustep" CXX=clang++
python3 tests/test_h14_fixture_programs.py build/mil-hwxc

%install
bash %{SOURCE5} %{buildroot}%{_prefix} ..

%files
%{_bindir}/mil-hwxc
%{_prefix}/lib/mil-hwx-compiler/
%license %{_datadir}/licenses/mil-hwx-compiler/

%changelog
* Wed Dec 23 2026 DjDeveloperr <hey@djdev.me> - 0.3.6-3
- Disable AArch64 branch protection (-mbranch-protection=none) for mil-hwxc
  and its bundled libobjc2/gnustep-base runtime; Clang's GNUstep 2.0
  .objcv2_load_function constructors and libobjc2's arm64 objc_msgSend
  assembly lack BTI landing pads and SIGILL on ARMv9 Macs with hardware BTI.
- Verify with readelf -n in install-runtime.sh that no installed binary or
  private shared library advertises AArch64 BTI or GCS.

* Mon Dec 21 2026 Ryan Murray <81541646+RyanTheTide@users.noreply.github.com> - 0.3.6-2
- Rebuild with no functional change, so the repository also carries the source
  package for this build.

* Sun Dec 13 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.3.6-1
- Update mil-hwx-compiler to upstream release v0.3.6 (736d15505c).

* Tue Dec 01 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.3.5-1
- Update to upstream v0.3.5 (1f382920).

* Wed Nov 25 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.3.4-1
- Update to upstream v0.3.5 (699f599b).

* Tue Nov 17 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.3.3-1
- Update to upstream v0.3.3 (H17/H18 surface slot numbering fix).

* Sat Oct 31 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.3.1-1
- Package upstream v0.3.1 with pinned private ARC dependencies.
