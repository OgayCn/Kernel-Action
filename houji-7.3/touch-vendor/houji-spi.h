/* SPDX-License-Identifier: GPL-2.0-only */
static void houji_spi_unclaim(void *unused)
{
	(void)unused;
	xfer = NULL;
	xfer_count = 0;
	rx_buf = NULL;
	tx_buf = NULL;
	buf_size = 0;
	syna_spi_device = NULL;
	atomic_set_release(&houji_spi_claimed, 0);
}

static int syna_spi_probe(struct spi_device *spi)
{
	struct device *dev = &spi->dev;
	struct houji_transport *parent;
	struct syna_hw_interface *hw;
	struct syna_hw_pct_data *pct;
	int ret;

	if (!of_machine_is_compatible("xiaomi,houji") ||
	    !of_device_is_compatible(dev->of_node, "xiaomi,houji-n3-tcm"))
		return -ENODEV;
	if (spi->controller->flags & (SPI_CONTROLLER_HALF_DUPLEX |
				      SPI_CONTROLLER_NO_RX | SPI_CONTROLLER_NO_TX))
		return -EOPNOTSUPP;
	/* The vendor DT field is independent of the SPI core's parsed mode. */
	if (spi->mode != SPI_MODE_0 || spi->max_speed_hz != 15000000)
		return -EINVAL;
	if (atomic_cmpxchg(&houji_spi_claimed, 0, 1))
		return -EBUSY;
	ret = devm_add_action_or_reset(dev, houji_spi_unclaim, NULL);
	if (ret)
		return ret;
	parent = devm_kzalloc(dev, sizeof(*parent), GFP_KERNEL);
	if (!parent)
		return -ENOMEM;
	hw = &parent->hw;
	*hw = houji_defaults;
	hw->pdev = spi;
	pct = &hw->bdata_pct;
	ret = syna_spi_parse_dt(hw, dev);
	if (ret)
		return ret;
	if (!hw->bdata_rst.reset_gpiod || !hw->bdata_attn.irq_gpiod ||
	    !gpiod_is_active_low(hw->bdata_rst.reset_gpiod) ||
	    !gpiod_is_active_low(hw->bdata_attn.irq_gpiod) ||
	    hw->bdata_rst.reset_on_state || hw->bdata_attn.irq_on_state ||
	    hw->bdata_pwr.psu != PSU_REGULATOR || hw->bdata_io.spi_mode)
		return -EINVAL;
	spi->bits_per_word = 8;
	ret = spi_setup(spi);
	if (ret)
		return ret;
	ret = syna_tcm_pinctrl_init(hw);
	if (ret)
		return ret;
	ret = pinctrl_select_state(pct->pinctrl, pct->pinctrl_state_active);
	if (ret)
		return ret;
	ret = houji_rails_get(dev, &parent->rails);
	if (ret)
		return ret;
	ret = devm_add_action_or_reset(dev, houji_rails_cleanup, parent);
	if (ret)
		return ret;

	syna_spi_device = platform_device_alloc("houji-tcm-child", 0);
	if (!syna_spi_device)
		return -ENOMEM;
	mutex_init(&parent->power_lock);
	syna_pal_mutex_alloc(&hw->bdata_attn.irq_en_mutex);
	syna_pal_mutex_alloc(&hw->bdata_io.io_mutex);
	spi_set_drvdata(spi, hw);
	syna_spi_device->dev.parent = dev;
	ret = platform_device_add(syna_spi_device);
	if (ret) {
		platform_device_put(syna_spi_device);
		spi_set_drvdata(spi, NULL);
		syna_pal_mutex_free(&hw->bdata_io.io_mutex);
		syna_pal_mutex_free(&hw->bdata_attn.irq_en_mutex);
		mutex_destroy(&parent->power_lock);
	}
	return ret;
}

static void syna_spi_remove(struct spi_device *spi)
{
	struct syna_hw_interface *hw = spi_get_drvdata(spi);
	struct houji_transport *parent = container_of(hw, struct houji_transport, hw);

	/* Disconnect the controller while the transport and its rails are still valid. */
	platform_device_unregister(syna_spi_device);
	spi_set_drvdata(spi, NULL);
	syna_pal_mutex_free(&hw->bdata_io.io_mutex);
	syna_pal_mutex_free(&hw->bdata_attn.irq_en_mutex);
	mutex_destroy(&parent->power_lock);
}
