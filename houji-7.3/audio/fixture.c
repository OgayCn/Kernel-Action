// SPDX-License-Identifier: GPL-2.0-only
/* Disposable QEMU fixture. Keep the actual q6apm parser and LPASS dais;
 * use inert endpoints in place of ADSP transport, DMA and physical codecs.
 */
#include <linux/module.h>
#include <linux/of_platform.h>
#include <sound/soc.h>
#include <sound/soc-topology.h>
#include "q6apm.h"

static int count_ids(struct idr *ids)
{
	int id, count = 0;
	void *value;

	idr_for_each_entry(ids, value, id)
		count++;
	return count;
}

static int graph_probe(struct snd_soc_component *c)
{
	struct q6apm *a = dev_get_drvdata(c->dev);
	int ret = audioreach_tplg_init(c);

	if (ret)
		return ret;
	dev_notice(c->dev, "CI_GRAPH graphs=%d subgraphs=%d containers=%d modules=%d\n",
		   count_ids(&a->graph_info_idr), count_ids(&a->sub_graphs_idr),
		   count_ids(&a->containers_idr), count_ids(&a->modules_idr));
	if (count_ids(&a->graph_info_idr) == 4 &&
	    idr_find(&a->graph_info_idr, 0) && idr_find(&a->graph_info_idr, 2) &&
	    idr_find(&a->graph_info_idr, 40) && idr_find(&a->graph_info_idr, 120) &&
	    count_ids(&a->modules_idr) == 15)
		return 0;
	snd_soc_tplg_component_remove(c);
	return -EINVAL;
}

static void graph_remove(struct snd_soc_component *c)
{
	struct q6apm *a = dev_get_drvdata(c->dev);

	if (!snd_soc_tplg_component_remove(c) &&
	    idr_is_empty(&a->graph_info_idr) && idr_is_empty(&a->modules_idr) &&
	    idr_is_empty(&a->containers_idr) && idr_is_empty(&a->sub_graphs_idr) &&
	    list_empty(&a->widget_list))
		dev_notice(c->dev, "CI_GRAPH removed\n");
}

static const struct snd_soc_component_driver graph = {
	.name = "ci-apm", .probe = graph_probe, .remove = graph_remove,
	.remove_order = SND_SOC_COMP_ORDER_LAST,
};
/* Match q6apm_fe_dai_component's PCM numbering and removal order. */
static const struct snd_soc_component_driver fe = {
	.name = "ci-no-dma",
	.use_dai_pcm_id = true,
	.remove_order = SND_SOC_COMP_ORDER_EARLY,
};
static const struct snd_soc_component_driver codec = { .name = "ci-no-amp" };
static struct snd_soc_dai_driver endpoints[] = {
	{
		.name = "ci-rx", .id = 0,
		.playback = { .stream_name = "CI Playback", .rates = SNDRV_PCM_RATE_48000,
			.formats = SNDRV_PCM_FMTBIT_S32_LE, .channels_min = 2, .channels_max = 2 },
	}, {
		.name = "ci-tx", .id = 1,
		.capture = { .stream_name = "CI Capture", .rates = SNDRV_PCM_RATE_48000,
			.formats = SNDRV_PCM_FMTBIT_S16_LE, .channels_min = 1, .channels_max = 2 },
	},
};

static int ci_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct snd_soc_card *card;
	struct q6apm *a;
	int ret;

	if (!of_machine_is_compatible("linux,dummy-virt"))
		return -ENODEV;
	if (of_device_is_compatible(dev->of_node, "houji-ci,codec"))
		return devm_snd_soc_register_component(dev, &codec, endpoints, ARRAY_SIZE(endpoints));
	if (of_device_is_compatible(dev->of_node, "houji-ci,frontend"))
		return devm_snd_soc_register_component(dev, &fe, NULL, 0);
	if (of_device_is_compatible(dev->of_node, "houji-ci,apm")) {
		a = devm_kzalloc(dev, sizeof(*a), GFP_KERNEL);
		if (!a)
			return -ENOMEM;
		a->dev = dev;
		mutex_init(&a->lock);
		mutex_init(&a->cmd_lock);
		init_waitqueue_head(&a->wait);
		INIT_LIST_HEAD(&a->widget_list);
		idr_init(&a->graph_idr);
		idr_init(&a->graph_info_idr);
		idr_init(&a->sub_graphs_idr);
		idr_init(&a->containers_idr);
		idr_init(&a->modules_idr);
		dev_set_drvdata(dev, a);
		ret = devm_snd_soc_register_component(dev, &graph, NULL, 0);
		return ret ?: devm_of_platform_populate(dev);
	}

	card = devm_kzalloc(dev, sizeof(*card), GFP_KERNEL);
	if (!card)
		return -ENOMEM;
	card->dev = dev;
	card->owner = THIS_MODULE;
	card->driver_name = "houji";
	card->fully_routed = true;
	ret = qcom_snd_parse_of(card);
	if (ret)
		return dev_err_probe(dev, ret, "CI parse card\n");
	ret = devm_snd_soc_register_card(dev, card);
	if (ret)
		return dev_err_probe(dev, ret, "CI register card\n");
	dev_notice(dev, "CI_GRAPH card instantiated=%d\n", (int)card->instantiated);
	return 0;
}

static const struct of_device_id ci_match[] = {
	{ .compatible = "houji-ci,apm" },
	{ .compatible = "houji-ci,frontend" },
	{ .compatible = "houji-ci,codec" },
	{ .compatible = "houji-ci,card" },
	{}
};
static struct platform_driver ci_driver = {
	.probe = ci_probe,
	.driver = { .name = "houji-ci", .of_match_table = ci_match },
};
module_platform_driver(ci_driver);
MODULE_DESCRIPTION("Disposable ARM64 virt test for AudioReach graph binding");
MODULE_LICENSE("GPL");
