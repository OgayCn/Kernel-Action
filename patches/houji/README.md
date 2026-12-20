# 小米 14（houji）CFS 音频对照

[实机记录](https://github.com/OgayCn/Kernel-Action/issues/1#issuecomment-7886447515)中，`OS4.0.2.0.XNCCN` 上的 [CFS](https://github.com/Sophiellea/Kernel-Action/actions/runs/50617014916) 和 [EEVDF](https://github.com/Sophiellea/Kernel-Action/actions/runs/50617018473) 均卡在第二屏。两组使用 Actions 产物里的 AnyKernel3 内层 ZIP。声卡探测失败，策略服务未注册，AudioService 初始化被阻塞。历史 kpanic 里的 WALT 双出队来自旧版。先恢复 CFS 开机和音频，再做同配置 EEVDF 对照。

## 构建与复测顺序

普通工作流选择 `scheduler=cfs`、`ack_only=false` 和 `kernel_patch_only=true`。保持 ACK、Kleaf、八份 Kernel-Patch 补丁、严格 KMI 和 AnyKernel3 模板一致。没有加入 BORE、KSU、BBG、BBRv3 或 Re-Kernel。

| houji_cfs | 用途 | 相对上轮 CFS 的改动 |
| --- | --- | --- |
| `baseline`（默认） | 复现上轮 | 不启用本目录的配置或日志 |
| `tmpfs` | 先测 | 补齐 `CONFIG_TMPFS_XATTR=y` 和 `CONFIG_TMPFS_POSIX_ACL=y`，与 [v844](https://github.com/OgayCn/Kernel-Action/actions/runs/50593081161) 的这两项一致 |
| `trace` | 若仍卡住或无声再测 | 在 tmpfs 的配置上增加 Pineapple 驱动、NVMEM 和 ASoC 诊断日志 |

两项配置能否解决问题需要实测。`CONFIG_OVERLAY_FS` 已开启。QEMU 检验 tmpfs 扩展属性和默认 ACL 读写、日志标记及基本调度负载，无法模拟该机音频硬件、厂商模块或 Android 用户态。

1. 仅用于有可恢复镜像和恢复途径的测试机。模板关闭机型校验，保留原 SukiSU Ultra 字样。先确认已知正常内核在同一 ROM 上能进系统并出声，记录系统版本。若无可靠恢复方式，请勿刷入。
2. 保持同一套启动组件、DTB、DTBO、模块分区和刷入方式。每次从相同的已知良好状态开始。GitHub 下载的外层归档需先解出内层 ZIP，按 SHA-256 区分版本。原始 `Image` 不能直接当作 boot 分区镜像。无需替换模块或修改验证策略。
3. 先测 `tmpfs`。若能进入系统，复查至少一次冷启动、重启、休眠唤醒和扬声器播放。若仍卡住或无声，再测 `trace`，在 ADB 可用后尽早取当前启动日志。若仅诊断版成功，需复测无诊断版排除日志时序影响。
4. **CFS 验收**需要 `sys.boot_completed=1`、`init.svc.bootanim=stopped`、出现预期声卡、`media.audio_policy` 可用、实际有声音且无反复 Watchdog。通过后才将验证有效的最小变更用于 EEVDF。未满足时不要继续测试 BORE。

## 采集和判读

可使用已授权的普通 ADB。记录每条命令的结果，区分空值、权限拒绝和连接失败。

```sh
adb shell uname -r
adb shell getprop sys.boot_completed
adb shell getprop init.svc.bootanim
adb shell getprop init.svc.audioserver
adb shell cat /proc/asound/cards
adb shell service check media.audio_policy
adb bugreport houji.zip
python tools/extract-audio.py houji.zip > audio-report.txt
```

若报告不能生成，可尝试 `adb logcat -b all -d > houji-logcat.txt`，再将文本传给[离线工具](tools/README.md)。普通 ADB 可能看不到内核缓冲区。只分享人工复核过的相关摘要、对应 ZIP 摘要、启动和播放结果。不要公开完整 bugreport、日志或厂商文件。

| 诊断版的 `HOUJI_AUDIO` 输出 | 如何核对 |
| --- | --- |
| `trace=1`、`dt` | 前者只标明诊断代码已初始化。后者按调用点首次输出，按 `node` 确认目标。先看 `wsa_ret` 再看 `wsa`。`codecs` 为属性中的 u32 数量，`names`、`routes` 等为字符串数，负数是读取错误。 |
| `nvmem`、`model` | 跟踪 `adsp_variant` 的名字、phandle、父节点、provider、cell、查找回退或读取结果，不打印 cell 内容。结合 `model` 的返回值与 `present` 判断是否继续。 |
| `missing`、`bind` | 记录缺失的组件、DAI 或辅助设备以及绑定阶段。`-517` 表示延迟探测，需检查后面是否已成功重试。按时间核对 `bind stage=registered` 及实际声卡。 |
| `probe` | 驱动回调返回值，早于驱动核心的错误码转换。`ret=0` 单独不能证明 Android 音频可用。 |

日志有限频，绑定未开始时可能只有 `probe`。空日志也可能由权限、缓冲覆盖、实际驱动名不同造成。若声卡已注册、策略服务仍缺失，下一步核对音频 HAL、audioserver 和服务启动记录。若出现 `Unknown symbol` 或版本不符，优先核对具体模块和依赖。

若已从同版固件取得可读的原始模块，可用[模块版本核对工具](modules/README.md)离线比对本轮符号表。优先看音频机器驱动、平台和编解码器、NVMEM 相关模块及其依赖。参考表中未列出某个厂商私有符号时，还需核对提供它的模块。

## 证据边界

- 小米公开的[同平台音频驱动样本](https://github.com/MiCode/vendor_qcom_opensource_audio-kernel/blob/ec9547b6531219963d545c2e244941acc1327c9e/asoc/pineapple.c#L2608-L2649)在获取 `adsp_variant` 失败后仍会解析 `qcom,model`。[参考设备树](https://github.com/onelots/android_kernel_xiaomi_sm8650-devicetrees/blob/cc4bf8ee7a330f0915ded81e3f174e73c164ee57/qcom/audio/xiaomi-sm8650-common.dtsi#L23-L69)中存在 WSA 数量为 0 的配置。两者都不能代表这台手机实际运行的厂商二进制或设备树。不要仅凭这两行日志修改 WSA 数量或伪造 NVMEM 数据。
- [ACK 6.1.157_r00](https://android.googlesource.com/kernel/common/+/ba16fa81764585e751b9552356805fd7963b050a/android/abi_gki_aarch64.stg) 与 [6.1.195](https://android.googlesource.com/kernel/common/+/9025edaf034ac0f9dd9423455934c31b101e807a/android/abi_gki_aarch64.stg) 的 8,609 个共有带 CRC 符号逐项相同。仍需核对实机模块、依赖及装载记录，尤其是系统 GKI 模块与厂商音频模块的配合。`spmi_sdam` 有 14 个实例不能证明指定的 cell 可用。
