/* SPDX-License-Identifier: GPL-2.0-only */
/* No automatic reflash. Panel identification can temporarily change mode. */
static int houji_touch_connect(struct syna_tcm *tcm, int mode)
{
	int ret;

	if (mode != MODE_APPLICATION_FIRMWARE)
		return -ENODEV;
	ret = syna_dev_set_up_app_fw(tcm);
	if (ret < 0)
		return ret;
	ret = syna_dev_set_up_input_device(tcm);
	if (ret < 0)
		return ret;
	ret = syna_dev_request_irq(tcm);
	if (ret < 0)
		goto input;
	ret = syna_xiaomi_touch_probe(tcm);
	if (ret < 0)
		goto irq;
	ret = syna_tcm_enable_touch_raw(0);
	if (ret >= 0)
		return 0;
	/* Panel removal stops new commands and then releases the IRQ. */
	syna_xiaomi_touch_remove(tcm);
	goto input;
irq:
	syna_dev_release_irq(tcm);
input:
	syna_dev_release_input_device(tcm);
	return ret;
}
