"""Both Settings builds must package and run the same tested backend."""

from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import fedoralib  # noqa: E402


class TrackpadPackageTests(unittest.TestCase):
    def test_shared_source_and_replay_files(self):
        name = 'gnome-control-center'
        pins = []
        for release in (44, 45):
            with self.subTest(release=release):
                files = fedoralib.recipe_files(ROOT, name, release)
                spec = files[name + '.spec'].read_text()
                pin = fedoralib.sources(ROOT, release)[name]['extra_sources']['aurora-platform']
                pins.append(pin)
                self.assertIn('%global trackpad_commit ' + pin['commit'], spec)
                self.assertIn('aurora-platform-%{trackpad_commit}.tar.gz', spec)
                self.assertIn('%autosetup -a 2', spec)
                self.assertIn('%make_install -C aurora-platform-%{trackpad_commit}/trackpad', spec)
                self.assertIn('python3 -m unittest discover -s tests -p test_trackpad.py', spec)
                manifest = spec.split('%files -f', 1)[1].split('%files filesystem', 1)[0]
                for path in ('%{_libexecdir}/aurora-trackpad-click',
                             '%{_datadir}/polkit-1/actions/org.aurorasilicon.trackpad.policy',
                             '%{_udevrulesdir}/65-aurora-trackpad-level.rules',
                             '%dir %{_localstatedir}/lib/aurora-trackpad',
                             '%{_unitdir}/aurora-trackpad-restore.service',
                             '%{_unitdir}/multi-user.target.wants/aurora-trackpad-restore.service'):
                    self.assertIn(path, manifest.splitlines())
        self.assertEqual(pins[0], pins[1])

    def test_both_native_rows_reprobe_on_device_change(self):
        for release in (44, 45):
            files = fedoralib.recipe_files(ROOT, 'gnome-control-center', release)
            patch = files['0003-mouse-Offer-host-trackpad-click-levels.patch'].read_text()
            for row, force in [('click_level_row', 'FALSE'), ('force_key_row', 'TRUE')]:
                self.assertIn(f'Adw.ComboRow {row}', patch)
                self.assertIn(f'click_setup (self->{row}, {force});', patch)
                self.assertIn(f'click_refresh (self->{row});', patch)
