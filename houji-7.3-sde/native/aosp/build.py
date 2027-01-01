#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Reproducible AOSP Android 17 libmodprobe guest test, fetch only pinned files."""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import shlex
import subprocess
import tempfile

here = Path(__file__).resolve().parent
rev = "545d2487e38192a2ce25040897ced877cf6b4f53"  # android17-release
base = "https://android.googlesource.com/platform/system/core/+/" + rev + "/libmodprobe/"
hashes = json.loads((here/"sources.json").read_bytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--cxx", default="aarch64-linux-gnu-g++")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        def copy(item):
            path, digest = item
            if args.source:
                value = (args.source/path).read_bytes()
            else:
                value = base64.b64decode(subprocess.check_output([
                    "curl", "-fsSL", "--retry", "3", "--max-time", "60", base+path+"?format=TEXT"]))
            if hashlib.sha256(value).hexdigest() != digest:
                raise ValueError("AOSP source changed: "+path)
            (root/path).parent.mkdir(parents=True, exist_ok=True)
            (root/path).write_bytes(value)

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(copy, hashes.items()))
        for leaf in ("file", "logging", "parseint", "result", "strings", "unique_fd", "thread_annotations"):
            target = root/"include/android-base"/(leaf+".h")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b'#include "guest-base.h"\n')
        (root/"include/exthandler").mkdir()
        (root/"include/exthandler/exthandler.h").write_bytes(b'#include "guest-base.h"\n')
        sources = [root/p for p in hashes if p.endswith(".cpp")]
        subprocess.run([*shlex.split(args.cxx), "-std=gnu++20", "-O1", "-s", "-static", "-pthread",
                        "-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections",
                        "-include", str(here/"guest-base.h"), "-I", str(here), "-I", str(root/"include"),
                        here/"listed.cpp", *sources, "-o", args.output], check=True)
    print("PASS Android 17 libmodprobe client, sources verified at", rev)


if __name__ == "__main__":
    main()
