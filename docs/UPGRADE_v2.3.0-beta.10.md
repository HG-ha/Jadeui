# JadeUI 升级报告：JadeView v2.2.4 -> v2.3.0-beta.10

> SDK 版本：`2.3.0b10`
> 目标原生版本：JadeView `v2.3.0-beta.10.26G01`
> 官方 release：<https://github.com/JadeViewDocs/JadeView/releases/tag/v2.3.0-beta.10>

## 1. 版本与下载策略

- `DLL_API_VERSION = "2.3.0-beta.10"`：限定 SDK 已适配的 release tag。
- `DLL_BUILD = "26G01"`：默认原生构建号。
- 下载器只在 `v2.3.0-beta.10` tag 内选择最新 build，不自动跨到稳定版、其它 beta、minor 或 major 版本。
- Windows 根据 Python 架构下载 `x86`、`x64` 或 `arm64` zip；Linux 下载 `x64` 或 `arm64` tar.gz。
- Linux 加载 `libJadeView.so`；上游没有发布 Linux x86 和 macOS 资产。

已确认的 beta.10 资产包括：

```text
JadeView_win_x86_v2.3.0-beta.10.26G01.zip
JadeView_win_x64_v2.3.0-beta.10.26G01.zip
JadeView_win_arm64_v2.3.0-beta.10.26G01.zip
JadeView_linux_x64_v2.3.0-beta.10.26G01.tar.gz
JadeView_linux_arm64_v2.3.0-beta.10.26G01.tar.gz
```

## 2. ABI 与 Python 绑定

beta.10 官方 `JadeView.h` 已逐项与 Python 绑定核对：

- 124 个官方导出函数均已绑定；
- `WebViewWindowOptions` 字段顺序与类型一致；
- IPC 和 `jade_on` 回调均使用 `(uint32_t, const char*) -> const char*`；
- YAML buffer API 的参数和返回约定一致；
- beta.10 与此前核对的 beta.9 头文件没有新增 ABI 字段变化。

本次 SDK 调整：

- SDK、下载器和 lockfile 版本升级到 `2.3.0b10`；
- IPC 调试日志对大型消息使用有界预览，避免把完整大 payload 输出到终端；
- beta.10 invoke handler 直接使用返回通道，不再从 handler 内重复调用 `ipc.send()`；
- Linux 默认阻止已知会造成原生段错误的 `drag-drop` 注册；
- Linux 诊断示例增加完整 payload 类型、并发、大小边界、YAML 和窗口能力测试。

## 3. v2.3 能力

窗口与系统集成：

- `get_window_id` / `get_window_hwnd`
- `set_window_skip_taskbar`
- `set_window_no_activate`
- `set_window_level`
- `set_login_autostart` / `get_login_autostart`
- `get_file_icon`
- `jade_ntp_now`

YAML 存储：

- `yaml_set` / `yaml_set_str`
- `yaml_get` / `yaml_get_str` / `yaml_get_all`
- `yaml_has` / `yaml_delete` / `yaml_clear` / `yaml_delete_file`
- `yaml_keys` / `yaml_len`

Python 高层接口继续通过 `Storage`、`System` 和 `Window` 暴露这些能力。

## 4. Ubuntu 实机验收

测试环境：VMware Ubuntu x86_64、Python 3.12.3、Linux kernel 6.17、JadeView `2.3.0-beta.10.26G01`、WebView `2.52.3`。

版本与加载：

```text
SDK:    2.3.0b10
API:    2.3.0-beta.10
Build:  26G01
Native: 2.3.0-beta.10.26G01
```

已通过：

- Linux x64 原生包下载、解压、发现和加载；
- `examples/simple/app.py` 窗口显示、最大化和关闭；
- beta.10 invoke 返回通道；
- 无 payload、字符串、JSON 字符串、对象、数组、数字、布尔值、`null`、中文和 emoji；
- 10 路并发 invoke；
- YAML 写入、完整读取和 keys 读取；
- 文件图标资源 URL；
- `skip_taskbar`、`no_activate` 和窗口层级诊断；
- 100KB、512KB、900KB、1000KB 和 1023KB payload。

VMware 中使用以下环境变量可绕过 WebKitGTK/虚拟显卡组合下的白屏或渲染崩溃：

```bash
WEBKIT_DISABLE_DMABUF_RENDERER=1 \
LIBGL_ALWAYS_SOFTWARE=1 \
python examples/linux_demo/app.py
```

这两个变量属于运行环境兼容设置，不是普通物理 Linux 桌面的强制要求。

## 5. 已知限制

### IPC 消息上限

精确 `1MiB` 的 payload 在加上 channel、字段名和 JSON 封装后超过 JadeView Linux bridge 的消息上限，`jade.invoke` 会以 `[JadeView] invoke 调用失败` 正常拒绝，且不会进入 Python handler。

建议：

- 单次业务 payload 控制在 `1000KB` 以内；
- 大数据使用分片、临时文件或资源 URL；
- 不把 `1023KB` 的边界结果当作生产安全余量，因为业务封装大小会变化。

### Linux drag-drop

JadeView `2.3.0-beta.10.26G01` 在 Linux 订阅 `drag-drop` 后可能于原生 GUI/WebKit 线程发生 segmentation fault。回调 ABI 已确认正确，且不注册该事件时其它功能稳定，因此 SDK 默认阻止 Linux 上的 `drag-drop`/`file-drop` 注册，并抛出清晰的 `NotImplementedError`。

仅用于隔离验证未来原生版本的逃生开关：

```bash
JADEUI_ENABLE_UNSAFE_LINUX_DRAG_DROP=1
```

该开关可能使进程崩溃，生产环境禁止使用。Windows 拖拽不受影响。最终修复需要更新后的 JadeView Linux 原生库。

## 6. 验证命令

下载并确认原生库：

```bash
jadeui-download
jadeui-download --check
python -c "from jadeui import __version__, DLL_API_VERSION, DLL_BUILD, System; print(__version__, DLL_API_VERSION, DLL_BUILD, System.jadeview_version())"
```

Ubuntu GUI 回归：

```bash
WEBKIT_DISABLE_DMABUF_RENDERER=1 \
LIBGL_ALWAYS_SOFTWARE=1 \
python -X faulthandler examples/linux_demo/app.py
```

开发侧静态检查：

```bash
uv run ruff format --check jadeui examples
uv run ruff check jadeui examples
python -m compileall -q jadeui examples
uv build
```

## 7. 升级注意事项

- YAML API 应在 JadeView 初始化完成、data directory 就绪后调用。
- `v2.3.0-beta.10` 仍是预发布版本，SDK 不自动跨 tag 更新原生库。
- Linux 文件图标依赖系统 gio/GTK 图标主题。
- Linux/VMware 的软件渲染变量应由部署环境决定，不建议在 SDK 内全局强制设置。
