#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise actual registration and rollback functions with fault-injecting stand-ins."""
from pathlib import Path
import os
import shlex
import subprocess as sp
import sys
import tempfile

root = Path(sys.argv[1])
audio = root / "techpacks-conn/src/audio-kernel"
display = root / "techpacks-mm/src/mm-drivers/msm_ext_display/src/msm_ext_display.c"
swr = (audio / "soc/soundwire.c").read_text()
wcd = (audio / "asoc/codecs/wcd9xxx-core-init.c").read_text()
lpass = (audio / "asoc/codecs/lpass-cdc/lpass-cdc.c").read_text()
external = display.read_text()
assert '"houji-swr"' in swr and '"soundwire"' not in swr and "soundwire_dev" not in swr
assert "module_platform_driver(this_driver)" in external
assert "devm_extcon_dev_unregister(" not in external


def block(source, start, end):
    i = source.index(start)
    return source[i:source.index(end, i)]


drivers = "\n".join([
    block(swr, "static void __exit soundwire_exit(", "module_init(soundwire_init)"),
    block(wcd, "static int __init wcd9xxx_core_init(", "module_exit(wcd9xxx_core_exit)"),
    block(lpass, "static int __init lpass_cdc_init(", "module_exit(lpass_cdc_exit)"),
    block(external, "static int msm_ext_disp_probe(", "static const struct of_device_id msm_ext_dt_match"),
])
model = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
#define __init
#define __exit
#define module_init(x)
static int active, nth, fail;
static int add(int bit)
{
	assert(active == bit - 1);
	if (++nth == fail)
		return -EIO;
	active |= bit;
	return 0;
}
static void drop(int bit)
{
	assert(active == (bit << 1) - 1);
	active &= ~bit;
}
#define bus_register(bus) add(1)
#define bus_unregister(bus) drop(1)
#define msm_cdc_pinctrl_drv_init() add(1)
#define msm_cdc_pinctrl_drv_exit() drop(1)
#define wcd9xxx_irq_drv_init() add(2)
#define wcd9xxx_irq_drv_exit() drop(2)
#define wcd9xxx_init() add(4)
#define wcd9xxx_exit() drop(4)
#define lpass_cdc_drv_init() add(1)
#define lpass_cdc_drv_exit() drop(1)
#define lpass_cdc_clk_rsc_mgr_init() add(2)
#define lpass_cdc_clk_rsc_mgr_exit() drop(2)

struct platform_device { struct { int of_node; } dev; void *data; };
struct msm_ext_disp_data { int id; };
struct msm_ext_disp {
	struct platform_device *pdev;
	int lock, display_list;
	struct { int type; } current_codec;
	struct msm_ext_disp_data ext_disp_data;
};
static struct msm_ext_disp state;
#define MSM_EXT_DISP_MAX_CODECS 3
#define EXT_DISPLAY_TYPE_MAX 5
#define platform_set_drvdata(p,x) ((p)->data=(x))
#define platform_get_drvdata(p) ((p)->data)
#define container_of(p,t,m) ((t *)((char *)(p) - offsetof(t,m)))
#define devm_kzalloc(d,s,f) (++nth == fail ? NULL : &state)
#define mutex_init(p) assert(++*(p) == 1)
#define mutex_destroy(p) assert(--*(p) == 0)
#define INIT_LIST_HEAD(p) (*(p)=1)
#define msm_ext_disp_extcon_register(d,id) add(1 << (id))
static int populate(void)
{
	assert(state.pdev->data == &state.ext_disp_data && state.lock == 1);
	assert(state.display_list && state.current_codec.type == EXT_DISPLAY_TYPE_MAX);
	assert(!add(8));
	return ++nth == fail ? -EIO : 0;
}
#define of_platform_populate(n,t,x,d) populate()
#define of_platform_depopulate(d) do { assert(state.lock); drop(8); } while (0)

/* DRIVERS */
static void simulate(int (*init)(void), void (*exit_fn)(void), int steps)
{
	for (fail = 0; fail <= steps; fail++) {
		nth = 0;
		int ret = init();
		if (fail)
			assert(ret == -EIO);
		else {
			assert(!ret && nth == steps);
			exit_fn();
		}
		assert(!active);
	}
}
int main(void)
{
	simulate(soundwire_init, soundwire_exit, 1);
	simulate(lpass_cdc_init, lpass_cdc_exit, 2);
	simulate(wcd9xxx_core_init, wcd9xxx_core_exit, 3);
	struct platform_device p = { .dev = {1} };
	for (fail = 0; fail <= 6; fail++) {
		if (fail == 5)
			continue; /* the first child exists before populate fails */
		state = (struct msm_ext_disp){0};
		nth = 0;
		int ret = msm_ext_disp_probe(&p);
		if (fail)
			assert(ret == (fail == 1 ? -ENOMEM : -EIO));
		else {
			assert(!ret && active == 15);
			msm_ext_disp_remove(&p);
		}
		assert(!state.lock && !p.data && !(active & 8));
		active = 0; /* registered extcon entries are managed by devres */
	}
	puts("PASS SoundWire, LPASS, WCD and display registration/unwind including partial child population");
	return 0;
}
"""
with tempfile.TemporaryDirectory() as d:
    src = Path(d) / "test.c"
    src.write_text(model.replace("/* DRIVERS */", drivers))
    exe = src.with_suffix(".exe" if os.name == "nt" else "")
    sp.run(shlex.split(os.environ.get("HOSTCC", "cc")) + [
        "-std=gnu11", "-O2", "-Wall", "-Werror", str(src), "-o", str(exe)], check=True)
    sp.run([exe], check=True)
