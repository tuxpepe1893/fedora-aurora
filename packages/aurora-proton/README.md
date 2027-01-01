# Aurora Proton for ARM64

`aurora-proton` ships the rebuilt ARM64X `ntdll.dll`, AArch64 `ntdll.so`, `winepulse.so`,
`win32u.so`, the matching Aurora FEX Wine libraries (`libarm64ecfex.{dll,so}` and
`libwow64fex.{dll,so}`) for GE-Proton11-9 built purely from the pinned
`fex-emu` fork sources, and ARM64X `d3d12.dll` and `d3d12core.dll` built from
`vkd3d-proton` with Aurora's Borealis patch stack, patched ARM64X and 32-bit
x86 (`i386-windows`) DXVK built from `aurora-silicon/dxvk`,
alongside the attributed LGPL
SVE/SME signal-record guard, licences and a manifest of the pinned GE release. The
internal Steam compatibility-tool name is `Aurora-Proton11-9`. RPM version 11.9
corresponds to upstream release 11-9; the installed revision includes the Fedora
release (for example `Aurora-Proton11-9-12.fc44`).

Both halves of ntdll use the same prepared Wine tree. The Unix patches
back off sustained explicit yields and cover alert futexes, adaptive spin,
syscall dispatch, virtual queries and aborted uninterrupted sections. The PE
patches add EL0 counter reads, GE-Proton11-9 fast wakeups and unwind caching.
GE already uses the same `0xcd0` exception frame on ARM64EC and x64.
The manifest records the patch order and both replacement hashes.

The build checks that both ARM64X and ARM64EC views retain CHPE metadata
and GE's exports, adding only `__wine_qpc_arm64_info`. It rejects imports,
delay imports and new import thunks in `ntdll.dll`.

DXVK is built from `aurora-silicon/dxvk` (`fb4a2e5c86a5`), which includes
Aurora's Borealis optimizations (direct swapchain present, D3D11 event-query
routing and `GetData` flush, explicit WAR barriers and TBDR render-pass
load/store elision, storage allocation fixes) and GE's Wine-Wayland swapchain
backpressure and HDR auto-detection patches, followed by GE's seven remaining
DXVK patches, building both ARM64X (`aarch64-windows`) and 32-bit x86
(`i386-windows`, with `-mstackrealign` via `dxvk-win32.txt`) DLL sets. The build
checks PE machine type, exports including ordinal-only entries, and imports
against GE's matching Wine directory before replacing `d3d8.dll`, `d3d9.dll`,
`d3d10core.dll`, `d3d11.dll` and `dxgi.dll` under both
`files/lib/wine/dxvk/aarch64-windows` and `files/lib/wine/dxvk/i386-windows`.
GE's OpenVR bridge stays unchanged.

`../../sources.json` pins the GE release archive, GE source, exact Wine commit,
matching Wine-Staging snapshot, configure restoration patch, Vulkan XML inputs,
pinned `llvm-mingw` cross-compiler, the FEX fork plus its ten submodules
aligned to the host `fex-emu` pin, and `vkd3d-proton` plus its pinned
`SPIRV-Headers`, `Vulkan-Headers`, `dxil-spirv`, `dxbc-spirv` and
`aurora-steam-native` patch tree. `build-ntdll.sh` reproduces GE's own Wine
patch preparation before applying `wine-sve-guard.patch`,
`wine-pulse-cap-8ch.patch`, `proton/wine-win32u-vulkan-vr-ext-null-guard.patch` and
the nine ntdll patches. The GE-Proton11-9 dispatcher and fast-wake ports
and the ARM64X verifier come from Steam Native `44e93652cd`. The manifest
records the two patch commit overrides and hashes both source archives.

`build-fex-wine.sh` builds the Unix FEX libraries with `MinSizeRel`
(preserving GE's `GLIBCXX` floor) and both ARM64EC/WOW64 PE DLLs from source.
The build checks `ntdll.so`,
`winepulse.so`, `win32u.so`, all four FEX Wine libraries and all seven graphics DLLs against
GE's originals (PE machine, export names and ordinals, PE import resolution
against GE provider DLLs, Unix GLOBAL exports, NEEDED libraries, symbol version
requirements and original RPATH/RUNPATH).
The `e813ca57` configure restoration is vendored here: GitHub's
`/commit/<sha>.patch` output is not byte-stable.

For endpoints wider than eight channels, WinePulse offers games the largest
complete standard speaker layout up to 7.1. This prevents the distorted audio
seen in Buck Up and Drive! on 7.1.4 devices. The host keeps its original
channel map. The patch leaves stereo, 5.1 and 7.1 endpoints unchanged.

## First use

GE's runtime is not in the RPM. `aurora-steam-native` recommends this package;
when it is installed, `steam` and `aurora-play` run `prepare-proton.py` before
starting. It downloads the pinned `GE-Proton11-9-aarch64.tar.gz` from GE's
release page (about 620 MiB, cached under
`${XDG_CACHE_HOME:-$HOME/.cache}/aurora-proton`), checks its size and SHA256
while it streams, extracts it with tar's `data` filter into a private staging
directory, verifies every packaged replacement digest against `manifest.json`,
replaces `ntdll.dll`, `ntdll.so`, `winepulse.so`, `win32u.so`, `libarm64ecfex.{dll,so}`, `libwow64fex.{dll,so}`,
the five DXVK DLLs, `vkd3d-proton`'s `d3d12.dll` and `d3d12core.dll`, and the compatibility-tool name,
patches ARM64X import thunks, and atomically publishes
a writable tool under
`${XDG_DATA_HOME:-$HOME/.local/share}/aurora-proton/<package-revision>`
(about 2 GiB). Progress appears on stderr and, with a display, as a desktop
notification. Preparation is serialized between Steam and Play; a failed
download or extraction never publishes a partial tool, and the next launch
retries. If preparation fails, Steam and Play start without the tool.

Copies belonging to removed package revisions are deleted by a launch only
when no other Steam or Play session is running: each launcher takes a shared
use lease (`flock` on `.use.lease` in the tool directory) before preparation
and keeps it through `exec` for the whole session, and pruning needs it
exclusively. A copy is also kept while any process of the user has its
working directory, executable or a mapped file in it, names it in its command
line (an interpreter running its `proton` script) or in its environment
(`STEAM_EXTRA_COMPAT_TOOLS_PATHS`). Paths are compared literally. Running
`prepare-proton.py` directly never prunes. If the lease cannot be taken, the
launchers start without the tool. A pruned copy's `user_settings.py` moves to
the current copy if that has none. Unmanaged directories are never replaced or
removed. A nonempty `STEAM_EXTRA_COMPAT_TOOLS_PATHS` takes precedence;
`AURORA_STEAM_PROTON=0` disables default preparation. For offline preparation
set `AURORA_PROTON_ARCHIVE=/path/to/GE-Proton11-9-aarch64.tar.gz`; its checksum
must still match the installed manifest. No URL or checksum override is accepted.

Aurora Play discovers the configured native Wine tools, including GE-Proton
names, and changes only the `user_settings.py` files it owns. Games launch
through `/usr/bin/steam`, which enters the required 4 KiB process tree.
Building the tool and matching its library ABI do not establish game or
hardware compatibility.

## ARM64X import thunks

Some games, including Forza Horizon 6, reject a bare indirect jump at an
export entry. During first use, the helper adds Wine's eight-byte x86-64
hotpatch prologue to 2,334 import thunks across 31 staged GE DLLs. It reads
the ARM64X relocations to find the x64 exports and import tables. The build
checks the jump targets and a second pass, then records per-DLL counts and
output SHA256 digests in the schema 2 manifest. A mismatch stops publication.
The cached archive stays unchanged. ARM64EC calls
through these exports may take the emulator path.

See [Wine bug 48938](https://bugs.winehq.org/show_bug.cgi?id=48938),
[TimmyTurner51's research](https://github.com/TimmyTurner51/fh6-wine-fex)
and the [DroidDeck-Proton winebuild patch](https://github.com/Droid-Deck/DroidDeck-Proton/blob/HEAD/patches/wine-hotfixes/pending/winebuild-arm64x-import-thunk-hotpatch.patch).

## vkd3d-proton with Borealis patches

This package builds `vkd3d-proton` at upstream `bfdb811c` (v3.1-65), the base of
Aurora's 18 Borealis patches carried in `aurora-steam-native`
(`proton/vkd3d-*.patch` at `2d597774eb`, applied in order with `patch -F0`),
followed by GE's `patches/vkd3d-proton/0001-vkd3d-bound-present-waits-during-swapchain-drain.patch`.
Rasterizer ordered views through sample interlock require `mesa-aurora-vulkan-drivers`
with `aurora-silicon/mesa#2922` / `mesa#2930` (`>= 27.0.0-8` on Fedora 44,
`>= 1:27.0.0-8` on Fedora 45), enforced via `Requires:`.

## Corresponding source

The RPM ships Wine's rebuilt `ntdll.dll`, `ntdll.so`, `winepulse.so` and `win32u.so` (LGPL-2.1-or-later),
the matching FEX Wine libraries (`libarm64ecfex.{dll,so}`, `libwow64fex.{dll,so}`) built
from Aurora's FEX fork and its pinned submodules, and ARM64X `d3d12.dll` /
`d3d12core.dll` built from `vkd3d-proton` (LGPL-2.1-or-later) with `dxil-spirv`
and `dxbc-spirv` (MIT). It also includes DXVK (Zlib) with libdisplay-info and
dxbc-spirv (MIT). Their complete corresponding source is the
`aurora-proton-11.9-12.<dist>.nosrc.rpm` source package that every
build produces and `publish.yml` uploads as an asset of the same GitHub release
as the binary RPMs. It holds this recipe and every file it uses
(`build-ntdll.sh`, `build-fex-wine.sh`, `verify-proton.py`, `arm64x.py`,
`wine-sve-guard.patch`, `wine-pulse-cap-8ch.patch`, the vendored `e813ca57` reversal, `write-manifest.py`,
`prepare-proton.py`) and the exact upstream inputs: Valve Wine 981e2f0b,
GE-Proton11-9's source tag archive, Wine-Staging 6cc805ea, Vulkan-Docs v1.4.357
`vk.xml`/`video.xml`, Aurora FEX 5e6559c6 plus its ten pinned submodules,
`aurora-silicon/vkd3d-proton` 603cf870 with its pinned `SPIRV-Headers`, `Vulkan-Headers`,
`dxil-spirv` and `dxbc-spirv`, Aurora DXVK 530c4915 with its headers, libdisplay-info and dxbc-spirv,
and `aurora-steam-native` 4d4e948f.
GE's binary release archive (`NoSource: 0`) and the pinned upstream
`llvm-mingw` cross-compiler archive (`NoSource: 12`) are build-only inputs and
are not redistributed here. `rpmbuild --rebuild` with those archives in
`SOURCES` reproduces the package.

The recipes were adapted through `aurora-silicon/nixos-aurora` from
`mchalunderscore`'s `flake` repository, `pkgs/ge-proton-arm64/{default.nix,ntdll.nix}`.
The signal fix retains its author attribution and LGPL-2.1-or-later license;
the packaging code follows this repository's MIT license.
