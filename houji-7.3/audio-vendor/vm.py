#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Load actual signed modules in disposable arm64 guests, with no virtual phone peripherals."""
from graphlib import TopologicalSorter
import json
from pathlib import Path
import re
import runpy
import subprocess as sp
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def info(path, key):
    return sp.check_output(["modinfo", "-F", key, path], text=True).strip()


def collect(manifest, installed):
    expected = set(manifest["modules"]) | {"msm_ext_display", "qcom_common"}
    assert len(expected) == 35 and "houji_lpi_events" in expected
    selected = {}
    deps = {}
    for file in sorted(installed.rglob("*.ko")):
        name = file.stem.replace("-", "_")
        if name not in expected:
            continue
        assert name not in selected and info(file, "name") == name
        assert info(file, "signer") and info(file, "sig_hashalgo") == "sha256", name
        deps[name] = set(filter(None, info(file, "depends").replace("-", "_").split(",")))
        assert deps[name] <= expected, (name, deps[name] - expected)
        selected[name] = file
    assert selected.keys() == expected, expected - selected.keys()
    assert all("pinctrl_lpi_dlkm" not in d for d in deps.values())
    assert "snd_event_dlkm" in deps["houji_lpi_events"]
    assert "houji_lpi_events" in deps["machine_dlkm"]
    return {name: selected[name].read_bytes() for name in TopologicalSorter(deps).static_order()}


def verify(log, count):
    errors = (r"Kernel panic|Oops|BUG:|WARNING: |CFI failure|Unable to handle|Unknown symbol |"
              r"disagrees about version of symbol |version magic .* should be |"
              r"module verification failed|duplicate filename|already registered|"
              r"Problem parsing in-kernel|failed to load regulatory.db|HOUJI-VM: FAIL")
    assert not re.search(errors, log), next(line for line in log.splitlines() if re.search(errors, line))
    marks = re.findall(r"HOUJI-VM: (.+)", log)
    assert marks == [f"round {i} {op} {count}" for i in (1, 2) for op in ("loaded", "unloaded")] + ["PASS"], marks
    assert "reboot: Power down" in log and "Linux version 7.3.6-android18-houji" in log


def main(kernel, installed, init):
    archive = runpy.run_path(str(HERE.parents[1] / "houji-7.3-sde/native/test-handoff.py"))["archive"]
    modules = collect(json.loads((HERE / "sources.json").read_text()), installed)
    regdb = Path("/lib/firmware/regulatory.db").read_bytes()
    assert regdb
    tree = {"dev": None, "dev/console": (5, 1), "dev/kmsg": (1, 11), "sys": None, "proc": None,
            "lib": None, "lib/firmware": None, "lib/firmware/regulatory.db": regdb,
            "modules": None, "init": init.read_bytes(), "order": "\n".join(modules) + "\n"}
    tree.update({f"modules/{name}.ko": data for name, data in modules.items()})
    print("Hard dependency order:", *modules, flush=True)
    with tempfile.TemporaryDirectory() as td:
        ramdisk = Path(td) / "guest.gz"
        ramdisk.write_bytes(archive(tree))
        for cpu in ("max", "cortex-a76"):
            cmd = ["qemu-system-aarch64", "-no-user-config", "-nodefaults", "-display", "none",
                   "-monitor", "none", "-nic", "none", "-serial", "stdio", "-no-reboot",
                   "-accel", "tcg", "-machine", "virt,gic-version=3", "-cpu", cpu,
                   "-smp", "4", "-m", "2G", "-kernel", kernel / "arch/arm64/boot/Image",
                   "-initrd", ramdisk, "-append", "console=ttyAMA0 rdinit=/init panic=-1 loglevel=7"]
            result = sp.run(cmd, stdin=sp.DEVNULL, stdout=sp.PIPE, stderr=sp.STDOUT, timeout=160)
            log = result.stdout.decode(errors="replace").replace("\r", "")
            try:
                assert result.returncode == 0
                verify(log, len(modules))
            except AssertionError:
                print("\n".join(log.splitlines()[-100:]))
                raise
            print(cpu, *[line for line in log.splitlines() if "HOUJI-VM:" in line], sep="\n")
    print("PASS two signed load/remove cycles per CPU. No phone devices, no HAL or firmware test.")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
