#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Replay immediate disable, delayed IRQ workers and preclose on a synthetic N3 clock."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

sde, kernel = map(Path, sys.argv[1:])
msm = sde / "msm"
kms = msm / "sde/sde_kms.c"
crtc = msm / "sde/sde_crtc.c"
drm = kernel / "drivers/gpu/drm/drm_vblank.c"


def function(path, name):
    source = path.read_text(encoding="utf-8")
    match, = re.finditer(rf"^[\w][\w *\n]*\b{name}\([^;{{}}]*\)\s*\{{.*?^\}}", source, re.M | re.S)
    return f'#line {source.count(chr(10), 0, match.start()) + 1} "{path.name}"\n{match[0]}\n'


kick = function(kms, "sde_kms_commit")
finish = function(kms, "sde_kms_complete_commit")
assert kick.index("sde_kms_flip_vblank_get(") < kick.index("sde_crtc_commit_kickoff(")
assert finish.index("sde_kms_flip_vblank_put(") < finish.index("sde_kms_power_resource_is_enabled(")
for name in ("complete_commit", "msm_atomic_commit_tail"):
    tail = function(msm / "msm_atomic.c", name)
    assert tail.index("commit_modeset_enables(") < tail.index("msm_atomic_wait_for_commit_done(") < tail.index("->complete_commit(")
move = function(crtc, "sde_crtc_commit_kickoff")
assert move.index("sde_crtc->event = crtc->state->event;") < move.index("crtc->state->event = NULL;")
funcs = [(drm, name) for name in ("drm_update_vblank_count", "drm_crtc_vblank_count",
                                  "drm_crtc_accurate_vblank_count", "drm_crtc_send_vblank_event")]
funcs += [(crtc.with_suffix(".h"), "sde_crtc_has_flip_vblank"),
          (kms, "sde_kms_flip_vblank_get"), (kms, "sde_kms_flip_vblank_put"),
          (crtc, "sde_crtc_complete_flip")]
cmd = msm / "sde/sde_encoder_phys_cmd.c"
start = function(cmd, "sde_encoder_phys_cmd_trigger_start")
assert start.index("sde_cmd_flip_arm(") < start.index("sde_encoder_helper_trigger_start(")
done = function(cmd, "sde_encoder_phys_cmd_wait_for_commit_done")
assert done.index("_sde_encoder_phys_cmd_wait_for_wr_ptr(") < done.index("goto pair_flip;")
assert done.index("wait_for_idle:") < done.index("pair_flip:") < done.index("sde_cmd_flip_pair(")
assert done.count("return rc;") == 1
rd = function(cmd, "sde_encoder_phys_cmd_te_rd_ptr_irq")
assert rd.index("handle_vblank_virt(") < rd.index("wake_up_all(&cmd_enc->pending_vblank_wq)")
pair = [(cmd, name) for name in ("sde_cmd_rd_sample", "sde_cmd_flip_arm", "sde_cmd_flip_pair")]
with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp)
    for inc, unit, items in (("flip.inc", "flip", funcs), ("pair.inc", "rd-pair", pair)):
        (out / inc).write_text("".join(function(*item) for item in items), encoding="utf-8")
        exe = out / (unit + (".exe" if os.name == "nt" else ""))
        subprocess.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-O1", "-Wall",
                        "-Werror", "-UNDEBUG", "-I", tmp, str(Path(__file__).with_name(unit + ".c")),
                        "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True, timeout=10)
