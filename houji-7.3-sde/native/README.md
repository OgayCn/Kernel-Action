# Android 图形客户端启动前的 N3 显示交接试验

从 B33 开始在联合 DISPLAY-DIAG 中按键后试用。此目录的脚本没有装入 Android 启动包。独立点屏模式保持原来的交接路径。

目标是在系统合成器第一次打开 DRM 前，完成一次从上游 msm 到高通 msm_drm 的交接。脚本本身不打开显卡、不占用 DRM master，也不运行翻页程序。返回成功仅表明主卡已绑定、DSI 已连接且能枚举目标模式。验证实际出图仍需看到正常图形客户端成功提交、完成并在内屏持续显示。

## 引导前提与失败处理

- 使用由同一次构建产生、已核对内存保留区和节点引用的 N3 RGB 组合树。按 Android 的路径约定将 `/soc@0` 改名为 `/soc`。本阶段要求系统已完成正常启动检查，已挂载 devtmpfs、sysfs，并已准备好 BusyBox、上游文字界面和同版本显示模块。
- 确认没有其他显示客户端或并发加载程序。先核对设备树和直连的上游主卡，再解绑帧缓冲控制台与 MDSS，等待旧主卡消失。加载一次 SDE 后，按实际绑定路径检查主卡编号、设备号、DSI 状态和 `1200x2670x120cmd` 模式。主卡允许复用旧编号。
- 脚本作为独立的 `/bin/sh` 子进程运行，标准错误写入引导日志。任何失败、超时或重复调用都应终止本次原生显示尝试。不得在同次引导中重绑、卸载重试，或在设备重建后再次调用。超时只限制父进程的等待时间，内核里的阻塞任务仍可能存在。
- 后续还需独立验证正常图形固件供应、KGSL 就绪、Android 首次设备枚举、缓冲分配、合成器的属性协商和持续提交。当前回放没有覆盖这些部分。

## 回放方法

在构建产物目录中使用 `houji-kernel` 和 `houji-initramfs` 的解压结果。示例命令从仓库根目录执行。

```sh
python3 -B houji-7.3-sde/native/test-handoff.py --kernel in/Image \
  --ramdisk in/initramfs.cpio.gz --dtb in/ci-only/native-rgb.dtb
```

测试从组合树读取本次编译的属性和 phandle，并使用本次编译的 ARM64 内核与 BusyBox。在独立的临时内存文件系统中模拟设备状态、绑定切换与模块加载。72 组场景覆盖错误卡号、残留节点、缺失的连接器、过期的模式列表和七个阶段的超时。每组都另测重复调用。测试设备树和回放程序均不进入 AK3。

## 系统侧图形设备就绪检查

`graphics-ready.sh` 是正在离线验证的第二阶段原型，当前没有装入任何刷机包。它要求 SDE 已经完成交接，Android 的设备目录、系统固件分区和 ueventd 已经可用，图形客户端尚未启动。调用者需保证在同一系统挂载环境中运行，串行安排固件目录和模块装载，并等脚本成功后再启动图形服务。当前未确认真机满足这一顺序。

1. 先复核 N3 所在机型和 SM8650 GPU、GMU 的组合，确认上游 GPU 已禁用。内屏所属主卡须为 `msm_drm`，且能枚举目标模式。根据 sysfs 中的设备号再次核对当前系统中的 DRM 和 `qcom,system` 堆。只为缺失节点等待，已存在的错误节点直接失败。
2. 如果系统早已指定固件搜索目录，就地验证三份固件，任何缺件或版本不符都停止，不覆盖原值。只有原值为空时，才按安装程序的目录顺序从机身读取 SQE、GMU 和 ZAP，复制到本次启动的临时目录，按同版本 `gpudiag/fw.sha256` 整体验证后设置搜索路径。这个路径对系统的固件加载器生效，因此必须由启动流程协调，保持到正常客户端实际使用，不能覆盖其他设备的配置。脚本不提取或上传机主文件。
3. 同次构建的 `msm_kgsl.ko` 只加载一次。重新核对 GPU 类设备所属平台、设备树和驱动，核对 GMU 节点，确认内屏仍在同一张卡、堆和固件仍就绪。失败时停止本轮，不卸载重试、不切回截图显示。

`REGISTERED` 表示设备已注册。脚本没有打开 KGSL 或 DRM，也不检查应用内容。驱动首次正常打开、实际固件加载、系统合成、屏幕是否有图像仍要单独验证。

```sh
python3 -B houji-7.3-sde/native/test-graphics-ready.py --kernel in/Image \
  --cpu max --ramdisk in/initramfs.cpio.gz --dtb in/ci-only/native-rgb.dtb
```

74 个场景使用合成字节和模拟节点，覆盖两种设备号顺序、节点晚到、固件来源冲突、重复或缺失的清单项、设备与主卡重建、错误绑定及五个阶段的超时。每组额外核对重复调用被拒。CI 只验证脚本和控制流程，不交付任何厂商固件。

## 合成器未请求翻页事件时的独立观测

系统客户端可能只用私有围栏。显示诊断程序仍需逐帧核对事件和时间戳。本节只分析未请求这些事件时的一段计数变化。脚本未接入系统启动，尚无真机结果。

- 需要同一张主卡下的 N3 单路 DSI、已就绪的合成器、BusyBox 以及当前环境已可读的调试节点。缺少条件时跳过观测。无需调整挂载或权限。
- 补丁 0022 提供 `encoderE/cmd_progress`。按实际路由获得写指针和提交完成中断的索引，与 `debug/core_irq` 的分发次数分开统计。等待超时后从锁存位补调回调、自动刷新和调度器空闲完成均单列。
- 补丁 0023 提供 `crtcC/cmd_timelines`。先确认只有一条 DSI 连接器绑定，再分别在各时间线的锁内拷贝提交、完成、错误和重置次数。只读汇总，无需读平面、客户名称、输入围栏列表或图像。
- 在一次独立观测中用 `/bin/sh sample-progress.sh` 取两组样本，间隔约两秒。每组要求连续两次读取一致。脚本不打开显卡。输出仅限两行数值。调用方须等退出后再使用完整标准输出，非零退出（含超时 124）时全部丢弃。不得拼接两次输出。
- 在主机运行 `python3 -B check-progress.py progress.txt`。只有两端均无待完成项、无观测到的路由变化、各类计数的合理增量完全一致、期间无错误或补完成且至少提交两次，才标记 `matching_progress_with_irqs`。在第一份快照之前的异常另列。仅一次匹配、静止、读数不稳定或缺失，均需保留原判定。

计数器不能关联单帧，短暂断开又恢复可能发生在采样之间。即使各项增长一致，仍需结合机主观察判断画面是否持续更新。缓冲对象变化也不能证明像素内容改变。

```sh
python3 -B houji-7.3-sde/native/test-progress.py
python3 -B houji-7.3-sde/native/test-sample-progress.py --kernel in/Image \
  --ramdisk in/initramfs.cpio.gz --dtb in/ci-only/native-rgb.dtb
```

## 原厂 init 前的准备与回放

本分支只生成验证产物。未生成真机测试包。内核补丁队列不再应用 0081、0082，保留正常的 SELinux 和重启行为。

- 用 `guard-storage.sh` 在交接前检查 UFS 主控、设备号、4 KiB 逻辑块、分区边界和两个不重叠的区间。要求已经启用内存写入层，且两个区间经内核回读确认后，才分别检查开头、内部、尾端是否全零。样本不落盘。任何错误都应停在交接前。同一启动不重复登记。此检查不能代替写保护，也不能证明所有实机存储路径均已验证。
- 首阶段检查基于 7.3.6 最终配置、模块依赖和导入符号。从同一归档选出 zsmalloc 和 zram，按内核版本生成 Android 的普通启动目录。ARM64 回放实际加载这两件模块，只核对设备注册，未启用交换空间。没有运行 Android 的 init，也没有测试恢复模式。
- 早期模式 `graphics-ready.sh --before-init` 只在临时 devtmpfs 检查显示、堆、GPU 和 GMU 注册。不会访问 vendor、复制固件、设置全局搜索路径、打开显卡或启动图形服务。下一步需由原厂 init、ueventd 和首个正常客户端完成冷枚举与按需固件加载。晚期模式的固件试验单独保留，两种模式不可在同次启动串联。
- `observe.sh` 和 `touch-passive.sh` 仅输出固定枚举，无法读取记为 unknown。没有打开输入设备、采集触点、请求手势或操作屏幕。显示计数的独立变化不能证明画面正确。

```sh
mkdir -p modules
tar --zstd -xf in/modules.tar.zst -C modules
python3 -B houji-7.3-sde/native/test-first-stage.py --kernel in/Image \
  --module-tree modules --ramdisk in/initramfs.cpio.gz
python3 -B houji-7.3-sde/native/test-storage.py --kernel in/Image --ramdisk in/initramfs.cpio.gz
python3 -B houji-7.3-sde/native/test-observe.py --kernel in/Image \
  --cpu max --ramdisk in/initramfs.cpio.gz --dtb in/ci-only/native-rgb.dtb
```

## 从临时 PID 1 交还给原厂 init

`start.c` 只负责一次尝试。它临时挂载设备、proc、sysfs 和只读 pstore。在子进程完成板型与引导条件检查后，要求本次开机单独按下并松开音量上键。已经按住的键要先松开，丢失或截断的事件不能确认。过去的内核崩溃、上次尝试的标记、无人确认、数据保护或图形注册失败均停止。未清空任何旧记录。保守停止也可能由更早的故障记录引起。

仅当准备成功、子进程全部退出、临时挂载都能正常卸载时才执行原有的 `/init`。准备程序不会在 Android 里驻留。启动失败时的状态盘仅含固定枚举，表明某个阶段在记录中出现过。旧记录可能丢失、来自更早的启动或只记录了一次失败的服务请求。真机 USB 枚举、进入 Android 之后的模块装载与实际出图仍需验证。

- `test-start.py` 在无盘 ARM64 客体里运行实际 PID 1，模拟设备、启动参数、按键和图形驱动，并用测试程序接收交接。不能据此认定 HyperOS 已启动。
- `test-report.py` 测试临时 FAT 文件系统、只读挂载回读及内核的 USB mass storage 配置。它不绑定真实控制器。
- `fragment.py` 只组合开源的普通启动部分。原有 init、挂载表、启动参数、专有文件和测试夹具不属于此片段。单独使用不能引导系统。全量任务还会拒绝带历史调试开关的内核。

快速任务复用固定构建编号的内核与 BusyBox。它不会发布任何产物。输入过期时，需更新快速任务中的两处版本引用并重新核对归档。

```sh
bash houji-7.3-sde/native/ci.sh in replay
```
