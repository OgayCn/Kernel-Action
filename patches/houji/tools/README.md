# 提取小米 14 音频启动摘要

在电脑上用 Python 3.8 或更新版本处理已取得的文件。无需 root、第三方库或网络，脚本不连接手机，也不会自动上传。每次处理一份报告，分别记录所用 Image 摘要和安装方式。

```sh
python extract-audio.py "bugreport.zip" > audio-report.txt
python extract-audio.py "logcat.txt" > audio-logcat.txt
```

也可直接传入 bugreport 主 TXT。ZIP 仅读取 `main_entry.txt` 指向的主报告，缺少索引时只接受根目录唯一的 `bugreport*.txt`，不解压附件。输入支持 UTF-8、带 BOM 的 UTF-16，主文本上限 768 MiB。

- 优先查找 `HOUJI_AUDIO trace=1`、`dt`、`nvmem`、`missing`、`bind` 和 `probe`，结合声卡、音频策略、Watchdog 和启动属性记录判断。`media.audio_policy found` 表示匹配到服务查询成功行，`mentioned` 只表示出现过服务名。输出中的 `L` 是首次命中的原始行号，`x` 是同一来源中相同摘要的出现次数。
- `report-current` 来自当前报告的内核或系统属性段，`report-logcat` 来自日志缓冲区，`history` 来自已识别的 LAST KMSG、pstore 等历史片段。独立 logcat 或无法判定的段标为 `unknown`。分段依赖标题，不能单独证明启动轮次。不要把历史或不明来源的错误算作本轮现象。
- 同时关注受保护的 rfkill 导出是否被拒、btpower 或 cfg80211 的符号缺失、WCN BT 选链、声卡延迟探测和 AGM 初始化超时。只打印已知的事件或有限字段。
- 仅提取 `sys.boot_completed`、`init.svc.bootanim`、`init.svc.audioserver`、`init.svc.vendor.audio-hal` 和 `init.svc.vendor.audio-hal-aidl` 的常见状态。缺行不等于属性为空。日志权限、缓冲区覆盖、内核限频都可能造成缺失。
- 最多输出 96 条去重摘要。超过 65,536 字符的行会跳过，`skipped_or_over_limit` 记录超长及超额行数。诊断字段超长或疑似包含标识符时替换为 `<filtered>`。规则无法保证完全匿名，**分享前请人工检查摘要，仅发送相关行，不要公开整份 bugreport 或 logcat**。
