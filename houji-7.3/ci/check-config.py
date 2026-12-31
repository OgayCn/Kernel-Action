"""Check explicit settings and compare the expanded, unpatched GKI configuration."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


def load(path):
    result = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if match := re.fullmatch(r"(CONFIG_\w+)=(.*)", line.strip()):
            key, value = match.groups()
        elif match := re.fullmatch(r"# (CONFIG_\w+) is not set", line.strip()):
            key, value = match[1], "n"
        else:
            continue
        if key in result:
            raise ValueError(f"duplicate configuration: {key} in {path}")
        result[key] = value
    if not result:
        raise ValueError(f"empty configuration: {path}")
    return result


def check(source, wanted, actual, *, level="error"):
    bad = []
    for name, value in wanted.items():
        present = actual.get(name, "n")
        if value != present:
            bad.append(name)
            print(f"::{level}::{source} {name} requires {value}, found {present}")
    print(f"{source} checked {len(wanted)} entries, {len(bad)} mismatches")
    return bad


def expected(gki, board):
    # Keep every GKI feature. Permit explicit module promotions and board
    # drivers but never accept an implicit change to type or value.
    wanted = gki.copy()
    for key in sorted(gki.keys() & board.keys()):
        old, new = gki[key], board[key]
        if old == new:
            continue
        if ((old, new) not in {("n", "y"), ("n", "m"), ("m", "y")}
                and key not in {"CONFIG_LOCALVERSION", "CONFIG_CMDLINE"}):
            raise ValueError(f"unsupported GKI change: {key} {old} -> {new}")
        print(f"houji explicitly overrides {key} {old} -> {new}")
        wanted[key] = new
    return wanted


def differences(base, actual):
    for key in sorted(base.keys() | actual.keys()):
        old, new = base.get(key, "n"), actual.get(key, "n")
        if old == new:
            continue
        if old in ("m", "y") and new not in ("m", "y"):
            kind = "lost"
        elif old == "y" and new == "m":
            kind = "modularized"
        elif old == "m" and new == "y":
            kind = "built-in"
        elif old == "n" and new in ("m", "y"):
            kind = "added"
        else:
            kind = "value"
        yield kind, key, old, new


def check_expanded(base, actual):
    bad = []
    for kind, key, old, new in differences(base, actual):
        if kind not in ("lost", "modularized"):
            continue
        # lib/fonts/Kconfig selects 8x16 only if no other font was selected.
        # The N3 text console adds TER16x32, keeping the original 8x16 data.
        if (key == "CONFIG_FONT_AUTOSELECT" and old == "y" and new == "n"
                and base.get("CONFIG_FONT_8x16") == actual.get("CONFIG_FONT_8x16") == "y"
                and actual.get("CONFIG_FONT_TER16x32") == "y"):
            print("GKI FONT_AUTOSELECT replaced by explicit 8x16 and TER16x32")
            continue
        print(f"::error::expanded GKI {kind} {key} {old} -> {new}")
        bad.append(key)
    return bad


def export_reference(source, pin, clean):
    # source.sh applies patches to the working tree only. A separate checkout
    # of the verified index leaves both the board build and its .config intact.
    if not re.fullmatch("[0-9a-f]{40}", pin):
        raise ValueError("invalid KERNEL_COMMIT")
    git = ["git", "-C", str(source)]
    if subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip() != pin:
        raise ValueError("unexpected kernel revision")
    subprocess.run([*git, "diff", "--cached", "--quiet", pin, "--"], check=True)
    subprocess.run([*git, "checkout-index", "--all", "--prefix=" + clean.as_posix() + "/"],
                   check=True)


def audit(board, config, out):
    pins = (board.parent / "PINS.env").read_text(encoding="utf-8")
    pin, = re.findall(r"^KERNEL_COMMIT=([0-9a-f]{40})$", pins, re.M)
    actual, fragment = load(config), load(board)
    with tempfile.TemporaryDirectory(prefix="houji-gki-") as tmp:
        clean = Path(tmp).resolve()
        export_reference(config.parent.resolve(), pin, clean)
        subprocess.run(["make", "-s", "ARCH=arm64", "LLVM=1", "gki_defconfig"],
                       cwd=clean, check=True)
        ref = clean / ".config"
        baseline = load(ref)
        for key in ("CONFIG_CC_VERSION_TEXT", "CONFIG_CLANG_VERSION", "CONFIG_LLD_VERSION",
                    "CONFIG_RUSTC_VERSION", "CONFIG_ARM64"):
            if key not in baseline or baseline[key] != actual.get(key):
                raise ValueError(f"mismatched GKI build environment: {key}")
        # Audit upstream defaults separately. The shipping config still has to
        # meet every explicit GKI requirement, even if upstream drops one.
        check("unpatched GKI", load(clean / "arch/arm64/configs/gki_defconfig"),
              baseline, level="warning")
        out.mkdir(exist_ok=True, parents=True)
        (out / "gki.config").write_bytes(ref.read_bytes())

    rows = ["change\tsymbol\tgki\thouji\torigin"]
    totals = dict.fromkeys(("lost", "modularized", "built-in", "added", "value"), 0)
    for kind, key, old, new in differences(baseline, actual):
        totals[kind] += 1
        origin = "fragment" if key in fragment else "implicit"
        rows.append("\t".join((kind, key, old, new, origin)))
        if kind == "value":
            print(f"GKI {kind} {key} {old} -> {new} ({origin})")
    (out / "gki-diff.tsv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    enabled = sum(v in ("y", "m") for v in baseline.values())
    print(f"Expanded GKI {pin}: {len(baseline)} entries ({enabled} enabled), {totals}")
    if check_expanded(baseline, actual):
        raise ValueError("expanded GKI regression")
    return totals


def main(board, config):
    gki = load(config.parent / "arch/arm64/configs/gki_defconfig")
    enabled = sum(v in ("y", "m") for v in gki.values())
    if not enabled:
        raise ValueError("No enabled GKI symbols to check")
    fragment = load(board)
    actual = load(config)
    failures = check("houji", fragment, actual)
    failures += check(f"GKI ({enabled} enabled)", expected(gki, fragment), actual)
    return bool(failures)


if __name__ == "__main__":
    board, config = map(Path, sys.argv[1:])
    if main(board, config):
        sys.exit(1)
    if os.environ.get("GITHUB_ACTIONS") == "true":
        audit(board, config, Path(os.environ["GITHUB_WORKSPACE"]) / "out/ci-only")
