%global commit 96749564d3cf0ee6a7e1dcbba0e7a3a51ceff2cd

Name: aurora-control
Version: 1.3
Release: 1%{?dist}
Summary: Change Aurora settings of this Mac, such as the notch area
License: MIT
URL: https://github.com/aurora-silicon/aurora-platform
Source0: aurora-control-%{commit}.tar.gz
BuildArch: noarch
BuildRequires: make python3 systemd-rpm-macros
Requires: python3 polkit systemd

%description
"aurora-control notch on" uses the whole built-in screen, including the area
beside the notch; "aurora-control notch off" keeps the desktop below it. The
change is immediate and is kept after a restart. The person at the Mac needs
no password; over ssh an administrator password is needed. "aurora-control
privacy" does the same for the on-screen camera and microphone indicator;
turning that off always needs an administrator and a restart.

%prep
%autosetup -p1 -n aurora-platform-%{commit}

%build

%check
python3 -m unittest tests.test_control

%install
make install-control DESTDIR=%{buildroot} PREFIX=%{_prefix}

%files
%license LICENSE
%{_bindir}/aurora-control
%dir %{_libexecdir}/aurora
%{_libexecdir}/aurora/aurora-control-helper
%{_datadir}/polkit-1/actions/org.aurorasilicon.control.policy
%{_unitdir}/aurora-control-restore.service
%{_unitdir}/multi-user.target.wants/aurora-control-restore.service
%dir %{_unitdir}/plasmalogin.service.d
%{_unitdir}/plasmalogin.service.d/zz-aurora-control.conf
%{_datadir}/doc/aurora-control/

%changelog
* Tue Dec 29 2026 Ryan Murray <ryan@aurorasilicon.org> - 1.3-1
- Add two choices to "aurora-control privacy": show the indicator for a camera
  with its own light too (camera on|auto), and end recordings when the screen
  goes dark (strict on|off).

* Thu Dec 24 2026 Ryan Murray <ryan@aurorasilicon.org> - 1.2-1
- Restore the saved settings on systems without a desktop too, and say there
  that the text console always stays below the notch.

* Wed Dec 23 2026 Ryan Murray <ryan@aurorasilicon.org> - 1.1-1
- Turn the on-screen camera and microphone indicator on or off and choose its
  style with "aurora-control privacy".

* Tue Dec 22 2026 Ryan Murray <ryan@aurorasilicon.org> - 1.0-2
- Do not write the notch setting again at login when it is right already.

* Tue Dec 22 2026 Ryan Murray <ryan@aurorasilicon.org> - 1.0-1
- Package aurora-control from aurora-platform: show or hide the notch area of
  the built-in screen with one command.
