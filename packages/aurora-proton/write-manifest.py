#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Record the pinned GE archive and packaged Wine, FEX and graphics libraries for prepare-proton.py."""
import hashlib
import json
import os
from pathlib import Path
import sys

destination, archive, sources, inventory = map(Path, sys.argv[1:5])
fex_commit = sys.argv[5]
llvm_mingw_archive = sys.argv[6]
fex_submodules = sys.argv[7:]


def digest(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


ntdll_sha = digest(destination / 'ntdll.so')
replacements = {
    'files/lib/wine/aarch64-unix/winepulse.so': {
        'source': 'winepulse.so',
        'sha256': digest(destination / 'winepulse.so'),
    },
    'files/lib/wine/aarch64-windows/ntdll.dll': {
        'source': 'ntdll.dll',
        'sha256': digest(destination / 'ntdll.dll'),
    },
    'files/lib/wine/aarch64-unix/ntdll.so': {'source': 'ntdll.so', 'sha256': ntdll_sha},
    'files/lib/wine/aarch64-unix/win32u.so': {
        'source': 'win32u.so',
        'sha256': digest(destination / 'win32u.so'),
    },
    'files/bin-arm64/wineserver': {
        'source': 'wineserver',
        'sha256': digest(destination / 'wineserver'),
    },
    'files/lib/wine/aarch64-unix/libarm64ecfex.so': {
        'source': 'fex/aarch64-unix/libarm64ecfex.so',
        'sha256': digest(destination / 'fex/aarch64-unix/libarm64ecfex.so'),
    },
    'files/lib/wine/aarch64-unix/libwow64fex.so': {
        'source': 'fex/aarch64-unix/libwow64fex.so',
        'sha256': digest(destination / 'fex/aarch64-unix/libwow64fex.so'),
    },
    'files/lib/wine/aarch64-windows/libarm64ecfex.dll': {
        'source': 'fex/aarch64-windows/libarm64ecfex.dll',
        'sha256': digest(destination / 'fex/aarch64-windows/libarm64ecfex.dll'),
    },
    'files/lib/wine/aarch64-windows/libwow64fex.dll': {
        'source': 'fex/aarch64-windows/libwow64fex.dll',
        'sha256': digest(destination / 'fex/aarch64-windows/libwow64fex.dll'),
    },
}
for arch in os.environ.get('DXVK_ARCHES', 'aarch64-windows').split():
    for dll in os.environ['DXVK_DLLS'].split():
        rel = f'dxvk/{arch}/{dll}'
        replacements['files/lib/wine/' + rel] = {'source': rel, 'sha256': digest(destination / rel)}
for dll in ('d3d12.dll', 'd3d12core.dll'):
    replacements['files/lib/wine/vkd3d-proton/aarch64-windows/' + dll] = {
        'source': 'vkd3d-proton/aarch64-windows/' + dll,
        'sha256': digest(destination / 'vkd3d-proton/aarch64-windows' / dll),
    }

manifest = {
    'schema': 2,
    'arm64x': json.loads(inventory.read_text()),
    'revision': destination.name,
    'ge_commit': '01bfbf67b35418fdd705f2be09e0bfb43eece24b',
    'wine_commit': '981e2f0b9007fd70a6e0ed6119cb18f4164e26f9',
    'staging_commit': '6cc805ea57132eeaf44764e9213823c9b8d0d300',
    'fex_commit': fex_commit,
    'dxvk_repository': 'https://github.com/aurora-silicon/dxvk',
    'dxvk_commit': os.environ['DXVK_COMMIT'],
    'dxvk_arches': os.environ.get('DXVK_ARCHES', 'aarch64-windows').split(),
    'dxvk_patches': {
        'repository': 'https://github.com/aurora-silicon/aurora-steam-native',
        'commit': os.environ['STEAM_NATIVE_COMMIT'],
        'order': [f'proton/dxvk-{name}.patch' for name in os.environ.get('DXVK_PATCHES', '').split()],
    },
    'ge_dxvk_patches': {
        'repository': 'https://github.com/GloriousEggroll/proton-ge-custom',
        'commit': '01bfbf67b35418fdd705f2be09e0bfb43eece24b',
        'order': ['patches/dxvk/' + name for name in os.environ['GE_DXVK_PATCHES'].split()],
    },
    'vkd3d_proton_repository': 'https://github.com/aurora-silicon/vkd3d-proton',
    'vkd3d_proton_commit': os.environ['VKD3D_COMMIT'],
    'vkd3d_patches': {
        'repository': 'https://github.com/aurora-silicon/aurora-steam-native',
        'commit': os.environ['STEAM_NATIVE_COMMIT'],
        'order': [f'proton/vkd3d-{name}.patch' for name in os.environ.get('VKD3D_PATCHES', '').split()],
    },
    'ge_vkd3d_patches': {
        'repository': 'https://github.com/GloriousEggroll/proton-ge-custom',
        'commit': '01bfbf67b35418fdd705f2be09e0bfb43eece24b',
        'order': ['patches/vkd3d-proton/' + name for name in os.environ['GE_VKD3D_PATCHES'].split()],
    },
    'archive_name': 'GE-Proton11-9-aarch64.tar.gz',
    'archive_root': 'GE-Proton11-9-aarch64',
    'archive_url': 'https://github.com/GloriousEggroll/proton-ge-custom/releases/download/GE-Proton11-9/GE-Proton11-9-aarch64.tar.gz',
    'archive_sha256': '948957ea8929b8a1b444c8b9278f87b7cba0006ccfee51cd551ab69555c34265',
    'archive_bytes': archive.stat().st_size,
    'ntdll_patches': {
        'repository': 'https://github.com/aurora-silicon/aurora-steam-native',
        'commit': os.environ['STEAM_NATIVE_COMMIT'],
        'order': ['proton/' + name for name in os.environ['NTDLL_PATCHES'].split()],
    },
    'ntdll_sha256': ntdll_sha,
    'replacements': replacements,
    'original_tool': 'GE-Proton11-9-aarch64',
    'tool': 'Aurora-Proton11-9',
}
if digest(archive) != manifest['archive_sha256']:
    sys.exit(f'{archive}: not the pinned GE archive')
inputs = [
    archive.name,
    manifest['wine_commit'] + '.tar.gz',
    'GE-Proton11-9.tar.gz',
    manifest['staging_commit'] + '.tar.gz',
    'e813ca5771658b00875924ab88d525322e50d39f.patch',
    'vk.xml',
    'video.xml',
    'wine-pulse-cap-8ch.patch',
    llvm_mingw_archive,
    f'fex-emu-{fex_commit}.tar.gz',
    *fex_submodules,
]
inputs += [name for name in os.environ['VKD3D_INPUTS'].split() if name not in inputs]
inputs += [name for name in os.environ['DXVK_INPUTS'].split() if name not in inputs]
manifest['build_inputs'] = {name: digest(sources / name) for name in inputs}
(destination / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
