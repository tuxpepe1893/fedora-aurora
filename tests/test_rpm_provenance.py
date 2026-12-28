import copy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import rpm_provenance as provenance


REPO = 'aurora-silicon/fedora-aurora'
SHA = 'a' * 40
URI = f'https://github.com/{REPO}/actions/runs/42/attempts/2'
META = {'id': 42, 'head_sha': SHA, 'head_branch': 'main', 'status': 'completed',
        'conclusion': 'success', 'event': 'push', 'path': provenance.WORKFLOW,
        'workflow_id': provenance.WORKFLOW_ID, 'head_repository': {'full_name': REPO}}
JOB = {'id': 73, 'run_id': 42, 'run_attempt': 2, 'name': 'rpm (44, aura)',
       'status': 'completed', 'conclusion': 'success',
       'runner_group_name': 'aurora-gcp-arm64', 'labels': ['aurora-gcp-arm64']}
RPM = Path('aura-1.0.0~b18-1.fc44.aarch64.rpm')


class TestRpmProvenance(unittest.TestCase):
    def test_only_exact_successful_main_package_job_is_eligible(self):
        def verify(**kwargs):
            return provenance.gcp_build_invocations(META, REPO, 'aura', 44, **kwargs)

        managed = JOB | {
            'runner_group_name': 'Default', 'runner_group_id': 1, 'runner_name': 'nsc-runner-example',
            'labels': ['namespace-profile-linux-arm64-8x16'],
        }
        self.assertTrue(verify(jobs=[managed]))
        for delta in ({'labels': ['self-hosted']}, {'runner_group_id': 2}, {'runner_group_name': 'other'},
                      {'runner_name': 'unrecognized'}, {'conclusion': 'failure'}, {'run_id': 0}):
            self.assertFalse(verify(jobs=[managed | delta]))
        # Only the kernel and Mesa may also come from the 32-vCPU size.
        big = managed | {'name': 'rpm (44, kernel-aurora)', 'labels': [provenance.NAMESPACE_KERNEL_LABEL]}
        def kernel(job, fedora=44):
            return provenance.gcp_build_invocations(META, REPO, 'kernel-aurora', fedora, jobs=[job])
        self.assertTrue(kernel(big))
        self.assertTrue(kernel(big | {'name': 'rpm (45, kernel-aurora)'}, 45))
        self.assertTrue(kernel(big | {'labels': managed['labels']}))
        for delta in ({'labels': [*big['labels'], 'self-hosted']}, {'labels': []}, {'runner_group_id': 2},
                      {'runner_group_name': 'other'}, {'runner_name': 'unrecognized'}, {'conclusion': 'failure'}):
            self.assertFalse(kernel(big | delta))
        self.assertFalse(verify(jobs=[managed | {'labels': big['labels']}]))
        self.assertTrue(provenance.gcp_build_invocations(
            META, REPO, 'mesa-aurora', 45, jobs=[big | {'name': 'rpm (45, mesa-aurora)'}]))
        workflow = (Path(__file__).resolve().parents[1] / provenance.WORKFLOW).read_text()
        # The kernel is no longer compiled here, so only Mesa builds on it; the kernels published from it still verify.
        self.assertEqual(workflow.count(big['labels'][0]), 1)
        self.assertIn(f"((matrix.package == 'mesa-aurora' || matrix.package == 'kernel-aurora' && matrix.release == '44') && '{big['labels'][0]}' || ", workflow)
        ubicloud = JOB | {
            'runner_group_name': 'Default', 'runner_group_id': 1, 'runner_name': 'gr' + 'a1' * 12,
            'labels': ['ubicloud-standard-16-arm'],
        }
        self.assertEqual(verify(jobs=[ubicloud]), {URI: 73})
        self.assertTrue(verify(jobs=[ubicloud | {'labels': ['ubicloud-standard-30-arm']}]))
        for delta in ({'labels': ['ubicloud-standard-16-arm', 'self-hosted']}, {'labels': ['ubicloud-standard-16']},
                      {'labels': ['self-hosted']}, {'runner_group_id': 2}, {'runner_group_name': 'other'},
                      {'runner_name': 'gr' + 'a1' * 11}, {'runner_name': 'GR' + 'A1' * 12},
                      {'runner_name': 'nsc-runner-example'}, {'runner_name': None}, {'conclusion': 'failure'}):
            self.assertFalse(verify(jobs=[ubicloud | delta]))
        self.assertFalse(provenance.gcp_build_invocations(
            META, REPO, 'aurora-flatpak-gl', 44, jobs=[ubicloud | {'name': 'rpm (44, aurora-flatpak-gl)'}]))
        self.assertEqual(provenance.gcp_build_invocations(META, REPO, 'aura', 44, jobs=[JOB]), {URI: 73})
        self.assertFalse(provenance.gcp_build_invocations(META, REPO, 'aura', 45, jobs=[JOB]))
        self.assertFalse(provenance.gcp_build_invocations(META, REPO, 'firefox', 44, jobs=[JOB]))
        shell = JOB | {'name': 'rpm (44, gnome-shell)'}
        self.assertEqual(provenance.gcp_build_invocations(META, REPO, 'gnome-shell', 44, jobs=[shell]), {URI: 73})
        for name, package in (('rpm-heavy (44, firefox)', 'firefox'),
                              ('rpm-x86 (44, mesa-aurora-fex-guest)', 'mesa-aurora-fex-guest')):
            self.assertFalse(provenance.gcp_build_invocations(META, REPO, package, 44, jobs=[JOB | {'name': name}]))
        # The x86 guest Mesa may come from the Namespace x86 profile, and nothing else may.
        guest = managed | {'name': 'rpm-x86 (45, mesa-aurora-fex-guest)', 'labels': [provenance.NAMESPACE_X86_LABEL]}
        def x86(job, package='mesa-aurora-fex-guest'):
            return provenance.gcp_build_invocations(META, REPO, package, 45, jobs=[job])
        self.assertEqual(x86(guest), {URI: 73})
        for delta in ({'name': 'rpm (45, mesa-aurora-fex-guest)'}, {'name': 'rpm-x86 (44, mesa-aurora-fex-guest)'},
                      {'labels': managed['labels']}, {'labels': [*guest['labels'], 'self-hosted']},
                      {'labels': ubicloud['labels'], 'runner_name': ubicloud['runner_name']},
                      {'runner_group_id': 2}, {'runner_name': 'unrecognized'}, {'conclusion': 'failure'}):
            with self.subTest(guest_delta=delta):
                self.assertFalse(x86(guest | delta))
        for name in ('rpm (45, aura)', 'rpm-x86 (45, aura)'):
            self.assertFalse(x86(guest | {'name': name}, 'aura'))
        root = Path(__file__).resolve().parents[1]
        marked = {spec.stem for spec in root.glob('packages/*/**/*.spec')
                  if '# aurora-builder: x86_64' in spec.read_text().splitlines()}
        self.assertEqual(marked, provenance.X86_PACKAGES)
        self.assertIn(provenance.NAMESPACE_X86_LABEL,
                      (root / provenance.WORKFLOW).read_text().split('\n  rpm-x86:\n', 1)[1].split('\n    steps:', 1)[0])
        for delta in ({'head_branch': 'wip/candidate'}, {'workflow_id': 100}, {'event': 'pull_request'}):
            self.assertFalse(provenance.gcp_build_invocations(META | delta, REPO, 'aura', 44, jobs=[JOB]))
        for delta in ({'runner_group_name': 'Default'}, {'labels': []}, {'run_id': 41}, {'conclusion': 'failure'}):
            self.assertFalse(provenance.gcp_build_invocations(META, REPO, 'aura', 44, jobs=[JOB | delta]))

    def test_each_unsigned_rpm_requires_the_signed_runner_environment_and_attempt(self):
        for invocation, env in ((URI, 'self-hosted'), (URI, 'github-hosted'), (URI[:-1] + '1', 'self-hosted')):
            cert = {'runnerEnvironment': env, 'runInvocationURI': invocation}
            result = [{'verificationResult': {'signature': {'certificate': cert}}}]
            with patch.object(provenance.subprocess, 'check_output', return_value=json.dumps(result)) as verify:
                if invocation == URI and env == 'self-hosted':
                    self.assertEqual(provenance.verify_rpm(RPM, REPO, SHA, {URI: 73}), URI)
                    self.assertIn('--source-ref', verify.call_args.args[0])
                    self.assertIn('--signer-digest', verify.call_args.args[0])
                else:
                    with self.assertRaisesRegex(ValueError, 'expected Aurora GCP runner job'):
                        provenance.verify_rpm(RPM, REPO, SHA, {URI: 73})
        with patch.object(provenance.subprocess, 'run') as verify:
            self.assertIsNone(provenance.verify_rpm(RPM, REPO, SHA, {}))
            self.assertIn('--deny-self-hosted-runners', verify.call_args.args[0])

    def test_published_receipt_covers_every_original_binary_and_source_rpm(self):
        srpm = 'aura-1.0.0~b18-1.fc44.src.rpm'
        artifacts = [{'filename': name, 'sha256': ch * 64} for name, ch in ((RPM.name, 'b'), (srpm, 'c'))]
        receipt = {'package': 'aura', 'artifacts': artifacts, 'gcp_provenance':
                   {'schema': 1, 'source_sha': SHA, 'run_id': 42, 'rpms':
                    {row['filename']: {'sha256': row['sha256'], 'invocation_uri': URI, 'job_id': 73}
                     for row in artifacts}}}
        verify = lambda item, jobs=[JOB]: provenance.verified_gcp_receipt(item, META, REPO, 44, jobs=jobs)
        self.assertTrue(verify(receipt))
        altered = copy.deepcopy(receipt)
        altered['gcp_provenance']['rpms'].pop(srpm)
        self.assertFalse(verify(altered))
        altered = copy.deepcopy(receipt)
        altered['gcp_provenance']['rpms'][RPM.name]['sha256'] = 'd' * 64
        self.assertFalse(verify(altered))
        altered = copy.deepcopy(receipt)
        altered['gcp_provenance']['rpms'][RPM.name].update(invocation_uri=URI[:-1] + '1', job_id=72)
        self.assertFalse(verify(altered, [JOB, JOB | {'id': 72, 'run_attempt': 1}]))
