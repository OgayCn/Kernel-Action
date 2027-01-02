#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the 7.3 DRM core, SDE transition helpers and Xiaomi follower together."""
import os
from pathlib import Path
import re
import shlex
import subprocess as sp
import sys
import tempfile

sde, kernel = map(Path, sys.argv[1:])
here = Path(__file__).resolve().parent
touch = here.parents[1] / "houji-7.3/touch-vendor"
display = (sde/"msm/dsi/dsi_display.c").read_text(encoding="utf8")
panel = (sde/"msm/dsi/dsi_panel.c").read_text(encoding="utf8")
core = (kernel/"drivers/gpu/drm/drm_panel.c").read_text(encoding="utf8")


def function(source, name):
    match, = re.findall(r"^(?:static )?(?:int|void) " + name + r"\([^;]*?\n\{.*?^\}", source, re.S | re.M)
    return match + "\n"


assert "devm_drm_panel_alloc(parent," in panel and "panel->drm_panel.dev =" not in panel
assert "static const struct drm_panel_funcs dsi_drm_panel_funcs = { };" in panel
assert "drm_panel.backlight =" not in panel
assert function(display, "dsi_display_enable").count("houji_panel_followers_ready(display);") == 2
assert "houji_panel_followers_off(display->panel);" in function(display, "dsi_display_enable")
assert "houji_panel_followers_commit(display, rc);" in function(display, "dsi_display_post_enable")
for fn in ("dsi_display_disable", "dsi_display_unprepare"):
    assert "houji_panel_followers_stop(display);" in function(display, fn)
assert "houji_panel_followers_off(panel);" in function(panel, "dsi_panel_put")
source = "".join(function(core, "drm_panel_" + op) for op in
                 ("prepare", "enable", "disable", "unprepare", "add_follower", "remove_follower"))
source += function(panel, "houji_panel_followers_off")
source += "".join(function(display, "houji_panel_followers_" + op) for op in ("ready", "commit", "stop"))
with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    (tmp/"follow.inc").write_text(source, encoding="utf8")
    exe = tmp/("follow.exe" if os.name == "nt" else "follow")
    sp.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-Wall", "-Werror", "-UNDEBUG",
            "-O2", "-I", tmp, "-I", touch, here/"followers.c", "-o", exe], check=True)
    sp.run([exe], check=True, timeout=10)
