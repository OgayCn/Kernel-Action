# v846 用户态接口探针（实验分支）

目的：在机主当前能正常开机的 v846 6.1 基线上，只观察用户态对
`/dev/metis`、`/dev/metis_link` 的接口调用，不做调度器内部探针。

## 观测范围

- `metis` 模块进入 `MODULE_STATE_LIVE` 后，为下面 8 个函数注册被动 kretprobe：
  `metis_open/release/ioctl/mmap`、`metis_link_open/release/ioctl/mmap`。
- `ioctl` 记录命令号、参数值和返回码；其余只记录调用与返回码。
- 记录调用者的 pid、tgid、comm、内核单调时间戳和耗时。
- 不改变参数、返回码或调用流程；日志只保存在内核内存，不写文件系统。
- 最多保存 4096 条，满了之后继续计数但不覆盖旧记录，并显示丢弃数。

## 读取

- 内核启动后，root 可读取 `/proc/houji_iface`（权限 `0600`）。
- 开头会列出注册成功的探针、注册时间和丢弃计数；每行字段为：
  `kind ts_ns dur_ns pid tgid comm cmd arg ret`。
- 该文件只读，不提供清空或写入接口。

## 构建与使用约束

- 构建基线和调度器配置必须与原机一致：ACK `9025edaf034a`、`bore703-live`。
- 本分支不修改 workflow 定义。现有 SUSFS workflow 会在
  `bore703-live` 变体下执行 `patches/eevdf/apply.sh`；该脚本在本分支的末尾
  只向 `drivers/misc` 复制探针源文件并追加一行 Makefile 规则。其他调度器
  变体的补丁路径保持原有逻辑。
- workflow 由实验分支手动触发，`version` 使用独立后缀（例如 `ifaceprobe1`），
  不发布 Release；产物只作为离线诊断材料。
- 在确认五分区恢复镜像齐全且机主明确同意之前，不刷入本内核。
- 该探针只覆盖设备节点文件操作；`open` 之后在别的进程中延迟执行的
  `release` 可能只能看到执行者（如内核工作线程），不能完整还原调用者。
