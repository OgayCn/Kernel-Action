#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Offline Android 6.1 arm64 __versions comparison. Python 3.8+."""
import argparse
import hashlib
import re
import stat
import struct
from pathlib import Path

ELF = struct.Struct("<16sHHIQQQIHHHHHH")
SECTION = struct.Struct("<IIQQQQIIQQ")
# Android 14 arm64 ABI: unsigned long crc, char name[56].
VERSION = struct.Struct("<Q56s")
SYMBOL = re.compile(rb"[a-zA-Z_][a-zA-Z0-9_.$]{0,255}")
MAX_FILES = 256
MAX_DETAILS = 16


class Problem(Exception):
    """Only fixed codes may cross the reporting boundary."""


def require(ok, code):
    if not ok:
        raise Problem(code)


def file_size(path, limit):
    st = path.stat()
    require(stat.S_ISREG(st.st_mode), "UNSUPPORTED non_regular_file")
    require(st.st_size <= limit, "UNSUPPORTED size_limit")
    return st.st_size


def read_reference(path):
    file_size(path, 16 << 20)
    data = path.read_bytes()
    symbols = {}
    for row in data.splitlines():
        parts = row.split()
        if not parts:
            continue
        require(4 <= len(parts) <= 5 and len(row) <= 4096, "INVALID reference_format")
        crc, symbol, owner, export = parts[:4]
        require(re.fullmatch(rb"0x[0-9a-fA-F]{1,8}", crc) and SYMBOL.fullmatch(symbol)
                and export.startswith(b"EXPORT_SYMBOL"), "INVALID reference_format")
        require(symbol not in symbols, "INVALID duplicate_reference_symbol")
        symbols[symbol] = (int(crc, 16), owner != b"vmlinux")
    require(symbols, "INVALID empty_reference")
    return symbols, hashlib.sha256(data).hexdigest()


def read_versions(path):
    require(path.suffix.lower() == ".ko", "UNSUPPORTED need_uncompressed_ko")
    size = file_size(path, 256 << 20)
    with path.open("rb") as fp:
        def part(offset, length):
            require(offset + length <= size, "INVALID section_bounds")
            fp.seek(offset)
            data = fp.read(length)
            require(len(data) == length, "INVALID short_read")
            return data

        ident = fp.read(16)
        require(ident[:4] == b"\x7fELF", "UNSUPPORTED not_elf")
        require(ident[4:7] == b"\x02\x01\x01", "UNSUPPORTED need_elf64_le_arm64_rel")
        header = ELF.unpack(part(0, ELF.size))
        require(header[1:4] == (1, 183, 1), "UNSUPPORTED need_elf64_le_arm64_rel")
        shoff, ehsize = header[6], header[8]
        entsize, count, stridx = header[11:]
        require(count and stridx != 0xffff, "UNSUPPORTED extended_or_absent_table")
        require(ehsize == ELF.size and entsize == SECTION.size and shoff >= ELF.size
                and 0 < stridx < count, "INVALID section_table")
        table = part(shoff, count * SECTION.size)
        strings = SECTION.unpack_from(table, stridx * SECTION.size)
        require(strings[1] == 3 and 0 < strings[5] <= (8 << 20), "INVALID section_strings")
        require(not strings[2] & 0x800, "UNSUPPORTED compressed_section")
        names = part(strings[4], strings[5])
        require(names[0] == 0 and names[-1] == 0, "INVALID section_strings")
        versions = None
        for sec in SECTION.iter_unpack(table):
            start = sec[0]
            end = names.find(b"\0", start, start + 1024)
            require(end >= start, "INVALID section_name")
            name = names[start:end]
            require(name not in (b"__version_ext_names", b"__version_ext_crcs"),
                    "UNSUPPORTED extended_modversions")
            if name == b"__versions":
                require(versions is None, "INVALID duplicate_versions_section")
                versions = sec
        require(versions is not None, "NO_RECORDS no_versions_section")
        flags, offset, length = versions[2], versions[4], versions[5]
        require(versions[1] == 1 and not flags & 0x800, "UNSUPPORTED versions_encoding")
        # The 6.1 module loader's find_sec() only selects SHF_ALLOC sections.
        require(flags & 2, "NO_RECORDS section_not_allocated")
        require(length, "NO_RECORDS empty_section")
        require(length <= (4 << 20) and versions[9] in (0, VERSION.size), "UNSUPPORTED versions_layout")
        require(length % VERSION.size == 0 and offset >= ELF.size, "INVALID versions_size")
        records = {}
        for crc, buf in VERSION.iter_unpack(part(offset, length)):
            symbol, nul, _ = buf.partition(b"\0")
            require(nul and SYMBOL.fullmatch(symbol) and crc <= 0xffffffff, "INVALID version_record")
            require(symbol not in records, "INVALID duplicate_version_symbol")
            records[symbol] = crc
        return records


def compare(records, ref):
    missing, wrong = [], []
    other_modules = 0
    for key, value in records.items():
        if key not in ref:
            missing.append(key)
        else:
            expected, external = ref[key]
            other_modules += int(external)
            if value != expected:
                wrong.append(key)
    layout = b"module_layout"
    if layout not in records:
        layout_state = "no_record"
    elif layout in missing:
        layout_state = "not_in_reference"
    else:
        layout_state = "different" if layout in wrong else "same"
    if wrong:
        status = "MISMATCH"
    elif len(missing) == len(records):
        status = "NOT_IN_REFERENCE"
    elif missing or layout not in records:
        status = "PARTIAL"
    else:
        status = "MATCH_RECORDED"
    same = len(records) - len(wrong) - len(missing)
    summary = (f"{status} records={len(records)} same={same} different={len(wrong)} "
               f"not_in_reference={len(missing)} from_other_modules={other_modules} "
               f"module_layout={layout_state}")
    return status, summary, wrong, missing


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("symvers", type=Path, help="kernel_aarch64_Module.symvers from the target build")
    parser.add_argument("modules", type=Path, nargs="+", help="uncompressed local .ko files, in report order")
    parser.add_argument("--details", action="store_true", help="show up to 16 conflicting/missing symbol names")
    args = parser.parse_args()
    if len(args.modules) > MAX_FILES:
        parser.error("maximum 256 modules per run")
    try:
        ref, digest = read_reference(args.symvers)
    except (OSError, Problem) as error:
        print("reference:", str(error) if isinstance(error, Problem) else "READ_ERROR")
        return 2
    print(f"reference_symbols={len(ref)} reference_sha256={digest} input_files={len(args.modules)}")
    left, total, passed = MAX_DETAILS, 0, 0
    for i, path in enumerate(args.modules, 1):
        tag = f"M{i:03d}"
        try:
            records = read_versions(path)
        except (OSError, Problem) as error:
            print(tag, str(error) if isinstance(error, Problem) else "READ_ERROR")
            continue
        status, summary, wrong, missing = compare(records, ref)
        print(tag, summary)
        passed += int(status == "MATCH_RECORDED")
        if args.details:
            for label, names in (("different", wrong), ("not_in_reference", missing)):
                total += len(names)
                for name in names[:left]:
                    print(tag, label, name.decode("ascii"))
                    left -= 1
    if total > MAX_DETAILS:
        print(f"detail_rows_omitted={total - MAX_DETAILS}")
    print(f"files_matching_recorded_crcs={passed}/{len(args.modules)} scope=provided_files_only")
    return 0 if passed == len(args.modules) else 1


if __name__ == "__main__":
    raise SystemExit(main())
