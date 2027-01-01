"""Firefox: Fedora's recipe with the RDD V4L2 Request patch, rebuilt per update."""
import importlib.util
import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'packages' / 'firefox'
_spec = importlib.util.spec_from_file_location('importer', ROOT / 'scripts/import-fedora-firefox.py')
importer = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(importer)

FEDORA_SPEC = """\
# Don't create debuginfo rpm packages.
%global create_debuginfo  1
%if !%{release_build}
  %bcond wasi_sdk 0
%else
%ifarch s390x
  %bcond wasi_sdk 0
%else
  %bcond wasi_sdk 1
%endif
%endif
%if 0%{?rhel}
%global use_bundled_cbindgen  1
%else
%global use_bundled_cbindgen  1
%endif
%bcond build_with_clang 0
Version:        161.0
Release:        2%{?dist}
Source24:       mozilla-api-key
Patch44:        build-arm-libopus.patch
Patch604:       last.patch

%description
Mozilla Firefox
%prep
%patch -P604 -p1
rm -f .mozconfig
# Second arches fail to start with jemalloc enabled
%ifnarch %{ix86} x86_64
echo "ac_add_options --disable-jemalloc" >> .mozconfig
%endif
%build
%ifarch %{ix86} s390x ppc64le
export RUSTFLAGS="-Cdebuginfo=0"
%endif
%if %{with build_with_clang}
echo "ac_add_options --enable-linker=lld" >> .mozconfig
%endif
%install
cp %{SOURCE12} %{buildroot}%{mozappdir}/browser/defaults/preferences
%changelog
* Fri Nov 06 2026 Fedora Packager <p@example.invalid> - 161.0-2
- Update
"""


class FirefoxRecipeTests(unittest.TestCase):
    def test_spec_edit_adds_the_patch_and_an_aurora_release(self):
        text = importer.edit_spec(FEDORA_SPEC, '0' * 40, 'Wed Nov 11 2026')
        self.assertTrue(text.startswith('# aurora-builder: heavy\n'))
        self.assertIn('Release:        2%{?dist}.aurora7\n', text)
        self.assertIn('Patch604:       last.patch\n\n# Aurora: V4L2 stateless decoders in RDD', text)
        self.assertIn('Patch900:       rdd-v4l2-request.patch\n', text)
        self.assertIn('Patch901:       wayland-shm-texture2d.patch\n', text)
        self.assertIn('Patch902:       wgpu-borealis-adapter.patch\n', text)
        self.assertIn('Patch903:       sanitize-agx-renderer.patch\n', text)
        self.assertIn('Patch904:       v4l2m2m-hw-encode.patch\n', text)
        self.assertIn('Patch905:       wgpu-dmabuf-once.patch\n', text)
        self.assertIn('%patch -P905 -p1 -b .wgpu-dmabuf-once\n', text)
        self.assertIn('%patch -P900 -p1 -b .rdd-v4l2-request\n'
                      '%patch -P901 -p1 -b .wayland-shm-texture2d\n'
                      '%patch -P902 -p1 -b .wgpu-borealis-adapter\n'
                      '%patch -P903 -p1 -b .sanitize-agx-renderer\n'
                      '%patch -P904 -p1 -b .v4l2m2m-hw-encode\n', text)
        self.assertIn('third_party/rust/wgpu-hal/.cargo-checksum.json', text)
        self.assertIn('pref("dom.webgpu.enabled", true);', text)
        self.assertIn('pref("media.use-remote-encoder.video.platform", true);', text)
        self.assertIn('%global create_debuginfo  0\n', text)
        self.assertIn('%if 0%{?rhel}\n%global use_bundled_cbindgen  1\n'
                      '%else\n%global use_bundled_cbindgen  0\n%endif\n', text)
        self.assertIn('%else\n  %bcond wasi_sdk 0\n%endif\n%endif', text)
        self.assertIn('%ifarch %{ix86} s390x ppc64le aarch64\nexport RUSTFLAGS="-Cdebuginfo=0"\n', text)
        self.assertIn('%changelog\n* Wed Nov 11 2026 Aurora Silicon <hey@djdev.me> - 161.0-2.aurora7\n'
                      "- Rebuild of Fedora's firefox-161.0-2.\n", text)
        self.assertIn('* Fri Nov 06 2026 Fedora Packager', text)

    def test_spec_edit_drops_upstreamed_wayland_shm_texture2d_on_162(self):
        spec_162 = FEDORA_SPEC.replace('Version:        161.0', 'Version:        162.0')
        text = importer.edit_spec(spec_162, '0' * 40, 'Sat Dec 19 2026')
        self.assertIn('Patch900:       rdd-v4l2-request.patch\n', text)
        self.assertNotIn('wayland-shm-texture2d.patch', text)
        self.assertNotIn('%patch -P901', text)
        self.assertIn('Patch902:       wgpu-borealis-adapter.patch\n', text)
        self.assertIn('Patch903:       sanitize-agx-renderer.patch\n', text)
        self.assertIn('Patch904:       v4l2m2m-hw-encode.patch\n', text)
        self.assertIn('Patch905:       wgpu-dmabuf-once.patch\n', text)
        self.assertIn('%patch -P905 -p1 -b .wgpu-dmabuf-once\n', text)
        self.assertIn('%patch -P900 -p1 -b .rdd-v4l2-request\n'
                      '%patch -P902 -p1 -b .wgpu-borealis-adapter\n', text)

    def test_spec_edit_builds_aarch64_like_mozilla(self):
        text = importer.edit_spec(FEDORA_SPEC, '0' * 40, 'Wed Nov 11 2026')
        self.assertIn('%ifarch aarch64\n%bcond build_with_clang 1\n%else\n%bcond build_with_clang 0\n%endif\n', text)
        self.assertIn('echo "ac_add_options --enable-linker=lld" >> .mozconfig\n'
                      '%if !0%{?build_with_pgo}\necho "ac_add_options --enable-lto=thin" >> .mozconfig\n%endif\n', text)
        self.assertIn('%ifnarch %{ix86} x86_64 aarch64\necho "ac_add_options --disable-jemalloc"', text)

    def test_spec_edit_refuses_a_recipe_it_does_not_recognise(self):
        for old, new in [('rm -f .mozconfig\n', ''), ('  %bcond wasi_sdk 1\n', ''),
                         ('Release:        2%{?dist}', 'Release:        2'),
                         ('export RUSTFLAGS="-Cdebuginfo=0"\n', ''),
                         ('%bcond build_with_clang 0\n', ''),
                         ('echo "ac_add_options --enable-linker=lld" >> .mozconfig\n', ''),
                         ('# Second arches fail to start with jemalloc enabled\n', ''),
                         ('%else\n%global use_bundled_cbindgen  1\n', '%else\n')]:
            with self.subTest(removed=old), self.assertRaises(SystemExit):
                importer.edit_spec(FEDORA_SPEC.replace(old, new), '0' * 40, 'Wed Nov 11 2026')

    def test_imported_recipe_carries_the_patch_and_is_marked_heavy(self):
        spec = (PACKAGE / 'firefox.spec').read_text()
        version = re.search(r'(?m)^Version:\s+(\S+)$', spec)[1]
        self.assertTrue(spec.startswith('# aurora-builder: heavy\n'))
        self.assertRegex(spec, r'(?m)^Release:\s+\d+%\{\?dist\}\.aurora\d+$')
        self.assertRegex(spec, r'(?m)^Patch900:\s+rdd-v4l2-request\.patch$')
        self.assertRegex(spec, r'(?m)^%patch -P900 -p1 ')
        self.assertTrue((PACKAGE / 'rdd-v4l2-request.patch').is_file())
        if importer.needs_wayland_shm_texture2d(version):
            self.assertRegex(spec, r'(?m)^Patch901:\s+wayland-shm-texture2d\.patch$')
            self.assertRegex(spec, r'(?m)^%patch -P901 -p1 ')
            self.assertTrue((PACKAGE / 'wayland-shm-texture2d.patch').is_file())
        else:
            self.assertNotIn('wayland-shm-texture2d.patch', spec)
            self.assertFalse((PACKAGE / 'wayland-shm-texture2d.patch').exists())
        self.assertRegex(spec, r'(?m)^Patch902:\s+wgpu-borealis-adapter\.patch$')
        self.assertRegex(spec, r'(?m)^%patch -P902 -p1 ')
        self.assertTrue((PACKAGE / 'wgpu-borealis-adapter.patch').is_file())
        self.assertRegex(spec, r'(?m)^Patch903:\s+sanitize-agx-renderer\.patch$')
        self.assertRegex(spec, r'(?m)^%patch -P903 -p1 ')
        self.assertTrue((PACKAGE / 'sanitize-agx-renderer.patch').is_file())
        self.assertRegex(spec, r'(?m)^Patch904:\s+v4l2m2m-hw-encode\.patch$')
        self.assertRegex(spec, r'(?m)^%patch -P904 -p1 ')
        self.assertTrue((PACKAGE / 'v4l2m2m-hw-encode.patch').is_file())
        self.assertRegex(spec, r'(?m)^Patch905:\s+wgpu-dmabuf-once\.patch$')
        self.assertRegex(spec, r'(?m)^%patch -P905 -p1 ')
        self.assertTrue((PACKAGE / 'wgpu-dmabuf-once.patch').is_file())
        self.assertIn('pref("dom.webgpu.enabled", true);', spec)
        self.assertIn('pref("media.use-remote-encoder.video.platform", true);', spec)

    def test_fedora_keys_are_fetched_not_committed(self):
        for directory in (PACKAGE, PACKAGE / 'f45'):
            pin = json.loads((directory / 'distgit.json').read_text())
            with self.subTest(directory=directory.name):
                self.assertRegex(pin['commit'], r'^[0-9a-f]{40}$')
                self.assertEqual(sorted(pin['fetch']), sorted(importer.FETCHED))
        for name in importer.FETCHED:
            self.assertFalse((PACKAGE / name).exists(), name)
            self.assertFalse((PACKAGE / 'f45' / name).exists(), name)

    def test_helper_scripts_keep_their_executable_bit(self):
        # The spec copies node-stdout-nonblocking-wrapper into the build and runs it.
        import os
        self.assertTrue(os.access(PACKAGE / 'node-stdout-nonblocking-wrapper', os.X_OK))
        self.assertFalse(os.access(PACKAGE / 'firefox.spec', os.X_OK))

    def test_lookaside_list_is_fedora_format(self):
        for line in (PACKAGE / 'sources').read_text().splitlines():
            self.assertRegex(line, r'^SHA512 \([A-Za-z0-9._+-]+\) = [0-9a-f]{128}$')

    def test_seccomp_admits_exactly_four_media_ioctls(self):
        patch = (PACKAGE / 'rdd-v4l2-request.patch').read_text()
        added = ''.join(line[1:] for line in patch.splitlines(True)
                        if line.startswith('+') and not line.startswith('+++'))
        rule = re.search(r'\.ElseIf\(AnyOf\((.*?)\),\s*Allow\(\)\)', added, re.S)
        self.assertEqual(re.findall(r'request == (\w+)', rule[1]),
                         ['MEDIA_IOC_G_TOPOLOGY', 'MEDIA_IOC_REQUEST_ALLOC',
                          'MEDIA_REQUEST_IOC_QUEUE', 'MEDIA_REQUEST_IOC_REINIT'])
        self.assertNotIn("'|'", added)

    def test_rdd_allows_sysinfo_for_mesa(self):
        patch = (PACKAGE / 'rdd-v4l2-request.patch').read_text()
        self.assertEqual(patch.count('\nFrom '), 1)
        self.assertIn('+      case __NR_sysinfo:\n+        return Allow();\n', patch)

    def test_wayland_shm_frames_are_texture2d(self):
        # GLES WebRender never builds TEXTURE_RECT shaders; SHM frames are
        # plain GL_TEXTURE_2D textures (upstream bug 2084900, merged in 162).
        spec = (PACKAGE / 'firefox.spec').read_text()
        version = re.search(r'(?m)^Version:\s+(\S+)$', spec)[1]
        if not importer.needs_wayland_shm_texture2d(version):
            self.assertFalse((PACKAGE / 'wayland-shm-texture2d.patch').exists())
            return
        patch = (PACKAGE / 'wayland-shm-texture2d.patch').read_text()
        self.assertIn('+  auto textureType = UseExternalTextures() ? wr::ImageBufferKind::Texture2D\n', patch)
        self.assertIn('-                                          wr::ImageBufferKind::TextureRect)\n', patch)

    def test_wgpu_admits_borealis_driver_id_35(self):
        patch = (PACKAGE / 'wgpu-borealis-adapter.patch').read_text()
        self.assertIn('+        const VK_DRIVER_ID_AURORA_BOREALIS: vk::DriverId = vk::DriverId::from_raw(35);\n', patch)
        self.assertIn('+                } else if driver.driver_id == VK_DRIVER_ID_AURORA_BOREALIS {\n', patch)

    def test_sanitize_renderer_recognizes_agx(self):
        patch = (PACKAGE / 'sanitize-agx-renderer.patch').read_text()
        self.assertIn('+  if (str.starts_with("AGX")) return "AGX";\n', patch)

    def test_v4l2m2m_hw_encode_probes_and_configures_nv12(self):
        patch = (PACKAGE / 'v4l2m2m-hw-encode.patch').read_text()
        self.assertIn('HasV4L2M2MEncoder(AV_CODEC_ID_H264)', patch)
        self.assertIn('HasV4L2M2MEncoder(AV_CODEC_ID_HEVC)', patch)
        self.assertIn('"h264_v4l2m2m"', patch)
        self.assertIn('"hevc_v4l2m2m"', patch)
        self.assertIn('V4L2_CAP_VIDEO_M2M_MPLANE', patch)
        self.assertIn('V4L2_PIX_FMT_NV12', patch)
        self.assertIn('isV4L2M2M ? ffmpeg::FFMPEG_PIX_FMT_NV12 : ffmpeg::FFMPEG_PIX_FMT_YUV420P', patch)
        self.assertIn('mUseDurationMap = isV4L2M2M;', patch)
        self.assertIn('mCodecName.EqualsLiteral("h264_v4l2m2m")', patch)

    def test_broker_admits_media_nodes_only_through_an_allowed_video_node(self):
        patch = (PACKAGE / 'rdd-v4l2-request.patch').read_text()
        self.assertIn('aM2mDevices.Contains(', patch)
        self.assertIn('policy->AddPath(rdwr, path.get());', patch)
        self.assertNotRegex(patch, r'Add(?:Tree|Prefix|FilePrefix|Dir)\([^\n]*(?:media|/sys/dev)')

    def test_tracker_follows_both_fedora_branches(self):
        workflow = (ROOT / '.github/workflows/track-firefox.yml').read_text()
        self.assertIn('scripts/import-fedora-firefox.py', workflow)
        # Merging waits for both releases' packages, and rpms.yml builds only
        # Fedora 45 unless asked, so every dispatch must name both.
        self.assertIn('for want in rpm-firefox rpm-f45-firefox', workflow)
        dispatches = [line for line in workflow.splitlines() if 'gh workflow run rpms.yml' in line]
        self.assertEqual(len(dispatches), 3)
        for line in dispatches:
            self.assertTrue(line.endswith("-f packages=firefox -f releases='44 45'"), line)
        self.assertIn('git merge -q --no-ff', workflow)
        self.assertEqual(importer.RELEASES, {44: 'f44', 45: 'f45'})

    def test_tracker_pull_request_ignores_unrelated_proposal_failures(self):
        workflow = (ROOT / '.github/workflows/track-firefox.yml').read_text()
        self.assertIn(
            "- name: Import Fedora's current Firefox\n"
            "        id: import\n"
            "        run: |",
            workflow,
        )
        self.assertIn(
            "- name: Merge a proposal that passed\n"
            "        id: merge\n"
            "        if: github.event_name != 'pull_request'",
            workflow,
        )
        self.assertIn(
            "- name: Propose Fedora's current Firefox\n"
            "        env:",
            workflow,
        )
        self.assertIn(
            'git merge -q --no-edit -X theirs "$main" -m "Merge main into $branch"',
            workflow,
        )
        self.assertIn(
            "if: steps.merge.outputs.failed == '1' && github.event_name != 'pull_request'",
            workflow,
        )


if __name__ == '__main__':
    unittest.main()
