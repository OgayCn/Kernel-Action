#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Reduce Bazel build events and stderr to fixed labels. Do not emit input strings."""
import base64
import json
import re
import shutil
from pathlib import Path

import make_trace

ACTIONS = (
    "KernelConfig", "KernelEnv", "KernelBuild", "KernelBuildCheckToolchain",
    "KernelBuildKmiSymbolListStrictMode", "KernelBuildCheckSymbolViolations",
    "KernelBuildModuleStagingArchive", "KernelBuildKbuildMixedTree",
    "KernelModulesInstall", "KernelModule", "KernelImages", "SystemDlkmImage",
    "AbiDumpFullStg", "AbiDumpFilteredStg", "KernelDiffAbiStg",
    "CppCompile", "CppLink", "Symlink", "FileWrite", "Genrule",
)

# Action progress, a command line containing an executable, or a success message
# alone is not evidence of failure. A match is a clue, never a passed check.
RULES = (
    ("checkout_resolution", rb"audit checkout file resolution mismatch"),
    ("checkout_metadata", rb"as a git submodule instead of copying code directly"),
    ("module_conflict", rb"the following would cause module name conflict:"),
    ("ksym_whitelist", rb"whitelist file not found"),
    ("local_export", rb"error: local symbol .* was exported|check-local-export: .*nm failed"),
    ("make_stop", rb"\*\*\* .*stop[.]?\s*$"),
    ("missing_makefile", rb"no makefile found|no targets specified and no makefile|makefile.*not found"),
    ("make_cycle", rb"recursive variable .* references itself|circular .* dependency dropped"),
    ("make_parse", rb"missing separator|unterminated call|missing (endif|endef)|recipe commences before"),
    ("source_write", rb"cannot (open|create|write)|failed to write|error writing|cannot touch|text file busy"),
    ("missing_tool", rb"not installed|not available|cannot execute|unable to execute|not executable"),
    ("source_path", rb"dangling symlink|too many levels of symbolic links|not a directory"),
    ("git_metadata", rb"fatal: (not a git repository|detected dubious ownership|bad revision|ambiguous argument)"),
    ("source_missing", rb"fatal error: .*not found|no such file|could not open|can't open|cannot stat"),
    ("release_length", rb"exceeds 64 characters"),
    ("clang_diagnostic", rb"clang.*: error:|:[0-9]+(:[0-9]+)?: (fatal )?error:|error: unknown (argument|option)"),
    ("clang_crash", rb"please submit a bug report|llvm error|frontend command failed|internal compiler error"),
    ("warning_policy", rb"forbidden warning|warnings being treated as errors|all warnings being treated"),
    ("shell_signal", rb"segmentation fault|bus error|broken pipe|aborted \(core dumped\)|terminated by signal"),
    ("archive_tool", rb"(llvm-)?(ar|nm|objcopy|strip): (error|warning|fatal)|malformed archive"),
    ("certs", rb"failed to load certificate|unable to load certificate|error opening .*certificate"),
    ("symbol_version", rb"genksyms:|no crc for symbol|version generation failed"),
    ("kconfig_diagnostic", rb"recursive dependency detected|warning: unmet direct dependencies|"
                            rb"configuration requires explicit update|configuration is invalid"),
    ("log_truncated", rb"exceeds (the )?maximum size|skipping (printing|output)|"
                       rb"(output|stderr|stdout) (was |is )?truncated|too much output|"
                       rb"(stdout|stderr) .*exceed.*limit"),
    ("missing_module", rb"unable to find [^\r\n]+\.ko in any of the following directories:"),
    ("missing_output", rb"unable to find [^\r\n]+(?<!\.ko) in any of the following directories:"),
    ("multiple_outputs", rb"multiple files match .*expected at most 1"),
    ("output_directory", rb"error: (srcdir|dstdir) .* is not a directory"),
    ("tar_failure", rb"\btar: .*?(error|cannot|failed|file changed|not found|no space|write only|denied)"),
    ("copy_failure", rb"\b(cp|rsync|mv|install): (error|cannot|failed|unable)|rsync error:"),
    ("missing_module_symbol", rb"kernel module\(s\) need unknown symbol\(s\)|needs unknown symbol"),
    ("module_list", rb"failed to find modules list:|modules list must be an absolute path"),
    ("btf_failure", rb"(pahole|btf|resolve_btfids).*?(error:|failed|not found|is not available)|"
                     rb"failed to (encode|load) btf|invalid btf"),
    ("sign_failure", rb"(sign-file|extract-cert): .*(error|failed|not found)|ssl error:"),
    ("script_failure", rb"command not found|unbound variable|bad substitution|syntax error near|"
                        rb"argument list too long|bad interpreter|exec format error"),
    ("source_tree", rb"source tree is not clean|not a git repository|is not clean, please run"),
    ("bad_release", rb"kernelrelease exceeds|kernelrelease not valid|inconsistent kallsyms data"),
    ("output_validation", rb"output .* was not created|not all outputs were created|"
                           rb"declared output .* not created|failed to create output"),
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
TARGETS = (
    ("submake", rb"^__sub-make$"),
    ("modules_check", rb"^modules_check$"),
    ("autoksyms", rb"^autoksyms_recursive$|(?:^|/)autoksyms\.h$"),
    ("module_order", rb"(?:^|/)modules\.order$"),
    ("module_desc", rb"\.mod$"),
    ("module_symbols", rb"\.usyms$"),
    ("header", rb"\.h$"),
    ("linker_script", rb"\.lds$"),
    ("metadata", rb"(?:kernel\.release|modules\.builtin(?:\.modinfo)?|\.cmd)$"),
    ("device_tree", rb"\.dtb[o]?$|^dtbs$"),
    ("prepare", rb"^(?:archprepare|prepare[0-9]*|modules_prepare|scripts_basic)$"),
    ("modpost", rb"modpost|modules?\.symvers|vmlinux\.symvers"),
    ("modules_install", rb"modules_install|modinst|/lib/modules/"),
    ("vmlinux", rb"vmlinux|kallsyms"),
    ("image", rb"(?:^|/)(?:image|image\.lz4|image\.gz)$"),
    ("module", rb"\.ko$|^modules$"),
    ("object", rb"\.o$"),
    ("archive", rb"\.a$"),
    ("config", rb"(?:def|sync|old)?config$"),
)
MILESTONES = (
    ("autoksyms", rb"(?:gen|chk|upd)\s+.*autoksyms\.h$|ksyms\s+symbols: before="),
    ("builtin", rb"ar\s+.*built-in\.a$"),
    ("archive", rb"ar\s+vmlinux\.a$"),
    ("module_order", rb"(?:gen|cat)\s+.*modules\.order$"),
    ("compile", rb"(?:cc|as)\s+(?:\[m\]\s+)?\S+\.o$"),
    ("link", rb"ld\s+(?:\S*/)?(?:\.tmp_)?vmlinux(?:\..*)?$"),
    ("modpost", rb"modpost\b"),
    ("btf", rb"btf(?:ids)?\s+"),
    ("image", rb"(?:objcopy|gzip|lz4)\s+.*boot/image(?:\..*)?$"),
    ("module_link", rb"ld\s+(?:\[m\]\s+)?\S+\.ko$"),
    ("module_install", rb"(?:install|sign|strip)\s+\S+\.ko$"),
    ("depmod", rb"depmod\s+"),
)


def scan(raw, out):
    for part in raw.splitlines():
        scan_line(part, out)


def scan_line(raw, out):
    line = ESCAPE.sub(b"", raw[:16384]).strip().lower()
    signals = out["signals"]
    # Parallel make may print successes after a failure. These are observations,
    # not a strict ordering. Never return a raw make target, path or line.
    for key, pattern in MILESTONES:
        if key not in out["milestones"] and re.match(pattern, line):
            out["milestones"].append(key)
    if b"***" in line and len(out["make_chain"]) < make_trace.MAX_CHAIN:
        entry = make_trace.parse(line, TARGETS)
        if entry is not None:
            if out["make_error"] is None:
                out["make_error"] = entry["target"]
            out["make_chain"].append(entry)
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
                        scan(detail["message"][:262144].encode("utf8", "replace"), out)
                    # Only use bounded inline content. Never follow event URIs.
                    for stream in ("stderr", "stdout"):
                        payload = action.get(stream, {}).get("contents")
                        if isinstance(payload, str) and len(payload) <= 2 << 20:
                            for line in base64.b64decode(payload, validate=True).splitlines():
                                scan(line, out)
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
               make_error=None, make_chain=[], milestones=[],
               workspace_free=space(Path.cwd()), temp_free=space(log.parent))
    try:
        if log.is_file() and not log.is_symlink():
            with log.open("rb") as source:
                while raw := source.readline(16384):
                    scan(raw, out)
    except OSError:
        out["signals"].append("log_unavailable")
    try:
        events(bep, out)
    except OSError:
        out["bep"] = "partial"
    return out
