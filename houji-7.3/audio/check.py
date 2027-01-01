#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check the experimental Houji graph offline. Does not power or exercise audio."""
from pathlib import Path
import runpy
import struct
import sys

ROOT = Path(__file__).resolve().parents[2]
read = runpy.run_path(str(ROOT / "houji-7.3-sde/dts/n3-rgb.py"))["read"]
sections = runpy.run_path(str(ROOT / "houji-7.3/ci/check-modules.py"))["sections"]
GRAPH = "qcom/houji/Xiaomi-14-tplg.bin"
APM = "/soc/remoteproc@6800000/glink-edge/gpr/service@1"
AMP = "/soc/geniqup@8c0000/i2c@880000/amplifier@"
LINKS = {
    "speaker-dai-link": (40, [(AMP + "42", 0), (AMP + "40", 0)]),
    "wcd-capture-dai-link": (120, [("/audio-codec", 1), ("/soc/soundwire@6d30000", 1),
                                  ("/soc/codec@6ae0000", 0)]),
}
DRIVERS = {
    "/sound": "snd-soc-sc8280xp",
    APM: "snd-q6apm",
    APM + "/dais": "q6apm-dai",
    APM + "/bedais": "q6apm-lpass-dais",
    AMP + "42": "snd-soc-cs35l41-i2c",
    AMP + "40": "snd-soc-cs35l41-i2c",
    "/audio-codec": "snd-soc-wcd939x",
    "/soc/soundwire@6d30000": "soundwire-qcom",
    "/soc/codec@6ae0000": "snd-soc-lpass-tx-macro",
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def board(tree, modules, release):
    # The native variant renames /soc@0 to the vendor's /soc.
    require(("/soc@0" in tree) != ("/soc" in tree), "ambiguous SoC root")
    tree = {n.replace("/soc@0", "/soc", 1) if n.split("/")[:2] == ["", "soc@0"] else n: v
            for n, v in tree.items()}
    handles = {}
    for name, node in tree.items():
        if "phandle" in node:
            ph = node["phandle"]
            require(len(ph) == 4 and ph not in handles, "invalid phandle")
            handles[ph] = name

    def enabled(path):
        while path:
            require(tree[path].get("status") in (None, b"ok\0", b"okay\0"), path)
            path = path.rpartition("/")[0]

    require(tree["/sound"]["model"] == b"Xiaomi-14\0", "firmware model")
    require(tree["/sound"]["compatible"] == b"xiaomi,houji-sndcard\0", "machine")
    require(tree[AMP + "42"]["sound-name-prefix"] == b"T\0" and
            tree[AMP + "40"]["sound-name-prefix"] == b"B\0", "amp order")
    children = {n.split("/")[-1] for n in tree if n.startswith("/sound/") and n.count("/") == 2}
    require(children == LINKS.keys(), "review changed card links")
    for link, (backend, codecs) in LINKS.items():
        for part, expected in (("cpu", [(APM + "/bedais", backend)]),
                               ("codec", codecs), ("platform", [(APM, None)])):
            path = f"/sound/{link}/{part}"
            enabled(path)
            cells = tree[path]["sound-dai"]
            for provider, arg in expected:
                require(handles.get(cells[:4]) == provider, path)
                cells = cells[4:]
                require(tree[provider]["#sound-dai-cells"] == struct.pack(">I", int(arg is not None)), provider)
                if arg is not None:
                    require(cells[:4] == struct.pack(">I", arg), path)
                    cells = cells[4:]
            require(not cells, path)

    for node, driver in DRIVERS.items():
        enabled(node)
        data = modules[driver]
        info = sections(data)[b".modinfo"].split(b"\0")
        require(any(x.startswith(b"vermagic=" + release + b" ") for x in info), driver)
        require(any(b"alias=of:N*T*C" + c in info for c in tree[node]["compatible"].split(b"\0") if c), node)
    require(b"houji\0" in modules[DRIVERS["/sound"]] and
            b"qcom/%s/%s-tplg.bin\0" in modules[DRIVERS[APM]], "firmware request")


def topology(data):
    # include/uapi/sound/asoc.h: packed ALSA v5 block headers.
    header = struct.Struct("<9I")
    offset = 0
    counts = {}
    while offset < len(data):
        require(len(data) - offset >= header.size, "short header")
        magic, abi, _, kind, size, _, length, index, count = header.unpack_from(data, offset)
        require((magic, abi, size) == (0x41536F43, 5, header.size), "topology ABI")
        offset += size
        require(0 < length <= len(data) - offset and count > 0, "invalid payload")
        payload = data[offset:offset+length]
        offset += length
        counts[kind] = counts.get(kind, 0) + count
        if kind == 8:
            require(count == 1 and len(payload) >= 28, "manifest")
            manifest = struct.unpack_from("<7I", payload)
        if kind == 4:
            require(len(payload) == count * 132, "route length")
            for row in struct.iter_unpack("<44s44s44s", payload):
                print("route", index, *(x.rstrip(b"\0").decode() for x in row))
        if kind == 7:
            require(count == 1 and len(payload) == 912, "PCM length")
            print("PCM", index, struct.unpack_from("<5I", payload, 92))
    require(counts.get(8) == 1 and counts.get(7) == 2, "manifest / PCMs")
    require(manifest[2:5] == (counts[5], counts[4], 2), "manifest counts")
    print("PASS ALSA ABI 5", counts)


def main(kernel, folder, fixture):
    release = (kernel / "release.txt").read_bytes().strip()
    require(release.startswith(b"7.3.6-android18-houji-"), "kernel release")
    modules = {}
    for driver in set(DRIVERS.values()):
        path, = folder.rglob(driver + ".ko")
        modules[driver] = path.read_bytes()
    for dt in ("ci-only/native-rgb.dtb", "sm8650-xiaomi-houji-sde.dtb"):
        tree, _ = read(kernel / dt)
        board(tree, modules, release)
        print("PASS", dt, "machine, 2 backends, 5 codec references and module aliases")
    topology((fixture / GRAPH).read_bytes())


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
