#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Run the patched event framework with synchronous clients, no kernel or audio I/O."""
import os
from pathlib import Path
import shlex
import subprocess as sp
import sys
import tempfile

audio = Path(sys.argv[1]) / "techpacks-conn/src/audio-kernel"
events = (audio / "soc/snd_event.c").read_text()
events = events[events.index("struct snd_event_client {"):events.index("MODULE_LICENSE")]
header = (audio / "include/soc/snd_event.h").read_text()
ops = header[header.index("struct snd_event_ops {"):header.index("#ifdef CONFIG_SND_EVENT")]
machine = (audio / "asoc/pineapple.c").read_text()
assert machine.count("snd_card_notify_user(SND_CARD_STATUS_ONLINE)") == 1
assert "snd_card_set_card_status(" not in machine
assert "snd_soc_unregister_card(" not in machine
assert "codec_reg_done" not in machine
assert machine.index("msm_common_snd_init(") < machine.index("devm_snd_soc_register_card(")
model = Path(__file__).with_suffix(".c").read_text()
lpi = Path(__file__).with_name("houji-lpi-events.c").read_text()
client = lpi[lpi.index("static int lpi_check_power"):lpi.index("EXPORT_SYMBOL_GPL(")]
assert not any(word in client for word in ("ioremap", "clk_disable", "pinctrl_register", "gpiochip_add"))
with tempfile.TemporaryDirectory() as d:
    src = Path(d) / "test.c"
    src.write_text(model.replace("/* EVENTS */", ops + events).replace("/* LPI */", client))
    exe = src.with_suffix(".exe" if os.name == "nt" else "")
    sp.run(shlex.split(os.environ.get("HOSTCC", "cc")) + [
        "-std=gnu11", "-Wall", "-Werror", "-O2", str(src), "-o", str(exe)], check=True)
    sp.run([exe], check=True)
