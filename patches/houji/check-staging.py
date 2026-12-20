#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Validate the Kleaf system_dlkm staging inventory. QEMU tests actual loading."""
import hashlib
import sys
import tarfile
from pathlib import Path, PurePosixPath


def check(ok, message):
    if not ok:
        raise SystemExit(message)


def main(archive, protected_list, out):
    required = {PurePosixPath(s.strip()).name for s in protected_list.read_text().splitlines()
                if s.strip().endswith(".ko")}
    check("rfkill.ko" in required, "Expected protected rfkill.ko")
    # Kleaf copies the signed modules to flatten/lib/modules before archiving.
    by_layout = {"versioned": {}, "flatten": {}}
    rfkill = None
    with tarfile.open(archive, "r:gz") as tar:
        for entry in tar:
            if not entry.name.endswith(".ko"):
                continue
            path = PurePosixPath(entry.name)
            name = path.name
            check(".." not in path.parts, "Unexpected path in staging")
            if path.parts[:2] == ("lib", "modules"):
                layout = "versioned"
            elif path.parent == PurePosixPath("flatten/lib/modules"):
                layout = "flatten"
            else:
                raise SystemExit("Unexpected module path: " + entry.name)
            entries = by_layout[layout]
            check(entry.isfile() and 0 < entry.size <= 64 << 20, "Unexpected module entry")
            check(name not in entries, "Duplicate module in staging: " + name)
            payload = tar.extractfile(entry).read()
            check(len(payload) == entry.size and payload.startswith(b"\x7fELF"), "Invalid ELF: " + name)
            if name in required:
                check(payload.endswith(b"~Module signature appended~\n"), "No signature trailer: " + name)
            entries[name] = hashlib.sha256(payload).hexdigest()
            if name == "rfkill.ko" and layout == "versioned":
                rfkill = payload
    entries = by_layout["versioned"]
    check(entries and entries == by_layout["flatten"], "Versioned and flat module sets or hashes differ")
    missing = required - entries.keys()
    check(not missing, "Missing protected modules: " + ", ".join(sorted(missing)))
    check(rfkill and b"rfkill_alloc\x00" in rfkill, "rfkill_alloc not found")
    out.write_bytes(rfkill)
    print(f"modules={len(entries)} protected={len(required)} layouts=2")
    for name, digest in sorted(entries.items()):
        print(digest, name)


if __name__ == "__main__":
    main(*(Path(s) for s in sys.argv[1:]))
