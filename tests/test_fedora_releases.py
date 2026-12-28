"""Release isolation and frozen Fedora 44 publication output contracts."""
import contextlib
import datetime
import hashlib
import importlib.util
import io
import json
import os
import re
import tarfile
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import fedoralib
import updatelib


def module(name):
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), ROOT / f'scripts/{name}.py')
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def for_fedora(text, fedora):
    """TEXT's lines with its %if 0%{?fedora} OP N blocks resolved for FEDORA.

    Other conditionals are left unresolved: both of their branches are kept.
    """
    tests = {'==': int.__eq__, '!=': int.__ne__, '>=': int.__ge__,
             '<=': int.__le__, '>': int.__gt__, '<': int.__lt__}
    keep, stack, lines = True, [], []
    for line in text.splitlines():
        if line.startswith('%if'):
            m = re.fullmatch(r'%if\s+0%\{\?fedora\}\s*(==|!=|>=|<=|>|<)\s*(\d+)\s*', line)
            condition = tests[m.group(1)](fedora, int(m.group(2))) if m else None
            stack.append((keep, condition))
            keep = keep and condition is not False
        elif line.startswith('%else') and stack:
            outer, condition = stack[-1]
            keep = outer and condition is not True
        elif line.startswith('%endif') and stack:
            keep = stack.pop()[0]
        elif keep:
            lines.append(line)
    return '\n'.join(lines)


def plan_fixture(resolver, fedora=44):
    names = ['aurora-repos', 'mesa-aurora']
    artifacts = {fedoralib.artifact(n, f): {'id': i, 'digest': 'sha256:fixture', 'size_in_bytes': 10}
                 for f in (44, 45) for i, n in enumerate(names, start=f)}
    with patch.object(resolver, 'packages', return_value=names), \
         patch.object(resolver, 'eligible_packages', return_value=set(names)), \
         patch.object(resolver, 'changed_snapshot_recipes', return_value=set(names)), \
         patch.object(resolver.lib, 'git', return_value='1' * 40):
        args = {} if fedora == 44 else {'fedora': fedora}
        plan = resolver.resolve(ROOT, 'aurora-silicon/fedora-aurora', [{'id': 123, 'head_sha': '2' * 40}],
                                lambda run: artifacts, set(), fedoralib.prefix(fedora) + '20261101.1', **args)
    return json.dumps(plan, indent=2) + '\n'


def manifest_fixture(signer, fedora=44):
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        rpms = root / 'rpms'
        rpms.mkdir()
        (rpms / f'fixture-1-1.fc{fedora}.noarch.rpm').write_bytes(b'fixture RPM bytes')
        fingerprint = (ROOT / 'keys/fingerprint.txt').read_text().strip()

        def check_output(command, **kwargs):
            if command[0] == 'rpm':
                return f'1.fc{fedora}'
            if command[0] == 'rpmkeys' and '--list' in command:
                return f'{fingerprint.lower()} Aurora fixture public key\n'
            if command[0] == 'rpmkeys' and '--checksig' in command:
                return f'    Header OpenPGP V4 EdDSA/SHA512 signature, key fingerprint: {fingerprint.lower()}: OK\n'
            return 'fpr:::::::::' + fingerprint + ':\n'

        def run(*command, **kwargs):
            if command[0] == 'createrepo_c':
                data = root / f'site/{fedora}/testing/aarch64/repodata'
                data.mkdir()
                (data / 'repomd.xml').write_text('metadata fixture')

        argv = ['sign-repository.py', '--rpms', str(rpms), '--output', str(root / 'site'),
                '--asset-base', 'https://example.invalid/releases/testing-fixture.1']
        if fedora != 44:
            argv += ['--fedora-release', str(fedora)]
        with patch.object(sys, 'argv', argv), patch.object(signer, 'run', side_effect=run), \
             patch.object(signer.subprocess, 'check_output', side_effect=check_output), \
             patch.dict(os.environ, FEDORA_RPM_SIGNING_KEY='fixture', FEDORA_RPM_SIGNING_PASSPHRASE='fixture'), \
             contextlib.redirect_stdout(io.StringIO()):
            signer.main()
        return (root / f'site/{fedora}/testing/aarch64/manifest.json').read_text()


def pages_fixture(site):
    class FixedDateTime(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 11, 2, tzinfo=datetime.timezone.utc)

    state = updatelib.empty_channels('aurora-silicon/fedora-aurora')
    for channel in ('testing', 'stable'):
        state = updatelib.record_channel(state, channel, {'tag': 'testing-old.1'})
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        args = SimpleNamespace(repository=state['repository'], fedora_release=44, channel='testing',
                               tag='testing-new.1', min_soak_hours=0, site=str(root / 'site'),
                               work=str(root / 'work'), state_out=str(root / 'state.json'),
                               site_url='https://example.invalid', allow_downgrade=False)

        def fetch(repository, tag, channel, destination, work, home, fingerprint, release=44):
            target = destination / f'{release}/{channel}/aarch64'
            target.mkdir(parents=True)
            (target / 'repomd.fixture').write_text(tag)
            (target / 'repodata').mkdir()
            (target / 'repodata/repomd.xml').write_text('<repomd/>')
            return 'verified'

        output = io.StringIO()
        with patch.object(site.lib, 'load_channels', return_value=state), \
             patch.object(site, 'keyring', return_value=(root, 'fingerprint')), \
             patch.object(site, 'fetch_snapshot', side_effect=fetch), \
             patch.object(site, 'live_repository', return_value=None), \
             patch.object(site.lib, 'gh_api', return_value={'target_commitish': 'main', 'created_at': 'fixture'}), \
             patch.object(site.datetime, 'datetime', FixedDateTime), \
             patch.dict(os.environ, GITHUB_RUN_ID='123', GITHUB_ACTOR='fixture'), \
             contextlib.redirect_stdout(output):
            site.assemble(args)
        return {**{name: (root / 'site' / name).read_text() for name in ('index.html', 'channels.json')},
                'state.json': (root / 'state.json').read_text(), 'summary': output.getvalue()}


class ReleaseTests(unittest.TestCase):
    def test_fedora44_plan_and_manifest_are_byte_identical_to_pre_change_main(self):
        fixture = json.loads((ROOT / 'tests/fixtures/fedora44-publish.json').read_text())
        self.assertEqual(plan_fixture(module('resolve-build-runs')), fixture['plan'])
        self.assertEqual(manifest_fixture(module('sign-repository')), fixture['manifest'])
        self.assertEqual(pages_fixture(module('channel-site')), fixture['pages'])

    def test_fedora45_plan_selects_only_namespaced_artifacts_and_manifest(self):
        plan = json.loads(plan_fixture(module('resolve-build-runs'), 45))
        self.assertEqual(plan['fedora'], 45)
        self.assertEqual(plan['packages']['aurora-repos']['artifact'], 45)
        manifest = json.loads(manifest_fixture(module('sign-repository'), 45))
        self.assertEqual(manifest['fedora'], 45)
        self.assertTrue(all('.fc45.' in p['filename'] for p in manifest['packages']))

    def test_snapshot_tags_and_sequences_cannot_cross_releases(self):
        for fedora, wrong in [(44, 'testing-f45-20261102.1'), (45, 'testing-20261102.1')]:
            with self.subTest(fedora=fedora), self.assertRaises(ValueError):
                fedoralib.snapshot(wrong, fedora)
        tags = ['testing-20261102.7', 'testing-f45-20261102.99']
        self.assertEqual(updatelib.next_snapshot_tag(tags, fedoralib.prefix(44), '20261102'), 'testing-20261102.8')
        self.assertEqual(updatelib.next_snapshot_tag(tags, fedoralib.prefix(45), '20261102'), 'testing-f45-20261102.100')

    def test_fedora_44_keeps_the_kernel_series_it_was_frozen_with(self):
        old, new = (fedoralib.sources(ROOT, release)['kernel-aurora'] for release in (44, 45))
        self.assertEqual(old['version'], '7.3.0')
        self.assertNotIn('payload_release', old)
        self.assertIn('payload_release', new)
        for release, pin in ((44, old), (45, new)):
            spec = fedoralib.recipe_files(ROOT, 'kernel-aurora', release)['kernel-aurora.spec'].read_text()
            self.assertIn(f"%global commit {pin['commit']}\n", spec)
            self.assertIn(f"\nVersion: {pin['version']}\n", spec)
        # The newer recipe must not pick up anything from the older one.
        self.assertFalse([path for path in fedoralib.recipe_files(ROOT, 'kernel-aurora', 45).values()
                          if path.parent.name == 'f44'])

    def test_fedora45_uses_existing_graphics_and_mutter_sources_without_changing_44(self):
        old, new = fedoralib.sources(ROOT, 44), fedoralib.sources(ROOT, 45)
        root = json.loads((ROOT / 'sources.json').read_text())
        self.assertEqual({name for name in root if old[name] != root[name]}, {'kernel-aurora'})
        # Fedora 45 Mesa tracks the same aurora-wip pin as Fedora 44.
        self.assertEqual(new['mesa-aurora'], old['mesa-aurora'])
        self.assertEqual(new['mesa-aurora'], new['mesa-aurora-fex-guest'])
        self.assertEqual(new['mutter']['version'], '51.2')
        for name in fedoralib.package_names(ROOT):
            spec = fedoralib.recipe_files(ROOT, name, 45)[name + '.spec']
            record = new.get(name)
            archives = dict(record.get('extra_sources', {})) if record else {}
            if record:
                archives[name] = record
            fetched = {record.get('archive_file', f"{key}-{record['commit']}.tar.gz")
                       for key, record in archives.items()}
            files = fedoralib.recipe_files(ROOT, name, 45)
            if 'distgit.json' in files:
                fetched |= set(json.loads(files['distgit.json'].read_text()).get('fetch', {}))
                fetched |= set(re.findall(r'^SHA512 \(([^)]+)\) = ', files['sources'].read_text(), re.M))
            for filename in re.findall(r'^(?:Patch\d*|Source\d*):\s+([^%\s]+)$', spec.read_text(), re.M):
                if not filename.startswith(('http:', 'https:')) and filename not in fetched:
                    self.assertIn(filename, fedoralib.recipe_files(ROOT, name, 45), (name, filename))

    def test_release_identity_stays_fedora45(self):
        files = fedoralib.recipe_files(ROOT, 'aurora-release', 45)
        self.assertIn('VERSION_ID=45\n', files['os-release'].read_text())
        self.assertIn('Requires: fedora-repos(45)', files['aurora-release.spec'].read_text())
        self.assertIn('%fedora              45\n', files['macros.dist'].read_text())

    def test_secboot_excludes_updaters_that_reject_the_owner_seed(self):
        for fedora in (44, 45):
            with self.subTest(fedora=fedora):
                files = fedoralib.recipe_files(ROOT, 'aurora-firstboot', fedora)
                text = for_fedora(files['aurora-firstboot.spec'].read_text(), fedora)
                guard = 'Conflicts: update-aura < 20261124-33'
                sub = text.split('%package -n aurora-secboot', 1)[1].split('%description', 1)[0]
                self.assertIn(guard, sub.splitlines())
                self.assertEqual(text.splitlines().count(guard), 1)
                self.assertNotRegex(sub, r'(?m)^Requires:\s+.*\bupdate-aura\b')

    def test_f45_uboot_uses_the_engine_capable_compatibility_development_packages(self):
        old = fedoralib.recipe_files(ROOT, 'uboot-aurora', 44)['uboot-aurora.spec'].read_text()
        new = fedoralib.recipe_files(ROOT, 'uboot-aurora', 45)['uboot-aurora.spec'].read_text()
        self.assertIn('openssl-devel openssl-devel-engine', old)
        self.assertIn('openssl3-devel openssl3-devel-engine', new)
        self.assertEqual(old.split('%build', 1)[1].split('%changelog', 1)[0],
                         new.split('%build', 1)[1].split('%changelog', 1)[0])

    def test_f45_firmware_keeps_the_qualified_llvm22_toolchain_and_hash_checker(self):
        old = fedoralib.recipe_files(ROOT, 'avd-fw', 44)
        new = fedoralib.recipe_files(ROOT, 'avd-fw', 45)
        self.assertIn('BuildRequires: clang llvm lld ', old['avd-fw.spec'].read_text())
        self.assertIn('BuildRequires: clang22 llvm22 lld22 ', new['avd-fw.spec'].read_text())
        self.assertIn('export PATH=%{_libdir}/llvm22/bin:$PATH', new['avd-fw.spec'].read_text())
        self.assertEqual(old['check-firmware.py'].read_bytes(), new['check-firmware.py'].read_bytes())
        self.assertIn('python3 %{SOURCE1} build', new['avd-fw.spec'].read_text())

    def test_platform_core_installs_both_avd_packages_without_the_kernel(self):
        for fedora in (44, 45):
            with self.subTest(fedora=fedora):
                files = fedoralib.recipe_files(ROOT, 'aurora-platform', fedora)
                spec = files['aurora-platform.spec'].read_text()
                core = spec.split('\n%package core\n', 1)[1].split('\n%description core\n', 1)[0]
                requires = {name for value in re.findall(r'(?m)^Requires:\s+(.*)$', for_fedora(core, fedora))
                            for name in value.split()}
                self.assertIn('avd-fw', requires)
                self.assertIn('libva-v4l2-request-avd', requires)
                self.assertNotIn('kernel-aurora', requires)

    def test_qt_private_api_rebuilds(self):
        # These three recipes supply all five Aurora packages linked against
        # Qt 6.11 private symbols in Fedora 45 testing (fedora-aurora#774).
        evr = module('check-published-evr')
        for name, version, previous in (
                ('gstreamer1-plugins-good', '1.28.9', '1.fc45.aurora3'),
                ('kinfocenter', '6.8.2', '1.fc45.aurora'),
                ('kwin', '6.8.2', '3.fc45.aurora3')):
            for fedora in (44, 45):
                with self.subTest(name=name, fedora=fedora):
                    files = fedoralib.recipe_files(ROOT, name, fedora)
                    spec = files[f'{name}.spec']
                    text = for_fedora(spec.read_text(), fedora)
                    floor = r'(?m)^BuildRequires:\s+qt6-qtbase(?:-private)?-devel >= 6\.12$'
                    candidate = evr.spec_evr(spec, fedora)
                    if fedora == 44:
                        self.assertNotRegex(text, floor)
                        old = ('0', version, previous.replace('.fc45', '.fc44'))
                        self.assertGreaterEqual(evr.vercmp_evr(candidate, old), 0)
                        if name == 'kwin':
                            self.assertGreater(evr.vercmp_evr(candidate, ('0', '6.8.4', '3.fc44')), 0)
                        elif name == 'kinfocenter':
                            self.assertGreater(evr.vercmp_evr(candidate, ('0', '6.8.4', '1.fc44')), 0)
                        continue
                    self.assertRegex(text, floor)
                    self.assertGreater(evr.vercmp_evr(candidate, ('0', version, previous)), 0)
                    if name == 'gstreamer1-plugins-good':
                        self.assertGreater(evr.vercmp_evr(candidate, ('0', '1.28.10', '2.fc45')), 0)
                    elif name == 'kwin':
                        self.assertGreater(evr.vercmp_evr(candidate, ('0', '6.8.4', '3.fc45')), 0)
                    elif name == 'kinfocenter':
                        self.assertGreater(evr.vercmp_evr(candidate, ('0', '6.8.4', '2.fc45')), 0)

    def test_multimedia_recipes_outrank_fedora_updates(self):
        evr = module('check-published-evr')
        floors = (
            ('ffmpeg', 44, ('0', '8.1.4', '1.fc44')),
            ('pipewire', 44, ('0', '1.6.12', '1.fc44')),
            ('pipewire', 45, ('0', '1.6.12', '1.fc45')),
            ('gstreamer1-plugins-base', 44, ('0', '1.28.10', '1.fc44')),
            ('gstreamer1-plugins-base', 45, ('0', '1.28.10', '1.fc45')),
            ('gstreamer1-plugins-good', 44, ('0', '1.28.10', '1.fc44')),
            ('gstreamer1-plugins-good', 45, ('0', '1.28.10', '2.fc45')),
            ('gstreamer1-plugins-bad-free', 44, ('0', '1.28.10', '1.fc44')),
            ('gstreamer1-plugins-bad-free', 45, ('0', '1.28.10', '1.fc45')),
            ('ffmpeg', 45, ('0', '9.0.3', '1.fc45')),
        )
        for name, fedora, upstream in floors:
            with self.subTest(name=name, fedora=fedora):
                spec = fedoralib.recipe_files(ROOT, name, fedora)[f'{name}.spec']
                candidate = evr.spec_evr(spec, fedora)
                self.assertGreater(evr.vercmp_evr(candidate, upstream), 0)

    def test_kernel_requires_the_avd_firmware_that_fits_the_t8122_sram_window(self):
        # linux#2586 maps the T8122 (M3) CM3 SRAM at +0x90000, which only the
        # 64 KiB v4 image of avd-fw ea8ae7c8 fits; the older 0x12000-byte image
        # fails the probe (-EINVAL). Fedora 45 numbers that build 0.1-5: its
        # 0.1-4 is the older image rebuilt with LLVM 22.
        evr = module('check-published-evr')
        spec = (ROOT / 'packages/kernel-aurora/kernel-aurora.spec').read_text()
        core = spec.split('\n%package core\n', 1)[1].split('\n%description core\n', 1)[0]
        for fedora, required, older in ((44, '0.1-4', '0.1-3'), (45, '0.1-5', '0.1-4')):
            with self.subTest(fedora=fedora):
                floors = re.findall(r'(?m)^Requires: avd-fw >= (\S+)$', for_fedora(core, fedora))
                self.assertEqual(floors, [required])
                floor = ('0', *required.split('-'))
                # The build of the older image, dist tag included, stays below it.
                version, release = older.split('-')
                self.assertLess(evr.vercmp_evr(('0', version, f'{release}.fc{fedora}.aurora'), floor), 0)
                # This release's recipe builds a 64 KiB v4 image at or above it.
                files = fedoralib.recipe_files(ROOT, 'avd-fw', fedora)
                self.assertIn("('v4-t0', 0x10000, '", files['check-firmware.py'].read_text())
                self.assertGreaterEqual(evr.vercmp_evr(evr.spec_evr(files['avd-fw.spec'], fedora), floor), 0)

    def test_pages_preserve_every_channel_when_either_testing_channel_changes(self):
        site = module('channel-site')
        state = updatelib.empty_channels('aurora-silicon/fedora-aurora')
        for key, tag in [('testing', 'testing-old.1'), ('stable', 'testing-old.1'), ('45/testing', 'testing-f45-old.1'),
                         ('45/stable', 'testing-f45-old.1'), ('edge', 'edge-20261121.1'), ('45/edge', 'edge-f45-20261121.1')]:
            state = updatelib.record_channel(state, key, {'tag': tag})
        for fedora in (44, 45):
            with self.subTest(fedora=fedora), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                args = SimpleNamespace(repository=state['repository'], fedora_release=fedora, channel='testing',
                                       tag=fedoralib.prefix(fedora) + 'new.1', min_soak_hours=0,
                                       site=str(root / 'site'), work=str(root / 'work'), state_out=str(root / 'state'),
                                       site_url='https://example.invalid', allow_downgrade=False)

                def fetch(repository, tag, channel, destination, work, home, fingerprint, release=44):
                    target = destination / f'{release}/{channel}/aarch64'
                    target.mkdir(parents=True)
                    (target / 'repomd.fixture').write_text(tag)
                    (target / 'repodata').mkdir()
                    (target / 'repodata/repomd.xml').write_text('<repomd/>')
                    return 'verified'

                with patch.object(site.lib, 'load_channels', return_value=state), \
                     patch.object(site, 'keyring', return_value=(root, 'fingerprint')), \
                     patch.object(site, 'fetch_snapshot', side_effect=fetch), \
                     patch.object(site, 'live_repository', return_value=None), \
                     patch.object(site.lib, 'gh_api', return_value={'target_commitish': 'main', 'created_at': 'fixture'}), \
                     contextlib.redirect_stdout(io.StringIO()):
                    site.assemble(args)
                for key, (release, channel) in site.SLOTS.items():
                    tag = args.tag if key == site.channel_key('testing', fedora) else state['channels'][key]['tag']
                    self.assertEqual((root / f'site/{release}/{channel}/aarch64/repomd.fixture').read_text(), tag)
                result = json.loads((root / 'state').read_text())
                for key in ('stable', '45/stable'):
                    self.assertEqual(result['channels'][key], state['channels'][key])

    def test_stable_promotes_what_the_same_release_served_on_testing(self):
        site = module('channel-site')
        state = updatelib.empty_channels('aurora-silicon/fedora-aurora')
        for key, tag in (('testing', 'testing-new.1'), ('45/testing', 'testing-f45-old.1'),
                         ('45/testing', 'testing-f45-new.1')):
            state = updatelib.record_channel(state, key, {'tag': tag, 'deployed_at': '2026-12-01T00:00:00Z'})

        def fetch(repository, tag, channel, destination, work, home, fingerprint, release=44):
            target = destination / f'{release}/{channel}/aarch64'
            (target / 'repodata').mkdir(parents=True)
            (target / 'repodata/repomd.xml').write_text('<repomd/>')
            (target / 'tag').write_text(tag)
            return 'verified'

        def promote(root, tag):
            args = SimpleNamespace(repository=state['repository'], fedora_release=45, channel='stable', tag=tag,
                                   min_soak_hours=0, site=str(root / 'site'), work=str(root / 'work'),
                                   state_out=str(root / 'state'), site_url='https://example.invalid',
                                   allow_downgrade=False)
            with patch.object(site.lib, 'load_channels', return_value=state), \
                 patch.object(site, 'keyring', return_value=(root, 'fingerprint')), \
                 patch.object(site, 'fetch_snapshot', side_effect=fetch), \
                 patch.object(site, 'live_repository', return_value=None), \
                 patch.object(site.lib, 'gh_api', return_value={'target_commitish': 'main', 'created_at': 'fixture'}), \
                 contextlib.redirect_stdout(io.StringIO()):
                site.assemble(args)
            return json.loads((root / 'state').read_text())['channels']

        for asked, promoted in (('', 'testing-f45-new.1'), ('testing-f45-old.1', 'testing-f45-old.1')):
            with self.subTest(asked=asked), tempfile.TemporaryDirectory() as temporary:
                channels = promote(Path(temporary), asked)
                self.assertEqual(channels['45/stable']['tag'], promoted)
                self.assertEqual((Path(temporary) / 'site/45/stable/aarch64/tag').read_text(), promoted)
                self.assertNotIn('stable', channels)
                self.assertFalse((Path(temporary) / 'site/44/stable').exists())
        # Fedora 44's Testing snapshot was never on Fedora 45 Testing.
        for tag in ('testing-new.1', 'testing-f45-unserved.1'):
            with self.subTest(tag=tag), tempfile.TemporaryDirectory() as temporary, \
                    self.assertRaisesRegex(SystemExit, 'never been served on 45/testing'):
                promote(Path(temporary), tag)

    def test_workflows_install_and_promote_fedora_45(self):
        # publish-payload.yml takes any successful images.yml run on main and can't tell its Fedora
        # release, so a Fedora 44 image run reached the installer catalogs (19 December 2026).
        workflows = ROOT / '.github/workflows'
        images = (workflows / 'images.yml').read_text()
        choice = images.split('      fedora-release:\n', 1)[1].split('permissions:', 1)[0]
        self.assertIn("options: ['45']\n", choice)
        self.assertIn("default: '45'\n", choice)
        guard, = [line.strip() for line in images.splitlines() if line.strip().startswith('[[ $FEDORA_RELEASE ==')]
        for release, accepted in (('45', True), ('44', False), ('', False)):
            result = subprocess.run(['bash', '-ec', guard], env=dict(os.environ, FEDORA_RELEASE=release),
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode == 0, accepted, release)
        for name in ('deploy-snapshot.yml', 'publish-edge.yml', 'images.yml', 'auto-chain-rollout.yml'):
            text = (workflows / name).read_text()
            self.assertNotIn("default: '44'", text, name)
            self.assertNotIn("|| '44'", text, name)
        promote = (workflows / 'promote.yml').read_text()
        self.assertIn("      channel: stable\n      fedora-release: '45'\n", promote)

    def test_a_withdrawn_previous_snapshot_does_not_block_its_replacement(self):
        site = module('channel-site')
        state = updatelib.record_channel(updatelib.empty_channels('aurora-silicon/fedora-aurora'), 'testing',
                                         {'tag': 'testing-old.1'})

        def assemble(root, error):
            args = SimpleNamespace(repository=state['repository'], fedora_release=44, channel='testing',
                                   tag='testing-new.1', min_soak_hours=0, site=str(root / 'site'),
                                   work=str(root / 'work'), state_out=str(root / 'state'),
                                   site_url='https://example.invalid', allow_downgrade=False)

            def fetch(repository, tag, channel, destination, work, home, fingerprint, release=44):
                if tag == 'testing-old.1':
                    raise error
                target = destination / f'{release}/{channel}/aarch64'
                (target / 'repodata').mkdir(parents=True)
                (target / 'repodata/repomd.xml').write_text('<repomd/>')
                return 'verified'

            output = io.StringIO()
            with patch.object(site.lib, 'load_channels', return_value=state), \
                 patch.object(site, 'keyring', return_value=(root, 'fingerprint')), \
                 patch.object(site, 'fetch_snapshot', side_effect=fetch), \
                 patch.object(site, 'live_repository', return_value=None), \
                 patch.object(site.lib, 'gh_api', return_value={'target_commitish': 'main', 'created_at': 'fixture'}), \
                 contextlib.redirect_stdout(output):
                site.assemble(args)
            return output.getvalue()

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            printed = assemble(root, RuntimeError('gh release download testing-old.1 failed: release not found'))
            self.assertIn('::warning::testing-old.1 could not be downloaded', printed)
            self.assertTrue((root / 'site/44/testing/aarch64/repodata/repomd.xml').is_file())
            self.assertEqual(json.loads((root / 'state').read_text())['channels']['testing']['tag'], 'testing-new.1')
        for error in (ValueError('metadata is not signed'), subprocess.CalledProcessError(2, ['gpg'])):
            with self.subTest(error=error), tempfile.TemporaryDirectory() as temporary, \
                    self.assertRaises(type(error)):
                assemble(Path(temporary), error)

    def test_f45_history_does_not_evict_the_f44_promotion_history(self):
        state = updatelib.empty_channels('aurora-silicon/fedora-aurora')
        old = {'tag': 'testing-old.1', 'deployed_at': '2026-10-01T00:00:00Z'}
        state = updatelib.record_channel(state, 'testing', old, keep=1)
        for tag in ('testing-f45-first.1', 'testing-f45-second.1'):
            state = updatelib.record_channel(state, '45/testing', {'tag': tag}, keep=1)
        self.assertEqual(updatelib.served_on(state, 'testing', 'tag', old['tag']), [{'channel': 'testing', **old}])
        self.assertEqual(len(state['history']), 2)

    def test_f45_metadata_archive_is_isolated_from_44(self):
        signer = module('sign-repository')
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            repo = root / '45/testing/aarch64'
            data = repo / 'repodata'
            data.mkdir(parents=True)
            (root / 'RPM-GPG-KEY-aurora').write_bytes(b'key')
            (repo / 'manifest.json').write_bytes(b'{}')
            (data / 'primary.xml.gz').write_bytes(b'primary')
            digest = hashlib.sha256(b'primary').hexdigest()
            (data / 'repomd.xml').write_text('<repomd xmlns="http://linux.duke.edu/metadata/repo"><data>'
                f'<checksum type="sha256">{digest}</checksum><size>7</size>'
                '<location href="repodata/primary.xml.gz"/></data></repomd>')
            (data / 'repomd.xml.asc').write_bytes(b'signature')
            archive = signer.archive_metadata(root, 'testing-f45-fixture.1', 45)
            with tarfile.open(archive) as bundle:
                self.assertTrue(all(n == 'RPM-GPG-KEY-aurora' or n.startswith('45/testing/') for n in bundle.getnames()))
            with self.assertRaises(ValueError):
                signer.archive_metadata(root, 'testing-f45-fixture.2')
