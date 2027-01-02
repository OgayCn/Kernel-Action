#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Run both sides of the temporary API with synthetic permissions only."""
from pathlib import Path
import runpy

model = r"""
#define IS_ERR_OR_NULL(p) (!(p))
#define WARN_ON(p) (p)
#define QCOM_SCM_PERM_RWX 7
#define MEM_BUF_MEMPARCEL_INVALID (-1)
#define EXPORT_SYMBOL_GPL(s)
static int current_vmid = 3;
struct mem_buf_vmperm {
    struct dma_buf *dmabuf;
    int lock, mapcount, flags, memparcel_hdl, nr_acl_entries, current_vm_perms;
    size_t size;
    uint32_t *vmids, *perms;
    const void *bridge_cookie;
};
static struct mem_buf_vmperm vm;
static int unsupported;
static struct mem_buf_vmperm *to_mem_buf_vmperm(struct dma_buf *b)
{
    return unsupported || b != &buffer ? NULL : &vm;
}
static void init_owner(void)
{
    ids[0] = 3;
    perms[0] = 7;
    vm = (struct mem_buf_vmperm){
        .dmabuf = &buffer, .mapcount = 1, .memparcel_hdl = -1,
        .nr_acl_entries = 1, .current_vm_perms = 7, .size = buffer.size,
        .vmids = ids, .perms = perms,
    };
}
"""
testcases = r"""
    int combinations = 0;
    buffer.size = 4096;
    for (int p = 0; p < 16; ++p)
    for (int c = 0; c < 16; ++c)
    for (int missing = 0; missing < 17; ++missing) {
        init_owner();
        perms[0] = p;
        vm.current_vm_perms = c;
        switch (missing) {
        case 1: vm.nr_acl_entries = 2; break;
        case 2: vm.mapcount = 0; break;
        case 3: vm.size--; break;
        case 4: vm.dmabuf = NULL; break;
        case 5: vm.memparcel_hdl = 42; break;
        case 6: vm.vmids = NULL; break;
        case 7: vm.perms = NULL; break;
        case 8: ids[0] = 4; break;
        case 9: unsupported = 1; break;
        case 10: current_vmid = 4; ids[0] = 4; break;
        case 11: vm.nr_acl_entries = 0; break;
        case 12: case 13: case 14: case 15: case 16: vm.flags = 1 << (missing-12); break;
        }
        assert(mem_buf_bridge_hold(&buffer, NULL));
        int ok = !missing && c == p && (p == 6 || p == 7);
        assert((mem_buf_bridge_hold(&buffer, &obj) == 0) == ok);
        assert(!vm.lock && perms[0] == (unsigned)p);
        if (ok) {
            assert(vm.bridge_cookie == &obj);
            assert(mem_buf_bridge_hold(&buffer, &vm) == -EBUSY);
            assert(try_transition(&vm) == -EBUSY && !vm.lock);
            mem_buf_bridge_drop(&buffer, &vm);
            assert(vm.bridge_cookie == &obj);
            mem_buf_bridge_drop(&buffer, &obj);
        }
        assert(!vm.bridge_cookie && !try_transition(&vm) && !vm.lock);
        unsupported = 0;
        current_vmid = 3;
        ++combinations;
    }
    printf("PASS %d synthetic ownership and transition checks\n", combinations);
"""


def augment(stub, pre, cases, owner):
    g = runpy.run_path(str(Path(__file__).with_name("service-guard.py")))
    src = (owner/"mem_buf_dma_buf.c").read_text()
    assert src.count(g["guard"]) == src.count(g["deny"]) == 1
    start = src.index("static int mem_buf_lend_internal(")
    portion = src[start:src.index("\n}", start)]
    assert portion.index("mutex_lock(&vmperm->lock)") < portion.index(g["deny"]) < portion.index("validate_lend_mapcount(")
    transition = "\nstatic int try_transition(struct mem_buf_vmperm *vmperm)\n{\n\tmutex_lock(&vmperm->lock);\n"
    transition += g["deny"]+"\tmutex_unlock(&vmperm->lock);\n\treturn 0;\n}\n"
    # Use the default permission of the reference CMA exporter on odd sizes.
    stub = stub.replace("fault == 9 ? 4 : 6", "fault == 9 ? 4 : (mapped/4096)%2 ? 7 : 6")
    before = "static int qcom_tzmem_shm_bridge_create("
    pre = pre.replace(before, model+g["guard"]+transition+before)
    pre = pre.replace("assert(bridge_postprocess_lock &&", "assert(vm.bridge_cookie && try_transition(&vm) == -EBUSY);\n    assert(bridge_postprocess_lock &&")
    cases = cases.replace("int count = 0;", testcases+"\n    int count = 0;")
    cases = cases.replace("dma = 8192;", "init_owner(); vm.current_vm_perms = n%2 ? 7 : 6;\n        dma = 8192;")
    cases = cases.replace("++count;", "assert(!vm.bridge_cookie && !vm.lock);\n        ++count;")
    cases = cases.replace("fault = 0;\n        waits", "init_owner(); vm.current_vm_perms = 6;\n        fault = 0;\n        waits")
    cases = cases.replace("list_del(&link->list);", "assert(vm.bridge_cookie == link && try_transition(&vm) == -EBUSY);\n        list_del(&link->list);")
    cases = cases.replace("synthetic bindings,", "guarded bindings,")
    return stub, pre, cases
