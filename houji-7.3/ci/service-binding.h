/* SPDX-License-Identifier: GPL-2.0-only */
/*
 * N3 compile fixture only. The caller already checked physical continuity
 * and an exclusive HLOS RW ACL. No public registration by raw address.
 */
struct n3_binding {
	struct list_head list;
	struct dma_buf *buffer;
	struct dma_buf_attachment *attachment;
	struct sg_table *table;
	u64 base, handle;
	size_t bytes;
	unsigned int users, retries;
	bool quarantined;
};

static LIST_HEAD(n3_bindings);
static void __wakeup_postprocess_kthread(struct smcinvoke_worker_thread *worker);

static int n3_bind(struct smcinvoke_mem_obj *obj, u64 base, size_t bytes)
{
	struct n3_binding *link;
	int ret = 0;

	if (!qcom_tzmem_bridge_active())
		return -EOPNOTSUPP;
	mutex_lock(&bridge_postprocess_lock);
	list_for_each_entry(link, &n3_bindings, list) {
		if (link->buffer != obj->dma_buf &&
		    (link->base >= base + bytes || base >= link->base + link->bytes))
			continue;
		if (link->buffer != obj->dma_buf || link->base != base || link->bytes != bytes ||
		    !link->users || link->users == UINT_MAX) {
			ret = -EBUSY;
			goto out;
		}
		link->users++;
		obj->binding = link;
		goto out;
	}
	link = kzalloc(sizeof(*link), GFP_KERNEL);
	if (!link) {
		ret = -ENOMEM;
		goto out;
	}
	if (!try_module_get(THIS_MODULE)) {
		kfree(link);
		ret = -ENODEV;
		goto out;
	}
	ret = qcom_tzmem_shm_bridge_create(base, bytes, &link->handle);
	if (ret) {
		kfree(link);
		module_put(THIS_MODULE);
		goto out;
	}
	get_dma_buf(obj->dma_buf);
	link->buffer = obj->dma_buf;
	link->attachment = obj->buf_attach;
	link->table = obj->sgt;
	link->base = base;
	link->bytes = bytes;
	link->users = 1;
	obj->binding = link;
	/* Transfer the original mapping. Subsequent users keep their own. */
	obj->buf_attach = NULL;
	obj->sgt = NULL;
	list_add_tail(&link->list, &n3_bindings);
out:
	mutex_unlock(&bridge_postprocess_lock);
	return ret;
}

static void n3_unbind(struct smcinvoke_mem_obj *obj)
{
	struct n3_binding *link = obj->binding;
	bool last;

	if (!link)
		return;
	mutex_lock(&bridge_postprocess_lock);
	obj->binding = NULL;
	last = !--link->users;
	mutex_unlock(&bridge_postprocess_lock);
	if (last)
		__wakeup_postprocess_kthread(&smcinvoke[SHMB_WORKER_THREAD]);
}

/* Do not detach, recycle the buffer or release the module after an
 * unsuccessful deletion. Only busy responses are eligible for retry.
 */
static void smcinvoke_shmbridge_post_process(void)
{
	struct n3_binding *link, *next;
	LIST_HEAD(done);
	bool retry = false;
	int ret;

	mutex_lock(&bridge_postprocess_lock);
	list_for_each_entry_safe(link, next, &n3_bindings, list) {
		if (link->users || link->quarantined)
			continue;
		ret = qcom_scm_shm_bridge_delete(link->handle);
		if (!ret) {
			list_move_tail(&link->list, &done);
		} else if (ret == -EBUSY && link->retries < 3) {
			link->retries++;
			retry = true;
		} else {
			link->quarantined = true;
			pr_err_ratelimited("N3: retaining DMA mapping after bridge deletion error %d\n", ret);
		}
	}
	mutex_unlock(&bridge_postprocess_lock);
	list_for_each_entry_safe(link, next, &done, list) {
		list_del(&link->list);
		dma_buf_unmap_attachment_unlocked(link->attachment, link->table, DMA_BIDIRECTIONAL);
		dma_buf_detach(link->buffer, link->attachment);
		dma_buf_put(link->buffer);
		kfree(link);
		module_put(THIS_MODULE);
	}
	if (retry && !kthread_should_stop()) {
		msleep(30);
		__wakeup_postprocess_kthread(&smcinvoke[SHMB_WORKER_THREAD]);
	}
}
