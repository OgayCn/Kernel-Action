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

## N3 模式名称和同步错误

0027 保留图层遍历中首个已经完成的生产者错误，并继续按同一截止时间等待其他图层。出错状态由已有的 fence_error_handle_flag 策略处理，默认关闭。等待中断后成功重试不会留下图层错误标记。测试提取实际函数，模拟生产者与时钟，未执行面板提交。

0028 只对公开驱动识别的 N3 命令模式补充名称和只读 mi_mode_info。参考 [小米显示接口定义](https://github.com/ninthcj/SM8650-houji/blob/8b3804eeb81ff9fb5e3ffe1d811d5f5088ae8ff1/techpacks-mm/src/display-drivers/include/uapi/display/drm/mi_disp.h) 与同版本 mi_sde_connector.c。保留原始 hskew、面板时序、首选项和所有 DCS 指令。从 DRM 保留的列表生成表。遇到未识别模式、名称冲突或创建失败，清除旧表并保留标准路径。127 是工厂测试编码，不应作为普通最低刷新率。

test-n3-modes.py 从编译的树读取时序，提取 DSI 转换、时序匹配、DRM 刷新率计算及属性替换函数。内存分配、对象登记和设备身份在主机模拟。每种组合检查 11 组模式各自回查、全部子集、未知编码和失败清理。未验证合成器读取、实际刷新率、切换或显示效果。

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
- `rm=registered` 要求 Gunyah 的 misc 类链接与虚拟设备一致且设备号格式正确。`aux=present` 还要核对 7.3.6 的 `gunyah_rsc_mgr.gh_rm_core.0` 在父目录和辅助总线指向同一设备。`client=attached` 只说明当时驱动链接与反向链接相符，不能证明探测已完成或服务可用。早期识别到虚拟机管理程序也不足以推断这三项。观察不打开设备，不输出设备号、路径或虚拟机信息。
- `buffer`、`owner`、`invoke` 分别检查 N3 的 secure-buffer、mem-buf、smcinvoke。`node` 只表示看见设备树目录，`attached` 要求唯一的平台设备同时匹配该节点、驱动和总线链接。`invoke_class=registered` 单独检查字符设备类链接和设备号格式。这些状态可能发生在探测途中，均不能证明服务可用。路径不同或读取受限也会导致 `unknown`。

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

- 启用试验写保护的 SM8650 内核还要求有效的 `rdinit=/houji/start`。该入口缺失、不可执行、被另一个参数覆盖或加载失败时，内核停止等待，避免自动尝试后续的 `init=/init`。此时无法启动状态盘，必须按既定方案恢复。此限制只适用于临时存储试验，不能作为日用内核。
- `test-starter-guard.py` 在无盘虚拟机中分别测试原有 virt 入口与两种板型字符串。客体只有测试程序，不含任何手机文件。
- 等待上游帧缓冲、已绑定的帧缓冲控制台和唯一的 gpio-keys 设备，最多 10 秒。就绪后再显示提示和等待按键 60 秒。超时或没有收到有效确认都会停止。控制台已绑定不保证人眼能看到画面。
- `test-start.py` 在无盘 ARM64 客体里运行实际 PID 1。使用合成参数构造 bootconfig，由实际内核解析并提供 procfs。按键、控制台和图形设备用模拟数据，由测试程序接收交接。不能据此认定 HyperOS 已启动。
- `test-report.py` 测试临时 FAT 文件系统、只读挂载回读及内核的 USB mass storage 配置。它不绑定真实控制器。
- `test-closure.py` 在相同的 25 项文件和权限下核对 BusyBox 子命令、设备识别失败和状态盘。联合用例使用一次性 GPT 盘及 QEMU PCI UFS，运行真实 PID 1 和存储脚本，模拟按键与屏幕。测试接收程序重新挂载 sysfs、proc 和空的 /dev，检查两个临时范围的读回，再实际加载 zsmalloc 和 zram。另测显卡失败、关闭临时盘、分区重名、总线错误及短读，要求停止并读回失败报告。所有带盘用例都比较前后整盘摘要。未运行手机的 init 或厂商程序。
- `fragment.py` 只组合开源的普通启动部分。原有 init、挂载表、启动参数、专有文件和测试夹具不属于此片段。单独使用不能引导系统。全量任务还会拒绝带历史调试开关的内核。

快速任务复用固定构建编号的内核与 BusyBox。它不会发布任何产物。输入过期时，需更新快速任务中的全部构建号并重新核对归档。

### Android 17 模块装载

`ci.sh in listed` 从 [AOSP android17-release 固定修订](https://android.googlesource.com/platform/system/core/+/545d2487e38192a2ce25040897ced877cf6b4f53/libmodprobe/) 下载九份源文件并核对各自的 SHA-256。在无网络 ARM64 客体里实际运行其配置文件解析、依赖解析、`LoadListedModules(true)` 和 `finit_module`。测试程序只接受该版本系列的 QEMU virt，并且不接受外部选项处理器。Linux 静态构建的基础文件、字符串、日志和错误类型由 `aosp/guest-base.h` 提供。全部额外文件只在测试客体中出现。

使用 4 KiB 页和按完整 release 匹配的目录，对应 [first_stage_init.cpp](https://android.googlesource.com/platform/system/core/+/545d2487e38192a2ce25040897ced877cf6b4f53/init/first_stage_init.cpp) 的普通启动严格装载路径。联合回放先通过虚拟 UFS 和图形交接，再由接收程序调用装载器。十个单独的客体核对顺序、重复、传递依赖、文件缺失、索引缺失、空清单、过滤与路径错误。逐案检查库返回值、插入计数和 sysfs 实物。空清单可以成功返回且一件也没加载。

首阶段只加载当次编译的 zsmalloc 和 zram。另有三个无盘客体测试主板驱动。宿主端从组合树中筛选节点及所有父节点均启用的设备，按 OF 和三项总线别名选择候选模块，核实 ELF 名称、符号版本及硬依赖。客体保留 QEMU virt 设备树，在临时目录用 Android 17 的库装入 49 件模块，再交叉核对插入计数、`/proc/modules` 与每件模块的 `initstate`。单独按触觉控制器的 OF 别名请求时，应加载驱动和依赖共两件。移除别名后应失败且不加载任何模块。

这批测试没有运行完整 Android init、并行回退路径、厂商脚本或服务。注册成功不能验证实体总线绑定、固件或硬件功能。候选目录只在测试内存盘里使用，不改变系统原有的模块目录。

### 首阶段、系统与主板模块的联合回放

`test-phases.py` 在同一客体分三阶段运行 Android 17 加载库，验证 2、59、103 个不同模块。系统侧采用 7.3 的 `tipc_diag`，内建的 rfkill 和 ARC4 不再请求独立文件。按本次模块索引补齐 GNSS、CRC-CCITT，主板目录通过系统路径引用共用的五个蓝牙和 NFC 模块。首项找不到时，严格装载应失败，内核仅保留首阶段两件。

顺序和并发分别在新客体测试。并发测试先等待各清单首项成功，再为每个余项单独启动进程，核对所有退出码。对同一文件同时调用 `finit_module` 可能共享一次成功结果，不能将进程计数简单相加。每阶段要求 `module_load` 事件的完整名称列表与 `/proc/modules` 完全一致，另逐项核实 `live` 和预期集合。这里没有运行厂商服务、启动真实 Android 或生成分区镜像。

### 图形缓冲区的进程间传递

`test-binder.py` 在新的 ARM64 virt 客体用 `stats=global` 挂载 binderfs，在独立 tmpfs 的 /dev 下建立三条 Android 标准链接和当前内核的 DMA heap 设备节点。每次先分叉，再由子进程分配 1200 × 2670 的线性缓冲区。父进程只通过 Binder 收到文件描述符，核对 inode、关闭执行标志、每行首尾像素，再改写并关闭。子进程接收回复后核对同一缓冲区的变化。分别验证 binder、hwbinder 和 vndbinder。这只检查内核 IPC 与共享内存，未启动显示 HAL，也不涉及 GPU 渲染或物理屏幕。

同一对进程还在普通调度策略下实测 nice。接收进程默认值为 9，节点设为 11。发送者以 3 同步调用时，接收线程切到 3，回复后恢复到 9。单向事务保持接收进程默认值 9。发送者改用 14 同步调用时，节点下限使接收线程采用 11，回复后再次恢复到 9。管道隔开三次事务，逐项检查接收时和回复后的实际值。未使用实时优先级，也未装入小米的调度扩展。这里验证的是普通 Binder 的行为，不能据此推断厂商异步加速策略。

另起虚拟机把节点 nice 改为 5。发送者以 3 发单向请求，接收者应为 5，释放缓冲区后仍为 5。此时发送者在管道等候，接收者以非阻塞方式再次请求工作，确认返回 EAGAIN 且 nice 已回到 9。最后用 14 发同步调用，接收者应为 5，回复后恢复为 9。这两组均检查缓冲区释放和再次取工作两个时点。没有覆盖连续待处理任务或嵌套事务。

在 max 和 Cortex-A76 分别检查三个设备上的任务利用率请求。发送者在三次事务中依次采用 512–896、640–960、64–512，接收者采用 128–768。在同步、单向、回复和节点优先级生效时分别读取 sched_getattr。即使普通 nice 变化，接收者仍应保持自己的请求。该检查不测分组限制后的有效值、设备频率或应用帧率。

### 首次打开前的固件供应

内核任务在归档完成后，单独编译同一份 Google 源码中的 `lib/test_firmware.c`。这个模块和测试程序只进入临时 QEMU 客体，产品配置保持 `CONFIG_TEST_FIRMWARE` 关闭。测试不需要原厂文件。

`test-firmware.py` 创建只读压缩 EROFS，内含 85,364、78,588 和 12,088 字节的不同合成数据，覆盖 SQE、GMU 和 ZAP 的文件大小。客体先检查系统启用回退前的查找失败，再启用正常的 sysfs 回退。每次请求都要求收到内核的 firmware add 事件。参照 [Android 17 LoadFirmware](https://android.googlesource.com/platform/system/core/+/545d2487e38192a2ce25040897ced877cf6b4f53/init/firmware_handler.cpp#68)，一次 sendfile 写入 data 后提交。测试要求返回完整长度，随后从内核测试设备读回逐字节比对。在两次成功请求之间插入缺失文件，确认取消后没有残留数据、下一次仍能成功。

### 异步固件请求

仅在 QEMU 里通过 Google 内核的 test_firmware 测试接口提交异步请求。先在未启用
用户态回退时验证失败并检查无残留数据。开启回退后，收到内核事件才开始计时，
在四次 100 毫秒间隔内检查文件尚不存在且子进程仍在等待，之后挂载只读 EROFS。
供给 8,193 字节合成文件并逐字节回读。再取消一项缺失文件请求，验证同名成功
样本可再次装入。测试驱动把空异步结果映射为 ENOMEM，此处不据此诊断内存不足。
原来的同步测试仍然执行。未运行手机固件、原厂 ueventd 或远端 DSP。

这里仅验证内核的供给路径。能否收到真实 KGSL 请求，还要看原厂启动顺序、ueventd、挂载点、访问权限和 GPU 的实际绑定结果。

### 原厂挂载表的选择

按 [Android 17 libfstab](https://android.googlesource.com/platform/system/fs/fs_mgr/+/157112fcbaa00b6e84c63146cfde249c56cd652c/libfstab/fstab.cpp) 的 `InRecovery()` 和 `GetFstabPath()` 检查两个恢复入口及所有优先于 `/first_stage_ramdisk/fstab.qcom` 的同名候选。[槽位处理](https://android.googlesource.com/platform/system/fs/fs_mgr/+/157112fcbaa00b6e84c63146cfde249c56cd652c/libfstab/slotselect.cpp) 会把非空后缀附到分区名上。本机仅接受 `_a` 或 `_b`，启动参数和 bootconfig 同时提供时必须一致。缺失、冲突、重复、数组或错误后缀均在存储准备前停止。测试不选择槽位，也不改写原厂挂载表。

```sh
bash houji-7.3-sde/native/ci.sh in replay
```

## 系统首次打开与黑屏反馈

系统交接时显式打开 SDE 的 `houji_native_report` 选项，默认关闭。主内屏的有效帧缓冲提交达到第 1、32、256、1024、4096、16384 次时，各记录一组累计值。取样位置在本次硬件启动之前，当前帧的完成计数通常仍未增加。各字段独立读取，不能据相差一帧认定漏帧。没有遍历围栏、访问像素或新建后台任务。

| 字段 | 含义 |
| --- | --- |
| fb / changed | 有可见缓冲的提交数及其中缓冲对象改变的次数 |
| start / wr / done | 硬件启动、写指针回调和完成回调的累计次数 |
| valid | 两个时间线对象都属于这次绑定时为 1。为 0 时忽略 release 和 retire |
| release / retire | CRTC 和连接器的时间线完成计数，错误和复位也可能推进计数 |
| flags | 各位分别表示有过时间线错误 1、时间线复位 2、中断超时 4、补发或空闲判定 8、显示复位或路由改变 16 |

每次注册 KGSL 只记录首次有效设备打开和首次硬件启动两个结果。并发时这两次尝试可能来自不同的调用。两者都成功也不能证明已渲染。状态盘不输出客户端名称或原始日志。系统日志级别、缓冲区覆盖及重启方式可能使样本丢失。原厂内核和本分支的 ramoops 地址不同，不能假设恢复原厂系统后还能取得这些记录。

### 读取模块加载报告

按 `[current]` 与 `[previous]` 分开看。每个区段内同一标签只显示一次，前次记录可能来自多个文件，不能据此推算时序、次数或确认属于同一次启动。

| 标签 | 能确认的内容 |
|---|---|
| `mention=gki-modprobe`、`mention=vendor-modprobe` | init 日志提及服务 |
| `loader=system-insmod-failed`、`loader=vendor-insmod-failed` | modprobe 报告对应目录下至少一个模块插入失败 |
| `loader=system-exit-zero`、`loader=vendor-exit-nonzero` 等 | init 记录对应脚本以 0 或非零状态退出。即使退出 0 也要独立检查插入失败 |
| `loader=post-fs-action` | 当前系统版本的 init.qti.kernel.rc 第 62 行动作出现 |
| `loader=wait-returned` | init 报告等待模块属性的耗时。无法确认谁写入属性或驱动是否可用 |

例如 B2、B3 都能同时看到系统侧装入失败和脚本退出 0，厂商侧装入失败和脚本退出非零。仅 B3 出现等待返回，该轮存在旧诊断程序干预。日志截断、前缀或格式变化时，未命中不代表成功。报告只读日志，不访问属性或控制服务。
