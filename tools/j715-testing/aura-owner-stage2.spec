%global debug_package %{nil}
%global commit 0941b16483614897eaa40525ea19d15421e9be48
%global owner_release_tag v1.0.0b23.1-2-gb7dfa1bc
Name: aura-owner-stage2
Version: 1.0.0~b23.1
Release: 3%{?dist}
Summary: Optional owner-verifying Stage 2 for Fedora's unmodified Aura RPM
License: MIT AND GPL-2.0-only
URL: https://github.com/aurora-silicon/aura
Source0: aura-%{commit}.tar.gz
Patch0: 0001-kboot-j614s-isp-handoff.patch
Patch1: 0002-owner-template.patch
ExclusiveArch: aarch64
BuildRequires: clang llvm lld rust rust-src cargo make python3 gcc dtc python3-pytest
Requires: aura = %{version}-1%{?dist}
Requires: aurora-secboot >= 0.1.13-27
Requires: update-aura >= 20261124-35
Requires: uboot-aurora >= 2026.07-34

%description
Adds the unprovisioned enforcing template and its matching signer to the
Fedora b23.1 package. The distribution still supplies the original Stage 2,
Stage 1 and tools. The owner build needs separate qualification for each
release. Installing a boot component can invoke the updater's file trigger.

%prep
%autosetup -n aura-%{commit} -p1

%build
export RUSTC_BOOTSTRAP=1
python3 -c 'import sys; sys.stdout.buffer.write(bytes(32))' > ../empty.pub
make %{?_smp_mflags} BUILDSTD=1 RELEASE=1 CHAINLOADING=1 ESP_STAGE2=1 USE_CLANG=1 BUILTIN_LOGO=aurora SECBOOT=enforce SECBOOT_FLAVOUR=secure SECBOOT_PUBKEY=../empty.pub AURA_VERSION_TAG=%{owner_release_tag}

%check
python3 -m pytest -q tests/python/test_secboot_sign.py tests/python/test_t6041_isp_handoff.py
python3 - <<'CHECK'
from pathlib import Path
import sys
sys.path.insert(0, 'tools')
import secboot_sign as signer

template = Path('build/aura.bin').read_bytes()
key = bytes(range(32))
public = signer.pubkey(key)
filled = signer.fill_stage2_key(template, public)
signed = signer.sign_enforced_payloads(filled + b'test', key, 1)
signer.verify_enforced_payloads(signed, public, 1)
CHECK

%install
install -Dm644 build/aura.bin %{buildroot}/usr/lib/aurora-boot/aura-owner-template.bin
install -Dm644 tools/secboot_sign.py %{buildroot}%{_datadir}/aura/tools/owner_secboot_sign.py

%files
/usr/lib/aurora-boot/aura-owner-template.bin
%{_datadir}/aura/tools/owner_secboot_sign.py

%changelog
* Tue Dec 22 2026 David Tal <95068538+tuxpepe1893@users.noreply.github.com> - 1.0.0~b23.1-3
- Keep Fedora's Aura RPM intact and ship the optional enforcing template separately.
