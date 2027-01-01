%global commit 07fa4a6ec7157779cbabc6d592ad676bc485305c
Name: aurora-camera-denoise
Version: 0.1.0
Release: 21%{?dist}.j715msr20.1
Summary: Noise filter for the built-in camera on Apple silicon
License: MIT
URL: https://github.com/aurora-silicon/camera-denoise
Source0: https://github.com/aurora-silicon/camera-denoise/archive/%{commit}/%{name}-%{commit}.tar.gz
Source1: 80-aurora-camera-denoise.preset
ExclusiveArch: aarch64
BuildRequires: gcc gcc-c++ meson ninja-build pkgconf-pkg-config systemd-rpm-macros
BuildRequires: pkgconfig(opencv4) >= 4.8
BuildRequires: pkgconfig(libpipewire-0.3) >= 1.0
BuildRequires: pkgconfig(systemd)
Requires: pipewire
# Center Stage framing on the Macs whose camera supports it (boards.conf).
Recommends: %{name}-framing%{?_isa} = %{version}-%{release}

%description
A PipeWire video filter that runs as a user service and takes the grain out
of the built-in camera on Apple silicon laptops, the way macOS does. For each
built-in camera it adds a camera node with the same name and formats; apps
pick it by default, and the original stays available. A temporal noise
filter runs on every frame, and a low-light stage (a backend plugin such as
the Neural Engine one) joins in above per-board sensor gain levels from
boards.conf. Users can turn it off in denoise.conf or mask the service.

%package framing
Summary: Center Stage face framing for the built-in camera
License: MIT
Requires: %{name}%{?_isa} = %{version}-%{release}

%description framing
The camera effects plugin behind the camera.framing and camera.zoom controls
of aurora-camera-denoise: it finds faces with OpenCV's YuNet detector (MIT
model from the OpenCV zoo) and moves a smoothed crop window over the wide
camera picture, like Center Stage on macOS. Used only on Macs whose camera
supports framing and only while an app turns framing on.

%prep
%autosetup -n camera-denoise-%{commit}

%build
%meson -Ddaemon=enabled -Dgpu=disabled -Dframing=enabled -Dsystemduserunitdir=%{_userunitdir}
%meson_build

%check
%meson_test

%install
%meson_install
# Backends other than the built-in CPU one are shared objects loaded from here.
install -d %{buildroot}%{_libdir}/aurora-camera-denoise
# On for every user, like the camera filtering on macOS.
install -Dm644 %{SOURCE1} %{buildroot}%{_userpresetdir}/80-aurora-camera-denoise.preset

%post
%systemd_user_post aurora-camera-denoise.service
%preun
%systemd_user_preun aurora-camera-denoise.service
%postun
%systemd_user_postun_with_restart aurora-camera-denoise.service

%files
%license LICENSE
%doc README.md docs/
%{_bindir}/aurora-camera-denoise
%{_bindir}/aurora-camera-denoise-bench
%{_bindir}/aurora-camera-denoise-compare
%{_bindir}/aurora-camera-denoise-metrics
%{_datadir}/aurora-camera-denoise/
%exclude %{_datadir}/aurora-camera-denoise/framing/
%{_datadir}/wireplumber/wireplumber.conf.d/99-aurora-camera-denoise.conf
%{_datadir}/wireplumber/scripts/monitors/v4l2/aurora-camera-names.lua
%{_datadir}/wireplumber/scripts/node/aurora-hide-raw-camera.lua
%dir %{_libdir}/aurora-camera-denoise
%{_libdir}/aurora-camera-denoise/cdn-backend-ave.so
%{_libdir}/aurora-camera-denoise/cdn-backend-ane.so
%{_userunitdir}/aurora-camera-denoise.service
%{_userpresetdir}/80-aurora-camera-denoise.preset

%files framing
%license data/framing/LICENSE.yunet
%{_libdir}/aurora-camera-denoise/libaurora-camera-framing.so
%{_datadir}/aurora-camera-denoise/framing/

%changelog
* Wed Dec 30 2026 DjDeveloperr <hey@djdev.me> - 0.1.0-21
- Update to 07fa4a6e for Center Stage scaling, camera startup and low-light fixes.
- Drop the WirePlumber portal patch now included upstream (camera-denoise#52).

* Tue Dec 29 2026 J715 integration <integration@j715.invalid> - 0.1.0-21.j715msr20.1
- Update to 07fa4a6ec715. Use upstream MSR20, retry, low-light, variable rate and portal fixes.

* Mon Dec 28 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.0-20
- Keep Firefox from crashing when the user allows the camera (camera-denoise#52).

* Mon Dec 21 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.0-19
- Update to 3e8792dd for low-light filtering and WirePlumber portal isolation.

* Tue Dec 15 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.0-18
- Refresh aurora-camera-denoise pin to aurora-silicon/camera-denoise d531eb1cf9 (config, CPU/AVE/ANE/PipeWire bounds and deadlock hardening).

* Sun Dec 13 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.0-17
- Track aurora-silicon/camera-denoise main at f869f1d97866 (#31).

* Fri Dec 11 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.0-16
- Update to 3e9afc48 so Center Stage is available on the K114s right after a
  boot (camera-denoise#30).

* Fri Dec 11 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.0-15
- Update to 13b0c7c6 so each denoise output identifies its source device
  path (camera-denoise#29).

* Mon Dec 07 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.0-14
- Update to 7dbd8037: Center Stage face framing (camera-denoise#25), shipped
  as the new aurora-camera-denoise-framing subpackage (OpenCV YuNet detector,
  MIT model); the main package recommends it.

* Mon Dec 07 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.0-13
- Update to d9191e20: output geometry checks, macOS-style camera names,
  raw camera hidden behind the filter, portal permissions kept on stop.

* Thu Dec 03 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.0-12
- Restore the previous camera-denoise source to preserve portal camera access.

* Thu Dec 03 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.0-11
- Update to camera-denoise 83a86919 (camera-denoise#23: ship WirePlumber rules
  to hide raw V4L2 camera while filtered and strip " (V4L2)" suffix).

* Wed Nov 25 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.0-10
- Refresh to camera-denoise fb366c1c.

* Thu Nov 12 2026 Aurora Silicon <ryan@aurorasilicon.org> - 0.1.0-9
- Update to aa7a42ff3f26: the Neural Engine stage runs on the driver's
  mapped surfaces in place where the kernel offers them (camera-denoise#12),
  2.7 ms of CPU per frame at 30 fps instead of about 8-10 ms with copies.

* Wed Nov 11 2026 Aurora Silicon <ryan@aurorasilicon.org> - 0.1.0-8
- Update to 74bb45ab9946: add the Neural Engine low-light stage
  (cdn-backend-ane.so, camera-denoise#11). In low light a small open CNN
  runs on top of the temporal filter, built by our ANE compiler for the
  M4 Pro (H16G) at 1080p; other Macs keep the temporal filter alone.

* Wed Nov 11 2026 Aurora Silicon <ryan@aurorasilicon.org> - 0.1.0-7
- Update to 4a2d2402d991. The temporal filter now runs by default on the
  video encoder's motion-compensated filter, the hardware macOS uses, when
  the kernel has its device and the scaler's lossless form (camera-denoise#9,
  #10). Its output matches macOS, and on the MacBook Neo it takes 4% of one
  core at 30 fps where the CPU filter takes 39%. Other kernels keep the CPU
  filter. The plugin is cdn-backend-ave.so.
- Also brings opt-in camera effects controls (camera-denoise#2, #3, #4, #6).
- camera-denoise#8 is upstream now; drop its patch.

* Tue Nov 10 2026 Aurora Silicon <ryan@aurorasilicon.org> - 0.1.0-6
- The user service no longer runs in root's or the greeter's user manager,
  where it failed every 2 s without a PipeWire session, and it stops after
  5 failures in a minute (camera-denoise#8).

* Fri Nov 06 2026 Aurora Silicon <ryan@aurorasilicon.org> - 0.1.0-5
- Publish only formats the filter can fill: DMA-BUF-preferring clients
  (browsers, zero-copy players) now get a picture (camera-denoise#7).
- Update to 456c567527d6, which also brings the optional Vulkan temporal
  backend, left out of this package (-Dgpu=disabled); CPU is the default.

* Mon Nov 02 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.0-4
- Update to a929985764bc: when another program holds the camera, the filter
  now retries until it is free instead of giving apps a black picture.

* Sun Nov 01 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.0-3
- Update to 77e35ccbfd2f: in low light the camera may slow below 30 fps so
  each frame gets more exposure, as macOS does. Turn it off with
  low-light-frame-rate = off in denoise.conf.

* Sun Nov 01 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.0-2
- Update to da883730b16d: the temporal filter runs on every stream, as on
  macOS, with the low-light stage on top above the board's gain levels.

* Sat Oct 31 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.0-1
- Initial Fedora Aurora package of camera-denoise 0.1.0 (846646456ee1),
  with the CPU backend. The user service is preset on.
