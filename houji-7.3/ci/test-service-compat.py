#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Synthetic callback and ownership testing for the staged compat driver."""
from pathlib import Path
import runpy
import sys

helpers = runpy.run_path(str(Path(__file__).with_name("test-service-result.py")))
extract = helpers["extract"]
pre = r"""
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
#include <assert.h>
#include <stdio.h>
#include <errno.h>
typedef uint64_t u64;
typedef uint64_t phys_addr_t;
#define PAGE_SIZE 4096
#define OBJECT_COUNTS_MAX_OO 2
#define QSEOS_RESULT_INCOMPLETE 1
#define QSEOS_RESULT_BLOCKED_ON_LISTENER 2
struct file { int unused; };
struct qtee_shm { int unused; };
struct smcinvoke_cmd_req { int32_t result; };
union smcinvoke_arg { int unused; };
static int invoke_cmd, legacy_smc_call;
static int attempts, completed, pending, traces, callbacks, releases, delays, reads;
static int busy, err, result_code, listener_error, listeners, marshaled, fail_cb;
static u64 response, listener_status;
static int call(int cb, phys_addr_t out, size_t len, int32_t *value, u64 *type, unsigned *data)
{
    assert(out == 29 && len == PAGE_SIZE && ++attempts <= 210 && cb == !!callbacks);
    if (busy > 0) { busy--; return -EBUSY; }
    if (err && cb == fail_cb) return err;
    *value = result_code;
    *type = completed++ < pending ? SMCINVOKE_RESULT_INBOUND_REQ_NEEDED : response;
    *data = 23;
    return 0;
}
static int direct(phys_addr_t in, size_t bytes, phys_addr_t out, size_t len,
                  int32_t *value, u64 *type, unsigned *data)
{
    assert(in == 19 && bytes == PAGE_SIZE);
    return call(0, out, len, value, type, data);
}
#define qcom_scm_invoke_smc direct
#define qcom_scm_invoke_smc_legacy direct
#define qcom_scm_invoke_callback_response(...) call(1, __VA_ARGS__)
#define qtee_shmbridge_flush_shm_buf(s) ((void)(s))
#define qtee_shmbridge_inv_shm_buf(s) ((void)(s))
static void trace_invoke_cmd_handler(int cmd, u64 type, int result, int rc)
{
    if (rc) assert(type == UINT64_MAX && result == 0);
    assert(++traces == attempts);
}
static void msleep(int ms) { assert(ms == 30); ++delays; }
static void release_filp(struct file **p, int n) { ++releases; }
static int qseecom_process_listener_from_smcinvoke(int32_t *result, u64 *type, unsigned *data)
{
    assert(*data == 23 && ++listeners <= 1);
    *type = listener_status;
    if (*type == 3) response = 0;
    return listener_error;
}
#define trace_prepare_send_scm_msg(a,b) ((void)0)
#define process_piggyback_cb_data(a,b) (++reads)
#define process_tzcb_req(a,b,c) (++callbacks)
#define marshal_out_invoke_req(a,b,c,d,e) (++marshaled, -ENOSPC)
"""
tests = r"""
static int run(int retry, int args, int accepted, int complete, int expected)
{
    struct smci_progress state = {true, true};
    struct smcinvoke_cmd_req request = {99};
    union smcinvoke_arg storage = {0};
    attempts = completed = traces = callbacks = releases = delays = reads = listeners = marshaled = 0;
    int ret = prepare_send_scm_msg(NULL, 19, PAGE_SIZE, NULL, 29, PAGE_SIZE, &request,
                                  args ? &storage : NULL, &state, 0, NULL, NULL, retry);
    assert(state.accepted == accepted && state.complete == complete);
    assert(marshaled == (complete && args && !result_code));
    assert(ret == (marshaled ? -ENOSPC : expected));
    assert(traces == attempts && reads == callbacks && releases == callbacks);
    return 1;
}
int main(void)
{
    int count = 0;
    const u64 statuses[] = {0, 1, 2, 4, UINT32_MAX, 1ULL << 32, (1ULL << 32) | 3};
    const int failures[] = {0, -EINVAL, -EOPNOTSUPP, -EIO};
    for (legacy_smc_call = 0; legacy_smc_call <= 1; ++legacy_smc_call) {
        invoke_cmd = legacy_smc_call ? SMCINVOKE_INVOKE_CMD_LEGACY : SMCINVOKE_INVOKE_CMD;
        for (pending = 0; pending <= 2; ++pending)
        for (result_code = 0; result_code <= 1; ++result_code)
        for (int args = 0; args <= 1; ++args) {
            err = 0;
            for (unsigned i = 0; i < sizeof(statuses)/sizeof(*statuses); ++i) {
                response = statuses[i];
                if (response == 1 || response == 2) continue;
                count += run(1, args, 1, !response, response ? -EPROTO : 0);
                assert(callbacks == pending && !listeners);
            }
            for (int initial = 1; initial <= 2; ++initial)
            for (int end = 0; end <= 4; end++)
            for (unsigned i = 0; i < sizeof(failures)/sizeof(*failures); ++i) {
                response = initial;
                listener_status = end;
                listener_error = failures[i];
                int cb = end == 3 && (!listener_error || listener_error == -EINVAL);
                int ok = cb || (!end && !listener_error);
                count += run(1, args, 1, ok, ok ? 0 : listener_error ? listener_error : -EPROTO);
                assert(callbacks == pending+cb && listeners == 1);
            }
            err = -EIO;
            fail_cb = 0;
            count += run(1, args, 0, 0, -EIO);
            if (pending) {
                fail_cb = 1;
                count += run(1, args, 1, 0, -EIO);
            }
        }
        err = response = pending = result_code = 0;
        for (int n = 1; n <= 201; ++n)
        for (int retry = 0; retry <= 1; ++retry) {
            busy = n;
            int ok = retry && n <= 200;
            count += run(retry, 0, ok, ok, ok ? 0 : -EBUSY);
            assert(delays == (retry ? (n > 200 ? 200 : n) : 0) && attempts == delays+1);
        }
        busy = 0;
    }
    printf("PASS %d compat statuses, busy limits, callback releases and output checks\n", count);
}
"""


def test(folder):
    src = (folder/"smcinvoke.c").read_text()
    macros = "\n".join(s for s in src.splitlines() if s.startswith((
        "#define SMCINVOKE_SCM_EBUSY_", "#define SMCINVOKE_INVOKE_CMD",
        "#define SMCINVOKE_CB_RSP_CMD", "#define SMCINVOKE_RESULT_INBOUND_REQ_NEEDED",
        "struct smci_progress {")))
    assert "if (progress.accepted)" in src and "if (!progress.complete)" in src
    assert "if (release_progress.complete)" in src
    body = extract(src, "static int invoke_cmd_handler(")
    body += extract(src[src.index("static void process_piggyback_cb_data("):], "static int prepare_send_scm_msg(")
    helpers["run"]("#include <stdbool.h>\n"+macros+"\n"+pre+body+tests)


if __name__ == "__main__":
    test(Path(sys.argv[1]))
