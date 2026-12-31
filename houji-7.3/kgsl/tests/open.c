// SPDX-License-Identifier: GPL-2.0-only
/* Single-threaded, deterministic interleavings. No devices, logs or client data. */
#undef NDEBUG
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

struct kgsl_device;
struct kgsl_device_private { struct kgsl_device *device; void *process_priv; };
struct inode { unsigned int minor; };
struct file { void *private_data; };
struct ops {
	int (*first_open)(struct kgsl_device *);
	int (*last_close)(struct kgsl_device *);
	struct kgsl_device_private *(*device_private_create)(void);
};
struct platform { int dev; };
struct kgsl_device {
	int mutex, file_mutex, open_count;
	struct platform *pdev;
	const struct ops *ftbl;
#ifdef OBSERVED
#include "seen.inc"
#endif
};
static struct { int devlock; struct kgsl_device *devp[2]; } kgsl_driver;
static char events[2048], labels[32];
static size_t ev, nl;
static int held, pm, live;
static struct kgsl_device_private pool[80];
static unsigned int next;
enum mode { NORMAL, PM_FAIL, ALLOC_FAIL, BRINGUP_FAIL, PRIVATE_FAIL, NESTED };
static enum mode fault;
static struct inode node;
static struct file concurrent;

static void step(char ch)
{
	assert(ev+1 < sizeof(events));
	events[ev++] = ch;
}

static void mutex_lock(int *lock)
{
	assert(!*lock);
	*lock = 1;
	held++;
	step('[');
}

static void mutex_unlock(int *lock)
{
	assert(*lock && held>0);
	*lock = 0;
	held--;
	step(']');
}

#ifdef OBSERVED
static void pr_info(const char *s)
{
	assert(!held && nl+1 < sizeof(labels));
	if (!strcmp(s,"HOUJI-KGSL: first bringup OK\n")) labels[nl++]='B';
	else if (!strcmp(s,"HOUJI-KGSL: first bringup FAILED\n")) labels[nl++]='b';
	else if (!strcmp(s,"HOUJI-KGSL: first client OK\n")) labels[nl++]='C';
	else if (!strcmp(s,"HOUJI-KGSL: first client FAILED\n")) labels[nl++]='c';
	else assert(0);
}
#else
#define houji_step(...) ((void)0)
#define houji_result(...) ((void)0)
#define dev_err(...) ((void)0)
#endif
#define pr_err(s) ((void)0)
#define ARRAY_SIZE(a) ((int)(sizeof(a)/sizeof((a)[0])))
#define iminor(i) ((i)->minor)
#define kgsl_mutex_lock mutex_lock
#define kgsl_mutex_unlock mutex_unlock
#define IS_ERR(x) ((intptr_t)(x)<0)
#define PTR_ERR(x) ((int)(intptr_t)(x))

static int kgsl_open(struct inode *, struct file *);
static int pm_runtime_resume_and_get(int *dev)
{
	assert(!held && dev);
	step('P');
	if (fault==NESTED) {
		/* First caller paused before resume finishes. Caller two wins
		 * file_mutex and starts the GPU. Caller one then fails PM. */
		fault=NORMAL;
		assert(kgsl_open(&node,&concurrent)==0);
		return -EIO;
	}
	if (fault==PM_FAIL) return -EIO;
	pm++;
	return 0;
}
static void pm_runtime_put(int *dev)
{
	assert(!held && dev && pm>0);
	--pm;
	step('p');
}
static struct kgsl_device_private *allocate(void)
{
	assert(!held && pm && next < ARRAY_SIZE(pool));
	step('A');
	if (fault==ALLOC_FAIL) return NULL;
	live++;
	return &pool[next++];
}
static void kfree(struct kgsl_device_private *p)
{
	assert(!held);
	step('K');
	if (p) assert(--live>=0);
}
static int start(struct kgsl_device *d)
{
	assert(held==2 && d->mutex && d->file_mutex && !d->open_count);
	step('B');
	return fault==BRINGUP_FAIL ? -EBUSY : 0;
}
static int stop(struct kgsl_device *d)
{
	assert(held==2 && d->mutex && d->file_mutex && d->open_count==1);
	step('L');
	return 0;
}
static void *kgsl_process_private_open(struct kgsl_device *d)
{
	assert(!held && d->open_count>0);
	step('R');
	return fault==PRIVATE_FAIL ? (void *)(intptr_t)-EINVAL : d;
}
#include "functions.inc"

static void drop(struct file *f)
{
	struct kgsl_device_private *p=f->private_data;
	assert(p && p->process_priv==p->device);
	assert(!kgsl_close_device(p->device));
	pm_runtime_put(&p->device->pdev->dev);
	kfree(p);
	f->private_data=NULL;
}

static void trial(enum mode mode, int expected, const char *marks)
{
	static const struct ops ops={start,stop,allocate};
	static struct platform platform;
	static struct kgsl_device dev = { .pdev=&platform, .ftbl=&ops };
	struct kgsl_device other = { .pdev=&platform, .ftbl=&ops };
	struct file a={0}, b={0};
	ev=nl=next=0;
	memset(labels,0,sizeof(labels));
	memset(events,0,sizeof(events));
	assert(!pm && !live && !held && !dev.open_count);
	assert(kgsl_open(&node,&a)==-ENODEV);
	node.minor=5;
	assert(kgsl_open(&node,&a)==-ENODEV && !nl);
	node.minor=0;
	assert(publish(&dev)==0);
	fault=mode;
	assert(kgsl_open(&node,&a)==expected);
	assert(!held && !!a.private_data==!expected);
	assert(dev.open_count==(!expected || mode==NESTED));
	assert(pm==dev.open_count && live==pm);
	if (a.private_data) drop(&a);
	if (concurrent.private_data) drop(&concurrent);
	fault=NORMAL;
	for (int cycle=0;cycle<12;cycle++) {
		assert(!kgsl_open(&node,&a) && !kgsl_open(&node,&b));
		assert(dev.open_count==2 && pm==2 && live==2);
		drop(&a);
		drop(&b);
	}
	assert(publish(&other)==1);
	node.minor=1;
	assert(!kgsl_open(&node,&b));
	drop(&b);
	node.minor=0;
	assert(!held && !pm && !live && !dev.open_count && !other.open_count);
#ifdef OBSERVED
	assert(!strcmp(labels,marks));
#else
	(void)marks;
	assert(!nl);
#endif
	kgsl_driver.devp[0]=kgsl_driver.devp[1]=NULL;
	/* Synthetic call-order signature, compared only by the host harness. */
	puts(events);
}

int main(void)
{
	trial(NORMAL,0,"BCBC");
	trial(PM_FAIL,-EIO,"cBBC");
	trial(ALLOC_FAIL,-ENOMEM,"cBBC");
	trial(BRINGUP_FAIL,-EBUSY,"bcBC");
	trial(PRIVATE_FAIL,-EINVAL,"BcBC");
	trial(NESTED,-EIO,"BcBC");
	puts("PASS: KGSL private replay");
	return 0;
}
