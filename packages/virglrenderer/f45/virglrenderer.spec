%ifarch aarch64
%global drm_renderers asahi,msm
%endif

Name:           virglrenderer
Version:        1.3.0
Release:        2%{?dist}.aurora2

Summary:        Virgl Rendering library.
License:        MIT
URL:            https://gitlab.freedesktop.org/virgl/virglrenderer
Source0:        https://gitlab.freedesktop.org/virgl/virglrenderer/-/archive/%{version}/virglrenderer-%{version}.tar.bz2

# Aurora: match the "aurora" AGX DRM driver name alongside "asahi" for
# VIRTGPU_CAPSET_DRM native contexts and avoid wedging contexts on high-priority
# queue probes.
Patch0:         0001-drm-match-aurora-driver-name-for-asahi-native-context.patch

BuildRequires:  meson
BuildRequires:  gcc
BuildRequires:  libepoxy-devel
BuildRequires:  mesa-libgbm-devel
BuildRequires:  mesa-libEGL-devel
BuildRequires:  python3
BuildRequires:  libdrm-devel
BuildRequires:  libva-devel
BuildRequires:  vulkan-loader-devel
BuildRequires:  python3-pyyaml

%description
The virgil3d rendering library is a library used by
qemu to implement 3D GPU support for the virtio GPU.

%package devel
Summary: Virgil3D renderer development files

Requires: %{name}%{?_isa} = %{version}-%{release}

%description devel
Virgil3D renderer development files, used by
qemu to build against.

%package test-server
Summary: Virgil3D renderer testing server

Requires: %{name}%{?_isa} = %{version}-%{release}

%description test-server
Virgil3D renderer testing server is a server
that can be used along with the mesa virgl
driver to test virgl rendering without GL.

%prep
%autosetup -p1

%build
%meson \
  %{?drm_renderers:-Ddrm-renderers=%drm_renderers} \
  -Dvideo=true \
  -Dvenus=true
%meson_build

%install
%meson_install

%files
%license COPYING
%{_libdir}/libvirglrenderer.so.1{,.*}
%{_libexecdir}/virgl_render_server

%files devel
%dir %{_includedir}/virgl/
%{_includedir}/virgl/*
%{_libdir}/libvirglrenderer.so
%{_libdir}/pkgconfig/virglrenderer.pc

%files test-server
%{_bindir}/virgl_test_server

%changelog
* Mon Dec 21 2026 Ryan Murray <81541646+RyanTheTide@users.noreply.github.com> - 1.3.0-2.aurora2
- Rebuild with no functional change, so the repository also carries the source
  package for this build.

* Sat Dec 05 2026 Ryan Murray <ryan@aurorasilicon.org> - 1.3.0-2.aurora1
- Match DRM driver name "aurora" alongside "asahi" for VIRTGPU_CAPSET_DRM
  AGX native contexts, keep the matched backend for context creation, and
  return -EINVAL in the ioctl response when a guest probes unsupported
  queue priority levels.
- Fedora 45 history is in Fedora dist-git rpms/virglrenderer (rawhide/f45).
