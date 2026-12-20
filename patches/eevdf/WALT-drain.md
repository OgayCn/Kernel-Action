# 小米 14 启动后 WALT 排空队列崩溃

## 结论与边界

[Issue #3](https://github.com/OgayCn/Kernel-Action/issues/3) 中的 [SUSFS 集成包](https://github.com/OgayCn/Kernel-Action/actions/runs/50624658727)以 `0001` 至 `0004` 启动到桌面，`card0` 和音频策略服务均出现。之后最近三次 kpanic 都指向 `walt.c:440`，约在开机 479、45、59 秒。其中最后一次有完整栈，执行上下文是 CPU 5 的 `migration/5`。**请停用这个已崩溃的包。**

这次栈从 `drain_rq_cpu_stop` 直接进入 `deactivate_task`、`dequeue_task`、`android_rvh_dequeue_task`，最后在 `fixup_cumulative_runnable_avg` 报错。它与[旧版双出队](https://github.com/OgayCn/Kernel-Action/issues/1#issuecomment-7886447515)和[普通版系统模块拒载](../houji/boot-log-review.md)需要分开跟踪。此次摘录可见 rfkill、cfg80211、btpower 和 bt_fm_slim 已加载。早期 WSA 和 NVMEM 报错仍出现，但声卡最终注册，说明单凭这两条提示不能判定失败。

### 为什么 `0004` 仍会漏掉这条路径

1. `0004` 改正了队列成员回调的配对。一个延迟睡眠的 fair 任务仍保留在 EEVDF 树中并计入 `rq->nr_running`，但已退出 `rq->cfs_tasks` 迁移候选链表。
2. [小米公开的 WALT 排空函数](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/317e609aa4fb956c3aff565b62215e5a8041ca0c/kernel/sched/walt/walt_halt.c#L100-L184)暂时隐藏 stopper，判断 `nr_running` 后调用 `pick_migrate_task()`。该路径直接调用调度类的选择函数，不依赖前述迁移候选链表。
3. 若队列中只有 stopper 和一个被保留的睡眠任务，WALT 检查时计数为 2。fair 选择过程中会完成该任务的最终出队，计数变成 1。没有其他可运行任务，`pick_migrate_task()` 会走到 idle 类。
4. 参考实现未重新检查候选是否为 idle。idle 本身具备单核亲和性和内核线程标志，可能命中[临时摘除分支](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/317e609aa4fb956c3aff565b62215e5a8041ca0c/kernel/sched/walt/walt_halt.c#L45-L54)，调用 `deactivate_task`。[WALT 出队回调](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/317e609aa4fb956c3aff565b62215e5a8041ca0c/kernel/sched/walt/walt.c#L5002-L5049)随后可能扣除未按普通任务入账的负载。

公开源码中的[累计负载检查](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/317e609aa4fb956c3aff565b62215e5a8041ca0c/kernel/sched/walt/walt.c#L313-L346)包括 CPU 归属、累计 demand 和预测 demand。公开源码与设备模块的行号不同。`migration/5` 是执行者，不能据此确定被出队任务。现有摘录未给出受害任务 PID 或触发断言的具体值，尚不能把该次 panic 确认为 idle 误出队。

如果保留了原来的 last_kmsg，可直接用[离线提取工具和判读说明](../houji/tools/WALT-log.md)。优先检查本次 WALT-BUG 和全核转储开始之间的独立任务记录。后面每个 CPU 的当前任务都可能是 idle，不能据此判断出队对象。

## 候选改动与验证

[增量 0005](0005-sched-android-stopper-drain.patch)在选定 stopper 之后、交出运行队列锁之前，沿每 CPU 的私有链表完成延迟睡眠任务的最终出队，包括刚进入延迟状态的前一任务。正常早醒和物理摘除都会解除链接。强制迁移遇到延迟睡眠任务时在源 CPU 完成睡眠，由唤醒路径重新选核。保留原来的最终出队回调和 `on_rq` 发布顺序。该改动未修改厂商模块、对外调度类签名、全局 `nr_running` 语义或运行时开关。

这项改动会在 stopper 到来时提早结束延迟睡眠，并增加与保留任务数相关的持锁工作量。复测要关注密集睡眠、早醒、跨核亲和性变更、调度组变更、熄屏和核心暂停场景。未证明专有模块中所有迁移入口都经过 `move_queued_task()`。本基线没有启用 `CONFIG_CFS_BANDWIDTH`。

[最终候选 cf91700](https://github.com/Sophiellea/Kernel-Action/commit/cf917006fe11fc023ed64aa1f32f6de136c085fa) 通过[纯 ACK 严格 ABI 与 QEMU](https://github.com/Sophiellea/Kernel-Action/actions/runs/50632497872)。已独立取回 [Image](https://github.com/Sophiellea/Kernel-Action/actions/runs/50632497872/artifacts/17368623944) 和[构建记录](https://github.com/Sophiellea/Kernel-Action/actions/runs/50632497872/artifacts/17369152575)。17 项 manifest、配置、8,968 条模块符号表与原纯 ACK CFS 一致。STG 与 ACK 参考逐字节相同，五种 ABI 差异报告为空。单核和四核各完成 128 轮跨进程变权和亲和性更新，分别观察到 32 和 50 次延迟睡眠。Image SHA-256 为 `732ca2a3109843de0d126431deb315f16b79cc2cfbf6c154c3adeaa6db728aa4`。这份纯 ACK Image 没有装载设备厂商模块，不能用来代替 SUSFS 集成包。

[四核 QEMU 选取对照](https://github.com/Sophiellea/Kernel-Action/actions/runs/50632371238)使用单独的[观察代码](https://github.com/Sophiellea/Kernel-Action/tree/2cb5337cdbc1da189a26d392f6969638f614a07f/ci/drain-observer)，在同一 CPU 上让两个 fair 内核线程先后阻塞，走真实的 CPU stopper。旧版仅测试选择结果，不会对 idle 调用出队。新版仅在选定 stopper 前后和回调入口记录计数。对照固定为 `d2de238` 与 `ff15bcb`。最终版 `cf91700` 仅在强制迁移路径去掉一次重复的时钟更新。观察器没有编入最终候选。

| 四核 QEMU 观察 | 符合触发条件 | 延迟叶子数 | stopper 运行前已清理 | 进入回调时只剩 stopper | 选取次数 | 返回 idle |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [旧版 0004](https://github.com/Sophiellea/Kernel-Action/actions/runs/50632371238/artifacts/17370000342) | 1 | 1 | 0 | 0 | 1 | 1 |
| [加入 0005](https://github.com/Sophiellea/Kernel-Action/actions/runs/50632371238/artifacts/17369835333) | 1 | 1 | 1 | 1 | 0 | 0 |

两组均第一次尝试就命中，对照的 STG、模块符号表及 manifest 与最终纯 ACK 构建一致。新版在排空回调开始时只剩 stopper，依照计数不再需要选择任务。**对照证明旧版存在返回 idle 的路径，也证明候选改动覆盖了这一场景。** 每组只有一次命中，未运行手机的 WALT 二进制，未尝试摘走 idle，不能从中推出实机已经稳定或断言必然由这一场景引起。

两组串口和先前的纯 ACK CFS 一样，仍有内核 X.509 证书列表解析提示。这里没有验证真实 ROM 的证书与模块配套。

## 最终 0005 的早醒、亲和性与排空回归

[OgayCn 已核对 boot 3902–3904](https://github.com/OgayCn/Kernel-Action/issues/3#issuecomment-7888471899)，三份原始记录均未保留 WALT-BUG 和队列转储。3883–3886 的双出队属于旧版本。现有资料无法确定这次的被摘任务，无需重复检查上述日志。

[独立诊断构建 50637143799](https://github.com/Sophiellea/Kernel-Action/actions/runs/50637143799)对最终候选 `cf91700` 应用[观察代码](https://github.com/Sophiellea/Kernel-Action/tree/73037a0ea539a878ea66963f90fb3888ce621223/ci/mixed-observer)，在四核 QEMU 中独立启动三次。[串口及构建记录](https://github.com/Sophiellea/Kernel-Action/actions/runs/50637143799/artifacts/17371920928)中的事件数如下。

| 启动 | stopper 回调 | 实际早醒 | 延迟改亲和性 | 排空时清理 A | 同时清理 A、B | 清理 A 后仅余 stopper | 用户态迁核成功 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 96 | 24 | 24 | 48 | 24 | 48 | 144 |
| 2 | 96 | 23 | 24 | 47 | 24 | 47 | 144 |
| 3 | 96 | 23 | 24 | 47 | 23 | 46 | 144 |
| 合计 | 288 | 70 | 72 | 142 | 71 | 141 | 432 |

每轮由同一 CPU 的两个 fair 线程 A、B 配合。A 先阻塞，B 分别触发早醒、改 A 的单核亲和性或直接排队 stopper 后阻塞。测试只在 A 的实际内核路径留下相符标记时计数。72 次改亲和性后 A 均在目标核恢复。4 轮未命中指定延迟路径，保留在总轮次内。双清理和仅余 stopper 分别是 142 次清理 A 的子集，至少 70 轮两者同时成立。有 1 次清理 A 后未同时满足仅余 stopper 的全部判据，未触发队列检查错误。

每次启动还执行 12 个工作进程、128 次跨进程变权和亲和性更新，以及三路各 48 轮 futex 与迁核压力。432 次目标核核对全部通过，实际唤起 418 次 futex 等待者。全系统观察到 4,703 次切出后仍保留的睡眠样本，队列成员不符、重复通知、出入队 CPU 不一致、睡眠任务仍在迁移候选链表、私有链表检查异常五项计数均为 0。全系统计数覆盖内核线程和用户负载，不能单独算到 futex 工作者名下。

[无延迟组 50637321803](https://github.com/Sophiellea/Kernel-Action/actions/runs/50637321803)使用 `a733bd4`，与 `cf91700` 的调度补丁及应用脚本相同。重放五份补丁后，诊断增量只把 `EEVDF_DELAY_DEQUEUE` 从 1 改为 0。该组通过严格 KMI、ABI、单核与四核 QEMU。两次均读取到 `eevdf-nodefer`，各 128 轮采样的延迟数均为 0。未插桩的完整组相应为 32 和 50。无延迟组 [Image](https://github.com/Sophiellea/Kernel-Action/actions/runs/50637321803/artifacts/17371254915) 的 SHA-256 为 `56525bba52a427e89ce5e8eb8e6a8bf696c7371cfbda9ba4e8c899070dd2ee93`。

已对比 CFS、完整组、无延迟组及独立观察组的 17 项 manifest、8,968 条模块符号记录与 ABI STG，均逐字节一致。STG 也与固定 ACK 基准一致。三个无观察代码的组配置相同，各有五项空差异报告。观察组通过 ABI 构建目标，归档中缺少五项差异报告，已[修正后续上传路径](https://github.com/Sophiellea/Kernel-Action/commit/edbcfa9db67d72d4cd2bd1616362ac2139b29027)。观察组没有上传内核镜像。

这些测试验证 ACK 调度队列和回调的一致性，未加载实机 WALT 模块，也未测量其累计负载。早醒会走 `ttwu_runnable()` 快速路径，队列成员关系配对通过仍不足以验证[厂商的唤醒统计](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/317e609aa4fb956c3aff565b62215e5a8041ca0c/kernel/sched/walt/walt.c#L5096-L5115)。该回调会自行获取 rq 锁，不应在持有同一锁时补调。未据此更改候选补丁。

## 同配置实机对照

[上游测试分支的应用脚本](https://github.com/OgayCn/Kernel-Action/blob/0db190e7d8f7af0ea3a527e013514e6a5c84c299/patches/eevdf/apply.sh#L8-L12)会拒绝非 `9025edaf034ac0f9dd9423455934c31b101e807a` 的 ACK HEAD。此次成功运行已通过该检查。现有记录不能证明 Kleaf 和外部补丁层完全一致。内核版本里的 `ge703eb7d7f42` 也不能作为源码提交号使用。

建议由上游在同一份叠加完其他补丁、尚未应用 EEVDF 的源码快照上，固定 manifest、Kleaf、额外组件 revision 和配置。每组从干净工作树开始，保持相同设备、系统、模块集、刷入和恢复方式。请勿把普通版纯 ACK 的结果填入 SUSFS 对照组。

| 次序 | 同配置组别 | 构建方式 | `/proc/self/sched` |
| --- | --- | --- | --- |
| 1 | CFS | 跳过 EEVDF 应用步骤 | 无 `eevdf.*` 字段 |
| 2 | EEVDF 无延迟出队 | 从本目录复制完整系列和 `diagnostic/disable-delay.patch`，以 `eevdf-nodefer` 调用 `apply.sh` | `eevdf.delay_dequeue=0` |
| 3 | EEVDF 延迟出队 | 同一系列以 `eevdf` 调用 `apply.sh` | `eevdf.delay_dequeue=1` |

请一并更新 `apply.sh` 和 `0001` 到 `0005`。在 `0004` 的旧树上不要重放整个系列。单个实体的 `eevdf.delayed=0` 仅表示采样时未延迟。新的 `0005` 仍需实机验证，禁止把测试观察代码用于手机。

- 每组建议至少 3 次独立启动，每次观察 15 分钟以上以覆盖已见时间窗。核对进入桌面、音频播放、轻负载、熄屏与唤醒。出现 panic 立即回退，勿为复现重复刷已知故障包。
- 若 CFS 同样崩溃，优先核查共同补丁层和厂商模块。若 CFS 通过而无延迟组崩溃，应先看 EEVDF 的共同路径。若前两组通过而延迟组仍失败，优先检查延迟出队、早醒和核心排空。
- 请仅回传脱敏摘要，包括测试组、构建号、内核和模块版本、启动时长、开机及出声结果。若还有崩溃，请查对应 boot index 的 `last_kmsg` 前后是否有 `WALT-BUG` 或 `WALT RQ DUMP`，报告被摘任务是否 PID 0、CPU 归属、`ds/cra` 和 `pds/pds_sum`。无需上传完整诊断文件。
- 设备文字记录与 md_history 的 ROM 标识不完全一致。复测时请分别记录 `ro.build.version.release`、`ro.build.version.sdk`、`ro.build.version.incremental` 和 `uname -r`，勿用 GKI 的 android14 后缀推断系统大版本。
