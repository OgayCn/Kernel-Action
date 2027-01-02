# N3 的 Android DSP 启动请求

补丁 0103 给 qcom_q6v5_pas 增加默认关闭的 houji_android_dsp 参数。它只在
xiaomi,houji 且匹配 SM8650 ADSP 或 CDSP 的设备上注册相应 boot 文件。
不接管 MPSS，不改变自动启动、固件名、PAS、内存分配或认证。此分支不传入开启参数。

原厂普通启动的 early-boot 分别向 /sys/kernel/boot_adsp/boot 和
/sys/kernel/boot_cdsp/boot 写 1。充电模式还会等待前者。7.3.6 默认自动启动可能
先于固件可用时刻。这里允许 Android 单独通过标准 remoteproc 请求一次启动。
写 1 成功后只持有一个引用。重复写 1 会复核处理器状态。写 0 只释放本接口的
引用，其他持有者继续使用。失败向写入方返回错误。移除前先撤掉 sysfs 文件并排空回调。

限定为 root 写入。原厂服务权限、SELinux 标签、实际 DSP 响应、重复崩溃恢复、
第三方通过原生 remoteproc 接口改变引用及异步启动时序尚未验收。
不同时启用同名厂商加载器。不提供 ssr，也不能把远端处理器状态等同于 APM 就绪。

## 隔离回放

系统工作流用同一个头文件和临时签名模块在两种 ARM64 virt 客体中调用
remoteproc 核心。两个内存测试目标只接受固定短样本，使用 ci_adsp 和 ci_cdsp
独立名字。覆盖非法值、首次启动与停止失败后重试、8 个并发写入者、
第二个持有者、带引用卸载。测试模块及样本不进入模块归档或设备镜像。
