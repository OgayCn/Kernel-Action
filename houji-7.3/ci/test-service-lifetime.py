#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Host replay of the native 7.3.6 RM init, hibernation and teardown paths."""
from pathlib import Path
import runpy
import sys

pre = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#define __init
#define __exit
#define __free(t) __attribute__((cleanup(drop_##t)))
#define retain_and_null_ptr(p) ((p)=NULL)
#define no_free_ptr(p) ({ __typeof__(p) saved=(p); (p)=NULL; saved; })
#define pr_err(...)
#define GUNYAH_CAPID_INVAL UINT64_MAX
#define GUNYAH_RESOURCE_TYPE_VCPU 3
#define GUNYAH_RESOURCE_TYPE_MSGQ_TX 1
#define GUNYAH_RESOURCE_TYPE_MSGQ_RX 2
#define PM_HIBERNATION_PREPARE 1
#define PM_POST_HIBERNATION 2
#define NOTIFY_OK 1
#define NOTIFY_DONE 0
#define NOTIFY_BAD 2
#define MISC_DYNAMIC_MINOR 255
#define container_of(p,t,m) ((t *)((char *)(p)-offsetof(t,m)))
#define le32_to_cpu(n) (n)
#define le64_to_cpu(n) (n)
#define kfree(r) ((void)0)
typedef uint32_t u32;
struct notifier_block { int (*notifier_call)(struct notifier_block *,unsigned long,void *); };
struct device_node { int refs; };
struct gunyah_rm_hyp_resources { unsigned n_entries; struct { int type; uint64_t cap_id; } entries[1]; };
struct gunyah_rm {
    struct { int irq,type; uint64_t capid; } tx_ghrsc,rx_ghrsc;
    struct notifier_block pm_nb;
    struct device_node *parent_fwnode;
    struct { const char *name; int minor; void *fops; } miscdev;
    uint64_t vcpu_capid;
    int send_ready;
};
static struct gunyah_rm instance;
static struct device_node root, parent, hyp, node;
static int gunyah_dev_fops, fault, dt, live[3], wake[3], pm, misc, aux, awake, mapped, attempts;
static struct device_node *get(struct device_node *n) { ++n->refs; return n; }
static void of_node_put(struct device_node *n) { if (n) { --n->refs; assert(n->refs>=0); } }
static void drop_device_node(struct device_node **p) { of_node_put(*p); }
static void drop_kfree(struct gunyah_rm **p) { if (*p) assert(!pm && !live[1] && !live[2]); }
#define of_root (&root)
#define of_node_get(n) get(n)
#define of_irq_find_parent(n) (fault==2?NULL:get(&parent))
#define of_fwnode_handle(n) (fault==3?NULL:(n))
#define fwnode_handle_put(n) of_node_put(n)
#define arch_is_gunyah_guest() (fault!=4)
#define of_find_node_by_path(path) (fault==5 ? NULL:get(&hyp))
#define of_get_compatible_child(n,k) (fault==6 ? NULL:get(&node))
#define of_property_read_u64_index(n,k,i,p) (fault==7+2*(i) ? -EINVAL : 0)
#define of_irq_get(n,i) (fault==8+2*(i) ? 0 : 1+(i))
#define kzalloc(n,f) (fault==1 ? NULL : &instance)
#define mutex_init(p) ((void)0)
#define init_completion(p) (*(p)=0)
#define reinit_completion(p) (*(p)=0)
#define complete(p) (++*(p))
#define BLOCKING_INIT_NOTIFIER_HEAD(p) ((void)0)
#define xa_init_flags(p,f) ((void)0)
static int gunyah_rm_probe_info_area(struct gunyah_rm *r) {
    if (dt) return -ENOENT;
    if (fault==11) return -EINVAL;
    r->tx_ghrsc.irq=1; r->rx_ghrsc.irq=2;
    return 0;
}
#define register_pm_notifier(n) (fault==12 ? -EIO : (++pm,0))
#define unregister_pm_notifier(n) do { assert(pm==1); --pm; } while(0)
static int request(int i) {
    assert(i==1 || i==2);
    assert(!live[i]);
    if (fault==12+i) return -EBUSY;
    live[i]=1; return 0;
}
#define request_threaded_irq(i,h,t,f,n,r) request(i)
static int enable_irq_wake(int i) {
    assert(!wake[i] && live[i]);
    if (!(awake & (1<<(i-1)))) return -EINVAL;
    wake[i]=1; return 0;
}
static void disable_irq_wake(int i) { assert(live[i] && wake[i]); wake[i]=0; }
static void free_irq(int i,struct gunyah_rm *r) { assert(!wake[i] && live[i]); live[i]=0; }
#define irq_dispose_mapping(i) assert(!live[i])
#define gunyah_unmap_addrspace_info_area() do { assert(mapped); mapped=0; } while(0)
#define gunyah_map_addrspace_info_area() (fault==17 ? -EIO : (++mapped,0))
#define gunyah_rm_set_vcpu_capid(r,v) ((r)->vcpu_capid=(v))
#define gunyah_rm_get_hyp_resources(r,v,p) (-ENODEV)
#define misc_register(m) (fault==15 ? -EIO : (++misc,0))
#define misc_deregister(m) do { assert(misc==1); --misc; } while(0)
#define gunyah_adev_init(r,n) (fault==16 ? -EIO : (++aux,0))
#define auxiliary_device_delete(a) do { assert(aux==1); ++aux; } while(0)
#define auxiliary_device_uninit(a) do { assert(aux==2); aux=0; } while(0)
#define gunyah_cma_mem_init() 0
#define gunyah_rm_sysfs_register(r) 0
#define gunyah_rm_sysfs_unregister() ((void)0)
#define gunyah_cma_mem_exit() ((void)0)
"""

tests = r"""
static void idle(void) {
    assert(!live[1] && !live[2] && !wake[1] && !wake[2]);
    assert(!rm_state.tx_live && !rm_state.rx_live && !rm_state.tx_wake && !rm_state.rx_wake);
}
static void clean(void) {
    idle();
    assert(!pm && !misc && !aux && !__rm && !rm_state.pm_registered);
    assert(!root.refs && !parent.refs && !hyp.refs && !node.refs);
}
static void connected(void) {
    assert(__rm==&instance && pm==!dt && misc==1 && aux==1 && parent.refs==1);
    assert(!root.refs && !hyp.refs && !node.refs);
    assert(live[1] && live[2] && wake[1]==(awake&1) && wake[2]==(awake>>1));
    assert(instance.send_ready==1);
    assert(gunyah_rm_start_irqs(__rm)==-EBUSY);
}
static int notify(int action) { return instance.pm_nb.notifier_call(&instance.pm_nb,action,NULL); }
int main(void) {
    int restores=0, faults[]={0,11,13,14,17};
    for (int loop=0;loop<8;++loop) for (awake=0;awake<4;++awake) {
        for (dt=0;dt<2;++dt) for (fault=0;fault<=16;++fault) {
            int fail=fault && (fault<=3 || (dt && fault>=4 && fault<=10) ||
                              (!dt && (fault==11 || fault==12)) || fault>=13);
            memset(&instance,0,sizeof(instance));
            clean(); ++attempts;
            int ret=gunyah_rm_init();
            if (fail) assert(ret<0);
            else { assert(!ret); connected(); }
            gunyah_rm_exit(); gunyah_rm_exit(); clean();
        }
        dt=0; fault=0; mapped=1;
        assert(!gunyah_rm_init());
        for (int i=0;i<5;++i) {
            connected();
            assert(notify(0)==NOTIFY_DONE && notify(2)==NOTIFY_DONE && mapped==1);
            assert(notify(1)==NOTIFY_OK && !mapped);
            assert(notify(1)==NOTIFY_BAD);
            idle();
            fault=faults[i]; ++restores;
            if (fault) {
                assert(notify(2)==NOTIFY_BAD && !mapped);
                idle();
                fault=0;
            }
            assert(notify(2)==NOTIFY_OK && mapped==1);
        }
        connected(); gunyah_rm_exit(); clean();
    }
    printf("PASS %d native probes and %d restore cycles, balanced IRQ wake, PM and node references\n",
           attempts,restores);
}
"""


def test(kernel):
    h = runpy.run_path(str(Path(__file__).with_name("test-service-result.py")))
    text = (kernel/"drivers/virt/gunyah/rsc_mgr.c").read_text()
    state = text[text.index("static struct {\n\tbool tx_live"):text.index("static void gunyah_rm_stop_irqs(")]
    source = pre + state + "static struct gunyah_rm *__rm;\n"
    for key in ("static int gunyah_rm_get_of_info(", "static void gunyah_rm_stop_irqs(",
                "static int gunyah_rm_start_irqs(", "static void gunyah_rm_stop(",
                "static int gunyah_rm_hibernation_restore(", "static int __init gunyah_rm_init(",
                "static void __exit gunyah_rm_exit("):
        source += h["extract"](text, key)
    h["run"](source+tests)


if __name__ == "__main__":
    test(Path(sys.argv[1]))
