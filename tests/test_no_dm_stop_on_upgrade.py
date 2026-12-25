"""Refuse RPM specs that stop or restart a display manager or session service on upgrade.

Stopping a display manager during package upgrade terminates the active desktop
session and causes user@.service to kill the package manager mid-transaction
(aurora-silicon/linux#8092).
"""

from __future__ import annotations

from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]

PROTECTED_UNITS = (
    "plasmalogin.service",
    "sddm.service",
    "gdm.service",
    "gdm3.service",
    "lightdm.service",
    "display-manager.service",
    "greetd.service",
    "ly.service",
    "systemd-logind.service",
    "dbus.service",
    "dbus-broker.service",
    "user@.service",
)

PROTECTED_BASE = {u.removesuffix(".service") for u in PROTECTED_UNITS}

DIRECT_STOP_RE = re.compile(
    r"(?:systemctl|service)\b[^#\n;|&]*?\b(stop|restart|try-restart|reload-or-restart)\b([^#\n;|&]*)"
)
MACRO_RESTART_RE = re.compile(r"%systemd_postun_with_restart\b([^#\n]*)")
UNIT_TOKEN = re.compile(r"['\"]?([A-Za-z0-9@._-]+)['\"]?")


def scan_spec_text(text: str) -> list[str]:
    violations: list[str] = []
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        for regex, label in ((DIRECT_STOP_RE, "direct"), (MACRO_RESTART_RE, "macro")):
            for match in regex.finditer(line):
                rest = match.group(2) if label == "direct" else match.group(1)
                for tok in UNIT_TOKEN.findall(rest):
                    if tok.startswith("-"):
                        continue
                    if tok in PROTECTED_UNITS or tok in PROTECTED_BASE:
                        violations.append(f"line {lineno}: stops/restarts protected unit {tok!r}: {line}")
    return violations


class NoDisplayManagerStopTests(unittest.TestCase):
    def test_rejects_macro_and_direct_dm_restart(self):
        bad = "%postun\n%systemd_postun_with_restart plasmalogin.service\nsystemctl stop gdm.service\n"
        hits = scan_spec_text(bad)
        self.assertEqual(len(hits), 2, hits)

    def test_allows_ordinary_service_restart(self):
        good = "%postun\n%systemd_postun_with_restart speakerguardd.service\n"
        self.assertEqual(scan_spec_text(good), [])

    def test_no_package_spec_stops_login_manager(self):
        all_hits: list[str] = []
        for spec in sorted((ROOT / "packages").rglob("*.spec")):
            for hit in scan_spec_text(spec.read_text(errors="replace")):
                all_hits.append(f"{spec.relative_to(ROOT)}:{hit}")
        self.assertEqual(all_hits, [], "\n".join(all_hits))


if __name__ == "__main__":
    unittest.main()
