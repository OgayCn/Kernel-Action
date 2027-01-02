#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise successive early, system and board module sets in diskless QEMU.

Only 7.3.6 build products. No device images, init scripts or HAL services.
The loader is restarted between lists. Verify actual kernel state after each.
"""
import argparse
from pathlib import Path
import runpy
import shutil

here = Path(__file__).resolve().parent
drivers = runpy.run_path(str(here/"test-drivers.py"))
joint, common, stage = (drivers[k] for k in ("joint", "common", "stage"))
check, canonical, vendor = drivers["check"], drivers["canonical"], drivers["BASE"]

# Current upstream names. TIPC_DIAG builds tipc_diag.ko in 7.3. ARC4
# and rfkill are built in. Do not request a MediaTek hypervisor on SM8650.
SYSTEM = set("""6lowpan 8021q aqc111 asix ax88179_178a bluetooth bsd_comp btbcm btqca btsdio
can can_bcm can_dev can_gw can_raw cdc_acm cdc_eem cdc_ether cdc_ncm ftdi_sio hci_uart hidp
ieee802154 ieee802154_6lowpan ieee802154_socket kheaders l2tp_core l2tp_ppp mii mac802154 nfc
nhc_dest nhc_fragment nhc_hop nhc_ipv6 nhc_mobility nhc_routing nhc_udp ppp_deflate ppp_generic
ppp_mppe pppox pptp r8152 r8153_ecm rfcomm rtl8150 slcan slhc tipc tipc_diag usbnet usbserial
vcan wwan zram zsmalloc""".split())
SHARED = {"btbcm", "btqca", "hci_uart", "bluetooth", "nfc"}
EARLY = {"zram", "zsmalloc"}


def prepare(build, modules, dtb, *, mobile=False):
    rel = (build/"release.txt").read_text().strip()
    root = modules/"lib/modules"/rel
    files = stage["modules"](build, root)
    board, devices, _ = drivers["tree"](build, modules, dtb, mobile=mobile)
    config = set((build/"kernel.config").read_text().splitlines())
    if not {"CONFIG_RFKILL=y", "CONFIG_CRYPTO_LIB_ARC4=y", "CONFIG_TIPC_DIAG=m"} <= config:
        raise ValueError("review system driver configuration")
    deps = check["index"](root, full=True)
    sys = check["selected"](deps, SYSTEM)
    names = set(map(canonical, sys))
    if names != SYSTEM | {"gnss", "crc_ccitt"} or len(names) != len(sys) or len(sys) != 59:
        raise ValueError("review system hard dependencies")
    if names & set(devices) != SHARED:
        raise ValueError("review system/board split")
    base = "system_dlkm/lib/modules/"+rel
    for name in ("system_dlkm", "system_dlkm/lib", "system_dlkm/lib/modules", base):
        files[name] = None
    exports = {row.split()[1]: int(row.split()[0],16) for row in (build/"Module.symvers").read_bytes().splitlines()}
    shared = {}
    rows = []
    for path in sorted(sys):
        check["verify"](root/path, rel.encode(), exports, verbose=False)
        body = (root/path).read_bytes()
        for folder in reversed(Path(path).parents):
            if folder != Path("."):
                files[base+"/"+folder.as_posix()] = None
        files[base+"/"+path] = body
        if canonical(path) in EARLY and files["lib/modules/"+rel+"/"+Path(path).name] != body:
            raise ValueError("early module mismatch")
        if canonical(path) in SHARED:
            leaf = Path(path).name
            if board.pop(vendor+"/"+leaf) != body:
                raise ValueError("shared module mismatch")
            shared[leaf] = "/"+base+"/"+path
        order = sorted(deps[path], key=lambda p: (-len(deps[p]),p))
        rows.append(path+":"+"".join(" "+d for d in order))
    files[base+"/modules.dep"] = ("\n".join(rows)+"\n").encode()
    # Keep the full directory-relative names used by the system module index.
    first, = [p for p in sys if canonical(p) == "kheaders"]
    load = [first]+sorted(p for p in sys if p != first and canonical(p) in SYSTEM)
    files[base+"/modules.load"] = ("\n".join(load)+"\n").encode()
    for key in ("softdep", "blocklist", "alias"):
        files[base+"/modules."+key] = b""
    # A fresh libmodprobe needs index rows even when another process has
    # already loaded the providers. Resolve each to the one system file.
    links = []
    for line in board[vendor+"/modules.dep"].decode().splitlines():
        module, providers = line.split(":")
        links.append(shared.get(module,module)+":"+"".join(" "+shared.get(d,d) for d in providers.split()))
    board[vendor+"/modules.dep"] = ("\n".join(links)+"\n").encode()
    files.update(board)
    return files, base, names, names | set(devices)


INIT = r"""#!/houji/bin/busybox sh
export PATH=/houji/bin LC_ALL=C
exec </dev/null >/dev/console 2>&1
/houji/bin/busybox --install -s /houji/bin || exit 1
set -eu
mount -t proc proc /proc
mount -t sysfs sys /sys
grep -q linux,dummy-virt /sys/firmware/devicetree/base/compatible
[ -r /proc/modules ] && [ -z "$(cat /proc/modules)" ] || exit 1
mount -t tracefs tracefs /sys/kernel/tracing
trace=/sys/kernel/tracing
echo 1 > "$trace/events/module/module_load/enable"
echo 1 > "$trace/tracing_on"
series() {
    local tag=$1 path=$2 item n=0 pids= pid count sum=0
    # First request is synchronous. Each remaining request gets its own
    # process and module index. Unlike a best-effort script, check all exits.
    while read -r item; do
        n=$((n+1))
        if [ "$n" = 1 ]; then
            /fixture-listed "--$tag" "$item" >/dev/count.1 2>/dev/null || return 1
        else
            /fixture-listed "--$tag" "$item" >"/dev/count.$n" 2>/dev/null &
            pids="$pids $!"
        fi
    done < "$path/modules.load"
    for pid in $pids; do wait "$pid" || return 1; done
    while [ "$n" -gt 0 ]; do
        read -r count <"/dev/count.$n" || return 1
        case "$count" in ''|*[!0-9]*) return 1;; esac
        sum=$((sum+count))
        n=$((n-1))
    done
    # idempotent_init_module() shares one result between simultaneous
    # finit_module callers for the same inode. Their counts can overlap.
    echo "parallel $tag successful calls=$sum"
    [ "$sum" -ge "$minimum" ] || return 1
    echo "AOSP17 parallel=1"
}
run() {
    local tag=$1 rc=0
    shift
    if [ PARALLEL = yes ] && [ "$tag" != early ]; then
        case "$tag" in
            system) minimum=57; series system "/system_dlkm/lib/modules/$(uname -r)" || rc=$?;;
            board) minimum=44; series drivers /vendor/lib/modules || rc=$?;;
        esac
    else
        /fixture-listed "$@" || rc=$?
    fi
    echo "RC=$tag:$rc"
    awk '{for(i=1;i<NF;i++) if ($i=="module_load:") print $(i+1)}' "$trace/trace" | sort >/dev/events
    cut -d' ' -f1 /proc/modules | sort >/dev/resident
    if ! cmp -s /dev/events /dev/resident; then
        head -n 12 "$trace/trace"
        echo "EVENT_MISMATCH $tag"
        poweroff -f
        exit 1
    fi
    echo "EVENTS=$tag:$(wc -l </dev/events)"
    cut -d' ' -f1 /proc/modules | sort | while read -r name; do
        [ "$(cat /sys/module/$name/initstate)" = live ] || exit 1
        echo "LIVE=$tag:$name"
    done
    [ "$rc" = 0 ] || { echo END_PHASES; poweroff -f; exit 1; }
}
run early
run system --system
run board --drivers
echo END_PHASES
poweroff -f
"""


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("kernel", "ramdisk", "module-tree", "client", "dtb"):
        p.add_argument("--"+key, type=Path, required=True)
    p.add_argument("--rmnet", type=Path)
    p.add_argument("--qemu", type=Path, default=shutil.which("qemu-system-aarch64"))
    args = p.parse_args()
    if not args.qemu:
        p.error("QEMU missing")
    joint["fragment"]["validate"](args.kernel)
    files, base, system, all_names = prepare(args.kernel.parent, args.module_tree, args.dtb)
    files.update({"init": INIT, "houji": None, "houji/bin": None,
                  "fixture-listed": joint["fragment"]["arm64_static"](args.client.read_bytes()),
                  "houji/bin/busybox": common["busybox"](args.ramdisk),
                  "dev": None, "dev/null": (1, 3), "dev/console": (5, 1), "sys": None, "proc": None})

    def phase(tag, seen, before, ok=True, parallel=False):
        result = f"AOSP17 listed={int(ok)} inserted={len(seen)-before}"
        if parallel:
            result = "AOSP17 parallel=1"
        return [result, f"RC={tag}:{int(not ok)}", f"EVENTS={tag}:{len(seen)}",
                *[f"LIVE={tag}:{name}" for name in sorted(seen)]]

    for case in ("all", "parallel", "unavailable first system module"):
        files["init"] = INIT.replace("PARALLEL", "yes" if case == "parallel" else "no")
        markers = phase("early", EARLY, 0)
        if case in ("all", "parallel"):
            markers += phase("system", system, len(EARLY), parallel=case=="parallel")
            markers += phase("board", all_names, len(system), parallel=case=="parallel")
        else:
            files[base+"/modules.load"] = b"absent-first.ko\n"+files[base+"/modules.load"]
            markers += phase("system", EARLY, len(EARLY), False)
        raw = common["archive"](files, executables=("init","houji/bin/busybox","fixture-listed"))
        joint["run"](args, "AOSP17 early/system/board "+case, raw, markers+["END_PHASES"],
                     entry="/init", observed_prefix="LIVE=")
    print("PASS exact module_load events and live modules: 2 -> 59 -> 103, failure stays at 2")
    if args.rmnet:
        extra, _, same, expanded = prepare(args.kernel.parent, args.module_tree, args.dtb, mobile=True)
        if same != system or expanded != all_names | {"rmnet", "ipa"} or len(expanded) != 105:
            raise ValueError("unexpected mobile dependency change")
        files.update(extra)  # includes clean system list after the negative test
        files["rmnet-test"] = joint["fragment"]["arm64_static"](args.rmnet.read_bytes())
        files["init"] = INIT.replace("PARALLEL", "no").replace("run board --drivers", """run board --drivers
[ -d /sys/bus/platform/drivers/ipa ] || exit 1
/rmnet-test
/rmnet-test
[ ! -e /sys/class/net/ci_parent ] && [ ! -e /sys/class/net/ci_mux1 ] && [ ! -e /sys/class/net/ci_mux2 ] || exit 1""")
        markers = phase("early", EARLY, 0) + phase("system", system, len(EARLY))
        markers += phase("board", expanded, len(system))
        markers += ["MOBILE mux=2 reuse=1 cleanup=ok"] * 2 + ["END_PHASES"]
        raw = common["archive"](files, executables=("init","houji/bin/busybox","fixture-listed","rmnet-test"))
        for cpu in ("max", "cortex-a76"):
            joint["run"](args, f"AOSP17 {cpu} 2 -> 59 -> 105, IPA registered, RMNET mux x2", raw,
                         markers, entry="/init", observed_prefix="LIVE=", cpu=cpu)


if __name__ == "__main__":
    main()
