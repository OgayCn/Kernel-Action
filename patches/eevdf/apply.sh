#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Run after the standard workflow has finished applying its own patches.
set -euo pipefail
if (( $# > 2 )); then
    echo "::error::expected a common checkout and at most one scheduler variant" >&2
    exit 1
fi
variant=${2:-eevdf}
series=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
cd -- "${1:?supply the path to the ACK common checkout}"

expected=9025edaf034ac0f9dd9423455934c31b101e807a
if [[ $(git rev-parse HEAD) != "$expected" ]]; then
    echo "::error::EEVDF series requires android14-6.1-lts $expected" >&2
    exit 1
fi

patches=(
    0001-sched-android-kabi-storage.patch
    0002-sched-fair-eevdf.patch
    0003-sched-fair-delayed-dequeue.patch
    0004-sched-android-sleeper-hooks.patch
    0005-sched-android-stopper-drain.patch
)
case "$variant" in
    eevdf|bore703) delay=1 ;;
    eevdf-nodefer) patches+=(diagnostic/disable-delay.patch); delay=0 ;;
    bore703-mode|bore703-live)
        delay=1
        # Reject a mixed set of switch patches before touching the checkout.
        # The existing fixed and EEVDF variants have no dependency on 0007/8.
        (
            cd -- "$series/bore703"
            sha256sum --strict --check - <<'SUMS'
b4b1ed6139a75f8d3f390e416e5a21511fd5fbae007adfa24a3afd54deb35d2e  0006-sched-bore-7.0.3.patch
c5f914ef745ee0f6a263e772c8db2f8a5473900ff72b09353e84e9238aa21f2e  0007-sched-bore-boot-mode.patch
SUMS
            if [[ $variant == bore703-live ]]; then
                sha256sum --strict --check - <<'SUMS'
1bb30f297f1130ec66215f49c32052b5aef837ddc54913d4398d20d763374a6f  0008-sched-bore-live.patch
SUMS
            fi
        )
        ;;
    *) echo "::error::unknown EEVDF variant" >&2; exit 1 ;;
esac
for patch in "${patches[@]}"; do
    echo "Checking $patch against current sources"
    # Offset-only moves are fine; never drop context lines or create .rej.
    git apply --verbose --check --whitespace=error-all "$series/$patch"
    git apply --whitespace=error-all "$series/$patch"
done

grep -Fq 'offsetof(struct sched_entity, android_kabi_reserved1) == 256' kernel/sched/sched.h
grep -Fq 'eevdf_bind(&p->se, state);' kernel/sched/core.c
grep -Fq 'se = pick_eevdf(cfs_rq);' kernel/sched/fair.c
grep -Fq 'requeue_delayed_entity(se);' kernel/sched/fair.c
grep -Fq 'finish_delayed_before_stop(rq);' kernel/sched/core.c
grep -Fq 'block_task_eevdf(rq, prev, prev_state);' kernel/sched/core.c
grep -Eq "^#define EEVDF_DELAY_DEQUEUE[[:space:]]+$delay$" kernel/sched/sched.h
git diff --check -- include/linux/sched.h include/linux/sched/task.h kernel/fork.c kernel/sched

# Opt in only after the complete, unmodified EEVDF series has been checked.
if [[ $variant == bore703 || $variant == bore703-mode || $variant == bore703-live ]]; then
    patch="$series/bore703/0006-sched-bore-7.0.3.patch"
    echo "Checking BORE 7.0.3 on EEVDF 0001-0005"
    sha256sum "$patch"
    git apply --verbose --check --whitespace=error-all "$patch"
    git apply --whitespace=error-all "$patch"
    grep -Fq 'obj-y += bore.o' kernel/sched/Makefile
    grep -Fq 'sched_init_bore();' kernel/sched/core.c
    grep -Fq 'finish_delayed_before_stop(rq);' kernel/sched/core.c
    grep -Fq 'task_fork_bore(p, current, clone_flags, p->start_time, bore_previous);' kernel/fork.c
    grep -Fq 'sched_bore_futex_wait(false);' kernel/futex/waitwake.c
    grep -Fq 'update_curr_bore(curtask, delta_exec);' kernel/sched/fair.c
    grep -Fq 'requeue_delayed_entity(se, flags);' kernel/sched/fair.c
    grep -Fq '"bore.version", "7.0.3"' kernel/sched/debug.c
    grep -Eq '^#define EEVDF_DELAY_DEQUEUE[[:space:]]+1$' kernel/sched/sched.h
    test -s kernel/sched/bore.c
    git diff --check -- include/linux/sched/task.h kernel/fork.c kernel/futex/waitwake.c kernel/sched
    if [[ $variant == bore703 ]]; then
        echo "BORE_VERSION=7.0.3 BORE_FIXED=1 EEVDF_DELAY_DEQUEUE=1"
    fi
fi

if [[ $variant == bore703-mode || $variant == bore703-live ]]; then
    patch="$series/bore703/0007-sched-bore-boot-mode.patch"
    echo "Checking boot-only BORE mode selection on 0001-0006"
    sha256sum "$patch"
    git apply --verbose --check --whitespace=error-all "$patch"
    git apply --whitespace=error-all "$patch"
    grep -Fq 'early_param("sched_bore", bore_setup);' kernel/sched/bore.c
    grep -Fq 'int sched_bore_mode __ro_after_init = 1;' kernel/sched/bore.c
    grep -Fq '.mode = 0444,' kernel/sched/bore.c
    grep -Fq '.proc_handler = bore_mode_read,' kernel/sched/bore.c
    grep -Fq 'fair_task_may_delay(p)' kernel/sched/core.c
    grep -Fq 'finish_delayed_before_stop(rq);' kernel/sched/core.c
    grep -Fq '"bore.enabled", bore_enabled()' kernel/sched/debug.c
    grep -Fq '"bore.generation", 0U' kernel/sched/debug.c
    grep -Fq 'fair_request_ns(bore)' kernel/sched/fair.c
    grep -Eq '^#define EEVDF_DELAY_DEQUEUE[[:space:]]+1$' kernel/sched/sched.h
    git diff --check -- kernel/sched
    if [[ $variant == bore703-mode ]]; then
        echo "BORE_VERSION=7.0.3 BORE_BOOT_MODE=1 BORE_LIVE_SWITCH=0 EEVDF_DELAY_DEQUEUE=1"
    fi
fi

if [[ $variant == bore703-live ]]; then
    patch="$series/bore703/0008-sched-bore-live.patch"
    echo "Checking experimental BORE mode transitions on 0001-0007"
    sha256sum "$patch"
    git apply --verbose --check --whitespace=error-all "$patch"
    git apply --whitespace=error-all "$patch"
    grep -Fq 'static int sched_bore_mode = 1;' kernel/sched/bore.c
    grep -Fq '.mode = 0644,' kernel/sched/bore.c
    grep -Fq '.proc_handler = bore_mode_ctl,' kernel/sched/bore.c
    grep -Fq 'bore_switch_rq(rq, epoch);' kernel/sched/bore.c
    grep -Fq 'bore_sync_new(p, bore_rq_epoch(rq));' kernel/sched/core.c
    grep -Fq 'bore_sync_entity(rq, p);' kernel/sched/fair.c
    grep -Fq 'bore_futex_active(task_of(curr))' kernel/sched/fair.c
    grep -Fq '"bore.generation", epoch >> 1' kernel/sched/debug.c
    grep -Fq '"bore.switching", bore_switching()' kernel/sched/debug.c
    grep -Fq 'finish_delayed_before_stop(rq);' kernel/sched/core.c
    grep -Eq '^#define EEVDF_DELAY_DEQUEUE[[:space:]]+1$' kernel/sched/sched.h
    git diff --check -- include/linux/sched/task.h kernel/fork.c kernel/sched
    echo "BORE_VERSION=7.0.3 BORE_LIVE_SWITCH=1 EEVDF_DELAY_DEQUEUE=1"
fi

# v846 diagnostic experiment: inject the passive userspace interface probe.
# This branch is only used for offline interface observation; the standard
# scheduler series above must remain intact.
if [[ $variant == bore703-live ]]; then
    probe="$series/iface-probe/houji_iface_probe.c"
    test -s "$probe"
    cp -- "$probe" drivers/misc/houji_iface_probe.c
    grep -Fq 'obj-y += houji_iface_probe.o' drivers/misc/Makefile || \
        echo 'obj-y += houji_iface_probe.o' >> drivers/misc/Makefile
    grep -Fq 'houji_iface_probe.o' drivers/misc/Makefile
    echo "HOUJI_IFACE_PROBE=1"
fi
