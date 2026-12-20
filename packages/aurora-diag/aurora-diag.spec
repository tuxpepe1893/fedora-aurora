%global commit 7dee4265eca18850583681e0d9275438c3ad00ef
Name: aurora-diag
Version: 0.6.0
Release: 5%{?dist}
Summary: Bring-up diagnostics for Apple silicon Macs (development only)
License: MIT
URL: https://github.com/aurora-silicon/aurora-diag
Source0: aurora-diag-%{commit}.tar.gz
BuildArch: noarch
BuildRequires: make python3
Requires: python3
Recommends: python3-textual
Recommends: alsa-utils
Recommends: vulkan-tools
Recommends: mesa-demos
Recommends: iw
Recommends: smartmontools
Recommends: bluez
Recommends: glib2
Recommends: python3-gobject
Recommends: gtk4
Recommends: gstreamer1-plugins-base
Recommends: gstreamer1-plugins-good
Recommends: gstreamer1-plugin-gtk4
Recommends: pipewire-gstreamer

%description
Shows every sensor, clock, hardware block, service and GPU API (Vulkan,
OpenGL, GLES) on Apple silicon Macs, says what works and what does not,
changes what may be changed with a journal and automatic restore, and
gives a fast pass/warn/fail check plus snapshots and diffs to confirm a
new kernel did not regress. aurora-panic-log shows the last panic iBoot
kept for the next OS. Development and bring-up tool: not installed by
default.

%prep
%autosetup -n aurora-diag-%{commit}

%build

%check
make check

%install
make install DESTDIR=%{buildroot} PREFIX=%{_prefix}

%files
%license LICENSE
%doc %{_docdir}/aurora-diag
%{_bindir}/aurora-diag
%{_bindir}/aurora-panic-log
%{_datadir}/aurora-diag
%{_datadir}/applications/org.aurorasilicon.Diag.desktop

%changelog
* Sat Dec 19 2026 DjDeveloperr <43033058+DjDeveloperr@users.noreply.github.com> - 0.6.0-5
- Check drm_aurora telemetry and GPU readiness. Report passive speaker coverage as partial.

* Tue Dec 15 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.6.0-4
- Refresh aurora-diag pin to aurora-silicon/aurora-diag 865530f74b (audio/clocks/display/GPU/KMS hardening and djcheck JSON fallback).

* Sun Dec 13 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.6.0-3
- Track aurora-silicon/aurora-diag main at 36b412e55329 (#47-#54).

* Sun Dec 13 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.6.0-2
- Refresh aurora-diag pin to aurora-silicon/aurora-diag 7a72449527.

* Tue Dec 08 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.6.0-1
- Refresh to aurora-diag 8ea41548: privacy-demo (camera, main and low-power
  microphone switches to see the privacy indicator; headless mode for tests).

* Sat Nov 28 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.5.0-3
- Refresh to aurora-diag 9a389236 (show panel backlight off when eDP is disconnected).

* Wed Nov 25 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.5.0-2
- Refresh to aurora-diag 32f232c6 (interrupt diagnostics and fixes).

* Thu Nov 12 2026 Aurora Silicon <ryan@aurorasilicon.org> - 0.5.0-1
- Initial package: aurora-diag 0.5.0 and aurora-panic-log, opt-in.
- aurora-diag status: kernel, fleet tag, boot chain and firmware versions,
  each block reported vs working, GPU APIs and services.
- report removes personal data (host and user names, MAC/IP, serial, Wi-Fi
  names, UUIDs), names files after the board and writes them mode 0600.
- speakerguardd v2 in the audio category.
