#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Run the staged probe and IRQ range handling against synthetic providers."""
from pathlib import Path
import runpy

model = r"""
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>
#define EPROBE_DEFER 517
#define GH_VMID_INVAL UINT16_MAX
#define IS_ERR_OR_NULL(n) (!(n))
#define dev_err(...)
#define pr_warn(...)
#define __free(n) __attribute__((cleanup(put)))
typedef uint32_t u32;
struct device_node { int refs; };
struct device { void *platform_data; };
struct auxiliary_device { struct device dev; };
struct auxiliary_device_id { int id; };
struct gh_vm_property { uint16_t vmid; };
enum gh_vm_names { GH_PRIMARY_VM, OTHER, GH_VM_MAX };
static struct device_node hyper, manager, identity, parent, *gh_rm_intc;
static void *rm, *gh_rm_irq_domain;
static u32 gh_rm_base_virq, first, vm, owner;
static bool peer_registered, gh_rm_core_initialized;
static int fault, guest, legacy, core, peer, pending, checked, maps, fail, allocs;
static struct device_node *get(struct device_node *n) { ++n->refs; return n; }
static void of_node_put(struct device_node *n) { if (n) { --n->refs; assert(n->refs >= 0); } }
static void put(struct device_node **p) { of_node_put(*p); }
static struct device_node *of_find_node_by_path(const char *p) {
    assert(!strcmp(p,"/hypervisor"));
    return fault==1 ? NULL : get(&hyper);
}
static struct device_node *of_get_compatible_child(struct device_node *root, const char *s) {
    assert(root==&hyper);
    if (!strcmp(s,"gunyah-resource-manager")) return fault==3 ? NULL : get(&manager);
    if (fault==10 || (legacy && !strcmp(s,"qcom,gunyah-vm-id-1.0"))) return NULL;
    assert(!strcmp(s,legacy?"qcom,haven-vm-id-1.0":"qcom,gunyah-vm-id-1.0"));
    return get(&identity);
}
static int of_device_is_available(struct device_node *n) {
    return fault!=(n==&manager?4:11);
}
static int of_property_read_u32(struct device_node *n, const char *key, u32 *v) {
    if (n==&manager) {
        assert(!strcmp(key,"qcom,free-irq-start"));
        *v=first;
        return fault==5 ? -EINVAL : 0;
    }
    assert(n==&identity);
    if (!strcmp(key,"qcom,vmid")) { *v=vm; return fault==12 ? -EINVAL : 0; }
    assert(!strcmp(key,"qcom,owner-vmid"));
    *v=owner;
    return !guest || fault==13 ? -EINVAL : 0;
}
#define of_property_present(n,k) (guest || fault==13)
static int of_property_read_string(struct device_node *n, const char *k, const char **v) {
    assert(n==&identity && !strcmp(k,"qcom,image-name"));
    *v="fixture";
    return fault==14 ? -EINVAL : 0;
}
#define gh_get_vm_name(s) (fault==15 ? GH_VM_MAX : fault==16 ? GH_PRIMARY_VM : OTHER)
#define gh_init_vm_prop_table() ((void)0)
static int gh_update_vm_prop_table(enum gh_vm_names name, struct gh_vm_property *p) {
    assert(p->vmid == ((guest && name==GH_PRIMARY_VM) ? owner : vm));
    return fault==(name==GH_PRIMARY_VM ? 17 : 18) ? -EEXIST : 0;
}
#define of_irq_find_parent(n) (fault==7 ? NULL : get(&parent))
#define irq_find_host(n) (fault==8 ? NULL : &parent)
#define gunyah_rm_notifier_register(p,n) (fault==9 ? -EIO : (++core,0))
#define gunyah_rm_notifier_unregister(p,n) do { assert(core==1 && (p)==&manager); --core; } while(0)
#define gh_rm_register_notifier(n) (fault==19 ? -EIO : (++peer,0))
#define gh_rm_unregister_notifier(n) do { assert(!core && peer==1); --peer; } while(0)
#define gh_vm_check_peer(d,n) do { assert(peer==1 && core==1); ++checked; } while(0)
#define schedule_work(w) do { assert(gh_rm_core_initialized); ++pending; } while(0)
#define cancel_work_sync(w) do { assert(!peer && !core); pending=0; } while(0)
#define idr_destroy(i) ((void)0)
#define IRQ_OFFSET 32
#define GIC_V3_SPI_MAX 1019
#define GIC_SPI 0
struct fwnode_handle { int id; };
struct irq_fwspec { struct fwnode_handle *fwnode; u32 param_count, param[3]; };
static unsigned irq_create_fwspec_mapping(struct irq_fwspec *f) {
    assert(f->param_count==3 && f->param[1]==first-32 && f->param[2]==1);
    ++maps;
    return fail ? 0 : 55;
}
static int allocate(int lo, int hi) {
    assert(lo>=0 && lo<hi && hi==988);
    ++allocs;
    return fail ? -ENOSPC : lo;
}
#define idr_alloc(i,p,lo,hi,g) allocate(lo,hi)
"""

tests = r"""
static int total;
static void clean(void) {
    assert(!hyper.refs && !manager.refs && !identity.refs && !parent.refs);
    assert(!core && !peer && !pending && !peer_registered);
    assert(!gh_rm_core_initialized && !rm && !gh_rm_irq_domain && !gh_rm_base_virq && !gh_rm_intc);
}
static void attempt(int error) {
    struct auxiliary_device a={{ fault==2 ? NULL : &manager }};
    checked=0;
    clean();
    assert(gh_rm_drv_probe(&a,NULL)==error);
    assert(!hyper.refs && !manager.refs && !identity.refs);
    if (!error) {
        assert(gh_rm_drv_probe(&a,NULL)==-EBUSY);
        assert(parent.refs==1 && gh_rm_intc==&parent && rm==&manager && gh_rm_irq_domain);
        assert(gh_rm_core_initialized && gh_rm_base_virq==first && core==1);
        assert(peer==guest && pending==guest && checked==guest && peer_registered==guest);
        gh_rm_drv_remove(&a);
    } else assert(!checked);
    clean();
    ++total;
}
int main(void) {
    int expected[]={0,-ENODEV,-ENODEV,-ENODEV,-ENODEV,-ENODEV,0,-ENXIO,-EPROBE_DEFER,-EIO,
                    -ENODEV,-ENODEV,-EINVAL,-EINVAL,-EINVAL,-EINVAL,-EINVAL,-EEXIST,-EEXIST,-EIO};
    u32 bad[]={0,65535,65536,UINT32_MAX};
    for (legacy=0;legacy<2;++legacy) for (guest=0;guest<2;++guest) {
        first=32; vm=2; owner=3;
        for (int f=1;f<20;++f) {
            if (f==6 || (!guest && f>=14 && f!=17)) continue;
            fault=f; attempt(expected[f]);
            fault=0; attempt(0);
        }
        for (int i=0;i<4;++i) {
            vm=bad[i]; attempt(-EINVAL); vm=2;
            if (guest) { owner=bad[i]; attempt(-EINVAL); owner=3; }
        }
        if (guest) { owner=vm; attempt(-EINVAL); owner=3; }
        for (first=0;first<1025;++first) {
            int valid=first>=32 && first<=1019;
            attempt(valid?0:-ENODEV);
            for (fail=0;fail<2;++fail) {
                maps=allocs=0;
                assert(gh_get_irq(first,1,NULL)==(!valid?-EINVAL:fail?-ENXIO:55));
                assert(gh_get_virq((int)first,-1)==(!valid?-EINVAL:fail?-ENOSPC:(int)first));
                assert(maps==valid && allocs==valid);
            }
        }
    }
    printf("PASS %d Pineapple probes, 16400 IRQ mapping and allocation cases\n",total);
}
"""


def test(directory):
    h = runpy.run_path(str(Path(__file__).with_name("test-service-result.py")))
    core = (directory/"gh_rm_core.c").read_text()
    irq = (directory/"irq.c").read_text()
    code = "".join(h["extract"](core, key) for key in (
        "static int gh_vm_probe(", "static void pineapple_release_rm(",
        "static int gh_rm_drv_probe(", "static void gh_rm_drv_remove("))
    code += "".join(h["extract"](irq, key) for key in ("int gh_get_irq(", "int gh_get_virq("))
    h["run"](model+code+tests)
