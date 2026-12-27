# j715-1tr-preflight.sh is copied to macOS Recovery, where bash is /bin/bash.
%global __brp_mangle_shebangs_exclude_from ^%{_prefix}/lib/aurora-whole-disk/j715-1tr-preflight\.sh$

Name: aurora-whole-disk
Version: 0.1.0
Release: 2%{?dist}.j715.1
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

%build

%install
install -Dm0644 "$RPM_SOURCE_DIR/%{basename:%{SOURCE0}}" "$RPM_BUILD_ROOT"%{_prefix}/lib/aurora-whole-disk/aurora_whole_disk.py
install -Dm0644 "$RPM_SOURCE_DIR/%{basename:%{SOURCE1}}" "$RPM_BUILD_ROOT"%{_prefix}/lib/aurora-whole-disk/apfs_ro.py
install -Dm0755 "$RPM_SOURCE_DIR/%{basename:%{SOURCE2}}" "$RPM_BUILD_ROOT"%{_prefix}/lib/aurora-whole-disk/initramfs-runner
install -Dm0755 "$RPM_SOURCE_DIR/%{basename:%{SOURCE3}}" "$RPM_BUILD_ROOT"%{_prefix}/lib/aurora-whole-disk/j715-1tr-preflight.sh

install -d "$RPM_BUILD_ROOT"%{_bindir}
cat > "$RPM_BUILD_ROOT"%{_bindir}/aurora-whole-disk <<'EOF'
#!/bin/sh
exec %{_bindir}/python3 -I %{_prefix}/lib/aurora-whole-disk/aurora_whole_disk.py "$@"
EOF
chmod 0755 "$RPM_BUILD_ROOT"%{_bindir}/aurora-whole-disk

install -Dm0644 "$RPM_SOURCE_DIR/%{basename:%{SOURCE4}}" "$RPM_BUILD_ROOT"%{_unitdir}/aurora-whole-disk-move.service
install -Dm0644 "$RPM_SOURCE_DIR/%{basename:%{SOURCE5}}" "$RPM_BUILD_ROOT"%{_unitdir}/aurora-whole-disk-claim.service
install -Dm0644 "$RPM_SOURCE_DIR/%{basename:%{SOURCE6}}" "$RPM_BUILD_ROOT"%{_unitdir}/aurora-whole-disk-grow-luks.service
for u in aurora-whole-disk-move.service aurora-whole-disk-claim.service aurora-whole-disk-grow-luks.service; do
  sed -i 's#/usr/bin/aurora-whole-disk#%{_bindir}/aurora-whole-disk#' "$RPM_BUILD_ROOT"%{_unitdir}/$u
done

install -Dm0755 "$RPM_SOURCE_DIR/%{basename:%{SOURCE7}}" "$RPM_BUILD_ROOT"%{_prefix}/lib/dracut/modules.d/90aurora-whole-disk/module-setup.sh
sed -i -e 's#@PREFIX@#%{_prefix}#g' \
       -e 's#@LIBDIR@#%{_prefix}/lib/aurora-whole-disk#g' \
       -e 's#@PYTHON@#%{_bindir}/python3#g' \
       "$RPM_BUILD_ROOT"%{_prefix}/lib/dracut/modules.d/90aurora-whole-disk/module-setup.sh
install -Dm0755 "$RPM_SOURCE_DIR/%{basename:%{SOURCE8}}" "$RPM_BUILD_ROOT"%{_prefix}/lib/dracut/modules.d/90aurora-whole-disk/aurora-whole-disk-initramfs.sh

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
* Sun Dec 27 2026 J715 integration <integration@j715.invalid> - 0.1.0-2.j715.1
- Stage installer 89ea24387ee1 with async discard handling and hardened 1TR checks.
