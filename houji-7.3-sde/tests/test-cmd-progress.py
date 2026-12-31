#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Host-only extraction replay. Never opens a DRM device or a trace."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
src = Path(sys.argv[1]) / "msm/sde"
names = ("sde_encoder.c", "sde_encoder.h", "sde_encoder_phys_cmd.c", "sde_crtc.c")
enc, h, cmd, crtc = ((src / name).read_text(encoding="utf-8") for name in names)


def extract(text, name):
    found, = re.findall(rf"^\w[\w *\n]*\b{name}\([^;{{}}]*\)\s*\{{.*?^\}}", text, re.S | re.M)
    return found + "\n"


def statements(text, names):
    return "".join(extract(text, name) for name in names.split())


kick = extract(crtc, "sde_crtc_commit_kickoff")
assert kick.index("sde_cmd_note_commit(") < kick.index("sde_encoder_kickoff(")
assert 'debugfs_create_file("cmd_progress", 0400' in enc
assert "DEFINE_SHOW_ATTRIBUTE(sde_cmd_progress)" in enc
assert "sde_enc->ctl_done_supported && sde_enc->num_phys_encs == 1" in enc
hook = extract(crtc, "sde_cmd_note_commit")
assert "event" not in hook
report = extract(crtc, "sde_cmd_boot_sample")
assert 'module_param_named(houji_native_report, houji_native_report, bool, 0444)' in crtc
assert all(s not in report for s in ("spin_lock", "mutex", "plane", "fence_list", "schedule_work"))
debug = extract(enc, "sde_cmd_progress_show")
assert "ops." not in debug and "lock" not in debug and "printk" not in debug
with tempfile.TemporaryDirectory() as tmp:
    target = Path(tmp)
    (target / "stats.h").write_text(
        re.search(r"^struct sde_cmd_progress \{.*?^\};", h, re.S | re.M)[0] + "\n",
        encoding="utf-8")
    (target / "replay.inc").write_text(
        report + hook + debug + statements(enc, "sde_encoder_helper_trigger_start sde_encoder_helper_wait_for_irq")
        + statements(cmd, "_sde_encoder_phys_signal_frame_done sde_encoder_phys_cmd_ctl_done_irq "
                    "sde_encoder_phys_cmd_wr_ptr_irq _sde_encoder_phys_cmd_is_scheduler_idle "
                    "sde_encoder_phys_cmd_trigger_start"), encoding="utf-8")
    exe = target / ("cmd-progress.exe" if os.name == "nt" else "cmd-progress")
    subprocess.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-O1", "-Wall",
                    "-Werror", "-UNDEBUG", "-I", tmp, str(here / "cmd-progress.c"),
                    "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True, timeout=10)
