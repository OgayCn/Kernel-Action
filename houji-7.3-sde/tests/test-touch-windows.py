#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the actual shell parser against synthetic debugfs counters only."""
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile

diag = Path(__file__).resolve().parents[1] / "diag"
shell = Path(os.environ["ProgramFiles"]) / "Git/bin/bash.exe" if os.name == "nt" else shutil.which("sh")
source = (diag / "touch.sh").read_text(encoding="utf-8")
assert "/dev/input" not in source and "raw_frame" not in source and "/dev/houji-touch-raw" not in source
assert ">/sys" not in source and source.count("/sys/") == 2
analyze = runpy.run_path(str(diag / "analyze.py"))
keys = ("irq c0 c0_1564 native_11 other message_errors parse_errors empty inactive active "
        "multi pressed released forced").split()


def snap(t, raw, native=0, active=0, multi=0, down=0, up=0, *, inactive=0, errors=0, forced=0):
    vals = [raw + native + errors, raw, raw, native, 0, errors, 0, native - active - inactive,
            inactive, active, multi, down, up, forced]
    return f"{t}.00 {t}.00 0 " + " ".join(f"{k}={v}" for k, v in zip(keys, vals)) + "\n"


points = [snap(100, 33), snap(104, 433), snap(112, 1233, 11, 10, 0, 1, 1),
          snap(120, 2033, 24, 22, 9, 3, 3)]
ok = "".join(points)
raw = "".join(snap(t, 59 + i * 82) for i, t in enumerate((11, 15, 23, 31)))
bad = ["".join(points[:i] + points[i+1:]) for i in range(4)] + [ok + points[-1]]
# Check deltas even when an earlier window contains a valid empty release.
first = "".join(points[:3])
bad.extend(first + row for row in (
    snap(120, 2033, 12, 11, 0, 2, 2),  # a lone active frame cannot also end the contact
    snap(120, 2033, 12, 11, 1, 3, 3),  # likewise for a lone multi frame
    snap(120, 2033, 12, 11, 0, 2, 2, errors=1),  # no forced release
    snap(120, 2033, 13, 11, 0, 1, 1),  # active without a press
    snap(120, 2033, 13, 11, 1, 2, 2),  # multi with only one press
    snap(120, 2033, 13, 11, 0, 3, 3),  # two presses in one non-multi frame
    snap(120, 2033, 14, 12, 1, 19, 19),  # over 16 + 1 new slots
))
valid = [
    first + snap(120, 2033, 14, 12, 0, 3, 3, inactive=1),  # slot replacement, then inactive
    first + snap(120, 2033, 13, 12, 1, 3, 2, errors=1, forced=1),  # two to one, then error
]
for a, b in (("irq=33 ", "private bogus "), ("120.00", "127.00"), ("100.00 100.00", "100.00 101.01"),
             ("104.00", "103.00"), ("104.00 0 ", "104.00 1 "), ("irq=433", "irq=434"),
             ("c0_1564=33", "c0_1564=34"), ("native_11=24", "native_11=25"),
             ("released=3", "released=2"), ("pressed=3", "pressed=2"), ("irq=33 ", "irq=-1 "),
             ("irq=33 ", "irq=12345678901 "), ("irq=33 ", "is=33 "), ("pressed=1", "pressed=0"),
             ("active=22", "active=0"), ("multi=9", "multi=13"), ("forced=0", "forced=1"),
             ("irq=33 ", "irq=3.3 "), ("irq=33 ", "irq=1e2 "), ("=433", "=3"),
             ("=33 ", "=4294967296 "), ("irq=33 ", "irq=33=1 ")):
    assert a in ok
    bad.append(ok.replace(a, b))

# Exercise the same file reads and prompts while time and IRQ counts advance.
harness = r'''
tick=0
set_sample() {
    echo "$tick.00 0.00" > uptime
    case "$tick" in
        0|4|12|20) cp "x$tick" counters || exit 7;;
    esac
}
sleep() { tick=$((tick+$1)); set_sample; }
G=log
set_sample
echo 0 >recoveries
touch_test || exit 1
test "$tick" = 20 && touch_deltas <raw >raw.log || exit 2
for f in valid*; do
    touch_deltas <"$f" >out && test -s out || exit 5
done
for f in bad*; do
    touch_deltas <"$f" >out && exit 3
    test ! -s out || exit 4
done
exit 0
'''
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    script = source.replace("/sys/kernel/debug/houji-touch/", "./").replace("/proc/uptime", "./uptime")
    (root / "test.sh").write_bytes((script + harness).encode())
    (root / "raw").write_bytes(raw.encode())
    for tick, row in zip((0, 4, 12, 20), points):
        (root / f"x{tick}").write_bytes(row.split(" ", 3)[3].encode())
    for i, data in enumerate(bad):
        (root / f"bad{i}").write_bytes(data.encode())
    for i, data in enumerate(valid):
        (root / f"valid{i}").write_bytes(data.encode())
    run = subprocess.run([shell, "test.sh"], cwd=root, capture_output=True, text=True,
                         timeout=60, env={**os.environ, "BASH_ENV": "", "LC_ALL": "C"})
    assert not run.returncode and not run.stderr, (run.returncode, run.stdout, run.stderr)
    assert all(f"TOUCH {i}/3" in run.stdout for i in (1, 2, 3))
    native = (root / "log").read_text()
    raw_only = (root / "raw.log").read_text()

summary = analyze["touch_summary"]
assert summary(native)["status"] == "native_transitions_seen"
assert summary(native)["windows"]["double"]["released"] == 2
assert summary(raw_only)["status"] == "raw_without_native"
assert summary("TOUCH-TEST: unavailable\n")["status"] == "unavailable"
assert summary(native + native)["status"] == "incomplete"
assert summary(native.replace("pressed=1", "pressed=0"))["status"] == "incomplete"
damaged = native.replace("irq=811 ", "irq=812 ").replace("single irq=812 c0=800 c0_1564=800 "
            "native_11=11 other=0 message_errors=0", "single irq=812 c0=800 c0_1564=800 "
            "native_11=11 other=0 message_errors=1")
assert summary(damaged)["status"] == "driver_errors"
assert summary(native.replace("empty=1 inactive=0 active=10", "empty=0 inactive=0 active=11")
               )["status"] == "incomplete"
for v in ("active=10 multi=0 pressed=11 released=11", "active=10 multi=1 pressed=1 released=1",
          "active=10 multi=0 pressed=0 released=0"):
    assert summary(native.replace("active=10 multi=0 pressed=1 released=1", v))["status"] == "incomplete"
mark = "TOUCH-TEST: coexist preflight v1\n"
start = "== 55.01 display test START 7.3.6-test\n"
end = "== 59.02 display test FAILED\n=== dmesg\nHOUJI-SDE: display test START 7.3.6-test\n"
log = mark + native + start + end
s = analyze["signals"](log)
assert s["touch"]["status"] == "native_transitions_seen" and s["touch"]["evdev"] == "unverified"
for bad_log in (native + start + end, mark + native + end, mark + start + native + end,
                log + log, log + native, log.replace("TOUCH-TEST: single", "other\nTOUCH-TEST: single"),
                mark + native + start + start + end):
    assert analyze["signals"](bad_log)["touch"] == {"status": "incomplete"}
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    (root / "report.txt").write_bytes(log.encode())
    for state in ("ready", "review", "done"):
        f = root / f"state-{state}.txt"
        f.write_bytes(f"state: {state}\n last result: display test FAILED\n".encode())
        actual = analyze["analyze"](root)["touch"]["status"]
        assert actual == ("native_transitions_seen" if state == "done" else "incomplete")
        f.unlink()
print(f"PASS: three timed touch windows, raw-only, {len(bad)} invalid reports and privacy checks")
