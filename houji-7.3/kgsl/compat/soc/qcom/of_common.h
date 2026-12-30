/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef _KGSL_COMPAT_OF_COMMON_H
#define _KGSL_COMPAT_OF_COMMON_H
/* houji only ships with LPDDR5X, which the boot loader reports as 8. */
static inline int of_fdt_get_ddrtype(void) { return 8; }
#endif
