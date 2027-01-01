# Only the rebuilt native Wine modules, matching Aurora FEX Wine libraries, DXVK and
# Borealis-patched vkd3d-proton DLLs are packaged. GE-Proton11-9's binary
# release archive (ABI and thunk checks) and the upstream llvm-mingw
# cross-compiler archive are build-only NoSource inputs and are neither
# installed nor put in the source package.
%global debug_package %{nil}
%global _build_id_links none
# Keep the checked library bytes: no strip or other rewriting.
%global __os_install_post %{nil}
%global upstream_version 11-9
%global fex_commit 5e6559c6aaba71e11df2e2c3761b1c4adea4eb09
%global vkd3d_commit 603cf8703d694acced2e42b1b9c9ef204af1eabe
%global steam_native_commit 4d4e948f9119ecaa68b72e6b72b6597bbda318fb
%global ntdll_patches wine-arm64-yield-spin-backoff.patch wine-win32u-message-poll-yield.patch wine-share-unaligned-image-sections.patch wine-arm64-alert-futex.patch wine-arm64-alert-adaptive-spin.patch wine-arm64-slim-syscall-dispatcher.patch wine-arm64-fast-emulation-return.patch wine-ntdll-virtual-query-seqlock.patch wine-uninterrupted-section-abort.patch wine-arm64-el0-qpc.patch ge-proton11-9/wine-arm64-futex-queue-fast-wake.patch wine-ntdll-unwind-seqlock-cache.patch ge-proton11-9/wine-ntdll-srwlock-shared-waiters.patch ge-proton11-9/wine-ntdll-futex-queue-ttas-hash.patch ge-proton11-9/wine-ntdll-sync-cache-contention.patch
%global ge_vkd3d_patches 0001-vkd3d-bound-present-waits-during-swapchain-drain.patch
%global dxvk_commit 530c4915029ddec302d82b430d1e9126d8a96028
%global ge_dxvk_patches layered-overlay-dxvk.patch dxgi-defer-initial-fullscreen-for-probe-swapchains.patch dxgi-follow-d3d12-fullscreen-client-resizes.patch dxgi-keep-fullscreen-on-focus-loss.patch black-desert-keep-fullscreen-on-focus-loss.patch assassins-creed-keep-fullscreen-on-focus-loss.patch starcraft2-disable-constant-buffer-streaming.patch
%global dxvk_arches aarch64-windows i386-windows
%global dxvk_dlls d3d8.dll d3d9.dll d3d10core.dll d3d11.dll dxgi.dll
%global llvm_mingw_ver 20261117
%global llvm_mingw_archive llvm-mingw-%{llvm_mingw_ver}-ucrt-ubuntu-22.04-aarch64.tar.xz
%global revision Aurora-Proton%{upstream_version}-%{release}
%global proton_dir %{_datadir}/aurora-proton/%{revision}
Name: aurora-proton
Version: 11.9
Release: 28%{?dist}
Summary: Native ARM64 Proton Wine modules, FEX Wine pair, DXVK and Borealis vkd3d-proton with verified first-launch GE preparation
# Shipped: Wine's ntdll.so, ntdll.dll, winepulse.so, win32u.so and patches (LGPL-2.1-or-later), Aurora FEX
# Wine DLLs and Unix libraries (MIT/Apache-2.0/BSL-1.0/BSD-3-Clause/GPL-2.0-only),
# vkd3d-proton's d3d12.dll and d3d12core.dll (LGPL-2.1-or-later, with dxil-spirv
# and dxbc-spirv, MIT), prepare-proton.py, arm64x.py, write-manifest.py and the
# packaging (MIT). DXVK uses Zlib with libdisplay-info and dxbc-spirv (MIT).
License: LGPL-2.1-or-later AND MIT AND Apache-2.0 AND BSL-1.0 AND BSD-3-Clause AND GPL-2.0-only AND Zlib
URL: https://github.com/GloriousEggroll/proton-ge-custom
Source0: GE-Proton11-9-aarch64.tar.gz
NoSource: 0
Source1: 981e2f0b9007fd70a6e0ed6119cb18f4164e26f9.tar.gz
Source2: GE-Proton11-9.tar.gz
Source3: 6cc805ea57132eeaf44764e9213823c9b8d0d300.tar.gz
Source4: e813ca5771658b00875924ab88d525322e50d39f.patch
Source5: vk.xml
Source6: video.xml
Source7: build-ntdll.sh
Source8: verify-proton.py
Source9: prepare-proton.py
Source10: README.md
Source11: write-manifest.py
Source12: llvm-mingw-20261117-ucrt-ubuntu-22.04-aarch64.tar.xz
NoSource: 12
Source13: build-fex-wine.sh
Source14: arm64x.py
Source16: dxvk-win32.txt
Source100: fex-emu-5e6559c6aaba71e11df2e2c3761b1c4adea4eb09.tar.gz
Source101: cpp-optparse-9f94388a339fcbb0bc95c17768eb786c85988f6e.tar.gz
Source102: drm-headers-3e49836995c1dcb3df709440ad2f270b569c6a5f.tar.gz
Source103: jemalloc-8436195ad5e1bc347d9b39743af3d29abee59f06.tar.gz
Source104: range-v3-ca1388fb9da8e69314dda222dc7b139ca84e092f.tar.gz
Source105: rpmalloc-ed227446afce6ff505b312bae1e10a3daaeeea39.tar.gz
Source106: Vulkan-Headers-ee2ec5fd83dafce291024683b50dc89219333076.tar.gz
Source107: vixl-6561d40650885ad24fbd0aa0cdb20ccb4808d444.tar.gz
Source108: unordered_dense-3234af2c03549bc85656bfd3a86993bf1cd8aef1.tar.gz
Source109: fmt-c07e2aa4b130b4fd359a1c6455a5201b17af01fa.tar.gz
Source110: xxHash-e626a72bc2321cd320e953a0ccf1584cad60f363.tar.gz
# aurora-silicon/vkd3d-proton main at 603cf8703d69 (includes Aurora's Borealis
# stack, Cyberpunk overlap, placed texture VA/bindless cap #13 and pure-UAV
# storage compression #10). Vulkan-Headers ee2ec5fd (Source106) is shared with FEX.
Source200: vkd3d-proton-603cf8703d694acced2e42b1b9c9ef204af1eabe.tar.gz
Source201: aurora-steam-native-4d4e948f9119ecaa68b72e6b72b6597bbda318fb.tar.gz
Source202: SPIRV-Headers-f88a2d766840fc825af1fc065977953ba1fa4a91.tar.gz
Source203: dxil-spirv-7ce4a2d2aae92fd4a078c10a59178bafa0668af0.tar.gz
Source204: SPIRV-Headers-f6f78c717057ac7f5f3ea021f3f962aaf9d4da7e.tar.gz
Source205: dxbc-spirv-ffb2ce3d07acbeebcc0599a6de97c6972a5cea4e.tar.gz
Source206: SPIRV-Headers-c8ad050fcb29e42a2f57d9f59e97488f465c436d.tar.gz
# aurora-silicon/dxvk main at 530c4915029d (includes Aurora's Borealis
# optimizations #1/#2/#4/#5/#6 and GE Wine-Wayland/HDR fixes #8). Reuses
# Source206 for dxbc-spirv's headers.
Source300: dxvk-530c4915029ddec302d82b430d1e9126d8a96028.tar.gz
Source301: Vulkan-Headers-6802bb4733b63ed5efd3adb308a6c885ef180ea1.tar.gz
Source302: SPIRV-Headers-04f10f650d514df88b76d25e83db360142c7b174.tar.gz
Source303: libdisplay-info-e31831929007a7b46c4150a43597a2ba73d0db76.tar.gz
Source304: dxbc-spirv-2ecf5bc90a18faf8ed54d2e54f5bb973fdfc445f.tar.gz
Patch0: wine-sve-guard.patch
Patch1: wine-pulse-cap-8ch.patch
ExclusiveArch: aarch64
# verify-proton.py proves the packaged libraries need nothing beyond GE's originals.
AutoReqProv: no
BuildRequires: gcc gcc-c++ make clang lld llvm autoconf bison flex perl python3
BuildRequires: cmake meson ninja-build glslang xz
BuildRequires: pulseaudio-libs-devel systemd-devel alsa-lib-devel
BuildRequires: freetype-devel fontconfig-devel dbus-devel libglvnd-devel vulkan-loader-devel
BuildRequires: pkgconf-pkg-config patchelf util-linux patch gawk tar gzip binutils
Requires: bash coreutils python3 glibc ca-certificates
# WinePulse uses host libraries even when it matches GE's ABI. With
# AutoReqProv disabled, minimal installations cannot infer these dependencies.
Requires: pulseaudio-libs%{?_isa} alsa-lib%{?_isa} systemd-libs%{?_isa}
# Borealis up to 64e8a270 (rtb-1) sizes a multisample pass without attachments
# from its framebuffer. vkd3d-proton's ROV passes use the largest framebuffer,
# so the kernel refuses them (E2BIG on G16, ERANGE on G17P) and the device is
# lost. The fix is aurora-silicon/mesa#2922, on rtb-1 as mesa#2930 (e26a8258,
# mesa-aurora 27.0.0-8). A runtime dependency only: the build needs no Vulkan
# driver.
%if 0%{?fedora} >= 45
Requires: mesa-aurora-vulkan-drivers%{?_isa} >= 1:27.0.0-8
%else
Requires: mesa-aurora-vulkan-drivers%{?_isa} >= 27.0.0-8
%endif
Recommends: libnotify

%description
Aurora's rebuilt Unix and ARM64X Wine ntdll, WinePulse (standard
layouts up to 7.1), win32u (guarding Vulkan VR
extension parsers against NULL getenv results), matching Aurora FEX Wine
libraries (libarm64ecfex.{dll,so} and libwow64fex.{dll,so}) built purely from
the pinned FEX fork sources aligned with the host fex-emu package, and ARM64X
vkd3d-proton DLLs (d3d12.dll and d3d12core.dll) built with Aurora's Borealis
patch stack. ARM64X and 32-bit x86 (i386-windows) DXVK are built from aurora-silicon/dxvk (Borealis direct
swapchain present, D3D11 event-query flush/routing, TBDR render-pass load/store
elision and explicit WAR barriers, storage allocation fixes, and Wine-Wayland
swapchain/HDR fixes) plus the remaining GE patches. Every replacement is verified against
GE's original exports, imports, runtime libraries and symbol version floor.
GE's runtime itself is not packaged: on first use Steam and Aurora Play
download the pinned GE-Proton11-9 archive (about 620 MiB), verify its SHA256,
and prepare a writable per-user tool with these replacements (about 2 GiB).

%prep
%setup -q -n GE-Proton%{upstream_version}-aarch64
rm -rf aurora-fex-src aurora-llvm-mingw
mkdir -p aurora-fex-src aurora-llvm-mingw
tar -xzf %{SOURCE100} -C aurora-fex-src --strip-components=1
mkdir -p aurora-fex-src/Source/Common/cpp-optparse \
         aurora-fex-src/External/drm-headers \
         aurora-fex-src/External/jemalloc_glibc \
         aurora-fex-src/External/range-v3 \
         aurora-fex-src/External/rpmalloc \
         aurora-fex-src/External/Vulkan-Headers \
         aurora-fex-src/External/vixl \
         aurora-fex-src/External/unordered_dense \
         aurora-fex-src/External/fmt \
         aurora-fex-src/External/xxhash
tar -xzf %{SOURCE101} -C aurora-fex-src/Source/Common/cpp-optparse --strip-components=1
tar -xzf %{SOURCE102} -C aurora-fex-src/External/drm-headers --strip-components=1
tar -xzf %{SOURCE103} -C aurora-fex-src/External/jemalloc_glibc --strip-components=1
tar -xzf %{SOURCE104} -C aurora-fex-src/External/range-v3 --strip-components=1
tar -xzf %{SOURCE105} -C aurora-fex-src/External/rpmalloc --strip-components=1
tar -xzf %{SOURCE106} -C aurora-fex-src/External/Vulkan-Headers --strip-components=1
tar -xzf %{SOURCE107} -C aurora-fex-src/External/vixl --strip-components=1
tar -xzf %{SOURCE108} -C aurora-fex-src/External/unordered_dense --strip-components=1
tar -xzf %{SOURCE109} -C aurora-fex-src/External/fmt --strip-components=1
tar -xzf %{SOURCE110} -C aurora-fex-src/External/xxhash --strip-components=1
tar -xJf %{SOURCE12} -C aurora-llvm-mingw --strip-components=1

rm -rf aurora-vkd3d-src aurora-steam-native
mkdir -p aurora-vkd3d-src aurora-steam-native
tar -xzf %{SOURCE200} -C aurora-vkd3d-src --strip-components=1
mkdir -p aurora-vkd3d-src/khronos/SPIRV-Headers \
         aurora-vkd3d-src/khronos/Vulkan-Headers \
         aurora-vkd3d-src/subprojects/dxil-spirv \
         aurora-vkd3d-src/subprojects/dxil-spirv/third_party/spirv-headers \
         aurora-vkd3d-src/subprojects/dxil-spirv/subprojects/dxbc-spirv \
         aurora-vkd3d-src/subprojects/dxil-spirv/subprojects/dxbc-spirv/submodules/spirv_headers
tar -xzf %{SOURCE202} -C aurora-vkd3d-src/khronos/SPIRV-Headers --strip-components=1
tar -xzf %{SOURCE106} -C aurora-vkd3d-src/khronos/Vulkan-Headers --strip-components=1
tar -xzf %{SOURCE203} -C aurora-vkd3d-src/subprojects/dxil-spirv --strip-components=1
tar -xzf %{SOURCE204} -C aurora-vkd3d-src/subprojects/dxil-spirv/third_party/spirv-headers --strip-components=1
tar -xzf %{SOURCE205} -C aurora-vkd3d-src/subprojects/dxil-spirv/subprojects/dxbc-spirv --strip-components=1
tar -xzf %{SOURCE206} -C aurora-vkd3d-src/subprojects/dxil-spirv/subprojects/dxbc-spirv/submodules/spirv_headers --strip-components=1
tar -xzf %{SOURCE201} -C aurora-steam-native --strip-components=1
for p in %{ge_vkd3d_patches}; do
  tar -xzOf %{SOURCE2} "proton-ge-custom-GE-Proton%{upstream_version}/patches/vkd3d-proton/$p" \
    | patch -d aurora-vkd3d-src -Np1 -F0 --no-backup-if-mismatch
done

rm -rf aurora-dxvk-src ge-dxvk-patches
mkdir -p aurora-dxvk-src ge-dxvk-patches
tar -xzf %{SOURCE300} -C aurora-dxvk-src --strip-components=1
mkdir -p aurora-dxvk-src/include/vulkan
tar -xzf %{SOURCE301} -C aurora-dxvk-src/include/vulkan --strip-components=1
mkdir -p aurora-dxvk-src/include/spirv
tar -xzf %{SOURCE302} -C aurora-dxvk-src/include/spirv --strip-components=1
mkdir -p aurora-dxvk-src/subprojects/libdisplay-info
tar -xzf %{SOURCE303} -C aurora-dxvk-src/subprojects/libdisplay-info --strip-components=1
mkdir -p aurora-dxvk-src/subprojects/dxbc-spirv
tar -xzf %{SOURCE304} -C aurora-dxvk-src/subprojects/dxbc-spirv --strip-components=1
mkdir -p aurora-dxvk-src/subprojects/dxbc-spirv/submodules/spirv_headers
tar -xzf %{SOURCE206} -C aurora-dxvk-src/subprojects/dxbc-spirv/submodules/spirv_headers --strip-components=1
tar -xzf %{SOURCE2} -C ge-dxvk-patches --strip-components=3 \
  "proton-ge-custom-GE-Proton%{upstream_version}/patches/dxvk"
for p in %{ge_dxvk_patches}; do
  patch -d aurora-dxvk-src -Np1 -F0 --no-backup-if-mismatch < "ge-dxvk-patches/$p"
done
sed -i "s/@VCS_TAG@/%{sub %{dxvk_commit} 1 15}-aurora/" aurora-dxvk-src/version.h.in

%build
PATH="$PWD/aurora-llvm-mingw/bin:$PATH" bash %{SOURCE7} "$PWD/aurora-wine-build" \
  %{SOURCE1} %{SOURCE2} %{SOURCE3} %{SOURCE4} %{SOURCE5} %{SOURCE6} %{PATCH0} %{PATCH1} \
  "$PWD/aurora-steam-native/proton" %{ntdll_patches}
python3 %{SOURCE8} files/lib/wine/aarch64-unix/ntdll.so aurora-wine-build/ge/wine/build/dlls/ntdll/ntdll.so
PATH="$PWD/aurora-llvm-mingw/bin:$PATH" python3 aurora-steam-native/proton/ge-proton11-9/verify-ntdll.py \
  files/lib/wine/aarch64-windows/ntdll.dll aurora-wine-build/ge/wine/build/dlls/ntdll/aarch64-windows/ntdll.dll
python3 %{SOURCE8} files/lib/wine/aarch64-unix/winepulse.so aurora-wine-build/ge/wine/build/dlls/winepulse.drv/winepulse.so
python3 %{SOURCE8} files/lib/wine/aarch64-unix/win32u.so aurora-wine-build/ge/wine/build/dlls/win32u/win32u.so
python3 %{SOURCE8} --executable files/bin-arm64/wineserver aurora-wine-build/ge/wine/build/server/wineserver
for soname in libfreetype.so.6 libfontconfig.so.1 libdbus-1.so.3 libEGL.so.1 libvulkan.so.1 liblsteamclient_overlay_bridge.so.1; do
  grep -aFq "$soname" aurora-wine-build/ge/wine/build/dlls/win32u/win32u.so
done

bash %{SOURCE13} "$PWD/aurora-fex-wine-build" "$PWD/aurora-fex-src" "%{fex_commit}" "$PWD/aurora-llvm-mingw"
PATH="$PWD/aurora-llvm-mingw/bin:$PATH" python3 %{SOURCE8} --fex-wine \
  files/lib/wine aurora-fex-wine-build/install/usr/lib/wine

rm -rf "$PWD/aurora-vkd3d-build" "$PWD/aurora-vkd3d-out"
PATH="$PWD/aurora-llvm-mingw/bin:$PATH" meson setup "$PWD/aurora-vkd3d-build" "$PWD/aurora-vkd3d-src" \
  --cross-file "$PWD/aurora-vkd3d-src/build-arm64x.txt" --buildtype release --strip \
  -Db_ndebug=true -Denable_tests=false
PATH="$PWD/aurora-llvm-mingw/bin:$PATH" ninja -C "$PWD/aurora-vkd3d-build" %{?_smp_mflags}
install -Dm755 "$PWD/aurora-vkd3d-build/libs/d3d12/d3d12.dll" "$PWD/aurora-vkd3d-out/d3d12.dll"
install -Dm755 "$PWD/aurora-vkd3d-build/libs/d3d12core/d3d12core.dll" "$PWD/aurora-vkd3d-out/d3d12core.dll"
PATH="$PWD/aurora-llvm-mingw/bin:$PATH" python3 %{SOURCE8} \
  --vkd3d files/lib/wine/aarch64-windows \
  files/lib/wine/vkd3d-proton/aarch64-windows "$PWD/aurora-vkd3d-out"

rm -rf aurora-dxvk-build aurora-dxvk-out
PATH="$PWD/aurora-llvm-mingw/bin:$PATH" meson setup aurora-dxvk-build aurora-dxvk-src \
  --cross-file "$PWD/aurora-steam-native/tests/dxvk-arm64x.txt" --buildtype release \
  --wrap-mode=nodownload -Db_ndebug=true --strip --prefix="$PWD/aurora-dxvk-out" --bindir=.
PATH="$PWD/aurora-llvm-mingw/bin:$PATH" meson install -C aurora-dxvk-build
PATH="$PWD/aurora-llvm-mingw/bin:$PATH" python3 %{SOURCE8} \
  --dxvk files/lib/wine/aarch64-windows files/lib/wine/dxvk/aarch64-windows aurora-dxvk-out

rm -rf aurora-dxvk-build-x86 aurora-dxvk-out-x86
PATH="$PWD/aurora-llvm-mingw/bin:$PATH" env -u CFLAGS -u CXXFLAGS -u LDFLAGS meson setup aurora-dxvk-build-x86 aurora-dxvk-src \
  --cross-file %{SOURCE16} --buildtype release \
  --wrap-mode=nodownload -Db_ndebug=true --strip --prefix="$PWD/aurora-dxvk-out-x86" --bindir=.
PATH="$PWD/aurora-llvm-mingw/bin:$PATH" meson install -C aurora-dxvk-build-x86
PATH="$PWD/aurora-llvm-mingw/bin:$PATH" python3 %{SOURCE8} \
  --dxvk files/lib/wine/i386-windows files/lib/wine/dxvk/i386-windows aurora-dxvk-out-x86

%install
install -dm755 %{buildroot}%{proton_dir} %{buildroot}%{proton_dir}/fex/aarch64-unix %{buildroot}%{proton_dir}/fex/aarch64-windows %{buildroot}%{proton_dir}/vkd3d-proton/aarch64-windows
install -m755 aurora-wine-build/ge/wine/build/dlls/ntdll/ntdll.so %{buildroot}%{proton_dir}/ntdll.so
install -m755 aurora-wine-build/ge/wine/build/dlls/ntdll/aarch64-windows/ntdll.dll %{buildroot}%{proton_dir}/ntdll.dll
install -m755 aurora-wine-build/ge/wine/build/dlls/winepulse.drv/winepulse.so %{buildroot}%{proton_dir}/winepulse.so
install -m755 aurora-wine-build/ge/wine/build/dlls/win32u/win32u.so %{buildroot}%{proton_dir}/win32u.so
install -m755 aurora-wine-build/ge/wine/build/server/wineserver %{buildroot}%{proton_dir}/wineserver
install -m755 aurora-fex-wine-build/install/usr/lib/wine/aarch64-unix/libarm64ecfex.so %{buildroot}%{proton_dir}/fex/aarch64-unix/libarm64ecfex.so
install -m755 aurora-fex-wine-build/install/usr/lib/wine/aarch64-unix/libwow64fex.so %{buildroot}%{proton_dir}/fex/aarch64-unix/libwow64fex.so
install -m755 aurora-fex-wine-build/install/usr/lib/wine/aarch64-windows/libarm64ecfex.dll %{buildroot}%{proton_dir}/fex/aarch64-windows/libarm64ecfex.dll
install -m755 aurora-fex-wine-build/install/usr/lib/wine/aarch64-windows/libwow64fex.dll %{buildroot}%{proton_dir}/fex/aarch64-windows/libwow64fex.dll
install -m755 aurora-vkd3d-out/d3d12.dll %{buildroot}%{proton_dir}/vkd3d-proton/aarch64-windows/d3d12.dll
install -m755 aurora-vkd3d-out/d3d12core.dll %{buildroot}%{proton_dir}/vkd3d-proton/aarch64-windows/d3d12core.dll
for dll in %{dxvk_dlls}; do
  install -Dm755 "aurora-dxvk-out/$dll" "%{buildroot}%{proton_dir}/dxvk/aarch64-windows/$dll"
  install -Dm755 "aurora-dxvk-out-x86/$dll" "%{buildroot}%{proton_dir}/dxvk/i386-windows/$dll"
done
install -m755 %{SOURCE9} %{buildroot}%{proton_dir}/prepare-proton.py
install -m644 %{SOURCE14} %{buildroot}%{proton_dir}/arm64x.py
python3 %{SOURCE8} --arm64x --ntdll %{buildroot}%{proton_dir}/ntdll.dll files/lib/wine/aarch64-windows arm64x.json
NTDLL_PATCHES="%{ntdll_patches}" \
DXVK_COMMIT="%{dxvk_commit}" DXVK_ARCHES="%{dxvk_arches}" DXVK_DLLS="%{dxvk_dlls}" \
DXVK_PATCHES="" GE_DXVK_PATCHES="%{ge_dxvk_patches}" \
DXVK_INPUTS="%{basename:%{SOURCE300}} %{basename:%{SOURCE301}} %{basename:%{SOURCE302}} %{basename:%{SOURCE303}} %{basename:%{SOURCE304}} %{basename:%{SOURCE16}}" \
VKD3D_COMMIT="%{vkd3d_commit}" \
STEAM_NATIVE_COMMIT="%{steam_native_commit}" \
VKD3D_PATCHES="" \
GE_VKD3D_PATCHES="%{ge_vkd3d_patches}" \
VKD3D_INPUTS="vkd3d-proton-603cf8703d694acced2e42b1b9c9ef204af1eabe.tar.gz aurora-steam-native-4d4e948f9119ecaa68b72e6b72b6597bbda318fb.tar.gz SPIRV-Headers-f88a2d766840fc825af1fc065977953ba1fa4a91.tar.gz dxil-spirv-7ce4a2d2aae92fd4a078c10a59178bafa0668af0.tar.gz SPIRV-Headers-f6f78c717057ac7f5f3ea021f3f962aaf9d4da7e.tar.gz dxbc-spirv-ffb2ce3d07acbeebcc0599a6de97c6972a5cea4e.tar.gz SPIRV-Headers-c8ad050fcb29e42a2f57d9f59e97488f465c436d.tar.gz" \
python3 %{SOURCE11} %{buildroot}%{proton_dir} %{SOURCE0} %{_sourcedir} arm64x.json "%{fex_commit}" "%{llvm_mingw_archive}" \
  cpp-optparse-9f94388a339fcbb0bc95c17768eb786c85988f6e.tar.gz \
  drm-headers-3e49836995c1dcb3df709440ad2f270b569c6a5f.tar.gz \
  jemalloc-8436195ad5e1bc347d9b39743af3d29abee59f06.tar.gz \
  range-v3-ca1388fb9da8e69314dda222dc7b139ca84e092f.tar.gz \
  rpmalloc-ed227446afce6ff505b312bae1e10a3daaeeea39.tar.gz \
  Vulkan-Headers-ee2ec5fd83dafce291024683b50dc89219333076.tar.gz \
  vixl-6561d40650885ad24fbd0aa0cdb20ccb4808d444.tar.gz \
  unordered_dense-3234af2c03549bc85656bfd3a86993bf1cd8aef1.tar.gz \
  fmt-c07e2aa4b130b4fd359a1c6455a5201b17af01fa.tar.gz \
  xxHash-e626a72bc2321cd320e953a0ccf1584cad60f363.tar.gz
ln -s %{revision} %{buildroot}%{_datadir}/aurora-proton/current
install -Dm644 LICENSE %{buildroot}%{_licensedir}/%{name}/GE-Proton-LICENSE
install -Dm644 LICENSE.OFL %{buildroot}%{_licensedir}/%{name}/GE-Proton-LICENSE.OFL
install -Dm644 aurora-wine-build/ge/wine/COPYING.LIB %{buildroot}%{_licensedir}/%{name}/LGPL-2.1
install -Dm644 aurora-fex-src/LICENSE %{buildroot}%{_licensedir}/%{name}/FEX-LICENSE
install -Dm644 aurora-vkd3d-src/LICENSE %{buildroot}%{_licensedir}/%{name}/vkd3d-proton-LICENSE
install -Dm644 aurora-vkd3d-src/COPYING %{buildroot}%{_licensedir}/%{name}/vkd3d-proton-COPYING
install -Dm644 aurora-vkd3d-src/subprojects/dxil-spirv/LICENSE.MIT %{buildroot}%{_licensedir}/%{name}/dxil-spirv-LICENSE.MIT
install -Dm644 aurora-vkd3d-src/subprojects/dxil-spirv/subprojects/dxbc-spirv/LICENSE %{buildroot}%{_licensedir}/%{name}/dxbc-spirv-LICENSE
install -Dm644 aurora-dxvk-src/LICENSE %{buildroot}%{_licensedir}/%{name}/DXVK-LICENSE
install -Dm644 aurora-dxvk-src/subprojects/dxbc-spirv/LICENSE %{buildroot}%{_licensedir}/%{name}/dxvk-dxbc-spirv-LICENSE
install -Dm644 aurora-dxvk-src/subprojects/libdisplay-info/LICENSE %{buildroot}%{_licensedir}/%{name}/libdisplay-info-LICENSE
install -Dm644 %{SOURCE10} %{buildroot}%{_docdir}/%{name}/README.md
install -Dm644 %{PATCH0} %{buildroot}%{_docdir}/%{name}/wine-sve-guard.patch
install -Dm644 %{PATCH1} %{buildroot}%{_docdir}/%{name}/wine-pulse-cap-8ch.patch
install -Dm644 aurora-steam-native/proton/wine-win32u-vulkan-vr-ext-null-guard.patch %{buildroot}%{_docdir}/%{name}/wine-win32u-vulkan-vr-ext-null-guard.patch

%check
python3 -I aurora-steam-native/tests/test-proton-ntdll-perf-patches.py
CC=clang bash aurora-steam-native/proton/test-yield-spin-backoff.sh aurora-wine-build/ge/wine
python3 %{SOURCE8} files/lib/wine/aarch64-unix/ntdll.so %{buildroot}%{proton_dir}/ntdll.so
PATH="$PWD/aurora-llvm-mingw/bin:$PATH" python3 aurora-steam-native/proton/ge-proton11-9/verify-ntdll.py \
  files/lib/wine/aarch64-windows/ntdll.dll %{buildroot}%{proton_dir}/ntdll.dll
python3 %{SOURCE8} files/lib/wine/aarch64-unix/winepulse.so %{buildroot}%{proton_dir}/winepulse.so
python3 %{SOURCE8} files/lib/wine/aarch64-unix/win32u.so %{buildroot}%{proton_dir}/win32u.so
python3 %{SOURCE8} --executable files/bin-arm64/wineserver %{buildroot}%{proton_dir}/wineserver
for soname in libfreetype.so.6 libfontconfig.so.1 libdbus-1.so.3 libEGL.so.1 libvulkan.so.1 liblsteamclient_overlay_bridge.so.1; do
  grep -aFq "$soname" %{buildroot}%{proton_dir}/win32u.so
done
PATH="$PWD/aurora-llvm-mingw/bin:$PATH" python3 %{SOURCE8} --fex-wine \
  files/lib/wine %{buildroot}%{proton_dir}/fex
PATH="$PWD/aurora-llvm-mingw/bin:$PATH" python3 %{SOURCE8} \
  --vkd3d files/lib/wine/aarch64-windows \
  files/lib/wine/vkd3d-proton/aarch64-windows %{buildroot}%{proton_dir}/vkd3d-proton/aarch64-windows
grep -aq 'Running rasterizer ordered views with sample interlock' \
  %{buildroot}%{proton_dir}/vkd3d-proton/aarch64-windows/d3d12core.dll
PATH="$PWD/aurora-llvm-mingw/bin:$PATH" python3 %{SOURCE8} \
  --dxvk files/lib/wine/aarch64-windows files/lib/wine/dxvk/aarch64-windows \
  %{buildroot}%{proton_dir}/dxvk/aarch64-windows
grep -aFq 'Failed to allocate buffer storage' %{buildroot}%{proton_dir}/dxvk/aarch64-windows/d3d11.dll
PATH="$PWD/aurora-llvm-mingw/bin:$PATH" python3 %{SOURCE8} \
  --dxvk files/lib/wine/i386-windows files/lib/wine/dxvk/i386-windows \
  %{buildroot}%{proton_dir}/dxvk/i386-windows
grep -aFq 'Failed to allocate buffer storage' %{buildroot}%{proton_dir}/dxvk/i386-windows/d3d11.dll
test -x proton

%files
%{_datadir}/aurora-proton/
%{_licensedir}/%{name}/
%{_docdir}/%{name}/

%changelog
* Tue Dec 29 2026 Ryan Murray <ryan@aurorasilicon.org> - 11.9-28
- Bump FEX to 5e6559c6aaba (#564-#570) and aurora-steam-native to 4d4e948f9119 (#102 X11 Proton default).

* Mon Dec 28 2026 DjDeveloperr <hey@djdev.me> - 11.9-27
- Bump FEX to c6ff9e8937ea, vkd3d-proton to 603cf8703d69 (#31-#38), DXVK to 530c4915029d (#17-#19), and aurora-steam-native to 4cdbcf763c35 (#97 GE-Proton11-9 Wine lock patches, #98).

* Sat Dec 26 2026 DjDeveloperr <hey@djdev.me> - 11.9-26
- Bump fex-emu to c6ff9e8937ea (+138 commits), dxvk to 530c4915029d
  (#12-#16), vkd3d-proton to 603cf8703d69 (#21-#30), and aurora-steam-native
  ntdll patches to 4cdbcf763c35 (#91).

* Fri Dec 25 2026 DjDeveloperr <hey@djdev.me> - 11.9-25
- Bump fex-emu to 125e8f237115 (+80 commits incl. #397, #398, #400, #401, #402, #403, #404, #405, #407)
  and vkd3d-proton to bdbbec853205 (#19 draw-recording dedupe & CBV refresh, #20 stub FIXME storm fix).

* Fri Dec 25 2026 DjDeveloperr <hey@djdev.me> - 11.9-24
- Bump aurora-steam-native to 6ef14deeeb13 (#63 GE-Proton11-9 ntdll sync, #84
  wine-arm64-fast-emulation-return.patch right after slim-syscall-dispatcher,
  #85 PROTON_ENABLE_WAYLAND=1) and drop the redundant Source15 overlay.
- Bump fex-emu to 490e05937947 (#359, #361, #380, #382, #384, #385, #387, #388),
  dxvk to c729a40ec1cd (#7, #9, #10), and vkd3d-proton to bdbbec853205 (#16, #17).

* Fri Dec 25 2026 DjDeveloperr <hey@djdev.me> - 11.9-23
- Build, ABI-verify, and ship 32-bit x86 (i386-windows) DXVK DLLs alongside
  ARM64X (aarch64-windows) using dxvk-win32.txt (-mstackrealign) so 32-bit
  Windows games use Aurora's DXVK instead of stock GE binaries.

* Fri Dec 25 2026 DjDeveloperr <hey@djdev.me> - 11.9-22
- Switch DXVK to aurora-silicon/dxvk 33b1a491a3cb (includes #1 event-query
  routing and storage OOM, #2/#4 Borealis direct swapchain present, #5 D3D11
  GetData flush, #6 explicit WAR barriers and TBDR render-pass load/store
  elision, and #8 GE Wine-Wayland acquire-backpressure and HDR auto-detection).
- Update DXVK libdisplay-info and dxbc-spirv submodules to match 33b1a491a3cb,
  and drop the now-merged aurora-steam-native and GE DXVK patches.

* Fri Dec 25 2026 DjDeveloperr <hey@djdev.me> - 11.9-21
- Bump FEX Wine pair to aurora-silicon/fex 22fc93e530a5 (#368, #370, #350-#354).
- Bump vkd3d-proton to aurora-silicon/vkd3d-proton 1c37226c5e39 (narrow compute-burst
  barriers and gate RT position fetch / invocation reorder extensions on use, #15).
- Align aurora-steam-native pin with eba36db5d8d1.

* Thu Dec 24 2026 DjDeveloperr <hey@djdev.me> - 11.9-20
- Rebuild FEX Wine pair with FEX 7f2380347e (#365 TEB LastErrorValue isolation),
  matching fex-emu 2610-26.aurora.
- Switch vkd3d-proton to aurora-silicon/vkd3d-proton e5e9d0392d21 (#10 pure-UAV
  Borealis compression, #13 placed texture VA and bindless heap cap).
- Apply aurora-steam-native b76ced0e1b win32u message-poll yield (#81) and
  shared unaligned DLL section mapping (#82, shipping rebuilt wineserver).

* Thu Dec 24 2026 DjDeveloperr <hey@djdev.me> - 11.9-19
- Keep the sleeps after busy ARM64 NtYieldExecution calls short, for shorter
  frame spikes in games, with Steam Native 2d597774eb.

* Thu Dec 24 2026 Aurora Silicon <hey@djdev.me> - 11.9-18
- Rebuild the FEX Wine pair with FEX aa9bc3c500, matching fex-emu 2610-25.aurora.

* Wed Dec 23 2026 DjDeveloperr <hey@djdev.me> - 11.9-17
- Rebuild the FEX Wine pair with FEX 3ad7fcdbd2, matching fex-emu 2610-24.aurora.

* Thu Dec 24 2026 Ryan Murray <ryan@aurorasilicon.org> - 11.9-16
- Rebuild the FEX Wine pair with FEX c6eaff90bd, the same as fex-emu 2610-23.

* Wed Dec 23 2026 DjDeveloperr <hey@djdev.me> - 11.9-15
- Rebuild the FEX Wine pair with FEX cf17d0d9a7.

* Tue Dec 22 2026 Isaac Duarte <isaac.duarte@live.com> - 11.9-14
- Rebuild the FEX Wine pair with FEX 9406b79bad.

* Tue Dec 22 2026 Ryan Murray <ryan@aurorasilicon.org> - 11.9-13
- Rebuild the FEX Wine pair with FEX c6eaff90bd.

* Sun Dec 20 2026 DjDeveloperr <hey@djdev.me> - 11.9-12
- Rebuild the Wine pair with FEX 735512b558 and back off sustained ARM64
  NtYieldExecution calls with Steam Native 048670c2ed.

* Sun Dec 20 2026 DjDeveloperr <hey@djdev.me> - 11.9-11
- Bump FEX Wine pair source to aurora-silicon/fex 8b49597931
  (PRs #107, #108, #109, #114, #115 and #120).

* Sat Dec 19 2026 DjDeveloperr <hey@djdev.me> - 11.9-10
- Rebuild and verify Unix and ARM64X ntdll from one patched GE Wine tree.

* Sat Dec 19 2026 DjDeveloperr <hey@djdev.me> - 11.9-9
- Build and verify ARM64X DXVK with GE's patches and Aurora's event-query
  routing and storage allocation fixes.

* Sat Dec 19 2026 DjDeveloperr <hey@djdev.me> - 11.9-8
- Build, verify and package Wine win32u.so with
  proton/wine-win32u-vulkan-vr-ext-null-guard.patch from aurora-steam-native
  88e471cfc8 (PR #59: guard win32u Vulkan VR extension parsers against NULL
  getenv results, fixing BeamNG.drive -gfx vk crashes).
- Enable FreeType, Fontconfig, D-Bus, EGL and Vulkan Wine configure checks so
  rebuilt win32u.so retains all GE-Proton11-9 runtime dlopen SONAMEs and ABI.

* Sat Dec 19 2026 DjDeveloperr <hey@djdev.me> - 11.9-7
- Build and package ARM64X vkd3d-proton (d3d12.dll and d3d12core.dll) from
  upstream bfdb811c with all 18 Aurora Borealis patches from
  aurora-steam-native e5b26cafd8 plus GE's swapchain-drain patch, with PE ABI
  verification and runtime floor on mesa-aurora-vulkan-drivers >= 27.0.0-8
  (1:27.0.0-8 on Fedora 45).
- Bump FEX Wine pair source to aurora-silicon/fex d1e30b9a90 (PRs #100-#106).

* Mon Dec 14 2026 DjDeveloperr <hey@djdev.me> - 11.9-6
- Bump FEX Wine pair source to aurora-silicon/fex 5c4878c282 (includes #99).

* Sun Dec 13 2026 DjDeveloperr <hey@djdev.me> - 11.9-5
- Add the x86-64 hotpatch prologue to ARM64X import thunks during preparation.

* Sun Dec 13 2026 Aurora Silicon <hey@djdev.me> - 11.9-4
- Use standard WinePulse layouts up to 7.1 on wider endpoints.

* Sun Dec 13 2026 Aurora Silicon <hey@djdev.me> - 11.9-3
- Build and package the matching Aurora FEX Wine pair (libarm64ecfex.{dll,so}
  and libwow64fex.{dll,so}) from the pinned host fex-emu sources with full
  GE PE export/import and Unix ELF ABI checks.

* Sun Nov 29 2026 Ryan Murray <ryan@aurorasilicon.org> - 11.9-2
- Package only the rebuilt ntdll: each user downloads the pinned GE archive on
  first use, verified against its SHA256, so the RPM redistributes only our own
  LGPL build, whose complete source is the .nosrc.rpm (GE's binary archive is
  NoSource). Prune per-user copies of removed revisions, report progress as a
  desktop notification, vendor the e813ca57 reversal.

* Sat Nov 07 2026 Aurora Silicon <hey@djdev.me> - 11.9-1
- Package native GE-Proton11-9 with exact GE/Wine-Staging preparation and
  the Aurora SME signal-record fix; retain the bundled runtime layout.
