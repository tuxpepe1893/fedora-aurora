# j715-1tr-preflight.sh is copied to macOS Recovery, where bash is /bin/bash.
%global __brp_mangle_shebangs_exclude_from ^%{_prefix}/lib/aurora-whole-disk/j715-1tr-preflight\.sh$

Name: aurora-whole-disk
Version: 0.1.0
Release: 1%{?dist}
Summary: Experimental whole-disk migration tooling for Aurora on Apple Silicon
License: MIT
URL: https://github.com/aurora-silicon/aurora-installer
BuildArch: noarch
BuildRequires: systemd-rpm-macros
Requires: python3 systemd dracut util-linux btrfs-progs e2fsprogs kmod

Source0: aurora_whole_disk.py
Source1: apfs_ro.py
Source2: initramfs-runner.sh
Source3: j715-1tr-preflight.sh
Source4: aurora-whole-disk-move.service
Source5: aurora-whole-disk-claim.service
Source6: aurora-whole-disk-grow-luks.service
Source7: dracut-module-setup.sh
Source8: aurora-whole-disk-initramfs.sh

%description
Whole-disk space reclamation tooling for Aurora on Apple Silicon Macs:
aurora-whole-disk CLI (with apfs_ro helper), the 90aurora-whole-disk Fedora
dracut module for encrypted LUKS2 Btrfs shrink/move/claim, the Bash 3.2
Recovery preflight script (j715-1tr-preflight.sh), and the systemd services
that move partitions, claim reclaimed space, and grow an encrypted root.

%prep
%setup -q -c -T

%build

%install
install -Dm0644 %{SOURCE0} %{buildroot}%{_prefix}/lib/aurora-whole-disk/aurora_whole_disk.py
install -Dm0644 %{SOURCE1} %{buildroot}%{_prefix}/lib/aurora-whole-disk/apfs_ro.py
install -Dm0755 %{SOURCE2} %{buildroot}%{_prefix}/lib/aurora-whole-disk/initramfs-runner
install -Dm0755 %{SOURCE3} %{buildroot}%{_prefix}/lib/aurora-whole-disk/j715-1tr-preflight.sh

install -d %{buildroot}%{_bindir}
cat > %{buildroot}%{_bindir}/aurora-whole-disk <<'EOF'
#!/bin/sh
exec %{_bindir}/python3 -I %{_prefix}/lib/aurora-whole-disk/aurora_whole_disk.py "$@"
EOF
chmod 0755 %{buildroot}%{_bindir}/aurora-whole-disk

install -Dm0644 %{SOURCE4} %{buildroot}%{_unitdir}/aurora-whole-disk-move.service
install -Dm0644 %{SOURCE5} %{buildroot}%{_unitdir}/aurora-whole-disk-claim.service
install -Dm0644 %{SOURCE6} %{buildroot}%{_unitdir}/aurora-whole-disk-grow-luks.service
for u in aurora-whole-disk-move.service aurora-whole-disk-claim.service aurora-whole-disk-grow-luks.service; do
  sed -i 's#/usr/bin/aurora-whole-disk#%{_bindir}/aurora-whole-disk#' %{buildroot}%{_unitdir}/$u
done

install -Dm0755 %{SOURCE7} %{buildroot}%{_prefix}/lib/dracut/modules.d/90aurora-whole-disk/module-setup.sh
sed -i -e 's#@PREFIX@#%{_prefix}#g' \
       -e 's#@LIBDIR@#%{_prefix}/lib/aurora-whole-disk#g' \
       -e 's#@PYTHON@#%{_bindir}/python3#g' \
       %{buildroot}%{_prefix}/lib/dracut/modules.d/90aurora-whole-disk/module-setup.sh
install -Dm0755 %{SOURCE8} %{buildroot}%{_prefix}/lib/dracut/modules.d/90aurora-whole-disk/aurora-whole-disk-initramfs.sh

%post
%systemd_post aurora-whole-disk-move.service aurora-whole-disk-claim.service

%preun
%systemd_preun aurora-whole-disk-move.service aurora-whole-disk-claim.service

%postun
%systemd_postun aurora-whole-disk-move.service aurora-whole-disk-claim.service

%files
%{_bindir}/aurora-whole-disk
%dir %{_prefix}/lib/aurora-whole-disk
%{_prefix}/lib/aurora-whole-disk/aurora_whole_disk.py
%{_prefix}/lib/aurora-whole-disk/apfs_ro.py
%{_prefix}/lib/aurora-whole-disk/initramfs-runner
%{_prefix}/lib/aurora-whole-disk/j715-1tr-preflight.sh
%{_unitdir}/aurora-whole-disk-move.service
%{_unitdir}/aurora-whole-disk-claim.service
%{_unitdir}/aurora-whole-disk-grow-luks.service
%dir %{_prefix}/lib/dracut/modules.d/90aurora-whole-disk
%{_prefix}/lib/dracut/modules.d/90aurora-whole-disk/module-setup.sh
%{_prefix}/lib/dracut/modules.d/90aurora-whole-disk/aurora-whole-disk-initramfs.sh

%changelog
* Wed Dec 23 2026 David Tal <95068538+tuxpepe1893@users.noreply.github.com> - 0.1.0-1
- Initial package from aurora-installer eval/j715-whole-disk (ab06670e).
