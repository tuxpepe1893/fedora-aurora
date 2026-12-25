"""kernel-install-repair finishes the kernels an older updater left without a
boot entry, newest last, and leaves everything else alone."""

import fcntl
import gzip
import os
import shutil
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path(os.environ.get('AURORA_REPAIR_HELPER', ROOT / 'packages/update-aura/kernel-install-repair'))
OWN_TID = '200'


class KernelInstallRepairTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.entries = self.root / 'boot/loader/entries'
        self.modules = self.root / 'modules'
        self.bin = self.root / 'bin'
        for path in (self.entries, self.modules, self.bin):
            path.mkdir(parents=True)
        self.log = self.root / 'kernel-install.log'
        self.kernels = []
        self.stub('kernel-install', f'echo "$@" >> {self.log}\n')
        self.machine_id = self.root / 'machine-id'
        self.grubenv = self.root / 'grubenv'
        self.stub('grub2-editenv', f'''[ "$1" = - ] || exit 1
case "$2" in
list) [ ! -e {self.grubenv} ] || cat {self.grubenv} ;;
set) key=${{3%%=*}}; {{ grep -v "^$key=" {self.grubenv}; echo "$3"; }} > {self.grubenv}.new; mv {self.grubenv}.new {self.grubenv} ;;
esac
''')

    def stub(self, name, body):
        path = self.bin / name
        path.write_text('#!/bin/sh\n' + body)
        path.chmod(0o755)

    def kernel(self, krel, tid='100', entry=False, image=True):
        self.kernels.append((tid, krel))
        if image:
            (self.modules / krel).mkdir()
            (self.modules / krel / 'vmlinuz').write_bytes(b'image')
        if entry:
            (self.entries / f'abc-{krel}.conf').write_text(f'title Aurora\nversion {krel}\n')

    def run_repair(self, installed=True, args=(), locked=0, returncode=0, removed=(), rpm_cases='', **env):
        """Run the repair; `locked` queries fail on the rpm lock before one succeeds.

        `rpm_cases` are shell case branches that answer a query before the usual ones do."""
        rows = '\n'.join(f'{tid} /usr/lib/modules/{krel}/{name}' for tid, krel in self.kernels
                         for name in ('config', 'vmlinuz', 'dtb/apple/t8112-j473.dtb'))
        probes = self.root / 'probes'
        marker = self.root / 'repair-pending'
        marker.touch()
        removed_cases = '\n'.join(f'*/usr/lib/modules/{k}/vmlinuz*) exit 1 ;;' for k in removed)
        self.stub('rpm', f'''case "$*" in
{rpm_cases}
*"--quiet rpm"*) echo x >> {probes}; [ "$(wc -l < {probes})" -gt {locked} ] || {{ echo "error: can't create transaction lock on /var/lib/rpm/.rpm.lock (Resource temporarily unavailable)" >&2; exit 1; }} ;;
*update-aura*) echo {OWN_TID} ;;
{removed_cases}
*"--whatprovides /usr/lib/modules/"*) exit 0 ;;
*kernel-aurora-core*) {'printf "%s\\n" "' + rows + '"' if installed else 'echo "package kernel-aurora-core is not installed"; exit 1'} ;;
esac
''')
        env = {**os.environ, 'PATH': f'{self.bin}:{os.environ["PATH"]}',
               'AURORA_BLS_ENTRIES': str(self.entries), 'AURORA_MODULES_DIR': str(self.modules),
               'AURORA_RPM_WAIT_STEP': '0', 'AURORA_REPAIR_MARKER': str(marker),
               'AURORA_RPM_LOCK': str(self.root / '.rpm.lock'),
               'AURORA_MACHINE_ID': str(self.machine_id), **env}
        done = subprocess.run(['sh', str(SCRIPT), *args], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, returncode, done.stderr)
        self.stderr = done.stderr
        self.probes = len(probes.read_text().splitlines()) if probes.exists() else 0
        self.marker_left = marker.exists()
        return self.log.read_text().splitlines() if self.log.exists() else []

    def test_kernels_newer_than_the_booted_one_are_finished_newest_last(self):
        # A J493: 7.3.0-20 boots, -26 and -27 were refused, -18 is older.
        self.kernel('7.3.0-27.fc45.aurora.aarch64')
        self.kernel('7.3.0-18.fc45.aurora.aarch64')
        self.kernel('7.3.0-20.fc45.aurora.aarch64', entry=True)
        self.kernel('7.3.0-26.fc45.aurora.aarch64')
        modules = self.modules
        self.assertEqual(self.run_repair(), [
            f'add 7.3.0-26.fc45.aurora.aarch64 {modules}/7.3.0-26.fc45.aurora.aarch64/vmlinuz',
            f'add 7.3.0-27.fc45.aurora.aarch64 {modules}/7.3.0-27.fc45.aurora.aarch64/vmlinuz',
        ])

    def test_the_shared_kernel_follows_the_last_fedora_built_one(self):
        self.kernel('7.3.0-80.fc45.aurora.aarch64', entry=True)
        self.kernel('7.4.0-aurora2')
        self.kernel('7.4.0-aurora10')
        self.assertEqual(self.run_repair(), [
            f'add 7.4.0-aurora2 {self.modules}/7.4.0-aurora2/vmlinuz',
            f'add 7.4.0-aurora10 {self.modules}/7.4.0-aurora10/vmlinuz',
        ])

    def test_an_entry_with_a_wider_version_separator_counts(self):
        # Fedora's stock BLS entries pad the key: "version    <krel>". Such an
        # entry is the kernel's boot entry; it is not added again.
        self.kernel('7.3.0-53.fc45.aurora.aarch64')
        (self.entries / 'abc-7.3.0-53.fc45.aurora.aarch64.conf').write_text(
            'title Aurora\nversion    7.3.0-53.fc45.aurora.aarch64\n')
        self.kernel('7.3.0-52.fc45.aurora.aarch64')
        (self.entries / 'abc-7.3.0-52.fc45.aurora.aarch64.conf').write_text(
            'title Aurora\nversion\t7.3.0-52.fc45.aurora.aarch64 \n')
        self.assertEqual(self.run_repair(), [])

    def test_entries_are_read_without_awk(self):
        # update-aura does not require gawk: the scan must work on a root
        # with only the tools the spec pulls in (no awk on PATH at all).
        tools = self.root / 'tools'
        tools.mkdir()
        for tool in ('sh', 'sort', 'tail', 'cut', 'rm', 'wc', 'sleep', 'cat', 'stat', 'flock'):
            found = shutil.which(tool)
            if found:
                (tools / tool).symlink_to(found)
        self.kernel('7.3.0-53.fc45.aurora.aarch64')
        (self.entries / 'abc-7.3.0-53.fc45.aurora.aarch64.conf').write_text(
            'title Aurora\nversion    7.3.0-53.fc45.aurora.aarch64')
        (self.entries / 'dangling.conf').symlink_to(self.root / 'missing.conf')
        self.kernel('7.3.0-54.fc45.aurora.aarch64')
        self.assertEqual(self.run_repair(PATH=f'{self.bin}:{tools}'), [
            f'add 7.3.0-54.fc45.aurora.aarch64 {self.modules}/7.3.0-54.fc45.aurora.aarch64/vmlinuz'])

    def test_a_version_that_only_starts_the_same_is_no_entry(self):
        self.kernel('7.3.0-53.fc45.aurora.aarch64')
        (self.entries / 'abc-x.conf').write_text('version 7.3.0-53.fc45.aurora.aarch64.debug\n')
        self.assertEqual(self.run_repair(), [
            f'add 7.3.0-53.fc45.aurora.aarch64 {self.modules}/7.3.0-53.fc45.aurora.aarch64/vmlinuz'])

    def test_an_older_kernel_without_an_entry_does_not_take_the_default(self):
        self.kernel('7.3.0-26.fc45.aurora.aarch64')
        self.kernel('7.3.0-28.fc45.aurora.aarch64', entry=True)
        self.assertEqual(self.run_repair(), [])

    def test_a_kernel_from_this_transaction_is_left_to_its_own_posttrans(self):
        self.kernel('7.3.0-20.fc45.aurora.aarch64', entry=True)
        self.kernel('7.3.0-28.fc45.aurora.aarch64', tid=OWN_TID)
        self.assertEqual(self.run_repair(), [])

    def test_after_the_transaction_its_own_unfinished_kernel_is_finished(self):
        # 7.3 to 7.4 brings the kernel and this package together. If the
        # kernel's %posttrans failed or never ran, nothing else adds it.
        self.kernel('7.3.0-86.fc45.aurora.aarch64', entry=True)
        self.kernel('7.4.0-aurora3', tid=OWN_TID)
        self.assertEqual(self.run_repair(args=['--after-transaction']), [
            f'add 7.4.0-aurora3 {self.modules}/7.4.0-aurora3/vmlinuz'])

    def test_after_the_transaction_a_kernel_with_an_entry_is_not_added_again(self):
        self.kernel('7.4.0-aurora3', tid=OWN_TID, entry=True)
        self.assertEqual(self.run_repair(args=['--after-transaction']), [])

    def hold_rpm_lock(self):
        """Lock the file as rpm does. Queries still succeed meanwhile, as with rpm 6."""
        if '--fcntl' not in subprocess.run(['flock', '--help'], capture_output=True, text=True).stdout:
            self.skipTest('flock has no --fcntl here')
        lock = open(self.root / '.rpm.lock', 'w')
        self.addCleanup(lock.close)
        fcntl.lockf(lock, fcntl.LOCK_EX)
        return lock

    def test_a_running_transaction_is_waited_for_although_queries_succeed(self):
        self.hold_rpm_lock()
        self.kernel('7.4.0-aurora2', tid=OWN_TID)
        self.assertEqual(self.run_repair(args=['--after-transaction'], returncode=1,
                                         AURORA_RPM_WAIT_SECONDS='2', AURORA_RPM_WAIT_STEP='1'), [])
        self.assertTrue(self.marker_left)

    def test_a_kernel_its_own_posttrans_finishes_meanwhile_is_not_added_again(self):
        lock = self.hold_rpm_lock()
        self.kernel('7.4.0-aurora2', tid=OWN_TID)

        def posttrans():
            time.sleep(1)
            (self.entries / 'abc-7.4.0-aurora2.conf').write_text('title Aurora\nversion 7.4.0-aurora2\n')
            lock.close()
        thread = threading.Thread(target=posttrans)
        thread.start()
        self.addCleanup(thread.join)
        self.assertEqual(self.run_repair(args=['--after-transaction'], AURORA_RPM_WAIT_STEP='1',
                                         AURORA_RPM_WAIT_SECONDS='20'), [])
        self.assertFalse(self.marker_left)

    def test_a_kernel_without_its_image_is_skipped(self):
        self.kernel('7.3.0-20.fc45.aurora.aarch64', entry=True)
        self.kernel('7.3.0-27.fc45.aurora.aarch64', image=False)
        self.assertEqual(self.run_repair(), [])

    def test_without_aurora_kernels_nothing_runs(self):
        self.assertEqual(self.run_repair(installed=False), [])
        self.assertFalse(self.marker_left)

    def test_after_the_transaction_it_waits_for_the_rpm_lock(self):
        # Started by %posttrans through systemd: dnf still holds the lock.
        self.kernel('7.3.0-20.fc45.aurora.aarch64', entry=True)
        self.kernel('7.3.0-27.fc45.aurora.aarch64')
        modules = self.modules
        self.assertEqual(self.run_repair(args=['--after-transaction'], locked=3), [
            f'add 7.3.0-27.fc45.aurora.aarch64 {modules}/7.3.0-27.fc45.aurora.aarch64/vmlinuz',
        ])
        # Four while waiting, one after it, one right before the add.
        self.assertEqual(self.probes, 6)
        self.assertFalse(self.marker_left)

    def test_a_lock_that_never_clears_fails_the_unit_and_repairs_nothing(self):
        self.kernel('7.3.0-20.fc45.aurora.aarch64', entry=True)
        self.kernel('7.3.0-27.fc45.aurora.aarch64')
        self.assertEqual(self.run_repair(args=['--after-transaction'], locked=10**6, returncode=1,
                                         AURORA_RPM_WAIT_SECONDS='2', AURORA_RPM_WAIT_STEP='1'), [])
        self.assertTrue(self.marker_left)

    def test_run_in_the_transaction_it_keeps_the_repair_due_for_the_boot(self):
        # Without systemd (an image build) %posttrans runs it directly: it doesn't wait.
        self.kernel('7.3.0-20.fc45.aurora.aarch64', entry=True)
        self.kernel('7.3.0-27.fc45.aurora.aarch64')
        self.assertEqual(self.run_repair(locked=5), [])
        self.assertEqual(self.probes, 1)
        self.assertTrue(self.marker_left)

    def test_a_kernel_removed_before_its_turn_is_skipped(self):
        self.kernel('7.3.0-20.fc45.aurora.aarch64', entry=True)
        self.kernel('7.3.0-26.fc45.aurora.aarch64')
        self.kernel('7.3.0-27.fc45.aurora.aarch64')
        modules = self.modules
        self.assertEqual(self.run_repair(removed=('7.3.0-26.fc45.aurora.aarch64',)), [
            f'add 7.3.0-27.fc45.aurora.aarch64 {modules}/7.3.0-27.fc45.aurora.aarch64/vmlinuz',
        ])
        self.assertFalse(self.marker_left)

    def test_rpm_lock_collision_mid_repair_keeps_marker(self):
        self.kernel('7.3.0-20.fc45.aurora.aarch64', entry=True)
        self.kernel('7.3.0-27.fc45.aurora.aarch64')
        rows = '\n'.join(f'{tid} /usr/lib/modules/{krel}/{name}' for tid, krel in self.kernels
                         for name in ('config', 'vmlinuz', 'dtb/apple/t8112-j473.dtb'))
        marker = self.root / 'repair-pending'
        marker.touch()
        lock_flag = self.root / 'locked-now'
        self.stub('rpm', f'''case "$*" in
*"--quiet rpm"*) [ ! -f {lock_flag} ] ;;
*update-aura*) echo {OWN_TID} ;;
*"--whatprovides /usr/lib/modules/"*) touch {lock_flag}; exit 1 ;;
*kernel-aurora-core*) printf "%s\\n" "{rows}" ;;
esac
''')
        env = {**os.environ, 'PATH': f'{self.bin}:{os.environ["PATH"]}',
               'AURORA_BLS_ENTRIES': str(self.entries), 'AURORA_MODULES_DIR': str(self.modules),
               'AURORA_REPAIR_MARKER': str(marker)}
        done = subprocess.run(['sh', str(SCRIPT)], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(self.log.exists())
        self.assertTrue(marker.exists())

    def test_failed_add_leaves_an_entry_before_dracut_writes_the_image(self):
        krel = '7.3.0-59.fc44.aurora.aarch64'
        self.kernel('7.3.0-58.fc44.aurora.aarch64', entry=True)
        self.kernel(krel)
        entry = self.entries / f'abc-{krel}.conf'
        image = self.root / 'boot' / f'initramfs-{krel}.img'
        bls = f'version    {krel}\nlinux /vmlinuz-{krel}\ninitrd /{image.name}\n'
        self.stub('kernel-install', f'echo "$@" >> {self.log}\ncat >{entry} <<EOF\n{bls}EOF\nexit 1\n')
        self.assertEqual(len(self.run_repair(args=['--after-transaction'], returncode=1)), 1)
        self.assertTrue(self.marker_left)
        self.log.unlink()
        # An existing entry is never rewritten, even on the service retry.
        self.stub('lsinitrd', 'test "$1" = -m && test "$(cat "$2")" = complete\n')
        for state in ('missing', 'directory', 'empty', 'one-byte', 'partial', 'ready'):
            with self.subTest(state=state):
                if state == 'directory':
                    image.mkdir()
                elif state == 'empty':
                    image.rmdir()
                    image.touch()
                elif state == 'one-byte':
                    image.write_bytes(b'x')
                elif state == 'partial':
                    image.write_bytes(b'partial')
                elif state == 'ready':
                    image.write_bytes(b'complete')
                self.assertEqual(self.run_repair(args=['--after-transaction'],
                                                returncode=int(state != 'ready')), [])
                self.assertEqual(self.marker_left, state != 'ready')
                self.assertEqual(entry.read_text(), bls)

    @unittest.skipUnless(shutil.which('lsinitrd') and shutil.which('cpio'), 'requires dracut and cpio')
    def test_truncated_compressed_image_keeps_repair_pending(self):
        krel = '7.3.0-59.fc44.aurora.aarch64'
        self.kernel(krel, entry=True)
        image = self.root / 'boot' / f'initramfs-{krel}.img'
        (self.entries / f'abc-{krel}.conf').write_text(f'version {krel}\ninitrd /{image.name}\n')
        (self.root / 'init').write_bytes(b'init')
        archive = subprocess.run(['cpio', '--quiet', '-o', '-H', 'newc'], cwd=self.root,
                                 input=b'init\n', stdout=subprocess.PIPE, check=True).stdout
        complete = gzip.compress(archive)
        # The last cut leaves a readable cpio trailer but no complete gzip footer.
        for data in (complete[:1], complete[:len(complete) // 2], complete[:-1], complete):
            with self.subTest(length=len(data)):
                image.write_bytes(data)
                self.assertEqual(self.run_repair(args=['--after-transaction'],
                                                returncode=int(data != complete)), [])
                self.assertEqual(self.marker_left, data != complete)

    def test_inline_repair_keeps_pending_without_failing_the_rpm(self):
        krel = '7.3.0-59.fc44.aurora.aarch64'
        self.kernel(krel, tid=OWN_TID)
        (self.entries / 'new.conf').write_text(
            f'initrd\t/boot/initramfs-{krel}.img\nversion {krel}')
        self.assertEqual(self.run_repair(), [])
        self.assertTrue(self.marker_left)

        image = self.root / 'boot' / f'initramfs-{krel}.img'
        image.write_bytes(b'x')
        self.stub('lsinitrd', 'exit 1\n')
        self.assertEqual(self.run_repair(), [])
        self.assertTrue(self.marker_left)

    def test_older_missing_image_and_custom_initrd_do_not_block_repair(self):
        old, new = '7.3.0-58.fc44.aurora.aarch64', '7.3.0-59.fc44.aurora.aarch64'
        self.kernel(old)
        self.kernel(new)
        (self.entries / 'old.conf').write_text(f'version {old}\ninitrd /initramfs-{old}.img\ninitrd /initramfs-{new}.img\n')
        (self.entries / 'new.conf').write_text(f'version {new}\ninitrd /custom.img\n')
        self.assertEqual(self.run_repair(args=['--after-transaction']), [])
        self.assertFalse(self.marker_left)

    def test_entryless_repair_preserves_existing_dracut_outputs(self):
        krel = '7.3.0-59.fc44.aurora.aarch64'
        self.kernel('7.3.0-58.fc44.aurora.aarch64', entry=True)
        self.kernel(krel)
        image = self.root / 'boot' / f'initramfs-{krel}.img'
        temporary = image.with_suffix('.img.tmp')
        for path in (image, temporary):
            for state in ('empty', 'partial', 'dangling'):
                with self.subTest(path=path.name, state=state):
                    if state == 'dangling':
                        path.symlink_to('missing')
                    else:
                        contents = b'' if state == 'empty' else b'partial'
                        path.write_bytes(contents)
                    before = path.lstat()
                    try:
                        self.assertEqual(self.run_repair(args=['--after-transaction'], returncode=1), [])
                        self.assertTrue(self.marker_left)
                        self.assertEqual(self.run_repair(), [])
                        self.assertTrue(self.marker_left)
                        # Probing a dangling symlink can update its access time.
                        after = path.lstat()
                        for field in ('st_dev', 'st_ino', 'st_mode', 'st_nlink', 'st_uid',
                                      'st_gid', 'st_size', 'st_mtime_ns', 'st_ctime_ns'):
                            self.assertEqual(getattr(after, field), getattr(before, field), field)
                        if state == 'dangling':
                            self.assertEqual(os.readlink(path), 'missing')
                        else:
                            self.assertEqual(path.read_bytes(), contents)
                    finally:
                        path.unlink(missing_ok=True)
                        self.log.unlink(missing_ok=True)
        self.assertEqual(self.run_repair(args=['--after-transaction']),
                         [f'add {krel} {self.modules}/{krel}/vmlinuz'])
        self.assertFalse(self.marker_left)

    def test_blocked_repair_does_not_advance_to_a_newer_default(self):
        krel = '7.3.0-59.fc44.aurora.aarch64'
        self.kernel(krel)
        self.kernel('7.3.0-60.fc44.aurora.aarch64')
        image = self.root / 'boot' / f'initramfs-{krel}.img'
        image.write_bytes(b'original')
        image.with_suffix('.img.tmp').write_bytes(b'interrupted')
        self.assertEqual(self.run_repair(), [])
        self.assertTrue(self.marker_left)
        self.assertEqual(image.read_bytes(), b'original')
        self.assertEqual(image.with_suffix('.img.tmp').read_bytes(), b'interrupted')

    def test_a_failed_kernel_install_does_not_fail_the_transaction(self):
        self.stub('kernel-install', f'echo "$@" >> {self.log}\nexit 1\n')
        self.kernel('7.3.0-20.fc45.aurora.aarch64', entry=True)
        self.kernel('7.3.0-27.fc45.aurora.aarch64')
        self.assertEqual(len(self.run_repair()), 1)
        self.assertTrue(self.marker_left)

    def test_a_failed_lookup_is_not_taken_for_no_kernels(self):
        # rpm prints "not installed" and exits 1 also when it cannot read its database.
        self.kernel('7.3.0-20.fc45.aurora.aarch64', entry=True)
        self.kernel('7.3.0-27.fc45.aurora.aarch64')
        broken = self.root / 'broken'
        cases = f'''"-q kernel-aurora-core") touch {broken}; echo "package kernel-aurora-core is not installed"; exit 1 ;;
*"--quiet rpm"*) [ ! -e {broken} ] || exit 1; exit 0 ;;'''
        for args, returncode in ((['--after-transaction'], 1), ([], 0)):
            with self.subTest(args=args):
                broken.unlink(missing_ok=True)
                self.assertEqual(self.run_repair(args=args, returncode=returncode, rpm_cases=cases), [])
                self.assertTrue(self.marker_left)

    def test_an_incomplete_kernel_list_keeps_the_repair_due(self):
        old, new = '7.3.0-20.fc45.aurora.aarch64', '7.3.0-27.fc45.aurora.aarch64'
        self.kernel(old, entry=True)
        self.kernel(new)
        first = f'echo "100 /usr/lib/modules/{old}/vmlinuz"'
        for name, answer in (('failed at once', 'exit 1'), ('failed half way', f'{first}; exit 1'),
                             ('empty', 'exit 0'), ('no image', f'echo "100 /usr/lib/modules/{old}/config"; exit 0')):
            for args, returncode in ((['--after-transaction'], 1), ([], 0)):
                with self.subTest(name, args=args):
                    self.assertEqual(self.run_repair(args=args, returncode=returncode,
                                                     rpm_cases=f'*--qf*kernel-aurora-core) {answer} ;;'), [])
                    self.assertTrue(self.marker_left)

    def test_an_update_during_the_repair_keeps_its_own_repair_due(self):
        # systemd drops the second update's start request while the unit still runs.
        krel = '7.3.0-27.fc45.aurora.aarch64'
        self.kernel('7.3.0-20.fc45.aurora.aarch64', entry=True)
        self.kernel(krel)
        marker = self.root / 'repair-pending'
        entry = self.entries / f'abc-{krel}.conf'
        self.stub('kernel-install', f'''echo "$@" >> {self.log}
echo "version {krel}" > {entry}
touch -d '2001-02-03 04:05:06' {marker}
''')
        self.assertEqual(len(self.run_repair(args=['--after-transaction'])), 1)
        self.assertTrue(self.marker_left)
        self.assertEqual(len(self.run_repair(args=['--after-transaction'])), 1)
        self.assertFalse(self.marker_left)

    def test_an_update_during_the_wait_keeps_its_own_repair_due(self):
        # The waiting script is the older update's: a repair new in the later one has not run.
        marker = self.root / 'repair-pending'
        self.stub('sleep', f"touch -d '2001-02-03 04:05:06' {marker}\n")
        self.kernel('7.3.0-20.fc45.aurora.aarch64', entry=True)
        self.assertEqual(self.run_repair(args=['--after-transaction'], locked=1), [])
        self.assertTrue(self.marker_left)

    def test_an_update_while_no_kernel_is_installed_keeps_its_repair_due(self):
        marker = self.root / 'repair-pending'
        cases = f'''"-q kernel-aurora-core") touch -d '2001-02-03 04:05:06' {marker}; exit 1 ;;'''
        self.assertEqual(self.run_repair(installed=False, rpm_cases=cases), [])
        self.assertTrue(self.marker_left)

    def test_the_marker_is_removed_under_the_lock_that_sets_it(self):
        held = self.root / 'held'
        self.stub('rm', f'''flock -n {self.root} true || touch {held}
exec {shutil.which('rm')} "$@"
''')
        self.kernel('7.3.0-20.fc45.aurora.aarch64', entry=True)
        self.assertEqual(self.run_repair(), [])
        self.assertFalse(self.marker_left)
        self.assertTrue(held.exists())

    IMAGE_ID = '0' * 31 + '1'
    MAC_ID = 'f' * 31 + '2'

    def image_entry(self, krel, owner=None):
        path = self.entries / f'{owner or self.IMAGE_ID}-{krel}.conf'
        path.write_text(f'title Aurora\nversion {krel}\nlinux /vmlinuz-{krel}\n')
        return path

    def entry_names(self):
        return sorted(path.name for path in self.entries.iterdir())

    def test_an_image_entry_takes_the_machine_id_of_this_mac(self):
        # The image's kernel entry has the build's machine ID, so GRUB sorts it
        # apart from later kernels and kernel-install never removes it.
        self.machine_id.write_text(self.MAC_ID + '\n')
        for krel in ('7.3.0-78.fc45.aurora.aarch64', '7.3.0-80.fc45.aurora.aarch64'):
            self.kernel(krel)
        old = self.image_entry('7.3.0-78.fc45.aurora.aarch64')
        body = old.read_bytes()
        self.image_entry('7.3.0-80.fc45.aurora.aarch64', self.MAC_ID)
        self.grubenv.write_text(f'saved_entry={self.MAC_ID}-7.3.0-80.fc45.aurora.aarch64\nboot_success=1\n')
        env = self.grubenv.read_text()
        self.assertEqual(self.run_repair(), [])
        self.assertEqual(self.entry_names(), [f'{self.MAC_ID}-7.3.0-78.fc45.aurora.aarch64.conf',
                                              f'{self.MAC_ID}-7.3.0-80.fc45.aurora.aarch64.conf'])
        self.assertEqual((self.entries / self.entry_names()[0]).read_bytes(), body)
        self.assertEqual(self.grubenv.read_text(), env)
        self.assertFalse(self.marker_left)

        # Nothing is left to do the next time.
        before = self.entry_names()
        self.run_repair()
        self.assertEqual(self.entry_names(), before)
        self.assertEqual(self.stderr, '')

    def test_the_saved_default_and_one_shot_entry_follow_the_rename(self):
        self.machine_id.write_text(self.MAC_ID + '\n')
        krel = '7.4.0-aurora1'
        self.kernel(krel)
        self.image_entry(krel)
        self.grubenv.write_text(f'menu_auto_hide=1\nsaved_entry={self.IMAGE_ID}-{krel}\nnext_entry={self.IMAGE_ID}-{krel}\n')
        self.run_repair()
        self.assertEqual(self.entry_names(), [f'{self.MAC_ID}-{krel}.conf'])
        self.assertEqual(sorted(self.grubenv.read_text().splitlines()), [
            'menu_auto_hide=1', f'next_entry={self.MAC_ID}-{krel}', f'saved_entry={self.MAC_ID}-{krel}'])

    def test_a_rename_that_was_interrupted_is_finished(self):
        self.machine_id.write_text(self.MAC_ID + '\n')
        krel = '7.3.0-78.fc45.aurora.aarch64'
        self.kernel(krel)
        old = self.image_entry(krel)
        os.link(old, self.entries / f'{self.MAC_ID}-{krel}.conf')
        self.grubenv.write_text(f'saved_entry={self.IMAGE_ID}-{krel}\n')
        self.run_repair()
        self.assertEqual(self.entry_names(), [f'{self.MAC_ID}-{krel}.conf'])
        self.assertEqual(self.grubenv.read_text(), f'saved_entry={self.MAC_ID}-{krel}\n')

    def test_other_entries_keep_their_names(self):
        self.machine_id.write_text(self.MAC_ID + '\n')
        both = '7.3.0-80.fc45.aurora.aarch64'
        self.kernel(both)
        self.image_entry(both)                      # this kernel already has an entry of this Mac
        self.image_entry(both, self.MAC_ID)
        self.image_entry('7.3.0-53.fc45.aurora.aarch64')   # not installed
        self.image_entry('0-rescue')
        custom = '7.3.0-78.fc45.aurora.aarch64'     # its only entry has a name of the user's own
        self.kernel(custom)
        self.image_entry(custom, 'custom')
        before = self.entry_names()
        self.run_repair()
        self.assertEqual(self.entry_names(), before)

    def test_without_a_final_machine_id_no_entry_is_renamed(self):
        self.kernel('7.3.0-80.fc45.aurora.aarch64')
        self.image_entry('7.3.0-80.fc45.aurora.aarch64')
        before = self.entry_names()
        for value in (None, '', 'uninitialized\n'):
            with self.subTest(machine_id=value):
                if value is not None:
                    self.machine_id.write_text(value)
                self.run_repair()
                self.assertEqual(self.entry_names(), before)

    def test_a_link_to_the_old_name_is_left_alone(self):
        # Following the link would remove the file that it points to.
        self.machine_id.write_text(self.MAC_ID + '\n')
        krel = '7.3.0-78.fc45.aurora.aarch64'
        self.kernel(krel)
        old = self.image_entry(krel)
        (self.entries / f'{self.MAC_ID}-{krel}.conf').symlink_to(old.name)
        before = self.entry_names()
        self.run_repair()
        self.assertEqual(self.entry_names(), before)
        self.assertTrue(old.is_file())

    def test_a_saved_default_that_cannot_be_read_keeps_the_old_entry(self):
        self.machine_id.write_text(self.MAC_ID + '\n')
        krel = '7.3.0-78.fc45.aurora.aarch64'
        self.kernel(krel)
        old = self.image_entry(krel)
        self.stub('grub2-editenv', 'exit 1\n')
        self.run_repair(args=('--after-transaction',), returncode=1)
        self.assertTrue(old.exists())
        self.assertTrue(self.marker_left)

    def test_a_saved_default_that_cannot_be_written_keeps_the_old_entry(self):
        self.machine_id.write_text(self.MAC_ID + '\n')
        krel = '7.3.0-78.fc45.aurora.aarch64'
        self.kernel(krel)
        old = self.image_entry(krel)
        self.stub('grub2-editenv', f'[ "$2" = list ] && echo saved_entry={self.IMAGE_ID}-{krel}\n')
        self.run_repair(args=('--after-transaction',), returncode=1)
        self.assertTrue(old.exists())
        self.assertTrue(self.marker_left)

if __name__ == '__main__':
    unittest.main()
