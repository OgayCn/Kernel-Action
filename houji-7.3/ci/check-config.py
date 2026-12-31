"""Check the board fragment and every explicit entry of the pinned GKI defconfig."""
from pathlib import Path
import re
import sys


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


def check(source, wanted, actual):
    bad = []
    for name, value in wanted.items():
        present = actual.get(name, "n")
        if value != present:
            bad.append(name)
            print(f"::error::{source} {name} requires {value}, found {present}")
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
    sys.exit(main(*map(Path, sys.argv[1:])))
