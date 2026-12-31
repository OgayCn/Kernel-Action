# 小米 14（houji）android18-7.3 移植

基线：Google `android18-7.3-lts`（7.3.6，提交见 `PINS.env`）。这是真 7.3 内核，不是 6.1 回移。

**2026-12-30：7.3.6 首次在小米 14 真机启动**（N3 屏、OS4.0.2.0），显示和 UFS 工作，无 panic。

同一构建包含多种测试包。只使用 [#9](https://github.com/OgayCn/Kernel-Action/issues/9) 中明确指定的 ZIP，先核对文件名和 SHA-256。几种包的按键功能不同。

## DISPLAY-DIAG 点屏包

此包只启动诊断环境。音量上键控制点屏，**不会切换串口**。开机先不要按键，等约 40 秒出现只读 U 盘 `HOUJI73`，首次连接后约 8 秒可能自动重新出盘。先把全部文件复制到电脑。

* `state-ready.txt` 且文字界面正常时，按一次音量上键。约 6 秒后文字消失，请记录屏幕是否出现八条彩条和移动的白线，以及是否闪烁、缺边。报告里的 `PASSED` 只验证翻页事件和 vblank，仍需用肉眼确认。
* `state-review.txt` 表示上次测试留有记录。复制所有文件后直接恢复，不要按键。误按一次会解锁并重新出盘，原记录保留在盘上。不要再按。
* `state-done.txt` 表示测试已结束。即使只有简化报告、缺少状态文件、重启后显示 `review` 或开机就黑屏，也请先复制全部文件到另一个目录，随后恢复。不要再次按键。
* 按键后 5 分钟还没有重新出盘，请按下方说明恢复。先检查日志和照片中的隐私信息，原始日志只通过私有渠道提供。

## 其他包

只有文件名以 `-AK3-TEST.zip` 结尾的基础诊断包用音量上键切换 USB 串口（root shell）。`GPU-DIAG` 和 `HYPEROS-ATTEMPT` 各有单独的测试步骤，不能套用点屏包的说明。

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
