#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Use the staged platform probe and teardown with synthetic kernel resources."""
from pathlib import Path
import runpy

helpers = runpy.run_path(str(Path(__file__).with_name("test-service-result.py")))
pre = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include <stdio.h>
#define IS_ENABLED(x) (x)
#define CONFIG_QSEECOM_COMPAT 1
#define KERNEL_VERSION(a,b,c) ((a)*10000+(b)*100+(c))
#define LINUX_VERSION_CODE KERNEL_VERSION(7,3,6)
#define MAX_THREAD_NUMBER 3
#define POST_KT_SLEEP 7
#define pr_err(...)
#define pr_debug(...)
#define smci_err_ratelimited(...)
#define IS_ERR(p) ((intptr_t)(p) < 0)
#define PTR_ERR(p) ((intptr_t)(p))
#define SMCINVOKE_DEV "smcinvoke"
#define SMCINVOKE_INVOKE_CMD_LEGACY 12
#define SMCINVOKE_INVOKE_CMD 13
#define THIS_MODULE 2
#define OBJECT_ERROR 4
#define OBJECT_ERROR_BUSY 5
#define Object_isNull(x) 1
#define Object_ASSIGN_NULL(x)
#define OBJECT_isERROR(x) (x)
#define IClientEnv_adciShutdown(x) 0
#define msleep(x)
#define SMCINVOKE_INTERFACE_MAX_RETRY 200
#define DMA_BIT_MASK(x) (x)
struct platform_device { struct { int of_node; } dev; };
struct platform_device *smcinvoke_pdev;
static struct { int owner; } smcinvoke_cdev;
static struct device { int x; } *class_dev, *driver_class, token;
static int invoke_cmd, legacy_smc_call;
static unsigned smcinvoke_device_no;
enum worker_thread_type { SHMB_WORKER_THREAD, OBJECT_WORKER_THREAD, ADCI_WORKER_THREAD };
struct task_struct { int ref, started, index; };
struct smcinvoke_worker_thread {
    struct task_struct *postprocess_kthread_task;
    int postprocess_kthread_state, postprocess_kthread_wq;
    enum worker_thread_type type;
};
static struct smcinvoke_worker_thread smcinvoke[3];
static struct task_struct tasks[3];
static const char *thread_name[] = {"shm", "objects", "adci"};
static int fault, ordinal, threads, region, cls, cdev, device, wake, legacy;
static int error(void) { ++ordinal; return ordinal == fault ? -100-fault : 0; }
#define dma_set_mask_and_coherent(dev,mask) error()
#define of_property_read_bool(a,b) legacy
#define init_waitqueue_head(p) (*(p)=1)
#define atomic_set(p,n) (*(p)=(n))
static struct task_struct *create(struct smcinvoke_worker_thread *w, const char *fmt, const char *name)
{
    int err = error();
    if (err) return (void *)(intptr_t)err;
    assert(w == &smcinvoke[threads] && (int)w->type == threads && threads < 3);
    assert(w->postprocess_kthread_wq && w->postprocess_kthread_state == POST_KT_SLEEP);
    assert(!strcmp(fmt, "%s") && !strcmp(name,thread_name[threads]));
    tasks[threads] = (struct task_struct){0,0,threads};
    return &tasks[threads++];
}
#define kthread_create(fn,w,fmt,name) create(w,fmt,name)
static void get_task_struct(struct task_struct *t) { assert(!t->started && !t->ref++); }
static void wake_up_process(struct task_struct *t) { assert(t->ref == 1 && !t->started++); }
static void kthread_stop_put(struct task_struct *t)
{
    assert(t == &tasks[--threads] && t->ref-- == 1 && t->started == 1);
}
static int alloc_chrdev_region(unsigned *dev, unsigned minor, unsigned n, const char *name)
{
    int err = error();
    assert(!region && threads == 3 && !minor && n == 1);
    if (!err) { *dev = 16; region++; }
    return err;
}
static void unregister_chrdev_region(unsigned dev, int n) { assert(!cls && region-- == 1); }
static struct device *class_create(const char *name)
{
    int err = error();
    if (err) return (void *)(intptr_t)err;
    assert(region && !cls++); return &token;
}
static void class_destroy(struct device *p) { assert(!device && !cdev && cls-- == 1); }
#define cdev_init(a,b) ((void)0)
static int cdev_add(void *p, unsigned dev, int n)
{
    int err = error();
    assert(cls && smcinvoke_pdev && dev == 16);
    if (!err) cdev++;
    return err;
}
static void cdev_del(void *p) { assert(!device && cdev-- == 1); }
static struct device *device_create(void *p, void *parent, unsigned dev, void *data, const char *name)
{
    int err = error();
    if (err) return (void *)(intptr_t)err;
    assert(cdev && !device++); return &token;
}
static void device_destroy(void *p, unsigned dev) { assert(device-- == 1); }
#if CONFIG_QSEECOM_PROXY
static int get_qseecom_kernel_fun_ops(void) { assert(device); return error(); }
#endif
static void __wakeup_postprocess_kthread(void *p) { assert(device && threads == 3); ++wake; }
"""
tests = r"""
int main(void)
{
    struct platform_device dev = {0};
    int count = 0;
    for (legacy = 0; legacy <= 1; legacy++)
    for (int round = 0; round < 8; round++)
    for (int step = 1; step <= 8 + CONFIG_QSEECOM_PROXY; step++)
    for (int pass = 0; pass <= 1; pass++) {
        ordinal = wake = 0;
        fault = pass ? 0 : step;
        int rc = smcinvoke_probe(&dev);
        assert(rc == (pass ? 0 : -100-step) && wake == pass);
        if (pass) {
            assert(smcinvoke_pdev == &dev && invoke_cmd == (legacy ? 12 : 13));
            smcinvoke_remove(&dev);
        }
        assert(!threads && !region && !cls && !cdev && !device && !smcinvoke_pdev);
        for (int i = 0; i < 3; i++)
            assert(!tasks[i].ref && !smcinvoke[i].postprocess_kthread_task);
        ++count;
    }
    printf("PASS compat proxy=%d %d probe failures and rebind attempts\n", CONFIG_QSEECOM_PROXY, count);
}
"""


def test(path, proxy, *, n3=False):
    src = path.read_text()
    extract = helpers["extract"]
    body = "".join(extract(src, head) for head in ("static void smci_stop_workers(",
        "static int smcinvoke_create_kthreads(", "static void smcinvoke_destroy_kthreads(",
        "static int smcinvoke_probe("))
    remove = extract(src, "static void smcinvoke_remove(").replace("\n#endif\n{", "\n{")
    head, cases = pre, tests
    if n3:
        head = head.replace("static int invoke_cmd, legacy_smc_call;", """
static int scm, active;
#define EOPNOTSUPP 95
#define EPROBE_DEFER 517
#define qcom_scm_is_available() scm
#define qcom_tzmem_bridge_active() active
""")
        cases = cases.replace("for (legacy = 0; legacy <= 1; legacy++)", """
    for (legacy = 0; legacy <= 1; legacy++)
    for (scm = 0; scm <= 1; scm++)
    for (active = 0; active <= 1; active++) {
        if (!legacy && scm && active) continue;
        ordinal = 0;
        int rc = smcinvoke_probe(&dev);
        assert(rc == (legacy || scm ? -EOPNOTSUPP : -EPROBE_DEFER));
        assert(ordinal == 1 && !threads && !region && !cls && !cdev && !device && !smcinvoke_pdev);
    }
    puts("PASS N3 seven unsupported or deferred probes before worker creation");
    legacy = 0;
    scm = active = 1;
""").replace(" && invoke_cmd == (legacy ? 12 : 13)", "").replace("PASS compat proxy=", "PASS N3 proxy=")
    helpers["run"](f"#define CONFIG_QSEECOM_PROXY {int(proxy)}\n"+head+body+remove+cases)
