# SPDX-License-Identifier: MIT
"""Synthetic evidence for the J715 direct-UKI boot check. No system probes."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    'sep_boot', Path(__file__).with_name('check-sep-boot.py'))
boot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(boot)

RELEASE = '7.3.0-84.fc45.aurora.aarch64'
LOADER = b'MZ\x00synthetic EFI image'
INITRD = b'070701\x00synthetic initramfs'
CONFIG = b'# boot-chain = audit\nboot-chain = require\n'
PLUGIN = b'\x7fELF\x00synthetic plugin'
LIVE = (b'boot chain: verified\n'
        b'boot-chain = require: the Secure Enclave unlocks volumes '
        b'(chain verified from Stage 1 on)\n'
        b'require can be switched on here: yes\n')
EARLY = b'aurora-sep: the initramfs key store copy matches /var/lib\n'
IMAGE = dict(uki_verified=True, payloads_enforced=True, security_version=1)
REPORT = dict(status='passed', issues=[], chain_state='verified', advisory='0', committed=True,
              sep_chain_eligible=True, active=IMAGE, fallback=IMAGE)
SECTIONS = {'.uname': {'text': RELEASE},
            '.initrd': {'size': len(INITRD), 'sha256': hashlib.sha256(INITRD).hexdigest()}}
EFI_LINE = 'u-boot enforce efi-image verified ' + hashlib.sha256(LOADER).hexdigest() + '\n'
OTHER_LINES = ''.join(name + ' verified ' + hashlib.sha256(name.encode()).hexdigest() + '\n'
                      for name in ('stage2 enforce kernel', 'stage2 enforce dtb',
                                   'stage2 enforce payloads', 'stage1 enforce next-stage'))


def encode(value):
    return json.dumps(value).encode()


class SepBoot(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(boot, 'BOOT', root / 'boot'))
        self.loader = boot.BOOT / 'efi/EFI/BOOT/BOOTAA64.EFI'
        self.loader.parent.mkdir(parents=True)
        self.loader.write_bytes(LOADER)
        self.initrd = boot.BOOT / f'initramfs-{RELEASE}.img'
        self.initrd.write_bytes(INITRD)
        for key, data in (('CONF', CONFIG), ('PLUGIN', PLUGIN)):
            original = getattr(boot, key)
            file = self.enterContext(patch.object(boot, key, spec=Path))
            file.relative_to.side_effect = original.relative_to
            file.read_bytes.return_value = data
        self.enterContext(patch.object(boot, 'MEASUREMENTS', spec=Path))
        boot.MEASUREMENTS.read_text.return_value = EFI_LINE + OTHER_LINES
        self.enterContext(patch.object(boot, 'os', spec=['geteuid', 'uname']))
        boot.os.geteuid.return_value = 0
        boot.os.uname.return_value = SimpleNamespace(release=RELEASE)
        self.enterContext(patch.object(boot.sys, 'argv', ['check-sep-boot.py']))
        self.tmp = self.enterContext(patch.object(boot, 'tempfile'))
        self.runner = self.enterContext(patch.object(boot.subprocess, 'run'))

    def exercise(self, last='final', *, passed=False, change=None, **responses):
        # Map only the checker's private /run snapshot directory into the fixture.
        tmp = tempfile.TemporaryDirectory(dir=boot.BOOT.parent)
        self.addCleanup(tmp.cleanup)
        self.tmp.TemporaryDirectory.return_value = tmp
        uki = Path(tmp.name) / 'boot.efi'
        initrd = Path(tmp.name) / 'initrd.img'
        preflight = ('/usr/bin/aurora-secboot', 'stage2', 'preflight', '--json')
        steps = [
            ('first', preflight, encode(REPORT)),
            ('inspect', ('/usr/bin/ukify', '--json=short', 'inspect', uki), encode(SECTIONS)),
            ('modules', ('/usr/bin/lsinitrd', '-m', initrd), b'crypt\naurora-root\naurora-sep\n'),
            ('config', ('/usr/bin/lsinitrd', '-f', 'etc/aurora-sep/fde.conf', initrd), CONFIG),
            ('plugin', ('/usr/bin/lsinitrd', '-f',
                        'usr/lib64/cryptsetup/libcryptsetup-token-aurora-sep.so', initrd), PLUGIN),
            ('live', ('/usr/bin/aurora-sep-fde', 'boot-chain'), LIVE),
            ('early', ('/usr/libexec/aurora-sep-initrd-check',), EARLY),
            ('final', preflight, encode(REPORT)),
        ]
        seen = []

        def respond(args, **kwargs):
            name, expected, default = steps[len(seen)]
            self.assertEqual(args, expected)
            self.assertEqual(kwargs, dict(env={'LC_ALL': 'C', 'PATH': '/usr/bin:/usr/sbin'},
                                          cwd='/', stdin=subprocess.DEVNULL, capture_output=True,
                                          check=True, timeout=120))
            seen.append(name)
            if name == 'inspect':
                self.assertEqual(uki.read_bytes(), LOADER)
            if name in ('modules', 'config', 'plugin'):
                self.assertEqual(initrd.read_bytes(), INITRD)
            if name == 'final' and change:
                change()
            data = responses.pop(name, default)
            if isinstance(data, Exception):
                raise data
            return subprocess.CompletedProcess(args, 0, data)

        self.runner.side_effect = respond
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            result = boot.main()
        self.assertEqual(seen[-1] if seen else None, last)
        self.assertFalse(responses)
        self.assertEqual(result, 0 if passed else 1, stderr.getvalue())
        self.assertNotIn('PRIVATE', stdout.getvalue() + stderr.getvalue())
        if passed:
            self.assertEqual(stderr.getvalue(), '')
            self.assertIn('Passed.', stdout.getvalue())
            self.assertIn('does not establish how the disk unlocked', stdout.getvalue())
            self.tmp.TemporaryDirectory.assert_called_once_with(dir='/run', prefix='j715-check-')
            self.assertFalse(uki.parent.exists())
        else:
            self.assertEqual(stdout.getvalue(), '')
            self.assertIn('Blocked.', stderr.getvalue())

    def test_measured_kernel_and_strict_chain(self):
        self.exercise(passed=True)

    def test_refuse_before_invoking_any_tool(self):
        boot.os.geteuid.return_value = 1000
        self.exercise(None)
        boot.os.geteuid.return_value = 0
        boot.sys.argv.append('PRIVATE')
        self.exercise(None)
        boot.sys.argv.pop()
        boot.os.uname.return_value = SimpleNamespace(release='../PRIVATE')
        self.exercise(None)
        self.runner.assert_not_called()

    def test_missing_host_evidence(self):
        for reader in (boot.MEASUREMENTS.read_text, boot.CONF.read_bytes, boot.PLUGIN.read_bytes):
            with self.subTest(reader=reader):
                reader.side_effect = FileNotFoundError('PRIVATE')
                self.exercise('first')
                reader.side_effect = None

    def test_invalid_preflight(self):
        for changes in (dict(status='blocked'), dict(issues=['PRIVATE']), dict(committed=1),
                        dict(advisory=0), dict(chain_state='partial'),
                        dict(sep_chain_eligible=False),
                        dict(active=None), dict(fallback=dict(IMAGE, payloads_enforced=False)),
                        dict(active=dict(IMAGE, uki_verified=False))):
            with self.subTest(changes=changes):
                self.exercise('first', first=encode(dict(REPORT, **changes)))
        for invalid in (b'{PRIVATE', b'[]', b'{}', b'{"committed":false,' + encode(REPORT)[1:]):
            with self.subTest(invalid=invalid):
                self.exercise('first', first=invalid)

    def test_measurement_missing_duplicate_malformed_or_different(self):
        for line in ('', EFI_LINE * 2, EFI_LINE.replace('enforce', 'audit'),
                     EFI_LINE.replace('verified', 'failed'), EFI_LINE.replace('u-boot', 'stage2'),
                     'u-boot enforce efi-image verified ' + '0' * 64 + '\n',
                     EFI_LINE[:-3] + '\n', EFI_LINE[:-1] + ' extra\n'):
            with self.subTest(line=line):
                boot.MEASUREMENTS.read_text.return_value = line + OTHER_LINES
                self.exercise('first')

    def test_ambiguous_policy(self):
        for data in (b'', b'boot-chain = audit\n', CONFIG * 2, CONFIG + b'boot-chain=audit\n',
                     CONFIG + b'\x00', b'#' * 511 + b'\n' + CONFIG):
            with self.subTest(data=data):
                boot.CONF.read_bytes.return_value = data
                self.exercise('first')

    def test_missing_empty_or_indirect_boot_file(self):
        for path, last in ((self.loader, 'first'), (self.initrd, 'inspect')):
            with self.subTest(path=path.name):
                real = path.rename(path.with_suffix('.save'))
                self.exercise(last)
                path.write_bytes(b'')
                self.exercise(last)
                path.unlink()
                path.symlink_to(real)
                self.exercise(last)
                path.unlink()
                real.rename(path)

    def test_uki_profile_kernel_and_initrd(self):
        for data in (b'{PRIVATE', b'[]', b'{}', encode(dict(SECTIONS, _profiles=[])),
                     encode(dict(SECTIONS, _profiles=[{}, {}])),
                     b'{".uname":null,' + encode(SECTIONS)[1:],
                     encode(SECTIONS).replace(b'"size":', b'"size":0,"size":'),
                     encode({**SECTIONS, '.uname': {'text': RELEASE.replace('-84.', '-79.')}}),
                     encode({**SECTIONS, '.initrd': dict(SECTIONS['.initrd'], size=0)}),
                     encode({**SECTIONS, '.initrd': dict(SECTIONS['.initrd'], sha256='0' * 64)})):
            with self.subTest(data=data):
                self.exercise('inspect', inspect=data)

    def test_embedded_evidence(self):
        for missing in (b'crypt', b'aurora-root', b'aurora-sep'):
            names = b'crypt aurora-root aurora-sep\n'.replace(missing, missing + b'-extra')
            self.exercise('modules', modules=names)
        self.exercise('config', config=b'boot-chain = audit\n')
        self.exercise('plugin', plugin=PLUGIN + b'PRIVATE')
        self.exercise('plugin', plugin=subprocess.TimeoutExpired(['PRIVATE'], 120))
        for data in (b'', b'PRIVATE', EARLY + EARLY):
            self.exercise('early', early=data)

    def test_contradictory_live_policy(self):
        for data in (b'', LIVE.replace(b'verified', b'partial'),
                     LIVE.replace(b'require:', b'audit:'), LIVE.replace(b'yes', b'no'),
                     LIVE + b'boot-chain = audit: ignored\n',
                     LIVE + b'require can be switched on here: no\n'):
            with self.subTest(data=data):
                self.exercise('live', live=data)

    def test_files_change_during_final_preflight(self):
        for file, data in ((boot.CONF, CONFIG), (boot.PLUGIN, PLUGIN)):
            with self.subTest(file=file):
                self.exercise(change=lambda f=file: setattr(
                    f.read_bytes, 'return_value', b'PRIVATE'))
                file.read_bytes.return_value = data
        self.exercise(change=lambda: self.loader.write_bytes(b'changed'))

    def test_final_preflight_can_revoke_earlier_success(self):
        self.exercise(final=encode(dict(REPORT, committed=False)))
        self.exercise(final=b'{PRIVATE')
        self.exercise(final=subprocess.CalledProcessError(1, ['PRIVATE'], stderr=b'PRIVATE'))
