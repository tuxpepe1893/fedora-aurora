import datetime
import importlib.util
import json
import re
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('track_sources', ROOT / 'scripts/track-sources.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
NEW = 'c' * 40
TODAY = datetime.date(2026, 10, 23)


class PairedSourceTests(unittest.TestCase):
    def test_aura_update_preserves_identical_stage1_source(self):
        source = {'commit': 'a' * 40, 'sha256': 'b' * 64}
        nested = {'extra_sources': {'aura-stage1': source}}
        for pair in ({**source, **nested}, {**nested, **source}):
            text = json.dumps({'aura': pair}, indent=2) + '\n'
            pins = json.loads(text)
            pins['aura'].update(commit='c' * 40, sha256='d' * 64)
            updated = module.tl.edit_pins_text(text, pins)
            self.assertEqual(updated, json.dumps(pins, indent=2) + '\n')
            self.assertEqual(json.loads(updated)['aura']['extra_sources']['aura-stage1'], source)


class FedoraSpecTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name in module.RECIPES.values():
            shutil.copytree(ROOT / 'packages' / name, self.root / 'packages' / name)
        self.pins = json.loads((ROOT / 'sources.json').read_text())

    def spec(self, name):
        return (self.root / 'packages' / name / f'{name}.spec').read_text()

    def item(self, key, **extra):
        root = self.pins[key]['archive_root'].replace(self.pins[key]['commit'], NEW)
        return {'key': key, 'old': self.pins[key]['commit'], 'new': NEW, 'repository': 'aurora-silicon/x',
                'branch': 'main', 'archive_root': root, 'new_subject': 'Merge pull request #1', **extra}

    def test_guard_snapshot_increments_its_counter_and_records_exact_evr(self):
        for key in ('speakerguardd-v2', 'aurora-speaker-upgrade'):
            with self.subTest(key=key):
                item = self.item(key)
                self.assertEqual(module.tl.load_tracking(ROOT)['sources'][key]['merge'], 'manual')
                before = self.spec(key)
                version = module.tl.spec_field(before, 'Version')
                counter, _ = module.guard_snapshot_release(before, item['old'], key)
                date = datetime.date(2099, 11, 28)
                module.update_recipe(self.root, item, date)
                release = f'0.{counter + 1}.20991128git{NEW[:12]}'
                self.assertEqual(item['package_version'], f'{version}-{release}.fc44')
                self.assertIn('%global snapdate 20991128', self.spec(key))
                self.assertIn(f' - {version}-{release}\n', self.spec(key))
                self.assertTrue(any(re.fullmatch(pattern, f'packages/{key}/{key}.spec')
                                    for pattern in module.PATCH_PATHS))

    def test_aura_bumps_release_and_records_a_changelog_entry(self):
        before = int(module.tl.spec_field(self.spec('aura'), 'Release').split('%')[0])
        version = module.tl.spec_field(self.spec('aura'), 'Version')
        stage1 = self.pins['aura']['extra_sources']['aura-stage1']['commit']
        notes = module.update_recipe(self.root, self.item('aura'), TODAY)
        text = self.spec('aura')
        self.assertIn(f'%global commit {NEW}\n', text)
        self.assertIn(f'%global stage1_commit {stage1}\n', text)
        self.assertIn(f'%autosetup -N -p1 -n aura-{NEW}\n', text)
        # The owner patch stays isolated from the default Stage 2 after a refresh.
        self.assertIn('%patch -P 0 -p1\n', text)
        self.assertIn('pushd ../aura-owner\n%patch -P 1 -p1\npopd\n', text)
        self.assertEqual(int(module.tl.spec_field(text, 'Release').split('%')[0]), before + 1)
        self.assertIn(f'%changelog\n* Fri Oct 23 2026 Aurora Silicon <hey@djdev.me> - {version}-{before + 1}\n'
                      f'- Track aurora-silicon/x main at {NEW[:7]}.\n', text)
        self.assertEqual(notes, [])

    def test_additional_recipes_track_their_merged_source_with_manual_review(self):
        tracking = module.tl.load_tracking(ROOT)['sources']
        for name in ('alsa-ucm-conf-aurora', 'aurora-bless',
                     'aurora-diag', 'aurora-firstboot', 'aurora-kbd-light',
                     'aurora-neo-platform-config', 'aurora-xart', 'upower-aurora'):
            with self.subTest(name=name):
                before = module.tl.spec_field(self.spec(name), 'Release')
                number, suffix = re.fullmatch(r'(\d+)(.*)', before).groups()
                notes = module.update_recipe(self.root, self.item(name), TODAY)
                text = self.spec(name)
                self.assertEqual(tracking[name]['merge'], 'manual')
                self.assertIn(f'%global commit {NEW}\n', text)
                # Preserve the full dist macro and any downstream suffix, including .j715owner1.
                self.assertEqual(module.tl.spec_field(text, 'Release'), f'{int(number) + 1}{suffix}')
                self.assertEqual(notes, [])
                self.assertTrue(any(re.fullmatch(pattern, f'packages/{name}/{name}.spec')
                                    for pattern in module.PATCH_PATHS))

    def test_kernel_follows_the_shared_build(self):
        old = self.pins['kernel-aurora']['commit']
        for number, (krel, version) in enumerate((('7.9.0-rc1-aurora1', '7.9.0~rc1-aurora1.1.fc44'),
                                                  ('7.9.0-rc1-aurora2', '7.9.0~rc1-aurora2.1.fc44'),
                                                  ('7.9.0-aurora1', '7.9.0-aurora1.1.fc44'),
                                                  ('7.9.0-aurora10', '7.9.0-aurora10.1.fc44'))):
            with self.subTest(krel=krel):
                item = self.item('kernel-aurora', payload={'payload_release': krel})
                item.update(old=old, new=str(number) * 40)
                self.assertEqual(module.update_recipe(self.root, item, TODAY), [])
                self.assertEqual(item['package_version'], version)
                self.assertIn(f'%global krel {krel}\n', self.spec('kernel-aurora'))
                old = item['new']

    def test_mismatched_unpack_directory_needs_review(self):
        item = self.item('mesa-aurora', version=self.pins['mesa-aurora']['version'])
        item['archive_root'] = 'unexpected-root-' + NEW
        module.update_recipe(self.root, item, TODAY)
        self.assertTrue(item.get('needs_review'))

    def test_mesa_keeps_its_numeric_version(self):
        version = self.pins['mesa-aurora']['version']
        item = self.item('mesa-aurora', version=version, upstream_version=f'{version}-devel')
        module.update_recipe(self.root, item, TODAY)
        self.assertEqual(module.tl.spec_field(self.spec('mesa-aurora'), 'Version'), version)

    def test_mesa_moves_the_flatpak_gl_package_with_it(self):
        name = module.FLATPAK_GL
        shutil.copytree(ROOT / 'packages' / name, self.root / 'packages' / name)
        version = self.pins['mesa-aurora']['version']
        module.update_recipe(self.root, self.item('mesa-aurora', version=version), TODAY)
        host, gl = self.spec('mesa-aurora'), self.spec(name)
        self.assertIn(f'%{{!?commit:%global commit {NEW}}}\n', gl)
        self.assertIn('%{!?host_version:%global host_version '
                      + module.tl.spec_field(host, 'Version') + '}\n', gl)
        self.assertIn('%{!?host_release:%global host_release '
                      + module.tl.spec_field(host, 'Release') + '}\n', gl)
        self.assertTrue(any(re.fullmatch(pattern, f'packages/{name}/{name}.spec')
                            for pattern in module.PATCH_PATHS))

    def test_mesa_dispatch_builds_the_lockstep_packages(self):
        requested = module.ci_inputs(['aura', 'mesa-aurora'])['rpms.yml']['packages'].split()
        self.assertEqual(requested, ['aura', module.FLATPAK_GL, 'mesa-aurora', module.GUEST])
        self.assertEqual(module.ci_inputs(['aura'])['rpms.yml']['packages'], 'aura')

    def test_mesa_moves_its_fedora45_overlays_with_it(self):
        name = module.GUEST
        shutil.copytree(ROOT / 'packages' / name, self.root / 'packages' / name)
        shutil.copy(ROOT / 'sources.json', self.root / 'sources.json')
        version = self.pins['mesa-aurora']['version']
        module.update_recipe(self.root, self.item('mesa-aurora', version=version), TODAY)
        host = self.spec('mesa-aurora')
        overlay = (self.root / 'packages/mesa-aurora/f45/mesa-aurora.spec').read_text()
        guest = (self.root / 'packages' / name / 'f45' / f'{name}.spec').read_text()
        self.assertIn(f'%global commit {NEW}\n', overlay)
        self.assertEqual(module.tl.spec_field(overlay, 'Version'), version)
        self.assertEqual(module.tl.spec_field(overlay, 'Release'), module.tl.spec_field(host, 'Release'))
        self.assertRegex(overlay, r'(?m)^Epoch: 1$')
        release = module.tl.spec_field(host, 'Release').split('%')[0]
        self.assertIn(f'%changelog\n* Fri Oct 23 2026 Aurora Silicon <hey@djdev.me> - 1:{version}-{release}\n', overlay)
        self.assertIn(f'%{{!?commit:%global commit {NEW}}}\n', guest)
        self.assertIn('%{!?host_release:%global host_release ' + module.tl.spec_field(host, 'Release') + '}\n', guest)
        for path in ('packages/mesa-aurora/f45/mesa-aurora.spec', f'packages/{name}/f45/{name}.spec'):
            self.assertTrue(any(re.fullmatch(pattern, path) for pattern in module.PATCH_PATHS))

    def test_a_release_label_is_dropped_when_the_pin_moves(self):
        spec = self.root / 'packages/aura/aura.spec'
        head, marker, history = spec.read_text().partition('\n%changelog\n')
        head = head.replace('Name: aura\n', '# Tagged release.\n%global release_tag 9.9.9\nName: aura\n', 1)
        spec.write_text(head + marker + history)
        module.update_recipe(self.root, self.item('aura'), TODAY)
        text = self.spec('aura')
        self.assertNotIn('%global release_tag', text)
        self.assertNotIn('# Tagged release.', text)
        self.assertIn('Name: aura\n', text)
        self.assertIn('%{?release_tag:AURA_VERSION_TAG=%{release_tag}}', text)

    def test_aura_is_updated_by_hand_only_while_it_is_patched(self):
        # Moving the pin drops release_tag, and a patched Stage 2 needs one.
        entry = module.tl.load_tracking(ROOT)['sources']['aura']
        patched = re.search(r'^Patch\d+:', self.spec('aura'), re.M)
        self.assertEqual('manual_update_reason' in entry, patched is not None)

    def test_changelog_history_is_never_rewritten(self):
        spec = self.root / 'packages/aura/aura.spec'
        old = self.pins['aura']['commit']
        spec.write_text(spec.read_text() + f'- Earlier entry naming {old[:7]}.\n')
        module.update_recipe(self.root, self.item('aura'), TODAY)
        self.assertIn(f'- Earlier entry naming {old[:7]}.\n', spec.read_text())

    def test_a_lower_version_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'would not upgrade'):
            module.update_recipe(self.root, self.item('kernel-aurora', payload={'payload_release': '1.0.0-aurora1'}), TODAY)

    def test_tracked_sources_have_specs(self):
        tracking = json.loads((ROOT / 'tracking.json').read_text())
        self.assertEqual(set(tracking['sources']), set(module.RECIPES))


class FexSourceTests(unittest.TestCase):
    def test_fex_source_needs_a_manual_proton_release(self):
        sources = module.tl.load_tracking(ROOT)['sources']
        pins = module.tl.load_pins(ROOT)
        steam = 'aurora-steam-native'
        tracking = {'sources': {key: sources[key] for key in ('fex-emu', steam)}}
        self.assertEqual(pins['fex-emu']['commit'], pins['aurora-proton']['fex_commit'])
        for state in ('ahead', 'diverged'):
            with self.subTest(state=state):
                items = module.tl.plan(ROOT, tracking, pins,
                                       lambda *_: {'sha': NEW, 'date': '', 'subject': ''},
                                       lambda *_, **kw: {'status': state})
                host = next(item for item in items if item['key'] == 'fex-emu')
                self.assertEqual(host['status'], 'manual-update-required')
                self.assertEqual(host['new'], NEW)
                self.assertEqual(bool(host.get('rewritten')), state == 'diverged')
                self.assertEqual([x['key'] for x in items if x['status'] == 'update'], [steam])
                auto, reasons = module.tl.merge_decision([host], None)
                self.assertFalse(auto)
                summary = module.tl.summary_markdown('example/repo', [host], None, auto, reasons, [])
                self.assertIn('aurora-proton', summary)
                self.assertIn(NEW[:12], summary)

    def test_current_fex_pin_does_not_hold_other_updates(self):
        entry = module.tl.load_tracking(ROOT)['sources']['fex-emu']
        pins = module.tl.load_pins(ROOT)
        tip = {'sha': pins['fex-emu']['commit'], 'date': '', 'subject': ''}
        items = module.tl.plan(ROOT, {'sources': {'fex-emu': entry}}, pins, lambda *_: tip)
        self.assertEqual(items[0]['status'], 'current')
        self.assertEqual(module.tl.merge_decision(items, None), (True, []))

    def test_tracker_takes_the_newest_released_kernel_and_no_test_build(self):
        tags = {'release-7.3.0-aurora9': 'a', 'release-7.3.0-aurora10': 'b', '7.4.0-aurora6': 'd', 'release-7.3.9': 'e'}

        def api(route, paginate=False):
            if paginate:
                self.assertTrue(route.endswith('/tags/dist-release-'), route)
                return [[{'ref': f'refs/tags/dist-{name}', 'object': {'sha': sha * 40}} for name, sha in tags.items()]]
            if '/releases/tags/' in route:
                name = f"kernel-dist-{route.rsplit('dist-release-', 1)[1]}.tar.xz"
                return {'assets': [{'name': name, 'digest': 'sha256:' + 'e' * 64, 'browser_download_url': name}]}
            return {'sha': route.rsplit('/', 1)[1], 'commit': {'committer': {'date': 'now'}, 'message': 'subject'}}

        self.assertEqual(module.tl.published_kernel('x/linux', api=api)['payload']['payload_release'], '7.3.0-aurora10')
        tags['release-7.4.0-aurora1'] = 'f'
        self.assertEqual(module.tl.published_kernel('x/linux', api=api)['sha'], 'f' * 40)

    def test_a_person_decides_about_every_new_kernel(self):
        kernels = [entry for entry in module.tl.load_tracking(ROOT)['sources'].values() if entry.get('published')]
        self.assertEqual([entry['merge'] for entry in kernels], ['manual'])


if __name__ == '__main__':
    unittest.main()
