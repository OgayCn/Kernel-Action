// SPDX-License-Identifier: GPL-2.0-only
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct device { int id; };
struct list_head { struct list_head *next, *prev; };
#define LIST_HEAD(h) struct list_head h = { &h, &h }
#define list_empty(h) ((h)->next == (h))
#define list_for_each_entry(v, head, node) \
	for (struct list_head *pos = (head)->next; pos != (head) && \
	     ((v) = (void *)((char *)pos - offsetof(__typeof__(*(v)), node)), true); pos = pos->next)
static void list_add_tail(struct list_head *e, struct list_head *h)
{
	e->prev = h->prev;
	e->next = h;
	h->prev->next = e;
	h->prev = e;
}

static void list_del(struct list_head *e)
{
	e->prev->next = e->next;
	e->next->prev = e->prev;
}

#define DEFINE_MUTEX(m) int m
#define mutex_lock(p) assert(++*(p) == 1)
#define mutex_unlock(p) assert(--*(p) == 0)
#define dev_dbg(...)
#define dev_err_ratelimited(...)
#define pr_err_ratelimited(...)
#define EXPORT_SYMBOL(x)
#define ERR_PTR(n) ((void *)(intptr_t)(n))
#define PTR_ERR(p) ((intptr_t)(p))
#define IS_ERR(p) ((uintptr_t)(p) >= (uintptr_t)-4095)
#define IS_ERR_OR_NULL(p) (!(p) || IS_ERR(p))
static int fail, nth, live;
static void *alloc_zero(size_t n)
{
	if (++nth == fail)
		return NULL;
	live++;
	return calloc(1, n);
}

static void *grow(void *old, size_t count, size_t size)
{
	if (++nth == fail)
		return NULL;
	char *p = realloc(old, count * size);
	assert(p && count >= 2);
	memset(p + (count - 1) * size, 0, size);
	return p;
}

#define kzalloc(size, flags) alloc_zero(size)
#define krealloc_array(p, n, size, flags) grow(p, n, size)
#define kfree(p) do { if (p) { live--; free(p); } } while (0)

/* EVENTS */

static struct device nodes[5] = { {0}, {1}, {2}, {3}, {4} };
static int active, refuse = -1;

static int enable(struct device *dev, void *data)
{
	int bit = 1 << dev->id;

	assert(!(active & bit));
	if (dev->id == refuse)
		return -EIO;
	if (dev->id == 3)
		assert(active == 7);
	active |= bit;
	return 0;
}

static void disable(struct device *dev, void *data)
{
	int bit = 1 << dev->id;

	assert(active & bit);
	active &= ~bit;
}

static int compare(struct device *dev, void *data) { return dev == data; }
static const struct snd_event_ops ops = { enable, disable };
static int attach(void)
{
	struct snd_event_clients *clients = NULL;

	for (int i = 0; i < 3; i++)
		snd_event_mstr_add_client(&clients, compare, &nodes[i]);
	return snd_event_master_register(&nodes[3], &ops, clients, NULL);
}

static void clean(void)
{
	assert(!master && !active && !live && !snd_event_mutex);
	assert(list_empty(&snd_event_client_list));
}

struct device_node { int disabled, legacy; };
struct platform_device { struct device dev; };
static struct platform_device lpi = { {1} };
static int stage, refs, locked, pm;
static void (*release_action)(void *);
#define EPROBE_DEFER 517
#define SND_EVENT_UP 1
#define of_machine_is_compatible(s) (!strcmp(s,"xiaomi,houji"))
#define of_device_is_available(n) (!(n)->disabled)
#define of_device_is_compatible(n,s) (!strcmp(s,"qcom,sm8650-lpass-lpi-pinctrl") || (n)->legacy)
#define of_find_device_by_node(n) (stage == 1 ? NULL : (refs++, &lpi))
#define put_device(s) assert((s) == &lpi.dev && --refs == 0)
#define device_lock(s) assert(++locked == 1)
#define device_unlock(s) assert(--locked == 0)
#define device_is_bound(s) (locked && stage != 2)
#define pm_runtime_enabled(s) (locked && stage != 3)
#define device_link_add(c,s,f) (locked && stage != 4)
#define pm_runtime_mark_last_busy(s) assert(pm == 1)
#define pm_runtime_resume_and_get(s) (stage == 6 ? -EIO : (pm++, 0))
#define pm_runtime_put_autosuspend(s) (pm--, stage == 7 ? -EIO : 0)
static int devm_add_action_or_reset(struct device *d, void (*fn)(void *), void *data)
{
	assert(data == &lpi.dev);
	if (stage == 5) {
		fn(data);
		return -ENOMEM;
	}
	release_action = fn;
	return 0;
}

/* LPI */

static void test_supplier(void)
{
	struct device_node n = {0};

	n.legacy = 1;
	assert(msm_audio_attach_lpi(&nodes[3], &n) == -EINVAL);
	n.legacy = 0;
	n.disabled = 1;
	assert(msm_audio_attach_lpi(&nodes[3], &n) == -EINVAL);
	n.disabled = 0;
	for (stage = 1; stage <= 8; stage++) {
		int ret = msm_audio_attach_lpi(&nodes[3], &n);

		if (stage < 6) {
			assert(ret == (stage <= 3 ? -EPROBE_DEFER : stage == 4 ? -EINVAL : -ENOMEM));
		} else {
			assert(!ret && refs == 1 && release_action);
			assert(lpi_events.enable(&lpi.dev, NULL) == (stage == 8 ? 0 : -EIO));
			release_action(&lpi.dev);
			release_action = NULL;
		}
		assert(!refs && !pm && !locked);
		clean();
	}
	puts("PASS LPI supplier deferral, binding, PM failures and detach");
}

static void add(int i)
{
	assert(!snd_event_client_register(&nodes[i], &ops, NULL));
	assert(snd_event_client_register(&nodes[i], &ops, NULL) == -EALREADY);
}

static void exercise(int *order)
{
	for (int i = 0; i < 4; i++) {
		int j = order[i];

		if (j == 3) {
			assert(!attach());
			assert(attach() == -EALREADY);
		} else {
			add(j);
		}
		assert(!snd_event_notify(&nodes[j], 1));
		assert(active == (i == 3 ? 15 : 0));
		assert(!snd_event_notify(&nodes[j], 1));
	}
	for (int j = 0; j < 4; j++) {
		assert(!snd_event_notify(&nodes[j], 0));
		assert(!active);
		refuse = j;
		assert(snd_event_notify(&nodes[j], 1) == -EIO);
		assert(!active);
		refuse = -1;
		assert(!snd_event_notify(&nodes[j], 1));
		assert(active == 15);
		if (j < 3) {
			assert(!snd_event_client_deregister(&nodes[j]));
			assert(!active);
			add(4);
			assert(!snd_event_client_deregister(&nodes[4]));
			add(j);
		} else {
			assert(!snd_event_master_deregister(&nodes[3]));
			assert(!active);
			assert(!attach());
		}
		assert(!active);
		assert(!snd_event_notify(&nodes[j], 1));
		assert(active == 15);
	}
	for (int i = 0; i < 4; i++) {
		int j = order[i];
		if (j == 3)
			assert(!snd_event_master_deregister(&nodes[j]));
		else
			assert(!snd_event_client_deregister(&nodes[j]));
		assert(!active);
	}
	clean();
}

int main(void)
{
	int cases = 0;

	for (fail = 1; fail <= 5; fail++) {
		nth = 0;
		assert(attach() == -ENOMEM);
		clean();
	}
	fail = 0;
	for (int i = 0; i < 256; i++) {
		int order[4], mask = 0;

		for (int j = 0; j < 4; j++) {
			order[j] = (i >> (2 * j)) & 3;
			mask |= 1 << order[j];
		}
		if (mask == 15) {
			exercise(order);
			cases++;
		}
	}
	assert(cases == 24);
	test_supplier();
	puts("PASS 24 registration orders, client/master rebind, 96 enable rollbacks, 5 allocation failures");
	return 0;
}
