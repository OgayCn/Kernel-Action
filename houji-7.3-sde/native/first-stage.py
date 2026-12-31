#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Build the houji Android normal-boot module set from this kernel's own archive."""
from pathlib import Path
import runpy
import re

ROOT = Path(__file__).resolve().parents[2]
check = runpy.run_path(str(ROOT / "houji-7.3/ci/check-modules.py"))
REQUIRED = """ARM64_4K_PAGES DEVTMPFS EFI_PARTITION SCSI_UFS_HOUJI_WRITE_PROTECT SCSI_UFS_QCOM
PHY_QCOM_QMP_UFS PINCTRL_SM8650 SM_GCC_8650 SM_GPUCC_8650 SM_TCSRCC_8650 QCOM_IPCC QCOM_PDC
SM_DISPCC_8550 QCOM_COMMAND_DB DMABUF_HEAPS_SYSTEM ANDROID_BINDER_IPC_RUST
ARM_SMMU QCOM_SMEM QCOM_RPMH INTERCONNECT_QCOM_SM8650 REGULATOR_QCOM_RPMH QCOM_SCM
BLK_DEV_DM DM_VERITY DM_BUFIO DM_BOW DM_CRYPT DM_DEFAULT_KEY DM_USER DM_SNAPSHOT
EROFS_FS EROFS_FS_ZIP EXT4_FS F2FS_FS F2FS_FS_SECURITY SECURITY_SELINUX
DRM_MSM PSTORE_RAM PSTORE_PMSG FW_LOADER_USER_HELPER FW_LOADER_SYSFS""".split()
ORDER = ("zsmalloc.ko", "zram.ko")


def check_config(config):
    lines = set(config.splitlines())
    need = {"CONFIG_" + name + "=y" for name in REQUIRED}
    need.update(("CONFIG_ZSMALLOC=m", "CONFIG_ZRAM=m"))
    if need - lines:
        raise ValueError(f"Missing early boot prerequisites: {sorted(need-lines)}")


def modules(build, root):
    """Return a flat, release-specific Android modprobe tree for normal boot.

    The original recovery list is a separate product. Neither a DT alias nor
    a filename match is evidence of compatibility with a 6.1 binary.
    """
    release = (build / "release.txt").read_text().strip()
    if not re.fullmatch(r"7\.3\.6-android18-houji-[a-zA-Z0-9._+-]+", release) or root.name != release:
        raise ValueError("unexpected kernel release")
    check_config((build / "kernel.config").read_text())
    deps = check["index"](root, full=True)
    selected = check["selected"](deps, ["zram"])
    names = {Path(k).name: k for k in selected}
    if set(names) != set(ORDER) or len(selected) != len(ORDER):
        raise ValueError("review new zram dependencies before staging")
    if deps[names[ORDER[0]]] or deps[names[ORDER[1]]] != {names[ORDER[0]]}:
        raise ValueError("unexpected zram dependency order")
    exports = {}
    for row in (build / "Module.symvers").read_bytes().splitlines():
        crc, name, *_ = row.split()
        if name in exports:
            raise ValueError("duplicate symbol")
        exports[name] = int(crc, 16)
    prefix = "lib/modules/" + release
    files = {"lib": None, "lib/modules": None, prefix: None}
    index = []
    for name in ORDER:
        rel = names[name]
        path = root / rel
        check["verify"](path, release.encode(), exports)
        files[prefix + "/" + name] = path.read_bytes()
        index.append(f"/{prefix}/{name}:" + "".join(f" /{prefix}/{Path(k).name}" for k in sorted(deps[rel])))
    files[prefix + "/modules.dep"] = ("\n".join(index) + "\n").encode()
    files[prefix + "/modules.load"] = ("\n".join(ORDER) + "\n").encode()
    for kind in ("softdep", "alias", "blocklist"):
        files[prefix + "/modules." + kind] = b""
    return files
