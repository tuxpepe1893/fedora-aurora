# FEX from Aurora's fork, under Fedora's fex-emu package names so it replaces
# Fedora's build. The name `fex` stays Fedora's (an unrelated field-extraction
# tool). Derived from Fedora's
# fex-emu.spec (f44, FEX 2604); the sysroot, its macros and the toolchain files
# are Fedora's. The fork's submodules are pinned as extra sources in
# sources.json at the gitlinks of %%{commit}.
%global commit 5e6559c6aaba71e11df2e2c3761b1c4adea4eb09
%global shortcommit %(c=%{commit}; echo ${c:0:7})
%global fex_describe FEX-%{version}-aurora-g%{shortcommit}
%global steamtool %{_datadir}/steam/compatibilitytools.d/fex-aurora

# FEX upstream only supports building with clang
%global toolchain clang

%global has_sysroot 1
%bcond thunks 1
# The x86 tests need an x86 cross toolchain and are not run here.
%bcond check 0

Name:       fex-emu
Version:    2610
Release: 32%{?dist}.aurora
Summary:    Fast usermode x86 and x86-64 emulator for ARM64

# FEX itself is MIT, see below for the bundled libraries
%global fex_license MIT AND Apache-2.0 AND BSL-1.0 AND BSD-3-Clause AND GPL-2.0-only
License:    %{fex_license}
URL:        https://github.com/aurora-silicon/fex
Source0:    fex-emu-%{commit}.tar.gz
Source1:    README.aurora
# The sysroot is Fedora's (build-fex-sysroot.sh downloads Fedora's x86_64 RPMs
# and repacks them). Its version and license expression are Fedora's
# fex-sysroot-macros.inc, inlined so that dnf builddep can parse this spec.
%global sysroot_version fc44-20260410
%global sysroot_license ( ((GPL-2.0-only WITH Linux-syscall-note) OR BSD-2-Clause) AND ((GPL-2.0-only WITH Linux-syscall-note) OR BSD-3-Clause) AND ((GPL-2.0-only WITH Linux-syscall-note) OR CDDL-1.0) AND ((GPL-2.0-only WITH Linux-syscall-note) OR Linux-OpenIB) AND ((GPL-2.0-only WITH Linux-syscall-note) OR MIT) AND ((GPL-2.0-or-later WITH Linux-syscall-note) OR BSD-3-Clause) AND ((GPL-2.0-or-later WITH Linux-syscall-note) OR MIT) AND BSD-3-Clause AND (GPL-1.0-or-later WITH Linux-syscall-note) AND GPL-2.0-only AND (GPL-2.0-only WITH Linux-syscall-note) AND (GPL-2.0-or-later WITH Linux-syscall-note) AND (LGPL-2.0-or-later WITH Linux-syscall-note) AND (LGPL-2.1-only WITH Linux-syscall-note) AND (LGPL-2.1-or-later WITH Linux-syscall-note) AND MIT ) AND( GPL-3.0-or-later AND LGPL-3.0-or-later AND (GPL-3.0-or-later WITH GCC-exception-3.1) AND (GPL-3.0-or-later WITH Texinfo-exception) AND (LGPL-2.1-or-later WITH GCC-exception-2.0) AND (GPL-2.0-or-later WITH GCC-exception-2.0) AND (GPL-2.0-or-later WITH GNU-compiler-exception) AND BSL-1.0 AND GFDL-1.3-or-later AND Linux-man-pages-copyleft-2-para AND SunPro AND BSD-1-Clause AND BSD-2-Clause AND BSD-2-Clause-Views AND BSD-3-Clause AND BSD-4-Clause AND BSD-Source-Code AND Zlib AND MIT AND Apache-2.0 AND (Apache-2.0 WITH LLVM-Exception) AND ZPL-2.1 AND ISC AND LicenseRef-Fedora-Public-Domain AND HP-1986 AND curl AND Martin-Birgmeier AND HPND-Markus-Kuhn AND dtoa AND SMLNJ AND AMD-newlib AND OAR AND HPND-merchantability-variant AND HPND-Intel ) AND( LGPL-2.1-or-later AND SunPro AND LGPL-2.1-or-later WITH GCC-exception-2.0 AND BSD-3-Clause AND GPL-2.0-or-later AND LGPL-2.1-or-later WITH GNU-compiler-exception AND GPL-2.0-only AND ISC AND LicenseRef-Fedora-Public-Domain AND HPND AND CMU-Mach AND LGPL-2.0-or-later AND Unicode-3.0 AND GFDL-1.1-or-later AND GPL-1.0-or-later AND FSFUL AND MIT AND Inner-Net-2.0 AND X11 AND GPL-2.0-or-later WITH GCC-exception-2.0 AND GFDL-1.3-only AND GFDL-1.1-only AND GPL-3.0-or-later AND GPL-3.0-or-later WITH Autoconf-exception-generic-3.0 AND GPL-3.0-or-later WITH Texinfo-exception )
Source3:    fex-sysroot-%{sysroot_version}.tar.gz
Source4:    toolchain_x86_32.cmake
Source5:    toolchain_x86_64.cmake
Source6:    build-fex-sysroot.sh
# binfmt-dispatcher (Fedora Asahi Remix) registers its x86 handlers after
# FEX's, so they would take x86 programs from FEX's. fex-emu turns them off
# with same-named files in /etc/binfmt.d (Source15). If an owner turns them
# back on, they run FEX in a 4 KiB page tree with the program's own
# arguments, not FEXInterpreter in muvm.
Source7:    fex-userpages
Source8:    50-aurora-fex.toml
# The stock guest root filesystem (fex-emu-rootfs-fedora) mounted below the
# Aurora x86 Mesa layer of mesa-aurora-fex-guest, the Steam FEX graphics
# provider; without a lower layer that provider never mounted.
Source9:    usr-share-guestos-fex\x2dmesa.mount
Source10:   50-aurora-fex-rootfs.conf
Source11:   aurora-fex-provider-up
Source12:   compatibilitytool.vdf
# The global config: FEX uses fex-emu-rootfs-fedora's image unless a user's
# own Config.json names another RootFS.
Source13:   Config.json
# Points FEX's global RootFS at the Aurora Mesa provider while it is mounted.
Source14:   aurora-fex-rootfs
Source15:   binfmt-dispatcher-x86-off.conf
SourceLicense: %{fex_license} %{sysroot_license}

# Bundled dependencies are git submodules upstream; each is pinned in
# sources.json (extra_sources) at the fork's gitlink.
Source101:  cpp-optparse-9f94388a339fcbb0bc95c17768eb786c85988f6e.tar.gz
Source102:  drm-headers-3e49836995c1dcb3df709440ad2f270b569c6a5f.tar.gz
Source103:  jemalloc-8436195ad5e1bc347d9b39743af3d29abee59f06.tar.gz
Source104:  range-v3-ca1388fb9da8e69314dda222dc7b139ca84e092f.tar.gz
Source105:  rpmalloc-ed227446afce6ff505b312bae1e10a3daaeeea39.tar.gz
Source106:  Vulkan-Headers-ee2ec5fd83dafce291024683b50dc89219333076.tar.gz
Source107:  vixl-6561d40650885ad24fbd0aa0cdb20ccb4808d444.tar.gz
Source108:  unordered_dense-3234af2c03549bc85656bfd3a86993bf1cd8aef1.tar.gz
# The Steam compatibility tool build bundles fmt and xxHash.
Source109:  fmt-c07e2aa4b130b4fd359a1c6455a5201b17af01fa.tar.gz
Source110:  xxHash-e626a72bc2321cd320e953a0ccf1584cad60f363.tar.gz
# Names fex-emu-rootfs-fedora when the RootFS is missing.
Patch0:     0001-FEXInterpreter-name-the-distribution-RootFS-package.patch
# erofsfuse can't serve /dev/fuse from a 4 KiB page tree; FEXServer starts it
# with native pages.
Patch1:     0002-FEXServer-run-the-RootFS-image-FUSE-helper-with-native-pages.patch
# /run/fex-emu/Config.json overrides the global config: aurora-fex-rootfs
# names the Aurora Mesa provider there while it is mounted.
Patch2:     0003-Config-read-a-runtime-system-config-over-the-global-one.patch
Provides:   bundled(cpp-optparse) = 0
Provides:   bundled(kernel) = 6.17
Provides:   bundled(jemalloc) = 5.3.0
Provides:   bundled(range-v3) = 0.12.0
Provides:   bundled(rpmalloc) = 1.3.0
Provides:   bundled(vulkan-headers) = 1.4.337
Provides:   bundled(vixl) = 0
Provides:   bundled(unordered_dense) = 0

ExclusiveArch:  aarch64

BuildRequires:  cmake
BuildRequires:  clang
BuildRequires:  git-core
BuildRequires:  lld
BuildRequires:  llvm
BuildRequires:  ninja-build
BuildRequires:  python3
BuildRequires:  python3-setuptools
BuildRequires:  sed
BuildRequires:  systemd-rpm-macros
BuildRequires:  systemd
BuildRequires:  catch-devel
BuildRequires:  fmt-devel
BuildRequires:  libepoxy-devel
BuildRequires:  SDL2-devel
BuildRequires:  xxhash-devel
%if %{with thunks}
BuildRequires:  alsa-lib-devel
BuildRequires:  clang-devel
BuildRequires:  libdrm-devel
BuildRequires:  libglvnd-devel
BuildRequires:  libX11-devel
BuildRequires:  libXrandr-devel
BuildRequires:  llvm-devel
BuildRequires:  openssl-devel
BuildRequires:  wayland-devel
BuildRequires:  zlib-devel
%endif
BuildRequires:  cmake(Qt6Qml)
BuildRequires:  cmake(Qt6Quick)
BuildRequires:  cmake(Qt6Widgets)

Requires:       systemd-udev
Requires:       %{name}-filesystem = %{version}-%{release}
%if %{with thunks}
Recommends:     %{name}-thunks = %{version}-%{release}
%endif
# 4 KiB page process trees on Aurora's 16 KiB kernels.
Requires:       aurora-userpages
# The default RootFS. A weak dependency: dnf installs it by default, and users
# with another RootFS can remove its 1.9 GB.
Recommends:     fex-emu-rootfs-fedora
# Aurora's x86 Mesa, which the global RootFS uses while it is mounted, on
# systems with Aurora's host Mesa (the guest driver must match it). Rich, so
# systems with Fedora's own Mesa pull nothing, and dnf5's weak dependency
# autodetection (which skips rich ones) doesn't exclude the guest for good
# after a transaction that couldn't install it.
Recommends:     (mesa-aurora-fex-guest if mesa-aurora-dri-drivers)
# aurora-fex-rootfs mounts and checks the provider's bind.
Requires:       util-linux-core
# FEXServer mounts .erofs RootFS images with erofsfuse; fusermount3 lets it do
# that as an ordinary user and unmount them again.
Requires:       erofs-fuse
Requires:       fuse3
Recommends:     erofs-utils
Recommends:     squashfs-tools
Recommends:     squashfuse

Obsoletes:      fex-emu-gdb < 2409-4
Provides:       fex-emu-gdb = %{version}-%{release}

# Do not check guest thunks for requires, since these are x86-64 binaries that link against libs in the FEX RootFS.
%global __requires_exclude_from ^(%{_datadir}/fex-emu/GuestThunks.*|%{_datadir}/fex-emu/GuestCompat/.*|%{steamtool}/usr/share/fex-emu/GuestCompat/.*|%{steamtool}/usr/share/fex-emu/GuestThunks.*)$
# Do not check guest and host thunks for provides, since these are not general system libraries on the host.
%global __provides_exclude_from ^(%{_datadir}/fex-emu/GuestThunks.*|%{_datadir}/fex-emu/GuestCompat/.*|%{steamtool}/usr/share/fex-emu/GuestCompat/.*|%{_libdir}/fex-emu/HostThunks.*|%{steamtool}/usr/share/fex-emu/GuestThunks.*|%{steamtool}/usr/lib/aarch64-linux-gnu/fex-emu/HostThunks.*)$

%description
FEX runs x86 and x86-64 Linux programs on an AArch64 host. This build comes
from Aurora's fork. It uses the hardware TSO memory model when the kernel
offers it, and runs in the 4 KiB page process trees that Aurora kernels
provide (see README.aurora).

%package        filesystem
Summary:        FEX rootfs and overlay filesystem
BuildArch:      noarch

%description    filesystem
%{summary}.

%package        devel
Summary:        Development headers and libraries for %{name}
Requires:       %{name}%{?_isa} = %{version}-%{release}

%description    devel
This package provides development headers and libraries for %{name}.

%package        utils
Summary:        Utility tools for %{name}
Requires:       %{name}%{?_isa} = %{version}-%{release}

%description    utils
This package provides utility tools for %{name} for advanced users.

%if %{with thunks}
%package        thunks
Summary:        Thunk libraries for %{name}
Requires:       %{name}%{?_isa} = %{version}-%{release}

%description    thunks
This package provides host library thunks for %{name}.
%endif

%package        steam
Summary:        FEX as a Steam compatibility tool (Aurora build)
# The tool is a self-contained depot; Steam starts it in its own runtime.
AutoReqProv:    no

%description    steam
FEX from Aurora's fork, built as a Steam compatibility tool (the fork's
FEXCompatTool and FEXServerManager), in %{steamtool}. Steam's native
ARM64 client lists it as "FEX (Aurora)" and can run x86 Linux titles with
it instead of Valve's FEX tool.

%prep
%autosetup -N -n fex-%{commit}
cp -p %SOURCE1 .
unpack() { mkdir -p "$2"; tar -xzf "$1" --strip-components=1 -C "$2"; }
unpack %{SOURCE101} Source/Common/cpp-optparse
unpack %{SOURCE102} External/drm-headers
unpack %{SOURCE103} External/jemalloc_glibc
unpack %{SOURCE104} External/range-v3
unpack %{SOURCE105} External/rpmalloc
unpack %{SOURCE106} External/Vulkan-Headers
unpack %{SOURCE107} External/vixl
unpack %{SOURCE108} External/unordered_dense
unpack %{SOURCE109} External/fmt
unpack %{SOURCE110} External/xxhash
%autopatch -p1

# Ensure library soversion is set
sed -i FEXCore/Source/CMakeLists.txt \
  -e '/PROPERTIES OUTPUT_NAME/aset_target_properties(${Name} PROPERTIES VERSION %{version})'

tar xzf %SOURCE3
cp -p %SOURCE4 %SOURCE5 .
CPPINC="/$(cd sysroot; ls -d usr/include/c++/*)"
sed -i "s,%%CPPINC%%,$CPPINC,g" toolchain_*.cmake

%build
# FEX tunes for the build machine by default (-mcpu from its /proc/cpuinfo),
# which crashes with SIGILL on Apple CPUs when CI builds on Neoverse.
%cmake -G Ninja \
    -DCMAKE_BUILD_TYPE=release \
    -DUSE_LINKER=lld \
    -DENABLE_OFFLINE_TELEMETRY=OFF \
    -DENABLE_CCACHE=OFF \
    -DTUNE_CPU=none \
    -DOVERRIDE_VERSION=%{fex_describe} \
    -DOVERRIDE_HASH=%{commit} \
    -DROOTFS_PACKAGE=fex-emu-rootfs-fedora \
%if %{with thunks}
    -DBUILD_THUNKS=ON \
    -DENABLE_CLANG_THUNKS=ON \
%endif
    -DBUILD_TESTING=OFF \
    -DBUILD_FEX_LINUX_TESTS=OFF \
    -DX86_DEV_ROOTFS=$PWD/sysroot \
    -DX86_32_TOOLCHAIN_FILE=$PWD/toolchain_x86_32.cmake \
    -DX86_64_TOOLCHAIN_FILE=$PWD/toolchain_x86_64.cmake \
    %{nil}
%cmake_build
# The Steam compatibility tool, as a separate portable build.
cmake -S . -B steam-build -G Ninja \
    -DCMAKE_C_COMPILER=clang -DCMAKE_CXX_COMPILER=clang++ \
    -DCMAKE_C_FLAGS="%{build_cflags}" -DCMAKE_CXX_FLAGS="%{build_cxxflags}" \
    -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/usr -DUSE_LINKER=lld \
    -DBUILD_STEAM_SUPPORT=ON -DBUILD_THUNKS=OFF -DBUILD_TESTING=OFF -DBUILD_FEXCONFIG=OFF \
    -DENABLE_OFFLINE_TELEMETRY=OFF -DENABLE_CCACHE=OFF -DTUNE_CPU=none \
    -DOVERRIDE_VERSION=%{fex_describe} -DOVERRIDE_HASH=%{commit}
cmake --build steam-build %{?_smp_mflags}

%install
%cmake_install
# These are used to store RootFS and overlays for FEX that will be provided
# by other packages
install -Ddpm0755 %{buildroot}%{_datadir}/fex-emu/RootFS/
install -Ddpm0755 %{buildroot}%{_datadir}/fex-emu/overlays/
%if !%{with thunks}
rm %{buildroot}%{_datadir}/fex-emu/ThunksDB.json
%endif
install -Dm755 %{SOURCE7} %{buildroot}%{_libexecdir}/fex-emu/fex-userpages
install -Dm644 %{SOURCE8} %{buildroot}%{_prefix}/lib/binfmt-dispatcher.d/50-aurora-fex.toml
# Under the names of binfmt-dispatcher's files, so that systemd-binfmt reads
# these instead.
for f in zz-binfmt-dispatcher-x86.conf zz-binfmt-dispatcher-x86_64.conf; do
  install -Dm644 %{SOURCE15} %{buildroot}%{_sysconfdir}/binfmt.d/$f
done
install -Dm644 '%{SOURCE9}' '%{buildroot}%{_unitdir}/usr-share-guestos-fex\x2dmesa.mount'
install -Dm644 %{SOURCE10} %{buildroot}%{_unitdir}/aurora-fex-mesa.service.d/50-aurora-fex-rootfs.conf
install -d %{buildroot}%{_datadir}/guestos/fex-mesa
install -Dm755 %{SOURCE11} %{buildroot}%{_libexecdir}/fex-emu/aurora-fex-provider-up
install -Dm755 %{SOURCE14} %{buildroot}%{_libexecdir}/fex-emu/aurora-fex-rootfs
DESTDIR=%{buildroot}%{steamtool} cmake --install steam-build
%if %{with thunks}
# SteamLinuxRuntime_4 bind-mounts the tool directory with FEX_PORTABLE=1, so
# symlinks outside it break inside the container; copy the host and guest
# thunks directly to ConfigTemplate.json's ThunkHostLibs and ThunkGuestLibs paths.
install -d %{buildroot}%{steamtool}/usr/lib/aarch64-linux-gnu/fex-emu
install -d %{buildroot}%{steamtool}/usr/share/fex-emu
cp -a %{buildroot}%{_libdir}/fex-emu/HostThunks %{buildroot}%{_libdir}/fex-emu/HostThunks_32 \
  %{buildroot}%{steamtool}/usr/lib/aarch64-linux-gnu/fex-emu/
cp -a %{buildroot}%{_datadir}/fex-emu/GuestThunks %{buildroot}%{_datadir}/fex-emu/GuestThunks_32 \
  %{buildroot}%{steamtool}/usr/share/fex-emu/
%endif
install -Dm644 %{SOURCE12} %{buildroot}%{steamtool}/compatibilitytool.vdf
install -Dm644 %{SOURCE13} %{buildroot}%{_datadir}/fex-emu/Config.json
# toolmanifest.vdf starts /fex-compat-tool in the tool's root.
ln -s FEXCompatTool %{buildroot}%{steamtool}/fex-compat-tool

%check
for f in FEXCompatTool usr/bin/FEX usr/bin/FEXServerManager toolmanifest.vdf emulator.json VERSIONS.txt; do
  test -e %{buildroot}%{steamtool}/$f
done
grep -q '%{fex_describe}' %{buildroot}%{steamtool}/VERSIONS.txt
%if %{with thunks}
test -f %{buildroot}%{steamtool}/usr/share/fex-emu/ThunksDB.json
test -f %{buildroot}%{steamtool}/usr/lib/aarch64-linux-gnu/fex-emu/HostThunks/libvulkan-host.so
test -f %{buildroot}%{steamtool}/usr/share/fex-emu/GuestThunks/libvulkan-guest.so
test -d %{buildroot}%{steamtool}/usr/lib/aarch64-linux-gnu/fex-emu/HostThunks_32
test -d %{buildroot}%{steamtool}/usr/share/fex-emu/GuestThunks_32
python3 - %{buildroot}%{steamtool} <<'PY'
import json, pathlib, sys
root = pathlib.Path(sys.argv[1])
cfg = json.loads((root / 'ConfigTemplate.json').read_text())['Config']
host = pathlib.Path(cfg['ThunkHostLibs'].replace('@FEX_COMPAT_TOOL@', str(root)))
guest = pathlib.Path(cfg['ThunkGuestLibs'].replace('@FEX_COMPAT_TOOL@', str(root)))
assert host == root / 'usr/lib/aarch64-linux-gnu/fex-emu/HostThunks', host
assert guest == root / 'usr/share/fex-emu/GuestThunks', guest
for p in (host / 'libvulkan-host.so', guest / 'libvulkan-guest.so'):
    assert p.is_file() and not p.is_symlink(), p
PY
%endif
# FEX's x86 Xwayland keyboard shims, for the system FEX and the Steam tool.
for d in %{buildroot}%{_datadir}/fex-emu %{buildroot}%{steamtool}/usr/share/fex-emu; do
  for a in x86_64 i386; do test -f $d/GuestCompat/$a/libfex_xkb_compat.so; done
done
# The installed tools report the fork's identity.
LD_LIBRARY_PATH=%{buildroot}%{_libdir} %{buildroot}%{_bindir}/FEXGetConfig --version | tee version.txt
grep -qx '%{fex_describe}' version.txt
# FEX's own x86 handlers: FEX itself, which is handed the program open (O),
# keeps its argv[0] (P), stays fixed (F), and runs without C (caller credentials).
for arch in x86 x86_64; do
  grep -Eqx ":FEX-$arch:M:0:[^:]+:[^:]+:%{_bindir}/FEX:POF" %{buildroot}%{_binfmtdir}/FEX-$arch.conf
  # binfmt-dispatcher's handler of the same name registers nothing.
  test -z "$(grep -Ev '^(#.*)?$' %{buildroot}%{_sysconfdir}/binfmt.d/zz-binfmt-dispatcher-$arch.conf)"
done
# The missing-RootFS error names the package.
grep -qaF fex-emu-rootfs-fedora %{buildroot}%{_bindir}/FEX
# FEX reads the runtime config aurora-fex-rootfs writes.
grep -qaF /run/fex-emu/Config.json %{buildroot}%{_bindir}/FEX

%postun
if [ $1 -eq 0 ]; then
/bin/systemctl try-restart systemd-binfmt.service
# Nothing reads the runtime config or the provider's bind without FEX.
rm -f /run/fex-emu/Config.json
umount /run/fex-emu/rootfs 2>/dev/null || :
fi

%posttrans
%{_libexecdir}/fex-emu/aurora-fex-provider-up
%triggerin -- fex-emu-rootfs-fedora
%{_libexecdir}/fex-emu/aurora-fex-provider-up
%triggerin -- mesa-aurora-fex-guest
[ $2 -gt 1 ] || %{_libexecdir}/fex-emu/aurora-fex-provider-up
# The guest is gone: its service's stop already moved FEX back to the stock
# image unless the provider stayed mounted in use. Check again without it.
%triggerpostun -- mesa-aurora-fex-guest
[ $2 -gt 0 ] || %{_libexecdir}/fex-emu/aurora-fex-rootfs || :

%files
%license LICENSE
%doc Readme.md README.aurora docs
%{_bindir}/FEX
%{_bindir}/FEXBash
%{_bindir}/FEXGetConfig
%{_bindir}/FEXOfflineCompiler
%{_bindir}/FEXpidof
%{_bindir}/FEXServer
%{_libdir}/libFEXCore.so.%{version}
%{_binfmtdir}/FEX-x86.conf
%{_binfmtdir}/FEX-x86_64.conf
%{_datadir}/fex-emu/AppConfig/
# x86 guest libraries that FEX loads into Xwayland clients (fex#134).
%{_datadir}/fex-emu/GuestCompat/
%config(noreplace) %{_datadir}/fex-emu/Config.json
%{_mandir}/man1/FEX.1*
%{_libexecdir}/fex-emu/
%dir %{_prefix}/lib/binfmt-dispatcher.d
%{_unitdir}/usr-share-guestos-fex*.mount
%{_unitdir}/aurora-fex-mesa.service.d/50-aurora-fex-rootfs.conf
%dir %{_datadir}/guestos
# The stock guest image is mounted read-only here, with its own root mode
# (0555). RPM re-applies a %dir's mode on upgrade, which fails on that mount
# and aborts the fex-emu upgrade. Own the mount point without installing it:
# the mount unit creates it.
%ghost %dir %{_datadir}/guestos/fex-mesa
%{_prefix}/lib/binfmt-dispatcher.d/50-aurora-fex.toml
%config(noreplace) %{_sysconfdir}/binfmt.d/zz-binfmt-dispatcher-x86.conf
%config(noreplace) %{_sysconfdir}/binfmt.d/zz-binfmt-dispatcher-x86_64.conf

%files steam
%{steamtool}/

%files filesystem
%dir %{_datadir}/fex-emu/
%dir %{_datadir}/fex-emu/RootFS
%dir %{_datadir}/fex-emu/overlays

%files devel
%{_includedir}/FEXCore/
%{_libdir}/libFEXCore.so

%files utils
%{_bindir}/FEXConfig
%{_bindir}/FEXRootFSFetcher

%if %{with thunks}
%files thunks
%{_libdir}/fex-emu/HostThunks/
%{_libdir}/fex-emu/HostThunks_32/
%{_datadir}/fex-emu/ThunksDB.json
%{_datadir}/fex-emu/GuestThunks/
%{_datadir}/fex-emu/GuestThunks_32/
%endif

%changelog
* Tue Dec 29 2026 Ryan Murray <ryan@aurorasilicon.org> - 2610-32.aurora
- Bump aurora-silicon/fex to 5e6559c6aaba (aligns Update 2 across all five distros; includes #564-#570).

* Mon Dec 28 2026 DjDeveloperr <hey@djdev.me> - 2610-31
- Bump aurora-silicon/fex to c6ff9e8937ea (#333 code-cache validation + R4/R5 JIT/WinRT/DiskCache/AFP fixes).

* Sat Dec 26 2026 DjDeveloperr <hey@djdev.me> - 2610-30.aurora
- Bump aurora-silicon/fex to c6ff9e8937ea (+138 commits incl. #347, #362,
  #406, #409, #410, #411, #413, #417, #420, #422, #425, #467).

* Fri Dec 25 2026 DjDeveloperr <hey@djdev.me> - 2610-29.aurora
- Bump aurora-silicon/fex to 125e8f237115 (+80 commits incl. #366, #371, #372,
  #374, #375, #376, #377, #379, #381, #383, #386, #390, #391, #392, #393, #394, #395, #396, #397, #398, #400, #401, #402, #403, #404, #405, #407).

* Fri Dec 25 2026 DjDeveloperr <hey@djdev.me> - 2610-28.aurora
- Bump aurora-silicon/fex to 490e05937947: incremental CodeBuffer turnover (#359),
  inline ARM64 ClearICache (#380), rare x86 fixes (#361), ARM64EC fast exception
  guard and direct dispatch (#382, #384), AVX high-loop promotion (#385), Windows
  SMC host page size fix (#387), and inline SIMD leaf calls (#388).

* Fri Dec 25 2026 DjDeveloperr <hey@djdev.me> - 2610-27.aurora
- Bump aurora-silicon/fex to 22fc93e530a5: fast lock-free LookupCache invalidation
  (#368), ARM64EC wait-free LSE WritePriorityMutex / DispatcherLoopTop L1 probe /
  direct entry-thunk dispatch (#370), and fork/copy-block/native-exit/split-atomic
  fixes (#350-#354, #358).

* Thu Dec 24 2026 DjDeveloperr <hey@djdev.me> - 2610-26.aurora
- Update to FEX 7f2380347e: isolate FEX WinAPI last-error state from guest
  TEB->LastErrorValue (#365), plus unaligned atomic fault, DiskCache, L1 cache,
  x87, FPCR and stale code address fixes.

* Thu Dec 24 2026 Aurora Silicon <hey@djdev.me> - 2610-25.aurora
- Update to FEX aa9bc3c500: x86 programs built on Chromium (Electron,
  Chrome) no longer crash when a page starts web workers.

* Wed Dec 23 2026 DjDeveloperr <hey@djdev.me> - 2610-24.aurora
- Update to FEX 3ad7fcdbd2 (includes #301 upper-half clear / Wine DLL fix,
  #296 register allocation, #295/#306/#307, plus self-selected 4 KiB pages).

* Thu Dec 24 2026 Ryan Murray <ryan@aurorasilicon.org> - 2610-23.aurora
- Return to FEX c6eaff90bd: the updates in 2610-21 and 2610-22 abort x86-64
  programs such as Blender and Spotify while translating their code.

* Wed Dec 23 2026 DjDeveloperr <hey@djdev.me> - 2610-22.aurora
- Update to FEX cf17d0d9a7: FEX starts in 4 KiB pages by itself on 16K kernels,
  programs that clone processes or end threads after a fork no longer crash or
  hang, and programs with a current libuv (Node.js 20) no longer abort.
- README.aurora: FEX no longer needs `userpages 4k` in front of it.

* Tue Dec 22 2026 Isaac Duarte <isaac.duarte@live.com> - 2610-21.aurora
- Update to FEX 9406b79bad (2-way L1 + NoFP L3 lookup, scalar FP/x87 and
  instruction-decoding speedups, fork/fault/signal fixes, and x86-64 retpoline
  lowering).
- Refresh Patch0 (0001-FEXInterpreter-name-the-distribution-RootFS-package.patch)
  context for CMakeLists.txt Catch2 discovery changes.

* Tue Dec 22 2026 Ryan Murray <ryan@aurorasilicon.org> - 2610-20.aurora
- Update to FEX c6eaff90bd (DiskCache, JIT/IR, Linux emulation and FEXServer fixes,
  host page alignment for 16K pages).
- Package FEX's new x86 Xwayland keyboard shims (GuestCompat); RPM does not
  scan them for dependencies, like the guest thunks.

* Sun Dec 20 2026 DjDeveloperr <hey@djdev.me> - 2610-19.aurora
- Update to FEX 735512b558 for code buffer turnover, JIT and IR improvements.

* Sun Dec 20 2026 DjDeveloperr <hey@djdev.me> - 2610-18.aurora
- Refresh fex-emu pin to aurora-silicon/fex 8b49597931
  (PRs #107, #108, #109, #114, #115 and #120).

* Sat Dec 19 2026 DjDeveloperr <hey@djdev.me> - 2610-17.aurora
- fex-emu-steam: copy HostThunks{,_32} and GuestThunks{,_32} directly into the
  Steam compatibility tool root at ConfigTemplate.json's ThunkHostLibs and
  ThunkGuestLibs paths so FEX Vulkan thunks are available inside
  SteamLinuxRuntime_4's bind-mounted tool directory.

* Sat Dec 19 2026 DjDeveloperr <hey@djdev.me> - 2610-16
- Refresh fex-emu pin to aurora-silicon/fex d1e30b9a90 (PRs #100-#106).

* Mon Dec 14 2026 DjDeveloperr <hey@djdev.me> - 2610-15
- Refresh fex-emu pin to aurora-silicon/fex 5c4878c282 (includes #99 ARM64EC perf).

* Sun Dec 13 2026 Ryan Murray <ryan@aurorasilicon.org> - 2610-14
- Refresh fex-emu pin to aurora-silicon/fex 83f95809e5. Rebase 0002-FEXServer native-page FUSE helper patch for upstream SquashFS.cpp changes.

* Tue Dec 08 2026 Ryan Murray <ryan@aurorasilicon.org> - 2610-13.aurora
- aurora-fex-rootfs: accept the Mesa layer's x86-64 Vulkan driver as
  libvulkan_aurora.so or, before Mesa's rename, libvulkan_asahi.so.

* Mon Dec 07 2026 Ryan Murray <ryan@aurorasilicon.org> - 2610-12.aurora
- Own /usr/share/guestos/fex-mesa as %ghost: an upgrade while the guest image
  is mounted there failed with "cpio: chmod failed" and left FEX half updated.

* Mon Nov 30 2026 Ryan Murray <ryan@aurorasilicon.org> - 2610-11.aurora
- Move to fex d0165c3130ad (fex#40: fold branch into tbz/tbnz).

* Sat Nov 28 2026 Ryan Murray <ryan@aurorasilicon.org> - 2610-10
- Refresh to aurora-silicon/fex 4f0c04b7 (secure execution config, binfmts without C flag, Apple APFLG ARM64EC RA, JIT/LookupCache/syscall fast paths).

* Thu Nov 26 2026 DjDeveloperr <hey@djdev.me> - 2610-9.aurora
- aurora-fex-rootfs: bind the guest graphics provider ro,nosuid,nodev, and remount
  the bind with those options in place.

* Wed Nov 25 2026 Ryan Murray <ryan@aurorasilicon.org> - 2610-8.aurora
- Refresh to aurora-silicon/fex 05d26188.

* Fri Nov 20 2026 Diljit Singh <hey@djdev.me> - 2610-7.aurora
- Turn off binfmt-dispatcher's x86 handlers, which Fedora Asahi Remix
  installs, with same-named files in /etc/binfmt.d. They registered after
  FEX's and took every x86 program, including those started from FEXBash,
  and through fex-userpages each one got its own path as its first
  argument. FEX's own handlers now run x86 programs, as on a fresh install.
- fex-userpages: when binfmt-dispatcher runs it, hand FEX the program on
  the fd binfmt_misc opened, so the program gets its own arguments if an
  owner turns the dispatcher back on.

* Fri Nov 20 2026 Diljit Singh <hey@djdev.me> - 2610-6.aurora
- x86 programs use Aurora's x86 Mesa by default, not only Steam's FEX
  titles: while mesa-aurora-fex-guest's provider is mounted, FEX's global
  RootFS is a bind of it at /run/fex-emu/rootfs, named in a runtime config
  (/run/fex-emu/Config.json) that FEX now reads over the global one.
  Otherwise FEX uses the stock image as before. A user's Config.json and
  FEX_ROOTFS still override it.
  The runtime config is renamed into place only once written in full and
  checked; otherwise none is left (a full /run) and FEX stays on the stock
  image.
- Recommend mesa-aurora-fex-guest on systems with Aurora's host Mesa, so
  installs and upgrades add it.
- Bring the provider up before user sessions start, and mount it again once
  the stock image is there if it came up without it.

* Tue Nov 10 2026 Ryan Murray <ryan@aurorasilicon.org> - 2610-5.aurora
- FEX from aurora-silicon/fex at 0c08727 (main's tree): c2c22c6 plus the
  timed futex-wait unit tests allowing for clock slew. FEX itself is
  unchanged; NixOS and ALARM build the same commit.

* Sat Nov 07 2026 DjDeveloperr <hey@djdev.me> - 2610-4.aurora
- Ship a global FEX config whose RootFS is fex-emu-rootfs-fedora's image,
  so FEXBash works without setup; a user's Config.json still overrides it.
- Require erofs-fuse and fuse3, which FEXServer uses to mount that image,
  and run erofsfuse with native pages: from a 4 KiB page tree it can't read
  /dev/fuse on Aurora's kernels.
- Name fex-emu-rootfs-fedora in the error when no RootFS is installed.

* Fri Nov 06 2026 Ryan Murray <ryan@aurorasilicon.org> - 2610-3.aurora
- fex-emu-steam: the fork's Steam compatibility tool as "FEX (Aurora)".
- Mount the stock FEX guest root filesystem (fex-emu-rootfs-fedora) at
  /usr/share/guestos/fex-mesa below mesa-aurora-fex-guest's Aurora Mesa
  layer, so Steam's FEX titles get the G17P Mesa on a fresh install.

* Thu Nov 05 2026 DjDeveloperr <hey@djdev.me> - 2610-2.aurora
- FEX from aurora-silicon/fex main at c2c22c6: the fork's commits rebased
  onto FEX-Emu/FEX main of 2026-11-04, now including Apple APFLG (x86 PF
  and AF kept in NZCV). vixl and rpmalloc follow upstream's new gitlinks.

* Tue Nov 03 2026 Ryan Murray <ryan@aurorasilicon.org> - 2610-1.aurora
- FEX from aurora-silicon/fex main at 3f4ee42 (FEX-2610 and 19 commits:
  io_uring for x86-64 guests behind ring restrictions, one compile per
  guest entry when threads miss on it together, multiblock stops at padding
  after a call), replacing Fedora's fex-emu 2604.
- binfmt-dispatcher runs x86 programs with FEX in a 4 KiB page tree
  (userpages) instead of FEXInterpreter in muvm.
