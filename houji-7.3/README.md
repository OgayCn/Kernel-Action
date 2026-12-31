# 小米 14（houji）android18-7.3 移植

使用 Google [android18-7.3-lts 的 7.3.6 源码](https://android.googlesource.com/kernel/common/+/eeb97cbfb69f326d2a90a3de6db6b4c7a95b3bf7/)，基线和工具链版本见 [PINS.env](PINS.env)。

**2026-12-30，7.3.6 首次在小米 14 真机启动**（N3 屏、OS4.0.2.0）。上游显示驱动能点亮文字界面，UFS 可读。[B25](https://github.com/OgayCn/Kernel-Action/issues/9#issuecomment-8253974996) 首次确认切换到小米 SDE 后可见彩条和移动白线。[B26](https://github.com/OgayCn/Kernel-Action/issues/9#issuecomment-8254974216) 的 RGB 诊断模式已显示正确的八条颜色，240 次翻页用时 2 秒，但相邻事件序号重复 238 次，白线附近有碎段，计时检查失败后关屏。HyperOS 原生合成和日常功能仍需分别验证。已知缺项见 [DEFERRED.md](DEFERRED.md)。

编译时对照 Google 的 `gki_defconfig` 与 [机型配置](houji.config)。日志会列出显式差异，包括把 `CFG80211`、`MAC80211` 和 `RFKILL` 从模块改为内建。配置检查无法验证真机功能。6.1 的厂商模块需要逐项核对接口，并针对当前内核重新编译。

[B28 真机报告](https://github.com/OgayCn/Kernel-Action/issues/9#issuecomment-8255996651)确认白线已连续、颜色正常，但 239 个相邻间隔中仍有 43 个序号和时间戳重复。程序检查失败后退出，随后关屏。B30 在命令屏触发前记录编码器计数。WR 等待返回时若计数没有变化，就等待读指针中断更新，定时器设为 3 毫秒。`HOUJI-RD` 日志的 `wr` 是提交线程在等待返回后读到的值，`us` 含调度时间。保留超时和实际计数，缺少第 240 次采样时不会判为通过。

[B30 真机报告](https://github.com/OgayCn/Kernel-Action/issues/9#issuecomment-8257236233)确认八色正常，白线停在底部后保持亮屏。240 次翻页耗时 1.99 秒，239 个相邻间隔全部前进一帧，读指针等待 89 次，最长 944 微秒，无超时。切换前的上游 PHY 状态仍有未解释的位，已定义错误位为 0，厂商驱动接管后两次读数均为 0。本次只验证了独立点屏。

CI 还用同一套工具链在未打补丁的 Google 源码上运行 `make gki_defconfig`。`houji-kernel` 产物中的 `ci-only/gki.config` 是展开的基线，`ci-only/gki-diff.tsv` 列出它与 `kernel.config` 的差异及其是否来自机型配置。新增 `lost`（功能关闭或缺失）或 `modularized`（内建改为模块）会停止构建。`value` 列出参数变化。唯一例外是 [FONT_AUTOSELECT](https://android.googlesource.com/kernel/common/+/eeb97cbfb69f326d2a90a3de6db6b4c7a95b3bf7/lib/fonts/Kconfig) 这个默认字体选择条件，它在指定 TER16x32 后自动关闭。CI 要求原有 8×16 字体和新增 16×32 字体同时内建。

[B31 真机报告](https://github.com/OgayCn/Kernel-Action/issues/9#issuecomment-8258384839)记录了两次联合测试。两次都能在 KGSL 打开、读取属性、关闭和关电前后显示相同的 PRIME 缓冲区，合计 960 次翻页，无重复时间戳、读指针超时或自动重启。两次返程各有一次跨两个刷新周期，仍需跟踪。[机主确认](https://github.com/OgayCn/Kernel-Action/issues/9#issuecomment-8258463150)恢复后运行 OS4.0.100.1.XNCCNXM、6.1.195。项目里 OS4.0.2.0 的启动参数和保留内存快照是早期参考，不能用来判断机主当前系统版本。

同一构建包含多种测试包。只使用 [#9](https://github.com/OgayCn/Kernel-Action/issues/9) 中明确指定的 ZIP，先核对文件名和 SHA-256。几种包的按键功能不同。

## DISPLAY-DIAG 点屏包

此包只启动诊断环境。音量上键控制点屏，**不会切换串口**。开机先不要按键，等约 40 秒出现只读 U 盘 `HOUJI73`，首次连接后约 8 秒可能自动重新出盘。先把全部文件复制到电脑。

* `state-ready.txt` 且文字界面正常时，按一次音量上键。独立点屏约 6 秒后文字消失，白线向下移动后停在底部，不处理触摸。**联合测试会先提示触摸动作，随后白线往返移动，详见下节。** 两种测试都请按从左到右的顺序核对 **白、黄、青、绿、品红、红、蓝、深灰**，留意白线移动时有没有上下错位、停顿、闪烁或缺边。报告里的 `PASSED` 不能代替目视确认。
* `state-review.txt` 表示上次测试留有记录。复制所有文件后直接恢复，不要按键。误按一次会解锁并重新出盘，原记录保留在盘上。不要再按。
* `state-done.txt` 表示测试已结束。即使只有简化报告、缺少状态文件、重启后显示 `review` 或开机就黑屏，也请先复制全部文件到另一个目录，随后恢复。不要再次按键。
* 独立点屏测试按键后 5 分钟还没有重新出盘，请按下方说明恢复。先检查日志和照片中的隐私信息，原始日志只通过私有渠道提供。

从 B30 开始，独立点屏完成 240 次翻页后即使时序检查失败也会尝试保持最终画面，方便观察残影。最后仍亮屏不代表事件检查通过，需同时核对 `state-done.txt` 和两份报告。

### 显示与 GPU 联合测试

本分支的联合模式从 `qcom,system` 分配两块线性图像缓冲，经 DRM PRIME 导入，CPU 在每次写入前后同步缓存。首轮 240 次翻页和时序检查都通过后，才加载 KGSL。两轮复用同一对缓冲区，检查 GPU 启停前后的显示是否正常。画面由 CPU 绘制，不能据此认定 GPU 已渲染到屏幕或 HyperOS 已接入显示驱动。

只在 [#9](https://github.com/OgayCn/Kernel-Action/issues/9) 明确指定联合测试时使用。文件名仍以 `DISPLAY-DIAG.zip` 结尾，内层包另含 `fw.sha256`，安装时从本机读取并核对 GPU 固件。固件校验失败请停止，不要替换文件。开机和恢复流程与独立点屏相同。

[B32 真机记录](https://github.com/OgayCn/Kernel-Action/issues/9#issuecomment-8259322574)确认 N3 完成 480 次 DRM 原子提交。正反两段各 239 个相邻间隔都前进一帧，输出栅栏与翻页事件的时间戳精确到微秒一致，机主确认颜色与运动正常。切换前的 PHY 未解释位仍在。触摸的 2383 帧都通过了格式与连续性检查，但最后一次离手观察的 179 帧全部出现大范围变化。尚不能判定双指或抬手。

B33 在联合包中核对 Android 使用的 `/soc` 与 `dwc3@a600000` 节点名称，并在首次打开显示设备之前验证主卡和内屏模式。仍在独立只读诊断环境运行。按键后有两轮各 20 秒的触摸观察，中间离手 4 秒。不要输入任何文字或密码。

1. `ROUND 1/2 WATCH ONLY` 从头到尾离手。即使出现 `ONE` 和 `TWO` 也不要碰屏幕。
2. `ROUND 2/2 FOLLOW NOW` 才做动作。先离手，出现 `ONE` 后一根手指轻触屏幕中央，保持到下一行出现 `LIFT` 时抬起。
3. 同一轮出现 `TWO` 后，两根手指分开同时触屏，保持到下一行出现 `LIFT` 时一起抬起。每次动作约 6 秒，离手 2 秒。

没有对应提示请跳过，不用补做。测试不显示触摸反馈。请说明是否完成动作。程序在提示期间从只读接口读取控制器帧，在内存中估计噪声，并比较动作前后局部变化和整体漂移。报告只保留计数和分段统计，不保存原始帧、坐标、轨迹或触点标识。传感器布局仍待验证，显示内容变化和其他干扰也可能引起变化。统计结果不能证明坐标解析或 Android 输入正常。

接下来屏幕会提示 `DISPLAY + GPU TEST`。请按本次 [#9](https://github.com/OgayCn/Kernel-Action/issues/9) 给出的文件名和屏幕提示区分两种测试。

* B33 的白线向下移动、在底部暂停，随后向上移动，最后停在靠近顶部的位置。
* 提示 `then down once more` 的候选包还会在上方短暂停顿，再向下移动一次。第三段沿用同一块内屏和两块缓冲，每帧分别等待高通的释放和呈现围栏。驱动交接、前两轮或采样未通过时不会启动这一段。

请说明实际看到几段移动、停顿的大致时长，以及颜色和画面有没有变化。第一次暂停期间程序打开 GPU、读取芯片信息并关闭，三段画面均由 CPU 绘制。按键后最多等 10 分钟出盘，期间不要再次按键。无法完成任一阶段也请复制已有记录并恢复。

首段结束时，程序检查同一编码器的前四条读指针采样和每 60 帧的采样，确认计数连续前进且无超时。返程后再核对到第 480 帧的全部采样。如果首段结束后检查失败，或 GPU 未正常启停，程序会尝试保持底部画面并记录 `COEXIST HOLD after supervisor FAILED`，不再返程。请以两份报告和实际画面一起判断。触摸统计单独判读，不影响显示测试结论。

## 其他包

只有文件名以 `-AK3-TEST.zip` 结尾的基础诊断包用音量上键切换 USB 串口（root shell）。`GPU-DIAG` 和 `HYPEROS-ATTEMPT` 各有单独的测试步骤，不能套用点屏包的说明。

## 刷入与恢复

条件：已解锁 BL、有同版本完整线刷包、电脑可用 fastboot。只支持 houji（N3 屏）。

1. 第一次刷 AK3：**只备份** `boot`、`init_boot`、`vendor_boot`、`dtbo`、`vbmeta` 到 `/sdcard/houji73-backup`，不写分区。
2. 把该目录复制到电脑，再新建空文件 `/sdcard/houji73-backup/CONFIRM`。
3. 第二次刷同一个 ZIP：校验备份后写入当前槽位的前四个分区，把本机 `vbmeta` 的校验标志改为关闭，并逐个回读校验。
4. 恢复：按住 电源+音量下 进入 fastboot，用备份把五个分区逐个刷回，例如 `fastboot flash boot_a boot_a.img`。

不会改动 ABL、分区表、`userdata`、`persist` 和基带，也不会切换槽位。

## CI 中的显示测试

两种 QEMU CPU 都启动同一份 7.3.6 内核。在四个高通名称的 DMA 堆上分别分配两块全屏缓冲，成对同步 CPU 访问，重新映射后核对每行首尾像素。接着由同版本 Linux 的 VKMS 虚拟显示驱动导入两块 `qcom,system` 缓冲，以 1200×2670、60 Hz 运行 240 次翻帧，检查时间戳、序号和退出清理。

VKMS 模块与虚拟显示程序只追加到 QEMU 的临时启动镜像。手机诊断程序只接受 `msm_drm` 的 DSI 输出。虚拟测试无法证明小米屏幕的颜色、真实刷新节奏、SMMU 映射或 Adreno 渲染正常。

## 目录

`patches/` 移植补丁（每个都有 `Origin`）· `dts/` 设备树 · `houji.config` 配置片段 · `initramfs/` 诊断环境 · `anykernel/` 刷机脚本 · `ci/` 构建脚本 · [`DEFERRED.md`](DEFERRED.md) 未完成项

## 来源

设备树、屏幕驱动和板级补丁移植自 [yoni13/armada-houji](https://github.com/yoni13/armada-houji)（GPL-2.0-or-later，部分设备树为 BSD-3-Clause），其共享补丁来自 Armada、ROCKNIX 和 Linaro 等，原始出处见各补丁头。
