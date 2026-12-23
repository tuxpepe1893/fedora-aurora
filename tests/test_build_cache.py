"""Verify compiler cache and nproc parallelism wiring."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

try:
    import yaml
except ImportError:  # pragma: no cover - optional on minimal CI runners
    yaml = None

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / 'packages/kernel-aurora/kernel-aurora.spec'
BUILD_RPM = ROOT / 'scripts/build-rpm'
WORKFLOW = ROOT / '.github/workflows/rpms.yml'
CACHE_SHA = '0057852bfaa89a56745cba8c7296529d2fc39830'


def _spec_section(text, name, next_name):
    return text.split(f'\n%{name}\n', 1)[1].split(f'\n%{next_name}\n', 1)[0]


class KernelBuildCacheTests(unittest.TestCase):
    def test_spec_uses_ccache_stable_dir_and_parallel_install_check(self):
        text = SPEC.read_text()
        header = text.split('\n%description\n', 1)[0]
        build_reqs = ' '.join(re.findall(r'(?m)^BuildRequires:\s*(.*)$', header)).split()
        self.assertIn('ccache', build_reqs)

        prep = _spec_section(text, 'prep', 'build')
        self.assertIn('%autosetup -p1 -n linux-%{commit}', prep)
        self.assertIn('mv "linux-%{commit}" linux-aurora', prep)
        self.assertIn('ln -sfn linux-aurora "linux-%{commit}"', prep)

        build = _spec_section(text, 'build', 'install')
        self.assertIn('cd "$(pwd -P)"', build)
        self.assertIn('Kernel build parallelism: %{?_smp_mflags}', build)
        self.assertIn('nproc=$(nproc)', build)
        self.assertIn('ccache_bin="$PWD/.ccache-bin"', build)
        self.assertIn('ln -sfn "$ccache_exe" "$ccache_bin/clang"', build)
        self.assertIn('ln -sfn "$ccache_exe" "$ccache_bin/clang++"', build)
        self.assertIn('"CC=$ccache_bin/clang" "HOSTCC=$ccache_bin/clang" "HOSTCXX=$ccache_bin/clang++"', build)
        self.assertIn('ccache --zero-stats', build)
        self.assertIn('ccache --show-stats', build)
        self.assertIn('\nmake -C tools/aurora-userpages\n', build)

        install = _spec_section(text, 'install', 'check')
        self.assertIn('%{?_smp_mflags} INSTALL_MOD_PATH=%{buildroot}/usr INSTALL_MOD_STRIP=1 modules_install', install)
        self.assertIn('%{?_smp_mflags} M="$PWD/apfs-%{apfs_commit}/kmod"', install)

        check = _spec_section(text, 'check', 'posttrans core')
        self.assertIn('-print0 | xargs -0', check)
        self.assertIn('-P "%{?_smp_build_ncpus}', check)
        self.assertNotIn('-exec sh -c', check)

    def test_spec_check_parallel_signature_verification_behavior(self):
        text = SPEC.read_text()
        check = _spec_section(text, 'check', 'posttrans core')
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            moddir = root / 'usr/lib/modules/7.3.0-test.aarch64'
            (moddir / 'extra').mkdir(parents=True)
            (moddir / 'kernel/drivers').mkdir(parents=True)
            (moddir / 'modules.dep').write_text('extra/apfs.ko:\n')
            sig = b'payload' + b'~Module signature appended~\n'
            for i in range(40):
                (moddir / 'kernel/drivers' / f'mod_{i}.ko').write_bytes(sig)
            (moddir / 'extra/apfs.ko').write_bytes(sig)

            script = (
                check.replace('%{buildroot}', str(root))
                .replace('%{krel}', '7.3.0-test.aarch64')
                .replace('%{?_smp_build_ncpus}%{!?_smp_build_ncpus:1}', '4')
            )
            res = subprocess.run(['sh', '-e', '-c', script], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)

            # Corrupt one module's signature and confirm failure matches exact contract.
            bad = moddir / 'kernel/drivers/mod_17.ko'
            bad.write_bytes(b'unsigned module bytes')
            res_bad = subprocess.run(['sh', '-e', '-c', script], capture_output=True, text=True)
            self.assertNotEqual(res_bad.returncode, 0)
            self.assertIn('kernel-aurora.spec: unsigned modules:', res_bad.stderr)
            self.assertIn(str(bad), res_bad.stderr)

    def test_spec_build_ccache_wrapper_snippet_behavior(self):
        text = SPEC.read_text()
        build = _spec_section(text, 'build', 'install')
        snippet = build.split('set --\n', 1)[1].split('\nmake LLVM=1', 1)[0]
        snippet = 'set --\n' + snippet + '\nfor a in "$@"; do printf "%s\\n" "$a"; done\n'
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            fakebin = root / 'bin'
            fakebin.mkdir()
            ccache_log = root / 'ccache.log'
            (fakebin / 'ccache').write_text(f'#!/bin/sh\necho "$@" >> "{ccache_log}"\n')
            (fakebin / 'ccache').chmod(0o755)
            workdir = root / 'linux-aurora'
            workdir.mkdir()
            env = {'PATH': f'{fakebin}:{os.environ["PATH"]}', 'CCACHE_DIR': str(root / 'ccache')}
            res = subprocess.run(['sh', '-e', '-c', snippet], cwd=workdir, env=env, capture_output=True, text=True, check=True)
            lines = res.stdout.splitlines()
            expected_clang = str(workdir / '.ccache-bin/clang')
            expected_clangxx = str(workdir / '.ccache-bin/clang++')
            self.assertEqual(
                lines,
                [f'CC={expected_clang}', f'HOSTCC={expected_clang}', f'HOSTCXX={expected_clangxx}'],
            )
            self.assertTrue(Path(expected_clang).is_symlink())
            self.assertTrue(Path(expected_clangxx).is_symlink())
            self.assertEqual(ccache_log.read_text().strip(), '--zero-stats')

            # Without CCACHE_DIR, no CC/HOSTCC/HOSTCXX args are emitted.
            env.pop('CCACHE_DIR')
            res_no_cache = subprocess.run(['sh', '-e', '-c', snippet], cwd=workdir, env=env, capture_output=True, text=True, check=True)
            self.assertEqual(res_no_cache.stdout, '')

    def test_build_rpm_defaults_to_nproc_and_logs_parallelism(self):
        text = BUILD_RPM.read_text()
        self.assertNotIn('AURORA_BUILD_JOBS:-6', text)
        self.assertIn('jobs="${AURORA_BUILD_JOBS:-$(nproc)}"', text)
        self.assertIn('RPM build parallelism: $jobs jobs (nproc=$(nproc))', text)
        self.assertIn('--define "_smp_build_ncpus $jobs"', text)
        self.assertIn('--define "_smp_mflags -j$jobs"', text)

    def test_rpms_workflow_wires_ccache(self):
        text = WORKFLOW.read_text()
        self.assertIn(f'actions/cache/restore@{CACHE_SHA}', text)
        self.assertIn(f'actions/cache/save@{CACHE_SHA}', text)
        key = 'rpm-ccache-v1-${{ matrix.package }}-f${{ matrix.release }}-${{ runner.arch }}-${{ github.run_id }}-${{ github.run_attempt }}'
        self.assertEqual(text.count(f'key: {key}'), 1)
        self.assertIn('key: ${{ steps.ccache.outputs.cache-primary-key }}\n', text)
        self.assertIn('rpm-ccache-v1-${{ matrix.package }}-f${{ matrix.release }}-${{ runner.arch }}-\n', text)
        self.assertIn("steps.build.outputs.ccache-outdated == 'true'", text)
        self.assertIn("github.ref == 'refs/heads/main' && github.event_name != 'pull_request'", text)
        self.assertIn('kernel-aurora) ccache_size=4G ;;', text)
        self.assertIn('mesa-aurora) ccache_size=2G ;;', text)
        self.assertIn('if [[ -n ${CCACHE_DIR:-} ]]; then\n                dnf install -y ccache\n', text)
        self.assertIn('Runner parallelism: nproc=$(nproc) AURORA_BUILD_JOBS=$(nproc)', text)
        self.assertIn('Container parallelism: nproc=$(nproc) AURORA_BUILD_JOBS=$AURORA_BUILD_JOBS', text)
        for env_flag in (
            '-e CCACHE_DIR=/src/cache/ccache',
            '-e CCACHE_MAXSIZE="$ccache_size"',
            '-e CCACHE_COMPRESSION=true',
            '-e CCACHE_COMPRESSIONLEVEL=6',
            '-e CCACHE_COMPILERCHECK=content',
            '-e CCACHE_NOHASHDIR=true',
            '-e CCACHE_BASEDIR=/src/out/build/${{ matrix.package }}/BUILD',
            '-e "CCACHE_SLOPPINESS=time_macros,file_macro,locale,pch_defines,include_file_ctime,include_file_mtime,random_seed"',
        ):
            self.assertIn(env_flag, text)

    def test_only_main_saves_a_cache(self):
        steps = re.split(r'\n +- (?=&|name:|uses:|id:)', WORKFLOW.read_text())
        self.assertFalse([step for step in steps if f'actions/cache@{CACHE_SHA}' in step])
        saves = [step for step in steps if f'actions/cache/save@{CACHE_SHA}' in step]
        self.assertEqual(len(saves), 2)
        for step in saves:
            self.assertIn("github.ref == 'refs/heads/main' && github.event_name != 'pull_request'\n", step)

    def test_a_cache_is_outdated_when_over_5_percent_of_the_compiles_were_new(self):
        text = WORKFLOW.read_text()
        snippet = 'if ccache --print-stats' + text.split('if ccache --print-stats', 1)[1].split('\n                fi\n', 1)[0] + '\nfi\n'
        snippet = snippet.replace("'\"'\"'", "'")
        for direct, preprocessed, miss, outdated in ((0, 0, 0, False), (90, 5, 5, False), (90, 4, 6, True), (0, 0, 9, True)):
            with self.subTest(direct=direct, preprocessed=preprocessed, miss=miss), tempfile.TemporaryDirectory() as tmpdir:
                root = Path(tmpdir)
                (root / 'out').mkdir()
                (root / 'ccache').write_text(
                    '#!/bin/sh\ncase $1 in\n'
                    f"--print-stats) printf 'cache_miss\\t{miss}\\ndirect_cache_hit\\t{direct}\\n"
                    f"direct_cache_miss\\t99\\npreprocessed_cache_hit\\t{preprocessed}\\n' ;;\n"
                    '*) echo "$@" >> evicted ;;\nesac\n')
                (root / 'ccache').chmod(0o755)
                subprocess.run(['bash', '-euo', 'pipefail', '-c', snippet], cwd=root, check=True,
                               env={'PATH': f'{root}:{os.environ["PATH"]}'})
                self.assertEqual((root / 'out/ccache-outdated').exists(), outdated)
                if outdated:
                    self.assertRegex((root / 'evicted').read_text(), r'^--evict-older-than \d+s$')

    def test_workflow_yaml_and_script_syntax(self):
        subprocess.run(['bash', '-n', str(BUILD_RPM)], check=True)
        if yaml is None:
            self.skipTest('PyYAML not installed')
        data = yaml.safe_load(WORKFLOW.read_text())
        for job_name in ('rpm-kernel', 'f44-candidate'):
            step_names = [s.get('name') for s in data['jobs'][job_name]['steps']]
            self.assertIn('Restore compiler cache', step_names, job_name)
            self.assertIn('Save compiler cache', step_names, job_name)


    def test_mesa_specs_drop_lto_and_use_ccache_when_asked(self):
        for spec in (ROOT / 'packages/mesa-aurora/mesa-aurora.spec',
                     ROOT / 'packages/mesa-aurora/f45/mesa-aurora.spec'):
            text = spec.read_text()
            self.assertIn('%global _lto_cflags %{nil}', text, spec)
            self.assertIn('export PATH="%{_libdir}/ccache:$PATH"', text, spec)
            self.assertIn('ccache --show-stats', text, spec)


if __name__ == '__main__':
    unittest.main()
