#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Replay opt-in DMA heap scanout with mock fds. No DRM headers or devices needed."""
import os
from pathlib import Path
import re
import runpy
import shlex
import subprocess
import tempfile

tests = Path(__file__).resolve().parent
source = (tests.parent / "diag/kmstest.c").read_text(encoding="utf-8")
cases = {
    "normal": "", "16k": "", "retry": "",
    "size": "expected 1200x2670", "page": "valid page size", "heap": "open qcom,system",
    "alloc": "allocate FAILED", "map": "mmap FAILED", "start": "SYNC START FAILED",
    "end": "SYNC END FAILED", "prime": "import PRIME FAILED", "fb": "add linear framebuffer FAILED",
    "modeset": "turn the panel on FAILED", "vblank": "read the vblank counter FAILED",
    "update-start": "SYNC START FAILED", "update-end": "SYNC END FAILED", "stuck": "SYNC START FAILED",
    "flip": "flip 0 FAILED", "timeout": "no event within 2 s", "events": "DRM sequence or timestamp check FAILED",
    "same-fd": "repeated allocation fd FAILED", "same-gem": "repeated PRIME handle FAILED",
    "same-fb": "repeated framebuffer FAILED", "exclusive": "usage: kmstest",
}
with tempfile.TemporaryDirectory() as tmp:
    body = re.sub(r"^#include <[^>]+>$", "", source, flags=re.M)
    (Path(tmp) / "kmstest.inc").write_text(body, encoding="utf-8")
    exe = Path(tmp) / ("dmabuf.exe" if os.name == "nt" else "dmabuf")
    cc = [*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-O2", "-Wall", "-Werror",
          "-I", tmp, str(tests / "kmstest-coexist.c")]
    subprocess.run([*cc, "-o", str(exe)], check=True)
    for case, failure in cases.items():
        cmd = [str(exe), "--dmabuf"]
        if case == "exclusive":
            cmd.append("--coexist")
        env = dict(os.environ, SCENARIO="dma-" + case, HOUJI_QEMU_STDOUT_ONLY="1")
        p = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=10)
        log = p.stdout
        want = {"exclusive": 2, "timeout": 124}.get(case, int(bool(failure)))
        assert not p.stderr and p.returncode == want, (case, p.returncode, p.stderr, log)
        assert "KMS-TEST: PASSED" not in log and "COEXIST" not in log
        assert "KMS-TEST: PRIME " not in log
        if failure:
            assert "PASSED" not in log and failure in log, (case, log)
        else:
            assert log.count("DMABUF allocate") == log.count("DMABUF import PRIME") == 2
            assert log.count("DMABUF add linear framebuffer") == 2
            assert "240 flips in 2.40 s, vblank counter moved by 240" in log
            assert "DMABUF CPU writes and DRM events only. No GPU rendering." in log
            assert log.splitlines()[-1] == "KMS-TEST: DMABUF PASSED"
    print(f"PASS: {len(cases)} DMA heap cases, XR24 pixels, CPU sync, event ordering and cleanup")

    virtual = exe.with_name("virtual" + exe.suffix)
    subprocess.run([*cc, "-DHOUJI_TEST_VKMS", "-o", str(virtual)], check=True)
    for binary, case, args, code, message in [
        (exe, "vkms", ["--dmabuf"], 1, "no msm_drm device FAILED"),
        (virtual, "normal", ["--dmabuf"], 1, "no vkms device FAILED"),
        (virtual, "vkms-dsi", ["--dmabuf"], 1, "no connected virtual output FAILED"),
        (virtual, "vkms-switch", ["--dmabuf"], 1, "no connected virtual output FAILED"),
        (virtual, "vkms", [], 2, "usage: kmstest --dmabuf"),
        (virtual, "vkms", ["--coexist"], 2, "usage: kmstest --dmabuf"),
        (virtual, "vkms", ["--coexist-prime"], 2, "usage: kmstest --dmabuf"),
        (exe, "normal", ["--coexist-prime", "--dmabuf"], 2, "usage: kmstest"),
        (exe, "normal", ["--coexist", "--coexist-prime"], 2, "usage: kmstest"),
        (exe, "normal", ["--coexist-prime", "--coexist-prime"], 2, "usage: kmstest"),
        (virtual, "vkms-rmfb", ["--dmabuf"], 1, "VKMS cleanup FAILED"),
        (virtual, "vkms", ["--dmabuf"], 0, "240 flips in 4.00 s"),
    ]:
        env = dict(os.environ, SCENARIO="dma-" + case, HOUJI_QEMU_STDOUT_ONLY="1")
        p = subprocess.run([str(binary), *args], env=env, text=True, capture_output=True, timeout=10)
        assert not p.stderr and p.returncode == code and message in p.stdout, (case, p)
        assert "KMS-TEST: PRIME " not in p.stdout and "COEXIST" not in p.stdout
        assert ("DMABUF PASSED" in p.stdout) == (code == 0)
        if code == 0:
            checks = runpy.run_path(str(tests.parents[1] / "houji-7.3/ci/check-vkms.py"))
            check = checks["check"]
            serial = p.stdout + "HOUJI-INIT: VKMS PRIME ok\n"
            assert check(serial)["intervals"] == 239
            for bad in (p.stdout, serial * 2, serial + "KMS-TEST: cleanup FAILED\n",
                        serial.replace("import PRIME", "skipped", 1),
                        serial.replace("1200x2670", "800x600", 1),
                        serial.replace("n=239", "n=238"),
                        serial.replace("final_y=2570", "final_y=60"),
                        serial.replace("moved by 240", "moved by 2")):
                try:
                    check(bad)
                except ValueError:
                    continue
                raise AssertionError("accepted invalid VKMS serial output")
            # The real atomic ioctls run twice under QEMU. Here only exercise
            # the serial validator, including a legacy success masking a failure.
            atomic = re.sub(r"KMS-TEST: \d+ set the virtual display mode",
                            "KMS-TEST: ATOMIC TEST_ONLY ok primary XR24 full frame\n"
                            "KMS-TEST: ATOMIC modeset complete, nonblocking flips with OUT_FENCE_PTR", serial)
            atomic = atomic.replace("KMS-TEST: VKMS CPU", "KMS-TEST: ATOMIC verified commits=240 "
                                    "sync_files=240 matching_events=240\nKMS-TEST: VKMS CPU")
            begin = "HOUJI-INIT: VKMS ATOMIC start\n"
            combined = serial + begin + atomic.replace("VKMS PRIME ok", "VKMS ATOMIC ok")
            assert all(s["intervals"] == 239 for s in checks["check_pair"](combined))
            for bad in (serial, serial + begin + serial, combined * 2,
                        combined.replace("matching_events=240", "matching_events=2400"),
                        combined.replace("sync_files=240", "sync_files=239"),
                        combined.replace("TEST_ONLY ok", "TEST_ONLY FAILED"),
                        combined.replace("VKMS ATOMIC ok", "missing"),
                        combined.replace("VKMS PRIME ok", "missing"),
                        combined.replace(begin, begin + "KMS-TEST: ATOMIC fence TIMEOUT\n")):
                try:
                    checks["check_pair"](bad)
                except ValueError:
                    continue
                raise AssertionError("accepted invalid combined VKMS log")
    print("PASS: VKMS only in CI, 1200x2670 at 60 Hz, cleanup before success")
