# 小米 14 第二屏停滞的证据

针对 [Issue #1 的补充材料](https://github.com/OgayCn/Kernel-Action/issues/1#issuecomment-7886688437)，以下行号固定到 [Gist 3e6b824](https://gist.github.com/OgayCn/cf59ccd6f96cd0d63da778eba9d40937/3e6b824d44ef67d6ae6c78e278cbe8a479620bc3)。启动日志与 logcat 已经由测试者裁剪。没有将历史 kpanic 计入本次启动。

## 已确认

两次启动均存在 **GKI 系统模块被拒载**，随后 **声卡持续延迟探测**。这两件事各自都有日志证据，两者之间的因果关系仍待核实。

| 证据 | CFS 行号 | EEVDF 行号 |
| --- | ---: | ---: |
| 当前内核日志首行与对应 Image 的完整 Linux version 字符串相符 | 1 | 1 |
| `rfkill_alloc` 为受保护导出，`rfkill.ko` 加载被拒 | 1842、1845 | 1712、1719 |
| `cfg80211` 无法解析 `rfkill_*` | 2102–2108 | 2026–2032 |
| `btpower` 无法解析 `rfkill_*` | 2589–2593 | 2654–2658 |
| ADSP、Q6、APM 后续已启动 | 5030、5052、5067 | 5150、5173、5191 |
| 首次选用 WCN BT 链路，随后机器驱动探测失败 | 5081–5085 | 5202–5206 |
| WCD939x 绑定有进展 | 5160–5163 | 5273–5276 |
| 机器驱动最后一次失败，唯一仍待探测的是 `soc:spf_core_platform:sound` | 5914–5919 | 6030–6035 |
| **以下为 logcat**，AGM 未找到在线声卡，初始化报 -5，STHAL 报 -22 | 1527–1535 | 1588–1596 |
| Watchdog 首次记录，栈均涉及 `native_list_audio_product_strategies` | 2054–2056 | 2128–2130 |
| 后续 Watchdog 栈涉及 `setRttEnabled` | 摘录未见 | 3898–3900、5699–5701 |

CFS 和 EEVDF 分别记录 28 和 19 次机器驱动探测失败。启动早期的 ALSA 空列表先于厂商模块加载，不能单独证明故障。后续的 pending 记录、AGM 日志和测试者实测的 `/sys/class/sound` 只有 timer 更有判断价值。未见这两次启动触发新的 WALT 双出队。

### 先解决 GKI 模块配套

两份内核日志都出现 12 个不同模块名触发受保护导出检查，包含 `rfkill`、`mii`、`slhc` 和 `libarc4`。并非所有模块都加载失败。[当前 ACK 的校验代码](https://android.googlesource.com/kernel/common/+/9025edaf034ac0f9dd9423455934c31b101e807a/kernel/module/main.c#1283)在模块未被认定为签名有效且试图导出受保护符号时返回 `-EACCES`。[保护清单](https://android.googlesource.com/kernel/common/+/9025edaf034ac0f9dd9423455934c31b101e807a/android/abi_gki_protected_exports_aarch64#251)包括 `rfkill_alloc`。Android 要求[内核与 GKI 模块一起构建和更新](https://source.android.com/docs/core/architecture/partitions/gki-partitions)。

在 [arm64 QEMU 对照](https://github.com/Sophiellea/Kernel-Action/actions/runs/50625774544)中，原始 CFS Image 来自 `50617014916`。用 [AOSP 6.1.159-android14-11 的 rfkill.ko 样本](https://android.googlesource.com/kernel/prebuilts/6.1/arm64/+/bfb3baed33d4497416d6f77fc015d71f726b838d/rfkill.ko)核对的 58 条符号 CRC 全部匹配。实际加载仍返回 errno 13，并记录同一条受保护导出错误。[串口与比对记录](https://github.com/Sophiellea/Kernel-Action/actions/runs/50625774544/artifacts/17365703694)可供复核。该样本用于验证机制，未取得实机的 6.1.157 模块。任务通过表示复现了预期的拒载。

### 再验证声卡所等待的组件

[同平台参考代码](https://github.com/onelots/android_kernel_xiaomi_sm8650-modules/blob/1e1d2124d417282f053dab844a0900c0671bd898/qcom/opensource/bt-kernel/pwr/btpower.c#L1247)中的 btpower 使用 rfkill 服务，[蓝牙音频端点](https://github.com/onelots/android_kernel_xiaomi_sm8650-modules/blob/1e1d2124d417282f053dab844a0900c0671bd898/qcom/opensource/bt-kernel/slimbus/btfm_slim.c#L585-L590)又依赖 btpower。Pineapple 的 [WCN 链路选择](https://github.com/onelots/android_kernel_xiaomi_sm8650-modules/blob/1e1d2124d417282f053dab844a0900c0671bd898/qcom/opensource/audio-kernel/asoc/pineapple.c#L1894-L1910)可能指向 [SLIMBUS 或 BTFM_PROXY](https://github.com/onelots/android_kernel_xiaomi_sm8650-modules/blob/1e1d2124d417282f053dab844a0900c0671bd898/qcom/opensource/audio-kernel/asoc/msm_dailink.h#L24-L52)。尚无该 ROM 的模块依赖表或明确的缺失 DAI 名。

1. 在原模块环境下用诊断版记录 `HOUJI_AUDIO missing`。重点检查 `btfmslim_slave`、`btfmcodec_dev`、`SLIMBUS_7`、`BTFM_PROXY` 和相关 DAI。遇到其他组件名则按实际名称核对，避免预设结论。
2. 使用同次构建的内核与系统模块做完整 ROM 集成对照。查验 `rfkill`、`cfg80211`、`btpower`、`bt_fm_slim`、`bt_fm_swr`、`btfmcodec` 等模块和绑定日志。实际需要哪些模块取决于厂商选链。若仍待探测，以最后缺失的组件和错误码继续定位。
3. 即使声卡绑定成功，还要确认策略服务、实际播放和系统启动。见[操作说明](README.md)。

### 配置附件的来源有冲突

Gist 该修订的 `cfs-kernel.config` 与 [v844](https://github.com/OgayCn/Kernel-Action/actions/runs/50593081161) 的 Image 内嵌配置逐字节相同，SHA-256 为 `306e7e110d3e0acf6f8599a8d8fd3fa9e65101e610362dc68e99693f68962c12`。第 6541、6549、6594、6715–6716、6915 行启用了 KSU、SUSFS、Re-Kernel、两项 TMPFS 配置和 BBG，与同一份 Gist 文字描述冲突。

[原 CFS 构建记录](https://github.com/Sophiellea/Kernel-Action/actions/runs/50617014916/artifacts/17362733611)里的配置 SHA-256 为 `280b92f02b835c140bd82bd9a78c8975567272f8a9e3f918d65c107cb64e8f84`，也已从该 Image 内部独立核对。本文按构建记录和当前启动段分析，不根据附件差异判断是否刷错镜像。
