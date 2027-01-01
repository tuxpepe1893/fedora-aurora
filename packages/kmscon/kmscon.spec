# Fedora dist-git f45 2b09dd47b348, for both releases; only the notch patch is added.
Name:           kmscon
Version:        10.1.3
Release:        3%{?dist}.aurora2
Summary:        Linux KMS/DRM based virtual Console Emulator
# MIT for the source code, and OFL-1.1 for the unifont font.
License:        MIT and OFL-1.1
URL:            https://github.com/kmscon/kmscon/
Source:         %{url}/archive/v%{version}/%{name}-%{version}.tar.gz
BuildRequires:  check-devel
BuildRequires:  docbook-style-xsl
BuildRequires:  gcc
BuildRequires:  google-noto-sans-mono-fonts
BuildRequires:  libtsm-devel >= 4.8.0
BuildRequires:  meson
BuildRequires:  ncurses
BuildRequires:  pkg-config
BuildRequires:  systemd-rpm-macros
BuildRequires:  xsltproc
BuildRequires:  xz
BuildRequires:  pkgconfig(dbus-1)
BuildRequires:  pkgconfig(egl)
BuildRequires:  pkgconfig(fontconfig) >= 2.16.0
BuildRequires:  pkgconfig(freetype2)
BuildRequires:  pkgconfig(gbm)
BuildRequires:  pkgconfig(glesv2)
BuildRequires:  pkgconfig(libdrm)
BuildRequires:  pkgconfig(libudev) >= 172
BuildRequires:  pkgconfig(pango)
BuildRequires:  pkgconfig(pangoft2)
BuildRequires:  pkgconfig(systemd)
BuildRequires:  pkgconfig(xkbcommon) >= 0.5.0
BuildRequires:  pkgconfig(zlib)
Recommends:     (kmscon-freetype if freetype)

Patch1: 0001-freetype-disable-fontconfig-home-cache.patch
# Text consoles stay below the camera notch.
Patch2: 0002-video-keep-text-out-from-behind-the-notch.patch
# Propagate display_swap() errors and allow DPMS_UNKNOWN connectors to flip.
Patch3: 0003-video-propagate-display_swap-errors-and-allow-DPMS_UNKNOWN.patch
# Support 10-bit XRGB2101010 framebuffers in drm2d and set opaque X bits.
Patch4: 0004-drm2d-support-10-bit-XRGB2101010-framebuffers.patch
# Exit non-zero if no display becomes available so OnFailure=getty@%i triggers.
Patch5: 0005-seat-exit-non-zero-when-no-display-becomes-available.patch

%description
Kmscon is a simple terminal emulator based on linux kernel mode setting (KMS).
It is an attempt to replace the in-kernel VT implementation with a userspace
console.

%package pango
Summary: This adds pango support to kmscon
Requires: %{name}%{?_isa} = %{version}-%{release}

%description pango
This package provide the pango plugin to kmscon
mod-pango.so

%package freetype
Summary: This adds freetype support to kmscon
Requires: %{name}%{?_isa} = %{version}-%{release}
# Prefer to install the default monospace font for kmscon to use
Recommends: default-fonts-core-mono

%description freetype
This package provide the freetype plugin to kmscon
mod-freetype.so

%package gl
Summary: This adds opengl support to kmscon
Requires: %{name}%{?_isa} = %{version}-%{release}

%description gl
This package provides 2 plugins for kmscon:
mod-drm3d.so
mod-gltex.so

%prep
%autosetup -p1

%conf
%meson -Dvideo_fbdev=disabled -Dlibseat=disabled

%build
%meson_build

%install
%meson_install

%check
%meson_test

%post
%systemd_post kmscon.service
%systemd_post kmsconvt@.service

%preun
%systemd_preun kmscon.service
%systemd_preun kmsconvt@.service

%postun
%systemd_postun kmscon.service
%systemd_postun kmsconvt@.service

%files
%license COPYING
%{_bindir}/%{name}
%{_bindir}/kmscon-launch-gui
%{_libdir}/kmscon/mod-unifont.so
%{_libdir}/kmscon/mod-psf.so
%{_mandir}/man1/kmscon.1*
%{_mandir}/man5/kmscon.conf.5*
%{_unitdir}/kmscon.service
%{_unitdir}/kmsconvt@.service
%config /etc/kmscon/kmscon.conf.example
%{_datadir}/terminfo/k/kmscon

%files pango
%{_libdir}/kmscon/mod-pango.so

%files freetype
%{_libdir}/kmscon/mod-freetype.so

%files gl
%{_libdir}/kmscon/mod-drm3d.so
%{_libdir}/kmscon/mod-gltex.so

%changelog
* Thu Dec 31 2026 Ryan Murray <ryan@aurorasilicon.org> - 10.1.3-3.aurora2
- Propagate display_swap() return codes and allow DPMS_UNKNOWN connectors to flip.
- Add 10-bit XRGB2101010 support (and opaque X bits) in drm2d.
- Exit non-zero if no display comes up on the seat so OnFailure=getty@%i works.

* Wed Dec 23 2026 Ryan Murray <ryan@aurorasilicon.org> - 10.1.3-3.aurora1
- Fedora's 10.1.3-3, with text consoles kept below the camera notch.
