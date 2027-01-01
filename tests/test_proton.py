import concurrent.futures
import hashlib
import importlib.util
import io
import json
import os
import re
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import time
import unittest
import sys
import tarfile
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('prepare_proton', ROOT / 'packages/aurora-proton/prepare-proton.py')
bootstrap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bootstrap)


class ProtonPreparation(unittest.TestCase):
    def setUp(self):
        # Keep simulated installs off the user's desktop, both here and in
        # the launcher subprocesses that inherit a copy of this environment.
        self.enterContext(mock.patch.dict(os.environ, DISPLAY='', WAYLAND_DISPLAY=''))
        self.temporary = self.enterContext(tempfile.TemporaryDirectory(prefix='aurora proton '))
        self.root = Path(self.temporary)
        self.home = self.root / 'home'
        self.home.mkdir()
        self.packaged = self.root / 'packaged'
        self.packaged.mkdir()
        self.current = self.packaged / 'current'
        self.archive = self.root / 'GE-fixture.tar.gz'
        with tarfile.open(self.archive, 'w:gz') as archive:
            for name, value, mode in [('proton', b'#!/bin/sh\nexit 0\n', 0o755),
                                      ('compatibilitytool.vdf', b'GE-Proton11-9-aarch64', 0o644),
                                      ('LICENSE', b'GE license text\n', 0o644),
                                      ('LICENSE.OFL', b'OFL license text\n', 0o644),
                                      ('files/lib/wine/dxvk/aarch64-windows/d3d11.dll', b'original arm', 0o644),
                                      ('files/lib/wine/dxvk/i386-windows/d3d11.dll', b'original x86', 0o644),
                                      ('files/lib/wine/aarch64-windows/ntdll.dll', b'original pe', 0o644),
                                      ('files/lib/wine/aarch64-unix/ntdll.so', b'original fixture', 0o644),
                                      ('files/lib/wine/aarch64-unix/winepulse.so', b'original pulse', 0o644),
                                      ('files/lib/wine/aarch64-unix/win32u.so', b'original win32u', 0o644),
                                      ('files/lib/wine/aarch64-unix/libarm64ecfex.so', b'orig ec unix', 0o644),
                                      ('files/lib/wine/aarch64-unix/libwow64fex.so', b'orig wow unix', 0o644),
                                      ('files/lib/wine/aarch64-windows/libarm64ecfex.dll', b'orig ec dll', 0o644),
                                      ('files/lib/wine/aarch64-windows/libwow64fex.dll', b'orig wow dll', 0o644),
                                      ('files/lib/wine/vkd3d-proton/aarch64-windows/d3d12.dll', b'orig d3d12', 0o644),
                                      ('files/lib/wine/vkd3d-proton/aarch64-windows/d3d12core.dll', b'orig d3d12core', 0o644)]:
                member = tarfile.TarInfo('GE-Proton11-9-aarch64/' + name)
                member.size, member.mode = len(value), mode
                archive.addfile(member, io.BytesIO(value))
        self.source = self.revision('Aurora-Proton11-9-2.fc44')
        self.current.symlink_to(self.source)
        self.lib = self.root / 'lib'
        self.lib.mkdir()
        self.prepare = self.lib / 'prepare-proton'
        self.prepare.write_text((ROOT / 'packages/aurora-steam-native/prepare-proton').read_text()
                                .replace('@PROTON@', shlex.quote(str(self.current)))
                                .replace('#!/bin/bash\n', '#!' + shutil.which('bash') + '\n', 1))
        self.prepare.chmod(0o755)
        self.env = {**os.environ, 'HOME': str(self.home), 'XDG_DATA_HOME': str(self.home / 'data'),
                    'XDG_CACHE_HOME': str(self.home / 'cache'), 'AURORA_PROTON_ARCHIVE': str(self.archive)}
        self.env.pop('STEAM_EXTRA_COMPAT_TOOLS_PATHS', None)
        self.env.pop('AURORA_STEAM_PROTON', None)

    def revision(self, name, with_fex=True, with_pulse=True, with_win32u=True, with_vkd3d=True):
        path = self.packaged / name
        path.mkdir()
        shutil.copyfile(ROOT / 'packages/aurora-proton/prepare-proton.py', path / 'prepare-proton.py')
        (path / 'ntdll.so').write_bytes(b'patched fixture')
        ntdll_sha = bootstrap.digest(path / 'ntdll.so')
        manifest = {'schema': 1, 'archive_sha256': bootstrap.digest(self.archive),
                    'archive_bytes': self.archive.stat().st_size, 'archive_name': self.archive.name,
                    'archive_root': 'GE-Proton11-9-aarch64', 'archive_url': 'https://example.invalid/pinned.tar.gz',
                    'ntdll_sha256': ntdll_sha,
                    'original_tool': 'GE-Proton11-9-aarch64', 'tool': 'Aurora-Proton11-9'}
        if with_fex:
            (path / 'fex/aarch64-unix').mkdir(parents=True)
            (path / 'fex/aarch64-windows').mkdir(parents=True)
            paired_files = {
                'files/lib/wine/aarch64-windows/ntdll.dll': ('ntdll.dll', b'patched pe'),
                'files/lib/wine/aarch64-unix/libarm64ecfex.so': ('fex/aarch64-unix/libarm64ecfex.so', b'patched ec unix'),
                'files/lib/wine/aarch64-unix/libwow64fex.so': ('fex/aarch64-unix/libwow64fex.so', b'patched wow unix'),
                'files/lib/wine/aarch64-windows/libarm64ecfex.dll': ('fex/aarch64-windows/libarm64ecfex.dll', b'patched ec dll'),
                'files/lib/wine/aarch64-windows/libwow64fex.dll': ('fex/aarch64-windows/libwow64fex.dll', b'patched wow dll'),
            }
            replacements = {'files/lib/wine/aarch64-unix/ntdll.so': {'source': 'ntdll.so', 'sha256': ntdll_sha}}
            for target_rel, (src_rel, content) in paired_files.items():
                (path / src_rel).write_bytes(content)
                replacements[target_rel] = {'source': src_rel, 'sha256': bootstrap.digest(path / src_rel)}
            if with_pulse:
                (path / 'winepulse.so').write_bytes(b'patched pulse')
                replacements['files/lib/wine/aarch64-unix/winepulse.so'] = {
                    'source': 'winepulse.so', 'sha256': bootstrap.digest(path / 'winepulse.so')}
            if with_win32u:
                (path / 'win32u.so').write_bytes(b'patched win32u')
                replacements['files/lib/wine/aarch64-unix/win32u.so'] = {
                    'source': 'win32u.so', 'sha256': bootstrap.digest(path / 'win32u.so')}
            if with_vkd3d:
                (path / 'vkd3d-proton/aarch64-windows').mkdir(parents=True)
                for dll, content in (('d3d12.dll', b'patched d3d12'), ('d3d12core.dll', b'patched d3d12core')):
                    src_rel = f'vkd3d-proton/aarch64-windows/{dll}'
                    (path / src_rel).write_bytes(content)
                    replacements[f'files/lib/wine/{src_rel}'] = {
                        'source': src_rel, 'sha256': bootstrap.digest(path / src_rel)}
            manifest['replacements'] = replacements
        (path / 'manifest.json').write_text(json.dumps(manifest))
        return path

    def run_prepare(self):
        return subprocess.run([str(self.prepare)], env=self.env, capture_output=True, text=True)

    def run_environment(self, **changes):
        env = {**self.env, **changes}
        script = 'lib=$1; source "$2"; printf "%s" "${STEAM_EXTRA_COMPAT_TOOLS_PATHS-absent}"'
        return subprocess.run(['bash', '-euc', script, 'fixture', str(self.lib),
                               str(ROOT / 'packages/aurora-steam-native/proton-env')],
                              env=env, capture_output=True, text=True)

    def test_copy_is_writable_and_preserves_personal_settings_on_repeat(self):
        result = self.run_prepare()
        self.assertEqual(result.returncode, 0, result.stderr)
        target = Path(result.stdout.strip())
        self.assertEqual(target.name, self.source.name)
        self.assertTrue((target / 'proton').stat().st_mode & 0o200)
        self.assertEqual((target / '.aurora-proton-source').read_text().strip(), str(self.source))
        settings = target / 'user_settings.py'
        settings.write_text('user_settings = {"PROTON_LOG": "1"}\n')
        self.assertEqual(self.run_prepare().returncode, 0)
        self.assertEqual(settings.read_text(), 'user_settings = {"PROTON_LOG": "1"}\n')
        self.assertFalse((self.source / 'user_settings.py').exists())
        self.assertEqual((target / 'files/lib/wine/aarch64-unix/ntdll.so').read_bytes(), b'patched fixture')
        self.assertEqual((target / 'files/lib/wine/aarch64-windows/ntdll.dll').read_bytes(), b'patched pe')
        self.assertEqual((target / 'files/lib/wine/aarch64-unix/win32u.so').read_bytes(), b'patched win32u')
        self.assertEqual((target / 'files/lib/wine/aarch64-unix/libarm64ecfex.so').read_bytes(), b'patched ec unix')
        self.assertEqual((target / 'files/lib/wine/aarch64-unix/libwow64fex.so').read_bytes(), b'patched wow unix')
        self.assertEqual((target / 'files/lib/wine/aarch64-windows/libarm64ecfex.dll').read_bytes(), b'patched ec dll')
        self.assertEqual((target / 'files/lib/wine/aarch64-windows/libwow64fex.dll').read_bytes(), b'patched wow dll')
        self.assertEqual((target / 'files/lib/wine/vkd3d-proton/aarch64-windows/d3d12.dll').read_bytes(), b'patched d3d12')
        self.assertEqual((target / 'files/lib/wine/vkd3d-proton/aarch64-windows/d3d12core.dll').read_bytes(), b'patched d3d12core')
        self.assertEqual((target / 'LICENSE').read_bytes(), b'GE license text\n')
        self.assertEqual((target / 'LICENSE.OFL').read_bytes(), b'OFL license text\n')
        self.assertEqual((target / 'compatibilitytool.vdf').read_text(), 'Aurora-Proton11-9')

    def test_pulse_upgrade_keeps_the_fex_pairs_and_previous_revision(self):
        previous = self.revision('Aurora-Proton11-9-3.fc44', with_pulse=False)
        current = self.revision('Aurora-Proton11-9-4.fc44')
        old, new = [bootstrap.prepare(source, self.home / 'data', self.home / 'cache', self.archive)
                    for source in (previous, current)]
        wine = Path('files/lib/wine')
        self.assertEqual((old / wine / 'aarch64-unix/winepulse.so').read_bytes(), b'original pulse')
        self.assertEqual((new / wine / 'aarch64-unix/winepulse.so').read_bytes(), b'patched pulse')
        for name in ('libarm64ecfex', 'libwow64fex'):
            for rel in (f'aarch64-unix/{name}.so', f'aarch64-windows/{name}.dll'):
                self.assertEqual((new / wine / rel).read_bytes(), (current / 'fex' / rel).read_bytes())

    def test_tampered_ntdll_dll_prevents_publishing_either_half(self):
        (self.source / 'ntdll.dll').write_bytes(b'tampered')
        with mock.patch.object(bootstrap, 'extract') as extract:
            with self.assertRaisesRegex(ValueError, 'ntdll.dll'):
                bootstrap.prepare(self.source, self.home / 'data', self.home / 'cache', self.archive)
            extract.assert_not_called()
        self.assertFalse((self.home / 'data/aurora-proton' / self.source.name).exists())

    def test_tampered_packaged_winepulse_is_rejected_before_extraction(self):
        (self.source / 'winepulse.so').write_bytes(b'tampered')
        with mock.patch.object(bootstrap, 'extract') as extract:
            with self.assertRaisesRegex(ValueError, 'winepulse.so'):
                bootstrap.prepare(self.source, self.home / 'data', self.home / 'cache', self.archive)
            extract.assert_not_called()

    def test_tampered_packaged_win32u_is_rejected_before_extraction(self):
        (self.source / 'win32u.so').write_bytes(b'tampered')
        with mock.patch.object(bootstrap, 'extract') as extract:
            with self.assertRaisesRegex(ValueError, 'win32u.so'):
                bootstrap.prepare(self.source, self.home / 'data', self.home / 'cache', self.archive)
            extract.assert_not_called()

    def test_dxvk_replacement_only_changes_the_selected_architecture(self):
        rel = 'dxvk/aarch64-windows/d3d11.dll'
        dll = self.source / rel
        dll.parent.mkdir(parents=True)
        dll.write_bytes(b'patched arm')
        path = self.source / 'manifest.json'
        manifest = json.loads(path.read_text())
        manifest['replacements']['files/lib/wine/' + rel] = {'source': rel, 'sha256': bootstrap.digest(dll)}
        path.write_text(json.dumps(manifest))
        result = self.run_prepare()
        self.assertEqual(result.returncode, 0, result.stderr)
        wine = Path(result.stdout.strip()) / 'files/lib/wine'
        self.assertEqual((wine / rel).read_bytes(), b'patched arm')
        self.assertEqual((wine / 'dxvk/i386-windows/d3d11.dll').read_bytes(), b'original x86')

    def test_dxvk_replacement_updates_both_arm64x_and_i386_when_listed(self):
        path = self.source / 'manifest.json'
        manifest = json.loads(path.read_text())
        for arch, payload in (('aarch64-windows', b'patched arm'), ('i386-windows', b'patched x86')):
            rel = f'dxvk/{arch}/d3d11.dll'
            dll = self.source / rel
            dll.parent.mkdir(parents=True, exist_ok=True)
            dll.write_bytes(payload)
            manifest['replacements']['files/lib/wine/' + rel] = {'source': rel, 'sha256': bootstrap.digest(dll)}
        path.write_text(json.dumps(manifest))
        result = self.run_prepare()
        self.assertEqual(result.returncode, 0, result.stderr)
        wine = Path(result.stdout.strip()) / 'files/lib/wine'
        self.assertEqual((wine / 'dxvk/aarch64-windows/d3d11.dll').read_bytes(), b'patched arm')
        self.assertEqual((wine / 'dxvk/i386-windows/d3d11.dll').read_bytes(), b'patched x86')

    def test_tampered_packaged_fex_dll_is_rejected_before_extraction(self):
        (self.source / 'fex/aarch64-windows/libarm64ecfex.dll').write_bytes(b'tampered dll')
        with mock.patch.object(bootstrap, 'extract') as extract:
            with self.assertRaisesRegex(ValueError, 'libarm64ecfex.dll'):
                bootstrap.prepare(self.source, self.home / 'data', self.home / 'cache', self.archive)
            extract.assert_not_called()
        self.assertFalse((self.home / 'data/aurora-proton' / self.source.name).exists())

    def test_tampered_packaged_vkd3d_dll_is_rejected_before_extraction(self):
        (self.source / 'vkd3d-proton/aarch64-windows/d3d12core.dll').write_bytes(b'tampered vkd3d')
        with mock.patch.object(bootstrap, 'extract') as extract:
            with self.assertRaisesRegex(ValueError, 'd3d12core.dll'):
                bootstrap.prepare(self.source, self.home / 'data', self.home / 'cache', self.archive)
            extract.assert_not_called()
        self.assertFalse((self.home / 'data/aurora-proton' / self.source.name).exists())

    def test_legacy_ntdll_only_manifest_still_prepares_for_rollback(self):
        legacy = self.revision('Aurora-Proton11-9-1.fc44', with_fex=False)
        self.current.unlink()
        self.current.symlink_to(legacy)
        result = self.run_prepare()
        self.assertEqual(result.returncode, 0, result.stderr)
        target = Path(result.stdout.strip())
        self.assertEqual((target / 'files/lib/wine/aarch64-unix/ntdll.so').read_bytes(), b'patched fixture')
        self.assertEqual((target / 'files/lib/wine/aarch64-windows/ntdll.dll').read_bytes(), b'original pe')
        self.assertEqual((target / 'files/lib/wine/aarch64-unix/win32u.so').read_bytes(), b'original win32u')
        self.assertEqual((target / 'files/lib/wine/aarch64-windows/libarm64ecfex.dll').read_bytes(), b'orig ec dll')

    def test_distro_revision_change_keeps_old_copy_and_uses_new_payload(self):
        old = Path(self.run_prepare().stdout.strip())
        (old / 'user_settings.py').write_text('personal settings')
        newer = self.revision('Aurora-Proton11-9-3.fc44')
        self.current.unlink()
        self.current.symlink_to(newer)
        result = self.run_prepare()
        self.assertEqual(result.returncode, 0, result.stderr)
        new = Path(result.stdout.strip())
        self.assertNotEqual(old, new)
        self.assertEqual(new.name, newer.name)
        self.assertEqual((old / 'user_settings.py').read_text(), 'personal settings')
        self.assertFalse((new / 'user_settings.py').exists())

    def upgrade_and_remove_old_revision(self):
        old = Path(self.run_prepare().stdout.strip())
        newer = self.revision('Aurora-Proton11-9-3.fc44')
        self.current.unlink()
        self.current.symlink_to(newer)
        shutil.rmtree(self.source)  # the RPM upgrade removed the old revision
        return old

    def launch(self):
        result = self.run_environment()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('failed', result.stderr)
        return Path(result.stdout)

    def test_launcher_prunes_copy_of_removed_revision_and_moves_settings(self):
        old = self.upgrade_and_remove_old_revision()
        (old / 'user_settings.py').write_text('personal settings')
        unmanaged = self.home / 'data/aurora-proton/my-own-tool'
        unmanaged.mkdir()
        new = self.launch()
        self.assertFalse(old.exists())
        self.assertEqual((new / 'user_settings.py').read_text(), 'personal settings')
        self.assertTrue(unmanaged.is_dir())

    def test_launcher_without_a_use_lease_exports_no_tool(self):
        lease = self.home / 'data/aurora-proton/.use.lease'
        lease.mkdir(parents=True)  # cannot be opened as the lease file
        result = self.run_environment()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'absent')
        self.assertIn('Continuing without Aurora Proton.', result.stderr)
        self.assertEqual(sorted(p.name for p in lease.parent.iterdir()), ['.use.lease'])

    def test_launcher_without_flock_exports_no_tool(self):
        bin = self.root / 'no-flock-bin'
        bin.mkdir()
        for tool in ('bash', 'readlink', 'mkdir', 'python3', 'mv', 'cat'):
            (bin / tool).symlink_to(shutil.which(tool))
        result = self.run_environment(PATH=str(bin))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'absent')
        self.assertIn('Continuing without Aurora Proton.', result.stderr)
        self.assertFalse((self.home / 'data/aurora-proton' / self.source.name).exists())

    def test_direct_preparation_without_a_lease_never_prunes(self):
        old = self.upgrade_and_remove_old_revision()
        self.assertEqual(self.run_prepare().returncode, 0)
        self.assertTrue(old.is_dir())

    def assert_kept_while(self, old, command, **options):
        busy = subprocess.Popen(command, stdout=subprocess.DEVNULL, **options)
        self.addCleanup(busy.kill)
        time.sleep(0.3)
        self.launch()
        self.assertTrue(old.is_dir())
        busy.kill()
        busy.wait()
        self.launch()
        self.assertFalse(old.exists())

    def test_copy_is_kept_while_another_session_holds_the_use_lease(self):
        # A Steam session started by the launcher holds the shared lease from
        # before preparation until it exits, even when it never touches the copy.
        old = self.upgrade_and_remove_old_revision()
        lease = self.home / 'data/aurora-proton/.use.lease'
        self.assert_kept_while(old, ['flock', '-s', '-o', str(lease), 'sleep', '30'], cwd=self.root)

    def test_copy_is_kept_while_a_process_works_inside_it(self):
        old = self.upgrade_and_remove_old_revision()
        self.assert_kept_while(old, ['sleep', '30'], cwd=old)

    def test_paths_with_colon_and_equals_are_compared_literally(self):
        self.env['XDG_DATA_HOME'] = str(self.home / 'da:ta=x')
        old = self.upgrade_and_remove_old_revision()
        self.assertIn(':', str(old))
        self.assert_kept_while(old, ['sleep', '30'], cwd=old)

    def test_copy_is_kept_while_an_interpreter_runs_its_script(self):
        old = self.upgrade_and_remove_old_revision()
        (old / 'proton').write_text('import time\ntime.sleep(30)\n')
        self.assert_kept_while(old, [sys.executable, str(old / 'proton')], cwd=self.root)

    def test_copy_is_kept_while_steam_has_it_in_its_tool_path(self):
        old = self.upgrade_and_remove_old_revision()
        env = {**os.environ, 'STEAM_EXTRA_COMPAT_TOOLS_PATHS': f'/elsewhere:{old}'}
        self.assert_kept_while(old, ['sleep', '30'], cwd=self.root, env=env)

    def test_unreadable_proc_entry_does_not_skip_the_others(self):
        old = self.root / 'old copy'
        old.mkdir()
        env = {**os.environ, 'STEAM_EXTRA_COMPAT_TOOLS_PATHS': str(old)}
        busy = subprocess.Popen(['sleep', '30'], cwd=self.root, env=env)
        self.addCleanup(busy.kill)
        time.sleep(0.2)
        real = os.readlink
        def readlink(path, *args, **kwargs):
            if str(path).endswith(('/exe', '/cwd')):
                raise PermissionError(path)
            return real(path, *args, **kwargs)
        with mock.patch.object(bootstrap.os, 'readlink', side_effect=readlink):
            self.assertTrue(bootstrap.in_use(old))

    def test_unmanaged_existing_target_is_not_overwritten(self):
        target = self.home / 'data/aurora-proton' / self.source.name
        target.mkdir(parents=True)
        (target / 'personal').write_text('preserve')
        result = self.run_prepare()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(list(target.iterdir()), [target / 'personal'])
        self.assertEqual((target / 'personal').read_text(), 'preserve')

    def test_nonempty_custom_paths_and_optout_do_not_prepare_default(self):
        custom = '/home/owner/my tool:/home/owner/another tool'
        result = self.run_environment(STEAM_EXTRA_COMPAT_TOOLS_PATHS=custom)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, custom)
        result = self.run_environment(AURORA_STEAM_PROTON='0')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'absent')
        self.assertFalse((self.home / 'data').exists())

    def test_preparation_failure_does_not_stop_the_launcher(self):
        target = self.home / 'data/aurora-proton' / self.source.name
        target.mkdir(parents=True)
        (target / 'personal').write_text('preserve')
        result = self.run_environment()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'absent')
        self.assertIn('Continuing without Aurora Proton.', result.stderr)
        self.assertEqual((target / 'personal').read_text(), 'preserve')

    def test_absent_optional_package_starts_quietly_without_tool(self):
        self.current.unlink()
        result = self.run_environment()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'absent')
        self.assertEqual(result.stderr, '')
        self.assertFalse((self.home / 'data').exists())

    def test_steam_recommends_aurora_proton_instead_of_requiring_it(self):
        spec = (ROOT / 'packages/aurora-steam-native/aurora-steam-native.spec').read_text()
        self.assertRegex(spec, r'(?m)^Recommends: aurora-proton$')
        self.assertNotRegex(spec, r'(?m)^Requires:.*aurora-proton')

    def test_steam_brings_the_controller_rules(self):
        spec = (ROOT / 'packages/aurora-steam-native/aurora-steam-native.spec').read_text()
        steam = spec.split('%package -n steam\n', 1)[1].split('%description -n steam\n', 1)[0]
        self.assertRegex(steam, r'(?m)^Requires: steam-devices$')
        # The rule for /dev/uinput takes effect at install, not at the next boot,
        # and never on the host of an image build.
        self.assertRegex(steam, r'(?m)^Requires\(post\): steam-devices kmod ')
        post = spec.split('%post -n steam\n', 1)[1].split('\n%files', 1)[0]
        guard = 'if [ -S /run/udev/control ] && ! systemd-detect-virt -q --chroot; then'
        steps = [post.index(step) for step in (guard, 'udevadm control --reload', 'modprobe -q uinput',
                                               'udevadm trigger --sysname-match=uinput')]
        self.assertEqual(steps, sorted(steps))

    def test_empty_custom_paths_prepare_the_default(self):
        result = self.run_environment(STEAM_EXTRA_COMPAT_TOOLS_PATHS='')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(Path(result.stdout).name, self.source.name)
        self.assertTrue(Path(result.stdout).is_dir())

    def test_empty_xdg_directory_variables_use_home_defaults(self):
        self.env.update(XDG_DATA_HOME='', XDG_CACHE_HOME='')
        result = self.run_prepare()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(Path(result.stdout.strip()), self.home / '.local/share/aurora-proton' / self.source.name)

    def test_tampered_offline_archive_is_rejected_before_extraction(self):
        self.archive.write_bytes(self.archive.read_bytes() + b'tampered')
        with mock.patch.object(bootstrap, 'extract') as extract:
            with self.assertRaisesRegex(ValueError, 'pinned SHA256'):
                bootstrap.prepare(self.source, self.home / 'data', self.home / 'cache', self.archive)
            extract.assert_not_called()
        self.assertFalse((self.home / 'data/aurora-proton' / self.source.name).exists())

    def test_bad_arm64x_inventory_cannot_publish_a_tool(self):
        shutil.copyfile(ROOT / 'packages/aurora-proton/arm64x.py', self.source / 'arm64x.py')
        path = self.source / 'manifest.json'
        manifest = json.loads(path.read_text())
        manifest.update(schema=2, arm64x={})
        path.write_text(json.dumps(manifest))
        result = self.run_prepare()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('ARM64X inventory', result.stderr)
        parent = self.home / 'data/aurora-proton'
        self.assertFalse((parent / self.source.name).exists())
        self.assertEqual(list(parent.glob('.install.*')), [])

    def test_interrupted_extraction_does_not_publish_and_can_retry(self):
        def interrupted(archive, directory, root):
            (directory / 'partial').write_bytes(b'partial')
            raise OSError('interrupted extraction')
        with mock.patch.object(bootstrap, 'extract', side_effect=interrupted):
            with self.assertRaisesRegex(OSError, 'interrupted extraction'):
                bootstrap.prepare(self.source, self.home / 'data', self.home / 'cache', self.archive)
        parent = self.home / 'data/aurora-proton'
        self.assertFalse((parent / self.source.name).exists())
        self.assertEqual(list(parent.glob('.install.*')), [])
        self.assertEqual(self.run_prepare().returncode, 0)

    def test_unsafe_archive_links_cannot_write_outside_staging(self):
        malicious = self.root / 'unsafe.tar.gz'
        with tarfile.open(malicious, 'w:gz') as archive:
            link = tarfile.TarInfo('GE-Proton11-9-aarch64/escape')
            link.type, link.linkname = tarfile.SYMTYPE, str(self.home)
            archive.addfile(link)
            member = tarfile.TarInfo('GE-Proton11-9-aarch64/escape/should-not-exist')
            member.size = 3
            archive.addfile(member, io.BytesIO(b'bad'))
        with self.assertRaises(tarfile.FilterError):
            bootstrap.extract(malicious, self.root / 'staging', 'GE-Proton11-9-aarch64')
        self.assertFalse((self.home / 'should-not-exist').exists())

    def test_fixture_progress_stays_in_the_terminal(self):
        for env in (os.environ, self.env):
            with (self.subTest(launcher=env is self.env),
                  mock.patch.dict(os.environ, env, clear=True),
                  mock.patch.object(bootstrap.sys, 'stderr', io.StringIO()) as stderr,
                  mock.patch.object(bootstrap.subprocess, 'run') as notify):
                bootstrap.report_progress('Preparing Aurora Proton')
                notify.assert_not_called()
                self.assertIn('Preparing Aurora Proton', stderr.getvalue())

    def test_desktop_notification_failure_keeps_terminal_progress(self):
        stderr = io.StringIO()
        with (mock.patch.dict(os.environ, {'WAYLAND_DISPLAY': 'wayland-fixture'}, clear=True),
              mock.patch.object(bootstrap.sys, 'stderr', stderr),
              mock.patch.object(bootstrap.subprocess, 'run', side_effect=FileNotFoundError) as notify):
            bootstrap.report_progress('Preparing Aurora Proton')
        self.assertIn('Preparing Aurora Proton', stderr.getvalue())
        self.assertEqual(notify.call_args.args[0],
                         ['notify-send', 'Aurora Proton', 'Preparing Aurora Proton'])

    def test_failed_tampered_truncated_and_oversized_downloads_do_not_publish_cache(self):
        manifest = json.loads((self.source / 'manifest.json').read_text())
        content = self.archive.read_bytes()
        bad_bodies = [content[:-1], content + b'extra', b'x' * len(content)]
        for index, body in enumerate(bad_bodies):
            cache = self.root / f'cache-{index}'
            with mock.patch.object(bootstrap.urllib.request, 'urlopen', return_value=io.BytesIO(body)):
                with self.assertRaises(ValueError):
                    bootstrap.verified_archive(manifest, cache)
            self.assertEqual(list(cache.iterdir()), [])
        cache = self.root / 'failed-download'
        with mock.patch.object(bootstrap.urllib.request, 'urlopen', side_effect=OSError('network failed')):
            with self.assertRaisesRegex(OSError, 'network failed'):
                bootstrap.verified_archive(manifest, cache)
        self.assertEqual(list(cache.iterdir()), [])
        with mock.patch.object(bootstrap.urllib.request, 'urlopen', return_value=io.BytesIO(content)):
            archive = bootstrap.verified_archive(manifest, cache)
        self.assertEqual(bootstrap.digest(archive), manifest['archive_sha256'])

    def test_corrupt_cached_archive_is_replaced_only_by_verified_download(self):
        manifest = json.loads((self.source / 'manifest.json').read_text())
        cache = self.root / 'corrupt-cache'
        cache.mkdir()
        archive = cache / (manifest['archive_sha256'] + '.tar.gz')
        archive.write_bytes(b'corrupt cache')
        with mock.patch.object(bootstrap.urllib.request, 'urlopen', return_value=io.BytesIO(b'bad')):
            with self.assertRaises(ValueError):
                bootstrap.verified_archive(manifest, cache)
        self.assertEqual(archive.read_bytes(), b'corrupt cache')
        self.assertEqual(list(cache.iterdir()), [archive])
        with mock.patch.object(bootstrap.urllib.request, 'urlopen',
                               return_value=io.BytesIO(self.archive.read_bytes())):
            self.assertEqual(bootstrap.verified_archive(manifest, cache), archive)
        self.assertEqual(bootstrap.digest(archive), manifest['archive_sha256'])

    def test_simultaneous_steam_and_play_preparation_is_safe(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: self.run_prepare(), range(2)))
        for result in results:
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(results[0].stdout, results[1].stdout)
        self.assertEqual(list((self.home / 'data/aurora-proton').glob('.install.*')), [])

    def public_launcher(self, name):
        (self.lib / 'bin').mkdir(exist_ok=True)
        reporter = ('#!' + sys.executable + '\nimport json,os,sys,shutil\n'
                    'print(json.dumps({"compat":os.environ.get("STEAM_EXTRA_COMPAT_TOOLS_PATHS"),'
                    '"system":os.environ.get("AURORA_SYSTEM_LAUNCHERS"),'
                    '"launcher":os.environ.get("AURORA_STEAM_LAUNCHER"),'
                    '"runtime_launcher":shutil.which("steam-runtime-launcher-service"),"argv":sys.argv[1:]}))\n')
        for entry in ('steam-native4k', 'aurora-play'):
            executable = self.lib / 'bin' / entry
            executable.write_text(reporter)
            executable.chmod(0o755)
        shutil.copyfile(ROOT / 'packages/aurora-steam-native/proton-env', self.lib / 'proton-env')
        pages = self.root / 'userpages'
        pages.write_text('#!' + shutil.which('bash') + '\n[ "$1" = 4k ] || exit 64\nshift\nexec "$@"\n')
        pages.chmod(0o755)
        launcher = self.root / name
        launcher.write_text((ROOT / 'packages/aurora-steam-native' / name).read_text()
                            .replace('@LIBDIR@', shlex.quote(str(self.lib)))
                            .replace('@USERPAGES@', '/unavailable-userpages')
                            .replace('@USER4K_HINT@', 'fixture hint'))
        return launcher, {**self.env, 'AURORA_STEAM_ROOT': str(self.root / 'native prefix'),
                          'AURORA_USERPAGES_LAUNCHER': str(pages)}

    def test_public_steam_prepares_tool_and_passes_arguments(self):
        launcher, env = self.public_launcher('steam')
        result = subprocess.run(['bash', str(launcher), 'argument with spaces'], env=env,
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        row = json.loads(result.stdout)
        self.assertEqual(Path(row['compat']).name, self.source.name)
        self.assertEqual(row['argv'], ['argument with spaces'])

    def test_public_steam_exposes_runtime_launcher_for_default_and_custom_roots(self):
        launcher, env = self.public_launcher('steam')
        for custom in (False, True):
            with self.subTest(custom_root=custom):
                current_env = env.copy()
                if custom:
                    steam_root = Path(current_env['AURORA_STEAM_ROOT'])
                else:
                    current_env.pop('AURORA_STEAM_ROOT')
                    steam_root = self.home / '.steam/root'
                    client = steam_root / 'steamrtarm64/steam'
                    client.parent.mkdir(parents=True)
                    client.write_text('#!/bin/sh\nexit 0\n')
                    client.chmod(0o755)
                runtime = steam_root / 'steamapps/common/SteamLinuxRuntime_4-arm64/pressure-vessel/bin/steam-runtime-launcher-service'
                runtime.parent.mkdir(parents=True)
                runtime.write_text('#!/bin/sh\nexit 0\n')
                runtime.chmod(0o755)
                result = subprocess.run(['bash', str(launcher)], env=current_env, text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)['runtime_launcher'], str(runtime))

    def test_public_play_prepares_tool_and_selects_public_steam_but_help_is_inert(self):
        launcher, env = self.public_launcher('aurora-play')
        result = subprocess.run(['bash', str(launcher), '--help'], env=env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNone(json.loads(result.stdout)['compat'])
        self.assertFalse((self.home / 'data').exists())
        result = subprocess.run(['bash', str(launcher)], env=env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        row = json.loads(result.stdout)
        self.assertEqual(Path(row['compat']).name, self.source.name)
        self.assertEqual(row['launcher'], '/usr/bin/steam')


class ProtonDXVK(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('verify_proton', ROOT / 'packages/aurora-proton/verify-proton.py')
        self.verify = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.verify)
        self.wine = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.wine / 'kernel32.dll').touch()

    def check(self, **changes):
        def readobj(tool, mode, path):
            defaults = {
                '--file-headers': 'Machine: IMAGE_FILE_MACHINE_ARM64 (0xAA64)',
                '--coff-exports': 'Ordinal: 1\n  Name: Function\n  RVA: 0x1200\n'
                                  'Ordinal: 2\n  Name: \n  RVA: 0x0\n'
                                  'Ordinal: 3\n  Name: \n  RVA: 0x1204\n',
                '--coff-imports': 'Import {\n  Name: kernel32.dll\n  Symbol: Function (1)\n}',
            }
            if path == 'built/d3d9.dll':
                defaults.update(changes)
            return defaults[mode]

        with mock.patch.object(self.verify, 'output', side_effect=readobj), mock.patch('builtins.print'):
            self.verify.verify_graphics('ge', 'built', self.wine, self.verify.DXVK_DLLS)

    def test_accepts_matching_interfaces_and_ignores_empty_export_slots(self):
        self.check(**{'--coff-exports': 'Ordinal: 1\n  Name: Function\n  RVA: 0x2100\n'
                                       'Ordinal: 3\n  Name: \n  RVA: 0x2104\n'})

    def test_accepts_matching_i386_machine(self):
        def readobj(tool, mode, path):
            defaults = {
                '--file-headers': 'Machine: IMAGE_FILE_MACHINE_I386 (0x14C)',
                '--coff-exports': 'Ordinal: 1\n  Name: Function\n  RVA: 0x1200\n',
                '--coff-imports': 'Import {\n  Name: kernel32.dll\n  Symbol: Function (1)\n}',
            }
            return defaults[mode]

        with mock.patch.object(self.verify, 'output', side_effect=readobj), mock.patch('builtins.print'):
            self.verify.verify_graphics('ge', 'built', self.wine, self.verify.DXVK_DLLS)

    def test_rejects_missing_ordinal_only_export(self):
        with self.assertRaisesRegex(ValueError, 'd3d9.dll PE exports differ'):
            self.check(**{'--coff-exports': 'Ordinal: 1\n  Name: Function\n  RVA: 0x2100\n'})

    def test_rejects_different_machine(self):
        with self.assertRaisesRegex(ValueError, 'machine differs'):
            self.check(**{'--file-headers': 'Machine: IMAGE_FILE_MACHINE_AMD64'})

    def test_rejects_unresolved_import(self):
        with self.assertRaisesRegex(ValueError, 'unresolved imports'):
            self.check(**{'--coff-imports': 'Import {\n  Name: kernel32.dll\n  Symbol: Missing (2)\n}'})


class ProtonSources(unittest.TestCase):
    def test_winepulse_runtime_libraries_are_required_on_minimal_installs(self):
        spec = (ROOT / 'packages/aurora-proton/aurora-proton.spec').read_text()
        requires = set(' '.join(re.findall(r'(?m)^Requires: (.+)$', spec)).split())
        for package in ('pulseaudio-libs', 'alsa-lib', 'systemd-libs'):
            self.assertIn(package + '%{?_isa}', requires)

    def test_steam_launcher_and_proton_patch_archives_match_their_own_pins(self):
        # Launcher updates can land independently of the Wine and graphics patches
        # tested with this Proton release. The tracker only advances the launcher.
        pins = json.loads((ROOT / 'sources.json').read_text())
        launcher = pins['aurora-steam-native']
        proton = pins['aurora-proton']
        patches = proton['extra_sources']['aurora-steam-native']
        for source in (launcher, patches):
            self.assertRegex(source['commit'], r'^[0-9a-f]{40}$')
            self.assertRegex(source['sha256'], r'^[0-9a-f]{64}$')
            self.assertEqual(source['source_url'],
                             f'https://codeload.github.com/aurora-silicon/aurora-steam-native/tar.gz/{source["commit"]}')
        if launcher['commit'] == patches['commit']:
            self.assertEqual(launcher['sha256'], patches['sha256'])

        steam_spec = (ROOT / 'packages/aurora-steam-native/aurora-steam-native.spec').read_text()
        self.assertIn(f'%global commit {launcher["commit"]}', steam_spec.splitlines())
        self.assertIn('Source0: aurora-steam-native-%{commit}.tar.gz', steam_spec.splitlines())
        self.assertEqual(launcher['archive_root'], f'aurora-steam-native-{launcher["commit"]}')

        proton_spec = (ROOT / 'packages/aurora-proton/aurora-proton.spec').read_text()
        self.assertEqual(patches['commit'], proton['steam_native_commit'])
        self.assertEqual(patches['archive_file'], f'aurora-steam-native-{patches["commit"]}.tar.gz')
        self.assertIn(f'Source201: {patches["archive_file"]}', proton_spec.splitlines())
        inputs = re.search(r'(?m)^VKD3D_INPUTS="([^"]+)"', proton_spec).group(1).split()
        self.assertIn(patches['archive_file'], inputs)

    def test_spec_sources_match_the_pins_and_ge_binary_is_nosource(self):
        pins = json.loads((ROOT / 'sources.json').read_text())
        pin = pins['aurora-proton']
        fex = pins['fex-emu']
        spec = (ROOT / 'packages/aurora-proton/aurora-proton.spec').read_text()
        sources = dict(re.findall(r'(?m)^Source(\d+): (\S+)$', spec))
        self.assertEqual(sources['0'], pin['archive_file'])
        self.assertRegex(spec, r'(?m)^NoSource: 0$')
        self.assertEqual(sources['12'], pin['extra_sources']['llvm-mingw']['archive_file'])
        self.assertRegex(spec, r'(?m)^NoSource: 12$')
        self.assertIs(pin['redistribute_source'], False)
        self.assertEqual(pin['fex_commit'], fex['commit'])
        self.assertEqual(pin['vkd3d_commit'], pin['extra_sources']['vkd3d-proton']['commit'])
        self.assertRegex(spec, rf'(?m)^%global fex_commit {pin["fex_commit"]}$')
        self.assertRegex(spec, rf'(?m)^%global vkd3d_commit {pin["vkd3d_commit"]}$')
        self.assertRegex(spec, rf'(?m)^%global steam_native_commit {pin["steam_native_commit"]}$')
        self.assertEqual(pin['extra_sources']['fex-emu']['commit'], fex['commit'])
        self.assertEqual(pin['extra_sources']['fex-emu']['sha256'], fex['sha256'])
        self.assertEqual(pin['extra_sources']['fex-emu']['source_url'], fex['source_url'])
        for sub_name, sub_record in fex['extra_sources'].items():
            if sub_name == 'fex-sysroot':
                continue
            self.assertEqual(pin['extra_sources'][sub_name]['commit'], sub_record['commit'], sub_name)
            self.assertEqual(pin['extra_sources'][sub_name]['sha256'], sub_record['sha256'], sub_name)
            self.assertEqual(pin['extra_sources'][sub_name]['source_url'], sub_record['source_url'], sub_name)
        pinned = {record['archive_file'] for record in pin['extra_sources'].values()}
        self.assertEqual(len(pinned), 30)
        self.assertLessEqual(pinned, set(sources.values()))
        for record in pin['extra_sources'].values():
            self.assertNotIn('redistribute_source', record)
        patch = pin['extra_sources']['restore-configure']
        vendored = ROOT / 'packages/aurora-proton' / patch['archive_file']
        self.assertEqual(hashlib.sha256(vendored.read_bytes()).hexdigest(), patch['sha256'])
        self.assertIn('https://codeload.github.com/aurora-silicon/vkd3d-proton/tar.gz/',
                      pin['extra_sources']['vkd3d-proton']['source_url'])
        macros = dict(re.findall(r'(?m)^%global (\w+) (.+)$', spec))
        self.assertNotIn('steam-native-ge11-9', pin['extra_sources'])
        self.assertNotIn('ge_ntdll_commit', macros)
        self.assertNotIn('ge_ntdll_patches', macros)
        self.assertEqual(macros['ntdll_patches'].split(), [
            'wine-arm64-yield-spin-backoff.patch',
            'wine-win32u-message-poll-yield.patch',
            'wine-share-unaligned-image-sections.patch',
            'wine-arm64-alert-futex.patch',
            'wine-arm64-alert-adaptive-spin.patch',
            'wine-arm64-slim-syscall-dispatcher.patch',
            'wine-arm64-fast-emulation-return.patch',
            'wine-ntdll-virtual-query-seqlock.patch',
            'wine-uninterrupted-section-abort.patch',
            'wine-arm64-el0-qpc.patch',
            'ge-proton11-9/wine-arm64-futex-queue-fast-wake.patch',
            'wine-ntdll-unwind-seqlock-cache.patch',
            'ge-proton11-9/wine-ntdll-srwlock-shared-waiters.patch',
            'ge-proton11-9/wine-ntdll-futex-queue-ttas-hash.patch',
            'ge-proton11-9/wine-ntdll-sync-cache-contention.patch',
        ])
        self.assertIn('https://codeload.github.com/aurora-silicon/dxvk/tar.gz/',
                      pin['extra_sources']['dxvk']['source_url'])
        self.assertEqual(macros['dxvk_commit'], pin['extra_sources']['dxvk']['commit'])
        self.assertEqual(macros['dxvk_arches'].split(), ['aarch64-windows', 'i386-windows'])
        self.assertNotIn('dxvk_patches', macros)
        self.assertIn('DXVK_PATCHES=""', spec)
        self.assertEqual(len(macros['ge_dxvk_patches'].split()), 7)
        self.assertEqual(sources['16'], 'dxvk-win32.txt')
        verify_spec = importlib.util.spec_from_file_location('verify_proton', vendored.with_name('verify-proton.py'))
        verify = importlib.util.module_from_spec(verify_spec)
        verify_spec.loader.exec_module(verify)
        self.assertCountEqual(macros['dxvk_dlls'].split(), [name + '.dll' for name in verify.DXVK_DLLS])
        self.assertIn('Requires: mesa-aurora-vulkan-drivers%{?_isa} >= 27.0.0-8', spec)
        self.assertIn('Requires: mesa-aurora-vulkan-drivers%{?_isa} >= 1:27.0.0-8', spec)

    def test_spec_installs_no_ge_release_files(self):
        spec = (ROOT / 'packages/aurora-proton/aurora-proton.spec').read_text()
        install = spec[spec.index('%install'):spec.index('%check')]
        self.assertNotIn('tar ', install)
        self.assertIn('License: LGPL-2.1-or-later AND MIT', spec)
