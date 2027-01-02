#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the staged caller, proxy and compatibility handler on a host with synthetic results."""
from pathlib import Path
import os
import shlex
import subprocess
import sys
import tempfile


def extract(text, start):
    if text.count("\n"+start) != 1:
        raise ValueError(start)
    pos = text.index("\n"+start)
    return text[pos:text.index("\n}", pos)+2]+"\n"


prelude = r"""
#include <stdint.h>
#include <assert.h>
#include <stdio.h>
#define EAGAIN 11
#define EINVAL 22
#define ENODEV 19
#define EOPNOTSUPP 95
#define IS_ENABLED(x) (x)
#define pr_err(...)
#define pr_debug(...)
#define pr_err_ratelimited(...)
#define trace_si_objcet_do_invoke_wait(...)
#define trace_si_objcet_do_invoke_ret(...)
#define trace_qseecom_process_listener_from_smcinvoke_ret(a,b,r) (observed=(r))
typedef uint64_t u64;
struct si_object {
    struct { int object_cookie; } info;
    struct { void (*notify)(unsigned, struct si_object *, int); } *ops;
};
struct si_object_invoke_ctx {
    struct { struct { void *addr; } msg; } out;
    int flags, context_id, errno;
    struct si_object *object;
};
struct si_arg { struct si_object *o; };
struct { int (*qseecom_process_listener_from_smcinvoke)(uint32_t *, u64 *, unsigned *); } qseecom_fun_ops;
static int observed, updates, released, fetched, uninit, output_puts, input_puts, revived, calls;
static u64 status;
static int result_code, output_error, transport_error, inbound;
#define cookie 0
#define SI_OT_USER 1
#define SI_OT_ROOT 2
#define typeof_si_object(o) SI_OT_ROOT
#define OIC_FLAG_BUSY 1
#define OIC_FLAG_NOTIFY 2
#define OIC_FLAG_QTEE 4
#define NULL_SI_OBJECT NULL
#define si_object_qtee_objects_put(u) (++input_puts)
#define si_object_invoke_ctx_init(c,u) 0
#define si_object_invoke_ctx_uninit(c) (++uninit)
#define prepare_msg(c,o,p,u) 0
#define update_msg(c) 0
#define err_to_qtee_err(m,e) ((void)(m))
#define __append__async_reqs(c) ((void)0)
#define __release__async_queued_reqs(c) (++released)
#define __revive__async_queued_reqs(c) (++revived)
#define __fetch__async_reqs(c) (++fetched)
#define si_object_invoke(c,m) ((void)0)
#define update_args(u,c) (++updates, output_error)
#define arg_for_each_output_object(i,u) for ((i)=0; (i)<2; ++(i))
#define put_si_object(o) (++output_puts)
static int si_object_invoke_ctx_invoke(struct si_object_invoke_ctx *c,
        int *result, u64 *response, unsigned *data)
{
    assert(++calls <= 2);
    if (transport_error == calls)
        return -1;
    *response = (calls == 1 && inbound) ? QTEE_RESULT_INBOUND_REQ_NEEDED : status;
    *result = result_code;
    *data = 0;
    return 0;
}
"""
cases = r"""
static int finish;
static int synthetic(uint32_t *result, u64 *response, unsigned int *data)
{
    if (finish)
        *response = 0;
    return 0;
}

int main(void)
{
    struct si_object obj = {0};
    struct si_arg args[2] = {{0}};
    int count = 0;
    const u64 responses[] = {0, 1, 2, 4, UINT32_MAX, 1ULL << 32};
    for (int listener = 0; listener <= (CONFIG_QSEECOM_PROXY ? 3 : 0); ++listener)
    for (unsigned n = 0; n < sizeof(responses)/sizeof(*responses); ++n)
    for (result_code = 0; result_code <= 1; ++result_code)
    for (inbound = 0; inbound <= 1; ++inbound)
    for (output_error = 0; output_error >= -1; --output_error) {
        status = responses[n];
        finish = listener == 3;
        qseecom_fun_ops.qseecom_process_listener_from_smcinvoke = listener >= 2 ?
            synthetic : listener ? __qseecom_process_listener_from_smcinvoke : NULL;
        struct si_object_invoke_ctx ctx = {0};
        observed = updates = released = fetched = uninit = output_puts = input_puts = revived = calls = 0;
        int result = -1;
        int ret = si_object_do_invoke(&ctx, &obj, 0, args, &result);
        int pending = status == 1 || status == 2;
        int terminal = !status || (pending && finish);
        int update = terminal && !result_code;
        assert(observed == (CONFIG_QSEECOM_PROXY && pending && listener < 2 ?
                            (listener ? -EOPNOTSUPP : -EAGAIN) : 0));
        assert(ret == (!terminal ? -ENODEV : (update ? output_error : 0)));
        assert(result == result_code && updates == update);
        assert(output_puts == (update && output_error ? 2 : 0));
        assert(released == 1+inbound && fetched == released && calls == released);
        assert(uninit == 1 && !input_puts && !revived && ctx.flags == OIC_FLAG_QTEE);
        ++count;
    }
    struct si_object_invoke_ctx ctx = {0};
    int result;
    inbound = calls = revived = input_puts = uninit = updates = released = fetched = 0;
    transport_error = 1;
    assert(si_object_do_invoke(&ctx, &obj, 0, args, &result) == -EAGAIN);
    assert(calls == 1 && input_puts == 1 && revived == 1 && uninit == 1);
    assert(!updates && !released && !fetched);
    ctx = (struct si_object_invoke_ctx){0};
    calls = revived = input_puts = uninit = updates = released = fetched = 0;
    inbound = 1;
    transport_error = 2;
    assert(si_object_do_invoke(&ctx, &obj, 0, args, &result) == -ENODEV);
    assert(calls == 2 && !input_puts && revived == 1 && uninit == 1);
    assert(!updates && released == 1 && fetched == 1 && ctx.flags == OIC_FLAG_QTEE);
    printf("PASS proxy=%d %d synthetic results, initial and callback transport failure\n",
           CONFIG_QSEECOM_PROXY, count);
}
"""


transport = r"""
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
typedef uint64_t u64;
#define OIC_FLAG_BUSY 1
#define pr_err(...)
struct si_object_invoke_ctx { int flags, context_id; };
static int attempts, sleeps, busy, final, traces;
static u64 recorded;
static void msleep(int delay)
{
    assert(delay == 30 && sleeps + 1 == attempts);
    sleeps++;
}
static void trace_si_objcet_do_ctx_invoke_ret(int id, int flags, int i, u64 response, int ret)
{
    assert(id == 42 && (flags == 0 || flags == 1));
    assert(i == busy && ret == (busy == 200 ? -EBUSY : final));
    traces++;
    recorded = response;
}
static int dispatch(int callback, struct si_object_invoke_ctx *ctx, int *result,
                    u64 *response, unsigned *data)
{
    assert(callback == ctx->flags && sleeps == attempts);
    if (++attempts <= busy)
        return -EBUSY;
    if (!final) {
        *result = -1;
        *response = UINT64_C(0x100000002);
        *data = 51;
    }
    return final;
}
#define invoke_direct_smc(...) dispatch(0, __VA_ARGS__)
#define invoke_callback_smc(...) dispatch(1, __VA_ARGS__)
"""

retry_cases = r"""
int main(void)
{
    int total = 0;
    for (int cb = 0; cb <= 1; cb++)
    for (busy = 0; busy <= 200; busy++)
    for (int failure = 0; failure <= 1; failure++) {
        struct si_object_invoke_ctx ctx = {cb, 42};
        int result = 11;
        u64 response = 75;
        unsigned data = 10;
        final = failure ? -EIO : 0;
        attempts = sleeps = traces = 0;
        recorded = 0;
        int rc = si_object_invoke_ctx_invoke(&ctx, &result, &response, &data);
        assert(rc == (busy == 200 ? -EBUSY : final));
        assert(attempts == (busy == 200 ? 200 : busy + 1));
        assert(sleeps == attempts - 1 && traces == 1);
        assert(recorded == (rc ? UINT64_MAX : UINT64_C(0x100000002)));
        assert(result == (rc ? 11 : -1) && data == (rc ? 10 : 51));
        total++;
    }
    printf("PASS %d direct and callback retry cases, trace and final sleep\n", total);
}
"""


def test(root, enabled):
    directory = root/("si_proxy" if enabled else "si")
    core = (directory/"si_core.c").read_text()
    header = (directory/"si_core.h").read_text()
    client = (root/"separate/qseecom.c").read_text()
    proxy = (root/"proxy/qseecom_proxy.c").read_text()
    assert ".qseecom_process_listener_from_smcinvoke = __qseecom_process_listener_from_smcinvoke," in client
    inbound, = [s for s in header.splitlines() if s.startswith("#define QTEE_RESULT_INBOUND_REQ_NEEDED ")]
    source = "#define CONFIG_QSEECOM_PROXY "+str(int(enabled))+"\n"+inbound+"\n"+prelude
    if enabled:
        source += extract(header, "enum qseecom_qceos_cmd_status {")+";\n"
    source += extract(client, "static int __qseecom_process_listener_from_smcinvoke(")
    if enabled:
        source += extract(proxy, "int qseecom_process_listener_from_smcinvoke(")
    source += extract(core, "int si_object_do_invoke(")+cases
    run(source)
    caller = (directory/"qcom_scm_invoke.c").read_text()
    constants = "\n".join(s for s in caller.splitlines() if s.startswith("#define SCM_EBUSY_"))
    run(transport+constants+"\n"+extract(caller, "int si_object_invoke_ctx_invoke(")+retry_cases)


ack_helpers = r"""
typedef uint32_t u32;
typedef int32_t s32;
static u64 value;
static int trace_count, failure;
static void trace_si_objcet_do_ctx_invoke_ret(int id, int flags, int i, u64 response, int ret)
{
    assert(i == 0 && ++trace_count == calls);
    assert(!!(flags & OIC_FLAG_BUSY) == (calls == 2));
    assert(ret == (transport_error == calls ? failure : 0));
    assert(response == (ret ? UINT64_MAX : calls == 1 && inbound ? QTEE_RESULT_INBOUND_REQ_NEEDED : status));
}
static int synthetic_call(int callback, unsigned out, unsigned size, u64 *result, u64 *response)
{
    assert(callback == calls && ++calls <= 2 && out == 23 && size == 24);
    if (transport_error == calls)
        return failure;
    *response = calls == 1 && inbound ? QTEE_RESULT_INBOUND_REQ_NEEDED : status;
    *result = value;
    return 0;
}
static int qcom_scm_qtee_invoke_smc(unsigned in, unsigned len, unsigned out, unsigned size,
                                   u64 *result, u64 *response)
{
    assert(in == 11 && len == 12);
    return synthetic_call(0, out, size, result, response);
}
static int qcom_scm_qtee_callback_response(unsigned out, unsigned size, u64 *result, u64 *response)
{
    return synthetic_call(1, out, size, result, response);
}
"""

ack_cases = r"""
int main(void)
{
    struct si_object obj = {0};
    struct si_arg args[2] = {{0}};
    int count = 0;
    const u64 statuses[] = {0, 1, 2, 4, UINT32_MAX, 1ULL << 32};
    const u64 values[] = {0, 1, INT32_MAX, 0x80000000, UINT32_MAX, UINT64_MAX,
                          0xffffffff80000000ULL, 1ULL << 32, 0xffffffff00000000ULL, 0xffffffff7fffffffULL};
    (void)observed;
    (void)result_code;
    for (unsigned s = 0; s < sizeof(statuses)/sizeof(*statuses); ++s)
    for (unsigned v = 0; v < sizeof(values)/sizeof(*values); ++v)
    for (inbound = 0; inbound <= 1; ++inbound)
    for (transport_error = 0; transport_error <= 1+inbound; ++transport_error)
    for (failure = -16; failure <= -5; failure += 11)
    for (output_error = 0; output_error >= -1; --output_error) {
        struct si_object_invoke_ctx ctx = {0};
        ctx.in.paddr = 11; ctx.in.msg.size = 12;
        ctx.out.paddr = 23; ctx.out.msg.size = 24;
        status = statuses[s]; value = values[v];
        trace_count = calls = updates = released = fetched = uninit = output_puts = input_puts = revived = 0;
        int result = 42;
        int ret = si_object_do_invoke(&ctx, &obj, 0, args, &result);
        int valid = !transport_error && !status && v < 7;
        int first_error = transport_error == 1;
        int update = valid && !value;
        assert(ret == (first_error ? -EAGAIN : !valid ? -ENODEV : update ? output_error : 0));
        assert(result == (valid ? (int)value : 42));
        assert(updates == update && output_puts == (update && output_error ? 2 : 0));
        assert(calls == (first_error ? 1 : 1+inbound) && calls == trace_count);
        assert(uninit == 1 && revived == !!transport_error && input_puts == first_error);
        assert(released == calls-!!transport_error && fetched == released);
        assert(ctx.flags == (first_error ? 0 : OIC_FLAG_QTEE));
        ++count;
    }
    printf("PASS %d ACK direct cases, result width, callbacks and ownership\n", count);
}
"""


def test_ack(root):
    directory = root/"si_ack"
    header = (directory/"si_core.h").read_text()
    inbound, = [s for s in header.splitlines() if s.startswith("#define QTEE_RESULT_INBOUND_REQ_NEEDED ")]
    part = prelude.split("static int si_object_invoke_ctx_invoke(")[0]
    part = part.replace("struct { struct { void *addr; } msg; } out;",
                        "struct { unsigned paddr; struct { void *addr; unsigned size; } msg; } in, out;")
    caller = (directory/"qcom_scm_invoke.c").read_text()
    core = (directory/"si_core.c").read_text()
    assert "msleep(" not in caller and "qcom_scm_invoke_smc(" not in caller
    source = "#define CONFIG_QSEECOM_PROXY 0\n"+inbound+"\n"+part+ack_helpers
    source += extract(caller, "int si_object_invoke_ctx_invoke(")
    run(source+extract(core, "int si_object_do_invoke(")+ack_cases)


def run(source):
    with tempfile.TemporaryDirectory() as temp:
        src = Path(temp)/"result.c"
        binfile = src.with_suffix(".exe")
        src.write_text(source, encoding="utf-8")
        subprocess.run(shlex.split(os.getenv("HOSTCC", "cc")) + [
            "-std=c11", "-UNDEBUG", "-Wall", "-Werror", str(src), "-o", str(binfile)], check=True)
        subprocess.run([str(binfile)], check=True, timeout=10)


if __name__ == "__main__":
    for enabled in (False, True):
        test(Path(sys.argv[1]), enabled)
    test_ack(Path(sys.argv[1]))
