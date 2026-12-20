# Kernel-Patch 设备补丁对照

本目录保存普通版在 6.1.195 上用到的 8 份补丁和配套 AnyKernel3。源归档为 `Kernel-Patch-main.zip`，归档提交 `c8017b52ead4685ae942f76f08ad7d8a9b72c76d`。未收录无关的 SUSFS 脚本。原始文件内容及 AnyKernel3 的许可证保持不变。可在本目录运行 `sha256sum -c SHA256SUMS` 核对 20 个输入文件。

在普通版工作流选择 `kernel_patch_only=true` 和 `ack_only=false`，分别指定 `scheduler=cfs` 和 `scheduler=eevdf`。该模式只用运行提交中的本目录与相邻的 EEVDF 实验文件，不需要私库凭据。不要将原始 Image 写入整个 boot 分区。AnyKernel3 未限制具体机型，测试前须核对内核代次、页大小、硬件、启动组件和可用的恢复镜像。

补丁按工作流顺序应用。针对固定 ACK 的汇编宏名，工作流仅转换临时副本中的一行上下文。原版普通构建的上游私库入口仍然保留。详见[对照步骤](../eevdf/README.md)和 [AnyKernel3 许可证](AnyKernel3/LICENSE)。
