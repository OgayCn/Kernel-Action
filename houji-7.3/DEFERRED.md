# 暂缓移植的补丁

| 补丁 | 原因 |
| --- | --- |
| `shared/0534-serial-qcom-geni-add-force-suspend-resume-to-system-sleep-callbacks.patch` | 上游已重写 geni 串口挂起流程，仅影响蓝牙串口休眠 |
| `shared/0121-pmdomain-qcom-rpmhpd-presync-floor-gmu-rails.patch` | 只修改 SM8550/SM8750 的描述表，SM8650 不使用 |
| `shared/0530-ASoC-qdsp6-release-AudioReach-graphs-across-system-suspend.patch` | 与上游 7.3 新增的 TDM 支持重叠，音频阶段重做 |
| `houji/0031-wifi-ath12k-panic-handler-without-mhi-wake.patch` | 上游已改动该处理函数，Wi-Fi 阶段复核 |

## 已适配、待实机验证

0095 按 7.3.6 的 FastRPC 上下文和序号检查重做了参考补丁 houji/0020、0022。只处理小米 14 的 ADSP 传感器监听器 NEXT2。发送成功后只确认此前的一次待答复状态。休眠准备遇到尚未答复的请求时返回忙，休眠期间的新请求发出 50 毫秒唤醒事件。空闲等待可以随系统冻结，普通用户调用和内核调用保持原来的等待方式。

主机回放覆盖发送失败、旧序号、提前返回、信号、多个监听器和关闭。仍需确认 HyperOS 的传感器服务使用相同协议、FastRPC 实际绑定、屏幕熄灭后的功耗、DSP 连续运行和传感器唤醒。用户态未答复且一直保持设备打开时可能阻止休眠。仅凭模块装入不能判断以上条件。

## 尚未接入的板级功能

Google GKI 的配置比对只检查内核选项。下表同时记录机型驱动的缺项和真机验收范围。保留上游选项不能代替对这些功能的验证。

| 功能 | 状态 |
| --- | --- |
| 原生显示 | B31 在 N3 上验证了线性 XR24 单平面、CPU 写入和 PRIME 导入。[B32](https://github.com/OgayCn/Kernel-Action/issues/9#issuecomment-8259322574) 同一路径的原子提交和标准输出栅栏已通过。Android 合成器首次接管、GPU 生产的缓冲、旋转、亮度、刷新率切换及熄屏唤醒仍需实测。 |
| GPU | [KGSL 补丁 0004](kgsl/patches/0004-kgsl-gen7.9-only-use-features-available-on-7.3.patch) 中 Gen7.9.1 尚未启用保护缓冲、LPAC、L3 投票、硬件栅栏、抢占、AQE、BCL 和 ACD。DRM 的标准输出栅栏不能证明 KGSL 硬件栅栏可用。 |
| 功耗与休眠 | [KGSL 补丁 0007](kgsl/patches/0007-kgsl-keep-the-upstream-SMMU-powered.patch) 为 GMU 运行保持 SMMU 供电。需要分别检查 GPU 空闲、系统休眠和唤醒后的功耗与显示，不能只看 KGSL 关电日志。 |
| 光线传感器 | 虚拟 ALS 补丁（0023）依赖参考项目的用户态服务，未移植 |
| 触摸 | [B31 真机记录](https://github.com/OgayCn/Kernel-Action/issues/9#issuecomment-8258384839)中，S3910P 两次各 20 秒的观察期均收到 2385 个 1564 字节的 `0xc0` 报文。控制器报告 17 行、38 列。没有收到 `0x11` 坐标报告，未观察到 Linux 触点或抬手事件。还需确认传感器数据布局、触点解算与系统输入。 |
| 扬声器 / 麦克风 | 内核部分已移植（0078），未经真机验证；还需要用户态拓扑和 UCM 配置 |
| 相机、指纹 | 没有可用的主线实现 |
| 通话 | 参考项目中也失败，需要 IMS 和语音音频链路 |
| 无线充电 | 参考项目中启动后会停止，原因未明 |
