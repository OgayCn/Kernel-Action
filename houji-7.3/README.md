# 小米 14（houji）android18-7.3 移植

基线：Google `android18-7.3-lts`（7.3.6，提交见 `PINS.env`）。这是真 7.3 内核，不是 6.1 回移。

**2026-12-30：7.3.6 首次在小米 14 真机启动**（N3 屏、OS4.0.2.0），显示和 UFS 工作，无 panic。

**当前阶段：内核启动验证。测试包不会进入 HyperOS。** 它启动到一个诊断 initramfs，在屏幕上显示硬件状态，约 40 秒后 USB 显示为只读 U 盘 `HOUJI73`，内含已去除序列号的 `report.txt`。按音量上键可切换到 USB 串口（root shell）。该环境只会以只读方式挂载 `modem` 分区来加载 ADSP 固件，不写入任何手机分区。

## 刷入与恢复

条件：已解锁 BL、有同版本完整线刷包、电脑可用 fastboot。只支持 houji（N3 屏）。

1. 第一次刷 AK3：**只备份** `boot`、`init_boot`、`vendor_boot`、`dtbo`、`vbmeta` 到 `/sdcard/houji73-backup`，不写分区。
2. 把该目录复制到电脑，再新建空文件 `/sdcard/houji73-backup/CONFIRM`。
3. 第二次刷同一个 ZIP：校验备份后写入当前槽位的前四个分区，把本机 `vbmeta` 的校验标志改为关闭，并逐个回读校验。
4. 恢复：按住 电源+音量下 进入 fastboot，用备份把五个分区逐个刷回，例如 `fastboot flash boot_a boot_a.img`。

不会改动 ABL、分区表、`userdata`、`persist` 和基带，也不会切换槽位。

## 目录

`patches/` 移植补丁（每个都有 `Origin`）· `dts/` 设备树 · `houji.config` 配置片段 · `initramfs/` 诊断环境 · `anykernel/` 刷机脚本 · `ci/` 构建脚本 · [`DEFERRED.md`](DEFERRED.md) 未完成项

## 来源

设备树、屏幕驱动和板级补丁移植自 [yoni13/armada-houji](https://github.com/yoni13/armada-houji)（GPL-2.0-or-later，部分设备树为 BSD-3-Clause），其共享补丁来自 Armada、ROCKNIX 和 Linaro 等，原始出处见各补丁头。
