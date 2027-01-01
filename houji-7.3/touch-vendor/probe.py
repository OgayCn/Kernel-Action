#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Build and verify the two Houji modules in a private staging directory."""
from pathlib import Path
import hashlib
import json
import os
import re
import runpy
import shutil
import subprocess as sp
import sys

HERE = Path(__file__).resolve().parent
CORE, TCM = "xiaomi_touch", "synaptics_tcm2"
IDS = {CORE: "xiaomi,houji-touch-core", TCM: "xiaomi,houji-n3-tcm"}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def patch(out):
    # One-based old line, old line count, new line count. Context is not redistributed.
    edits = iter((HERE / "port.edits").read_text(encoding="utf8").splitlines())
    seen = set()
    for label in edits:
        key, name = label.split()
        assert key == "file" and name not in seen
        assert (name == "synaptics_tcm2/tcm/synaptics_touchcom_func_base.c" or
                re.fullmatch(r"(xiaomi|synaptics_tcm2)/\w+\.[ch]", name))
        seen.add(name)
        path = out / name
        base = path.read_bytes()
        assert next(edits) == "base " + sha(base), name
        result = next(edits)
        original = base.decode().splitlines(keepends=True)
        rows = []
        pos = 0
        while (cmd := next(edits)) != "end":
            match = re.fullmatch(r"edit (\d+) (\d+) (\d+)", cmd)
            assert match
            start, remove, add = map(int, match.groups())
            start -= 1
            assert pos <= start <= start + remove <= len(original)
            rows.extend(original[pos:start])
            for _ in range(add):
                line = next(edits)
                assert line.startswith("+")
                rows.append(line[1:] + "\n")
            pos = start + remove
        data = "".join(rows + original[pos:]).encode()
        assert result == "result " + sha(data), name
        path.write_bytes(data)
    assert len(seen) == 16


def stage(repo, out):
    meta = json.loads((HERE / "manifest.json").read_text())
    groups = meta["modules"]
    assert set(groups) == set(IDS) and len(groups[CORE]) == 8 and len(groups[TCM]) == 11
    src = repo / "xiaomi-modules/src/touch"
    out.mkdir()
    files = {s for module in groups.values() for s in module}
    assert len(files) == 19
    for item in src.rglob("*"):
        rel = item.relative_to(src)
        if item.suffix != ".h" and rel.as_posix() not in files:
            continue
        assert item.is_file() and not item.is_symlink()
        dest = out / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(item.read_bytes().replace(b"\r\n", b"\n"))
    patch(out)
    for header in ("houji-panel.h", "houji-core.h", "houji-platform.h", "houji-frame.h",
                   "houji-power.h", "houji-spi.h", "houji-io.h", "houji-connect.h",
                   "houji-report.h", "houji-panel-id.h", "houji-session.h", "houji-wake.h",
                   "houji-app-info.h", "houji-ring.h"):
        shutil.copyfile(HERE / header, out / header)
    lines = ["ccflags-y += -I$(src) -I$(src)/xiaomi -I$(src)/synaptics_tcm2 -I$(src)/synaptics_tcm2/tcm"]
    common = set(meta["options"][CORE])
    extra = set(meta["options"][TCM]) - common
    assert common <= set(meta["options"][TCM])
    assert extra == {"-DCONFIG_TOUCHSCREEN_SYNA_TCM2_REFLASH", "-DCONFIG_TOUCHSCREEN_SYNA_TCM2_SYSFS"}
    for item in (out / "xiaomi").iterdir():
        if item.suffix in (".c", ".h"):
            assert b"CONFIG_TOUCHSCREEN_SYNA_TCM2_" not in item.read_bytes()
    lines.append("ccflags-y += " + " ".join(sorted(common | extra)))
    for name, sources in groups.items():
        opts = meta["options"][name]
        assert all(re.fullmatch(r"-D[A-Z0-9_]+", flag) for flag in opts)
        assert {"-DTOUCH_THP_SUPPORT", "-DTOUCH_FOD_SUPPORT", "-DTOUCH_KNOCK_SUPPORT"} <= set(opts)
        lines += ["obj-m += " + name + ".o", name + "-y := " + " ".join(s[:-2] + ".o" for s in sources)]
        for s in sources:
            assert re.fullmatch(r"[\w/]+\.c", s) and (out / s).is_file()
    (out / "Kbuild").write_text("\n".join(lines) + "\n")
    print("PASS 16 source pairs, 19 inputs, 2 modules")


def verify(k, out):
    verify_ko = runpy.run_path(str(HERE.parent / "ci/check-modules.py"))["verify"]
    release = (k / "include/config/kernel.release").read_bytes().strip()
    assert release.startswith(b"7.3.6-android18-houji")
    assert {p.stem for p in out.glob("*.ko")} == set(IDS)
    crcs, owners = {}, {}
    for root in (k, out):
        for row in (root / "Module.symvers").read_bytes().splitlines():
            crc, symbol, provider, *_ = row.split()
            assert symbol not in crcs, symbol
            crcs[symbol] = int(crc, 16)
            owners[symbol] = Path(provider.decode()).name
            if root == out:
                assert owners[symbol] in IDS
    assert sum(m in IDS for m in owners.values()) == 25
    for name, ident in IDS.items():
        path = out / (name + ".ko")
        symbols = verify_ko(path, release, crcs, providers=owners)
        assert not any(s.startswith(b"panel_event_notifier_") for s in symbols)
        required = {b"drm_panel_add_follower", b"drm_panel_remove_follower", b"device_link_add",
                    b"register_touch_panel", b"unregister_touch_panel"}
        if name == TCM:
            assert required | {b"cdev_alloc", b"cdev_del"} <= set(symbols)
        else:
            assert {b"vmalloc_user_noprof", b"vfree", b"remap_vmalloc_range",
                    b"power_supply_get_by_name", b"power_supply_put"} <= set(symbols)
            assert b"remap_pfn_range" not in symbols
        assert {owners[s] for s in symbols if owners[s] in IDS} == ({CORE} if name == TCM else set())
        aliases = sp.check_output(["modinfo", "-F", "alias", path], text=True).splitlines()
        of = "of:N*T*C" + ident
        expected = [of, of + "C*"] + (["spi:houji-n3-tcm"] if name == TCM else [])
        assert sorted(aliases) == sorted(expected), aliases
    print("PASS 25 exports, versioned imports, module dependency and isolated OF/SPI aliases")
    print("No device binding, user space, firmware, suspend or live test.")


if __name__ == "__main__":
    action, kernel, repo, build = sys.argv[1:]
    k, src, out = map(lambda p: Path(p).resolve(), (kernel, repo, build))
    make = ["make", "-s", "-k", "-j" + str(os.cpu_count() or 2), "-C", k,
            "ARCH=arm64", "LLVM=1", "M=" + str(out)]
    if action == "prepare":
        stage(src, out)
        sp.run(make + [n + ".o" for n in IDS], check=True)
    elif action == "link":
        sp.run(make + ["modules"], check=True)
        verify(k, out)
    else:
        raise ValueError(action)
