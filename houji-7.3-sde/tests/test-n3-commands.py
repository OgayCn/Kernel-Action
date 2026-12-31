#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compare the two compiled trees using panel-xiaomi-n3.c's register selection."""
from collections import Counter
from pathlib import Path
import runpy
import sys

rgb = runpy.run_path(str(Path(__file__).resolve().parents[1] / "dts/n3-rgb.py"))
stock, new = [rgb["read"](Path(path))[0] for path in sys.argv[1:]]
on = rgb["ON"]
delta = Counter(key for n in stock for key in stock[n].keys() | new[n].keys()
                if stock[n].get(key) != new[n].get(key))
assert delta == {rgb["SPR"]: 1, rgb["VERSION"]: 11, rgb["CHROMA"]: 11, on: 11}, delta


def commands(data):
    page = None
    for packet in rgb["records"](data):
        header, payload = packet[:7], packet[7:]
        if len(payload) == 3 and payload[:2] == b"\xf0\xaa":
            page = payload[2]
        yield page, header, payload


def skip(page, data):
    # Same DDIC writes as 0053-houji-rgb-panel-rendering.patch.
    return ((page == 0x10 and len(data) == 14 and data[0] == 0xbd)
            or (page == 0x17 and data[0] in (0xb0, 0xc0, 0xbf))
            or (page == 0x10 and data == b"\xb6\x00"))


def reject(attrs):
    try:
        rgb["rgb_commands"](attrs)
    except ValueError:
        return
    raise AssertionError("accepted a damaged ON list")


for name, attrs in stock.items():
    if on not in attrs:
        continue
    before = list(commands(attrs[on]))
    expected = [(p, h, d) for p, h, d in before if not skip(p, d)]
    actual = list(commands(new[name][on]))
    assert len(expected) == len(actual) == len(before) - 5 and before[:36] == actual[:36]
    ends, pps = [], 0
    for (page, header, data), (new_page, new_header, payload) in zip(expected, actual):
        assert page == new_page
        if header != new_header:
            assert header[3] == 0x40 and new_header == header[:3] + b"\0" + header[4:]
            ends.append((page, data))
        if data != payload:
            assert data[0] == payload[0] == 0x70 and payload[1:] == rgb["RGB_PPS"]
            pps += 1
    assert ends == [(0x17, b"\x65\x06"), (0x10, b"\xf0\xaa\x10")] and pps == 1
    for bad in (attrs[on][:-1], attrs[on] + rgb["SPR_BATCH"], attrs[on].replace(rgb["SPR_BATCH"], b"")):
        reject({**attrs, on: bad})
    reject({**attrs, on + "-update": bytes(12)})
print("N3 RGB: 11 ON lists match panel driver selection, 44 malformed variants rejected")
