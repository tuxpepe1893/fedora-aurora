%global selinuxtype targeted
%global modulename aurora_sep

Name: aurora-sep
Version: 1
Release: 42%{?dist}
Summary: SEP trusted-key and fingerprint integration for Aurora
License: GPL-2.0-only
URL: https://github.com/aurora-silicon/linux
Source0: load-driver
Source1: aurora-sep.service
Source2: fprintd-aurora.conf
Source3: README.md
Source4: XART-SAFETY.md
Source5: aurora-sep-ready
Source6: aurora-sep-ready.service
Source7: fprintd-no-timeout.conf.in
Source8: aurora-touchid-setup
Source9: extract-mesa-calibration
Source10: 90-aurora-sep.conf
Source11: aurora-sep.timer
Source12: aurora-sep-load.conf
Source13: aurora_sep.te
Source14: aurora_sep.fc
Source15: sensor-present
Source16: aurora-sep-greeter-fingerprint
Source17: aurora-sep-greeter-fingerprint.service
Source18: logind-aurora-sep.conf
Source19: OS-IDENTITY.md
Source20: aurora-touchid-setup.service
Source21: touchid-setup-needed
Source22: authselect-vendor-local
Source23: powerdevilrc
Source25: aurora-sep
Source26: sleep-aurora-sep.conf
Source27: 20-aurora-suspend.conf
Source28: aurora-sep-identity-mirror
Source29: aurora-sep-identity-mirror.service
BuildArch: noarch
BuildRequires: systemd-rpm-macros fprintd authselect-libs
BuildRequires: selinux-policy-devel make bzip2
Requires: coreutils fprintd keyutils kmod python3 util-linux grep findutils gawk
Requires: libfprint(aurora-sep) = 5
Requires: fprintd(aurora-sep) = 1
# A password re-arms Touch ID after a lockout: the PAM module the vendor
# profile puts after pam_unix, and its service.
Requires: aurora-touchid-rearm
# aurora-xart reset-touchid starts Touch ID over when its keybag is stuck.
Requires: aurora-xart
# Recovers a host-state store that a power cut left short, before the loader
# starts apple_sep; the driver refuses such a file and Touch ID stays dead.
Requires: aurora-sep-host-state
# Holds the packaged kernel to one with the module-based SEP driver, and
# leaves a kernel installed outside RPM alone; the units skip a kernel
# without a loadable apple_sep.
Requires: (kernel-aurora-core >= 7.2.10-5 if kernel-aurora-core)
Requires: (%{name}-selinux = %{version}-%{release} if selinux-policy-%{selinuxtype})
# Only for aurora-sep-greeter-fingerprint.service, which is off by default.
Suggests: /usr/bin/gresource
%{?systemd_requires}

%description
Loads the SEP module after persistent storage is mounted and verifies trusted
key sealing and unsealing. On machines with a fingerprint reader, the package
also prepares per-device calibration, activates Touch ID before fprintd starts
and lets fprintd use the Aurora libfprint driver. Touch ID is reported ready
only when the sensor attached, the fingerprints were restored and a match can
save its state. Initialization runs in the background without holding up the
desktop. A fingerprint or the password unlocks the lock screen and answers
sudo and polkit; the login screen, the console login, su and ssh ask for the
password. A short press of the power button, which is the Touch ID sensor,
suspends.

%package selinux
Summary: SELinux policy module for the Apple SEP fingerprint device
Requires: selinux-policy-%{selinuxtype}
Requires(post): selinux-policy-%{selinuxtype}
Requires(post): policycoreutils
Requires(postun): libselinux-utils policycoreutils
%{?selinux_requires}

%description selinux
Labels /dev/sep-bio, the Apple SEP driver's Touch ID device, and lets fprintd
open it and read the lid switch from input event devices. The units' helpers
may open and query the device. The targeted policy otherwise leaves the
device as device_t, which fprintd may not open.

%prep
%setup -q -c -T
cp -p %{SOURCE3} %{SOURCE4} %{SOURCE19} .
cp -p %{SOURCE13} %{SOURCE14} .

%build
%make_build -f %{_datadir}/selinux/devel/Makefile %{modulename}.pp
bzip2 -9 %{modulename}.pp

%install
unit() {
    install -Dpm0755 "$1" %{buildroot}%{_libexecdir}/"$3"
    install -Dpm0644 "$2" %{buildroot}%{_unitdir}/"${2##*/}"
    sed -i "s|/usr/local/sbin/$3|%{_libexecdir}/$3|" %{buildroot}%{_unitdir}/"${2##*/}"
    if grep -q /usr/local %{buildroot}%{_unitdir}/"${2##*/}"; then exit 1; fi
}
unit %{SOURCE0} %{SOURCE1} aurora-sep-load
unit %{SOURCE5} %{SOURCE6} aurora-sep-ready
unit %{SOURCE16} %{SOURCE17} aurora-sep-greeter-fingerprint
unit %{SOURCE28} %{SOURCE29} aurora-sep-identity-mirror
install -Dpm0644 %{SOURCE11} %{buildroot}%{_unitdir}/aurora-sep.timer
install -Dpm0644 %{SOURCE12} %{buildroot}%{_prefix}/lib/modprobe.d/aurora-sep-load.conf
install -Dpm0755 %{SOURCE25} %{buildroot}%{_bindir}/aurora-sep
install -Dpm0755 %{SOURCE8} %{buildroot}%{_sbindir}/aurora-touchid-setup
install -Dpm0755 %{SOURCE21} %{buildroot}%{_libexecdir}/aurora/touchid-setup-needed
install -Dpm0644 %{SOURCE20} %{buildroot}%{_unitdir}/aurora-touchid-setup.service
sed -i 's|^ExecStart=/usr/sbin/|ExecStart=%{_sbindir}/|' %{buildroot}%{_unitdir}/aurora-touchid-setup.service
install -Dpm0755 %{SOURCE9} %{buildroot}%{_libexecdir}/aurora/extract-mesa-calibration
install -Dpm0755 %{SOURCE15} %{buildroot}%{_libexecdir}/aurora-sep-sensor-present
install -Dpm0644 %{SOURCE10} %{buildroot}%{_prefix}/lib/dracut/dracut.conf.d/90-aurora-sep.conf
install -Dpm0644 %{SOURCE2} %{buildroot}%{_unitdir}/fprintd.service.d/aurora-sep.conf
install -Dpm0644 %{SOURCE18} %{buildroot}%{_prefix}/lib/systemd/logind.conf.d/50-aurora-sep.conf
# Common policy applies even when SEP initialization is skipped or fails.
install -Dpm0644 %{SOURCE27} %{buildroot}%{_prefix}/lib/systemd/sleep.conf.d/20-aurora-suspend.conf
# Ordering only: never start a disabled loader or retry a failed load.
for unit in systemd-suspend systemd-hybrid-sleep systemd-suspend-then-hibernate; do
    install -Dpm0644 %{SOURCE26} %{buildroot}%{_unitdir}/$unit.service.d/aurora-sep.conf
done
install -Dpm0644 %{SOURCE23} %{buildroot}%{_sysconfdir}/xdg/powerdevilrc
# The vendor authselect profile is built at install time from the installed
# authselect (see authselect-vendor-local); list its files as ghosts.
install -Dpm0755 %{SOURCE22} %{buildroot}%{_libexecdir}/aurora/authselect-vendor-local
vendor=%{_datadir}/authselect/vendor/local
install -d %{buildroot}$vendor
# A ghost directory too: an empty vendor profile would hide the default one.
echo "%ghost %dir $vendor" >authselect-vendor.files
for f in %{_datadir}/authselect/default/local/* .aurora-sep; do
    name=${f##*/}
    case $name in
    system-auth|password-auth|.aurora-sep) touch %{buildroot}$vendor/$name ;;
    *) ln -s $f %{buildroot}$vendor/$name ;;
    esac
    echo "%ghost $vendor/$name" >>authselect-vendor.files
done
grep -qx "%ghost $vendor/system-auth" authselect-vendor.files
grep -qx 'ExecStart=%{_libexecdir}/fprintd' %{_unitdir}/fprintd.service
sed 's|@FPRINTD@|%{_libexecdir}/fprintd|' %{SOURCE7} \
    >%{buildroot}%{_unitdir}/fprintd.service.d/50-aurora-sep-no-timeout.conf
install -d %{buildroot}%{_presetdir}
# The greeter unit is not listed, so it stays off until enabled.
echo 'enable aurora-sep.timer' >%{buildroot}%{_presetdir}/80-aurora-sep.preset
install -Dpm0644 %{modulename}.pp.bz2 \
    %{buildroot}%{_datadir}/selinux/packages/%{selinuxtype}/%{modulename}.pp.bz2

%triggerin -- authselect-libs
# Rebuild the vendor authselect profile from the installed default profile
# whenever either package is installed or updated.
%{_libexecdir}/aurora/authselect-vendor-local || :

%post
%systemd_post aurora-sep.timer aurora-sep.service aurora-sep-ready.service aurora-sep-identity-mirror.service aurora-touchid-setup.service aurora-sep-greeter-fingerprint.service

%preun
%systemd_preun aurora-sep.timer aurora-sep.service aurora-sep-ready.service aurora-sep-identity-mirror.service aurora-touchid-setup.service aurora-sep-greeter-fingerprint.service

%postun
if [ "$1" -eq 0 ] && [ -e %{_sysconfdir}/authselect/authselect.conf ]; then
    # Back to authselect's own profile, as its package does after a profile
    # change; files authselect added since are not ghosts, so remove them too.
    rm -rf %{_datadir}/authselect/vendor/local
    find %{_datadir}/authselect -mindepth 2 -type f -printf '%%P\n' -exec sha256sum {} + |
        sha256sum >%{_datadir}/authselect/checksum 2>/dev/null || :
    authselect apply-changes >/dev/null 2>&1 || :
fi
# The handoff is once per boot, so do not restart the loader on upgrade.
%systemd_postun aurora-sep.timer aurora-sep.service aurora-sep-ready.service aurora-sep-identity-mirror.service aurora-touchid-setup.service aurora-sep-greeter-fingerprint.service

%posttrans
# The loader only attaches once. Repair a missing or stale mirror before
# the first reboot with the new Stage 2, even if SEP already ran this boot.
# The systemd file trigger can reload units after this scriptlet.
if [ -d /run/systemd/system ]; then
    for diag in /sys/bus/platform/devices/*.sep/diag/os_identity; do
        [ -f "$diag" ] || continue
        systemctl daemon-reload || exit 1
        systemctl start aurora-sep-identity-mirror.service || exit 1
        break
    done
fi

%pre selinux
%selinux_relabel_pre -s %{selinuxtype}

%post selinux
%selinux_modules_install -s %{selinuxtype} %{_datadir}/selinux/packages/%{selinuxtype}/%{modulename}.pp.bz2

%postun selinux
%selinux_modules_uninstall -s %{selinuxtype} %{modulename}
if [ "$1" -eq 0 ] && selinuxenabled 2>/dev/null; then
    for d in /dev/sep-bio /dev/sep-key /dev/sep-bio-rearm; do
        [ -c "$d" ] && restorecon "$d" || :
    done
fi

%posttrans selinux
%selinux_relabel_post -s %{selinuxtype}
# udev labels the device when the driver creates it; label one that exists.
if selinuxenabled 2>/dev/null; then
    for d in /dev/sep-bio /dev/sep-key /dev/sep-bio-rearm; do
        [ -c "$d" ] && restorecon "$d" || :
    done
fi
# The loader runs in its own domain from 1-18; label an installed copy now so
# the next boot starts it there.
if selinuxenabled 2>/dev/null && [ -f %{_libexecdir}/aurora-sep-load ]; then
    restorecon %{_libexecdir}/aurora-sep-load || :
fi
# Copies that aurora-sep-host-state's repair kept hold the same secrets as the
# store: give an existing quarantine directory and its files the state type.
if selinuxenabled 2>/dev/null && [ -d /var/lib/aurora-sep-quarantine ]; then
    restorecon -RF /var/lib/aurora-sep-quarantine || :
fi
# Move the driver's state files from var_lib_t to their own type. Only the
# labels change: the files are never moved, rewritten or removed.
if selinuxenabled 2>/dev/null; then
    for f in /var/lib/apple-sep-catacomb-master.bin \
             /var/lib/apple-sep-catacomb-owner.bin \
             /var/lib/apple-sep-catacomb-user.bin \
             /var/lib/aurora-sep-keybag.bin \
             /var/lib/aurora-sep-refkey.bin \
             /var/lib/aurora-sep-refkey-v2.bin \
             /var/lib/aurora-sep-host-state.bin \
             /var/lib/aurora-sep-xart-owned.bin \
             /var/lib/aurora-sep-xart-allow-once.bin \
             /var/lib/aurora-sep-xart-policy-previous.bin \
             /var/lib/aurora-sep-touchid-lockout.bin; do
        [ -f "$f" ] && restorecon -F "$f" || :
    done
fi

%files -f authselect-vendor.files
%doc README.md XART-SAFETY.md OS-IDENTITY.md
%{_libexecdir}/aurora-sep-load
%{_libexecdir}/aurora-sep-ready
%{_bindir}/aurora-sep
%{_libexecdir}/aurora-sep-greeter-fingerprint
%{_libexecdir}/aurora-sep-identity-mirror
%{_sbindir}/aurora-touchid-setup
%{_libexecdir}/aurora/touchid-setup-needed
%{_libexecdir}/aurora/extract-mesa-calibration
%{_libexecdir}/aurora/authselect-vendor-local
%{_prefix}/lib/systemd/logind.conf.d/50-aurora-sep.conf
%config(noreplace) %{_sysconfdir}/xdg/powerdevilrc
%{_libexecdir}/aurora-sep-sensor-present
%{_prefix}/lib/dracut/dracut.conf.d/90-aurora-sep.conf
%{_prefix}/lib/modprobe.d/aurora-sep-load.conf
%{_unitdir}/aurora-sep.service
%{_unitdir}/aurora-sep-ready.service
%{_unitdir}/aurora-touchid-setup.service
%{_unitdir}/aurora-sep-greeter-fingerprint.service
%{_unitdir}/aurora-sep-identity-mirror.service
%{_unitdir}/aurora-sep.timer
%dir %{_unitdir}/fprintd.service.d
%{_unitdir}/fprintd.service.d/aurora-sep.conf
%{_unitdir}/fprintd.service.d/50-aurora-sep-no-timeout.conf
%dir %{_prefix}/lib/systemd/sleep.conf.d
%{_prefix}/lib/systemd/sleep.conf.d/20-aurora-suspend.conf
%dir %{_unitdir}/systemd-suspend.service.d
%{_unitdir}/systemd-suspend.service.d/aurora-sep.conf
%dir %{_unitdir}/systemd-hybrid-sleep.service.d
%{_unitdir}/systemd-hybrid-sleep.service.d/aurora-sep.conf
%dir %{_unitdir}/systemd-suspend-then-hibernate.service.d
%{_unitdir}/systemd-suspend-then-hibernate.service.d/aurora-sep.conf
%{_presetdir}/80-aurora-sep.preset

%files selinux
%{_datadir}/selinux/packages/%{selinuxtype}/%{modulename}.pp.bz2
%ghost %verify(not md5 size mode mtime) %{_sharedstatedir}/selinux/%{selinuxtype}/active/modules/200/%{modulename}

%changelog
* Thu Dec 24 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-42
- powerdevilrc: lower the panel to 60 % instead of 30 % when the battery is
  low, about as bright as before now that KDE's brightness steps look even.

* Mon Dec 21 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-41
- aurora-sep-ready: when the driver reports diag/restore=refused, name the
  likely cause (an OS-identity mismatch after a Stage 2 update) and the fix
  (start aurora-sep-identity-mirror.service and reboot; do not re-enrol)
  instead of saying the restore did not run.

* Thu Dec 17 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-40
- aurora-sep-identity-mirror: read apple_sep.os-uuid-hi/-lo written with
  dashes, which the kernel takes as the same parameters.

* Thu Dec 17 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-39
- aurora-sep-identity-mirror: after the driver attaches, mirror an explicit
  apple_sep.os_uuid_hi/lo identity to aurora/sep-os-identity on the system
  ESP for aura Stage 2, and remove that file when the kernel uses
  /chosen/apfs-preboot-uuid. Started by aurora-sep.service.

* Wed Dec 16 2026 Aurora Silicon <hey@djdev.me> - 1-38
- authselect-vendor-local: gate the pam_unix default=2 jump and pam_permit.so
  behind with-fingerprint in system-auth and password-auth so disabling
  with-fingerprint keeps pam_unix sufficient instead of skipping pam_deny.so.

* Sun Dec 06 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-37
- aurora-touchid-setup and extract-mesa-calibration read the ESP PARTUUID from
  /chosen/aurora,efi-system-partition first, asahi,efi-system-partition
  second (LEGACY-ASAHI(2027-02-28)).

* Mon Nov 23 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-36
- aurora-touchid-setup and extract-mesa-calibration (without an input)
  read the iBootSystemContainer partition of the disk that holds the
  system ESP (the device tree's ESP PARTUUID, else the vfat file system at
  /boot/efi or /boot), found by its GPT name with lsblk, instead of
  /dev/disk/by-partlabel/iBootSystemContainer, which can name a partition
  on a disk plugged in later. They refuse cleanly when that disk is not
  known, is removable or external, or does not hold exactly one.

* Mon Nov 23 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-35
- aurora-touchid-setup: read only the factory records it uses (FSC2-,
  MSRk-, seal-, trustobject-), each only up to its logical size instead of
  its whole extent, and at most 64 MiB of them in all; refuse a container
  that claims more blocks than its partition holds. Tree records too short
  for their fields, a tree block reached twice and more than 65536
  file-system records (16 MiB) are refused, so the carved record is used
  instead of the tool stopping with a traceback.

* Sun Nov 22 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-34
- aurora-sep-selinux: /var/lib/aurora-sep-quarantine and the store copies in
  it get aurora_sep_state_t, like the store itself, instead of var_lib_t. A
  new directory gets it from a named type transition for the repair helper
  (aurora-sep-host-state); an existing one is relabelled on upgrade. Module
  aurora_sep 1.6.0.

* Sat Nov 21 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-33
- Require aurora-sep-host-state: its repair unit runs before aurora-sep.service
  and recovers /var/lib/aurora-sep-host-state.bin when a power cut left a
  prefix of it (aurora-sep-userspace#36). Without it the driver refuses the
  short file and Touch ID stays dead until it is recovered by hand.

* Fri Nov 20 2026 Diljit Singh <hey@djdev.me> - 1-32
- SEP writes are always on: drop /usr/lib/modprobe.d/aurora-sep.conf
  (options apple_sep xart_writes=1 provision_keybag=1). It existed only so
  that /etc/modprobe.d/aurora-sep.conf could replace it with a read-only
  setting, which is no longer offered. apple_sep has no xart_writes or
  provision_keybag parameter (aurora-silicon/linux#2591) and ignores a stale
  value; on older kernels both default to 1, so writes stay on, but a
  leftover 0 still applies there and should be removed (XART-SAFETY.md).
- aurora-sep status and aurora-sep-ready name the cases in which the xART
  store is read-only (the key-store-only initrd phase, a failed writable
  reopen, or a leftover xart_writes setting under an older kernel) instead
  of offering xart_writes=0 as a setting.
  XART-SAFETY.md and README.md no longer describe a read-only install.

* Fri Nov 20 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-31
- load-driver probes trusted keys once, after diag/keystore says the
  enclave's bring-up has ended, instead of retrying every 0.1 s for up to
  120 s: the driver's answer is final once the bring-up has ended. A key
  store that did not open stops it at once, without a probe; a failed probe
  names the key store and keybag states.

* Thu Nov 12 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-30
- aurora-touchid-setup reads the M5 (T8142) factory seal, whose MANB holds
  its objects in a SEQUENCE because one name repeats (two scrt SEP
  certificates); a repeated name there is dropped, a repeat in a SET is
  still refused (alarm-aurora#253).

* Thu Nov 12 2026 Diljit Singh <hey@djdev.me> - 1-29
- Request only mem on suspend and reset MemorySleepMode to empty, preserving
  explicit kernel/user mode selection without standby/freeze retries on refusal.
  Install the common vendor policy independently of SEP activation and retain
  After-only SEP ordering on the three suspend units.

* Wed Nov 11 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-28
- load-driver finishes the key-store-only attach that the aurora-sep-luks
  initrd starts (keystore_only 1, or 2 for a password-unlocked root) instead
  of loading the driver a second time.
- The vendor profile's system-auth runs pam_aurora_sep_fde after a pam_unix
  password change, so passwd and GNOME Settings also change the user's disk
  password on Secure Enclave LUKS2 volumes (aurora-sep-luks).
- SELinux 1.5.0: aurora-sep-fde-passwd gets its own domain, entered from
  passwd_t; systemd-cryptsetup (lvm_t) may use the re-arm node for
  password-sealed volumes opened after the switch to the real root.

* Tue Nov 10 2026 Diljit Singh <hey@djdev.me> - 1-27
- load-driver stops at once when the driver reports this boot's identity
  keybag as failed (diag/keybag), as after a Touch ID setup interrupted
  under an older M1 kernel: no trusted key can be sealed then, so it no
  longer holds the boot for its whole ready timeout. It names aurora-xart
  status, which explains the state and the fix.

* Tue Nov 10 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-26
- Ship aurora-sep (aurora-sep status), the read-only SEP state self-check
  from aurora-silicon/linux tools/aurora-sep.

* Tue Nov 10 2026 Diljit Singh <hey@djdev.me> - 1-25
- load-driver returns at once when the kernel enabled no SEP (no *.sep
  platform device, as on a board without an apple_sep profile) instead
  of holding the boot for its whole ready timeout.

* Tue Nov 10 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-24
- SELinux 1.4.3: confined login users (staff_t, user_t, ...) and their
  ssh-agent domains may use /dev/sep-key, and a confined ssh-agent may
  create its OpenSSH 10.1+ socket directory ~/.ssh/agent/.

* Mon Nov 09 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-23
- SELinux 1.4.2: label /dev/sep-key (Secure Enclave P-256 keys) with its own
  type, and let the confined ssh client, ssh-agent and ssh-keygen use it.

* Sun Nov 08 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-22
- A password re-arms Touch ID after a lockout: the vendor profile's
  system-auth and password-auth run pam_aurora_touchid straight after a
  pam_unix success (aurora-touchid-rearm), and keep pam_unix's result.
- SELinux 1.4.1: label /dev/sep-bio-rearm, the driver's lockout record and
  aurora-touchid-rearm's socket, and confine aurora-touchid-rearm to its own
  domain; it runs with NoNewPrivileges, so allow systemd's bounded transition
  into its domain and its pam_unix's into chkpwd_t.

* Sat Nov 07 2026 Diljit Singh <hey@djdev.me> - 1-21
- Require aurora-xart, whose reset-touchid starts Touch ID over when the
  keybag is stuck, such as an M1 Mac left with an unfinished keybag create by
  a kernel that guarded it. The documentation points to it instead of
  install-aurora-sep.sh --reset-touchid, which Fedora does not ship.
- Load apple_sep without options on the modprobe command line, which
  overrode modprobe.d, so a read-only xart_writes=0 in
  /etc/modprobe.d/aurora-sep.conf never took effect. The defaults, writes and
  provisioning on, ship as /usr/lib/modprobe.d/aurora-sep.conf, which that
  file replaces.
- XART-SAFETY.md: a reinstall or rollback that loses the xART guard's list
  leaves the earlier records protected; Touch ID is set up again with
  aurora-xart reset-touchid. It no longer suggests putting a saved list back.

* Fri Nov 06 2026 Aurora Silicon contributors - 1-20
- XART-SAFETY.md: the kernel now leaves the xART guard off on M1 Macs, so
  they no longer need xart_guard=0 for Touch ID.

* Tue Nov 03 2026 Aurora Silicon contributors - 1-19
- Offer Touch ID to sudo and polkit as well as the lock screen, and not to the
  console login, su or ssh: authselect's "local" profile is replaced by a
  vendor copy whose system-auth offers a fingerprint only to sudo, sudo-i and
  polkit-1. The copy is rebuilt from the installed authselect whenever either
  package changes, and existing installs regenerate their PAM files.
- Install the logind power-key drop-in instead of shipping it as
  documentation: a short press suspends, a 5 s press powers off.
- Default Plasma's power button to suspend; holding it still opens the logout
  screen.

* Tue Nov 03 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-18
- SELinux: run aurora-sep-load in its own domain, aurora_sep_load_t, with the
  same unconfined access it had as unconfined_service_t. Its probe keys then
  carry that label, and a root process that lists /proc/keys while the probe
  runs (the GDM session worker at an automatic login) is still denied view
  of them, but the denial is no longer logged. This removes the boot AVC on
  Macs where GDM starts before the probe ends.

* Mon Nov 02 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-17
- SELinux: give the driver's state files in /var/lib their own type,
  aurora_sep_state_t, label them so when the kernel creates them, relabel
  existing ones on upgrade, and let fprintd and modprobe use them. Touch ID
  enrolment no longer fails under enforcing with "no durable Catacomb or
  identity-bag binding".
- Turn on authselect's with-fingerprint once on Macs with a sensor, so
  Fingerprint Login shows in GNOME Settings; a later opt-out is kept.

* Sat Oct 31 2026 Aurora Silicon contributors - 1-16
- Rebuild the v4/v5 integration for Fedora 45 alongside Fedora 44

* Fri Oct 30 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-14
- Replace the every-boot prepare-sep-calibration with aurora-touchid-setup,
  which runs only when a Touch ID file is missing, when the enclave refused
  one this boot (once per boot, started by aurora-sep-ready), or by hand,
  with --check and --force-rebuild
- Rebuild the sealed calibration and the sensor's signed root key from the
  Mac's factory records on the Hardware volume (Erik Bourget's reader), and
  install a carved comb record as it is on M1 and M2
- Read the fingerprint firmware-name list as the driver does: the first
  entry is the calibration and the second the sensor's root key

* Fri Oct 30 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-13
- prepare-sep-calibration reads the fingerprint firmware-name as a list and
  takes the calibration entry, so the J616s, which also names its MSRk
  record, gets its calibration again

* Fri Oct 30 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-12
- Wait for the enclave bring-up before the trusted-key probe, so the probe no
  longer holds the kernel key lock and stalls every service start at boot

* Fri Oct 30 2026 Aurora Silicon <ryan@aurorasilicon.org> - 1-11
- prepare-sep-calibration installs only a comb record and only over a file
  it installed: a standalone FSC2 image is no longer written over the sealed
  calibration on the MacBook Neo, where the enclave refused it (0x1c)
- Release 11 stays above the linux tree's kit spec at 1-10

* Thu Oct 29 2026 Aurora Silicon <ryan@aurorasilicon.org> - 1-9
- Update to tools/aurora-sep from aurora-silicon/linux integration/aurora:
  Touch ID is ready only once the sensor attached, the fingerprints were
  restored and the xART guard lets a match save its state, with the reason
  when it is not
- Ship the opt-in GNOME login screen fingerprint unit, off by default, and
  the logind power-button snippet as documentation only
- Move the policy module to aurora-sep-selinux, which upgrades the one the
  linux tree built, and use the same policy text as that tree
- Require kernel-aurora-core only when it is installed, so the package also
  installs beside a kernel from outside RPM

* Mon Oct 19 2026 Aurora Silicon <hey@djdev.me> - 1-6
- Label the SEP biometric device and permit fprintd access under SELinux

* Mon Oct 19 2026 Aurora Silicon <hey@djdev.me> - 1-5
- Wait for the modular running kernel during an upgrade

* Mon Oct 19 2026 Aurora Silicon <hey@djdev.me> - 1-4
- Initialize SEP from the mounted root and prepare local calibration
