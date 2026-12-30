/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef _KGSL_COMPAT_MSM_PERFORMANCE_H
#define _KGSL_COMPAT_MSM_PERFORMANCE_H
enum { MSM_PERF_GFX };
enum { MSM_PERF_QUEUE, MSM_PERF_SUBMIT, MSM_PERF_RETIRED };
#define msm_perf_events_update(...) do { } while (0)
#endif
