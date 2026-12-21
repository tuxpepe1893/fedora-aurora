"""The Edge package feed, Edge snapshots and Edge images (aurora-distributions docs/edge-train.md)."""
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import io
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
from types import SimpleNamespace
import unittest
import zipfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import edgelib  # noqa: E402
import fedoralib  # noqa: E402
import rpmtrust  # noqa: E402


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


signing = module('edge_repository_signing', 'scripts/sign-repository.py')
site = module('edge_channel_site', 'scripts/channel-site.py')
snapshot = module('edge_snapshot', 'scripts/edge-snapshot.py')
base_verifier = module('edge_base_verifier', 'scripts/verify-edge-base.py')
proof = module('edge_image_proof', 'scripts/edge-image-proof.py')
configure = module('edge_configure', 'images/configure.py')

LINUX = {'repository': 'aurora-silicon/linux', 'branch': 'aurora-edge', 'revision': '1' * 40, 'tree': '2' * 40}
MESA = {'repository': 'aurora-silicon/mesa', 'branch': 'aurora-edge', 'revision': '3' * 40, 'tree': '4' * 40}
AURORA_FPR = (ROOT / 'keys/fingerprint.txt').read_text().strip().lower()
FEDORA_FPR = '36f612dcf27f7d1a48a835e4dbfcf71c6d9f90a6'


def make_attestation(subjects, source_ref='refs/heads/main', runner_env='github-hosted'):
    return {
        'verificationResult': {
            'signature': {
                'certificate': {
                    'sourceRepositoryRef': source_ref,
                    'runnerEnvironment': runner_env,
                },
            },
            'statement': {
                'subject': [{'name': name, 'digest': {'sha256': digest}} for name, digest in subjects.items()],
            },
        },
    }


def make_manifest(rpms, tag='edge-20261121.1', channel='edge', fedora=44,
                  repository='aurora-silicon/fedora-aurora'):
    return {
        'schema': 1, 'channel': channel, 'fedora': fedora, 'architecture': 'aarch64',
        'signing_key': AURORA_FPR.upper(),
        'asset_base': f'https://github.com/{repository}/releases/download/{tag}',
        'dry_run': False,
        'packages': [{'filename': name, 'sha256': digest, 'bytes': 123} for name, digest in rpms.items()],
    }


class RpmTrustTests(unittest.TestCase):
    def test_isolated_rpm_trust_db_accepts_expected_key_and_rejects_foreign_or_unsigned(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            key = root / 'RPM-GPG-KEY-aurora'
            key.write_text('pubkey')
            rpm = root / 'pkg-1-1.fc44.aarch64.rpm'
            rpm.write_bytes(b'rpm')
            db_paths = []

            def fake_run(*args, **kwargs):
                if args[0] == 'rpmkeys' and '--import' in args:
                    db_paths.append(args[args.index('--dbpath') + 1])

            def fake_check_output(cmd, **kwargs):
                self.assertIn('--dbpath', cmd)
                if '--list' in cmd:
                    return f'{AURORA_FPR} Aurora Silicon Fedora RPM signing public key\n'
                return f'    Header OpenPGP V4 EdDSA/SHA512 signature, key fingerprint: {AURORA_FPR}: OK\n'

            self.assertEqual(
                rpmtrust.verify_rpms([rpm], key, AURORA_FPR.upper(), run=fake_run, check_output=fake_check_output),
                1,
            )
            self.assertEqual(len(db_paths), 1)
            self.assertTrue(Path(db_paths[0]).name.startswith('aurora-rpm-trust-'))

            # Fedora key signature must be rejected even if rpmkeys reported OK.
            def fedora_signed(cmd, **kwargs):
                if '--list' in cmd:
                    return f'{AURORA_FPR} Aurora Silicon Fedora RPM signing public key\n'
                return f'    Header OpenPGP V4 RSA/SHA256 signature, key fingerprint: {FEDORA_FPR}: OK\n'

            with self.assertRaisesRegex(ValueError, f'RPM signed by {FEDORA_FPR}'):
                rpmtrust.verify_rpms([rpm], key, AURORA_FPR, run=fake_run, check_output=fedora_signed)

            # Extra key present in trust DB (e.g. leaked distro key) must be rejected.
            def extra_key_db(cmd, **kwargs):
                if '--list' in cmd:
                    return (
                        f'{FEDORA_FPR} Fedora (44) public key\n'
                        f'{AURORA_FPR} Aurora Silicon Fedora RPM signing public key\n'
                    )
                return f'    Header OpenPGP V4 EdDSA/SHA512 signature, key fingerprint: {AURORA_FPR}: OK\n'

            with self.assertRaisesRegex(ValueError, 'isolated RPM trust DB holds'):
                rpmtrust.verify_rpms([rpm], key, AURORA_FPR, run=fake_run, check_output=extra_key_db)

            # Unsigned RPM (digest-only OK) must be rejected.
            def unsigned_rpm(cmd, **kwargs):
                if '--list' in cmd:
                    return f'{AURORA_FPR} Aurora Silicon Fedora RPM signing public key\n'
                return '    Header SHA256 digest: OK\n    Payload SHA256 digest: OK\n'

            with self.assertRaisesRegex(ValueError, 'lacks a valid signature'):
                rpmtrust.verify_rpms([rpm], key, AURORA_FPR, run=fake_run, check_output=unsigned_rpm)

            # Symlink RPM must be rejected.
            link = root / 'link-1-1.fc44.aarch64.rpm'
            link.symlink_to(rpm)
            with self.assertRaisesRegex(ValueError, 'unsafe RPM path'):
                rpmtrust.verify_rpms([link], key, AURORA_FPR, run=fake_run, check_output=fake_check_output)

    def test_sign_repository_presigned_uses_isolated_db_and_rejects_fedora_key(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            rpms = root / 'rpms'
            rpms.mkdir()
            (rpms / 'fedora-release-common-44-17.fc44.noarch.rpm').write_bytes(b'fedora-signed')
            rpmkeys_calls = []

            def fake_run(*args, **kwargs):
                if args[0] == 'rpmkeys':
                    rpmkeys_calls.append(args)

            def fake_check_output(cmd, **kwargs):
                if cmd[0] == 'rpm':
                    return '17.fc44'
                if cmd[0] == 'gpg':
                    return f'fpr:::::::::{AURORA_FPR.upper()}:\n'
                if cmd[0] == 'rpmkeys':
                    rpmkeys_calls.append(tuple(cmd))
                    self.assertIn('--dbpath', cmd)
                    if '--list' in cmd:
                        return f'{AURORA_FPR} Aurora public key\n'
                    return f'    Header OpenPGP V4 RSA/SHA256 signature, key fingerprint: {FEDORA_FPR}: OK\n'
                raise AssertionError(cmd)

            argv = [
                'sign-repository.py', '--fedora-release', '44', '--channel', 'edge', '--presigned-rpms',
                '--rpms', str(rpms), '--output', str(root / 'out'), '--snapshot', 'edge-20261201.1',
                '--asset-base', 'https://github.com/aurora-silicon/fedora-aurora/releases/download/edge-20261201.1',
            ]
            with (patch.object(sys, 'argv', argv),
                  patch.object(signing, 'run', side_effect=fake_run),
                  patch.object(signing.subprocess, 'check_output', side_effect=fake_check_output),
                  patch.dict(os.environ, FEDORA_RPM_SIGNING_KEY='k', FEDORA_RPM_SIGNING_PASSPHRASE='p')):
                with self.assertRaisesRegex(ValueError, f'RPM signed by {FEDORA_FPR}'):
                    signing.main()
            self.assertTrue(any('--dbpath' in call and '--import' in call for call in rpmkeys_calls))
            self.assertTrue(any('--dbpath' in call and '--checksig' in call for call in rpmkeys_calls))


class SnapshotTagTests(unittest.TestCase):
    def test_edge_tags_are_their_own_namespace(self):
        self.assertEqual(edgelib.snapshot('edge-20261121.1', 44), 'edge-20261121.1')
        self.assertNotIn('scripts/edgelib.py', fedoralib.SHARED)
        for tag, fedora in (('testing-20261121.1', 44), ('edge-20261121.1', 45), ('edge-latest', 44),
                            ('edge-20261121.1/../x', 44)):
            with self.subTest(tag=tag, fedora=fedora):
                with self.assertRaises(ValueError):
                    edgelib.snapshot(tag, fedora)
        with self.assertRaises(ValueError):
            fedoralib.snapshot('edge-20261121.1', 44)

    def test_edge_metadata_archive_lives_at_the_edge_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            repo = root / '44/edge/aarch64'
            data = repo / 'repodata'
            data.mkdir(parents=True)
            (root / 'RPM-GPG-KEY-aurora').write_bytes(b'key')
            (repo / 'manifest.json').write_bytes(b'{"channel": "edge"}\n')
            content = b'primary'
            (data / 'primary.xml.gz').write_bytes(content)
            (data / 'repomd.xml').write_text(
                '<repomd xmlns="http://linux.duke.edu/metadata/repo"><data type="primary">'
                f'<checksum type="sha256">{hashlib.sha256(content).hexdigest()}</checksum>'
                f'<location href="repodata/primary.xml.gz"/><size>{len(content)}</size></data></repomd>')
            (data / 'repomd.xml.asc').write_bytes(b'signature')
            archive = signing.archive_metadata(root, 'edge-20261121.1', 44, channel='edge')
            import tarfile
            with tarfile.open(archive) as bundle:
                names = bundle.getnames()
            self.assertIn('44/edge/aarch64/repodata/repomd.xml', names)
            self.assertFalse(any(name.startswith('44/testing/') for name in names))


class ChannelSiteTests(unittest.TestCase):
    def record(self, tag='edge-20261121.1', pair=None):
        return {'schema_version': 1, 'release': 'alpha.4', 'pair': pair or {'linux': LINUX, 'mesa': MESA},
                'distributions': {'fedora': {'repository': 'aurora-silicon/fedora-aurora', 'snapshot': tag}}}

    def sources(self, mesa=None, signing_run=44700000001, rpms=('kernel-aurora-core-7.3.0-43.rpm',)):
        return {'schema': 1, 'channel': 'edge', 'signing_run': signing_run, 'edge_rpms': list(rpms),
                'packaged_sources': {'linux': LINUX, 'mesa': mesa or MESA}}

    def manifest(self, rpms=None, tag='edge-20261121.1'):
        items = rpms or {'kernel-aurora-core-7.3.0-43.rpm': 'a' * 64, 'aura-1.0.0-1.fc44.aarch64.rpm': 'b' * 64}
        return make_manifest(items, tag=tag, channel='edge', fedora=44)

    def test_edge_has_separate_release_slots(self):
        self.assertIn('edge', site.CHANNELS)
        self.assertEqual(site.SLOTS['edge'], (44, 'edge'))
        self.assertEqual(site.channel_key('edge', 44), 'edge')
        self.assertEqual(site.SLOTS['45/edge'], (45, 'edge'))
        self.assertEqual(site.channel_key('edge', 45), '45/edge')
        self.assertEqual(edgelib.snapshot('edge-f45-20261121.1', 45), 'edge-f45-20261121.1')
        with self.assertRaises(ValueError):
            edgelib.snapshot('edge-20261121.1', 45)
        with self.assertRaises(ValueError):
            edgelib.snapshot('edge-f45-20261121.1', 44)

    def test_fedora_45_requires_the_exact_v2_adopted_snapshot(self):
        record = self.record()
        record['schema_version'] = 2
        adopted = 'edge-f45-20261121.1'
        record['distributions']['fedora'].update(release=45, snapshot=adopted)
        sources = self.sources()
        self.assertEqual(site.edge_gate(record, adopted, sources, fedora=45), 'train')
        with self.assertRaisesRegex(ValueError, 'adopted Fedora 45'):
            site.edge_gate(record, 'edge-f45-20261121.2', sources, sources, fedora=45,
                           manifest=self.manifest(tag='edge-f45-20261121.2'),
                           adopted_manifest=self.manifest(tag=adopted))
        with self.assertRaisesRegex(ValueError, 'no adopted Edge train'):
            site.edge_gate(record, adopted, sources, fedora=44)

    def test_fedora_44_v2_signed_base_accepts_adopted_snapshot_and_refuses_unsigned_run_refresh(self):
        pair = {'linux': dict(LINUX, branch='main'), 'mesa': dict(MESA, branch='aurora-wip')}
        adopted = 'edge-20261201.1'
        record = {'schema_version': 2, 'release': 'alpha.5', 'pair': pair,
                  'distributions': {'fedora': {'repository': 'aurora-silicon/fedora-aurora',
                                               'release': 44, 'snapshot': adopted}}}
        sources = {'schema': 1, 'channel': 'edge', 'signing_run': None, 'mesa_signing_run': None,
                   'edge_rpms': ['kernel-aurora-core-7.3.0-49.fc44.aurora.aarch64.rpm'],
                   'packaged_sources': pair,
                   'base_publication': {'packaging_commit': '5' * 40,
                                        'manifest_sha256': '6' * 64, 'builds_sha256': '7' * 64}}
        self.assertEqual(site.edge_gate(record, adopted, sources, fedora=44), 'train')
        with self.assertRaisesRegex(ValueError, 'no adopted Edge train'):
            site.edge_gate(record, adopted, sources, fedora=45)
        with self.assertRaisesRegex(ValueError, 'adopted Edge train'):
            site.edge_gate(record, 'edge-20261202.1', sources, sources, fedora=44,
                           manifest=self.manifest({'kernel-aurora-core-7.3.0-49.fc44.aurora.aarch64.rpm': 'a' * 64}),
                           adopted_manifest=self.manifest({'kernel-aurora-core-7.3.0-49.fc44.aurora.aarch64.rpm': 'a' * 64}))

    def test_four_distribution_train_uses_the_selected_fedora_release_and_pair(self):
        for release in (44, 45):
            tag = 'edge-20261202.1' if release == 44 else 'edge-f45-20261202.1'
            record = self.record(tag)
            record['schema_version'] = 3
            record['distributions']['fedora']['release'] = release
            with self.subTest(release=release):
                self.assertEqual(site.edge_gate(record, tag, self.sources(), fedora=release), 'train')
                with self.assertRaisesRegex(ValueError, 'pair'):
                    site.edge_gate(record, tag, self.sources(mesa=dict(MESA, revision='5' * 40)), fedora=release)

    def test_the_adopted_train_snapshot_moves_the_edge_feed(self):
        self.assertEqual(site.edge_gate(self.record(), 'edge-20261121.1', self.sources()), 'train')
        with self.assertRaisesRegex(ValueError, 'pair'):
            site.edge_gate(self.record(), 'edge-20261121.1', self.sources(mesa=dict(MESA, revision='5' * 40)))
        with self.assertRaisesRegex(ValueError, 'no adopted Edge train'):
            site.edge_gate(None, 'edge-20261121.1', self.sources())

    def test_a_refresh_keeps_the_exact_qualified_kernel_and_mesa_rpm_digests(self):
        adopted = self.sources()
        adopted_manifest = self.manifest(tag='edge-20261121.1')
        # Userspace RPM (aura) may change on refresh; kernel/Mesa digests must remain identical.
        refreshed_manifest = self.manifest(
            {'kernel-aurora-core-7.3.0-43.rpm': 'a' * 64, 'aura-1.0.0-2.fc44.aarch64.rpm': 'c' * 64},
            tag='edge-20261128.1',
        )
        self.assertEqual(
            site.edge_gate(self.record(), 'edge-20261128.1', self.sources(), adopted,
                           manifest=refreshed_manifest, adopted_manifest=adopted_manifest),
            'refresh',
        )
        # Same signer ID and filename, but different signed kernel RPM digest -> MUST BE REJECTED.
        tampered_manifest = self.manifest(
            {'kernel-aurora-core-7.3.0-43.rpm': 'f' * 64, 'aura-1.0.0-2.fc44.aarch64.rpm': 'c' * 64},
            tag='edge-20261128.1',
        )
        with self.assertRaisesRegex(ValueError, 'adopted Edge train'):
            site.edge_gate(self.record(), 'edge-20261128.1', self.sources(), adopted,
                           manifest=tampered_manifest, adopted_manifest=adopted_manifest)
        # Extra unlisted Edge family package in manifest -> MUST BE REJECTED.
        extra_edge_manifest = self.manifest(
            {'kernel-aurora-core-7.3.0-43.rpm': 'a' * 64, 'mesa-aurora-dri-26.3.0-35.rpm': 'd' * 64},
            tag='edge-20261128.1',
        )
        with self.assertRaisesRegex(ValueError, 'adopted Edge train'):
            site.edge_gate(self.record(), 'edge-20261128.1', self.sources(), adopted,
                           manifest=extra_edge_manifest, adopted_manifest=adopted_manifest)
        # Missing manifests on refresh -> MUST BE REJECTED.
        with self.assertRaisesRegex(ValueError, 'adopted Edge train'):
            site.edge_gate(self.record(), 'edge-20261128.1', self.sources(), adopted)
        for changed in (self.sources(signing_run=44800000000), self.sources(rpms=('kernel-aurora-core-7.3.0-44.rpm',)),
                        dict(self.sources(), mesa_signing_run=44832807927),
                        self.sources(mesa=dict(MESA, revision='5' * 40))):
            with self.subTest(changed=changed):
                with self.assertRaisesRegex(ValueError, 'adopted Edge train'):
                    site.edge_gate(self.record(), 'edge-20261128.1', changed, adopted,
                                   manifest=refreshed_manifest, adopted_manifest=adopted_manifest)
        with self.assertRaisesRegex(ValueError, 'adopted Edge train'):
            site.edge_gate(self.record(), 'edge-20261128.1', self.sources(), None,
                           manifest=refreshed_manifest, adopted_manifest=adopted_manifest)

    def test_snapshot_metadata_path_follows_the_publication_lane(self):
        self.assertEqual(site.lane('edge'), 'edge')
        self.assertEqual(site.lane('stable'), 'testing')
        self.assertEqual(site.lane('testing'), 'testing')
        self.assertTrue(site.publisher('edge').endswith('/publish-edge.yml'))
        self.assertTrue(site.publisher('stable').endswith('/publish.yml'))

    def test_edge_provenance_enforces_single_main_hosted_attestation(self):
        files = {'repository-metadata-edge-20261121.1.tar.gz': b'archive',
                 'edge-sources.json': json.dumps(self.sources()).encode()}
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            for name, data in files.items():
                (directory / name).write_bytes(data)
            hashes = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
            (directory / 'SHA256SUMS').write_text(''.join(f'{digest}  {name}\n' for name, digest in hashes.items()))
            with patch.object(site.subprocess, 'run') as command:
                command.return_value.stdout = json.dumps([make_attestation(hashes)])
                self.assertEqual(site.verify_attestation(directory, 'aurora-silicon/fedora-aurora', 'edge'),
                                 'verified')
                invoked = command.call_args.args[0]
                self.assertIn('--source-ref', invoked)
                self.assertEqual(invoked[invoked.index('--source-ref') + 1], 'refs/heads/main')
                # Split across two different statements -> MUST BE REJECTED.
                split = [
                    make_attestation({'repository-metadata-edge-20261121.1.tar.gz': hashes['repository-metadata-edge-20261121.1.tar.gz']}),
                    make_attestation({'edge-sources.json': hashes['edge-sources.json']}),
                ]
                command.return_value.stdout = json.dumps(split)
                with self.assertRaisesRegex(ValueError, 'every snapshot asset on main'):
                    site.verify_attestation(directory, 'aurora-silicon/fedora-aurora', 'edge')
                # Non-main source ref -> MUST BE REJECTED.
                command.return_value.stdout = json.dumps([make_attestation(hashes, source_ref='refs/heads/feature')])
                with self.assertRaisesRegex(ValueError, 'every snapshot asset on main'):
                    site.verify_attestation(directory, 'aurora-silicon/fedora-aurora', 'edge')
                # Self-hosted runner -> MUST BE REJECTED.
                command.return_value.stdout = json.dumps([make_attestation(hashes, runner_env='self-hosted')])
                with self.assertRaisesRegex(ValueError, 'every snapshot asset on main'):
                    site.verify_attestation(directory, 'aurora-silicon/fedora-aurora', 'edge')
                # Tampered edge-sources.json -> MUST BE REJECTED.
                command.return_value.stdout = json.dumps([make_attestation(hashes)])
                (directory / 'edge-sources.json').write_text('{}')
                with self.assertRaisesRegex(ValueError, 'downloaded snapshot assets'):
                    site.verify_attestation(directory, 'aurora-silicon/fedora-aurora', 'edge')

    def test_refresh_gates_both_authenticated_snapshots_with_signed_manifests(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            train = root / 'train.json'
            train.write_text(json.dumps(self.record()))
            args = SimpleNamespace(repository='aurora-silicon/fedora-aurora', channel='edge', fedora_release=44,
                                   tag='edge-20261128.1', edge_train=train, work=root / 'work',
                                   site=root / 'site', site_url='unused')

            def fetch(repository, tag, channel, destination, work, home, fingerprint, fedora):
                download = work / f'{fedora}-{channel}-download'
                download.mkdir(parents=True)
                (download / 'edge-sources.json').write_text(json.dumps(self.sources()))
                repo_dir = destination / f'{fedora}/{channel}/aarch64'
                repo_dir.mkdir(parents=True)
                (repo_dir / 'manifest.json').write_text(json.dumps(self.manifest(tag=tag)))
                return 'verified'

            with (patch.object(site.lib, 'load_channels', return_value={'channels': {}}),
                  patch.object(site.lib, 'gh', side_effect=AssertionError('separate source download')),
                  patch.object(site, 'keyring', return_value=(root / 'keys', 'key')),
                  patch.object(site, 'fetch_snapshot', side_effect=fetch) as snapshot_fetch,
                  patch.object(site, 'live_repository', side_effect=RuntimeError('gate passed'))):
                with self.assertRaisesRegex(RuntimeError, 'gate passed'):
                    site.assemble(args)
            self.assertEqual([call.args[1] for call in snapshot_fetch.call_args_list],
                             ['edge-20261128.1', 'edge-20261121.1'])


class EdgeBaseProvenanceTests(unittest.TestCase):
    """Real git repo fixtures proving producer run, arch, recipe, SHARED, and asset_base checks."""

    RECIPES = ('kernel-aurora', 'mesa-aurora', 'mesa-aurora-fex-guest', 'aurora-flatpak-gl', 'firefox')

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.repo = self.root / 'repo'
        self.repo.mkdir()
        self.git('init', '-q')
        for name in (*fedoralib.SHARED, '.github/ci/build-rpm-on-gcp.sh'):
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f'shared:{name}\n')
        pins = {}
        for name in self.RECIPES:
            spec = self.repo / 'packages' / name / f'{name}.spec'
            spec.parent.mkdir(parents=True, exist_ok=True)
            header = ''
            if name == 'mesa-aurora-fex-guest':
                header = '# aurora-builder: x86_64\n'
            elif name == 'firefox':
                header = '# aurora-builder: heavy\n'
            spec.write_text(f'{header}Name: {name}\nVersion: 1\nRelease: 1\n')
            pins[name] = {'commit': '1' * 40}
        (self.repo / 'sources.json').write_text(json.dumps(pins, indent=2) + '\n')
        self.commit('initial recipes')
        self.base_commit = self.git('rev-parse', 'HEAD')
        # Second commit changes kernel-aurora only (firefox stays identical and carried).
        (self.repo / 'packages/kernel-aurora/kernel-aurora.spec').write_text(
            'Name: kernel-aurora\nVersion: 1\nRelease: 2\n'
        )
        self.commit('update kernel')
        self.current_commit = self.git('rev-parse', 'HEAD')
        # These fixtures isolate recipe/architecture/job checks. The archive and
        # cryptographic-output boundary is exercised separately below.
        self.producer_patch = patch.object(base_verifier, 'receipt_producer_attempts', return_value=(1,))
        self.producer_patch.start()
        self.addCleanup(self.producer_patch.stop)

    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.repo), *args], text=True).strip()

    def commit(self, message):
        self.git('add', '.')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', message)

    def receipt_for(self, name, fedora, commit=None, arch=None, recipe_inputs=None):
        if commit is not None:
            saved = self.git('rev-parse', 'HEAD')
            self.git('checkout', '-q', commit)
            try:
                inputs = fedoralib.recipe_inputs(self.repo, name, fedora) if recipe_inputs is None else recipe_inputs
            finally:
                self.git('checkout', '-q', saved)
        else:
            inputs = fedoralib.recipe_inputs(self.repo, name, fedora) if recipe_inputs is None else recipe_inputs
        expected_arch = 'x86_64' if name == 'mesa-aurora-fex-guest' else 'aarch64'
        dist = f'fc{fedora}'
        row = {
            'schema': 1, 'package': name, 'succeeded': True,
            'architecture': expected_arch if arch is None else arch,
            'recipe_inputs': inputs,
            'artifacts': [
                {'filename': f'{name}-1-1.{dist}.aarch64.rpm', 'sha256': 'a' * 64, 'bytes': 100},
                {'filename': f'{name}-1-1.{dist}.src.rpm', 'sha256': 'b' * 64, 'bytes': 50},
            ],
        }
        if fedora != 44:
            row['fedora'] = fedora
        return row

    def build_fixture(self, fedora=44, carried=('firefox',), tag=None, prior_tag=None):
        prefix = fedoralib.prefix(fedora)
        tag = tag or f'{prefix}20261130.3'
        prior_tag = prior_tag or f'{prefix}20261125.1'
        dist = f'fc{fedora}'
        files = {f'{name}-1-1.{dist}.aarch64.rpm': '7' * 64 for name in self.RECIPES}
        srpms = {f'{name}-1-1.{dist}.src.rpm': '8' * 64 for name in self.RECIPES if name not in carried}
        checksums = {**files, **srpms}
        manifest = make_manifest(files, tag=tag, channel='testing', fedora=fedora)
        direct_names = [n for n in self.RECIPES if n not in carried]
        builds = {
            'schema': 1,
            'publishing_commit': self.current_commit,
            'base_release': prior_tag if carried else '',
            'builds': [{
                'id': 46481783702, 'run_attempt': 1, 'head_sha': self.current_commit,
                'path': '.github/workflows/rpms.yml', 'event': 'push', 'conclusion': 'success',
            }],
            'receipts': [self.receipt_for(n, fedora, commit=self.current_commit) for n in direct_names],
        }
        prior_builds = {
            'schema': 1,
            'publishing_commit': self.base_commit,
            'base_release': '',
            'builds': [{
                'id': 45517381743, 'run_attempt': 1, 'head_sha': self.base_commit,
                'path': '.github/workflows/rpms.yml', 'event': 'workflow_dispatch', 'conclusion': 'success',
            }],
            'receipts': [self.receipt_for(n, fedora, commit=self.base_commit) for n in carried],
        }
        prior_manifest = make_manifest(
            {f'{n}-1-1.{dist}.aarch64.rpm': '7' * 64 for n in carried},
            tag=prior_tag, channel='testing', fedora=fedora,
        )
        return tag, prior_tag, manifest, builds, checksums, prior_manifest, prior_builds

    def make_api(self, fedora, hosted=True, missing_package=None):
        def api(route, paginate=False):
            if route.endswith(('/actions/runs/46481783702', '/actions/runs/46481783702/attempts/1')):
                return {
                    'id': 46481783702, 'run_attempt': 1, 'head_sha': self.current_commit,
                    'path': '.github/workflows/rpms.yml', 'event': 'push', 'conclusion': 'success',
                    'head_repository': {'full_name': 'aurora-silicon/fedora-aurora'},
                }
            if route.endswith(('/actions/runs/45517381743', '/actions/runs/45517381743/attempts/1')):
                return {
                    'id': 45517381743, 'run_attempt': 1, 'head_sha': self.base_commit,
                    'path': '.github/workflows/rpms.yml', 'event': 'workflow_dispatch', 'conclusion': 'success',
                    'head_repository': {'full_name': 'aurora-silicon/fedora-aurora'},
                }
            group = 'GitHub Actions' if hosted else 'aurora-gcp-arm64'
            if '/46481783702/attempts/1/jobs' in route:
                jobs = []
                for name in ('kernel-aurora', 'mesa-aurora', 'aurora-flatpak-gl'):
                    if name == missing_package:
                        continue
                    jobs.append({'name': f'rpm ({fedora}, {name})', 'conclusion': 'success',
                                 'runner_group_name': group, 'labels': ['ubuntu-24.04-arm']})
                if missing_package != 'mesa-aurora-fex-guest':
                    jobs.append({'name': f'rpm-x86 ({fedora}, mesa-aurora-fex-guest)', 'conclusion': 'success',
                                 'runner_group_name': group, 'labels': ['ubuntu-24.04']})
                return [{'jobs': jobs}]
            if '/45517381743/attempts/1/jobs' in route:
                jobs = []
                if missing_package != 'firefox':
                    jobs.append({'name': f'rpm-heavy ({fedora}, firefox)', 'conclusion': 'success',
                                 'runner_group_name': group, 'labels': ['ubuntu-24.04-arm']})
                return [{'jobs': jobs}]
            raise AssertionError(f'unexpected API route: {route}')
        return api

    def test_valid_direct_and_carried_f44_and_f45_pass_with_real_git_and_hosted_jobs(self):
        for fedora in (44, 45):
            with self.subTest(fedora=fedora):
                tag, prior_tag, manifest, builds, checksums, prior_manifest, prior_builds = self.build_fixture(fedora)
                prior_pkgs = base_verifier.package_digests(
                    prior_manifest, {p['filename']: p['sha256'] for p in prior_manifest['packages']},
                    fedora, tag=prior_tag, repository='aurora-silicon/fedora-aurora',
                )
                with tempfile.TemporaryDirectory() as scratch:
                    base_verifier.verify_index(
                        manifest, builds, checksums, checksums.keys(),
                        prior=lambda ref: (prior_pkgs, prior_builds),
                        check_origin=lambda cur, b, recs: base_verifier.verify_snapshot_producer(
                            b, recs, cur, Path(scratch), fedora=fedora,
                            repository='aurora-silicon/fedora-aurora', root=self.repo,
                            api=self.make_api(fedora, hosted=True),
                        ),
                        fedora=fedora, tag=tag, repository='aurora-silicon/fedora-aurora', root=self.repo,
                    )

    def test_negative_review_repro_empty_builds_wrong_arch_and_tampered_recipe_inputs_rejected(self):
        tag, prior_tag, manifest, builds, checksums, prior_manifest, prior_builds = self.build_fixture(44, carried=())
        # 1. Removed build-run list -> REJECTED.
        no_runs = dict(builds, builds=[])
        with self.assertRaisesRegex(ValueError, 'lacks producing native build runs'):
            base_verifier.verify_index(manifest, no_runs, checksums, checksums.keys(),
                                       fedora=44, tag=tag, root=self.repo)
        # 2. Direct kernel receipt claims x86_64 builder -> REJECTED.
        bad_arch = json.loads(json.dumps(builds))
        for r in bad_arch['receipts']:
            if r['package'] == 'kernel-aurora':
                r['architecture'] = 'x86_64'
        with self.assertRaisesRegex(ValueError, 'receipt architecture'):
            base_verifier.verify_index(manifest, bad_arch, checksums, checksums.keys(),
                                       fedora=44, tag=tag, root=self.repo)
        # 3. Direct kernel receipt tampers recipe_inputs -> REJECTED.
        bad_inputs = json.loads(json.dumps(builds))
        for r in bad_inputs['receipts']:
            if r['package'] == 'kernel-aurora':
                r['recipe_inputs'] = {'kernel-aurora.spec': '0' * 64}
        with self.assertRaisesRegex(ValueError, 'recipe_inputs do not match'):
            base_verifier.verify_index(manifest, bad_inputs, checksums, checksums.keys(),
                                       fedora=44, tag=tag, root=self.repo)
        # 4. Unlisted source RPM -> REJECTED.
        with self.assertRaisesRegex(ValueError, 'differ from the authenticated manifest'):
            base_verifier.verify_index(manifest, builds, checksums, checksums.keys() | {'extra.src.rpm'},
                                       fedora=44, tag=tag, root=self.repo)

    def test_carried_rpm_rejected_when_shared_build_input_changed(self):
        # Change .github/workflows/rpms.yml (a fedoralib.SHARED input) on a new commit.
        (self.repo / '.github/workflows/rpms.yml').write_text('shared:rpms.yml-updated\n')
        self.commit('modify shared rpms.yml')
        self.current_commit = self.git('rev-parse', 'HEAD')
        tag, prior_tag, manifest, builds, checksums, prior_manifest, prior_builds = self.build_fixture(44)
        prior_pkgs = {p['filename']: p['sha256'] for p in prior_manifest['packages']}
        with self.assertRaisesRegex(ValueError, 'shared Fedora build tooling changed'):
            base_verifier.verify_index(
                manifest, builds, checksums, checksums.keys(),
                prior=lambda ref: (prior_pkgs, prior_builds),
                fedora=44, tag=tag, root=self.repo,
            )

    def test_non_hosted_or_missing_producer_job_is_rejected(self):
        tag, prior_tag, manifest, builds, checksums, prior_manifest, prior_builds = self.build_fixture(44)
        prior_pkgs = {p['filename']: p['sha256'] for p in prior_manifest['packages']}
        # Self-hosted runner group -> REJECTED.
        with tempfile.TemporaryDirectory() as scratch:
            with self.assertRaisesRegex(ValueError, 'lack verified rpms.yml producer jobs'):
                base_verifier.verify_index(
                    manifest, builds, checksums, checksums.keys(),
                    prior=lambda ref: (prior_pkgs, prior_builds),
                    check_origin=lambda cur, b, recs: base_verifier.verify_snapshot_producer(
                        b, recs, cur, Path(scratch), fedora=44,
                        repository='aurora-silicon/fedora-aurora', root=self.repo,
                        api=self.make_api(44, hosted=False),
                    ),
                    fedora=44, tag=tag, repository='aurora-silicon/fedora-aurora', root=self.repo,
                )
        # Missing carried firefox heavy job -> REJECTED.
        with tempfile.TemporaryDirectory() as scratch:
            with self.assertRaisesRegex(ValueError, 'lack verified rpms.yml producer jobs: firefox'):
                base_verifier.verify_index(
                    manifest, builds, checksums, checksums.keys(),
                    prior=lambda ref: (prior_pkgs, prior_builds),
                    check_origin=lambda cur, b, recs: base_verifier.verify_snapshot_producer(
                        b, recs, cur, Path(scratch), fedora=44,
                        repository='aurora-silicon/fedora-aurora', root=self.repo,
                        api=self.make_api(44, hosted=True, missing_package='firefox'),
                    ),
                    fedora=44, tag=tag, repository='aurora-silicon/fedora-aurora', root=self.repo,
                )

    def test_mixed_producers_skip_a_run_without_the_recipe(self):
        # A valid snapshot may restore a package removed in a newer producer.
        # That producer must not prevent finding the older package's receipt.
        self.git('rm', '-r', 'packages/firefox')
        self.commit('remove firefox from newer producer')
        self.current_commit = self.git('rev-parse', 'HEAD')
        self.git('checkout', self.base_commit, '--', 'packages/firefox')
        self.commit('restore firefox for the combined publication')
        publication = self.git('rev-parse', 'HEAD')
        _, _, _, direct, _, _, older = self.build_fixture(44)
        receipts = [direct['receipts'][0], older['receipts'][0]]
        builds = {**direct, 'publishing_commit': publication,
                  'builds': direct['builds'] + older['builds'], 'receipts': receipts}

        def verify(candidate):
            with tempfile.TemporaryDirectory() as scratch:
                base_verifier.verify_snapshot_producer(
                    candidate, receipts, publication, Path(scratch), fedora=44,
                    repository='aurora-silicon/fedora-aurora', root=self.repo, api=self.make_api(44))

        with patch.object(base_verifier, 'receipt_producer_attempts', return_value=(1,)) as producer:
            verify(builds)
            self.assertEqual({(call.args[0]['package'], call.args[2]['id']) for call in producer.call_args_list},
                             {('kernel-aurora', 46481783702), ('firefox', 45517381743)})
            with self.assertRaisesRegex(ValueError, 'lack verified rpms.yml producer jobs: firefox'):
                verify({**builds, 'builds': direct['builds']})
        # A present recipe still cannot substitute for a verified artifact.
        with patch.object(base_verifier, 'receipt_producer_attempts', side_effect=lambda receipt, *args:
                          () if receipt['package'] == 'firefox' else (1,)):
            with self.assertRaisesRegex(ValueError, 'lack verified rpms.yml producer jobs: firefox'):
                verify(builds)

    @contextmanager
    def unsigned_producer(self, builds, name, *, gcp=False, fedora=44):
        repo = 'aurora-silicon/fedora-aurora'
        run = builds['builds'][0]
        route = f'repos/{repo}/actions/runs/{run["id"]}'
        uri = f'https://github.com/{repo}/actions/runs/{run["id"]}/attempts/1'
        original = deepcopy(next(row for row in builds['receipts'] if row['package'] == name))
        payloads = {}
        for row in original['artifacts']:
            content = ('original-' + row['filename']).encode()
            payloads[row['filename']] = content
            row.update(sha256=hashlib.sha256(content).hexdigest(), bytes=len(content))
        receipt = deepcopy(original)
        subjects = {row['filename']: row['sha256'] for row in original['artifacts']}
        proof = make_attestation(subjects, runner_env='self-hosted' if gcp else 'github-hosted')
        cert = proof['verificationResult']['signature']['certificate']
        cert.update(sourceRepositoryURI=f'https://github.com/{repo}', sourceRepositoryDigest=run['head_sha'],
                    buildSignerDigest=run['head_sha'], runInvocationURI=uri)
        api_fixture = self.make_api(fedora)
        attempt = api_fixture(f'{route}/attempts/1')
        attempt.update(status='completed', head_branch='main', workflow_id=388336729)
        live_run = dict(attempt)
        jobs = api_fixture(f'{route}/attempts/1/jobs?per_page=50')[0]['jobs']
        if gcp:
            # Testing publishes the run ID and SHA. A later rerun can change
            # the latest attempt while the signed receipt still points to 1.
            run.pop('run_attempt')
            live_run['run_attempt'] = 2
            jobs = [{'name': f'rpm ({fedora}, {name})', 'id': 12345, 'run_id': run['id'], 'run_attempt': 1,
                     'status': 'completed', 'conclusion': 'success',
                     'runner_group_name': 'aurora-gcp-arm64', 'labels': ['aurora-gcp-arm64']}]
            receipt['gcp_provenance'] = {
                'schema': 1, 'run_id': run['id'], 'source_sha': run['head_sha'],
                'rpms': {file: {'sha256': sha, 'invocation_uri': uri, 'job_id': 12345}
                         for file, sha in subjects.items()},
            }

        fixture = SimpleNamespace(receipt=receipt, original=original, payloads=payloads, cert=cert,
                                  subjects=proof['verificationResult']['statement']['subject'],
                                  run=live_run, attempt=attempt, jobs=jobs, digest=None, queries=[], proofs=[proof],
                                  later={})
        archive = None

        def api(endpoint, paginate=False):
            nonlocal archive
            fixture.queries.append(endpoint)
            if endpoint == route:
                return live_run
            if endpoint == f'{route}/attempts/1':
                return attempt
            if endpoint == f'{route}/attempts/1/jobs?per_page=50':
                self.assertTrue(paginate)
                return [{'jobs': []}, {'jobs': jobs}]
            for number, (later_meta, later_jobs) in fixture.later.items():
                if endpoint == f'{route}/attempts/{number}':
                    return later_meta
                if endpoint == f'{route}/attempts/{number}/jobs?per_page=50':
                    self.assertTrue(paginate)
                    return [{'jobs': later_jobs}]
            self.assertEqual(endpoint, f'{route}/artifacts?per_page=100')
            self.assertTrue(paginate)
            data = io.BytesIO()
            with zipfile.ZipFile(data, 'w') as bundle:
                bundle.writestr(f'out/manifests/{name}.json', json.dumps(original))
                for filename, content in payloads.items():
                    bundle.writestr('out/rpms/' + filename, content)
            archive = data.getvalue()
            return [{'artifacts': [{'id': 123, 'name': fedoralib.artifact(name, fedora), 'expired': False,
                                    'digest': fixture.digest or 'sha256:' + hashlib.sha256(archive).hexdigest(),
                                    'workflow_run': {'id': run['id'], 'head_sha': run['head_sha']}}]}]

        real_run, real_output = subprocess.run, subprocess.check_output

        def command(argv, **kwargs):
            if argv[:2] == ['gh', 'api']:
                self.assertEqual(argv[2], f'repos/{repo}/actions/artifacts/123/zip')
                kwargs['stdout'].write(archive)
                return subprocess.CompletedProcess(argv, 0)
            return real_run(argv, **kwargs)

        def verified(argv, **kwargs):
            if argv[:3] != ['gh', 'attestation', 'verify']:
                return real_output(argv, **kwargs)
            anchor = Path(argv[3])
            self.assertEqual(hashlib.sha256(anchor.read_bytes()).hexdigest(), subjects[anchor.name])
            self.assertEqual(argv[argv.index('--repo') + 1], repo)
            self.assertEqual(argv[argv.index('--signer-workflow') + 1], f'{repo}/.github/workflows/rpms.yml')
            self.assertEqual(argv[argv.index('--source-digest') + 1], run['head_sha'])
            if gcp:
                self.assertEqual(argv[argv.index('--source-ref') + 1], 'refs/heads/main')
                self.assertEqual(argv[argv.index('--signer-digest') + 1], run['head_sha'])
                self.assertNotIn('--deny-self-hosted-runners', argv)
            else:
                self.assertIn('--deny-self-hosted-runners', argv)
            return json.dumps(fixture.proofs).encode()

        def check(selected=receipt, *others):
            base_verifier.verify_snapshot_producer(
                builds, [selected, *others], self.current_commit, self.root / 'extracted', fedora=fedora,
                repository=repo, root=self.repo, api=api)

        fixture.check = check
        with patch.object(subprocess, 'run', side_effect=command), \
                patch.object(subprocess, 'check_output', side_effect=verified):
            yield fixture

    def test_unsigned_receipt_is_bound_to_archive_and_exact_attested_attempt(self):
        self.producer_patch.stop()
        _, _, _, direct, _, _, prior = self.build_fixture(44)
        for builds, name in ((direct, 'kernel-aurora'), (prior, 'firefox')):
            with self.subTest(package=name), self.unsigned_producer(builds, name) as f:
                f.check()
                self.assertTrue(any('/attempts/1/jobs?' in route for route in f.queries))
                different = deepcopy(f.receipt)
                different['artifacts'][0]['sha256'] = 'e' * 64
                with self.assertRaisesRegex(ValueError, 'lack verified'):
                    f.check(different)
                with patch.dict(f.cert, runInvocationURI=f.cert['runInvocationURI'][:-1] + '2'):
                    with self.assertRaisesRegex(ValueError, 'lack verified'):
                        f.check()
                f.subjects.pop()
                with self.assertRaisesRegex(ValueError, 'lack verified'):
                    f.check()
                f.digest = 'sha256:' + '0' * 64
                with self.assertRaisesRegex(ValueError, 'artifact digest differs'):
                    f.check()

    def test_managed_x86_receipt_needs_the_x86_job_and_profile(self):
        self.producer_patch.stop()
        for fedora in (44, 45):
            _, _, _, direct, _, _, _ = self.build_fixture(fedora)
            with self.unsigned_producer(direct, 'mesa-aurora-fex-guest', gcp=True, fedora=fedora) as f:
                # A native arm64 job cannot vouch for the x86 recipe.
                with self.assertRaisesRegex(ValueError, 'lack verified'):
                    f.check()
                f.jobs[0].update(name=f'rpm-x86 ({fedora}, mesa-aurora-fex-guest)', runner_group_name='Default',
                                 runner_group_id=1, runner_name='nsc-runner-example',
                                 labels=['namespace-profile-linux-amd64-build'])
                f.check()
                for change in ({'labels': ['namespace-profile-linux-arm64-8x16']}, {'runner_name': 'other'},
                               {'name': f'rpm ({fedora}, mesa-aurora-fex-guest)'}):
                    with self.subTest(fedora=fedora, change=change), patch.dict(f.jobs[0], change):
                        with self.assertRaisesRegex(ValueError, 'lack verified'):
                            f.check()

    def test_gcp_main_receipt_uses_the_original_zip_and_exact_attempt_jobs(self):
        self.producer_patch.stop()
        _, _, _, direct, _, _, _ = self.build_fixture(44)
        with self.unsigned_producer(direct, 'mesa-aurora', gcp=True) as f:
            f.check()
            self.assertTrue(any('/attempts/1/jobs?' in route for route in f.queries))
            evidence = f.receipt['gcp_provenance']
            records = evidence['rpms']
            first, last = records
            for field, obj, change in (
                ('branch', f.run, {'head_branch': 'wip/qualification'}),
                ('live workflow', f.run, {'workflow_id': 18}),
                ('attempt conclusion', f.attempt, {'conclusion': 'cancelled'}),
                ('attempt status', f.attempt, {'status': 'in_progress'}),
                ('attempt branch', f.attempt, {'head_branch': 'wip/qualification'}),
                ('attempt identity', f.attempt, {'run_attempt': 2}),
                ('attempt source', f.attempt, {'head_sha': '0' * 40}),
                ('restricted group', f.jobs[0], {'runner_group_name': 'Default'}),
                ('job attempt', f.jobs[0], {'run_attempt': 2}),
                ('job run', f.jobs[0], {'run_id': 34}),
                ('job package', f.jobs[0], {'name': 'F44 candidate (aura)'}),
                ('certificate ref', f.cert, {'sourceRepositoryRef': 'refs/heads/wip/qualification'}),
                ('certificate signer', f.cert, {'buildSignerDigest': '0' * 40}),
                ('certificate source', f.cert, {'sourceRepositoryDigest': '0' * 40}),
                ('certificate runner', f.cert, {'runnerEnvironment': 'github-hosted'}),
                ('evidence run', evidence, {'run_id': 34}),
                ('evidence source', evidence, {'source_sha': '0' * 40}),
                ('evidence job', records[last], {'job_id': 12346}),
                ('evidence digest', records[last], {'sha256': '0' * 64}),
                ('evidence invocation', records[last], {'invocation_uri': f.cert['runInvocationURI'][:-1] + '2'}),
                ('missing source evidence', evidence, {'rpms': {first: records[first]}}),
                ('builder evidence in ZIP', f.original, {'gcp_provenance': evidence}),
                ('other added field', f.receipt, {'unrecorded': True}),
                ('changed original field type', f.receipt, {'schema': True}),
            ):
                with self.subTest(field=field), patch.dict(obj, change):
                    with self.assertRaisesRegex(ValueError, 'lack verified|failed exact-attempt'):
                        f.check()
            # Matching records and a job from attempt 2 cannot vouch for an
            # attempt 1 statement, even if the wrong job appears in the listing.
            other_uri = f.cert['runInvocationURI'][:-1] + '2'
            with patch.dict(f.jobs[0], run_attempt=2), patch.dict(records[first], invocation_uri=other_uri), \
                    patch.dict(records[last], invocation_uri=other_uri):
                with self.assertRaisesRegex(ValueError, 'lack verified'):
                    f.check()
            f.subjects.append(f.subjects[0])
            with self.assertRaisesRegex(ValueError, 'lack verified'):
                f.check()
            f.subjects.pop()
            f.subjects.pop()
            with self.assertRaisesRegex(ValueError, 'lack verified'):
                f.check()
            del f.payloads[last]
            with self.assertRaisesRegex(ValueError, 'original RPM inventory differs'):
                f.check()

    def test_failed_attempt_counts_only_for_jobs_carried_into_a_later_success(self):
        _, _, _, direct, _, _, _ = self.build_fixture(44)
        hosted = next(row for row in direct['receipts'] if row['package'] == 'aurora-flatpak-gl')
        with self.unsigned_producer(direct, 'mesa-aurora', gcp=True) as f:
            f.jobs[0]['started_at'] = '2026-12-02T08:23:02Z'
            f.jobs.append({'name': 'rpm (44, aurora-flatpak-gl)', 'id': 23456, 'run_attempt': 1,
                           'status': 'completed', 'conclusion': 'success', 'started_at': '2026-12-02T08:17:35Z',
                           'runner_group_name': 'GitHub Actions', 'labels': ['ubuntu-24.04-arm']})
            # Re-running attempt 1's failed jobs carries its successful jobs into
            # attempt 2 under new IDs with their original start times.
            carried = lambda number: [dict(job, id=job['id'] + 1000 * number, run_attempt=number) for job in f.jobs]
            outcome = lambda number, conclusion: dict(f.attempt, run_attempt=number, conclusion=conclusion)
            f.attempt['conclusion'] = 'failure'
            f.run.update(run_attempt=2, conclusion='success')
            f.later[2] = (outcome(2, 'success'), carried(2))
            f.check(f.receipt, hosted)
            # Attempt 2 also failed and attempt 3 succeeded with both carried again.
            f.run['run_attempt'] = 3
            f.later[2] = (outcome(2, 'failure'), carried(2))
            f.later[3] = (outcome(3, 'success'), carried(3))
            f.check(f.receipt, hosted)
            # A completed success does not change: a later failed or running
            # re-run of the whole run leaves the verdict alone.
            f.later[2] = (outcome(2, 'success'), carried(2))
            for state in ({'status': 'completed', 'conclusion': 'failure'}, {'status': 'in_progress', 'conclusion': None}):
                with self.subTest(latest=state), patch.dict(f.run, state):
                    f.later[3] = (dict(outcome(3, None), **state), [])
                    f.check(f.receipt, hosted)
            del f.later[3]
            f.run.update(run_attempt=2, status='completed', conclusion='success')
            # A producing job re-run in attempt 2 (new start time) never counts.
            rerun = carried(2)
            rerun[0]['started_at'] = '2026-12-02T09:05:47Z'
            f.later[2] = (outcome(2, 'success'), rerun)
            with self.assertRaisesRegex(ValueError, 'lack verified rpms.yml producer jobs: mesa-aurora'):
                f.check(f.receipt, hosted)
            for later_jobs, later_conclusion, latest in ((carried(2), 'failure', 2), (carried(2), 'cancelled', 2),
                                                          (carried(2), 'success', 1)):
                with self.subTest(later=later_conclusion, latest=latest), patch.dict(f.run, run_attempt=latest):
                    f.later[2] = (outcome(2, later_conclusion), later_jobs)
                    with self.assertRaisesRegex(ValueError, 'failed exact-attempt'):
                        f.check(f.receipt, hosted)
            f.later[2] = (outcome(2, 'success'), carried(2))
            for state in ({'conclusion': 'cancelled'}, {'status': 'in_progress', 'conclusion': None}):
                with self.subTest(producing=state), patch.dict(f.attempt, state):
                    with self.assertRaisesRegex(ValueError, 'failed exact-attempt|lack verified'):
                        f.check(f.receipt, hosted)
            with patch.dict(f.run, head_sha='0' * 40):
                with self.assertRaisesRegex(ValueError, 'failed (exact-attempt|live producer)'):
                    f.check(f.receipt, hosted)

    def test_hosted_and_gcp_packages_share_the_exact_attempt_job_listing(self):
        _, _, _, direct, _, _, _ = self.build_fixture(44)
        hosted = next(row for row in direct['receipts'] if row['package'] == 'aurora-flatpak-gl')
        with self.unsigned_producer(direct, 'mesa-aurora', gcp=True) as f:
            hosted_job = {'name': 'rpm (44, aurora-flatpak-gl)', 'conclusion': 'success',
                          'runner_group_name': 'GitHub Actions', 'labels': ['ubuntu-24.04-arm']}
            f.jobs.append(hosted_job)
            f.check(f.receipt, hosted)
            self.assertEqual(sum('/attempts/1/jobs?' in route for route in f.queries), 1)
            # A hosted job cannot substitute for a failed GCP evidence check.
            f.jobs[0] = dict(hosted_job, name='rpm (44, mesa-aurora)')
            with self.assertRaisesRegex(ValueError, 'lack verified rpms.yml producer jobs: mesa-aurora'):
                f.check(f.receipt, hosted)

    def test_gcp_published_attempt_survives_later_reruns_and_statement_order(self):
        self.producer_patch.stop()
        for fedora in (44, 45):
            _, _, _, direct, _, _, prior = self.build_fixture(fedora, carried=('mesa-aurora',))
            for builds, name in ((direct, 'kernel-aurora'), (prior, 'mesa-aurora')):
                with self.subTest(fedora=fedora, package=name), self.unsigned_producer(
                        builds, name, gcp=True, fedora=fedora) as f:
                    for status, conclusion in (('completed', 'failure'), ('completed', 'cancelled'),
                                               ('in_progress', None)):
                        with patch.dict(f.run, status=status, conclusion=conclusion):
                            f.check()
                    matching = f.proofs[0]
                    unrelated = deepcopy(matching)
                    unrelated['verificationResult']['signature']['certificate']['runInvocationURI'] = (
                        f.cert['runInvocationURI'][:-1] + '2')
                    for statements in ([unrelated, matching], [matching, unrelated]):
                        f.proofs[:] = statements
                        f.check()
                    self.assertFalse(any('/attempts/2' in route for route in f.queries))
                    f.proofs[:] = [unrelated]
                    with self.assertRaisesRegex(ValueError, 'lack verified'):
                        f.check()

    def test_native_workflow_without_retired_helper(self):
        (self.repo / '.github/ci/build-rpm-on-gcp.sh').unlink()
        (self.repo / '.github/workflows/rpms.yml').write_bytes((ROOT / '.github/workflows/rpms.yml').read_bytes())
        self.commit('native runner workflow')
        current = self.git('rev-parse', 'HEAD')
        self.assertTrue(base_verifier.git_shared_equal(self.repo, current, current))
        self.assertFalse(base_verifier.git_shared_equal(self.repo, current, self.base_commit))

    def test_historical_hosted_shared_input_absence_is_narrow(self):
        path = self.repo / '.github/ci/build-rpm-on-gcp.sh'
        path.unlink()
        self.commit('historical tree without GCP helper')
        historical = self.git('rev-parse', 'HEAD')
        self.base_commit = self.current_commit = historical
        _, _, _, builds, _, _, _ = self.build_fixture(44)
        base_verifier.verify_snapshot_producer(
            builds, builds['receipts'], historical, self.root / 'historical',
            fedora=44, repository='aurora-silicon/fedora-aurora', root=self.repo, api=self.make_api(44))
        self.assertFalse(base_verifier.git_shared_equal(self.repo, historical, historical))
        self.assertFalse(base_verifier.git_shared_equal(
            self.repo, historical, '0' * 40, legacy_hosted=True))
        gcp = deepcopy(builds['receipts'])
        gcp[0]['gcp_provenance'] = {}
        with self.assertRaisesRegex(ValueError, 'shared Fedora build tooling changed'):
            base_verifier.verify_snapshot_producer(
                builds, gcp, historical, self.root / 'gcp-history', fedora=44, root=self.repo)
        path.write_text('new helper\n')
        self.commit('introduce GCP input')
        newer = self.git('rev-parse', 'HEAD')
        self.assertFalse(base_verifier.git_shared_equal(self.repo, historical, newer, legacy_hosted=True))
        self.assertFalse(base_verifier.git_shared_equal(self.repo, newer, historical, legacy_hosted=True))
        path.unlink()
        (self.repo / '.github/workflows/rpms.yml').unlink()
        self.commit('missing mandatory historical input')
        broken = self.git('rev-parse', 'HEAD')
        self.assertFalse(base_verifier.git_shared_equal(self.repo, broken, broken, legacy_hosted=True))

    def test_manifest_asset_base_is_bound_to_requested_current_and_predecessor_tags(self):
        tag, prior_tag, manifest, builds, checksums, prior_manifest, prior_builds = self.build_fixture(44, carried=())
        # Current manifest points at another same-release tag -> REJECTED.
        swapped = dict(manifest, asset_base='https://github.com/aurora-silicon/fedora-aurora/releases/download/testing-20261130.2')
        with self.assertRaisesRegex(ValueError, 'asset_base'):
            base_verifier.package_digests(swapped, checksums, 44, tag=tag, repository='aurora-silicon/fedora-aurora')
        # Current manifest points at another repo -> REJECTED.
        foreign = dict(manifest, asset_base=f'https://github.com/evil/fedora-aurora/releases/download/{tag}')
        with self.assertRaisesRegex(ValueError, 'asset_base'):
            base_verifier.package_digests(foreign, checksums, 44, tag=tag, repository='aurora-silicon/fedora-aurora')
        # Predecessor manifest points at another tag -> REJECTED.
        swapped_prior = dict(prior_manifest, asset_base='https://github.com/aurora-silicon/fedora-aurora/releases/download/testing-20261124.4')
        with self.assertRaisesRegex(ValueError, 'asset_base'):
            base_verifier.package_digests(
                swapped_prior, {p['filename']: p['sha256'] for p in swapped_prior['packages']},
                44, tag=prior_tag, repository='aurora-silicon/fedora-aurora',
            )

    def test_verify_records_immutable_publication_digests_and_rejects_tampering(self):
        tag, _, manifest, builds, _, _, _ = self.build_fixture(44, carried=())
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp) / 'base'
            base.mkdir()
            rpms = {}
            for row in manifest['packages']:
                name = row['filename']
                data = f'rpm:{name}'.encode()
                (base / name).write_bytes(data)
                rpms[name] = hashlib.sha256(data).hexdigest()
                row['sha256'] = rpms[name]
            manifest_data = json.dumps(manifest).encode()
            builds_data = json.dumps(builds).encode()
            (base / 'manifest.json').write_bytes(manifest_data)
            (base / 'builds.json').write_bytes(builds_data)
            sums = dict(rpms)
            sums['manifest.json'] = hashlib.sha256(manifest_data).hexdigest()
            sums['builds.json'] = hashlib.sha256(builds_data).hexdigest()
            (base / 'SHA256SUMS').write_text(''.join(f'{h}  {n}\n' for n, h in sorted(sums.items())))
            record = base_verifier.verify(base, fedora=44, tag=tag, root=self.repo)
            self.assertEqual(record, {'packaging_commit': self.current_commit,
                                      'manifest_sha256': sums['manifest.json'],
                                      'builds_sha256': sums['builds.json']})
            # Wrong requested tag -> REJECTED.
            with self.assertRaisesRegex(ValueError, 'asset_base'):
                base_verifier.verify(base, fedora=44, tag='testing-20261130.9', root=self.repo)
            # Tampering builds.json against SHA256SUMS -> REJECTED.
            (base / 'builds.json').write_bytes(builds_data + b' ')
            with self.assertRaisesRegex(ValueError, 'builds.json is outside the authenticated asset list'):
                base_verifier.verify(base, fedora=44, tag=tag, root=self.repo)
            # Symlink RPMs -> REJECTED.
            (base / 'builds.json').write_bytes(builds_data)
            (base / 'evil-1-1.fc44.aarch64.rpm').symlink_to(base / 'manifest.json')
            with self.assertRaisesRegex(ValueError, 'unsafe RPM path'):
                base_verifier.verify(base, fedora=44, tag=tag, root=self.repo)


class EdgeSnapshotTests(unittest.TestCase):
    base = [('kernel-aurora-core.aarch64', 'kernel-aurora-core-7.3.0-41.fc44.aurora.aarch64.rpm'),
            ('mesa-aurora-vulkan-drivers.aarch64', 'mesa-aurora-vulkan-drivers-26.3.0-30.fc44.aurora.aarch64.rpm'),
            ('aura.aarch64', 'aura-1.0.0.b13.1-2.fc44.aarch64.rpm'),
            ('aurora-platform-core.noarch', 'aurora-platform-core-44-46.fc44.noarch.rpm')]
    edge = [('kernel-aurora-core.aarch64', 'kernel-aurora-core-7.3.0-43.fc44.aurora.aarch64.rpm'),
            ('kernel-aurora-modules-extra.aarch64', 'kernel-aurora-modules-extra-7.3.0-43.fc44.aurora.aarch64.rpm'),
            ('mesa-aurora-vulkan-drivers.aarch64', 'mesa-aurora-vulkan-drivers-26.3.0-35.fc44.aurora.aarch64.rpm'),
            ('aurora-flatpak-gl.aarch64', 'aurora-flatpak-gl-26.3.0-35.fc44.aurora.aarch64.rpm')]

    def test_edge_packages_replace_their_base_identities(self):
        keep, add = snapshot.plan(self.base, self.edge)
        self.assertEqual(keep, ['aura-1.0.0.b13.1-2.fc44.aarch64.rpm', 'aurora-platform-core-44-46.fc44.noarch.rpm'])
        self.assertEqual(add, sorted(name for _, name in self.edge))

    def test_a_mesa_replacement_signer_supplies_the_mesa_family(self):
        stale = self.edge + [('mesa-aurora-dri-drivers.aarch64', 'mesa-aurora-dri-drivers-26.3.0-34.fc44.aurora.aarch64.rpm')]
        stale = [row if not row[0].startswith('mesa-aurora-vulkan') else
                 (row[0], 'mesa-aurora-vulkan-drivers-26.3.0-34.fc44.aurora.aarch64.rpm') for row in stale]
        mesa = [('mesa-aurora-vulkan-drivers.aarch64', 'mesa-aurora-vulkan-drivers-26.3.0-35.fc44.aurora.aarch64.rpm'),
                ('mesa-aurora-dri-drivers.aarch64', 'mesa-aurora-dri-drivers-26.3.0-35.fc44.aurora.aarch64.rpm'),
                ('aurora-flatpak-gl.aarch64', 'aurora-flatpak-gl-26.3.0-35.fc44.aurora.aarch64.rpm')]
        keep, add, sources = snapshot.plan(self.base, stale, mesa, sources=True)
        self.assertNotIn('mesa-aurora-vulkan-drivers-26.3.0-34.fc44.aurora.aarch64.rpm', add)
        self.assertIn('mesa-aurora-vulkan-drivers-26.3.0-35.fc44.aurora.aarch64.rpm', add)
        self.assertIn('kernel-aurora-core-7.3.0-43.fc44.aurora.aarch64.rpm', add)
        self.assertEqual(sources['mesa-aurora-dri-drivers-26.3.0-35.fc44.aurora.aarch64.rpm'], 'mesa')
        self.assertEqual(sources['kernel-aurora-core-7.3.0-43.fc44.aurora.aarch64.rpm'], 'edge')
        with self.assertRaisesRegex(ValueError, 'not a Mesa package'):
            snapshot.plan(self.base, stale, mesa + [self.edge[0]])

    def test_a_base_only_family_package_is_refused(self):
        base = self.base + [('mesa-aurora-extra.aarch64', 'mesa-aurora-extra-26.3.0-30.fc44.aurora.aarch64.rpm')]
        with self.assertRaisesRegex(ValueError, 'mesa-aurora-extra'):
            snapshot.plan(base, self.edge)
        base = self.base + [('kernel-aurora-devel.aarch64', 'kernel-aurora-devel-7.3.0-41.fc44.aurora.aarch64.rpm')]
        with self.assertRaisesRegex(ValueError, 'not replaced'):
            snapshot.plan(base, self.edge)

    def test_only_kernel_and_mesa_packages_may_come_from_the_edge_build(self):
        with self.assertRaisesRegex(ValueError, 'not a kernel or Mesa'):
            snapshot.plan(self.base, self.edge + [('aura.aarch64', 'aura-1.0.0.b14-1.fc44.aarch64.rpm')])

    def test_each_package_family_has_one_version(self):
        mixed = self.edge + [('mesa-aurora-dri-drivers.aarch64',
                              'mesa-aurora-dri-drivers-26.3.0-34.fc44.aurora.aarch64.rpm')]
        with self.assertRaisesRegex(ValueError, 'one version'):
            snapshot.plan(self.base, mixed)

    def test_packaged_sources_are_the_aurora_edge_pair(self):
        sources = {'kernel-aurora': {'commit': LINUX['revision']}, 'mesa-aurora': {'commit': MESA['revision']},
                   'mesa-aurora-fex-guest': {'commit': MESA['revision']}}
        trees = {'linux': LINUX['tree'], 'mesa': MESA['tree']}
        self.assertEqual(snapshot.packaged_sources(sources, trees),
                         {'linux': dict(LINUX, branch='main'), 'mesa': dict(MESA, branch='aurora-wip')})
        self.assertEqual(snapshot.packaged_sources(sources, trees, legacy_v1_branches=True),
                         {'linux': LINUX, 'mesa': MESA})
        sources['mesa-aurora-fex-guest']['commit'] = '6' * 40
        with self.assertRaisesRegex(ValueError, 'one Mesa'):
            snapshot.packaged_sources(sources, trees)

    def test_adopted_v1_f44_same_pair_refresh_preserves_branches_and_checks_signed_digests(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            base, edge = root / 'base', root / 'edge'
            base.mkdir()
            edge.mkdir()
            files = {}
            base_rows = [
                ('kernel-aurora-core', '7.3.0-41', b'old-kernel'),
                ('mesa-aurora-vulkan-drivers', '26.3.0-30', b'old-mesa'),
                ('aura', '1.0.0.b18-2', b'new-aura-userspace'),
            ]
            for pkg, ver, body in base_rows:
                fn = f'{pkg}-{ver}.fc44.aurora.aarch64.rpm'
                (base / fn).write_bytes(body)
                files[fn] = pkg + '.aarch64'
            edge_rows = [
                ('kernel-aurora-core', '7.3.0-43', b'signed-edge-kernel-v1'),
                ('mesa-aurora-vulkan-drivers', '26.3.0-34', b'signed-edge-mesa-v1'),
            ]
            edge_digests = {}
            for pkg, ver, body in edge_rows:
                fn = f'{pkg}-{ver}.fc44.aurora.aarch64.rpm'
                (edge / fn).write_bytes(body)
                files[fn] = pkg + '.aarch64'
                edge_digests[fn] = hashlib.sha256(body).hexdigest()
            sources = {'kernel-aurora': {'commit': LINUX['revision']}, 'mesa-aurora': {'commit': MESA['revision']}}
            (root / 'sources.json').write_text(json.dumps(sources))
            (root / 'trees.json').write_text(json.dumps({'linux': LINUX['tree'], 'mesa': MESA['tree']}))
            train = {
                'schema_version': 1, 'release': 'alpha.4', 'pair': {'linux': LINUX, 'mesa': MESA},
                'distributions': {'fedora': {'repository': 'aurora-silicon/fedora-aurora', 'snapshot': 'edge-20261121.1'}},
            }
            adopted_sources = {
                'schema': 1, 'channel': 'edge', 'signing_run': 44700000001, 'mesa_signing_run': None,
                'packaged_sources': {'linux': LINUX, 'mesa': MESA},
                'edge_rpms': sorted(edge_digests),
            }
            adopted_manifest = make_manifest(
                {**edge_digests, 'aura-1.0.0.b18-1.fc44.aurora.aarch64.rpm': 'e' * 64},
                tag='edge-20261121.1', channel='edge', fedora=44,
            )
            (root / 'train.json').write_text(json.dumps(train))
            (root / 'adopted-sources.json').write_text(json.dumps(adopted_sources))
            (root / 'adopted-manifest.json').write_text(json.dumps(adopted_manifest))
            argv = [
                'edge-snapshot', '--base', str(base), '--edge', str(edge), '--signing-run', '44700000001',
                '--sources', str(root / 'sources.json'), '--trees', str(root / 'trees.json'),
                '--output', str(root / 'out'), '--record', str(root / 'record.json'),
                '--base-release', 'testing-20261201.1',
                '--adopted-train', str(root / 'train.json'),
                '--adopted-sources', str(root / 'adopted-sources.json'),
                '--adopted-manifest', str(root / 'adopted-manifest.json'),
            ]
            with patch.object(sys, 'argv', argv), patch.object(snapshot, 'identity', lambda p: files[p.name]):
                snapshot.main()
            record = json.loads((root / 'record.json').read_text())
            self.assertEqual(record['packaged_sources'], {'linux': LINUX, 'mesa': MESA})
            self.assertNotIn('kernel_release', record)
            # And channel-site edge_gate accepts this refresh with matching signed manifest digests.
            refresh_manifest = make_manifest(
                {**edge_digests, 'aura-1.0.0.b18-2.fc44.aurora.aarch64.rpm': hashlib.sha256(b'new-aura-userspace').hexdigest()},
                tag='edge-20261201.2', channel='edge', fedora=44,
            )
            self.assertEqual(
                site.edge_gate(train, 'edge-20261201.2', record, adopted_sources, fedora=44,
                               manifest=refresh_manifest, adopted_manifest=adopted_manifest),
                'refresh',
            )
            # Tampering signed kernel bytes while keeping filename and signing_run -> REJECTED.
            (edge / 'kernel-aurora-core-7.3.0-43.fc44.aurora.aarch64.rpm').write_bytes(b'tampered-kernel')
            argv_bad = [x if x != str(root / 'out') else str(root / 'out2') for x in argv]
            with patch.object(sys, 'argv', argv_bad), patch.object(snapshot, 'identity', lambda p: files[p.name]):
                with self.assertRaisesRegex(ValueError, 'digests differ from the adopted signed manifest'):
                    snapshot.main()
            self.assertFalse((root / 'out2').exists())

    def test_signed_base_copies_every_binary_rpm_and_records_the_published_pair(self):
        rows = [('kernel-aurora-core', b'kernel'), ('mesa-aurora-vulkan-drivers', b'mesa'), ('aura', b'aura')]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            base = root / 'base'
            base.mkdir()
            files = {}
            for package, contents in rows:
                name = f'{package}-1-1.fc45.aurora.aarch64.rpm'
                (base / name).write_bytes(contents)
                files[name] = package + '.aarch64'
            (base / 'kernel-aurora-1-1.fc45.src.rpm').write_bytes(b'source')
            (base / 'mesa-aurora-1-1.fc45.nosrc.rpm').write_bytes(b'limited source')
            sources = {'kernel-aurora': {'commit': LINUX['revision']},
                       'mesa-aurora': {'commit': MESA['revision']}}
            (root / 'sources.json').write_text(json.dumps(sources))
            (root / 'trees.json').write_text(json.dumps({'linux': LINUX['tree'], 'mesa': MESA['tree']}))
            publication = {'packaging_commit': '5' * 40}
            (root / 'base.json').write_text(json.dumps(publication))
            args = ['edge-snapshot', '--base', str(base), '--signed-base', '--sources', str(root / 'sources.json'),
                    '--trees', str(root / 'trees.json'), '--output', str(root / 'out'),
                    '--record', str(root / 'record.json'), '--base-record', str(root / 'base.json'),
                    '--base-release', 'testing-f45-20261121.1']
            with patch.object(sys, 'argv', args), patch.object(snapshot, 'identity', lambda path: files[path.name]):
                snapshot.main()
            self.assertEqual({name: (base / name).read_bytes() for name in files},
                             {path.name: path.read_bytes() for path in (root / 'out').iterdir()})
            record = json.loads((root / 'record.json').read_text())
            self.assertEqual(record['base_publication'], publication)
            self.assertEqual(len(record['edge_rpms']), 2)

    def test_fedora_44_signed_base_snapshot_records_default_branches_and_linux_release_digest(self):
        rows = [('kernel-aurora-core', b'kernel44'), ('mesa-aurora-vulkan-drivers', b'mesa44'),
                ('aurora-flatpak-gl', b'flatpak44'), ('aura', b'aura44')]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            base = root / 'base'
            base.mkdir()
            files = {}
            for package, contents in rows:
                ver = '7.3.0-49' if package.startswith('kernel') else '26.3.0-38' if 'mesa' in package or 'flatpak' in package else '1.0.0.b18-1'
                name = f'{package}-{ver}.fc44.aurora.aarch64.rpm'
                (base / name).write_bytes(contents)
                files[name] = package + '.aarch64'
            (base / 'kernel-aurora-7.3.0-49.fc44.src.rpm').write_bytes(b'srpm')
            sources = {'kernel-aurora': {'commit': LINUX['revision']},
                       'mesa-aurora': {'commit': MESA['revision']},
                       'mesa-aurora-fex-guest': {'commit': MESA['revision']}}
            (root / 'sources.json').write_text(json.dumps(sources))
            linux_digest = 'd' * 64
            (root / 'trees.json').write_text(json.dumps({'linux': LINUX['tree'], 'mesa': MESA['tree'],
                                                         'linux_release_sha256': linux_digest}))
            publication = {'packaging_commit': 'e' * 40, 'manifest_sha256': 'f' * 64, 'builds_sha256': '0' * 64}
            (root / 'base.json').write_text(json.dumps(publication))
            args = ['edge-snapshot', '--base', str(base), '--signed-base', '--sources', str(root / 'sources.json'),
                    '--trees', str(root / 'trees.json'), '--output', str(root / 'out'),
                    '--record', str(root / 'record.json'), '--base-record', str(root / 'base.json'),
                    '--base-release', 'testing-20261201.1']
            with patch.object(sys, 'argv', args), patch.object(snapshot, 'identity', lambda path: files[path.name]):
                snapshot.main()
            record = json.loads((root / 'record.json').read_text())
            self.assertIsNone(record['signing_run'])
            self.assertIsNone(record['mesa_signing_run'])
            self.assertEqual(record['base_release'], 'testing-20261201.1')
            self.assertEqual(record['base_publication'], publication)
            self.assertEqual(record['kernel_release'], {'tag': 'aurora-edge', 'source_sha256': linux_digest})
            self.assertEqual(record['packaged_sources'],
                             {'linux': dict(LINUX, branch='main'), 'mesa': dict(MESA, branch='aurora-wip')})
            self.assertEqual(len(record['edge_rpms']), 3)
            # Refusing --signed-base combined with --signing-run.
            bad_args = ['edge-snapshot', '--base', str(base), '--signed-base', '--signing-run', '12345',
                        '--sources', str(root / 'sources.json'), '--trees', str(root / 'trees.json'),
                        '--output', str(root / 'out2'), '--record', str(root / 'record2.json'),
                        '--base-record', str(root / 'base.json'), '--base-release', 'testing-20261201.1']
            with patch.object(sys, 'argv', bad_args), patch.object(snapshot, 'identity', lambda path: files[path.name]):
                with self.assertRaises(SystemExit):
                    snapshot.main()


class ImageProofTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / 'root'
        krel = '7.3.0-43.fc44.aurora.aarch64'
        (self.root / f'usr/lib/modules/{krel}').mkdir(parents=True)
        (self.root / f'usr/lib/modules/{krel}/vmlinuz').write_bytes(b'kernel image')
        (self.root / 'usr/lib64').mkdir(parents=True)
        (self.root / 'usr/lib64/libvulkan_asahi.so').write_bytes(b'mesa dso')
        (self.root / 'etc/yum.repos.d').mkdir(parents=True)
        (self.root / 'etc/yum.repos.d/aurora.repo').write_text(
            '[aurora]\nbaseurl=https://aurorasilicon.org/fedora-aurora/$releasever/edge/aarch64\nenabled=1\n')
        self.sources = {'linux': LINUX, 'mesa': MESA}

    def test_fedora_45_images_record_the_matching_snapshot_feed(self):
        tag = 'edge-f45-20261121.1'
        result = proof.proof(self.root, 'fedora-gnome', tag, self.sources, fedora=45)
        self.assertEqual(result['snapshot'], tag)
        self.assertEqual(result['feed'], 'https://aurorasilicon.org/fedora-aurora/45/edge/aarch64')

    def test_proof_records_the_edge_build_the_image_carries(self):
        result = proof.proof(self.root, 'fedora-gnome', 'edge-20261121.1', self.sources)
        self.assertEqual(result['schema'], 2)
        self.assertEqual(result['channel'], 'edge')
        self.assertEqual(result['feed'], 'https://aurorasilicon.org/fedora-aurora/44/edge/aarch64')
        self.assertEqual(result['packaged_sources'], self.sources)
        self.assertEqual(result['files']['kernelImageSHA256'], 'sha256:' + hashlib.sha256(b'kernel image').hexdigest())
        self.assertEqual(result['files']['mesaDsoSHA256'], 'sha256:' + hashlib.sha256(b'mesa dso').hexdigest())

    def test_proof_records_the_renamed_vulkan_driver_first(self):
        # Mesa renamed libvulkan_asahi.so to libvulkan_aurora.so.
        (self.root / 'usr/lib64/libvulkan_aurora.so').write_bytes(b'renamed mesa dso')
        result = proof.proof(self.root, 'fedora-gnome', 'edge-20261121.1', self.sources)
        self.assertEqual(result['files']['mesaDsoSHA256'], 'sha256:' + hashlib.sha256(b'renamed mesa dso').hexdigest())
        (self.root / 'usr/lib64/libvulkan_asahi.so').unlink()
        result = proof.proof(self.root, 'fedora-gnome', 'edge-20261121.1', self.sources)
        self.assertEqual(result['files']['mesaDsoSHA256'], 'sha256:' + hashlib.sha256(b'renamed mesa dso').hexdigest())

    def test_image_without_a_vulkan_driver_has_no_proof(self):
        (self.root / 'usr/lib64/libvulkan_asahi.so').unlink()
        with self.assertRaises(FileNotFoundError):
            proof.proof(self.root, 'fedora-gnome', 'edge-20261121.1', self.sources)

    def test_an_image_that_follows_another_feed_has_no_proof(self):
        for text in ('[aurora]\nbaseurl=https://aurorasilicon.org/fedora-aurora/$releasever/testing/aarch64\nenabled=1\n',
                     '[aurora]\nbaseurl=https://aurorasilicon.org/fedora-aurora/$releasever/edge/aarch64\nenabled=0\n'):
            with self.subTest(text=text):
                (self.root / 'etc/yum.repos.d/aurora.repo').write_text(text)
                with self.assertRaisesRegex(ValueError, 'Edge feed'):
                    proof.proof(self.root, 'fedora-gnome', 'edge-20261121.1', self.sources)

    def test_lab_only_kernel_arguments_are_refused(self):
        kiwi = self.root.parent / 'config.xml'
        clean = '<image><preferences><type image="oem" kernelcmdline="quiet loglevel=3 user4k=on"/></preferences></image>'
        kiwi.write_text(clean)
        (self.root / 'etc/kernel').mkdir(parents=True)
        (self.root / 'etc/kernel/cmdline').write_text('root=UUID=x ro quiet user4k=on\n')
        proof.proof(self.root, 'fedora-kde', 'edge-20261121.1', self.sources, kiwi)
        for argument in ('systemd.debug_shell', 'systemd.debug_shell=1', 'panic=30', 'systemd.watchdog_sec=60',
                         'rd.break', 'rd.break=pre-mount'):
            with self.subTest(argument=argument, source='cmdline'):
                (self.root / 'etc/kernel/cmdline').write_text('root=UUID=x ro ' + argument + '\n')
                with self.assertRaisesRegex(ValueError, 'lab-only'):
                    proof.proof(self.root, 'fedora-kde', 'edge-20261121.1', self.sources, kiwi)
            with self.subTest(argument=argument, source='kiwi'):
                (self.root / 'etc/kernel/cmdline').write_text('root=UUID=x ro quiet\n')
                kiwi.write_text(clean.replace('user4k=on', 'user4k=on ' + argument))
                with self.assertRaisesRegex(ValueError, 'lab-only'):
                    proof.proof(self.root, 'fedora-kde', 'edge-20261121.1', self.sources, kiwi)
                kiwi.write_text(clean)

    def test_two_kernels_are_refused(self):
        (self.root / 'usr/lib/modules/7.3.0-41.fc44.aurora.aarch64').mkdir()
        (self.root / 'usr/lib/modules/7.3.0-41.fc44.aurora.aarch64/vmlinuz').write_bytes(b'old')
        with self.assertRaisesRegex(ValueError, 'one kernel'):
            proof.proof(self.root, 'fedora-kde', 'edge-20261121.1', self.sources)


class BuildRepositoryTests(unittest.TestCase):
    def test_edge_images_build_from_the_snapshot_and_follow_the_feed(self):
        with tempfile.TemporaryDirectory() as temporary:
            repository = Path(temporary) / '44/edge/aarch64'
            (repository / 'repodata').mkdir(parents=True)
            (repository / 'repodata/repomd.xml').write_text('<repomd/>')
            (repository / 'repodata/repomd.xml.asc').write_text('signature')
            feed = 'https://aurorasilicon.org/fedora-aurora/$releasever/edge/aarch64'
            self.assertEqual(configure.build_source(feed, repository), repository.resolve().as_uri())
            self.assertEqual(configure.build_source(feed, None), feed)
            with self.assertRaisesRegex(ValueError, 'Edge feed'):
                configure.build_source('https://aurorasilicon.org/fedora-aurora/$releasever/testing/aarch64', repository)
            (repository / 'repodata/repomd.xml.asc').unlink()
            with self.assertRaisesRegex(ValueError, 'signed'):
                configure.build_source(feed, repository)


class WorkflowTests(unittest.TestCase):
    def test_automatic_images_keep_the_selected_fedora_release(self):
        text = (ROOT / '.github/workflows/deploy-snapshot.yml').read_text()
        job = text.split('\n  images:\n', 1)[1]
        self.assertIn("FEDORA_RELEASE: ${{ inputs.fedora-release || '44' }}", job)
        script = textwrap.dedent(job.split('        run: |\n', 1)[1])
        stub = 'gh() { printf "%s\\n" "$*"; }; export -f gh\n'
        for release in ('44', '45'):
            env = dict(os.environ, FEDORA_RELEASE=release, TAG='fixture',
                       GITHUB_REPOSITORY='fixture/repo', GITHUB_STEP_SUMMARY=os.devnull)
            result = subprocess.run(['bash', '-eu', '-c', stub + script],
                                    env=env, text=True, capture_output=True, check=True)
            calls = result.stdout.splitlines()
            self.assertEqual(len(calls), 3)
            for profile, call in zip(('fedora-minimal', 'fedora-kde', 'fedora-gnome'), calls):
                self.assertIn(f'-f profile={profile}', call)
                self.assertIn(f'-f fedora-release={release}', call)

    def test_testing_authentication_requires_complete_binary_inventory_in_both_modes(self):
        text = (ROOT / '.github/workflows/publish-edge.yml').read_text()
        block = text.split('      - name: Authenticate the Testing base snapshot\n', 1)[1]
        script = textwrap.dedent(block.split('        run: |\n', 1)[1].split('      - id: packaged-sources', 1)[0])
        # Run the real shared authentication prefix, before the signed-base-only
        # producer check and source extraction (which have separate coverage).
        script = script.split('if [[ $SIGNED_BASE == true ]]; then\n  python3 scripts/verify-edge-base.py', 1)[0]
        self.assertIn('verify_binary_inventory', script)
        self.assertNotIn('python3 scripts/verify-edge-base.py', script)
        stub = """gh() {
          if [[ $1 == release ]]; then
            mkdir base
            cp "$FIXTURE"/*.rpm "$FIXTURE"/manifest.json "$FIXTURE"/SHA256SUMS "$FIXTURE"/builds.json base/
          else
            cat "$FIXTURE/proof.json"
          fi
        }; export -f gh
        """
        for fedora in (44, 45):
            for signed in ('true', 'false'):
                with self.subTest(fedora=fedora, signed=signed), tempfile.TemporaryDirectory() as temporary:
                    directory = Path(temporary)
                    fixture = directory / 'fixture'
                    fixture.mkdir()
                    tag = fedoralib.prefix(fedora) + '20261201.1'
                    names = [f'aura-1-1.fc{fedora}.aarch64.rpm', f'mesa-1-1.fc{fedora}.aarch64.rpm']
                    data = {name: name.encode() for name in names}
                    hashes = {name: hashlib.sha256(content).hexdigest() for name, content in data.items()}
                    manifest = make_manifest(hashes, tag=tag, channel='testing', fedora=fedora)
                    metadata = {'manifest.json': json.dumps(manifest).encode(),
                                'builds.json': json.dumps({'publishing_commit': 'a' * 40}).encode()}
                    for name, content in {**data, **metadata}.items():
                        (fixture / name).write_bytes(content)
                        hashes[name] = hashlib.sha256(content).hexdigest()
                    (fixture / 'SHA256SUMS').write_text(''.join(f'{sha}  {name}\n' for name, sha in hashes.items()))
                    (fixture / 'proof.json').write_text(json.dumps([make_attestation(hashes)]))
                    counter = 0

                    def run():
                        nonlocal counter
                        counter += 1
                        cwd = directory / f'run-{counter}'
                        cwd.mkdir()
                        (cwd / 'scripts').symlink_to(ROOT / 'scripts', target_is_directory=True)
                        (cwd / 'keys').symlink_to(ROOT / 'keys', target_is_directory=True)
                        return subprocess.run(['bash', '-eu', '-c', stub + script], cwd=cwd,
                                              env={**os.environ, 'FIXTURE': str(fixture), 'BASE_RELEASE': tag,
                                                   'SIGNED_BASE': signed, 'FEDORA_RELEASE': str(fedora),
                                                   'GITHUB_REPOSITORY': 'aurora-silicon/fedora-aurora'},
                                              capture_output=True, text=True)

                    self.assertEqual((positive := run()).returncode, 0, positive.stderr)
                    (fixture / names[1]).unlink()
                    self.assertNotEqual(run().returncode, 0)  # authentic manifest; incomplete download
                    (fixture / names[1]).write_bytes(b'changed')
                    self.assertNotEqual(run().returncode, 0)
                    (fixture / names[1]).write_bytes(data[names[1]])
                    extra = fixture / f'extra-1-1.fc{fedora}.noarch.rpm'
                    extra.write_bytes(b'extra')
                    self.assertNotEqual(run().returncode, 0)
                    extra.unlink()
                    # Source assets are checked against their attested digests,
                    # but are not required members of the binary manifest.
                    source = fixture / f'mesa-1-1.fc{fedora}.src.rpm'
                    source.write_bytes(b'source rpm')
                    hashes[source.name] = hashlib.sha256(source.read_bytes()).hexdigest()
                    (fixture / 'SHA256SUMS').write_text(''.join(f'{sha}  {name}\n' for name, sha in hashes.items()))
                    (fixture / 'proof.json').write_text(json.dumps([make_attestation(hashes)]))
                    self.assertEqual((with_source := run()).returncode, 0, with_source.stderr)
                    source.write_bytes(b'changed source')
                    self.assertNotEqual(run().returncode, 0)
                    source.unlink()
                    self.assertEqual((without_source := run()).returncode, 0, without_source.stderr)

    def test_publish_edge_tag_step_dispatch_gate_cases(self):
        text = (ROOT / '.github/workflows/publish-edge.yml').read_text()
        tag_block = text.split('      - id: tag\n', 1)[1].split('      - name: Authenticate the signed Edge RPMs', 1)[0]
        script = textwrap.dedent(tag_block.split('        run: |\n', 1)[1])
        stub = 'gh() { return 1; }; export -f gh\n'
        cases = [
            # (fedora, base, signing, mesa_signing, linux_pub, tag, ok, expected_signed_base, expected_legacy_refresh)
            ('44', 'testing-20261201.1', '', '', '46133353730/1', 'edge-20261201.1', True, 'true', 'false'),
            ('44', 'testing-20261201.1', '', '', '', 'edge-20261201.1', False, None, None),
            ('44', 'testing-20261201.1', '', '123', '46133353730/1', 'edge-20261201.1', False, None, None),
            ('44', 'testing-20261201.1', '44700000001', '', '46133353730/1', 'edge-20261201.1', True, 'false', 'false'),
            ('44', 'testing-20261201.1', '44700000001', '', '', 'edge-20261201.1', True, 'false', 'true'),
            ('44', 'testing-20261201.1', '44700000001', '', '46133353730', 'edge-20261201.1', False, None, None),
            ('45', 'testing-f45-20261201.1', '', '', '46133353730/1', 'edge-f45-20261201.1', True, 'true', 'false'),
            ('45', 'testing-f45-20261201.1', '', '', '', 'edge-f45-20261201.1', False, None, None),
            ('45', 'testing-f45-20261201.1', '44700000001', '', '46133353730/1', 'edge-f45-20261201.1', False, None, None),
            ('45', 'testing-f45-20261201.1', '44700000001', '', '', 'edge-f45-20261201.1', False, None, None),
            ('44', 'testing-f45-20261201.1', '', '', '46133353730/1', 'edge-20261201.1', False, None, None),
            ('45', 'testing-20261201.1', '', '', '46133353730/1', 'edge-f45-20261201.1', False, None, None),
        ]
        for fedora, base, signing_run, mesa_run, linux_pub, rel_tag, ok, exp_sb, exp_lr in cases:
            with self.subTest(fedora=fedora, signing=signing_run, linux_pub=linux_pub, base=base):
                with tempfile.NamedTemporaryFile('w+') as out:
                    env = dict(
                        os.environ, FEDORA_RELEASE=fedora, BASE_RELEASE=base, SIGNING_RUN=signing_run,
                        MESA_SIGNING_RUN=mesa_run, LINUX_PUBLICATION=linux_pub, RELEASE_TAG=rel_tag,
                        GITHUB_REPOSITORY='aurora-silicon/fedora-aurora', GITHUB_OUTPUT=out.name,
                    )
                    res = subprocess.run(['bash', '-eu', '-c', stub + script],
                                         cwd=ROOT, env=env, text=True, capture_output=True)
                    if ok:
                        self.assertEqual(res.returncode, 0, res.stderr)
                        outputs = dict(line.split('=', 1) for line in Path(out.name).read_text().splitlines())
                        self.assertEqual(outputs['signed-base'], exp_sb)
                        self.assertEqual(outputs['legacy-refresh'], exp_lr)
                    else:
                        self.assertNotEqual(res.returncode, 0)

    def test_edge_snapshots_are_signed_only_on_main_in_the_signing_environment(self):
        text = (ROOT / '.github/workflows/publish-edge.yml').read_text()
        sign = text.split('\n  sign:\n', 1)[1].split('\n  release:\n', 1)[0]
        self.assertIn('environment: testing-signing', sign)
        self.assertIn("github.ref == 'refs/heads/main'", text)
        self.assertIn('--network none', sign)
        self.assertIn('--channel edge', sign)
        collect = text.split('\n  sign:\n', 1)[0]
        self.assertNotIn('secrets.', collect)
        self.assertEqual(collect.count('jq -r .id signed/build-run.json'), 1)
        self.assertEqual(collect.count('jq -r .id signed-mesa/build-run.json'), 1)
        self.assertEqual(collect.count('(.head_branch | startswith("edge-staging/"))'), 2)
        self.assertIn('signed-base: ${{ steps.tag.outputs.signed-base }}', collect)
        self.assertIn('legacy-refresh: ${{ steps.tag.outputs.legacy-refresh }}', collect)
        self.assertIn('verify-edge-base.py base --fedora-release "$FEDORA_RELEASE"', collect)
        self.assertIn('--tag "$BASE_RELEASE"', collect)
        self.assertIn('aurora-silicon/linux/.github/actions/verify-edge-source@', collect)
        self.assertIn('fedoralib.sources(sys.argv[1], int(sys.argv[2]))', collect)
        self.assertIn('scripts/rpmtrust.py', collect)
        self.assertNotIn('rpmkeys --import', text)
        self.assertNotIn('rpmkeys --checksig', text)
        release = text.split('\n  release:\n', 1)[1]
        self.assertIn('scripts/rpmtrust.py', release)
        self.assertIn('SIGNED_BASE: ${{ needs.collect.outputs.signed-base }}', release)
        self.assertIn('LEGACY_REFRESH: ${{ needs.collect.outputs.legacy-refresh }}', release)
        self.assertIn('.packaged_sources.linux.branch == "main"', release)
        self.assertIn('.packaged_sources.mesa.branch == "aurora-wip"', release)
        self.assertIn('.packaged_sources.linux.branch == "aurora-edge"', release)
        self.assertIn('.base_publication.packaging_commit', release)

    def test_edge_deploys_read_the_adopted_train(self):
        text = (ROOT / '.github/workflows/deploy-snapshot.yml').read_text()
        self.assertIn('options: [testing, stable, edge]', text)
        self.assertIn('site/installer/edge-train.json', text)
        self.assertIn('--edge-train', text)

    def test_edge_images_bind_metadata_and_sources_to_same_main_attestation(self):
        text = (ROOT / '.github/workflows/images.yml').read_text()
        self.assertIn('options: [testing, stable, edge]', text)
        self.assertIn('out/*-installer/edge-image-proof.json', text)
        self.assertIn('edge-snapshot', text)
        self.assertIn('name: ${{ inputs.profile }}-candidate', text)
        self.assertNotIn("inputs.fedora-release || '44'", text)
        self.assertIn('--source-ref refs/heads/main', text)
        self.assertIn('edgelib.verify_single_attestation', text)
        self.assertNotIn('for subject in', text)
        # Execute the exact Python verifier block from images.yml on positive & negative fixtures.
        py_block = textwrap.dedent(
            text.split('python3 - "$download" "$EDGE_SNAPSHOT" <<\'PY\'\n', 1)[1].split('\n          PY\n', 1)[0]
        )
        tag = 'edge-20261201.1'
        with tempfile.TemporaryDirectory() as temporary:
            dl = Path(temporary)
            assets = {
                f'repository-metadata-{tag}.tar.gz': b'metadata',
                f'repository-metadata-{tag}.tar.gz.asc': b'sig',
                'edge-sources.json': b'{"schema":1}',
            }
            hashes = {}
            for name, data in assets.items():
                (dl / name).write_bytes(data)
                hashes[name] = hashlib.sha256(data).hexdigest()
            (dl / 'SHA256SUMS').write_text(''.join(f'{h}  {n}\n' for n, h in hashes.items()))
            # Positive: one hosted statement on refs/heads/main covers all three assets.
            (dl / 'attestation.json').write_text(json.dumps([make_attestation(hashes)]))
            res = subprocess.run([sys.executable, '-c', py_block, str(dl), tag],
                                 cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            # Negative: metadata archive and edge-sources.json come from two different attestations.
            split = [
                make_attestation({f'repository-metadata-{tag}.tar.gz': hashes[f'repository-metadata-{tag}.tar.gz'],
                                  f'repository-metadata-{tag}.tar.gz.asc': hashes[f'repository-metadata-{tag}.tar.gz.asc']}),
                make_attestation({'edge-sources.json': hashes['edge-sources.json']}),
            ]
            (dl / 'attestation.json').write_text(json.dumps(split))
            res = subprocess.run([sys.executable, '-c', py_block, str(dl), tag],
                                 cwd=ROOT, capture_output=True, text=True)
            self.assertNotEqual(res.returncode, 0)
            # Negative: non-main attestation ref.
            (dl / 'attestation.json').write_text(json.dumps([make_attestation(hashes, source_ref='refs/heads/other')]))
            res = subprocess.run([sys.executable, '-c', py_block, str(dl), tag],
                                 cwd=ROOT, capture_output=True, text=True)
            self.assertNotEqual(res.returncode, 0)


if __name__ == '__main__':
    unittest.main()
