# Android 14 GKI 6.1.195 调度器实验

第一阶段的 0001–0005 已随 [#4](https://github.com/OgayCn/Kernel-Action/pull/4) 合入。小米 14 在本轮 SUSFS 基础负载下[已确认解决 WALT 重启](https://github.com/OgayCn/Kernel-Action/issues/3#issuecomment-7900190379)。普通版的音频问题见 [#2](https://github.com/OgayCn/Kernel-Action/pull/2)。下文保留第一阶段实验分支和对照记录。

[第二阶段固定启用 BORE 7.0.3](bore703/README.md) 只在显式选择 `bore703` 时额外应用 0006。原有 `eevdf`、`eevdf-nodefer` 和 CFS 仍为对照。当前 SUSFS 组合的完整 KMI/ABI 检查留到最终验收。实验镜像仅用于验证。

## 输入和代码来源

- [ACK 6.1.195](https://android.googlesource.com/kernel/common/+/9025edaf034ac0f9dd9423455934c31b101e807a/) 与 [Kleaf](https://android.googlesource.com/kernel/build/+/8d85f3153a14cf38afdec1fc6346eb3dc0a34aea/) 固定到完整提交。其余 manifest 项以每次 Actions 输出的 `manifest.xml` 为准。比较两次结果前先检查实际版本、配置和编译器一致。
- 调度算法及注释改编自 Linux stable [v6.12.37 fair.c](https://github.com/gregkh/linux/blob/fbad404f04d758c52bae79ca20d0e7fe5fef91d3/kernel/sched/fair.c)、[core.c](https://github.com/gregkh/linux/blob/fbad404f04d758c52bae79ca20d0e7fe5fef91d3/kernel/sched/core.c) 和 [sched.h](https://github.com/gregkh/linux/blob/fbad404f04d758c52bae79ca20d0e7fe5fef91d3/kernel/sched/sched.h)，沿用各原始文件的 GPL-2.0 许可及版权。选择该参照是为后续独立评审 7.0.3 预留兼容边界。
- 单指针布置参考 [Bouteillepleine 的 Android 6.1 补丁](https://github.com/Bouteillepleine/kernel_patches/blob/fb9dd58f79158d977b16a6795fd5e7ca6f0b3edb/experimental/bore_6.1.patch)。本阶段没有引入 BORE 算法、futex 变更或运行时开关。

## Actions 验证

在普通版工作流选择本次评审分支，通过 `workflow_dispatch` 手动运行。下表默认 `kernel_patch_only=false`。对照与实验镜像使用相同参数单独构建。回退需要切回已验证的镜像。

| ack_only | scheduler | 构建内容 | 成功时的测试产物 |
| --- | --- | --- | --- |
| true | cfs | 纯 ACK 对照 | Image |
| true | eevdf | 纯 ACK + 本目录的五个增量 | Image |
| true | eevdf-nodefer | 与 EEVDF 同源，编译时关闭任务和组的延迟出队 | Image |
| false | cfs | 普通版及原私库补丁，对照 | AnyKernel3 |
| false | eevdf | 普通版及原私库补丁，再加本目录的五个增量 | AnyKernel3 |
| false | eevdf-nodefer | 普通版与原私库补丁，叠加关闭延迟出队的 EEVDF | AnyKernel3 |

### 只叠加 Kernel-Patch 的对照

[小米 14 的带补丁实测](https://github.com/OgayCn/Kernel-Action/issues/1#issuecomment-7886447515)与[纯 ACK 对照](https://github.com/OgayCn/Kernel-Action/issues/1#issuecomment-7885407810)均停在第二屏。带补丁的两版都出现音频机器驱动探测失败。先完成 [houji CFS 配置对照及音频诊断](../houji/README.md)，在 CFS 能完整启动并出声前暂停 EEVDF 复测。

在含有[设备补丁快照](../kernel-patch/README.md)的分支设置 `ack_only=false` 和 `kernel_patch_only=true`。默认 `houji_cfs=baseline` 时分别选择 `scheduler=cfs` 与 `scheduler=eevdf`。如仅后者失败，再选择 `eevdf-nodefer`。两个布尔选项同时开启时，工作流在下载依赖前停止。

该模式从运行提交的 `patches/kernel-patch/` 检出并核对 20 个文件，无需私库权限。仅应用普通版的八份 Kernel-Patch 补丁及所选调度器。默认保持 ACK 的最终配置。所有对照均保留严格 ABI 检查，不运行 BakaSU、BBG 或自定义版本步骤。针对固定 ACK 中 `__pi_clear_page` 使用的宏，在临时副本修正补丁上下文后逐份严格应用。检查 `checks/inputs.txt` 中两次的 `kernel_patch_revision`（设备补丁目录的 Git 树哈希）和 `kernel_patch_count`，修订不同时需先对齐输入。QEMU 启动通过后提供原始 Image 和 AnyKernel3。使用同一打包方式与启动组件作对照，勿将 Image 当作完整 boot 分区镜像。

普通版使用原有的私库获取方式。请上游在审查后用可信分支运行，不向外部 fork 提供密钥。两组均停用 BBRv3 和 Re-Kernel，不自动发布。SUSFS 工作流不在本次范围。

`apply.sh` 按以下顺序处理当前运行提交中的文件，每个增量都对前一步的结果执行 `git apply --check --whitespace=error-all`。允许单纯的行号偏移。上下文不一致时停止，不使用 fuzz。若上游依赖也改动同一文件，请在叠加后重建冲突的 hunk，再验证整个序列。

1. `0001` 用 `sched_entity` 第一个 KABI 预留槽保存私有状态指针。原字段声明保持为 `u64`，内部读写函数处理指针转换，构建时断言指针宽度和槽位偏移。此槽必须由该实验独占，升级 ACK 或增加其他补丁时要重新核对。在 `sched_fork` 前分配，失败回滚。初始任务静态持有，组实体连同统计信息分配。根队列使用每 CPU 数据，子队列独立分配扩展。
2. `0002` 实现加权虚拟时间、资格、截止期增强红黑树、lag、变权、放置、时间片保护、组片长传播、抢占和调度选择。保留 6.1 的用户态调度属性接口，未引入 fair 自定义时间片。保留原调度特性数组布局，实验策略固定启用。
3. `0003` 将逻辑睡眠与最终出队分开，处理提前唤醒、层级延迟、限流、迁移、策略切换、PSI、PELT、uclamp 和 I/O 记账。`h_nr_running` 表示仍在队列中的任务数，`h_nr_runnable` 表示可运行数。保留 6.1 调度类回调签名，过滤延迟或无资格的厂商候选。

4. `0004` 在持有 rq 锁时先判断当前任务能否延迟出队。立即睡眠沿用 6.1 的 `deactivate_task()` 顺序。仅在任务实际进入或离开队列时发送 Android 任务级回调。延迟期间保留 EEVDF 树中的实体，从 `rq->cfs_tasks` 迁核候选里移除。早醒恢复候选，最终出队不再恢复。迁核和 SAVE/RESTORE 仍按实际进出队列配对通知。
5. `0005` 在切换到 CPU stopper 前清理保留的睡眠任务，防止排空队列时在选择过程中失去最后一个候选。对正在睡眠的任务执行强制迁移时，先在源队列完成睡眠，由唤醒路径重新选核。参见[证据及限制](WALT-drain.md)。
6. 仅 `eevdf-nodefer` 额外应用 `diagnostic/disable-delay.patch`，只把 `EEVDF_DELAY_DEQUEUE` 从 1 改为 0。通过 `/proc/self/sched` 中的 `eevdf.delay_dequeue` 确认编译选项。`eevdf.delayed` 反映单个实体此刻的状态。诊断版通过也不能代替完整 EEVDF 验收。

## 启动回归与复测顺序

针对 [Issue #3](https://github.com/OgayCn/Kernel-Action/issues/3) 请按[相同集成条件复测](WALT-drain.md)，依次为 CFS、无延迟 EEVDF 和含 0005 的完整 EEVDF。以下普通版的启动说明对应 Issue #1。

[首次实机反馈](https://github.com/OgayCn/Kernel-Action/issues/1#issuecomment-7884855669)为首屏约 5–10 秒后重启，pstore 为空。旧实现会向模块报告睡眠任务已出队，同时仍让它处于 `on_rq` 状态。此时若变权、重设亲和性再早醒，模块可能看到两次连续出队和两次连续入队。小米公开的 [Android U 版 WALT 回调](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/317e609aa4fb956c3aff565b62215e5a8041ca0c/kernel/sched/walt/walt.c#L4945-L5049)会核对队列和 CPU，[负载均衡代码](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/317e609aa4fb956c3aff565b62215e5a8041ca0c/kernel/sched/walt/walt_lb.c#L316-L380)会直接遍历迁核候选。该公开版本用于判断接口预期。后续实机反馈已在旧版历史 kpanic 中确认 `WALT-BUG double dequeue`。未取得该 ROM 对应的 WALT 实现，仍需验证其他路径。

纯 ACK 通过 ABI 检查后，Actions 在单核和四核 arm64 QEMU 启动本次构建的 Image，核对 CPU 数、调度器类型及延迟出队配置。测试包含 12 个工作进程、CPU cgroup、迁核、变权、短睡、唤醒及 128 轮管道同步的跨进程 nice 和亲和性修改。串口输出保存在检查产物的 `checks/serial-*.log`。采样数可能为零，不能单凭循环次数推断覆盖了多少次延迟出队。QEMU 只运行最小用户态，未加载目标设备的厂商模块。

1. 保留可恢复的已知正常镜像。匹配相同基线、页大小和打包方式。记录 Image 与打包后 boot 的摘要，避免用版本字符串区分。
2. 小米 14 先验收 CFS 的声卡注册、策略服务、启动和实际播放，再将已验证的最小改动用于同配置 EEVDF。
3. 若只有 EEVDF 失败，再用相同补丁的 `eevdf-nodefer` 诊断。若仅完整版失败，重点检查延迟睡眠、早醒、WALT 的 MVP 选取、RT 返回和迁核。保存能获取的 pstore、启动原因和上一轮串口日志。pstore 为空本身不能证明早期 panic。
4. 两者能启动后继续下面的完整验收。普通版私库叠加需在上游单独验证。

## 验收记录

- [ ] 两种调度器均执行 `//common:kernel_aarch64_abi_dist`，核对实际配置、严格符号检查标记、ABI 差异报告、模块 CRC 和镜像摘要。单凭补丁应用成功或产出 Image 不足以通过。比较时分别保存纯 ACK 与普通版的结果，若普通版对照失败，应先隔离其差异。
- [ ] 确认设备、内核代次、页大小、模块和恢复镜像匹配，具备可靠回退途径后安排冷启动、重启和待机唤醒。核对厂商模块是否加载，排查 Oops、RCU stall、hung task、符号 CRC 和调度器告警。
- [ ] 同核相同及不同 nice 的 CPU 压力、短睡与跨核唤醒、PI、迁组、限流和解除限流、冻结解冻、CPU 热插拔。比较负载份额、最长等待和交互延迟。检查延迟任务从未被执行、早醒没有重复入队、队列可排空。
- [ ] 记录厂商选人 hook 的候选与最终任务、组层级和所在 CPU，核对同步唤醒、IOWAIT、PSI、PELT、util_est、uclamp 与调频。启用相应调试接口时可观察 `eevdf.deadline`、`eevdf.slice`、`eevdf.delayed` 和 `h_nr_runnable`。
- [ ] 测试触控、显示、存储、网络、USB、音频、相机及日常前后台切换。登记设备、ROM、启动镜像摘要和对照结果。

只有第一阶段验收完成后，才另行评审 BORE。详细测试项见 [Issue #1](https://github.com/OgayCn/Kernel-Action/issues/1)，其中工作流和补丁来源以[后续回复](https://github.com/OgayCn/Kernel-Action/issues/1#issuecomment-7883836440)为准。
