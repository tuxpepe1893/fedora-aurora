"""Exercise Testing recovery without dispatching builds."""
import json
import os
import subprocess
import tempfile
import textwrap
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RPMS = (ROOT / '.github/workflows/rpms.yml').read_text()
PUBLISH = (ROOT / '.github/workflows/publish.yml').read_text()
REQUEST = PUBLISH.split('\n  request-builds:\n', 1)[1].split('\n  sign:\n', 1)[0]


class PublishRebuildTests(unittest.TestCase):
    def dispatch(self, job, api_result, **inputs):
        """Run the final step with the given gh api output and capture the dispatch."""
        step = textwrap.dedent(job.rsplit('        run: |\n', 1)[1])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            gh = root / 'gh'
            gh.write_text("""#!/bin/sh
if [ "$1" = api ]; then
    echo "$2" > endpoint
    echo "$API_RESULT"
else
    printf '%s\\n' "$@" >> dispatch
fi
""")
            gh.chmod(0o755)
            env = dict(os.environ, PATH=f'{root}:{os.environ["PATH"]}', GH_RETRY_GH=str(gh),
                       GITHUB_WORKSPACE=str(ROOT), GITHUB_REPOSITORY='test/repo',
                       GITHUB_STEP_SUMMARY=str(root / 'summary'), API_RESULT=api_result, **inputs)
            subprocess.run(['bash', '-c', step], cwd=root, env=env, check=True, capture_output=True)
            self.assertEqual((root / 'endpoint').read_text().strip(),
                             'repos/test/repo/actions/workflows/rpms.yml/runs?branch=main&event=workflow_dispatch&per_page=100')
            dispatch = root / 'dispatch'
            return dispatch.read_text().splitlines() if dispatch.exists() else []

    def test_request_only_the_missing_packages_for_the_planned_release(self):
        for release in ('44', '45'):
            with self.subTest(release=release):
                args = self.dispatch(REQUEST, '{"workflow_runs":[]}', FEDORA_RELEASE=release,
                                     REBUILD='aurora-camera-denoise mesa-aurora')
                self.assertEqual(args, [
                    'workflow', 'run', 'rpms.yml', '--repo', 'test/repo', '--ref', 'main',
                    '-f', 'packages=aurora-camera-denoise mesa-aurora', '-f', f'releases={release}', '-f', 'recovery=true'])

    def test_provenance_records_only_the_current_backlog(self):
        step = PUBLISH.split('      - name: Record provenance', 1)[1]
        program = textwrap.dedent(step.split("python3 - <<'PY'\n", 1)[1].split('\n          PY', 1)[0])
        for pending in ('', 'aura mesa-aurora'):
            with self.subTest(pending=pending), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                (root / 'site').mkdir()
                env = dict(os.environ, GITHUB_SHA='a' * 40, BASE_RELEASE='testing-1', DEFERRED=pending)
                subprocess.run(['python3', '-c', program], cwd=root, env=env, check=True)
                data = json.loads((root / 'site/builds.json').read_text())
                self.assertEqual(data.get('deferred', []), pending.split())
                self.assertEqual('deferred' in data, bool(pending))

    def test_recovery_includes_both_deferred_and_missing_sources(self):
        self.assertIn("needs.plan.outputs.rebuild != ''", REQUEST)
        args = self.dispatch(REQUEST, '{"workflow_runs":[]}', FEDORA_RELEASE='45',
                             REBUILD='mesa-aurora aura', MISSING='aura kernel-aurora')
        self.assertIn('packages=aura kernel-aurora mesa-aurora', args)

    def recover(self, *runs):
        return self.dispatch(REQUEST, json.dumps({'workflow_runs': runs}), FEDORA_RELEASE='45', REBUILD='aura')

    def test_only_an_active_recovery_for_this_release_blocks_dispatch(self):
        for status in ('queued', 'pending', 'in_progress', 'waiting'):
            with self.subTest(status=status):
                self.assertEqual(self.recover({'status': status, 'display_title': 'Testing recovery F45'}), [])

    def test_other_builds_do_not_block_recovery(self):
        args = self.recover({'status': 'queued', 'display_title': 'Fedora RPM builds'},
                            {'status': 'in_progress', 'display_title': 'Testing recovery F44'},
                            {'status': 'completed', 'display_title': 'Testing recovery F45'})
        self.assertIn('packages=aura', args)
        self.assertIn('releases=45', args)

    def test_bad_run_listing_never_dispatches(self):
        for response in ('', '{}', 'invalid'):
            with self.subTest(response=response), self.assertRaises(subprocess.CalledProcessError):
                self.dispatch(REQUEST, response, FEDORA_RELEASE='44', REBUILD='aura')

    def test_recovery_cannot_replace_a_pending_push_or_the_other_release(self):
        self.assertIn("inputs.recovery && format('Testing recovery F{0}', inputs.releases)", RPMS)
        self.assertIn("inputs.recovery && format('rpm-recovery-{0}-{1}', github.ref, inputs.releases)", RPMS)
        self.assertIn("|| format('rpm-{0}', github.ref)", RPMS)
        self.assertIn("cancel-in-progress: ${{ github.event_name == 'pull_request' }}", RPMS)

    def test_failed_push_can_plan_recovery_but_cannot_publish(self):
        plan, collect = PUBLISH.split('\n  collect:\n', 1)
        self.assertIn("github.event.workflow_run.event == 'push' && "
                      "github.event.workflow_run.conclusion == 'failure'", plan)
        self.assertIn("github.event_name != 'workflow_run' || "
                      "github.event.workflow_run.conclusion == 'success'", collect.split('runs-on:', 1)[0])
        self.assertIn("needs.plan.outputs.dry-run != 'true'", REQUEST)

    def test_automatic_runs_publish_fedora_45(self):
        self.assertIn("FEDORA_RELEASE: ${{ inputs.fedora-release || '45' }}", PUBLISH)
        self.assertIn("options: ['45', '44']\n        default: '45'", PUBLISH)
        self.assertNotIn("|| '44'", PUBLISH)
        # Fedora 44 is frozen: only by hand, with the run and base of the one fix.
        self.assertIn("[[ -n $BUILD_RUN && ( $FEDORA_RELEASE != 44 || -n $BASE_RELEASE ) ]]", PUBLISH)
        self.assertIn('elif [[ $FEDORA_RELEASE == 44 ]]; then', PUBLISH)
        # It keeps every other package of the base and never starts builds of them.
        self.assertIn('[[ $FEDORA_RELEASE != 44 && $KEEP_BASE != true ]] || options+=(--keep-base)', PUBLISH)
        self.assertIn("needs.plan.outputs.dry-run != 'true' && inputs.fedora-release != '44' && !inputs.keep-base &&", PUBLISH)
        # Nothing may still wait for a Fedora 44 run to start the Fedora 45 one.
        self.assertFalse((ROOT / '.github/workflows/publish-fedora45.yml').exists())

    def test_one_ordered_fix_names_its_build_and_base(self):
        # A fix goes out alone while main holds other packages back.
        self.assertIn('      keep-base:\n', PUBLISH)
        guard = re.search(r"if \[\[ \$KEEP_BASE == true && .*?\n          fi\n", PUBLISH, re.S).group(0)
        for build, base, passes in (('1', 'testing-f45-20261224.12', True), ('', 'testing-f45-20261224.12', False),
                                    ('1', '', False), ('', '', False)):
            result = subprocess.run(['bash', '-c', guard], capture_output=True,
                                    env={'KEEP_BASE': 'true', 'BUILD_RUN': build, 'BASE_RELEASE': base})
            self.assertEqual(result.returncode == 0, passes, (build, base))
        self.assertEqual(PUBLISH.count('KEEP_BASE: ${{ inputs.keep-base || false }}'), 2)


if __name__ == '__main__':
    unittest.main()
