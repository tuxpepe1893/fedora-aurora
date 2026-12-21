"""Reuse requires merged, byte-identical recipes and authenticated CI inventory."""
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('build_import', ROOT / 'scripts/import-rpm-build.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class BuildImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.repo = self.root / 'repo'
        self.repo.mkdir()
        self.git('init', '-q')
        for name in module.SHARED:
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('build tooling\n')
        self.recipe = self.repo / 'packages/example/example.spec'
        self.recipe.parent.mkdir(parents=True)
        self.recipe.write_text('Name: example\n')
        (self.repo / 'sources.json').write_text(json.dumps({'example': {'commit': 'source-pin'}}))
        self.commit('native build')
        self.metadata = {'head_sha': self.git('rev-parse', 'HEAD'), 'conclusion': 'success',
                         'head_repository': {'full_name': 'aurora-silicon/fedora-aurora'},
                         'event': 'workflow_dispatch', 'path': '.github/workflows/rpms.yml'}
        self.artifacts = self.root / 'artifacts'
        out = self.artifacts / 'rpm-example/out'
        records = []
        for kind, name in [('rpms', 'example-1-1.aarch64.rpm'), ('srpms', 'example-1-1.src.rpm')]:
            path = out / kind / name
            path.parent.mkdir(parents=True)
            path.write_bytes(b'native fixture artifact')
            records.append({'filename': name, 'bytes': path.stat().st_size,
                            'sha256': module.digest(path)})
        receipt = out / 'manifests/example.json'
        receipt.parent.mkdir()
        receipt.write_text(json.dumps({'package': 'example', 'succeeded': True, 'architecture': 'aarch64',
                                      'recipe_inputs': {'example.spec': module.digest(self.recipe)}, 'artifacts': records}))

    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.repo), *args], text=True).strip()

    def commit(self, message):
        self.git('add', '.')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', message)

    def run_import(self):
        return module.import_build(self.repo, self.metadata, self.artifacts, self.root / 'output',
                                   'aurora-silicon/fedora-aurora')

    def test_ancestor_build_with_unchanged_recipe_is_reused(self):
        (self.repo / 'README').write_text('unrelated change\n')
        self.commit('merge follow-up')
        self.assertEqual(self.run_import(), 1)
        self.assertEqual(len(list((self.root / 'output').rglob('*.rpm'))), 2)

    def test_testing_import_records_verified_invocation_for_every_rpm(self):
        self.metadata['id'] = 42
        provenance = module.rpm_provenance
        uri = 'https://github.com/aurora-silicon/fedora-aurora/actions/runs/42/attempts/2'
        with patch.object(provenance, 'attests', return_value=True), \
                patch.object(provenance, 'gcp_build_invocations', return_value={uri: 73}), \
                patch.object(provenance, 'verify_rpm', return_value=uri) as verify:
            module.import_build(self.repo, self.metadata, self.artifacts, self.root / 'output',
                                'aurora-silicon/fedora-aurora', verify_provenance=True)
        self.assertEqual(verify.call_count, 2)
        receipt = json.loads((self.root / 'output/manifests/example.json').read_text())
        evidence = receipt['gcp_provenance']
        self.assertEqual(evidence['source_sha'], self.metadata['head_sha'])
        self.assertEqual(evidence['run_id'], 42)
        self.assertEqual(evidence['rpms'], {
            item['filename']: {'sha256': item['sha256'], 'invocation_uri': uri, 'job_id': 73}
            for item in receipt['artifacts']})

    def test_testing_import_ignores_provenance_from_the_build_receipt(self):
        receipt = next(self.artifacts.rglob('manifests/example.json'))
        data = json.loads(receipt.read_text())
        receipt.write_text(json.dumps({**data, 'gcp_provenance': {'schema': 1}}))
        module.import_build(self.repo, self.metadata, self.artifacts, self.root / 'output',
                            'aurora-silicon/fedora-aurora', verify_provenance=True)
        published = json.loads((self.root / 'output/manifests/example.json').read_text())
        self.assertNotIn('gcp_provenance', published)

    def test_nosource_recipe_is_imported_as_source_not_installable_binary(self):
        source = next(self.artifacts.rglob('*.src.rpm'))
        renamed = source.with_name(source.name.replace('.src.rpm', '.nosrc.rpm'))
        source.rename(renamed)
        receipt = next(self.artifacts.rglob('manifests/example.json'))
        data = json.loads(receipt.read_text())
        for record in data['artifacts']:
            if record['filename'] == source.name:
                record['filename'] = renamed.name
        receipt.write_text(json.dumps(data))
        self.assertEqual(self.run_import(), 1)
        self.assertTrue((self.root / 'output/srpms' / renamed.name).is_file())
        self.assertFalse((self.root / 'output/rpms' / renamed.name).exists())

    def test_x86_receipt_is_accepted_only_for_a_declared_x86_recipe(self):
        receipt = next(self.artifacts.rglob('manifests/example.json'))
        data = json.loads(receipt.read_text())
        receipt.write_text(json.dumps({**data, 'architecture': 'x86_64'}))
        with self.assertRaisesRegex(ValueError, 'native aarch64 build'):
            self.run_import()
        self.recipe.write_text('# aurora-builder: x86_64\nName: example\n')
        self.commit('x86 recipe')
        self.metadata['head_sha'] = self.git('rev-parse', 'HEAD')
        receipt.write_text(json.dumps({**data, 'architecture': 'x86_64',
                                       'recipe_inputs': {'example.spec': module.digest(self.recipe)}}))
        self.assertEqual(self.run_import(), 1)

    def fedora45_artifact(self):
        old = self.artifacts / 'rpm-example'
        new = self.artifacts / 'rpm-f45-example'
        old.rename(new)
        receipt = new / 'out/manifests/example.json'
        data = json.loads(receipt.read_text())
        data['fedora'] = 45
        for row in data['artifacts']:
            source = next(new.rglob(row['filename']))
            renamed = source.with_name(source.name.replace('-1-1.', '-1-1.fc45.'))
            source.rename(renamed)
            row['filename'] = renamed.name
        receipt.write_text(json.dumps(data))
        return receipt

    def test_fedora45_import_is_explicit_and_never_enters_the_44_inventory(self):
        self.fedora45_artifact()
        with self.assertRaisesRegex(ValueError, 'no package receipts'):
            self.run_import()
        self.assertEqual(module.import_build(self.repo, self.metadata, self.artifacts, self.root / 'output',
                                            'aurora-silicon/fedora-aurora', fedora=45), 1)
        self.assertTrue(all('.fc45.' in p.name for p in (self.root / 'output').rglob('*.rpm')))

    def test_fedora45_artifact_cannot_claim_a_fedora44_receipt_or_rpm(self):
        receipt = self.fedora45_artifact()
        data = json.loads(receipt.read_text())
        receipt.write_text(json.dumps({**data, 'fedora': 44}))
        with self.assertRaisesRegex(ValueError, 'another Fedora release'):
            module.import_build(self.repo, self.metadata, self.artifacts, self.root / 'output',
                                'aurora-silicon/fedora-aurora', fedora=45)
        data['artifacts'][0]['filename'] = data['artifacts'][0]['filename'].replace('.fc45.', '.fc44.')
        receipt.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'another Fedora release'):
            module.import_build(self.repo, self.metadata, self.artifacts, self.root / 'output',
                                'aurora-silicon/fedora-aurora', fedora=45)
        self.assertFalse((self.root / 'output').exists())

    def test_changed_recipe_is_not_reused(self):
        self.recipe.write_text('Name: example\nRelease: 2\n')
        self.commit('new recipe')
        with self.assertRaisesRegex(ValueError, 'recipe changed'):
            self.run_import()

    def test_changed_source_pin_is_not_reused(self):
        (self.repo / 'sources.json').write_text(json.dumps({'example': {'commit': 'new-pin'}}))
        self.commit('new source pin')
        with self.assertRaisesRegex(ValueError, 'inputs changed'):
            self.run_import()

    def test_corrupt_native_artifact_is_rejected(self):
        next(self.artifacts.rglob('*.aarch64.rpm')).write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
            self.run_import()

    def test_unmerged_commit_is_rejected(self):
        (self.repo / 'README').write_text('unmerged\n')
        self.commit('unmerged')
        self.metadata['head_sha'] = self.git('rev-parse', 'HEAD')
        self.git('checkout', '--detach', 'HEAD~1')
        with self.assertRaisesRegex(ValueError, 'not been merged'):
            self.run_import()

    def test_matching_only_imports_unchanged_packages_from_mixed_run(self):
        import shutil
        recipe = self.repo / 'packages/retained/retained.spec'
        recipe.parent.mkdir(parents=True)
        recipe.write_text('Name: retained\n')
        out = self.artifacts / 'rpm-retained/out'
        for kind, filename in [('rpms', 'retained-1-1.aarch64.rpm'), ('srpms', 'retained-1-1.src.rpm')]:
            target = out / kind / filename
            target.parent.mkdir(parents=True)
            target.write_bytes(b'retained native fixture')
        receipt = {'package': 'retained', 'succeeded': True, 'architecture': 'aarch64',
                   'recipe_inputs': {'retained.spec': module.digest(recipe)}, 'artifacts': [
                       {'filename': path.name, 'bytes': path.stat().st_size, 'sha256': module.digest(path)}
                       for path in out.rglob('*.rpm')]}
        (out / 'manifests').mkdir()
        (out / 'manifests/retained.json').write_text(json.dumps(receipt))
        self.commit('both native packages')
        self.metadata['head_sha'] = self.git('rev-parse', 'HEAD')
        self.recipe.write_text('Name: example\nRelease: 2\n')
        self.commit('supersede one recipe')
        output = self.root / 'output'
        self.assertEqual(module.import_build(self.repo, self.metadata, self.artifacts, output,
                                             'aurora-silicon/fedora-aurora', matching_only=True), 1)
        self.assertEqual(sorted(path.name for path in output.rglob('*.rpm')),
                         ['retained-1-1.aarch64.rpm', 'retained-1-1.src.rpm'])
        self.assertEqual(json.loads((output/'manifests/retained.json').read_text()), receipt)
        self.assertFalse((output/'manifests/example.json').exists())
        shutil.rmtree(output)
        (out/'rpms/retained-1-1.aarch64.rpm').write_bytes(b'corrupt selected artifact')
        with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
            module.import_build(self.repo, self.metadata, self.artifacts, output,
                                'aurora-silicon/fedora-aurora', matching_only=True)
        self.assertFalse(output.exists())

    def test_matching_only_never_accepts_all_stale_or_changed_build_tooling(self):
        self.recipe.write_text('Name: example\nRelease: 2\n')
        self.commit('superseded')
        with self.assertRaisesRegex(ValueError, 'No native packages match'):
            module.import_build(self.repo, self.metadata, self.artifacts, self.root/'output',
                                'aurora-silicon/fedora-aurora', matching_only=True)
        (self.repo/'scripts/build-rpm').write_text('changed builder')
        self.commit('changed tooling')
        with self.assertRaisesRegex(ValueError, 'build tooling changed'):
            module.import_build(self.repo, self.metadata, self.artifacts, self.root/'output',
                                'aurora-silicon/fedora-aurora', matching_only=True)

    def test_changed_flatpak_repository_builder_is_not_reused(self):
        (self.repo / 'scripts/build-flatpak-gl-repo').write_text('changed GL payload builder\n')
        self.commit('changed Flatpak builder')
        with self.assertRaisesRegex(ValueError, 'build tooling changed'):
            self.run_import()

    def test_parallel_provenance_verification_caches_jobs_and_fails_atomically(self):
        import threading
        recipe = self.repo / 'packages/second/second.spec'
        recipe.parent.mkdir(parents=True)
        recipe.write_text('Name: second\n')
        out = self.artifacts / 'rpm-second/out'
        records = []
        for kind, filename in [('rpms', 'second-1-1.aarch64.rpm'), ('srpms', 'second-1-1.src.rpm')]:
            target = out / kind / filename
            target.parent.mkdir(parents=True)
            target.write_bytes(b'second native fixture')
            records.append({'filename': filename, 'bytes': target.stat().st_size, 'sha256': module.digest(target)})
        (out / 'manifests').mkdir()
        (out / 'manifests/second.json').write_text(json.dumps({
            'package': 'second', 'succeeded': True, 'architecture': 'aarch64',
            'recipe_inputs': {'second.spec': module.digest(recipe)}, 'artifacts': records,
        }))
        self.commit('add second package')
        self.metadata.update(
            id=42, head_sha=self.git('rev-parse', 'HEAD'), head_branch='main',
            status='completed', workflow_id=module.rpm_provenance.WORKFLOW_ID,
        )
        # Update example receipt for the same commit (its recipe_inputs didn't change).
        provenance = module.rpm_provenance
        jobs_payload = [{'jobs': [
            {'id': 73, 'run_id': 42, 'run_attempt': 2, 'name': 'rpm (44, example)',
             'status': 'completed', 'conclusion': 'success',
             'runner_group_name': 'aurora-gcp-arm64', 'labels': ['aurora-gcp-arm64']},
            {'id': 74, 'run_id': 42, 'run_attempt': 2, 'name': 'rpm (44, second)',
             'status': 'completed', 'conclusion': 'success',
             'runner_group_name': 'aurora-gcp-arm64', 'labels': ['aurora-gcp-arm64']},
        ]}]
        uri = 'https://github.com/aurora-silicon/fedora-aurora/actions/runs/42/attempts/2'
        verified_lock = threading.Lock()
        verified_names = []

        def fake_verify(path, repository, commit, invocations):
            with verified_lock:
                verified_names.append(path.name)
            return uri

        with patch.object(provenance, 'attests', return_value=True), \
                patch.object(provenance.lib, 'gh_api', return_value=jobs_payload) as gh_api, \
                patch.object(provenance, 'verify_rpm', side_effect=fake_verify):
            count = module.import_build(self.repo, self.metadata, self.artifacts, self.root / 'output',
                                        'aurora-silicon/fedora-aurora', verify_provenance=True, verify_workers=4)
        self.assertEqual(count, 2)
        # The paginated jobs endpoint is queried once per run, not once per package.
        self.assertEqual(gh_api.call_count, 1)
        self.assertEqual(sorted(verified_names), [
            'example-1-1.aarch64.rpm', 'example-1-1.src.rpm',
            'second-1-1.aarch64.rpm', 'second-1-1.src.rpm',
        ])
        for pkg, job_id in (('example', 73), ('second', 74)):
            published = json.loads((self.root / f'output/manifests/{pkg}.json').read_text())
            self.assertEqual(list(published['gcp_provenance']['rpms'].keys()),
                             [r['filename'] for r in published['artifacts']])
            self.assertTrue(all(v['job_id'] == job_id for v in published['gcp_provenance']['rpms'].values()))

        # A failing attestation in any worker aborts before writing anything to output.
        def failing_verify(path, repository, commit, invocations):
            if path.name.startswith('second-'):
                raise ValueError('bad attestation')
            return uri

        failing_out = self.root / 'output-fail'
        with patch.object(provenance, 'attests', return_value=True), \
                patch.object(provenance.lib, 'gh_api', return_value=jobs_payload), \
                patch.object(provenance, 'verify_rpm', side_effect=failing_verify):
            with self.assertRaisesRegex(ValueError, 'bad attestation'):
                module.import_build(self.repo, self.metadata, self.artifacts, failing_out,
                                    'aurora-silicon/fedora-aurora', verify_provenance=True, verify_workers=4)
        self.assertFalse(failing_out.exists())

    def test_parallel_collect_cleans_up_archives_and_validates_digests(self):
        import io
        import zipfile
        collect_spec = importlib.util.spec_from_file_location('collect_builds', ROOT / 'scripts/collect-builds.py')
        collector = importlib.util.module_from_spec(collect_spec)
        collect_spec.loader.exec_module(collector)

        payloads = {}
        digests = {}
        for idx, pkg in enumerate(('alpha', 'beta'), start=101):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, 'w') as zf:
                zf.writestr(f'out/manifests/{pkg}.json', json.dumps({'package': pkg}))
            raw = buf.getvalue()
            payloads[idx] = raw
            digests[idx] = 'sha256:' + hashlib.sha256(raw).hexdigest()

        plan = {
            'schema': 1, 'action': 'publish', 'fedora': 44, 'head': 'a' * 40,
            'runs': [{'run': 99, 'packages': ['alpha', 'beta']}],
            'packages': {
                'alpha': {'artifact': 101, 'digest': digests[101]},
                'beta': {'artifact': 102, 'digest': digests[102]},
            },
        }
        downloads = self.root / 'downloads'
        downloads.mkdir()

        def fake_api(endpoint, paginate=False):
            if endpoint.endswith('/actions/runs/99'):
                return {'id': 99, 'head_sha': 'a' * 40}
            aid = int(endpoint.rsplit('/', 1)[1])
            pkg = 'alpha' if aid == 101 else 'beta'
            return {'id': aid, 'name': f'rpm-{pkg}', 'expired': False,
                    'digest': digests[aid], 'workflow_run': {'id': 99}}

        def fake_run(cmd, stdout=None, check=False):
            aid = int(cmd[2].split('/artifacts/')[1].split('/')[0])
            stdout.write(payloads[aid])

        def fake_import(root, metadata, artifacts, output, repository, **kwargs):
            self.assertTrue((artifacts / 'rpm-alpha/out/manifests/alpha.json').is_file())
            self.assertTrue((artifacts / 'rpm-beta/out/manifests/beta.json').is_file())
            return 2

        with patch.object(collector.lib, 'git', return_value='a' * 40), \
                patch.object(collector.lib, 'gh_api', side_effect=fake_api), \
                patch.object(collector.subprocess, 'run', side_effect=fake_run), \
                patch.object(collector.importer, 'import_build', side_effect=fake_import):
            builds = collector.collect(plan, 'aurora-silicon/fedora-aurora', self.root / 'out',
                                       downloads, fedora=44, workers=2)
        self.assertEqual(len(builds), 1)
        self.assertEqual(list(downloads.glob('*.zip')), [])

        # Digest mismatch on one worker fails and leaves no stray .zip archive behind.
        def bad_run(cmd, stdout=None, check=False):
            aid = int(cmd[2].split('/artifacts/')[1].split('/')[0])
            stdout.write(b'corrupted' if aid == 102 else payloads[aid])

        with patch.object(collector.lib, 'git', return_value='a' * 40), \
                patch.object(collector.lib, 'gh_api', side_effect=fake_api), \
                patch.object(collector.subprocess, 'run', side_effect=bad_run):
            with self.assertRaisesRegex(ValueError, 'digest mismatch'):
                collector.collect(plan, 'aurora-silicon/fedora-aurora', self.root / 'out2',
                                  downloads, fedora=44, workers=2)
        self.assertEqual(list(downloads.glob('*.zip')), [])

    def test_auto_chain_rollout_is_opt_in_and_guards_non_testing_runs(self):
        chain = (ROOT / '.github/workflows/auto-chain-rollout.yml').read_text()
        publish = (ROOT / '.github/workflows/publish.yml').read_text()
        images = (ROOT / '.github/workflows/images.yml').read_text()
        self.assertEqual(chain.count("vars.AUTO_BUILD_IMAGES == 'true'"), 2)
        self.assertIn('deploy / record', chain)
        self.assertIn('deploy / images', chain)
        self.assertIn('Publish the immutable Fedora ${{ inputs.fedora-release || \'45\' }} snapshot', publish)
        self.assertIn('Publish the immutable Fedora (?<rel>44|45) snapshot', chain)
        self.assertIn("Build the ${{ inputs.channel || 'testing' }} image using verified Fedora and Aurora repositories", images)
        self.assertIn('Build the testing image using verified Fedora and Aurora repositories', chain)
        self.assertIn('name: Attest Edge image proof', images)
        self.assertIn('Attest Edge image proof', chain)
        self.assertIn('edge_proof != skipped', chain)
