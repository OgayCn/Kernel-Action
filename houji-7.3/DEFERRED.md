# 暂缓移植的补丁

| 补丁 | 原因 |
| --- | --- |
| `shared/0534-serial-qcom-geni-add-force-suspend-resume-to-system-sleep-callbacks.patch` | 上游已重写 geni 串口挂起流程，仅影响蓝牙串口休眠 |
| `shared/0121-pmdomain-qcom-rpmhpd-presync-floor-gmu-rails.patch` | 只修改 SM8550/SM8750 的描述表，SM8650 不使用 |
| `shared/0530-ASoC-qdsp6-release-AudioReach-graphs-across-system-suspend.patch` | 与上游 7.3 新增的 TDM 支持重叠，音频阶段重做 |
| `houji/0011-houji-audioreach-tdm.patch` | 上游 7.3 已有 AudioReach TDM，需改为接入上游实现 |
| `houji/0020-fastrpc-service-suspend.patch` | 上游已改写 fastrpc 上下文管理，传感器阶段重做 |
| `houji/0022-fastrpc-freezable-invoke-wait.patch` | 依赖 0020 |
| `houji/0031-wifi-ath12k-panic-handler-without-mhi-wake.patch` | 上游已改动该处理函数，Wi-Fi 阶段复核 |

## 尚未接入的板级功能

| 功能 | 状态 |
| --- | --- |
| 光线传感器 | 虚拟 ALS 补丁（0023）依赖参考项目的用户态服务，未移植 |
| 触摸 | 参考项目使用树外模块和原厂触控算法库，待移植 |
| 扬声器 / 麦克风 | 待改接上游 7.3 的 AudioReach TDM |
| 相机、指纹 | 没有可用的主线实现 |
| 通话 | 参考项目中也失败，需要 IMS 和语音音频链路 |
| 无线充电 | 参考项目中启动后会停止，原因未明 |
