# Android 14 6.1.195 · 固定启用 BORE 7.0.3

本页介绍固定版 `bore703`。另有[启动选择与在线切换实验](live.md)，只有显式选择相应变体时才会应用 0007 或 0008。

本增量针对 [#4 的合入点](https://github.com/OgayCn/Kernel-Action/commit/55e3284920fc894114cf42c0103e018164ba8320)，对应 [Issue #1](https://github.com/OgayCn/Kernel-Action/issues/1)。基线为 ACK `9025edaf034a`、Kleaf `8d85f3153a14` 和完整 EEVDF 0001–0005。小米 14 的 [SUSFS + EEVDF 对照](https://github.com/OgayCn/Kernel-Action/actions/runs/50655053735) 开启延迟出队。[三组实测](https://github.com/OgayCn/Kernel-Action/issues/3#issuecomment-7900026364)只覆盖第一阶段。

## 构建范围

在独立实验流水线中，完成设备补丁后，在仓库根目录调用以下命令。每组都要使用干净、版本相同的源码工作区。

```bash
bash patches/eevdf/apply.sh "$COMMON" bore703
```

该选项先执行原有五份补丁和检查，再应用本目录中的 0006。完成标记为 `BORE_VERSION=7.0.3 BORE_FIXED=1 EEVDF_DELAY_DEQUEUE=1`。日志会打印 0006 的 SHA-256。不要再手工叠加上游补丁。对照组把最后一个参数改为 `eevdf`。CFS 仍跳过脚本。保留原有工作流，主分支的下拉菜单没有新增 BORE 选项。

固定策略通过补丁选入，独立编译 `kernel/sched/bore.o`，没有可写总开关。判断产物需核对提交、构建日志、ZIP 和 Image 摘要以及运行时调度字段。单看内核后缀或配置文件无法确认启用。完整 SUSFS 组合的 KMI、ABI、受保护导出与模块配套检查留在最终验收，不能用纯 ACK 结果替代。

## 代码评审

算法来自 Masahito Suzuki 的 [linux6.12.37-bore-7.0.3.patch](https://github.com/firelzrd/bore-scheduler/blob/3676aa29d05a48eb46d11ac84fea11c391518a95/patches/stable/0001-linux6.12.37-bore-7.0.3.patch)，原始文件 SHA-256 为 `d8b82db8dd1b7bc6ed920c0ade3eb8fdc45c64b139c7f3cb0b3f6a82dbe23625`。沿用内核 GPL-2.0 许可。私有存储沿用 0001 的 KABI 单槽方案。

| 路径 | 本次实现与边界 |
| --- | --- |
| 分配和回收 | 任务容器首成员为 EEVDF 状态，尾部增加 40 字节 BORE 上下文。init 使用静态容器，组实体不取任务容器。fork 复制时只快照父任务上一轮罚分，子任务分配新对象。 |
| 继承 | 固定模式 2，线程优先采样同组。子任务发布前，在 rq 和 pi 锁外用 tasklist_lock 读锁保护 6.1 的亲缘关系。75 ms 缓存按 64 位整值访问。每次至多 63 个样本、126 个候选。为限制持锁时长，上溯合计检查 126 个线程，下探合计走 126 条边，达到上限时只统计已到达的叶子。这会使极深进程树的采样与上游有差异。 |
| 计时和权重 | Q8 偏移 24、比例 1536、平滑 1。计分不改静态 nice，内核线程有效罚分为零，保留 idle 权重。PI 提升和退出按即将生效的优先级选择权重。 |
| 睡眠与唤醒 | 真实阻塞先记账并重启 burst，再判定是否延迟出队。内部标志在 Android 钩子前过滤。保留 0005 的 stopper 清理。普通唤醒按正睡眠时长抵扣，最多 16 ms。延迟重排和最终出队不重复消费。 |
| futex 与选取 | 仅在 `futex_wait_queue` 实际调用 `schedule()` 的区间置位。保留厂商回调。保护等级 1。最小基准片取 2 ms 向上取整到整 tick。yield 基于原有符号方向重算剩余时间。 |

## 验证顺序

1. **离线与纯 ACK**。在此目录执行 `python3 -B test_bore703.py` 对照[参考向量](vectors.md)。在 GitHub Actions 的纯 ACK 任务运行 `smoke/run.sh <Image> bore703 <serial-log> <cpus>`，分别选择 1 和 4 核。检查子进程真实等待、唤醒、EAGAIN 清理、CPU 活跃期 Q8 罚分和实际权重，以及原有 cgroup、nice 与亲和性回归。成功标记应同时包含 `SCHED_SMOKE_ENGINE=eevdf`、`SCHED_SMOKE_BORE=7.0.3`、`BORE_FUTEX_WAIT_WAKE_EAGAIN_PASS`、`BORE_ACTIVE` 和 `SCHED_SMOKE_PASS`。
2. **设备构建**。在独立测试分支检查八个固定输入、manifest、配置、非 Image 打包文件与对照的差异。核对应用完成标记与产物摘要。仅保留 Actions artifact，发布步骤应跳过。纯 ACK Image 仅用于远程验证。
3. **设备基础回归**。先确认可恢复到已验证的对照。核对内核版本、`sched_walt`、`sys.boot_completed=1` 和 `/proc/self/sched`。预期 `eevdf.delay_dequeue=1`、`bore.version=7.0.3`，可见 `bore.burst_time`、`bore.penalty`、`bore.score` 和 `bore.futex_waiting`。睡眠频繁的线程分数可以为零。记录三次独立启动、每次至少 15 分钟，覆盖桌面、实际播放、熄屏唤醒和轻负载。
4. **专项回归**。按 #1 的 B01–B17 检查跨 CPU 调权、早醒、继承及深链上限、fork/exec/退出、超时与信号、PI、yield、后台负载下的交互和长时稳定性。记录负载时长、吞吐、尾延迟、温度和异常。冒烟测试未覆盖的项目单列。

若出现 panic、异常重启或调度异常，停止该候选的复测，回退到已验证版本。只分享新增 boot index、触发场景、运行时长和人工脱敏的相关调用栈。保留原日志在设备侧。
