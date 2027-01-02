#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Two QEMU guests. Bind only the queue test peer. TCM stays unbound."""
from pathlib import Path
import re
import runpy
import subprocess as sp
import sys
import tempfile

HERE = Path(__file__).resolve().parent
MODULES = {"xiaomi_touch": set(), "synaptics_tcm2": {"xiaomi_touch"},
           "houji_vm_panel": {"xiaomi_touch"}}


def collect(installed):
    files = {}
    for path in installed.rglob("*.ko"):
        name = path.stem.replace("-", "_")
        if name not in MODULES:
            continue
        def field(key):
            return sp.check_output(["modinfo", "-F", key, path], text=True).strip()
        assert name not in files and field("name") == name
        assert field("signer") and field("sig_hashalgo") == "sha256"
        deps = set(filter(None, field("depends").replace("-", "_").split(",")))
        assert deps == MODULES[name], (name, deps)
        files[name] = path.read_bytes()
    assert files.keys() == MODULES.keys()
    return files


def guest_tree(dtb, cmd, mode):
    sp.run(cmd + ["-machine", f"virt,gic-version=3,dumpdtb={dtb}"],
           stdin=sp.DEVNULL, check=True, timeout=30)
    node = "/houji-queue-only"
    assert "linux,dummy-virt" in sp.check_output(["fdtget", dtb, "/", "compatible"], text=True).split()
    sp.run(["fdtput", "-c", dtb, node], check=True)
    sp.run(["fdtput", "-t", "s", dtb, node, "compatible", "test,houji-queue-only"], check=True)
    source = "/houji-virtual-panel"
    tree = sp.check_output(["dtc", "-q", "-I", "dtb", "-O", "dts", dtb], text=True)
    phandles = {int(x, 0) for x in re.findall(r"phandle = <(0x[0-9a-fA-F]+|[0-9]+)>", tree)}
    value = str(next(i for i in range(1, 65536) if i not in phandles))
    sp.run(["fdtput", "-c", dtb, source], check=True)
    sp.run(["fdtput", "-t", "s", dtb, source, "compatible", "test,houji-virtual-panel"], check=True)
    for path, key in ((source, "phandle"), (node, "panel")):
        sp.run(["fdtput", "-t", "u", dtb, path, key, value], check=True)
        assert sp.check_output(["fdtget", "-t", "u", dtb, path, key], text=True).strip() == value
    shapes = {"MI_TOUCH_MODE_PARAMETERS_SIZE": 5, "MI_GRIP_PARAMETERS_SIZE": 32,
              "MI_CORNERFILTER_AREA_STEP_SIZE": 4}
    entries = re.findall(r'parse_u32_array_param_dt\(np,\s*"(mi_tp,[\w-]+)",\s*[^,;]+,\s*(MI_\w+)\);',
                         mode.read_text())
    assert len(entries) == len(dict(entries)) == 18 and set(dict(entries).values()) == shapes.keys()
    for prop, label in entries:
        sp.run(["fdtput", "-t", "i", dtb, node, prop, *(["0"] * shapes[label])], check=True)


def verify(log, combined=False):
    fatal = (r"Kernel panic|Internal error:|BUG:|WARNING:|Oops:|Call trace:|"
             r"Unknown symbol |disagrees about version of symbol |version magic .* should be |"
             r"module verification failed|duplicate filename|already registered|"
             r"Problem parsing in-kernel|failed to load regulatory.db|HOUJI-VM: FAIL")
    assert not re.search(fatal, log), next(line for line in log.splitlines() if re.search(fatal, line))
    assert re.findall(r"HOUJI-VM: (.+)", log) == ["round 1 complete", "round 2 complete", "PASS"]
    expected = 3 if combined else 2
    assert re.findall(r"HOUJI-FOLLOW: (.+)", log) == [
        "defer on off on reattach off released"] * (expected * 2)
    assert re.findall(r"HOUJI-CAPS: (.+)", log) == [
        f"round {n} verified {expected} bindings {expected} removals {expected} groups of 21 {expected} ring tests {expected} point tests"
        for n in (1, 2)]
    lookup = [f"{m} loaded zsmalloc and zram" for m in ("automatic", "explicit")] if combined else []
    assert re.findall(r"HOUJI-LOOKUP: (.+)", log) == lookup
    assert "reboot: Power down" in log and "Linux version 7.3.6-android18-houji" in log


def main(kernel, installed, init, probe):
    run_guests(kernel, init, probe, collect(installed), {})


def run_guests(kernel, init, probe, modules, extra):
    archive = runpy.run_path(str(HERE.parents[1] / "houji-7.3-sde/native/test-handoff.py"))["archive"]
    regdb = Path("/lib/firmware/regulatory.db").read_bytes()
    assert regdb
    tree = {"dev": None, "dev/console": (5, 1), "dev/kmsg": (1, 11), "sys": None, "proc": None,
            "lib": None, "lib/firmware": None, "lib/firmware/regulatory.db": regdb,
            "modules": None, "init": init.read_bytes()}
    tree.update({f"modules/{name}.ko": data for name, data in modules.items()
                 if not ("lookup" in extra and name in ("zram", "zsmalloc"))})
    assert not (tree.keys() & extra.keys())
    tree.update(extra)
    with tempfile.TemporaryDirectory() as td:
        ramdisk = Path(td) / "guest.gz"
        ramdisk.write_bytes(archive(tree, executables=("init", "lookup")))
        dtb = Path(td) / "virt.dtb"
        for cpu in ("max", "cortex-a76"):
            cmd = ["qemu-system-aarch64", "-no-user-config", "-nodefaults", "-display", "none",
                   "-monitor", "none", "-nic", "none", "-serial", "stdio", "-no-reboot",
                   "-accel", "tcg", "-cpu", cpu, "-smp", "4", "-m", "2G"]
            guest_tree(dtb, cmd, probe / "xiaomi/xiaomi_touch_mode.c")
            cmd += ["-machine", "virt,gic-version=3", "-dtb", dtb,
                    "-kernel", kernel / "arch/arm64/boot/Image", "-initrd", ramdisk,
                    "-append", "console=ttyAMA0 rdinit=/init panic=-1 loglevel=7"]
            result = sp.run(cmd, stdin=sp.DEVNULL, stdout=sp.PIPE, stderr=sp.STDOUT, timeout=160)
            log = result.stdout.decode(errors="replace").replace("\r", "")
            binds = 6 if "audio.order" in extra else 4
            try:
                assert result.returncode == 0
                verify(log, combined="audio.order" in extra)
                if "lookup" in extra:
                    print(cpu, "PASS Android 17 toolbox auto and explicit 4K module directory")
            except AssertionError:
                print([line for line in log.splitlines() if "HOUJI-" in line])
                print(log[-7000:])
                raise
            print(cpu, "PASS two rounds,", len(modules), "distinct modules,", binds,
                  "synthetic peer bindings, N3 sysfs and evdev 263800000000003,",
                  "21 attributes at 0664 per binding, stale sysfs fd, all five mappings,",
                  "two readers over 10+23+1 frame, command and raw entries per binding,",
                  binds, "DRM follower cycles and synthetic multitouch sequences,",
                  binds * 34, "full 24+1564 byte frames, two rejected inputs per frame")
    print("No phone, SPI traffic, physical touch input, Android services or vendor firmware.")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
