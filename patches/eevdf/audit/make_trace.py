#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Recognize the recursive make error chain without exposing filenames or targets."""
import hashlib
from pathlib import Path
import re


# Known recipe locations in the unmodified public ACK at 9025edaf.
# A different Makefile, unknown prefix or unrecognized line yields no rule ID.
RECIPES = {
    "Makefile": ("c41b5d2bdcb015b782a743970993c90851ef23b0de02ed9066bc1caef573feab", {
        256: "submake", 657: "basic", 718: "config", 721: "config", 818: "config",
        1267: "headers", 1268: "headers", 1302: "adjust_ksyms", 1313: "generate_ksyms",
        1324: "vmlinux_archive", 1329: "vmlinux_objects", 1348: "vmlinux_link",
        1368: "scripts", 1383: "prepare", 1384: "prepare", 1463: "scripts",
        1998: "module_final", 2003: "modules_check", 2010: "modules_install",
        2012: "depmod", 2035: "modpost", 2083: "descend",
    }),
    "scripts/Makefile.build": ("82d482d0111de228626d77ca810aa9cc8688945e6c1ff209074c6a470c8ae7b3", {
        250: "cc", 251: "checksrc", 259: "module_desc", 265: "module_symbols",
        385: "assembler", 398: "linker_script", 407: "asn1", 428: "builtin_archive",
        443: "module_order", 450: "library", 463: "multi_link", 503: "descend",
    }),
    "scripts/Makefile.modpost": ("67826b1758b8784ffe00149e20892714e2ee5b570c1928556a846cd7f98b6734", {
        118: "vmlinux_objects", 130: "vmlinux_symbols", 139: "module_symbols", 187: "modpost",
    }),
    "scripts/Makefile.modfinal": ("c11553d25b69baaead3cf7bb821319ff01a0d303afd9f5e3d603b74010ff261b", {
        31: "cc", 61: "module_link", 63: "module_btf",
    }),
    "scripts/Makefile.vmlinux_o": ("84fb7eb15531aaa1560a4dcafc9e077f4e60221f7b2bc6b28eb10fc0740e4efb", {
        22: "initcalls", 61: "vmlinux_objects", 72: "objcopy", 87: "modules_builtin",
    }),
    "scripts/Makefile.vmlinux": ("9fc89068bbc18cb97ee7705e08b0168c9ee8ed3b0f98e3a6a77a19b5ba2ac112", {
        18: "cc", 34: "vmlinux_link",
    }),
}
AREAS = ("arch", "block", "certs", "crypto", "drivers", "fs", "include", "init", "ipc",
         "kernel", "lib", "mm", "net", "scripts", "security", "sound", "tools", "virt")
REASONS = {
    "killed": rb"killed|signal 9\b", "segfault": rb"segmentation fault|signal 11\b",
    "abort": rb"aborted|signal 6\b", "bus": rb"bus error", "broken_pipe": rb"broken pipe",
    "terminated": rb"terminated|signal 15\b", "stop": rb"\bstop[.]?\s*$",
}
ERROR = re.compile(rb"\bmake(?:\[([0-9]+)\])?:\s+\*\*\*\s+(.*)")
STOP = re.compile(rb"(?:^|\s)\S+:[0-9]+:\s+\*\*\*\s+.*\bstop[.]?\s*$")
BRACKET = re.compile(rb"^\[([^\]\r\n]+)\]\s*(.*)")
SOURCE = re.compile(rb"^(.+?):([0-9]{1,6}):\s*(.*)$")
MAX_CHAIN = 16


def bounded(raw, limit):
    if not raw or len(raw) > 3:
        return None
    val = int(raw)
    return val if val <= limit else None


def recipe(name, number, root):
    for relative, (stamp, rows) in RECIPES.items():
        known = relative.lower().encode()
        if name != known and not name.endswith(b"/common/" + known) and name != b"common/" + known:
            continue
        if number not in rows:
            return None
        # Never open a path supplied by the build log.
        try:
            path = root / relative
            if (path.resolve() == path.absolute() and path.is_file() and path.stat().st_size < 1 << 20
                    and hashlib.sha256(path.read_bytes()).hexdigest() == stamp):
                return rows[number]
        except (OSError, RuntimeError):
            pass
    return None


def area(target):
    relative = target.removeprefix(b"./")
    if relative == b"kernel/sched" or relative.startswith(b"kernel/sched/"):
        return "scheduler"
    return next((name for name in AREAS if relative.split(b"/", 1)[0] == name.encode()), None)


def parse(line, targets, root=Path("common")):
    match = ERROR.search(line)
    if not match:
        if not STOP.search(line):
            return None
        depth, tail = None, line
    else:
        depth = bounded(match[1], 32) if match[1] is not None else 0
        tail = match[2].strip()
        if b"waiting for unfinished jobs" in tail:
            return None
    rule, target = None, b""
    if bracket := BRACKET.match(tail):
        spec, tail = bracket[1], bracket[2]
        if source := SOURCE.match(spec):
            target = source[3].strip()
            rule = recipe(source[1], int(source[2]), root)
        else:
            target = spec.rsplit(b":", 1)[-1].strip()
    kind = next((key for key, pattern in targets if re.search(pattern, target)), "other")
    if kind == "other" and (rule == "descend" or target in (b".", b"./") or area(target)):
        kind = "directory" if b"." not in target.rsplit(b"/", 1)[-1] or target in (b".", b"./") else "other"
    exit_match = re.match(rb"error\s+([0-9]+)\b", tail)
    code = bounded(exit_match[1], 255) if exit_match else None
    reason = next((key for key, pattern in REASONS.items() if re.search(pattern, tail)),
                  "exit" if code is not None else "other")
    return dict(depth=depth, rule=rule, target=kind, area=area(target), code=code, reason=reason)
