#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Test the SM8650-only init guard. No phone files, disks, network or real hardware."""
import argparse
import os
from pathlib import Path
import runpy
import shutil
import subprocess as sp
import tempfile
import time

common = runpy.run_path(str(Path(__file__).with_name("test-handoff.py")))
STOP = b"HOUJI-NATIVE: starter-unavailable"
START = b"STUB_STARTER_RAN"
INIT = b"STUB_FALLBACK_RAN"
RD = "rdinit=/houji/start"
CASES = [
    ("virt", "", INIT),
    ("starter", RD, START),
    ("absent-arg", "", STOP),
    ("wrong-arg", "rdinit=/init", STOP),
    ("conflict", RD+" rdinit=/init", STOP),
    ("missing-file", RD, STOP),
    ("non-executable", RD, STOP),
    ("bad-interpreter", RD, STOP),
    ("soc-only", "rdinit=/init", STOP),
]


def stub(marker):
    return b"#!/bin/busybox sh\necho " + marker + b"\n/bin/busybox poweroff -f\n"


def check(qemu, kernel, busybox, name, arg, expected):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        env = dict(os.environ, HOME=tmp, USERPROFILE=tmp, TEMP=tmp, TMP=tmp, APPDATA=tmp, LOCALAPPDATA=tmp)
        opts = dict(cwd=tmp, env=env, stdin=sp.DEVNULL, stderr=sp.STDOUT,
                    creationflags=getattr(sp, "CREATE_NO_WINDOW", 0))
        machine = "virt,gic-version=3"
        base = [qemu, "-no-user-config", "-nodefaults", "-display", "none", "-monitor", "none",
                "-nic", "none", "-accel", "tcg", "-cpu", "max", "-smp", "2", "-m", "2G", "-machine"]
        dtb = []
        if name != "virt":
            sp.run([*base, machine+",dumpdtb=virt.dtb"], **opts, stdout=sp.PIPE, check=True, timeout=30)
            board = "qcom,sm8650" if name == "soc-only" else "xiaomi,houji"
            sp.run(["fdtput", "-t", "s", "virt.dtb", "/", "compatible", board, "linux,dummy-virt"],
                   **opts, stdout=sp.PIPE, check=True, timeout=10)
            dtb = ["-dtb", "virt.dtb"]
        entries = {"dev": None, "dev/console": (5, 1), "dev/null": (1, 3),
                   "bin": None, "bin/busybox": busybox, "init": stub(INIT), "houji": None}
        if name != "missing-file":
            entries["houji/start"] = b"#!/missing\n" if name == "bad-interpreter" else stub(START)
        executables = ["init", "bin/busybox"]
        if name != "non-executable":
            executables.append("houji/start")
        (root/"test.gz").write_bytes(common["archive"](entries, executables=executables))
        cmd = [*base, machine, *dtb, "-serial", "stdio", "-kernel", kernel, "-initrd", "test.gz",
               "-append", "console=ttyAMA0 loglevel=4 panic=-1 init=/init "+arg]
        output = root/"log"
        with output.open("wb") as stream, sp.Popen(cmd, **opts, stdout=stream) as proc:
            try:
                end = time.monotonic() + 60
                while proc.poll() is None and time.monotonic() < end:
                    if STOP in output.read_bytes():
                        time.sleep(0.5)
                        break
                    time.sleep(0.15)
                assert (proc.poll() is None if expected == STOP else proc.poll() == 0), (name, output.read_bytes()[-800:])
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=10)
        out = output.read_bytes()
    for marker in (INIT, START, STOP, b"Kernel panic", b"BUG:", b"Oops:", b"WARNING:"):
        assert out.count(marker) == int(expected == marker), (name, marker, out[-800:])
    print("PASS", name, expected.decode(), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--kernel", type=Path, required=True)
    p.add_argument("--ramdisk", type=Path, required=True)
    p.add_argument("--qemu", type=Path, default=shutil.which("qemu-system-aarch64"))
    args = p.parse_args()
    if not args.qemu or not shutil.which("fdtput"):
        p.error("QEMU and fdtput required")
    bb = common["busybox"](args.ramdisk)
    for case in CASES:
        check(args.qemu.resolve(), args.kernel.resolve(), bb, *case)
