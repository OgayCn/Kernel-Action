#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise both real signal waits in the combined client with synthetic DRM and KGSL."""
import os
from pathlib import Path
import re
import runpy
import shlex
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
DIAG = HERE.parent / "diag"
TESTS = HERE.parent / "tests"
SAMPLE = runpy.run_path(str(HERE / "test-sample-progress.py"))


def function(file, name):
    src = (DIAG / file).read_text(encoding="utf-8")
    blocks = re.findall(rf"^{name}\(\) \{{\n.*?^\}}$", src, re.S | re.M)
    assert len(blocks) == 1, (file, name)
    return blocks[0]


def build():
    cc = shlex.split(os.environ.get("TEST_AARCH64_CC", "aarch64-linux-gnu-gcc"))
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        exe = root / "kmstest"
        env = dict(os.environ, ZIG_LOCAL_CACHE_DIR=str(root / "cache"),
                   ZIG_GLOBAL_CACHE_DIR=str(root / "global"), TMPDIR=tmp)
        # Prefer the target sysroot. Some distributions instead ship the
        # architecture-independent DRM UAPI in libdrm-dev. Never add the
        # entire host include tree to an AArch64 cross compile.
        drm = Path("/usr/include/libdrm")
        if (drm / "drm.h").is_file():
            dest = root / "compat" / "drm"
            dest.mkdir(parents=True)
            for name in ("drm.h", "drm_mode.h", "drm_fourcc.h"):
                shutil.copyfile(drm / name, dest / name)
            cc += ["-idirafter", str(dest.parent)]
        subprocess.run([*cc, "-static", "-O2", "-Wall", "-Werror", str(TESTS / "private-client.c"),
                        "-o", str(exe)], env=env, check=True, timeout=240)
        data = exe.read_bytes()
        assert data[:4] == b"\x7fELF" and data[18:20] == b"\xb7\0", "need AArch64 TEST_AARCH64_CC"
        return data


def guest(binary, _):
    # Run the real waits, series checks and RD_PTR parser. Simulate only
    # the GPU result and the input to dmesg inside this disposable guest.
    parts = [function("display.sh", "display_rd_ok")]
    for f in ("coexist_wait", "coexist_series", "coexist_resume", "coexist_hold_failure", "coexist_rounds"):
        parts.append(function("coexist.sh", f))
    files = {"bin": None, "dev": None, "dev/console": (5, 1), "dev/null": (1, 3), "proc": None,
             "init": (TESTS / "private-guest.sh").read_text(encoding="utf-8"),
             "kmstest": build(),
             "bin/busybox": binary,
             "private.sh": (DIAG / "private.sh").read_text(encoding="utf-8"),
             "sample-progress.sh": (HERE / "sample-progress.sh").read_text(encoding="utf-8"),
             "rounds.sh": "\n".join(parts) + "\n"}
    for path, val in {**SAMPLE["BASE"], **SAMPLE["state"](1)}.items():
        path = path.replace("card12", "card0").replace("/dri/12/", "/dri/0/")
        for m in re.finditer("/", path):
            files.setdefault(path[:m.start()], None)
        files[path] = val.replace("226:12", "226:0")
    return SAMPLE["common"]["archive"](files)


def check(log):
    assert "FINISHED" in log and not re.search("Assertion|Kernel panic|Oops:|BUG:|WARNING:|HANG |awk:|sh:", log), log[-2300:]
    results = []
    for case, rc in (("normal", 0), ("stop", 1)):
        a, b = f"BEGIN {case}\n", f"END {case} {rc}\n"
        assert log.count(a) == log.count(b) == 1, log[-2000:]
        fragment = log.split(a)[1].split(b)[0]
        rows = [l for l in fragment.splitlines() if l.startswith("HOUJI-CMD:")]
        ordered = [
            "KMS-TEST: COEXIST READY",
            "HOUJI-SDE: coexist forward complete",
            "E2E signal=1 USR1 events=240 extra=0 closes=240",
            "KMS-TEST: COEXIST REVERSE",
            "KMS-TEST: ATOMIC verified commits=480 sync_files=480 matching_events=480",
            "KMS-TEST: PRIVATE READY",
        ]
        if rc == 0:
            ordered += ["HOUJI-SDE: private baseline ready",
                        "E2E signal=2 USR1 events=480 extra=0 closes=480",
                        "KMS-TEST: PRIVATE BEGIN release retire",
                        "E2E final standard=480 events=480 extra=240 closes=960 vblanks=4 writes=722",
                        "KMS-TEST: PRIVATE verified commits=240 pairs=240 elapsed_us=",
                        "KMS-TEST: COEXIST PASSED",
                        "HOUJI-CMD: sample=1", "HOUJI-CMD: sample=2",
                        "HOUJI-SDE: private endpoints recorded", "HOUJI-SDE: coexist reverse complete"]
            assert "FAILED" not in fragment and "TIMEOUT" not in fragment
            assert len(rows) == 2 and "\n".join(rows) in fragment
            data = SAMPLE["analyze"]("\n".join(rows))
            assert data["status"] == "matching_progress_with_irqs", data
            assert data["delta"]["start"] == data["delta"]["changed"] == 240
            elapsed = int(re.search("elapsed_us=([0-9]+)", fragment)[1]) // 1000
            assert 0 < elapsed <= 8000 and data["elapsed_ms"] + 10 >= elapsed
            results.append(f"480 + 240 updates, 960 closes, window_ms={data['elapsed_ms']} client_ms={elapsed}")
        else:
            assert "HOUJI-SDE: private baseline FAILED" in fragment
            assert not rows and all(x not in fragment for x in ("PRIVATE BEGIN", "PRIVATE verified",
                        "COEXIST PASSED", "private baseline ready", "E2E final"))
            ordered += ["E2E signal=2 USR2 events=480 extra=0 closes=480", "KMS-TEST: PRIVATE FAILED"]
            results.append("pending baseline, SIGUSR2, 0 private commits, no samples")
        ordered += ["E2E held", "E2E reaped 143"]
        for key in ordered:
            assert fragment.count(key) == 1, (case, key, fragment[-1600:])
        positions = [fragment.index(k) for k in ordered]
        assert positions == sorted(positions), (case, positions)
    print("PASS private client and BusyBox", *results, sep=" / ")


if __name__ == "__main__":
    SAMPLE["common"]["run"](__doc__, guest, lambda _: None, check)
