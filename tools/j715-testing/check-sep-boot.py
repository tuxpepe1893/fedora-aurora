#!/usr/bin/python3 -I
# SPDX-License-Identifier: MIT
"""Check a committed, direct-UKI owner boot. Never change policy or ask for a key."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

BOOT = Path('/boot')
EFI = 'efi/EFI/BOOT/BOOTAA64.EFI'
CONF = Path('/etc/aurora-sep/fde.conf')
PLUGIN = Path('/usr/lib64/cryptsetup/libcryptsetup-token-aurora-sep.so')
MEASUREMENTS = Path('/sys/firmware/aurora/boot_security/measurements')
PREFLIGHT = ('/usr/bin/aurora-secboot', 'stage2', 'preflight', '--json')


class Blocked(Exception):
    pass


def need(condition, message):
    if not condition:
        raise Blocked(message)


def run(*args):
    # In particular, never inherit a test configuration for SEP or the ESP.
    return subprocess.run(args, env={'LC_ALL': 'C', 'PATH': '/usr/bin:/usr/sbin'},
                          cwd='/', stdin=subprocess.DEVNULL, capture_output=True,
                          check=True, timeout=120).stdout


def unique(pairs):
    result = dict(pairs)
    need(len(result) == len(pairs), 'duplicate evidence field')
    return result


def check_report(data):
    report = json.loads(data, object_pairs_hook=unique)
    need(isinstance(report, dict) and report.get('status') == 'passed'
         and report.get('issues') == [] and report.get('committed') is True
         and report.get('chain_state') == 'verified' and report.get('advisory') == '0'
         and report.get('sep_chain_eligible') is True, 'owner boot preflight failed')
    for role in ('active', 'fallback'):
        image = report.get(role)
        need(isinstance(image, dict) and image.get('payloads_enforced') is True
             and image.get('uki_verified') is True, role + ' image failed verification')


def strict_policy(config):
    lines = config.split(b'\n')
    # The C reader uses a 512-byte line buffer. Reject ambiguous or split lines.
    need(b'\0' not in config and all(len(line) < 511 for line in lines), 'ambiguous SEP policy')
    settings = [line.split(b'=', 1)[1].strip() for line in lines
                if b'=' in line and line.split(b'=', 1)[0].strip() == b'boot-chain']
    need(settings == [b'require'], 'expected a single require policy')


def snapshot(source, dest, limit):
    need(source.is_file() and not source.is_symlink(), 'missing or indirect boot file')
    with source.open('rb') as stream:
        contents = stream.read(limit + 1)
    need(0 < len(contents) <= limit, 'unexpected boot file size')
    dest.write_bytes(contents)
    return hashlib.sha256(contents).hexdigest()


def inspect(uki, initrd, release, config, plugin):
    sections = json.loads(run('/usr/bin/ukify', '--json=short', 'inspect', uki),
                          object_pairs_hook=unique)
    need(isinstance(sections, dict) and '_profiles' not in sections, 'expected a single UKI profile')
    uname = sections.get('.uname')
    need(isinstance(uname, dict) and uname.get('text') == release, 'unexpected UKI kernel')
    data = sections.get('.initrd')
    digest = snapshot(BOOT / ('initramfs-' + release + '.img'), initrd, 256 << 20)
    need(isinstance(data, dict) and data.get('sha256') == digest
         and data.get('size') == initrd.stat().st_size, 'UKI and boot initramfs differ')
    # Inspect only the bytes that matched the measured, signed image.
    modules = set(run('/usr/bin/lsinitrd', '-m', initrd).split())
    need({b'aurora-sep', b'crypt', b'aurora-root'} <= modules, 'missing early unlock module')
    for path, contents in ((CONF, config), (PLUGIN, plugin)):
        embedded = run('/usr/bin/lsinitrd', '-f', str(path.relative_to('/')), initrd)
        need(embedded == contents and contents, 'installed and embedded SEP files differ')


def check(release):
    need(re.fullmatch(r'[a-zA-Z0-9._+-]+', release), 'unexpected kernel release')
    check_report(run(*PREFLIGHT))
    lines = [line.split() for line in MEASUREMENTS.read_text().splitlines()
             if 'efi-image' in line.split()]
    config, plugin = CONF.read_bytes(), PLUGIN.read_bytes()
    strict_policy(config)
    with tempfile.TemporaryDirectory(dir='/run', prefix='j715-check-') as directory:
        uki = Path(directory) / 'boot.efi'
        digest = snapshot(BOOT / EFI, uki, 256 << 20)
        need(lines == [['u-boot', 'enforce', 'efi-image', 'verified', digest]],
             'the running EFI measurement does not identify this loader')
        inspect(uki, Path(directory) / 'initrd.img', release, config, plugin)
    state = run('/usr/bin/aurora-sep-fde', 'boot-chain').splitlines()
    need(len(state) == 3 and state[0] == b'boot chain: verified'
         and state[1].startswith(b'boot-chain = require:')
         and state[2] == b'require can be switched on here: yes', 'live SEP policy check failed')
    # This helper returns zero even when the early evidence is absent or stale.
    result = run('/usr/libexec/aurora-sep-initrd-check')
    need(result.strip() == b'aurora-sep: the initramfs key store copy matches /var/lib',
         'early SEP key store evidence missing or stale')
    check_report(run(*PREFLIGHT))
    need(config == CONF.read_bytes() and plugin == PLUGIN.read_bytes(), 'SEP files changed during check')
    with (BOOT / EFI).open('rb') as loader:
        need(hashlib.file_digest(loader, 'sha256').hexdigest() == digest, 'loader changed during check')


def main():
    try:
        need(os.geteuid() == 0 and len(sys.argv) == 1, 'run as root without arguments')
        check(os.uname().release)
    except Blocked as error:
        print('Blocked.', error, file=sys.stderr)
        return 1
    except (OSError, ValueError, subprocess.SubprocessError):
        # Keep local configuration, command lines and subprocess output private.
        print('Blocked. Could not verify all evidence. Check Stage 2 preflight and local tools.',
              file=sys.stderr)
        return 1
    print('Passed. The measured signed image and live SEP policy both require verified boot.')
    print('This does not establish how the disk unlocked, root integrity or recoverability.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
