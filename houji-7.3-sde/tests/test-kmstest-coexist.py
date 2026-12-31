#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Replay the single and two-pass KMS tests without DRM devices or headers."""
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
prepared = "KMS-TEST: PRIME two qcom,system framebuffers ready"
legacy = "KMS-TEST: PASSED: DRM events only. Check panel colours and motion by eye."


def verify(name, output, status, expected, stages):
    lines = output.splitlines()
    prime = name.startswith("prime-")
    got = [line[len(prefix):] for line in lines if line.startswith(prefix)]
    assert status == expected and got == stages, (name, status, output)
    assert "DMABUF PASSED" not in output
    assert lines.count(prepared) == int(prime and "XR24 pitch=" in output)
    if prime and stages:
        assert output.count("DMABUF allocate") == output.count("DMABUF import PRIME") == 2
        assert output.count("DMABUF add linear framebuffer") == 2
        i = lines.index(prepared)
        assert lines[i - 1].endswith(" DMABUF add linear framebuffer")
        assert lines[i + 1].startswith("KMS-TEST: XR24 pitch=4800,4800 ")
        assert i < lines.index(prefix + "FORWARD")
    if name == "single":
        assert lines[-1] == legacy
    else:
        assert legacy not in lines
    assert ("PASSED" in output) == (expected == 0), (name, output)
    if "READY" in stages:
        y = 2570 if prime else 300
        ready = lines.index(prefix + "READY")
        assert next(i for i, l in enumerate(lines) if f"final_y={y} " in l) < ready
        assert "DRM intervals us n=239 " in lines[ready - 1]
    if expected == 0:
        rounds = 1 if name == "single" else 2
        assert output.count("first_change_flip=2 last_change_flip=240 same_seq_time=0 ") == rounds
        assert output.count("240 flips in 2.40 s, vblank counter moved by 240") == rounds
        assert output.count("DRM intervals us n=239 ") == rounds
        assert output.count("SETCRTC returned") == 1
        assert ("DMABUF CPU writes and DRM events only. No GPU rendering." in output) == prime
        if rounds == 2:
            assert lines[-1] == prefix + "PASSED"
            assert lines.index(prefix + "REVERSE") < next(i for i, l in enumerate(lines) if "final_y=60 " in l)


def run(name, status, stages):
    env = dict(os.environ, SCENARIO=name, HOUJI_QEMU_STDOUT_ONLY="1")
    argv = [str(exe)]
    if name.startswith("prime-"):
        argv.append("--coexist-prime")
    elif name != "single" and not name.startswith("b26"):
        argv.append("--wrong" if name == "usage" else "--coexist")
    result = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=10)
    assert not result.stderr, (name, result.stderr)
    verify(name, result.stdout, result.returncode, status, stages)
    return result.stdout


def live(name, option):
    # Real blocked signal and sigtimedwait on Linux. Deliver immediately
    # after reading READY to exercise the transition into the wait.
    import select
    import time
    env = dict(os.environ, SCENARIO=name, HOUJI_QEMU_STDOUT_ONLY="1")
    with subprocess.Popen([str(exe), option], env=env, stdout=subprocess.PIPE) as p:
        try:
            output, end = b"", time.monotonic() + 5
            while (prefix + "READY").encode() not in output.splitlines():
                assert select.select([p.stdout], [], [], max(0, end - time.monotonic()))[0]
                part = os.read(p.stdout.fileno(), 8192)
                assert part
                output += part
            assert b"REVERSE" not in output and p.poll() is None
            stop = name.endswith("-stop")
            p.send_signal(signal.SIGUSR2 if stop else signal.SIGUSR1)
            output += p.communicate(timeout=5)[0]
            verify(name, output.decode(), p.returncode, 44 if stop else 0, held if stop else success)
        finally:
            if p.poll() is None:
                p.kill()
    print(f"PASS: Linux {name} after READY for {option}")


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
    held = wait + ["HOLD after supervisor FAILED"]
    reverse = wait + ["REVERSE"]
    success = reverse + ["PASSED"]
    run("single", 0, [])
    run("usage", 2, [])
    for mode in ("", "prime-"):
        run(mode + "normal", 0, success)
        run(mode + "interrupt", 0, success)
        run(mode + "early", 1, forward + ["unexpected pending signal or sigpending FAILED"])
        run(mode + "early-stop", 1, forward + ["unexpected pending signal or sigpending FAILED"])
        run(mode + "stop", 44, held)
        run(mode + "both", 44, held)
        for name in ("timeout", "late-command", "interrupt-timeout"):
            run(mode + name, 124, wait + ["WAIT TIMEOUT"])
        run(mode + "forward-timeout", 124, forward + ["FORWARD TIMEOUT"])
        assert "same_seq_time=0 " in run(mode + "bad-forward", 1, forward + ["FORWARD FAILED"])
        for name in ("reverse-timeout", "late-event"):
            run(mode + name, 124, reverse + ["REVERSE TIMEOUT"])
        for name in ("stale-cookie", "rollback", "counter-rollback", "old-time", "bad-reverse"):
            run(mode + name, 1, reverse + ["REVERSE FAILED"])
    print("PASS: dumb and PRIME forward/reverse frames, wrap, stale events, wait and timeouts")
    for name, error in (("dma-end", "SYNC END"), ("dma-prime", "import PRIME"),
                        ("dma-fb", "add linear framebuffer"), ("heap-close", "close heap")):
        log = run("prime-" + name, 1, [])
        assert prepared not in log and error + " FAILED" in log
    assert "SYNC START FAILED" in run("prime-reverse-start", 1, reverse + ["REVERSE FAILED"])
    assert "SYNC END FAILED" in run("prime-reverse-end", 1, reverse + ["REVERSE FAILED"])
    assert "remove framebuffer FAILED" in run("prime-cleanup", 124, wait + ["WAIT TIMEOUT"])
    print("PASS: PRIME preparation, CPU sync and cleanup failures")
    signals = runpy.run_path(str(tests.parent / "diag/analyze.py"))["signals"]
    for name, low, high in (("b26", 8333, 8333), ("b26-jitter", 1333, 15333)):
        log = run(name, 1, [])
        kept = subprocess.run([str(exe), "--hold-on-cadence-failure"], timeout=10,
                              env=dict(os.environ, SCENARIO=name, HOUJI_QEMU_STDOUT_ONLY="1"),
                              text=True, capture_output=True)
        assert kept.returncode == 43 and not kept.stderr, kept
        assert kept.stdout == log + "KMS-TEST: HOLD after cadence FAILED\n"
        assert "PASSED" not in kept.stdout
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
        live("live", "--coexist")
        live("prime-live", "--coexist-prime")
        live("live-stop", "--coexist")
        live("prime-live-stop", "--coexist-prime")
