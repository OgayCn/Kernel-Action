# SPDX-License-Identifier: GPL-2.0-only
"""Preflight a public Git checkout in the normal Bazel input layout.

Run in the temporary manifest root after integration. Never patch the original
dependency, synthesize Git metadata, change sandbox policy or read credentials.
"""
from pathlib import Path
import hashlib
import os
import re
import subprocess
import sys
import tempfile


PIN = "fa2d5e6d9b12ad1afea5e3c36463aca3ef6b42cd"
KBUILD_SHA256 = "9c58d23b1e69d5bdd63e387fbe99e11888cc33f840660179a04a287293720f60"
PROBE = r'''
genrule(
    name = "layout",
    srcs = ["//common:common_kernel_sources"],
    outs = ["decision"],
    cmd = """
        set -eu
        f=common/drivers/kernelsu/Kbuild
        d=$$(realpath "$$(dirname "$$f")")
        p=$$(realpath "$$f")
        if [ "$$p" != '@PINNED_FILE@' ] || [ ! -e "$$(dirname "$$p")/../.git" ]; then
            echo unavailable > "$@"
        elif [ "$$d" = "$$(dirname "$$p")" ] && [ -e "$$d/../.git" ]; then
            echo directory > "$@"
        elif [ ! -e "$$d/../.git" ]; then
            echo file > "$@"
        else
            echo unavailable > "$@"
        fi
    """,
)
'''
# GNU make records the included file in MAKEFILE_LIST. Let the unmodified
# Kbuild evaluate its own repo and version checks from the verified source.
FORWARD = """ifneq ($(realpath $(dir $(lastword $(MAKEFILE_LIST)))source.Kbuild),@PINNED_FILE@)
$(error Audit checkout file resolution mismatch)
endif
include $(realpath $(dir $(lastword $(MAKEFILE_LIST)))source.Kbuild)
"""


class LayoutError(ValueError):
    pass


def require(ok, label="entry"):
    if not ok:
        raise LayoutError(label)


def observe(entry):
    if not entry.is_file():
        return "unavailable"
    folder = entry.parent.resolve()
    physical = entry.resolve().parent
    if physical.name != "kernel" or not (physical.parent / ".git").exists():
        return "unavailable"
    if folder == physical:
        return "directory"
    return "unavailable" if (folder.parent / ".git").exists() else "file"


def restage(entry, source):
    """Replace only the runner's generated directory link. Keep checkout bytes."""
    source = source.resolve(strict=True)
    link = entry.parent
    require(entry.name == "Kbuild" and link.is_symlink() and link.resolve(strict=True) == source)
    original = source / "Kbuild"
    require(original.is_file() and not original.is_symlink())
    require(not os.path.lexists(source / "source.Kbuild"))
    require(not os.path.lexists(source / ".git"))
    require(not source.is_relative_to(link.parent.resolve(strict=True)))
    saved = os.readlink(link)
    with tempfile.TemporaryDirectory(dir=link.parent) as scratch:
        stage = Path(scratch) / "view"
        stage.mkdir()
        for item in source.iterdir():
            name = "source.Kbuild" if item == original else item.name
            (stage / name).symlink_to(item, target_is_directory=item.is_dir())
        (stage / "Kbuild").write_text(FORWARD.replace("@PINNED_FILE@", original.as_posix()),
                                      encoding="utf8", newline="\n")
        require((stage / "source.Kbuild").samefile(original))
        link.unlink()
        try:
            stage.rename(link)
        except OSError:
            link.symlink_to(saved, target_is_directory=True)
            raise


def checkout(root):
    repo = root / "KernelSU"
    require(repo.resolve(strict=True) == repo and (repo / ".git").is_dir(), "repository")
    source = repo / "kernel"
    original = source / "Kbuild"
    require(original.resolve(strict=True) == original)
    require(re.fullmatch(r"/[a-zA-Z0-9_./-]+", original.as_posix()))
    require(hashlib.sha256(original.read_bytes()).hexdigest() == KBUILD_SHA256, "kbuild_digest")
    actual = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"],
                                     stderr=subprocess.DEVNULL, timeout=20).strip()
    require(actual == PIN.encode() and os.environ["BAKASU_COMMIT"] == PIN, "revision")
    return source


def prepare():
    root = Path.cwd().resolve()
    source = checkout(root)
    entry = root / "common/drivers/kernelsu/Kbuild"
    require(entry.parent.parent.resolve(strict=True) == entry.parent.parent)
    require(entry.parent.is_symlink() and entry.parent.resolve(strict=True) == source)
    require(observe(entry) == "directory")
    package = root / "houji_layout_probe"
    package.mkdir()
    (package / "BUILD.bazel").write_text(
        PROBE.replace("@PINNED_FILE@", (source / "Kbuild").as_posix()), encoding="utf8")
    result = root / "houji-probe-bin/houji_layout_probe/decision"
    require(not os.path.lexists(root / "houji-probe-bin"))
    env = os.environ.copy()
    for name in ("GITHUB_ENV", "GITHUB_PATH", "GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY"):
        env[name] = os.devnull
    subprocess.run(["tools/bazel", "build", "--symlink_prefix=houji-probe-",
                    "//houji_layout_probe:layout"], check=True, stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=600, env=env)
    require(result.is_file() and result.stat().st_size < 32, "probe_output")
    mode = result.read_text(encoding="ascii").strip()
    require(mode in ("directory", "file"), "unverified_input")
    if mode == "file":
        restage(entry, source)
        require((entry.parent / "source.Kbuild").samefile(source / "Kbuild"))
    require(checkout(root) == source)
    print("CHECKOUT_LAYOUT", mode)
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf8") as output:
        output.write("layout=" + mode + "\n")


if __name__ == "__main__":
    try:
        prepare()
    except LayoutError as exc:
        sys.exit("Checkout layout not verified: " + str(exc))
    except subprocess.SubprocessError:
        sys.exit("Checkout layout probe command failed")
    except Exception:
        sys.exit("Checkout layout not verified")
