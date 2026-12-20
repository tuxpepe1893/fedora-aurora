import importlib.util
import json
from pathlib import Path
import struct
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('gl_payload', ROOT / 'packages/aurora-flatpak-gl/validate-repo.py')
validator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validator)
COMMIT = 'c208afc352e9d4c10ee71c883a369a9079dd7d84'


class PayloadValidationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.write('.aurora-mesa-commit', COMMIT)
        elf = b'\x7fELF\x02\x01' + bytes(12) + struct.pack('<H', 183)
        for name in ('libvulkan_asahi.so', 'libvulkan_lvp.so', 'libEGL_mesa.so.0',
                     'libGLX_mesa.so.0', 'libLLVM.so.22.1'):
            self.write('lib/' + name, elf + f' Mesa (git-{COMMIT[:10]}), Borealis'.encode())
        (self.root / 'lib/mesa').mkdir()
        for name in ('libgbm.so.1', 'libgallium-27.so'):
            self.write('lib/' + name, elf)
        for name in ('libEGL_mesa.so.0', 'libGLX_mesa.so.0', 'libgbm.so.1', 'libgallium-27.so'):
            (self.root / 'lib/mesa' / name).symlink_to('../' + name)
        for name in ('aurora', 'asahi', 'zink', 'swrast'):
            self.write('lib/dri/' + name + '_dri.so', elf)
        self.write('lib/dri/v4l2_request_drv_video.so', elf)
        for alias in ('aurora_drv_video.so', 'aurora-agx_drv_video.so', 'asahi_drv_video.so'):
            (self.root / 'lib/dri' / alias).symlink_to('v4l2_request_drv_video.so')
        for path, lib in (('vulkan/icd.d/asahi_icd.aarch64.json', 'libvulkan_asahi.so'),
                          ('vulkan/icd.d/lvp_icd.aarch64.json', 'libvulkan_lvp.so'),
                          ('glvnd/egl_vendor.d/50_mesa.json', 'libEGL_mesa.so.0')):
            self.write(path, json.dumps({'ICD': {'library_path': '/usr/lib/aarch64-linux-gnu/GL/aurora/lib/' + lib}}))
        self.write('share/drirc.d/00-hk-defaults.conf', 'hk_report_honeykrisp_driver_id')

    def write(self, path, value):
        path = self.root / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value.encode() if isinstance(value, str) else value)

    def test_priority_cannot_override_unrelated_libraries(self):
        (self.root / 'lib/mesa/libLLVM.so.22.1').symlink_to('../libLLVM.so.22.1')
        with self.assertRaisesRegex(ValueError, 'priority'):
            validator.validate_payload(self.root, COMMIT)

    def test_missing_priority_link_rejects_stale_repository(self):
        (self.root / 'lib/mesa/libGLX_mesa.so.0').unlink()
        with self.assertRaisesRegex(ValueError, 'priority'):
            validator.validate_payload(self.root, COMMIT)

    def test_complete_payload(self):
        validator.validate_payload(self.root, COMMIT)

    def test_missing_gl_library_is_rejected_despite_valid_stamp(self):
        (self.root / 'lib/libEGL_mesa.so.0').unlink()
        with self.assertRaises(FileNotFoundError):
            validator.validate_payload(self.root, COMMIT)

    def test_dril_layout_requires_an_internal_aurora_compatibility_alias(self):
        alias = self.root / 'lib/dri/aurora_dri.so'
        alias.unlink()
        with self.assertRaises(FileNotFoundError):
            validator.validate_payload(self.root, COMMIT)
        alias.symlink_to('asahi_dri.so')
        validator.validate_payload(self.root, COMMIT)

    def test_wrong_architecture_is_rejected(self):
        self.write('lib/dri/asahi_dri.so', b'\x7fELF\x02\x01' + bytes(12) + struct.pack('<H', 62))
        with self.assertRaisesRegex(ValueError, 'not an AArch64'):
            validator.validate_payload(self.root, COMMIT)

    def test_unstamped_driver_info_is_rejected(self):
        path = self.root / 'lib/libvulkan_asahi.so'
        path.write_bytes(path.read_bytes()[:20] + b'Mesa 26.3.0-devel, Borealis')
        with self.assertRaisesRegex(ValueError, 'driverInfo'):
            validator.validate_payload(self.root, COMMIT)

    def test_symlink_outside_payload_is_rejected(self):
        path = self.root / 'lib/dri/asahi_dri.so'
        path.unlink()
        path.symlink_to('/bin/sh')
        with self.assertRaisesRegex(ValueError, 'escapes'):
            validator.validate_payload(self.root, COMMIT)

    def test_absent_json_target_is_rejected(self):
        self.write('glvnd/egl_vendor.d/50_mesa.json', json.dumps({'ICD': {'library_path': 'missing.so'}}))
        with self.assertRaisesRegex(ValueError, 'library_path'):
            validator.validate_payload(self.root, COMMIT)

    def rename_to_aurora(self):
        # The Mesa rename: libvulkan_aurora.so, aurora_icd + shadow mask, 00-borealis-defaults.
        (self.root / 'lib/libvulkan_asahi.so').rename(self.root / 'lib/libvulkan_aurora.so')
        self.write('vulkan/icd.d/asahi_icd.aarch64.json',
                   json.dumps({'comment': 'Masked by org.freedesktop.Platform.GL.aurora'}) + '\n')
        self.write('vulkan/icd.d/aurora_icd.aarch64.json', json.dumps(
            {'ICD': {'library_path': '/usr/lib/aarch64-linux-gnu/GL/aurora/lib/libvulkan_aurora.so'}}))
        (self.root / 'share/drirc.d/00-hk-defaults.conf').rename(
            self.root / 'share/drirc.d/00-borealis-defaults.conf')

    def test_renamed_vulkan_payload_is_accepted(self):
        self.rename_to_aurora()
        validator.validate_payload(self.root, COMMIT)

    def test_renamed_vulkan_payload_without_shadow_mask_is_rejected(self):
        self.rename_to_aurora()
        (self.root / 'vulkan/icd.d/asahi_icd.aarch64.json').unlink()
        with self.assertRaisesRegex(ValueError, 'shadow mask'):
            validator.validate_payload(self.root, COMMIT)

    def test_renamed_driver_is_the_one_checked(self):
        self.rename_to_aurora()
        self.write('lib/libvulkan_asahi.so', (self.root / 'lib/libvulkan_aurora.so').read_bytes())
        path = self.root / 'lib/libvulkan_aurora.so'
        path.write_bytes(path.read_bytes()[:20] + b'Mesa 26.3.0-devel, Borealis')
        with self.assertRaisesRegex(ValueError, 'driverInfo'):
            validator.validate_payload(self.root, COMMIT)

    def test_renamed_icd_must_name_a_shipped_library(self):
        self.rename_to_aurora()
        (self.root / 'lib/libvulkan_aurora.so').rename(self.root / 'lib/libvulkan_asahi.so')
        with self.assertRaisesRegex(ValueError, 'library_path'):
            validator.validate_payload(self.root, COMMIT)

    def test_missing_vulkan_driver_under_either_name_is_rejected(self):
        (self.root / 'lib/libvulkan_asahi.so').unlink()
        with self.assertRaisesRegex(ValueError, 'libvulkan_aurora.so or lib/libvulkan_asahi.so'):
            validator.validate_payload(self.root, COMMIT)

    def test_missing_driver_id_defaults_under_either_name_is_rejected(self):
        (self.root / 'share/drirc.d/00-hk-defaults.conf').unlink()
        with self.assertRaisesRegex(ValueError, '00-borealis-defaults.conf or'):
            validator.validate_payload(self.root, COMMIT)

    def test_validate_repo_rejects_mismatched_branch_icd_names(self):
        import shutil
        from unittest.mock import patch
        repo = self.root.parent / (self.root.name + '-repo')
        repo.mkdir()
        self.addCleanup(shutil.rmtree, repo)
        b25 = repo / '25.08'
        shutil.copytree(self.root, b25 / 'files', symlinks=True)
        (b25 / 'metadata').write_text('[ExtensionOf]\npriority=10\n')
        (repo / 'aurora-mesa-commit.25.08').write_text(COMMIT)
        self.rename_to_aurora()
        b26 = repo / '26.08'
        shutil.copytree(self.root, b26 / 'files', symlinks=True)
        (b26 / 'metadata').write_text('[ExtensionOf]\npriority=10\n')
        (repo / 'aurora-mesa-commit.26.08').write_text(COMMIT)
        def fake_run(cmd, check=True):
            ref, tree = cmd[-2], Path(cmd[-1])
            shutil.copytree(repo / ref.rsplit('/', 1)[1], tree, symlinks=True)
        with patch.object(validator.subprocess, 'run', side_effect=fake_run):
            with self.assertRaisesRegex(ValueError, 'disagree on the Vulkan ICD name'):
                validator.validate_repo(repo, COMMIT, ('25.08', '26.08'))

    def test_missing_vaapi_driver_is_rejected(self):
        (self.root / 'lib/dri/aurora_drv_video.so').unlink()
        with self.assertRaises(FileNotFoundError):
            validator.validate_payload(self.root, COMMIT)

    def test_missing_aurora_agx_vaapi_alias_is_rejected(self):
        (self.root / 'lib/dri/aurora-agx_drv_video.so').unlink()
        with self.assertRaises(FileNotFoundError):
            validator.validate_payload(self.root, COMMIT)
