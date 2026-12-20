# Android 14 GKI 6.1.195 调度器实验

第一阶段只验证 EEVDF 和延迟出队。实验范围为 arm64、KMI 11，尚需通过构建、ABI 差异、厂商模块、开机和基本负载检查。不要将未验收的镜像作为日常内核或发布版本。

## 输入和代码来源

- [ACK 6.1.195](https://android.googlesource.com/kernel/common/+/9025edaf034ac0f9dd9423455934c31b101e807a/) 与 [Kleaf](https://android.googlesource.com/kernel/build/+/8d85f3153a14cf38afdec1fc6346eb3dc0a34aea/) 固定到完整提交。其余 manifest 项以每次 Actions 输出的 `manifest.xml` 为准。比较两次结果前先检查实际版本、配置和编译器一致。
- 调度算法及注释改编自 Linux stable [v6.12.37 fair.c](https://github.com/gregkh/linux/blob/fbad404f04d758c52bae79ca20d0e7fe5fef91d3/kernel/sched/fair.c)、[core.c](https://github.com/gregkh/linux/blob/fbad404f04d758c52bae79ca20d0e7fe5fef91d3/kernel/sched/core.c) 和 [sched.h](https://github.com/gregkh/linux/blob/fbad404f04d758c52bae79ca20d0e7fe5fef91d3/kernel/sched/sched.h)，沿用各原始文件的 GPL-2.0 许可及版权。选择该参照是为后续独立评审 7.0.3 预留兼容边界。
- 单指针布置参考 [Bouteillepleine 的 Android 6.1 补丁](https://github.com/Bouteillepleine/kernel_patches/blob/fb9dd58f79158d977b16a6795fd5e7ca6f0b3edb/experimental/bore_6.1.patch)。本阶段没有引入 BORE 算法、futex 变更或运行时开关。

## Actions 验证

在普通版工作流选择本次评审分支，通过 `workflow_dispatch` 手动运行。每组先跑 CFS，再以同一参数跑 EEVDF。两种镜像相互独立，回退需要切回已验证的镜像。

| ack_only | scheduler | 构建内容 | 成功时的测试产物 |
| --- | --- | --- | --- |
| true | cfs | 纯 ACK 对照 | Image |
| true | eevdf | 纯 ACK + 本目录的三个增量 | Image |
| false | cfs | 普通版及原私库补丁，对照 | AnyKernel3 |
| false | eevdf | 普通版及原私库补丁，再加本目录的三个增量 | AnyKernel3 |

普通版使用原有的私库获取方式。请上游在审查后用可信分支运行，不向外部 fork 提供密钥。两组均停用 BBRv3 和 Re-Kernel，不自动发布。SUSFS 工作流不在本次范围。

`apply.sh` 按以下顺序处理当前运行提交中的文件，每个增量都对前一步的结果执行 `git apply --check --whitespace=error-all`。允许单纯的行号偏移。上下文不一致时停止，不使用 fuzz。若上游依赖也改动同一文件，请在叠加后重建冲突的 hunk，再验证整个序列。

1. `0001` 用 `sched_entity` 第一个 KABI 预留槽保存私有状态指针。原字段声明保持为 `u64`，内部读写函数处理指针转换，构建时断言指针宽度和槽位偏移。此槽必须由该实验独占，升级 ACK 或增加其他补丁时要重新核对。在 `sched_fork` 前分配，失败回滚。初始任务静态持有，组实体连同统计信息分配。根队列使用每 CPU 数据，子队列独立分配扩展。
2. `0002` 实现加权虚拟时间、资格、截止期增强红黑树、lag、变权、放置、时间片保护、组片长传播、抢占和调度选择。保留 6.1 的用户态调度属性接口，未引入 fair 自定义时间片。保留原调度特性数组布局，实验策略固定启用。
3. `0003` 将逻辑睡眠与最终出队分开，处理提前唤醒、层级延迟、限流、迁移、策略切换、PSI、PELT、uclamp 和 I/O 记账。`h_nr_running` 表示仍在队列中的任务数，`h_nr_runnable` 表示可运行数。保留 6.1 调度类回调签名，过滤延迟或无资格的厂商候选。

## 验收记录

- [ ] 两种调度器均执行 `//common:kernel_aarch64_abi_dist`，核对实际配置、严格符号检查标记、ABI 差异报告、模块 CRC 和镜像摘要。单凭补丁应用成功或产出 Image 不足以通过。比较时分别保存纯 ACK 与普通版的结果，若普通版对照失败，应先隔离其差异。
- [ ] 确认设备、内核代次、页大小、模块和恢复镜像匹配，具备可靠回退途径后安排冷启动、重启和待机唤醒。核对厂商模块是否加载，排查 Oops、RCU stall、hung task、符号 CRC 和调度器告警。
- [ ] 同核相同及不同 nice 的 CPU 压力、短睡与跨核唤醒、PI、迁组、限流和解除限流、冻结解冻、CPU 热插拔。比较负载份额、最长等待和交互延迟。检查延迟任务从未被执行、早醒没有重复入队、队列可排空。
- [ ] 记录厂商选人 hook 的候选与最终任务、组层级和所在 CPU，核对同步唤醒、IOWAIT、PSI、PELT、util_est、uclamp 与调频。启用相应调试接口时可观察 `eevdf.deadline`、`eevdf.slice`、`eevdf.delayed` 和 `h_nr_runnable`。
- [ ] 测试触控、显示、存储、网络、USB、音频、相机及日常前后台切换。登记设备、ROM、启动镜像摘要和对照结果。

只有第一阶段验收完成后，才另行评审 BORE。详细测试项见 [Issue #1](https://github.com/OgayCn/Kernel-Action/issues/1)，其中工作流和补丁来源以[后续回复](https://github.com/OgayCn/Kernel-Action/issues/1#issuecomment-7883836440)为准。
