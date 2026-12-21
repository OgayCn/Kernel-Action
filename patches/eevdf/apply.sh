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

# Test branch only. Keep the production workflow and the PR's normal EEVDF
# selection untouched. Require an explicit device label before applying 0006.
device_bore=0
live_ref=refs/heads/test/bore703-live-houji
live_label=walt-bore703-live
inputs="${GITHUB_WORKSPACE:-}/checks/inputs.txt"
if [[ ${GITHUB_REF:-} == "$live_ref" ]]; then
    # Keep the normal EEVDF, fixed BORE and release paths separate. The
    # unchanged SUSFS workflow calls this script with scheduler=eevdf.
    if [[ ${GITHUB_ACTIONS:-} != true || ${GITHUB_EVENT_NAME:-} != workflow_dispatch ||
          ${GITHUB_REPOSITORY:-} != OgayCn/Kernel-Action ||
          ${GITHUB_WORKFLOW_REF:-} != "OgayCn/Kernel-Action/.github/workflows/build-susfs-kernel-release.yml@$live_ref" ||
          ! ${GITHUB_SHA:-} =~ ^[0-9a-f]{40}$ || -z ${GITHUB_WORKSPACE:-} ||
          ! -f $inputs || ( ${2:-} != eevdf && ${2:-} != bore703-live ) ]]; then
        echo "::error::Unexpected live BORE workflow, branch or scheduler" >&2
        exit 1
    fi
    if ! awk -F= -v sha="$GITHUB_SHA" -v label="$live_label" '
        NF != 2 || !$1 || seen[$1]++ { bad = 1 }
        $1 == "scheduler_effective" || $1 ~ /^bore_/ { bad = 1 }
        { value[$1] = $2 }
        END {
            exit (bad || value["scheduler"] != "eevdf" ||
                  value["version"] != label || ("@" value["workflow_sha"]) != ("@" sha))
        }
    ' "$inputs"; then
        echo "::error::Use scheduler=eevdf and version=$live_label with fresh checks" >&2
        exit 1
    fi
    fixed="$series/bore703/0006-sched-bore-7.0.3.patch"
    mode="$series/bore703/0007-sched-bore-boot-mode.patch"
    live="$series/bore703/0008-sched-bore-live.patch"
    fixed_sha=b4b1ed6139a75f8d3f390e416e5a21511fd5fbae007adfa24a3afd54deb35d2e
    mode_sha=c5f914ef745ee0f6a263e772c8db2f8a5473900ff72b09353e84e9238aa21f2e
    live_sha=1bb30f297f1130ec66215f49c32052b5aef837ddc54913d4398d20d763374a6f
    printf '%s  %s\n' "$fixed_sha" "$fixed" "$mode_sha" "$mode" "$live_sha" "$live" |
        sha256sum --strict --check -
    device_bore=2
    set -- "$1" bore703
elif [[ ${2:-} == bore703-live ]] ||
     { [[ -n ${GITHUB_WORKSPACE:-} && -f $inputs ]] &&
       grep -Fxq "version=$live_label" "$inputs"; }; then
    echo "::error::Live BORE requires $live_ref" >&2
    exit 1
elif [[ ${GITHUB_ACTIONS:-} == true && ${GITHUB_REF:-} == refs/heads/test/bore703-houji ]]; then
    inputs="$GITHUB_WORKSPACE/checks/inputs.txt"
    if [[ ${2:-} != eevdf ]] || ! grep -Fxq 'scheduler=eevdf' "$inputs" ||
       ! grep -Fxq 'version=walt-bore703' "$inputs" ||
       ! grep -Fxq "workflow_sha=$GITHUB_SHA" "$inputs"; then
        echo "::error::Use scheduler=eevdf and version=walt-bore703 on the isolated BORE device branch" >&2
        exit 1
    fi
    device_bore=1
    set -- "$1" bore703
fi

patches=(
    0001-sched-android-kabi-storage.patch
    0002-sched-fair-eevdf.patch
    0003-sched-fair-delayed-dequeue.patch
    0004-sched-android-sleeper-hooks.patch
    0005-sched-android-stopper-drain.patch
)
case "${2:-eevdf}" in
    eevdf|bore703) delay=1 ;;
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

# Opt in only after the complete, unmodified EEVDF series has been checked.
if [[ ${2:-eevdf} == bore703 ]]; then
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
    if (( device_bore == 2 )); then
        for delta in "$mode" "$live"; do
            sha256sum "$delta"
            git apply --verbose --check --whitespace=error-all "$delta"
            git apply --whitespace=error-all "$delta"
        done
        grep -Fq 'bore_switch_rq(rq, epoch);' kernel/sched/bore.c
        grep -Fq 'static int sched_bore_mode = 1;' kernel/sched/bore.c
        grep -Fq 'bore_sync_new(p, bore_rq_epoch(rq));' kernel/sched/core.c
        grep -Fq 'bore_sync_entity(rq, p);' kernel/sched/fair.c
        grep -Fq 'bore_futex_active(task_of(curr))' kernel/sched/fair.c
        grep -Fq 'finish_delayed_before_stop(rq);' kernel/sched/core.c
        grep -Fq '"bore.generation"' kernel/sched/debug.c
        grep -Eq '^#define EEVDF_DELAY_DEQUEUE[[:space:]]+1$' kernel/sched/sched.h
        git diff --check -- include/linux/sched/task.h kernel/fork.c kernel/futex/waitwake.c kernel/sched
        {
            echo 'scheduler_effective=bore703-live'
            echo 'bore_version=7.0.3'
            echo "bore_patch_sha256=$fixed_sha"
            echo "bore_mode_patch_sha256=$mode_sha"
            echo "bore_live_patch_sha256=$live_sha"
            echo 'bore_live_switch=1'
            echo 'bore_default=1'
        } >> "$inputs"
        echo "BORE_VERSION=7.0.3 BORE_LIVE_SWITCH=1 EEVDF_DELAY_DEQUEUE=1"
    else
        echo "BORE_VERSION=7.0.3 BORE_FIXED=1 EEVDF_DELAY_DEQUEUE=1"
    fi
    if (( device_bore == 1 )); then
        {
            echo 'scheduler_effective=bore703'
            echo 'bore_version=7.0.3'
            echo "bore_patch_sha256=$(sha256sum "$patch" | cut -d' ' -f1)"
        } >> "$inputs"
    fi
fi
