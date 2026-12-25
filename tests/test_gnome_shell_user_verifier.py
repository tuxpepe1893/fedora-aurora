"""Verify Fedora 45 gnome-shell 51.2 carries upstream MR !4502 userVerifier fixes."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
F45 = ROOT / 'packages/gnome-shell/f45'
SPEC = F45 / 'gnome-shell.spec'
PATCHES = (
    '0006-userVerifier-Dont-let-a-superseded-begin-keep-calling-itself.patch',
    '0007-userVerifier-Dont-run-onMechanismsChanged-twice-at-once.patch',
)


class GnomeShellUserVerifierTests(unittest.TestCase):
    def test_f45_gnome_shell_carries_mr4502_patches(self):
        spec = SPEC.read_text()
        for name in PATCHES:
            with self.subTest(patch=name):
                self.assertIn(f'Patch: {name}', spec)
                self.assertTrue((F45 / name).is_file(), name)
        p1 = (F45 / PATCHES[0]).read_text()
        p2 = (F45 / PATCHES[1]).read_text()
        self.assertIn('const previousBegin = this._beginPromise;', p1)
        self.assertIn('async _waitForCurrentBegin()', p1)
        self.assertIn('this._updatingMechanisms = true;', p2)
        self.assertIn('this._updatingMechanisms = false;', p2)


if __name__ == '__main__':
    unittest.main()
