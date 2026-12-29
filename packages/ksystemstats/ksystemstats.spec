ExcludeArch: %{ix86}

Name:    ksystemstats
Version: 6.8.4
%if 0%{?fedora} >= 45
Release: 4%{?dist}.aurora
%else
Release: 3%{?dist}.aurora
%endif
Summary: KSystemStats is a daemon that collects statistics about the running system.

License: BSD-2-Clause AND BSD-3-Clause AND CC0-1.0 AND GPL-2.0-only AND GPL-3.0-only AND (GPL-2.0-only OR GPL-3.0-only)
URL:     https://invent.kde.org/plasma/%{name}

Source0: https://download.kde.org/%{stable_kf6}/plasma/%{version}/%{name}-%{version}.tar.xz
Patch0:  0001-apple-silicon-gpu-cpu-sensors.patch

BuildRequires: gcc-c++
BuildRequires: cmake
%if 0%{?fedora} >= 45
BuildRequires: qt6-qtbase-devel >= 6.12
%else
BuildRequires: qt6-qtbase-devel
%endif
BuildRequires: libksysguard-devel

BuildRequires: kf6-rpm-macros
BuildRequires: systemd-rpm-macros
BuildRequires: extra-cmake-modules
BuildRequires: cmake(KF6Config)
BuildRequires: cmake(KF6CoreAddons)
BuildRequires: cmake(KF6Crash)
BuildRequires: cmake(KF6DBusAddons)
BuildRequires: cmake(KF6DocTools)
BuildRequires: cmake(KF6I18n)
BuildRequires: cmake(KF6IconThemes)
BuildRequires: cmake(KF6ItemViews)
BuildRequires: cmake(KF6KIO)
BuildRequires: cmake(KF6NewStuff)
BuildRequires: cmake(KF6Notifications)
BuildRequires: cmake(KF6Solid)
BuildRequires: cmake(KF6WindowSystem)
BuildRequires: cmake(KF6NetworkManagerQt)

BuildRequires: cmake(Qt6Widgets)

BuildRequires: libnl3-devel
BuildRequires: lm_sensors-devel
BuildRequires: systemd-devel
BuildRequires: pkgconfig(libpcap)
BuildRequires: libdrm-devel

%description
KSystemStats is a daemon that collects statistics about the running system.

%package devel
Summary:  Developer files for %{name}
Requires: %{name}%{?_isa} = %{version}-%{release}
%description devel
%{summary}.

%prep
%autosetup -p1 -n %{name}-%{version}

%build
%cmake_kf6
%cmake_build

%install
%cmake_install
%find_lang ksystemstats_plugins

%files -f ksystemstats_plugins.lang
%doc README.md
%license LICENSES/*
%{_kf6_bindir}/ksystemstats
%{_kf6_bindir}/kstatsviewer
%{_datadir}/dbus-1/services/org.kde.ksystemstats1.service
%{_userunitdir}/plasma-ksystemstats.service
%{_qt6_plugindir}/ksystemstats/
%{_kf6_datadir}/qlogging-categories6/ksystemstats.categories
%caps(cap_perfmon=ep) %{_libexecdir}/ksystemstats_intel_helper
%caps(cap_perfmon=ep) %{_libexecdir}/ksystemstats_xe_helper

%changelog
* Sun Dec 27 2026 Nick <nekreshen@yandex.ru> - 6.8.4-4.aurora
- Name the M5, M6 and M3 Ultra GPUs (6.8.4-3.fc44.aurora on Fedora 44,
  6.8.4-4.fc45.aurora on Fedora 45).

* Sat Dec 19 2026 DjDeveloperr <hey@djdev.me> - 6.8.4-3.aurora
- Match the M3+ drm_aurora platform driver in LinuxBackend alongside aurora
  and asahi (6.8.4-2.fc44.aurora on Fedora 44, 6.8.4-3.fc45.aurora on Fedora 45).

* Mon Dec 14 2026 Dj <dj@aurorasilicon.org> - 6.8.4-1.aurora
- Package ksystemstats 6.8.4 with Apple Silicon AGX GPU (usage, VRAM,
  frequency, temperature, power via agx_stats, gpu_memory, and macsmc_hwmon)
  and Apple Silicon CPU temperature sensor support (macsmc_hwmon / apple_pmp).
