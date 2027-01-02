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
#define IS_ENABLED(x) 1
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
static int status, result_code, output_error, transport_error, inbound;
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
    *response = (calls == 1 && inbound) ? QTEE_RESULT_INBOUND_REQ_NEEDED : status;
    *result = result_code;
    *data = 0;
    return transport_error;
}
"""
cases = r"""
int main(void)
{
    struct si_object obj = {0};
    struct si_arg args[2] = {{0}};
    int count = 0;
    for (int listener = 0; listener <= 1; ++listener)
    for (status = 0; status <= 2; ++status)
    for (result_code = 0; result_code <= 1; ++result_code)
    for (inbound = 0; inbound <= 1; ++inbound)
    for (output_error = 0; output_error >= -1; --output_error) {
        qseecom_fun_ops.qseecom_process_listener_from_smcinvoke = listener ?
            __qseecom_process_listener_from_smcinvoke : NULL;
        struct si_object_invoke_ctx ctx = {0};
        observed = updates = released = fetched = uninit = output_puts = input_puts = revived = calls = 0;
        int result = -1;
        int ret = si_object_do_invoke(&ctx, &obj, 0, args, &result);
        int update = !status && !result_code;
        assert(observed == (status ? (listener ? -EOPNOTSUPP : -EAGAIN) : 0));
        assert(ret == (status ? -ENODEV : (update ? output_error : 0)));
        assert(result == result_code && updates == update);
        assert(output_puts == (update && output_error ? 2 : 0));
        assert(released == 1+inbound && fetched == released && calls == released);
        assert(uninit == 1 && !input_puts && !revived && ctx.flags == OIC_FLAG_QTEE);
        ++count;
    }
    struct si_object_invoke_ctx ctx = {0};
    int result;
    inbound = calls = revived = input_puts = uninit = updates = released = fetched = 0;
    transport_error = -1;
    assert(si_object_do_invoke(&ctx, &obj, 0, args, &result) == -EAGAIN);
    assert(calls == 1 && input_puts == 1 && revived == 1 && uninit == 1);
    assert(!updates && !released && !fetched);
    printf("PASS %d synthetic listener/result cases plus initial transport failure\n", count);
}
"""


def main(root):
    core = (root/"si_proxy/si_core.c").read_text()
    header = (root/"si_proxy/si_core.h").read_text()
    client = (root/"separate/qseecom.c").read_text()
    proxy = (root/"proxy/qseecom_proxy.c").read_text()
    assert ".qseecom_process_listener_from_smcinvoke = __qseecom_process_listener_from_smcinvoke," in client
    inbound, = [s for s in header.splitlines() if s.startswith("#define QTEE_RESULT_INBOUND_REQ_NEEDED ")]
    source = inbound+"\n"+prelude+extract(header, "enum qseecom_qceos_cmd_status {")+";\n"
    source += extract(client, "static int __qseecom_process_listener_from_smcinvoke(")
    source += extract(proxy, "int qseecom_process_listener_from_smcinvoke(")
    source += extract(core, "int si_object_do_invoke(")+cases
    with tempfile.TemporaryDirectory() as temp:
        src = Path(temp)/"result.c"
        binfile = src.with_suffix(".exe")
        src.write_text(source, encoding="utf-8")
        subprocess.run(shlex.split(os.getenv("HOSTCC", "cc")) + [
            "-std=c11", "-UNDEBUG", "-Wall", "-Werror", str(src), "-o", str(binfile)], check=True)
        subprocess.run([str(binfile)], check=True, timeout=10)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
