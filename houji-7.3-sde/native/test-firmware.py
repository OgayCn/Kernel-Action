#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise Android-style sysfs firmware delivery from compressed EROFS in QEMU."""
import argparse
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile

joint = runpy.run_path(str(Path(__file__).with_name("test-closure.py")))
SIZES = {"ci-sqe": 85364, "ci-gmu": 78588, "ci-zap": 12088, "ci-late": 8193}


def fixture():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "root"
        root.mkdir()
        for ident, (name, length) in enumerate(SIZES.items(), 1):
            # Compressible, non-constant and distinct across page boundaries.
            (root / name).write_bytes(bytes((i * ident + i // 4096) % 256 for i in range(length)))
        image = Path(tmp) / "fixture.erofs"
        subprocess.run(["mkfs.erofs", "-zlz4", str(image), str(root)], check=True)
        data = image.read_bytes()
        assert len(data) < sum(SIZES.values())
        return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("kernel", "module", "client"):
        p.add_argument("--" + key, type=Path, required=True)
    p.add_argument("--qemu", type=Path, default=shutil.which("qemu-system-aarch64"))
    args = p.parse_args()
    if not args.qemu:
        p.error("QEMU missing")
    joint["fragment"]["validate"](args.kernel)
    build = args.kernel.parent
    assert "# CONFIG_TEST_FIRMWARE is not set" in (build / "kernel.config").read_text().splitlines()
    verify = runpy.run_path(str(Path(__file__).resolve().parents[2] / "houji-7.3/ci/check-modules.py"))
    exports = {name: int(crc, 16) for crc, name, *_ in
               (line.split() for line in (build / "Module.symvers").read_bytes().splitlines())}
    verify["verify"](args.module, (build / "release.txt").read_bytes().strip(), exports)
    files = {"init": joint["fragment"]["arm64_static"](args.client.read_bytes()),
             "proc": None, "sys": None, "dev": None, "dev/console": (5, 1), "dev/null": (1, 3),
             "supply": None, "fixture.erofs": fixture(), "test_firmware.ko": args.module.read_bytes()}
    rd = joint["common"]["archive"](files, executables=("init",))
    markers = ["FW_OK before 0", "FW_OK delayed mount 4"]
    for name in ("ci-late", "ci-no-async", "ci-late", "ci-sqe", "ci-gmu", "ci-zap"):
        if name == "ci-no-async":
            markers.append("FW_OK ci-no-async 0")
            continue
        size = SIZES[name]
        if name == "ci-zap":
            markers.append("FW_OK ci-absent 0")
        markers.extend([f"FW_COPY {name} {size}/{size}", f"FW_OK {name} {size}"])
    markers.append("FW_OK done")
    joint["run"](args, "firmware fallback, async delayed EROFS mount, cancellation, retry and byte comparison",
                 rd, markers, entry="/init", observed_prefix="FW_")
    print(*markers, sep="\n")


if __name__ == "__main__":
    main()
