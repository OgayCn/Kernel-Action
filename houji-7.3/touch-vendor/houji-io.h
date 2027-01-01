/* SPDX-License-Identifier: GPL-2.0-only */
static int syna_spi_alloc_mem(struct device *dev, unsigned int count, unsigned int size)
{
	struct spi_transfer *next;
	unsigned char *rx, *tx;

	if (!count || !size)
		return -EINVAL;
	if (count > xfer_count) {
		next = devm_kcalloc(dev, count, sizeof(*next), GFP_KERNEL);
		if (!next)
			return -ENOMEM;
		if (xfer)
			devm_kfree(dev, xfer);
		xfer = next;
		xfer_count = count;
	} else {
		memset(xfer, 0, count * sizeof(*xfer));
	}
	if (size <= buf_size)
		return 0;
	rx = devm_kzalloc(dev, size, GFP_KERNEL);
	if (!rx)
		return -ENOMEM;
	tx = devm_kzalloc(dev, size, GFP_KERNEL);
	if (!tx) {
		devm_kfree(dev, rx);
		return -ENOMEM;
	}
	if (rx_buf)
		devm_kfree(dev, rx_buf);
	if (tx_buf)
		devm_kfree(dev, tx_buf);
	rx_buf = rx;
	tx_buf = tx;
	buf_size = size;
	return 0;
}
