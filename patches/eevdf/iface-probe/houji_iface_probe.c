// SPDX-License-Identifier: GPL-2.0-only
/*
 * houji_iface_probe - passive logger at the metis/metis_link character
 * device interface on the v846 6.1 baseline.
 *
 * The probe only observes open/release/ioctl/mmap calls that userspace makes
 * to /dev/metis and /dev/metis_link. It never changes arguments, return
 * values or the original call flow. Call records are kept in a fixed
 * in-memory buffer and can be read by root from /proc/houji_iface.
 *
 * Target functions are resolved after the metis module becomes live, so the
 * probe can also cover userspace init calls made after the module load.
 */
#include <linux/bitops.h>
#include <linux/init.h>
#include <linux/kernel.h>
#include <linux/kprobes.h>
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

#define HOUJI_LOG_MAX 4096

enum houji_iface_kind {
	HOUJI_IF_METIS_OPEN,
	HOUJI_IF_METIS_RELEASE,
	HOUJI_IF_METIS_IOCTL,
	HOUJI_IF_METIS_MMAP,
	HOUJI_IF_LINK_OPEN,
	HOUJI_IF_LINK_RELEASE,
	HOUJI_IF_LINK_IOCTL,
	HOUJI_IF_LINK_MMAP,
	HOUJI_IF_KIND_NR,
};

static const char * const houji_kind_names[HOUJI_IF_KIND_NR] = {
	"metis_open", "metis_release", "metis_ioctl", "metis_mmap",
	"metis_link_open", "metis_link_release", "metis_link_ioctl",
	"metis_link_mmap",
};

struct houji_call_data {
	u64 entry_ns;
	u64 arg;
	u32 cmd;
	u8 kind;
};

struct houji_log_entry {
	u64 ts_ns;
	u64 dur_ns;
	u64 arg;
	s64 ret;
	u32 cmd;
	s32 tgid;
	s32 pid;
	u8 kind;
	char comm[TASK_COMM_LEN];
};

static struct houji_log_entry houji_log[HOUJI_LOG_MAX];
static struct houji_log_entry houji_snapshot[HOUJI_LOG_MAX];
static DEFINE_SPINLOCK(houji_log_lock);
static u32 houji_log_count;
static u32 houji_log_dropped;

static u32 houji_registered_mask;
static int houji_register_errors;
static u64 houji_registered_ns;
static bool houji_registration_done;

static void houji_log_event(const struct houji_call_data *d, s64 ret)
{
	unsigned long flags;
	u64 now = ktime_get_ns();
	struct houji_log_entry *e;

	spin_lock_irqsave(&houji_log_lock, flags);
	if (houji_log_count < HOUJI_LOG_MAX) {
		e = &houji_log[houji_log_count++];
		e->ts_ns = now;
		e->dur_ns = now - d->entry_ns;
		e->arg = d->arg;
		e->ret = ret;
		e->cmd = d->cmd;
		e->tgid = current->tgid;
		e->pid = current->pid;
		e->kind = d->kind;
		memcpy(e->comm, current->comm, TASK_COMM_LEN);
		e->comm[TASK_COMM_LEN - 1] = '\0';
	} else {
		houji_log_dropped++;
	}
	spin_unlock_irqrestore(&houji_log_lock, flags);
}

static int houji_ret_handler(struct kretprobe_instance *ri, struct pt_regs *regs)
{
	struct houji_call_data *d = (struct houji_call_data *)ri->data;

	houji_log_event(d, (s64)(long)regs_return_value(regs));
	return 0;
}

#define HOUJI_ENTRY_HANDLER(_fn, _kind, _is_ioctl)			\
static int _fn(struct kretprobe_instance *ri, struct pt_regs *regs)	\
{									\
	struct houji_call_data *d = (struct houji_call_data *)ri->data;	\
									\
	d->entry_ns = ktime_get_ns();					\
	d->cmd = 0;							\
	d->arg = 0;							\
	d->kind = (_kind);						\
	if (_is_ioctl) {						\
		d->cmd = (u32)regs->regs[1];				\
		d->arg = (u64)regs->regs[2];				\
	}								\
	return 0;							\
}

HOUJI_ENTRY_HANDLER(houji_entry_metis_open, HOUJI_IF_METIS_OPEN, 0)
HOUJI_ENTRY_HANDLER(houji_entry_metis_release, HOUJI_IF_METIS_RELEASE, 0)
HOUJI_ENTRY_HANDLER(houji_entry_metis_ioctl, HOUJI_IF_METIS_IOCTL, 1)
HOUJI_ENTRY_HANDLER(houji_entry_metis_mmap, HOUJI_IF_METIS_MMAP, 0)
HOUJI_ENTRY_HANDLER(houji_entry_metis_link_open, HOUJI_IF_LINK_OPEN, 0)
HOUJI_ENTRY_HANDLER(houji_entry_metis_link_release, HOUJI_IF_LINK_RELEASE, 0)
HOUJI_ENTRY_HANDLER(houji_entry_metis_link_ioctl, HOUJI_IF_LINK_IOCTL, 1)
HOUJI_ENTRY_HANDLER(houji_entry_metis_link_mmap, HOUJI_IF_LINK_MMAP, 0)

#define HOUJI_KRETPROBE(_symbol, _entry)					\
	{								\
		.kp.symbol_name = (_symbol),				\
		.handler = houji_ret_handler,				\
		.entry_handler = (_entry),				\
		.maxactive = 64,					\
		.data_size = sizeof(struct houji_call_data),		\
	}

static struct kretprobe houji_probes[] = {
	HOUJI_KRETPROBE("metis_open", houji_entry_metis_open),
	HOUJI_KRETPROBE("metis_release", houji_entry_metis_release),
	HOUJI_KRETPROBE("metis_ioctl", houji_entry_metis_ioctl),
	HOUJI_KRETPROBE("metis_mmap", houji_entry_metis_mmap),
	HOUJI_KRETPROBE("metis_link_open", houji_entry_metis_link_open),
	HOUJI_KRETPROBE("metis_link_release", houji_entry_metis_link_release),
	HOUJI_KRETPROBE("metis_link_ioctl", houji_entry_metis_link_ioctl),
	HOUJI_KRETPROBE("metis_link_mmap", houji_entry_metis_link_mmap),
};

static void houji_register_probes(void)
{
	unsigned int i;
	int registered = 0;
	int errors = 0;
	u32 mask = 0;

	for (i = 0; i < ARRAY_SIZE(houji_probes); i++) {
		int ret = register_kretprobe(&houji_probes[i]);

		if (ret) {
			pr_warn("houji_iface_probe: register %s failed: %d\n",
				houji_probes[i].kp.symbol_name, ret);
			errors++;
		} else {
			registered++;
			mask |= BIT(i);
		}
	}

	WRITE_ONCE(houji_registered_mask, mask);
	WRITE_ONCE(houji_register_errors, errors);
	WRITE_ONCE(houji_registered_ns, ktime_get_ns());
	pr_info("houji_iface_probe: registered %d/%zu interface probes\n",
		registered, ARRAY_SIZE(houji_probes));
}

static int houji_module_notify(struct notifier_block *nb, unsigned long action,
			       void *data)
{
	struct module *mod = data;

	/*
	 * Module loading is serialized by module_mutex and MODULE_STATE_LIVE is
	 * delivered before the loader returns to usermode. Register here so the
	 * earliest possible userspace open/ioctl after insmod is already covered.
	 */
	if (action == MODULE_STATE_LIVE && mod &&
	    !strcmp(mod->name, "metis") &&
	    !READ_ONCE(houji_registration_done)) {
		WRITE_ONCE(houji_registration_done, true);
		houji_register_probes();
	}

	return NOTIFY_DONE;
}

static int houji_iface_show(struct seq_file *m, void *v)
{
	unsigned long flags;
	u32 n, i, dropped, mask;
	int errors;
	u64 registered_ns;

	spin_lock_irqsave(&houji_log_lock, flags);
	n = houji_log_count;
	if (n > HOUJI_LOG_MAX)
		n = HOUJI_LOG_MAX;
	memcpy(houji_snapshot, houji_log, (size_t)n * sizeof(houji_snapshot[0]));
	dropped = houji_log_dropped;
	spin_unlock_irqrestore(&houji_log_lock, flags);

	mask = READ_ONCE(houji_registered_mask);
	errors = READ_ONCE(houji_register_errors);
	registered_ns = READ_ONCE(houji_registered_ns);

	seq_printf(m, "# houji_iface_probe v1 registered=%u errors=%d reg_ns=%llu dropped=%u\n",
		   mask, errors, (u64)registered_ns, dropped);
	seq_puts(m, "# probes:");
	for (i = 0; i < ARRAY_SIZE(houji_probes); i++) {
		if (mask & BIT(i))
			seq_printf(m, " %s", houji_probes[i].kp.symbol_name);
	}
	seq_puts(m, "\n# kind ts_ns dur_ns pid tgid comm cmd arg ret\n");

	for (i = 0; i < n; i++) {
		const struct houji_log_entry *e = &houji_snapshot[i];

		seq_printf(m, "%s %llu %llu %d %d %s 0x%08x 0x%llx %lld\n",
			   houji_kind_names[e->kind],
			   (u64)e->ts_ns, (u64)e->dur_ns,
			   e->pid, e->tgid, e->comm,
			   e->cmd, (u64)e->arg, (s64)e->ret);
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

static struct notifier_block houji_module_nb = {
	.notifier_call = houji_module_notify,
	.priority = 0,
};

static int __init houji_iface_probe_init(void)
{
	if (!proc_create("houji_iface", 0600, NULL, &houji_proc_ops))
		pr_warn("houji_iface_probe: cannot create /proc/houji_iface\n");

	if (register_module_notifier(&houji_module_nb))
		pr_warn("houji_iface_probe: cannot register module notifier\n");

	return 0;
}
late_initcall(houji_iface_probe_init);
