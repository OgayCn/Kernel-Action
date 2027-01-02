#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Drive the N3 object caller with host test doubles, no device or firmware."""
from pathlib import Path
import runpy
import sys

helpers = runpy.run_path(str(Path(__file__).with_name("test-service-result.py")))
extract = helpers["extract"]
pre = r"""
#include <stdint.h>
#include <stddef.h>
#include <assert.h>
#include <stdio.h>
#include <errno.h>
typedef uint64_t u64;
typedef uint32_t u32;
typedef int32_t s32;
typedef uint64_t phys_addr_t;
#define PAGE_SIZE 4096
#define OBJECT_COUNTS_MAX_OO 2
#define QSEOS_RESULT_INCOMPLETE 1
#define QSEOS_RESULT_BLOCKED_ON_LISTENER 2
struct file { int unused; };
struct qtee_shm { phys_addr_t paddr; void *vaddr; size_t size; };
struct smcinvoke_cmd_req { int32_t result; };
union smcinvoke_arg { int unused; };
static u64 reply, status;
static int fail, failure, inbound, calls, cleanup, reads, callbacks, updates, traces;
static unsigned char in[PAGE_SIZE], out[PAGE_SIZE];
static void trace_invoke_cmd_handler(int cmd, u64 response, int value, int ret)
{
    assert(++traces == calls);
    if (ret) assert(response == UINT64_MAX && !value);
}
static int send_fake(int cb, phys_addr_t addr, size_t size, u64 *val, u64 *type)
{
    assert(cb == !!calls && addr == 8192 && size == PAGE_SIZE && ++calls <= 3);
    if (calls == fail) return failure;
    *type = calls <= inbound ? 3 : status;
    *val = reply;
    return 0;
}
static int qcom_scm_qtee_invoke_smc(phys_addr_t src, size_t len, phys_addr_t addr, size_t size,
                                    u64 *val, u64 *type)
{
    assert(src == 4096 && len == PAGE_SIZE);
    return send_fake(0, addr, size, val, type);
}
#define qcom_scm_qtee_callback_response(...) send_fake(1, __VA_ARGS__)
#define release_filp(a,n) ((void)(a), ++cleanup)
#define process_piggyback_cb_data(a,b) (++reads)
#define process_tzcb_req(a,b,c) (++callbacks)
#define marshal_out_invoke_req(a,b,c,d,e) (++updates, -ENOSPC)
"""
tests = r"""
int main(void)
{
    const u64 states[] = {0, 1, 2, 4, UINT32_MAX, 1ULL << 32, (1ULL << 32) | 3};
    const u64 values[] = {0, 1, INT32_MAX, 0x80000000, UINT32_MAX, UINT64_MAX,
                          0xffffffff80000000ULL, 1ULL << 32, 0xffffffff00000000ULL};
    int total = 0;
    for (int bad = 0; bad <= 8; ++bad)
    for (inbound = 0; inbound <= (bad ? 0 : 2); ++inbound)
    for (fail = 0; fail <= (bad ? 0 : inbound+1); ++fail)
    for (int arg = 0; arg < 2; ++arg)
    for (int f = 0; f < (fail ? 2 : 1); ++f)
    for (int i = 0; i < (bad ? 1 : 7); ++i)
    for (int j = 0; j < (bad ? 1 : 9); ++j) {
        struct qtee_shm a = {4096, in, PAGE_SIZE}, b = {8192, out, PAGE_SIZE};
        struct smci_progress p = {true, true};
        struct smcinvoke_cmd_req req = {42};
        union smcinvoke_arg args = {0};
        if (bad == 1) a.paddr++;
        if (bad == 2) b.paddr++;
        if (bad == 3) a.vaddr = out;
        if (bad == 4) b.vaddr = in;
        if (bad == 5) a.size--;
        if (bad == 6) b.size--;
        calls = cleanup = reads = callbacks = updates = traces = 0;
        failure = f ? -EBUSY : -EIO;
        reply = values[j];
        status = states[i];
        int rc = prepare_send_scm_msg(in, 4096, bad == 7 ? 0 : PAGE_SIZE,
                                  out, 8192, bad == 8 ? PAGE_SIZE-1 : PAGE_SIZE,
                                  &req, arg ? &args : NULL, &p, 0, &a, &b, arg);
        int complete = !bad && !fail && !status && j < 7;
        int update = complete && arg && !reply;
        int expected = bad ? -EINVAL : fail ? failure : i == 1 || i == 2 ? -EOPNOTSUPP :
                       !complete ? -EPROTO : update ? -ENOSPC : 0;
        assert(rc == expected && updates == update);
        assert(req.result == (complete ? (int)reply : 42));
        assert(p.accepted == (!bad && fail != 1) && p.complete == complete);
        assert(calls == (bad ? 0 : fail ? fail : 1+inbound) && traces == calls);
        assert(callbacks == (bad ? 0 : calls-1) && reads == callbacks && cleanup == callbacks);
        ++total;
    }
    printf("PASS %d N3 coherent caller cases, callback lifetime and unsupported listener\n", total);
}
"""


def test(file):
    src = file.read_text()
    macros = "\n".join(s for s in src.splitlines() if s.startswith((
        "#define SMCINVOKE_INVOKE_CMD", "#define SMCINVOKE_CB_RSP_CMD",
        "#define SMCINVOKE_RESULT_INBOUND_REQ_NEEDED", "struct smci_progress {")))
    body = extract(src, "static int invoke_cmd_handler(")
    body += extract(src[src.index("static void process_piggyback_cb_data("):], "static int prepare_send_scm_msg(")
    helpers["run"]("#include <stdbool.h>\n"+macros+"\n"+pre+body+tests)


if __name__ == "__main__":
    test(Path(sys.argv[1]))
