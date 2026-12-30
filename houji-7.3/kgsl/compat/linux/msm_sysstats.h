/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef _KGSL_COMPAT_MSM_SYSSTATS_H
#define _KGSL_COMPAT_MSM_SYSSTATS_H
#define sysstats_register_kgsl_stats_cb(cb) ((void)(cb))
#define sysstats_unregister_kgsl_stats_cb() do { } while (0)
#endif
