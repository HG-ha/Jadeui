# JadeUI 升级报告：JadeView v2.3.0-beta.10 -> v2.3.0（正式版）

> SDK 版本：`2.3.0`
> 目标原生版本：JadeView `v2.3.0.26G02`
> 官方 release：<https://github.com/JadeViewDocs/JadeView/releases/tag/v2.3.0>

## 1. 版本与下载策略

- `DLL_API_VERSION = "2.3.0"`：限定 SDK 已适配的 release tag（正式版）。
- `DLL_BUILD = "26G02"`：默认原生构建号。
- 下载器只在 `v2.3.0` tag 内选择最新 build，不自动跨到其它 minor / major 版本。
- 仅 Windows：按 Python 解释器架构下载 `x86`、`x64` 或 `arm64` zip，加载 `JadeView_{arch}.dll`。

已确认的 v2.3.0 资产（**只有 Windows**）：

```text
JadeView_win_x86_v2.3.0.26G02.zip
JadeView_win_x64_v2.3.0.26G02.zip
JadeView_win_arm64_v2.3.0.26G02.zip
```

官方正式版暂未提供 Linux 原生库（仍在开发中），因此本次升级**移除了 SDK 中的 Linux 支持与相关说明**。

## 2. 相对 beta.10 的变化

正式版的对外 API 面与 beta.10 一致，SDK 在 beta.10 阶段已完成全部绑定与封装，本次升级**无破坏性 API 变更**，主要为：

- 构建号 `26G01` -> `26G02`；release tag 由预发布 `v2.3.0-beta.10` 收敛为正式 `v2.3.0`。
- 原生侧 beta.11 修复（纯原生，无需改 Python）：
  - 修复 `window-created` 回调中立即调用 `get_window_theme` 恒返回 0 的问题；
  - 修复未指定主题窗口 `get_window_theme` 返回值与实际外观不符的问题（跟随系统主题的窗口现在返回系统当前实际主题）。
- `jade_ntp_now` 的 `ntp_server` 参数（ABI 变更）在 beta.10 阶段已按 `const char*` 绑定，正式版无需再改。

本次 SDK 调整清单：

- 版本升级：`__version__`、`pyproject.toml` `version`、`DLL_API_VERSION`、`DLL_BUILD` 全部升到正式版。
- 移除 Linux：下载器去掉 `linux` 平台分支与 `tar.gz` 解压路径；`window.py` 去掉 Linux `drag-drop` 段错误守卫；`pyproject.toml` 去掉 Linux 分类器与 `*.so` artifact；README / examples 去掉 Linux 介绍；删除 `examples/linux_demo`。
- 新增 `Storage.get_str()`：与 `set_str()` 配对，强制按纯字符串读取（底层 `yaml_get_str`，读取后经 `jade_text_free` 释放）。

## 3. v2.3.0 能力总览

窗口与系统集成：

- `get_window_id` / `get_window_hwnd`
- `set_window_skip_taskbar` / `set_window_no_activate`
- `set_window_level`（topmost / normal / bottom / desktop）
- `set_login_autostart` / `get_login_autostart`
- `get_file_icon`
- `jade_ntp_now`（含 `ntp_server` 参数）

YAML 存储：

- `yaml_set` / `yaml_set_str`
- `yaml_get` / `yaml_get_str` / `yaml_get_all`
- `yaml_has` / `yaml_delete` / `yaml_clear` / `yaml_delete_file`
- `yaml_keys` / `yaml_len`

前端能力：`jade-region-drag` / `jade-region-no-drag` 自定义窗口拖动区（纯 HTML 属性，示例见 `examples/v23_demo`）。

Python 高层接口继续通过 `Storage`、`System` 和 `Window` 暴露这些能力。

## 4. 验证命令

下载并确认原生库：

```bash
jadeui-download
jadeui-download --check
python -c "from jadeui import __version__, DLL_API_VERSION, DLL_BUILD, System; print(__version__, DLL_API_VERSION, DLL_BUILD, System.jadeview_version())"
```

开发侧静态检查与构建：

```bash
uv run ruff format --check jadeui examples
uv run ruff check jadeui examples
python -m compileall -q jadeui examples
uv build
```

## 5. 已知限制

### IPC 消息上限

精确 `1MiB` 的 payload 在加上 channel、字段名和 JSON 封装后会超过 JadeView bridge 的消息上限，`jade.invoke` 会正常拒绝且不进入 Python handler。

建议：

- 单次业务 payload 控制在 `1000KB` 以内；
- 大数据使用分片、临时文件或资源 URL；
- 不把 `1023KB` 的边界结果当作生产安全余量。

## 6. 升级注意事项

- YAML API 应在 JadeView 初始化完成、data directory 就绪后调用。
- 正式版 `v2.3.0` 下 SDK 仅在同 tag 内自动更新 build，不跨 tag 更新原生库。
- 当前 SDK 仅支持 Windows；Linux 原生库待官方稳定后再行适配。
