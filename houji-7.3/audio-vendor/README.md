# 小米 14 厂商音频离线构建

目标为 Google android18-7.3-lts 的 Linux 7.3.6。工作流固定内核、编译器、[设备参考代码](https://github.com/ninthcj/SM8650-houji/tree/8b3804eeb81ff9fb5e3ffe1d811d5f5088ae8ff1/techpacks-conn/src/audio-kernel)和必要的 Qualcomm 头文件版本。由独立的 `houji-audio-vendor.yml` 执行，不发布模块、镜像或刷机包。

1. 从干净源码按工作流顺序应用补丁，用编译出的 C 测试程序核对显示部件识别、TLMM 唤醒、功放初始化与清理、声卡事件、GPR 服务及 SPF 命令响应。测试使用模拟硬件接口。
2. 使用同一内核配置运行 modules_prepare，预编译 60 个厂商音频对象、1 个 LPASS 事件适配对象和 1 个外接显示对象。
3. 重建 Image 和树内模块。检查配置、证书列表及导出表，要求内核导出表仅增加 houji_swr_set_wake。独立重新编译外部对象，执行 modpost、模块链接、版本表、设备别名和依赖图检查。
4. 在临时目录运行 modules_install 并校验签名信息。QEMU virt 使用同一轮的 Image、34 个厂商模块和内核自带的 qcom_common，在 max 和 Cortex-A76 下各加载、卸载两轮。虚拟机没有网络、磁盘或手机外设。所有临时文件留在该次构建机内。

## 设备归属

实验模块不改变现有设备树。以下兼容串是供后续板级验证的约定，不能单独据此打开设备。

| 设备 | 约定 |
|---|---|
| 声卡 | `xiaomi,houji-asoc`。按 GPR、Google SM8650 LPASS 引脚控制器、LPASS CDC 顺序提供三个事件依赖。只有全部启用后才通知声卡在线。 |
| GPR | `xiaomi,houji-gpr`。ADSP 域 2，单一 adsp_apps 通道。三个服务分别是 SPF 3、音频 PRM 7、音频包 23。不能与 Google APR 同时拥有该通道。 |
| CS35L41 | `xiaomi,houji-cs35l41`。使用 houji-amp-bottom 和 houji-amp-top 两个 phandle 名称，I²C 地址分别为 0x40、0x42。要求对应的通道和接收器控制。保留原增益和校准参数。 |
| LPASS 引脚 | `qcom,sm8650-lpass-lpi-pinctrl`。只编译 houji_lpi_events 客户端，通过设备依赖和运行时 PM 核对上游控制器。排除旧 pinctrl_lpi_dlkm 和循环关闭共享时钟的实现。 |
| SoundWire | Google 内建的 soundwire 总线保持不变。厂商协议注册独立的 houji-swr 总线。不同总线名称不能保证设备寄存器和时钟没有冲突。 |

## 验证边界

虚拟机按模块硬依赖调用 finit_module，卸载时逆序调用 delete_module，不使用强制参数。确认无硬件时声卡保持离线，驱动退出时清理相应总线和状态节点。未回放 Android 的装载策略或软依赖 qcom_q6v5_pas、bt_fm_slim。仍需核对设备树复用、服务启动顺序、原厂 HAL、实际 DSP 令牌回传、功放保护、睡眠唤醒和并发解绑。Google 音频拓扑的虚拟机测试在独立的联合构建分支运行。
