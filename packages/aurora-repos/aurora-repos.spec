Name: aurora-repos
Version: 44
Release: 14%{?dist}
Summary: Aurora Silicon package repository, signing key and dnf vendor policies
License: MIT
URL: https://github.com/aurora-silicon/fedora-aurora
BuildArch: noarch

# The vendor policies moved here from aurora-release 44-7.
Conflicts: aurora-release < 44-8
# auto_import_local_keys (dnf5 5.4.7): without it, the metadata check in the
# override would ask before trusting the key, and an unanswered refresh
# would skip the repository.
Requires: libdnf5 >= 5.4.7

Source100: aurora.repo
Source101: RPM-GPG-KEY-aurora
Source102: aurora-vendors.conf
Source103: aurora-vendors-fedora-remix.conf
Source104: aurora-vendors-unvendored.conf
Source105: aurora-override.repo
Source106: aurora-forks.repo

%description
The Aurora Silicon repository definition and its signing key, together with
the dnf5 vendor change policies that let Aurora's packages and Fedora's
replace each other on upgrade where allow_vendor_change is off, as on Fedora
Asahi Remix. Any system that uses the Aurora repository gets the policies with
it, whether it runs Aurora Fedora Remix or Fedora Asahi Remix with Aurora's
platform packages. This package has no vendor, so it installs and upgrades
before any vendor change is needed. A dnf5 repository override sets how the
repository is verified, even where the repository file was changed locally.
A second override hides Fedora's builds of the packages Aurora forks, so no
dnf5 user (GNOME Software included) offers them over Aurora's.

%prep

%build

%install
install -Dm644 %{SOURCE100} %{buildroot}%{_sysconfdir}/yum.repos.d/aurora.repo
install -Dm644 %{SOURCE101} %{buildroot}%{_sysconfdir}/pki/rpm-gpg/RPM-GPG-KEY-aurora
install -Dm644 %{SOURCE102} %{buildroot}/usr/share/dnf5/vendors.d/aurora.conf
install -Dm644 %{SOURCE103} %{buildroot}/usr/share/dnf5/vendors.d/aurora-fedora-remix.conf
install -Dm644 %{SOURCE104} %{buildroot}/usr/share/dnf5/vendors.d/aurora-unvendored.conf
install -Dm644 %{SOURCE105} %{buildroot}/usr/share/dnf5/repos.override.d/50-aurora.repo
install -Dm644 %{SOURCE106} %{buildroot}/usr/share/dnf5/repos.override.d/60-aurora-forks.repo

%files
%config(noreplace) %{_sysconfdir}/yum.repos.d/aurora.repo
%{_sysconfdir}/pki/rpm-gpg/RPM-GPG-KEY-aurora
/usr/share/dnf5/vendors.d/aurora*.conf
/usr/share/dnf5/repos.override.d/50-aurora.repo
/usr/share/dnf5/repos.override.d/60-aurora-forks.repo

%changelog
* Sun Dec 27 2026 DjDeveloperr <hey@djdev.me> - 44-14
- Hide Fedora's builds of waydroid and waydroid-selinux so dnf5daemon and
  GNOME Software keep Aurora's Apple Silicon Waydroid fork.

* Thu Dec 24 2026 Ryan Murray <ryan@aurorasilicon.org> - 44-13
- Hide Fedora's builds of plasma-desktop, sddm-breeze and the lsp-plugins
  audio libraries too. The list missed these forks, so GNOME Software could
  still offer them from Fedora (#994).

* Wed Dec 23 2026 Jordan Brough <478187+jtbrough@users.noreply.github.com> - 44-12
- Expire the repository metadata after 6 hours, as Fedora's updates
  repository does, instead of libdnf5's default 48. Discover showed no
  updates for Aurora packages published since its last download.

* Mon Dec 21 2026 Ryan Murray <ryan@aurorasilicon.org> - 44-11
- Hide Fedora's builds of the packages Aurora forks (excludepkgs on the
  fedora and updates* repositories, in a dnf5 repository override). GNOME
  Software lists upgrades through dnf5daemon without the aurora repository's
  priority, so it offered Fedora's newer NetworkManager, gnome-control-center,
  gnome-settings-daemon, ffmpeg-free and abrt over Aurora's, and Restart &
  Update then applied nothing (#994).

* Tue Dec 15 2026 Dj <dj@aurorasilicon.org> - 44-10
- Allow vendor replacement for ddcutil from Fedora to Aurora Silicon.

* Mon Dec 14 2026 Dj <dj@aurorasilicon.org> - 44-9
- Allow vendor replacement for ksystemstats from Fedora to Aurora Silicon.

* Mon Dec 07 2026 Ryan Murray <ryan@aurorasilicon.org> - 44-8
- Rename the Fedora remix dnf5 vendor policy file from aurora-asahi.conf to
  aurora-fedora-remix.conf (matching vendor strings unchanged).

* Wed Nov 25 2026 Ryan Murray <ryan@aurorasilicon.org> - 44-7
- Keep power-profiles-daemon on Aurora's vendor policy so systems using it
  instead of tuned-ppd upgrade cleanly to Aurora's class-interface build.

* Mon Nov 23 2026 Ryan Murray <ryan@aurorasilicon.org> - 44-6
- Check the repository metadata signature again (repo_gpgcheck=1 in the
  dnf5 override). Fedora 44 and 45 now ship dnf5 5.4.7 or later, whose
  auto_import_local_keys trusts the local Aurora key for the metadata
  without a prompt, so non-interactive refreshes keep the repository.
  Require libdnf5 >= 5.4.7.

* Sat Nov 07 2026 Diljit Singh <hey@djdev.me> - 44-5
- Keep aurora-xart on Aurora's own vendor policy, like the other Aurora
  packages.

* Thu Nov 05 2026 DjDeveloperr <hey@djdev.me> - 44-4
- Keep aurora-kbd-light on Aurora's own vendor policy, like the other Aurora
  packages.

* Mon Nov 02 2026 Aurora Silicon <hey@djdev.me> - 44-3
- Follow the installed Fedora release: the repository URL uses $releasever
  instead of 44, and a release without an Aurora repository now fails the
  refresh instead of being skipped. An upgrade to such a release used to
  install it without Aurora's packages, or replace them with Fedora's.

* Mon Nov 02 2026 Aurora Silicon <hey@djdev.me> - 44-2
- Check package signatures only. dnf5 asks before it trusts the repository
  metadata key, and a refresh that nobody answers, such as the makecache
  timer or any non-interactive dnf, skipped the repository and with it
  every Aurora update. A dnf5 repository override turns the metadata check
  off, so it also applies where aurora.repo was changed locally, as in an
  image built for another channel. dnf5 releases with
  auto_import_local_keys will import the package key without asking.

* Sun Nov 01 2026 Ryan Murray <ryan@aurorasilicon.org> - 44-1
- Own the Aurora repository file and signing key, which images used to write
  without a package, and carry the dnf5 vendor change policies that were in
  aurora-release 44-7, so systems that use the Aurora repository without
  aurora-release get them too.
