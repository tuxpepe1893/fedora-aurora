#!/usr/bin/env python3
"""Propose Fedora RPM spec updates for tracked upstream branches.

`plan` is read-only with respect to GitHub: it writes a patch and a result
record under --output. `open-pr`, `merge` and `mirror` act on GitHub with the
workflow token. See docs/updates.md.
"""
from pathlib import Path
import re
import subprocess
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import trackerlib as tl  # noqa: E402
import updatelib as lib  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE_RECIPES = (
    'alsa-ucm-conf-aurora', 'aurora-bless', 'aurora-stub-tools', 'aurora-camera-denoise',
    'aurora-diag', 'aurora-firstboot', 'aurora-kbd-light', 'aurora-neo-platform-config',
    'aurora-speaker-upgrade', 'aurora-xart', 'speakerguardd-v2', 'upower-aurora',
)
RECIPES = {'kernel-aurora': 'kernel-aurora', 'aura': 'aura', 'mesa-aurora': 'mesa-aurora',
           'fex-emu': 'fex-emu', 'aurora-steam-native': 'aurora-steam-native',
           **{name: name for name in ARCHIVE_RECIPES}}
KINDS = {'kernel-aurora': 'kernel', 'mesa-aurora': 'mesa'}
CI_WORKFLOWS = ['rpms.yml', 'checks.yml']
# The only files a tracker proposal may change.
PATCH_PATHS = [r'sources\.json', r'packages/(kernel-aurora|aura|mesa-aurora|mesa-aurora-fex-guest|aurora-flatpak-gl|fex-emu|aurora-steam-native)/(f45/)?[^/]+\.spec',
               rf"packages/({'|'.join(ARCHIVE_RECIPES)})/(f45/)?\1\.spec"]
# Fedora 45 overlays of a tracked recipe follow it to the same commit and Release.
OVERLAYS = ('f45',)
# Report FEX tips for manual packaging. Review its submodule gitlinks and
# update both the host and Proton Wine libraries from the same archive.
# The FEX guest Mesa and the Flatpak GL extension move in lockstep with the
# host Mesa (tests/test_specs.py).
GUEST = 'mesa-aurora-fex-guest'
FLATPAK_GL = 'aurora-flatpak-gl'


def guard_snapshot_release(text, commit, key='speakerguardd-v2'):
    date = re.search(r'^%global snapdate (\d{8})$', text, re.M)
    release = re.fullmatch(r'0\.(\d+)\.%\{snapdate\}git%\{shortcommit\}%\{\?dist\}',
                           tl.spec_field(text, 'Release'))
    if not date or not release:
        raise ValueError(f'{key}: invalid snapshot Release or snapdate')
    return int(release[1]), f'0.{release[1]}.{date[1]}git{commit[:12]}'


def update_recipe(root, item, today):
    """Apply one source update to its spec. Returns review notes."""
    key = item['key']
    spec = root / 'packages' / RECIPES[key] / f'{RECIPES[key]}.spec'
    original = spec.read_text()
    previous = (tl.spec_field(original, 'Version'), tl.spec_field(original, 'Release').split('%')[0])
    guard_snapshot = key in ('speakerguardd-v2', 'aurora-speaker-upgrade')
    if guard_snapshot:
        counter, previous_release = guard_snapshot_release(original, item['old'], key)
        previous = previous[0], previous_release
    # Earlier %changelog entries are history: never rewrite them.
    # Stage 1 stays separately pinned and never auto-tracks Stage 2 commits.
    head, marker, history = original.partition('\n%changelog\n')
    updated_head = ''.join(
        line if (key == 'aura' and line.startswith('%global stage1_commit '))
        else tl.replace_commit(line, item['old'], item['new'])
        for line in head.splitlines(keepends=True)
    )
    text = updated_head + marker + history
    # A release label belongs to the commit it was tagged on, not to the next one.
    text = re.sub(r'^(#.*\n)*%global release_tag \S+\n', '', text, flags=re.M)
    if not re.search(rf'^%global commit {item["new"]}$', text, re.M):
        raise ValueError(f'{key}: the spec does not pin %global commit to the new commit')
    notes = []
    old_version = tl.spec_field(text, 'Version')
    new_version = tl.rpm_version(item['version']) if item.get('version') else old_version
    if new_version != old_version:
        text = tl.set_spec_field(text, 'Version', new_version)
        notes.append(f'Version {old_version} -> {new_version}: review the spec and configuration')
    if guard_snapshot:
        counter = 1 if new_version != old_version else counter + 1
        text = tl.set_spec_field(text, 'Release', f'0.{counter}.%{{snapdate}}git%{{shortcommit}}%{{?dist}}')
        text = re.sub(r'^(%global snapdate )\d{8}$',
                      lambda match: match[1] + today.strftime('%Y%m%d'), text, count=1, flags=re.M)
        _, release = guard_snapshot_release(text, item['new'])
    elif key == 'kernel-aurora':
        # Version and Release name the shared build: 7.4.0-aurora2 -> 7.4.0-aurora2.1.
        krel = item['payload']['payload_release']
        new_version, build = krel.split('-aurora')
        new_version, release = tl.rpm_version(new_version), f'aurora{build}.1'
        text = tl.set_spec_field(text, 'Version', new_version)
        text = tl.set_spec_field(text, 'Release', release + '%{?dist}')
        text = re.sub(r'^(%global krel ).*$', lambda match: match[1] + krel, text, count=1, flags=re.M)
    else:
        text, release = tl.bump_spec_release(text, reset=new_version != old_version)
    # The alternate SPRR recipe unpacks its own independently pinned source.
    tracked = text.partition('\n%else\n# The owner SPRR build')[0] if key == 'kernel-aurora' else text
    setup = re.search(r'^%autosetup\b.*?-n\s+(\S+)', tracked, re.M)
    if setup and setup[1].replace('%{commit}', item['new']) != item.get('archive_root', setup[1]):
        notes.append(f'%autosetup -n {setup[1]} does not name the archive root {item["archive_root"]}')
        item.setdefault('needs_review', []).append('the spec unpacks a different directory than the archive holds')
    lines = [f'Track {item["repository"]} {item["branch"]} at {item["new"][:7]}.']
    if item.get('new_subject'):
        lines.append(f'Upstream head: {item["new_subject"]}')
    text = tl.add_spec_changelog(text, new_version, release, lines, today)
    spec.write_text(text)
    dist = tl.spec_field(text, 'Release')
    reported_release = release + '.fc44' if guard_snapshot else dist.replace('%{?dist}', '.fc44')
    item['package_version'] = f'{new_version}-{reported_release}'
    if lib.rpm_evr_compare(('0', new_version, str(release)), ('0', *previous)) <= 0:
        raise ValueError(f'{key}: {new_version}-{release} would not upgrade {"-".join(previous)}')
    sync_overlays(root, RECIPES[key], item['old'], item['new'], new_version, dist, lines, today)
    if key == 'mesa-aurora':
        sync_fex_guest(root, item['new'], new_version, dist)
        sync_flatpak_gl(root, item['new'], new_version, dist)
    return notes


def sync_overlays(root, name, old, new, version, release, lines, today):
    """Move a release overlay's copy of a tracked recipe to the same commit, Version and Release."""
    for overlay in OVERLAYS:
        spec = root / 'packages' / name / overlay / f'{name}.spec'
        if not spec.exists():
            continue
        head, marker, history = spec.read_text().partition('\n%changelog\n')
        text = tl.replace_commit(head, old, new) + marker + history
        text = re.sub(r'^(#.*\n)*%global release_tag \S+\n', '', text, flags=re.M)
        if not re.search(rf'^%global commit {new}$', text, re.M):
            raise ValueError(f'{name}/{overlay}: the spec does not pin %global commit to the new commit')
        text = tl.set_spec_field(text, 'Version', version)
        text = tl.set_spec_field(text, 'Release', release)
        epoch = re.search(r'^Epoch:\s*(\d+)\s*$', text, re.M)
        number = release.split('%')[0]
        text = tl.add_spec_changelog(text, f'{epoch[1]}:{version}' if epoch else version, number, lines, today)
        spec.write_text(text)


def sync_host_macros(root, name, commit, version, release):
    """Give a lockstep recipe, and its release overlays, the host Mesa's commit, Version and Release."""
    spec = root / 'packages' / name / f'{name}.spec'
    if not spec.exists():
        return False
    for path in [spec] + [root / 'packages' / name / o / f'{name}.spec' for o in OVERLAYS]:
        if not path.exists():
            continue
        text = path.read_text()
        for macro, value in (('commit', commit), ('host_version', version), ('host_release', release)):
            text, count = re.subn(rf'^%\{{!\?{macro}:%global {macro} \S+\}}$',
                                  lambda _: f'%{{!?{macro}:%global {macro} {value}}}', text, flags=re.M)
            if count != 1:
                raise ValueError(f'{path.relative_to(root)}: %{{{macro}}} is not pinned exactly once')
        path.write_text(text)
    return True


def sync_flatpak_gl(root, commit, version, release):
    """Give the Flatpak GL extension package the host Mesa's commit, Version and Release."""
    sync_host_macros(root, FLATPAK_GL, commit, version, release)


def sync_fex_guest(root, commit, version, release):
    """Give the FEX guest Mesa the host Mesa's commit, Version, Release and pin."""
    if not sync_host_macros(root, GUEST, commit, version, release):
        return
    pins = tl.load_pins(root)
    pins[GUEST] = dict(pins['mesa-aurora'])
    tl.write_pins(root, pins)


def run_checks(root):
    subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_*.py'],
                   cwd=root, check=True)
    subprocess.run([sys.executable, 'images/test_configure.py'], cwd=root, check=True)


def ci_inputs(packages):
    if 'mesa-aurora' in packages:
        packages = sorted(set(packages) | {GUEST, FLATPAK_GL})
    return {'rpms.yml': {'packages': ' '.join(packages)}}


if __name__ == '__main__':
    tl.main(sys.modules[__name__])
