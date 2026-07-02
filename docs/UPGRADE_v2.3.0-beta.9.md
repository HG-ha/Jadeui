# JadeUI 升级报告：JadeView v2.2.4 -> v2.3.0-beta.9

> 目标原生版本：JadeView **v2.3.0-beta.9 (Build 26G01)**  
> 依据：官方 release 包内 `JadeView.h` 与 `beta/` 文档。  
> 官方 release：https://github.com/JadeViewDocs/JadeView/releases/tag/v2.3.0-beta.9

## 1. 版本与自动更新策略

SDK 适配边界按 JadeView API/ABI 版本划分：

- `DLL_API_VERSION = "2.3.0-beta.9"`：SDK 明确适配的 release tag，不自动跨 tag。
- `DLL_BUILD = "26G01"`：默认构建号；下载器可在同一 tag 内查询并选择最新 build。

允许自动更新：

```text
2.3.0-beta.9.26G01 -> 2.3.0-beta.9.26G02
```

不允许自动跨版本：

```text
2.2.4 -> 2.3.0-beta.9
2.3.0-beta.9 -> 2.3.0
2.3.x -> 2.4.x
```

原因：build / 修订号默认无兼容性问题；minor / major / tag 变化可能包含 ABI/API 变化，必须由 SDK 显式适配。

## 2. 平台与发行包

官方 v2.3.0-beta.9 (Build 26G01) release 资产已确认包含：

- `JadeView_win_x86_v2.3.0-beta.9.26G01.zip`
- `JadeView_win_x64_v2.3.0-beta.9.26G01.zip`
- `JadeView_win_arm64_v2.3.0-beta.9.26G01.zip`
- `JadeView_linux_x64_v2.3.0-beta.9.26G01.tar.gz`
- `JadeView_linux_arm64_v2.3.0-beta.9.26G01.tar.gz`

Linux x64 包内结构已实际检查：

```text
libJadeView.a
libJadeView.so
JadeView.h
beta/v2.3.0-beta.6.md
beta/v2.3.0-beta.9.md
```

SDK 已适配：

- Windows：按 Python 解释器架构下载 `x86` / `x64` / `arm64` zip，并加载 `JadeView_{arch}.dll`。
- Linux：按 Python 解释器架构下载 `x64` / `arm64` tar.gz，并加载 `libJadeView.so`。

未适配：

- Linux x86：上游未发布 `JadeView_linux_x86_*` 资产，SDK 会明确报错。
- macOS：上游未发布对应资产，SDK 不声明支持。

## 3. ABI 变化

`WebViewSettings` 未发现字段变化。

`WebViewWindowOptions` 在末尾追加两个字段：

```c
int32_t skip_taskbar;
int32_t no_activate;
```

Python 侧已在 `jadeui/core/types.py` 追加字段，并在 `Window(...)` 选项中加入默认值：

- `skip_taskbar=False`
- `no_activate=False`

## 4. 新增/调整 API

窗口相关：

- `get_window_id(hwnd)`：根据 HWND 反查 JadeView window_id。
- `get_window_hwnd(window_id)`：v2.3 起可获取所有创建方式的窗口句柄。
- `set_window_skip_taskbar(window_id, skip)`：不进任务栏 / Alt-Tab。
- `set_window_no_activate(window_id, no_activate)`：显示或点击时不抢焦点。
- `set_window_level(window_id, level)`：`topmost` / `normal` / `bottom` / `desktop`。

系统集成：

- `set_login_autostart(enable, args)`
- `get_login_autostart()`
- `get_file_icon(path, size, window_id, ttl_seconds, url_buffer, buffer_size)`
- `jade_ntp_now(ntp_server)`

YAML 存储：

- `yaml_set`
- `yaml_get`
- `yaml_set_str`
- `yaml_get_str`
- `yaml_get_all`
- `yaml_has`
- `yaml_delete`
- `yaml_clear`
- `yaml_delete_file`
- `yaml_keys`
- `yaml_len`

事件：

- `drag-drop` 的 enter/drop 阶段支持同步返回值，用于拒绝拖拽或消费 drop。

前端：

- 新增 `jade-region-drag` / `jade-region-no-drag` 自定义拖动区属性，无需 Python 初始化。

### Linux / 跨平台依据

包内 `beta/v2.3.0-beta.6.md` 与 `JadeView.h` 已确认：

- `title-overlay` 在 Linux 上提供最小化 / 最大化 / 关闭按钮。
- `set_window_skip_taskbar` / `set_window_no_activate` 为跨平台能力。
- `set_window_level` 的 `topmost` / `normal` / `bottom` 为跨平台；`desktop` 在头文件中标注 Windows WorkerW / Linux GTK desktop type hint。
- `set_login_autostart` / `get_login_autostart` 为跨平台能力；Linux 写 `~/.config/autostart/<app>.desktop`。
- `get_file_icon` 支持 Windows / Linux；Linux 依赖 gio + gtk IconTheme。

## 5. Python 封装

新增：

- `jadeui/storage.py`：`Storage` 高层封装，使用 buffer 版 YAML API，避免暴露 `CoTaskMemFree` 释放细节。

增强：

- `Window.set_skip_taskbar()`
- `Window.set_no_activate()`
- `Window.set_level()`
- `Window.get_id_from_hwnd()`
- `System.set_login_autostart()`
- `System.get_login_autostart()`
- `System.get_file_icon()`
- `System.ntp_now()`

导出：

- `Storage`
- `DLL_API_VERSION`
- `DLL_BUILD`

## 6. 验证结果

已完成：

- `python -m compileall jadeui`
- 下载 v2.3.0-beta.9 x64 DLL 到本地缓存。
- 真实 DLL 加载成功：`jadeview_version -> 2.3.0-beta.9.26G01`。
- 新增函数绑定存在性检查通过：
  - `get_window_id`
  - `set_window_skip_taskbar`
  - `set_window_no_activate`
  - `set_window_level`
  - `yaml_set`
  - `yaml_get`
  - `yaml_keys`
  - `set_login_autostart`
  - `get_file_icon`
  - `jade_ntp_now`
- YAML 存储 smoke test 通过：`set/get/keys/len/delete`。
- `System.get_file_icon()` smoke test 通过，能返回 `jade://` 资源 URL。
- 同 tag 最新 build 查询通过：`get_latest_build("2.3.0-beta.9", "x64") -> "26G01"`。
- Linux x64 发布包下载并检查通过：确认包内运行时库名为 `libJadeView.so`。
- 下载器平台规则静态验证通过：Windows 使用 `zip/.dll`，Linux 使用 `tar.gz/.so`。
- WSL Ubuntu Linux x64 smoke test 通过：`libJadeView.so` 成功加载，`jadeview_version -> 2.3.0-beta.9.26G01`，`get_file_icon` / `set_window_skip_taskbar` 绑定存在。
- WSLg GUI 回归未完全通过：simple 与 v23 demo 均可初始化并进入 `[ready]`，但原生 `run_message_loop()` 在 Linux/WSLg 下会立即返回，进程退出码为 0，同时出现 WSLg/Mesa `libEGL` 渲染警告。SDK 已增加非 Windows 兜底等待：当原生消息循环返回但 Python 侧仍有活动窗口时，继续等待窗口关闭事件，避免应用被立即清理退出。
- Linux/WSLg IPC 诊断确认：无 payload 调用会进入 Python 且 `message` 为字面量 `null`；带 payload 调用同样进入 Python，但字符串、JSON 字符串、对象、数字 payload 在 Python 侧均收到 `message=null`。同时后端 handler 已执行、`ipc.send()` 推送可到页面，但前端 Promise 仍报 `[JadeView] invoke 调用失败`。这表明问题位于 Linux `libJadeView.so` 的 Web bridge 参数转发/返回路径，而不是 Python handler 丢弃参数。
- 新增 `examples/linux_demo`：专门用于 Linux/WSLg 环境验证。该 demo 同时显示 `jade.invoke` Promise 状态与后端 `ipc.send()` 推送结果，能区分“后端未执行”“payload 丢失”和“invoke 返回路径失败”。
- 普通 examples 已恢复为面向 Windows/常规用户的简洁写法，不混入 Linux 专用 workaround，避免误导使用者把简单 payload 示例写成复杂 channel 版本。
- 仍需注意：`ipc_demo` 的输入问候/计算、`calculator` 的表达式计算这类任意业务 payload，仍依赖 `jade.invoke(channel, payload)`。该问题在 WSLg 下可稳定复现为 payload 丢失，需在原生 Linux 桌面复测，若一致则应反馈上游。

待人工/GUI 验证：

- 原生 Linux 桌面环境 GUI 回归
- `skip_taskbar`
- `no_activate`
- `set_window_level`
- `get_window_hwnd` + `get_window_id` 互测
- `drag-drop` enter/drop 同步拦截
- examples 全量回归
- NTP 网络时间（依赖 UDP 网络，不适合作为稳定必过测试）

## 7. 注意事项

- YAML API 需要在 `JadeView_init` 完成且 data directory 就绪后使用；建议放在 `app.on_ready` 之后调用。
- `yaml_get_str` 返回 `CoTaskMemAlloc` 指针，本 SDK 高层封装暂不暴露该释放细节。
- v2.3.0-beta.9 是 prerelease，后续稳定版或其它 beta tag 不应自动跨过去。
- Linux `get_file_icon` 依赖系统 gio/gtk 图标主题能力，需在目标 Linux 桌面环境中做人工验收。
