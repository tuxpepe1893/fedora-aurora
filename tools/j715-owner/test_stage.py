"""Checks on a scratch Fedora 45 rpm root after %prep. Never invoke signing."""
import os
from pathlib import Path
import runpy
import subprocess
import types
import unittest
import stage


class Owner(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root=Path(os.environ['J715_OWNER_ROOT'])
        cls.specs=cls.root/'SPECS'
        cls.build=cls.root/'BUILD'
        cls.owner,=cls.build.glob('aura-*-build/aura-owner')
        cls.platform,=cls.build.glob('aurora-firstboot-*-build/aurora-platform-'+stage.PLATFORM)
        cls.uboot,=cls.build.glob('uboot-aurora-*-build/u-boot-'+stage.UBOOT)
        cls.platform_code=runpy.run_path(str(cls.platform/'secboot/aurora-secboot'))
        cls.tools=types.SimpleNamespace(**runpy.run_path(str(cls.owner/'tools/secboot_sign.py')))

    def test_lockstep(self):
        packages={}
        for spec in self.specs.glob('*.spec'):
            fmt='%{NAME} %{VERSION}-%{RELEASE} [ %{REQUIRENAME}%{REQUIREFLAGS:depflags}%{REQUIREVERSION}]\\n'
            output=subprocess.check_output(['rpmspec','--define','dist .fc45','-q','--qf',fmt,spec],text=True)
            for line in output.splitlines():
                name,evr,*deps=line.split()
                packages[name]=(evr,deps)
        for name,evr in stage.VERSIONS.items():
            self.assertEqual(packages[name][0],evr.replace('%{?dist}', '.fc45'))
            if name=='aura-owner-stage2':
                self.assertIn('aura='+packages['aura'][0],packages[name][1])
            else:
                for dep in stage.VERSIONS.keys()-{name}:
                    self.assertIn(dep+'='+packages[dep][0],packages[name][1])

    def test_pinned_helpers(self):
        self.assertTrue((self.uboot/'tools/aurora_uefi_seed.py').is_file())
        self.assertTrue((self.uboot/'test/py/tests/test_apple_efi_var_file.py').is_file())
        self.assertIn('install -Dm755 secboot/aurora-secboot', (self.platform/'Makefile').read_text())
        aura=(self.specs/'aura.spec').read_text()
        self.assertIn('../aura-owner/tools/secboot_sign.py',aura)
        self.assertIn('SECBOOT=enforce',aura)
        self.assertIn('GL2_PTMON=1 GL2_PTMON_DEFAULT=full',aura)
        self.assertIn('aura-owner-'+stage.AURA+'.tar.gz',aura)
        self.assertNotIn('owner_tarball',aura)
        self.assertIn('add_parser("fill-stage2-key")',(self.owner/'tools/secboot_sign.py').read_text())
        p=subprocess.run(['rpmspec','--without','gl2_ptmon','-P',self.specs/'aura.spec'],capture_output=True)
        self.assertNotEqual(p.returncode,0)
        self.assertIn(b'GL2 required',p.stderr)

    def test_strict_hook_verify_and_seed(self):
        updater=(self.root/'SOURCES/bootchain.py').read_text()
        self.assertIn("options = ['--require-payloads'] if self.require_payloads else []",updater)
        self.assertIn("verify_args.append('--require-payloads')",updater)
        self.assertIn("run('seed export', 'seed', '-o', seed)",updater)
        for cmd in ['stage2 hook in out --require-payloads', 'stage2 verify --path out --require-payloads']:
            args=self.platform_code['parser']().parse_args(cmd.split())
            self.assertTrue(args.require_payloads)
        for cmd in ['seed -o fixture','--root /fixture uki build 7.4.0-96.j715trial1.fc45.aurora.sprr.aarch64 --output /fixture/out']:
            self.platform_code['parser']().parse_args(cmd.split())

    def test_reject_incomplete_tool(self):
        check=self.platform_code['require_payload_tools']
        check(self.tools)
        with self.assertRaises(self.platform_code['Refusal']):
            check(types.SimpleNamespace(make_record=self.tools.make_record))

    def test_stage1_unchanged(self):
        directory=self.owner.parent/'stage1-release'
        for name,pin in [('aura.bin','c127a22605d6e6d1173fbab5f17e7006d8ec7c826216a6377c8ec5753204b5fe'),
                         ('aura.macho','ee6b7a511ab14384f2b03c2991da1f6f3c57c4d46b5c857f2237e2e49d679cf3'),
                         ('aura-boot.macho','ba4e99ca191dae351fb81d3ac30743b3e04edc9e4bc032575d2ed1de9a03b7d2')]:
            self.assertEqual(stage.digest(directory/name),pin)


if __name__=='__main__':
    unittest.main()
