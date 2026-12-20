"""Exercise Testing recovery and the Fedora 45 follower without dispatching builds."""
import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest


ROOT = Path(__file__).resolve().parents[1]
PUBLISH = (ROOT / '.github/workflows/publish.yml').read_text()
REQUEST = PUBLISH.split('\n  request-builds:\n', 1)[1].split('\n  sign:\n', 1)[0]
FOLLOW = (ROOT / '.github/workflows/publish-fedora45.yml').read_text()


class PublishRebuildTests(unittest.TestCase):
    def dispatch(self, job, api_result, **inputs):
        """Run the final step with the given gh api --jq output and capture the dispatch."""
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
            if job == FOLLOW:
                self.assertEqual((root / 'endpoint').read_text().strip(),
                                 'repos/test/repo/actions/runs/123/attempts/2/jobs?per_page=100')
            dispatch = root / 'dispatch'
            return dispatch.read_text().splitlines() if dispatch.exists() else []

    def test_request_only_the_missing_packages_for_the_planned_release(self):
        for release in ('44', '45'):
            with self.subTest(release=release):
                args = self.dispatch(REQUEST, '0', FEDORA_RELEASE=release, REBUILD='aurora-camera-denoise mesa-aurora')
                self.assertEqual(args, [
                    'workflow', 'run', 'rpms.yml', '--repo', 'test/repo', '--ref', 'main',
                    '-f', 'packages=aurora-camera-denoise mesa-aurora', '-f', f'releases={release}'])

    def test_active_main_build_prevents_duplicate_dispatch(self):
        self.assertEqual(self.dispatch(REQUEST, '1', FEDORA_RELEASE='45', REBUILD='aura'), [])

    def test_failed_push_can_plan_recovery_but_cannot_publish(self):
        plan, collect = PUBLISH.split('\n  collect:\n', 1)
        self.assertIn("github.event.workflow_run.event == 'push' && "
                      "github.event.workflow_run.conclusion == 'failure'", plan)
        self.assertIn("github.event_name != 'workflow_run' || "
                      "github.event.workflow_run.conclusion == 'success'", collect.split('runs-on:', 1)[0])
        self.assertIn("needs.plan.outputs.dry-run != 'true'", REQUEST)

    def test_follower_requires_a_successful_plan_and_work_in_the_triggering_attempt(self):
        self.assertIn("github.event.workflow_run.event != 'workflow_dispatch'", FOLLOW)
        for status in ('skipped\t0', 'failure\t0', 'cancelled\t0', '\t0', 'success\t0', 'skipped\t1'):
            with self.subTest(status=status):
                self.assertEqual(self.dispatch(FOLLOW, status, RUN_ID='123', ATTEMPT='2'), [])
        for status in ('success\t1', 'success\t2'):
            with self.subTest(status=status):
                self.assertEqual(self.dispatch(FOLLOW, status, RUN_ID='123', ATTEMPT='2'), [
                    'workflow', 'run', 'publish.yml', '--repo', 'test/repo', '--ref', 'main',
                    '-f', 'fedora-release=45'])


if __name__ == '__main__':
    unittest.main()
