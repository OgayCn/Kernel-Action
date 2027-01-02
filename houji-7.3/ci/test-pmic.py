#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check all thermal sensor references and the PM8550 family alarm inputs."""
from pathlib import Path
import runpy
import struct
import sys

props = runpy.run_path(str(Path(__file__).with_name("rename-nodes.py")))["props"]
chips = {1: "pm8550", 2: "pm8550vs_c", 3: "pm8550vs_d", 4: "pm8550vs_e",
         6: "pm8550vs_g", 7: "pm8550b", 8: "pm8550ve"}
original = {0: "pmk8550_offset_ref", 1: "pmk8550_vref_1p25", 3: "pmk8550_die_temp",
            0x144: "cpu_therm", 0x146: "wifi_therm", 0x147: "pa_therm0",
            0x747: "usb_therm", 0x749: "charger_therm0", 0x74d: "quiet_therm"}


def cells(*args):
    return struct.pack(f">{len(args)}I", *args)


prime = b"/thermal-zones/cpu7-middle-thermal"
limit = prime+b"/trips/cpu7-passive"
binding = prime+b"/cooling-maps/map0"
x4 = b"/cpus/cpu@700"
ddr = b"/thermal-zones/ddr-thermal"
ddr_trip = ddr+b"/trips/ddr-passive"
ddr_map = ddr+b"/cooling-maps/map0"


def check_cpu_cooling(t, soc):
    for cpu, names in enumerate((("",), ("",), *(("top-", "bottom-"),)*5,
                                 ("top-", "middle-", "bottom-"))):
        for name in names:
            zone = f"/thermal-zones/cpu{cpu}-{name}thermal".encode()
            critical = zone + b"/trips/cpu%d-critical" % cpu
            assert t[critical][b"type"] == b"critical\0"
            assert t[critical][b"temperature"] == cells(110000)
            assert t[critical][b"hysteresis"] == cells(1000)
            assert t[critical].get(b"status", b"okay\0") == b"okay\0"
    sensor = soc + b"/thermal-sensor@c229000"
    assert t[sensor][b"reg"][:8] == cells(0, 0xc229000)
    assert t[prime][b"thermal-sensors"] == t[sensor][b"phandle"] + cells(2)
    assert t[prime][b"polling-delay-passive"] == cells(250)
    assert t[prime][b"polling-delay"] == cells(0)
    assert t[limit][b"type"] == b"passive\0"
    assert t[limit][b"temperature"] == cells(90000)
    assert t[limit][b"hysteresis"] == cells(5000)
    assert t[binding][b"trip"] == t[limit][b"phandle"]
    assert t[binding][b"cooling-device"] == t[x4][b"phandle"] + cells(1, 1)
    assert t[x4][b"#cooling-cells"] == cells(2)
    assert t[x4][b"compatible"] == b"arm,cortex-x4\0"
    epss = soc + b"/cpufreq@17d91000"
    domain = t[epss][b"phandle"] + cells(2)
    assert {p for p, node in t.items() if node.get(b"qcom,freq-domain") == domain} == {x4}
    assert t[ddr][b"thermal-sensors"] == t[sensor][b"phandle"] + cells(13)
    assert t[ddr][b"polling-delay-passive"] == cells(10)
    assert t[ddr][b"polling-delay"] == cells(0)
    for name, temp, hyst in ((b"passive", 90000, 5000), (b"hot", 110000, 1000), (b"critical", 115000, 0)):
        node = t[ddr + b"/trips/ddr-" + name]
        assert node[b"type"] == name + b"\0" and node[b"temperature"] == cells(temp)
        assert node[b"hysteresis"] == cells(hyst) and node.get(b"status", b"okay\0") == b"okay\0"
    assert t[ddr_map][b"trip"] == t[ddr_trip][b"phandle"]
    shared = [b"/cpus/cpu@%x00" % i for i in (2, 3, 4)]
    group = t[epss][b"phandle"] + cells(3)
    assert {p for p, node in t.items() if node.get(b"qcom,freq-domain") == group} == set(shared)
    assert all(t[p][b"#cooling-cells"] == cells(2) for p in shared)
    assert t[ddr_map][b"cooling-device"] == b"".join(
        t[p][b"phandle"] + cells(0xffffffff, 0xffffffff) for p in shared + [x4])
    for p in (limit, binding, x4, epss, ddr_trip, ddr_map, *shared):
        while p:
            assert t[p].get(b"status", b"okay\0") in (b"ok\0", b"okay\0")
            p = p.rsplit(b"/", 1)[0]


def validate(t, bus):
    check_cpu_cooling(t, bus.rsplit(b"/", 1)[0])
    handles = {a[b"phandle"]: n for n, a in t.items() if b"phandle" in a}
    assert len(handles) == sum(b"phandle" in a for a in t.values())

    def enabled(n):
        while n:
            assert t[n].get(b"status", b"okay\0") in (b"okay\0", b"ok\0"), n
            n = n.rsplit(b"/", 1)[0]

    zones = {}
    for n, a in t.items():
        if not n.startswith(b"/thermal-zones/") or b"thermal-sensors" not in a:
            continue
        enabled(n)
        link = a[b"thermal-sensors"]
        provider = handles[link[:4]]
        enabled(provider)
        assert t[provider][b"#thermal-sensor-cells"] == cells(len(link)//4 - 1)
        assert len(link) in (4, 8)
        zones[n] = provider
    assert len(zones) == 51
    adc = bus + b"/pmic@0/adc@9000"
    enabled(adc)
    assert t[adc][b"compatible"] == b"qcom,spmi-adc5-gen3\0"
    assert t[adc][b"#io-channel-cells"] == cells(1)
    assert b"interrupts" not in t[adc]
    assert t[adc][b"interrupts-extended"] == b"".join(
        t[bus][b"phandle"] + cells(0, irq, 1, 1) for irq in (0x90, 0x91))
    channels = {**original, **{sid*256+3: name+"_die_temp" for sid, name in chips.items()}}
    assert {n for n in t if n.startswith(adc+b"/")} == {adc+b"/channel@%x" % k for k in channels}
    for reg, label in channels.items():
        path = adc + b"/channel@%x" % reg
        enabled(path)
        assert t[path][b"reg"] == cells(reg)
        assert t[path][b"label"] == label.encode() + b"\0"
        assert t[path][b"qcom,pre-scaling"] == cells(1, 1)
        assert b"qcom,adc-tm" not in t[path]
        assert (b"qcom,ratiometric" in t[path]) == (reg in original and reg > 3)
    for sid, name in chips.items():
        pmic = bus + b"/pmic@%x" % sid
        node = pmic + b"/temp-alarm@a00"
        a = t[node]
        assert t[pmic][b"reg"] == cells(sid, 0)
        assert b"qcom,spmi-pmic" in t[pmic][b"compatible"].split(b"\0")
        assert a[b"compatible"] == b"qcom,spmi-temp-alarm\0" and a[b"reg"] == cells(0xa00)
        assert a[b"interrupts"] == cells(sid, 10, 0, 3)
        assert a[b"io-channel-names"] == b"thermal\0"
        assert a[b"io-channels"] == t[adc][b"phandle"] + cells(sid*256+3)
        zone = b"/thermal-zones/" + name.replace("_", "-").encode() + b"-thermal"
        assert zones[zone] == node and a[b"#thermal-sensor-cells"] == cells(0)
        trips = {(attrs[b"type"], attrs[b"temperature"], attrs[b"hysteresis"])
                 for k, attrs in t.items() if k.startswith(zone + b"/trips/")}
        assert trips == {(b"passive\0", cells(95000), cells(0)), (b"hot\0", cells(115000), cells(0))}
        if sid in (2, 3, 4, 6):
            assert t[pmic+b"/gpio@8800"][b"status"] == b"disabled\0"
            assert {k for k in t if k.startswith(pmic+b"/")} == {node, pmic+b"/gpio@8800"}


def test(path):
    t = props(path.read_bytes(), {})
    bus = (b"/soc" if b"/soc" in t else b"/soc@0") + b"/spmi@c400000"
    validate(t, bus)
    cases = [(prime, b"thermal-sensors", t[prime][b"thermal-sensors"][:4] + cells(3)),
             (prime, b"polling-delay-passive", cells(0)),
             (limit, b"temperature", cells(110000)),
             (limit, b"hysteresis", cells(0)),
             (limit, b"type", b"hot\0"),
             (binding, b"trip", cells(0)),
             (binding, b"cooling-device", t[x4][b"phandle"] + cells(0, 1)),
             (binding, b"cooling-device", t[b"/cpus/cpu@600"][b"phandle"] + cells(1, 1)),
             (b"/cpus/cpu@600", b"qcom,freq-domain", t[x4][b"qcom,freq-domain"]),
             (x4, b"status", b"disabled\0"),
             (ddr, b"thermal-sensors", t[prime][b"thermal-sensors"]),
             (ddr, b"polling-delay-passive", cells(0)),
             (ddr_trip, b"hysteresis", cells(0)),
             (ddr_map, b"trip", t[limit][b"phandle"]),
             (ddr_map, b"cooling-device", t[ddr_map][b"cooling-device"][:-12]),
             (ddr_map, b"cooling-device", t[ddr_map][b"cooling-device"][12:]),
             (ddr+b"/trips/ddr-critical", b"type", b"passive\0"),
             (prime+b"/trips/cpu7-critical", b"temperature", cells(115000))]
    for sid in chips:
        pmic = bus + b"/pmic@%x" % sid
        alarm = pmic + b"/temp-alarm@a00"
        cases.extend([(pmic, b"status", b"disabled\0"),
                      (alarm, b"interrupts", cells(sid, 10, 1, 3)),
                      (alarm, b"io-channels", t[alarm][b"io-channels"][:4] + cells(3)),
                      (bus + b"/pmic@0/adc@9000/channel@%x03" % sid, b"reg", cells(3))])
        if sid in (2, 3, 4, 6):
            cases.append((pmic + b"/gpio@8800", b"status", b"okay\0"))
    for node, key, value in cases:
        try:
            validate({**t, node: {**t[node], key: value}}, bus)
        except AssertionError:
            continue
        raise AssertionError((node, key))
    print(path.name, "PASS 51 thermal references, 7 PMIC alarms, 16 ADC inputs,",
          "15 critical CPU trips, prime and DDR frequency limits,", len(cases), "negative cases")


if __name__ == "__main__":
    assert len(sys.argv) > 1
    for name in sys.argv[1:]:
        test(Path(name))
