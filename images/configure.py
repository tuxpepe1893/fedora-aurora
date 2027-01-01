#!/usr/bin/env python3
"""Prepare an Aurora-owned KIWI description from a pinned Fedora base."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import urllib.parse
import xml.etree.ElementTree as ET


HERE = Path(__file__).resolve().parent
# The image keeps aurora-repos's file, so a later aurora-repos can replace it.
REPOSITORY_FILE = HERE.parent / "packages/aurora-repos/aurora.repo"
OVERRIDE_FILE = HERE.parent / "packages/aurora-repos/aurora-override.repo"
BUILD_REPOSITORY_ALIAS = "aurora-image"
PROFILES = {
    "fedora-kde": "Workstation-KDE",
    "fedora-gnome": "Workstation-GNOME",
    "fedora-minimal": "Minimal",
}
DEFAULT_TARGETS = {
    "fedora-kde": "graphical.target",
    "fedora-gnome": "graphical.target",
    "fedora-minimal": "multi-user.target",
}
# The RPM producer must implement these Fedora-native package contracts.
PACKAGES = {
    "components/boot.xml": ("BootCore", [
        "kernel-aurora", "kernel-aurora-modules-extra", "aura", "uboot-aurora",
        "aurora-vendor-firmware", "update-aura",
        # userpages 4k COMMAND; kernel-aurora requires it on installed systems too.
        "aurora-userpages",
    ]),
    "components/base.xml": ("Common", [
        "aurora-release", "aurora-repos", "aurora-logos", "aurora-platform", "aurora-remix-scripts",
        "aurora-firstboot", "aurora-secboot", "aurora-sep",
        # First boot needs Wi-Fi sync even when weak dependencies are disabled.
        "aurora-wifisync",
        # The service detects fanless laptops at boot.
        "aurora-thermal-guard",
        # Adaptive foreground/background QoS scheduler (macOS App Nap parity;
        # aurora-platform-core also recommends it for upgrades).
        "aurora-qos",
        # Secure Enclave disk passwords: first boot seals an encrypted root to
        # the owner's password where the enclave can open it at boot.
        "aurora-sep-luks",
        "libfprint", "mesa-aurora-dri-drivers", "mesa-aurora-vulkan-drivers", "mesa-aurora-va-drivers",
        "mesa-aurora-libOpenCL",
        # The tg3 driver needs tigon/tg357766.bin for BCM57766 Ethernet.
        "linux-firmware",
        "amd-gpu-firmware", "intel-gpu-firmware", "nvidia-gpu-firmware",
        # USB Wi-Fi adapters work when plugged in, also as the only way online.
        "mt7xxx-firmware", "realtek-firmware",
        # Flatpak apps load GL and Vulkan from the runtime's GL extension, not
        # the host: without GL.aurora they run Flathub's GL.default Mesa.
        "aurora-flatpak-gl",
        "aurora-firmware", "avd-fw", "libva-v4l2-request-avd", "libavcodec-freeworld", "upower", "alsa-ucm-conf-aurora", "aurora-audio",
        # The only speaker stack (aurora-audio and aurora-platform require it too).
        "speakerguardd-v2", "aurora-speaker-upgrade",
        # Fedora's SSH server, on every profile; aurora-release presets it off.
        "openssh-server",
        # The Touch ID security key: installed, off until `aurora-fido enable`.
        "aurora-fido",
        # OpenSSH ecdsa-sk keys in the Secure Enclave, for members of sep-key.
        "aurora-sep-sk",
        # USB4 and Thunderbolt devices get their PCIe tunnel once bolt
        # authorizes them; aurora-platform-core requires it too.
        "bolt",
    ]),
    # Desktop images boot to the Aurora splash: aura's logo, kept still, with a spinner.
    "components/desktop-environments.xml": ("DesktopCommon", [
        "plymouth-theme-aurora",
        # GameMode with Aurora's settings (P cores where a Mac has four or
        # more, schedutil kept); Aurora's `steam` starts every game under it.
        "gamemode", "aurora-gamemode",
    ]),
}
# Profile-specific desktop packages added to a single upstream desktop profile.
PROFILE_PACKAGES = {
    "components/desktop-environments.xml": [
        ("GNOME-Desktop", [
            # GNOME Extensions app so users can manage installed extensions out of the box.
            "gnome-extensions-app",
        ]),
    ],
}
INSTALLED = (
    {name for _, names in PACKAGES.values() for name in names}
    | {name for groups in PROFILE_PACKAGES.values() for _, names in groups for name in names}
)
# Keep split firmware packages for unrelated hardware out of the image.
# The installer provisions the target Mac's wireless firmware separately.
STOCK_FIRMWARE = [
    "amd-ucode-firmware",
    "atheros-firmware", "brcmfmac-firmware", "cirrus-audio-firmware",
    "intel-audio-firmware", "intel-npu-firmware",
    "iwlbluetooth-firmware", "iwlegacy-firmware", "iwlwifi-dvm-firmware",
    "iwlwifi-mld-firmware", "iwlwifi-mvm-firmware", "libertas-firmware",
    "nxpwireless-firmware",
    "qcom-firmware", "qcom-wwan-firmware", "tiwilink-firmware",
]
EXCLUDED = {
    "components/base.xml": ("Common", STOCK_FIRMWARE),
    # GNOME and Plasma configure input methods themselves. The imsettings
    # autostart entry still runs and fails on each login.
    "components/desktop-environments.xml": ("DesktopCommon", [
        "imsettings", "imsettings-libs", "imsettings-gsettings", "imsettings-plasma",
        "im-chooser", "im-chooser-common",
    ]),
    # Fedora 45 defaults to kmscon on VTs, which leaves some panels (e.g. J604,
    # J700) black from the login prompt onward while login still runs invisibly.
    # Upstream Minimal also requests initial-setup, which requires kmscon >= 10.0.1
    # and is superseded by aurora-firstboot. Keep Fedora Minimal on getty.
    "platforms/minimal.xml": ("Minimal", [
        "initial-setup", "kmscon", "kmscon-freetype", "kmscon-pango", "kmscon-gl",
    ]),
}
MINIMAL_GETTY_PRESET = """# Keep Fedora Minimal on getty until kmscon works across all Macs.
# Sorts before Fedora 45's 90-default.preset, which enables kmsconvt@.service
# and disables getty@.service.
disable kmsconvt@.service
enable getty@.service
"""
# Quiet by default: the splash (desktops) or a clean console, with failures
# still reported. systemd shows status only when a unit fails or stalls.
QUIET_BOOT = ["quiet", "loglevel=3", "rd.udev.log_level=3", "systemd.show_status=auto"]
ESP_FSCK = '''
# Check the ESP at boot (fsck pass 2), like Fedora's installer.
gawk -i inplace '$2 == "/boot/efi" && $3 == "vfat" { if ($5 == "") $5 = 0; $6 = 2 } { print $0 }' /etc/fstab
'''
REPLACED = {
    "kernel-16k", "kernel-16k-modules-extra", "uboot-images-armv8",
    "asahi-platform-metapackage", "asahi-repos", "fedora-asahi-remix-scripts",
    "asahi-scripts", "dracut-asahi", "asahi-fwupdate", "python3-asahi_firmware",
    "linux-firmware-vendor", "update-m1n1",
    "alsa-ucm-asahi", "mesa-dri-drivers", "mesa-vulkan-drivers", "mesa-va-drivers",
    "fedora-release", "fedora-release-workstation", "fedora-release-kde",
    "initial-setup",
}


def git(source, *args):
    return subprocess.check_output(["git", "-C", str(source), *args], text=True).strip()


def signing_fingerprint(key):
    with tempfile.TemporaryDirectory(prefix="aurora-rpm-key-") as home:
        output = subprocess.check_output([
            "gpg", "--no-options", "--homedir", home, "--batch", "--with-colons",
            "--show-keys", str(Path(key).resolve()),
        ], stderr=subprocess.PIPE, text=True)
    fingerprints = [line.split(":")[9] for line in output.splitlines()
                    if line.startswith("fpr:")]
    if not fingerprints:
        raise ValueError("the repository signing key contains no OpenPGP fingerprint")
    return fingerprints[0]


def write_xml(tree, path):
    ET.indent(tree, space="  ")
    tree.write(path, encoding="utf-8", xml_declaration=True)


# KIWI writes its own dnf5 configuration and ignores the host's, so a mirror
# that sends 1 kB/s would keep the build waiting. KIWI runs this script on the
# file it writes for each Fedora repository; dnf5 then changes to another mirror.
REPOSITORY_SPEED = "repository-speed.sh"
REPOSITORY_SPEED_SCRIPT = """#!/bin/bash
set -euo pipefail
printf 'minrate=200k\\ntimeout=15\\n' >> "$1"
"""
EDGE_REPOSITORY_URL = "https://aurorasilicon.org/fedora-aurora/$releasever/edge/aarch64"


def build_source(repository_url, build_repository=None):
    """The Aurora repository KIWI installs from.

    Testing and stable images install from the live feed they follow. An Edge
    image installs from the signed metadata of its immutable Edge snapshot
    (its packages are that release's assets) and then follows the Edge feed,
    which serves the snapshot only once the Edge train is adopted.
    """
    if build_repository is None:
        return repository_url.rstrip("/")
    if repository_url.rstrip("/") != EDGE_REPOSITORY_URL:
        raise ValueError("a snapshot build repository is only for images that follow the Edge feed")
    repository = Path(build_repository).resolve(strict=True)
    if not all((repository / "repodata" / name).is_file() for name in ("repomd.xml", "repomd.xml.asc")):
        raise ValueError("the Edge build repository needs signed repository metadata")
    return repository.as_uri()


def prepare(source, destination, profile, repository_url, key, fingerprint, lock, build_repository=None):
    source, destination, key = map(Path, (source, destination, key))
    if profile not in PROFILES:
        raise ValueError("unknown Fedora installation profile")
    if destination.exists():
        raise ValueError("output already exists; use a fresh description directory")
    if source.resolve() in destination.resolve().parents:
        raise ValueError("output must be outside the upstream checkout")
    if git(source, "rev-parse", "HEAD") != lock["commit"]:
        raise ValueError("upstream checkout does not match the pinned commit")
    if git(source, "status", "--porcelain"):
        raise ValueError("upstream checkout is not clean")
    url = urllib.parse.urlsplit(repository_url)
    if (url.scheme != "https" or not url.hostname or url.username or url.password
            or url.query or url.fragment or any(c.isspace() for c in repository_url)):
        raise ValueError("repository URL must be an HTTPS base URL without credentials or query")
    # The installed system resolves it for its own release, so an upgrade
    # moves to that release's repository.
    if "$releasever" not in url.path:
        raise ValueError("repository URL must contain $releasever")
    if not key.is_file() or key.is_symlink():
        raise ValueError("repository signing key must be a regular file")
    fingerprint = fingerprint.upper()
    if not re.fullmatch(r"(?:[0-9A-F]{40}|[0-9A-F]{64})", fingerprint):
        raise ValueError("invalid repository signing-key fingerprint")
    if signing_fingerprint(key) != fingerprint:
        raise ValueError("repository signing-key fingerprint does not match")
    kiwi_source = build_source(repository_url, build_repository)

    destination.mkdir(parents=True)
    for name in ("components", "platforms", "repositories", "root"):
        shutil.copytree(source / name, destination / name)
    for name in ("config.xml", "config.sh", "post_bootstrap.sh", "pre_disk_sync.sh", "COPYING"):
        shutil.copy2(source / name, destination / name)

    # KIWI writes the ESP with fsck pass 0, so nothing ever checks it. Linux
    # never clears a FAT dirty bit by itself, so one unclean shutdown leaves the
    # ESP dirty on every later boot, and macOS then refuses to mount it. Pass 2
    # lets systemd-fsck repair it before the mount, as Fedora's own installer does.
    fstab_script = destination / "root/etc/fstab.script"
    if '$2 == "/boot/efi"' not in fstab_script.read_text():
        raise ValueError("upstream ESP fstab handling changed; review the integration")
    with fstab_script.open("a") as script:
        script.write(ESP_FSCK)

    # KIWI runs this in the image root last, after every package is installed.
    last = destination / "pre_disk_sync.sh"
    text = last.read_text()
    if text.count("\nexit 0\n") != 1:
        raise ValueError("upstream final image script changed; review the integration")
    last.write_text(text.replace("\nexit 0\n", """
# aurora-install-keys makes the BrlAPI key on each Mac at its first boot.
rm -f /etc/brlapi.key

exit 0
"""))

    (destination / REPOSITORY_SPEED).write_text(REPOSITORY_SPEED_SCRIPT)
    # No Asahi kernel, bootloader or branding repository can replace Aurora RPMs.
    (destination / "repositories/asahi.xml").unlink()
    for path in destination.rglob("*.xml"):
        tree = ET.parse(path)
        for parent in tree.iter():
            if parent.tag == "type" and parent.get("image") == "oem":
                parent.set("rootfs_label", "AURORA_ROOT")
                arguments = parent.get("kernelcmdline", "").split()
                extra = QUIET_BOOT
                arguments += [argument for argument in extra if argument not in arguments]
                parent.set("kernelcmdline", " ".join(arguments))
            if parent.tag == "systemdisk":
                parent.set("name", "aurora")
            if parent.tag == "repository":
                # KIWI writes gpgcheck=0 into a repository's file unless asked,
                # which overrides rpm-check-signatures. Its <signing> keys are
                # in the image rpm database before the first package.
                if parent.find("source/signing") is None:
                    raise ValueError(f"upstream repository {parent.get('alias')} has no signing key; "
                                     "review the integration")
                parent.set("package_gpgcheck", "true")
                parent.set("customize", REPOSITORY_SPEED)
            for node in list(parent):
                if node.tag == "package" and node.get("name") in REPLACED | set(STOCK_FIRMWARE):
                    parent.remove(node)
                if node.tag == "ignore":
                    name = node.get("name", "")
                    # Apply the full Aurora list once to the Common profile.
                    # Upstream also ignores packages Aurora installs (the PCIe
                    # eGPU firmware); dnf5 refuses a request that matches only
                    # excluded packages, so those ignores go.
                    if name in {"generic-release*", "generic-logos*", *STOCK_FIRMWARE, *INSTALLED}:
                        parent.remove(node)
        write_xml(tree, path)

    tree = ET.parse(destination / "config.xml")
    image = tree.getroot()
    image.set("name", "Fedora-Aurora-Remix")
    image.set("displayname", "Aurora Fedora Remix")
    image.find("description/author").text = "Aurora Silicon"
    image.find("description/contact").text = "https://github.com/aurora-silicon/aurora-installer"
    image.find("description/specification").text = "Aurora Fedora Remix for Apple Silicon"
    image.find("preferences/release-version").text = lock["fedora_release"]
    for node in image.findall("include"):
        if node.get("from") == "this://./repositories/asahi.xml":
            node.set("from", "this://./repositories/aurora.xml")
    write_xml(tree, destination / "config.xml")

    additions = [
        *((name, selected_profile, packages, "package", False)
          for name, (selected_profile, packages) in PACKAGES.items()),
        *((name, selected_profile, packages, "package", True)
          for name, groups in PROFILE_PACKAGES.items()
          for selected_profile, packages in groups),
        *((name, selected_profile, packages, "ignore", True)
          for name, (selected_profile, packages) in EXCLUDED.items()),
    ]
    for name, selected_profile, packages, tag, verify_profile in additions:
        path = destination / name
        tree = ET.parse(path)
        if verify_profile and not any(node.get("name") == selected_profile
                                      for node in tree.iter("profile")):
            raise ValueError(f"upstream {selected_profile} profile changed; review the integration")
        group = ET.SubElement(tree.getroot(), "packages", {
            "type": "image", "profiles": selected_profile,
        })
        for package in packages:
            ET.SubElement(group, tag, {"name": package})
        write_xml(tree, path)

    key_bytes = key.read_bytes()
    key_name = "RPM-GPG-KEY-aurora"
    key_dir = destination / "root/etc/pki/rpm-gpg"
    key_dir.mkdir(parents=True, exist_ok=True)
    (key_dir / key_name).write_bytes(key_bytes)
    # KIWI resolves description-local signing keys before the root filesystem exists.
    (destination / key_name).write_bytes(key_bytes)
    repository = ET.Element("image")
    # Package signatures are checked as for the Fedora repositories above.
    # The build repository has its own alias. aurora-repos ships a dnf5
    # override for the [aurora] repository (repo_gpgcheck=1), and once that
    # package is in the image root dnf5 applies it to a KIWI repository of the
    # same name too. KIWI imports <signing> keys into the rpm database but
    # writes no gpgkey= line, so the metadata check finds no key and dnf5
    # leaves the repository empty: every Aurora package then has "no match".
    # The installed system keeps the [aurora] repository file written below.
    node = ET.SubElement(repository, "repository", {
        "type": "rpm-md", "alias": BUILD_REPOSITORY_ALIAS, "sourcetype": "baseurl", "priority": "1",
        "package_gpgcheck": "true",
    })
    origin = ET.SubElement(node, "source", {"path": kiwi_source})
    ET.SubElement(origin, "signing", {"key": (destination.resolve() / key_name).as_uri()})
    write_xml(ET.ElementTree(repository), destination / "repositories/aurora.xml")
    repo_text, baseurls = re.subn(r"(?m)^baseurl=.*$", lambda _: f"baseurl={repository_url.rstrip('/')}",
                                  REPOSITORY_FILE.read_text())
    if baseurls != 1 or f"gpgkey=file:///etc/pki/rpm-gpg/{key_name}\n" not in repo_text:
        raise ValueError("aurora-repos repository file changed; review the integration")
    repo_dir = destination / "root/etc/yum.repos.d"
    repo_dir.mkdir(parents=True, exist_ok=True)
    (repo_dir / "aurora.repo").write_text(repo_text)
    if profile == "fedora-minimal":
        preset_dir = destination / "root/usr/lib/systemd/system-preset"
        preset_dir.mkdir(parents=True, exist_ok=True)
        (preset_dir / "80-aurora-minimal-getty.preset").write_text(MINIMAL_GETTY_PRESET)
    config = destination / "config.sh"
    text = config.read_text()
    if "kernel-16k-core" not in text:
        raise ValueError("upstream kernel selection changed; review the integration")
    text = text.replace("kernel-16k-core", "kernel-aurora-core")
    # Aurora ships no Fedora Asahi first-boot swap or extras unit to enable.
    text, enabled = re.subn(
        r"(?m)(?:^##.*\n)*^systemctl enable asahi-(?:setup-swap|extras)-firstboot\.service\n", "", text)
    if enabled != 2:
        raise ValueError("upstream first-boot units changed; review the integration")
    # Aurora's own first-boot handles Minimal owner setup and disk encryption;
    # upstream initial-setup requires kmscon >= 10.0.1 and finalize-image disables it anyway.
    text, initial_setup = re.subn(
        r'(?m)^if \[\[ "\$kiwi_profiles" != \*"GNOME"\* \]\] && \[\[ "\$kiwi_profiles" != \*"KDE"\* \]\]; then\n'
        r'(?:^[ \t]*##.*\n|^[ \t]*systemctl enable initial-setup\.service\n|^[ \t]*touch /etc/reconfigSys\n)+^fi\n',
        "",
        text,
    )
    if initial_setup != 1:
        raise ValueError("upstream initial-setup handling changed; review the integration")
    if text.count("\nexit 0\n") != 1:
        raise ValueError("upstream image configuration exit changed; review the integration")
    # Check the RPM's preset result inside the assembled image. A build must
    # fail before exporting an image with required services disabled.
    checks = '''
# systemd applies every preset on the first boot, before / is writable, and
# can change nothing then. Bring the image to its preset state now; the
# installer image is checked for this again when it is sealed.
systemctl preset-all
if [[ "$(systemctl get-default)" != @DEFAULT_TARGET@ ]]; then
    echo 'The image must boot to @DEFAULT_TARGET@' >&2
    exit 1
fi
# The default target is set only now, after aurora-release's %posttrans ran,
# so give a desktop image Fedora's desktop firewalld defaults here
# (FedoraWorkstation zone: AirPlay, DLNA and other desktop features receive).
if [[ -e /etc/firewalld/firewalld-workstation.conf ]]; then
    /usr/libexec/aurora-release/firewalld-desktop-defaults
    if [[ "$(systemctl get-default)" == graphical.target &&
          "$(readlink /etc/firewalld/firewalld.conf)" != firewalld-workstation.conf ]]; then
        echo 'Desktop images must use the FedoraWorkstation firewalld zone' >&2
        exit 1
    fi
fi
if [[ -e /etc/xdg/autostart/imsettings-start.desktop ]]; then
    echo 'imsettings would fail to start on every login' >&2
    exit 1
fi

# Desktop images create the owner with the desktop's own setup, after Aurora
# has protected the disk on the boot splash.
if [[ -f /usr/lib/systemd/system/plasma-setup.service &&
      ( ! -f /usr/lib/systemd/system/plasma-setup.service.d/aurora-firstboot.conf ||
        ! -f /usr/lib/systemd/system/display-manager.service.d/aurora-plasma-setup.conf ||
        ! -x /usr/libexec/aurora/complete-plasma-setup ||
        "$(systemctl is-enabled plasma-setup.service)" != enabled ) ]]; then
    echo 'Plasma Setup must be enabled and wait for Aurora owner setup in this image' >&2
    exit 1
fi
if [[ -f /usr/lib/systemd/system/gdm.service &&
      ! -f /usr/share/gnome-session/sessions/gnome-initial-setup.session ]]; then
    echo 'GNOME images must create the owner with GNOME Initial Setup' >&2
    exit 1
fi
# GDM gives GNOME Initial Setup a temporary user and needs only its group, which
# is all GNOME's own package adds. Fedora's adds a real user of the same name:
# the first session then runs with the wrong user ID and fails, and the text
# console shows until GDM has started a second one.
if grep -Eqs '^u!? +gnome-initial-setup ' /usr/lib/sysusers.d/gnome-initial-setup.conf; then
    mkdir -p /etc/sysusers.d /etc/tmpfiles.d
    echo 'g gnome-initial-setup -' >/etc/sysusers.d/gnome-initial-setup.conf
    echo 'd /var/lib/gnome-initial-setup 0755 root gnome-initial-setup -' \
        >/etc/tmpfiles.d/gnome-initial-setup.conf
    if grep -q '^gnome-initial-setup:' /etc/passwd; then
        userdel gnome-initial-setup
    fi
    systemd-sysusers gnome-initial-setup.conf
    if grep -q '^gnome-initial-setup:' /etc/passwd ||
       ! grep -q '^gnome-initial-setup:' /etc/group; then
        echo 'GNOME Initial Setup must have a group and no user of its own' >&2
        exit 1
    fi
fi
if [[ -f /usr/lib/systemd/system/gdm.service ]] && ! rpm -q gnome-extensions-app >/dev/null; then
    echo 'GNOME images must ship gnome-extensions-app' >&2
    exit 1
fi
if [[ -f /usr/lib/systemd/system/plymouth-quit.service &&
      ! -f /usr/lib/systemd/system/plymouth-quit.service.d/aurora-firstboot.conf ]]; then
    echo 'The boot splash must stay up for the first-boot disk-password prompt' >&2
    exit 1
fi
if [[ -f /usr/lib/systemd/system/kmsconvt@.service &&
      ! -f /usr/lib/systemd/system/kmsconvt@.service.d/aurora-firstboot.conf &&
      ! -f /usr/lib/systemd/system/kmsconvt@tty1.service.d/aurora-firstboot.conf ]]; then
    echo 'kmsconvt@tty1.service must wait for Aurora first-boot setup in this image' >&2
    exit 1
fi
@MINIMAL_CONSOLE_CHECK@if [[ -f /usr/share/plymouth/themes/aurora/aurora.plymouth &&
      "$(plymouth-set-default-theme)" != aurora ]]; then
    echo 'Desktop images must boot to the Aurora splash' >&2
    exit 1
fi

# The first install from the Aurora repository must not ask to trust its key.
rpm --import /etc/pki/rpm-gpg/RPM-GPG-KEY-aurora
if ! rpmkeys --list @SIGNING_FINGERPRINT@ >/dev/null; then
    echo 'The Aurora signing key must be in the image rpm database' >&2
    exit 1
fi

# Reject stale repository images before they can reach installation.
shopt -s nullglob
kernel_configs=(/usr/lib/modules/*/config)
if (( ${#kernel_configs[@]} != 1 )); then
    echo 'Expected exactly one Aurora kernel configuration' >&2
    exit 1
fi
for capability in CONFIG_SECURITY_SELINUX=y CONFIG_SND_SOC_MAX98357A=m; do
    if ! grep -qx "$capability" "${kernel_configs[0]}"; then
        echo "Required Fedora kernel capability missing: $capability" >&2
        exit 1
    fi
done

if [[ "$(systemctl is-enabled aurora-peripherals.service)" != enabled ]]; then
    echo 'Aurora peripheral admission must be enabled in the image' >&2
    exit 1
fi

if [[ "$(systemctl is-enabled aurora-thermal-guard.service)" != enabled ]]; then
    echo 'Aurora thermal guard must be enabled in the image' >&2
    exit 1
fi

# Every profile ships the SSH server with remote login off. The presets
# applied above decide that whatever the install order; refuse an image that
# would still start it.
if ! rpm -q openssh-server >/dev/null; then
    echo 'Every Aurora image must ship openssh-server' >&2
    exit 1
fi
for unit in sshd.service sshd.socket; do
    if [[ "$(systemctl is-enabled "$unit" || true)" != disabled ]]; then
        echo "$unit must be off by default in the image" >&2
        exit 1
    fi
done

# Every profile runs programs with 4K pages out of the box (userpages 4k).
if ! rpm -q aurora-userpages >/dev/null; then
    echo 'Every Aurora image must ship the userpages launcher' >&2
    exit 1
fi

exit 0
'''
    minimal_console_check = """# Fedora Minimal uses getty on tty1 and dynamically spawned VTs (autovt@),
# not kmscon. 80-aurora-minimal-getty.preset overrides Fedora 45's
# 90-default.preset before systemctl preset-all above.
if [[ -e /usr/lib/systemd/system/kmsconvt@.service ]]; then
    echo 'Minimal images must not ship kmscon' >&2
    exit 1
fi
if [[ -e /usr/lib/systemd/system/initial-setup.service || -e /etc/reconfigSys ]]; then
    echo 'Minimal images must not ship or enable initial-setup' >&2
    exit 1
fi
if [[ "$(systemctl is-enabled getty@tty1.service || true)" != enabled ]]; then
    echo 'Minimal images must enable getty@tty1.service' >&2
    exit 1
fi
if [[ "$(basename "$(readlink /etc/systemd/system/autovt@.service || true)")" != getty@.service ]]; then
    echo 'Minimal images must point autovt@.service at getty@.service' >&2
    exit 1
fi
""" if profile == "fedora-minimal" else ""
    checks = checks.replace("@DEFAULT_TARGET@", DEFAULT_TARGETS[profile])
    checks = checks.replace("@MINIMAL_CONSOLE_CHECK@", minimal_console_check)
    text = text.replace("\nexit 0\n", checks.replace("@SIGNING_FINGERPRINT@", fingerprint))
    if build_repository is not None:
        # aurora-repos can install its own copy of the repo file during bootstrap.
        text = text.replace("\nexit 0\n", f"""
grep -qxF 'baseurl={EDGE_REPOSITORY_URL}' /etc/yum.repos.d/aurora.repo
grep -qx 'enabled=1' /etc/yum.repos.d/aurora.repo
exit 0
""")
    config.write_text(text)
    receipt = {
        "schema": 1, "distribution": "Aurora Fedora Remix",
        "fedora_release": lock["fedora_release"], "architecture": "aarch64",
        "installation_profile": profile, "kiwi_profile": PROFILES[profile],
        "upstream": lock, "repository_url": repository_url.rstrip("/"),
        "signing_key_fingerprint": fingerprint,
        "signing_key_sha256": hashlib.sha256(key_bytes).hexdigest(),
        "layout": {"kind": "fedora-btrfs-v1", "partitions": ["esp", "boot", "root"],
                   "boot_filesystem": "ext4", "root_filesystem": "btrfs",
                   "root_label": "AURORA_ROOT",
                   "root_subvolume": "root", "home_subvolume": "home",
                   "boot_manager": "grub2", "initramfs": "dracut"},
        "packages": {
            name: [*packages, *(pkg for _, extra in PROFILE_PACKAGES.get(name, []) for pkg in extra)]
            for name, (_, packages) in PACKAGES.items()
        },
        "excluded_packages": {name: packages for name, (_, packages) in EXCLUDED.items()},
        "build_command": ["kiwi-ng", "--target-arch=aarch64", "--type=oem", f"--profile={PROFILES[profile]}",
                          "system", "build", "--description", str(destination.resolve()),
                          "--target-dir", str(destination.resolve().with_name(destination.name + "-image"))],
        "image_built": False,
    }
    (destination / "aurora-image.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return receipt


# Each Fedora release builds from its own pinned Fedora Asahi Remix description.
LOCKS = {"44": "upstream.json", "45": "upstream-f45.json"}


def lock(fedora_release):
    data = json.loads((HERE / LOCKS[fedora_release]).read_text())
    if data["fedora_release"] != fedora_release:
        raise ValueError(f"{LOCKS[fedora_release]} pins Fedora {data['fedora_release']}")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--profile", choices=PROFILES, default="fedora-gnome")
    parser.add_argument("--repository-url", required=True)
    parser.add_argument("--signing-key", type=Path, required=True)
    parser.add_argument("--signing-key-fingerprint", required=True)
    parser.add_argument("--fedora-release", choices=sorted(LOCKS), default="45")
    parser.add_argument("--build-repository", type=Path,
                        help="signed Edge snapshot metadata to install from (images that follow the Edge feed)")
    args = parser.parse_args()
    try:
        receipt = prepare(args.upstream, args.output, args.profile, args.repository_url,
                          args.signing_key, args.signing_key_fingerprint,
                          lock(args.fedora_release), args.build_repository)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    main()
