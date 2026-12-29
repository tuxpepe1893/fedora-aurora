# Do not export a second set of system library providers for ART's private ABI.
%global runtime %{_libdir}/android-translation-layer
%global __provides_exclude_from ^%{runtime}/.*
%global __requires_exclude ^lib(unwind[.]so[(]|(android|androidfw|art|art-compiler|art-dexlayout|artbase|artpalette|backtrace|base|cutils|dexfile|log|nativebridge|nativehelper|openjdkjvm|profile|sigchain|translation_layer_main|utils|ziparchive|dl_bio|c_bio|pthread_bio|stdc\\+\\+_bio)\\.so(\\.[0-9]+)*\\().*$
%global commit 2db81583224fa23503ef38ada9dcc25340a5652a
%global art 381138f574985b593eaaa64ad5660cfc4040d4b4
%global bionic 764bd6c823fb1270dd1f19f4d23570fc7e4c7e43

Name: android-translation-layer
Version: 0.20261212git2db8158
Release: 1%{?dist}.aurora
Summary: Run trusted Android apps with native Linux graphics and GTK
License: GPL-3.0-only AND (GPL-2.0-only WITH Classpath-exception-2.0) AND Apache-2.0 AND BSD-3-Clause AND BSD-2-Clause AND ISC AND MIT
URL: https://gitlab.com/android_translation_layer/android_translation_layer
ExclusiveArch: aarch64
Source0: android_translation_layer-%{commit}.tar.gz
Source1: art_standalone-%{art}.tar.gz
Source2: bionic_translation-%{bionic}.tar.gz
Source3: vixl-8.0.0.tar.gz
Source4: wolfssl-5.9.6-stable.tar.gz
Source5: asm-9.8.jar
Source6: asm-tree-9.8.jar
Source7: java-getopt-1.0.13.jar
NoSource: 5
NoSource: 6
NoSource: 7
Source8: android-translation-layer
Source9: android-translation-layer.desktop
Source10: build-atl
Source11: check-atl
Source12: test-launcher
Source13: vixl.mk
Source14: README.aurora
Patch0: egl-back-buffer.patch

BuildRequires: patch add-determinism linkdupes autoconf automake perl-threads-shared libtool make gcc gcc-c++ java-25-openjdk-devel
BuildRequires: meson ninja-build python3 zip unzip valgrind-devel desktop-file-utils
BuildRequires: pkgconf-pkg-config glib2-devel libcap-devel libicu-devel libbsd-devel
BuildRequires: libunwind-devel libpng-devel expat-devel openssl-devel xz-devel zlib-devel
BuildRequires: lz4-devel elfutils-libelf-devel alsa-lib-devel libdrm-devel libglvnd-devel
BuildRequires: vulkan-headers vulkan-loader-devel wayland-protocols-devel openxr-devel
BuildRequires: gtk4-devel gtk4-layer-shell-devel libportal-devel libsecret-devel
BuildRequires: libgudev-devel sqlite-devel speech-dispatcher-devel webkitgtk6.0-devel
BuildRequires: libavcodec-free-devel libswscale-free-devel
Requires: aurora-userpages zenity
Requires: libglvnd-gles vulkan-loader

%description
Android Translation Layer runs supported APKs as native processes. The private
ART runtime and Android ELF loader use Aurora's 4 KiB process pages. Only open
trusted apps. They can access your files with your normal user permissions.

%prep
%setup -q -c -a 1 -a 2 -a 3 -a 4
patch -d android_translation_layer-%{commit} -Np1 < %{PATCH0}
for file in %{SOURCE5} %{SOURCE6} %{SOURCE7} %{SOURCE8} %{SOURCE9} %{SOURCE10} %{SOURCE11} %{SOURCE12} %{SOURCE13} %{SOURCE14}; do
    ln -s "$file" .
done

%build
# Fedora's RPM RPATH checker recognizes $ORIGIN without braces.
sed -i 's/{ORIGIN}/ORIGIN/g' art_standalone-%{art}/Makefile
export JAVA_HOME=%{_jvmdir}/java-25-openjdk
bash build-atl %{runtime} %{_smp_build_ncpus}

%check
bash check-atl %{runtime}

%install
mkdir -p %{buildroot}
tar -C image -cf - usr | tar -C %{buildroot} -xf -

%files
%{_bindir}/android-translation-layer
%{runtime}/
%{_datadir}/applications/android-translation-layer.desktop
%{_datadir}/atl/
%{_datadir}/bionic_translation/
%doc %{_datadir}/doc/android-translation-layer/
%license %{_datadir}/licenses/android-translation-layer/

%changelog
* Sun Dec 27 2026 DjDeveloperr <hey@djdev.me> - 0.20261212git2db8158-1
- Package Android Translation Layer with its private ARM64 runtime.
