#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the open N3 driver set in diskless QEMU, without phone files.

Use the board DTB only for host-side selection. QEMU keeps its own virt DTB:
this tests module insertion, not hardware binding, firmware or vendor services.
"""
import argparse
from pathlib import Path
import runpy
import shutil

here = Path(__file__).resolve().parent
joint = runpy.run_path(str(here/"test-closure.py"))
stage = joint["fragment"]["stage"]
check = stage["check"]
common = joint["common"]
read_tree = runpy.run_path(str(here.parent/"dts/n3-rgb.py"))["read"]
BASE = "vendor/lib/modules"
OF = set("""apr coresight_funnel fastrpc hci_uart nxp_nci_i2c pci_pwrctrl_pwrseq
q6apm_dai q6apm_lpass_dais q6prm q6prm_clocks qcom_hv_haptics qcom_q6v5_pas
snd_q6apm snd_soc_cs35l41_i2c snd_soc_lpass_rx_macro snd_soc_lpass_tx_macro
snd_soc_lpass_va_macro snd_soc_lpass_wsa_macro snd_soc_sc8280xp snd_soc_wcd939x
soundwire_qcom""".split())
# Non-OF buses use their own alias syntax. Require the active parent or endpoint.
BUS = {
    "pci17cb,1107": ("pci:v000017CBd00001107sv*sd*bc*sc*i*", "ath12k_wifi7"),
    "qcom,sm8650-pmic-glink": ("auxiliary:pmic_glink.power-supply", "qcom_battmgr"),
    "sdw20217010e00": ("sdw:m0217p010Ev*c*", "snd_soc_wcd939x_sdw"),
}


def compatible(t):
    result = set()
    for path, props in t.items():
        while path:
            if t[path].get("status", b"okay\0") not in (b"okay\0", b"ok\0"):
                break
            path = path.rsplit("/", 1)[0]
        else:
            result.update(props.get("compatible", b"").rstrip(b"\0").decode().split("\0"))
    return result - {""}


def select(active, aliases):
    matched = {(key, name) for key, name in aliases
               if key.startswith("of:N*T*C") and key[len("of:N*T*C"):] in active}
    found = {name for _, name in matched}
    if found != OF:
        raise ValueError(f"review N3 OF driver change: {sorted(found ^ OF)}")
    for device, pair in BUS.items():
        if device not in active or pair not in aliases:
            raise ValueError("missing N3 bus endpoint or alias: "+device)
        matched.add(pair)
    return matched


def canonical(path):
    return Path(path).stem.replace("-", "_")


def tree(build, modules, dtb, *, mobile=False):
    rel = (build/"release.txt").read_text().strip()
    root = modules/"lib/modules"/rel
    deps = check["index"](root, full=True)
    if any(line.split("#")[0].strip() for line in (root/"modules.softdep").read_text().splitlines()):
        raise ValueError("review new soft dependencies")
    aliases = [tuple(line.split()[1:]) for line in (root/"modules.alias").read_text().splitlines()
               if line.startswith("alias ")]
    nodes = read_tree(dtb)[0]
    matches = select(compatible(nodes), aliases)
    if mobile:
        for path in ("/soc/ipa@3f40000", "/soc/remoteproc@4080000"):
            if nodes[path].get("status") != b"disabled\0":
                raise ValueError("mobile fixture must not enable " + path)
        if nodes["/soc/ipa@3f40000"]["compatible"] != b"qcom,sm8650-ipa\0qcom,sm8550-ipa\0":
            raise ValueError("review IPA binding")
        extra = {("of:N*T*Cqcom,sm8550-ipa", "ipa"), ("rtnl-link-rmnet", "rmnet")}
        if not extra.issubset(aliases):
            raise ValueError("missing mobile aliases")
        matches.update(extra)
    roots = {name for key, name in matches}
    chosen = check["selected"](deps, roots)
    by_name = {canonical(path): path for path in chosen}
    if len(chosen) != len(by_name):
        raise ValueError("ambiguous module name")
    if len(chosen) != (51 if mobile else 49):
        raise ValueError("review N3 dependency count change")
    exports = {}
    for line in (build/"Module.symvers").read_bytes().splitlines():
        crc, symbol, *_ = line.split()
        if symbol in exports:
            raise ValueError("duplicate export")
        exports[symbol] = int(crc, 16)
    files = {"vendor": None, "vendor/lib": None, BASE: None}
    flat = []
    order = sorted(chosen, key=lambda path: (len(deps[path]), path))
    inserted = set()
    for path in order:
        if not deps[path] <= inserted:
            raise ValueError("invalid dependency order")
        inserted.add(path)
        check["verify"](root/path, rel.encode(), exports, verbose=False)
        blob = (root/path).read_bytes()
        info = check["sections"](blob)[b".modinfo"].split(b"\0")
        name = canonical(path)
        if ("name="+name).encode() not in info:
            raise ValueError("ELF name mismatch: "+name)
        for key, driver in matches:
            if driver == name and ("alias="+key).encode() not in info:
                raise ValueError("ELF alias mismatch: "+key)
        files[BASE+"/"+Path(path).name] = blob
        # libmodprobe inserts dependencies in reverse order.
        flat.append(Path(path).name + ":" + "".join(" "+Path(p).name for p in reversed(order) if p in deps[path]))
    files[BASE+"/modules.dep"] = ("\n".join(flat)+"\n").encode()
    files[BASE+"/modules.load"] = "".join(Path(p).name+"\n" for p in order if canonical(p) in roots).encode()
    files[BASE+"/modules.alias"] = "".join(f"alias {k} {v}\n" for k,v in aliases if v in by_name).encode()
    files[BASE+"/modules.softdep"] = files[BASE+"/modules.blocklist"] = b""
    haptic = check["selected"](deps, ["qcom_hv_haptics"])
    print(f"PASS N3 {len(OF)} OF drivers + {len(BUS)} bus matches, mobile fixture={mobile}, {len(chosen)} modules with dependencies")
    return files, sorted(by_name), sorted(map(canonical, haptic))


INIT = """#!/houji/bin/busybox sh
export PATH=/houji/bin
exec </dev/null >/dev/console 2>&1
/houji/bin/busybox --install -s /houji/bin || exit 1
set -eu
mount -t proc proc /proc
mount -t sysfs sys /sys
grep -q linux,dummy-virt /sys/firmware/devicetree/base/compatible
[ -r /proc/modules ] && [ -z "$(cat /proc/modules)" ] || exit 1
rc=0
/fixture-listed --MODE || rc=$?
echo "GUEST_RC=$rc"
cut -d' ' -f1 /proc/modules | sort | while read -r name; do
    [ "$(cat /sys/module/$name/initstate)" = live ] || exit 1
    echo "LIVE=$name"
done
echo END_DRIVERS
poweroff -f
"""


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("kernel", "ramdisk", "module-tree", "client", "dtb"):
        p.add_argument("--"+key, type=Path, required=True)
    p.add_argument("--qemu", type=Path, default=shutil.which("qemu-system-aarch64"))
    args = p.parse_args()
    if not args.qemu:
        p.error("QEMU missing")
    joint["fragment"]["validate"](args.kernel)
    files, drivers, haptics = tree(args.kernel.parent, args.module_tree, args.dtb)
    files.update({"houji": None, "houji/bin": None,
                  "fixture-listed": joint["fragment"]["arm64_static"](args.client.read_bytes()),
                  "houji/bin/busybox": common["busybox"](args.ramdisk),
                  "dev": None, "dev/null": (1, 3), "dev/console": (5, 1), "sys": None, "proc": None})
    for mode, expected in (("drivers", drivers), ("haptics", haptics), ("no-alias", [])):
        if mode == "no-alias":
            files[BASE+"/modules.alias"] = b""
        files["init"] = INIT.replace("MODE", "drivers" if mode == "drivers" else "haptics")
        raw = common["archive"](files, executables=("init","houji/bin/busybox","fixture-listed"))
        label = "listed" if mode == "drivers" else "alias"
        markers = [f"AOSP17 {label}={int(bool(expected))} inserted={len(expected)}",
                   f"GUEST_RC={int(not expected)}", *["LIVE="+name for name in expected], "END_DRIVERS"]
        joint["run"](args, f"AOSP17 N3 {mode} live={len(expected)}", raw, markers,
                     entry="/init", observed_prefix="LIVE=")


if __name__ == "__main__":
    main()
