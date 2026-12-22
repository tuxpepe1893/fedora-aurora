"""publish.yml: one Fedora release must not cancel the other's waiting publication."""
from pathlib import Path
import re
import unittest

WORKFLOWS = Path(__file__).resolve().parents[1] / '.github/workflows'


class PublishQueue(unittest.TestCase):
    def setUp(self):
        self.publish = (WORKFLOWS / 'publish.yml').read_text()

    def test_each_fedora_release_has_its_own_queue(self):
        block = re.search(r'^concurrency:\n(.*?)^env:', self.publish, re.M | re.S).group(1)
        self.assertIn("format('repository-publication-{0}', inputs.fedora-release || '45')", block)
        self.assertNotIn("'repository-publication'", block)
        self.assertIn('cancel-in-progress: false', block)

    def test_uploads_and_deployments_stay_one_at_a_time(self):
        release = re.search(r'^  release:\n(.*?)^  deploy:', self.publish, re.M | re.S).group(1)
        self.assertIn('concurrency:\n      group: repository-release-upload\n      cancel-in-progress: false', release)
        deploy = (WORKFLOWS / 'deploy-snapshot.yml').read_text()
        self.assertIn('concurrency:\n  group: repository-deployment\n  cancel-in-progress: false', deploy)

    def test_only_runs_of_this_repository_start_or_queue_a_publication(self):
        # The repository and the event of the finished run count, not only its branch.
        # The group matters too: a waiting run is cancelled when another one arrives.
        queue = re.search(r'^concurrency:\n(.*?)^env:', self.publish, re.M | re.S).group(1)
        plan = re.search(r'^  plan:\n(.*?)^    runs-on:', self.publish, re.M | re.S).group(1)
        for gate in (queue, plan):
            self.assertIn('github.event.workflow_run.head_repository.full_name == github.repository', gate)
            self.assertIn("github.event.workflow_run.event != 'pull_request'", gate)


if __name__ == '__main__':
    unittest.main()
