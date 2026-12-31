#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Regression checks for the GKI comparison, independent of the target toolchain."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import runpy
import subprocess
import tempfile
from unittest.mock import patch

ci = runpy.run_path(str(Path(__file__).with_name("check-config.py")))


def reject(fn, *args):
    try:
        fn(*args)
    except (ValueError, subprocess.CalledProcessError):
        return
    raise AssertionError("accepted invalid input")


def git(*args):
    return subprocess.check_output(["git", "-C", str(src), *args], text=True).strip()


def make(args, **kwargs):
    if args[0] != "make":
        return execute(args, **kwargs)
    assert args == ["make", "-s", "ARCH=arm64", "LLVM=1", "gki_defconfig"] and kwargs["check"]
    cwd = kwargs["cwd"]
    assert cwd != src and (cwd / "Kconfig").read_bytes() == b"pinned\n"
    assert not (cwd / ".config").exists()
    (cwd / ".config").write_text(base, encoding="utf-8")


with tempfile.TemporaryDirectory() as tmp:
    src = Path(tmp).resolve() / "test source"
    configs = src / "arch/arm64/configs"
    configs.mkdir(parents=True)
    board, target, out = src / "houji.config", src / ".config", src / "out"
    env = ('CONFIG_CC_VERSION_TEXT="test"\nCONFIG_CLANG_VERSION=1\nCONFIG_LLD_VERSION=1\n'
           'CONFIG_ARM64=y\nCONFIG_RUSTC_VERSION=2\n')
    base = env + ('CONFIG_A=y\nCONFIG_B=m\nCONFIG_C=m\nCONFIG_D=y\nCONFIG_V=15\n'
                  '# CONFIG_E is not set\nCONFIG_F=y\n')
    board.write_text("CONFIG_C=y\nCONFIG_E=m\n", encoding="utf-8")
    (configs / "gki_defconfig").write_text("CONFIG_ARM64=y\nCONFIG_C=m\n", encoding="utf-8")
    (src / "Kconfig").write_bytes(b"pinned\n")
    (src / ".gitattributes").write_bytes(b"* -text\n")
    git("init", "-q")
    git("add", "Kconfig", ".gitattributes", "arch")
    git("-c", "user.name=test", "-c", "user.email=test@example.invalid",
        "-c", "commit.gpgsign=false", "commit", "-qm", "fixture")
    pin = git("rev-parse", "HEAD")
    (src / "PINS.env").write_text(f"KERNEL_COMMIT={pin}\n", encoding="utf-8")
    (src / "Kconfig").write_bytes(b"patched\n")
    phone = env + ('# CONFIG_A is not set\nCONFIG_C=y\nCONFIG_D=m\nCONFIG_V=16\n'
                   'CONFIG_E=m\nCONFIG_F=y\nCONFIG_G=y\n')
    target.write_text(phone, encoding="utf-8")
    execute = subprocess.run
    with patch.object(subprocess, "run", make), redirect_stdout(StringIO()) as stream:
        assert not ci["main"](board, target)
        reject(ci["audit"], board, target, out)
        assert stream.getvalue().count("::error::expanded GKI ") == 3
        assert (out / "gki.config").read_text(encoding="utf-8") == base
        assert (out / "gki-diff.tsv").read_text(encoding="utf-8").splitlines()[1:] == [
            "lost\tCONFIG_A\ty\tn\timplicit", "lost\tCONFIG_B\tm\tn\timplicit",
            "built-in\tCONFIG_C\tm\ty\tfragment", "modularized\tCONFIG_D\ty\tm\timplicit",
            "added\tCONFIG_E\tn\tm\tfragment", "added\tCONFIG_G\tn\ty\timplicit",
            "value\tCONFIG_V\t15\t16\timplicit"]
        assert target.read_text(encoding="utf-8") == phone
        assert (src / "Kconfig").read_bytes() == b"patched\n"
        fonts = {"CONFIG_FONT_AUTOSELECT": "y", "CONFIG_FONT_8x16": "y"}
        for vga in ("y", "n", "m"):
            for ter in ("y", "n", "m"):
                actual = {"CONFIG_FONT_8x16": vga, "CONFIG_FONT_TER16x32": ter}
                bad = ci["check_expanded"](fonts, actual)
                assert ("CONFIG_FONT_AUTOSELECT" in bad) == (vga != "y" or ter != "y")
                assert ("CONFIG_FONT_8x16" in bad) == (vga != "y")
        target.write_text(base.replace("CONFIG_C=m", "CONFIG_C=y"), encoding="utf-8")
        assert ci["audit"](board, target, out)["built-in"] == 1
        target.write_text(phone.replace("VERSION=1", "VERSION=3"), encoding="utf-8")
        reject(ci["audit"], board, target, out)
        reject(ci["export_reference"], src, "0" * 40, out)
        reject(ci["export_reference"], src, "HEAD", out)
        git("add", "Kconfig")
        reject(ci["export_reference"], src, pin, out)
        reject(ci["expected"], {"CONFIG_X": "y"}, {"CONFIG_X": "m"})
        reject(ci["expected"], {"CONFIG_X": "m"}, {"CONFIG_X": "n"})
        reject(ci["expected"], {"CONFIG_X": "15"}, {"CONFIG_X": "12"})
        target.write_text(phone + "CONFIG_D=m\n", encoding="utf-8")
        reject(ci["load"], target)
print("PASS GKI clean export, implicit changes, explicit overrides, toolchain, pin and index")
