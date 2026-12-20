# SPDX-License-Identifier: MIT
"""Offline checks with synthetic ELF section data only. No module code or loading."""
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "check-modversions.py"


def record(crc, name):
    b = name.encode("ascii")
    return crc.to_bytes(8, "little") + b + bytes(56 - len(b))


def elf(records, section=b"__versions", arch=183, flags=2, length=None, duplicate=False):
    """Minimal section table and strings. Not a real or loadable kernel module."""
    strings = b"\x00.shstrtab\x00" + section + b"\x00"
    data = bytearray(64)
    data[:7] = b"\x7fELF\x02\x01\x01"
    struct.pack_into("<HHI", data, 16, 1, arch, 1)
    data.extend(strings)
    data.extend(b"\x00" * (-len(data) % 8))
    start = len(data)
    data.extend(records)
    data.extend(b"\x00" * (-len(data) % 8))
    n = 3 + int(duplicate)
    struct.pack_into("<Q", data, 40, len(data))
    struct.pack_into("<H", data, 52, 64)
    struct.pack_into("<HHH", data, 58, 64, n, 1)
    data.extend(bytes(64))
    data.extend(struct.pack("<IIQQQQIIQQ", 1, 3, 0, 0, 64, len(strings), 0, 0, 1, 0))
    desc = struct.pack("<IIQQQQIIQQ", strings.index(section), 1, flags, 0, start,
                       len(records) if length is None else length, 0, 0, 8, 0)
    data.extend(desc * (1 + int(duplicate)))
    return bytes(data)


def run(ref, files, code, details=False):
    args = [sys.executable, str(SCRIPT), str(ref)] + [str(p) for p in files]
    if details:
        args.append("--details")
    r = subprocess.run(args, capture_output=True, text=True, timeout=10, check=False)
    assert r.returncode == code and not r.stderr, (r.returncode, r.stdout, r.stderr)
    assert "PRIVATE" not in r.stdout and str(HERE) not in r.stdout
    return r.stdout


def check(root):
    ref = root / "PRIVATE_Module.symvers"
    reftext = ("0x89abcdef\tmodule_layout\tvmlinux\tEXPORT_SYMBOL\t\n"
               "0x01234567\tcodec_probe\tvmlinux\tEXPORT_SYMBOL_GPL\t\n"
               "0xfedcba98\tcodec_io\tdrivers/codec\tEXPORT_SYMBOL_GPL\tCODEC\n")
    ref.write_bytes(reftext.encode())
    layout = record(0x89abcdef, "module_layout")
    probe = record(0x01234567, "codec_probe")
    dep = record(0xfedcba98, "codec_io")
    confidential = record(0xfa112222, "vendor_PRIVATE")
    inputs = []

    def add(blob, suffix=".ko"):
        path = root / ("PRIVATE_{}{}".format(len(inputs), suffix))
        path.write_bytes(blob)
        inputs.append(path)
        return path

    good = add(elf(layout + probe + dep) + b"PRIVATE trailing bytes")
    results = run(ref, [good], 0)
    assert "MATCH_RECORDED records=3 same=3" in results
    assert "from_other_modules=1 module_layout=same" in results
    print("PASS good, high CRC bit, external provider, trailing data")
    add(elf(layout + confidential))
    add(elf(probe))
    add(elf(record(1, "module_layout") + probe + confidential))
    add(elf(confidential))
    add(elf(b""))
    add(elf(layout, section=b".misc"))
    add(elf(layout, flags=0))
    add(elf(layout, flags=0x802))
    add(elf(layout, section=b"__version_ext_crcs"))
    add(elf(layout, arch=62))
    add(elf(layout)[:4] + b"\x01" + elf(layout)[5:])
    add(elf(layout)[:5] + b"\x02" + elf(layout)[6:])
    add(elf(layout), ".ko.zst")
    add(b"\x1f\x8bCompressed")
    add(elf(layout + b"!"))
    add(elf(layout, length=0x100000))
    add(elf(layout)[:-2])
    add(elf(layout + layout))
    add(elf(layout, duplicate=True))
    add(elf(record(0x189abcdef, "module_layout")))
    add(elf(record(42, "a" * 56)))
    add(elf(record(45, "string with spaces")))
    inputs.append(root / "PRIVATE_unreadable.ko")
    out = run(ref, inputs, 1)
    assert "M002 PARTIAL records=2 same=1 different=0 not_in_reference=1" in out
    assert "M003 PARTIAL" in out and "module_layout=no_record" in out
    assert "M004 MISMATCH records=3 same=1 different=1 not_in_reference=1" in out
    assert "module_layout=different" in out and "M005 NOT_IN_REFERENCE" in out
    assert out.count("NO_RECORDS") == 3 and out.count("UNSUPPORTED") == 7, out
    assert out.count("INVALID") == 8 and out.count("READ_ERROR") == 1, out
    assert "files_matching_recorded_crcs=1/24" in out
    print("PASS partial, missing, no records, combined mismatch, wrong ELF, invalid sections, read errors")
    many = add(elf(layout + b"".join(record(n, "sym_" + str(n)) for n in range(20))))
    out = run(ref, [many, many], 1, True)
    assert out.count("not_in_reference sym_") == 16 and "detail_rows_omitted=24" in out
    print("PASS no filenames/details by default and global cap on opt-in names")
    for broken in [b"", b"0xinvalid PRIVATE vmlinux EXPORT_SYMBOL",
                   (reftext * 2).encode(), b"0x11112222 truncated"]:
        ref.write_bytes(broken)
        assert "INVALID" in run(ref, [good], 2)
    print("PASS invalid/ambiguous symvers")
    if len(sys.argv) > 1:
        # Only synthetic section data referring to these three known 6.1 ACK exports.
        selected = add(elf(record(0xea759d7f, "module_layout")
                           + record(0xf28fdfd2, "devm_nvmem_cell_get")
                           + record(0x3c09a80b, "snd_soc_register_card")))
        out = run(Path(sys.argv[1]), [selected], 0)
        assert "MATCH_RECORDED records=3 same=3" in out
        print("PASS synthetic records against provided symvers", out.splitlines()[0])


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=HERE) as d:
        check(Path(d))
