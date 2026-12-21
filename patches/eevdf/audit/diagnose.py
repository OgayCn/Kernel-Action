#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Reduce Bazel build events and stderr to fixed labels. Do not emit input strings."""
import json
import re
import shutil
from pathlib import Path


ACTIONS = (
    "KernelConfig", "KernelEnv", "KernelBuild", "KernelBuildCheckToolchain",
    "KernelBuildKmiSymbolListStrictMode", "KernelBuildCheckSymbolViolations",
    "KernelBuildModuleStagingArchive", "KernelBuildKbuildMixedTree",
    "KernelModulesInstall", "KernelModule", "KernelImages", "KernelSystemDlkmImage",
    "AbiDumpFullStg", "AbiDumpFilteredStg", "KernelDiffAbiStg",
    "CppCompile", "CppLink", "Symlink", "FileWrite", "Genrule",
)

# Action progress, a command line containing an executable, or a success message
# alone is not evidence of failure. A match is a clue, never a passed check.
RULES = (
    ("workspace", rb"no space left on device|disk quota exceeded"),
    ("memory", rb"out of memory|outofmemoryerror|cannot allocate memory|oom.killed"),
    ("killed", rb"killed signal|killed process|exit (code )?137|signal 9\b|: killed\b"),
    ("dependency", rb"error downloading|failed to fetch|unable to download|fetching repository .* failed"),
    ("bazel_option", rb"unrecognized option|unknown option|unrecognized startup option|invalid option"),
    ("analysis", rb"analysis of target .* failed|no such (target|package)|error loading package"),
    ("sandbox", rb"failed to (mount|create sandbox)|sandbox-exec.*failed"),
    ("toolchain", rb"error: .*toolchain_version|checking toolchain version .* failed"),
    ("config", rb"check_defconfig.*(failed|error)|defconfig.*(mismatch|failed|does not match)|"
               rb"creating kernel config .* failed|savedefconfig does not match|error: .*fragment .*not set"),
    ("module_outs", rb"kernel modules are built but not copied|modules .*not declared in module_outs"),
    ("module_order", rb"modules[.]order.*(mismatch|differ|failed|does not match)|"
                     rb"module list.*(differ|mismatch|does not match)|modules do not match"),
    ("module_install", rb"sublevel mismatch before running make modules_install|"
                       rb"modules_install modifies include/config/kernel[.]release|modules_install.*error [1-9]"),
    ("module_staging", rb"repackaging module_staging_archive .* failed|depmod: (error|fatal)"),
    ("protected_exports", rb"protected exports? list must be updated|protected_exports_list.*(failed|invalid)|"
                          rb"cannot export protected symbol|exports? protected symbol"),
    ("symbol_protection", rb"(kmi_symbol_list_violations|check_symbol_protection).*failed|"
                          rb"unprotected modules? .*protected symbols?|symbol protection violation"),
    ("strict_kmi", rb"(kmi_symbol_list_strict|verify_ksymtab|compare_to_symbol_list).*failed|"
                   rb"symbols missing from (the )?(ksymtab|symbol list)"),
    ("modpost", rb"error: modpost|modpost: (error|fatal)"),
    ("link", rb"ld[.]lld: error:|ld: .*undefined reference|linker command failed"),
    ("undefined", rb"undefined (reference|symbol)|error: modpost:.*undefined"),
    ("duplicate", rb"duplicate symbol|exported twice|multiple definition of|error: redefinition of"),
    ("compile", rb"\.[chs]:[0-9]+(:[0-9]+)?: (fatal )?error:|clang: (fatal )?error:"),
    ("scheduler_compile", rb"kernel/sched/[^ ]+[.][chs]:[0-9]+(:[0-9]+)?: (fatal )?error:"),
    ("type_error", rb"error: (incompatible|conflicting types|no member named|use of undeclared)"),
    ("missing_input", rb"no such file or directory|no rule to make target|fatal error: .*file not found"),
    ("access", rb"permission denied|read-only file system|operation not permitted"),
    ("kernel_build", rb"building kernel .* failed|failed: .*kernelbuild command|make(\[[0-9]+\])?: \*\*\*"),
    ("stg_dump", rb"(dumping|extracting|filtering) .*abi .*failed|stg: (error|fatal)"),
    ("stg_compare", rb"comparing kernel abi .*failed|stgdiff: (error|fatal)"),
    ("abi_diff", rb"abi differences (have been )?detected|abi.*(incompatible|not compatible)"),
    ("dist", rb"copy_to_dist_dir.*failed|failed to copy .*dist|cp: cannot"),
    ("python", rb"traceback \(most recent call last\)"),
)
HINTS = tuple((key, re.compile(pattern)) for key, pattern in RULES)
ESCAPE = re.compile(rb"\x1b\[[0-9;]*[a-zA-Z]")


def scan(raw, signals):
    line = ESCAPE.sub(b"", raw[:16384]).lower()
    for key, pattern in HINTS:
        if key not in signals and pattern.search(line):
            signals.append(key)


def code(value):
    return value if type(value) is int and 0 <= value <= 255 else None


def events(path, out):
    if not path.is_file() or path.is_symlink():
        return
    out["bep"] = "partial"
    broken = False
    with path.open("rb") as source:
        # Large dependency sets are irrelevant. Keep memory bounded, even on truncation.
        while raw := source.readline(4 << 20):
            if len(raw) == 4 << 20 and not raw.endswith(b"\n"):
                while raw and not raw.endswith(b"\n"):
                    raw = source.readline(4 << 20)
                broken = True
                continue
            try:
                event = json.loads(raw)
                action = event.get("action")
                # Unset scalar proto3 booleans default to false.
                if isinstance(action, dict) and action.get("success", False) is False:
                    if out["failed_action"] is None:
                        out["failed_action"] = next((a for a in ACTIONS if action.get("type") == a), "other")
                        out["action_exit"] = code(action.get("exitCode"))
                    detail = action.get("failureDetail", {})
                    if isinstance(detail, dict) and isinstance(detail.get("message"), str):
                        scan(detail["message"][:16384].encode("utf8", "replace"), out["signals"])
                if "finished" in event:
                    finish = event["finished"]["exitCode"]
                    # A zero-valued code is commonly omitted by proto3 JSON.
                    val = finish.get("code", 0 if finish.get("name") == "SUCCESS" else None)
                    out["bazel_exit"] = code(val)
            except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
                broken = True
    if not broken and out["bazel_exit"] is not None:
        out["bep"] = "finished"


def space(path):
    try:
        free = shutil.disk_usage(path).free
        return "under_1G" if free < 1 << 30 else "under_5G" if free < 5 << 30 else "at_least_5G"
    except OSError:
        return "unknown"


def diagnose(log, bep):
    out = dict(bep="missing", failed_action=None, action_exit=None, bazel_exit=None, signals=[],
               workspace_free=space(Path.cwd()), temp_free=space(log.parent))
    try:
        if log.is_file() and not log.is_symlink():
            with log.open("rb") as source:
                while raw := source.readline(16384):
                    scan(raw, out["signals"])
    except OSError:
        out["signals"].append("log_unavailable")
    try:
        events(bep, out)
    except OSError:
        out["bep"] = "partial"
    return out
