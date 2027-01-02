#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise write protection on newly generated QEMU UFS disks only."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import runpy
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
native = HERE.parents[2]/"houji-7.3-sde/native"
common = runpy.run_path(str(native/"test-handoff.py"))
validate = runpy.run_path(str(native/"fragment.py"))["validate"]


def require(ok, why):
    if not ok:
        raise ValueError(why)


def verify(log, overlay, queues):
    rows = re.findall(r"MCQ configured, nr_queues=(\d+), io_queues=(\d+), read_queue=(\d+), "
                      r"poll_queues=(\d+), queue_depth=(\d+)", log)
    if queues:
        require(len(rows) == 1 and rows[0][:4] == (str(queues), str(queues-1), "0", "1")
                and int(rows[0][4]) > 0, "expected MCQ configuration")
    else:
        require(not rows, "unexpected MCQ")
    require(log.splitlines().count(f"WP HCTX {queues or 1}") == 1, "block hardware queues")
    markers = (["disk looks writable", "range had data", "blank range hidden", "mixed read correct",
                "write inside blank range", "filesystem survives remount", "discard refused"] if overlay
               else ["disk is read-only", "raw write rejected", "read ok"])
    for marker in ["discard disabled before IO and after rescan", *markers, "done"]:
        require(log.splitlines().count("WP-TEST: "+marker) == 1, "missing or duplicate "+marker)
    require(not re.search(r"Kernel panic|WARNING:|Oops:|BUG:|Call trace:|CFI failure|I/O error|"
                          r"MCQ mode is disabled|critical target error|Issue discard.*failed", log),
            "guest fault")


def run(args, cpu, overlay, queues, rd):
    with tempfile.TemporaryDirectory() as temp:
        tmp = Path(temp)
        (tmp/"init.gz").write_bytes(rd)
        disk = tmp/"fresh.raw"
        disk.write_bytes(os.urandom(64 << 20))
        before = hashlib.sha256(disk.read_bytes()).digest()
        device = "ufs,id=ufs0,serial=citest"
        if queues:
            device += ",mcq=on,mcq-maxq=" + ("8" if queues == 3 else "2")
        extra = " ufshcd_core.houji_overlay=1" if overlay else ""
        cmd = [args.qemu.resolve(), "-no-user-config", "-nodefaults", "-display", "none", "-nic", "none",
               "-monitor", "none", "-serial", "stdio", "-no-reboot", "-machine", "virt,gic-version=3",
               "-accel", "tcg", "-cpu", cpu, "-smp", "2", "-m", "2G", "-device", device,
               "-drive", "file=fresh.raw,format=raw,if=none,id=d0", "-device", "ufs-lu,drive=d0,bus=ufs0,lun=0",
               "-kernel", args.kernel.resolve(), "-initrd", "init.gz",
               "-append", "console=ttyAMA0 rdinit=/init panic=-1 loglevel=4"+extra]
        p = subprocess.run(cmd, cwd=tmp, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=180, env=dict(os.environ, HOME=temp,
                           USERPROFILE=temp, TEMP=temp, TMP=temp),
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        log = p.stdout.decode(errors="replace").replace("\r", "")
        require(hashlib.sha256(disk.read_bytes()).digest() == before, "temporary disk changed")
        try:
            require(not p.returncode, "QEMU error")
            verify(log, overlay, queues)
        except ValueError:
            print(log[-1300:])
            raise
        print("PASS", cpu, "MCQ" if queues else "legacy", queues or 1,
              "overlay" if overlay else "reject", "unchanged disk", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for key in ("kernel", "ramdisk", "client", "qemu"):
        ap.add_argument("--"+key, type=Path, required=True)
    args = ap.parse_args()
    validate(args.kernel)
    source = (HERE/"init").read_text()
    anchor = "provision=/sys/class/scsi_disk"
    require(source.count(anchor) == 1 and source.startswith("#!/bin/sh\n"), "review existing WP tests")
    init = source.replace("#!/bin/sh", "#!/bin/busybox sh", 1).replace(anchor, """\
dmesg | grep 'MCQ configured, nr_queues=' || :
set -- /sys/block/sda/mq/[0-9]*
[ -d "$1" ] || stop "missing hardware contexts"
echo "WP HCTX $#"
"""+anchor)
    files = {"init": init, "bin": None, "bin/busybox": common["busybox"](args.ramdisk),
             "bin/wptest": args.client.read_bytes(), "dev": None, "dev/null": (1, 3), "dev/console": (5, 1)}
    rd = common["archive"](files, executables=("init", "bin/busybox", "bin/wptest"))
    for cpu in ("max", "cortex-a76"):
        for queues in (3, 2, 0):
            for overlay in (False, True):
                run(args, cpu, overlay, queues, rd)


if __name__ == "__main__":
    main()
