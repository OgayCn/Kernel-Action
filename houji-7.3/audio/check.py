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


# Actual directed paths. Tuples in the middle are (mixer, control).
PLAY = ["stream0.wrsh_ep1", "stream0.pcm_decoder1", "stream0.pcm_converter1",
        "stream0.vol0", "stream0.mfc1", "stream0.logger1",
        ("SECONDARY_TDM_RX_0 Audio Mixer", "MultiMedia1"), "device40.logger1",
        "device40.tdm_rx1", "Secondary TDM0 Playback"]
CAPTURE = ["TX_CODEC_DMA_TX_3 Capture", "device120.codec_dma_tx1", "device120.logger1",
           ("MultiMedia3 Mixer", "TX_CODEC_DMA_TX_3"), "stream2.logger1", "stream2.mfc1",
           "stream2.pcm_converter1", "stream2.pcm_encoder1", "stream2.rdsh_ep1"]
PCMS = {0: ("MultiMedia1 Playback", 0, 1 << 10, 2), 2: ("MultiMedia3 Capture", 1, 1 << 2, 1)}


def cstr(raw):
    return raw[:raw.index(b"\0")].decode("ascii")


def check_pcm(index, p):
    require(index in PCMS and len(p) == 912, "PCM length/index")
    name, capture, formats, channels = PCMS[index]
    size, pcm, dai, pid, did, play, rec, compressed = struct.unpack_from("<I44s44s5I", p)
    require((size, cstr(pcm), cstr(dai), pid, did, play, rec, compressed) ==
            (912, name, name, index, index, 1 - capture, capture, 0), "PCM link")
    size, stream, fmt, _, low, high, lo_ch, hi_ch = struct.unpack_from("<I44sQ5I", p, 692 + capture * 104)
    require((size, cstr(stream), fmt, low, high, lo_ch, hi_ch) ==
            (104, name, formats, 48000, 48000, channels, 2), "PCM capabilities")


def widgets(p, count, streams, controls):
    for _ in range(count):
        require(len(p) >= 132, "short widget")
        size, _, name, stream = struct.unpack_from("<II44s44s", p)
        num, priv = struct.unpack_from("<II", p, 124)
        name = cstr(name)
        require(size == 132 and size + priv <= len(p) and name not in streams, "widget")
        streams[name] = cstr(stream)
        p = p[size + priv:]
        for _ in range(num):
            require(len(p) >= 360, "short mixer")
            hdr, kind, label = struct.unpack_from("<II44s", p)
            size, = struct.unpack_from("<I", p, 204)
            priv, = struct.unpack_from("<I", p, 356)
            require((hdr, kind, size) == (204, 1, 360) and size + priv <= len(p), "mixer")
            controls.append((name, cstr(label)))
            p = p[size + priv:]
    require(not p, "trailing widget data")


def topology(data, common):
    # include/uapi/sound/asoc.h: packed ALSA v5 records.
    header = struct.Struct("<9I")
    offset = 0
    streams, controls, routes, pcms = {}, [], [], []
    manifest = None
    while offset < len(data):
        require(len(data) - offset >= header.size, "short header")
        magic, abi, _, kind, size, _, length, index, count = header.unpack_from(data, offset)
        require((magic, abi, size) == (0x41536F43, 5, header.size), "topology ABI")
        offset += size
        require(0 < length <= len(data) - offset and count > 0, "invalid payload")
        p = data[offset:offset + length]
        offset += length
        if kind == 8:
            require(manifest is None and count == 1 and len(p) == 112, "manifest")
            manifest = struct.unpack_from("<7I", p)
        elif kind == 4:
            require(len(p) == count * 132, "route length")
            for row in struct.iter_unpack("<44s44s44s", p):
                routes.append(tuple(map(cstr, row)))
        elif kind == 5:
            widgets(p, count, streams, controls)
        elif kind == 7:
            require(count == 1, "PCM count")
            check_pcm(index, p)
            pcms.append(index)
        else:
            raise ValueError(f"unknown block type {kind}")
    require(sorted(pcms) == sorted(PCMS), "PCM pair")
    require(manifest == (112, len(controls), len(streams), len(routes), 2, 0, 0), "counts")
    expected, names, mixers = [], set(), [("stream0.vol0", "MultiMedia1 Playback Volume")]
    for chain in (PLAY, CAPTURE):
        prev = None
        for item in chain:
            if isinstance(item, tuple):
                mixers.append(item)
                name, control = item
            else:
                name, control = item, ""
            names.add(name)
            if prev:
                expected.append((name, control, prev))
            prev = name
    require(all(len(f"{w} {c}".encode()) < 44 for w, c in controls), "DAPM name truncation")
    require(sorted(controls) == sorted(mixers) and sorted(routes) == sorted(expected), "DAPM routes")
    # libatopology knows only the graph. The two external DAI widgets come
    # from the kernel's q6dsp_audio_ports_set_config() table at probe time.
    for endpoint in [PLAY[-1], CAPTURE[0]]:
        names.remove(endpoint)
        require(endpoint.encode() + b"\0" in common, "missing LPASS stream")
    require(names == streams.keys(), "widget set")
    require({k: v for k, v in streams.items() if v} ==
            {PLAY[0]: PCMS[0][0], PLAY[-2]: PLAY[-1], CAPTURE[1]: CAPTURE[0],
             CAPTURE[-1]: PCMS[2][0]}, "stream endpoints")



def negatives(tree, modules, release, data, common):
    def reject(fn, *args):
        try:
            fn(*args)
        except ValueError:
            return
        raise ValueError("malformed input accepted")

    def change(raw, source):
        pos = raw.index(source)
        return raw[:pos] + bytes([raw[pos] ^ 1]) + raw[pos + 1:]

    for dt, key, value in [("/sound", "model", b"Other\0"),
                           ("/sound/speaker-dai-link/codec", "sound-dai", b""),
                           ("/sound/wcd-capture-dai-link/cpu", "sound-dai", b"\0" * 8),
                           ("/audio-codec", "status", b"disabled\0")]:
        reject(board, {**tree, dt: {**tree[dt], key: value}}, modules, release)
    for broken in [data[:20], data[:-1], change(data, b"CoSA"),
                   change(data, struct.pack("<II", 48000, 48000)),
                   change(data, b"MultiMedia3 Capture"), change(data, b"device40.tdm_rx1"),
                   change(data, b"MultiMedia1 Playback Volume"), change(data, b"TX_CODEC_DMA_TX_3 Capture"),
                   data[:-132] + change(data[-132:], b"stream0.logger1")]:
        reject(topology, broken, common)
    reject(topology, data, common.replace(PLAY[-1].encode(), b""))
    print("PASS 14 negative checks covering DT, topology and external DAI")


def main(kernel, folder, fixture):
    release = (kernel / "release.txt").read_bytes().strip()
    require(release.startswith(b"7.3.6-android18-houji-"), "kernel release")
    modules = {}
    for driver in set(DRIVERS.values()) | {"snd-q6dsp-common"}:
        path, = folder.rglob(driver + ".ko")
        modules[driver] = path.read_bytes()
    for dt in ("ci-only/native-rgb.dtb", "sm8650-xiaomi-houji-sde.dtb"):
        tree, _ = read(kernel / dt)
        board(tree, modules, release)
        print("PASS", dt, "machine, 2 backends, 5 codec references and module aliases")
    common = modules["snd-q6dsp-common"]
    require(any(x.startswith(b"vermagic=" + release + b" ")
                for x in sections(common)[b".modinfo"].split(b"\0")), "common release")
    info = sections(modules["q6apm-lpass-dais"])[b".modinfo"].split(b"\0")
    deps, = [x[8:].split(b",") for x in info if x.startswith(b"depends=")]
    require(b"snd-q6dsp-common" in deps, "LPASS common dependency")
    data = (fixture / GRAPH).read_bytes()
    topology(data, common)
    print("PASS ABI 5, 2 PCM, 17 widgets, 3 controls, 17 routes, 2 external DAI names")
    negatives(tree, modules, release, data, common)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
