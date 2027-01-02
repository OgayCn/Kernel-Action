// SPDX-License-Identifier: GPL-2.0-only
/*
 * houji_iface_probe - passive logger at the scheduler userspace interface on
 * the v846 6.1 baseline (v2).
 *
 * Observed interfaces (arguments, return values and call flow are untouched):
 *   - open/release/ioctl/mmap of /dev/metis, /dev/metis_link, /dev/migt,
 *     /dev/xr_fbt and /dev/xr_perf_actuator;
 *   - reads and writes of module parameters (param_attr_show/store), e.g.
 *     /sys/module/metis/parameters/* and /sys/module/migt/parameters/*;
 *   - open/read/write of the proc files created by metis, migt and
 *     mi_schedule: /proc/migt/**, /proc/package/**, /proc/show_metis_schlat
 *     and /proc/show_mi_art_mutex_info.
 *
 * Records are kept in a ring buffer in kernel memory and can be read by root
 * from /proc/houji_iface. Nothing is written to the filesystem.
 *
 * Device node callbacks are resolved when the owning module becomes live
 * (metis, migt, os_cpu_perf_actuator). The generic procfs and module
 * parameter probes are built-in symbols and are registered at late_initcall.
 */
#include <linux/dcache.h>
#include <linux/fs.h>
#include <linux/init.h>
#include <linux/kernel.h>
#include <linux/kprobes.h>
#include <linux/mm.h>
#include <linux/module.h>
#include <linux/notifier.h>
#include <linux/proc_fs.h>
#include <linux/ptrace.h>
#include <linux/sched.h>
#include <linux/seq_file.h>
#include <linux/spinlock.h>
#include <linux/string.h>
#include <linux/timekeeping.h>
#include <linux/types.h>
#include <linux/uaccess.h>

#define HOUJI_LOG_MAX 8192
#define HOUJI_DETAIL_LEN 48
#define HOUJI_VALUE_LEN 32

enum houji_iface_kind {
	HOUJI_IF_METIS_OPEN,
	HOUJI_IF_METIS_RELEASE,
	HOUJI_IF_METIS_IOCTL,
	HOUJI_IF_METIS_MMAP,
	HOUJI_IF_LINK_OPEN,
	HOUJI_IF_LINK_RELEASE,
	HOUJI_IF_LINK_IOCTL,
	HOUJI_IF_LINK_MMAP,
	HOUJI_IF_MIGT_OPEN,
	HOUJI_IF_MIGT_RELEASE,
	HOUJI_IF_MIGT_IOCTL,
	HOUJI_IF_MIGT_MMAP,
	HOUJI_IF_XR_FBT_OPEN,
	HOUJI_IF_XR_FBT_RELEASE,
	HOUJI_IF_XR_FBT_IOCTL,
	HOUJI_IF_ACTUATOR_OPEN,
	HOUJI_IF_ACTUATOR_RELEASE,
	HOUJI_IF_ACTUATOR_IOCTL,
	HOUJI_IF_PARAM_SHOW,
	HOUJI_IF_PARAM_STORE,
	HOUJI_IF_PROC_OPEN,
	HOUJI_IF_PROC_READ,
	HOUJI_IF_PROC_WRITE,
	HOUJI_IF_KIND_NR,
};

static const char * const houji_kind_names[HOUJI_IF_KIND_NR] = {
	"metis_open", "metis_release", "metis_ioctl", "metis_mmap",
	"metis_link_open", "metis_link_release", "metis_link_ioctl",
	"metis_link_mmap",
	"migt_open", "migt_release", "migt_ioctl", "migt_mmap",
	"xr_fbt_open", "xr_fbt_release", "xr_fbt_ioctl",
	"perf_actuator_open", "perf_actuator_release", "perf_actuator_ioctl",
	"param_show", "param_store",
	"proc_open", "proc_read", "proc_write",
};

/* per-call data for the device file-operation probes */
struct houji_call_data {
	u64 entry_ns;
	u64 arg;
	u32 cmd;
	u8 kind;
};

/* per-call data for the module parameter probes */
struct houji_param_data {
	u64 entry_ns;
	u64 len;
	const char *buf;
	u8 kind;
	u8 is_show;
	char detail[HOUJI_DETAIL_LEN];
	char value[HOUJI_VALUE_LEN];
};

/* per-call data for the procfs probes */
struct houji_proc_data {
	u64 entry_ns;
	u64 ubuf;
	u64 count;
	u8 kind;
	char detail[HOUJI_DETAIL_LEN];
};

struct houji_log_entry {
	u64 ts_ns;
	u64 dur_ns;
	u64 seq;
	u64 arg;
	s64 ret;
	u32 cmd;
	s32 tgid;
	s32 pid;
	u8 kind;
	char comm[TASK_COMM_LEN];
	char detail[HOUJI_DETAIL_LEN];
	char value[HOUJI_VALUE_LEN];
};

static struct houji_log_entry houji_log[HOUJI_LOG_MAX];
static struct houji_log_entry houji_snapshot[HOUJI_LOG_MAX];
static DEFINE_SPINLOCK(houji_log_lock);
static u64 houji_log_total;
static u64 houji_log_overwritten;

static u32 houji_registered_count;
static u32 houji_register_errors;
static u64 houji_registered_ns;

static void houji_store_bytes(char *dst, size_t dstlen, const void *src,
			      size_t srclen)
{
	const unsigned char *s = src;
	size_t i, n = min_t(size_t, srclen, dstlen - 1);

	for (i = 0; i < n; i++)
		dst[i] = (s[i] > 0x20 && s[i] < 0x7f) ? (char)s[i] : '.';
	dst[n] = '\0';
}

static void houji_store_str(char *dst, size_t dstlen, const char *src)
{
	houji_store_bytes(dst, dstlen, src, src ? strlen(src) : 0);
}

static void houji_log_record(u8 kind, u64 entry_ns, u64 arg, s64 ret, u32 cmd,
			     const char *detail, const char *value)
{
	unsigned long flags;
	struct houji_log_entry *e;
	u64 seq;

	spin_lock_irqsave(&houji_log_lock, flags);
	seq = houji_log_total++;
	e = &houji_log[seq % HOUJI_LOG_MAX];
	if (seq >= HOUJI_LOG_MAX)
		houji_log_overwritten++;
	e->ts_ns = ktime_get_ns();
	e->dur_ns = e->ts_ns - entry_ns;
	e->seq = seq;
	e->arg = arg;
	e->ret = ret;
	e->cmd = cmd;
	e->tgid = current->tgid;
	e->pid = current->pid;
	e->kind = kind;
	memcpy(e->comm, current->comm, TASK_COMM_LEN);
	e->comm[TASK_COMM_LEN - 1] = '\0';
	houji_store_str(e->detail, sizeof(e->detail), detail);
	houji_store_str(e->value, sizeof(e->value), value);
	spin_unlock_irqrestore(&houji_log_lock, flags);
}

/* ---- device file-operation probes ---- */

#define HOUJI_ARG_NONE 0
#define HOUJI_ARG_IOCTL 1
#define HOUJI_ARG_OPEN 2
#define HOUJI_ARG_MMAP 3

#define HOUJI_DEV_ENTRY(_name, _kind, _mode)				\
static int _name(struct kretprobe_instance *ri, struct pt_regs *regs)	\
{									\
	struct houji_call_data *d = (struct houji_call_data *)ri->data;	\
									\
	d->entry_ns = ktime_get_ns();					\
	d->cmd = 0;							\
	d->arg = 0;							\
	d->kind = (_kind);						\
	if ((_mode) == HOUJI_ARG_IOCTL) {				\
		d->cmd = (u32)regs->regs[1];				\
		d->arg = (u64)regs->regs[2];				\
	} else if ((_mode) == HOUJI_ARG_OPEN) {				\
		d->cmd = (u32)((struct file *)regs->regs[1])->f_flags;	\
	} else if ((_mode) == HOUJI_ARG_MMAP) {				\
		struct vm_area_struct *vma =				\
			(struct vm_area_struct *)regs->regs[1];		\
									\
		d->cmd = (u32)(vma->vm_end - vma->vm_start);		\
		d->arg = (u64)vma->vm_flags;				\
	}								\
	return 0;							\
}

HOUJI_DEV_ENTRY(houji_entry_metis_open, HOUJI_IF_METIS_OPEN, HOUJI_ARG_OPEN)
HOUJI_DEV_ENTRY(houji_entry_metis_release, HOUJI_IF_METIS_RELEASE, HOUJI_ARG_NONE)
HOUJI_DEV_ENTRY(houji_entry_metis_ioctl, HOUJI_IF_METIS_IOCTL, HOUJI_ARG_IOCTL)
HOUJI_DEV_ENTRY(houji_entry_metis_mmap, HOUJI_IF_METIS_MMAP, HOUJI_ARG_MMAP)
HOUJI_DEV_ENTRY(houji_entry_link_open, HOUJI_IF_LINK_OPEN, HOUJI_ARG_OPEN)
HOUJI_DEV_ENTRY(houji_entry_link_release, HOUJI_IF_LINK_RELEASE, HOUJI_ARG_NONE)
HOUJI_DEV_ENTRY(houji_entry_link_ioctl, HOUJI_IF_LINK_IOCTL, HOUJI_ARG_IOCTL)
HOUJI_DEV_ENTRY(houji_entry_link_mmap, HOUJI_IF_LINK_MMAP, HOUJI_ARG_MMAP)
HOUJI_DEV_ENTRY(houji_entry_migt_open, HOUJI_IF_MIGT_OPEN, HOUJI_ARG_OPEN)
HOUJI_DEV_ENTRY(houji_entry_migt_release, HOUJI_IF_MIGT_RELEASE, HOUJI_ARG_NONE)
HOUJI_DEV_ENTRY(houji_entry_migt_ioctl, HOUJI_IF_MIGT_IOCTL, HOUJI_ARG_IOCTL)
HOUJI_DEV_ENTRY(houji_entry_migt_mmap, HOUJI_IF_MIGT_MMAP, HOUJI_ARG_MMAP)
HOUJI_DEV_ENTRY(houji_entry_xr_fbt_open, HOUJI_IF_XR_FBT_OPEN, HOUJI_ARG_OPEN)
HOUJI_DEV_ENTRY(houji_entry_xr_fbt_release, HOUJI_IF_XR_FBT_RELEASE, HOUJI_ARG_NONE)
HOUJI_DEV_ENTRY(houji_entry_xr_fbt_ioctl, HOUJI_IF_XR_FBT_IOCTL, HOUJI_ARG_IOCTL)
HOUJI_DEV_ENTRY(houji_entry_actuator_open, HOUJI_IF_ACTUATOR_OPEN, HOUJI_ARG_OPEN)
HOUJI_DEV_ENTRY(houji_entry_actuator_release, HOUJI_IF_ACTUATOR_RELEASE, HOUJI_ARG_NONE)
HOUJI_DEV_ENTRY(houji_entry_actuator_ioctl, HOUJI_IF_ACTUATOR_IOCTL, HOUJI_ARG_IOCTL)

static int houji_dev_ret(struct kretprobe_instance *ri, struct pt_regs *regs)
{
	struct houji_call_data *d = (struct houji_call_data *)ri->data;

	houji_log_record(d->kind, d->entry_ns, d->arg,
			 (s64)(long)regs_return_value(regs), d->cmd, NULL, NULL);
	return 0;
}

struct houji_dev_probe {
	struct kretprobe rp;
	const char *module;
	bool registered;
};

#define HOUJI_DEV_PROBE(_module, _symbol, _entry)			\
	{								\
		.rp = {							\
			.kp.symbol_name = (_symbol),			\
			.handler = houji_dev_ret,			\
			.entry_handler = (_entry),			\
			.maxactive = 64,				\
			.data_size = sizeof(struct houji_call_data),	\
		},							\
		.module = (_module),					\
	}

static struct houji_dev_probe houji_dev_probes[] = {
	HOUJI_DEV_PROBE("metis", "metis_open", houji_entry_metis_open),
	HOUJI_DEV_PROBE("metis", "metis_release", houji_entry_metis_release),
	HOUJI_DEV_PROBE("metis", "metis_ioctl", houji_entry_metis_ioctl),
	HOUJI_DEV_PROBE("metis", "metis_mmap", houji_entry_metis_mmap),
	HOUJI_DEV_PROBE("metis", "metis_link_open", houji_entry_link_open),
	HOUJI_DEV_PROBE("metis", "metis_link_release", houji_entry_link_release),
	HOUJI_DEV_PROBE("metis", "metis_link_ioctl", houji_entry_link_ioctl),
	HOUJI_DEV_PROBE("metis", "metis_link_mmap", houji_entry_link_mmap),
	HOUJI_DEV_PROBE("migt", "migt_open", houji_entry_migt_open),
	HOUJI_DEV_PROBE("migt", "migt_release", houji_entry_migt_release),
	HOUJI_DEV_PROBE("migt", "migt_ioctl", houji_entry_migt_ioctl),
	HOUJI_DEV_PROBE("migt", "migt_mmap", houji_entry_migt_mmap),
	HOUJI_DEV_PROBE("os_cpu_perf_actuator", "xr_fbt_open",
			houji_entry_xr_fbt_open),
	HOUJI_DEV_PROBE("os_cpu_perf_actuator", "xr_fbt_release",
			houji_entry_xr_fbt_release),
	HOUJI_DEV_PROBE("os_cpu_perf_actuator", "xr_fbt_ioctl",
			houji_entry_xr_fbt_ioctl),
	HOUJI_DEV_PROBE("os_cpu_perf_actuator", "perf_actuator_open",
			houji_entry_actuator_open),
	HOUJI_DEV_PROBE("os_cpu_perf_actuator", "perf_actuator_release",
			houji_entry_actuator_release),
	HOUJI_DEV_PROBE("os_cpu_perf_actuator", "perf_actuator_ioctl",
			houji_entry_actuator_ioctl),
};

/* ---- module parameter probes ---- */

static void houji_fill_param_detail(struct houji_param_data *d,
				    struct module_attribute *mattr,
				    struct module_kobject *mk)
{
	const char *modname = (mk && mk->mod) ? mk->mod->name : "?";
	const char *pname = mattr ? mattr->attr.name : NULL;

	if (pname)
		snprintf(d->detail, sizeof(d->detail), "%s:%s", modname, pname);
	else
		snprintf(d->detail, sizeof(d->detail), "%s:?", modname);
}

static int houji_entry_param_show(struct kretprobe_instance *ri,
				  struct pt_regs *regs)
{
	struct houji_param_data *d = (struct houji_param_data *)ri->data;
	struct module_attribute *mattr =
		(struct module_attribute *)regs->regs[0];
	struct module_kobject *mk = (struct module_kobject *)regs->regs[1];

	d->entry_ns = ktime_get_ns();
	d->kind = HOUJI_IF_PARAM_SHOW;
	d->is_show = 1;
	d->buf = (const char *)regs->regs[2];
	d->len = 0;
	d->value[0] = '\0';
	houji_fill_param_detail(d, mattr, mk);
	return 0;
}

static int houji_entry_param_store(struct kretprobe_instance *ri,
				   struct pt_regs *regs)
{
	struct houji_param_data *d = (struct houji_param_data *)ri->data;
	struct module_attribute *mattr =
		(struct module_attribute *)regs->regs[0];
	struct module_kobject *mk = (struct module_kobject *)regs->regs[1];
	const char *buf = (const char *)regs->regs[2];
	u64 len = (u64)regs->regs[3];

	d->entry_ns = ktime_get_ns();
	d->kind = HOUJI_IF_PARAM_STORE;
	d->is_show = 0;
	d->buf = buf;
	d->len = len;
	d->value[0] = '\0';
	houji_fill_param_detail(d, mattr, mk);
	if (buf && len)
		houji_store_bytes(d->value, sizeof(d->value), buf,
				  min_t(size_t, (size_t)len, HOUJI_VALUE_LEN - 1));
	return 0;
}

static int houji_param_ret(struct kretprobe_instance *ri, struct pt_regs *regs)
{
	struct houji_param_data *d = (struct houji_param_data *)ri->data;
	s64 ret = (s64)(long)regs_return_value(regs);

	if (d->is_show && d->buf && ret > 0)
		houji_store_bytes(d->value, sizeof(d->value), d->buf,
				  min_t(size_t, (size_t)ret, HOUJI_VALUE_LEN - 1));
	houji_log_record(d->kind, d->entry_ns, d->len, ret, 0, d->detail,
			 d->value[0] ? d->value : NULL);
	return 0;
}

struct houji_param_probe {
	struct kretprobe rp;
	bool registered;
};

static struct houji_param_probe houji_param_probes[] = {
	{
		.rp = {
			.kp.symbol_name = "param_attr_show",
			.handler = houji_param_ret,
			.entry_handler = houji_entry_param_show,
			.maxactive = 64,
			.data_size = sizeof(struct houji_param_data),
		},
	},
	{
		.rp = {
			.kp.symbol_name = "param_attr_store",
			.handler = houji_param_ret,
			.entry_handler = houji_entry_param_store,
			.maxactive = 64,
			.data_size = sizeof(struct houji_param_data),
		},
	},
};

/* ---- procfs probes ---- */

static bool houji_proc_is_target(struct file *file, char *out, size_t outlen)
{
	struct dentry *de, *parent;
	const char *name, *pname, *gname = "";

	if (!file || !file->f_path.dentry)
		return false;
	de = file->f_path.dentry;
	name = (const char *)de->d_name.name;
	parent = de->d_parent;
	pname = parent ? (const char *)parent->d_name.name : "";
	if (parent && parent->d_parent)
		gname = (const char *)parent->d_parent->d_name.name;

	if (!strcmp(gname, "migt") || !strcmp(gname, "package") ||
	    !strcmp(pname, "migt") || !strcmp(pname, "package")) {
		snprintf(out, outlen, "%s/%s", pname, name);
		return true;
	}
	if (!strcmp(name, "show_metis_schlat") ||
	    !strcmp(name, "show_mi_art_mutex_info")) {
		snprintf(out, outlen, "%s", name);
		return true;
	}
	return false;
}

static int houji_entry_proc_open(struct kretprobe_instance *ri,
				 struct pt_regs *regs)
{
	struct houji_proc_data *d = (struct houji_proc_data *)ri->data;

	d->entry_ns = ktime_get_ns();
	d->kind = HOUJI_IF_PROC_OPEN;
	d->ubuf = 0;
	d->count = 0;
	d->detail[0] = '\0';
	houji_proc_is_target((struct file *)regs->regs[1], d->detail,
			     sizeof(d->detail));
	return 0;
}

#define HOUJI_PROC_ENTRY(_name, _kind)					\
static int _name(struct kretprobe_instance *ri, struct pt_regs *regs)	\
{									\
	struct houji_proc_data *d = (struct houji_proc_data *)ri->data;	\
									\
	d->entry_ns = ktime_get_ns();					\
	d->kind = (_kind);						\
	d->ubuf = (u64)regs->regs[1];					\
	d->count = (u64)regs->regs[2];					\
	d->detail[0] = '\0';						\
	houji_proc_is_target((struct file *)regs->regs[0], d->detail,	\
			     sizeof(d->detail));			\
	return 0;							\
}

HOUJI_PROC_ENTRY(houji_entry_proc_read, HOUJI_IF_PROC_READ)
HOUJI_PROC_ENTRY(houji_entry_proc_write, HOUJI_IF_PROC_WRITE)

static int houji_proc_ret(struct kretprobe_instance *ri, struct pt_regs *regs)
{
	struct houji_proc_data *d = (struct houji_proc_data *)ri->data;
	s64 ret = (s64)(long)regs_return_value(regs);
	char value[HOUJI_VALUE_LEN];

	if (!d->detail[0])
		return 0;

	value[0] = '\0';
	if (d->ubuf && ret > 0 && d->kind != HOUJI_IF_PROC_OPEN) {
		size_t n = min_t(size_t, (size_t)ret, HOUJI_VALUE_LEN - 1);

		if (!copy_from_user_nofault(value,
					    (const void __user *)d->ubuf, n))
			value[n] = '\0';
	}
	houji_log_record(d->kind, d->entry_ns, d->count, ret, 0, d->detail,
			 value[0] ? value : NULL);
	return 0;
}

struct houji_proc_probe {
	struct kretprobe rp;
	bool registered;
};

#define HOUJI_PROC_PROBE(_symbol, _entry)				\
	{								\
		.rp = {							\
			.kp.symbol_name = (_symbol),			\
			.handler = houji_proc_ret,			\
			.entry_handler = (_entry),			\
			.maxactive = 256,				\
			.data_size = sizeof(struct houji_proc_data),	\
		},							\
	}

static struct houji_proc_probe houji_proc_probes[] = {
	HOUJI_PROC_PROBE("proc_reg_open", houji_entry_proc_open),
	HOUJI_PROC_PROBE("proc_reg_read", houji_entry_proc_read),
	HOUJI_PROC_PROBE("proc_reg_write", houji_entry_proc_write),
};

/* ---- registration ---- */

static void houji_note_register(const char *name, int ret, bool *ok)
{
	if (ret) {
		houji_register_errors++;
		pr_warn("houji_iface_probe: register %s failed: %d\n", name,
			ret);
		return;
	}
	*ok = true;
	houji_registered_count++;
	WRITE_ONCE(houji_registered_ns, ktime_get_ns());
}

static int houji_module_notify(struct notifier_block *nb, unsigned long action,
			       void *data)
{
	struct module *mod = data;
	unsigned int i;

	if (action != MODULE_STATE_LIVE || !mod)
		return NOTIFY_DONE;

	for (i = 0; i < ARRAY_SIZE(houji_dev_probes); i++) {
		struct houji_dev_probe *p = &houji_dev_probes[i];

		if (p->registered || strcmp(p->module, mod->name))
			continue;
		houji_note_register(p->rp.kp.symbol_name,
				    register_kretprobe(&p->rp), &p->registered);
	}
	return NOTIFY_DONE;
}

static struct notifier_block houji_module_nb = {
	.notifier_call = houji_module_notify,
	.priority = 0,
};

/* ---- /proc/houji_iface ---- */

static u32 houji_nmissed_total(void)
{
	unsigned int i;
	u32 missed = 0;

	for (i = 0; i < ARRAY_SIZE(houji_dev_probes); i++)
		missed += READ_ONCE(houji_dev_probes[i].rp.nmissed);
	for (i = 0; i < ARRAY_SIZE(houji_proc_probes); i++)
		missed += READ_ONCE(houji_proc_probes[i].rp.nmissed);
	for (i = 0; i < ARRAY_SIZE(houji_param_probes); i++)
		missed += READ_ONCE(houji_param_probes[i].rp.nmissed);
	return missed;
}

static int houji_iface_show(struct seq_file *m, void *v)
{
	unsigned long flags;
	u64 total, overwritten, n, i;
	u32 registered, missed;
	int errors;
	u64 registered_ns;

	spin_lock_irqsave(&houji_log_lock, flags);
	total = houji_log_total;
	overwritten = houji_log_overwritten;
	n = min_t(u64, total, HOUJI_LOG_MAX);
	for (i = 0; i < n; i++) {
		u64 seq = total - n + i;

		houji_snapshot[i] = houji_log[seq % HOUJI_LOG_MAX];
	}
	spin_unlock_irqrestore(&houji_log_lock, flags);

	registered = READ_ONCE(houji_registered_count);
	errors = READ_ONCE(houji_register_errors);
	registered_ns = READ_ONCE(houji_registered_ns);
	missed = houji_nmissed_total();

	seq_printf(m,
		   "# houji_iface_probe v2 registered=%u total=%zu errors=%d reg_ns=%llu events=%llu overwritten=%llu ring=%d nmissed=%u\n",
		   registered,
		   ARRAY_SIZE(houji_dev_probes) + ARRAY_SIZE(houji_proc_probes) +
			   ARRAY_SIZE(houji_param_probes),
		   errors, (u64)registered_ns, (u64)total, (u64)overwritten,
		   HOUJI_LOG_MAX, missed);
	seq_puts(m, "# probes:");
	for (i = 0; i < ARRAY_SIZE(houji_dev_probes); i++) {
		if (houji_dev_probes[i].registered)
			seq_printf(m, " %s",
				   houji_dev_probes[i].rp.kp.symbol_name);
	}
	for (i = 0; i < ARRAY_SIZE(houji_proc_probes); i++) {
		if (houji_proc_probes[i].registered)
			seq_printf(m, " %s",
				   houji_proc_probes[i].rp.kp.symbol_name);
	}
	for (i = 0; i < ARRAY_SIZE(houji_param_probes); i++) {
		if (houji_param_probes[i].registered)
			seq_printf(m, " %s",
				   houji_param_probes[i].rp.kp.symbol_name);
	}
	seq_puts(m,
		 "\n# kind ts_ns dur_ns seq pid tgid comm cmd arg ret detail value\n");

	for (i = 0; i < n; i++) {
		const struct houji_log_entry *e = &houji_snapshot[i];

		seq_printf(m,
			   "%s %llu %llu %llu %d %d %s 0x%08x 0x%llx %lld %s %s\n",
			   houji_kind_names[e->kind], (u64)e->ts_ns,
			   (u64)e->dur_ns, (u64)e->seq, e->pid, e->tgid,
			   e->comm, e->cmd, (u64)e->arg, (s64)e->ret,
			   e->detail[0] ? e->detail : "-",
			   e->value[0] ? e->value : "-");
	}
	return 0;
}

static int houji_iface_open(struct inode *inode, struct file *file)
{
	return single_open(file, houji_iface_show, NULL);
}

static const struct proc_ops houji_proc_ops = {
	.proc_open = houji_iface_open,
	.proc_read = seq_read,
	.proc_lseek = seq_lseek,
	.proc_release = single_release,
};

static int __init houji_iface_probe_init(void)
{
	unsigned int i;

	if (!proc_create("houji_iface", 0600, NULL, &houji_proc_ops))
		pr_warn("houji_iface_probe: cannot create /proc/houji_iface\n");

	for (i = 0; i < ARRAY_SIZE(houji_proc_probes); i++) {
		struct houji_proc_probe *p = &houji_proc_probes[i];

		houji_note_register(p->rp.kp.symbol_name,
				    register_kretprobe(&p->rp), &p->registered);
	}
	for (i = 0; i < ARRAY_SIZE(houji_param_probes); i++) {
		struct houji_param_probe *p = &houji_param_probes[i];

		houji_note_register(p->rp.kp.symbol_name,
				    register_kretprobe(&p->rp), &p->registered);
	}

	if (register_module_notifier(&houji_module_nb))
		pr_warn("houji_iface_probe: cannot register module notifier\n");

	pr_info("houji_iface_probe: v2 init, %u probes registered\n",
		houji_registered_count);
	return 0;
}
late_initcall(houji_iface_probe_init);
