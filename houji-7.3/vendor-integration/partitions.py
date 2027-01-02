#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Test a single signed build on two disposable read-only EROFS disks."""
from pathlib import Path
import json
import re
import runpy
import subprocess as sp
import sys
import tempfile

HERE = Path(__file__).resolve().parent
CHECK = runpy.run_path(str(HERE / "check.py"))
PHASE = runpy.run_path(str(HERE.parents[1] / "houji-7.3-sde/native/test-phases.py"))
ARCHIVE = PHASE["common"]["archive"]
SYSTEM = PHASE["SYSTEM"]
EARLY = PHASE["EARLY"]
TRANSPORT = {"virtio_pci", "virtio_blk"}
# Upstream board drivers whose roles do not duplicate the vendor audio set.
BOARD = set("""fastrpc hci_uart nxp_nci_i2c qcom_battmgr pci_pwrctrl_pwrseq coresight_funnel
               qcom_hv_haptics qcom_q6v5_pas ath12k_wifi7""".split())
BUS = {"bam_dma", "slimbus", "slim_qcom_ngd_ctrl"}
LPASS = {"apr", "q6prm", "snd_q6apm", "snd_q6dsp_common", "q6prm_clocks"}
GRAPHICS = {"msm_drm": "gabe499b28a74-dirty", "msm_kgsl": "g7f4e7b2763c0-dirty"}
BUILTIN = ["arm_smmu", "nvmem_qfprom", "socinfo"]
GOVERNORS = ["governor_msm_adreno_tz", "governor_gpubw_mon", "governor_msm_adreno_ro"]


def guest_dtb(cmd, dst):
    # Only this disposable virt machine gets the empty, disabled container.
    # Do not describe an MDSS, panel, GPU, interrupts or phone addresses.
    probe = cmd.copy()
    probe[probe.index("-machine") + 1] += ",dumpdtb=" + str(dst)
    sp.run(probe, check=True, stdin=sp.DEVNULL, timeout=30)
    assert sp.check_output(["fdtget", dst, "/", "compatible"], text=True).strip() == "linux,dummy-virt"
    node = "/houji-display-test"
    assert "houji-display-test" not in sp.check_output(["fdtget", "-l", dst, "/"], text=True).split()
    sp.run(["fdtput", "-c", dst, node], check=True)
    for key, val in (("status", "disabled"), ("compatible", "houji,sde-holder")):
        sp.run(["fdtput", "-t", "s", dst, node, key, val], check=True)
        assert sp.check_output(["fdtget", dst, node, key], text=True).strip() == val
    assert not sp.check_output(["fdtget", "-l", dst, node]).strip()


def resolve(roots, deps):
    return roots.union(*(deps[n] for n in roots))


def batch(first, names):
    assert first in names
    return [first, *sorted(names - {first})]


def layout(root, paths, deps, roots, system, prefix):
    names = resolve(set(roots), deps)
    assert names <= paths.keys() and set(roots) <= names
    local = names - system.keys()
    target = {n: Path(paths[n]).name for n in local}
    assert len(set(target.values())) == len(local)
    target.update(system)
    order = lambda n: (-len(deps[n]), n)
    rows = [target[n]+":"+"".join(" "+target[d] for d in sorted(deps[n], key=order)) for n in sorted(names)]
    files = {prefix + "/" + target[n]: (root/paths[n]).read_bytes() for n in sorted(local)}
    # A shared root (hci_uart) stays a module request. Only the dependency
    # index holds the absolute path to the single copy on the system disk.
    files[prefix + "/modules.load"] = ("\n".join(Path(target[n]).name for n in roots)).encode() + b"\n"
    files[prefix + "/modules.dep"] = "\n".join(rows).encode() + b"\n"
    for key in ("alias", "softdep"):
        files[prefix + "/modules." + key] = b""
    return files, {n: "/" + prefix + "/" + target[n] for n in local}


def create(td, name, files):
    fs = td / name
    for n, data in files.items():
        assert n.startswith(name + "/lib/modules/") and ".." not in Path(n).parts
        path = td / n
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    disk = td / (name + ".erofs")
    sp.run(["mkfs.erofs", "-T0", "-zlz4", disk, fs], check=True, stdout=sp.DEVNULL)
    return ["-drive", f"file={disk},format=raw,readonly=on,if=none,id={name}",
            "-device", f"virtio-blk-pci,drive={name},serial={name}"]


def softdeps(root, vendor):
    # Preserve optional requests. A missing Bluetooth audio transport is
    # reported separately and never treated as an operational audio path.
    rows = []
    missing = set()
    gpu = False
    for row in (root/"modules.softdep").read_text().splitlines():
        data = row.split("#")[0].split()
        if not data:
            continue
        assert len(data) >= 4 and data[0] == "softdep" and data[2] == "pre:", data
        client = data[1].replace("-", "_")
        assert client in vendor, data
        if client == "msm_kgsl":
            assert not gpu and data[3:] == BUILTIN + GOVERNORS, data
            built = {field.split(b".", 1)[0] for field in
                     (root/"modules.builtin.modinfo").read_bytes().split(b"\0")}
            assert all(name.encode() in built for name in BUILTIN)
            assert all(name.encode() not in built and name not in vendor for name in GOVERNORS)
            missing.update(GOVERNORS)
            rows.append(row)
            gpu = True
            print("KGSL built-in providers", BUILTIN, "vendor governors absent", GOVERNORS)
            continue
        assert len(data) == 4, data
        target = data[3].replace("-", "_")
        if target not in vendor:
            assert target in {"bt_fm_slim", "btfmcodec", "bt_fm_swr"}, target
            missing.add(target)
        rows.append(row)
    assert any("qcom_q6v5_pas" in line for line in rows) and gpu == ("msm_kgsl" in vendor)
    print("QEMU optional requests", len(rows), "unavailable", sorted(missing), flush=True)
    return ("\n".join(rows) + "\n").encode()


def main(kernel, installed, init, audio_dir, touch_dir, *graphics):
    assert len(graphics) in (0, 3)
    fixture = graphics[-1] if graphics else None
    graphics = graphics[:2]
    release = (kernel/"include/config/kernel.release").read_text().strip()
    assert release.startswith("7.3.6-android18-houji-4k-")
    root = installed / "lib/modules" / release
    paths, deps = CHECK["validate"](root, release.encode(), [kernel, audio_dir, touch_dir, *graphics])
    assert len(paths) == 309 + len(graphics)
    late = set(GRAPHICS) if graphics else set()
    assert set(paths) & GRAPHICS.keys() == late
    for name in sorted(late):
        path = root/paths[name]
        assert not deps[name] and path.name == name + ".ko"
        assert CHECK["AUDIO"]["info"](path, "scmversion") == GRAPHICS[name]
        print("PASS same-build graphics", name, GRAPHICS[name], flush=True)
    meta = json.loads((HERE.parent/"audio-vendor/sources.json").read_bytes())
    audio = set(CHECK["AUDIO"]["collect"](meta, root))
    touch = set(CHECK["TOUCH"]["collect"](root)) - {"houji_vm_panel"}
    assert len(audio) == 35 and len(touch) == 2 and "qcom_common" in audio
    assert BOARD <= (PHASE["drivers"]["OF"] | {n for _, n in PHASE["drivers"]["BUS"].values()})
    assert not (audio & touch or (audio | touch) & BOARD)
    roots = BOARD | audio | touch | BUS | late
    # Keep the original vendor-only audio control. In the combined run the
    # Google LPI controller needs the upstream GPR/PRM route on the N3 DT.
    assert not resolve(roots, deps) & LPASS
    if late:
        runpy.run_path(str(HERE/"lpass-clocks.py"))["audit"](
            graphics[0]/"sm8650-xiaomi-houji-kgsl-sde-rgb.dtb", root/"modules.alias")
        assert resolve({"q6prm_clocks"}, deps) == LPASS
        roots.add("q6prm_clocks")
    sys = resolve(SYSTEM, deps)
    disk = resolve(TRANSPORT, deps)
    vendor = resolve(roots, deps)
    assert vendor & LPASS == (LPASS if late else set())
    assert len(sys) == 59 and len(disk) == 4 and not (disk & (sys | vendor))
    assert sys & vendor == PHASE["SHARED"]
    assert not (vendor & {"houji_vm_panel", "sched_walt", "mi_schedule", "metis", "os_cpu_perf_actuator"})
    info = CHECK["AUDIO"]["info"]
    signers = {info(root/paths[n], "signer") for n in disk | sys | vendor}
    assert len(signers) == 1 and "" not in signers
    assert all(info(root/paths[n], "sig_hashalgo") == "sha256" for n in disk | sys | vendor)
    base = "lib/modules/" + release
    system, locations = layout(root, paths, deps, batch("kheaders", SYSTEM), {}, "system_dlkm/"+base)
    board, _ = layout(root, paths, deps, batch("fastrpc", roots), locations, "vendor_dlkm/lib/modules")
    if late:
        # Keep the same dependency index but make the driver order explicit.
        load = "vendor_dlkm/lib/modules/modules.load"
        board[load] = b"".join(line for line in board[load].splitlines(True)
                              if Path(line.decode().strip()).stem not in late)
        assert len(board[load].splitlines()) == len(roots - late)
        board["vendor_dlkm/lib/modules/graphics.load"] = b"msm_drm.ko\nmsm_kgsl.ko\n"
    board["vendor_dlkm/lib/modules/modules.softdep"] = softdeps(root, vendor)
    early, _ = layout(root, paths, deps, ["zsmalloc", "zram"], {}, base)
    drivers, _ = layout(root, paths, deps, ["virtio_pci", "virtio_blk"], {}, "transport")
    for n in EARLY:
        assert early[base+"/"+Path(paths[n]).name] == system[locations[n][1:]]
    tree = {p: None for p in ["proc", "sys", "dev", "lib", "lib/firmware", "lib/modules", base,
                              "transport", "vendor", "vendor/lib", "system_dlkm", "vendor_dlkm"]}
    tree.update({"init": init.read_bytes(), "dev/console": (5,1), "dev/null": (1,3),
                 "lib/firmware/regulatory.db": Path("/lib/firmware/regulatory.db").read_bytes(),
                 **early, **drivers})
    seen = {"early": EARLY, "system": disk | sys, "board": disk | sys | (vendor - late)}
    if late:
        assert not any(deps[n] & late for n in seen["board"])
        tree["expected-graphics"] = "\n".join(sorted(seen["board"] | late)) + "\n"
        test, = (fixture/"lib/modules"/release).rglob("houji_df_test.ko")
        assert info(test, "signer") in signers and info(test, "sig_hashalgo") == "sha256"
        assert info(test, "vermagic").split()[0] == release and not info(test, "depends")
        assert "houji_df_test" not in paths
        tree["df-test.ko"] = test.read_bytes()
    for stage, names in seen.items():
        tree["expected-"+stage] = "\n".join(sorted(names))+"\n"
    print(f"PASS topology: {len(sys)} system, {len(vendor-sys)} additional vendor, "
          f"{len(sys & vendor)} shared, plus {len(disk)} QEMU disk drivers", flush=True)
    with tempfile.TemporaryDirectory() as temp:
        td = Path(temp)
        disks = [create(td, "system_dlkm", system), create(td, "vendor_dlkm", board)]
        for cpu, alias, mode in ((c, a, m) for c, a in (("max", False), ("cortex-a76", True))
                                 for m in (("absent", "empty") if late else ("base",))):
            tree["use-alias"] = "yes" if alias else "no"
            tree["graphics-mode"] = mode
            rd = td / "test.gz"
            rd.write_bytes(ARCHIVE(tree))
            cmd = ["qemu-system-aarch64", "-no-user-config", "-nodefaults", "-display", "none",
                   "-monitor", "none", "-nic", "none", "-serial", "stdio", "-no-reboot", "-accel", "tcg",
                   "-machine", "virt,gic-version=3", "-cpu", cpu, "-smp", "4", "-m", "2G",
                   *disks[int(alias)], *disks[int(not alias)], "-kernel", kernel/"arch/arm64/boot/Image",
                   "-initrd", rd, "-append", "console=ttyAMA0 rdinit=/init panic=-1 loglevel=7"]
            if mode == "empty":
                dtb = td / (cpu + ".dtb")
                guest_dtb(cmd, dtb)
                cooling = runpy.run_path(str(HERE/"guest-cooling.py"))
                cooling["add_cooling"](dtb, graphics[0]/"sm8650-xiaomi-houji-kgsl-sde-rgb.dtb")
                cmd += ["-dtb", dtb]
            p = sp.run(cmd, stdin=sp.DEVNULL, stdout=sp.PIPE, stderr=sp.STDOUT, timeout=180)
            log = p.stdout.decode(errors="replace").replace("\r", "")
            fail = (r"Kernel panic|Internal error:|BUG:|WARNING:|Oops:|Call trace:|Unknown symbol|"
                    r"disagrees about version|module verification failed|already registered|"
                    r"duplicate filename|failed to load regulatory.db|PARTITION fail|CFI failure|"
                    r"HOUJI_(?:DF|COOL) fail|failed to update frequency from PM QoS|Couldn't update frequency transition")
            expected = [f"{key} live={len(value)}" for key, value in seen.items()]
            if mode == "empty":
                expected.append(f"graphics live={len(seen['board'] | late)}")
                expected.append(expected[-1])
            elif mode == "absent":
                expected.append("no-holder ENODEV")
                expected.append(f"board live={len(seen['board'])}")
            expected.append("PASS")
            marker = "HOUJI_DF PASS simple_ondemand opp=8 qos thermal early"
            zones = "HOUJI_COOL PASS zones=8 inactive=0 active=8 trips=24"
            steps = "HOUJI_COOL PASS step_wise samples=57 zones=8 overlap saturation recovery qos"
            if (p.returncode or re.search(fail, log) or "reboot: Power down" not in log
                    or log.count(steps) != (2 if mode == "empty" else 0)
                    or log.count(zones) != (2 if mode == "empty" else 0)
                    or log.count(marker) != (2 if mode == "empty" else 0)
                    or re.findall(r"PARTITION (.+)", log) != expected):
                print([s for s in log.splitlines() if re.search(fail, s) or "PARTITION" in s][:20])
                print(log[-2400:])
                raise RuntimeError(cpu + " module replay")
            if mode == "empty":
                print(cpu, marker, "x2 (synthetic counters, no GPU)", flush=True)
                print(cpu, zones, "x2 (synthetic sensors)", flush=True)
                print(cpu, steps, "x2 (simulated power levels)", flush=True)
            print(cpu, "read-only EROFS", "alias" if alias else "direct", mode, expected, flush=True)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
