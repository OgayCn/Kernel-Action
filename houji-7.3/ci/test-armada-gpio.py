#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the exact pack-images GPIO checker before building the test ZIP."""
import argparse
import contextlib
import io
from pathlib import Path
import runpy
import subprocess
import tempfile

here = Path(__file__).resolve().parent
p = argparse.ArgumentParser(description=__doc__)
p.add_argument("port", type=Path)
p.add_argument("raw", type=Path, nargs="+")
args = p.parse_args()
checks = runpy.run_path(str(args.port / "check-reservations.py"))
check = checks["check_gpios"]
get = checks["fdtget"]
rename = runpy.run_path(str(here / "rename-nodes.py"))["rebuild"]
stock = []
for path in sorted((args.port / "firmware/stock").glob("stock-*.dtb")):
    ids = get(path, "-t", "x", "/", "qcom,msm-id")
    if any(int(v, 16) == 557 for v in ids[::2]):
        stock.append(path)
if len(stock) != 2:
    raise ValueError("expected the two SM8650 revisions from the pinned archive")

with tempfile.TemporaryDirectory() as tmp:
    final = Path(tmp) / "android.dtb"
    for raw in args.raw:
        final.write_bytes(rename(raw.read_bytes(), {b"soc@0": b"soc", b"usb@a600000": b"dwc3@a600000"}))
        for tree, bus in ((raw, "soc@0"), (final, "soc")):
            buses = [n for n in get(tree, "-l", "/") if n.partition("@")[0] == "soc"]
            if buses != [bus]:
                raise ValueError(f"wrong root bus on {tree.name}")
            for reference in stock:
                check(tree, reference)

    def fixture(bus, ranges, *, other="", pinctrl="pinctrl@f100000"):
        prop = "" if ranges is None else f"gpio-reserved-ranges = <{ranges}>;"
        dts = "/dts-v1/;\n/ { " + bus + " { " + pinctrl + " { " + prop + " }; }; " + other + " };\n"
        subprocess.run(["dtc", "-q", "-I", "dts", "-O", "dtb", "-o", str(final)],
                       input=dts.encode(), check=True)
        return final

    cases = 0

    def reject(tree):
        global cases
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                check(tree, stock[0])
        except (ValueError, subprocess.CalledProcessError):
            cases += 1
            return
        raise AssertionError("incomplete GPIO coverage accepted")

    pins = sorted(set(int(v, 16) for v in get(stock[0], "-t", "x", "/soc/pinctrl@f000000",
                                             "qcom,gpios-reserved")))
    if pins != [8, 9, 10, 11, 36, 37, 38, 39, 42, 74]:
        raise ValueError("unexpected GPIO reference for pinned SM8650")
    full = "8 4 36 4 42 1 74 1"
    for bus, sibling in (("soc", "soc@0"), ("soc@0", "soc")):
        check(fixture(bus, full), stock[0])
        for missing in pins:
            reject(fixture(bus, " ".join(f"{n} 1" for n in pins if n != missing)))
        for broken in (None, "", full + " 10", full + " 1 0"):
            reject(fixture(bus, broken))
        reject(fixture(bus, full, pinctrl="pinctrl@f000000"))
        for name in (sibling, "soc@1"):
            reject(fixture(bus, full, other=name + " {};"))
    for bus in ("soc@1", "other"):
        reject(fixture(bus, full))
    print(f"PASS Armada GPIO: {2 * len(args.raw)} trees, {len(stock)} SM8650 references, {cases} negative cases")
