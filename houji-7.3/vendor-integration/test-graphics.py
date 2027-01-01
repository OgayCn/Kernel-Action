#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check both forms of the EROFS soft dependency list before Kbuild."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import runpy
import tempfile

test = runpy.run_path(str(Path(__file__).with_name("partitions.py")))
parse = test["softdeps"]
base = "softdep qcom_q6v5_pas pre: bt_fm_slim\n"
line = "softdep msm_kgsl pre: arm_smmu nvmem_qfprom socinfo governor_msm_adreno_tz governor_gpubw_mon governor_msm_adreno_ro\n"
built = b"arm_smmu.name=A\0nvmem_qfprom.name=B\0socinfo.name=C\0"
names = {"qcom_q6v5_pas", "msm_kgsl", "msm_drm"}


def rejected(path, rows, modules=names, tags=built):
    (path/"modules.builtin.modinfo").write_bytes(tags)
    (path/"modules.softdep").write_text(rows)
    try:
        parse(path, modules)
    except AssertionError:
        return
    raise AssertionError("accepted inconsistent graphics dependencies")


with tempfile.TemporaryDirectory() as temp, redirect_stdout(StringIO()):
    root = Path(temp)
    (root/"modules.softdep").write_text(base)
    assert parse(root, {"qcom_q6v5_pas"}) == base.encode()
    (root/"modules.builtin.modinfo").write_bytes(built)
    (root/"modules.softdep").write_text(base + line)
    assert parse(root, names) == (base + line).encode()
    rejected(root, base)
    rejected(root, base + line * 2)
    rejected(root, base + line.replace("socinfo ", ""))
    rejected(root, base + line.replace("pre:", "post:"))
    rejected(root, base + line, names - {"msm_kgsl"})
    rejected(root, base + line, tags=built.replace(b"arm_smmu.", b"arm_smmu_v3."))
    rejected(root, base + line, tags=built + b"governor_gpubw_mon.name=D\0")
    rejected(root, base + line, names | {"governor_gpubw_mon"})
    rejected(root, base.replace("bt_fm_slim", "unknown") + line)
print("PASS base and graphics soft dependencies, nine negative cases")
