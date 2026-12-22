%global glib2_version 2.70
%global colord_version 1.4.5
%global geocode_glib_version 3.26.3
%global gnome_desktop_version 4.0
%global gsettings_desktop_schemas_version 46~beta
%global gtk4_version 4.0
%global geoclue_version 2.3.1
%global xfixes_version 6.0

%global systemd_units org.gnome.SettingsDaemon.A11ySettings.service org.gnome.SettingsDaemon.Color.service org.gnome.SettingsDaemon.Datetime.service org.gnome.SettingsDaemon.Housekeeping.service org.gnome.SettingsDaemon.Keyboard.service org.gnome.SettingsDaemon.MediaKeys.service org.gnome.SettingsDaemon.Power.service org.gnome.SettingsDaemon.PrintNotifications.service org.gnome.SettingsDaemon.Rfkill.service org.gnome.SettingsDaemon.ScreensaverProxy.service org.gnome.SettingsDaemon.Sharing.service org.gnome.SettingsDaemon.Smartcard.service org.gnome.SettingsDaemon.Sound.service org.gnome.SettingsDaemon.UsbProtection.service org.gnome.SettingsDaemon.Wwan.service org.gnome.SettingsDaemon.XSettings.service

Name:           gnome-settings-daemon
Version:        51.1
Release:        1%{?dist}.aurora5
Summary:        The daemon sharing settings from GNOME to GTK+/KDE applications

License:        GPL-2.0-or-later AND LGPL-2.1-or-later
URL:            https://gitlab.gnome.org/GNOME/gnome-settings-daemon
Source0:        https://download.gnome.org/sources/%{name}/%{gnome_major_version}/%{name}-%{gnome_tarball_version}.tar.xz

# Aurora: ambient white point (colour plugin), on by default when a colour sensor is present
Patch0:         0001-color-ambient-white-point.patch
# Aurora: normalize ambient brightness baseline to neutral 50% (fixes reboot ratchet & 0% floor)
Patch1:         0002-power-Normalize-ambient-brightness-to-neutral-50-percent.patch
Patch2:         0003-power-Use-logarithmic-lux-curve-for-ambient-brightness.patch

# gsetting overrides for RHEL in general
Source1:    	org.gnome.settings-daemon.plugins.housekeeping.gschema.override

# gsetting overrides for the "Server with GUI" installation
Source100:    	org.gnome.settings-daemon.plugins.power.gschema.override

%gnome_check_version

BuildRequires:  dbus-daemon
BuildRequires:  gcc
BuildRequires:  gettext
BuildRequires:  meson >= 0.64.0
BuildRequires:  perl-interpreter
BuildRequires:  systemd-rpm-macros
BuildRequires:  pkgconfig(alsa)
BuildRequires:  pkgconfig(colord) >= %{colord_version}
BuildRequires:  pkgconfig(cups)
BuildRequires:  pkgconfig(fontconfig)
BuildRequires:  pkgconfig(gck-2)
BuildRequires:  pkgconfig(gcr-4)
BuildRequires:  pkgconfig(geoclue-2.0) >= %{geoclue_version}
BuildRequires:  pkgconfig(geocode-glib-2.0) >= %{geocode_glib_version}
BuildRequires:  pkgconfig(glib-2.0) >= %{glib2_version}
BuildRequires:  pkgconfig(gnome-desktop-4) >= %{gnome_desktop_version}
BuildRequires:  pkgconfig(gsettings-desktop-schemas) >= %{gsettings_desktop_schemas_version}
BuildRequires:  pkgconfig(gtk4) >= %{gtk4_version}
BuildRequires:  pkgconfig(gudev-1.0)
BuildRequires:  pkgconfig(gweather4)
BuildRequires:  pkgconfig(lcms2) >= 2.2
BuildRequires:  pkgconfig(libcanberra-gtk3)
BuildRequires:  pkgconfig(libgeoclue-2.0)
BuildRequires:  pkgconfig(libnm)
BuildRequires:  pkgconfig(libnotify)
BuildRequires:  pkgconfig(libpulse)
BuildRequires:  pkgconfig(libpulse-mainloop-glib)
BuildRequires:  pkgconfig(librsvg-2.0)
BuildRequires:  pkgconfig(mm-glib)
BuildRequires:  pkgconfig(nss)
BuildRequires:  pkgconfig(polkit-gobject-1)
BuildRequires:  pkgconfig(upower-glib)
BuildRequires:  pkgconfig(x11)
BuildRequires:  pkgconfig(xfixes) >= %{xfixes_version}
BuildRequires:  pkgconfig(xi)
BuildRequires:  pkgconfig(wayland-client)

Requires: colord >= %{colord_version}
Requires: iio-sensor-proxy
Requires: geoclue2 >= %{geoclue_version}
Requires: geocode-glib2%{?_isa} >= %{geocode_glib_version}
Requires: glib2%{?_isa} >= %{glib2_version}
Requires: gnome-desktop4%{?_isa} >= %{gnome_desktop_version}
Requires: gsettings-desktop-schemas%{?_isa} >= %{gsettings_desktop_schemas_version}
Requires: gtk4%{?_isa} >= %{gtk4_version}
Requires: libgweather4%{?_isa}

%description
A daemon to share settings from GNOME to other applications. It also
handles global keybindings, as well as a number of desktop-wide settings.

%package        devel
Summary:        Development files for %{name}
Requires:       %{name}%{?_isa} = %{version}-%{release}

%description    devel
The %{name}-devel package contains libraries and header files for
developing applications that use %{name}.

%if 0%{?rhel}
%package    	server-defaults
Summary:    	Workstation settings overrides for Server with GUI
Requires:   	%{name} = %{version}-%{release}

BuildArch:      noarch

# handle the transition from archful to noarch
Obsoletes:      %{name}-server-defaults < 48.1

%description	server-defaults
The {%name}-server-defaults package contains gsettings schema overrides
for the default behavior of Workstation in the Server with GUI product.
%endif

%prep
%autosetup -p1 -n %{name}-%{gnome_tarball_version}

%build
%meson
%meson_build

%check
%meson_test gcm-self-test ambient-policy ambient-service

%install
%meson_install

%if 0%{?rhel}
cp %{SOURCE1} %{SOURCE100} $RPM_BUILD_ROOT%{_datadir}/glib-2.0/schemas
%endif

%find_lang %{name} --with-gnome

%post
%systemd_user_post %{systemd_units}

%preun
%systemd_user_preun %{systemd_units}

%files -f %{name}.lang
%license COPYING COPYING.LIB
%doc AUTHORS NEWS README

# list daemons explicitly, so we notice if one goes missing
# some of these don't have a separate gschema
%{_libexecdir}/gsd-datetime

%{_libexecdir}/gsd-housekeeping
%{_datadir}/glib-2.0/schemas/org.gnome.settings-daemon.plugins.housekeeping.gschema.xml
%if 0%{?rhel}
%{_datadir}/glib-2.0/schemas/org.gnome.settings-daemon.plugins.housekeeping.gschema.override
%endif

%{_libexecdir}/gsd-keyboard

%{_libexecdir}/gsd-media-keys
%{_datadir}/glib-2.0/schemas/org.gnome.settings-daemon.plugins.media-keys.gschema.xml

%{_libexecdir}/gsd-power
%{_datadir}/glib-2.0/schemas/org.gnome.settings-daemon.plugins.power.gschema.xml

%{_libexecdir}/gsd-print-notifications
%{_libexecdir}/gsd-printer

%{_libexecdir}/gsd-rfkill

%{_libexecdir}/gsd-screensaver-proxy

%{_libexecdir}/gsd-smartcard

%{_libexecdir}/gsd-sound

%{_libexecdir}/gsd-usb-protection

%{_datadir}/glib-2.0/schemas/org.gnome.settings-daemon.peripherals.gschema.xml
%{_datadir}/glib-2.0/schemas/org.gnome.settings-daemon.peripherals.wacom.gschema.xml
%{_datadir}/glib-2.0/schemas/org.gnome.settings-daemon.global-shortcuts.gschema.xml

%{_libexecdir}/gsd-xsettings
%{_datadir}/glib-2.0/schemas/org.gnome.settings-daemon.plugins.xsettings.gschema.xml

%{_libexecdir}/gsd-a11y-settings

%{_libexecdir}/gsd-color
%{_datadir}/glib-2.0/schemas/org.gnome.settings-daemon.plugins.color.gschema.xml

%{_libexecdir}/gsd-sharing
%{_datadir}/glib-2.0/schemas/org.gnome.settings-daemon.plugins.sharing.gschema.xml

%{_libexecdir}/gsd-wwan
%{_datadir}/glib-2.0/schemas/org.gnome.settings-daemon.plugins.wwan.gschema.xml

%dir %{_libdir}/gnome-settings-daemon-%{gnome_major_version}
%{_libdir}/gnome-settings-daemon-%{gnome_major_version}/libgsd.so

%{_sysconfdir}/xdg/Xwayland-session.d/00-xrdb
%{_userunitdir}/gnome-session-x11-services-ready.target.wants/
%{_userunitdir}/gnome-session-x11-services.target.wants/
%{lua: for service in string.gmatch(rpm.expand('%{systemd_units}'), "[^%s]+") do print(rpm.expand('%{_userunitdir}/')..service..'\n') end}
%{_userunitdir}/*.target
%{_udevrulesdir}/61-gnome-settings-daemon-rfkill.rules
%{_datadir}/gnome-settings-daemon/
%{_datadir}/GConf/gsettings/gnome-settings-daemon.convert

%{_datadir}/glib-2.0/schemas/org.gnome.settings-daemon.enums.xml
%{_datadir}/glib-2.0/schemas/org.gnome.settings-daemon.plugins.gschema.xml

%files devel
%{_includedir}/gnome-settings-daemon-%{gnome_major_version}
%{_libdir}/pkgconfig/gnome-settings-daemon.pc

%if 0%{?rhel}
%files server-defaults
%{_datadir}/glib-2.0/schemas/org.gnome.settings-daemon.plugins.power.gschema.override
%endif

%changelog
* Mon Dec 21 2026 Ryan Murray <81541646+RyanTheTide@users.noreply.github.com> - 51.1-1.aurora5
- Rebuild with no functional change, so the repository also carries the source
  package for this build.

* Sat Dec 05 2026 Ryan Murray <ryan@aurorasilicon.org> - 51.1-1.aurora4
- Enable ambient white point by default and claim the light sensor only when
  an IIO in_colortemp_input channel is present.
- Run ambient-service-test against a single GTestDBus instance to avoid
  cross-test system-bus teardown races.

* Wed Dec 02 2026 Ryan Murray <ryan@aurorasilicon.org> - 51.1-1.aurora3
- Map lux ambient-light readings through a perceptual logarithmic curve in
  gsd-power (0/10/100/500/2000 lux -> 27/41/65/84/100%) centered at 50%
  neutral bias, including 0 lux dark-room dimming.

* Wed Nov 25 2026 Ryan Murray <ryan@aurorasilicon.org> - 51.1-1.aurora2
- Normalize power plugin ambient brightness baseline to neutral 50% (factor
  2.0) and reset the accumulator on re-normalization so constant room light
  does not ratchet brightness across reboots or floor the 0% slider.

* Wed Nov 11 2026 Ryan Murray <ryan@aurorasilicon.org> - 51.1-1.aurora1
- Fedora 45: rebase the opt-in ambient white point onto GNOME 51.1
  (51 already names the compiled test schemas target, so that hunk is gone)
- Earlier history is in Fedora dist-git rpms/gnome-settings-daemon (f45, 7f6b531)

