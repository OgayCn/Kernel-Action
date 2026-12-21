#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Run after the standard workflow has finished applying its own patches.
set -euo pipefail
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
case "${2:-eevdf}" in
    eevdf) delay=1 ;;
    eevdf-nodefer) patches+=(diagnostic/disable-delay.patch); delay=0 ;;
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
