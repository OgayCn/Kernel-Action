#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Two CPU models, actual remoteproc core, synthetic RAM-only targets."""
import argparse
from pathlib import Path
import runpy
import shutil


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("kernel", "module", "client"):
        p.add_argument("--"+key, type=Path, required=True)
    p.add_argument("--qemu", type=Path, default=shutil.which("qemu-system-aarch64"))
    args = p.parse_args()
    if not args.qemu:
        p.error("missing QEMU")
    top = Path(__file__).resolve().parents[2]
    joint = runpy.run_path(str(top/"houji-7.3-sde/native/test-closure.py"))
    joint["fragment"]["validate"](args.kernel)
    build = args.kernel.parent
    verify = runpy.run_path(str(top/"houji-7.3/ci/check-modules.py"))
    exports = {name: int(crc, 16) for crc, name, *_ in
               (line.split() for line in (build/"Module.symvers").read_bytes().splitlines())}
    verify["verify"](args.module, (build/"release.txt").read_bytes().strip(), exports)
    files = {"init": joint["fragment"]["arm64_static"](args.client.read_bytes()),
             "proc": None, "sys": None, "dev": None, "dev/console": (5, 1), "dev/null": (1, 3),
             "lib": None, "lib/firmware": None, "lib/firmware/houji-ci-only.bin": b"houji-virt-only",
             "houji_dsp_test.ko": args.module.read_bytes()}
    rd = joint["common"]["archive"](files, executables=("init",))
    markers = ["DSP_OK failed start and stop retried, 8 writers",
               "DSP_OK independent owner retained", "DSP_OK unload with both requests active"]
    for cpu in ("max", "cortex-a76"):
        joint["run"](args, f"{cpu} remoteproc failures, concurrent writers, shared reference and removal",
                     rd, markers, entry="/init", observed_prefix="DSP_", cpu=cpu)


if __name__ == "__main__":
    main()
