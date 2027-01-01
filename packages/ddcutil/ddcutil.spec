%bcond_without build_lib

Name:       ddcutil
Version:    3.0.2
Release:    2%{?dist}.aurora
Summary:    Query and update monitor settings
License:    GPL-2.0-or-later
URL:        http://www.ddcutil.com
Source0:    https://github.com/rockowitz/ddcutil/archive/v%{version}/%{name}-%{version}.tar.gz
Patch0:     0001-ignore-pasemi-smbus.patch
Patch1:     0002-dp-ddc-symlink-busno.patch

ExcludeArch:    s390 s390x

BuildRequires:      automake
BuildRequires:      autoconf
BuildRequires:      libtool
BuildRequires:      gcc
BuildRequires:      make
BuildRequires:      pkgconfig(glib-2.0)   >= 2.64
BuildRequires:      pkgconfig(libusb-1.0) >= 1.0.15
BuildRequires:      pkgconfig(systemd)
BuildRequires:      pkgconfig(libudev)
BuildRequires:      pkgconfig(xrandr)
BuildRequires:      pkgconfig(libdrm) >= 2.4.67
BuildRequires:      pkgconfig(libkmod)
BuildRequires:      pkgconfig(libacl)
BuildRequires:      pkgconfig(jansson) >= 2.0
BuildRequires:      pkgconfig(dbus-1)

Requires:   hwdata
Requires:   i2c-tools >= 4.0

Recommends: /usr/bin/lsusb
Recommends: /usr/bin/modprobe
Recommends: pkg-config
Recommends: /usr/bin/lscpu
Recommends: /usr/bin/lsb_release
Recommends: xrandr

%description
Query and change monitor settings using DDC/CI and USB.

%if %{with build_lib}
%package -n libddcutil
Summary:        Shared library to query and update monitor settings

%description -n libddcutil
Shared library version of ddcutil, exposing a C API.

%package -n libddcutil-devel
Summary:        Development files for libddcutil
License:        GPL-2.0-or-later AND BSD-3-Clause
Requires:       libddcutil%{?_isa} = %{version}-%{release}
Requires:       cmake-filesystem%{?_isa}

%description -n libddcutil-devel
Development files for libddcutil
%endif

%prep
%autosetup -p1

%build
NOCONFIGURE=1 ./autogen.sh
%configure \
%if %{with build_lib}
    --enable-lib=yes
%else
    --enable-lib=no
%endif
%make_build

%install
%make_install

%files
%doc AUTHORS NEWS.md README.md CHANGELOG.md
%license COPYING
%{_bindir}/%{name}
%{_datadir}/%{name}
%{_mandir}/man1/%{name}.1.*
%{_udevrulesdir}/60-ddcutil-i2c.rules
%{_modulesloaddir}/ddcutil.conf

%if %{with build_lib}
%files -n libddcutil
%doc AUTHORS NEWS.md README.md CHANGELOG.md
%license COPYING
%{_libdir}/lib%{name}.so.5*

%files -n libddcutil-devel
%{_libdir}/lib%{name}.so
%{_includedir}/%{name}*.h
%{_libdir}/cmake/%{name}
%{_libdir}/pkgconfig/%{name}.pc
%endif

%changelog
* Wed Dec 30 2026 Dj <dj@aurorasilicon.org> - 3.0.2-2.aurora
- Resolve Apple Silicon (appledrm) DisplayPort connector i2c_busno from the
  ddc/ symlink in get_connector_bus_numbers() when no drm_dp_aux* directory
  is present, allowing disconnected DP connectors to be matched and skipped.

* Mon Dec 14 2026 Dj <dj@aurorasilicon.org> - 3.0.2-1.aurora
- Ignore Apple Silicon internal PA Semi SMBus adapters (i2c-apple) in
  ignorable_i2c_device_sysfs_name() to prevent libddcutil / KDE PowerDevil
  from stalling 3.1s retrying root-only internal SMBus nodes and aborting
  DDC initialization on external displays.
