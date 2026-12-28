#!/usr/bin/env python3
"""Choose native builds for changed Fedora packages.

A build qualifies under import-rpm-build.py's rules: a successful push or
manual rpms.yml run whose commit is merged, with the package recipe, its
source pin and the shared build tooling unchanged since. The newest
qualifying run with an unexpired artifact wins for each required build.
Publish ready updates alongside the last signed outputs of pending recipes.
Record those recipes for recovery even when the next tag already contains
their changes. Assembly checks the signed base and full repository closure.
"""
import argparse
import datetime
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / 'scripts'))
import updatelib as lib  # noqa: E402
import fedoralib  # noqa: E402

_spec = importlib.util.spec_from_file_location('importer', ROOT / 'scripts/import-rpm-build.py')
importer = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(importer)

WORKFLOW = 'rpms.yml'
RETENTION_DAYS = 30


def packages(root):
    return sorted(path.parent.name for path in (root / 'packages').glob('*/*.spec')
                  if path.stem == path.parent.name)


def unchanged_recipes(root, commit):
    """Compare all recipe tree IDs in two Git calls, including nested files and modes."""
    def entries(ref):
        listing = subprocess.check_output(
            ['git', '-C', str(root), 'ls-tree', '-d', '-z', ref, '--', 'packages/'])
        return set(listing.split(b'\0'))

    # Intersect complete records so both the directory name and object ID must match.
    return {os.fsdecode(row.split(b'\t', 1)[1]).removeprefix('packages/')
            for row in entries(commit) & entries('HEAD') if row}


def eligible_packages(root, run, repository):
    commit = run.get('head_sha', '')
    if (run.get('conclusion') != 'success' or run.get('head_repository', {}).get('full_name') != repository
            or run.get('event') not in ('push', 'workflow_dispatch')
            or run.get('path') != f'.github/workflows/{WORKFLOW}' or not lib.HEX40.fullmatch(commit)
            or not lib.is_ancestor(root, commit)):
        return set()
    for path in importer.SHARED:
        if lib.tree_id(root, commit, path) != lib.tree_id(root, 'HEAD', path):
            return set()
    try:
        previous = lib.json_at(root, commit, 'sources.json')
    except Exception:
        return set()
    current = json.loads((root / 'sources.json').read_text())
    unchanged = unchanged_recipes(root, commit)
    # scripts/build-rpm embeds a GL repository built from the Mesa pin.
    if previous.get('mesa-aurora') != current.get('mesa-aurora'):
        unchanged.discard('aurora-flatpak-gl')
    return {name for name in packages(root)
            if name in unchanged and previous.get(name) == current.get(name)}


def successful_runs(repository, now=None, api=lib.gh_api):
    now = now or datetime.datetime.now(datetime.timezone.utc)
    oldest = now - datetime.timedelta(days=RETENTION_DAYS)
    runs = []
    for page in range(1, 6):
        batch = api(f'repos/{repository}/actions/workflows/{WORKFLOW}/runs?status=success&per_page=100'
                    f'&page={page}').get('workflow_runs', [])
        fresh = [run for run in batch
                 if datetime.datetime.fromisoformat(run['created_at'].replace('Z', '+00:00')) >= oldest]
        runs.extend(fresh)
        if len(batch) < 100 or len(fresh) < len(batch):
            break
    return sorted(runs, key=lambda run: (run['created_at'], run['id']), reverse=True)


def newest_artifacts(repository, run_id, api=lib.gh_api):
    pages = api(f'repos/{repository}/actions/runs/{run_id}/artifacts?per_page=100', paginate=True)
    newest = {}
    for artifact in [item for page in pages for item in page['artifacts']]:
        if artifact['expired']:
            continue
        current = newest.get(artifact['name'])
        if current is None or (artifact['created_at'], artifact['id']) > (current['created_at'], current['id']):
            newest[artifact['name']] = artifact
    return newest


def published_runs(repository, limit=30, fedora=44, base_release=None):
    """Return published run IDs, the selected base and its pending recipes."""
    snapshots = []
    # Another release's snapshots must not hide this release's base/history.
    # Small pages, newest first (lib.releases): a page of 100 releases times out.
    for release in lib.releases(repository):
        if (release['tag_name'].startswith(fedoralib.prefix(fedora)) and not release['draft']
                and (fedora != 44 or not release['tag_name'].startswith('testing-f45-'))):
            snapshots.append(release)
            if len(snapshots) >= limit:
                break
    snapshots = sorted(snapshots, key=lambda r: r['created_at'], reverse=True)[:limit]
    found = set()
    base = base_release or (snapshots[0]['tag_name'] if snapshots else None)
    deferred = set()
    for release in snapshots:
        asset = next((a for a in release['assets'] if a['name'] == 'builds.json'), None)
        if asset:
            data = json.loads(lib.gh('api', '-H', 'Accept: application/octet-stream',
                                     f'repos/{repository}/releases/assets/{asset["id"]}').stdout)
            if release['tag_name'] == base:
                deferred.update(data.get('deferred', []))
            found.update(int(build['id']) for build in data.get('builds', []))
    return found, base, deferred


def changed_snapshot_recipes(root, snapshot, fedora):
    """Find current recipes whose selected inputs differ from the snapshot tag."""
    base = f'refs/tags/{snapshot}'
    previous = lib.json_at(root, base, 'sources.json')
    overlay = f'f{fedora}'
    base_files = lib.git(root, 'ls-tree', '-r', '--name-only', '-z', base, '--', 'packages')
    for path in base_files.split('\0'):
        if re.fullmatch(rf'packages/[^/]+/{overlay}/sources\.json', path):
            previous.update(lib.json_at(root, base, path))
    current = fedoralib.sources(root, fedora)
    changed = {name for name in previous.keys() | current.keys() if previous.get(name) != current.get(name)}
    if 'mesa-aurora' in changed:
        changed.add('aurora-flatpak-gl')
    paths = lib.git(root, 'diff', '--name-only', '--no-renames', '-z', base, 'HEAD', '--', 'packages')
    for path in paths.split('\0'):
        parts = path.split('/')
        if len(parts) == 3:
            _, name, filename = parts
            if not (root / 'packages' / name / overlay / filename).is_file():
                changed.add(name)
        elif len(parts) == 4 and parts[2] == overlay:
            changed.add(parts[1])
    return changed


def resolve(root, repository, runs, artifacts_for, published=frozenset(), base_release=None,
            fedora=44, deferred=frozenset()):
    fedora = fedoralib.release(fedora)
    if base_release:
        fedoralib.snapshot(base_release, fedora)
    wanted = packages(root)
    changed = changed_snapshot_recipes(root, base_release, fedora) & set(wanted) if base_release else set(wanted)
    # The snapshot tag points to the publisher, even for RPMs it kept from
    # the previous release. A tag diff alone would forget unfinished builds.
    changed.update(deferred.intersection(wanted))
    candidates = set(wanted)
    if base_release and candidates != changed:
        base = f'refs/tags/{base_release}'
        # A full rebuild can change bytes without changing the version. Avoid
        # importing it when the recipe tree, pins and build tools still match.
        # A changed input must go through the normal payload checks.
        if not lib.git(root, 'diff', '--name-only', base, 'HEAD', '--', *importer.SHARED):
            candidates -= unchanged_recipes(root, base) - changed
    chosen = {}
    for run in runs:
        pending = candidates - chosen.keys()
        if not pending:
            break
        names = eligible_packages(root, run, repository) & pending
        if not names:
            continue
        artifacts = artifacts_for(run['id'])
        for name in sorted(names):
            artifact = artifacts.get(fedoralib.artifact(name, fedora))
            if artifact:
                chosen[name] = {'run': run['id'], 'head_sha': run['head_sha'], 'artifact': artifact['id'],
                                'digest': artifact['digest'], 'bytes': artifact['size_in_bytes']}
    rebuild = sorted(changed - chosen.keys())
    carried = [name for name in wanted if name not in chosen and name not in changed]
    ready = not changed.isdisjoint(chosen) or any(item['run'] not in published for item in chosen.values())
    # A new recipe cannot have a signed predecessor. Avoid collecting the
    # whole base in that case. Assembly still checks the actual inventory.
    can_defer = base_release and ready and all(
        lib.tree_id(root, f'refs/tags/{base_release}', f'packages/{name}/{name}.spec')
        for name in rebuild)
    if rebuild and not can_defer:
        action = 'missing'
    elif ready:
        action = 'publish'
        carried = sorted(carried + rebuild)
    else:
        action = 'up-to-date'
    groups = {}
    for name, item in chosen.items():
        groups.setdefault(item['run'], []).append(name)
    return {'schema': 1, 'action': action, 'head': lib.git(root, 'rev-parse', 'HEAD'),
            'base_release': base_release, 'packages': chosen, 'carried': carried,
            **({'fedora': fedora} if fedora != 44 else {}),
            'runs': [{'run': run, 'packages': sorted(names)} for run, names in sorted(groups.items())],
            'rebuild': rebuild}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--fedora-release', type=int, choices=fedoralib.RELEASES, default=44)
    parser.add_argument('--repository', required=True)
    parser.add_argument('--base-release', help='snapshot supplying unchanged packages (default: newest testing-*)')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', args.repository):
        parser.error('--repository owner/name')
    published, base, deferred = published_runs(args.repository, fedora=args.fedora_release,
                                               base_release=args.base_release)
    plan = resolve(ROOT, args.repository, successful_runs(args.repository),
                   lambda run_id: newest_artifacts(args.repository, run_id), published,
                   base, args.fedora_release, deferred)
    args.output.write_text(json.dumps(plan, indent=2) + '\n')
    lib.write_github_output(action=plan['action'], base_release=plan['base_release'] or '',
                            rebuild=' '.join(plan['rebuild']))
    for name, item in sorted(plan['packages'].items()):
        print(f'{name}: run {item["run"]} ({item["head_sha"][:12]})')
    for name in plan['carried']:
        print(f'{name}: carried from {plan["base_release"]}')
    if plan['rebuild']:
        print('Awaiting native builds:', ' '.join(plan['rebuild']))
    print(f'Action: {plan["action"]}')


if __name__ == '__main__':
    main()
