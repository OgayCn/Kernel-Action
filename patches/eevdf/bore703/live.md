# BORE 7.0.3 启动选择与在线切换

本实验基于 [固定启用版 0006](https://github.com/OgayCn/Kernel-Action/pull/5) 的 `58137ed`，对应 [Issue #1](https://github.com/OgayCn/Kernel-Action/issues/1) 的第三阶段。目标为 Android 14、arm64、ACK 6.1.195、KMI 11。两份增量与下方纯 ACK 及设备候选使用的文件逐字节一致。本目录的脚本只按调用参数选补丁，不根据工作流名称、设备分支或版本后缀推断模式。

## 选择构建

每次选择一个变体，从独立、干净的同版本源码开始。先应用原有集成补丁，再从仓库根目录运行 `bash patches/eevdf/apply.sh "$COMMON" bore703-live`。保留原工作流选项，未给第二参数时仍应用纯 EEVDF。

| 第二参数 | 最后一份补丁 | 启动和运行时行为 |
| --- | --- | --- |
| `eevdf` | 0005 | EEVDF 与延迟出队 |
| `bore703` | 0006 | 固定开启 BORE，无总开关 |
| `bore703-mode` | 0007 | 启动时选择，`kernel.sched_bore` 为 0444，只读 |
| `bore703-live` | 0008 | 启动时选择，`kernel.sched_bore` 为 0644，支持在线切换 |

`eevdf-nodefer` 仍只用于延迟出队诊断。CFS 对照跳过整套脚本。0007、0008 均默认开启，启动参数 `sched_bore=0` 或 `sched_bore=1` 可指定初始策略。OFF 保留 EEVDF 与延迟出队。要退回 CFS 需要独立的可恢复镜像。设备一旦无法启动，在线开关无法承担恢复功能。

0007、0008 两个变体在应用前校验各自需要的 BORE 文件。0008 的成功标记为 `BORE_VERSION=7.0.3 BORE_LIVE_SWITCH=1 EEVDF_DELAY_DEQUEUE=1`。若脚本中途失败，丢弃本次实验工作区，在新源码上重试。不要在已部分应用的源码上重叠补丁。

| 补丁 | SHA-256 |
| --- | --- |
| 0006 | `b4b1ed6139a75f8d3f390e416e5a21511fd5fbae007adfa24a3afd54deb35d2e` |
| 0007 | `c5f914ef745ee0f6a263e772c8db2f8a5473900ff72b09353e84e9238aa21f2e` |
| 0008 | `1bb30f297f1130ec66215f49c32052b5aef837ddc54913d4398d20d763374a6f` |

## 如何判断切换完成

在支持 SYSCTL 与 SMP 的构建中，0008 只接受从文件开头写入单个 0 或 1，可带一个换行。重复写入当前值不升代。访问仍受 Android 权限与 SELinux 限制。没有写入权限时保持设备原状，在隔离的纯 ACK 实验中验证写入。

1. 初代为 0。写者先持有 CPU 热插拔读锁，再取模式互斥锁。仅在发布起止边界时短暂持有任务列表写锁，避免持有它逐个获取运行队列锁。
2. 转换逐个覆盖运行队列。已入队及延迟保留的实体需要同步权重、片长、有效期限和组统计。随后每批至多 64 个任务引用复核睡眠者。任务首次入队、迁移、唤醒及退出优先级继承时还会检查目标策略。
3. 0008 的任务私有 BORE 上下文为 56 字节，含代次与 futex 等待代次。跨代时清零旧罚分、缓存和未消费的睡眠补偿。保留等待标志直至原等待退出，旧等待不会获得新代的 futex 优待。
4. 成功返回后核对总开关、`/proc/<tid>/sched` 的 `bore.enabled`、`bore.generation`、`bore.switching`、`eevdf.base_slice_ns` 和 `eevdf.delay_dequeue`。同一任务的模式和代次来自同一次读取，切换标志为全局值。并发切换时单份快照无法证明全系统收敛。

## 可复核的实验

下列测试来自 fork 的独立实验分支，链接对应实际使用的源码和日志。测试镜像仅供 QEMU 使用。

| 项目 | 结果和局限 |
| --- | --- |
| [启动选择](https://github.com/Sophiellea/Kernel-Action/actions/runs/50749281732) 与 [在线切换](https://github.com/Sophiellea/Kernel-Action/actions/runs/50751832670) | 纯 ACK 严格 KMI/ABI 通过。HZ=250 时 ON 基准片 4 ms，OFF 单核 0.7 ms、四核 2.1 ms。两态均保留延迟出队。 |
| [优先级继承](https://github.com/Sophiellea/Kernel-Action/actions/runs/50755028496) 与 [调度组](https://github.com/Sophiellea/Kernel-Action/actions/runs/50756679764) | PI 提升跨切换保持，解锁回到原优先级。双写者、fork、迁移、组权重与策略切换回放通过。 |
| [写者计时](https://github.com/Sophiellea/Kernel-Action/actions/runs/50758321592) | 四核下 64 个忙任务与写者同核时一次写耗时 258.587 ms，写者线程 CPU 时间为 0.892 ms。异核四次为 0.568–0.853 ms。单个运行队列的内核计时不涵盖等锁或完整关中断区间。 |
| [热插拔](https://github.com/Sophiellea/Kernel-Action/actions/runs/50760048346) 与 [并发切换](https://github.com/Sophiellea/Kernel-Action/actions/runs/50763921068) | 四核至三核再恢复时 OFF 基准片为 2.1、1.4、2.1 ms。另完成 16 轮热插拔与切换，以及 2000 次写入对应的 1000 次切换。仅用户态计时窗口确认交叠。 |
| [调度属性](https://github.com/Sophiellea/Kernel-Action/actions/runs/50768552580) | 保留 6.1 的 SCHED_OTHER 行为，未引入 6.12 的用户自选片接口。三份镜像共 70 次 runtime 请求均读回 0，10 组 RESET_ON_FORK 检查通过。 |
| [SCHED_DEADLINE 回到 SCHED_OTHER](https://github.com/Sophiellea/Kernel-Action/actions/runs/50785732831) | 单核和四核共 20 次，当前任务和管道阻塞任务各 10 次。runtime、deadline、period 分别读回 2、12、20 ms。转回后 nice 为 5，权重为 343040，在线两态片长与各自对照一致。未覆盖换类和切换模式并发。 |
| [跨代唤醒和继承](https://github.com/Sophiellea/Kernel-Action/actions/runs/50770452463) | 四核管道等待者唤醒后、首次运行前，deadline 减 vruntime 在同代 ON 为 −14 ms，跨代 ON 为 2 ms，OFF 为 2.1 ms。首个子进程 Q8 为 569，父睡眠时已清零，跨代后新子进程 Q8 为 0。两次 fork 的时间间隔无法单独证明内部缓存命中。 |

[小米 14 的 SUSFS 构建](https://github.com/OgayCn/Kernel-Action/actions/runs/50763240201)已完成制品核验。独立设备分支采用专用构建入口。本增量不包含该入口。

[设备方首测反馈](https://github.com/OgayCn/Kernel-Action/issues/1#issuecomment-7908849946)记录了三次独立启动，每次超过 15 分钟，未发现异常。其中一次有只读快照，运行约 26.5 分钟，WALT 已加载，音频服务运行中，`md_history` 无新增。采样任务的 BORE 版本为 7.0.3，模式为 ON，代次为 0，切换标志为 0，基准片 4 ms，延迟出队开启。普通 ADB 无权读取总开关，未尝试写入。

[设备方的手动核对](https://github.com/OgayCn/Kernel-Action/issues/1#issuecomment-7908909146)和[授权只读复核](https://github.com/OgayCn/Kernel-Action/issues/1#issuecomment-7909007812)均读到 `sched_bore=1`。同一次启动中完成三组短时计算和睡眠采样，忙时的 Q8 罚分分别为 1549、1450、1453，唤醒后为 781、1129、1302。六个样本的分数与权重均相符。设备方确认实际出声、桌面交互和熄屏唤醒正常，未新增异常记录。

设备唤醒后自读的 `burst_time` 为 1.23–1.46 ms。阻塞时清零后，任务恢复执行就可以重新累计运行时间。[两份纯 ACK 镜像的对照](https://github.com/Sophiellea/Kernel-Action/actions/runs/50780982165)由父进程在子进程阻塞时读数，再由子进程在唤醒后自读。12 轮阻塞读数均为零。首次自读时，固定版 6 轮中 2 轮非零，在线版默认 ON 的 6 轮中 1 轮非零。继续运行至少 5 ms 线程 CPU 时间后，12 轮读数均增大。该实验说明自读时机影响结果，无法还原手机上每一次记账的时刻。

[设备方在同一次启动中完成两轮 ON→OFF→ON](https://github.com/OgayCn/Kernel-Action/issues/1#issuecomment-7909501810)。四次写入均成功，第一轮代次 0→1→2，第二轮 2→3→4。六份快照中总开关与任务模式一致，`switching=0`、`delay_dequeue=1`。8 核在线时基准片由 4 ms 降至 2.8 ms，再恢复为 4 ms。两轮均无新增 `md_history` 记录。第一轮未专门观察卡顿，第二轮机主未察觉卡顿。

260.8 ms 和 229.8 ms 是关闭写入返回到下一次开启写入发起之间的间隔。单次写入的耗时仍未知。两轮轻载切换检查通过。

[第二轮恢复 ON 后约两小时的日常观察](https://github.com/OgayCn/Kernel-Action/issues/1#issuecomment-7912486202)通过。机主未发现异常，期间未重启，`md_history` 无新增。结束时仍为第 4 代 ON，切换标志为 0，基准片 4 ms，延迟出队开启。[机主补充的场景](https://github.com/OgayCn/Kernel-Action/issues/1#issuecomment-7912862689)包括视频、论坛、即时通信、锁屏待机和游戏。按机主意愿，本轮观察到此结束。未单独核实这两小时内的实际出声和深睡状态，也未做 12–24 小时长测或连续内存监测。

[短时 OFF 使用对照](https://github.com/OgayCn/Kernel-Action/issues/1#issuecomment-7913389057)经机主另行授权完成。设备从第 4 代 ON 转为第 5 代 OFF，保持约 240.4 秒后恢复第 6 代 ON。两次 OFF 快照的 burst、罚分和分数均为零，基准片为 2.8 ms，延迟出队开启。机主确认视频出声、即时通信、前后台切换及熄屏亮屏正常。恢复时基准片为 4 ms，未重启，异常记录无新增。结果限于本次短时使用。原计划中可调参数的边界测试未完成，当前仅提供总开关。

## 四份实测镜像的调度结构

核对内层 ZIP 和 Image 摘要后，按 [Linux 6.1 BTF 格式](https://docs.kernel.org/6.1/bpf/btf.html)读取 [CFS](https://github.com/OgayCn/Kernel-Action/actions/runs/50637406317)、[EEVDF](https://github.com/OgayCn/Kernel-Action/actions/runs/50655053735)、[固定版](https://github.com/OgayCn/Kernel-Action/actions/runs/50730840011)、[在线版](https://github.com/OgayCn/Kernel-Action/actions/runs/50763240201)四份 SUSFS Image。下列结构的尺寸和 366 个直接成员的名称、顺序、位偏移、位域宽度均一致。

| 结构 | 字节 | 直接成员数 |
| --- | ---: | ---: |
| task_struct | 4800 | 216 |
| sched_entity | 320 | 19 |
| cfs_rq | 384 | 26 |
| rq | 3840 | 84 |
| task_group | 512 | 21 |

四份镜像的 `task_struct.se` 均位于字节偏移 192，`sched_entity.android_kabi_reserved1` 均位于结构内字节偏移 256，类型为 8 字节的 `u64`。单独分配的私有 `bore_task_state` 从固定版 112 字节增至在线版 136 字节。这里只核对指定布局，不能证明保留槽没有其他使用者。严格 KMI、受保护导出、STG、模块符号版本与厂商模块兼容性仍需独立验收。

## 回退对照

关闭 BORE 保留 EEVDF 和延迟出队。小米 14 在同批 SUSFS 对照中分别实测过[独立 EEVDF](https://github.com/OgayCn/Kernel-Action/issues/3#issuecomment-7900190379)和[独立 CFS](https://github.com/OgayCn/Kernel-Action/issues/3#issuecomment-7889793240)。以下摘要对应内层 ZIP，供核对当时的测试包。两组启动记录不能证明当前设备发生启动故障时一定可以恢复。

| 对照 | 构建 | 内层 ZIP 的 SHA-256 |
| --- | --- | --- |
| EEVDF 0001–0005 | [50655053735](https://github.com/OgayCn/Kernel-Action/actions/runs/50655053735) | `a5f96a81714872f105c19a123cfcce99a348e9fe87e3154eb7665360cc54d3f9` |
| CFS | [50637406317](https://github.com/OgayCn/Kernel-Action/actions/runs/50637406317) | `a085a5ada3c5f43c48158dc813d00b9ba191be15f875f88e901de20c5f068ed7` |
