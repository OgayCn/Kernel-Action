#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise an isolated ACK translation with synthetic IDs and a recording stub."""
from pathlib import Path
import runpy

here = Path(__file__).resolve().parent
batch = runpy.run_path(str(here/"test-service-batches.py"))
h = batch["h"]
pre = batch["model"].split("#define le32_to_cpu")[0]+r"""
#include <string.h>
typedef uint64_t phys_addr_t;
#define IS_ENABLED(x) x
#define QCOM_SCM_PERM_RWX 7
#define EPROBE_DEFER 517
#define SECURE_PAGE_MAGIC 1234
#define BIT_ULL(i) (UINT64_C(1) << (i))
#define U64_MAX UINT64_MAX
struct scatterlist { u64 page; unsigned length, offset; struct scatterlist *next; };
struct sg_table { struct scatterlist *sgl; unsigned nents, orig_nents; };
struct qcom_scm_vmperm { int vmid, perm; };
struct qcom_scm_current_perm_info { unsigned vmid; unsigned perm; };
struct qcom_scm_mem_map_info { u64 key; size_t len; };
struct hyp_assign_debug_track { int unused; };
static struct hyp_assign_debug_track track_stub;
static int qcom_secure_buffer_dev, fault, calls, allocations, tracked, writes, updated;
static unsigned expected_count, expected_ids, pages;
static u64 expected_tag;
#define sg_page(s) ((s)->page)
#define sg_next(s) ((s)->next)
#define sg_phys(s) ((s)->page)
#define for_each_sg(first,p,n,i) for ((p)=(first),(i)=0;(unsigned)(i)<(n);(i)++,(p)=sg_next(p))
#define qcom_scm_is_available() (fault!=1)
#define kcalloc(n,s,g) (fault==2 ? NULL : (++allocations,calloc(n,s)))
#define kzalloc(s,g) (fault==3 ? NULL : (++allocations,calloc(1,s)))
#define kfree(p) do { assert(allocations-->0); free(p); } while(0)
#define alloc_debug_tracking(i,p,n) (fault==4 ? NULL : (++tracked,&track_stub))
#define put_track(t) do { if (t) assert(tracked--==1); } while(0)
#define qcom_scm_populate_vmperm_info(p,v,b) do { (p)->vmid=(v); (p)->perm=(b); } while(0)
#define qcom_scm_populate_mem_map_info(p,b,l) do { (p)->key=(b); (p)->len=(l); } while(0)
#define check_debug_tracking(s,l,r,m) assert((s)->key==PAGE_SIZE && (s)->len==pages*PAGE_SIZE && (m)==expected_ids*sizeof(*(r)))
#define update_debug_tracking(s,l,r,m,t) (++updated)
#define trace_hyp_assign_info(...)
static void set_each_page_of_sg(struct sg_table *table, unsigned n, u64 tag)
{
    assert(calls==1 && table->nents==expected_count && n==expected_count && tag==expected_tag);
    writes++;
}
static int qcom_scm_assign_mem(u64 base, size_t len, u64 *src, struct qcom_scm_vmperm *dest, int n)
{
    assert(!calls++ && *src==(BIT_ULL(4)|BIT_ULL(6)));
    assert(base==PAGE_SIZE && len==pages*PAGE_SIZE && (unsigned)n==expected_ids);
    u64 result=0;
    for (int i=0;i<n;++i) {
        assert(dest[i].vmid==i && dest[i].perm==1+i%7);
        result |= BIT_ULL(i);
    }
    if (fault==5) return -EIO;
    if (fault==6) return 17;
    *src=fault==7 ? 0 : result;
    return 0;
}
"""
tests = r"""
int main(void)
{
    int count=0, successes=0;
    for (unsigned n=1;n<=32;++n)
    for (unsigned num=1;num<=31;++num)
    for (fault=0;fault<=26;++fault) {
        struct scatterlist list[32];
        struct sg_table t={list,n,n};
        u32 src[]={4,6};
        int ids[31], perms[31];
        expected_count=n;
        expected_ids=num;
        expected_tag=num>=4 ? 0 : SECURE_PAGE_MAGIC;
        pages=0;
        for (unsigned i=0;i<n;++i) {
            unsigned length=1+i%3;
            list[i]=(struct scatterlist){(pages+1)*PAGE_SIZE, length*PAGE_SIZE,0,i+1<n?list+i+1:NULL};
            pages+=length;
        }
        for (unsigned i=0;i<num;++i) { ids[i]=i; perms[i]=1+i%7; }
        qcom_secure_buffer_dev=fault!=8;
        int sn=2, dn=num;
        switch(fault) {
        case 9: src[1]=src[0]; break;
        case 10: src[0]=31; break;
        case 11: ids[num-1]=31; break;
        case 12: ids[num-1]=num>1?0:-1; break;
        case 13: perms[num-1]=0; break;
        case 14: perms[num-1]=8; break;
        case 15: list[n-1].page=n==1?0:list[n-1].page+PAGE_SIZE; break;
        case 16: list[n-1].offset=1; break;
        case 17: list[n-1].length--; break;
        case 18: list[0].length=BATCH_MAX_SIZE+PAGE_SIZE; break;
        case 19: dn=0; break;
        case 20: sn=-1; break;
        case 21: t.orig_nents++; break;
        case 22: list[0].page=UINT64_MAX-PAGE_SIZE+1; break;
        case 23: list[0].page++; break;
        case 24: t.nents=0; break;
        case 25: dn=32; break;
        case 26: t.sgl=NULL; break;
        }
        int ids0[31]={0}, perms0[31]={0};
        memcpy(ids0,ids,num*sizeof(int)); memcpy(perms0,perms,num*sizeof(int));
        u32 src0=src[0],src1=src[1];
        calls=writes=updated=0;
        int rc=assign_one_span(&t,src,sn,ids,perms,dn);
        bool good=!fault || (fault==4 && !CONFIG_HYP_ASSIGN_DEBUG);
        assert((!rc)==good && writes==good && updated==good);
        assert(calls==(good || (fault>=5 && fault<=7)));
        if (fault==6 || fault==7) assert(rc==-EADDRNOTAVAIL);
        if (fault==5) assert(rc==-EIO);
        assert(src[0]==src0 && src[1]==src1 && !memcmp(ids,ids0,num*sizeof(int)) && !memcmp(perms,perms0,num*sizeof(int)));
        assert(!tracked && !allocations);
        count++; successes+=good;
    }
    printf("PASS span debug=%d %d cases, %d accepted, one call per accepted range\n",CONFIG_HYP_ASSIGN_DEBUG,count,successes);
}
"""


def test(out):
    src = (out/"secure_buffer.c").read_text()
    body = "".join(h["extract"](src, sig) for sig in
                   ("static struct qcom_scm_current_perm_info *\npopulate_dest_info(",
                    "static int check_assignment_span(", "static int assign_one_span("))
    for debug in (0, 1):
        h["run"]("#define CONFIG_HYP_ASSIGN_DEBUG "+str(debug)+"\n"+pre+body+tests)
