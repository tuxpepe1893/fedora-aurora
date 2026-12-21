#!/usr/bin/env python3
"""Verify the inventory and build provenance of an authenticated Fedora Testing release for Edge."""

import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import edgelib  # noqa: E402
import fedoralib  # noqa: E402
import rpm_provenance  # noqa: E402
import updatelib as lib  # noqa: E402

X86_BUILDER = '# aurora-builder: x86_64'
HEAVY_BUILDER = '# aurora-builder: heavy'
REQUIRED_RECIPES = frozenset({'kernel-aurora', 'mesa-aurora', 'mesa-aurora-fex-guest', 'aurora-flatpak-gl'})
HEX40 = re.compile(r'[0-9a-f]{40}')
HEX64 = re.compile(r'[0-9a-f]{64}')
PACKAGE_NAME = re.compile(r'[a-z0-9][a-z0-9-]*')


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _git(root, *args, check=True):
    return subprocess.run(['git', '-C', str(root), *args], check=check, capture_output=True, text=True)


def git_is_ancestor(root, older, newer):
    return _git(root, 'merge-base', '--is-ancestor', older, newer, check=False).returncode == 0


def git_shared_equal(root, commit_a, commit_b, *, legacy_hosted=False):
    # The retired helper is still part of historical producers' identity.
    helper = '.github/ci/build-rpm-on-gcp.sh'
    for path in (*fedoralib.SHARED, helper):
        if path == helper:
            # Old hosted publications predate this input. Only successful tree
            # queries proving absence on both sides permit the historical case.
            entries = [_git(root, 'ls-tree', commit, '--', path, check=False)
                       for commit in (commit_a, commit_b)]
            if all(item.returncode == 0 and not item.stdout.strip() for item in entries):
                if legacy_hosted:
                    continue
                # A managed producer may omit the helper only after the
                # workflow itself stopped invoking it. Its blob matched above.
                workflow = _git(root, 'show', f'{commit_a}:.github/workflows/rpms.yml', check=False)
                if (workflow.returncode == 0 and 'namespace-profile-linux-arm64-8x16' in workflow.stdout
                        and helper not in workflow.stdout):
                    continue
        left = _git(root, 'rev-parse', f'{commit_a}:{path}', check=False)
        right = _git(root, 'rev-parse', f'{commit_b}:{path}', check=False)
        if left.returncode != 0 or right.returncode != 0 or left.stdout.strip() != right.stdout.strip():
            return False
    return True


def package_digests(manifest, checksums, fedora=45, tag=None, repository=None):
    fedora = fedoralib.release(fedora)
    if (manifest.get('channel') != 'testing' or manifest.get('fedora') != fedora
            or manifest.get('architecture') != 'aarch64' or manifest.get('dry_run') is not False):
        raise ValueError(f'Edge requires a real Fedora {fedora} Testing base')
    expected_tag = fedoralib.snapshot(tag, fedora) if tag is not None else None
    asset_base = manifest.get('asset_base')
    if expected_tag is not None:
        edgelib.verify_asset_base(asset_base, expected_tag, repository=repository)
    else:
        if not isinstance(asset_base, str) or not asset_base:
            raise ValueError(f'the Fedora {fedora} base manifest lacks asset_base')
        base_tag = asset_base.rstrip('/').rsplit('/', 1)[-1]
        fedoralib.snapshot(base_tag, fedora)
        edgelib.verify_asset_base(asset_base, base_tag, repository=repository)
    packages = {}
    for row in manifest.get('packages') or ():
        filename, sha = row.get('filename'), row.get('sha256')
        if not filename or not HEX64.fullmatch(sha or '') or filename in packages:
            raise ValueError(f'the Fedora {fedora} base files differ from the authenticated manifest')
        packages[filename] = sha
    if not packages or not packages.items() <= checksums.items():
        raise ValueError(f'the Fedora {fedora} base files differ from the authenticated manifest')
    return packages


def validate_builds(builds, fedora=45):
    fedora = fedoralib.release(fedora)
    commit = builds.get('publishing_commit')
    if not isinstance(commit, str) or not HEX40.fullmatch(commit):
        raise ValueError(f'invalid Fedora {fedora} publication source')
    runs = builds.get('builds')
    if not isinstance(runs, list) or not runs:
        raise ValueError(f'Fedora {fedora} snapshot lacks producing native build runs')
    seen = {}
    for run in runs:
        if not isinstance(run, dict):
            raise ValueError(f'invalid Fedora {fedora} build run entry')
        run_id = run.get('id')
        head_sha = run.get('head_sha')
        if (type(run_id) is not int or run_id <= 0
                or not isinstance(head_sha, str) or not HEX40.fullmatch(head_sha)
                or run.get('path') != '.github/workflows/rpms.yml'
                or run.get('event') not in ('push', 'workflow_dispatch')
                or run.get('conclusion') != 'success'
                or ('run_attempt' in run and (type(run['run_attempt']) is not int or run['run_attempt'] <= 0))):
            raise ValueError(f'ineligible Fedora {fedora} producing build run: {run!r}')
        if run_id in seen and seen[run_id] != run:
            raise ValueError(f'conflicting Fedora {fedora} build run metadata for run {run_id}')
        seen[run_id] = run
    return list(seen.values())


def native_receipts(builds, fedora=45):
    fedora = fedoralib.release(fedora)
    origins = {}
    for receipt in builds.get('receipts') or ():
        receipt_fedora = 44 if receipt.get('fedora') is None else receipt.get('fedora')
        if receipt_fedora != fedora or receipt.get('succeeded') is not True:
            continue
        name = receipt.get('package', '')
        arch = receipt.get('architecture')
        recipe_inputs = receipt.get('recipe_inputs')
        artifacts = receipt.get('artifacts')
        if (not isinstance(name, str) or not PACKAGE_NAME.fullmatch(name)
                or arch not in ('aarch64', 'x86_64')
                or not isinstance(recipe_inputs, dict) or not recipe_inputs
                or not all(isinstance(k, str) and HEX64.fullmatch(v or '') for k, v in recipe_inputs.items())
                or not isinstance(artifacts, list) or not artifacts):
            raise ValueError(f'invalid Fedora {fedora} native build receipt for {name or "<unknown>"}')
        recorded = set()
        has_binary = False
        has_source = False
        for item in artifacts:
            if not isinstance(item, dict):
                raise ValueError(f'invalid Fedora {fedora} receipt artifact for {name}')
            filename = item.get('filename', '')
            if (not isinstance(filename, str) or Path(filename).name != filename
                    or not filename.endswith('.rpm') or filename in recorded):
                raise ValueError(f'unexpected Fedora {fedora} artifact filename in receipt for {name}: {filename!r}')
            if ((fedora == 45 and not re.search(r'\.fc45(?:[.~-])', filename))
                    or (fedora == 44 and re.search(r'\.fc45(?:[.~-])', filename))):
                raise ValueError(f'receipt artifact belongs to another Fedora release: {filename}')
            sha = item.get('sha256')
            size = item.get('bytes')
            if not HEX64.fullmatch(sha or '') or type(size) is not int or size <= 0:
                raise ValueError(f'invalid Fedora {fedora} artifact metadata in receipt for {name}: {filename}')
            recorded.add(filename)
            if edgelib.binary_rpm(filename):
                has_binary = True
                origins.setdefault(edgelib.asset_name(filename), []).append(receipt)
            else:
                has_source = True
        if not has_binary or not has_source:
            raise ValueError(f'incomplete Fedora {fedora} receipt artifact inventory for {name}')
    return origins


def _extract_package(root, commit, name, scratch):
    directory = scratch / commit / name
    if not directory.exists():
        directory.mkdir(parents=True)
        archive = subprocess.check_output(
            ['git', '-C', str(root), 'archive', commit, 'sources.json', f'packages/{name}'],
            timeout=30,
        )
        with tarfile.open(fileobj=io.BytesIO(archive)) as contents:
            contents.extractall(directory, filter='data')
    return directory


def _recipe_builder(directory, name, fedora):
    spec = fedoralib.recipe_files(directory, name, fedora)[f'{name}.spec']
    lines = spec.read_text().splitlines()
    arch = 'x86_64' if X86_BUILDER in lines else 'aarch64'
    heavy = HEAVY_BUILDER in lines
    return arch, heavy


def expected_builder_jobs(name, fedora, arch, heavy):
    if arch == 'x86_64':
        names = {f'rpm-x86 ({fedora}, {name})'}
        if fedora == 44:
            names.add(f'rpm-x86 ({name})')
        return names, 'ubuntu-24.04'
    if heavy:
        names = {f'rpm-heavy ({fedora}, {name})'}
        if fedora == 44:
            names.add(f'rpm-heavy ({name})')
        return names, 'ubuntu-24.04-arm'
    names = {f'rpm ({fedora}, {name})'}
    if fedora == 44:
        names.add(f'rpm ({name})')
    return names, 'ubuntu-24.04-arm'


def attested_attempts(proof, receipt, repository, run):
    """Bind the complete unsigned package inventory to one GitHub-issued run attempt."""
    expected = {item['filename']: item['sha256'] for item in receipt['artifacts']}
    prefix = f'https://github.com/{repository}/actions/runs/{run["id"]}/attempts/'
    gcp = 'gcp_provenance' in receipt
    if gcp:
        evidence = receipt['gcp_provenance']
        records = evidence.get('rpms') if isinstance(evidence, dict) else None
        if (not isinstance(records, dict) or records.keys() != expected.keys()
                or not all(isinstance(record, dict) and isinstance(record.get('invocation_uri'), str)
                           for record in records.values())):
            return
        recorded_invocations = {record['invocation_uri'] for record in records.values()}
        if len(recorded_invocations) != 1:
            return
    for entry in proof:
        result = entry.get('verificationResult') or {}
        cert = (result.get('signature') or {}).get('certificate') or {}
        invocation = cert.get('runInvocationURI', '')
        if gcp and invocation not in recorded_invocations:
            continue
        if gcp and (cert.get('sourceRepositoryRef') != 'refs/heads/main'
                    or cert.get('buildSignerDigest') != run['head_sha']):
            continue
        if (cert.get('runnerEnvironment') != ('self-hosted' if gcp else 'github-hosted')
                or cert.get('sourceRepositoryDigest') != run['head_sha']
                or cert.get('sourceRepositoryURI') != f'https://github.com/{repository}'
                or not invocation.startswith(prefix)):
            continue
        suffix = invocation[len(prefix):]
        if not suffix.isdigit() or int(suffix) <= 0 or str(int(suffix)) != suffix:
            continue
        attempt = int(suffix)
        if run.get('run_attempt') not in (None, attempt):
            continue
        subjects = (result.get('statement') or {}).get('subject') or []
        names = [item.get('name') for item in subjects]
        actual = {item.get('name'): (item.get('digest') or {}).get('sha256') for item in subjects}
        if len(names) == len(set(names)) and actual == expected:
            yield attempt


def receipt_producer_attempts(receipt, repository, run, fedora, fetch, cache):
    """Verify an unsigned anchor RPM, then all receipt subjects in its signed statement.

    Testing RPMs have been signed since the build receipt was recorded. Fetch
    the original package artifact so verification uses the builder's bytes.
    Only the small receipt and smallest RPM are extracted, not the full tree.
    """
    key = ('artifacts', run['id'])
    if key not in cache:
        pages = fetch(f'repos/{repository}/actions/runs/{run["id"]}/artifacts?per_page=100', paginate=True)
        cache[key] = [artifact for page in pages for artifact in page.get('artifacts', ())]
    name = receipt['package']
    wanted = {item['filename']: item for item in receipt['artifacts']}
    anchor_name = min(wanted, key=lambda filename: wanted[filename]['bytes'])
    # Only the hosted Testing publisher adds GCP evidence. Every builder field
    # must still match, including JSON types and the order of artifact records.
    original_receipt = receipt.copy()
    if 'gcp_provenance' in receipt:
        del original_receipt['gcp_provenance']
        flags = ['--source-ref', 'refs/heads/main', '--signer-digest', run['head_sha']]
    else:
        flags = ['--deny-self-hosted-runners']
    expected_receipt = json.dumps(original_receipt, sort_keys=True)
    for artifact in cache[key]:
        workflow = artifact.get('workflow_run') or {}
        if (artifact.get('name') != fedoralib.artifact(name, fedora)
                or artifact.get('expired') is not False
                or workflow.get('id') != run['id'] or workflow.get('head_sha') != run['head_sha']):
            continue
        if (type(artifact.get('id')) is not int or artifact['id'] <= 0
                or not re.fullmatch(r'sha256:[0-9a-f]{64}', artifact.get('digest', ''))):
            raise ValueError(f'{name}: invalid original build artifact identity')
        with tempfile.TemporaryDirectory(prefix='edge-producer-') as temporary:
            directory = Path(temporary)
            archive = directory / 'build.zip'
            with archive.open('wb') as output:
                subprocess.run(['gh', 'api', f'repos/{repository}/actions/artifacts/{artifact["id"]}/zip'],
                               stdout=output, check=True, timeout=600)
            if 'sha256:' + digest(archive) != artifact['digest']:
                raise ValueError(f'{name}: original build artifact digest differs')
            with zipfile.ZipFile(archive) as contents:
                files = [item for item in contents.infolist() if not item.is_dir()]
                if (sum(item.file_size for item in files) > 4 * 1024**3
                        or any(Path(item.filename).is_absolute() or '..' in Path(item.filename).parts
                               or (item.external_attr >> 16) & 0o170000 not in (0, 0o100000)
                               for item in files)):
                    raise ValueError(f'{name}: unsafe original build archive')
                manifests = [item for item in files if Path(item.filename).name == name + '.json']
                if len(manifests) != 1 or manifests[0].file_size > 1024**2:
                    raise ValueError(f'{name}: ambiguous original build receipt')
                original = json.loads(contents.read(manifests[0]))
                if json.dumps(original, sort_keys=True) != expected_receipt:
                    continue
                rpms = [item for item in files if item.filename.endswith('.rpm')]
                if len(rpms) != len(wanted) or {Path(item.filename).name for item in rpms} != set(wanted):
                    raise ValueError(f'{name}: original RPM inventory differs from receipt')
                anchor, = [item for item in rpms if Path(item.filename).name == anchor_name]
                if anchor.file_size != wanted[anchor_name]['bytes']:
                    raise ValueError(f'{name}: original anchor size differs')
                path = directory / anchor_name
                path.write_bytes(contents.read(anchor))
            if digest(path) != wanted[anchor_name]['sha256']:
                raise ValueError(f'{name}: original anchor digest differs')
            proof = json.loads(subprocess.check_output([
                'gh', 'attestation', 'verify', str(path), '--repo', repository,
                '--signer-workflow', f'{repository}/.github/workflows/rpms.yml',
                '--source-digest', run['head_sha'], *flags, '--format', 'json',
            ], timeout=90))
        yield from attested_attempts(proof, receipt, repository, run)


def _attempt(repository, run, attempt, fetch):
    """Fetch one attempt of a native build run and its job listing."""
    route = f'repos/{repository}/actions/runs/{run["id"]}/attempts/{attempt}'
    meta = fetch(route)
    if (meta.get('id') != run['id'] or meta.get('head_sha') != run['head_sha']
            or meta.get('run_attempt') != attempt
            or meta.get('path') != '.github/workflows/rpms.yml'
            or (meta.get('head_repository') or {}).get('full_name') != repository):
        raise ValueError(f'build run {run["id"]}/{attempt} failed exact-attempt verification')
    # Pages of 100 jobs from re-run attempts can fail with HTTP 502.
    pages = fetch(f'{route}/jobs?per_page=50', paginate=True)
    return meta, [job for page in pages for job in page['jobs']]


def attempt_jobs(repository, run, attempt, fetch, cache, live_run):
    """Return a successful producing attempt and the jobs that count for it.

    Re-running a run's failed jobs leaves the earlier attempt concluded
    failure while its successful jobs carry over, under new IDs but with their
    original start time, into the next attempt. A failed attempt therefore
    counts through the first later attempt that concluded success, and only
    for the jobs carried into it. A job that was re-run instead never counts,
    and since a completed attempt does not change, later re-runs cannot change
    the result.
    """
    run_id = run['id']
    key = ('jobs', run_id, attempt)
    if key not in cache:
        meta, jobs = _attempt(repository, run, attempt, fetch)
        if meta.get('conclusion') != 'success':
            latest = live_run.get('run_attempt')
            if (meta.get('conclusion') != 'failure' or live_run.get('id') != run_id
                    or live_run.get('head_sha') != run['head_sha'] or type(latest) is not int):
                raise ValueError(f'build run {run_id}/{attempt} failed exact-attempt verification')
            for later in range(attempt + 1, latest + 1):
                later_meta, later_jobs = _attempt(repository, run, later, fetch)
                if later_meta.get('conclusion') == 'success':
                    carried = {(job.get('name'), job.get('started_at')) for job in later_jobs
                               if job.get('run_attempt') == later and job.get('conclusion') == 'success'}
                    jobs = [job for job in jobs if job.get('conclusion') == 'success'
                            and (job.get('name'), job.get('started_at')) in carried]
                    meta = {**meta, 'conclusion': 'success'}
                    break
            else:
                raise ValueError(f'build run {run_id}/{attempt} failed exact-attempt verification')
        cache[key] = meta, jobs
    return cache[key]


def verify_snapshot_producer(builds, used_receipts, current_commit, scratch, fedora=45,
                             repository=None, root=ROOT, api=None, run_cache=None):
    """Verify producing runs, ancestry, SHARED build tooling, recipe inputs, arch, and exact-attempt builder jobs."""
    fedora = fedoralib.release(fedora)
    used_receipts = list(used_receipts)
    legacy_hosted = bool(used_receipts) and all('gcp_provenance' not in row for row in used_receipts)
    runs = validate_builds(builds, fedora)
    source_commit = builds['publishing_commit']
    if not HEX40.fullmatch(current_commit or ''):
        raise ValueError('invalid Fedora Testing publication commit')
    if source_commit != current_commit:
        if not git_is_ancestor(root, source_commit, current_commit):
            raise ValueError(f'predecessor commit {source_commit} is not an ancestor of {current_commit}')
        if not git_shared_equal(root, source_commit, current_commit, legacy_hosted=legacy_hosted):
            raise ValueError(f'shared Fedora build tooling changed between {source_commit} and {current_commit}')
    for run in runs:
        if not git_is_ancestor(root, run['head_sha'], source_commit):
            raise ValueError(f'build run {run["id"]} commit {run["head_sha"]} is not merged into {source_commit}')
        if not git_shared_equal(root, run['head_sha'], source_commit, legacy_hosted=legacy_hosted):
            raise ValueError(f'shared Fedora build tooling changed since build run {run["id"]}')
    by_package = {}
    for receipt in used_receipts:
        name = receipt['package']
        if name in by_package and by_package[name] is not receipt and by_package[name] != receipt:
            raise ValueError(f'conflicting Fedora {fedora} receipts for package {name}')
        by_package[name] = receipt
    requirements = {}
    for name, receipt in by_package.items():
        source_dir = _extract_package(root, source_commit, name, scratch)
        expected_arch, is_heavy = _recipe_builder(source_dir, name, fedora)
        if receipt.get('architecture') != expected_arch:
            raise ValueError(f'{name}: receipt architecture {receipt.get("architecture")!r} != {expected_arch!r}')
        expected_inputs = fedoralib.recipe_inputs(source_dir, name, fedora)
        if receipt.get('recipe_inputs') != expected_inputs:
            raise ValueError(f'{name}: receipt recipe_inputs do not match {source_commit}')
        source_pin = fedoralib.sources(source_dir, fedora).get(name)
        if source_commit != current_commit:
            current_dir = _extract_package(root, current_commit, name, scratch)
            if fedoralib.recipe_inputs(current_dir, name, fedora) != expected_inputs:
                raise ValueError(f'{name}: carried recipe inputs changed by {current_commit}')
            if fedoralib.sources(current_dir, fedora).get(name) != source_pin:
                raise ValueError(f'{name}: carried source pin changed by {current_commit}')
        requirements[name] = (expected_arch, is_heavy, expected_inputs, source_pin)
    if repository is None:
        return
    fetch = api or lib.gh_api
    cache = run_cache if run_cache is not None else {}
    unmatched = set(requirements)
    for run in sorted(runs, key=lambda item: item['id'], reverse=True):
        if not unmatched:
            break
        run_id = run['id']
        if run_id not in cache:
            cache[run_id] = fetch(f'repos/{repository}/actions/runs/{run_id}')
        live_run = cache[run_id]
        if (not isinstance(live_run, dict)
                or live_run.get('id') != run_id
                or live_run.get('head_sha') != run['head_sha']
                or live_run.get('path') != '.github/workflows/rpms.yml'
                or live_run.get('event') not in ('push', 'workflow_dispatch')
                or (live_run.get('head_repository') or {}).get('full_name') != repository):
            raise ValueError(f'build run {run_id} failed live producer verification')
        for name in list(unmatched):
            expected_arch, is_heavy, expected_inputs, source_pin = requirements[name]
            receipt = by_package[name]
            gcp = 'gcp_provenance' in receipt
            if gcp:
                evidence = receipt['gcp_provenance']
                if ((expected_arch == 'x86_64') != (name in rpm_provenance.X86_PACKAGES)
                        or live_run.get('head_branch') != 'main'
                        or not isinstance(evidence, dict) or evidence.get('run_id') != run_id):
                    continue
            if run['head_sha'] != source_commit:
                recipe = f'packages/{name}'
                if not _git(root, 'ls-tree', '--name-only', run['head_sha'], '--', recipe).stdout.strip():
                    continue
                run_dir = _extract_package(root, run['head_sha'], name, scratch)
                if (fedoralib.recipe_inputs(run_dir, name, fedora) != expected_inputs
                        or fedoralib.sources(run_dir, fedora).get(name) != source_pin):
                    continue
            for attempt in receipt_producer_attempts(receipt, repository, run, fedora, fetch, cache):
                meta, jobs = attempt_jobs(repository, run, attempt, fetch, cache, live_run)
                if gcp:
                    if any(meta.get(key) != live_run.get(key) for key in ('head_branch', 'workflow_id', 'event')):
                        continue
                    eligible = rpm_provenance.verified_gcp_receipt(
                        receipt, meta, repository, fedora,
                        jobs=(job for job in jobs if job.get('run_attempt') == attempt),
                    )
                else:
                    job_names, label = expected_builder_jobs(name, fedora, expected_arch, is_heavy)
                    if (name in {'mesa-aurora', 'kernel-aurora'} and fedora == 44 and meta.get('event') == 'workflow_dispatch'
                            and meta.get('head_branch') == 'main'):
                        job_names.add(f'F44 candidate ({name})')
                    eligible = any(job.get('conclusion') == 'success' and job.get('name') in job_names
                                   and job.get('runner_group_name') == 'GitHub Actions'
                                   and label in (job.get('labels') or ()) for job in jobs)
                if eligible:
                    unmatched.remove(name)
                    break
    if unmatched:
        raise ValueError(
            f'Fedora {fedora} packages lack verified rpms.yml producer jobs: '
            + ', '.join(sorted(unmatched))
        )


def verify_index(manifest, builds, checksums, downloaded, prior=None, check_origin=None,
                 fedora=45, tag=None, repository=None, root=ROOT):
    fedora = fedoralib.release(fedora)
    packages = package_digests(manifest, checksums, fedora, tag=tag, repository=repository)
    binaries = {name for name in downloaded if edgelib.binary_rpm(name)}
    if set(packages) != binaries or not downloaded <= checksums.keys():
        raise ValueError(f'the Fedora {fedora} base files differ from the authenticated manifest')
    validate_builds(builds, fedora)
    current_commit = builds['publishing_commit']
    origins = native_receipts(builds, fedora)
    direct_assets = packages.keys() & origins.keys()
    if any(len(origins[asset]) != 1 for asset in direct_assets):
        raise ValueError(f'a Fedora {fedora} base RPM lacks an unambiguous native build receipt')
    with tempfile.TemporaryDirectory(prefix=f'edge-f{fedora}-origin-') as origin_scratch:
        run_cache = {}
        origin_checker = check_origin or (
            lambda target_commit, snapshot_builds, receipts: verify_snapshot_producer(
                snapshot_builds, receipts, target_commit, Path(origin_scratch), fedora=fedora,
                repository=repository, root=root, run_cache=run_cache,
            )
        )
        if direct_assets:
            origin_checker(current_commit, builds, [origins[asset][0] for asset in sorted(direct_assets)])
        pending = packages.keys() - direct_assets
        seen = set()
        current_builds = builds
        while pending and prior is not None and current_builds.get('base_release'):
            prior_tag = fedoralib.snapshot(current_builds['base_release'], fedora)
            if prior_tag in seen or len(seen) >= 30:
                raise ValueError(f'cyclic or excessive Fedora {fedora} Testing base history')
            seen.add(prior_tag)
            older_packages, current_builds = prior(prior_tag)
            if any(older_packages.get(asset) != packages[asset] for asset in pending):
                raise ValueError(f'a carried Fedora {fedora} RPM differs from its authenticated predecessor')
            prior_origins = native_receipts(current_builds, fedora)
            matched = pending & prior_origins.keys()
            if not matched:
                continue
            validate_builds(current_builds, fedora)
            if any(len(prior_origins[asset]) != 1 for asset in matched):
                raise ValueError(f'a carried Fedora {fedora} RPM lacks an unambiguous native build receipt')
            origin_checker(current_commit, current_builds, [prior_origins[asset][0] for asset in sorted(matched)])
            for asset in matched:
                origins[asset] = prior_origins[asset]
                pending.remove(asset)
    if pending or any(len(origins.get(asset, ())) != 1 for asset in packages):
        raise ValueError(f'a Fedora {fedora} base RPM lacks an unambiguous native build receipt')
    recipes = {origins[asset][0]['package'] for asset in packages}
    if not REQUIRED_RECIPES <= recipes:
        raise ValueError(f'the Fedora {fedora} base lacks the full kernel or Mesa family')


def snapshot_metadata(directory, fedora=45):
    fedora = fedoralib.release(fedora)
    checksums = {}
    for line in (directory / 'SHA256SUMS').read_text().splitlines():
        checksum, name = line.split(maxsplit=1)
        name = name.lstrip('*')
        if name in checksums or not HEX64.fullmatch(checksum):
            raise ValueError(f'invalid or repeated Fedora {fedora} asset checksum')
        checksums[name] = checksum
    manifest = directory / 'manifest.json'
    builds = directory / 'builds.json'
    for path in (manifest, builds):
        if checksums.get(path.name) != digest(path):
            raise ValueError(f'{path.name} is outside the authenticated asset list')
    indexed = json.loads(builds.read_text())
    commit = indexed.get('publishing_commit')
    if not isinstance(commit, str) or not HEX40.fullmatch(commit):
        raise ValueError(f'invalid Fedora {fedora} publication source')
    return json.loads(manifest.read_text()), indexed, checksums


def authenticate_prior(repository, tag, scratch, fedora=45):
    fedora = fedoralib.release(fedora)
    tag = fedoralib.snapshot(tag, fedora)
    directory = scratch / tag
    subprocess.run(['gh', 'release', 'download', tag, '--repo', repository, '--dir', str(directory),
                    '--pattern', 'manifest.json', '--pattern', 'builds.json', '--pattern', 'SHA256SUMS'],
                   check=True, timeout=45)
    manifest, builds, checksums = snapshot_metadata(directory, fedora)
    proof = subprocess.check_output([
        'gh', 'attestation', 'verify', str(directory / 'manifest.json'), '--repo', repository,
        '--signer-workflow', f'{repository}/.github/workflows/publish.yml', '--source-ref', 'refs/heads/main',
        '--source-digest', builds['publishing_commit'], '--deny-self-hosted-runners', '--format', 'json',
    ], timeout=45)
    edgelib.verify_single_attestation(json.loads(proof), checksums, source_ref='refs/heads/main')
    return package_digests(manifest, checksums, fedora, tag=tag, repository=repository), builds


def verify(directory, repository=None, fedora=45, tag=None, root=ROOT, api=None):
    fedora = fedoralib.release(fedora)
    manifest, indexed, checksums = snapshot_metadata(directory, fedora)
    files = list(directory.glob('*.rpm'))
    if any(path.is_symlink() or not path.is_file() for path in files):
        raise ValueError(f'the Fedora {fedora} base contains an unsafe RPM path')
    edgelib.verify_binary_inventory(directory, manifest, checksums)
    with tempfile.TemporaryDirectory(prefix=f'edge-f{fedora}-predecessors-', dir=directory.parent) as scratch:
        scratch_path = Path(scratch)
        run_cache = {}
        prior = (lambda prior_tag: authenticate_prior(repository, prior_tag, scratch_path, fedora)) if repository else None
        verify_index(
            manifest, indexed, checksums, {path.name for path in files}, prior,
            lambda target_commit, snapshot_builds, receipts: verify_snapshot_producer(
                snapshot_builds, receipts, target_commit, scratch_path, fedora=fedora,
                repository=repository, root=root, api=api, run_cache=run_cache,
            ),
            fedora=fedora, tag=tag, repository=repository, root=root,
        )
    return {'packaging_commit': indexed['publishing_commit'], 'manifest_sha256': checksums['manifest.json'],
            'builds_sha256': checksums['builds.json']}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base', type=Path)
    parser.add_argument('--fedora-release', type=int, choices=fedoralib.RELEASES, default=45)
    parser.add_argument('--tag', help='requested Testing snapshot tag bound to manifest.asset_base')
    parser.add_argument('--repository')
    args = parser.parse_args()
    if args.repository and not args.tag:
        parser.error('--tag is required when --repository is given')
    print(json.dumps(verify(args.base, args.repository, args.fedora_release, tag=args.tag)))
