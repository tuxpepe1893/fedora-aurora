#!/usr/bin/bash
set -euo pipefail
umask 022
F=915454c88be0c7686c0016825c235dc549c3da29
I=89ea24387ee1e63b73be2b9dfd64ab9241aee460
B=f22cebd89385fe8723f115e67258d985f208fa46
T=$(cd "$(dirname "$0")" && pwd)
R=$(cd "$T/../.." && pwd)
U=$(realpath "$1")
D=$(realpath -m "$2")
test "$(git -C "$R" rev-parse HEAD)" = "$F"
test "$(git -C "$R" rev-parse HEAD^{tree})" = ff5e3d35d76de9d54653e982ea6c40f26373c5ab
test "$(git -C "$U" rev-parse "$I^{tree}")" = cd339942a891642392575c0f53788bbf502a02b8
test "$(git -C "$U" rev-parse "$B^{tree}")" = 1a98f72a6f5928d7f06e79cd1bd5f829a2a2391f
git -C "$U" merge-base --is-ancestor "$B" "$I"
mkdir "$D"
mkdir "$D"/{SOURCES,SPECS}
while read -r name path; do
  git -C "$U" cat-file blob "$I:$path" > "$D/SOURCES/$name"
done < "$T/files"
cp "$T/aurora-whole-disk.spec" "$D/SPECS/"
(cd "$D" && sha256sum -c "$T/manifest.sha256")
export SOURCE_DATE_EPOCH=1798372563
touch -d @$SOURCE_DATE_EPOCH "$D"/{SOURCES,SPECS}/*
mkdir "$D/tmp"
rpmbuild -ba --define "_tmppath $D/tmp" --define "_topdir $D" --define "_buildhost j715.invalid" \
 --define "use_source_date_epoch_as_buildtime 1" --define "clamp_mtime_to_source_date_epoch 1" \
 "$D/SPECS/aurora-whole-disk.spec"
