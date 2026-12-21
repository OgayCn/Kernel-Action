#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Emit only checksums, sizes and fixed labels from a fresh Kleaf ABI dist."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys
import tarfile
import zlib


REPORTS = ("flat", "plain", "short", "small", "viz")
CONFIG = "306e7e110d3e0acf6f8599a8d8fd3fa9e65101e610362dc68e99693f68962c12"
CRC = {
    "features": "0x84da85bb",
    "latency": "0xceee0cb7",
    "min_granularity": "0x04390257",
    "idle_min_granularity": "0x69545cfa",
    "wakeup_granularity": "0x110347cc",
}
VARIANTS = ("cfs", "eevdf", "bore703", "bore703-live")
FILES = ("Image", "vmlinux", "System.map", "abi.stg", "kernel_aarch64_Module.symvers",
         "system_dlkm_staging_archive.tar.gz", "kmi_symbol_list_strict_mode_checked")
STAGING = "system_dlkm_staging_archive.tar.gz"
REFS = {"protected_modules": "gki_aarch64_protected_modules",
        "protected_exports": "abi_gki_protected_exports_aarch64"}


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def evidence(root, name):
    path = root / name
    if not path.is_file() or path.is_symlink() or path.resolve() != path.absolute():
        return None
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return dict(bytes=path.stat().st_size, sha256=h.hexdigest())


def image_details(data, variant):
    check(data[56:60] == b"ARM\x64" and b"Linux version 6.1.195-android14-11-" in data,
          "unexpected Image version")
    marker = b"IKCFG_ST\x1f\x8b\x08"
    check(data.count(marker) == 1, "missing or ambiguous IKCONFIG")
    pos = data.index(marker) + 8
    decoder = zlib.decompressobj(31)
    cfg = decoder.decompress(data[pos:pos+(4 << 20)], 2 << 20)
    check(decoder.eof and decoder.unused_data.startswith(b"IKCFG_ED"), "invalid IKCONFIG")
    digest = hashlib.sha256(cfg).hexdigest()
    for token, expected in (
        (b"eevdf.delay_dequeue", variant != "cfs"),
        (b"bore.version", variant in ("bore703", "bore703-live")),
        (b"bore.generation", variant == "bore703-live"),
        (b"bore.switching", variant == "bore703-live"),
        (b"BORE CPU Scheduler modification 7.0.3 by Masahito Suzuki (fixed)", variant == "bore703"),
    ):
        check((token in data) == expected, "scheduler marker mismatch")
    return digest


def symbols(raw):
    entries = {}
    for line in raw.decode("ascii").splitlines():
        parts = line.split("\t")
        check(len(parts) == 5 and re.fullmatch(r"0x[0-9a-f]{8}", parts[0]), "bad symvers row")
        check(parts[1] and parts[1] not in entries, "empty or duplicate symbol")
        entries[parts[1]] = [parts[0], *parts[2:]]
    for key, crc in CRC.items():
        check(entries.get("sysctl_sched_" + key) == [crc, "vmlinux", "EXPORT_SYMBOL_GPL", ""],
              "scheduler export mismatch")
    canonical = json.dumps(entries, sort_keys=True, separators=(",", ":")).encode()
    return dict(rows=len(entries), sorted_exports_sha256=hashlib.sha256(canonical).hexdigest())


def list_digest(values):
    return hashlib.sha256("".join(s + "\n" for s in sorted(values)).encode()).hexdigest()


def module_inventory(archive, required):
    """Read versioned and flattened Kleaf inventories without extracting files."""
    versioned, flat, paths = {}, {}, set()
    trailers = 0
    check(required and all(p.endswith(".ko") for p in required), "invalid module reference")
    with tarfile.open(archive, mode="r:gz") as stream:
        for member in stream:
            if not member.name.endswith(".ko"):
                continue
            path = PurePosixPath(member.name)
            relative = None
            check(".." not in path.parts and member.isfile()
                  and 0 < member.size <= (64 << 20), "invalid module entry")
            if path.parent == PurePosixPath("flatten/lib/modules"):
                layout = flat
            else:
                check(len(path.parts) >= 5 and path.parts[:2] == ("lib", "modules")
                      and path.parts[3] == "kernel", "invalid staging path")
                layout = versioned
                relative = PurePosixPath(*path.parts[4:]).as_posix()
                paths.add(relative)
            check(path.name not in layout, "duplicate module")
            with stream.extractfile(member) as source:
                payload = source.read()
            check(len(payload) == member.size and payload.startswith(b"\x7fELF"), "bad ELF")
            if relative in required:
                trailers += int(payload.endswith(b"~Module signature appended~\n"))
            layout[path.name] = hashlib.sha256(payload).hexdigest()
    # A signature trailer does not verify the key or prove vendor compatibility.
    return dict(modules=len(versioned), protected=len(required),
                missing_protected=len(required - paths), protected_signature_trailers=trailers,
                layouts_match=bool(versioned) and versioned == flat,
                sorted_paths_sha256=list_digest(paths),
                sorted_module_hashes_sha256=list_digest(k + "=" + v for k, v in versioned.items()))


def check_common(common, root, result):
    problems = result["problems"]
    required = None
    references = result["references"] = {}
    for key, name in REFS.items():
        item = references[key] = evidence(common, "android/" + name)
        if not item or not item["bytes"]:
            result["missing"].append(key)
            problems.append(key)
            continue
        try:
            check(item["bytes"] <= 4 << 20, "size")
            lines = (common / "android" / name).read_text(encoding="ascii").splitlines()
            values = [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]
            check(values and len(set(values)) == len(values), "empty or duplicate reference")
            item.update(count=len(values), sorted_sha256=list_digest(values))
            if key == "protected_modules":
                required = set(values)
        except (ValueError, OSError):
            problems.append("invalid " + key)
    if required and result["files"][STAGING]:
        try:
            info = result["staging"] = module_inventory(root / STAGING, required)
            if not info["layouts_match"]:
                problems.append("module layout mismatch")
            if info["missing_protected"]:
                problems.append("missing protected modules")
            if info["protected_signature_trailers"] != info["protected"]:
                problems.append("incomplete protected signature trailers")
        except (OSError, ValueError, tarfile.TarError, EOFError, zlib.error):
            problems.append("invalid module archive")


def collect(root, variant, status, common=None):
    check(variant in VARIANTS and 0 <= status <= 255, "invalid run parameters")
    root = root.resolve()
    files = {name: evidence(root, name) for name in FILES}
    reports = {key: evidence(root, "abi_stgdiff/abi.report." + key) for key in REPORTS}
    problems = ["abi_dist_exit"] if status else []
    missing = []
    for name, item in files.items():
        if not item or (not item["bytes"] and name != "kmi_symbol_list_strict_mode_checked"):
            missing.append(name)
            problems.append(name)
    missing.extend("abi.report." + key for key, item in reports.items() if not item)
    if any(not item or item["bytes"] for item in reports.values()):
        problems.append("absent or nonempty STG report")
    listed = {p.name for p in (root / "abi_stgdiff").glob("abi.report.*")}
    if listed != {"abi.report." + key for key in REPORTS}:
        problems.append("unexpected STG report set")
    result = dict(schema=1, variant=variant, abi_dist_exit=status, files=files,
                  reports=reports, missing=missing, problems=problems,
                  nonempty_reports=[key for key, item in reports.items() if item and item["bytes"]],
                  vendor_compatibility="not assessed", config_matches_device=None,
                  references=None, staging=None)
    for name, field, limit, parse in (
        ("Image", "config_sha256", 128 << 20, lambda d: image_details(d, variant)),
        ("kernel_aarch64_Module.symvers", "symbols", 16 << 20, symbols),
    ):
        if files[name]:
            try:
                check(0 < files[name]["bytes"] <= limit, "size")
                result[field] = parse((root / name).read_bytes())
            except (OSError, ValueError, zlib.error):
                problems.append("invalid " + field)
    if "config_sha256" in result:
        result["config_matches_device"] = result["config_sha256"] == CONFIG
        if not result["config_matches_device"]:
            problems.append("configuration differs from tested device builds")
    if common is not None:
        check_common(common.resolve(), root, result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dist", type=Path)
    parser.add_argument("variant", choices=VARIANTS)
    parser.add_argument("exit_code", type=int)
    parser.add_argument("--common", type=Path, help="check protected module inventory and export references")
    args = parser.parse_args()
    try:
        doc = collect(args.dist, args.variant, args.exit_code, args.common)
    except (OSError, ValueError, RuntimeError):
        doc = dict(schema=1, variant=args.variant, abi_dist_exit=args.exit_code,
                   problems=["evidence read error"], vendor_compatibility="not assessed")
    print(json.dumps(doc, indent=2, sort_keys=True))
    sys.exit(args.exit_code or (1 if doc["problems"] else 0))
