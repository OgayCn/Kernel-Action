#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Verify the exact arm64 display and GPU modules passed to the AK3 jobs."""
from pathlib import Path
import struct
import sys


def sections(data):
    # The three normal ELF section-table fields suffice for our stripped .ko files.
    if data[:6] != b"\x7fELF\x02\x01" or struct.unpack_from("<HH", data, 16) != (1, 183):
        raise ValueError("expected little-endian AArch64 ELF relocatable module")
    table, = struct.unpack_from("<Q", data, 40)
    size, count, names = struct.unpack_from("<HHH", data, 58)
    if size != 64 or not 0 < names < count or table + count * size > len(data):
        raise ValueError("invalid ELF section table")

    def section(index):
        start, length = struct.unpack_from("<QQ", data, table + index * size + 24)
        if start + length > len(data):
            raise ValueError("truncated section")
        return data[start:start + length]

    strings = section(names)
    result = {}
    for i in range(count):
        pos, = struct.unpack_from("<I", data, table + i * size)
        key = strings[pos:strings.index(b"\0", pos)]
        if key in (b"__versions", b"__version_ext_crcs", b"__version_ext_names", b".modinfo"):
            if key in result:
                raise ValueError(f"duplicate {key!r}")
            result[key] = section(i)
    return result


def verify(path, release, exports):
    sec = sections(path.read_bytes())
    info = sec[b".modinfo"].split(b"\0")
    vermagic = [s.split(b"=", 1)[1].split() for s in info if s.startswith(b"vermagic=")]
    if len(vermagic) != 1 or vermagic[0][:1] != [release] or b"modversions" not in vermagic[0]:
        raise ValueError(f"{path.name}: vermagic mismatch")
    names = sec[b"__version_ext_names"].rstrip(b"\0").split(b"\0")
    crcs = [v for v, in struct.iter_unpack("<I", sec[b"__version_ext_crcs"])]
    if len(names) != len(crcs) or len(set(names)) != len(names) or b"module_layout" not in names:
        raise ValueError(f"{path.name}: invalid extended symbol table")
    extended = dict(zip(names, crcs))
    legacy = [(name.rstrip(b"\0"), crc) for crc, name in struct.iter_unpack("<Q56s", sec[b"__versions"])]
    # modpost omits names >= MODULE_NAME_LEN from the basic table only.
    if legacy != [(key, crc) for key, crc in extended.items() if len(key) < 56]:
        raise ValueError(f"{path.name}: basic and extended versions disagree")
    missing = [key.decode() for key, crc in extended.items() if exports.get(key) != crc]
    if missing:
        raise ValueError(f"{path.name}: {len(missing)} missing or incompatible imports, first {missing[:5]}")
    scm = next((s.decode() for s in info if s.startswith(b"scmversion=")), "no scmversion")
    print(f"{path.name}: {len(extended)} imports match {release.decode()}, {scm}")


def main(folder):
    exports = {}
    for entry in (folder / "Module.symvers").read_bytes().splitlines():
        crc, key, *_ = entry.split()
        exports[key] = int(crc, 16)
    release = (folder / "release.txt").read_bytes().strip()
    for module in ("msm_drm.ko", "msm_kgsl.ko"):
        verify(folder / module, release, exports)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
