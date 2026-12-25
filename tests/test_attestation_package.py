"""Opt-in aurora-attestation-client and aurora-attestation-verifier subpackages."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = (ROOT / 'packages/aurora-firstboot/aurora-firstboot.spec').read_text()
CONFIGURE = (ROOT / 'images/configure.py').read_text()


class AttestationPackageTests(unittest.TestCase):
    def test_both_subpackages_declared(self):
        self.assertIn('%package -n aurora-attestation-client', SPEC)
        self.assertIn('%package -n aurora-attestation-verifier', SPEC)

    def test_install_targets_invoked(self):
        self.assertIn('make install-attestation-client install-attestation-stage1', SPEC)

    def test_client_files_and_minimal_deps(self):
        self.assertIn('%{_bindir}/aurora-quote', SPEC)
        self.assertIn('%{_bindir}/aurora-attest-collect', SPEC)
        section = SPEC.split('%package -n aurora-attestation-client', 1)[1].split('%package ', 1)[0]
        self.assertIn('Requires: python3 >= 3.11', section)
        self.assertIn('Suggests: tpm2-tools', section)

    def test_verifier_files_and_deps(self):
        self.assertIn('%{_prefix}/lib/aurora-attestation/', SPEC)
        self.assertIn('%{_datadir}/doc/aurora-attestation/', SPEC)
        section = SPEC.split('%package -n aurora-attestation-verifier', 1)[1].split('%prep', 1)[0]
        for dep in ('python3', 'python3-cbor2', 'python3-cryptography', 'openssl'):
            self.assertIn(dep, section)

    def test_opt_in_not_in_default_images(self):
        self.assertNotIn('aurora-attestation-client', CONFIGURE)
        self.assertNotIn('aurora-attestation-verifier', CONFIGURE)


if __name__ == '__main__':
    unittest.main()
