#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Fail an Aurora image build that lacks the basics every image must have.

Checked against the finished root (and, with --esp, the EFI and boot
filesystems the installer writes):

  locale     a UTF-8 default (/etc/locale.conf) that is actually generated
  terminal   desktops ship their terminal and its launcher
  wallpaper  GNOME's backgrounds and default picture; Plasma's wallpapers
  boot       GRUB finds /boot by filesystem UUID on the startup disk only:
             no partition number in the core, no lookup without a hint;
             every module, font, file and filesystem UUID its
             configurations name is in the image
  network    NetworkManager is enabled; desktops ship its settings UI
  usb4       bolt authorizes USB4 and Thunderbolt devices: boltctl, an
             unmasked bolt.service and the udev rule that starts it; KDE
             ships its Thunderbolt settings (GNOME Settings has them)
  lid        logind still suspends on lid close; sleep is not masked
  touchid    sudo, polkit and the lock screen offer a fingerprint, the login
             screen, the console login, su and ssh ask for the password;
             a short press of the power button suspends
  GL         factory images leave Mesa driver selection automatic
  units      no unit file or drop-in is executable (systemd warns every boot)
  keys       no private key is in the image; each Mac makes its own
  flatpak-gl (--flatpak-gl) Flatpak apps get the host Mesa: GL.aurora is
             installed for every runtime branch, built from the host Mesa
             commit, and selected ahead of Flathub's GL.default

--system names a NixOS system closure; its software and /etc are read
from there instead of /usr and /etc.
"""
import argparse
import os
from pathlib import Path, PurePosixPath
import re
import stat
import struct
import subprocess
import sys

PREAMBLE = 'Aurora: look for this installation only on the disk GRUB started from.'
IMAGE_SUFFIXES = ('.jpg', '.jpeg', '.png', '.jxl', '.svg', '.webp', '.avif')
TERMINALS = {
    'gnome': [('kgx', 'org.gnome.Console.desktop'), ('gnome-terminal', 'org.gnome.Terminal.desktop'),
              ('ptyxis', 'org.gnome.Ptyxis.desktop')],
    'kde': [('konsole', 'org.kde.konsole.desktop')],
}


class Root:
    """Paths inside an image root; absolute symbolic links stay inside it."""

    def __init__(self, root, system=None):
        self.root = Path(root)
        self.system = system
        self.usr = f'{system}/sw' if system else '/usr'
        self.etc = f'{system}/etc' if system else '/etc'

    def path(self, name, depth=0):
        if depth > 40:
            raise RuntimeError(f'too many symbolic links: {name}')
        current = self.root
        parts = PurePosixPath(name).parts[1:]
        for index, part in enumerate(parts):
            candidate = current / part
            if candidate.is_symlink():
                target = os.readlink(candidate)
                rest = '/'.join(parts[index + 1:])
                if target.startswith('/'):
                    joined = target + ('/' + rest if rest else '')
                else:
                    inside = '/' + str(current.relative_to(self.root)) if current != self.root else ''
                    joined = os.path.normpath(f'{inside}/{target}') + ('/' + rest if rest else '')
                return self.path(joined, depth + 1)
            current = candidate
        return current

    def text(self, name):
        path = self.path(name)
        return path.read_text(errors='replace') if path.is_file() else None


def normalize_locale(name):
    language, _, codeset = name.partition('.')
    codeset, _, modifier = codeset.partition('@')
    codeset = re.sub(r'[^0-9a-z]', '', codeset.lower())
    return f'{language}.{codeset}' + (f'@{modifier}' if modifier else '')


def assignments(text):
    values = {}
    for line in (text or '').splitlines():
        line = line.strip()
        if line.startswith('export '):
            line = line[7:]
        if '=' in line and not line.startswith('#'):
            key, _, value = line.partition('=')
            values[key.strip()] = value.strip().strip('"\'')
    return values


def check_gl_selection(root):
    """Factory images leave GL selection to Mesa; fallback is per application."""
    files = [f'{root.etc}/environment', f'{root.etc}/set-environment',
             f'{root.etc}/pam/environment']
    for directory in (f'{root.etc}/environment.d', f'{root.usr}/lib/environment.d'):
        path = root.path(directory)
        if path.is_dir():
            files.extend(f'{directory}/{p.name}' for p in sorted(path.glob('*.conf')))
    for file in files:
        for line in (root.text(file) or '').splitlines():
            values = assignments(line)
            for key in ('MESA_LOADER_DRIVER_OVERRIDE', 'GALLIUM_DRIVER'):
                if values.get(key):
                    return f'global {key} in {file}; leave factory GL selection automatic'
    return None


FLATPAK_GL = 'org.freedesktop.Platform.GL.aurora'
FLATPAK_GL_BRANCHES = ('25.08', '26.08')


def check_flatpak_gl(root):
    """GL.aurora is installed, matches the host Mesa, and is selected."""
    libraries = sorted(root.path(f'{root.usr}/lib64').glob('libgallium-*.so'))
    if not libraries:
        return 'the host Mesa (libgallium) is missing'
    host = libraries[0].read_bytes()
    for branch in FLATPAK_GL_BRANCHES:
        ref = f'{FLATPAK_GL}/aarch64/{branch}'
        stamp = root.text(f'/var/lib/flatpak/runtime/{ref}/active/files/.aurora-mesa-commit')
        if stamp is None:
            return f'{ref} is not installed in the system Flatpak installation'
        commit = stamp.strip()
        if not re.fullmatch(r'[0-9a-f]{40}', commit):
            return f'{ref} has no Mesa commit stamp'
        # Mesa names its build "(git-<10 hex>)" in every driver.
        if f'(git-{commit[:10]})'.encode() not in host:
            return f'{ref} is Mesa {commit[:12]}, not the host Mesa ({libraries[0].name})'
    drivers = assignments(root.text('/usr/lib/environment.d/60-aurora-flatpak-gl.conf')).get('FLATPAK_GL_DRIVERS', '')
    if 'aurora:' not in drivers:
        return 'FLATPAK_GL_DRIVERS does not select GL.aurora (/usr/lib/environment.d/60-aurora-flatpak-gl.conf)'
    env = assignments(root.text('/var/lib/flatpak/overrides/global'))
    if 'VK_DRIVER_FILES' not in env:
        return 'the system Flatpak override does not point Vulkan at the merged GL drivers'
    gl = '/usr/lib/aarch64-linux-gnu/GL/aurora/lib'
    if (env.get('LD_LIBRARY_PATH', '').split(':')[0] != gl + '/mesa'
            or env.get('LIBGL_DRIVERS_PATH', '').split(':')[0] != gl + '/dri'):
        return 'the system Flatpak override does not prefer Aurora Mesa over bundled drivers'
    return None


def check_locale(root):
    lang = assignments(root.text(f'{root.etc}/locale.conf')).get('LANG', '')
    if not re.search(r'\.(utf-?8)(@|$)', lang, re.IGNORECASE):
        return f'no UTF-8 default locale: /etc/locale.conf has LANG={lang or "(unset)"}'
    name = normalize_locale(lang)
    if name == 'C.utf8':
        return None
    archives = [f'{root.usr}/lib/locale/locale-archive']
    if root.system:
        # NixOS points LOCALE_ARCHIVE at i18n.glibcLocales.
        for file in ('set-environment', 'profile', 'pam/environment'):
            for archive in re.findall(r'LOCALE_ARCHIVE\b[^\n]*?(/nix/store/[^"\'\s]+/locale-archive)',
                                      root.text(f'{root.etc}/{file}') or ''):
                archives.insert(0, archive)
    elif root.path(f'/usr/lib/locale/{name}/LC_CTYPE').is_file():
        return None
    for archive in archives:
        path = root.path(archive)
        if path.is_file() and (name.encode() + b'\0') in path.read_bytes():
            return None
    return f'the default locale {lang} is not generated'


def check_terminal(root, profile):
    for binary, launcher in TERMINALS[profile]:
        if (root.path(f'{root.usr}/bin/{binary}').exists()
                and root.path(f'{root.usr}/share/applications/{launcher}').is_file()):
            return None
    names = ', '.join(binary for binary, _ in TERMINALS[profile])
    return f'no terminal with a launcher ({names})'


def images(directory):
    if not directory.is_dir():
        return []
    return [path for path in directory.rglob('*') if path.suffix.lower() in IMAGE_SUFFIXES]


def gnome_default_picture(root):
    """The effective org.gnome.desktop.background picture-uri, if it can be read."""
    schemas = root.path(f'{root.usr}/share/glib-2.0/schemas')
    if not schemas.is_dir():
        return None
    value = None
    schema = schemas / 'org.gnome.desktop.background.gschema.xml'
    if schema.is_file():
        found = re.search(r'<key name="picture-uri"[^>]*>.*?<default>\s*\'([^\']*)\'', schema.read_text(), re.S)
        value = found and found[1]
    # Vendor overrides apply in file-name order; later files win.
    for override in sorted(schemas.glob('*.gschema.override')):
        section = None
        for line in override.read_text(errors='replace').splitlines():
            line = line.strip()
            if line.startswith('['):
                section = line.strip('[]').strip()
            elif section == 'org.gnome.desktop.background' and line.startswith('picture-uri'):
                found = re.search(r"=\s*'([^']*)'", line)
                if found:
                    value = found[1]
    return value


def check_wallpaper(root, profile):
    if profile == 'gnome':
        if not images(root.path(f'{root.usr}/share/backgrounds/gnome')):
            return "GNOME's backgrounds (gnome-backgrounds) are missing"
        if not root.system:
            uri = gnome_default_picture(root)
            if not uri:
                return 'the GNOME background schema has no default picture'
            if uri.startswith('file://') and not root.path(uri[7:]).is_file():
                return f'the default GNOME background {uri} does not exist'
    else:
        wallpapers = root.path(f'{root.usr}/share/wallpapers')
        packages = [entry for entry in wallpapers.iterdir() if images(entry / 'contents/images')] \
            if wallpapers.is_dir() else []
        # plasma-workspace ships only its default (Next) and a couple more;
        # plasma-workspace-wallpapers adds two dozen.
        if len(packages) < 8:
            return "Plasma's wallpapers (plasma-workspace-wallpapers) are missing"
    return None


def check_network(root, profile):
    unit = root.path(f'{root.etc}/systemd/system/multi-user.target.wants') / 'NetworkManager.service'
    if not (unit.is_symlink() or unit.exists()):
        return 'NetworkManager.service is not enabled'
    if profile == 'gnome' and not root.path(f'{root.usr}/bin/gnome-control-center').exists():
        return 'GNOME Settings (network and Wi-Fi) is missing'
    # plasma-nm: its System Settings module, and the panel applet (a plugin
    # since Plasma 6.8, a package directory before).
    if profile == 'kde' and not (
            root.path(f'{root.usr}/share/applications/kcm_networkmanagement.desktop').is_file()
            or root.path(f'{root.usr}/share/plasma/plasmoids/org.kde.plasma.networkmanagement').is_dir()):
        return "Plasma's network settings (plasma-nm) are missing"
    return None


def bolt_udev_rule(text):
    """Whether a udev rules file starts bolt.service for Thunderbolt devices."""
    for line in text.replace('\\\n', ' ').splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        if (re.search(r'(?:^|[\s,])SUBSYSTEM\s*==\s*"thunderbolt"', line)
                and re.search(r'(?:^|[\s,])ENV\{SYSTEMD_WANTS\}\s*\+?=\s*"(?:[^"]*\s)?bolt\.service(?:\s[^"]*)?"', line)):
            return True
    return False


def check_usb4(root, profile):
    # A USB4 or Thunderbolt domain at security level "user" builds a PCIe
    # tunnel only once userspace authorizes the device; bolt does that. Its
    # udev rule starts boltd at the first Thunderbolt device. udev reads a
    # rule in /etc over the one of the same name in /usr/lib.
    if not root.path(f'{root.usr}/bin/boltctl').is_file():
        return 'bolt is missing: nothing authorizes USB4 and Thunderbolt devices'
    units = (f'{root.usr}/lib/systemd/system', f'{root.etc}/systemd/system')
    unit = root.path(units[1]) / 'bolt.service'
    if unit.is_symlink() and os.readlink(unit) == '/dev/null':
        return 'bolt.service is masked'
    if not any(root.path(f'{directory}/bolt.service').is_file() for directory in units):
        return 'bolt.service is missing'
    rules = {}
    for directory in (f'{root.usr}/lib/udev/rules.d', f'{root.etc}/udev/rules.d'):
        if root.path(directory).is_dir():
            for entry in root.path(directory).iterdir():
                if entry.name.endswith('.rules'):
                    rules[entry.name] = root.path(f'{directory}/{entry.name}')
    if not any(path.is_file() and bolt_udev_rule(path.read_text(errors='replace'))
               for path in rules.values()):
        return 'no udev rule starts bolt.service for Thunderbolt devices'
    # plasma-thunderbolt: the new-device notification and the System Settings page.
    if profile == 'kde' and not root.path(f'{root.usr}/share/knotifications6/kded_bolt.notifyrc').is_file():
        return "Plasma's Thunderbolt settings (plasma-thunderbolt) are missing"
    return None


def check_lid(root):
    files = [root.path(f'{root.etc}/systemd/logind.conf')]
    for directory in (f'{root.etc}/systemd/logind.conf.d', '/usr/lib/systemd/logind.conf.d',
                      f'{root.usr}/lib/systemd/logind.conf.d'):
        path = root.path(directory)
        if path.is_dir():
            files += sorted(path.glob('*.conf'))
    for path in files:
        if not path.is_file():
            continue
        for line in path.read_text(errors='replace').splitlines():
            found = re.match(r'\s*HandleLidSwitch\s*=\s*(\S+)', line)
            if found and found[1] != 'suspend':
                return f'{path.name} sets HandleLidSwitch={found[1]}'
    units = root.path(f'{root.etc}/systemd/system')
    for unit in ('sleep.target', 'suspend.target', 'systemd-suspend.service', 'systemd-logind.service'):
        path = units / unit
        if path.is_symlink() and os.readlink(path) == '/dev/null':
            return f'{unit} is masked'
    return None


UNIT_SUFFIXES = ('.service', '.socket', '.target', '.path', '.timer', '.mount', '.automount',
                 '.swap', '.slice', '.scope', '.device')


def check_unit_modes(root):
    for directory in (f'{root.usr}/lib/systemd/system', f'{root.usr}/lib/systemd/user',
                      f'{root.etc}/systemd/system', f'{root.etc}/systemd/user'):
        base = root.path(directory)
        if not base.is_dir():
            continue
        for path in sorted(base.rglob('*')):
            drop_in = path.suffix == '.conf' and path.parent.name.endswith('.d')
            if path.is_symlink() or not path.is_file() or not (drop_in or path.suffix in UNIT_SUFFIXES):
                continue
            if path.stat().st_mode & 0o111:
                return f'{directory}/{path.relative_to(base)} is marked executable'
    return None


# Keys are made on each Mac, never in the image. Private keys in PEM form are
# found by content; these known ones have no such mark.
KEY_FILES = ('etc/brlapi.key', 'etc/ssh/ssh_host_*_key', 'etc/pacman.d/gnupg/private-keys-v1.d/*',
             'var/lib/NetworkManager/secret_key', 'var/lib/systemd/credential.secret',
             'var/lib/systemd/random-seed')
PRIVATE_KEY = re.compile(rb'-----BEGIN ([A-Z0-9]+ )*PRIVATE KEY')
# ImageMagick's file type table names the PEM header.
KEYS_ALLOWED = ('etc/ImageMagick-*/mime.xml',)
# Flatpak's content is the same downloaded files on every system.
KEYS_SKIPPED = ('var/lib/flatpak',)


def check_keys(root):
    """No private key made during the build is in the image."""
    base = root.root
    found = {str(path.relative_to(base)) for pattern in KEY_FILES for path in base.glob(pattern)}
    for top in ('etc', 'var', 'root', 'home'):
        for directory, directories, files in os.walk(base / top):
            here = Path(directory).relative_to(base)
            directories[:] = [name for name in directories if str(here / name) not in KEYS_SKIPPED]
            for name in files:
                path = Path(directory, name)
                if not stat.S_ISREG(path.lstat().st_mode):
                    continue
                with path.open('rb') as stream:
                    if PRIVATE_KEY.search(stream.read(1 << 20)):
                        found.add(str(here / name))
    found = sorted(name for name in found
                   if not any(PurePosixPath(name).match(pattern) for pattern in KEYS_ALLOWED))
    if found:
        return 'private keys made during the build: ' + ', '.join('/' + name for name in found)
    return None


# Touch ID: where PAM offers a fingerprint, and what the power button does.
FINGERPRINT_SERVICES = ('sudo', 'polkit-1')
PASSWORD_SERVICES = ('login', 'su', 'su-l', 'sshd')
LOCK_SCREENS = {'gnome': ('gdm-fingerprint',), 'kde': ('kde-fingerprint',)}
# The login screen and the lock screen's password prompt.
PASSWORD_PROMPTS = {'gnome': ('gdm-password',), 'kde': ('plasmalogin', 'kde')}
PAM_ACTIONS = {
    'required': {'success': 'ok', 'default': 'bad'},
    'requisite': {'success': 'ok', 'default': 'die'},
    'sufficient': {'success': 'done', 'default': 'ignore'},
    'optional': {'success': 'ok', 'default': 'ignore'},
}


def authselect_expression(text, features):
    value, op, negate = None, None, False
    for token in re.findall(r'not|and|or|"[^"]*"', text):
        if token == 'not':
            negate = not negate
        elif token in ('and', 'or'):
            op = token
        else:
            this = (token.strip('"') in features) != negate
            negate = False
            value = this if value is None else (value and this if op == 'and' else value or this)
    return bool(value)


def authselect_template(text, features):
    """A profile file as authselect writes it for these features."""
    lines = []
    for line in text.splitlines():
        found = re.search(r'\{(continue|stop) if ([^}]*)\}', line)
        if found:
            if (found[1] == 'continue') != authselect_expression(found[2], features):
                break
            continue
        found = re.search(r'\{(include|exclude) if ([^}]*)\}', line)
        if found:
            if authselect_expression(found[2], features) != (found[1] == 'include'):
                continue
            line = line[:found.start()] + line[found.end():]
        line = re.sub(r'\{imply [^}]*\}', '', line)
        line = re.sub(r'\{if ((?:not )?"[^"]*"(?: (?:and|or) (?:not )?"[^"]*")*):([^}]*)\}',
                      lambda m: (m[2].split('|') + [''])[0 if authselect_expression(m[1], features) else 1], line)
        lines.append(line)
    return '\n'.join(lines) + '\n'


def authselect_files(root, extra):
    """/etc/authselect files for the selected profile with extra features."""
    conf = root.text(f'{root.etc}/authselect/authselect.conf')
    if not conf:
        return {}
    words = [word for word in conf.split() if not word.startswith('#')]
    profile, features = words[0], set(words[1:]) | set(extra)
    for base in (f'{root.etc}/authselect/{profile}', f'/usr/share/authselect/vendor/{profile}',
                 f'/usr/share/authselect/default/{profile}'):
        if root.path(base).is_dir() and root.path(f'{base}/system-auth').is_file():
            break
    else:
        return {}
    files = {}
    for name in ('system-auth', 'password-auth', 'fingerprint-auth', 'smartcard-auth', 'postlogin'):
        text = root.text(f'{base}/{name}')
        if text is not None:
            files[name] = authselect_template(text, features)
    return files


def pam_auth_rows(text):
    rows = []
    for line in text.replace('\\\n', ' ').splitlines():
        line = line.split('#', 1)[0].strip()
        if line.startswith('@include'):
            rows.append(('include', line.split()[1], []))
            continue
        found = re.match(r'-?auth\s+(\[[^\]]*\]|\S+)\s+(\S+)\s*(.*)', line)
        if found:
            rows.append((found[1], found[2], found[3].split()))
    return rows


def pam_service(root, name, generated):
    """The text of a PAM service as Linux-PAM finds it."""
    if name.startswith('/'):
        return root.text(name)
    for directory in (f'{root.etc}/pam.d', '/usr/lib/pam.d'):
        path = root.path(f'{directory}/{name}')
        if path.is_file():
            target = os.path.basename(str(path))
            if '/authselect/' in str(path) and target in generated:
                return generated[target]
            return path.read_text(errors='replace')
    return None


def pam_entries(root, name, generated, depth=0):
    text = pam_service(root, name, generated)
    if text is None or depth > 20:
        return None
    entries = []
    for control, module, args in pam_auth_rows(text):
        if control == 'include':
            entries += pam_entries(root, module, generated, depth + 1) or []
        elif control == 'substack':
            entries.append(('substack', pam_entries(root, module, generated, depth + 1) or [], []))
        else:
            entries.append((control, module, args))
    return entries


def succeed_if_service(args, service):
    """pam_succeed_if's answer for a test of the service name, else None."""
    words = [arg for arg in args if arg not in ('quiet', 'quiet_fail', 'quiet_success', 'use_uid', 'debug', 'audit')]
    if len(words) != 3 or words[0] != 'service':
        return None
    op, value = words[1], words[2]
    return {'in': service in value.split(':'), 'notin': service not in value.split(':'),
            '=': service == value, '!=': service != value}.get(op)


def pam_paths(entries, service):
    """Every sequence of modules an authentication can run."""
    paths = []

    def run(index, seen):
        if index >= len(entries):
            paths.append(seen)
            return
        control, module, args = entries[index]
        if control == 'substack':
            for sub in pam_paths(module, service):
                run(index + 1, seen + sub)
            return
        name = os.path.basename(module)
        outcomes = [True, False]
        if name == 'pam_succeed_if.so' and succeed_if_service(args, service) is not None:
            outcomes = [succeed_if_service(args, service)]
        elif name == 'pam_permit.so':
            outcomes = [True]
        elif name in ('pam_deny.so', 'pam_debug.so'):
            outcomes = [False]
        actions = PAM_ACTIONS.get(control) or dict(item.split('=', 1) for item in control.strip('[]').split() if '=' in item)
        for ok in outcomes:
            action = actions.get('success' if ok else 'default', actions.get('default', 'ignore'))
            if action in ('done', 'die'):
                paths.append(seen + (name,))
            elif action.isdigit():
                run(index + 1 + int(action), seen + (name,))
            else:
                run(index + 1, seen + (name,))
    run(0, ())
    return paths


def pam_flat(entries):
    for control, module, args in entries:
        if control == 'substack':
            yield from pam_flat(module)
        else:
            yield control, module, args


def pam_fingerprint(root, service, generated):
    """None when the service is absent, else (fingerprint offered, password after it).

    The password only stays usable when a failed or absent fingerprint moves on:
    pam_fprintd must be sufficient (or a [...] control that ignores failure).
    """
    entries = pam_entries(root, service, generated)
    if entries is None:
        return None
    paths = pam_paths(entries, service)
    offered = [path for path in paths if 'pam_fprintd.so' in path]
    controls = [control for control, module, _ in pam_flat(entries) if os.path.basename(module) == 'pam_fprintd.so']
    tolerant = all(control == 'sufficient' or (control.startswith('[') and
                   dict(item.split('=', 1) for item in control.strip('[]').split() if '=' in item).get('default') == 'ignore')
                   for control in controls)
    fallback = tolerant and any('pam_unix.so' in path[path.index('pam_fprintd.so'):] for path in offered)
    return bool(offered), fallback


def config_value(texts, section, key):
    value = None
    for text in texts:
        current = None
        for line in text.splitlines():
            line = line.strip()
            if line.startswith('['):
                current = line
            elif current == section and re.match(rf'{key}\s*=', line):
                value = line.split('=', 1)[1].strip()
    return value


def logind_texts(root):
    files = [root.path(f'{root.etc}/systemd/logind.conf'), root.path('/usr/lib/systemd/logind.conf'),
             root.path(f'{root.usr}/lib/systemd/logind.conf')]
    dropins = {}
    for directory in ('/usr/lib/systemd/logind.conf.d', f'{root.usr}/lib/systemd/logind.conf.d',
                      f'{root.etc}/systemd/logind.conf.d'):
        path = root.path(directory)
        if path.is_dir():
            for item in path.glob('*.conf'):
                dropins[item.name] = item
    texts = [path.read_text(errors='replace') for path in dict.fromkeys(files) if path.is_file()]
    return texts + [dropins[name].read_text(errors='replace') for name in sorted(dropins) if dropins[name].is_file()]


def check_touchid(root, profile):
    # Fedora turns authselect's with-fingerprint on once on a Mac with a sensor.
    generated = authselect_files(root, ['with-fingerprint'])
    problems = []
    expect = [(name, True) for name in FINGERPRINT_SERVICES + LOCK_SCREENS.get(profile, ())]
    expect += [(name, False) for name in PASSWORD_SERVICES + PASSWORD_PROMPTS.get(profile, ())]
    for name, wanted in expect:
        result = pam_fingerprint(root, name, generated)
        if result is None:
            if wanted or name == 'login':
                problems.append(f'PAM service {name} is missing')
            continue
        offered, fallback = result
        if offered != wanted:
            problems.append(f'{name} {"does not offer" if wanted else "offers"} a fingerprint')
        elif wanted and name in FINGERPRINT_SERVICES and not fallback:
            problems.append(f'{name} has no password after the fingerprint')
    logind = logind_texts(root)
    for key, wanted in (('HandlePowerKey', 'suspend'), ('HandlePowerKeyLongPress', 'poweroff')):
        value = config_value(logind, '[Login]', key)
        if value != wanted:
            problems.append(f'logind {key}={value or "(default)"}, not {wanted}')
    if profile == 'kde':
        texts = [root.text(f'{root.etc}/xdg/powerdevilrc') or '']
        for group in ('AC', 'Battery', 'LowBattery'):
            value = config_value(texts, f'[{group}][SuspendAndShutdown]', 'PowerButtonAction')
            if value != '1':
                problems.append(f'Plasma {group} power button action is {value or "the logout screen"}, not suspend')
    return '; '.join(problems) or None


def boot_reader(args):
    if args.boot_dir:
        base = Path(args.boot_dir)
        return lambda name: (base / name).read_bytes() if (base / name).is_file() else None

    def read(name):
        # debugfs exits 0 either way; a missing file is reported on stderr.
        result = subprocess.run(['debugfs', '-R', f'cat /{name}', args.boot_image],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if result.returncode != 0 or b'not found' in result.stderr.lower():
            return None
        return result.stdout
    return read


# GRUB references: every module, font and file a GRUB configuration names
# must be where GRUB looks for it on an Apple silicon Mac (arm64-efi), and
# every filesystem UUID it searches for must be in the image. A missing one
# prints "error: ... not found." or "no such device" on the screen at boot.
#
# The configuration is read as the image's first boot runs it: GRUB's own
# variables, the image's grubenv once load_env reads it, and unset variables
# empty. A value only GRUB knows when it runs (regexp or probe results, a
# search by label or file, $cmdpath) is unknown, and a reference that needs
# one fails closed: "cannot resolve" unless an enclosing [ -f/-e/-s/-d PATH ]
# tests that path first. Branches that cannot run on arm64-efi are skipped;
# a command used as a condition is still checked, since GRUB only hides its
# error. menuentry, submenu and function bodies run after the configuration
# in a copy of its variables; source and configfile targets are read too.
GRUB_TARGET = 'arm64-efi'
# Normal mode sets these to "y" (grub-core/normal/main.c, GRUB 2.02 and later).
GRUB_FEATURES = ('feature_chainloader_bpb', 'feature_ntldr', 'feature_platform_search_hint',
                 'feature_default_font_path', 'feature_all_video_module', 'feature_menuentry_id',
                 'feature_menuentry_options', 'feature_200_final', 'feature_nativedisk_cmd',
                 'feature_timeout_style')
# Set by GRUB while it runs; never known to this check.
GRUB_RUNTIME = ('cmdpath', 'fw_path', 'chosen')
GRUB_PROBES = {'-f', '-e', '-s', '-d'}
GRUB_BLOCKS = ('menuentry', 'submenu', 'function')
GRUB_DEPTH = 8
GRUB_UNKNOWN = None


def grub_core_modules(data):
    """The modules grub-mkimage built into a GRUB EFI core image (empty if none)."""
    start = 0
    while (index := data.find(b'mimg', start)) >= 0 and index + 24 <= len(data):
        start = index + 1
        _, _, offset, size = struct.unpack_from('<IIQQ', data, index)
        if not (16 <= offset <= 32 and 24 <= size <= len(data) - index):
            continue
        position, end, names = index + offset, index + size, set()
        while position + 8 <= end:
            kind, length = struct.unpack_from('<II', data, position)
            if length < 8 or position + length > end:
                names = set()
                break
            if kind == 0:  # an ELF module object
                names.add(elf_section(data[position + 8:position + length], b'.modname')
                          .split(b'\0', 1)[0].decode())
            position += length
        if names:
            return names
    return set()


def elf_section(elf, wanted):
    if elf[:4] != b'\x7fELF':
        return b''
    table, = struct.unpack_from('<Q', elf, 0x28)
    size, count, strings = struct.unpack_from('<HHH', elf, 0x3a)

    def header(number):
        return struct.unpack_from('<IIQQQQ', elf, table + number * size)
    names = header(strings)[4]
    for number in range(count):
        name, _, _, _, offset, length = header(number)
        if elf[names + name:].split(b'\0', 1)[0] == wanted:
            return elf[offset:offset + length]
    return b''


def grub_statements(text):
    """GRUB script as (line, words): quotes removed, variables left in, and
    each { and } a statement of its own."""
    words, word, quote, quoted, line, start, index = [], '', None, False, 1, 1, 0

    def flush():
        statement = []
        for item in words:
            if item in ('{', '}'):
                if statement:
                    yield start, statement
                yield start, [item]
                statement = []
            else:
                statement.append(item)
        if statement:
            yield start, statement
    while index < len(text):
        char = text[index]
        if char == '\n':
            line += 1
        if quote:
            if char == quote:
                quote = None
            elif char == '\\' and quote == '"' and text[index + 1:index + 2] in ('"', '\\', '$'):
                index += 1
                word += text[index]
            else:
                word += char
        elif char in '\'"':
            quote, quoted = char, True
        elif char == '\\' and index + 1 < len(text):
            index += 1
            if text[index] == '\n':
                line += 1
            else:
                word += text[index]
        elif char == '#' and not word and not quoted:
            while index + 1 < len(text) and text[index + 1] != '\n':
                index += 1
        elif char in ' \t\n;':
            if word or quoted:
                words.append(word)
            word, quoted = '', False
            if char in '\n;' and words:
                yield from flush()
                words = []
        else:
            if not words and not word:
                start = line
            word += char
        index += 1
    if word or quoted:
        words.append(word)
    yield from flush()


def grub_expand(word, variables):
    """(text, unknown variable names) for $name and ${name} in a word."""
    unknown = []

    def value(match):
        name = match[1] or match[2]
        if name in variables:
            if variables[name] is GRUB_UNKNOWN:
                unknown.append(name)
                return ''
            return variables[name]
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', name) or name in GRUB_RUNTIME:
            unknown.append(name)
        return ''
    text = re.sub(r'\$\{([^}]*)\}|\$([A-Za-z_][A-Za-z0-9_]*|[0-9?#*@])', value, word)
    return text, unknown


def grub_value(word, variables):
    text, unknown = grub_expand(word, variables)
    return GRUB_UNKNOWN if unknown else text


def grub_test(words):
    if words[:1] == ['[']:
        return words[1:-1] if words[-1:] == [']'] else None
    return words[1:] if words[:1] == ['test'] else None


def grub_condition(words, variables):
    """True, False or None (not known before boot) for an if or while condition."""
    test = grub_test(words)
    if test is None:
        return None

    def split(tokens, operator):
        parts, part = [], []
        for token in tokens:
            if token == operator:
                parts.append(part)
                part = []
            else:
                part.append(token)
        return parts + [part]

    def either(tokens):
        values = [both(part) for part in split(tokens, '-o')]
        return True if True in values else False if all(value is False for value in values) else None

    def both(tokens):
        values = [single(part) for part in split(tokens, '-a')]
        return False if False in values else True if all(value is True for value in values) else None

    def single(tokens):
        if tokens[:1] == ['!']:
            value = single(tokens[1:])
            return None if value is None else not value
        values = [grub_value(token, variables) for token in tokens]
        if len(tokens) == 1 and values[0] is not GRUB_UNKNOWN:
            return values[0] != ''
        if len(tokens) == 2 and tokens[0] in ('-n', '-z') and values[1] is not GRUB_UNKNOWN:
            return (values[1] != '') == (tokens[0] == '-n')
        if len(tokens) == 3 and tokens[1] in ('=', '==', '!=') and GRUB_UNKNOWN not in (values[0], values[2]):
            return (values[0] == values[2]) == (tokens[1] != '!=')
        return None
    return either(test)


def grub_merge_states(states):
    """The (variables, nonempty) after one of several paths ran: a value paths
    disagree on is unknown, while nonempty keeps a single resolved non-empty
    value when every path is either empty or that same value."""
    merged, nonempty = {}, {}
    for name in set().union(*(variables for variables, _ in states)):
        values = [variables.get(name, '') for variables, _ in states]
        if all(value == values[0] for value in values):
            merged[name] = values[0]
            if values[0] is GRUB_UNKNOWN:
                known = [ne.get(name) for _, ne in states]
                if known[0] is not None and all(value == known[0] for value in known):
                    nonempty[name] = known[0]
            continue
        merged[name] = GRUB_UNKNOWN
        resolved = set()
        for variables, ne in states:
            value = variables.get(name, '')
            if value == '':
                continue
            if value is GRUB_UNKNOWN:
                value = ne.get(name)
            if not value:
                resolved = None
                break
            resolved.add(value)
        if resolved and len(resolved) == 1:
            nonempty[name] = next(iter(resolved))
    return merged, nonempty


def grub_var_name(token):
    match = re.fullmatch(r'\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)', token)
    return (match[1] or match[2]) if match else None


def grub_located_partition(test, files, probed_uuids, markers=None):
    """If a test proves a partition expression names one of this image's
    filesystems (an Aurora boot marker or a probed filesystem UUID), return
    (device_expression, filesystem_name). A marker path held in a variable
    (aurora-platform#123: $aurora_marker, which a staged UUID change may
    replace at boot) counts when the variable was set to this image's marker."""
    for flag, path in zip(test, test[1:]):
        if flag in ('-f', '-e'):
            held = re.fullmatch(r'(\([^)]+\))\$\{?([A-Za-z_][A-Za-z0-9_]*)\}?', path)
            if held and markers and held[2] in markers:
                path = held[1] + markers[held[2]]
            match = re.fullmatch(r'\(([^)]+)\)(/.+/aurora-boot-([0-9A-Fa-f-]+))', path)
            if match:
                expr, marker, uuid = match[1], match[2], match[3]
                device = files.device(uuid)
                if device and files.exists((device, marker)):
                    return expr, device
    if len(test) == 3 and test[1] in ('=', '=='):
        for var_tok, val_tok in ((test[0], test[2]), (test[2], test[0])):
            var = grub_var_name(var_tok)
            if var and var in probed_uuids:
                device = files.device(val_tok)
                if device:
                    return probed_uuids[var], device
    return None


class GrubFiles:
    """The filesystems GRUB can reach: device -> (UUIDs, exists(path), read(path)).
    A filesystem this check cannot read has exists None."""

    def __init__(self, filesystems, core_modules=()):
        self.filesystems = {device: ({uuid.lower() for uuid in uuids}, exists, read)
                            for device, (uuids, exists, read) in filesystems.items()}
        self.core = set(core_modules)

    def device(self, uuid):
        return next((device for device, (uuids, _, _) in self.filesystems.items()
                     if uuid.lower() in uuids), None)

    def place(self, word, variables):
        """(device, path) of a GRUB file name, or why it cannot be resolved."""
        text, unknown = grub_expand(word, variables)
        if unknown:
            return f'${unknown[0]} is only known when GRUB runs'
        match = re.match(r'\(([^)]*)\)(.*)$', text)
        if match:
            device, path = match[1], match[2]
        else:
            device, path = variables.get('root', ''), text
            if device is GRUB_UNKNOWN:
                return '$root is only known when GRUB runs'
        if device not in self.filesystems:
            return f'({device}) is not a filesystem of this image'
        if self.filesystems[device][1] is None:
            return f'this check cannot read the {device} filesystem'
        if not path.startswith('/'):
            return f'{text} is not an absolute path'
        return device, re.sub('/+', '/', path)

    def exists(self, place):
        return self.filesystems[place[0]][1](place[1])

    def read(self, place):
        return self.filesystems[place[0]][2](place[1])


def grub_file_name(place):
    device, path = place
    return {'boot': f'/boot{path}', 'esp': path.lstrip('/')}.get(device, f'({device}){path}')


def grub_variables(root, prefix):
    variables = dict.fromkeys(GRUB_FEATURES, 'y')
    variables.update(grub_platform='efi', grub_cpu='arm64', root=root,
                     prefix=f'({root}){prefix}', config_directory=f'({root}){prefix}')
    return variables


def grub_references(text, name, files, variables, bls_entries=None, depth=0,
                    nonempty=None, exported=None, visited=None):
    """Problems with what one configuration names: modules, fonts, files, UUIDs."""
    problems = []
    if nonempty is None:
        nonempty = {}
    if exported is None:
        exported = set(variables)
    if visited is None:
        visited = set()

    def execute(statements, variables, guards, nonempty, exported):
        # if: [reachable, decided, probes, (vars, ne, exp), paths, located];
        # loops: [reachable, False, set(), None, (vars, ne, exp), None]
        frames = []
        probed_uuids = {}
        markers = {}  # variables set to an Aurora boot marker path
        pending = []
        index = 0

        def report(line, problem):
            problems.append(f'{name}:{line}: {problem}')

        def probed():
            return guards | {path for frame in frames for path in frame[2]}

        def assign(key, value):
            located = next((frame[5][1] for frame in reversed(frames)
                            if frame[5] and frame[5][0] == value), None)
            variables[key] = located if located is not None else grub_value(value, variables)
            if isinstance(variables[key], str) and re.fullmatch(r'/.+/aurora-boot-[0-9A-Fa-f-]+', variables[key]):
                markers[key] = variables[key]
            elif variables[key] is not GRUB_UNKNOWN:
                markers.pop(key, None)
            nonempty.pop(key, None)
            probed_uuids.pop(key, None)

        def check(line, what, word):
            if grub_expand(word, variables) == ('', []):
                return None  # an unquoted word that expands to nothing is no argument
            place = files.place(word, variables)
            tested = probed()
            if isinstance(place, str):
                if word not in tested:
                    report(line, f'{what}: cannot resolve {word}: {place}')
                return None
            if any(files.place(path, variables) == place for path in tested):
                return place if files.exists(place) else None
            if not files.exists(place):
                report(line, f'{what}: {place[1]} is not on the {place[0]} filesystem')
                return None
            return place

        def follow(line, place, scope, scope_ne, scope_exp):
            if depth + 1 >= GRUB_DEPTH:
                report(line, f'{place[1]}: sources nest deeper than {GRUB_DEPTH}')
                return
            visited.add(place)
            problems.extend(grub_references(files.read(place) or '', grub_file_name(place), files, scope,
                                            bls_entries, depth + 1, scope_ne, scope_exp, visited))

        def command(line, words):
            head, args = words[0], words[1:]
            operands = [arg for arg in args if not arg.startswith('-')]
            if head == 'set' and args and '=' in args[0]:
                key, value = args[0].split('=', 1)
                assign(key, value)
                if key == 'theme':
                    check(line, 'theme', value)
            elif re.match(r'[A-Za-z_][A-Za-z0-9_]*=', head) and not args:
                key, value = head.split('=', 1)
                assign(key, value)
            elif head == 'unset':
                for key in args:
                    variables.pop(key, None)
                    nonempty.pop(key, None)
                    probed_uuids.pop(key, None)
            elif head == 'export':
                for key in operands:
                    exported.add(key)
            elif head.startswith('search'):
                search(line, head, args)
            elif head in ('regexp', 'probe'):
                target_var = None
                for position, arg in enumerate(args):
                    target = arg[6:] if arg.startswith('--set=') else (
                        args[position + 1] if arg in ('--set', '-s') and position + 1 < len(args) else None)
                    if target:
                        target_var = target.split(':')[-1]
                        variables[target_var] = GRUB_UNKNOWN
                        nonempty.pop(target_var, None)
                        probed_uuids.pop(target_var, None)
                if head == 'probe' and target_var and ('--fs-uuid' in args or '-u' in args):
                    dev_args = [arg for pos, arg in enumerate(args)
                                if not arg.startswith('-') and args[pos - 1:pos] not in (['--set'], ['-s'])]
                    if dev_args:
                        match = re.fullmatch(r'\(([^)]+)\)', dev_args[-1])
                        if match:
                            probed_uuids[target_var] = match[1]
            elif head == 'insmod':
                for module in operands:
                    if module not in files.core:
                        check(line, f'insmod {module}', f'$prefix/{GRUB_TARGET}/{module}.mod')
            elif head == 'loadfont':
                for font in operands:
                    check(line, f'loadfont {font}', font if font[:1] in '($/' else f'$prefix/fonts/{font}.pf2')
            elif head in ('load_env', 'save_env'):
                block, skip = '$prefix/grubenv', set()
                for position, arg in enumerate(args):
                    if arg.startswith('--file='):
                        block, skip = arg[7:], {position}
                    elif arg in ('-f', '--file') and position + 1 < len(args):
                        block, skip = args[position + 1], {position, position + 1}
                place = check(line, head, block)
                wanted = [arg for position, arg in enumerate(args)
                          if position not in skip and not arg.startswith('-')]
                if head == 'load_env' and not place:
                    # Read only at boot, or absent: what it would set is unknown.
                    for key in wanted:
                        variables[key] = GRUB_UNKNOWN
                        nonempty.pop(key, None)
                        probed_uuids.pop(key, None)
                if place and head == 'load_env':
                    for entry in (files.read(place) or '').splitlines():
                        key, equals, value = entry.partition('=')
                        if equals and not entry.startswith('#') and (not wanted or key in wanted):
                            variables[key] = value
                            nonempty.pop(key, None)
                            probed_uuids.pop(key, None)
            elif head in ('source', 'configfile') and operands:
                place = check(line, head, operands[0])
                if place and head == 'source':
                    follow(line, place, variables, nonempty, exported)
                elif place:
                    child_vars = {k: v for k, v in variables.items() if k in exported}
                    child_vars['config_directory'] = f'({place[0]}){place[1].rsplit("/", 1)[0]}'
                    child_ne = {k: v for k, v in nonempty.items() if k in exported}
                    follow(line, place, child_vars, child_ne, set(exported))
            elif head in ('linux', 'devicetree', 'chainloader') and operands:
                check(line, head, operands[0])
            elif head == 'initrd':
                for path in operands:
                    check(line, head, path)
            elif head == 'background_image':
                paths = [arg for position, arg in enumerate(args) if not arg.startswith('-')
                         and args[position - 1:position] not in (['-m'], ['--mode'])]
                if paths:
                    check(line, head, paths[-1])
            elif head == 'blscfg' and bls_entries is not None:
                for entry, entry_text in bls_entries():
                    for key, value in (row.split(None, 1) for row in entry_text.splitlines()
                                       if len(row.split(None, 1)) == 2):
                        if key in ('linux', 'initrd', 'devicetree'):
                            for path in value.split():
                                check(line, f'{entry}: {key}', path)

        def search(line, head, args):
            mode, target, key, position = {'search.fs_uuid': 'uuid', 'search.fs_label': 'label'}.get(
                head, 'file'), None, None, 0
            while position < len(args):
                arg = args[position]
                if arg in ('--fs-uuid', '-u'):
                    mode = 'uuid'
                elif arg in ('--label', '-l'):
                    mode = 'label'
                elif arg in ('--file', '-f'):
                    mode = 'file'
                elif arg.startswith('--set='):
                    target = arg[6:]
                elif arg in ('--set', '-s', '--hint', '-h'):
                    if arg in ('--set', '-s'):
                        target = args[position + 1] if position + 1 < len(args) else None
                    position += 1
                elif not arg.startswith('-'):
                    if key is None or head == 'search':
                        key = arg
                    elif target is None:
                        target = arg  # search.fs_uuid UUID VARIABLE
                position += 1
            target = target or 'root'
            uuid = grub_value(key or '', variables)
            nonempty.pop(target, None)
            probed_uuids.pop(target, None)
            if mode == 'uuid' and uuid:
                device = files.device(uuid)
                if device is None:
                    report(line, f'no filesystem in the image has the UUID {uuid}')
                variables[target] = device if device else GRUB_UNKNOWN
            else:
                variables[target] = GRUB_UNKNOWN  # by label or file: GRUB decides at boot

        def restore(snapshot):
            before_vars, before_ne, before_exp = snapshot
            variables.clear()
            variables.update(before_vars)
            nonempty.clear()
            nonempty.update(before_ne)
            exported.clear()
            exported.update(before_exp)

        def branch_end(frame):
            if frame[0]:
                frame[4].append((dict(variables), dict(nonempty)))
            restore(frame[3])

        while index < len(statements):
            line, words = statements[index]
            index += 1
            while words and words[0] in ('then', 'do', 'else'):
                if words[0] == 'else' and frames and frames[-1][3] is not None:
                    frame = frames[-1]
                    branch_end(frame)
                    frame[0], frame[2], frame[5] = (
                        not frame[1] and all(outer[0] for outer in frames[:-1]), set(), None)
                    frame[1] = frame[1] or frame[0]
                words = words[1:]
            if not words:
                continue
            head = words[0]
            if head == '{' or (index < len(statements) and statements[index][1] == ['{']):
                if head != '{':
                    index += 1
                body, level = [], 1
                while index < len(statements):
                    item = statements[index]
                    index += 1
                    level += {'{': 1, '}': -1}.get(item[1][0], 0) if len(item[1]) == 1 else 0
                    if level == 0:
                        break
                    body.append(item)
                if level:
                    report(line, '{ is never closed')
                if all(frame[0] for frame in frames):
                    pending.append((body, probed()))
            elif head == '}':
                report(line, '} closes nothing')
            elif head in ('if', 'elif'):
                if head == 'if':
                    frames.append([True, False, set(), (dict(variables), dict(nonempty), set(exported)), [], None])
                elif not frames or frames[-1][3] is None:
                    report(line, 'elif outside an if')
                    continue
                else:
                    branch_end(frames[-1])
                frame, condition = frames[-1], words[1:]
                frame[0], frame[5] = False, None
                if not frame[1] and all(outer[0] for outer in frames[:-1]):
                    if condition and grub_test(condition) is None:
                        command(line, condition)
                    decided = grub_condition(condition, variables)
                    frame[0], frame[1] = decided is not False, decided is True
                test = grub_test(condition) or []
                frame[2] = {path for flag, path in zip(test, test[1:]) if flag in GRUB_PROBES}
                if frame[0]:
                    frame[5] = grub_located_partition(test, files, probed_uuids, markers)
                    if (len(test) == 2 and test[0] == '-n') or len(test) == 1:
                        var = grub_var_name(test[-1])
                        if var and variables.get(var) is GRUB_UNKNOWN and var in nonempty:
                            variables[var] = nonempty[var]
            elif head == 'fi':
                if not frames or frames[-1][3] is None:
                    report(line, 'fi closes nothing')
                    continue
                frame = frames.pop()
                branch_end(frame)
                before_vars, before_ne, _ = frame[3]
                paths = frame[4] if frame[1] else frame[4] + [(before_vars, before_ne)]
                merged_vars, merged_ne = grub_merge_states(paths) if paths else (before_vars, before_ne)
                variables.clear()
                variables.update(merged_vars)
                nonempty.clear()
                nonempty.update(merged_ne)
            elif head in ('for', 'while', 'until'):
                if head != 'for' and all(frame[0] for frame in frames):
                    command(line, words[1:])
                if head == 'for' and len(words) > 1:
                    variables[words[1]] = GRUB_UNKNOWN
                    nonempty.pop(words[1], None)
                    probed_uuids.pop(words[1], None)
                frames.append([all(frame[0] for frame in frames), False, set(), None,
                               (dict(variables), dict(nonempty), set(exported)), None])
            elif head == 'done':
                if not frames or frames[-1][3] is not None:
                    report(line, 'done closes nothing')
                    continue
                before_vars, before_ne, _ = frames.pop()[4]
                merged_vars, merged_ne = grub_merge_states(
                    [(before_vars, before_ne), (dict(variables), dict(nonempty))])
                variables.clear()
                variables.update(merged_vars)
                nonempty.clear()
                nonempty.update(merged_ne)
            elif all(frame[0] for frame in frames):
                command(line, words)
        if frames:
            report(statements[-1][0] if statements else 0, 'an if or loop is never closed')
        # Menu entries and functions run after the configuration, each in a copy.
        for body, body_guards in pending:
            execute(body, dict(variables), body_guards, dict(nonempty), set(exported))

    execute(list(grub_statements(text)), variables, set(), nonempty, exported)
    return problems


def grub_configuration_problems(files, stubs, grub_dir, main, bls_entries=None):
    """The ESP stubs [(name, text, their directory)] and the configurations
    they hand over to, then /boot's grub.cfg if no stub already reached it."""
    problems = []
    visited = set()
    for name, text, directory in stubs:
        problems += grub_references(text, name, files, grub_variables('esp', directory), bls_entries,
                                    visited=visited)
    main_place = ('boot', f'{grub_dir}/grub.cfg')
    if main_place not in visited:
        problems += grub_references(main, grub_file_name(main_place), files,
                                    grub_variables('boot', grub_dir), bls_entries)
    return list(dict.fromkeys(problems))


def tree_files(base):
    """exists(path) and read(path) for a filesystem copied to a directory."""
    root = Root(base)
    return (lambda name: root.path(name).is_file(),
            lambda name: root.path(name).read_text(errors='replace') if root.path(name).is_file() else None)


def boot_files(args):
    """exists(path), read(path) and entries() for /boot, a directory or an image."""
    if args.boot_dir:
        base = Root(args.boot_dir)

        def entries():
            folder = base.path('/loader/entries')
            return [(path.name, path.read_text(errors='replace'))
                    for path in sorted(folder.glob('*.conf'))] if folder.is_dir() else []
        return (*tree_files(args.boot_dir), entries)

    def debugfs(request):
        return subprocess.run(['debugfs', '-R', request, args.boot_image], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True, errors='replace').stdout

    def exists(name, depth=0):
        status = debugfs(f'stat "{name}"')
        if 'Type: regular' in status:
            return True
        link = re.search(r'Fast link dest: "([^"]*)"', status)
        if link and depth < 40:
            target = PurePosixPath(name).parent / link[1]  # an absolute target replaces the parent
            return exists('/' + os.path.normpath(target).lstrip('/'), depth + 1)
        return False

    def text(name):
        return debugfs(f'cat "{name}"') if exists(name) else None

    def entries():
        names = [line.split('/')[5] for line in debugfs('ls -p /loader/entries').splitlines()
                 if line.count('/') >= 6 and line.split('/')[5].endswith('.conf')]
        return [(name, debugfs(f'cat "/loader/entries/{name}"')) for name in sorted(names)]
    return exists, text, entries


def unhinted_searches(text):
    return [line.strip() for line in text.splitlines()
            if re.match(r'\s*search\b', line) and ('--hint' not in line or '--no-floppy' not in line)]


def check_boot(args):
    esp, uuid = Path(args.esp), args.boot_uuid.lower()
    read = boot_reader(args)
    grub = 'grub2' if args.grub_flavor == 'fedora' else 'grub'
    if args.grub_flavor == 'fedora':
        stubs = [path for path in sorted(esp.glob('EFI/*/grub.cfg')) if 'configfile' in path.read_text()]
        if read(f'{grub}/aurora-boot-{uuid}') is None:
            return f'the /boot marker {grub}/aurora-boot-{uuid} is missing'
    else:
        core = esp / 'EFI/BOOT/BOOTAA64.EFI'
        if not core.is_file():
            return 'EFI/BOOT/BOOTAA64.EFI is missing'
        data = core.read_bytes()
        # grub-install embeds either a partition number or an early
        # "search.fs_uuid <boot>" that falls back to every disk; Aurora's core
        # embeds neither and runs EFI/BOOT/grub.cfg instead.
        if re.search(rb'\((hd\d+)?,gpt\d+\)', data) or uuid.encode() in data.lower():
            return 'the GRUB core names /boot by partition number or by an all-disk search'
        if b'/EFI/BOOT' not in data:
            return 'the GRUB core does not load its configuration from EFI/BOOT'
        stubs = [esp / 'EFI/BOOT/grub.cfg']
    if not stubs or not all(path.is_file() for path in stubs):
        return 'the EFI GRUB stub configuration is missing'
    for path in stubs:
        text = path.read_text()
        if PREAMBLE not in text or uuid not in text.lower():
            return f'{path.relative_to(esp)} does not find /boot ({uuid}) by UUID on the startup disk'
        if unhinted_searches(text):
            return f'{path.relative_to(esp)} has a lookup without a hint: {unhinted_searches(text)[0]}'
    main = read(f'{grub}/grub.cfg')
    if main is None:
        return f'/boot/{grub}/grub.cfg is missing'
    main = main.decode(errors='replace')
    if unhinted_searches(main):
        return f'/boot/{grub}/grub.cfg has a lookup without a hint: {unhinted_searches(main)[0]}'
    # The core next to each stub runs it, and then the main configuration.
    core = 'grubaa64.efi' if args.grub_flavor == 'fedora' else 'BOOTAA64.EFI'
    modules = set.intersection(*(grub_core_modules(path.with_name(core).read_bytes())
                                 if path.with_name(core).is_file() else set() for path in stubs))
    exists, text, entries = boot_files(args)
    filesystems = {'boot': ({uuid}, exists, text),
                   'esp': ({args.efi_uuid} if args.efi_uuid else set(), *tree_files(esp))}
    if args.root_uuid:
        # GRUB would read the root filesystem through its subvolume layout;
        # this check does not, so anything it names there fails closed.
        filesystems['root'] = ({args.root_uuid}, None, None)
    problems = grub_configuration_problems(
        GrubFiles(filesystems, modules),
        [(str(path.relative_to(esp)), path.read_text(), f'/{path.parent.relative_to(esp)}') for path in stubs],
        f'/{grub}', main, entries)
    return '; '.join(problems) or None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--profile', required=True, choices=['kde', 'gnome', 'minimal'])
    parser.add_argument('--root', help='the finished image root')
    parser.add_argument('--system', help='NixOS: the system closure installed in the root')
    parser.add_argument('--esp', help='the EFI partition contents')
    parser.add_argument('--boot-dir', help='the /boot filesystem contents')
    parser.add_argument('--boot-image', help='the /boot filesystem image (ext4)')
    parser.add_argument('--boot-uuid', help='the /boot filesystem UUID')
    parser.add_argument('--efi-uuid', help='the EFI partition\'s filesystem UUID (XXXX-XXXX)')
    parser.add_argument('--root-uuid', help='the root filesystem UUID')
    parser.add_argument('--grub-flavor', choices=['arch', 'fedora'], default='arch')
    parser.add_argument('--flatpak-gl', action='store_true',
                        help='require GL.aurora in the system Flatpak installation')
    args = parser.parse_args()
    if not args.root and not args.esp:
        parser.error('nothing to check: give --root, --esp or both')
    if args.esp and not (args.boot_uuid and (args.boot_dir or args.boot_image)):
        parser.error('--esp needs --boot-uuid and --boot-dir or --boot-image')
    checks = []
    if args.root:
        root = Root(args.root, args.system)
        checks.append(('locale', check_locale(root)))
        checks.append(('gl-selection', check_gl_selection(root)))
        if args.flatpak_gl:
            checks.append(('flatpak-gl', check_flatpak_gl(root)))
        if args.profile != 'minimal':
            checks.append(('terminal', check_terminal(root, args.profile)))
            checks.append(('wallpaper', check_wallpaper(root, args.profile)))
        checks.append(('network', check_network(root, args.profile)))
        checks.append(('usb4', check_usb4(root, args.profile)))
        checks.append(('lid', check_lid(root)))
        checks.append(('units', check_unit_modes(root)))
        checks.append(('keys', check_keys(root)))
        checks.append(('touchid', check_touchid(root, args.profile)))
    if args.esp:
        checks.append(('boot', check_boot(args)))
    failures = [(name, problem) for name, problem in checks if problem]
    for name, problem in checks:
        print(f'aurora basics: {name}: {"FAIL: " + problem if problem else "ok"}')
    if failures:
        print('aurora basics: this image is missing basics every Aurora image must have', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
