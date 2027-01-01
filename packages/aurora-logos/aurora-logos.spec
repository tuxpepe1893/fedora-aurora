Name: aurora-logos
Version: 44
Release: 5%{?dist}
Summary: Aurora Silicon desktop artwork
# Aurora artwork is MIT; the Breeze start-here artwork is LGPL-3.0-or-later.
License: MIT AND LGPL-3.0-or-later
URL: https://github.com/aurora-silicon/fedora-aurora
BuildArch: noarch
Requires: hicolor-icon-theme
Provides: system-logos
Conflicts: fedora-logos fedora-logos-httpd asahi-fedora-remix-logos

Source100: AuroraLogo.png
Source101: AuroraLogo-16.png
Source102: AuroraLogo-22.png
Source103: AuroraLogo-24.png
Source104: AuroraLogo-32.png
Source105: AuroraLogo-48.png
Source106: AuroraLogo-64.png
Source107: AuroraLogo-96.png
Source108: AuroraLogo-128.png
Source109: AuroraLogo-256.png
Source110: AuroraLogo-512.png
Source111: AuroraLogo.svg
# Breeze's start-here-kde, as breeze-icon-theme installs it.
Source200: breeze-start-here-kde-16.svg
Source201: breeze-start-here-kde-22.svg
Source202: breeze-start-here-kde-24.svg
Source203: breeze-start-here-kde-32.svg
Source204: breeze-start-here-kde-64.svg
Source205: breeze-start-here-kde-96.svg
Source206: breeze-COPYING-ICONS

%description
Aurora Silicon desktop artwork.

%prep
cp -p %{SOURCE206} .

%build

%install
# The Aurora logo is the distribution logo. Also symlink the distribution logo
# names that Fedora packages and saved user configs from Fedora / Fedora Asahi
# Remix reference so converted systems show Aurora's artwork instead of a
# missing-file icon.
for size in 16 22 24 32 48 64 96 128 256 512; do
  dir=%{buildroot}%{_datadir}/icons/hicolor/${size}x${size}/apps
  install -Dm644 %{_sourcedir}/AuroraLogo-$size.png "$dir/aurora-logo-icon.png"
  for alias in fedora-logo-icon distributor-logo fedora-asahi-remix-logo fedora-asahi-remix-logo-icon; do
    ln -s aurora-logo-icon.png "$dir/$alias.png"
  done
done
install -Dm644 %{_sourcedir}/AuroraLogo.svg \
  %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/aurora-logo-icon.svg
for alias in fedora-logo-icon distributor-logo fedora-asahi-remix-logo fedora-asahi-remix-logo-icon; do
  ln -s aurora-logo-icon.svg %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/$alias.svg
done

# /usr/share/pixmaps compatibility paths referenced by KDE About This System
# (system-logo-white.png), GNOME Settings About (fedora_logo_med.png and
# fedora_whitelogo_med.png), GDM (fedora-gdm-logo.png), and SDDM's Fedora
# Breeze theme (fedora_whitelogo.svg).
install -Dm644 %{_sourcedir}/AuroraLogo-256.png %{buildroot}%{_datadir}/pixmaps/system-logo-white.png
for name in fedora_logo_med.png fedora_whitelogo_med.png fedora-logo.png; do
  ln -s system-logo-white.png %{buildroot}%{_datadir}/pixmaps/$name
done
for name in fedora-logo-small.png fedora-gdm-logo.png; do
  ln -s ../icons/hicolor/48x48/apps/aurora-logo-icon.png %{buildroot}%{_datadir}/pixmaps/$name
done
for name in fedora_whitelogo.svg fedora-logo-sprite.svg; do
  ln -s ../icons/hicolor/scalable/apps/aurora-logo-icon.svg %{buildroot}%{_datadir}/pixmaps/$name
done
mkdir -p %{buildroot}%{_sysconfdir}
ln -s %{_datadir}/icons/hicolor/16x16/apps/aurora-logo-icon.png %{buildroot}%{_sysconfdir}/favicon.png
install -Dm644 %{_sourcedir}/AuroraLogo.png %{buildroot}%{_datadir}/backgrounds/aurora/logo.png

# Fedora's look-and-feel sets the Plasma launcher icon to start-here, which
# Breeze lacks; give it KDE's artwork, as stock Plasma shows. Include 48x48,
# @2 HiDPI directories, scalable, and the legacy start-here-kde-fedora alias
# that fedora-logos shipped.
for size in 16 22 24 32 64 96; do
  install -Dm644 %{_sourcedir}/breeze-start-here-kde-$size.svg \
    %{buildroot}%{_datadir}/icons/hicolor/${size}x${size}/places/start-here.svg
done
install -Dm644 %{_sourcedir}/breeze-start-here-kde-64.svg \
  %{buildroot}%{_datadir}/icons/hicolor/48x48/places/start-here.svg
install -Dm644 %{_sourcedir}/breeze-start-here-kde-64.svg \
  %{buildroot}%{_datadir}/icons/hicolor/scalable/places/start-here.svg
ln -s ../places/start-here.svg \
  %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/start-here.svg
# Breeze fills the @2 directories too; KDE checks them first on scaled displays.
for size in 16 22 24; do
  install -Dm644 %{_sourcedir}/breeze-start-here-kde-$size.svg \
    %{buildroot}%{_datadir}/icons/hicolor/${size}x${size}@2/places/start-here.svg
done
install -Dm644 %{_sourcedir}/breeze-start-here-kde-64.svg \
  %{buildroot}%{_datadir}/icons/hicolor/32x32@2/places/start-here.svg
install -Dm644 %{_sourcedir}/breeze-start-here-kde-96.svg \
  %{buildroot}%{_datadir}/icons/hicolor/48x48@2/places/start-here.svg
for dir in %{buildroot}%{_datadir}/icons/hicolor/*/places; do
  ln -s start-here.svg "$dir/start-here-kde-fedora.svg"
done

%posttrans
# Refresh hicolor's mtime and GTK icon cache so KIconLoader and GTK pick up
# replaced icons immediately even when RPM filetriggers did not run.
touch --no-create %{_datadir}/icons/hicolor &>/dev/null || :
if [ -x %{_bindir}/gtk-update-icon-cache ]; then
  %{_bindir}/gtk-update-icon-cache -f -q %{_datadir}/icons/hicolor &>/dev/null || :
fi

%files
%license breeze-COPYING-ICONS
%{_datadir}/icons/hicolor/*/apps/aurora-logo-icon.*
%{_datadir}/icons/hicolor/*/apps/fedora-logo-icon.*
%{_datadir}/icons/hicolor/*/apps/distributor-logo.*
%{_datadir}/icons/hicolor/*/apps/fedora-asahi-remix-logo.*
%{_datadir}/icons/hicolor/*/apps/fedora-asahi-remix-logo-icon.*
%{_datadir}/icons/hicolor/scalable/apps/start-here.svg
%{_datadir}/icons/hicolor/*/places/start-here.svg
%{_datadir}/icons/hicolor/*/places/start-here-kde-fedora.svg
%{_datadir}/pixmaps/system-logo-white.png
%{_datadir}/pixmaps/fedora_logo_med.png
%{_datadir}/pixmaps/fedora_whitelogo_med.png
%{_datadir}/pixmaps/fedora-logo.png
%{_datadir}/pixmaps/fedora-logo-small.png
%{_datadir}/pixmaps/fedora-gdm-logo.png
%{_datadir}/pixmaps/fedora_whitelogo.svg
%{_datadir}/pixmaps/fedora-logo-sprite.svg
%{_sysconfdir}/favicon.png
%{_datadir}/backgrounds/aurora/

%changelog
* Wed Dec 30 2026 Ryan Murray <ryan@aurorasilicon.org> - 44-5
- Provide compatibility aliases for fedora-logo-icon, distributor-logo,
  fedora-asahi-remix-logo, fedora-asahi-remix-logo-icon, and
  start-here-kde-fedora (plus 48x48, 32x32@2, 48x48@2, and scalable
  start-here/logo SVGs) so systems upgraded from Fedora Asahi Remix do not
  fall back to a generic file icon without touching user settings.
- Provide Aurora artwork at the /usr/share/pixmaps/ paths used by GNOME
  Settings About (fedora_logo_med.png, fedora_whitelogo_med.png), GDM
  (fedora-gdm-logo.png), and SDDM's Fedora Breeze theme (fedora_whitelogo.svg).
- Require hicolor-icon-theme and refresh the hicolor icon cache in %%posttrans.

* Mon Nov 02 2026 Aurora Silicon <hey@djdev.me> - 44-4
- Shorten the spec comments; the installed files are unchanged.

* Mon Nov 02 2026 Aurora Silicon <hey@djdev.me> - 44-3
- Show the KDE logo on the Plasma launcher, as stock Plasma does: start-here
  is now Breeze's start-here-kde artwork instead of the Aurora logo. The Aurora
  logo remains the distribution logo.

* Thu Oct 29 2026 Aurora Silicon <hey@djdev.me> - 44-2
- Provide start-here and system-logo-white.png, which fedora-logos supplied:
  the Plasma launcher and About this System showed blank icons.

* Sun Oct 18 2026 Aurora Silicon <hey@djdev.me> - 1
- Initial Fedora Aurora package.
