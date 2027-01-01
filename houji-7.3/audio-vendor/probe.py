#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compile only the vendor audio objects. Do not install them or alter KMI."""
from collections import defaultdict
from pathlib import Path
import json
import os
import re
import shutil
import subprocess as sp
import sys

HERE = Path(__file__).resolve().parent
AUDIO = "techpacks-conn/src/audio-kernel"
DISPLAY = "techpacks-mm/src/mm-drivers/msm_ext_display"


def stage(base, soc, out):
    meta = json.loads((HERE / "sources.json").read_text())
    modules = meta["modules"]
    options = meta["config"]
    assert len(modules) == 33 and len(options) == 41
    assert len({n for files in modules.values() for n in files}) == 61
    out.mkdir()
    # Only stage source text. No upstream build scripts, binaries or board files.
    for name, path in (("audio", base / AUDIO), ("display", base / DISPLAY)):
        for item in path.rglob("*"):
            if item.suffix not in (".h", ".c") or not item.is_file():
                continue
            assert not item.is_symlink()
            dest = out / name / item.relative_to(path)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(item, dest)
    groups = {k: ["audio/" + file for file in v] for k, v in modules.items()}
    groups["msm_ext_display"] = ["display/src/msm_ext_display.c"]
    for key in options:
        assert re.fullmatch(r"CONFIG_[A-Z0-9_]+", key), key
    paths = ["audio/include", "audio/include/uapi/audio", "audio/config", "display/include",
             soc / "include", soc / "include/uapi"]
    flags = ["-I" + str(out / p) for p in paths]
    lines = ["ccflags-y += " + " ".join(flags),
             "ccflags-y += " + " ".join("-D" + key for key in options)]
    for mod, files in groups.items():
        assert re.fullmatch(r"[a-z0-9_]+", mod) and files
        for file in files:
            assert re.fullmatch(r"[a-zA-Z0-9_/-]+\.c", file) and (out / file).is_file(), file
        lines += ["obj-m += " + mod + ".o",
                  mod + "-y := " + " ".join(f[:-2] + ".o" for f in files)]
    (out / "Kbuild").write_text("\n".join(lines) + "\n")
    return groups


def report(groups, out, symvers):
    stock = {s[1]: s[2] for s in (line.split() for line in symvers.read_text().splitlines())}
    providers = {}
    uses = defaultdict(set)
    for name in groups:
        data = sp.check_output(["llvm-nm", "-P", str(out / (name + ".o"))], text=True)
        for line in data.splitlines():
            symbol, kind, *_ = line.split()
            if symbol.startswith("__export_symbol_"):
                sym = symbol.removeprefix("__export_symbol_")
                assert sym not in providers, sym
                providers[sym] = name
            # Generated later by modpost, not a driver dependency.
            if kind == "U" and symbol != "__this_module":
                uses[symbol].add(name)
    assert providers["msm_ext_disp_register_audio_codec"] == "msm_ext_display"
    assert providers["msm_ext_disp_select_audio_codec"] == "msm_ext_display"
    assert uses["qcom_smem_get"] == {"machine_dlkm"}
    assert "socinfo_get_part_info" not in uses
    assert providers["houji_gpr_send_pkt"] == "gpr_dlkm"
    assert uses["houji_gpr_send_pkt"] == {"audio_pkt_dlkm", "audio_prm_dlkm", "spf_core_dlkm"}
    assert providers["houji_wcd_clsh_set_hph_mode"] == "wcd9xxx_dlkm"
    for op in ("init", "deinit", "start", "stop", "get_impedance"):
        name = "houji_wcd_mbhc_" + op
        assert providers[name] == "mbhc_dlkm" and uses[name] == {"wcd939x_dlkm"}
    for sym in providers:
        if sym.startswith("houji_"):
            assert sym[6:] in stock and sym[6:] not in uses, sym
    missing = sorted(uses.keys() - providers.keys() - stock.keys())
    overlap = sorted(providers.keys() & stock.keys())
    print("Object-level comparisons only. No .ko, modpost or load test.")
    for sym in missing:
        print("NO PROVIDER", sym, sorted(uses[sym]))
    for sym in overlap:
        print("DUPLICATE PROVIDERS", sym, providers[sym], stock[sym])
    print(f"{len(groups)} groups, {len(providers)} exports, {len(missing)} unsatisfied, "
          f"{len(overlap)} duplicate exports")
    if overlap or len(providers) != 176 or missing != ["msm_gpio_mpm_wake_set"]:
        raise ValueError("Vendor audio provider set changed. Review the complete module graph.")
    assert uses[missing[0]] == {"wcd_core_dlkm"}
    print("::warning::Missing TLMM wake provider. Object build only, no loadable set.")


def main(k, src, soc, out, symvers):
    groups = stage(src, soc, out)
    # Ask Kbuild for the individual composite targets; do not turn unresolved
    # symbols into warnings, and never substitute a different module index.
    sp.run(["make", "-s", "-k", "-j" + str(os.cpu_count() or 2), "-C", k, "ARCH=arm64",
            "LLVM=1", "M=" + str(out), *[name + ".o" for name in groups]], check=True)
    for files in groups.values():
        for file in files:
            obj = (out / file).with_suffix(".o")
            with obj.open("rb") as f:
                header = f.read(20)
            assert header[:6] == b"\x7fELF\x02\x01" and header[16:] == b"\x01\x00\xb7\x00", obj
    print("PASS 61 Houji audio objects plus external display, AArch64 ELF")
    report(groups, out, symvers)


if __name__ == "__main__":
    main(*(Path(p).resolve() for p in sys.argv[1:]))
