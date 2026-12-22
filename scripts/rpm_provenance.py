"""Authenticate native RPMs before signing and verify their recorded managed-runner producer
(GCP pool, Namespace or Ubicloud)."""
import json
import re
import subprocess

import updatelib as lib

WORKFLOW = '.github/workflows/rpms.yml'
WORKFLOW_ID = 388336729
GCP_LABEL = 'aurora-gcp-arm64'
NAMESPACE_LABEL = 'namespace-profile-linux-arm64-8x16'
# The kernel and Mesa use the 32-vCPU size when Ubicloud is switched off. The 8-vCPU
# label stays valid for those built before that.
NAMESPACE_KERNEL_LABEL = 'nscloud-ubuntu-24.04-arm64-32x64'
NAMESPACE_LARGE_PACKAGES = frozenset({'kernel-aurora', 'mesa-aurora'})
# Recipes marked "# aurora-builder: x86_64" build in rpm-x86.
NAMESPACE_X86_LABEL = 'namespace-profile-linux-amd64-build'
X86_PACKAGES = frozenset({'mesa-aurora-fex-guest'})
# Ubicloud registers one just-in-time runner per job in the repository's
# Default group, named after its runner id and labelled with the requested size.
UBICLOUD_LABELS = frozenset({'ubicloud-standard-16-arm', 'ubicloud-standard-30-arm'})
UBICLOUD_RUNNER = re.compile(r'gr[0-9a-z]{24}')


def attests(root, commit):
    workflow = lib.git(root, 'show', f'{commit}:{WORKFLOW}')
    return 'actions/attest-build-provenance' in workflow


def gcp_build_invocations(metadata, repository, package, fedora, *, jobs=None, api=None):
    """Return signed invocation URIs mapped to successful, eligible GitHub job IDs."""
    run = metadata.get('id')
    # Every aarch64 recipe of a main build may use the pool, and the x86 recipes
    # their own Namespace profile. Only a recipe's own job names qualify, never
    # the heavy (hosted) jobs.
    if (repository != 'aurora-silicon/fedora-aurora'
            or type(run) is not int or run <= 0
            or metadata.get('head_branch') != 'main'
            or metadata.get('workflow_id') != WORKFLOW_ID or metadata.get('path') != WORKFLOW
            or metadata.get('event') not in ('push', 'workflow_dispatch')
            or metadata.get('status') != 'completed' or metadata.get('conclusion') != 'success'
            or (metadata.get('head_repository') or {}).get('full_name') != repository):
        return {}
    if jobs is None:
        fetch = api or lib.gh_api
        # Pages of 100 jobs from re-run attempts can fail with HTTP 502.
        pages = fetch(f'repos/{repository}/actions/runs/{run}/jobs?filter=all&per_page=50', paginate=True)
        jobs = (job for page in pages for job in page['jobs'])
    ns_labels = {NAMESPACE_LABEL, NAMESPACE_KERNEL_LABEL} if package in NAMESPACE_LARGE_PACKAGES else {NAMESPACE_LABEL}
    names = {f'rpm ({fedora}, {package})'}
    if fedora == 44:
        names.add(f'F44 candidate ({package})')

    def namespace_x86(job):
        return (job.get('runner_group_name') == 'Default' and job.get('runner_group_id') == 1
                and job.get('labels') == [NAMESPACE_X86_LABEL]
                and (job.get('runner_name') or '').startswith('nsc-runner-'))

    def managed_arm64(job):
        # Keep the existing receipt schema for carried snapshots. A new
        # profile must match GitHub's exact assignment as well as the job.
        return ((job.get('runner_group_name') == GCP_LABEL and GCP_LABEL in (job.get('labels') or ()))
                or (package not in {'aurora-flatpak-gl', 'libva-v4l2-request-avd', 'mil-hwx-compiler'}
                    and job.get('runner_group_name') == 'Default' and job.get('runner_group_id') == 1
                    and len(job.get('labels') or ()) == 1 and job['labels'][0] in ns_labels
                    and (job.get('runner_name') or '').startswith('nsc-runner-'))
                or (package not in {'aurora-flatpak-gl', 'libva-v4l2-request-avd', 'mil-hwx-compiler'}
                    and job.get('runner_group_name') == 'Default' and job.get('runner_group_id') == 1
                    and len(job.get('labels') or ()) == 1 and job['labels'][0] in UBICLOUD_LABELS
                    and UBICLOUD_RUNNER.fullmatch(job.get('runner_name') or '') is not None))

    managed = managed_arm64
    if package in X86_PACKAGES:
        names, managed = {f'rpm-x86 ({fedora}, {package})'}, namespace_x86
    return {
        f'https://github.com/{repository}/actions/runs/{run}/attempts/{job["run_attempt"]}': job['id']
        for job in jobs
        if job.get('name') in names and job.get('run_id') == run
        and job.get('status') == 'completed' and job.get('conclusion') == 'success'
        and managed(job)
        and type(job.get('run_attempt')) is int and job['run_attempt'] > 0
        and type(job.get('id')) is int and job['id'] > 0
    }


def verify_rpm(rpm, repository, commit, gcp_invocations):
    """Return the attested managed runner invocation, or None for a verified hosted RPM."""
    command = ['gh', 'attestation', 'verify', str(rpm), '--repo', repository,
               '--signer-workflow', f'{repository}/{WORKFLOW}', '--source-digest', commit]
    if not gcp_invocations:
        subprocess.run([*command, '--deny-self-hosted-runners'], check=True, stdout=subprocess.DEVNULL)
        return None
    verified = subprocess.check_output([*command, '--source-ref', 'refs/heads/main',
                                        '--signer-digest', commit, '--format', 'json'], text=True)
    for entry in json.loads(verified):
        certificate = entry['verificationResult']['signature']['certificate']
        invocation = certificate.get('runInvocationURI')
        if certificate.get('runnerEnvironment') == 'self-hosted' and invocation in gcp_invocations:
            return invocation
    raise ValueError(f'{rpm.name}: no attestation from the expected Aurora GCP runner job')


def verified_gcp_receipt(receipt, metadata, repository, fedora, *, jobs=None, api=None):
    """Validate GCP evidence in a receipt from an already authenticated Testing snapshot."""
    evidence = receipt.get('gcp_provenance')
    if not isinstance(evidence, dict) or evidence.get('schema') != 1:
        return False
    if evidence.get('source_sha') != metadata.get('head_sha') or evidence.get('run_id') != metadata.get('id'):
        return False
    invocations = gcp_build_invocations(metadata, repository, receipt['package'], fedora, jobs=jobs, api=api)
    artifacts = {item['filename']: item['sha256'] for item in receipt['artifacts']}
    records = evidence.get('rpms')
    if not invocations or not artifacts or not isinstance(records, dict) or records.keys() != artifacts.keys():
        return False
    if not all(
        isinstance(record, dict) and record.get('sha256') == artifacts[name]
        and isinstance(record.get('invocation_uri'), str)
        and record['invocation_uri'] in invocations
        and record.get('job_id') == invocations[record['invocation_uri']]
        for name, record in records.items()
    ):
        return False
    return len({record['invocation_uri'] for record in records.values()}) == 1
