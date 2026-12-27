# Opt-in Fedora 45 J715 scratch build

Apply to the exact detached Fedora checkout identified in stage.sh. Supply a clean detached installer checkout at I with B in history. Use a disposable unprivileged, network-disabled Fedora 45 x86_64 container with a private writable working directory and TMPDIR. The two output directories must be new. Run from the Fedora checkout.

    bash tools/j715-whole-disk/test.sh ../aurora-installer
    bash tools/j715-whole-disk/stage.sh ../aurora-installer ../scratch-rpm
    python3 tools/j715-whole-disk/verify.py ../scratch-rpm ../inspect-rpm

Use the package versions listed in the evidence. No installation is needed. The experimental lockout warning and default refusal remain. The RPM contains service management macros. Do not install as part of verification.
