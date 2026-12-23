#!/usr/bin/env python3
"""Merge a native build delta with an authenticated, complete RPM snapshot."""
import argparse
import hashlib
import json
import re
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fedoralib

ROOT = Path(__file__).resolve().parents[1]
# The prebuilt Flatpak extension inside the aurora-flatpak-gl source RPM.
FLATPAK_REPO = re.compile(r'aurora-flatpak-gl-repo-[0-9a-f]{12}\.tar')


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


RPM_CONTENT_QUERY = (
    '[F\t%{FILENAMES}\t%{FILEDIGESTS}\t%{FILEMODES}\t%{FILELINKTOS}'
    '\t%{FILEUSERNAME}\t%{FILEGROUPNAME}\t%{FILEFLAGS}\t%{FILECAPS}'
    '\t%{FILEVERIFYFLAGS}\t%{FILELANGS}\n]'
    '[REQ\t%{REQUIRENAME}\t%{REQUIREFLAGS}\t%{REQUIREVERSION}\n]'
    '[PROV\t%{PROVIDENAME}\t%{PROVIDEFLAGS}\t%{PROVIDEVERSION}\n]'
    '[CONF\t%{CONFLICTNAME}\t%{CONFLICTFLAGS}\t%{CONFLICTVERSION}\n]'
    '[OBS\t%{OBSOLETENAME}\t%{OBSOLETEFLAGS}\t%{OBSOLETEVERSION}\n]'
    '[REC\t%{RECOMMENDNAME}\t%{RECOMMENDFLAGS}\t%{RECOMMENDVERSION}\n]'
    '[SUG\t%{SUGGESTNAME}\t%{SUGGESTFLAGS}\t%{SUGGESTVERSION}\n]'
    '[SUP\t%{SUPPLEMENTNAME}\t%{SUPPLEMENTFLAGS}\t%{SUPPLEMENTVERSION}\n]'
    '[ENH\t%{ENHANCENAME}\t%{ENHANCEFLAGS}\t%{ENHANCEVERSION}\n]'
    '[ORD\t%{ORDERNAME}\t%{ORDERFLAGS}\t%{ORDERVERSION}\n]'
    '[TRIGS\t%{TRIGGERSCRIPTS}\x1e]'
    '[TRIGP\t%{TRIGGERSCRIPTPROG}\x1e]'
    '[TRIGF\t%{TRIGGERSCRIPTFLAGS}\x1e]'
    '[TRIGI\t%{TRIGGERINDEX}\x1e]'
    '[TRIGM\t%{TRIGGERNAME}\t%{TRIGGERFLAGS}\t%{TRIGGERVERSION}\n]'
    '[FTRIGS\t%{FILETRIGGERSCRIPTS}\x1e]'
    '[FTRIGP\t%{FILETRIGGERSCRIPTPROG}\x1e]'
    '[FTRIGF\t%{FILETRIGGERSCRIPTFLAGS}\x1e]'
    '[FTRIGPR\t%{FILETRIGGERPRIORITIES}\x1e]'
    '[FTRIGI\t%{FILETRIGGERINDEX}\x1e]'
    '[FTRIGM\t%{FILETRIGGERNAME}\t%{FILETRIGGERFLAGS}\t%{FILETRIGGERVERSION}\n]'
    '[TFTRIGS\t%{TRANSFILETRIGGERSCRIPTS}\x1e]'
    '[TFTRIGP\t%{TRANSFILETRIGGERSCRIPTPROG}\x1e]'
    '[TFTRIGF\t%{TRANSFILETRIGGERSCRIPTFLAGS}\x1e]'
    '[TFTRIGPR\t%{TRANSFILETRIGGERPRIORITIES}\x1e]'
    '[TFTRIGI\t%{TRANSFILETRIGGERINDEX}\x1e]'
    '[TFTRIGM\t%{TRANSFILETRIGGERNAME}\t%{TRANSFILETRIGGERFLAGS}\t%{TRANSFILETRIGGERVERSION}\n]'
    'PREIN\x1f%|PREIN?{%{PREIN}}:{}|\x1f%|PREINPROG?{%{PREINPROG}}:{}|\x1f%|PREINFLAGS?{%{PREINFLAGS}}:{}|\x1e'
    'POSTIN\x1f%|POSTIN?{%{POSTIN}}:{}|\x1f%|POSTINPROG?{%{POSTINPROG}}:{}|\x1f%|POSTINFLAGS?{%{POSTINFLAGS}}:{}|\x1e'
    'PREUN\x1f%|PREUN?{%{PREUN}}:{}|\x1f%|PREUNPROG?{%{PREUNPROG}}:{}|\x1f%|PREUNFLAGS?{%{PREUNFLAGS}}:{}|\x1e'
    'POSTUN\x1f%|POSTUN?{%{POSTUN}}:{}|\x1f%|POSTUNPROG?{%{POSTUNPROG}}:{}|\x1f%|POSTUNFLAGS?{%{POSTUNFLAGS}}:{}|\x1e'
    'PRETRANS\x1f%|PRETRANS?{%{PRETRANS}}:{}|\x1f%|PRETRANSPROG?{%{PRETRANSPROG}}:{}|\x1f%|PRETRANSFLAGS?{%{PRETRANSFLAGS}}:{}|\x1e'
    'POSTTRANS\x1f%|POSTTRANS?{%{POSTTRANS}}:{}|\x1f%|POSTTRANSPROG?{%{POSTTRANSPROG}}:{}|\x1f%|POSTTRANSFLAGS?{%{POSTTRANSFLAGS}}:{}|\x1e'
    'PREUNTRANS\x1f%|PREUNTRANS?{%{PREUNTRANS}}:{}|\x1f%|PREUNTRANSPROG?{%{PREUNTRANSPROG}}:{}|\x1f%|PREUNTRANSFLAGS?{%{PREUNTRANSFLAGS}}:{}|\x1e'
    'POSTUNTRANS\x1f%|POSTUNTRANS?{%{POSTUNTRANS}}:{}|\x1f%|POSTUNTRANSPROG?{%{POSTUNTRANSPROG}}:{}|\x1f%|POSTUNTRANSFLAGS?{%{POSTUNTRANSFLAGS}}:{}|\x1e'
    'VERIFYSCRIPT\x1f%|VERIFYSCRIPT?{%{VERIFYSCRIPT}}:{}|\x1f%|VERIFYSCRIPTPROG?{%{VERIFYSCRIPTPROG}}:{}|\x1f%|VERIFYSCRIPTFLAGS?{%{VERIFYSCRIPTFLAGS}}:{}|\x1e'
)


def payload_digest(path):
    """SHA-256 of an RPM's signature-independent install-affecting manifest.

    Covers installed files (path, digest, mode, symlink target, owner, group,
    file flags, capabilities), dependencies/provides/conflicts/obsoletes/weak
    deps, triggers, and install/uninstall/transaction scriptlets. Independent
    of GPG signature headers and build-time metadata, so comparing an unsigned
    candidate RPM against a signed base RPM at the same EVR catches real
    payload or metadata changes without false positives on identical rebuilds.
    """
    try:
        rows = subprocess.check_output(
            ['rpm', '-qp', '--qf', RPM_CONTENT_QUERY, str(path)],
            stderr=subprocess.DEVNULL,
            text=True,
        )
    except (FileNotFoundError, subprocess.CalledProcessError):
        return digest(path)
    if not rows:
        return digest(path)
    return hashlib.sha256(rows.encode('utf-8')).hexdigest()


def asset_name(filename):
    """The name GitHub stored a release asset under: other characters
    become '.'. A snapshot signed before sign-repository.py used these
    names lists aura-1.0.0~b1-... while its asset is aura-1.0.0.b1-...."""
    return re.sub(r'[^A-Za-z0-9._-]', '.', filename)


def metadata(path):
    row = subprocess.check_output(['rpm', '-qp', '--qf', '%{NAME}\t%{ARCH}\t%{SOURCERPM}\n', str(path)],
                                  text=True).strip().split('\t')
    if len(row) != 3 or row[1] not in ('aarch64', 'noarch') or not row[2].endswith(('.src.rpm', '.nosrc.rpm')):
        raise ValueError(f'Unsupported binary RPM: {path.name}')
    return tuple(row)


def expected_source_recipes(fedora=44):
    options = [] if fedora == 44 else ["--define", "fedora 45", "--define", "dist .fc45"]
    recipes = {}
    for name in fedoralib.package_names(ROOT):
        spec = fedoralib.recipe_files(ROOT, name, fedora)[name + ".spec"]
        source = subprocess.check_output([
            'rpmspec', '--srpm', '-q', '--qf', '%{NAME}-%{VERSION}-%{RELEASE}.%|NOSOURCE?{no}:{}|src.rpm', *options, str(spec),
        ], text=True).strip()
        recipes[source] = name
    return recipes


def expected_sources(fedora=44):
    return set(expected_source_recipes(fedora))


def verify_signature(path, database):
    output = subprocess.check_output([
        'rpmkeys', '--dbpath', str(database), '--checksig', '--verbose', str(path),
    ], text=True)
    if not any(re.search(r'\bsignature\b.*:\s*OK\s*$', line, re.I) for line in output.splitlines()):
        raise ValueError(f'Base RPM has no authenticated signature: {path.name}')


def verify_base(directory, key, fingerprint):
    manifest = json.loads((directory / 'manifest.json').read_text())
    if manifest.get('signing_key') != fingerprint:
        raise ValueError('The base snapshot names another signing key')
    entries = manifest['packages']
    names = {asset_name(row['filename']) for row in entries}
    if len(names) != len(entries) or names != {path.name for path in directory.glob('*.rpm') if not path.name.endswith(('.src.rpm', '.nosrc.rpm'))}:
        raise ValueError('The base RPM inventory differs from its manifest')
    with tempfile.TemporaryDirectory(prefix='aurora-base-rpm-keys-') as temporary:
        subprocess.run(['rpmkeys', '--dbpath', temporary, '--import', str(key)], check=True)
        for entry in entries:
            path = directory / asset_name(entry['filename'])
            if path.is_symlink() or path.parent != directory or path.stat().st_size != entry['bytes'] or digest(path) != entry['sha256']:
                raise ValueError(f'Base package checksum mismatch: {path.name}')
            verify_signature(path, temporary)


class IncompleteSnapshot(ValueError):
    def __init__(self, missing, unexpected):
        super().__init__(f'Incomplete or stale snapshot; missing={sorted(missing)}, unexpected={sorted(unexpected)}')
        self.missing = missing


# Binary packages a snapshot must carry together from Aurora's own build of
# their source recipe. Repository priority keeps a system on Aurora's build
# only while it is published; without it dnf moves to Fedora's stock package
# and silently drops what Aurora patches in (Firefox: the V4L2 request video
# decoder). Images without a browser are not affected: this only checks what
# the repository serves.
REQUIRED_TOGETHER = {
    'firefox': (('firefox', 'aarch64'), ('firefox-langpacks', 'aarch64')),
    'ffmpeg': (('libavcodec-free', 'aarch64'), ('libavcodec-freeworld', 'aarch64')),
    # DNF can skip Aurora Settings if only fwupd subpackages are present.
    'fwupd': (('fwupd', 'aarch64'),),
    'gnome-control-center': (('gnome-control-center', 'aarch64'),
                             ('gnome-control-center-filesystem', 'noarch')),
}


class MissingRequiredPackage(ValueError):
    def __init__(self, recipe, message):
        super().__init__(message)
        self.recipe = recipe


class UnbumpedPayloadReplacement(ValueError):
    """A candidate RPM changed installed payload at the same EVR as the live base snapshot."""

    def __init__(self, conflicts):
        lines = [
            f'{name}.{arch} ({source}): payload {old_digest[:12]} -> {new_digest[:12]}'
            for name, arch, source, old_digest, new_digest in conflicts
        ]
        super().__init__(
            'Candidate RPM payload changed without bumping EVR '
            '(bump Release in the spec so dnf upgrades existing installs): '
            + '; '.join(lines)
        )
        self.conflicts = conflicts


def check_required(selected, expected):
    """Each REQUIRED_TOGETHER set is present, built from the expected Aurora source."""
    for recipe, packages in REQUIRED_TOGETHER.items():
        sources = [s for s in expected if s.rsplit('-', 2)[0] == recipe]
        if not sources:
            continue  # The recipe is not part of this release's distribution.
        source = sources[0]
        if '.aurora' not in source.rsplit('-', 1)[1]:
            raise MissingRequiredPackage(recipe, f'{recipe}: {source} is not an Aurora build')
        for name, arch in packages:
            found = selected.get((name, arch))
            if found is None:
                raise MissingRequiredPackage(recipe, f'Snapshot lacks {name}.{arch} from {source}')
            if found[1] != source:
                raise MissingRequiredPackage(recipe, f'{name}.{arch} comes from {found[1]}, not {source}')


def source_rpm(directory, source):
    """The source RPM named source in directory, under its own or its release-asset name."""
    if directory is None:
        return None
    for name in (source, asset_name(source)):
        path = directory / name
        if path.is_file() and not path.is_symlink():
            return path
    return None


def without_download_origin(value):
    """A flatpak-builder manifest without where its checksummed sources came from.

    The same archive may be downloaded by flatpak-builder (url) or handed to it
    as a file (path). Its sha256 stays in, so another archive still counts.
    """
    if isinstance(value, list):
        return [without_download_origin(item) for item in value]
    if not isinstance(value, dict):
        return value
    origin = {'url', 'path', 'dest-filename'} if value.get('sha256') and value.get('type') == 'archive' else set()
    return {key: without_download_origin(item) for key, item in value.items() if key not in origin}


def flatpak_repo_identity(archive):
    """What a Flatpak repository tar holds, or None if ostree can't read it.

    Building the same extension twice gives two repositories: flatpak-builder
    writes the build date into files/manifest.json, and with it every checksum
    above that file changes. So list each runtime's files with their modes and
    checksums, and leave out that one date and where the build got its
    checksummed source archives from.
    """
    with tempfile.TemporaryDirectory(prefix='aurora-flatpak-') as temporary:
        try:
            with tarfile.open(archive) as tar:
                tar.extractall(temporary, filter='data')
            repository, = (path.parent for path in Path(temporary).rglob('config') if (path.parent / 'objects').is_dir())

            def ostree(*args):
                return subprocess.check_output(['ostree', f'--repo={repository}', *args], stderr=subprocess.DEVNULL)

            rows = []
            for ref in sorted(ref for ref in ostree('refs').decode().split() if ref.startswith('runtime/')):
                rows.append(ref)
                for line in ostree('ls', '-R', '-C', ref).decode().splitlines():
                    kind, path = line[0], line[line.index(' /') + 1:]
                    if kind == '-' and path == '/files/manifest.json':
                        manifest = json.loads(ostree('cat', ref, path))
                        manifest.pop('source-date-epoch', None)
                        line = 'manifest ' + json.dumps(without_download_origin(manifest), sort_keys=True)
                    elif kind == 'd':
                        # mode, owner, group, size, checksum of the contents, checksum of the metadata, path
                        fields = line.split(None, 6)
                        line = ' '.join(fields[:4] + fields[5:])
                    rows.append(line)
            if not any(row.startswith('manifest ') for row in rows):
                return None
        except (OSError, ValueError, KeyError, IndexError, tarfile.TarError, subprocess.CalledProcessError):
            return None
    return hashlib.sha256('\n'.join(rows).encode()).hexdigest()


def source_identity(path):
    """What a source RPM builds on this Fedora release, or None if unreadable.

    The spec as rpmspec expands it here (so a change inside another release's
    %if block does not count), plus the name and digest of every other file
    the source RPM carries (sources and patches). The prebuilt Flatpak
    extension counts by its contents, see flatpak_repo_identity().
    """
    try:
        rows = subprocess.check_output(['rpm', '-qp', '--qf', '[%{FILENAMES}\t%{FILEDIGESTS}\n]', str(path)],
                                       stderr=subprocess.DEVNULL, text=True).splitlines()
        specs = [row.split('\t', 1)[0] for row in rows if row.split('\t', 1)[0].endswith('.spec')]
        if len(specs) != 1:
            return None
        with tempfile.TemporaryDirectory(prefix='aurora-srpm-') as temporary:
            archive = subprocess.run(['rpm2cpio', str(path)], check=True, capture_output=True).stdout
            spec_text = subprocess.run(['cpio', '-i', '--quiet', '--to-stdout', specs[0], './' + specs[0]], input=archive,
                                       check=True, capture_output=True).stdout
            spec_path = Path(temporary) / specs[0]
            spec_path.write_bytes(spec_text)
            parsed = subprocess.run(['rpmspec', '-P', '--define', f'_sourcedir {temporary}', str(spec_path)],
                                    check=True, capture_output=True, text=True).stdout
            # The temporary directory's name differs on every call, a false
            # %if leaves blank lines behind, and %changelog (last section,
            # not installed) gains entries for rebuilds on other releases.
            lines = parsed.replace(temporary, '%{_sourcedir}').splitlines()
            lines = lines[:next((i for i, line in enumerate(lines) if line.strip() == '%changelog'), len(lines))]
            parsed = '\n'.join(line for line in lines if line.strip())
    except (FileNotFoundError, subprocess.CalledProcessError, OSError):
        return None
    if not parsed.strip():
        return None
    others = []
    for row in rows:
        name, _, checksum = row.partition('\t')
        if name == specs[0]:
            continue
        if FLATPAK_REPO.fullmatch(name):
            with tempfile.TemporaryDirectory(prefix='aurora-srpm-') as temporary:
                with open(Path(temporary) / name, 'wb') as stream:
                    archive = subprocess.Popen(['rpm2cpio', str(path)], stdout=subprocess.PIPE)
                    subprocess.run(['cpio', '-i', '--quiet', '--to-stdout', name, './' + name], stdin=archive.stdout,
                                   stdout=stream, check=False)
                    archive.stdout.close()
                    archive.wait()
                contents = flatpak_repo_identity(Path(temporary) / name)
            row = f'{name}\t{contents or checksum}'
        others.append(row)
    others.sort()
    return hashlib.sha256(('\n'.join(others) + '\n\x1e' + parsed).encode('utf-8')).hexdigest()


def carry_forward_sources(base, base_items, fresh, conflicts, candidate_srpms):
    """Sources whose same-EVR rebuild differs from the base only by build noise.

    A rebuild that is not byte-reproducible (kwin, gstreamer, ffmpeg...) changes
    file digests at an unchanged EVR. Publishing it would put two different
    files under one version, and dnf never replaces an installed EVR. When the
    candidate source RPM builds the same thing on this release as the one the
    base snapshot was built from (source_identity) and the same binary packages,
    the already signed and served base RPMs are carried forward unchanged. Any
    change that reaches this release's build still needs a Release bump.
    """
    carried = set()
    for source in sorted({row[2] for row in conflicts}):
        base_srpm = source_rpm(base, source)
        new_srpm = source_rpm(candidate_srpms, source)
        if base_srpm is None or new_srpm is None:
            continue
        base_identity = source_identity(base_srpm)
        if base_identity is None or base_identity != source_identity(new_srpm):
            continue
        built = {key for key, (_, from_source) in fresh.items() if from_source == source}
        served = {key for key, (_, from_source) in base_items.items() if from_source == source}
        if built != served:
            continue
        carried.add(source)
    return carried


def assemble(base, candidates, output, expected, candidate_srpms=None, srpms_output=None,
             deferred_sources=()):
    fresh = {}
    for path in sorted(candidates.glob('*.rpm')):
        if path.name.endswith(('.src.rpm', '.nosrc.rpm')):
            continue
        if path.is_symlink():
            raise ValueError('RPM input is a symlink')
        name, arch, source = metadata(path)
        if (name, arch) in fresh:
            raise ValueError(f'Duplicate candidate package: {name}.{arch}')
        fresh[name, arch] = (path, source)
    if not fresh:
        raise ValueError('No candidate RPMs')
    rebuilt = {source.rsplit('-', 2)[0] for _, source in fresh.values()}
    base_items = {}
    selected = {}
    for path in sorted(base.glob('*.rpm')) if base else []:
        if path.name.endswith(('.src.rpm', '.nosrc.rpm')):
            continue
        name, arch, source = metadata(path)
        if (name, arch) in base_items:
            raise ValueError(f'Duplicate base package: {name}.{arch}')
        base_items[name, arch] = (path, source)

    # Only a planned, unbuilt recipe may use a different source version.
    # Read that version from verified binary headers, never from a filename.
    expected = set(expected)
    deferred = set()
    for current in deferred_sources:
        name = current.rsplit('-', 2)[0]
        previous = {source for _, source in base_items.values() if source.rsplit('-', 2)[0] == name}
        if not previous:
            raise IncompleteSnapshot({current}, set())
        if len(previous) != 1 or name in rebuilt:
            raise ValueError(f'Ambiguous deferred source: {name}')
        expected.remove(current)
        expected.update(previous)
        deferred.update(previous)

    for key, entry in base_items.items():
        _, source = entry
        # Retired recipes stay retired. Never replace part of a deferred set.
        if source in deferred and key in fresh:
            raise ValueError(f'Candidate overlaps deferred source: {source}')
        if source in expected and source.rsplit('-', 2)[0] not in rebuilt:
            selected[key] = entry
    conflicts = []
    chosen_fresh = {}
    for key, (fresh_path, fresh_source) in sorted(fresh.items()):
        base_entry = base_items.get(key)
        if base_entry is not None and base_entry[1] == fresh_source:
            base_digest = payload_digest(base_entry[0])
            fresh_digest = payload_digest(fresh_path)
            if fresh_digest != base_digest:
                conflicts.append((key[0], key[1], fresh_source, base_digest, fresh_digest))
            else:
                # Identical payload at the same EVR: keep the already-authenticated base RPM.
                chosen_fresh[key] = base_entry
                continue
        chosen_fresh[key] = (fresh_path, fresh_source)
    cand_srpms = candidates.parent / 'srpms' if candidate_srpms is None else candidate_srpms
    if conflicts:
        carried = carry_forward_sources(base, base_items, fresh, conflicts, cand_srpms)
        conflicts = [row for row in conflicts if row[2] not in carried]
        if conflicts:
            raise UnbumpedPayloadReplacement(conflicts)
        for key, (_, source) in fresh.items():
            if source in carried:
                chosen_fresh[key] = base_items[key]
        for source in sorted(carried):
            print(f'Carried forward the signed base RPMs of {source}: same build on this release, '
                  'rebuilt binaries differ only because the build is not reproducible')
    selected.update(chosen_fresh)
    actual = {source for _, source in selected.values()}
    if actual != expected:
        raise IncompleteSnapshot(expected - actual, actual - expected)
    check_required(selected, expected)
    output.mkdir()
    for path, _ in selected.values():
        shutil.copyfile(path, output / path.name)
    if srpms_output is not None:
        srpms_output.mkdir()
        base_sources = {source for path, source in selected.values() if base is not None and path.parent == base}
        for source in sorted(actual):
            srpm = (source_rpm(base, source) or source_rpm(cand_srpms, source)
                    if source in base_sources else source_rpm(cand_srpms, source))
            if srpm is not None:
                shutil.copyfile(srpm, srpms_output / srpm.name)
    return sorted(path.name for path, _ in selected.values())


def frozen_sources(base, candidates, current):
    """The source set of a frozen release: the base snapshot plus one ordered build of current recipes."""
    def sources(directory):
        return {metadata(path)[2] for path in directory.glob('*.rpm')
                if not path.name.endswith(('.src.rpm', '.nosrc.rpm'))}

    built = sources(candidates)
    if not built or not built <= set(current):
        raise ValueError(f'Not a build of current recipes: {sorted(built - set(current))}')
    names = {source.rsplit('-', 2)[0] for source in built}
    return built | {source for source in sources(base) if source.rsplit('-', 2)[0] not in names}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fedora-release', type=int, choices=fedoralib.RELEASES, default=44)
    parser.add_argument('--base', type=Path)
    parser.add_argument('--defer', action='append', default=[], metavar='RECIPE',
                        help='keep the verified base outputs for this pending recipe')
    parser.add_argument('--keep-base', action='store_true',
                        help='frozen release: keep every base package that the candidates do not rebuild')
    parser.add_argument('--candidates', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--srpms-output', type=Path,
                        help='copy the source RPM for every selected binary package (including carried-forward base sources)')
    parser.add_argument('--missing-output', type=Path,
                        help='on an incomplete set, write the package names that need a native build')
    args = parser.parse_args()
    if args.base:
        manifest = json.loads((args.base / "manifest.json").read_text())
        if manifest.get("fedora", 44) != args.fedora_release:
            parser.error("Base snapshot belongs to another Fedora release")
        verify_base(args.base, ROOT / 'keys/RPM-GPG-KEY-aurora', (ROOT / 'keys/fingerprint.txt').read_text().strip())
    expected_by_source = expected_source_recipes(args.fedora_release)
    deferred = {source for source, recipe in expected_by_source.items() if recipe in args.defer}
    if args.defer and (not args.base or len(deferred) != len(set(args.defer))):
        parser.error('Deferred recipes require a matching spec and a signed base')
    expected = set(expected_by_source)
    if args.keep_base:
        if not args.base or args.defer:
            parser.error('--keep-base requires a signed base and no deferred recipes')
        expected = frozen_sources(args.base, args.candidates, expected)
    try:
        names = assemble(args.base, args.candidates, args.output, expected,
                         srpms_output=args.srpms_output, deferred_sources=deferred)
    except IncompleteSnapshot as error:
        if args.missing_output:
            missing_recipes = sorted({
                expected_by_source.get(source, source.rsplit('-', 2)[0])
                for source in error.missing
            })
            args.missing_output.write_text(' '.join(missing_recipes) + '\n')
        raise
    except MissingRequiredPackage as error:
        if args.missing_output:
            args.missing_output.write_text(error.recipe + '\n')
        raise
    print(f'Assembled {len(names)} RPMs covering every current source recipe')


if __name__ == '__main__':
    main()
