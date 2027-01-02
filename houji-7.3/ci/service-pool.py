#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Inspect two configurations in the CI checkout only. Never link or load modules."""
from pathlib import Path
from hashlib import sha256
import os
import runpy
import subprocess as sp
import sys
import tempfile

here = Path(__file__).resolve().parent
load = runpy.run_path(str(here/"check-config.py"))["load"]
digest = runpy.run_path(str(here/"service-objects.py"))["CONFIG"]
impl = Path("drivers/firmware/qcom/qcom_tzmem.c")
header = Path("include/linux/firmware/qcom/qcom_tzmem.h")
query = """
bool qcom_tzmem_bridge_active(void)
{
#if IS_ENABLED(CONFIG_QCOM_TZMEM_MODE_SHMBRIDGE)
	return READ_ONCE(qcom_tzmem_using_shm_bridge);
#else
	return false;
#endif
}
EXPORT_SYMBOL_GPL(qcom_tzmem_bridge_active);
"""


def edits(k):
    src = (k/impl).read_bytes()
    h = (k/header).read_bytes()
    assert sha256(src).hexdigest() == "8e565a936924f86394d8c26b7e4cb1da2f8b60579cf0e672715891d944f39a7d"
    assert sha256(h).hexdigest() == "ba71d87182aeb1b06e652a4919067785068409d28c6741c2d92d785caa5f4168"
    mark = b"#endif /* CONFIG_QCOM_TZMEM_MODE_SHMBRIDGE */\n"
    decl = b"struct qcom_tzmem_pool;\n"
    assert src.count(mark) == h.count(decl) == 1
    return {impl: src.replace(mark, mark+query.encode()),
            header: h.replace(decl, decl+b"\nbool qcom_tzmem_bridge_active(void);\n")}


def inspect(k, soc, mode):
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        (root/"service-pool.c").write_bytes((here/"service-pool.c").read_bytes())
        (root/"Kbuild").write_text(
            f"ccflags-y += -DCONFIG_QTEE_SHM_BRIDGE=1 -I{soc}/include -I{soc}/include/uapi\n"
            "obj-m += service-pool.o\n")
        make = ["make", "-s", "-j2", "ARCH=arm64", "LLVM=1"]
        sp.run(make+["modules_prepare", str(impl.with_suffix(".o"))], cwd=k, check=True)
        sp.run(make+["M="+str(root), "service-pool.o"], cwd=k, check=True)
        assert not list(root.rglob("*.ko"))
        def symbols(obj):
            data = obj.read_bytes()
            assert data[16:20] == b"\x01\x00\xb7\x00"
            lines = sp.check_output(["llvm-nm", "--format=posix", obj], text=True)
            return {line.split()[0]: line.split()[1] for line in lines.splitlines() if line.strip()}
        tz = symbols(k/impl.with_suffix(".o"))
        pool = symbols(root/"service-pool.o")
        common = {"qcom_tzmem_bridge_active", "qcom_tzmem_pool_new", "qcom_tzmem_pool_free",
                  "qcom_tzmem_alloc", "qcom_tzmem_to_phys", "qcom_tzmem_free"}
        for name in common:
            assert "__export_symbol_"+name in tz and pool[name] == "U", name
        assert pool["qcom_scm_is_available"] == "U"
        assert {s.removeprefix("__export_symbol_") for s in pool if s.startswith("__export_symbol_")} == {
            "qtee_shmbridge_allocate_shm", "qtee_shmbridge_free_shm"}
        assert ("__export_symbol_qcom_tzmem_shm_bridge_create" in tz) == mode
        if mode:
            print("POOL_EXTERNAL", *sorted(n for n, kind in pool.items() if kind == "U" and n != "__this_module"))
            print("POOL_EXPORTS", *sorted(n.removeprefix("__export_symbol_") for n in pool
                                           if n.startswith("__export_symbol_")))
        print("PASS message pool object and TZMEM query, SHMBRIDGE config", mode, flush=True)


def build(k, soc, vendor):
    # Only the temporary source checkout used by the object workflow is editable.
    assert k == (Path(os.environ["RUNNER_TEMP"])/"k").resolve() and os.environ["GITHUB_ACTIONS"] == "true"
    cfg = k/".config"
    original = cfg.read_bytes()
    assert sha256(original).hexdigest() == digest
    baseline = load(cfg)
    files = edits(k)
    saved = {name: (k/name).read_bytes() for name in files}
    try:
        for name, data in files.items():
            (k/name).write_bytes(data)
        inspect(k, soc, False)
        sp.run(["scripts/config", "-d", "QCOM_TZMEM_MODE_GENERIC", "-e", "QCOM_TZMEM_MODE_SHMBRIDGE"],
               cwd=k, check=True)
        sp.run(["make", "-s", "ARCH=arm64", "LLVM=1", "olddefconfig"], cwd=k, check=True)
        new = load(cfg)
        delta = {key: new.get(key, "n") for key in baseline.keys() | new.keys()
                 if new.get(key, "n") != baseline.get(key, "n")}
        assert delta == {"CONFIG_QCOM_TZMEM_MODE_GENERIC": "n", "CONFIG_QCOM_TZMEM_MODE_SHMBRIDGE": "y"}, delta
        inspect(k, soc, True)
        caller = runpy.run_path(str(here/"service-n3.py"))["build"]
        caller(k, vendor, soc)
        caller(k, vendor, soc, binding=True)
        runpy.run_path(str(here/"service-owner.py"))["build"](
            k, soc, guarded=True, caller=lambda dest: caller(k, vendor, soc, binding=True, owner=dest))
    finally:
        cfg.write_bytes(original)
        for name, data in saved.items():
            (k/name).write_bytes(data)
    print("PASS temporary source and config restored. Object checks only, no firmware calls.")


if __name__ == "__main__":
    build(*(Path(p).resolve() for p in sys.argv[1:]))
