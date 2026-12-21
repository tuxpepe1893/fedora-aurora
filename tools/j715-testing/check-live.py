#!/usr/bin/python3
# SPDX-License-Identifier: MIT
"""Read back the released package index, using only the key pinned in this tree."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import urllib.request

HERE = Path(__file__).resolve().parent
ORIGIN = 'https://j715-fedora-testing.tatikashvilid.workers.dev'
PREFIX = 'fedora/45/aarch64/repodata/'
KEY = 'RPM-GPG-KEY-j715-testing'


def fetch(path):
    request = urllib.request.Request(ORIGIN + '/' + path, headers={'User-Agent': 'J715-feed-check/1'})
    with urllib.request.urlopen(request, timeout=30) as response:
        data = response.read(2**20)
        if len(data) >= 2**20 or response.url != request.full_url:
            raise ValueError('unexpected size or redirect for ' + path)
        return data


def check_release(read=fetch):
    # During a deployment an edge can still serve the previous index. Bind
    # the manifest checks to the same bytes whose signatures were checked.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        ring = root / 'trusted.gpg'
        subprocess.run(['gpg', '--batch', '--dearmor', '-o', ring, HERE / KEY], check=True)
        for name in ['SHA256SUMS', PREFIX + 'repomd.xml']:
            p = root / Path(name).name
            p.write_bytes(read(name))
            sig = p.with_suffix(p.suffix + '.asc')
            sig.write_bytes(read(name + '.asc'))
            subprocess.run(['gpgv', '--keyring', ring, sig, p], check=True)
        sums = (root / 'SHA256SUMS').read_bytes()
        if sums != (HERE / 'release.sha256').read_bytes():
            raise ValueError('live manifest differs from reviewed publication')
        hashes = {line.split('  ')[1]: line.split('  ')[0] for line in sums.decode().splitlines()}
        for name in [KEY, 'j715-testing.repo', 'upstream.json', PREFIX + 'repomd.xml']:
            if name == PREFIX + 'repomd.xml':
                data = (root / 'repomd.xml').read_bytes()
            else:
                data = read(name)
            if hashlib.sha256(data).hexdigest() != hashes[name]:
                raise ValueError('unexpected release file: ' + name)
            if name == KEY and data != (HERE / KEY).read_bytes():
                raise ValueError('unexpected public key')
            if name == 'upstream.json':
                if json.loads(data)['packages'] != json.loads((HERE / 'baseline.json').read_bytes())['packages']:
                    raise ValueError('active packages do not match the monitored inputs')
        print('Verified signed live repository', hashlib.sha256(sums).hexdigest())


if __name__ == '__main__':
    check_release()
