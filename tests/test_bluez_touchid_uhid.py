import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
BLUEZ_DIR = ROOT / "packages/bluez"
PATCH_NAME = "0001-input-request-report-protocol-for-Apple-Touch-ID-keyboards.patch"


class BluezTouchIdUhidTests(unittest.TestCase):
    def test_source_pin_matches_bluez_588_release_tarball(self):
        pin = json.loads((ROOT / "sources.json").read_text())["bluez"]
        self.assertEqual(pin["version"], "5.88")
        self.assertEqual(pin["archive_file"], "bluez-5.88.tar.xz")
        self.assertEqual(pin["archive_root"], "bluez-5.88")
        self.assertEqual(
            pin["source_url"],
            "https://www.kernel.org/pub/linux/bluetooth/bluez-5.88.tar.xz",
        )
        self.assertRegex(pin["commit"], r"^[0-9a-f]{40}$")
        self.assertRegex(pin["sha256"], r"^[0-9a-f]{64}$")

    def test_spec_carries_patch_and_check_without_changing_userspace_hid_default(self):
        spec = (BLUEZ_DIR / "bluez.spec").read_text()
        self.assertRegex(spec, r"(?m)^Name:\s+bluez$")
        self.assertRegex(spec, r"(?m)^Version:\s+5\.88$")
        self.assertRegex(spec, r"(?m)^Release:\s+1%\{\?dist\}\.aurora5$")
        self.assertRegex(spec, rf"(?m)^Patch0:\s+{re.escape(PATCH_NAME)}$")
        self.assertRegex(spec, r"(?m)^Source1:\s+test-bluez-set-protocol\.c$")
        early = "0002-input-preserve-early-keyboard-reports.patch"
        self.assertRegex(spec, rf"(?m)^Patch1:\s+{re.escape(early)}$")
        self.assertTrue((BLUEZ_DIR / early).is_file())
        detach = "0003-input-detach-Touch-ID-keyboards-on-disconnect.patch"
        self.assertRegex(spec, rf"(?m)^Patch2:\s+{re.escape(detach)}$")
        self.assertTrue((BLUEZ_DIR / detach).is_file())
        self.assertIn("%autosetup -p1", spec)
        self.assertIn("%check", spec)
        self.assertIn("./test-bluez-set-protocol", spec)
        # Keep BlueZ's stock UserspaceHID default instead of editing input.conf.
        spec_body = spec.split("%changelog", 1)[0]
        self.assertNotIn("UserspaceHID", spec_body)
        self.assertFalse((BLUEZ_DIR / "input.conf").exists())
        self.assertTrue((BLUEZ_DIR / PATCH_NAME).is_file())
        self.assertTrue((BLUEZ_DIR / "test-bluez-set-protocol.c").is_file())

    def test_released_audio_streams_complete_both_service_roles(self):
        name = "0004-audio-complete-released-stream.patch"
        spec = (BLUEZ_DIR / "bluez.spec").read_text()
        self.assertRegex(spec, rf"(?m)^Patch3:\s+{re.escape(name)}$")
        patch = (BLUEZ_DIR / name).read_text()
        for role in ("source", "sink"):
            with self.subTest(role=role):
                self.assertIn(f"+++ b/profiles/audio/{role}.c", patch)
                self.assertIn(f"btd_service_connecting_complete({role}->service, -EAGAIN);", patch)

    def test_config_directory_mode_matches_bluetooth_service(self):
        spec = (BLUEZ_DIR / "bluez.spec").read_text()
        files = spec.split("%files\n", 1)[1].split("%changelog", 1)[0]
        self.assertRegex(
            files,
            r"(?m)^%attr\(0755,\s*root,\s*root\)\s+%dir\s+%\{_sysconfdir\}/bluetooth$",
        )
        self.assertNotRegex(
            files,
            r"(?m)^%attr\(0555,\s*root,\s*root\)\s+%dir\s+%\{_sysconfdir\}/bluetooth$",
        )
        check = spec.split("%check\n", 1)[1].split("%ldconfig_scriptlets", 1)[0]
        self.assertIn("ConfigurationDirectoryMode=0755", check)

    def test_patch_covers_all_apple_touch_id_keyboards_on_uhid_path(self):
        patch = (BLUEZ_DIR / PATCH_NAME).read_text()
        touched = re.findall(r"(?m)^\+\+\+ b/(\S+)$", patch)
        self.assertEqual(touched, ["profiles/input/device.c"])
        for token in (
            "0x004c",
            "0x05ac",
            "0x029a",
            "0x029f",
            "0x0321",
            "0x0322",
            "HIDP_TRANS_SET_PROTOCOL | HIDP_PROTO_REPORT",
            "uhid_start_connadd",
            "uhid_finish_connadd",
            "hidp_cancel_pending_set_protocol",
        ):
            with self.subTest(token=token):
                self.assertIn(token, patch)


if __name__ == "__main__":
    unittest.main()
