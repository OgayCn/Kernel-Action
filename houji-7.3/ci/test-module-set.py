#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise hard dependencies and exact ramdisk selection without loading a module."""
import contextlib
import io
from pathlib import Path
import runpy
import tempfile


check = runpy.run_path(str(Path(__file__).with_name("check-modules.py")))
validate_set = check["validate_set"]
symbols = {b"base": "vmlinux", b"bus": "drivers/bus", b"core": "drivers/core"}
modules = {"bus": [b"base"], "core": [b"bus"], "test-wifi": [b"core"], "other": [b"base"]}
deps = {"bus": [], "core": ["bus"], "test-wifi": ["core", "bus"], "other": []}
staged = ["bus", "core", "test-wifi"]


def fake_imports(path, release, exports, *, verbose, providers):
    return modules[path.stem]


def ko(name):
    return "kernel/drivers/" + name + ".ko"


def make_tree(folder, names):
    for name in names:
        path = folder / ko(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(name.encode())
    (folder / "modules.dep").write_text("".join(
        ko(n) + ": " + " ".join(map(ko, deps[n])) + "\n" for n in names))
    (folder / "modules.order").write_text("".join(ko(n) + "\n" for n in names))


def replace(path, old, new):
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new, 1))


def run(fault):
    with tempfile.TemporaryDirectory() as t:
        root = Path(t) / "full"
        small = Path(t) / "small"
        make_tree(root, modules)
        make_tree(small, staged)
        wanted = ["test_wifi"]
        dep = root / "modules.dep"
        order = root / "modules.order"
        row = ko("test-wifi") + ": " + ko("core") + " " + ko("bus")
        if fault == "transitive":
            replace(dep, row, ko("test-wifi") + ": " + ko("core"))
        elif fault == "provider":
            replace(dep, row, ko("test-wifi") + ": " + ko("bus"))
        elif fault == "extra":
            replace(dep, ko("other") + ":", ko("other") + ": " + ko("bus"))
        elif fault == "extra in both":
            make_tree(small, modules)
            for tree in (root, small):
                replace(tree/"modules.dep", row, row + " " + ko("other"))
        elif fault == "unused collision":
            for name in ("extra-bus", "extra_bus"):
                (root/ko(name)).write_bytes(b"extra")
                dep.write_text(dep.read_text() + ko(name) + ":\n")
                order.write_text(order.read_text() + ko(name) + "\n")
        elif fault == "absent":
            replace(dep, row, row + " " + ko("absent"))
        elif fault == "duplicate":
            dep.write_text(dep.read_text() + row + "\n")
        elif fault == "duplicate dependency":
            replace(dep, row, row + " " + ko("core"))
        elif fault == "cycle":
            replace(dep, ko("bus") + ":", ko("bus") + ": " + ko("core"))
        elif fault == "self":
            replace(dep, row, row + " " + ko("test-wifi"))
        elif fault == "missing":
            (root / ko("other")).unlink()
        elif fault == "order":
            replace(order, ko("other"), ko("core"))
        elif fault == "unexpected":
            make_tree(small, modules)
        elif fault == "omitted":
            (small / ko("test-wifi")).unlink()
            make_tree(small, staged[:2])
        elif fault == "copy":
            (small / ko("core")).write_bytes(b"replaced")
        elif fault == "different":
            replace(small / "modules.dep", row, ko("test-wifi") + ": " + ko("bus"))
        elif fault == "typo":
            wanted = ["test"]
        elif fault == "ambiguous":
            extra = root / ko("test_wifi")
            extra.write_bytes(b"extra")
            dep.write_text(dep.read_text() + ko("test_wifi") + ":\n")
            order.write_text(order.read_text() + ko("test_wifi") + "\n")
            modules["test_wifi"] = [b"base"]
        with contextlib.redirect_stdout(io.StringIO()):
            validate_set(root, small, b"test", {}, symbols, wanted)


validate_set.__globals__["verify"] = fake_imports
run(None)
faults = ["transitive", "provider", "extra", "extra in both", "unused collision",
          "absent", "duplicate", "duplicate dependency", "cycle",
          "self", "missing", "order", "unexpected", "omitted", "copy", "different", "typo", "ambiguous"]
for fault in faults:
    try:
        run(fault)
    except ValueError:
        continue
    raise AssertionError(fault)
print(f"PASS module set, normalized names and {len(faults)} rejection cases")

metadata = check["modinfo"]
good = [b"name=test_wifi", b"depends=core-bus"]
direct = {ko("core_bus")}
metadata(ko("test-wifi"), good, direct)
metadata(ko("test-wifi"), [good[0], b"depends="], set())
cases = [good[:1], good[1:], good + good[:1], good + good[1:], [b"name=other", good[1]],
         [good[0], b"depends="], [good[0], b"depends=core_bus,core-bus"],
         [good[0], b"depends=wrong"], [good[0], b"depends=core_bus,other"]]
for case in cases:
    try:
        metadata(ko("test-wifi"), case, direct)
    except ValueError:
        continue
    raise AssertionError(case)
print(f"PASS modinfo names and direct providers, {len(cases)} rejection cases")
