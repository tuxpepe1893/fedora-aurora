#!/usr/bin/bash
set -euo pipefail
cd "$1"
test "$(git rev-parse HEAD)" = 89ea24387ee1e63b73be2b9dfd64ab9241aee460
test -z "$(git status --porcelain)"
export PYTHONDONTWRITEBYTECODE=1
cd tests
python3 -m unittest -v test_whole_disk.{ProductName,StartupMarkers,EncryptedRoot,J715PreflightScript}
