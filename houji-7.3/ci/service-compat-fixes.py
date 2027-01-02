#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Source adjustments for the isolated compat object test only."""


def adjust(text):
    def edit(old, new, count=1):
        nonlocal text
        if text.count(old) != count:
            raise ValueError("review staged compat call site "+old)
        text = text.replace(old, new)

    proto = "static int prepare_send_scm_msg("
    assert text.count(proto) == 2
    # Acknowledgement governs ownership. Only a completed response may be
    # published. Partial output conversion still needs userspace FD cleanup.
    text = text.replace(proto, "struct smci_progress { bool accepted, complete; };\n\n"+proto, 1)
    edit("bool *tz_acked,", "struct smci_progress *progress,", 2)
    edit("bool release_handles;", "struct smci_progress release_progress;")
    edit("&release_handles, context_type", "&release_progress, context_type")
    edit("\tprocess_piggyback_data(out_buf, SMCINVOKE_TZ_MIN_BUF_SIZE);",
         "\tif (release_progress.complete)\n\t\tprocess_piggyback_data(out_buf, SMCINVOKE_TZ_MIN_BUF_SIZE);")
    edit("bool tz_acked = false;", "struct smci_progress progress = {};")
    edit("&tz_acked, context_type", "&progress, context_type")
    start = text.index("\tif (!tz_acked) {")
    end = text.index("\n\t/*", start)
    edit(text[start:end], """	if (progress.accepted)
		memset(tzhandles_to_release, 0, sizeof(tzhandles_to_release));
	if (!progress.complete)
		goto out;
""")
    # Use the allocator's DMA address for callbacks too. The buffer need
    # not be in the linear mapping.
    edit("qcom_scm_invoke_callback_response(virt_to_phys(out_buf),", "qcom_scm_invoke_callback_response(out_paddr,")
    edit("trace_invoke_cmd_handler(cmd, *response_type, *result, ret);",
         "trace_invoke_cmd_handler(cmd, ret ? ~0ULL : *response_type, ret ? 0 : *result, ret);")
    start = text.index("static bool is_inbound_req(int val)")
    end = text.index("\n}", start)+2
    edit(text[start:end], "")
    start = text.index("\tint ret = 0, cmd, retry_count = 0;")
    end = text.index("\n}", start)
    edit(text[start:end], r"""	int ret, cmd = invoke_cmd, retry_count = 0;
	u64 response_type;
	unsigned int data;
	struct file *arr_filp[OBJECT_COUNTS_MAX_OO] = {NULL};

	*progress = (struct smci_progress){};
	if (in_buf_len % PAGE_SIZE || out_buf_len % PAGE_SIZE)
		return -EINVAL;

	for (;;) {
		ret = invoke_cmd_handler(cmd, in_paddr, in_buf_len, out_buf,
					 out_paddr, out_buf_len, &req->result,
					 &response_type, &data, in_shm, out_shm);
		if (ret == -EBUSY && retry && retry_count < SMCINVOKE_SCM_EBUSY_MAX_RETRY) {
			retry_count++;
			msleep(SMCINVOKE_SCM_EBUSY_WAIT_MS);
			continue;
		}
		if (cmd == SMCINVOKE_CB_RSP_CMD)
			release_filp(arr_filp, OBJECT_COUNTS_MAX_OO);
		if (ret)
			return ret;

		progress->accepted = true;
		if (response_type == QSEOS_RESULT_INCOMPLETE ||
		    response_type == QSEOS_RESULT_BLOCKED_ON_LISTENER) {
			ret = qseecom_process_listener_from_smcinvoke(
					&req->result, &response_type, &data);
			trace_prepare_send_scm_msg(response_type, req->result);
			/* Downstream can report -EINVAL for a real callback. */
			if (ret && !(ret == -EINVAL &&
				     response_type == SMCINVOKE_RESULT_INBOUND_REQ_NEEDED))
				return ret;
		}
		if (response_type == SMCINVOKE_RESULT_INBOUND_REQ_NEEDED) {
			process_piggyback_cb_data(out_buf, out_buf_len);
			process_tzcb_req(out_buf, out_buf_len, arr_filp);
			cmd = SMCINVOKE_CB_RSP_CMD;
			continue;
		}
		if (response_type)
			return -EPROTO;

		progress->complete = true;
		if (req->result || !args_buf)
			return 0;
		return marshal_out_invoke_req(in_buf, in_buf_len, req, args_buf, context_type);
	}""")
    edit("static int smcinvoke_create_kthreads(void)", """static void smci_stop_workers(int count)
{
	while (count) {
		struct smcinvoke_worker_thread *worker = &smcinvoke[--count];

		kthread_stop_put(worker->postprocess_kthread_task);
		worker->postprocess_kthread_task = NULL;
	}
}

static int smcinvoke_create_kthreads(void)""")
    edit("\t\tsmcinvoke[i].postprocess_kthread_task = kthread_run(",
         "\t\tatomic_set(&smcinvoke[i].postprocess_kthread_state, POST_KT_SLEEP);\n"
         "\t\tsmcinvoke[i].postprocess_kthread_task = kthread_create(")
    edit("\t\t\treturn rc;\n\t\t}\n\t\tatomic_set(&smcinvoke[i].postprocess_kthread_state,\n"
         "\t\t\t\tPOST_KT_SLEEP);",
         """			smcinvoke[i].postprocess_kthread_task = NULL;
			smci_stop_workers(i);
			return rc;
		}
		/* ADCI can finish independently before remove. */
		get_task_struct(smcinvoke[i].postprocess_kthread_task);
		wake_up_process(smcinvoke[i].postprocess_kthread_task);""")
    edit("static void smcinvoke_destroy_kthreads(void)\n{\n\tint i;\n",
         "static void smcinvoke_destroy_kthreads(void)\n{\n")
    edit("""	for (i = 0; i < MAX_THREAD_NUMBER; i++) {
		kthread_stop(smcinvoke[i].postprocess_kthread_task);
	}""", "\tsmci_stop_workers(MAX_THREAD_NUMBER);")
    # A stop or interrupted wait must not dispatch work.
    edit("\t\twait_event_interruptible(\n\t\t\tsmcinvoke_wrk_trd->postprocess_kthread_wq,",
         "\t\tif (wait_event_interruptible(\n\t\t\tsmcinvoke_wrk_trd->postprocess_kthread_wq,")
    edit("== POST_KT_WAKEUP));\n\t\tswitch (smcinvoke_wrk_trd->type) {",
         "== POST_KT_WAKEUP)))\n\t\t\tcontinue;\n\t\tif (kthread_should_stop())\n\t\t\tbreak;\n"
         "\t\tswitch (smcinvoke_wrk_trd->type) {")
    start = text.index("\tif (IS_ERR(driver_class)) {")
    end = text.index("\nexit_destroy_class:", start)
    edit(text[start:end], """	if (IS_ERR(driver_class)) {
		rc = PTR_ERR(driver_class);
		goto exit_unreg_chrdev_region;
	}
	smcinvoke_pdev = pdev;
	cdev_init(&smcinvoke_cdev, &g_smcinvoke_fops);
	smcinvoke_cdev.owner = THIS_MODULE;
	rc = cdev_add(&smcinvoke_cdev, smcinvoke_device_no, count);
	if (rc)
		goto exit_destroy_class;
	class_dev = device_create(driver_class, NULL, smcinvoke_device_no, NULL, SMCINVOKE_DEV);
	if (IS_ERR(class_dev)) {
		rc = PTR_ERR(class_dev);
		goto exit_del_cdev;
	}
#if IS_ENABLED(CONFIG_QSEECOM_COMPAT) && IS_ENABLED(CONFIG_QSEECOM_PROXY)
	rc = get_qseecom_kernel_fun_ops();
	if (rc) {
		device_destroy(driver_class, smcinvoke_device_no);
		goto exit_del_cdev;
	}
#endif
	__wakeup_postprocess_kthread(&smcinvoke[ADCI_WORKER_THREAD]);
	return 0;

exit_del_cdev:
	cdev_del(&smcinvoke_cdev);""")
    edit("exit_destroy_wkthread:\n\tsmcinvoke_destroy_kthreads();",
         "exit_destroy_wkthread:\n\tsmcinvoke_destroy_kthreads();\n\tsmcinvoke_pdev = NULL;")
    edit("\tsmcinvoke_destroy_kthreads();\n\tcdev_del(&smcinvoke_cdev);\n"
         "\tdevice_destroy(driver_class, smcinvoke_device_no);",
         "\tdevice_destroy(driver_class, smcinvoke_device_no);\n\tcdev_del(&smcinvoke_cdev);\n"
         "\tsmcinvoke_destroy_kthreads();\n\tsmcinvoke_pdev = NULL;")
    return text
