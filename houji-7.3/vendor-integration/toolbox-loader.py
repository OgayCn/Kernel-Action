#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build an offline AOSP 17 toolbox modprobe test with two fixed calls on QEMU virt."""
import argparse
import base64
from pathlib import Path
import hashlib
import sys
import tempfile
import subprocess
import shutil

SHA = "3b03a3bea932eb3a9f6294e5bbccbfd76e85fe9be03d418f0ad8ee743609ef07"
HEAD = r"""
#include <dirent.h>
#include <string_view>
#define UNLIKELY(x) (x)
#define O_BINARY 0
namespace android::base {
enum LogId { DEFAULT };
enum LogSeverity { VERBOSE, DEBUG, INFO, WARNING };
inline void StdioLogger(LogId, LogSeverity, const char*, const char*, unsigned, const char*) {}
inline void KernelLogger(LogId, LogSeverity, const char*, const char*, unsigned, const char*) {}
template<typename T> void InitLogging(char**, T) {}
void SetMinimumLogSeverity(LogSeverity) {}
LogSeverity GetMinimumLogSeverity() { return INFO; }
std::string Dirname(const std::string& s) {
    auto i = s.rfind('/');
    return i == std::string::npos ? "." : s.substr(0, i ? i : 1);
}
bool StartsWith(std::string_view s, std::string_view prefix) {return s.starts_with(prefix);}
template<typename... T> std::string StringPrintf(const char* format, T... args) {
    char b[96];
    int n = snprintf(b, sizeof b, format, args...);
    if (n < 0 || size_t(n) >= sizeof b) abort();
    return b;
}
}
"""
TAIL = r"""
int main(int argc, char** argv) {
    std::string board;
    utsname u{};
    if (argc != 2 || getpid() == 1 || uname(&u) || sysconf(_SC_PAGE_SIZE) != 4096 ||
        std::string(u.release).find("7.3.6-android18-houji-") != 0 ||
        !android::base::ReadFileToString("/sys/firmware/devicetree/base/compatible", &board) ||
        board != std::string("linux,dummy-virt\0",17)) return 2;
    std::string base = std::string("/lib/modules/") + u.release;
    char cmd[] = "modprobe", b[] = "-b", s[] = "-s", d[] = "-d", a[] = "-a", item[] = "zram.ko";
    char* auto_args[] = {cmd, b, s, a, item, nullptr};
    char* dir_args[] = {cmd, b, s, d, base.data(), a, item, nullptr};
    if (!strcmp(argv[1], "automatic")) return modprobe_main(5, auto_args);
    if (!strcmp(argv[1], "explicit")) return modprobe_main(7, dir_args);
    return 2;
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("native", "output"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--partitions", action="store_true",
                        help="build the isolated two-disk QEMU init instead of the lookup client")
    parser.add_argument("--cxx", default="aarch64-linux-gnu-g++")
    args = parser.parse_args()
    if args.source:
        data = (args.source / "toolbox/modprobe.cpp").read_bytes()
    else:
        url = ("https://android.googlesource.com/platform/system/core/+/"
               "545d2487e38192a2ce25040897ced877cf6b4f53/toolbox/modprobe.cpp?format=TEXT")
        data = base64.b64decode(subprocess.check_output(
            ["curl", "-fsSL", "--retry", "3", "--max-time", "60", url]))
    if hashlib.sha256(data).hexdigest() != SHA:
        raise ValueError("expected toolbox/modprobe.cpp at 545d2487e38192a2ce25040897ced877cf6b4f53")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name in ("build.py", "guest-base.h", "sources.json"):
            shutil.copyfile(args.native / "aosp" / name, root / name)
        (root / "android-base").mkdir()
        for extra in ("macros", "stringprintf"):
            (root / "android-base" / (extra+".h")).write_bytes(b"#pragma once\n")
        tail = Path(__file__).with_name("partition-init.cpp").read_bytes() if args.partitions else TAIL.encode()
        (root / "listed.cpp").write_bytes(HEAD.encode() + data + tail)
        source = ["--source", args.source / "libmodprobe"] if args.source else []
        subprocess.run([sys.executable, "-B", root / "build.py", *source, "--cxx", args.cxx,
                        args.output], check=True)


if __name__ == "__main__":
    main()
