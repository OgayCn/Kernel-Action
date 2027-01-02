#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Replay the N3 connector's public timing list and mode metadata without panel I/O."""
from pathlib import Path
import os
import re
import runpy
import shlex
import struct
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
sde, kernel, dtb = map(Path, sys.argv[1:])
drm = kernel / "drivers/gpu/drm"
src = sde / "msm"
tree, _ = runpy.run_path(str(here.parent / "dts/n3-rgb.py"))["read"](dtb)
panel, = [n for n, a in tree.items() if a.get("mi,panel-id") == bytes.fromhex("00004e3300420d00")]
assert tree[panel]["qcom,mdss-dsi-panel-type"] == b"dsi_cmd_mode\0"
assert "qcom,dsi-dyn-clk-enable" not in tree[panel]
entries = {}
for node, attrs in tree.items():
    if not node.startswith(panel + "/qcom,mdss-dsi-display-timings/"):
        continue
    idx, = struct.unpack(">I", attrs["cell-index"])
    assert idx not in entries
    fields = "panel-width panel-height h-front-porch h-back-porch h-pulse-width h-sync-skew"
    fields += " v-front-porch v-back-porch v-pulse-width panel-framerate"
    entries[idx] = [struct.unpack(">I", attrs["qcom,mdss-dsi-"+f])[0] for f in fields.split()]
assert set(entries) == set(range(11))
data = "".join("{{" + ",".join(map(str, entries[i])) + "}, DSI_OP_CMD_MODE},\n" for i in range(11))


def fn(path, name):
    func, = re.findall(r"^(?:static |int |bool |void )+" + name + r"\([^;{}]*\)\s*\{[\s\S]*?^\}",
                       path.read_text(encoding="utf8"), re.M)
    return func + "\n"


modes = drm / "drm_modes.c"
dsi = src / "dsi/dsi_drm.c"
connector = src / "sde/sde_connector.c"
utils = src / "sde/sde_kms_utils.c"
flags = re.findall(r"^#define DSI_MODE_MATCH_.*$", (src / "dsi/dsi_display.h").read_text(), re.M)
lookup = fn(src / "dsi/dsi_display.c", "dsi_display_find_mode")
assert "unsigned int match_flags = DSI_MODE_MATCH_FULL_TIMINGS;" in lookup
assert re.search(r"if \(dyn_clk_caps->maintain_const_fps\)\s+match_flags = DSI_MODE_MATCH_ACTIVE_TIMINGS;", lookup)
body = (fn(modes, "drm_mode_vrefresh") + fn(modes, "drm_mode_match_timings") +
        fn(dsi, "dsi_convert_to_drm_mode") + fn(dsi, "convert_to_dsi_mode") +
        "\n".join(flags) + "\n" + fn(src / "dsi/dsi_display.c", "dsi_display_match_timings") +
        fn(drm / "drm_property.c", "drm_property_replace_global_blob") +
        fn(utils, "sde_kms_info_add_keyint") + fn(utils, "sde_kms_info_add_keystr") +
        (src / "mi_disp/mi_n3_mode.h").read_text(encoding="utf8").replace('#include "mi_panel_id.h"', '') +
        fn(connector, "mi_n3_build_modes") + fn(connector, "mi_n3_publish_modes"))
c = connector.read_text(encoding="utf8")
assert c.count("drm_property_blob_put(c_conn->n3_mode_blob);") == 2
install = fn(connector, "_sde_connector_install_properties")
assert install.index('"mi_mode_info"') < install.index("sde_connector_fill_modes(")
assert "DRM_MODE_PROP_BLOB | DRM_MODE_PROP_IMMUTABLE" in install
fill = fn(connector, "sde_connector_fill_modes")
assert fill.index("CONNECTOR_PROP_MODE_INFO") < fill.index("mi_n3_publish_modes(")
for caller in ("dsi_connector_get_modes", "dsi_bridge_mode_fixup"):
    path = fn(dsi, caller)
    assert path.index("dsi_convert_to_drm_mode(") < path.index("mi_n3_name_mode(")

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    (tmp / "rows.inc").write_text(data, encoding="ascii")
    (tmp / "modes.inc").write_text(body, encoding="utf8")
    binary = tmp / ("modes.exe" if os.name == "nt" else "modes")
    subprocess.run([*shlex.split(os.getenv("HOSTCC", "cc")), "-std=gnu11", "-Wall", "-Werror",
                    "-O1", "-UNDEBUG", "-I", td, str(here / "n3-modes.c"), "-o", str(binary)], check=True)
    subprocess.run([str(binary)], check=True, timeout=15)
