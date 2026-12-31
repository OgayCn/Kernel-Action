# 暂缓移植的补丁

| 补丁 | 原因 |
| --- | --- |
| `shared/0534-serial-qcom-geni-add-force-suspend-resume-to-system-sleep-callbacks.patch` | 上游已重写 geni 串口挂起流程，仅影响蓝牙串口休眠 |
| `shared/0121-pmdomain-qcom-rpmhpd-presync-floor-gmu-rails.patch` | 只修改 SM8550/SM8750 的描述表，SM8650 不使用 |
| `shared/0530-ASoC-qdsp6-release-AudioReach-graphs-across-system-suspend.patch` | 与上游 7.3 新增的 TDM 支持重叠，音频阶段重做 |
| `houji/0020-fastrpc-service-suspend.patch` | 上游已改写 fastrpc 上下文管理，传感器阶段重做 |
| `houji/0022-fastrpc-freezable-invoke-wait.patch` | 依赖 0020 |
| `houji/0031-wifi-ath12k-panic-handler-without-mhi-wake.patch` | 上游已改动该处理函数，Wi-Fi 阶段复核 |

## 尚未接入的板级功能

| 功能 | 状态 |
| --- | --- |
| 光线传感器 | 虚拟 ALS 补丁（0023）依赖参考项目的用户态服务，未移植 |
| 触摸 | [B31 真机记录](https://github.com/OgayCn/Kernel-Action/issues/9#issuecomment-8258384839)中，S3910P 两次各 20 秒的观察期均收到 2385 个 1564 字节的 `0xc0` 报文。控制器报告 17 行、38 列。没有收到 `0x11` 坐标报告，未观察到 Linux 触点或抬手事件。还需确认传感器数据布局、触点解算与系统输入。 |
| 扬声器 / 麦克风 | 内核部分已移植（0078），未经真机验证；还需要用户态拓扑和 UCM 配置 |
| 相机、指纹 | 没有可用的主线实现 |
| 通话 | 参考项目中也失败，需要 IMS 和语音音频链路 |
| 无线充电 | 参考项目中启动后会停止，原因未明 |
