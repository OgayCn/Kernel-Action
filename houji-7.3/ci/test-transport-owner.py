#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise descriptor creation and reply cleanup without a real transport."""
from pathlib import Path
import runpy

pre = r"""
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdlib.h>
#include <assert.h>
#include <errno.h>
#include <stdio.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32, gh_memparcel_handle_t, gh_label_t;
typedef uint64_t u64;
#define U16_MAX UINT16_MAX
#define U8_MAX UINT8_MAX
#define GH_VMID_INVAL UINT16_MAX
#define __packed __attribute__((packed))
#define ERR_PTR(n) ((void *)(intptr_t)(n))
#define PTR_ERR(p) ((intptr_t)(p))
#define IS_ERR(p) ((uintptr_t)(p) >= (uintptr_t)-4095)
#define ERR_CAST(p) ((void *)(p))
#define struct_size(p,f,n) (sizeof(*(p)) + (n)*sizeof((p)->f[0]))
#define pr_err(...)
#define trace_gh_rm_mem_accept(...)
#define trace_gh_rm_mem_accept_reply(...)
#define GH_RM_RPC_MSG_ID_CALL_MEM_ACCEPT 1
#define GH_RM_MEM_ACCEPT_MAP_IPA_CONTIGUOUS 16
#define GH_RM_MEM_ACCEPT_DONE 128
#define GH_MEM_ACCEPT_RESP_INCOMPLETE 1
static int live, fail_alloc;
static void *z(size_t n) {
    if (fail_alloc) return NULL;
    void *p=calloc(1,n);
    assert(p);
    ++live;
    return p;
}
#define kzalloc(n,f) z(n)
#define kvzalloc(n,f) z(n)
static void kfree(void *p) { if (p) { --live; free(p); } }
struct scatterlist { u64 base, length; };
struct sg_table { struct scatterlist *sgl; unsigned orig_nents; };
#define sg_phys(p) ((p)->base)
#define for_each_sgtable_sg(t,s,i) for ((i)=0,(s)=(t)->sgl;(unsigned)(i)<(t)->orig_nents;++(i),++(s))
struct gh_mem_attr_desc;
struct gh_mem_accept_req_payload_hdr { u8 flags; };
"""

model = r"""
static int fault, calls, released, done, pages, supplied;
static void *rm;
struct gh_sgl_fragment { struct gh_sgl_desc *items[10]; int n; };
static struct gh_mem_accept_req_payload_hdr *prepare(u8 flags, size_t *n) {
    if (fault==1) return ERR_PTR(-EINVAL);
    struct gh_mem_accept_req_payload_hdr *p=z(sizeof(*p));
    p->flags=flags; *n=sizeof(*p);
    return p;
}
#define gh_rm_mem_accept_prepare_request(a,b,c,f,d,e,g,h,i,n) prepare(f,n)
static struct gh_sgl_fragment *gh_sgl_fragment_init(void) {
    return fault==2 ? NULL : z(sizeof(struct gh_sgl_fragment));
}
static void gh_sgl_fragment_release(struct gh_sgl_fragment *g) {
    while (g->n) kfree(g->items[--g->n]);
    kfree(g);
}
static int gh_sgl_fragment_append(struct gh_sgl_fragment *g,struct gh_sgl_desc *s) {
    assert(g->n<10);
    if (fault==8) return -EINVAL;
    if (fault==9) return -ENOMEM;
    g->items[g->n++]=s;
    return 0;
}
static struct gh_sgl_desc *gh_sgl_fragment_combine(struct gh_sgl_fragment *g) {
    assert(g->n==pages);
    return fault==12 ? ERR_PTR(-ENOMEM) : z(4);
}
static void gh_rm_mem_release(u32 handle,u8 flags) { assert(handle==42 && !flags); ++released; }
static int gunyah_rm_call(void *r, u32 id, struct gh_mem_accept_req_payload_hdr *req,
                          size_t len, void **reply, size_t *size) {
    assert(len==sizeof(*req) && id==1 && ++calls<=pages+1);
    if (fault==3 || (fault==13 && calls==pages)) return -EIO;
    if (supplied) {
        *size=fault==4?4:0;
        if (*size) *reply=z(*size);
        return 0;
    }
    if (calls>pages) {
        assert(req->flags==128);
        ++done;
        if (fault==10) return -EIO;
        *size=fault==11?4:0;
        if (*size) *reply=z(*size);
        return 0;
    }
    *size=fault==4?1:fault==5?4:fault==6?19:fault==7?21:20;
    struct gh_mem_accept_resp_payload *p=z(21);
    p->n_sgl_entries=fault==5?0:1;
    p->flags=calls<pages || fault==14;
    *reply=p;
    return 0;
}
"""

tests = r"""
static void accept(int f, int mode, int err, int expected_release, int expected_done) {
    struct gh_sgl_desc in={.n_sgl_entries=1};
    fault=f; calls=released=done=0; supplied=mode==1;
    struct gh_sgl_desc *s=gh_rm_mem_accept(42,0,0,128|(mode==2?16:0),0,
                                          NULL,supplied?&in:NULL,NULL,0);
    if (err) assert(PTR_ERR(s)==err);
    else if (supplied) assert(s==&in);
    else { assert(s && !IS_ERR(s)); kfree(s); }
    assert(released==expected_release && done==expected_done && !live);
}
int main(void) {
    unsigned counts[]={0,1,2,511,512,513,65534,65535,65536,UINT32_MAX};
    struct scatterlist *sg=calloc(65535,sizeof(*sg));
    assert(sg);
    for (int i=0;i<65535;++i) { sg[i].base=(i+1)*4096; sg[i].length=4096; }
    for (int i=0;i<10;++i) for (fail_alloc=0;fail_alloc<2;++fail_alloc) {
        unsigned n=counts[i];
        struct sg_table t={sg,n};
        struct gh_sgl_desc *p=mem_buf_sgt_to_gh_sgl_desc(&t);
        if (!n || n>65535) assert(PTR_ERR(p)==-EINVAL);
        else if (fail_alloc) assert(PTR_ERR(p)==-ENOMEM);
        else {
            assert(p->n_sgl_entries==n && !p->reserved);
            for (unsigned j=0;j<n;++j)
                assert(p->sgl_entries[j].ipa_base==sg[j].base && p->sgl_entries[j].size==4096);
            kfree(p);
        }
    }
    free(sg); fail_alloc=0;
    int ids[]={-1,1,65534,65535,65536}, perms[]={-1,1,3,255,256};
    for (int a=0;a<5;++a) for (int b=0;b<5;++b) {
        struct gh_acl_desc *p=mem_buf_vmid_perm_list_to_gh_acl(&ids[a],&perms[b],1);
        if (a==0 || a>2 || !b || b==4) assert(PTR_ERR(p)==-EINVAL);
        else {
            assert(p->n_acl_entries==1 && !p->acl_entries[0].reserved);
            assert(p->acl_entries[0].vmid==ids[a] && p->acl_entries[0].perms==perms[b]);
            kfree(p);
        }
    }
    for (pages=1;pages<=8;++pages) {
        accept(0,0,0,0,1);
        accept(1,0,-EINVAL,0,0);
        accept(2,0,-ENOMEM,0,0);
        accept(3,0,-EIO,0,0);
        for (int f=4;f<=8;++f) accept(f,0,-EINVAL,1,0);
        accept(9,0,-ENOMEM,1,0);
        accept(10,0,-EIO,1,1);
        accept(11,0,-EINVAL,1,1);
        accept(12,0,-ENOMEM,1,1);
        accept(13,0,-EIO,pages>1,0);
        accept(0,1,0,0,0);
        accept(4,1,-EINVAL,1,0);
        accept(14,2,-EINVAL,1,0);
    }
    puts("PASS 45 descriptor cases and 136 synthetic RM accept and rollback cases");
}
"""


def test(rm, owner):
    h = runpy.run_path(str(Path(__file__).with_name("test-service-result.py")))
    get = h["extract"]
    pub = (rm/"include/linux/gunyah/gh_rm_drv.h").read_text()
    priv = (rm/"gh_rm_drv_private.h").read_text()
    iface = (rm/"gh_rm_iface.c").read_text()
    client = (owner/"mem-buf-dev-gh.c").read_text()
    code = pre
    for key in ("gh_acl_entry", "gh_acl_desc", "gh_sgl_entry", "gh_sgl_desc", "gh_mem_accept_resp_payload"):
        code += get(priv if key.startswith("gh_mem") else pub, "struct "+key+" {").rstrip()+" __packed;\n"
    code += model
    code += get(client, "struct gh_acl_desc *mem_buf_vmid_perm_list_to_gh_acl(")
    code += get(client, "struct gh_sgl_desc *mem_buf_sgt_to_gh_sgl_desc(")
    code += get(iface, "static int gh_rm_mem_accept_check_resp(")
    code += get(iface, "struct gh_sgl_desc *gh_rm_mem_accept(")
    h["run"](code+tests)
