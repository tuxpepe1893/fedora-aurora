"""Unit tests for aurora-gdm-monitors-sync."""

import importlib.machinery
import importlib.util
import os
from pathlib import Path
import pwd
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / 'packages' / 'aurora-platform'
SCRIPT = PKG / 'aurora-gdm-monitors-sync'

VALID_XML = b'<monitors version="2"><configuration><logicalmonitor><scale>2</scale></logicalmonitor></configuration></monitors>\n'
VALID_XML_2 = b'<monitors version="2"><configuration><logicalmonitor><scale>1.5</scale></logicalmonitor></configuration></monitors>\n'


def load_module():
    loader = importlib.machinery.SourceFileLoader('aurora_gdm_monitors_sync', str(SCRIPT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class GdmMonitorsSyncTests(unittest.TestCase):
    def setUp(self):
        self.mod = load_module()

    def test_packaging_and_dropins(self):
        gdm_drop = (PKG / '60-aurora-gdm-monitors-sync-gdm.conf').read_text()
        self.assertIn('ExecStartPre=-/usr/libexec/aurora-gdm-monitors-sync', gdm_drop)
        user_drop = (PKG / '60-aurora-gdm-monitors-sync-user.conf').read_text()
        self.assertIn('ExecStartPre=+-/usr/libexec/aurora-gdm-monitors-sync --uid %i', user_drop)
        self.assertIn('ExecStopPost=+-/usr/libexec/aurora-gdm-monitors-sync --from-uid %i', user_drop)
        spec = (PKG / 'aurora-platform.spec').read_text()
        self.assertIn('aurora-gdm-monitors-sync', spec)
        self.assertIn('gdm.service.d/60-aurora-gdm-monitors-sync.conf', spec)
        self.assertIn('user@.service.d/60-aurora-gdm-monitors-sync.conf', spec)

    def test_validates_xml_and_rejects_unsafe_inputs(self):
        uid = os.getuid()
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            # Valid
            good = t / 'good.xml'
            good.write_bytes(VALID_XML)
            res = self.mod.read_valid_monitors_xml(good, uid)
            self.assertIsNotNone(res)
            self.assertEqual(res[1], VALID_XML)

            # Wrong owner rejected
            self.assertIsNone(self.mod.read_valid_monitors_xml(good, uid + 1))

            # Symlink rejected
            sym = t / 'sym.xml'
            sym.symlink_to(good)
            self.assertIsNone(self.mod.read_valid_monitors_xml(sym, uid))

            # DOCTYPE / XXE rejected
            xxe = t / 'xxe.xml'
            xxe.write_bytes(b'<!DOCTYPE foo><monitors><configuration/></monitors>')
            self.assertIsNone(self.mod.read_valid_monitors_xml(xxe, uid))

            # Wrong root tag rejected
            badroot = t / 'badroot.xml'
            badroot.write_bytes(b'<other><configuration/></other>')
            self.assertIsNone(self.mod.read_valid_monitors_xml(badroot, uid))

            # Oversized rejected
            big = t / 'big.xml'
            big.write_bytes(b' ' * (self.mod.MAX_BYTES + 10))
            self.assertIsNone(self.mod.read_valid_monitors_xml(big, uid))

    def test_monitors_sync_uses_only_the_systems_python(self):
        self.assertEqual(SCRIPT.read_text().splitlines()[0], '#!/usr/bin/python3 -I')

    def test_named_pipes_do_not_block(self):
        # GDM waits for this script, so a pipe left by a user must not hang it.
        script = f'''
import importlib.machinery, importlib.util, os, stat, sys
from pathlib import Path
loader = importlib.machinery.SourceFileLoader('sync', {str(SCRIPT)!r})
mod = importlib.util.module_from_spec(importlib.util.spec_from_loader('sync', loader))
loader.exec_module(mod)
pipe = Path(sys.argv[1]) / 'monitors.xml'
os.mkfifo(pipe)
assert mod.read_valid_monitors_xml(pipe, os.getuid()) is None
assert mod.sync_to_dir(pipe.parent, b'data')
assert stat.S_ISREG(os.lstat(pipe).st_mode) and pipe.read_bytes() == b'data'
'''
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, '-B', '-c', script, tmp], check=True, timeout=20)

    def test_picks_latest_human_account_and_syncs_idempotently(self):
        uid = os.getuid()
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            u1 = t / 'u1'
            u2 = t / 'u2'
            (u1 / '.config').mkdir(parents=True)
            (u2 / '.config').mkdir(parents=True)
            m1 = u1 / '.config' / 'monitors.xml'
            m2 = u2 / '.config' / 'monitors.xml'
            m1.write_bytes(VALID_XML)
            m2.write_bytes(VALID_XML_2)
            os.utime(m1, (1000, 1000))
            os.utime(m2, (2000, 2000))

            # Fake human accounts matching current uid (or skip uid range check via monkeypatch)
            orig_is_human = self.mod.is_human_account
            self.mod.is_human_account = lambda pw: not pw.pw_shell.endswith('nologin')
            try:
                accounts = [
                    pwd.struct_passwd(('u1', 'x', uid, 100, '', str(u1), '/bin/bash')),
                    pwd.struct_passwd(('u2', 'x', uid, 100, '', str(u2), '/bin/bash')),
                    pwd.struct_passwd(('sys', 'x', uid, 100, '', str(u2), '/usr/sbin/nologin')),
                ]
                latest = self.mod.find_latest_user_monitors(accounts)
                self.assertEqual(latest, VALID_XML_2)
            finally:
                self.mod.is_human_account = orig_is_human

            # Sync to seat0/config + legacy .config; verify idempotent second call
            gdm_root = t / 'gdm'
            seat0 = gdm_root / 'seat0' / 'config'
            legacy = gdm_root / '.config'
            seat0.mkdir(parents=True)
            legacy.mkdir(parents=True)
            dirs = self.mod.gdm_config_dirs(gdm_root)
            self.assertEqual(dirs, [seat0, legacy])

            self.assertTrue(self.mod.sync_to_dir(seat0, latest))
            self.assertEqual((seat0 / 'monitors.xml').read_bytes(), VALID_XML_2)
            self.assertFalse(self.mod.sync_to_dir(seat0, latest))  # identical -> no rewrite


if __name__ == '__main__':
    unittest.main()
