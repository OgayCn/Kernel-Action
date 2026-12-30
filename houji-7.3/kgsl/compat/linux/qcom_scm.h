/* SPDX-License-Identifier: GPL-2.0-only */
/* The vendor kernel's SCM calls, expressed with what 7.3 offers. */
#ifndef _KGSL_COMPAT_QCOM_SCM_H
#define _KGSL_COMPAT_QCOM_SCM_H
#include <linux/errno.h>
#include <linux/firmware/qcom/qcom_scm.h>

#define qcom_scm_kgsl_set_smmu_aperture(cb)	qcom_scm_set_gpu_smmu_aperture(cb)
#define qcom_scm_kgsl_init_regs(req)		qcom_scm_gpu_init_regs(req)
#define qcom_scm_pas_shutdown_retry(id)		qcom_scm_pas_shutdown(id)

/* No LPAC aperture call upstream; the driver then runs without LPAC. */
static inline int qcom_scm_kgsl_set_smmu_lpac_aperture(unsigned int cb) { return -EOPNOTSUPP; }
static inline int qcom_scm_kgsl_dcvs_tuning(u32 mingap, u32 penalty, u32 numbusy) { return -EOPNOTSUPP; }

/* Frequency scaling in the secure world is not used here. */
static inline int qcom_scm_io_reset(void) { return -EOPNOTSUPP; }
static inline bool qcom_scm_dcvs_core_available(void) { return false; }
static inline bool qcom_scm_dcvs_ca_available(void) { return false; }
static inline int qcom_scm_dcvs_reset(void) { return -EOPNOTSUPP; }
static inline int qcom_scm_dcvs_init_v2(phys_addr_t a, size_t s, int *v) { return -EOPNOTSUPP; }
static inline int qcom_scm_dcvs_init_ca_v2(phys_addr_t a, size_t s) { return -EOPNOTSUPP; }
static inline int qcom_scm_dcvs_update(int l, s64 t, s64 b) { return -EOPNOTSUPP; }
static inline int qcom_scm_dcvs_update_v2(int l, s64 t, s64 b) { return -EOPNOTSUPP; }
static inline int qcom_scm_dcvs_update_ca_v2(int l, s64 t, s64 b, int c) { return -EOPNOTSUPP; }
#endif
