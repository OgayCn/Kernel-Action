#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Host test of the pinned governor and CPUFreq state transitions with synthetic tables."""
from pathlib import Path
import os
import re
import runpy
import shlex
import subprocess
import sys
import tempfile

kernel, dtb = map(Path, sys.argv[1:])
test = runpy.run_path(str(Path(__file__).with_name("test-pmic.py")))
tree = test["props"](dtb.read_bytes(), {})
test["check_cpu_cooling"](tree, b"/soc@0")
trip = tree[test["limit"]]
cooling = tree[test["binding"]][b"cooling-device"]
driver = kernel / "drivers/thermal"
governor = (driver / "gov_step_wise.c").read_text()
freq = (driver / "cpufreq_cooling.c").read_text()
assert "CPUFREQ_IS_COOLING_DEV" in (kernel / "drivers/cpufreq/qcom-cpufreq-hw.c").read_text()
assert "of_cpufreq_cooling_register(policy)" in (kernel / "drivers/cpufreq/cpufreq.c").read_text()
assert "td->threshold = td->trip.temperature - td->trip.hysteresis;" in (driver / "thermal_core.c").read_text()


def function(text, name):
    match, = re.findall(r"^static [^\n]*\b"+name+r"\(.*?^}", text, re.M | re.S)
    return match


source = r"""
#include <assert.h>
#include <errno.h>
#include <limits.h>
#include <stdbool.h>
#include <stdio.h>
#define CONFIG_THERMAL_GOV_POWER_ALLOCATOR 1
#define CPUFREQ_TABLE_SORTED_ASCENDING 1
#define THERMAL_NO_TARGET ULONG_MAX
#define rcu_read_lock() ((void)0)
#define rcu_read_unlock() ((void)0)
#define em_perf_state_from_pd(p) (p)
#define dev_dbg(...) ((void)0)
#define min(x,y) ((x)<(y)?(x):(y))
#define clamp(x,l,h) ((x)<(l)?(l):min((x),(h)))
enum thermal_trend { THERMAL_TREND_STABLE, THERMAL_TREND_DROPPING, THERMAL_TREND_RAISING };
struct em_perf_state { unsigned frequency; };
struct cpufreq_policy { int freq_table_sorted; struct em_perf_state *freq_table; };
struct cpufreq_cooling_device {
    struct cpufreq_policy *policy;
    struct em_perf_state *em;
    unsigned long max_level, cpufreq_state;
    unsigned int qos_req;
};
struct thermal_cooling_device;
struct ops { int (*get_cur_state)(struct thermal_cooling_device *, unsigned long *); };
struct thermal_cooling_device { struct cpufreq_cooling_device *devdata; struct ops *ops; };
struct thermal_instance {
    struct thermal_cooling_device *cdev;
    unsigned long lower, upper, target;
    bool initialized;
};
static int result, calls;
static int freq_qos_update_request(unsigned int *request, unsigned int freq)
{
    calls++;
    if (result >= 0)
        *request = freq;
    return result;
}
"""
for name in ("cpufreq_get_cur_state", "get_state_freq", "cpufreq_set_cur_state", "get_target_state"):
    source += function(governor if name == "get_target_state" else freq, name)+"\n"
for key, value in {"TRIP": trip[b"temperature"], "HYST": trip[b"hysteresis"],
                   "LOW": cooling[4:8], "HIGH": cooling[8:]}.items():
    source += "#define %s %d\n" % (key, int.from_bytes(value, "big"))

source += r"""
static void replay(int mode)
{
    struct em_perf_state ascending[] = {{100}, {200}, {300}, {400}};
    struct em_perf_state descending[] = {{400}, {300}, {200}, {100}};
    struct cpufreq_policy policy = {mode == 1, mode == 1 ? ascending : descending};
    struct cpufreq_cooling_device device = {&policy, mode == 2 ? ascending : NULL, 3, 0, 400};
    struct ops ops = {cpufreq_get_cur_state};
    struct thermal_cooling_device cdev = {&device, &ops};
    struct thermal_instance instance = {&cdev, LOW, HIGH, THERMAL_NO_TARGET, false};
    int samples[] = {89999, 90000, 95000, 95000, 85000, 84999, 86000, 90000, 80000};
    unsigned long expected[] = {0, 1, 1, 1, 1, 0, 0, 1, 0};
    result = 1;
    calls = 0;
    int prev = 0, threshold = TRIP;
    assert(get_target_state(&instance, THERMAL_TREND_STABLE, true) == 1);
    for (unsigned i = 0; i < sizeof(samples)/sizeof(samples[0]); i++) {
        int t = samples[i];
        enum thermal_trend trend = t > prev ? THERMAL_TREND_RAISING :
                                   t < prev ? THERMAL_TREND_DROPPING : THERMAL_TREND_STABLE;
        bool throttle = t >= threshold;
        threshold = throttle ? TRIP - HYST : TRIP;
        instance.target = get_target_state(&instance, trend, throttle);
        instance.initialized = true;
        unsigned long state = instance.target == THERMAL_NO_TARGET ? 0 : instance.target;
        assert(state == expected[i]);
        assert(cpufreq_set_cur_state(&cdev, state) == 0);
        assert(device.qos_req == (expected[i] ? 300U : 400U));
        prev = t;
    }
    assert(calls == 4);
    assert(cpufreq_set_cur_state(&cdev, 4) == -EINVAL && calls == 4);
    for (unsigned target = 1; ; target--) {
        unsigned old = device.qos_req;
        result = -EIO;
        assert(cpufreq_set_cur_state(&cdev, target) == -EIO);
        assert(device.qos_req == old && device.cpufreq_state != target);
        result = 0;
        assert(cpufreq_set_cur_state(&cdev, target) == 0);
        assert(device.cpufreq_state == target && device.qos_req == (target ? 300U : 400U));
        if (!target)
            break;
    }
}
int main(void)
{
    for (int mode = 0; mode < 3; mode++)
        replay(mode);
    puts("PASS prime step-wise, 3 synthetic tables, hysteresis, QoS failures and explicit retries");
}
"""
with tempfile.TemporaryDirectory() as temp:
    src = Path(temp) / "prime.c"
    exe = src.with_suffix(".exe" if os.name == "nt" else "")
    src.write_text(source)
    subprocess.run([*shlex.split(os.environ.get("HOSTCC", "cc")), "-O2", "-UNDEBUG", "-Wall",
                    "-Wextra", "-Werror", src, "-o", exe], check=True, timeout=120)
    subprocess.run([exe], check=True, timeout=10)
