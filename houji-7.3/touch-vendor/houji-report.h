/* SPDX-License-Identifier: GPL-2.0-only */
/* The client serializes requests. Keep the previous route until both ACKs arrive. */
static int houji_report_select(struct syna_tcm *controller, bool raw)
{
	bool previous = READ_ONCE(controller->enable_touch_raw);
	int ret;

	controller->houji_route_confirmed = false;
	ret = syna_tcm_enable_report(controller->tcm_dev,
				     raw ? REPORT_TOUCH : REPORT_THP, false);
	if (ret < 0)
		return ret;
	ret = syna_tcm_enable_report(controller->tcm_dev,
				     raw ? REPORT_THP : REPORT_TOUCH, true);
	if (ret < 0) {
		if (previous != raw &&
		    syna_tcm_enable_report(controller->tcm_dev,
					   previous ? REPORT_THP : REPORT_TOUCH, true) < 0)
			LOGE("N3: previous report route could not be restored\n");
		return ret;
	}
	WRITE_ONCE(controller->enable_touch_raw, raw);
	controller->houji_route_confirmed = true;
	return 0;
}
