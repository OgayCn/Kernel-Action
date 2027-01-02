#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise staged subscription and owner binding using synthetic events only."""
from pathlib import Path
import runpy

pre = r"""
#include <stdint.h>
#include <stdbool.h>
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>
#define GH_RM_NOTIF_MEM_SHARED 1
#define GH_RM_NOTIF_MEM_RELEASED 2
#define GH_RM_NOTIF_MEM_ACCEPTED 3
#define NOTIFY_DONE 0
#define NOTIFY_OK 1
#define MEM_BUF_CAP_SUPPLIER 1
#define MEM_BUF_CAP_CONSUMER 2
#define MEM_BUF_CAP_DUAL 3
#define ERR_PTR(n) ((void *)(intptr_t)(n))
#define PTR_ERR(p) ((int)(intptr_t)(p))
#define IS_ERR(p) ((uintptr_t)(p)>=(uintptr_t)-4095)
#define dev_err(...)
#define guard(n) ignore
#define ignore(p) ((void)0)
#define IS_ENABLED(c) 1
#define DMA_BIT_MASK(n) ((n)==64 ? UINT64_MAX : UINT32_MAX)
typedef uint64_t u64;
struct device { int id; };
struct platform_device { struct device dev; };
struct notifier_block { int id; };
struct gh_rm_notif_mem_shared_payload { unsigned mem_info_tag; };
struct gh_rm_notif_mem_released_payload { unsigned mem_info_tag; };
struct gh_rm_notif_mem_accepted_payload { unsigned mem_info_tag; };
static struct device *mem_buf_dev;
static unsigned char mem_buf_capability;
static void *gh_rm_mem_notifier_cookie, *mem_buf_summary;
static int kind, fault, region, active, vm, summary, readers, held, drains, callbacks, passed;
static const char *kinds[]={"invalid","supplier","consumer","dual"};
#define of_property_match_string(n,k,s) (!strcmp(kinds[kind],s)?0:-EINVAL)
#define dma_set_mask_and_coherent(d,m) ((m)==UINT64_MAX && fault!=1 ? 0:-EIO)
#define of_find_property(n,k,u) ((void)(u),region)
#define of_property_present(n,k) region
#define of_reserved_mem_device_init_by_idx(d,n,i) (fault==2 ? -ENODEV : (++active,0))
#define of_reserved_mem_device_release(d) do { assert(active==1); --active; } while(0)
#define mem_buf_vm_init(d) (fault==3 ? -ENOMEM : (++vm,0))
#define mem_buf_vm_exit() do { assert(vm==1 && !gh_rm_mem_notifier_cookie); --vm; } while(0)
#define debugfs_create_file(a,b,c,d,e) (++summary,&summary)
#define debugfs_remove(d) do { assert((d)==&summary && summary==1); --summary; } while(0)
#define mutex_lock(l) do { assert(!held); ++held; } while(0)
#define mutex_unlock(l) do { assert(held==1); --held; } while(0)
#define srcu_read_lock(s) (++readers)
#define srcu_read_unlock(s,i) do { assert(readers==(i)); --readers; } while(0)
#define synchronize_srcu(s) do { assert(!readers && !held); ++drains; } while(0)
"""

model = r"""
static struct mem_notifier_entry mem_notifier_entries[GH_MEM_NOTIFIER_TAG_MAX];
_Static_assert(GH_MEM_NOTIFIER_TAG_MEM_BUF==58,"check Pineapple camera range");
static void mem_buf_vmperm_gh_notifier(enum gh_mem_notifier_tag t,unsigned long a,void *d,void *m) {
    assert(t==GH_MEM_NOTIFIER_TAG_MEM_BUF && a==2 && !d && m && readers==1 && !held && vm);
    ++callbacks;
}
"""

tests = r"""
static void empty(void) {
    assert(!readers && !held && !mem_buf_dev && !mem_buf_capability && !active && !vm);
    assert(!summary && !gh_rm_mem_notifier_cookie && !mem_buf_summary);
    assert(!mem_notifier_entries[GH_MEM_NOTIFIER_TAG_MEM_BUF].handler);
}
int main(void) {
    struct platform_device device={{1}}, other={{2}};
    struct gh_rm_notif_mem_released_payload msg={GH_MEM_NOTIFIER_TAG_MEM_BUF};
    assert(PTR_ERR(gh_mem_notifier_register(GH_MEM_NOTIFIER_TAG_MAX,mem_buf_vmperm_gh_notifier,NULL))==-EINVAL);
    assert(PTR_ERR(gh_mem_notifier_register(GH_MEM_NOTIFIER_TAG_MEM_BUF,NULL,NULL))==-EINVAL);
    for (int round=0;round<16;++round) for (kind=0;kind<4;++kind)
    for (region=0;region<2;++region) for (fault=0;fault<=4;++fault) {
        empty();
        int before=drains, old=callbacks;
        void *existing=NULL;
        if (fault==4) {
            existing=gh_mem_notifier_register(GH_MEM_NOTIFIER_TAG_MEM_BUF,mem_buf_vmperm_gh_notifier,NULL);
            assert(!IS_ERR(existing));
        }
        int expected=!kind?-EINVAL:fault==1?-EIO:(fault==2 && region)?-ENODEV:
                     fault==3?-ENOMEM:fault==4?-EEXIST:0;
        assert(mem_buf_probe(&device)==expected);
        if (!expected) {
            assert(vm==1 && active==region && mem_buf_dev==&device.dev && mem_buf_capability==kind);
            assert(mem_buf_probe(&other)==-EBUSY);
            mem_buf_remove(&other);
            assert(gh_mem_notifier_call(NULL,2,NULL)==NOTIFY_DONE);
            assert(gh_mem_notifier_call(NULL,4,&msg)==NOTIFY_DONE);
            for (msg.mem_info_tag=0;msg.mem_info_tag<=GH_MEM_NOTIFIER_TAG_MAX;++msg.mem_info_tag)
                assert(gh_mem_notifier_call(NULL,2,&msg)==(msg.mem_info_tag<GH_MEM_NOTIFIER_TAG_MAX));
            msg.mem_info_tag=GH_MEM_NOTIFIER_TAG_MEM_BUF;
            assert(callbacks==old+1);
            mem_buf_remove(&device);
            assert(drains==before+1);
        } else {
            assert(drains==before);
            if (existing) {
                assert(mem_notifier_entries[GH_MEM_NOTIFIER_TAG_MEM_BUF].handler);
                gh_mem_notifier_unregister(existing);
            }
        }
        mem_buf_remove(&device);
        gh_mem_notifier_call(NULL,2,&msg);
        assert(callbacks==old+!expected);
        empty(); ++passed;
    }
    printf("PASS %d supplier, consumer, dual and invalid probes, %d callbacks before removal\n",passed,callbacks);
}
"""


def test(rm, owner):
    get = runpy.run_path(str(Path(__file__).with_name("test-service-result.py")))
    extract = get["extract"]
    hdr = (rm/"include/linux/gunyah/gh_mem_notifier.h").read_text()
    notify = (rm/"gh_mem_notifier.c").read_text()
    dma = (owner/"mem_buf_dma_buf.c").read_text().split("#else /* CONFIG_QCOM_MEM_BUF_DEV_GH */")
    dev = (owner/"mem-buf-dev.c").read_text()
    code = pre+hdr[hdr.index("enum gh_mem_notifier_tag {"):hdr.index("#if IS_ENABLED(CONFIG_GH_MEM_NOTIFIER)")]
    code += extract(notify, "struct mem_notifier_entry {")+";\n"+model
    for name in ("static bool gh_mem_notifier_tag_valid(", "void *gh_mem_notifier_register(",
                 "void gh_mem_notifier_unregister(", "static enum gh_mem_notifier_tag gh_mem_notifier_get_tag(",
                 "static int gh_mem_notifier_call("):
        code += extract(notify, name)
    code += extract(dma[0], "static int mem_buf_vmperm_gh_notifier_register(")
    code += extract(dma[1], "void mem_buf_dma_buf_exit(")+extract(dma[1], "int mem_buf_dma_buf_init(")
    code += extract(dev, "static int mem_buf_probe(")+extract(dev, "static void mem_buf_remove(")
    get["run"](code+tests)
