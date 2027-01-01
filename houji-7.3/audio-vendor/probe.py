#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Build and verify the vendor modules in isolation. No install or device load."""
from collections import defaultdict
from graphlib import TopologicalSorter
from pathlib import Path
import json
import os
import re
import runpy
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
    assert len(modules) == 33 and len(options) == 40
    assert "CONFIG_PINCTRL_LPI" not in options
    assert len({n for files in modules.values() for n in files}) == 61
    assert "pinctrl_lpi_dlkm" not in modules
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
    shutil.copyfile(HERE / "houji-lpi-events.c", out / "audio/soc/houji-lpi-events.c")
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
    assert providers["msm_audio_attach_lpi"] == "houji_lpi_events"
    assert uses["msm_audio_attach_lpi"] == {"machine_dlkm"}
    assert "digital_cdc_rsc_mgr_hw_vote_reset" not in uses.keys() | providers.keys()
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
    for sym in missing:
        print("NO PROVIDER", sym, sorted(uses[sym]))
    for sym in overlap:
        print("DUPLICATE PROVIDERS", sym, providers[sym], stock[sym])
    print(f"{len(groups)} groups, {len(providers)} exports, {len(missing)} unsatisfied, "
          f"{len(overlap)} duplicate exports")
    if overlap or len(providers) != 176 or missing:
        raise ValueError("Vendor audio provider set changed. Review the complete module graph.")
    assert stock["houji_swr_set_wake"] == "vmlinux"
    assert uses["houji_swr_set_wake"] == {"wcd_core_dlkm"}
    return providers


def verify_link(groups, out, symvers, vendor):
    verify = runpy.run_path(str(HERE.parent / "ci/check-modules.py"))["verify"]
    release = (symvers.parent / "include/config/kernel.release").read_bytes().strip()
    assert release.startswith(b"7.3.6-android18-houji")
    crcs, owners = {}, {}
    for src in (symvers, out / "Module.symvers"):
        for row in src.read_bytes().splitlines():
            crc, symbol, provider, *_ = row.split()
            assert symbol not in crcs, symbol
            if src != symvers:
                assert vendor[symbol.decode()] == Path(provider.decode()).name
            crcs[symbol] = int(crc, 16)
            owners[symbol] = Path(provider.decode()).name
    assert set(vendor) <= {k.decode() for k in crcs}
    assert {p.stem for p in out.glob("*.ko")} == set(groups)
    for name, compatible in {
        "gpr_dlkm": "xiaomi,houji-gpr",
        "cs35l41_dlkm": "xiaomi,houji-cs35l41",
        "machine_dlkm": "xiaomi,houji-asoc",
    }.items():
        aliases = sp.check_output(["modinfo", "-F", "alias", out / (name + ".ko")],
                                  text=True).splitlines()
        base = "of:N*T*C" + compatible
        assert sorted(aliases) == [base, base + "C*"], (name, aliases)
    print("PASS Houji-only OF aliases for transport, amplifiers and machine")
    graph = {}
    count = 0
    for name in sorted(groups):
        imports = verify(out / (name + ".ko"), release, crcs, providers=owners)
        graph[name] = {owners[k] for k in imports if owners[k] in groups}
        count += len(imports)
    assert set(TopologicalSorter(graph).static_order()) == set(groups)
    print(f"PASS {len(graph)} modules, {count} versioned imports, "
          f"{sum(map(len, graph.values()))} direct vendor dependencies, no cycles")
    print("No load or hardware test. Driver binding, user ABI and suspend are unverified.")


def main(k, src, soc, out, symvers=None):
    groups = stage(src, soc, out)
    make = ["make", "-s", "-k", "-j" + str(os.cpu_count() or 2), "-C", k,
            "ARCH=arm64", "LLVM=1", "M=" + str(out)]
    sp.run(make + [name + ".o" for name in groups], check=True)
    for files in groups.values():
        for file in files:
            obj = (out / file).with_suffix(".o")
            with obj.open("rb") as f:
                header = f.read(20)
            assert header[:6] == b"\x7fELF\x02\x01" and header[16:] == b"\x01\x00\xb7\x00", obj
    print("PASS 60 vendor audio objects, Houji LPI client and external display, AArch64 ELF")
    if symvers is None:
        return
    vendor = report(groups, out, symvers)
    sp.run(make + ["modules"], check=True)
    verify_link(groups, out, symvers, vendor)


if __name__ == "__main__":
    main(*(Path(p).resolve() for p in sys.argv[1:]))
