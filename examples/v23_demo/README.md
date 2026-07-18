# JadeUI v2.3 Demo

演示 JadeView v2.3 适配后的常用能力：

- YAML 存储：写入、读取（含 `get_str`）、列 key、清理
- 窗口：HWND、跳过任务栏、不抢焦点、窗口层级
- 系统：文件图标、开机自启状态、NTP、打印机列表
- 拖拽：`drag-drop` 阶段事件
- 自定义标题栏：`jade-region-drag` / `jade-region-no-drag`

## 运行

```bash
python examples/v23_demo/app.py
```

写法与其它示例一致：`JadeUIApp` + `LocalServer` + `IPCManager`，在 `@app.on_ready` 里创建窗口。

`Skip Taskbar`、`No Activate`、窗口层级和拖拽需要手动观察；`NTP` 依赖本机网络。
