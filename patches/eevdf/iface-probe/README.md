# v846 用户态接口探针（实验分支，v2）

目的：在机主当前能正常开机的 v846 6.1 基线上，被动观察用户态对调度相关
模块（metis / migt / mi_schedule / os_cpu_perf_actuator）公开接口的访问，
不做调度器内部探针，也不改变任何参数、返回值或调用流程。

## 观测范围（v2）

1. 设备节点文件操作（kretprobe，按模块 `MODULE_STATE_LIVE` 后注册）：
   - `metis` 模块：`metis_open/release/ioctl/mmap`、`metis_link_open/release/ioctl/mmap`
   - `migt` 模块：`migt_open/release/ioctl/mmap`
   - `os_cpu_perf_actuator` 模块：`xr_fbt_open/release/ioctl`、
     `perf_actuator_open/release/ioctl`（这两个节点没有 mmap）
   - 覆盖的节点：`/dev/metis`、`/dev/metis_link`、`/dev/migt`、
     `/dev/xr_fbt`、`/dev/xr_perf_actuator`
2. 模块参数读写（kretprobe `param_attr_show` / `param_attr_store`）：
   覆盖所有模块的 `/sys/module/<mod>/parameters/*`，包括 `module_param_cb`
   自定义参数；`detail` 记录 `模块名:参数名`，`value` 记录读写值（截断）。
3. `/proc` 入口（kretprobe `proc_reg_open` / `proc_reg_read` / `proc_reg_write`，
   按 dentry 名过滤）：
   - `/proc/migt/**`（`show_exec_buckets`、`flt/*`、`flw/*`、`glk/*`、`pmc/*`）
   - `/proc/package/**`（`pkg/*`、`stat/*`）
   - `/proc/show_metis_schlat`、`/proc/show_mi_art_mutex_info`
   - `detail` 记录相对路径（如 `pkg/top_package`、`flt/frame_cpu_load`），
     `value` 记录 read/write 数据的前 31 字节（写取用户缓冲区，读取返回数据）。

说明：目标模块的 proc 文件使用 `proc_read`（`seq_read`），因此由
`proc_reg_read` 覆盖；没有设置 `proc_read_iter` 的文件不走 `proc_reg_read_iter`，
当前观测路径不包含后者。

## 记录格式

- 内核启动后，root 可读取 `/proc/houji_iface`（权限 `0600`）。
- 环形缓冲区 8192 条，写满后覆盖最旧记录；`events` 为累计事件数，
  `overwritten` 为被覆盖的条数，`seq` 为全局序号（可发现中间丢失）。
- 头部列出注册成功/失败的探针数与探针名、注册时间、`nmissed`（kretprobe
  实例不足导致的丢失数）。
- 每行字段：
  `kind ts_ns dur_ns seq pid tgid comm cmd arg ret detail value`
- 字段含义：
  - 设备节点 `ioctl`：`cmd` = ioctl 命令号，`arg` = 第三参数。
  - 设备节点 `open`：`cmd` = `file->f_flags`。
  - 设备节点 `mmap`：`cmd` = 映射长度，`arg` = `vma->vm_flags`。
  - `param_show/param_store`：`arg` = 写入长度，`detail` = `模块:参数`，
    `value` = 读/写值（不可打印字符替换为 `.`，最多 31 字节）。
  - `proc_open/read/write`：`arg` = 读写长度，`detail` = 相对路径，
    `value` = 数据前 31 字节。
  - `release`：无额外参数。
- 该文件只读，不提供清空或写入接口。

## 构建与使用约束

- 构建基线和调度器配置必须与原机一致：ACK `9025edaf034a`、`bore703-live`。
- 本分支不修改 workflow 定义。现有 SUSFS workflow 会在
  `bore703-live` 变体下执行 `patches/eevdf/apply.sh`；该脚本在本分支的末尾
  只向 `drivers/misc` 复制探针源文件并追加一行 Makefile 规则。其他调度器
  变体的补丁路径保持原有逻辑。
- workflow 由实验分支手动触发，`version` 使用独立后缀（例如 `ifaceprobe2`），
  不发布 Release；产物只作为离线诊断材料。
- 在确认五分区恢复镜像齐全且机主明确同意之前，不刷入本内核。
- 该探针只覆盖上述接口；`open` 之后在别的进程中延迟执行的 `release` 可能
  只能看到执行者（如内核工作线程），不能完整还原调用者。
- `proc_reg_open/read/write` 是系统级入口，所有 `/proc` 访问都会经过
  kretprobe，命中过滤条件才会记录；对性能有轻微影响，仅用于诊断内核。
