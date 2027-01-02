#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check the N3 LPASS clock supplier path without copying any nodes to virt."""
import struct
from pathlib import Path
import runpy

read = runpy.run_path(str(Path(__file__).resolve().parents[2]/"houji-7.3-sde/dts/n3-rgb.py"))["read"]
ADSP = "/remoteproc@6800000"
GPR = ADSP+"/glink-edge/gpr"
APM, PRM = GPR+"/service@1", GPR+"/service@2"
CLOCK = PRM+"/clock-controller"
LPI = "/pinctrl@6e80000"
ROUTE = {ADSP: ("qcom,sm8650-adsp-pas", "qcom_q6v5_pas"), GPR: ("qcom,gpr", "apr"),
         APM: ("qcom,q6apm", "snd_q6apm"), PRM: ("qcom,q6prm", "q6prm"),
         CLOCK: ("qcom,q6prm-lpass-clocks", "q6prm_clocks"),
         LPI: ("qcom,sm8650-lpass-lpi-pinctrl", None)}


def cell(n):
    return struct.pack(">I", n)


def check(tree, aliases):
    soc, = [n for n in ("/soc", "/soc@0") if n in tree]
    assert b"xiaomi,houji" in tree[""]["compatible"].split(b"\0")
    owners = {}
    for line in aliases:
        row = line.split()
        if row and row[0] == "alias" and row[1].startswith("of:N*T*C"):
            owners.setdefault(row[1].removeprefix("of:N*T*C"), []).append(row[2])
    for path, (compat, module) in ROUTE.items():
        node = soc+path
        assert tree[node]["compatible"] == compat.encode()+b"\0", path
        while node:
            assert tree[node].get("status", b"okay\0") in (b"ok\0", b"okay\0"), node
            node = node.rsplit("/", 1)[0]
        for key in (compat, compat+"C*"):
            assert owners.get(key, []) == ([module] if module else []), key
    gpr = tree[soc+GPR]
    assert gpr["qcom,domain"] == cell(2) and gpr["qcom,glink-channels"] == b"adsp_apps\0"
    for path, ident in [(APM, 1), (PRM, 2)]:
        assert tree[soc+path]["reg"] == cell(ident)
        assert tree[soc+path]["qcom,protection-domain"] == b"avs/audio\0msm/adsp/audio_pd\0"
    provider = tree[soc+CLOCK]
    assert provider["#clock-cells"] == cell(2)
    ph = provider["phandle"]
    assert len(ph) == 4 and ph not in (cell(0), cell(0xffffffff))
    assert [p for p, a in tree.items() if a.get("phandle") == ph] == [soc+CLOCK]
    pins = tree[soc+LPI]
    assert pins["clock-names"] == b"core\0audio\0"
    # LPASS_HW_MACRO_VOTE and LPASS_HW_DCODEC_VOTE with the uncoupled attribute.
    assert pins["clocks"] == ph+cell(102)+cell(1)+ph+cell(103)+cell(1)
    return soc


def audit(board, index):
    tree, _ = read(board)
    aliases = index.read_text().splitlines()
    soc = check(tree, aliases)
    pins = tree[soc+LPI]["clocks"]
    cases = [(n, "status", b"disabled\0") for n in [*ROUTE, ADSP+"/glink-edge"]]
    cases += [(GPR, "compatible", b"xiaomi,houji-gpr\0"), (GPR, "qcom,domain", cell(3)),
              (GPR, "qcom,glink-channels", b"other\0"), (APM, "reg", cell(2)),
              (PRM, "qcom,protection-domain", b"avs/audio\0"), (CLOCK, "#clock-cells", cell(1)),
              (CLOCK, "phandle", cell(0)), (LPI, "phandle", tree[soc+CLOCK]["phandle"]),
              (LPI, "clock-names", b"audio\0core\0"), (LPI, "clocks", pins[12:]+pins[:12])]
    cases += [(LPI, "clocks", pins[:i]+cell(0)+pins[i+4:]) for i in range(0, len(pins), 4)]
    for path, key, data in cases:
        node = soc+path
        try:
            check({**tree, node: {**tree[node], key: data}}, aliases)
        except AssertionError:
            continue
        raise AssertionError("accepted invalid "+node+" "+key)
    for bad in [aliases+["alias of:N*T*Cqcom,gpr gpr_dlkm"],
                [r for r in aliases if not r.endswith(" q6prm_clocks")]]:
        try:
            check(tree, bad)
        except AssertionError:
            continue
        raise AssertionError("accepted ambiguous or missing clock path")
    print("PASS N3 ADSP GPR APM PRM LPASS clock votes, negative cases", len(cases)+2, flush=True)


if __name__ == "__main__":
    import sys
    modules, *boards = map(Path, sys.argv[1:])
    index, = modules.glob("lib/modules/*/modules.alias")
    assert len(boards) == 2
    for dtb in boards:
        audit(dtb, index)
