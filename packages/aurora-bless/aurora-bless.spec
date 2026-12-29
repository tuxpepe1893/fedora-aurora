%global commit f6a85160c2776322ccd2d7194093ae2bf90ac9a7
Name: aurora-bless
Version: 0.4.4
Release: 17%{?dist}
Summary: Apple Silicon startup volume selector with Neo NVRAM support
License: MIT
URL: https://github.com/aurora-silicon/aurora-bless
Source0: aurora-bless-%{commit}.tar.gz
ExclusiveArch: aarch64
Provides: asahi-bless
Conflicts: asahi-bless
BuildRequires: rust cargo make systemd-rpm-macros pkgconfig(dbus-1)

%description
Apple Silicon startup volume selector with Neo NVRAM support. Built from the recorded Aurora source revision.

%package -n aurora-panel-nits
Summary: Built-in panel brightness shared with the boot loader through NVRAM

%description -n aurora-panel-nits
The boot loader lights the built-in panel at the NVRAM backlight-nits level,
which macOS keeps at the user's level. This service starts the panel at that
level when Linux takes over, instead of a level of its own, and stores the
level the user picks back in NVRAM (after 5 s without a change, at most once
a minute, and at shutdown), so the boot loader, Linux and macOS share one
brightness.

%package -n aurora-nvram
Summary: Read and write Apple Silicon NVRAM variables
Provides: asahi-nvram = %{version}-%{release}
Obsoletes: asahi-nvram < %{version}-%{release}
Conflicts: asahi-nvram

%description -n aurora-nvram
Reads, writes and deletes NVRAM variables on Apple Silicon Macs, including
the NVRAM v3 stores of current Macs. Reads open the device read-only; writes
take the NVRAM lock and the boot NOR write window. Replaces asahi-nvram, which
is kept as a symlink.

%package -n aurora-btsync
Summary: Use the Bluetooth pairings made in macOS on Linux
Requires: bluez
# The Wi-Fi counterpart, installed with it by default (weak dependency).
Recommends: aurora-wifisync
Provides: asahi-btsync = %{version}-%{release}
Obsoletes: asahi-btsync < %{version}-%{release}
Conflicts: asahi-btsync

%description -n aurora-btsync
Copies the Bluetooth pairings macOS keeps in NVRAM into BlueZ's storage when
the NVRAM device appears, and refreshes the keys of devices macOS paired
again. Pairings made only on Linux are left alone. Replaces asahi-btsync; the
asahi-btsync command and asahi-btsync.service stay available as aliases.

%package -n aurora-wifisync
Summary: Join the Wi-Fi networks saved in macOS on Linux
Recommends: NetworkManager

%description -n aurora-wifisync
Adds the Wi-Fi networks macOS keeps in NVRAM to NetworkManager when the
NVRAM device appears, before NetworkManager starts, so a first boot joins
a network macOS knows. Profiles made on Linux are left alone.

%prep
%autosetup -n aurora-bless-%{commit}

%build
cargo build --locked --release -p aurora-bless -p aurora-nvram -p aurora-btsync -p aurora-panel-nits -p aurora-wifisync

%check
cargo test --locked -p aurora-bless -p apple-nvram -p aurora-nvram -p aurora-btsync -p aurora-panel-nits -p aurora-wifisync

%install
install -Dm755 target/release/aurora-bless %{buildroot}%{_bindir}/aurora-bless
ln -s aurora-bless %{buildroot}%{_bindir}/asahi-bless
install -Dm755 target/release/aurora-nvram %{buildroot}%{_bindir}/aurora-nvram
ln -s aurora-nvram %{buildroot}%{_bindir}/asahi-nvram
install -Dm755 target/release/aurora-btsync %{buildroot}%{_bindir}/aurora-btsync
ln -s aurora-btsync %{buildroot}%{_bindir}/asahi-btsync
install -Dm644 aurora-btsync/etc/systemd/system/aurora-btsync.service %{buildroot}%{_unitdir}/aurora-btsync.service
install -Dm644 aurora-btsync/etc/systemd/system/aurora-btsync-resolve.service %{buildroot}%{_unitdir}/aurora-btsync-resolve.service
install -Dm644 aurora-btsync/etc/systemd/system/aurora-btsync-connect.service %{buildroot}%{_unitdir}/aurora-btsync-connect.service
install -d %{buildroot}%{_unitdir}/suspend.target.wants
ln -s ../aurora-btsync-connect.service %{buildroot}%{_unitdir}/suspend.target.wants/aurora-btsync-connect.service
ln -s aurora-btsync.service %{buildroot}%{_unitdir}/asahi-btsync.service
install -Dm644 aurora-btsync/etc/udev/rules.d/96-aurora-btsync.rules %{buildroot}%{_udevrulesdir}/96-aurora-btsync.rules
install -Dm755 target/release/aurora-wifisync %{buildroot}%{_bindir}/aurora-wifisync
install -Dm644 aurora-wifisync/etc/systemd/system/aurora-wifisync.service %{buildroot}%{_unitdir}/aurora-wifisync.service
install -Dm644 aurora-wifisync/etc/udev/rules.d/96-aurora-wifisync.rules %{buildroot}%{_udevrulesdir}/96-aurora-wifisync.rules
%make_install -C aurora-panel-nits BINDIR=%{_bindir} UNITDIR=%{_unitdir} UDEVDIR=%{_udevrulesdir}

%files
%license LICENSE
%{_bindir}/aurora-bless
%{_bindir}/asahi-bless

%post -n aurora-btsync
%systemd_post aurora-btsync.service

%preun -n aurora-btsync
%systemd_preun aurora-btsync.service

%post -n aurora-wifisync
%systemd_post aurora-wifisync.service

%preun -n aurora-wifisync
%systemd_preun aurora-wifisync.service

%post -n aurora-panel-nits
%systemd_post aurora-panel-nits.service

%preun -n aurora-panel-nits
%systemd_preun aurora-panel-nits.service

%files -n aurora-nvram
%license LICENSE
%doc aurora-nvram/README.md NEO.md
%{_bindir}/aurora-nvram
%{_bindir}/asahi-nvram

%files -n aurora-btsync
%license LICENSE
%doc aurora-btsync/README.md
%{_bindir}/aurora-btsync
%{_bindir}/asahi-btsync
%{_unitdir}/aurora-btsync.service
%{_unitdir}/aurora-btsync-resolve.service
%{_unitdir}/aurora-btsync-connect.service
%{_unitdir}/suspend.target.wants/aurora-btsync-connect.service
%{_unitdir}/asahi-btsync.service
%{_udevrulesdir}/96-aurora-btsync.rules

%files -n aurora-wifisync
%license LICENSE
%doc aurora-wifisync/README.md
%{_bindir}/aurora-wifisync
%{_unitdir}/aurora-wifisync.service
%{_udevrulesdir}/96-aurora-wifisync.rules

%files -n aurora-panel-nits
%license LICENSE
%doc aurora-panel-nits/README.md
%{_bindir}/aurora-panel-nits
%{_unitdir}/aurora-panel-nits.service
%dir %{_unitdir}/systemd-backlight@backlight:apple-panel-bl.service.d
%{_unitdir}/systemd-backlight@backlight:apple-panel-bl.service.d/50-aurora-panel-nits.conf
%{_udevrulesdir}/90-aurora-panel-nits.rules

%changelog
* Tue Dec 29 2026 J715 integration <integration@j715.invalid> - 0.4.4-17
- Update to f6a85160c277. Update NVRAM serialization and panel brightness restore handling.

* Mon Dec 28 2026 David Tal <95068538+tuxpepe1893@users.noreply.github.com> - 0.4.4-16
- Update to aurora-bless cb3f0c2e666f (PR #34 nvram v3 interrupted-write & PR #35 wifisync fixes).

* Mon Dec 21 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.4.4-15
- Update to d395240b. Set missing priorities on previously imported
  Wi-Fi profiles once and preserve later user changes.

* Thu Dec 17 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.4.4-14
- Update to 811207d8: aurora-wifisync gives the networks imported from macOS
  a lower autoconnect priority than the networks set up on Linux (-10, and
  -5 for the network macOS was last on), including profiles written before.

* Wed Dec 16 2026 DjDeveloperr <hey@djdev.me> - 0.4.4-13
- Pin aurora-bless to b9b9d159792c for RTB-1.

* Sun Dec 13 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.4.4-8
- Refresh aurora-bless pin to aurora-silicon/aurora-bless 11536fecd3.

* Wed Nov 25 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.4.4-7
- Pin aurora-bless 8cbf3528: the new aurora-btsync-connect.service connects the
  keyboards, mice and trackpads paired in macOS at boot and after a resume,
  so they work at the login screen without a key press first.
- New aurora-wifisync subpackage (recommended by aurora-btsync): adds the
  Wi-Fi networks saved in macOS to NetworkManager before it starts.
- Build the aurora-bless crate under its new name (was asahi-bless).

* Wed Nov 25 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.4.4-6
- Pin aurora-bless 65a82f97: preserve non-zero dark-room NVRAM backlight-nits
  levels verbatim on restore while keeping the 5% safety floor for zero entries.
- Add systemd post/preun scriptlets for aurora-panel-nits so upgrades reload
  the service unit cleanly.

* Wed Nov 25 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.4.4-5
- Pin aurora-bless 7205ea0a: aurora-btsync gives keyboards, mice and
  trackpads paired in macOS the HID service, so bluetoothd no longer refuses
  them and sends them a virtual cable unplug, and the new
  aurora-btsync-resolve.service reads their SDP records over the device's
  own link the first time it connects. They then work in Linux with the
  macOS pairing, without pairing again.

* Wed Nov 11 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.4.4-4
- Pin aurora-bless 9b47a178 and ship aurora-nvram and aurora-btsync, which
  replace asahi-nvram (0.2.3 panics on current NVRAM v3 stores) and
  asahi-btsync, with asahi-nvram and asahi-btsync symlinks and an
  asahi-btsync.service alias.
- aurora-btsync refreshes the keys of devices macOS paired again, writes
  [LongTermKey] for LE devices, parses the appearance tag, restarts
  bluetoothd through systemd and ignores connect timeouts; fixes for the
  problems reported and diagnosed by Ashwin Sawant (asahi-nvram issue 48).

* Wed Nov 11 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.4.4-3
- Pin aurora-bless 2707f610 and ship aurora-panel-nits: the built-in panel
  starts at the boot loader's NVRAM backlight-nits level, and the user's level
  is stored there (rate limited) instead of in systemd-backlight's file.

* Tue Nov 03 2026 Aurora Silicon <hey@djdev.me> - 0.4.4-2
- Pin aurora-bless 903a6304 (asahi-bless 0.4.4-neo.2, apple-nvram 0.4.0): Neo
  NVRAM writes work on GigaDevice flash and take the scoped write
  opt-in, so bless works on fresh installs.

* Sun Oct 18 2026 Aurora Silicon <hey@djdev.me> - 1
- Initial Fedora Aurora package.
