#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Read-only checks for the 6.1.195 integrated ABI comparison."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
from xml.etree import ElementTree


SERIES = Path(__file__).resolve().parents[1]
MANIFEST = "7eb47ec375068d1938dcc62a5765c421997ed36923d10a49a732d301cd3ad922"
FRAGMENT = "3236343756810fd08e639f6abb31e6628dc2682cb21de2189d912695e60734ea"
PATCHES = {
    "apply.sh": "22188d0ab32fac6e4d0d76dfb56dd1d0957e0196cf3f895ee11fcbf05f84fd5d",
    "0001-sched-android-kabi-storage.patch": "c18db9805bbd7f9a8843a3e496fb2a1705ed9171c288e1e4df8458cdf672a60a",
    "0002-sched-fair-eevdf.patch": "dcf635c6949868676b912cdded209c32260772c686491bafe59fe613d928cba1",
    "0003-sched-fair-delayed-dequeue.patch": "f9492bbfb350834a76f645a9de3deb66d6649e2a6887463d118a76f850a0d3a4",
    "0004-sched-android-sleeper-hooks.patch": "ddb71c7c816ef2e50b9ba856ec15f37987a8c13300e0f30d6b711ffbe2270b55",
    "0005-sched-android-stopper-drain.patch": "b713b82eb9f4e50dcd296146df0631540270da993f842198a2710d3bfe46ee8d",
    "bore703/0006-sched-bore-7.0.3.patch": "b4b1ed6139a75f8d3f390e416e5a21511fd5fbae007adfa24a3afd54deb35d2e",
    "bore703/0007-sched-bore-boot-mode.patch": "c5f914ef745ee0f6a263e772c8db2f8a5473900ff72b09353e84e9238aa21f2e",
    "bore703/0008-sched-bore-live.patch": "1bb30f297f1130ec66215f49c32052b5aef837ddc54913d4398d20d763374a6f",
}
VARIANTS = ("cfs", "eevdf", "bore703", "bore703-live")
# This ACK generates the arm64 module list from modules.bzl.
PROTECTED = ("BUILD.bazel", "modules.bzl", "android/", "build.config.gki",
             "build.config.gki.aarch64", "build.config.common", "build.config.aarch64",
             "arch/arm64/configs/gki_defconfig")


class Rejected(Exception):
    """Only fixed labels, never paths, command output or external input."""


def require(condition, label):
    if not condition:
        raise Rejected(label)


def pinned(path, expected, label):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 16 << 20, label)
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == expected, label)
    return data


def series(directory):
    for name, digest in PATCHES.items():
        pinned(directory / name, digest, "series")


def git(directory, label, *args):
    result = subprocess.run(
        ["git", "--no-replace-objects", "-C", str(directory), *args],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
        env=dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0"),
        timeout=60,
    )
    require(result.returncode == 0, label)
    return result.stdout.strip()


def projects(root, manifest):
    entries = ElementTree.fromstring(pinned(manifest, MANIFEST, "manifest")).findall("project")
    require(len(entries) == 17, "project_count")
    for item in entries:
        checkout = root / (item.get("path") or item.attrib["name"])
        require(checkout.resolve(strict=True) == checkout, "checkout_path")
        actual = git(checkout, "checkout", "rev-parse", "--show-toplevel", "HEAD").splitlines()
        require(len(actual) == 2 and Path(os.fsdecode(actual[0])).resolve() == checkout
                and actual[1] == item.attrib["revision"].encode("ascii"), "revision")
        for link in item.findall("linkfile"):
            if link.attrib["dest"] in ("tools/bazel", "WORKSPACE"):
                src = checkout / link.attrib["src"]
                require(src.is_file() and (root / link.attrib["dest"]).resolve() == src.resolve(),
                        "kleaf_link")


def guard(tree, label, paths):
    git(tree, label, "diff", "--quiet", "--no-ext-diff", "--no-textconv", "HEAD", "--", *paths)
    require(not git(tree, label, "ls-files", "--others", "-z", "--", *paths), label)


def check_reference(root):
    common = root / "common"
    guard(root / "build/kernel", "kleaf", (".",))
    guard(common, "ack_reference", PROTECTED)
    for name in ("abi_gki_aarch64.stg", "abi_gki_protected_exports_aarch64",
                 "gki_aarch64_protected_modules"):
        p = common / "android" / name
        require(p.is_file() and p.stat().st_size > 0, "missing_reference")
    pinned(common / "arch/arm64/configs/ksu.fragment", FRAGMENT, "fragment")


def check_variant(sched, variant):
    require(variant in VARIANTS, "variant")
    eevdf = variant != "cfs"
    bore = variant in ("bore703", "bore703-live")
    live = variant == "bore703-live"
    hdr = (sched / "sched.h").read_bytes()
    debug = (sched / "debug.c").read_bytes()
    core = (sched / "core.c").read_bytes()
    require(re.findall(rb"^#define EEVDF_DELAY_DEQUEUE[ \t]+(\S+)", hdr, re.M)
            == ([b"1"] if eevdf else []), "delayed")
    for marker, data, expected in (
        (b"finish_delayed_before_stop(rq);", core, eevdf),
        (b"block_task_eevdf(rq, prev, prev_state);", core, eevdf),
        (b"se = pick_eevdf(cfs_rq);", (sched / "fair.c").read_bytes(), eevdf),
        (b'"eevdf.delay_dequeue"', debug, eevdf),
        (b'"bore.version", "7.0.3"', debug, bore),
        (b"obj-y += bore.o", (sched / "Makefile").read_bytes(), bore),
        (b'"bore.generation", epoch >> 1', debug, live),
        (b"bore_sync_new(p, bore_rq_epoch(rq));", core, live),
    ):
        require((marker in data) == expected, "scheduler")
    task = sched / "bore.c"
    require(task.is_file() == bore, "bore")
    if bore:
        source = task.read_bytes()
        require((b"static int sched_bore_mode = 1;" in source) == live and
                (b".proc_handler = bore_mode_ctl," in source) == live and
                (b'early_param("sched_bore", bore_setup);' in source) == live, "mode")


def main(args):
    try:
        series(SERIES)
        if len(args) == 3 and args[0] == "--projects-only":
            projects(Path(args[1]).resolve(strict=True), Path(args[2]))
        elif args != ["--series-only"]:
            require(len(args) == 3 and args[2] in VARIANTS, "arguments")
            root = Path(args[0]).resolve(strict=True)
            projects(root, Path(args[1]))
            check_reference(root)
            check_variant(root / "common/kernel/sched", args[2])
    except Rejected as exc:
        print("PREFLIGHT_FAILED", str(exc))
        return 1
    except (OSError, ValueError, KeyError, ElementTree.ParseError, subprocess.SubprocessError):
        print("PREFLIGHT_FAILED input_error")
        return 1
    print("PREFLIGHT_OK series" if len(args) == 1 else "PREFLIGHT_OK inputs")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
