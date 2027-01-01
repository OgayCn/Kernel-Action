#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Require the known config plus exactly three drivers, retain all previous CRCs."""
import hashlib
from pathlib import Path
import runpy
import sys

here = Path(__file__).resolve().parent
load = runpy.run_path(str(here.parent / "ci/check-config.py"))["load"]
WANTED = {"CONFIG_QCOM_BAM_DMA": "m", "CONFIG_SLIMBUS": "m", "CONFIG_SLIM_QCOM_NGD_CTRL": "m"}
SLIM = {b"drivers/slimbus/slimbus", b"drivers/slimbus/slim-qcom-ngd-ctrl", b"drivers/dma/qcom/bam_dma"}
BASE = "2d43a5dec0d21d7ac36c0dbc744477c50a1c1a7980121fc5264edb2efc6a365d"


def config(orig, current):
    assert load(here / "slimbus.config") == WANTED
    old, new = load(orig), load(current)
    diff = {k:new.get(k, "n") for k in old.keys() | new.keys() if old.get(k, "n") != new.get(k, "n")}
    assert diff == WANTED, diff
    assert all(old.get(k, "n") == "n" for k in WANTED)
    print("PASS only three additional modules enabled", sorted(diff))


def symbols(src):
    baseline, added = [], set()
    wake = 0
    for line in src.read_bytes().splitlines(keepends=True):
        crc, name, owner, *_ = line.split()
        if name == b"houji_swr_set_wake":
            wake += 1
        elif owner in SLIM:
            assert name not in added and int(crc, 16)
            added.add(name)
        else:
            baseline.append(line)
    assert wake == 1
    assert hashlib.sha256(b"".join(baseline)).hexdigest() == BASE
    required = set(b"__slim_driver_register slim_driver_unregister slim_get_logical_addr slim_readb "
                   b"slim_stream_allocate slim_stream_prepare slim_stream_enable slim_stream_disable "
                   b"slim_stream_unprepare slim_stream_free slim_writeb "
                   b"slim_stream_unprepare_disconnect_port".split())
    assert required <= added, required - added
    print("PASS prior export digest unchanged;", len(added), "additional transport exports")


if __name__ == "__main__":
    if sys.argv[1] == "config":
        config(*map(Path, sys.argv[2:]))
    elif sys.argv[1] == "symbols":
        symbols(Path(sys.argv[2]))
    else:
        raise ValueError("expected config or symbols")
