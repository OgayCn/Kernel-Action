# v846 用户态接口探针（实验分支，v3）

目的：在机主当前能正常开机的 v846 6.1 基线上，被动观察用户态对调度相关
模块（metis / migt / mi_schedule / os_cpu_perf_actuator）公开接口的访问，
不做调度器内部探针，也不改变任何参数、返回值或调用流程。

## 观测范围（v3，与 v2 相同）

1. 设备节点文件操作（kretprobe，按模块 `MODULE_STATE_LIVE` 后注册）：
   - `metis` 模块：`metis_open/release/ioctl/mmap`、`metis_link_open/release/ioctl/mmap`
   - `migt` 模块：`migt_open/release/ioctl/mmap`
   - `os_cpu_perf_actuator` 模块：`xr_fbt_open/release/ioctl`、
     `perf_actuator_open/release/ioctl`（这两个节点没有 mmap）
   - 覆盖的节点：`/dev/metis`、`/dev/metis_link`、`/dev/migt`、
     `/dev/xr_fbt`、`/dev/xr_perf_actuator`
2. 模块参数读写（kretprobe `param_attr_show` / `param_attr_store`）：
   覆盖所有模块的 `/sys/module/<mod>/parameters/`，包括 `module_param_cb`
   自定义参数；`detail` 记录 `模块名:参数名`，`value` 记录读写值（截断）。
3. `/proc` 入口（kretprobe `proc_reg_open` / `proc_reg_read` / `proc_reg_write`，
   按 dentry 名过滤）：
   - `/proc/migt/`（`show_exec_buckets`、`flt/`、`flw/`、`glk/`、`pmc/`）
   - `/proc/package/`（`pkg/`、`stat/`）
   - `/proc/show_metis_schlat`、`/proc/show_mi_art_mutex_info`
   - `detail` 记录相对路径（如 `pkg/top_package`、`flt/frame_cpu_load`），
     `value` 记录 read/write 数据的前 31 字节。

## 与 v2 的差异：去噪、分类缓冲、累计计数、可排空

v2 的单一 8192 条环形缓冲被高频 `xr_fbt_ioctl`（约 300 条/秒）刷爆，只
能保留约 10–30 秒历史。v3 改为：

- **按组独立环形缓冲**（记录数）：`metis` 1024、`migt` 4096、`xr` 1024、
  `param` 1024、`proc` 1024。高频 `xr_fbt_ioctl` 单独一组，不再挤占其他
  接口的记录。
- **`xr_fbt_ioctl` 采样**：每次调用仍精确计数，但只有每 32 次中的 1 次写入
  环形缓冲（`HOUJI_XR_FBT_SAMPLE`）；`xr_fbt_open/release` 和
  `perf_actuator_*` 不受采样影响。
- **每个 kind 的累计计数器**（`# counter <kind> <n>`）：从开机起精确累计，
  不受环形缓冲覆盖影响，重启清零。
- **两个只读 proc 文件（均 0600，root only）**：
  - `/proc/houji_iface`：**只读快照**，不清空缓冲（peek）。
  - `/proc/houji_iface_drain`：**排空**，读出全部缓冲内容，在 close 时清空
    各组缓冲（`total/overwritten` 归零）；累计计数器不清零。
    读取必须读到 EOF 再关闭；若中途关闭，未读记录也会被清掉。
- `comm` 中的空格/控制字符替换为 `_`，保证每行按空格分列可解析。

## 记录格式

- 头部：`# houji_iface_probe v3 registered=.. total=.. errors=.. reg_ns=.. nmissed=.. mode=peek|drain`
- 每 kind 一行：`# counter <kind> <累计次数>`
- 每组一行：`# group <metis|migt|xr|param|proc> cap=<n> events=<本轮写入数> overwritten=<被覆盖数>`
- 记录行（字段固定 12 个）：
  `kind ts_ns dur_ns seq pid tgid comm cmd arg ret detail value`
  - 设备节点 `ioctl`：`cmd` = ioctl 命令号，`arg` = 第三参数。
  - 设备节点 `open`：`cmd` = `file->f_flags`。
  - 设备节点 `mmap`：`cmd` = 映射长度，`arg` = `vma->vm_flags`。
  - `param_show/param_store`：`arg` = 写入长度，`detail` = `模块:参数`，
    `value` = 读/写值（不可打印字符替换为 `.`，最多 31 字节）。
  - `proc_open/read/write`：`arg` = 读写长度，`detail` = 相对路径，
    `value` = 数据前 31 字节。
  - `seq` 为内核全局事件序号（仅写入环形缓冲的事件递增）。
  - 无附加信息时 `detail`/`value` 为 `-`。

## 持久化（用户态脚本）

内核不写任何文件。仓库外提供 `houji_iface_logger.sh`（root 运行）：每 2 秒
排空 `/proc/houji_iface_drain`，按 kind 拆分追加到
`/data/local/tmp/houji_iface_logs/` 下的 `metis.log`、`migt.log`、`xr.log`、
`param.log`、`proc.log`、`other.log`；最新头部/计数器/组统计写入
`counters.txt`（每次覆盖），每次排空的累计计数器追加到 `counters.log`，
每组条数追加到 `drains.log`，墙钟与 uptime 映射写入 `meta.txt`；单文件超过
8 MB 自动轮转为 `.1`。重启后日志保留，脚本需重新启动。

## 构建与使用约束

- 构建基线和调度器配置必须与原机一致：ACK `9025edaf034a`、`bore703-live`。
- 本分支不修改 workflow 定义。现有 SUSFS workflow 会在
  `bore703-live` 变体下执行 `patches/eevdf/apply.sh`；该脚本在本分支的末尾
  只向 `drivers/misc` 复制探针源文件并追加一行 Makefile 规则。其他调度器
  变体的补丁路径保持原有逻辑。
- workflow 由实验分支手动触发，`version` 使用独立后缀（例如 `ifaceprobe3`），
  不发布 Release；产物只作为离线诊断材料。
- 在确认五分区恢复镜像齐全且机主明确同意之前，不刷入本内核。
- 该探针只覆盖上述接口；`open` 之后在别的进程中延迟执行的 `release` 可能
  只能看到执行者（如内核工作线程），不能完整还原调用者。
- `proc_reg_open/read/write` 是系统级入口，所有 `/proc` 访问都会经过
  kretprobe，命中过滤条件才会记录；对性能有轻微影响，仅用于诊断内核。
