#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Replay both kmstest modes on a host without a GPU or DRM development headers."""
from pathlib import Path
import os
import re
import runpy
import shlex
import signal
import subprocess
import sys
import tempfile

tests = Path(__file__).resolve().parent
source = (tests.parent / "diag/kmstest.c").read_text(encoding="utf-8")
prefix = "KMS-TEST: COEXIST "
legacy = "KMS-TEST: PASSED: DRM events only. Check panel colours and motion by eye."


def verify(name, output, status, expected, stages):
    lines = output.splitlines()
    got = [line[len(prefix):] for line in lines if line.startswith(prefix)]
    assert status == expected and got == stages, (name, status, output)
    if name == "single":
        assert lines[-1] == legacy
    else:
        assert legacy not in lines
    assert ("PASSED" in output) == (expected == 0), (name, output)
    if "READY" in stages:
        assert lines.index(prefix + "READY") > next(i for i, l in enumerate(lines) if "final_y=300 " in l)
    if expected == 0:
        rounds = 1 if name == "single" else 2
        assert output.count("first_change_flip=2 last_change_flip=240 same_seq_time=0 ") == rounds
        assert output.count("240 flips in 2.40 s, vblank counter moved by 240") == rounds
        assert output.count("DRM intervals us n=239 ") == rounds
        assert output.count("SETCRTC returned") == 1
        if rounds == 2:
            assert lines[-1] == prefix + "PASSED"
            assert lines.index(prefix + "REVERSE") < next(i for i, l in enumerate(lines) if "final_y=60 " in l)


def run(name, status, stages):
    env = dict(os.environ, SCENARIO=name, HOUJI_QEMU_STDOUT_ONLY="1")
    argv = [str(exe)]
    if name != "single" and not name.startswith("b26"):
        argv.append("--wrong" if name == "usage" else "--coexist")
    result = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=10)
    assert not result.stderr, (name, result.stderr)
    verify(name, result.stdout, result.returncode, status, stages)
    return result.stdout


def live():
    # Real blocked signal and sigtimedwait on Linux. Deliver immediately
    # after reading READY to exercise the transition into the wait.
    import select
    import time
    env = dict(os.environ, SCENARIO="live", HOUJI_QEMU_STDOUT_ONLY="1")
    with subprocess.Popen([str(exe), "--coexist"], env=env, stdout=subprocess.PIPE) as p:
        try:
            output, end = b"", time.monotonic() + 5
            while (prefix + "READY").encode() not in output.splitlines():
                assert select.select([p.stdout], [], [], max(0, end - time.monotonic()))[0]
                part = os.read(p.stdout.fileno(), 8192)
                assert part
                output += part
            assert b"REVERSE" not in output and p.poll() is None
            p.send_signal(signal.SIGUSR1)
            output += p.communicate(timeout=5)[0]
            verify("live", output.decode(), p.returncode, 0, success)
        finally:
            if p.poll() is None:
                p.kill()
    print("PASS: Linux SIGUSR1 after READY")


with tempfile.TemporaryDirectory() as tmp:
    # Provide the fake system calls and data structures from kmstest-coexist.c.
    body = re.sub(r"^#include <[^>]+>$", "", source, flags=re.M)
    (Path(tmp) / "kmstest.inc").write_text(body, encoding="utf-8")
    exe = Path(tmp) / ("coexist.exe" if os.name == "nt" else "coexist")
    subprocess.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-O2",
                    "-Wall", "-Werror", "-I", tmp, str(tests / "kmstest-coexist.c"),
                    "-o", str(exe)], check=True)
    forward = ["FORWARD"]
    wait = forward + ["READY"]
    reverse = wait + ["REVERSE"]
    success = reverse + ["PASSED"]
    run("single", 0, [])
    run("usage", 2, [])
    run("normal", 0, success)
    run("interrupt", 0, success)
    run("early", 1, forward + ["unexpected pending signal or sigpending FAILED"])
    for name in ("timeout", "late-command", "interrupt-timeout"):
        run(name, 124, wait + ["WAIT TIMEOUT"])
    run("forward-timeout", 124, forward + ["FORWARD TIMEOUT"])
    assert "same_seq_time=0 " in run("bad-forward", 1, forward + ["FORWARD FAILED"])
    for name in ("reverse-timeout", "late-event"):
        run(name, 124, reverse + ["REVERSE TIMEOUT"])
    for name in ("stale-cookie", "rollback", "old-time", "bad-reverse"):
        run(name, 1, reverse + ["REVERSE FAILED"])
    print("PASS: 16 KMS cases, single/forward/reverse frames, wrap, stale events, wait and timeouts")
    signals = runpy.run_path(str(tests.parent / "diag/analyze.py"))["signals"]
    for name, low, high in (("b26", 8333, 8333), ("b26-jitter", 1333, 15333)):
        log = run(name, 1, [])
        assert "240 flips in 2.00 s, vblank counter moved by 241" in log
        assert ("event counters start=364 end=605 first_change_flip=2 last_change_flip=2 "
                f"same_seq_time=238 receipt_us n=239 min={low} p50=8333 p95=8333 max={high}") in log
        assert "DRM sequence first=364 last=365 delta 0=238 1=1 " in log
        assert "DRM intervals us n=1 mean=8310.0 " in log and "bad_time=238" in log
        assert log.endswith("DRM sequence or timestamp check FAILED\n")
        s = signals("HOUJI-SDE: display test START\n"
                    "HOUJI-SDE: upstream display driver released the hardware\n" + log)
        assert s["stage"] == "output_error" and s["visual"] == "unverified"
        assert s["trace_checks"] == ["invalid_cadence"] and s["cadence"]["bad_time"] == 238
    print("PASS: repeated event metadata fails with regular or jittery receipt times")
    if sys.platform.startswith("linux"):
        live()
