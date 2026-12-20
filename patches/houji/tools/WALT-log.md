# 小米 14 · 确认 WALT 排空时被摘除的任务

[Issue #3](https://github.com/OgayCn/Kernel-Action/issues/3) 的摘录确认 `drain_rq_cpu_stop` 在出队路径进入了 `fixup_cumulative_runnable_avg`。其中的 `migration/5` 是正在执行排空的线程。**仅凭调用栈无法识别传给出队回调的任务。** 如果还保留已有的 `last_kmsg`，可以先在本地检查，无需再次启动曾崩溃的包。

## 离线提取

将 [extract-walt.py](extract-walt.py) 放到电脑上，对一次启动的纯文本记录运行下列命令。支持 Python 3.8 及以上版本，只使用标准库，支持 UTF-8 或带 BOM 的 UTF-16。脚本不连接手机，不联网，不写入源文件。

```sh
python extract-walt.py "last_kmsg" > walt-summary.json
```

输出只包含有限的计数、CPU 编号、是否为 PID 0 以及负载数值。请先在本地检查，只分享相关告警的摘要，保留原始日志和设备信息。`alerts` 最多保留 32 条。单行超过 65,536 字符时跳过并放弃当前关联。

- `drain_stack_seen` 标明同一调用栈是否按顺序包含累计统计、厂商出队、`deactivate_task` 与排空回调。它和 `walt_bug_sites` 是全文标记，不能把所有告警归到同一次崩溃。
- `target_pid_zero` 的值为 `true`、`false` 或 `null`。缺少可靠的任务记录时保留 `null`。CPU 归属告警本身明确写出 PID 时，脚本可以直接判断是否为 0。
- 依据[小米公开的 WALT_BUG](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/317e609aa4fb956c3aff565b62215e5a8041ca0c/kernel/sched/walt/walt.h#L1214-L1225)，先打印[出错任务](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/317e609aa4fb956c3aff565b62215e5a8041ca0c/kernel/sched/walt/walt.c#L198-L221)，随后才进入[全核转储](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/317e609aa4fb956c3aff565b62215e5a8041ca0c/kernel/sched/walt/walt.c#L249-L308)。脚本只取 `WALT-BUG` 与 `WALT RQ DUMP START` 之间唯一一对 `Task` 和 `task_thread_info(p)->cpu`，要求来源标记一致，间距至多 128 行，有时间戳时至多 2 秒。START 后的 `Task` 描述每个 CPU 当时的当前任务，其中出现 PID 0 很常见。
- 日志缺行、另一版打印格式、告警关闭或多次启动混杂均会影响识别。`alerts: []` 只说明没有匹配到足够信息。可用 [test-walt.py](test-walt.py) 跑合成样例，测试不使用设备日志。

## 如何判读

| 摘要字段 | 判断及后续 |
| --- | --- |
| `kind=ds`、`ds > cra`、目标 PID 为 0，任务 CPU 与排空核一致 | 支持误摘 idle 导致累计需求不够扣减的解释。再核对该次构建有无 0005。 |
| 目标 PID 非 0 | 该条记录不支持误摘 idle。检查固定线程、无法迁移的普通任务及队列成员的记账顺序。 |
| `kind=pds` 且 `pds > pds_sum` | 优先查预测需求的更新与归属。参考源码中 idle 的初始预测需求为 0。 |
| `kind=wrong_rq` | 核对任务所属 CPU 和被操作的运行队列。`reporting_cpu` 是执行检查的 CPU。 |
| 目标 PID 或任务 CPU 未知 | 暂不归因。记录同一快照的 CFS、无延迟 EEVDF、完整 EEVDF 结果，参见[对照说明](../../eevdf/WALT-drain.md)。 |

### 为什么 idle 也可能有非零需求

小米 14 / 14 Pro 的 [Android U 参考实现](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/commit/317e609aa4fb956c3aff565b62215e5a8041ca0c)会[逐核初始化 idle](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/317e609aa4fb956c3aff565b62215e5a8041ca0c/kernel/sched/walt/walt.c#L5375-L5390)。CPU 0 初始化队列时[计算默认负载](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/317e609aa4fb956c3aff565b62215e5a8041ca0c/kernel/sched/walt/walt.c#L4709-L4741)，之后初始化的 CPU 5 可以取得这个值。这里不能把 CPU 0 的初始顺序直接套到 CPU 5 上。

按 [20 ms 窗口](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/317e609aa4fb956c3aff565b62215e5a8041ca0c/kernel/sched/walt/walt.c#L68)、[默认 15%](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/317e609aa4fb956c3aff565b62215e5a8041ca0c/kernel/sched/walt/walt.c#L186-L187)、[容量位移 10](https://android.googlesource.com/kernel/common/+/9025edaf034ac0f9dd9423455934c31b101e807a/include/linux/sched.h#405) 且没有单独覆盖初值计算，[整数换算](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/317e609aa4fb956c3aff565b62215e5a8041ca0c/kernel/sched/walt/walt.h#L987-L995)得到 `ds = 3,000,000 // 19,531 = 153`。[初始 pds 为 0](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/317e609aa4fb956c3aff565b62215e5a8041ca0c/kernel/sched/walt/walt.c#L2478-L2488)，[预测更新](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/317e609aa4fb956c3aff565b62215e5a8041ca0c/kernel/sched/walt/walt.c#L1354-L1362)和[历史更新](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/317e609aa4fb956c3aff565b62215e5a8041ca0c/kernel/sched/walt/walt.c#L2061-L2076)都跳过 idle。

因此在上述条件下，即使选到了 idle，也要出队时 `cra < 153` 才符合[累计需求不足的检查](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/317e609aa4fb956c3aff565b62215e5a8041ca0c/kernel/sched/walt/walt.c#L313-L346)。**153 是源码推算值，实机值未知。** `wts->demand` 和 `wrq->curr_runnable_sum` 不能直接代替告警里的 `ds` 和 `cra`。[出队回调](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/317e609aa4fb956c3aff565b62215e5a8041ca0c/kernel/sched/walt/walt.c#L5019-L5048)在累计扣减前已写回 `prev_on_rq` 与 `prev_on_rq_cpu`，事后看到 2 和 -1 也不能据此断言连续出队。设备模块与该公开版本未确认完全一致。
