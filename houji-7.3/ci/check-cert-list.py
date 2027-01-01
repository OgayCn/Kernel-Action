#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check the ARM64 build's public certificate bytes and both exported lengths."""
from pathlib import Path
import struct
import subprocess as sp
import sys
import tempfile


def check(data, module, extra):
    expected = module + extra
    offset = (len(expected) + 7) & ~7
    if not module or data[:len(expected)] != expected:
        raise ValueError("embedded certificate data differs from build inputs")
    if len(data) != offset + 16:
        raise ValueError("unexpected ARM64 certificate section layout")
    if struct.unpack_from("<QQ", data, offset) != (len(expected), len(module)):
        raise ValueError("certificate lengths include alignment or exclude certificate bytes")


def main(k):
    config = (k / ".config").read_text().splitlines()
    assert "# CONFIG_SYSTEM_EXTRA_CERTIFICATE is not set" in config
    assert "CONFIG_MODULE_SIG_ALL=y" in config and "CONFIG_SYSTEM_TRUSTED_KEYRING=y" in config
    certs = k / "certs"
    with tempfile.TemporaryDirectory() as directory:
        section = Path(directory) / "section"
        sp.run(["llvm-objcopy", "--dump-section", ".init.rodata=" + str(section),
                certs / "system_certificates.o", Path(directory) / "copy.o"], check=True)
        check(section.read_bytes(), (certs / "signing_key.x509").read_bytes(),
              (certs / "x509_certificate_list").read_bytes())
    print("PASS ARM64 embedded certificate list and module certificate lengths")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
