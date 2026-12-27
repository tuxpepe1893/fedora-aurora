#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Entry points for the offline builder and its Meson/RPM wrappers.
set -euo pipefail
export LC_ALL=C
: "${J715_WORK:?set J715_WORK to the new sysroot work directory}"
work=$(realpath -e "$J715_WORK")
root=$work/sys
video=$work/video
triple=aarch64-redhat-linux-gnu
[[ $EUID != 0 && -f $work/arm.ini ]] || exit 1

inspect() {
    local lib=$root/usr/lib64
    "$work/native/usr/bin/qemu-aarch64-static" -L "$root" \
        -E LD_LIBRARY_PATH="$work/runtime/usr/lib64:$lib:$lib/pipewire-0.3/jack" \
        -E GST_REGISTRY_FORK=no -E GST_REGISTRY="$work/empty.registry" \
        -E GST_PLUGIN_PATH_1_0= -E GST_PLUGIN_SYSTEM_PATH_1_0= \
        "$work/inspector/usr/bin/gst-inspect-1.0" "$@"
}

case ${0##*/} in
    cross-clang|cross-clang++)
        cc=clang
        [[ $0 != *++ ]] || cc=clang++
        ld=(-fuse-ld=lld)
        for arg; do
            case $arg in -c|-E|-S|-fsyntax-only) ld=();; esac
        done
        exec "$cc" --target="$triple" --sysroot="$root" \
            --gcc-install-dir="$root/usr/lib/gcc/aarch64-redhat-linux/16" "${ld[@]}" "$@";;
    target-pkg-config)
        unset PKG_CONFIG_PATH
        export PKG_CONFIG_SYSROOT_DIR=$root
        export PKG_CONFIG_LIBDIR="$root/usr/lib64/pkgconfig:$root/usr/share/pkgconfig"
        exec pkg-config "$@";;
    gst-provides)
        while IFS= read -r so; do
            readelf -h "$so" | grep 'Machine:.*AArch64' >/dev/null
            inspect --plugin "$so" | grep -F "$so" >/dev/null
            inspect --print-plugin-auto-install-info --rpm "$so" | sed 's/$/()(64bit)/'
        done
        exit 0;;
    cross-meson)
        case $1 in
            setup) shift; exec meson setup --cross-file="$work/arm.ini" "$@";;
            test)
                # libva's complete offline suite is run on a separate native build.
                [[ $2 == -C && $J715_PACKAGE == libva-v4l2-request-avd ]]
                target=$3
                shift 3
                unset CC CXX CFLAGS CXXFLAGS LDFLAGS PKG_CONFIG_PATH
                native=$work/native-tests
                meson setup "$native" . --buildtype=debugoptimized --wrap-mode=nodownload \
                    --auto-features=enabled --prefix="$(rpm --eval '%{_prefix}')" \
                    --libdir="$(rpm --eval '%{_libdir}')" -Ddriverdir="$(rpm --eval '%{_libdir}')/dri" \
                    -Dstrip=false -Dcodec_h264=enabled -Dcodec_hevc=enabled \
                    -Dcodec_vp9=enabled -Dcodec_av1=enabled
                python3 - "$native" "$target" <<'PY'
import json, sys
from pathlib import Path

def names(build):
    tests = json.loads((Path(build) / 'meson-info/intro-tests.json').read_text())
    return sorted(t['name'] for t in tests)

a, b = map(names, sys.argv[1:])
if a != b or len(a) != 305:
    raise SystemExit("Unexpected libva test set")
PY
                ninja -j2 -C "$native"
                exec meson test -C "$native" "$@";;
        esac
        exec meson "$@";;
esac

here=$(dirname "$(realpath "$0")")
hardening="-O2 -g -Wall -Werror=format-security -D_FORTIFY_SOURCE=3 -D_GLIBCXX_ASSERTIONS"
hardening+=" -fstack-protector-strong -mbranch-protection=standard -fasynchronous-unwind-tables"
hardening+=" -fstack-clash-protection -fno-omit-frame-pointer -mno-omit-leaf-frame-pointer"
flags="--target=$triple $hardening"
case ${1:-} in
    audit) exec python3 "$here/audit.py" "$2" "$flags";;
    video) pkg=gstreamer1-plugins-base;;
    good) pkg=gstreamer1-plugins-good;;
    libva) pkg=libva-v4l2-request-avd;;
    *) echo "usage: cross.sh {video|good|libva} STAGE REPOS ARCHIVES" >&2; exit 2;;
esac
export J715_PACKAGE=$pkg
top=$work/$pkg
if [[ $1 == video ]]; then top=$work/rpmbuild; fi
python3 "$here/media.py" "$3" "$4" --verify "$2"
mkdir "$top"
cp -R "$2/$pkg/SOURCES" "$2/$pkg/SPECS" "$top/"
spec=$top/SPECS/$pkg.spec
common=(--target aarch64 --nodeps --noclean --define "_topdir $top" --define "_builddir $top/BUILD")
if [[ $1 == video ]]; then
    rpmbuild -bp "${common[@]}" "$spec"
    src=("$top"/BUILD/*-build/gst-plugins-base-1.28.10)
    build=$work/b-target
    meson setup "$build" "${src[0]}" --cross-file="$work/arm.ini" --wrap-mode=nodownload \
        --prefix="$(rpm --eval '%{_prefix}')" --libdir="$(rpm --eval '%{_libdir}')" \
        --auto-features=disabled -Dorc=enabled -Dgl=disabled -Dtests=disabled \
        -Dexamples=disabled -Ddoc=disabled -Dbuildtype=release
    lib=$(ninja -C "$build" -t targets all | awk '/libgstvideo-1.0.so.*: c_LINKER/{sub(/:.*/, ""); print}')
    [[ -n $lib ]]
    ninja -C "$build" -j2 "$lib"
    readelf -h "$build/$lib" | grep 'Machine:.*AArch64'
    mkdir -p "$video"/{lib,include/gst/video}
    cp "$build/$lib" "$video/lib/libgstvideo-1.0.so.0"
    ln -s libgstvideo-1.0.so.0 "$video/lib/libgstvideo-1.0.so"
    cp "${src[0]}"/gst-libs/gst/video/*.h "$build"/gst-libs/gst/video/*.h "$video/include/gst/video/"
    cp "$video"/include/gst/video/{video-format.h,video-enumtypes.h} "$root/usr/include/gstreamer-1.0/gst/video/"
    cp "$video/lib/libgstvideo-1.0.so.0" "$root/usr/lib64/libgstvideo-1.0.so.0"
    exit 0
fi

mapping="-fmacro-prefix-map=$work=$(rpm --eval '%{_prefix}')/src/media"
export CFLAGS="-O2 -g $mapping ${hardening#-O2 -g }"
export LDFLAGS="-Wl,-z,relro,--as-needed,-z,pack-relative-relocs,-z,now,--build-id=sha1"
if [[ $1 == good ]]; then
    test -f "$video/lib/libgstvideo-1.0.so.0"
    CFLAGS="-I$video/include $CFLAGS"
    LDFLAGS="-L$video/lib $LDFLAGS"
fi
export CXXFLAGS=$CFLAGS OBJCOPY=aarch64-linux-gnu-objcopy READELF=aarch64-linux-gnu-readelf
rc=$(rpm --eval '%{_rpmconfigdir}')/redhat/rpmrc
rpmbuild --rcfile "$rc:$work/target.rpmrc" -bb "${common[@]}" \
    --define "j715_optflags $flags" --define "_buildhost media.fedora.invalid" \
    --define "_smp_build_ncpus 2" --define "__meson $work/cross-meson" \
    --define "__strip $(command -v llvm-strip)" --define "__objcopy $(command -v llvm-objcopy)" \
    --define "__gstreamer1_provides $work/gst-provides" --define '__meson_verbose 0' "$spec"
for rpm in "$top"/RPMS/aarch64/*.rpm; do
    [[ $(rpm -qp --qf '%{ARCH} %{OPTFLAGS}' "$rpm") == "aarch64 $flags" ]]
done
