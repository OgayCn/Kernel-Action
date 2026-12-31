"""Check the board fragment and the explicit GKI built-ins and modules."""
from pathlib import Path
import re
import sys


def load(path):
    result = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if match := re.fullmatch(r"(CONFIG_\w+)=(.*)", line.strip()):
            result[match[1]] = match[2]
        elif match := re.fullmatch(r"# (CONFIG_\w+) is not set", line.strip()):
            result[match[1]] = "n"
    if not result:
        raise ValueError(f"empty configuration: {path}")
    return result


def check(source, wanted, actual):
    bad = []
    for name, value in wanted.items():
        present = actual.get(name, "n")
        if value != present and not (value == "m" and present == "y"):
            bad.append(name)
            print(f"::error::{source} {name} requires {value}, found {present}")
    print(f"{source} checked {len(wanted)} entries, {len(bad)} mismatches")
    return bad


if __name__ == "__main__":
    board, config = map(Path, sys.argv[1:])
    gki = load(config.parent / "arch/arm64/configs/gki_defconfig")
    requested = {k: v for k, v in gki.items() if v in ("y", "m")}
    if not requested:
        sys.exit("No enabled GKI symbols to check")
    actual = load(config)
    failures = check("houji", load(board), actual)
    failures += check("GKI", requested, actual)
    sys.exit(bool(failures))
