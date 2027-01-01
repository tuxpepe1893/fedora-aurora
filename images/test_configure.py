#!/usr/bin/env python3
"""Exercise image preparation without building or installing an operating system."""

import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import unittest
from unittest import mock
import xml.etree.ElementTree as ET

spec = importlib.util.spec_from_file_location("configure", Path(__file__).with_name("configure.py"))
configure = importlib.util.module_from_spec(spec)
spec.loader.exec_module(configure)


# Fedora Asahi's config.sh enables initial-setup on Minimal and its first-boot units like this.
UPSTREAM_INITIAL_SETUP = """if [[ "$kiwi_profiles" != *"GNOME"* ]] && [[ "$kiwi_profiles" != *"KDE"* ]]; then
	## Enable initial-setup
	systemctl enable initial-setup.service
	## Enable reconfig mode
	touch /etc/reconfigSys
fi
"""
UPSTREAM_UNITS = UPSTREAM_INITIAL_SETUP + """
## Enable swap setup on firstboot
systemctl enable asahi-setup-swap-firstboot.service

## Enable extras install on firstboot; this will only run if the extras are
## actually present (and self disable afterwards)
systemctl enable asahi-extras-firstboot.service
"""


class ConfigureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix="aurora-fedora-test-")
        cls.root = Path(cls.temporary.name)
        cls.source = cls.root / "upstream"
        cls.source.mkdir()
        for name in ("components", "platforms", "repositories", "root"):
            (cls.source / name).mkdir()
        (cls.source / "config.xml").write_text('''<image name="Fedora-Asahi-Remix">
          <description><author>Upstream</author><contact>upstream@example.org</contact><specification>Upstream</specification></description>
          <preferences><release-version>44</release-version><rpm-check-signatures>true</rpm-check-signatures></preferences>
          <include from="this://./repositories/asahi.xml"/></image>''')
        for path, (profile, _) in configure.PACKAGES.items():
            extra_profiles = "".join(
                f'<profile name="{extra}"/>'
                for extra, _ in configure.PROFILE_PACKAGES.get(path, [])
            )
            (cls.source / path).write_text(
                f'<image><profiles><profile name="{profile}"/>{extra_profiles}</profiles>'
                f'<packages type="image" profiles="{profile}"><package name="kernel-16k"/>'
                '<package name="fedora-release-kde"/><package name="mesa-dri-drivers"/>'
                '<package name="dracut-asahi"/><package name="linux-firmware-vendor"/>'
                '<ignore name="linux-firmware"/>'
                '<ignore name="amd-gpu-firmware"/><ignore name="intel-gpu-firmware"/>'
                '<ignore name="nvidia-gpu-firmware"/><ignore name="iwlwifi-mvm-firmware"/>'
                '<ignore name="qcom-firmware"/><ignore name="dracut-config-rescue"/></packages></image>')

        (cls.source / "repositories/asahi.xml").write_text("<image/>")
        (cls.source / "repositories/core.xml").write_text("<image>" + "".join(
            f'<repository type="rpm-md" alias="{alias}" sourcetype="metalink">'
            f'<source path="https://mirrors.fedoraproject.org/metalink?repo={repo}&amp;arch=$basearch">'
            '<signing key="file:///usr/share/distribution-gpg-keys/fedora/RPM-GPG-KEY-fedora-$releasever-primary"/>'
            '</source></repository>'
            for alias, repo in (("fedora", "fedora-$releasever"), ("updates", "updates-released-f$releasever")))
            + "</image>")
        (cls.source / "root/etc").mkdir()
        (cls.source / "root/etc/fstab.script").write_text(
            "#!/bin/sh\n"
            "gawk -i inplace '$2 == \"/boot/efi\" { $4 = $4\",umask=0077,shortname=winnt\" } "
            "{ print $0 }' /etc/fstab\n")
        for name, arguments in (("workstation", "rhgb quiet"), ("minimal", "")):
            profiles = '<profiles><profile name="Minimal"/></profiles>' if name == "minimal" else ""
            pkgs = (
                '<packages type="image" patternType="plusRecommended" profiles="Minimal">'
                '<package name="fedora-release"/><package name="initial-setup"/></packages>'
                if name == "minimal" else ""
            )
            (cls.source / f"platforms/{name}.xml").write_text(
                f'<image>{profiles}<preferences><type image="oem" kernelcmdline="{arguments}" '
                f'rootfs_label="fedora"/></preferences>{pkgs}</image>')
        for name in ("config.sh", "post_bootstrap.sh", "pre_disk_sync.sh"):
            (cls.source / name).write_text("#!/bin/bash\nset -euo pipefail\n# kernel-16k-core\n" + UPSTREAM_UNITS + "exit 0\n")
        (cls.source / "COPYING").write_text("upstream license fixture\n")
        subprocess.run(["git", "init", "-q", str(cls.source)], check=True)
        subprocess.run(["git", "-C", str(cls.source), "add", "."], check=True)
        subprocess.run(["git", "-C", str(cls.source), "-c", "user.name=Fixture",
                        "-c", "user.email=fixture@example.org", "commit", "-qm", "fixture"], check=True)
        cls.lock = {"commit": configure.git(cls.source, "rev-parse", "HEAD"), "fedora_release": "44"}
        cls.home = cls.root / "gpg"
        cls.home.mkdir(mode=0o700)
        subprocess.run(["gpg", "--no-options", "--homedir", str(cls.home), "--batch",
                        "--pinentry-mode", "loopback", "--passphrase", "", "--quick-generate-key",
                        "Aurora fixture <fixture@example.org>", "ed25519", "sign", "0"],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.key = cls.root / "key.asc"
        cls.key.write_bytes(subprocess.check_output([
            "gpg", "--no-options", "--homedir", str(cls.home), "--armor", "--export",
        ]))
        cls.fingerprint = configure.signing_fingerprint(cls.key)

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def prepare(self, output, **kwargs):
        args = dict(source=self.source, destination=output, profile="fedora-kde",
                    repository_url="https://packages.example.org/fedora/$releasever/aarch64",
                    key=self.key, fingerprint=self.fingerprint, lock=self.lock)
        args.update(kwargs)
        return configure.prepare(**args)

    @staticmethod
    def image_config(output, image):
        """Redirect all image probes before the first run, including Plymouth and firewalld."""
        config = output / "config.sh"
        root = shlex.quote(str(image))
        config.write_text(re.sub(r"(?<![\w/])/(?:usr|etc)/", lambda m: root + m[0], config.read_text()))
        return config

    @staticmethod
    def mock_image_commands(commands, systemctl):
        """Stand-ins for the image's systemctl and rpm. `systemctl` is the
        script body for every unit but sshd, which is installed and off."""
        commands.mkdir()
        (commands / "systemctl").write_text(
            '#!/bin/bash\ncase "$*" in is-enabled*sshd*) echo disabled; exit 1 ;; *sshd*) exit 0 ;;\n'
            '  preset-all) exit 0 ;; get-default) echo "${AURORA_TEST_DEFAULT_TARGET:-graphical.target}"; exit 0 ;;\n'
            'esac\n' + systemctl)
        for name in ("rpm", "rpmkeys"):
            (commands / name).write_text("#!/bin/sh\nexit 0\n")
        for name in ("systemctl", "rpm", "rpmkeys"):
            (commands / name).chmod(0o755)

    def test_all_profiles_keep_fedora_layout_and_aurora_packages(self):
        for profile, kiwi in configure.PROFILES.items():
            with self.subTest(profile=profile):
                out = self.root / profile
                receipt = self.prepare(out, profile=profile)
                self.assertEqual(receipt["kiwi_profile"], kiwi)
                self.assertFalse(receipt["image_built"])
                self.assertIn("--target-arch=aarch64", receipt["build_command"])
                self.assertEqual(receipt["layout"]["root_subvolume"], "root")
                self.assertEqual(receipt["layout"]["boot_manager"], "grub2")
                image = ET.parse(out / "config.xml").getroot()
                self.assertEqual(image.get("name"), "Fedora-Aurora-Remix")
                self.assertEqual(image.get("displayname"), "Aurora Fedora Remix")
                self.assertEqual(image.find("description/specification").text,
                                 "Aurora Fedora Remix for Apple Silicon")
                self.assertEqual(receipt["distribution"], "Aurora Fedora Remix")
                self.assertEqual(image.find("preferences/rpm-check-signatures").text, "true")
                names = {n.get("name") for p in out.rglob("*.xml")
                         for n in ET.parse(p).getroot().iter("package")}
                self.assertFalse(configure.REPLACED & names)
                self.assertFalse({"dracut-asahi", "linux-firmware-vendor"} & names)
                self.assertIn("aurora-vendor-firmware", names)
                self.assertIn("update-aura", names)
                self.assertIn("kernel-aurora", names)
                self.assertIn("mesa-aurora-vulkan-drivers", names)
                self.assertIn("mesa-aurora-libOpenCL", names)
                self.assertIn("aurora-flatpak-gl", names)
                self.assertIn("libva-v4l2-request-avd", names)
                self.assertIn("libavcodec-freeworld", names)
                exclusions = {n.get("name") for p in out.rglob("*.xml")
                              for n in ET.parse(p).getroot().iter("ignore")}
                self.assertTrue(set(configure.STOCK_FIRMWARE) <= exclusions)
                self.assertFalse({"aurora-firmware", "aurora-wifi-firmware", "avd-fw"} & exclusions)
                self.assertIn("dracut-config-rescue", exclusions)
                # dnf5 fails on a requested package that matches only excluded ones.
                self.assertFalse(names & exclusions, names & exclusions)
                self.assertTrue({"amd-gpu-firmware", "intel-gpu-firmware", "nvidia-gpu-firmware"} <= names)
                self.assertTrue({"mt7xxx-firmware", "realtek-firmware"} <= names)
                self.assertFalse((out / "repositories/asahi.xml").exists())
                self.assertEqual((out / "root/etc/yum.repos.d/aurora.repo").read_text(), re.sub(
                    r"(?m)^baseurl=.*$", "baseurl=https://packages.example.org/fedora/$releasever/aarch64",
                    configure.REPOSITORY_FILE.read_text()))
                self.assertEqual((out / "root/etc/pki/rpm-gpg/RPM-GPG-KEY-aurora").read_bytes(), self.key.read_bytes())
                self.assertEqual((out / "COPYING").read_text(), "upstream license fixture\n")
                self.assertEqual(json.loads((out / "aurora-image.json").read_text()), receipt)
        self.assertEqual(configure.git(self.source, "status", "--porcelain"), "")

    def test_first_boot_wifi_and_thermal_guard_are_required_in_every_image(self):
        for release in ("44", "45"):
            for profile in configure.PROFILES:
                with self.subTest(release=release, profile=profile):
                    output = self.root / f"common-{release}-{profile}"
                    self.prepare(output, profile=profile,
                                 lock={**self.lock, "fedora_release": release})
                    base = ET.parse(output / "components/base.xml")
                    for name in ("aurora-wifisync", "aurora-thermal-guard"):
                        packages = base.findall(".//packages[@profiles='Common'][@type='image']"
                                                f"/package[@name='{name}']")
                        self.assertEqual(len(packages), 1, name)

    def test_boot_is_quiet_by_default(self):
        out = self.root / "quiet"
        self.prepare(out)
        types = {path.stem: ET.parse(path).getroot().find("preferences/type")
                 for path in (out / "platforms").glob("*.xml")}
        self.assertEqual(types["workstation"].get("kernelcmdline"),
                         "rhgb quiet loglevel=3 rd.udev.log_level=3 systemd.show_status=auto")
        self.assertEqual(types["minimal"].get("kernelcmdline"),
                         "quiet loglevel=3 rd.udev.log_level=3 systemd.show_status=auto")
        self.assertEqual(types["minimal"].get("rootfs_label"), "AURORA_ROOT")

    def test_every_profile_ships_the_page_size_launcher(self):
        for profile in configure.PROFILES:
            with self.subTest(profile=profile):
                out = self.root / f"userpages-{profile}"
                self.prepare(out, profile=profile)
                names = {n.get("name") for p in out.rglob("*.xml")
                         for n in ET.parse(p).getroot().iter("package")}
                self.assertIn("aurora-userpages", names)
                arguments = {argument for p in (out / "platforms").glob("*.xml")
                             for node in ET.parse(p).getroot().iter("type")
                             for argument in node.get("kernelcmdline", "").split()}
                # The kernel turns 4K userspace on by itself; no argument.
                self.assertFalse({a for a in arguments if a.startswith("user4k=")})
        script = (self.root / "userpages-fedora-minimal/config.sh").read_text()
        check = script[script.index("# Every profile runs programs with 4K pages"):script.rindex("\nexit 0\n")]
        bindir = self.root / "userpages-bin"
        bindir.mkdir()
        (bindir / "rpm").write_text('#!/bin/sh\n[ "$*" = "-q aurora-userpages" ] && [ "$FAKE_INSTALLED" = 1 ]\n')
        (bindir / "rpm").chmod(0o755)
        for installed in ("1", "0"):
            with self.subTest(installed=installed):
                env = dict(os.environ, PATH=f"{bindir}:{os.environ['PATH']}", FAKE_INSTALLED=installed)
                result = subprocess.run(["bash", "-euo", "pipefail", "-c", check], env=env,
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, installed == "1", result.stderr)

    def test_esp_is_checked_at_boot(self):
        out = self.root / "esp-fsck"
        self.prepare(out)
        script = (out / "root/etc/fstab.script").read_text()
        fstab = ("UUID=r / btrfs x-systemd.growfs,compress=zstd:1,defaults,subvol=root 0 1\n"
                 "UUID=b /boot ext4 defaults 0 0\n"
                 "UUID=e /boot/efi vfat defaults 0 0\n"
                 "UUID=r /home btrfs subvol=home 0 0\n")
        # Run each in-place edit as a filter, in order, on a KIWI-style fstab.
        programs = [line.split("'")[1] for line in script.splitlines()
                    if line.startswith("gawk -i inplace ")]
        self.assertEqual(len(programs), 2)
        for program in programs:
            fstab = subprocess.run(["awk", program], input=fstab, text=True,
                                   check=True, capture_output=True).stdout
        self.assertEqual(fstab.splitlines(), [
            "UUID=r / btrfs x-systemd.growfs,compress=zstd:1,defaults,subvol=root 0 1",
            "UUID=b /boot ext4 defaults 0 0",
            "UUID=e /boot/efi vfat defaults,umask=0077,shortname=winnt 0 2",
            "UUID=r /home btrfs subvol=home 0 0",
        ])
        self.assertEqual(configure.git(self.source, "status", "--porcelain"), "")

    def test_brlapi_key_is_removed_last(self):
        # In KIWI's last script in the image root, never in config.sh, which
        # these tests run on the build machine.
        for profile in configure.PROFILES:
            with self.subTest(profile=profile):
                out = self.root / f"keys-{profile}"
                self.prepare(out, profile=profile)
                last = (out / "pre_disk_sync.sh").read_text()
                self.assertTrue(last.endswith("\nrm -f /etc/brlapi.key\n\nexit 0\n"), last)
                self.assertNotIn("brlapi.key", (out / "config.sh").read_text())

    def test_every_profile_ships_sshd_off(self):
        for profile in configure.PROFILES:
            with self.subTest(profile=profile):
                out = self.root / f"sshd-{profile}"
                self.prepare(out, profile=profile)
                names = {n.get("name") for p in out.rglob("*.xml")
                         for n in ET.parse(p).getroot().iter("package")}
                self.assertIn("openssh-server", names)
                # USB4 and Thunderbolt PCIe tunnels need bolt on every profile.
                self.assertIn("bolt", names)
        # Run the image's SSH check against stand-in rpm and systemctl.
        script = (self.root / "sshd-fedora-kde/config.sh").read_text()
        check = script[script.index("# Every profile ships the SSH server"):script.rindex("\nexit 0\n")]
        bindir = self.root / "sshd-bin"
        bindir.mkdir()
        (bindir / "rpm").write_text('#!/bin/sh\n[ "$FAKE_SSHD_INSTALLED" = 1 ]\n')
        (bindir / "systemctl").write_text(
            '#!/bin/sh\necho "$@" >> "$FAKE_SYSTEMCTL_LOG"\n'
            'case $1 in is-enabled) echo "$FAKE_SSHD_STATE"; [ "$FAKE_SSHD_STATE" = enabled ] ;; esac\n')
        for tool in ("rpm", "systemctl"):
            (bindir / tool).chmod(0o755)
        for installed, state, passes in (("1", "disabled", True), ("1", "enabled", False),
                                         ("0", "disabled", False)):
            with self.subTest(installed=installed, state=state):
                log = self.root / f"sshd-systemctl-{installed}-{state}.log"
                env = dict(os.environ, PATH=f"{bindir}:{os.environ['PATH']}", FAKE_SSHD_INSTALLED=installed,
                           FAKE_SSHD_STATE=state, FAKE_SYSTEMCTL_LOG=str(log))
                result = subprocess.run(["bash", "-euo", "pipefail", "-c", check], env=env,
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, passes, result.stderr)
        self.assertLess(script.index("\nsystemctl preset-all\n"), script.index("# Every profile ships the SSH server"))

    def test_image_trusts_the_aurora_signing_key(self):
        out = self.root / "signing-key"
        self.prepare(out)
        script = (out / "config.sh").read_text()
        check = script[script.index("# The first install from the Aurora"):script.index("# Reject stale")]
        self.assertIn(f"rpmkeys --list {self.fingerprint} ", check)
        # The image build checks every Aurora package against that key too.
        repository = ET.parse(out / "repositories/aurora.xml").getroot().find("repository")
        self.assertEqual(repository.get("package_gpgcheck"), "true")
        self.assertEqual(repository.find("source/signing").get("key"),
                         (out.resolve() / "RPM-GPG-KEY-aurora").as_uri())
        bindir = self.root / "signing-key-bin"
        bindir.mkdir()
        (bindir / "rpm").write_text('#!/bin/sh\necho "rpm $*" >> "$FAKE_RPM_LOG"\n')
        (bindir / "rpmkeys").write_text('#!/bin/sh\necho "rpmkeys $*" >> "$FAKE_RPM_LOG"\n[ "$FAKE_KEY_PRESENT" = 1 ]\n')
        for tool in ("rpm", "rpmkeys"):
            (bindir / tool).chmod(0o755)
        for present in ("1", "0"):
            with self.subTest(present=present):
                log = self.root / f"signing-key-{present}.log"
                env = dict(os.environ, PATH=f"{bindir}:{os.environ['PATH']}",
                           FAKE_KEY_PRESENT=present, FAKE_RPM_LOG=str(log))
                result = subprocess.run(["bash", "-euo", "pipefail", "-c", check], env=env,
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, present == "1", result.stderr)
                self.assertEqual(log.read_text().splitlines(), [
                    "rpm --import /etc/pki/rpm-gpg/RPM-GPG-KEY-aurora",
                    f"rpmkeys --list {self.fingerprint}"])

    def test_image_build_checks_fedora_package_signatures(self):
        out = self.root / "fedora-signatures"
        self.prepare(out)
        repositories = {node.get("alias"): node for path in (out / "repositories").glob("*.xml")
                        for node in ET.parse(path).getroot().iter("repository")}
        self.assertEqual(set(repositories), {"fedora", "updates", configure.BUILD_REPOSITORY_ALIAS})
        # No dnf5 override from aurora-repos may apply to a build repository:
        # KIWI writes no gpgkey= line, so repo_gpgcheck=1 empties it.
        overridden = set(re.findall(r"(?m)^\[([^\]]+)\]", configure.OVERRIDE_FILE.read_text()))
        self.assertTrue(overridden)
        self.assertFalse(overridden & set(repositories), overridden & set(repositories))
        for alias, node in repositories.items():
            with self.subTest(alias=alias):
                self.assertEqual(node.get("package_gpgcheck"), "true")
                self.assertEqual(node.get("customize"),
                                 None if alias == configure.BUILD_REPOSITORY_ALIAS else configure.REPOSITORY_SPEED)
                self.assertIsNotNone(node.find("source/signing"))
        self.assertEqual(repositories["fedora"].find("source/signing").get("key"),
                         "file:///usr/share/distribution-gpg-keys/fedora/RPM-GPG-KEY-fedora-$releasever-primary")

        def unsigned(source):
            path = source / "repositories/core.xml"
            path.write_text(re.sub(r"<signing [^>]*/>", "", path.read_text(), count=1))

        source, lock = self.variant("upstream-unsigned", unsigned)
        with self.assertRaisesRegex(ValueError, "fedora has no signing key"):
            self.prepare(self.root / "rejected-unsigned", source=source, lock=lock)

    def test_requires_the_aurora_repos_repository_file(self):
        changed = self.root / "changed.repo"
        changed.write_text("[aurora]\nname=Aurora\nmetalink=https://packages.example.org/metalink\n")
        original = configure.REPOSITORY_FILE
        configure.REPOSITORY_FILE = changed
        try:
            with self.assertRaises(ValueError):
                self.prepare(self.root / "changed-repository")
        finally:
            configure.REPOSITORY_FILE = original

    def test_rejects_wrong_source_key_profile_and_unsafe_repository(self):
        cases = [dict(lock={**self.lock, "commit": "0" * 40}),
                 dict(fingerprint="0" * 40), dict(profile="not-fedora"),
                 dict(repository_url="http://packages.example.org"),
                 dict(repository_url="https://user:secret@packages.example.org"),
                 dict(repository_url="https://packages.example.org/?token=secret"),
                 dict(repository_url="https://packages.example.org/fedora/44/aarch64"),
                 dict(repository_url="https://packages.example.org/fedora?release=$releasever")]
        for index, kwargs in enumerate(cases):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.prepare(self.root / f"rejected-{index}", **kwargs)
            self.assertFalse((self.root / f"rejected-{index}").exists())

    def test_does_not_overwrite_an_existing_description(self):
        destination = self.root / "existing"
        destination.mkdir()
        (destination / "keep").write_text("preserve")
        with self.assertRaises(ValueError):
            self.prepare(destination)
        self.assertEqual((destination / "keep").read_text(), "preserve")

    def test_image_configuration_rejects_inactive_service_presets(self):
        output = self.root / "peripheral-preset"
        self.prepare(output)
        image_root = self.root / "peripheral-image-root"
        config = self.image_config(output, image_root)
        kernel = image_root / "usr/lib/modules/fixture/config"
        kernel.parent.mkdir(parents=True)
        kernel.write_text("CONFIG_SECURITY_SELINUX=y\nCONFIG_SND_SOC_MAX98357A=m\n")
        commands = self.root / "mock-commands"
        self.mock_image_commands(commands,
                                 'if [[ "$2" == "$TEST_UNIT" ]]; then echo "$TEST_STATE"; else echo enabled; fi\n')
        for unit in ("aurora-peripherals.service", "aurora-thermal-guard.service"):
            for state in ("enabled", "disabled", "masked", "static", "not-found"):
                with self.subTest(unit=unit, state=state):
                    result = subprocess.run(["bash", str(config)],
                                            env={**os.environ, "PATH": str(commands) + ":" + os.environ["PATH"],
                                                 "TEST_UNIT": unit, "TEST_STATE": state},
                                            capture_output=True, text=True)
                    self.assertEqual(result.returncode == 0, state == "enabled", result.stderr)

    def test_kde_image_requires_both_setup_ordering_and_login_cleanup(self):
        output = self.root / "plasma-setup-contract"
        self.prepare(output)
        image = self.root / "plasma-image-root"
        units = image / "usr/lib/systemd/system"
        units.mkdir(parents=True)
        config = self.image_config(output, image)
        kernel = image / "usr/lib/modules/fixture/config"
        kernel.parent.mkdir(parents=True)
        kernel.write_text("CONFIG_SECURITY_SELINUX=y\nCONFIG_SND_SOC_MAX98357A=m\n")
        commands = self.root / "plasma-commands"
        self.mock_image_commands(commands, "printf 'enabled\\n'\n")
        env = {**os.environ, "PATH": str(commands) + ":" + os.environ["PATH"]}

        def accepted():
            return subprocess.run(["bash", str(config)], env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE).returncode == 0

        self.assertTrue(accepted())  # Minimal images have no Plasma Setup.
        (units / "plasma-setup.service").touch()
        self.assertFalse(accepted())
        ordering = units / "plasma-setup.service.d/aurora-firstboot.conf"
        ordering.parent.mkdir()
        ordering.touch()
        self.assertFalse(accepted())  # The earlier ordering-only RPM is insufficient.
        cleanup = units / "display-manager.service.d/aurora-plasma-setup.conf"
        cleanup.parent.mkdir()
        cleanup.touch()
        self.assertFalse(accepted())
        helper = image / "usr/libexec/aurora/complete-plasma-setup"
        helper.parent.mkdir(parents=True)
        helper.touch()
        self.assertFalse(accepted())
        helper.chmod(0o755)
        self.assertTrue(accepted())

    def test_desktop_images_require_their_own_account_setup(self):
        output = self.root / "desktop-setup-contract"
        self.prepare(output, profile="fedora-gnome")
        image = self.root / "gnome-image-root"
        units = image / "usr/lib/systemd/system"
        units.mkdir(parents=True)
        sessions = image / "usr/share/gnome-session/sessions"
        config = self.image_config(output, image)
        kernel = image / "usr/lib/modules/fixture/config"
        kernel.parent.mkdir(parents=True)
        kernel.write_text("CONFIG_SECURITY_SELINUX=y\nCONFIG_SND_SOC_MAX98357A=m\n")
        commands = self.root / "gnome-commands"
        self.mock_image_commands(commands, "printf 'enabled\\n'\n")
        env = {**os.environ, "PATH": str(commands) + ":" + os.environ["PATH"]}

        def accepted():
            return subprocess.run(["bash", str(config)], env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE).returncode == 0

        self.assertTrue(accepted())
        (units / "gdm.service").touch()
        self.assertFalse(accepted())
        sessions.mkdir(parents=True)
        (sessions / "gnome-initial-setup.session").touch()
        self.assertTrue(accepted())
        (units / "plymouth-quit.service").touch()
        self.assertFalse(accepted())
        dropin = units / "plymouth-quit.service.d/aurora-firstboot.conf"
        dropin.parent.mkdir()
        dropin.touch()
        self.assertTrue(accepted())
        (units / "kmsconvt@.service").touch()
        self.assertFalse(accepted())
        kmscon_template_dropin = units / "kmsconvt@.service.d/aurora-firstboot.conf"
        kmscon_template_dropin.parent.mkdir()
        kmscon_template_dropin.touch()
        self.assertTrue(accepted())
        kmscon_template_dropin.unlink()
        self.assertFalse(accepted())
        kmscon_dropin = units / "kmsconvt@tty1.service.d/aurora-firstboot.conf"
        kmscon_dropin.parent.mkdir()
        kmscon_dropin.touch()
        self.assertTrue(accepted())
        desktop = ET.parse(output / "components/desktop-environments.xml").getroot()
        desktop_packages = {n.get("name") for g in desktop.iter("packages")
                            if g.get("profiles") == "DesktopCommon" for n in g.iter("package")}
        self.assertIn("plymouth-theme-aurora", desktop_packages)
        # GameMode with Aurora's settings ships on desktops, not on minimal.
        self.assertLessEqual({"gamemode", "aurora-gamemode"}, desktop_packages)
        base = ET.parse(output / "components/base.xml").getroot()
        self.assertFalse({"gamemode", "aurora-gamemode"} & {n.get("name") for n in base.iter("package")})

    def desktop_fixture(self, name, profile):
        output = self.root / name
        self.prepare(output, profile=profile)
        image = self.root / f"{name} image"
        config = self.image_config(output, image)
        kernel = image / "usr/lib/modules/fixture/config"
        kernel.parent.mkdir(parents=True)
        kernel.write_text("CONFIG_SECURITY_SELINUX=y\nCONFIG_SND_SOC_MAX98357A=m\n")
        commands = self.root / f"{name}-commands"
        self.mock_image_commands(commands, "printf 'enabled\\n'\n")
        return config, image, commands

    def test_firewalld_check_runs_the_image_helper(self):
        config, image, commands = self.desktop_fixture("firewall", "fedora-kde")
        firewall = image / "etc/firewalld"
        firewall.mkdir(parents=True)
        (firewall / "firewalld-workstation.conf").touch()
        helper = image / "usr/libexec/aurora-release/firewalld-desktop-defaults"
        helper.parent.mkdir(parents=True)
        helper.write_text('#!/bin/sh\ntouch "$FIREWALL_MARKER"\n')
        helper.chmod(0o755)
        marker = self.root / "firewall.called"
        env = {**os.environ, "PATH": f"{commands}:{os.environ['PATH']}", "FIREWALL_MARKER": str(marker)}

        result = subprocess.run(["bash", str(config)], env=env, capture_output=True, text=True)
        self.assertTrue(marker.is_file())
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Desktop images must use the FedoraWorkstation firewalld zone", result.stderr)
        (firewall / "firewalld.conf").symlink_to("firewalld-workstation.conf")
        result = subprocess.run(["bash", str(config)], env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_splash_check_uses_only_the_image_theme(self):
        config, image, commands = self.desktop_fixture("splash", "fedora-gnome")
        chooser = commands / "plymouth-set-default-theme"
        chooser.write_text('#!/bin/sh\necho "$SPLASH" >> "$SPLASH_LOG"\necho "$SPLASH"\n')
        chooser.chmod(0o755)
        log = self.root / "splash.log"

        def run(splash):
            env = {**os.environ, "PATH": f"{commands}:{os.environ['PATH']}",
                   "SPLASH": splash, "SPLASH_LOG": str(log)}
            return subprocess.run(["bash", str(config)], env=env, capture_output=True, text=True)

        # Even on an Aurora host, only an installed image theme should invoke the chooser.
        result = run("bgrt")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(log.exists())
        theme = image / "usr/share/plymouth/themes/aurora/aurora.plymouth"
        theme.parent.mkdir(parents=True)
        theme.touch()
        result = run("bgrt")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Desktop images must boot to the Aurora splash", result.stderr)
        result = run("aurora")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(log.read_text().splitlines(), ["bgrt", "aurora"])

    def test_tg3_firmware_is_common_without_split_firmware(self):
        for release in ("44", "45"):
            with self.subTest(release=release):
                output = self.root / f"tg3-{release}"
                self.prepare(output, profile="fedora-minimal", lock={**self.lock, "fedora_release": release})
                base = ET.parse(output / "components/base.xml")
                common = base.findall(".//packages[@profiles='Common']")
                self.assertTrue(any(g.find("package[@name='linux-firmware']") is not None for g in common))
                excluded = {n.get("name") for g in common for n in g.iter("ignore")}
                self.assertNotIn("linux-firmware", excluded)
                self.assertLessEqual({"brcmfmac-firmware", "iwlwifi-mvm-firmware", "cirrus-audio-firmware",
                                      "amd-ucode-firmware"}, excluded)

    def test_images_keep_the_stock_video_player(self):
        for profile in ("fedora-gnome", "fedora-kde", "fedora-minimal"):
            with self.subTest(profile=profile):
                output = self.root / f"video-{profile}"
                self.prepare(output, profile=profile, lock={**self.lock, "fedora_release": "45"})
                named = {n.get("name") for path in (output / "components").glob("*.xml")
                         for n in ET.parse(path).iter("package")}
                self.assertIn("aurora-platform", named)
                self.assertFalse({"mpv", "aurora-mpv-defaults"} & named)

    def test_gnome_images_ship_extensions_app(self):
        component = "components/desktop-environments.xml"
        for release in ("44", "45"):
            with self.subTest(release=release):
                output = self.root / f"gnome-ext-{release}"
                receipt = self.prepare(output, profile="fedora-gnome",
                                       lock={**self.lock, "fedora_release": release})
                groups = ET.parse(output / component).iter("packages")
                profiles = [group.get("profiles") for group in groups
                            if group.find("package[@name='gnome-extensions-app']") is not None]
                self.assertEqual(profiles, ["GNOME-Desktop"])
                self.assertIn("gnome-extensions-app", receipt["packages"][component])
                base = ET.parse(output / "components/base.xml")
                self.assertIsNone(base.find(".//package[@name='gnome-extensions-app']"))

        output = self.root / "gnome-ext-check"
        self.prepare(output, profile="fedora-gnome")
        image = self.root / "gnome-ext-root"
        units = image / "usr/lib/systemd/system"
        units.mkdir(parents=True)
        (units / "gdm.service").touch()
        sessions = image / "usr/share/gnome-session/sessions"
        sessions.mkdir(parents=True)
        (sessions / "gnome-initial-setup.session").touch()
        kernel = image / "usr/lib/modules/fixture/config"
        kernel.parent.mkdir(parents=True)
        kernel.write_text("CONFIG_SECURITY_SELINUX=y\nCONFIG_SND_SOC_MAX98357A=m\n")
        config = self.image_config(output, image)
        commands = self.root / "gnome-ext-commands"
        self.mock_image_commands(commands, "printf 'enabled\\n'\n")
        (commands / "rpm").write_text(
            '#!/bin/sh\nif [ "$1" = "-q" ] && [ "$2" = "gnome-extensions-app" ]; then exit "${MOCK_EXT_RC:-0}"; fi\nexit 0\n'
        )
        (commands / "rpm").chmod(0o755)
        env = {**os.environ, "PATH": f"{commands}:{os.environ['PATH']}"}
        res_fail = subprocess.run(["bash", str(config)], env={**env, "MOCK_EXT_RC": "1"},
                                  capture_output=True, text=True)
        self.assertNotEqual(res_fail.returncode, 0)
        self.assertIn("gnome-extensions-app", res_fail.stderr)
        res_ok = subprocess.run(["bash", str(config)], env={**env, "MOCK_EXT_RC": "0"},
                                capture_output=True, text=True)
        self.assertEqual(res_ok.returncode, 0, res_ok.stderr)

    def test_gnome_initial_setup_has_no_user_of_its_own(self):
        output = self.root / "gnome-setup-user"
        self.prepare(output, profile="fedora-gnome")
        image = self.root / "gnome-setup-root"
        kernel = image / "usr/lib/modules/fixture/config"
        kernel.parent.mkdir(parents=True)
        kernel.write_text("CONFIG_SECURITY_SELINUX=y\nCONFIG_SND_SOC_MAX98357A=m\n")
        packaged = image / "usr/lib/sysusers.d/gnome-initial-setup.conf"
        packaged.parent.mkdir()
        # The line of Fedora's gnome-initial-setup package.
        packaged.write_text("u gnome-initial-setup - - /run/gnome-initial-setup/ /sbin/nologin\n")
        passwd, group = image / "etc/passwd", image / "etc/group"
        passwd.parent.mkdir()
        config = self.image_config(output, image)
        commands = self.root / "gnome-setup-commands"
        self.mock_image_commands(commands, "printf 'enabled\\n'\n")
        etc = shlex.quote(str(image / "etc"))
        # Like the real ones: userdel takes the user's own group along, and
        # systemd-sysusers prefers the file in /etc.
        (commands / "userdel").write_text(
            f'#!/bin/sh\nsed -i "/^$1:/d" {etc}/passwd {etc}/group\n')
        (commands / "systemd-sysusers").write_text(
            f'#!/bin/sh\nread -r kind name rest < {etc}/sysusers.d/"$1"\n'
            f'[ "$kind" = g ] && echo "$name:x:970:" >> {etc}/group\n'
            'exit "${MOCK_SYSUSERS_RC:-0}"\n')
        for name in ("userdel", "systemd-sysusers"):
            (commands / name).chmod(0o755)

        def run(**extra):
            passwd.write_text("root:x:0:0::/root:/bin/bash\n"
                              "gnome-initial-setup:x:971:970::/run/gnome-initial-setup/:/sbin/nologin\n")
            group.write_text("root:x:0:\ngnome-initial-setup:x:970:\n")
            return subprocess.run(["bash", str(config)], capture_output=True, text=True,
                                  env={**os.environ, "PATH": f"{commands}:{os.environ['PATH']}", **extra})

        result = run()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(passwd.read_text(), "root:x:0:0::/root:/bin/bash\n")
        self.assertIn("gnome-initial-setup:x:970:", group.read_text())
        self.assertEqual((image / "etc/sysusers.d/gnome-initial-setup.conf").read_text(),
                         "g gnome-initial-setup -\n")
        self.assertEqual((image / "etc/tmpfiles.d/gnome-initial-setup.conf").read_text(),
                         "d /var/lib/gnome-initial-setup 0755 root gnome-initial-setup -\n")

        self.assertNotEqual(run(MOCK_SYSUSERS_RC="1").returncode, 0)
        (commands / "userdel").write_text("#!/bin/sh\nexit 0\n")
        result = run()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("a group and no user", result.stderr)

    def test_image_rejects_a_stale_kernel_before_export(self):
        output = self.root / "kernel-gate"
        self.prepare(output)
        image = self.root / "kernel-image-root"
        config = self.image_config(output, image)
        kernel = image / "usr/lib/modules/fixture/config"
        kernel.parent.mkdir(parents=True)
        commands = self.root / "kernel-commands"
        self.mock_image_commands(commands, "printf 'enabled\\n'\n")
        env = {**os.environ, "PATH": str(commands) + ":" + os.environ["PATH"]}
        def accepted():
            return subprocess.run(["bash", str(config)], env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE).returncode == 0
        self.assertFalse(accepted())
        kernel.write_text("# CONFIG_SECURITY_SELINUX is not set\n# CONFIG_SND_SOC_MAX98357A is not set\n")
        self.assertFalse(accepted())
        kernel.write_text("CONFIG_SECURITY_SELINUX=y\n")
        self.assertFalse(accepted())
        kernel.write_text("CONFIG_SECURITY_SELINUX=y\nCONFIG_SND_SOC_MAX98357A=m\n")
        self.assertTrue(accepted())
        other = image / "usr/lib/modules/other/config"
        other.parent.mkdir()
        other.write_bytes(kernel.read_bytes())
        self.assertFalse(accepted())

    def variant(self, name, edit):
        """A committed copy of the upstream fixture with `edit` applied."""
        source = self.root / name
        subprocess.run(["git", "clone", "-q", str(self.source), str(source)], check=True)
        edit(source)
        subprocess.run(["git", "-C", str(source), "-c", "user.name=Fixture", "-c", "user.email=fixture@example.org",
                        "commit", "-qam", "variant"], check=True)
        return source, {**self.lock, "commit": configure.git(source, "rev-parse", "HEAD")}

    def test_image_applies_presets_before_checking_units(self):
        for profile, target in configure.DEFAULT_TARGETS.items():
            with self.subTest(profile=profile):
                out = self.root / f"presets-{profile}"
                self.prepare(out, profile=profile)
                script = (out / "config.sh").read_text()
                self.assertNotIn("asahi-", script)
                self.assertNotIn("@DEFAULT_TARGET@", script)
                self.assertIn(f'"$(systemctl get-default)" != {target} ]]', script)
                preset = script.index("\nsystemctl preset-all\n")
                for check in ("is-enabled plasma-setup.service", "is-enabled aurora-peripherals.service",
                              'is-enabled aurora-thermal-guard.service', 'is-enabled "$unit"'):
                    self.assertLess(preset, script.index(check), check)
        image = self.root / "presets-image-root"
        config = self.image_config(self.root / "presets-fedora-minimal", image)
        kernel = image / "usr/lib/modules/fixture/config"
        kernel.parent.mkdir(parents=True)
        kernel.write_text("CONFIG_SECURITY_SELINUX=y\nCONFIG_SND_SOC_MAX98357A=m\n")
        autovt = image / "etc/systemd/system/autovt@.service"
        autovt.parent.mkdir(parents=True)
        autovt.symlink_to("/usr/lib/systemd/system/getty@.service")
        commands = self.root / "presets-commands"
        self.mock_image_commands(commands, 'echo "$*" >> "$AURORA_TEST_LOG"; printf "enabled\\n"\n')

        def run(target):
            log = self.root / f"presets-{target}.log"
            log.write_text("")
            env = {**os.environ, "PATH": f"{commands}:{os.environ['PATH']}",
                   "AURORA_TEST_DEFAULT_TARGET": target, "AURORA_TEST_LOG": str(log)}
            return subprocess.run(["bash", str(config)], env=env, capture_output=True, text=True), log

        result, log = run("graphical.target")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("must boot to multi-user.target", result.stderr)
        result, log = run("multi-user.target")
        self.assertEqual(result.returncode, 0, result.stderr)
        autostart = image / "etc/xdg/autostart/imsettings-start.desktop"
        autostart.parent.mkdir(parents=True)
        autostart.touch()
        result, log = run("multi-user.target")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("imsettings", result.stderr)

    def test_desktop_images_leave_out_imsettings(self):
        out = self.root / "imsettings"
        receipt = self.prepare(out)
        tree = ET.parse(out / "components/desktop-environments.xml").getroot()
        ignored = {node.get("name") for group in tree.iter("packages")
                   if group.get("profiles") == "DesktopCommon" for node in group.iter("ignore")}
        self.assertTrue({"imsettings", "imsettings-libs", "imsettings-gsettings", "imsettings-plasma",
                         "im-chooser", "im-chooser-common"} <= ignored)
        self.assertEqual(receipt["excluded_packages"]["components/desktop-environments.xml"],
                         configure.EXCLUDED["components/desktop-environments.xml"][1])

    def test_minimal_images_use_getty_instead_of_kmscon(self):
        preset_rel = Path("root/usr/lib/systemd/system-preset/80-aurora-minimal-getty.preset")
        for profile in ("fedora-kde", "fedora-gnome"):
            out = self.root / f"getty-skip-{profile}"
            self.prepare(out, profile=profile)
            self.assertFalse((out / preset_rel).exists())
            self.assertNotIn("Minimal images must not ship kmscon", (out / "config.sh").read_text())

        out = self.root / "minimal-getty"
        receipt = self.prepare(out, profile="fedora-minimal",
                               lock={**self.lock, "fedora_release": "45"})
        tree = ET.parse(out / "platforms/minimal.xml").getroot()
        requested = {node.get("name") for node in tree.iter("package")}
        self.assertNotIn("initial-setup", requested)
        ignored = {node.get("name") for group in tree.iter("packages")
                   if group.get("profiles") == "Minimal" for node in group.iter("ignore")}
        self.assertTrue({"initial-setup", "kmscon", "kmscon-freetype", "kmscon-pango", "kmscon-gl"} <= ignored)
        self.assertEqual(receipt["excluded_packages"]["platforms/minimal.xml"],
                         configure.EXCLUDED["platforms/minimal.xml"][1])
        preset = (out / preset_rel).read_text()
        self.assertIn("disable kmsconvt@.service\n", preset)
        self.assertIn("enable getty@.service\n", preset)
        script = (out / "config.sh").read_text()
        self.assertNotIn("systemctl enable initial-setup.service", script)
        self.assertNotIn("touch /etc/reconfigSys", script)
        self.assertLess(script.index("\nsystemctl preset-all\n"),
                        script.index("Minimal images must not ship kmscon"))

        image = self.root / "minimal-getty-image"
        config = self.image_config(out, image)
        kernel = image / "usr/lib/modules/fixture/config"
        kernel.parent.mkdir(parents=True)
        kernel.write_text("CONFIG_SECURITY_SELINUX=y\nCONFIG_SND_SOC_MAX98357A=m\n")
        commands = self.root / "minimal-getty-commands"
        self.mock_image_commands(
            commands,
            'case "$*" in "is-enabled getty@tty1.service") echo "$FAKE_GETTY_STATE"; '
            '[ "$FAKE_GETTY_STATE" = enabled ] ;; *) echo enabled ;; esac\n',
        )

        def run(getty_state="enabled"):
            env = {**os.environ, "PATH": f"{commands}:{os.environ['PATH']}",
                   "AURORA_TEST_DEFAULT_TARGET": "multi-user.target",
                   "FAKE_GETTY_STATE": getty_state}
            return subprocess.run(["bash", str(config)], env=env, capture_output=True, text=True)

        # Missing autovt@.service symlink fails.
        result = run()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("autovt@.service", result.stderr)

        # autovt@.service pointing at kmsconvt@.service fails.
        autovt = image / "etc/systemd/system/autovt@.service"
        autovt.parent.mkdir(parents=True)
        autovt.symlink_to("/usr/lib/systemd/system/kmsconvt@.service")
        result = run()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("autovt@.service", result.stderr)

        # Correct autovt@.service passes when getty@tty1 is enabled and kmscon is absent.
        autovt.unlink()
        autovt.symlink_to("/usr/lib/systemd/system/getty@.service")
        result = run("enabled")
        self.assertEqual(result.returncode, 0, result.stderr)

        # Disabled getty@tty1 fails.
        result = run("disabled")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("getty@tty1.service", result.stderr)

        # Shipped kmsconvt@.service fails even when first-boot ordering is present.
        kmscon_unit = image / "usr/lib/systemd/system/kmsconvt@.service"
        kmscon_unit.parent.mkdir(parents=True)
        kmscon_unit.touch()
        kmscon_dropin = image / "usr/lib/systemd/system/kmsconvt@.service.d/aurora-firstboot.conf"
        kmscon_dropin.parent.mkdir(parents=True)
        kmscon_dropin.touch()
        result = run("enabled")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("must not ship kmscon", result.stderr)
        kmscon_unit.unlink()

        # Shipped initial-setup.service or /etc/reconfigSys fails.
        reconfig = image / "etc/reconfigSys"
        reconfig.parent.mkdir(parents=True, exist_ok=True)
        reconfig.touch()
        result = run("enabled")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("initial-setup", result.stderr)
        reconfig.unlink()

    def test_rejects_changed_upstream_units_and_desktop_profiles(self):
        def drop_units(source):
            path = source / "config.sh"
            path.write_text(path.read_text().replace(UPSTREAM_UNITS, ""))

        def drop_initial_setup(source):
            path = source / "config.sh"
            path.write_text(path.read_text().replace(UPSTREAM_INITIAL_SETUP, ""))

        def rename_profile(source):
            path = source / "components/desktop-environments.xml"
            path.write_text(path.read_text().replace('name="DesktopCommon"', 'name="Desktop"'))

        def rename_gnome_profile(source):
            path = source / "components/desktop-environments.xml"
            path.write_text(path.read_text().replace('name="GNOME-Desktop"', 'name="GNOME"'))

        for name, edit, message in (("no-units", drop_units, "first-boot units"),
                                    ("no-desktop", rename_profile, "DesktopCommon"),
                                    ("no-gnome", rename_gnome_profile, "GNOME-Desktop")):
            with self.subTest(name=name):
                source, lock = self.variant(f"upstream-{name}", edit)
                with self.assertRaisesRegex(ValueError, message):
                    self.prepare(self.root / f"rejected-{name}", source=source, lock=lock)

    def test_output_cannot_recurse_into_the_upstream_checkout(self):
        with self.assertRaisesRegex(ValueError, "outside"):
            self.prepare(self.source / "generated")
        self.assertFalse((self.source / "generated").exists())



class LockTests(unittest.TestCase):
    def test_each_release_pins_its_own_forge_description(self):
        for release, branch in (("44", "f44"), ("45", "f45")):
            lock = configure.lock(release)
            self.assertEqual(lock["fedora_release"], release)
            self.assertEqual(lock["branch"], branch)
            self.assertEqual(lock["repository"], "https://forge.fedoraproject.org/asahi/kiwi-descriptions.git")
            self.assertRegex(lock["commit"], r"^[0-9a-f]{40}$")
        self.assertNotEqual(configure.lock("44")["commit"], configure.lock("45")["commit"])

    def test_a_lock_for_another_release_is_refused(self):
        with mock.patch.dict(configure.LOCKS, {"45": "upstream.json"}):
            with self.assertRaises(ValueError):
                configure.lock("45")

    def test_image_builder_selects_the_lock_by_its_fedora_release(self):
        script = (Path(__file__).resolve().parents[1] / "scripts/build-image").read_text()
        for release, name in (("44", "upstream.json"), ("45", "upstream-f45.json")):
            self.assertIn(f"{release}) lock=$root/images/{name} ;;", script)
            self.assertIn(name, configure.LOCKS[release])
        self.assertIn('--fedora-release "$release"', script)
        self.assertNotIn("pagure.io", script)


if __name__ == "__main__":
    unittest.main()
