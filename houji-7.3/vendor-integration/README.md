# 小米 14 厂商模块联合检查

在 `port/houji-7.3-vendor-ci` 上合并 [触摸 87500d0](https://github.com/OgayCn/Kernel-Action/commit/87500d00d6ac8290afb467c7e43cad91e00b0316) 和 [音频 90f3704](https://github.com/OgayCn/Kernel-Action/commit/90f3704174680535b1160a0587f5306dc06ba8e8) 的离线测试。沿用 Google 7.3.6、现有内核配置和音频分支的 TLMM 唤醒接口补丁。工作流从同一份固定的参考源码准备 34 个音频与外接显示模块和 2 个触摸模块，单独构建一个只在 QEMU 中运行的合成面板测试模块。不修改手机设备树和启动镜像，不发布构建产物。

## 检查内容

本分支在 CONFIG_LOCALVERSION 中标明 -4k，与 ARM64_4K_PAGES 一致。与前一版 e37aa6d 的完整配置相比，只有该字段变动。由 Kbuild 重建内核和所有模块，禁止与旧版混用。此前基于旧版 release 的布局工具和归档仍与其各自版本配套。

在 QEMU 内用 [Android 17 toolbox](https://android.googlesource.com/platform/system/core/+/545d2487e38192a2ce25040897ced877cf6b4f53/toolbox/modprobe.cpp#116) 与同版本 libmodprobe 检查自动查找和显式指定目录。仅提供一个以本次 kernel.release 命名的模块目录，内含 zram 及其依赖。测试客户端只在 4 KiB 页 ARM64 virt 上运行这两种固定调用。每次核对模块和设备出现，先卸载再测试下一种方式。未验证原厂 toolbox 二进制或 Android 的访问策略。

1. 重建内核后核对配置、证书及导出表。新增的 houji_swr_set_wake 必须存在。其他导出表内容的摘要必须与已验证的 7.3.6 一致。
2. 用同一次 Kbuild 生成的证书签名。统一运行 depmod。check.py 从 3 份 Module.symvers 构建符号索引，逐个读取 306 个模块的版本化导入和依赖声明，独立计算传递依赖，与安装目录的 modules.dep 对照。
3. 两种 ARM64 虚拟机分别使用同一组 41 件模块。基础模块为 zsmalloc、zram 和 fastrpc。音频组另含其依赖 qcom_common。只有测试设备使用合成参数，未模拟 SPI 控制器或远端 DSP。
4. 第一轮加载音频再加载触摸，在五处映射和事件监听仍有效时卸载音频，复查触摸操作。第二轮保持触摸文件和映射再加载音频，先撤下触摸，复查音频。两轮均检查共享内存、旧实例退出、上游总线和声卡离线状态。卸载后不得出现额外异常标志。

5. 每次绑定核对[正常系统回传](https://github.com/OgayCn/Kernel-Action/issues/9#issuecomment-8280861991)的名称、厂商及产品号、直接输入属性、完整绝对轴位图和坐标精度。分别检查 sysfs 和 evdev 查询结果。测试设备采用 1200 × 2670 和 100 倍坐标精度。另检查 10 个触点槽、坐标上限、接触轴范围和 9 条设备、sysfs 和 proc 路径。仅加载模块而未绑定、解绑后和卸载后均检查同名设备和这些路径不存在。测试不收发输入事件。

虚拟机成功只说明这些配置与测试顺序下的模块可以共存。Android 的启动顺序、声卡和 DSP 上线、触摸服务、真机功耗及其他外设都需要独立证据。
