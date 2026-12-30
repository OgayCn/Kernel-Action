/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef _KGSL_COMPAT_DCVS_H
#define _KGSL_COMPAT_DCVS_H
#include <linux/errno.h>
#include <linux/types.h>
/* L3 votes are an optimisation; the driver copes without a voter. */
enum dcvs_hw_type { DCVS_DDR, DCVS_LLCC, DCVS_L3 };
enum dcvs_path_type { DCVS_SLOW_PATH, DCVS_FAST_PATH };
struct dcvs_freq { u32 ib; u32 ab; enum dcvs_hw_type hw_type; };
static inline int qcom_dcvs_register_voter(const char *n, enum dcvs_hw_type h, enum dcvs_path_type p) { return -ENODEV; }
static inline int qcom_dcvs_unregister_voter(const char *n, enum dcvs_hw_type h, enum dcvs_path_type p) { return 0; }
static inline int qcom_dcvs_update_votes(const char *n, struct dcvs_freq *v, u32 m, enum dcvs_path_type p) { return -ENODEV; }
static inline int qcom_dcvs_hw_minmax_get(enum dcvs_hw_type h, u32 *min, u32 *max) { return -ENODEV; }
#endif
