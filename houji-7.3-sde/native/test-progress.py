#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Aggregate synthetic checks for a non-event N3 scanout interval."""
from pathlib import Path
import runpy
import tempfile

m = runpy.run_path(str(Path(__file__).with_name("check-progress.py")))
analyze = m["analyze"]
keys = m["KEYS"]
signals = m["SIGNALS"]
base = dict.fromkeys(keys, 0)
base.update(sample=1, v=1, enc=45, connector=52, crtc=37, wr_idx=51, done_idx=30,
            release_id=37, retire_id=52)
count = 0


def line(values):
    return "HOUJI-CMD:" + "".join(f" {k}={values[k]}" for k in keys) + "\n"


def pair(start=100, n=240):
    a = dict(base, **dict.fromkeys((*signals, "changed"), start))
    b = dict(a, sample=2, elapsed_ms=2000)
    for k in (*signals, "changed"):
        b[k] = (a[k] + n) & m["MASK"]
    return a, b


def expect(status, a, b):
    global count
    r = analyze(line(a) + line(b))
    assert r["status"] == status, (status, r)
    count += 1
    return r


success = "matching_progress_with_irqs"
for start in (0, 1, 233, 0x7fffffff, 0xffffff08, 0xffffffff):
    for n in (0, 1, 2, 24, 60, 120, 240):
        a, b = pair(start, n)
        verdict = ("no_progress_observed" if n == 0 else
                   "one_matching_commit" if n == 1 else success)
        result = expect(verdict, a, b)
        assert result["delta"]["start"] == n
        expect(verdict, a, dict(b, changed=a["changed"]))
a, b = pair()
for k in m["EXCEPTIONS"]:
    expect("completion_exception", a, dict(b, **{k: 1}))
    old = expect(success, dict(a, **{k: 2}), dict(b, **{k: 2}))
    assert old["earlier_exceptions"] == {k: 2}
for k in m["UNTRACKED"]:
    expect("untracked_commits", a, dict(b, **{k: 1}))
for k in m["PENDING"]:
    expect("outstanding_at_sample", dict(a, **{k: 1}), b)
    expect("outstanding_at_sample", a, dict(b, **{k: 1}))
    expect("incomplete", a, dict(b, **{k: -1}))
for k in signals:
    mismatch = dict(b, **{k: b[k] + 1})
    expect("outstanding_at_sample" if k.startswith(("release", "retire")) else "counts_differ", a, mismatch)
    expect("inconsistent_or_reset", a, dict(b, **{k: 30}))
for k in (*m["ROUTE"], "route_change"):
    moved = dict(b, **{k: b[k] + 1})
    moved.update(retire_id=moved["connector"], release_id=moved["crtc"])
    expect("route_changed", a, moved)
for bad in (dict(sample=1), dict(v=2), dict(card=64), dict(card=128), dict(card=191),
            dict(card=1048576), dict(enc=0), dict(done_idx=a["wr_idx"]),
            dict(wr_idx=-1), dict(retire_id=9), dict(release_id=24), dict(enc=a["crtc"]),
            dict(elapsed_ms=999), dict(elapsed_ms=10001), dict(auto=1 << 32)):
    expect("incomplete", a, dict(b, **bad))
for card in (0, 63, 192, 255, 1048575):
    expect(success, dict(a, card=card), dict(b, card=card))
expect("inconsistent_or_reset", a, dict(b, changed=b["fb"] + 1))
expect("inconsistent_or_reset", *pair(n=263))
expect("incomplete", dict(a, elapsed_ms=1), b)
good = line(a) + line(b)
for bad in ("", good + good, line(a), line(b) + line(a), "other\n" + good,
            good + "other\n", good.replace(" sample=1", " sample=1 sample=1"),
            good.replace(" wr_cb=", " wr_cb=0 debug="), good.replace("card=0", "card=+0")):
    assert analyze(bad) == {"status": "incomplete"}
    count += 1
with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp) / "progress.txt"
    for data in (good.encode(), good.replace("\n", "\r\n").encode(), b"\x80", b"a" * 4097):
        path.write_bytes(data)
        assert m["read_report"](path)["status"] == (success if data.startswith(b"HOUJI-CMD") else "incomplete")
        count += 1
print(f"PASS {count} command progress, route, count, wrap and rejection cases")
