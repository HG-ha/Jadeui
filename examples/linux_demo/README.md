# JadeUI Linux Diagnostic Demo

这个示例用于验收 JadeUI `2.3.0b10` 与 JadeView `2.3.0-beta.10` 的 Linux 运行时，包括 IPC payload、YAML、文件图标和窗口控制能力。

## 运行

普通 Linux 桌面：

```bash
python examples/linux_demo/app.py
```

VMware 或存在 WebKitGTK/显卡兼容问题时：

```bash
WEBKIT_DISABLE_DMABUF_RENDERER=1 \
LIBGL_ALWAYS_SOFTWARE=1 \
python -X faulthandler examples/linux_demo/app.py
```

需要观察 IPC 时可额外设置 `JADEUI_IPC_DEBUG=1`。调试输出只显示大型消息的前 512 个字符，不会把完整 payload 写入终端。

## 验收项目

- SDK、JadeView、WebView、平台和原生库路径
- 字符串、JSON 字符串、对象、数组、数字、布尔值、`null` 和 Unicode payload
- 10 路并发 `jade.invoke`
- 100KB 至 1MiB 的 payload 边界
- YAML 写入、完整读取和 keys 读取
- Linux 文件图标
- `skip_taskbar`、`no_activate` 和窗口层级

JadeView beta.10 已修复先前 Linux 版本中 payload 丢失和 invoke 返回失败的问题。正常结果应是 Promise resolved，且 Python 收到的内容与前端发送值一致。

## IPC 大小限制

Ubuntu + VMware 实测：

- `100KB`、`512KB`、`900KB`、`1000KB`、`1023KB` payload 成功；
- 精确 `1MiB` payload 加上 channel 和 JSON 封装后超过原生 bridge 消息上限，Promise 会以 `[JadeView] invoke 调用失败` 拒绝；
- 业务代码建议将单次 payload 控制在 `1000KB` 以内，更大数据使用分片或文件传递。

## Linux 拖拽限制

JadeView `2.3.0-beta.10.26G01` 在 Linux 注册原生 `drag-drop` 后可能发生无法由 Python 捕获的段错误。SDK 因此默认阻止 Linux 上的 `drag-drop` 和兼容 `file-drop` 注册，避免整个应用退出；Windows 行为不变。

仅为隔离测试未来的 JadeView 原生版本时，才可以显式设置：

```bash
JADEUI_ENABLE_UNSAFE_LINUX_DRAG_DROP=1
```

该开关可能导致进程崩溃，不应在生产环境使用。
