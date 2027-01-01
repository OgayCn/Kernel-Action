#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the SDE install dispatch before the long build. No Kbuild or module data."""
from pathlib import Path
import subprocess as sp
import tempfile

root = Path(__file__).resolve().parents[1]
source = (root/"probe.sh").read_text(encoding="utf8")
setup = source[:source.index("here=$(cd")]
dispatch = source[source.index("  if [[ $install_mode == --joint-guest"):]
dispatch = dispatch[:dispatch.index("\n  exit 0")]
script = r"""
export GITHUB_ACTIONS=true RUNNER_TEMP=$PWD GITHUB_WORKSPACE=$PWD/work
k=$PWD/k
w=$PWD
s=$PWD/source
here=$PWD
out=$PWD/joint-sde
make() { echo "make $*" >> calls; }
modinfo() { case "$2" in name) echo vkms;; depends) echo;; *) exit 3;; esac; }
bash() { echo "helper $*" >> calls; }
install() { echo "install $*" >> calls; }
""" + setup + dispatch + "\n"


def check(mode, joint, board, expect, valid=True):
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        for path in ("work/out", "k/drivers/gpu/drm/vkms", "source/msm", "joint-sde"):
            (d/path).mkdir(parents=True)
        if joint:
            (d/"joint-guest/lib/modules").mkdir(parents=True)
        if board:
            (d/"m/lib/modules").mkdir(parents=True)
        if valid:
            (d/"k/Module.symvers").write_bytes(b"fixture\n")
        (d/"source/msm/Module.symvers").touch()
        (d/"calls").touch()
        p = sp.run(["bash", "-s", "--", "k", "unused", *mode], input=script.encode(),
                   capture_output=True, cwd=tmp, timeout=15)
        calls = (d/"calls").read_text().splitlines()
        assert (p.returncode == 0) == (expect != "error"), (mode, p.stderr)
        assert (d/"joint-sde/Module.symvers").exists() == (expect == "joint")
        if expect == "joint":
            assert len(calls) == 1 and "joint-guest" in calls[0] and "modules_install" in calls[0]
        elif expect == "board":
            assert [c.split()[0] for c in calls] == ["make", "helper", "install"]
            assert "vkms" in calls[0] and "install-test-module.sh" in calls[1]
        else:
            assert not calls


for a in (True, False):
    for b in (True, False):
        check([], a, b, "none")
        check(["--joint-guest"], a, b, "joint" if a else "error")
        check(["--board-ci"], a, b, "board" if b else "error")
check(["--bad"], True, True, "error")
check(["--board-ci", "--joint-guest"], True, True, "error")
check(["--joint-guest"], True, True, "error", valid=False)
check(["--board-ci"], True, True, "error", valid=False)
print("PASS 16 SDE install-mode cases, including simultaneous output trees")
