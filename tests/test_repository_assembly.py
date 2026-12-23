"""Publishing a small build delta must preserve the rest of the hardware stack."""
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import shutil
import subprocess
import tarfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('assembly', ROOT / 'scripts/assemble-repository.py')
assembly = importlib.util.module_from_spec(spec)
spec.loader.exec_module(assembly)


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.base = self.root / 'base'
        self.candidates = self.root / 'candidates'
        self.base.mkdir()
        self.candidates.mkdir()
        self.rows = {}
        self.addCleanup(patch.stopall)
        patch.object(assembly, 'metadata', side_effect=lambda p: self.rows[p.name]).start()

    def rpm(self, directory, filename, name, source):
        (directory / filename).write_text(filename)
        self.rows[filename] = (name, 'aarch64', source)

    def test_deferred_recipe_keeps_all_signed_outputs_until_the_new_build(self):
        old, new, ready = 'tools-1-1.src.rpm', 'tools-1-2.src.rpm', 'other-1-2.src.rpm'
        self.rpm(self.base, 'one.rpm', 'one', old)
        self.rpm(self.base, 'two.rpm', 'two', old)
        self.rpm(self.candidates, 'fresh.rpm', 'other', ready)
        (self.base / old).write_text('previous source')
        expected = {new, ready}
        with self.assertRaises(assembly.IncompleteSnapshot):
            assembly.assemble(self.base, self.candidates, self.root / 'strict', expected)
        selected = assembly.assemble(self.base, self.candidates, self.root / 'out', expected,
                                     srpms_output=self.root / 'srpms', deferred_sources={new})
        self.assertEqual(selected, ['fresh.rpm', 'one.rpm', 'two.rpm'])
        self.assertEqual((self.root / 'srpms' / old).read_text(), 'previous source')
        self.assertEqual(expected, {new, ready})

    def test_deferred_source_cannot_be_absent_ambiguous_or_partially_replaced(self):
        new, ready = 'tools-1-3.src.rpm', 'other-1-2.src.rpm'
        self.rpm(self.candidates, 'fresh.rpm', 'other', ready)

        def assemble():
            assembly.assemble(self.base, self.candidates, self.root / 'out',
                              {new, ready}, deferred_sources={new})

        with self.assertRaises(assembly.IncompleteSnapshot):
            assemble()
        self.rpm(self.base, 'one.rpm', 'other', 'tools-1-1.src.rpm')
        with self.assertRaisesRegex(ValueError, 'overlaps'):
            assemble()
        self.rpm(self.base, 'two.rpm', 'tools', 'tools-1-2.src.rpm')
        with self.assertRaisesRegex(ValueError, 'Ambiguous'):
            assemble()

    def test_frozen_release_changes_only_the_ordered_build(self):
        # main has moved on: a newer aura, and tools is no longer a recipe.
        current = {'aura-1-3.src.rpm', 'kernel-aurora-7.3-84.src.rpm', 'mesa-2-1.src.rpm'}
        self.rpm(self.base, 'aura.rpm', 'aura', 'aura-1-2.src.rpm')
        self.rpm(self.base, 'tools.rpm', 'tools', 'tools-1-1.src.rpm')
        self.rpm(self.base, 'old-core.rpm', 'kernel-aurora-core', 'kernel-aurora-7.3-80.src.rpm')
        self.rpm(self.candidates, 'new-core.rpm', 'kernel-aurora-core', 'kernel-aurora-7.3-84.src.rpm')
        with self.assertRaises(assembly.IncompleteSnapshot):
            assembly.assemble(self.base, self.candidates, self.root / 'strict', current)
        expected = assembly.frozen_sources(self.base, self.candidates, current)
        self.assertEqual(expected, {'aura-1-2.src.rpm', 'tools-1-1.src.rpm', 'kernel-aurora-7.3-84.src.rpm'})
        self.assertEqual(assembly.assemble(self.base, self.candidates, self.root / 'out', expected),
                         ['aura.rpm', 'new-core.rpm', 'tools.rpm'])
        with self.assertRaisesRegex(ValueError, 'current recipes'):
            assembly.frozen_sources(self.base, self.candidates, {'aura-1-3.src.rpm'})

    def test_incremental_snapshot_keeps_mesa_and_retires_all_old_kernel_outputs(self):
        self.rpm(self.base, 'mesa.rpm', 'mesa-aurora', 'mesa-aurora-26.3-1.src.rpm')
        self.rpm(self.base, 'kernel-old.rpm', 'kernel-aurora-core', 'kernel-aurora-7.2.10-1.src.rpm')
        self.rpm(self.base, 'obsolete-old.rpm', 'kernel-obsolete', 'kernel-aurora-7.2.10-1.src.rpm')
        self.rpm(self.candidates, 'kernel-new.rpm', 'kernel-aurora-core', 'kernel-aurora-7.2.10-2.src.rpm')
        result = assembly.assemble(self.base, self.candidates, self.root / 'result',
                                   {'mesa-aurora-26.3-1.src.rpm', 'kernel-aurora-7.2.10-2.src.rpm'})
        self.assertEqual(result, ['kernel-new.rpm', 'mesa.rpm'])

    def test_nosource_recipe_is_never_put_in_the_binary_repository(self):
        source = 'tools-1-1.nosrc.rpm'
        self.rpm(self.candidates, 'tools.rpm', 'tools', source)
        (self.candidates / source).write_bytes(b'recipe only')
        result = assembly.assemble(None, self.candidates, self.root / 'result', {source})
        self.assertEqual(result, ['tools.rpm'])
        self.assertFalse((self.root / 'result' / source).exists())

    def test_partial_first_snapshot_is_rejected_before_writing(self):
        self.rpm(self.candidates, 'power.rpm', 'upower', 'upower-1.91.4-1.src.rpm')
        output = self.root / 'result'
        with self.assertRaisesRegex(ValueError, 'Incomplete or stale snapshot'):
            assembly.assemble(None, self.candidates, output, {'upower-1.91.4-1.src.rpm', 'kernel-aurora-7.2.10-2.src.rpm'})
        self.assertFalse(output.exists())

    def test_stale_base_kernel_cannot_satisfy_the_current_recipe(self):
        self.rpm(self.base, 'kernel-old.rpm', 'kernel-aurora-core', 'kernel-aurora-7.2.10-1.src.rpm')
        self.rpm(self.candidates, 'power.rpm', 'upower', 'upower-1.91.4-1.src.rpm')
        with self.assertRaisesRegex(ValueError, 'kernel-aurora-7.2.10-2'):
            assembly.assemble(self.base, self.candidates, self.root / 'result',
                              {'upower-1.91.4-1.src.rpm', 'kernel-aurora-7.2.10-2.src.rpm'})

    def test_device_security_requires_the_daemon_and_settings_binaries(self):
        fwupd = 'fwupd-2.1.10-1.fc45.aurora2.src.rpm'
        settings = 'gnome-control-center-51.1-1.fc45.aurora6.src.rpm'
        self.rows = {
            'tests.rpm': ('fwupd-tests', 'aarch64', fwupd),
            'daemon.rpm': ('fwupd', 'aarch64', fwupd),
            'settings.rpm': ('gnome-control-center', 'aarch64', settings),
            'filesystem.rpm': ('gnome-control-center-filesystem', 'noarch', settings),
        }
        # Each source still has at least one output when a required RPM is absent.
        for missing in ('daemon.rpm', 'settings.rpm', 'filesystem.rpm'):
            name, arch, source = self.rows[missing]
            with self.subTest(missing=name):
                candidates = self.root / name
                candidates.mkdir()
                for filename in self.rows.keys() - {missing}:
                    (candidates / filename).touch()
                output = self.root / (name + '-out')
                with self.assertRaises(assembly.MissingRequiredPackage) as raised:
                    assembly.assemble(None, candidates, output, {fwupd, settings})
                self.assertEqual(raised.exception.recipe, source.rsplit('-', 2)[0])
                self.assertIn(f'{name}.{arch}', str(raised.exception))
                self.assertFalse(output.exists())
        for filename in self.rows:
            (self.candidates / filename).touch()
        result = assembly.assemble(None, self.candidates, self.root / 'result', {fwupd, settings})
        self.assertEqual(result, sorted(self.rows))

    def test_removed_recipe_is_pruned_from_the_base_snapshot(self):
        self.rpm(self.base, 'retired.rpm', 'retired-package', 'retired-package-1-1.src.rpm')
        self.rpm(self.base, 'mesa.rpm', 'mesa-aurora', 'mesa-aurora-26.3-1.src.rpm')
        self.rpm(self.candidates, 'mesa-new.rpm', 'mesa-aurora', 'mesa-aurora-26.3-2.src.rpm')
        result = assembly.assemble(self.base, self.candidates, self.root / 'result',
                                   {'mesa-aurora-26.3-2.src.rpm'})
        self.assertEqual(result, ['mesa-new.rpm'])

    def test_same_evr_with_changed_payload_is_refused(self):
        source = 'kernel-aurora-7.3.0-61.fc45.aurora.src.rpm'
        self.rpm(self.base, 'kernel-base.rpm', 'kernel-aurora-core', source)
        self.rpm(self.candidates, 'kernel-new.rpm', 'kernel-aurora-core', source)
        (self.base / 'kernel-base.rpm').write_bytes(b'old kernel payload')
        (self.candidates / 'kernel-new.rpm').write_bytes(b'changed kernel payload')
        output = self.root / 'result'
        with self.assertRaisesRegex(assembly.UnbumpedPayloadReplacement, r'bump Release.*kernel-aurora-core\.aarch64'):
            assembly.assemble(self.base, self.candidates, output, {source})
        self.assertFalse(output.exists())

    def same_evr_rebuild(self, extra_candidate=False):
        source = 'kwin-6.8.2-3.fc44.aurora3.src.rpm'
        srpms = self.root / 'srpms'
        srpms.mkdir()
        (srpms / source).write_text('candidate source rpm')
        (self.base / source).write_text('served source rpm')
        self.rpm(self.base, 'kwin-base.rpm', 'kwin', source)
        self.rpm(self.base, 'kwin-libs-base.rpm', 'kwin-libs', source)
        self.rpm(self.candidates, 'kwin-new.rpm', 'kwin', source)
        self.rpm(self.candidates, 'kwin-libs-new.rpm', 'kwin-libs', source)
        if extra_candidate:
            self.rpm(self.candidates, 'kwin-extra-new.rpm', 'kwin-extra', source)
        return source

    def test_same_evr_rebuild_of_the_same_source_carries_the_served_rpms_forward(self):
        source = self.same_evr_rebuild()
        patch.object(assembly, 'source_identity', return_value='same build').start()
        result = assembly.assemble(self.base, self.candidates, self.root / 'result', {source})
        self.assertEqual(result, ['kwin-base.rpm', 'kwin-libs-base.rpm'])
        self.assertEqual((self.root / 'result/kwin-base.rpm').read_text(), 'kwin-base.rpm')

    def test_same_evr_rebuild_of_a_changed_source_is_still_refused(self):
        source = self.same_evr_rebuild()
        patch.object(assembly, 'source_identity', side_effect=lambda path: path.read_text()).start()
        output = self.root / 'result'
        with self.assertRaisesRegex(assembly.UnbumpedPayloadReplacement, r'bump Release.*kwin\.aarch64'):
            assembly.assemble(self.base, self.candidates, output, {source})
        self.assertFalse(output.exists())

    def test_unreadable_source_rpm_is_never_carried_forward(self):
        source = self.same_evr_rebuild()
        patch.object(assembly, 'source_identity', return_value=None).start()
        with self.assertRaises(assembly.UnbumpedPayloadReplacement):
            assembly.assemble(self.base, self.candidates, self.root / 'result', {source})

    def test_carry_forward_needs_the_same_binary_packages(self):
        source = self.same_evr_rebuild(extra_candidate=True)
        patch.object(assembly, 'source_identity', return_value='same build').start()
        with self.assertRaisesRegex(assembly.UnbumpedPayloadReplacement, r'kwin\.aarch64'):
            assembly.assemble(self.base, self.candidates, self.root / 'result', {source})

    def test_same_evr_with_identical_payload_keeps_authenticated_base(self):
        source = 'mesa-aurora-27.0-5.fc45.aurora.src.rpm'
        self.rpm(self.base, 'mesa-base.rpm', 'mesa-aurora', source)
        self.rpm(self.candidates, 'mesa-rebuilt.rpm', 'mesa-aurora', source)
        (self.base / 'mesa-base.rpm').write_bytes(b'identical payload bytes')
        (self.candidates / 'mesa-rebuilt.rpm').write_bytes(b'identical payload bytes')
        output = self.root / 'result'
        result = assembly.assemble(self.base, self.candidates, output, {source})
        self.assertEqual(result, ['mesa-base.rpm'])

    def test_bumped_evr_with_changed_payload_is_accepted(self):
        old_source = 'kernel-aurora-7.3.0-61.fc45.aurora.src.rpm'
        new_source = 'kernel-aurora-7.3.0-62.fc45.aurora.src.rpm'
        self.rpm(self.base, 'kernel-61.rpm', 'kernel-aurora-core', old_source)
        self.rpm(self.candidates, 'kernel-62.rpm', 'kernel-aurora-core', new_source)
        (self.base / 'kernel-61.rpm').write_bytes(b'old kernel payload')
        (self.candidates / 'kernel-62.rpm').write_bytes(b'new kernel payload')
        result = assembly.assemble(self.base, self.candidates, self.root / 'result', {new_source})
        self.assertEqual(result, ['kernel-62.rpm'])

    def test_same_evr_owner_group_flag_and_scriptlet_mutations_refused(self):
        source = 'demo-1.0-1.fc45.src.rpm'
        self.rpm(self.base, 'demo-base.rpm', 'demo', source)
        self.rpm(self.candidates, 'demo-new.rpm', 'demo', source)
        base_path = self.base / 'demo-base.rpm'
        cand_path = self.candidates / 'demo-new.rpm'
        base_manifest = (
            'F\t/usr/share/demo/item\tabc123\t33188\t\troot\troot\t0\t\n'
            'POSTIN\x1f:\x1f/bin/sh\x1e'
        )
        variants = {
            'owner': base_manifest.replace('\troot\troot\t0', '\tnobody\troot\t0'),
            'group': base_manifest.replace('\troot\troot\t0', '\troot\tnobody\t0'),
            'flags': base_manifest.replace('\troot\troot\t0', '\troot\troot\t2'),
            'postin': base_manifest.replace('POSTIN\x1f:', 'POSTIN\x1ftrue'),
        }
        for label, mutated in variants.items():
            with self.subTest(variant=label):
                output = self.root / f'result-{label}'
                with patch.object(
                    assembly.subprocess,
                    'check_output',
                    side_effect=lambda cmd, **kw: base_manifest if cmd[-1] == str(base_path) else mutated,
                ):
                    with self.assertRaisesRegex(assembly.UnbumpedPayloadReplacement, r'bump Release.*demo\.aarch64'):
                        assembly.assemble(self.base, self.candidates, output, {source})
                self.assertFalse(output.exists())

    def test_srpms_output_carries_base_srpms_and_prunes_retired(self):
        carried = 'NetworkManager-1.58.1-3.fc45.aurora1.src.rpm'
        carried_nosrc = 'omarchy-ane-tools-0.5.14-1.fc45.nosrc.rpm'
        retired = 'retired-package-1-1.fc45.src.rpm'
        old_kernel = 'kernel-aurora-7.3.0-73.fc45.aurora.src.rpm'
        new_kernel = 'kernel-aurora-7.3.0-74.fc45.aurora.src.rpm'

        self.rpm(self.base, 'nm.rpm', 'NetworkManager', carried)
        self.rpm(self.base, 'ane.rpm', 'omarchy-ane-tools', carried_nosrc)
        self.rpm(self.base, 'retired.rpm', 'retired-package', retired)
        self.rpm(self.base, 'kernel-73.rpm', 'kernel-aurora-core', old_kernel)
        (self.base / carried).write_text('base nm srpm')
        (self.base / carried_nosrc).write_text('base ane nosrc')
        (self.base / retired).write_text('retired srpm')
        (self.base / old_kernel).write_text('old kernel srpm')

        cand_srpms = self.root / 'srpms'
        cand_srpms.mkdir()
        self.rpm(self.candidates, 'kernel-74.rpm', 'kernel-aurora-core', new_kernel)
        (cand_srpms / new_kernel).write_text('new kernel srpm')

        out_rpms = self.root / 'complete-rpms'
        out_srpms = self.root / 'complete-srpms'
        result = assembly.assemble(
            self.base, self.candidates, out_rpms,
            {carried, carried_nosrc, new_kernel},
            srpms_output=out_srpms,
        )
        self.assertEqual(result, ['ane.rpm', 'kernel-74.rpm', 'nm.rpm'])
        self.assertEqual(
            sorted(p.name for p in out_srpms.iterdir()),
            sorted([carried, carried_nosrc, new_kernel]),
        )
        self.assertEqual((out_srpms / carried).read_text(), 'base nm srpm')
        self.assertEqual((out_srpms / carried_nosrc).read_text(), 'base ane nosrc')
        self.assertEqual((out_srpms / new_kernel).read_text(), 'new kernel srpm')

    def test_carried_srpm_allows_next_nonreproducible_rebuild_to_carry_forward(self):
        nm_src = 'NetworkManager-1.58.1-3.fc45.aurora1.src.rpm'
        k73_src = 'kernel-aurora-7.3.0-73.fc45.aurora.src.rpm'
        k74_src = 'kernel-aurora-7.3.0-74.fc45.aurora.src.rpm'

        self.rpm(self.base, 'nm-base.rpm', 'NetworkManager', nm_src)
        self.rpm(self.base, 'k73.rpm', 'kernel-aurora-core', k73_src)
        (self.base / nm_src).write_text('nm srpm')
        (self.base / k73_src).write_text('k73 srpm')

        # Publish 1: targeted kernel-only publish carries NM + NM's SRPM forward.
        cand1_srpms = self.root / 'srpms'
        cand1_srpms.mkdir()
        self.rpm(self.candidates, 'k74.rpm', 'kernel-aurora-core', k74_src)
        (cand1_srpms / k74_src).write_text('k74 srpm')
        snap1_rpms = self.root / 'snap1-rpms'
        snap1_srpms = self.root / 'snap1-srpms'
        assembly.assemble(self.base, self.candidates, snap1_rpms, {nm_src, k74_src}, srpms_output=snap1_srpms)

        # Simulate GitHub release download putting both RPMs and carried SRPMs in base-rpms.
        snap1 = self.root / 'snap1-downloaded'
        snap1.mkdir()
        for src_dir in (snap1_rpms, snap1_srpms):
            for item in src_dir.iterdir():
                (snap1 / item.name).write_bytes(item.read_bytes())

        # Publish 2: non-reproducible rebuild of NM at the same EVR carries forward cleanly.
        cand2_root = self.root / 'cand2'
        cand2_rpms = cand2_root / 'rpms'
        cand2_srpms = cand2_root / 'srpms'
        cand2_rpms.mkdir(parents=True)
        cand2_srpms.mkdir(parents=True)
        self.rpm(cand2_rpms, 'nm-rebuilt.rpm', 'NetworkManager', nm_src)
        (cand2_rpms / 'nm-rebuilt.rpm').write_bytes(b'non-reproducible nm rebuild')
        (cand2_srpms / nm_src).write_text('nm srpm')

        snap2_rpms = self.root / 'snap2-rpms'
        snap2_srpms = self.root / 'snap2-srpms'
        patch.object(assembly, 'source_identity', return_value='same nm build').start()
        result = assembly.assemble(snap1, cand2_rpms, snap2_rpms, {nm_src, k74_src}, srpms_output=snap2_srpms)
        self.assertEqual(result, ['k74.rpm', 'nm-base.rpm'])
        self.assertEqual(sorted(p.name for p in snap2_srpms.iterdir()), sorted([nm_src, k74_src]))

    def test_identical_payload_rebuild_heals_missing_base_srpm(self):
        source = 'mesa-aurora-27.0-5.fc45.aurora.src.rpm'
        self.rpm(self.base, 'mesa-base.rpm', 'mesa-aurora', source)
        self.rpm(self.candidates, 'mesa-rebuilt.rpm', 'mesa-aurora', source)
        (self.base / 'mesa-base.rpm').write_bytes(b'identical payload bytes')
        (self.candidates / 'mesa-rebuilt.rpm').write_bytes(b'identical payload bytes')
        cand_srpms = self.root / 'srpms'
        cand_srpms.mkdir()
        (cand_srpms / source).write_text('healed srpm')
        out_srpms = self.root / 'out-srpms'
        result = assembly.assemble(self.base, self.candidates, self.root / 'result', {source}, srpms_output=out_srpms)
        self.assertEqual(result, ['mesa-base.rpm'])
        self.assertEqual((out_srpms / source).read_text(), 'healed srpm')

    def test_publish_workflow_passes_srpms_output(self):
        workflow = (ROOT / '.github/workflows/publish.yml').read_text()
        self.assertIn('--srpms-output complete-srpms', workflow)
        self.assertIn('mv complete-srpms candidate/srpms', workflow)

    def test_missing_output_maps_srpm_names_to_recipe_directories(self):
        # Recipes whose spec Name differs from their packages/<dir> name (such as
        # packages/networkmanager-aurora -> NetworkManager and packages/upower-aurora -> upower)
        # must emit the recipe directory names to --missing-output so rpms.yml's ci-plan.py
        # accepts them when publish.yml dispatches recovery builds.
        mesa_src = 'mesa-aurora-27.0-5.fc45.aurora.src.rpm'
        nm_src = 'NetworkManager-1.58.1-3.fc45.aurora1.src.rpm'
        upower_src = 'upower-1.91.5-7.fc45.aurora.src.rpm'
        self.rpm(self.candidates, 'mesa.rpm', 'mesa-aurora', mesa_src)
        missing_out = self.root / 'missing-packages.txt'
        expected_map = {
            mesa_src: 'mesa-aurora',
            nm_src: 'networkmanager-aurora',
            upower_src: 'upower-aurora',
        }
        argv = [
            'assemble-repository.py',
            '--fedora-release', '45',
            '--candidates', str(self.candidates),
            '--output', str(self.root / 'out'),
            '--missing-output', str(missing_out),
        ]
        with patch.object(assembly, 'expected_source_recipes', return_value=expected_map), \
                patch.object(assembly.sys, 'argv', argv):
            with self.assertRaises(assembly.IncompleteSnapshot):
                assembly.main()
        self.assertEqual(missing_out.read_text().strip(), 'networkmanager-aurora upower-aurora')


class RequiredFirefoxTests(unittest.TestCase):
    """A snapshot carries Aurora's firefox and firefox-langpacks together, or fails."""
    SOURCE = 'firefox-160.0-1.fc44.aurora2.src.rpm'
    MESA = 'mesa-aurora-26.3-1.src.rpm'

    setUp = RepositoryTests.setUp

    def rpm(self, directory, filename, name, source, arch='aarch64'):
        (directory / filename).write_text(filename)
        self.rows[filename] = (name, arch, source)

    def assemble(self, expected=(SOURCE, MESA), base=None):
        self.rpm(self.candidates, 'mesa.rpm', 'mesa-aurora', self.MESA)
        return assembly.assemble(base, self.candidates, self.root / 'result', set(expected))

    def assert_refused(self, pattern, **kwargs):
        with self.assertRaisesRegex(ValueError, pattern) as caught:
            self.assemble(**kwargs)
        self.assertFalse((self.root / 'result').exists())
        return caught.exception

    def test_an_aurora_pair_is_published(self):
        self.rpm(self.candidates, 'firefox.rpm', 'firefox', self.SOURCE)
        self.rpm(self.candidates, 'langpacks.rpm', 'firefox-langpacks', self.SOURCE)
        self.assertEqual(self.assemble(), ['firefox.rpm', 'langpacks.rpm', 'mesa.rpm'])

    def test_a_pair_reused_from_the_base_snapshot_is_published(self):
        self.rpm(self.base, 'firefox.rpm', 'firefox', self.SOURCE)
        self.rpm(self.base, 'langpacks.rpm', 'firefox-langpacks', self.SOURCE)
        self.assertEqual(self.assemble(base=self.base), ['firefox.rpm', 'langpacks.rpm', 'mesa.rpm'])

    def test_omitting_either_package_fails(self):
        for present, absent in (('firefox', 'firefox-langpacks'), ('firefox-langpacks', 'firefox')):
            with self.subTest(absent=absent):
                for path in self.candidates.glob('*.rpm'):
                    path.unlink()
                self.rpm(self.candidates, 'present.rpm', present, self.SOURCE)
                error = self.assert_refused(f'Snapshot lacks {absent}.aarch64 from {self.SOURCE}')
                self.assertEqual(error.recipe, 'firefox')

    def test_omitting_both_fails_as_an_incomplete_snapshot(self):
        self.assert_refused('Incomplete or stale snapshot.*firefox-160.0-1.fc44.aurora2')

    def test_source_and_debuginfo_packages_do_not_count(self):
        self.rpm(self.candidates, 'langpacks.rpm', 'firefox-langpacks', self.SOURCE)
        self.rpm(self.candidates, 'debuginfo.rpm', 'firefox-debuginfo', self.SOURCE)
        (self.candidates / self.SOURCE).write_text('source')
        self.assert_refused('Snapshot lacks firefox.aarch64')

    def test_another_architecture_does_not_count(self):
        self.rpm(self.candidates, 'firefox.rpm', 'firefox', self.SOURCE, arch='noarch')
        self.rpm(self.candidates, 'langpacks.rpm', 'firefox-langpacks', self.SOURCE)
        self.assert_refused('Snapshot lacks firefox.aarch64')

    def test_a_stock_build_cannot_stand_in(self):
        stock = 'firefox-159.0.1-1.fc44.src.rpm'
        self.rpm(self.candidates, 'firefox.rpm', 'firefox', stock)
        self.rpm(self.candidates, 'langpacks.rpm', 'firefox-langpacks', self.SOURCE)
        self.assert_refused('Duplicate|Incomplete|comes from')
        # Nor as the recipe's expected source.
        for path in self.candidates.glob('*.rpm'):
            path.unlink()
        self.rpm(self.candidates, 'firefox.rpm', 'firefox', stock)
        self.rpm(self.candidates, 'langpacks.rpm', 'firefox-langpacks', stock)
        self.assert_refused(f'firefox: {stock} is not an Aurora build', expected=(stock, self.MESA))

    def test_mismatched_versions_fail(self):
        # A fresh firefox with the previous build's langpacks left in the base.
        self.rpm(self.base, 'langpacks-old.rpm', 'firefox-langpacks', 'firefox-159.0-1.fc44.aurora1.src.rpm')
        self.rpm(self.candidates, 'firefox.rpm', 'firefox', self.SOURCE)
        self.assert_refused('Snapshot lacks firefox-langpacks.aarch64', base=self.base)

    def test_a_release_without_the_recipe_is_not_affected(self):
        self.assertEqual(self.assemble(expected=(self.MESA,)), ['mesa.rpm'])


class BaseSnapshotNameTests(unittest.TestCase):
    """testing-20261030.5's manifest lists aura-1.0.0~b1-..., but GitHub
    stored and downloads that asset as aura-1.0.0.b1-...."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.addCleanup(patch.stopall)
        patch.object(assembly, 'verify_signature').start()
        patch.object(assembly.subprocess, 'run').start()

    def snapshot(self, listed, stored):
        content = b'signed aura'
        (self.base / stored).write_bytes(content)
        (self.base / 'manifest.json').write_text(json.dumps({'signing_key': 'F' * 40, 'packages': [
            {'filename': listed, 'sha256': hashlib.sha256(content).hexdigest(), 'bytes': len(content)}]}))

    def test_a_base_listing_a_tilde_name_matches_the_stored_asset(self):
        self.snapshot('aura-1.0.0~b1-1.fc44.aarch64.rpm', 'aura-1.0.0.b1-1.fc44.aarch64.rpm')
        assembly.verify_base(self.base, Path('key'), 'F' * 40)
        assembly.verify_signature.assert_called_once()

    def test_a_base_asset_under_another_name_is_still_refused(self):
        self.snapshot('aura-1.0.0~b1-1.fc44.aarch64.rpm', 'aura-1.0.0-1.fc44.aarch64.rpm')
        with self.assertRaisesRegex(ValueError, 'inventory differs'):
            assembly.verify_base(self.base, Path('key'), 'F' * 40)

    def test_signer_and_assembler_name_assets_alike(self):
        signing_spec = importlib.util.spec_from_file_location('signing', ROOT / 'scripts/sign-repository.py')
        signing = importlib.util.module_from_spec(signing_spec)
        signing_spec.loader.exec_module(signing)
        for name in ['aura-1.0.0~b1-1.fc44.aarch64.rpm', 'a+b-1-1.noarch.rpm', 'plain-1-1.noarch.rpm']:
            self.assertEqual(assembly.asset_name(name), signing.asset_name(name))


class SignatureTests(unittest.TestCase):
    def test_digest_only_success_is_not_an_authenticated_signature(self):
        with patch.object(assembly.subprocess, 'check_output', return_value='package.rpm: digests OK\n'):
            with self.assertRaisesRegex(ValueError, 'no authenticated signature'):
                assembly.verify_signature(Path('package.rpm'), Path('keydb'))

    def test_imported_key_signature_is_required_in_rpmkeys_output(self):
        output = '    Header OpenPGP V4 EdDSA/SHA512 signature, key fingerprint: abc: OK\n'
        with patch.object(assembly.subprocess, 'check_output', return_value=output):
            assembly.verify_signature(Path('package.rpm'), Path('keydb'))

class FlatpakRepoIdentityTests(unittest.TestCase):
    """The same extension built twice differs only by the build date in its manifest."""
    REF = 'runtime/org.freedesktop.Platform.GL.aurora/aarch64/26.08'
    DOWNLOADED = {'type': 'archive', 'sha256': 'a' * 64, 'url': 'https://example.org/mesa.tar.gz', 'dest-filename': 'mesa.tar.gz'}
    HANDED_OVER = {'type': 'archive', 'sha256': 'a' * 64, 'path': '/var/tmp/gl-work/mesa.tar.gz'}

    def repository(self, date, driver=b'driver', name='libvulkan_aurora.so', branch='26.08', source=None):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        files = root / 'tree/files'
        files.mkdir(parents=True)
        (files / name).write_bytes(driver)
        (files / 'manifest.json').write_text(json.dumps(
            {'branch': branch, 'modules': [{'name': 'mesa', 'sources': [source or self.DOWNLOADED]}], 'source-date-epoch': date}))
        subprocess.run(['ostree', f'--repo={root}/repo', 'init', '--mode=archive'], check=True, capture_output=True)
        subprocess.run(['ostree', f'--repo={root}/repo', 'commit', '-b', self.REF, '--owner-uid=0', '--owner-gid=0',
                        '--no-xattrs', f'--timestamp=@{date}', str(root / 'tree')], check=True, capture_output=True)
        with tarfile.open(root / 'repo.tar', 'w') as tar:
            tar.add(root / 'repo', 'repo')
        return root / 'repo.tar'

    @unittest.skipUnless(shutil.which('ostree'), 'needs ostree')
    def test_only_the_build_date_is_left_out(self):
        identity = assembly.flatpak_repo_identity(self.repository(1797907909))
        self.assertRegex(identity, '^[0-9a-f]{64}$')
        self.assertEqual(assembly.flatpak_repo_identity(self.repository(1797951822)), identity)
        for change in ({'driver': b'drives'}, {'name': 'libvulkan_other.so'}, {'branch': '25.08'}):
            with self.subTest(change=change):
                self.assertNotEqual(assembly.flatpak_repo_identity(self.repository(1797951822, **change)), identity)

    @unittest.skipUnless(shutil.which('ostree'), 'needs ostree')
    def test_the_same_source_archive_may_come_from_elsewhere(self):
        identity = assembly.flatpak_repo_identity(self.repository(1797907909))
        self.assertEqual(assembly.flatpak_repo_identity(self.repository(1797951822, source=self.HANDED_OVER)), identity)
        for source in (dict(self.HANDED_OVER, sha256='b' * 64), dict(self.DOWNLOADED, **{'strip-components': 0})):
            with self.subTest(source=source):
                self.assertNotEqual(assembly.flatpak_repo_identity(self.repository(1797951822, source=source)), identity)

    def test_a_source_without_a_checksum_keeps_its_origin(self):
        source = {'type': 'git', 'url': 'https://example.org/mesa', 'commit': 'c' * 40}
        self.assertEqual(assembly.without_download_origin({'sources': [source]}), {'sources': [source]})

    def test_an_unreadable_repository_has_no_identity(self):
        # The caller then compares the archive's own checksum, as for any other source file.
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / 'repo.tar'
            archive.write_bytes(b'not a tar')
            self.assertIsNone(assembly.flatpak_repo_identity(archive))

    def test_the_publisher_has_the_tools(self):
        workflow = (Path(__file__).resolve().parents[1] / '.github/workflows/publish.yml').read_text()
        install = workflow.split('scripts/assemble-repository.py', 1)[0].rsplit('dnf install', 1)[1]
        self.assertIn(' cpio ostree ', install)

