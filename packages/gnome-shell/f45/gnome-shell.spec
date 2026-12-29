%if 0%{?rhel}
%global portal_helper 0
%else
%global portal_helper 1
%endif

%define eds_version 3.62.1-2
%define glib2_version 2.86.0
%define gjs_version 1.87.1
%define gtk4_version 4.0.0
%define mutter_version 51.0
%define polkit_version 0.100
%define gsettings_desktop_schemas_version 50~alpha
%define gnome_desktop_version 44.0-7
%define pipewire_version 0.3.49

# runtime dependency
%define adwaita_version 1.5.0
%define ibus_version 1.5.2
%define gnome_bluetooth_version 1:42.3
%define gstreamer_version 1.4.5
%define gnome_settings_daemon_version 3.37.1

Name:           gnome-shell
Version:        51.2
Release:        1%{?dist}.aurora4
Summary:        Window management and application launching for GNOME

License:        GPL-2.0-or-later
URL:            https://wiki.gnome.org/Projects/GnomeShell
Source0:        https://download.gnome.org/sources/%{name}/%{gnome_major_version}/%{name}-%{gnome_tarball_version}.tar.xz

%gnome_check_version

# Replace Epiphany with Firefox in the default favourite apps list
Patch: gnome-shell-favourite-apps-firefox.patch
# Aurora: keep built-in panels on the system/NVRAM brightness level instead of
# overriding aurora-panel-nits with stale per-user ~/.local/share/gnome-shell/brightnesses
Patch: 0001-brightnessManager-Keep-built-in-panel-at-system-brightness.patch
# Aurora: keep GDM greeter LoginDialog visible when ScreenShield.deactivate() runs
Patch: 0002-screenShield-Keep-greeter-login-dialog-visible-on-deactivate.patch
# Aurora: do not show AuthPrompt over the user list when clearing a message
Patch: 0003-authPrompt-Do-not-emit-prompted-when-clearing-message.patch
# Aurora: add V4L2 H.264 hardware encoder pipelines for screen recording
Patch: 0004-screencastService-Add-V4L2-H.264-hardware-encoder-pi.patch
# Aurora: hide the top bar capture icons where the kernel shows its own
# indicator on the built-in panel (capture_privacy_indicator = kernel)
Patch: 0005-status-Leave-capture-icons-to-the-kernel-s-indicator.patch
# Aurora: carry upstream GNOME Shell MR !4502 (09b84cfd4d64, 6733d29bc685)
# so superseded begin() / overlapping mechanisms-changed signals no longer
# loop reauthentication channels into "Authentication error" (gnome-shell#9485).
Patch: 0006-userVerifier-Dont-let-a-superseded-begin-keep-calling-itself.patch
Patch: 0007-userVerifier-Dont-run-onMechanismsChanged-twice-at-once.patch
# Aurora: do not write into freed memory when PipeWire stops before the shell
# (crash of the login screen while it closes)
Patch: 0008-camera-monitor-Dont-disconnect-from-PipeWire-twice.patch

BuildRequires:  pkgconfig(bash-completion)
BuildRequires:  gcc
BuildRequires:  meson
BuildRequires:  git-core
BuildRequires:  desktop-file-utils
BuildRequires:  pkgconfig(libedataserver-1.2) >= %{eds_version}
BuildRequires:  pkgconfig(gcr-4)
BuildRequires:  pkgconfig(gjs-1.0) >= %{gjs_version}
BuildRequires:  pkgconfig(gio-2.0) >= %{glib2_version}
BuildRequires:  pkgconfig(gnome-autoar-0)
BuildRequires:  pkgconfig(gnome-desktop-4) >= %{gnome_desktop_version}
BuildRequires:  mesa-libGL-devel
BuildRequires:  mesa-libEGL-devel
BuildRequires:  pkgconfig(libnm)
BuildRequires:  pkgconfig(polkit-agent-1) >= %{polkit_version}
BuildRequires:  pkgconfig(libstartup-notification-1.0)
BuildRequires:  pkgconfig(libsystemd)
# for screencast recorder functionality
BuildRequires:  pkgconfig(gstreamer-base-1.0) >= %{gstreamer_version}
BuildRequires:  pkgconfig(libpipewire-0.3) >= %{pipewire_version}
BuildRequires:  pkgconfig(gtk4) >= %{gtk4_version}
BuildRequires:  gettext >= 0.19.6
BuildRequires:  python3

# for rst2man
BuildRequires:  python3-docutils
# for barriers
BuildRequires:  libXfixes-devel >= 5.0
# used in unused BigThemeImage
BuildRequires:  librsvg2-devel
BuildRequires:  mutter-devel >= %{mutter_version}
BuildRequires:  pkgconfig(libpulse)
%ifnarch s390 s390x ppc ppc64 ppc64p7
BuildRequires:  gnome-bluetooth-libs-devel >= %{gnome_bluetooth_version}
%endif
# Bootstrap requirements
BuildRequires: gtk-doc
# Handle upgrade path
Conflicts: %{name} < 48~rc-5
%ifnarch s390 s390x
Recommends:     gnome-bluetooth%{?_isa} >= %{gnome_bluetooth_version}
%endif
Requires:       %{name}-common = %{version}-%{release}
Requires:       gcr%{?_isa}
Requires:       gjs%{?_isa} >= %{gjs_version}
Requires:       gtk4%{?_isa} >= %{gtk4_version}
Requires:       libadwaita%{_isa} >= %{adwaita_version}
Requires:       libnma-gtk4%{?_isa}
# needed for loading SVG's via gdk-pixbuf
Requires:       librsvg2%{?_isa}
Requires:       mutter%{?_isa} >= %{mutter_version}
Requires:       upower%{?_isa}
Requires:       polkit%{?_isa} >= %{polkit_version}
Requires:       gnome-desktop4%{?_isa} >= %{gnome_desktop_version}
Requires:       glib2%{?_isa} >= %{glib2_version}
Requires:       gsettings-desktop-schemas%{?_isa} >= %{gsettings_desktop_schemas_version}
Requires:       gnome-settings-daemon%{?_isa} >= %{gnome_settings_daemon_version}
Requires:       gstreamer1%{?_isa} >= %{gstreamer_version}
# needed for screen recorder
Requires:       gstreamer1-plugins-good%{?_isa}
Requires:       pipewire-gstreamer%{?_isa}
Requires:       xdg-user-dirs-gtk
# needed for schemas
Requires:       at-spi2-atk%{?_isa}
# needed for on-screen keyboard
Recommends:     ibus%{?_isa} >= %{ibus_version}
# needed for gobject-introspection typelib
Requires:       ibus-libs%{?_isa} >= %{ibus_version}
# needed for "show keyboard layout"
Requires:       tecla
# needed for the user menu
Requires:       accountsservice-libs%{?_isa}
Requires:       gdm-libs%{?_isa}
# needed for settings items in menus
Requires:       gnome-control-center
# needed by some utilities
Requires:       python3%{_isa}
# needed for the dual-GPU launch menu
Requires:       switcheroo-control
# needed for clocks/weather integration
Requires:       geoclue2-libs%{?_isa}
Requires:       libgweather4%{?_isa}
# for gnome-extensions CLI tool
Requires:  gettext
# needed for thunderbolt support
Recommends:     bolt%{?_isa}
# Needed for launching flatpak apps etc
# 1.8.0 is needed for source type support in the screencast portal.
Requires:       xdg-desktop-portal-gtk >= 1.8.0
Requires:       xdg-desktop-portal-gnome
# needed by the welcome dialog
Recommends:     gnome-tour

%if %{portal_helper}
# needed for captive portal helper
Requires:     webkitgtk6.0%{?_isa}
%endif

# https://github.com/containers/composefs/pull/229#issuecomment-1838735764
%if 0%{?rhel} >= 10
ExcludeArch:    %{ix86}
%endif

Provides:       gnome-shell(api) = %{gnome_major_version}
Provides:       desktop-notification-daemon = %{version}-%{release}
Provides:       PolicyKit-authentication-agent = %{version}-%{release}
Provides:       bundled(gvc)
Provides:       bundled(libcroco) = 0.6.13

%if 0%{?rhel}
# In Fedora, fedora-obsolete-packages obsoletes caribou
Obsoletes:      caribou < 0.4.21-10
Obsoletes:      caribou-antler < 0.4.21-10
Obsoletes:      caribou-devel < 0.4.21-10
Obsoletes:      caribou-gtk2-module < 0.4.21-10
Obsoletes:      caribou-gtk3-module < 0.4.21-10
Obsoletes:      python-caribou < 0.4.21-10
Obsoletes:      python2-caribou < 0.4.21-10
Obsoletes:      python3-caribou < 0.4.21-10
%endif

# https://bugzilla.redhat.com/show_bug.cgi?id=1740897
Conflicts:      gnome-shell-extension-background-logo < 3.34.0

%description
GNOME Shell provides core user interface functions for the GNOME 3 desktop,
like switching to windows and launching applications. GNOME Shell takes
advantage of the capabilities of modern graphics hardware and introduces
innovative user interface concepts to provide a visually attractive and
easy to use experience.

%package common
Summary: Common files used by %{name}
Conflicts: %{name} < 48~rc-5
BuildArch: noarch

%description common
%{summary}

%prep
%autosetup -S git -n %{name}-%{gnome_tarball_version}

%build
export PATH=/usr/bin:$PATH
%meson \
%if %{portal_helper}
  -Dportal_helper=true \
%else
  -Dportal_helper=false \
%endif
  %{nil}
%meson_build

%install
%meson_install

# Create empty directories where other packages can drop extensions
mkdir -p %{buildroot}%{_datadir}/gnome-shell/extensions
mkdir -p %{buildroot}%{_datadir}/gnome-shell/search-providers

%find_lang %{name}

%check
desktop-file-validate %{buildroot}%{_datadir}/applications/org.gnome.Shell.Extensions.desktop

%if %{portal_helper}
desktop-file-validate %{buildroot}%{_datadir}/applications/org.gnome.Shell.PortalHelper.desktop
%endif

%files -f %{name}.lang
%license COPYING
%doc NEWS README.md
%{_bindir}/gnome-shell
%{_bindir}/gnome-extensions
%{_bindir}/gnome-shell-extension-tool
%{_bindir}/gnome-shell-test-tool
%{_datadir}/glib-2.0/schemas/00_org.gnome.shell.gschema.override
%{_datadir}/applications/org.gnome.Shell.CalendarServer.desktop
%{_datadir}/applications/org.gnome.Shell.Extensions.desktop
%{_datadir}/bash-completion/completions/gnome-extensions
%{_datadir}/gnome-control-center/keybindings/50-gnome-shell-launchers.xml
%{_datadir}/gnome-control-center/keybindings/50-gnome-shell-screenshots.xml
%{_datadir}/gnome-control-center/keybindings/50-gnome-shell-system.xml
%{_datadir}/gnome-shell/
%{_datadir}/dbus-1/services/org.gnome.ScreenSaver.service
%{_datadir}/dbus-1/services/org.gnome.Shell.CalendarServer.service
%{_datadir}/dbus-1/services/org.gnome.Shell.Extensions.service
%{_datadir}/dbus-1/services/org.gnome.Shell.HotplugSniffer.service
%{_datadir}/dbus-1/services/org.gnome.Shell.Notifications.service
%{_datadir}/dbus-1/services/org.gnome.Shell.Screencast.service
%{_datadir}/dbus-1/interfaces/org.gnome.Shell.Brightness.xml
%{_datadir}/dbus-1/interfaces/org.gnome.Shell.Extensions.xml
%{_datadir}/dbus-1/interfaces/org.gnome.Shell.Introspect.xml
%{_datadir}/dbus-1/interfaces/org.gnome.Shell.PadOsd.xml
%{_datadir}/dbus-1/interfaces/org.gnome.Shell.Screencast.xml
%{_datadir}/dbus-1/interfaces/org.gnome.Shell.Screenshot.xml
%{_datadir}/dbus-1/interfaces/org.gnome.Shell.ScreenTime.xml
%{_datadir}/dbus-1/interfaces/org.gnome.ShellSearchProvider.xml
%{_datadir}/dbus-1/interfaces/org.gnome.ShellSearchProvider2.xml
%{_datadir}/desktop-directories/X-GNOME-Shell-System.directory
%{_datadir}/desktop-directories/X-GNOME-Shell-Utilities.directory
%{_datadir}/icons/hicolor/scalable/apps/org.gnome.Shell.Extensions.svg
%{_datadir}/icons/hicolor/symbolic/apps/org.gnome.Shell.Extensions-symbolic.svg
%{_userunitdir}/org.gnome.Shell-disable-extensions.service
#{_userunitdir}/org.gnome.Shell.target
%{_userunitdir}/org.gnome.Shell@.service
%{_libdir}/gnome-shell/
%{_libexecdir}/gnome-shell-calendar-server
%{_libexecdir}/gnome-shell-perf-helper
%{_libexecdir}/gnome-shell-hotplug-sniffer
%{_mandir}/man1/gnome-extensions.1*
%{_mandir}/man1/gnome-shell.1*

%if %{portal_helper}
%{_datadir}/applications/org.gnome.Shell.PortalHelper.desktop
%{_datadir}/dbus-1/services/org.gnome.Shell.PortalHelper.service
%{_datadir}/icons/hicolor/scalable/apps/org.gnome.Shell.CaptivePortal.svg
%{_datadir}/icons/hicolor/symbolic/apps/org.gnome.Shell.CaptivePortal-symbolic.svg
%{_libexecdir}/gnome-shell-portal-helper
%endif

%files common
%{_datadir}/glib-2.0/schemas/*.xml

%changelog
* Tue Dec 29 2026 Ryan Murray <ryan@aurorasilicon.org> - 51.2-1.aurora4
- Do not disconnect the camera monitor from PipeWire twice; the login
  screen could crash while it closed.

* Fri Dec 25 2026 Ryan Murray <ryan@aurorasilicon.org> - 51.2-1.aurora3
- Carry upstream GNOME Shell MR !4502 (09b84cfd4d64, 6733d29bc685) on
  js/gdm/userVerifier.js so fingerprint/idle lock screen authentication does
  not loop into "Authentication error" (gnome-shell#9485, debian-aurora#446).

* Mon Dec 21 2026 DjDeveloperr <hey@djdev.me> - 51.2-1.aurora2
- Scale V4L2 screencasts on GPU with glcolorscale before gldownload and
  combine memfd conversion/scaling via videoconvertscale, pinning
  pixel-aspect-ratio=1/1 on both upstream and downstream capsfilters
  (fedora-aurora#935).

* Fri Dec 18 2026 Ryan Murray <ryan@aurorasilicon.org> - 51.2-1.aurora1
- Update to 51.2.

* Sun Dec 13 2026 Ryan Murray <ryan@aurorasilicon.org> - 51.1-1.aurora13
- Ignore Stream/Input/Video consumer streams (such as camera-denoise input
  and app capture streams) when computing kernel camera ownership and fall
  back to PipeWire v4l2_device lookup when source-path is absent.
- Remove the 500 ms ownership delay and evaluate camera/microphone ownership
  synchronously before first paint to eliminate top-bar mic icon flicker.
- Keep GNOME's top-bar capture icons visible whenever the primary display is
  external, mirrored, or the built-in panel is off or lid-closed.

* Thu Dec 10 2026 Ryan Murray <ryan@aurorasilicon.org> - 51.1-1.aurora12
- Hide the top bar camera or microphone icon while every running capture of
  that kind is covered by the kernel indicator and the top bar is on the lit
  built-in panel alone; keep the stock icons everywhere else.

* Thu Dec 10 2026 Ryan Murray <ryan@aurorasilicon.org> - 51.1-1.aurora11
- Remove the downstream capture privacy outline and the aurora-capture-state helper;
  the kernel draws the capture indicator (linux#5295) and the stock icons remain.

* Tue Dec 08 2026 Ryan Murray <ryan@aurorasilicon.org> - 51.1-1.aurora10
- Yield the capture privacy overlay when the kernel owns all capture classes

* Tue Dec 08 2026 Ryan Murray <ryan@aurorasilicon.org> - 51.1-1.aurora9
- Blend capture colours along nine percent of the outline at each split.

* Tue Dec 08 2026 Ryan Murray <ryan@aurorasilicon.org> - 51.1-1.aurora8
- Align capture outline colours with the selected kernel palette.

* Tue Dec 08 2026 Ryan Murray <ryan@aurorasilicon.org> - 51.1-1.aurora7
- Size the PROLED capture outline using the camera and sensor keep-out drawing.

* Tue Dec 08 2026 Ryan Murray <ryan@aurorasilicon.org> - 51.1-1.aurora6
- Preview the PROLED capture outline on the saved kernel using provisional aperture
  dimensions. Anchor the tapered bar to the edge of the reserved rows when only
  the notch height is available.

* Mon Dec 07 2026 Ryan Murray <ryan@aurorasilicon.org> - 51.1-1.aurora4
- Add V4L2 H.264 hardware encoder pipelines (DMABuf and memfd) to the GNOME
  Shell screencast service ahead of the software fallbacks, with B-frames
  disabled (video_b_frames=0) for zero reorder latency and monotonic MP4 timestamps.

* Sat Dec 05 2026 Ryan Murray <ryan@aurorasilicon.org> - 51.1-1.aurora3
- Do not emit AuthPrompt 'prompted' when clearing an empty/NONE message,
  preventing an uninitialized AuthPrompt from overlaying the GDM user list.

* Tue Dec 02 2026 Ryan Murray <ryan@aurorasilicon.org> - 51.1-1.aurora2
- Keep the GDM greeter login dialog visible and dismiss lightboxes when
  ScreenShield.deactivate() runs (e.g. org.gnome.ScreenSaver.SetActive(false)
  or logind Unlock), preventing a black greeter screen with software cursor trails.

* Wed Nov 25 2026 Ryan Murray <ryan@aurorasilicon.org> - 51.1-1.aurora1
- Skip per-user brightness persistence for built-in panels in BrightnessManager
  so GNOME Shell 51 keeps the system/NVRAM level restored by aurora-panel-nits
  while preserving per-monitor persistence for external displays.
- Earlier history is in Fedora dist-git rpms/gnome-shell (rawhide/f45)
