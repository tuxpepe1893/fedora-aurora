"""CTXR slot routing, image preparation and the packaged updater contracts.

The updater helper runs against a temporary root with valid DTBs and declared
kernel generations. RPM transaction checks exercise its shell entry point.
"""
import contextlib
import fcntl
import io
import gzip
import importlib.util
import os
from pathlib import Path
from unittest.mock import patch
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'packages/update-aura/update-aura'
HELPER = ROOT / 'packages/update-aura/bootchain.py'
_helper_spec = importlib.util.spec_from_file_location('ctxr_bootchain', HELPER)
bootchain = importlib.util.module_from_spec(_helper_spec)
_helper_spec.loader.exec_module(bootchain)
SPEC = ROOT / 'packages/update-aura/update-aura.spec'

# Every chip AuraStage1Format.usesMachO admits or names, and every one below it.
MACHO_CHIPS = ('t8132', 't6040', 't6041', 't8140', 't8142', 't8152', 't6050', 't6051', 't6052', 't8130', 't8fff', 't6fff')
EARLIER_CHIPS = ('t8103', 't8112', 't8122', 't6000', 't6001', 't6002', 't6020', 't6021', 't6022', 't6030', 't6031', 't6034', 't8015')

AURA = b'AURA-STAGE2-BINARY'
UBOOT = b'u-boot payload'
FROZEN = b'frozen old aura stage 2'


def device_tree(compatibles):
    """A minimal valid flattened device tree whose root has these compatibles."""
    strings = b'compatible\0'
    value = b''.join(item.encode() + b'\0' for item in compatibles)
    padded = value + b'\0' * (-len(value) % 4)
    body = (struct.pack('>I', 1) + b'\0\0\0\0'
            + struct.pack('>III', 3, len(value), 0) + padded
            + struct.pack('>I', 2) + struct.pack('>I', 9))
    struct_offset = 56
    strings_offset = struct_offset + len(body)
    total = strings_offset + len(strings)
    header = struct.pack('>10I', 0xD00DFEED, total, struct_offset, strings_offset, 40,
                         17, 16, 0, len(strings), len(body))
    return header + b'\0' * 16 + body + strings


def compatible_file(board, chip):
    return f'apple,{board}\0apple,{chip}\0apple,arm-platform\0'.encode()


def load_prepare():
    spec = importlib.util.spec_from_file_location('prepare_ctxr_stage2', ROOT / 'scripts/prepare-ctxr-stage2.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


prepare_ctxr = load_prepare()


class UpdateM1n1(unittest.TestCase):
    NAMES = ('t8103-j274.dtb', 't6040-j616s-tether.dtb', 't6040-j616s.dtb',
             't8140-j700-ane-test.dtb', 't8140-j700.dtb', 't8132-j713.dtb')
    TREES = {name: device_tree([f'apple,{name.split("-", 1)[1].split(".", 1)[0].split("-", 1)[0]}',
                               f'apple,{name.split("-", 1)[0]}', f'fixture,{name}']) for name in NAMES}

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = root = Path(temp.name)
        self.esp = root / 'esp'
        (self.esp / 'm1n1').mkdir(parents=True)
        self.boot = self.esp / 'm1n1/boot.bin'
        self.ctxr = self.esp / 'm1n1/boot-ctxr.bin'
        self.boot.write_bytes(FROZEN)
        os.utime(self.boot, (1000000, 1000000))
        self.dtbs = root / 'dtbs'
        self.dtbs.mkdir()
        installed = root / 'usr/lib/modules/7.3/dtb/apple'
        installed.mkdir(parents=True)
        (installed.parent.parent / 'vmlinuz').write_bytes(b'fixture kernel')
        (installed.parent.parent / 'dtb-abi').write_text('1\n')
        (root / 'boot').mkdir()
        for name, data in self.TREES.items():
            (self.dtbs / name).write_bytes(data)
            (installed / name).write_bytes(data)
        (root / 'm1n1.bin').write_bytes(AURA)
        (root / 'u-boot-nodtb.bin').write_bytes(UBOOT)
        self.compatible = root / 'compatible'
        self.marker = root / 'monitor-free'

    def run_update(self, *args, **env):
        settings = dict(M1N1='/m1n1.bin', U_BOOT='/u-boot-nodtb.bin', TARGET='/esp/m1n1/boot.bin',
                        DTBS='/dtbs/*.dtb', CONFIG='/m1n1.conf',
                        AURORA_DEVICE_TREE_COMPATIBLE='/compatible', AURORA_MONITOR_FREE_MARKER='/monitor-free')
        settings.update(env)
        if args:
            settings['TARGET'] = str(args[0])
        for key in ('M1N1', 'U_BOOT', 'TARGET', 'DTBS', 'CONFIG',
                    'AURORA_DEVICE_TREE_COMPATIBLE', 'AURORA_MONITOR_FREE_MARKER'):
            settings[key] = settings[key].replace(str(self.root), '')
        output = io.StringIO()
        try:
            locale = {key: value for key, value in settings.items() if key in ('LC_ALL', 'LOCPATH')}
            with patch.dict(os.environ, locale), contextlib.redirect_stdout(output):
                bootchain.Update(self.root, settings).apply()
        except (bootchain.Refused, OSError) as error:
            return subprocess.CompletedProcess(['update-m1n1'], 1, output.getvalue(), str(error))
        return subprocess.CompletedProcess(['update-m1n1'], 0, output.getvalue(), '')

    def on(self, board, chip):
        self.compatible.write_bytes(compatible_file(board, chip))

    def monitor_free(self):
        self.marker.write_bytes(b'')

    def parts(self, trees, aura=AURA, options=b''):
        return aura + b''.join(self.TREES[name] for name in trees), UBOOT, options

    def read_parts(self, path):
        """A Stage 2 split at its gzip member: the aura and trees, U-Boot, the option lines."""
        data = path.read_bytes()
        cursor = data.index(b'\x1f\x8b\x08')
        inflater = zlib.decompressobj(wbits=31)
        return data[:cursor], inflater.decompress(data[cursor:]), inflater.unused_data

    def assert_frozen(self):
        self.assertEqual(self.boot.read_bytes(), FROZEN)
        self.assertEqual(self.boot.stat().st_mtime, 1000000)
        self.assertFalse((self.esp / 'm1n1/boot.bin.old').exists())
        self.assertFalse((self.esp / 'm1n1/boot.bin.new').exists())

    def assert_updated_boot_bin(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read_parts(self.boot), self.parts(sorted(self.TREES)))
        self.assertEqual((self.esp / 'm1n1/boot.bin.old').read_bytes(), FROZEN)
        self.assertFalse(self.ctxr.exists())
        self.assertNotIn('WARNING', result.stderr)
        self.assertIn('m1n1/boot.bin', result.stdout)

    def test_macho_without_the_marker_keeps_updating_boot_bin(self):
        for chip in MACHO_CHIPS:
            with self.subTest(chip):
                self.boot.write_bytes(FROZEN)
                (self.esp / 'm1n1/boot.bin.old').unlink(missing_ok=True)
                self.on('j700', chip)
                self.assert_updated_boot_bin(self.run_update())

    def test_macho_with_the_marker_leaves_boot_bin_byte_identical(self):
        self.monitor_free()
        for chip in MACHO_CHIPS:
            with self.subTest(chip):
                self.on('j700', chip)
                self.ctxr.unlink(missing_ok=True)
                result = self.run_update()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assert_frozen()
                self.assertTrue(self.ctxr.is_file())

    def test_macho_with_the_marker_says_where_the_update_went_and_warns_nothing(self):
        self.monitor_free()
        self.on('j700', 't8140')
        result = self.run_update()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, '')
        self.assertIn('Stage 2 verified at', result.stdout)
        self.assertIn('boot-ctxr.bin', result.stdout)
        self.assert_frozen()

    def en_us(self):
        """An en_US.UTF-8 locale that sorts these trees unlike C, built here when the system has none."""
        environment = {'LC_ALL': 'en_US.UTF-8'}
        names = subprocess.run(['locale', '-a'], capture_output=True, text=True).stdout.split()
        if not any(name.lower().replace('-', '') == 'en_us.utf8' for name in names):
            path = self.root / 'locales'
            path.mkdir()
            try:
                subprocess.run(['localedef', '-i', 'en_US', '-f', 'UTF-8', str(path / 'en_US.UTF-8')],
                               capture_output=True)
            except OSError:
                pass
            if not (path / 'en_US.UTF-8').exists():
                self.skipTest('en_US.UTF-8 is not installed and localedef could not build it')
            environment['LOCPATH'] = str(path)
        order = subprocess.run(['bash', '-c', 'printf "%s\\n" t6040-j616s*.dtb'], cwd=self.dtbs,
                               env=dict(os.environ, **environment), capture_output=True, text=True).stdout
        if order.split() != ['t6040-j616s.dtb', 't6040-j616s-tether.dtb']:
            self.skipTest('this en_US.UTF-8 sorts the trees as C does, so it would prove nothing')
        return environment

    def test_macho_stage2_holds_only_this_boards_trees_in_byte_order(self):
        self.monitor_free()
        for locale in ({'LC_ALL': 'C'}, self.en_us()):
            with self.subTest(locale=locale):
                self.on('j700', 't8140')
                self.assertEqual(self.run_update(**locale).returncode, 0)
                self.assertEqual(self.read_parts(self.ctxr),
                                 self.parts(['t8140-j700-ane-test.dtb', 't8140-j700.dtb']))
                self.on('j616s', 't6040')
                self.assertEqual(self.run_update(**locale).returncode, 0)
                self.assertEqual(self.read_parts(self.ctxr),
                                 self.parts(['t6040-j616s-tether.dtb', 't6040-j616s.dtb']))

    def test_macho_board_name_is_matched_whole(self):
        self.monitor_free()
        self.on('j616', 't6040')
        result = self.run_update()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('have no apple,j616', result.stderr)
        self.assertFalse(self.ctxr.exists())

    def test_macho_update_keeps_the_previous_ctxr_stage2(self):
        self.monitor_free()
        self.on('j700', 't8140')
        self.assertEqual(self.run_update().returncode, 0)
        first = self.ctxr.read_bytes()
        self.assertFalse((self.esp / 'm1n1/boot-ctxr.bin.old').exists())
        (self.root / 'm1n1.bin').write_bytes(b'NEWER-AURA')
        self.assertEqual(self.run_update().returncode, 0)
        self.assertEqual((self.esp / 'm1n1/boot-ctxr.bin.old').read_bytes(), first)
        self.assertTrue(self.ctxr.read_bytes().startswith(b'NEWER-AURA'))
        self.assertFalse((self.esp / 'm1n1/boot-ctxr.bin.new').exists())
        self.assert_frozen()

    def test_macho_unchanged_stage2_keeps_the_rollback_copy(self):
        self.monitor_free()
        self.on('j700', 't8140')
        self.assertEqual(self.run_update().returncode, 0)
        old = self.esp / 'm1n1/boot-ctxr.bin.old'
        old.write_bytes(b'older generation')
        self.assertEqual(self.run_update().returncode, 0)
        self.assertEqual(old.read_bytes(), b'older generation')
        self.assert_frozen()

    def test_macho_explicit_boot_bin_target_is_redirected(self):
        self.monitor_free()
        self.on('j700', 't8140')
        self.assertEqual(self.run_update(str(self.boot)).returncode, 0)
        self.assert_frozen()
        self.assertTrue(self.ctxr.is_file())

    def test_macho_explicit_other_target_is_written_as_given(self):
        self.monitor_free()
        self.on('j700', 't8140')
        other = self.root / 'other.bin'
        result = self.run_update(str(other))
        self.assertEqual(result.returncode, 0)
        self.assertNotIn('WARNING', result.stderr)
        self.assertEqual(self.read_parts(other), self.parts(['t8140-j700-ane-test.dtb', 't8140-j700.dtb']))
        self.assert_frozen()
        self.assertFalse(self.ctxr.exists())

    def test_macho_without_a_tree_for_the_board_changes_nothing(self):
        # Refuse before changing the image or publishing a new boot link.
        self.monitor_free()
        self.on('j873g', 't8152')
        result = self.run_update()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('have no apple,j873g', result.stderr)
        self.assert_frozen()
        self.assertFalse(self.ctxr.exists())
        self.assertFalse((self.esp / 'm1n1/boot-ctxr.bin.new').exists())

    def test_a_ctxr_stage2_over_auras_slot_is_not_written(self):
        self.monitor_free()
        self.on('j700', 't8140')
        self.assertEqual(self.run_update().returncode, 0)
        first = self.ctxr.read_bytes()
        (self.root / 'm1n1.bin').write_bytes(b'\0' * (16 << 20))
        result = self.run_update()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('16 MiB', result.stderr)
        self.assertEqual(self.ctxr.read_bytes(), first)
        self.assertFalse((self.esp / 'm1n1/boot-ctxr.bin.new').exists())
        self.assertFalse((self.esp / 'm1n1/boot-ctxr.bin.old').exists())
        self.assert_frozen()

    def test_earlier_chips_are_the_same_with_and_without_the_marker(self):
        for marked in (False, True):
            if marked:
                self.monitor_free()
            for chip in EARLIER_CHIPS:
                with self.subTest(chip=chip, marked=marked):
                    self.boot.write_bytes(FROZEN)
                    (self.esp / 'm1n1/boot.bin.old').unlink(missing_ok=True)
                    self.on('j274', chip)
                    self.assert_updated_boot_bin(self.run_update())

    def test_earlier_chip_leaves_a_present_ctxr_file_alone(self):
        self.monitor_free()
        self.on('j274', 't8103')
        self.ctxr.write_bytes(b'not ours')
        self.assertEqual(self.run_update().returncode, 0)
        self.assertEqual(self.ctxr.read_bytes(), b'not ours')

    def test_without_a_device_tree_it_writes_boot_bin_as_an_image_build_needs(self):
        self.monitor_free()
        self.assert_updated_boot_bin(self.run_update(str(self.boot)))

    def test_an_image_build_on_a_macho_host_ignores_its_device_tree(self):
        self.monitor_free()
        self.on('j700', 't8140')
        self.assert_updated_boot_bin(self.run_update(str(self.boot), AURORA_DEVICE_TREE_COMPATIBLE='/nonexistent'))

    def test_another_machine_is_treated_as_upstream_does(self):
        self.monitor_free()
        self.compatible.write_bytes(b'linux,dummy-virt\0')
        self.assert_updated_boot_bin(self.run_update())

    def test_fedoras_directory_form_selects_the_boards_trees(self):
        self.monitor_free()
        apple = self.root / 'dtb/apple'
        apple.mkdir(parents=True)
        for name, data in self.TREES.items():
            (apple / name).write_bytes(data)
        self.on('j700', 't8140')
        self.assertEqual(self.run_update(DTBS=str(self.root / 'dtb')).returncode, 0)
        self.assertEqual(self.read_parts(self.ctxr), self.parts(['t8140-j700-ane-test.dtb', 't8140-j700.dtb']))
        self.assert_frozen()

    def test_m1n1_conf_options_reach_the_ctxr_stage2(self):
        self.monitor_free()
        self.on('j700', 't8140')
        (self.root / 'm1n1.conf').write_text('chosen.bootargs=quiet\nnot an option\n')
        self.assertEqual(self.run_update().returncode, 0)
        self.assertEqual(self.read_parts(self.ctxr),
                         self.parts(['t8140-j700-ane-test.dtb', 't8140-j700.dtb'], options=b'chosen.bootargs=quiet\n'))


def board_image(board, chip):
    return AURA + device_tree([f'apple,{board}', f'apple,{chip}', 'apple,arm-platform']) + gzip.compress(UBOOT, mtime=0)


class PrepareCtxrStage2(unittest.TestCase):
    BOARDS = {'j274': 't8103', 'j700': 't8140', 'j616s': 't6040', 'j614s': 't6040', 'j616c': 't6041',
              'j614c': 't6041', 'j713': 't8132', 'j873g': 't8152'}

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.m1n1 = Path(temp.name) / 'esp/m1n1'
        self.m1n1.mkdir(parents=True)
        (self.m1n1 / 'boot.bin').write_bytes(b'combined')
        for board, chip in self.BOARDS.items():
            (self.m1n1 / f'boot-{board}.bin').write_bytes(board_image(board, chip))

    def test_image_esp_carries_both_files_and_each_macho_boards_own(self):
        before = {path.name: path.read_bytes() for path in self.m1n1.iterdir()}
        written = prepare_ctxr.prepare(self.m1n1, self.m1n1)
        self.assertEqual(sorted(written), ['boot-ctxr-j614c.bin', 'boot-ctxr-j614s.bin', 'boot-ctxr-j616c.bin',
                                           'boot-ctxr-j616s.bin', 'boot-ctxr-j700.bin', 'boot-ctxr-j713.bin',
                                           'boot-ctxr-j873g.bin', 'boot-ctxr.bin'])
        self.assertEqual((self.m1n1 / 'boot-ctxr.bin').read_bytes(), b'combined')
        self.assertEqual((self.m1n1 / 'boot-ctxr-j700.bin').read_bytes(), before['boot-j700.bin'])
        self.assertFalse((self.m1n1 / 'boot-ctxr-j274.bin').exists())
        for name, data in before.items():
            self.assertEqual((self.m1n1 / name).read_bytes(), data)

    def test_a_second_run_replaces_what_the_first_wrote(self):
        prepare_ctxr.prepare(self.m1n1, self.m1n1)
        (self.m1n1 / 'boot.bin').write_bytes(b'rebuilt combined')
        prepare_ctxr.prepare(self.m1n1, self.m1n1)
        self.assertEqual((self.m1n1 / 'boot-ctxr.bin').read_bytes(), b'rebuilt combined')

    def test_a_magic_inside_aura_is_not_mistaken_for_the_tree(self):
        path = self.m1n1 / 'boot-j700.bin'
        path.write_bytes(prepare_ctxr.DTB_MAGIC + b'\xff' * 60 + path.read_bytes())
        prepare_ctxr.prepare(self.m1n1, self.m1n1)
        self.assertTrue((self.m1n1 / 'boot-ctxr-j700.bin').is_file())

    def test_an_image_build_refuses_any_problem(self):
        cases = {
            'missing required board': lambda: (self.m1n1 / 'boot-j614s.bin').unlink(),
            'missing M4 Max board': lambda: (self.m1n1 / 'boot-j614c.bin').unlink(),
            'board file without its tree': lambda: (self.m1n1 / 'boot-j700.bin').write_bytes(b'no tree'),
            'oversized board file': lambda: (self.m1n1 / 'boot-j700.bin').write_bytes(
                board_image('j700', 't8140') + b'\0' * prepare_ctxr.MAX_STAGE2_BYTES),
            'oversized shared file': lambda: (self.m1n1 / 'boot.bin').write_bytes(
                b'\0' * (prepare_ctxr.MAX_STAGE2_BYTES + 1)),
        }
        for name, change in cases.items():
            with self.subTest(name):
                self.setUp()
                change()
                with self.assertRaises(ValueError):
                    prepare_ctxr.prepare(self.m1n1, self.m1n1)

    def test_a_shared_file_at_the_limit_is_accepted(self):
        (self.m1n1 / 'boot.bin').write_bytes(b'\0' * prepare_ctxr.MAX_STAGE2_BYTES)
        self.assertIn('boot-ctxr.bin', prepare_ctxr.prepare(self.m1n1, self.m1n1))

    def test_keep_going_only_leaves_out_the_file_with_the_problem(self):
        (self.m1n1 / 'boot-j614s.bin').unlink()
        (self.m1n1 / 'boot-j700.bin').write_bytes(board_image('j700', 't8140') + b'\0' * prepare_ctxr.MAX_STAGE2_BYTES)
        written = prepare_ctxr.prepare(self.m1n1, self.m1n1, keep_going=True)
        self.assertEqual(sorted(written), ['boot-ctxr-j614c.bin', 'boot-ctxr-j616c.bin', 'boot-ctxr-j616s.bin',
                                           'boot-ctxr-j713.bin', 'boot-ctxr-j873g.bin', 'boot-ctxr.bin'])

    def test_chip_list_matches_the_update_tool(self):
        for chip in MACHO_CHIPS:
            self.assertTrue(prepare_ctxr.uses_macho([f'apple,{chip}']), chip)
        for chip in EARLIER_CHIPS:
            self.assertFalse(prepare_ctxr.uses_macho([f'apple,{chip}']), chip)

    def test_k_board_stage2_files_get_ctxr_copies(self):
        k_boards = {'k114s': 't6050', 'k114c': 't6051', 'k116s': 't6050', 'k116c': 't6051'}
        for board, chip in k_boards.items():
            (self.m1n1 / f'boot-{board}.bin').write_bytes(board_image(board, chip))
        written = prepare_ctxr.prepare(self.m1n1, self.m1n1)
        for board in k_boards:
            name = f'boot-ctxr-{board}.bin'
            self.assertIn(name, written)
            self.assertEqual((self.m1n1 / name).read_bytes(), (self.m1n1 / f'boot-{board}.bin').read_bytes())


class Recipes(unittest.TestCase):
    def test_the_package_ships_the_tested_script_and_replaces_fedoras_files(self):
        spec = SPEC.read_text()
        self.assertRegex(spec, r'(?m)^Source0: update-aura$')
        self.assertIn('install -Dpm0755 %{SOURCE0} %{buildroot}%{_sbindir}/update-aura', spec)
        self.assertRegex(spec, r'(?m)^Name: update-aura$')
        self.assertRegex(spec, r'(?m)^Requires: aura uboot-aurora grubby$')
        self.assertIn('%config(noreplace) %{_sysconfdir}/sysconfig/update-aura', spec)
        self.assertIn('%{_kernel_install_dir}/15-update-aura.install', spec)
        self.assertIn('%transfiletriggerin -- /usr/lib/aurora-boot /etc/aura.conf /usr/lib/m1n1 /usr/lib64/m1n1 /usr/share/uboot/apple_m1 /etc/m1n1.conf', spec)

    def test_boot_input_trigger_propagates_updater_refusal(self):
        body = SPEC.read_text().split('%transfiletriggerin -- /usr/lib/aurora-boot ', 1)[1]
        script = body.split('\n', 1)[1].split('\n%', 1)[0]
        with tempfile.TemporaryDirectory() as directory:
            updater = Path(directory) / 'update-aura'
            updater.write_text('#!/bin/sh\nexit "$result"\n')
            updater.chmod(0o755)
            for status in (0, 1, 37):
                result = subprocess.run(['sh', '-c', script.replace('%{_sbindir}', '"$bindir"')],
                                        env=dict(os.environ, bindir=directory, result=str(status)))
                self.assertEqual(result.returncode, status)

    def test_kernel_transactions_are_recorded_before_and_closed_after(self):
        spec = SPEC.read_text()
        # Before the transaction, with the rpm process that runs it.
        self.assertIn('%transfiletriggerun -- /usr/lib/modules\n'
                      'AURORA_RPM_TRANSACTION_PID=$PPID %{_sbindir}/update-aura --transaction-begin || :\n', spec)
        for trigger in ('%transfiletriggerpostun', '%transfiletriggerin'):
            self.assertIn(f'{trigger} -- /usr/lib/modules\n%{{_sbindir}}/update-aura --transaction-end || :\n', spec)

    def test_aura_needs_the_capability_only_this_package_provides(self):
        self.assertRegex(SPEC.read_text(), r'(?m)^Provides: aurora-stage2-ctxr-slot = 1$')
        self.assertRegex((ROOT / 'packages/aura/aura.spec').read_text(), r'(?m)^Requires: .*\baurora-stage2-ctxr-slot\b')

    def spec(self, package):
        return (ROOT / 'packages' / package / (package + '.spec')).read_text()

    def macro(self, package, name):
        return int(re.search(rf'(?m)^%global {name} ([01])$', self.spec(package))[1])

    def step(self, package, start, end):
        """The lines of a spec from the one starting `start` to the next one equal to `end`."""
        return re.search(rf'(?ms)^{re.escape(start)}.*?^{re.escape(end)}$', self.spec(package))[0]

    def test_an_aura_without_the_monitor_needs_a_kernel_that_keeps_its_code_in_the_window(self):
        # Both macros are checked against the pinned source and the resolved
        # configuration when the packages build, so this is what they ship.
        if self.macro('aura', 'monitor_free'):
            self.assertEqual(self.macro('kernel-aurora', 'ctxr_execmem'), 1,
                             'aura without the monitor needs CONFIG_ARM64_CTXR_EXECMEM=y')
        config = (ROOT / 'packages/kernel-aurora/config').read_text().splitlines()
        self.assertIn('CONFIG_ARM64_CTXR_EXECMEM=y', config)

    def test_the_macros_become_the_requirement_and_its_provider(self):
        self.assertIn('%if %{monitor_free}\nRequires: aurora-ctxr-execmem\n%endif\n', self.spec('aura'))
        kernel = self.spec('kernel-aurora')
        core = kernel.split('%package core', 1)[1].split('%package', 1)[0]
        self.assertIn('%if %{ctxr_execmem}\nProvides: aurora-ctxr-execmem\n%endif\n', core)
        self.assertIn('%if %{monitor_free}\ninstall -Dm644 /dev/null %{buildroot}%{_datadir}/aura/monitor-free\n%endif',
                      self.spec('aura'))

    def test_the_kernel_spec_refuses_a_macro_its_configuration_disagrees_with(self):
        check = self.step('kernel-aurora', 'ctxr=0', 'fi')
        for line, value, ok in (('CONFIG_ARM64_CTXR_EXECMEM=y', 1, True), ('', 0, True),
                                ('CONFIG_ARM64_CTXR_EXECMEM=y', 0, False), ('', 1, False)):
            with self.subTest(line=line, value=value), tempfile.TemporaryDirectory() as temporary:
                (Path(temporary) / '.config').write_text(line + '\n')
                result = subprocess.run(['sh', '-ec', check.replace('%{ctxr_execmem}', str(value))],
                                        cwd=temporary, capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, ok, result.stderr)

    def test_the_aura_spec_refuses_a_macro_the_pinned_source_disagrees_with(self):
        check = self.step('aura', 'found=0', 'fi')
        cases = {'monitor': (('monitor.c',), 0), 'monitor-free': (('ctxr_exec.c',), 1),
                 'both': (('monitor.c', 'ctxr_exec.c'), 1), 'renamed': (('other.c',), 1)}
        for name, (files, source) in cases.items():
            for value in (0, 1):
                with self.subTest(name, value=value), tempfile.TemporaryDirectory() as temporary:
                    root = Path(temporary)
                    (root / 'src').mkdir()
                    for file in files:
                        (root / 'src' / file).write_text('')
                    result = subprocess.run(['sh', '-ec', check.replace('%{monitor_free}', str(value))],
                                            cwd=root, capture_output=True, text=True)
                    self.assertEqual(result.returncode == 0, value == source, result.stderr)

    def test_the_kernel_repair_runs_after_the_transaction_under_systemd(self):
        # In %posttrans dnf still holds the rpm lock the repair's queries need.
        spec = self.spec('update-aura')
        self.assertRegex(spec, r'(?m)^Source14: aurora-kernel-install-repair\.service$')
        self.assertIn('%{_unitdir}/aurora-kernel-install-repair.service\n', spec)
        unit = (ROOT / 'packages/update-aura/aurora-kernel-install-repair.service').read_text()
        self.assertIn('ExecStart=/usr/libexec/aurora/kernel-install-repair --after-transaction\n', unit)
        self.assertIn('Type=oneshot\n', unit)
        # Due until a run succeeds: also at boot, as after an offline upgrade.
        self.assertIn('ConditionPathExists=/var/lib/update-aura/repair-pending\n', unit)
        self.assertIn('[Install]\nWantedBy=multi-user.target\n', unit)
        self.assertIn('enable aurora-kernel-install-repair.service\n',
                      (ROOT / 'packages/update-aura/90-aurora-stage2.preset').read_text())
        # Upgrades from builds before the unit's preset (20261124-3) preset it once; later
        # releases keep that bound, so an admin's disable is not undone on every update.
        self.assertIn('%triggerpostun -- update-aura < 20261124-3\n'
                      '/usr/bin/systemctl --no-reload preset aurora-kernel-install-repair.service || :\n', spec)
        post = spec.split('%post\n', 1)[1].split('\n%preun', 1)[0]
        self.assertIn('\nfi\n%systemd_post aurora-kernel-install-repair.service', post)
        posttrans = spec.split('%posttrans\n', 1)[1].split('\n%transfiletriggerin', 1)[0]
        # The repair compares and removes the marker under this lock.
        self.assertIn('flock /var/lib/update-aura touch /var/lib/update-aura/repair-pending', posttrans)
        # Under systemd, reload first: systemd's own reload runs after every %posttrans.
        for booted, calls in ((True, ['systemctl daemon-reload',
                                      'systemctl --no-block start aurora-kernel-install-repair.service']),
                              (False, ['kernel-install-repair'])):
            with self.subTest(booted=booted), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                (root / 'bin').mkdir()
                (root / 'libexec/aurora').mkdir(parents=True)
                if booted:
                    (root / 'run/systemd/system').mkdir(parents=True)
                log = root / 'calls'
                # A finished repair clears its marker. In an image build it is due again on the
                # Mac's first boot, where the machine ID is a different one.
                for tool, body in ((root / 'bin/systemctl', ''),
                                   (root / 'libexec/aurora/kernel-install-repair',
                                    f'rm {root / "state/repair-pending"}\n')):
                    tool.write_text(f'#!/bin/sh\necho "$(basename "$0") $*" >> {log}\n{body}')
                    tool.chmod(0o755)
                script = posttrans.replace('/run/systemd/system', str(root / 'run/systemd/system'))
                script = script.replace('/run/update-aura', str(root / 'run-update-aura'))
                script = script.replace('%{_libexecdir}', str(root / 'libexec'))
                script = script.replace('/var/lib/update-aura', str(root / 'state'))
                result = subprocess.run(['sh', '-ec', script], capture_output=True, text=True,
                                        env=dict(os.environ, PATH=f'{root / "bin"}:{os.environ["PATH"]}'))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual([line.strip() for line in log.read_text().splitlines()], calls)
                self.assertTrue((root / 'state/repair-pending').exists())

    def test_allow_downgrade_flag_forwards_to_helper_and_rejects_mode_flags(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'bin').mkdir()
            calls = root / 'calls'
            (root / 'bin/python3').write_text(f'#!/bin/sh\necho "${{2:-apply}}" >> {calls}\nexit 0\n')
            (root / 'bin/flock').write_text('#!/bin/sh\nexit 0\n')
            (root / 'bin/findmnt').write_text('#!/bin/sh\necho /esp\n')
            for tool in ('python3', 'flock', 'findmnt'):
                (root / 'bin' / tool).chmod(0o755)
            (root / 'present').write_bytes(compatible_file('j700', 't8140'))
            script = SCRIPT.read_text().replace('/run/lock', str(root / 'lock')).replace(
                '/etc/sysconfig/update-m1n1', str(root / 'none')).replace(
                '/etc/sysconfig/update-aura', str(root / 'none')).replace(
                '/etc/u-boot.conf', str(root / 'none'))
            (root / 'update-aura').write_text(script)
            env = dict(os.environ, PATH=f'{root / "bin"}:{os.environ["PATH"]}',
                       AURORA_DEVICE_TREE_COMPATIBLE=str(root / 'present'))
            env.pop('TARGET', None)
            result = subprocess.run(['bash', str(root / 'update-aura'), '--allow-downgrade', '/esp/m1n1/boot.bin'],
                                    env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(calls.read_text().split(), ['--check', '--allow-downgrade'])
        result, mode_calls = self.run_entry_point('--allow-downgrade', '--commit')
        self.assertEqual(result.returncode, 2)
        self.assertEqual(mode_calls, [])

    def test_the_package_keeps_the_upstream_license(self):
        spec = SPEC.read_text()
        self.assertRegex(spec, r'(?m)^Source5: LICENSE$')
        self.assertRegex(spec, r'(?m)^%license LICENSE$')
        self.assertIn('Copyright The Asahi Linux Contributors',
                      (ROOT / 'packages/update-aura/LICENSE').read_text())

    def test_the_tool_and_the_recipe_agree_on_the_marker_path(self):
        for path in (SCRIPT, HELPER):
            self.assertIn('/usr/share/aura/monitor-free', path.read_text())

    def test_image_build_stops_after_the_check_without_an_esp(self):
        # A kernel install inside an image build has no device tree and no
        # system ESP; mounting one failed the kernel's %posttrans.
        for compatible, mount in (('/nonexistent', False), ('present', True)):
            with self.subTest(compatible=compatible), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                (root / 'bin').mkdir()
                for tool in ('python3', 'flock'):
                    (root / 'bin' / tool).write_text('#!/bin/sh\nexit 0\n')
                    (root / 'bin' / tool).chmod(0o755)
                (root / 'functions.sh').write_text('mount_sys_esp() { echo MOUNTED; return 1; }\n')
                (root / 'present').write_bytes(compatible_file('j493', 't8112'))
                script = SCRIPT.read_text().replace('/run/lock', str(root / 'lock')).replace(
                    '/etc/sysconfig/update-m1n1', str(root / 'none')).replace(
                    '/etc/sysconfig/update-aura', str(root / 'none')).replace(
                    '/etc/u-boot.conf', str(root / 'none')).replace(
                    '/usr/libexec/aurora/mount-system-esp.sh', str(root / 'functions.sh'))
                (root / 'update-m1n1').write_text(script)
                env = dict(os.environ, PATH=f'{root / "bin"}:{os.environ["PATH"]}',
                           AURORA_DEVICE_TREE_COMPATIBLE=compatible if compatible.startswith('/')
                           else str(root / compatible))
                env.pop('TARGET', None)
                result = subprocess.run(['bash', str(root / 'update-m1n1')], env=env,
                                        capture_output=True, text=True)
                self.assertEqual('MOUNTED' in result.stdout, mount, result.stdout + result.stderr)
                self.assertEqual(result.returncode, 1 if mount else 0, result.stderr)

    def run_entry_point(self, *args, defer=1, end=1, check=0, finish=0, target=None,
                        compatible=True, **env):
        """The shell entry point with a stubbed helper: its result and the helper modes it ran.

        Without a target the ESP mount fails, so nothing after it runs.
        """
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'bin').mkdir()
            calls = root / 'calls'
            (root / 'bin/python3').write_text(
                f'#!/bin/sh\necho "${{2:-apply}}" >> {calls}\n'
                f'case "$2" in --defer-remove) exit {defer};; --transaction-end) exit {end};; '
                f'--check) exit {check};; --finish-add) exit {finish};; esac\nexit 0\n')
            (root / 'bin/flock').write_text('#!/bin/sh\nexit 0\n')
            (root / 'bin/findmnt').write_text('#!/bin/sh\necho /esp\n')
            for tool in ('python3', 'flock', 'findmnt'):
                (root / 'bin' / tool).chmod(0o755)
            (root / 'functions.sh').write_text('mount_sys_esp() { echo MOUNTED; return 1; }\n')
            if compatible:
                (root / 'present').write_bytes(compatible_file('j700', 't8140'))
            script = SCRIPT.read_text().replace('/run/lock', str(root / 'lock')).replace(
                '/etc/sysconfig/update-m1n1', str(root / 'none')).replace(
                '/etc/sysconfig/update-aura', str(root / 'none')).replace(
                '/etc/u-boot.conf', str(root / 'none')).replace(
                '/usr/libexec/aurora/mount-system-esp.sh', str(root / 'functions.sh'))
            (root / 'update-m1n1').write_text(script)
            settings = dict(os.environ, PATH=f'{root / "bin"}:{os.environ["PATH"]}',
                            AURORA_DEVICE_TREE_COMPATIBLE=str(root / 'present'), **env)
            settings.pop('TARGET', None)
            if target:
                settings['TARGET'] = target
            result = subprocess.run(['bash', str(root / 'update-m1n1'), *args], env=settings,
                                    capture_output=True, text=True)
            return result, calls.read_text().split() if calls.exists() else []

    def test_recover_ctxr_routes_only_to_mounted_recovery(self):
        mode = '--recover-ctxr'
        target = '/esp/m1n1/boot.bin'
        result, calls = self.run_entry_point(mode, target=target, check=1)
        self.assertEqual((result.returncode, calls), (0, [mode]), result.stderr)
        result, calls = self.run_entry_point(mode)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('MOUNTED', result.stdout)
        self.assertEqual(calls, [])
        result, calls = self.run_entry_point(mode, target=target, AURA_UPDATE_DISABLED='1')
        self.assertEqual((result.returncode, calls), (1, []))
        for args in ((mode, '--commit'), ('--retry', mode), ('--allow-downgrade', mode)):
            result, calls = self.run_entry_point(*args, target=target)
            self.assertEqual((result.returncode, calls), (2, []))

    def test_explicit_check_reaches_mounted_esp_without_apply(self):
        result, calls = self.run_entry_point('--check', target='/esp/m1n1/boot.bin')
        self.assertEqual((result.returncode, calls), (0, ['--check', '--check']), result.stderr)

    def test_disabled_updater_cannot_report_a_successful_check(self):
        result, calls = self.run_entry_point('--check', AURA_UPDATE_DISABLED='1')
        self.assertEqual((result.returncode, calls), (1, []))

    def test_a_removal_inside_a_package_transaction_stops_before_the_esp(self):
        result, calls = self.run_entry_point(defer=0, AURORA_KERNEL_ACTION='remove',
                                             AURORA_KERNEL_VERSION='7.3.0-40.fc44.aurora.aarch64')
        self.assertEqual((result.returncode, calls), (0, ['--defer-remove']), result.stderr)
        self.assertNotIn('MOUNTED', result.stdout)

    def test_a_removal_outside_one_updates_stage2_as_before(self):
        result, calls = self.run_entry_point(AURORA_KERNEL_ACTION='remove', AURORA_KERNEL_VERSION='7.3')
        self.assertEqual(calls[:2], ['--defer-remove', '--check'])
        self.assertIn('MOUNTED', result.stdout)

    def test_an_add_never_defers(self):
        result, calls = self.run_entry_point(defer=0, AURORA_KERNEL_ACTION='add', AURORA_KERNEL_VERSION='7.3')
        self.assertEqual(calls[:1], ['--check'])
        self.assertIn('MOUNTED', result.stdout)

    def test_a_refused_add_leaves_kernel_install_to_the_finish_check(self):
        # kernel-install stops at a failing plugin, before the kernel's
        # initramfs and boot entry: only --finish-add decides that.
        for finish in (0, 1):
            with self.subTest(finish=finish):
                result, calls = self.run_entry_point(check=1, finish=finish, target='/esp/m1n1/boot.bin',
                                                     AURORA_KERNEL_ACTION='add', AURORA_KERNEL_VERSION='7.3')
                self.assertEqual((result.returncode, calls), (finish, ['--check', '--finish-add']),
                                 result.stderr)
        # Without a target, the check runs on the mounted system ESP.
        result, calls = self.run_entry_point(check=1, AURORA_KERNEL_ACTION='add', AURORA_KERNEL_VERSION='7.3')
        self.assertEqual(calls, ['--check'])
        self.assertIn('MOUNTED', result.stdout)

    def test_a_refused_add_in_an_image_build_still_fails(self):
        result, calls = self.run_entry_point(check=1, compatible=False, AURORA_KERNEL_ACTION='add',
                                             AURORA_KERNEL_VERSION='7.3')
        self.assertEqual((result.returncode, calls), (1, ['--check']), result.stderr)
        self.assertNotIn('MOUNTED', result.stdout)

    def test_a_refused_refresh_stops_before_the_esp(self):
        result, calls = self.run_entry_point(check=1)
        self.assertEqual((result.returncode, calls), (1, ['--check']), result.stderr)
        self.assertNotIn('MOUNTED', result.stdout)

    def test_transaction_triggers_touch_the_esp_only_for_a_deferred_removal(self):
        result, calls = self.run_entry_point('--transaction-begin', AURORA_RPM_TRANSACTION_PID='4242')
        self.assertEqual((result.returncode, calls), (0, ['--transaction-begin']), result.stderr)
        result, calls = self.run_entry_point('--transaction-end')
        self.assertEqual((result.returncode, calls), (0, ['--transaction-end']), result.stderr)
        self.assertNotIn('MOUNTED', result.stdout)
        # A removal left Stage 2 to the end: refresh as a plain update-m1n1 does.
        result, calls = self.run_entry_point('--transaction-end', end=0)
        self.assertEqual(calls[:2], ['--transaction-end', '--check'])
        self.assertIn('MOUNTED', result.stdout)

    def test_image_build_ignores_the_builders_device_tree(self):
        text = (ROOT / 'scripts/build-image').read_text()
        export = text.index('export AURORA_DEVICE_TREE_COMPATIBLE=/nonexistent')
        self.assertLess(export, text.index("subprocess.run(receipt['build_command']"))

    def test_image_build_adds_the_ctxr_files_after_the_finalizer(self):
        text = (ROOT / 'scripts/build-image').read_text()
        finalize = text.index('finalize-image"')
        ctxr = text.index('prepare-ctxr-stage2.py')
        archive = text.index('-filesystems.tar.zst')
        self.assertLess(finalize, ctxr)
        self.assertLess(ctxr, archive)

    def test_image_build_adds_the_ctxr_files_only_with_the_marker(self):
        text = (ROOT / 'scripts/build-image').read_text()
        mount = text.index('"$installer/root.img" "$basics_root"')
        guarded = text.index('if [[ -e $basics_root/usr/share/aura/monitor-free ]]; then\n'
                             '  python3 "$root/scripts/prepare-ctxr-stage2.py"')
        unmount = text.index('umount "$basics_root"')
        self.assertLess(mount, guarded)
        self.assertLess(guarded, unmount)
        self.assertEqual(text.count('prepare-ctxr-stage2.py'), 1)

    def test_update_aura_prefers_aurora_boot_sysconfig_and_aura_conf(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'bin').mkdir()
            env_log = root / 'env.log'
            (root / 'bin/python3').write_text(
                f'#!/bin/sh\nprintf "%s|%s|%s\\n" "$M1N1" "$U_BOOT" "$CONFIG" > {env_log}\nexit 0\n')
            (root / 'bin/flock').write_text('#!/bin/sh\nexit 0\n')
            (root / 'bin/findmnt').write_text('#!/bin/sh\necho /esp\n')
            for tool in ('python3', 'flock', 'findmnt'):
                (root / 'bin' / tool).chmod(0o755)
            (root / 'present').write_bytes(compatible_file('j700', 't8140'))
            (root / 'etc/sysconfig').mkdir(parents=True)
            (root / 'usr/lib/aurora-boot').mkdir(parents=True)
            script = (
                SCRIPT.read_text()
                .replace('/run/lock', str(root / 'lock'))
                .replace('/etc/sysconfig/update-m1n1', str(root / 'etc/sysconfig/update-m1n1'))
                .replace('/etc/sysconfig/update-aura', str(root / 'etc/sysconfig/update-aura'))
                .replace('/etc/u-boot.conf', str(root / 'none'))
                .replace('/usr/lib/aurora-boot', str(root / 'usr/lib/aurora-boot'))
                .replace('/etc/aura.conf', str(root / 'etc/aura.conf'))
                .replace('/etc/m1n1.conf', str(root / 'etc/m1n1.conf'))
            )
            (root / 'update-aura').write_text(script)
            base_env = {k: v for k, v in os.environ.items()
                        if k not in ('AURA', 'M1N1', 'U_BOOT', 'CONFIG', 'SOURCE',
                                     'AURA_UPDATE_DISABLED', 'M1N1_UPDATE_DISABLED', 'TARGET')}
            base_env.update(PATH=f'{root / "bin"}:{os.environ["PATH"]}',
                            AURORA_DEVICE_TREE_COMPATIBLE=str(root / 'present'))

            # Legacy fallback when /usr/lib/aurora-boot/* and /etc/aura.conf do not exist.
            r = subprocess.run(['bash', str(root / 'update-aura'), '/esp/m1n1/boot.bin'],
                               env=base_env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(env_log.read_text().strip(),
                             f'/usr/lib64/m1n1/m1n1.bin|/usr/share/uboot/apple_m1/u-boot-nodtb.bin|{root / "etc/m1n1.conf"}')

            # Populated /usr/lib/aurora-boot/* and /etc/aura.conf win over legacy defaults.
            (root / 'usr/lib/aurora-boot/aura.bin').write_bytes(b'AURA')
            (root / 'usr/lib/aurora-boot/u-boot-nodtb.bin').write_bytes(b'UBOOT')
            (root / 'etc/aura.conf').write_text('display=1920x1080\n')
            r = subprocess.run(['bash', str(root / 'update-aura'), '/esp/m1n1/boot.bin'],
                               env=base_env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(
                env_log.read_text().strip(),
                f'{root / "usr/lib/aurora-boot/aura.bin"}|{root / "usr/lib/aurora-boot/u-boot-nodtb.bin"}|{root / "etc/aura.conf"}')

            # AURA_UPDATE_DISABLED="" in update-aura overrides M1N1_UPDATE_DISABLED=1 in update-m1n1,
            # and AURA overrides M1N1.
            (root / 'etc/sysconfig/update-m1n1').write_text('M1N1_UPDATE_DISABLED=1\nM1N1=/old/m1n1.bin\n')
            (root / 'etc/sysconfig/update-aura').write_text('AURA_UPDATE_DISABLED=\nAURA=/new/aura.bin\n')
            env_log.unlink()
            r = subprocess.run(['bash', str(root / 'update-aura'), '/esp/m1n1/boot.bin'],
                               env=base_env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(env_log.read_text().startswith('/new/aura.bin|'))

            # AURA_UPDATE_DISABLED=1 disables execution before touching python3.
            (root / 'etc/sysconfig/update-aura').write_text('AURA_UPDATE_DISABLED=1\n')
            env_log.unlink()
            r = subprocess.run(['bash', str(root / 'update-aura'), '/esp/m1n1/boot.bin'],
                               env=base_env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertFalse(env_log.exists())

    def test_sysconfig_upgrade_preserves_modified_rpmsave_only(self):
        spec = self.spec('update-aura')
        pre = spec.split('%pre\n', 1)[1].split('\n%post', 1)[0]
        posttrans = spec.split('%posttrans\n', 1)[1].split('\n%transfiletriggerin', 1)[0]

        def render(script, root, legacy):
            return (
                script.replace('/run/systemd/system', str(root / 'no-systemd'))
                .replace('/etc/sysconfig/.update-m1n1.aurora-migrate', str(root / 'etc/sysconfig/.update-m1n1.aurora-migrate'))
                .replace('/etc/sysconfig/update-m1n1', str(legacy))
                .replace('%{_libexecdir}', str(root / 'libexec'))
                .replace('%{_sysconfdir}', str(root / 'etc'))
                .replace('/var/lib/update-aura', str(root / 'state'))
            )

        def mk_root(temporary, *, legacy_rpm_installed=True):
            root = Path(temporary)
            (root / 'etc/sysconfig').mkdir(parents=True)
            (root / 'bin').mkdir()
            (root / 'libexec/aurora').mkdir(parents=True)
            (root / 'bin/rpm').write_text(f'#!/bin/sh\nexit {0 if legacy_rpm_installed else 1}\n')
            (root / 'bin/systemctl').write_text(
                f'#!/bin/sh\n'
                f'if [ "$1" = is-enabled ]; then echo enabled; exit 0; fi\n'
                f'echo "$*" >> "{root / "systemctl.log"}"\n'
                f'exit 0\n'
            )
            (root / 'libexec/aurora/kernel-install-repair').write_text('#!/bin/sh\nexit 0\n')
            for tool in (root / 'bin/rpm', root / 'bin/systemctl', root / 'libexec/aurora/kernel-install-repair'):
                tool.chmod(0o755)
            return root

        cases = [
            # (legacy_rpm, active_present, customized, prior_rpmsave, expect_active, expect_rpmsave)
            (True, True, False, False, None, None),
            (True, True, True, False, 'M1N1_UPDATE_DISABLED=1\n', None),
            (True, True, True, True, 'M1N1_UPDATE_DISABLED=1\n', 'OLD_BACKUP=1\n'),
            (True, True, False, True, None, 'OLD_BACKUP=1\n'),
            (True, False, False, True, None, 'OLD_BACKUP=1\n'),
            # Ordinary update-aura upgrade (legacy update-m1n1 not installed): touches neither file.
            (False, True, False, True, 'M1N1_UPDATE_DISABLED=1\n', 'OLD_BACKUP=1\n'),
        ]
        for legacy_rpm, active_present, customized, has_prior, expect_active, expect_rpmsave in cases:
            with self.subTest(
                legacy_rpm=legacy_rpm,
                active_present=active_present,
                customized=customized,
                has_prior=has_prior,
            ), tempfile.TemporaryDirectory() as temporary:
                root = mk_root(temporary, legacy_rpm_installed=legacy_rpm)
                legacy = root / 'etc/sysconfig/update-m1n1'
                rpmsave = root / 'etc/sysconfig/update-m1n1.rpmsave'
                if active_present:
                    legacy.write_text('M1N1_UPDATE_DISABLED=1\n')
                if has_prior:
                    rpmsave.write_text('OLD_BACKUP=1\n')
                env = dict(os.environ, PATH=f'{root / "bin"}:{os.environ["PATH"]}')
                r = subprocess.run(['sh', '-c', render(pre, root, legacy)], env=env, capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)
                if legacy_rpm and active_present:
                    if customized:
                        legacy.rename(rpmsave)
                    else:
                        legacy.unlink()
                r = subprocess.run(['sh', '-c', render(posttrans, root, legacy)], env=env, capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)
                if expect_active is None:
                    self.assertFalse(legacy.exists())
                else:
                    self.assertEqual(legacy.read_text(), expect_active)
                if expect_rpmsave is None:
                    self.assertFalse(rpmsave.exists())
                else:
                    self.assertEqual(rpmsave.read_text(), expect_rpmsave)
                self.assertFalse((root / 'etc/sysconfig/.update-m1n1.aurora-migrate').exists())

        # Interrupt %pre right after staging prior-rpmsave, BEFORE creating sysconfig-pending.
        with self.subTest(case='interrupt_pre_before_pending_then_retry'), tempfile.TemporaryDirectory() as temporary:
            root = mk_root(temporary, legacy_rpm_installed=True)
            legacy = root / 'etc/sysconfig/update-m1n1'
            rpmsave = root / 'etc/sysconfig/update-m1n1.rpmsave'
            mdir = root / 'etc/sysconfig/.update-m1n1.aurora-migrate'
            mdir.mkdir(mode=0o700)
            legacy.write_text('MODIFIED_ACTIVE=1\n')
            (mdir / 'prior-rpmsave').write_text('OLD_BACKUP=1\n')
            env = dict(os.environ, PATH=f'{root / "bin"}:{os.environ["PATH"]}')
            # Retry %pre resumes incomplete preparation (creates sysconfig-pending + enabled-units).
            self.assertEqual(subprocess.run(['sh', '-c', render(pre, root, legacy)], env=env).returncode, 0)
            self.assertTrue((mdir / 'sysconfig-pending').is_file())
            self.assertTrue((mdir / 'enabled-units').is_file())
            legacy.rename(rpmsave)
            self.assertEqual(subprocess.run(['sh', '-c', render(posttrans, root, legacy)], env=env).returncode, 0)
            self.assertEqual(legacy.read_text(), 'MODIFIED_ACTIVE=1\n')
            self.assertEqual(rpmsave.read_text(), 'OLD_BACKUP=1\n')
            self.assertFalse(mdir.exists())

        # Active destination occupied by file, directory, or dangling symlink: %posttrans fails,
        # preserves retry state (pending, prior-rpmsave, enabled-units), and reinstall recovers all!
        for conflict_kind in ('file', 'dir', 'dangling_symlink'):
            with self.subTest(case=f'active_conflict_{conflict_kind}'), tempfile.TemporaryDirectory() as temporary:
                root = mk_root(temporary, legacy_rpm_installed=True)
                legacy = root / 'etc/sysconfig/update-m1n1'
                rpmsave = root / 'etc/sysconfig/update-m1n1.rpmsave'
                mdir = root / 'etc/sysconfig/.update-m1n1.aurora-migrate'
                legacy.write_text('MODIFIED_ACTIVE=1\n')
                rpmsave.write_text('OLD_BACKUP=1\n')
                env = dict(os.environ, PATH=f'{root / "bin"}:{os.environ["PATH"]}')
                self.assertEqual(subprocess.run(['sh', '-c', render(pre, root, legacy)], env=env).returncode, 0)
                legacy.rename(rpmsave)
                # Place conflict at active destination before %posttrans.
                if conflict_kind == 'file':
                    legacy.write_text('CONFLICT_FILE\n')
                elif conflict_kind == 'dir':
                    legacy.mkdir()
                else:
                    legacy.symlink_to('/nonexistent/conflict')
                # Old package is now gone; %posttrans MUST fail and keep all retry state intact.
                (root / 'bin/rpm').write_text('#!/bin/sh\nexit 1\n')
                r = subprocess.run(['sh', '-c', render(posttrans, root, legacy)], env=env, capture_output=True, text=True)
                self.assertNotEqual(r.returncode, 0)
                self.assertTrue((mdir / 'sysconfig-pending').is_file())
                self.assertEqual((mdir / 'prior-rpmsave').read_text(), 'OLD_BACKUP=1\n')
                self.assertTrue((mdir / 'enabled-units').is_file())
                self.assertEqual(rpmsave.read_text(), 'MODIFIED_ACTIVE=1\n')
                # Operator clears conflict and reinstalls -> %pre preserves state, %posttrans recovers all!
                if conflict_kind == 'dir':
                    legacy.rmdir()
                else:
                    legacy.unlink()
                (root / 'systemctl.log').unlink(missing_ok=True)
                self.assertEqual(subprocess.run(['sh', '-c', render(pre, root, legacy)], env=env).returncode, 0)
                self.assertEqual(subprocess.run(['sh', '-c', render(posttrans, root, legacy)], env=env).returncode, 0)
                self.assertEqual(legacy.read_text(), 'MODIFIED_ACTIVE=1\n')
                self.assertEqual(rpmsave.read_text(), 'OLD_BACKUP=1\n')
                self.assertFalse(mdir.exists())
                sc_log = (root / 'systemctl.log').read_text()
                self.assertIn('--no-reload enable aurora-stage2-commit.service', sc_log)
                self.assertIn('--no-reload enable aurora-stage2-guard.timer', sc_log)

        # Failed restore in %posttrans keeps BOTH copies and retry state intact; retry recovers.
        with self.subTest(case='failed_restore_preserves_both_copies'), tempfile.TemporaryDirectory() as temporary:
            root = mk_root(temporary, legacy_rpm_installed=True)
            legacy = root / 'etc/sysconfig/update-m1n1'
            rpmsave = root / 'etc/sysconfig/update-m1n1.rpmsave'
            mdir = root / 'etc/sysconfig/.update-m1n1.aurora-migrate'
            legacy.write_text('MODIFIED_ACTIVE=1\n')
            rpmsave.write_text('OLD_BACKUP=1\n')
            env = dict(os.environ, PATH=f'{root / "bin"}:{os.environ["PATH"]}')
            self.assertEqual(subprocess.run(['sh', '-c', render(pre, root, legacy)], env=env).returncode, 0)
            legacy.rename(rpmsave)
            (root / 'bin/mv').write_text('#!/bin/sh\nexit 1\n')
            (root / 'bin/mv').chmod(0o755)
            r = subprocess.run(['sh', '-c', render(posttrans, root, legacy)], env=env, capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertTrue((mdir / 'sysconfig-pending').is_file())
            self.assertEqual(rpmsave.read_text(), 'MODIFIED_ACTIVE=1\n')
            self.assertEqual((mdir / 'prior-rpmsave').read_text(), 'OLD_BACKUP=1\n')
            (root / 'bin/mv').unlink()
            self.assertEqual(subprocess.run(['sh', '-c', render(posttrans, root, legacy)], env=env).returncode, 0)
            self.assertFalse(mdir.exists())
            self.assertEqual(legacy.read_text(), 'MODIFIED_ACTIVE=1\n')
            self.assertEqual(rpmsave.read_text(), 'OLD_BACKUP=1\n')

        # Stock (unmodified) legacy config with prior backup: RPM removes stock file without
        # creating .rpmsave, %posttrans clears sysconfig-pending, then interruption occurs
        # before prior-rpmsave is returned and an unrelated file occupies .rpmsave.
        # On retry, %pre MUST NOT recreate sysconfig-pending (enabled-units already published),
        # %posttrans MUST fail leaving the conflict untouched, and clearing the conflict +
        # reinstalling restores prior-rpmsave while keeping active config absent!
        with self.subTest(case='stock_config_late_backup_conflict_never_promoted'), tempfile.TemporaryDirectory() as temporary:
            root = mk_root(temporary, legacy_rpm_installed=True)
            legacy = root / 'etc/sysconfig/update-m1n1'
            rpmsave = root / 'etc/sysconfig/update-m1n1.rpmsave'
            mdir = root / 'etc/sysconfig/.update-m1n1.aurora-migrate'
            legacy.write_text('STOCK_DEFAULT=1\n')
            rpmsave.write_text('OLD_BACKUP=1\n')
            env = dict(os.environ, PATH=f'{root / "bin"}:{os.environ["PATH"]}')
            # Complete %pre (publishes sysconfig-pending and enabled-units).
            self.assertEqual(subprocess.run(['sh', '-c', render(pre, root, legacy)], env=env).returncode, 0)
            # RPM removes stock file cleanly (no .rpmsave); old package is now gone.
            legacy.unlink()
            (root / 'bin/rpm').write_text('#!/bin/sh\nexit 1\n')
            # Simulate interruption after sysconfig-pending was cleared, before prior-rpmsave returned,
            # with an unrelated regular file now occupying .rpmsave.
            (mdir / 'sysconfig-pending').unlink()
            rpmsave.write_text('UNRELATED_CONFLICT=1\n')
            # Retry %pre + %posttrans: must NOT recreate sysconfig-pending, must fail, must NOT promote conflict.
            self.assertEqual(subprocess.run(['sh', '-c', render(pre, root, legacy)], env=env).returncode, 0)
            self.assertFalse((mdir / 'sysconfig-pending').exists())
            r = subprocess.run(['sh', '-c', render(posttrans, root, legacy)], env=env, capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertFalse(legacy.exists())
            self.assertEqual(rpmsave.read_text(), 'UNRELATED_CONFLICT=1\n')
            self.assertEqual((mdir / 'prior-rpmsave').read_text(), 'OLD_BACKUP=1\n')
            # Operator removes conflict and reinstalls: old backup returns, active stays absent.
            rpmsave.unlink()
            self.assertEqual(subprocess.run(['sh', '-c', render(pre, root, legacy)], env=env).returncode, 0)
            self.assertEqual(subprocess.run(['sh', '-c', render(posttrans, root, legacy)], env=env).returncode, 0)
            self.assertFalse(legacy.exists())
            self.assertEqual(rpmsave.read_text(), 'OLD_BACKUP=1\n')
            self.assertFalse(mdir.exists())

        # Failed staging move in %pre fails BEFORE RPM replaces update-m1n1.
        with self.subTest(case='failed_staging_fails_pre'), tempfile.TemporaryDirectory() as temporary:
            root = mk_root(temporary, legacy_rpm_installed=True)
            legacy = root / 'etc/sysconfig/update-m1n1'
            rpmsave = root / 'etc/sysconfig/update-m1n1.rpmsave'
            legacy.write_text('MODIFIED_ACTIVE=1\n')
            rpmsave.write_text('OLD_BACKUP=1\n')
            (root / 'bin/mv').write_text('#!/bin/sh\nexit 1\n')
            (root / 'bin/mv').chmod(0o755)
            env = dict(os.environ, PATH=f'{root / "bin"}:{os.environ["PATH"]}')
            r = subprocess.run(['sh', '-c', render(pre, root, legacy)], env=env, capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertEqual(legacy.read_text(), 'MODIFIED_ACTIVE=1\n')
            self.assertEqual(rpmsave.read_text(), 'OLD_BACKUP=1\n')

    def test_mount_system_esp_validates_uuid_and_accepts_aurora_dir(self):
        helper = (ROOT / 'packages/update-aura/mount-system-esp.sh').read_text()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'bin').mkdir()
            mounts = root / 'mounts'
            (root / 'bin/mountpoint').write_text('#!/bin/sh\nexit 1\n')
            (root / 'bin/mount').write_text(f'#!/bin/sh\necho "$*" >> {mounts}\n')
            for tool in ('mountpoint', 'mount'):
                (root / 'bin' / tool).chmod(0o755)
            chosen = root / 'chosen'
            chosen.mkdir()
            (chosen / 'aurora,efi-system-partition').write_bytes(b'   \0')
            (chosen / 'asahi,efi-system-partition').write_bytes(b'12345678-1234-1234-1234-123456789abc\0')
            script = (
                helper.replace('/proc/device-tree/chosen', str(chosen))
                .replace('/boot/efi/.builder', str(root / 'boot/efi/.builder'))
                .replace('/boot/.builder', str(root / 'boot/.builder'))
                .replace('for bootmnt in /boot/efi /boot;', f'for bootmnt in {root / "boot/efi"} {root / "boot"};')
            )
            env = dict(os.environ, PATH=f'{root / "bin"}:{os.environ["PATH"]}')
            r = subprocess.run(['bash', '-ec', f'{script}\nmount_sys_esp {root / "mp"}'],
                               env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(mounts.read_text().strip(),
                             f'PARTUUID=12345678-1234-1234-1234-123456789abc {root / "mp"}')

            # Without DT properties, /boot/efi/aurora is recognized.
            (chosen / 'aurora,efi-system-partition').unlink()
            (chosen / 'asahi,efi-system-partition').unlink()
            (root / 'boot/efi/aurora').mkdir(parents=True)
            mounts.unlink()
            r = subprocess.run(['bash', '-ec', f'{script}\nmount_sys_esp {root / "mp"}'],
                               env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(mounts.read_text().strip(), f'--bind {root / "boot/efi"} {root / "mp"}')

    def test_update_aura_serializes_with_legacy_m1n1_lock(self):
        script = (ROOT / 'packages/update-aura/update-aura').read_text()
        start = script.index('mkdir -p /run/lock\n')
        end = script.index('# A package transaction that removes kernels')
        lock_block = script[start:end]
        self.assertIn('exec 9>/run/lock/update-aura.lock', lock_block)
        self.assertIn('exec 8>/run/lock/update-m1n1.lock', lock_block)

        with tempfile.TemporaryDirectory() as tmp:
            lock_dir = Path(tmp) / 'run/lock'
            probe = lock_block.replace('/run/lock', str(lock_dir)) + 'printf "ACQUIRED\\n"\n'
            r = subprocess.run(['bash', '-euo', 'pipefail', '-c', probe],
                               capture_output=True, text=True, timeout=5)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout.strip(), 'ACQUIRED')

            for held_name in ('update-aura.lock', 'update-m1n1.lock'):
                with self.subTest(held=held_name):
                    held_path = lock_dir / held_name
                    held_path.parent.mkdir(parents=True, exist_ok=True)
                    with open(held_path, 'wb') as fh:
                        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
                        try:
                            with self.assertRaises(subprocess.TimeoutExpired):
                                subprocess.run(['bash', '-euo', 'pipefail', '-c', probe],
                                               capture_output=True, text=True, timeout=0.3)
                        finally:
                            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


if __name__ == '__main__':
    unittest.main()
