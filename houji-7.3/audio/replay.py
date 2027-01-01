#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the kernel topology loader, not a real sound device."""
from pathlib import Path
import re
import runpy
import subprocess as sp
import sys
import tempfile

HERE = Path(__file__).resolve().parent
native = HERE.parents[1] / "houji-7.3-sde/native"
fragment = runpy.run_path(str(native / "fragment.py"))
check = runpy.run_path(str(HERE / "check.py"))
verify = runpy.run_path(str(HERE.parent / "ci/check-modules.py"))["verify"]


def validate(log):
    # All records now use printk. Check both sequences independently as
    # card publication can race with the first read of /proc/asound/pcm.
    kernel = ["CI_GRAPH graphs=4 subgraphs=4 containers=4 modules=15",
              "CI_GRAPH card instantiated=1", "CI_GRAPH removed"]
    user = ["AUDIO_PCM registered"] * 2 + ["AUDIO_OK"]
    pcm = ["00-00: MultiMedia1 Playback (*) :  : playback 1",
           "00-02: MultiMedia3 Capture (*) :  : capture 1"]
    if (re.findall(r"CI_GRAPH .*", log) != kernel * 2 or
            re.findall(r"\bAUDIO_(?:PCM|OK|FAIL).*", log) != user or
            re.findall(r"\bCI_PCM (.*)", log) != pcm * 2 or
            "reboot: Power down" not in log or
            re.search(r"Kernel panic|WARNING:|BUG:|Oops:|Unknown symbol|AUDIO_FAIL|"
                      r"ASoC:.*(?:fail|error|not found)|not a valid token|not yet supported|"
                      r"ALSA: Control name .* truncated|module verification failed", log, re.I)):
        raise ValueError(log[-4000:])


def run(build, modules, firmware, tests):
    check["main"](build, modules, firmware)
    release = (build / "release.txt").read_bytes().strip()
    exports = {name: int(crc, 16) for crc, name, *_ in
               (row.split() for row in (build / "Module.symvers").read_bytes().splitlines())}
    files = {"init": fragment["arm64_static"]((tests / "client").read_bytes()),
             "dev": None, "dev/console": (5, 1), "dev/kmsg": (1, 11), "sys": None, "proc": None,
             "lib": None, "lib/firmware": None, "lib/firmware/qcom": None,
             "lib/firmware/qcom/houji": None,
             "lib/firmware/" + check["GRAPH"]: (firmware / check["GRAPH"]).read_bytes()}
    for name in ("apr", "snd-q6dsp-common", "snd-q6apm", "q6apm-lpass-dais",
                 "snd-soc-qcom-common", "fixture"):
        path, = (tests / "installed" if name == "fixture" else modules).rglob(name + ".ko")
        verify(path, release, exports)
        files[path.name] = path.read_bytes()
    with tempfile.TemporaryDirectory() as tmp:
        rd = Path(tmp) / "rd"
        rd.write_bytes(fragment["common"]["archive"](files, executables=("init",)))
        cmd = ["qemu-system-aarch64", "-no-user-config", "-nodefaults", "-display", "none",
               "-monitor", "none", "-nic", "none", "-serial", "stdio", "-no-reboot",
               "-accel", "tcg", "-cpu", "max", "-smp", "2", "-m", "2G"]
        machine = "virt,gic-version=3"
        sp.run(cmd + ["-machine", machine + ",dumpdtb=base.dtb"], cwd=tmp, check=True, timeout=15)
        sp.run(["dtc", "-@", "-I", "dts", "-O", "dtb", "-o", "ci.dtbo", HERE / "fixture.dts"],
               cwd=tmp, check=True)
        sp.run(["fdtoverlay", "-i", "base.dtb", "-o", "ci.dtb", "ci.dtbo"], cwd=tmp, check=True)
        proc = sp.run(cmd + ["-machine", machine, "-dtb", "ci.dtb", "-kernel", build.resolve() / "Image",
                            "-initrd", rd, "-append", "console=ttyAMA0 rdinit=/init panic=-1 loglevel=7"],
                      cwd=tmp, stdout=sp.PIPE, stderr=sp.STDOUT, timeout=60)
        log = proc.stdout.decode(errors="replace").replace("\r", "")
        lines = [x for x in log.splitlines() if re.search(
            r"CI_GRAPH|AUDIO_|MultiMedia|ASoC:|audio-test|WARNING:|BUG:|Oops:|module verification", x)]
        print(*lines, sep="\n")
        if proc.returncode:
            raise RuntimeError(log[-4000:])
        validate(log)
        print("PASS ARM64 ASoC registration, removal, rebind and second removal without streaming")


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
