/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef _KGSL_COMPAT_OF_COMMON_H
#define _KGSL_COMPAT_OF_COMMON_H
/*
 * Board-specific table selector only. Houji's SDE table maps key 8 to
 * bank value 3, matching Gen7.9.1 (16 - 13). No separate key 9 exists.
 * Never use this constant to report the bootloader's DRAM generation.
 */
static inline int of_fdt_get_ddrtype(void) { return 8; }
#endif
