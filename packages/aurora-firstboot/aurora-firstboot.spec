%global commit 1b4b77a74210efe50121ddaebb59aecc7d4b14e2
%global selinuxtype targeted
Name: aurora-firstboot
Version: 0.1.13
Release: 34.j715owner1%{?dist}
Summary: Aurora per-install root encryption and Linux account setup
License: MIT
URL: https://github.com/aurora-silicon/aurora-platform
Source0: aurora-firstboot-%{commit}.tar.gz
BuildArch: noarch
BuildRequires: python3
BuildRequires: make systemd-rpm-macros
Requires: bash cryptsetup >= 2.8 btrfs-progs util-linux coreutils systemd python3 shadow-utils sudo kbd procps-ng
Requires: dracut policycoreutils selinux-policy-targeted
%{?selinux_requires_min}
Requires(posttrans): policycoreutils libselinux-utils
# The Plasma Setup drop-in moved here from aurora-remix-scripts.
Conflicts: aurora-remix-scripts < 44-5

%description
Shared first-boot account setup and per-install Btrfs encryption. The image
producer supplies immutable filesystem identities and explicit fresh-image
markers; installing this package alone does not arm encryption or setup.

%package -n aurora-power-budget
Summary: CPU power budget for the power-saver profile on Apple silicon
Requires: python3 systemd
Requires: (tuned-ppd or power-profiles-daemon)

%description -n aurora-power-budget
Gives the Power Saver profile a real CPU power limit, like macOS Low Power
Mode: every 100 ms a budget from the device tree energy model is spent on
the frequency steps that buy the most CPU capacity per milliwatt, and each
cluster is capped to its share.
aurora-power-modes drives the rest of each profile: in Power Saver the
realtime threads lose their top-clock floor and the PCIe links use L1.1/L1.2;
every kernel platform-profile handler follows the profile (tuned-ppd does
not drive them on device tree boots); and macOS's "Low Power Mode on
battery" setting is available in /etc/aurora/power-modes.conf (off by
default, as on macOS).
Where the kernel budgets Power Saver itself (apple-clpc), aurora-power-budget
hands it each profile instead and caps the CPU here only while the kernel
does not hold Power Saver; aurora-power-modes leaves that handler alone, so
each handler has one writer.

%package -n aurora-qos
Summary: Adaptive foreground and efficiency-core QoS scheduler for Apple silicon
Requires: python3 systemd

%description -n aurora-qos
Adaptive four-tier process QoS daemon for Apple silicon, bringing macOS
App Nap and QoS class behavior to Linux desktops: protects compositors and
PipeWire audio, boosts foreground apps, demotes hidden background apps to
efficiency cores with XNU-parity timer slack coalescing, and caps
background.slice to efficiency cores on battery and in Power Saver.
Leaves CPU frequency caps, PCIe ASPM, and global sysctls to
aurora-power-budget and aurora-power-modes.

%package -n aurora-gamemode
Summary: GameMode defaults for Apple silicon: games on the P cores, schedutil kept
Requires: gamemode
Supplements: (gamemode and aurora-platform-core)

%description -n aurora-gamemode
Installs /etc/gamemode.ini so that games started with GameMode
(gamemoderun, or the GameMode switch in Steam, Lutris or Heroic) run on
the performance cores instead of being placed on the efficiency cores,
while the CPU governor stays schedutil rather than GameMode's default
performance governor. Macs with fewer than four performance cores are
left unpinned.

%package -n aurora-secboot
Summary: Signed unified kernel images for the Aurora secure boot path
Requires: python3 systemd systemd-ukify systemd-boot-unsigned sbsigntools openssl
Requires: selinux-policy-targeted
# Older updaters reject the owner's U-Boot seed as an unexpected image change.
# Keep the CLI usable on its own, including in images without an updater.
Conflicts: update-aura < 20261124-33
Requires(post): policycoreutils
Requires(postun): policycoreutils libselinux-utils
Requires(posttrans): policycoreutils libselinux-utils

%description -n aurora-secboot
aurora-secboot builds a unified kernel image (kernel, initramfs and command
line in one PE file) for every kernel that kernel-install adds, signs it with
the owner's UEFI db key when one exists, and can make it the boot loader of
the secure boot path. The command line in the image always carries
lockdown=integrity. Shim and GRUB stay the boot path until the owner runs
aurora-secboot enable. It also makes owner keys, builds the U-Boot Secure
Boot variable seed, moves the Stage 2 key the installer left on the EFI
partition into the encrypted root, and reports the state of the boot chain.
Use aurora-dma-audit to check DMA isolation on the running system.

%package -n aurora-attestation-client
Summary: On-demand Aurora SEP and TPM attestation quote collector
Requires: python3 >= 3.11
Suggests: tpm2-tools

%description -n aurora-attestation-client
Opt-in attestation collector tools (aurora-attest-collect and aurora-quote).
Does not enable a TPM, enroll keys, install boot hooks, or change boot policy.

%package -n aurora-attestation-verifier
Summary: Aurora reference attestation verifier, CoRIM, and Keylime policy tools
Requires: python3 >= 3.11 python3-cbor2 python3-cryptography openssl

%description -n aurora-attestation-verifier
Opt-in reference verification library and loopback WSGI services for Aurora
measured-boot quotes, SEP CSR logs, CoRIM reference values, and Keylime
measured-boot policy evaluation. Does not start any service by default.

%prep
%autosetup -p1 -n aurora-platform-%{commit}

%build
make selinux/aurora_firstboot.pp selinux/aurora_secboot.pp

%install
make install-common install-dracut install-selinux DESTDIR=%{buildroot} PREFIX=%{_prefix}
install -Dm644 /dev/stdin %{buildroot}/usr/lib/systemd/system-preset/90-aurora-firstboot.preset <<'EOF'
enable aurora-firstboot.service
enable aurora-initrd-keymap.path
EOF
make install-power DESTDIR=%{buildroot} PREFIX=%{_prefix} SYSCONFDIR=%{_sysconfdir}
install -Dm644 /dev/stdin %{buildroot}/usr/lib/systemd/system-preset/90-aurora-power-budget.preset <<'EOF'
enable aurora-power-budget.service
enable aurora-power-modes.service
EOF
make install-qos DESTDIR=%{buildroot} PREFIX=%{_prefix} SYSCONFDIR=%{_sysconfdir}
install -Dm644 /dev/stdin %{buildroot}/usr/lib/systemd/system-preset/90-aurora-qos.preset <<'EOF'
enable aurora-qos.service
EOF
make install-gamemode DESTDIR=%{buildroot} PREFIX=%{_prefix} SYSCONFDIR=%{_sysconfdir}
make install-secboot install-selinux-secboot DESTDIR=%{buildroot} PREFIX=%{_prefix} SYSCONFDIR=%{_sysconfdir} LOCALSTATEDIR=%{_localstatedir}
install -Dm644 /dev/stdin %{buildroot}/usr/lib/systemd/system-preset/90-aurora-secboot.preset <<'EOF'
enable aurora-secboot-adopt.service
EOF
make install-attestation-client install-attestation-stage1 DESTDIR=%{buildroot} PREFIX=%{_prefix}

%check
python3 -B -m unittest discover -s tests -p 'test_initrd_hooks.py'
grep -Fx 'Before=dracut-initqueue.service' %{buildroot}%{_prefix}/lib/aurora/initrd/aurora-initrd-root.service
# The real Aura and installer tool tests run when their checkouts are provided.
python3 -m unittest discover -s tests -p test_secboot.py
cmp secboot/aurora-secboot %{buildroot}%{_bindir}/aurora-secboot
python3 -B -m unittest discover -s tests -p 'test_power_*.py'
python3 -B -m unittest discover -s tests -p 'test_qos_*.py'

%post -n aurora-power-budget
%systemd_post aurora-power-budget.service aurora-power-modes.service
# aurora-power-modes is new in 0.1.13-7 and %%systemd_post presets units only
# on a first install: preset it once on the upgrade that brings it, and never
# again, so an administrator's later disable sticks. Where the administrator
# had disabled aurora-power-budget, the new unit stays disabled too.
if [ $1 -gt 1 ] && [ ! -e %{_sharedstatedir}/aurora/power-modes-preset-done ] &&
   systemctl -q is-enabled aurora-power-budget.service 2>/dev/null; then
  systemctl --no-reload preset aurora-power-modes.service >/dev/null 2>&1 || :
fi
mkdir -p %{_sharedstatedir}/aurora && touch %{_sharedstatedir}/aurora/power-modes-preset-done || :
%preun -n aurora-power-budget
%systemd_preun aurora-power-budget.service aurora-power-modes.service
%postun -n aurora-power-budget
%systemd_postun_with_restart aurora-power-budget.service aurora-power-modes.service

%post -n aurora-qos
%systemd_post aurora-qos.service
%preun -n aurora-qos
%systemd_preun aurora-qos.service
%postun -n aurora-qos
%systemd_postun_with_restart aurora-qos.service

%post -n aurora-secboot
# Keep the owner's signing keys away from confined services.
%selinux_modules_install -s %{selinuxtype} %{_datadir}/selinux/packages/%{selinuxtype}/aurora_secboot.pp
%systemd_post aurora-secboot-adopt.service
%preun -n aurora-secboot
%systemd_preun aurora-secboot-adopt.service
%postun -n aurora-secboot
%systemd_postun aurora-secboot-adopt.service
%selinux_modules_uninstall -s %{selinuxtype} aurora_secboot
if [ $1 -eq 0 ] && selinuxenabled; then
  restorecon -F /usr/lib/systemd/systemd-bless-boot || :
fi
%posttrans -n aurora-secboot
if selinuxenabled; then
  restorecon -R %{_sharedstatedir}/aurora/secboot || :
  restorecon -F /usr/lib/systemd/systemd-bless-boot || :
fi

%post
# Label the setup programs as ordinary executables so systemd runs them in
# unconfined_service_t, not in its own init_t domain.
%selinux_modules_install -s %{selinuxtype} %{_datadir}/selinux/packages/%{selinuxtype}/aurora_firstboot.pp
%systemd_post aurora-firstboot.service aurora-initrd-keymap.path
%preun
%systemd_preun aurora-firstboot.service aurora-initrd-keymap.path
%postun
# Never restart the account wizard (and its greeter) on upgrade.
%systemd_postun aurora-firstboot.service
%selinux_modules_uninstall -s %{selinuxtype} aurora_firstboot
%posttrans
if selinuxenabled; then
  restorecon -F /usr/lib/aurora/aurora-* || :
fi
# Keep GRUB's lookups on the startup disk on installed Aurora systems.
if [ -f /usr/lib/aurora/image-format ] && mountpoint -q /boot/efi; then
  /usr/lib/aurora/aurora-harden-grub --flavor fedora || :
fi

%transfiletriggerin -- /usr/lib/efi/grub2
# GRUB updates replace EFI/fedora/grub.cfg with a stub that can scan every disk.
if [ -f /usr/lib/aurora/image-format ] && mountpoint -q /boot/efi; then
  /usr/lib/aurora/aurora-harden-grub --flavor fedora || :
fi

%files
%license LICENSE
%{_datadir}/doc/aurora-firstboot/
/usr/lib/aurora/
/usr/lib/dracut/modules.d/97aurora-root/
%{_unitdir}/aurora-firstboot.service
%{_unitdir}/aurora-gpu-ready.service
%{_unitdir}/aurora-disk-rekey.service
%{_unitdir}/aurora-recovery-key.service
%{_unitdir}/aurora-recovery-key-done.path
%{_unitdir}/aurora-recovery-key-done.service
%{_userunitdir}/aurora-recovery-key-show.path
%{_userunitdir}/aurora-recovery-key-show.service
%dir %{_userunitdir}/graphical-session.target.wants
%{_userunitdir}/graphical-session.target.wants/aurora-recovery-key-show.path
%{_unitdir}/aurora-install-report.service
%{_unitdir}/multi-user.target.wants/aurora-install-report.service
%{_userunitdir}/aurora-install-report-ask.path
%{_userunitdir}/aurora-install-report-ask.service
%{_userunitdir}/graphical-session.target.wants/aurora-install-report-ask.path
%{_unitdir}/aurora-initrd-keymap.path
%{_unitdir}/aurora-initrd-keymap.service
%{_unitdir}/display-manager.service.d/aurora-firstboot.conf
%dir %{_unitdir}/greetd.service.d
%{_unitdir}/greetd.service.d/aurora-gpu-ready.conf
%dir %{_unitdir}/plasmalogin.service.d
%{_unitdir}/plasmalogin.service.d/aurora-gpu-ready.conf
%{_unitdir}/plasmalogin.service.d/aurora-notch.conf
%{_unitdir}/getty@.service.d/aurora-firstboot.conf
%{_unitdir}/kmsconvt@.service.d/aurora-firstboot.conf
%{_unitdir}/kmscon.service.d/aurora-firstboot.conf
%{_unitdir}/console-getty.service.d/aurora-firstboot.conf
%{_unitdir}/serial-getty@.service.d/aurora-firstboot.conf
%{_unitdir}/plasma-setup.service.d/aurora-firstboot.conf
%{_unitdir}/plymouth-quit.service.d/aurora-firstboot.conf
%{_unitdir}/systemd-growfs-root.service.d/aurora-growfs.conf
%{_unitdir}/systemd-growfs@.service.d/aurora-growfs.conf
%{_udevrulesdir}/85-aurora-hide-apple-partitions.rules
/usr/lib/systemd/system-preset/90-aurora-firstboot.preset
%{_datadir}/selinux/packages/%{selinuxtype}/aurora_firstboot.pp

%files -n aurora-power-budget
%license LICENSE
%{_libexecdir}/aurora/aurora-power-budget
%{_unitdir}/aurora-power-budget.service
%{_libexecdir}/aurora/aurora-power-modes
%{_unitdir}/aurora-power-modes.service
/usr/lib/systemd/system-preset/90-aurora-power-budget.preset
%{_datadir}/doc/aurora-power-budget/
%dir %{_sysconfdir}/aurora
%config(noreplace) %{_sysconfdir}/aurora/power-modes.conf
%dir %{_sharedstatedir}/aurora
%ghost %attr(0644,root,root) %{_sharedstatedir}/aurora/power-modes-preset-done

%files -n aurora-qos
%license LICENSE
%{_libexecdir}/aurora/aurora-qos
%{_libexecdir}/aurora/aurora_qos/
%{_unitdir}/aurora-qos.service
/usr/lib/systemd/system-preset/90-aurora-qos.preset
%dir %{_sysconfdir}/aurora
%config(noreplace) %{_sysconfdir}/aurora/qos.conf
%{_datadir}/aurora/qos/
%{_datadir}/doc/aurora-qos/

%files -n aurora-gamemode
%license LICENSE
%config(noreplace) %{_sysconfdir}/gamemode.ini
%{_datadir}/doc/aurora-gamemode/

%files -n aurora-secboot
%license LICENSE
%{_bindir}/aurora-secboot
%{_bindir}/aurora-dma-audit
%{_prefix}/lib/kernel/install.d/92-aurora-secboot.install
%{_unitdir}/aurora-secboot-adopt.service
%{_unitdir}/boot-complete.target.d/50-aurora-secboot.conf
/usr/lib/systemd/system-preset/90-aurora-secboot.preset
%dir %{_sysconfdir}/aurora
%config(noreplace) %{_sysconfdir}/aurora/secboot.conf
%dir %attr(0700,root,root) %{_sharedstatedir}/aurora/secboot
%{_datadir}/doc/aurora-secboot/
%{_datadir}/selinux/packages/%{selinuxtype}/aurora_secboot.pp

%files -n aurora-attestation-client
%license LICENSE
%{_bindir}/aurora-quote
%{_bindir}/aurora-attest-collect

%files -n aurora-attestation-verifier
%license LICENSE
%{_prefix}/lib/aurora-attestation/
%{_datadir}/doc/aurora-attestation/

%changelog
* Wed Dec 30 2026 David Tal <95068538+tuxpepe1893@users.noreply.github.com> - 0.1.13-32
- Package aurora-qos subpackage (daemon, systemd unit, preset, qos.conf, KWin
  observer script, and QOS.md) and run power/QoS unit tests in %%check.

* Fri Dec 25 2026 David Tal <95068538+tuxpepe1893@users.noreply.github.com> - 0.1.13-31
- Pin aurora-platform 062c96e (merging upstream #189/#205 power-budget, #198
  Apple partition hiding, #200/#202/#203 secboot fixes, install-report, and
  opt-in aurora-attestation subpackages) and drop the 5 superseded local
  patches and inline Plasma notch drop-in already committed in 062c96e.

* Fri Dec 25 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.13-26
- Apple's own partitions on the built-in disk no longer show up as drives in
  the file manager and the dock (aurora-platform#198).

* Fri Dec 25 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.13-25
- Add opt-in aurora-attestation-client and aurora-attestation-verifier
  subpackages from the pinned aurora-platform source. No change to default
  images, presets, or boot hooks.

* Wed Dec 23 2026 David Tal <95068538+tuxpepe1893@users.noreply.github.com> - 0.1.13-30
- Report GL2 page-table monitor (SPRR W+X) and fTPM status in aurora-secboot.

* Tue Dec 22 2026 David Tal <95068538+tuxpepe1893@users.noreply.github.com> - 0.1.13-29
- Respect the saved KDE notch setting and retain owner boot verification.

* Tue Dec 22 2026 David Tal <95068538+tuxpepe1893@users.noreply.github.com> - 0.1.13-28
- Verify a measured kernel update against the unchanged committed Stage 2.

* Tue Dec 22 2026 David Tal <95068538+tuxpepe1893@users.noreply.github.com> - 0.1.13-27
- Select the owner signer alongside the Fedora Aura tools.

* Tue Dec 22 2026 David Tal <95068538+tuxpepe1893@users.noreply.github.com> - 0.1.13-26
- Include the Plasma notch adjustment alongside the owner and dracut changes.

* Tue Dec 22 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.13-24
- Do not hide the notch at login when 'aurora-control notch on' is saved, and
  leave a notch that is hidden already alone.

* Tue Dec 22 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.13-23
- Start Plasma below the camera notch, so title bars and fullscreen windows are
  not hidden behind it (aurora-platform#163).

* Mon Dec 21 2026 David Tal <95068538+tuxpepe1893@users.noreply.github.com> - 0.1.13-25
- Let encrypted root unlock finish before dracut starts its device timeout.
- Check initrd ordering alongside owner boot-chain verification.

* Mon Dec 21 2026 tuxpepe1893 <95068538+tuxpepe1893@users.noreply.github.com> - 0.1.13-24
- Check the selected device tree and decompressed U-Boot against signed payloads.
- Add read-only owner trial checks for the committed Stage 2, fallback, UKI and
  SEP boot-chain requirements. Refuse unresolved trial markers.

* Mon Dec 21 2026 tuxpepe1893 <95068538+tuxpepe1893@users.noreply.github.com> - 0.1.13-23
- Verify owner-signed UKIs before publication and check staged rollback floors.
  Sign enforcing payloads before the Stage 2 image and check the measured boot
  handoff when the owner requests strict enrolment.
- Prevent partial upgrades that leave a seeded Stage 2 with an incompatible
  update-aura.
- Refuse a new Stage 2 below the version verified on this boot under
  enforcement or when signing an enforcing template.

* Mon Dec 21 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.13-22
- Refresh aurora-firstboot to aurora-platform 3ef4cd0df170. Include mktemp and
  rmdir in the initrd, so a disk encryption interrupted by a power cut can
  resume (#132). Warn when the console keyboard does not match a known variant,
  such as Czech QWERTY (#126).

* Sun Dec 20 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.13-21
- Refresh aurora-firstboot to aurora-platform 661f308941e2. Rebuild the initrd for the
  install IDs after the greeter starts instead of before it (#129).

* Sun Dec 20 2026 Dj <dj@aurorasilicon.org> - 0.1.13-20
- Refresh aurora-firstboot to aurora-platform 8f0cabe3247b. Use btrfstune -M to set the Root UUID on first boot without rewriting every Btrfs tree block (#128).
- Keep GRUB on the intended Boot partition during UUID changes (#123) and protect Stage 2 updates after enforcing enrolment (#124).

* Sat Dec 19 2026 DjDeveloperr <hey@djdev.me> - 0.1.13-19
- Refresh aurora-firstboot pin to aurora-platform 5d899997d352 (aurora-platform#121: prioritize Apple GPU probe and wait for render node before display manager via aurora-gpu-ready.service, plus per-install filesystem IDs #112 and power-modes EAS/battery-scoped balanced/opt-in secondary cluster offlining #111/#117).
- Package aurora-gpu-ready.service, greetd.service.d/aurora-gpu-ready.conf, and plasmalogin.service.d/aurora-gpu-ready.conf (with directory ownership).

* Wed Dec 16 2026 DjDeveloperr <hey@djdev.me> - 0.1.13-18
- Refresh aurora-firstboot pin to aurora-platform 95c98aad346f (initrd-root refuses to boot when the boot disk holds two partitions with this image's ESP serial, Boot UUID or Root UUID, and names them).

* Wed Dec 16 2026 DjDeveloperr <hey@djdev.me> - 0.1.13-17
- Refresh aurora-firstboot pin to aurora-platform ba120ab4dde3 (initrd-root boots an installed root without the EFI partition handoff and pins the root before trusting a declined Boot; measured boot no longer has an ESP policy opt-out).

* Wed Dec 16 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.13-16
- Refresh aurora-firstboot pin to aurora-platform af3bab30797d (counted UKI boot-complete readiness drop-in, systemd-bless-boot SELinux confinement, ESP aurora/secboot/policy sync, Arch pkgbase discovery).
- Package 50-aurora-secboot.conf and restorecon /usr/lib/systemd/systemd-bless-boot on install and removal.

* Wed Dec 16 2026 Aurora Silicon <hey@djdev.me> - 0.1.13-15
- Track aurora-platform at 0d7bb188f881 and ship aurora-dma-audit in aurora-secboot.

* Wed Dec 16 2026 Aurora Silicon - 0.1.13-14
- Include K-series board files when splitting the installer Stage 2 image.

* Sun Dec 13 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.13-13
- Refresh aurora-firstboot pin to aurora-silicon/aurora-platform f7123d2206.

* Mon Dec 07 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.13-12
- Pin aurora-platform b3018bb4 (aurora-platform#55, merged): first
  boot can seal the encrypted root to the owner's password in the Secure
  Enclave (with aurora-sep-luks) and shows the disk's recovery key once.
  The new aurora-recovery-key.service hands the key to the owner's session
  and aurora-recovery-key-done.path deletes every stored copy once the owner
  confirms. In the session, the aurora-recovery-key-show user path unit,
  enabled for every graphical session, starts aurora-recovery-key-show.service
  when the key appears in /run/aurora-recovery-key; no XDG autostart entry
  is shipped.
- The pin also carries aurora-platform#52 (first boot accepts a
  pre-provisioned wheel owner and installs its authorized_key), the upstream
  kmscon/console-getty first-boot ordering (dropping the local kmscon patch),
  and #39 (power-budget/-modes start after multi-user.target), whose patch is
  dropped. #25 (Charge to Full Now), #32 (aurora-cec) and #51 (finalize-image)
  are not installed by this package.

* Sat Dec 05 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.13-11
- aurora-firstboot: hold kmsconvt@tty1.service until first-boot setup completes
  (fedora-aurora#622). Fedora 45 minimal images launch kmsconvt@tty1.service on
  tty1; install the aurora-firstboot.conf drop-in under kmsconvt@tty1.service.d,
  order aurora-firstboot.service before kmsconvt@tty1.service, and hand tty1
  off to kmsconvt@tty1.service in aurora-firstboot-handoff when active.

* Wed Dec 02 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.13-10
- aurora-power-budget: order aurora-power-budget and aurora-power-modes after
  multi-user.target (aurora-platform#39). With power-profiles-daemon 0.30, whose
  unit starts after multi-user.target, systemd deleted both start jobs at boot
  to break an ordering cycle and Power Saver capped nothing.

* Sat Nov 28 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.13-9
- Refresh to aurora-platform 0d07f1ba (Secure Boot owner-key Stage 2 U-Boot seed, secure-flavour Stage 1 on ESP, KEY_OWNER=both).

* Wed Nov 25 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.13-8
- Refresh to aurora-platform 20c32844.

* Sun Nov 22 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.13-7
- Pin aurora-platform e3bc82ab (aurora-platform#38, carrying #35, on main
  with #33 and #28).
- aurora-power-budget hands each profile to the kernel's apple-clpc
  platform profile and caps the CPU itself only while that does not hold
  Power Saver. tuned-ppd drives only /sys/firmware/acpi/platform_profile,
  which device tree boots lack. When the service stops, a handler it set
  goes back to balanced. apple-clpc registers from the boot loader's Low
  Power ceiling only with a kernel carrying linux 37106688 (#2816); on
  older kernels the CPU budget here applies as before.
- aurora-power-budget also ships aurora-power-modes (enabled by preset,
  once on the upgrade that brings it, and only where aurora-power-budget
  is enabled). In Power Saver it lowers sched_util_clamp_min_rt_default to
  0 and sets the PCIe ASPM policy to powersupersave; every other
  platform-profile handler (apple-smc: High Power mode only) follows the
  profile, unless power-profiles-daemon drives the class itself. #33 keeps
  the boot values as its baseline across a restart. It also adds an
  optional macOS-style "Low Power Mode on battery" setting (default never)
  in /etc/aurora/power-modes.conf, installed with every line commented out.
- On an upgrade from -6 the new unit is enabled but not started (upgrades
  restart only running units): its legs apply from the next boot, or after
  systemctl start aurora-power-modes.

* Tue Nov 17 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.13-6
- New subpackage aurora-gamemode: /etc/gamemode.ini pins games started
  with GameMode to the P cores and keeps schedutil (aurora-platform
  ddf5285). On a MacBook Pro M4 Pro, two frames in flight: geom -9.3 %,
  fill -11.0 % at the same energy per frame. Pulled in automatically
  when gamemode is installed.

* Fri Nov 13 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.13-5
- aurora-secboot gains the "stage2 hook" command that update-m1n1
  20261107-7 calls for every Stage 2 update. With 0.1.13-4 that call failed
  ("invalid choice: stage2"), so update-m1n1 refused every kernel and aura
  update on a system with aurora-secboot installed. The hook returns the
  image unchanged unless the owner's Stage 2 key exists (STAGE2_SIGN=auto).
  Also stage1 build for an owner-key Stage 1 on an existing install, and
  aurora-power-budget stands aside when the kernel budgets power-saver
  itself (aurora-platform ad0411c).

* Thu Nov 12 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.13-4
- New subpackage aurora-secboot: kernel-install builds a unified kernel
  image for each kernel with ukify and signs it with sbsign when the owner's
  db key exists. aurora-secboot enable makes the newest verified image
  EFI/BOOT/BOOTAA64.EFI and keeps shim beside it. The image's command line
  carries lockdown=integrity and none of the shell or lab boot options.
  The aurora_secboot SELinux module labels /var/lib/aurora/secboot as a
  security file type. uki build --os-release names the os-release file
  to embed (aurora-platform 71772a0).

* Sun Nov 08 2026 Aurora Silicon <hey@djdev.me> - 0.1.13-3
- New subpackage aurora-power-budget: Power Saver gets a CPU power budget
  (100 ms, split across clusters from the device tree energy model), as macOS
  Low Power Mode does. Other profiles are untouched (aurora-platform 8fc36c4).

* Tue Nov 03 2026 Aurora Silicon <hey@djdev.me> - 0.1.13-2
- Put aura's Mach-O Stage 1 boot object on the ESP as aurora/stage1.macho,
  for the installer to boot M4 and later Macs from (aurora-platform 6e127f8).

* Mon Nov 02 2026 Aurora Silicon <hey@djdev.me> - 0.1.13-1
- Grow the encrypted root filesystem during the conversion, and run
  systemd-growfs only when a Btrfs filesystem has room to grow. On an
  encrypted root it logged a crypt_resize() error on every boot.
- Refuse to seal a Fedora image whose units differ from their presets.

* Fri Oct 30 2026 Aurora Silicon <hey@djdev.me> - 0.1.12-1
- Give the disk password prompt the system keymap: a console keymap still at
  the image default follows the desktop layout before the password is
  enrolled, a remaining difference is logged, and aurora-initrd-keymap.path
  rebuilds the initrds whenever /etc/vconsole.conf changes.
- Remove the temporary keyslot only on the new password's authority, and
  overwrite every copy of the temporary key and the pre-recovery header
  backup on /boot.
- The PAM hooks do nothing once the disk is rekeyed.

* Thu Oct 29 2026 Aurora Silicon <hey@djdev.me> - 0.1.11-1
- Ask nothing at first boot on desktop images: the owner's account password,
  at its first sign-in, becomes the disk password (aurora-password-hook,
  aurora-disk-rekey.service). On the MacBook Neo the splash stops updating
  once the installed system starts, so a splash prompt was never seen.

* Fri Oct 23 2026 Aurora Silicon <hey@djdev.me> - 0.1.10-1
- Keep systemd status output off the text wizard under show_status=auto, so
  "A start job is running" no longer covers its prompts.

* Fri Oct 23 2026 Aurora Silicon <hey@djdev.me> - 0.1.9-1
- Wait for the root's Btrfs UUID and label devices as long as the unlock
  prompt, so a passphrase typed after 90 seconds no longer fails /sysroot
  into emergency mode.

* Fri Oct 23 2026 Aurora Silicon <hey@djdev.me> - 0.1.8-1
- Create the owner with Plasma Setup or GNOME Initial Setup on desktop images.
  First boot now only protects the disk, with a password chosen on the boot
  splash, and destroys the temporary key before the greeter starts.
- Keep the splash until setup is done, and never take tty1 from Plymouth.
- aurora.firstboot=text starts the text wizard for recovery.

* Fri Oct 23 2026 Aurora Silicon <hey@djdev.me> - 0.1.7-1
- Run the first-boot programs in unconfined_service_t under SELinux through a
  shipped policy module, and label every file setup creates.
- Release the boot splash with a time bound, keep the console clean, retry
  failed steps in place and skip, not fail, the greeter while setup is pending.
- Show the encryption percentage in the splash message.
- Keep GRUB's lookups on the startup disk, also after GRUB updates.
