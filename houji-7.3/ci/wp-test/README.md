# UFS 写保护测试（仅限 CI）

## 多队列对照

在支持 UFS mcq 和 mcq-maxq 的 QEMU 上另行执行 test-mcq.py。传入 --kernel Image、--ramdisk initramfs.cpio.gz、--client 静态交叉编译的 wptest 和 --qemu 可执行文件。无外部磁盘参数。每轮生成新的临时 64 MiB 随机文件，退出后在宿主侧检查 SHA-256。两种 CPU 各跑单队列、两条和三条硬件队列，每项均验证拒写和内存覆盖。要求内核日志及块层队列数吻合。QEMU PCI UFS 与 SM8650 的寄存器和中断实现不同，不能验证板级控制器。

本分支的 SM8650 设备树使用 std、mcq 两段资源。Google 驱动的 QCFGPTR 为 0xe0，单位 0x200，得到相对偏移 0x1c000。相对 MCQ 起点，厂商中断摘要区在 0x4000，队列寄存器区为 0x5000 至 0x6fff。仅当硬件配置指针、资源和队列数均匹配才交给原驱动映射。未修改 ICE、MSI 路由、写保护、分区或启动参数。板级多队列尚未实测。

在 QEMU 的临时虚拟磁盘上真正尝试写入，由宿主机核对磁盘内容不变。

**这里的任何文件都不会进入发给手机的镜像**：`package` 任务不引用本目录，并会检查成品中不含 `wptest`。`init` 还会确认机器是 QEMU virt、磁盘厂商是 QEMU，否则立即停止。
