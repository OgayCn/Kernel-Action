#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Verify one installed tree, then put only the selected modules in a QEMU ramdisk."""
from graphlib import TopologicalSorter
import json
from pathlib import Path
import runpy
import sys

BASE = Path(__file__).resolve().parents[1]
CHECK = runpy.run_path(str(BASE / "ci/check-modules.py"))
AUDIO = runpy.run_path(str(BASE / "audio-vendor/vm.py"))
TOUCH = runpy.run_path(str(BASE / "touch-vendor/vm.py"))
canonical = CHECK["canonical"]
BOOT = {"zram", "zsmalloc", "fastrpc"}


def validate(root, release, sources):
    index = CHECK["index"](root, full=False)
    paths = {canonical(name): name for name in index}
    assert len(paths) == len(index)
    exports, providers = {}, {}
    for source in sources:
        for row in (source / "Module.symvers").read_bytes().splitlines():
            crc, symbol, provider, *_ = row.split()
            name = canonical(provider.decode())
            assert name == "vmlinux" or name in paths, name
            assert symbol not in exports, symbol
            exports[symbol] = int(crc, 16)
            providers[symbol] = name
    direct = {}
    imports = 0
    for name, path in paths.items():
        symbols = CHECK["verify"](root / path, release, exports, verbose=False, providers=providers)
        direct[name] = {providers[s] for s in symbols} - {"vmlinux"}
        imports += len(symbols)
    closure = {}
    for name in TopologicalSorter(direct).static_order():
        needs = set(direct[name])
        for dep in direct[name]:
            needs.update(closure[dep])
        declared = {canonical(p) for p in index[paths[name]]}
        assert needs == declared, (name, sorted(needs ^ declared))
        closure[name] = needs
    print("PASS", len(paths), "modules,", imports, "versioned imports,",
          sum(map(len, direct.values())), "direct and", sum(map(len, closure.values())),
          "transitive index entries")
    return paths, closure


def lookup_tree(release, modules, client):
    base = "lib/modules/" + release
    return {"lib/modules": None, base: None, "lookup": client,
            base + "/zsmalloc.ko": modules["zsmalloc"], base + "/zram.ko": modules["zram"],
            base + "/modules.load": b"zsmalloc.ko\nzram.ko\n",
            base + "/modules.dep": (f"/{base}/zsmalloc.ko:\n"
                                   f"/{base}/zram.ko: /{base}/zsmalloc.ko\n").encode(),
            base + "/modules.alias": b"", base + "/modules.softdep": b"",
            base + "/modules.blocklist": b""}


def main(kernel, installed, init, audio_dir, touch_dir, client):
    release = (kernel / "include/config/kernel.release").read_bytes().strip()
    assert release.startswith(b"7.3.6-android18-houji-4k-")
    root = installed / "lib/modules" / release.decode()
    paths, closure = validate(root, release, [kernel, audio_dir, touch_dir])
    meta = json.loads((BASE / "audio-vendor/sources.json").read_text())
    audio = AUDIO["collect"](meta, root)
    touch = TOUCH["collect"](root)
    assert len(paths) == 269 + 34 + 2 + 1 + 3
    assert {"bam_dma", "slimbus", "slim_qcom_ngd_ctrl"} <= paths.keys()
    assert "slimbus" in closure["slim_qcom_ngd_ctrl"]
    assert not (set(audio) & set(touch) or (set(audio) | set(touch)) & BOOT)
    base = {key: (root / paths[key]).read_bytes() for key in sorted(BOOT)}
    combined = base | audio | touch
    assert len(combined) == 41
    signers = set()
    for name in combined:
        path = root / paths[name]
        signers.add(AUDIO["info"](path, "signer"))
        assert AUDIO["info"](path, "sig_hashalgo") == "sha256"
        assert closure[name] <= combined.keys()
    assert len(signers) == 1 and "" not in signers
    assert closure["zram"] == {"zsmalloc"}
    assert not closure["fastrpc"] and not closure["zsmalloc"]
    assert not closure["xiaomi_touch"]
    assert closure["synaptics_tcm2"] == closure["houji_vm_panel"] == {"xiaomi_touch"}
    assert all(closure[name] <= audio.keys() for name in audio)
    print("PASS common signer, 41 modules including one QEMU peer, no cross-group imports", flush=True)
    extra = lookup_tree(release.decode(), combined, client.read_bytes())
    extra["audio.order"] = "\n".join(audio) + "\n"
    TOUCH["run_guests"](kernel, init, touch_dir, combined, extra)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
