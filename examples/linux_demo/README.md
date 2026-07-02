# JadeUI Linux / WSLg Diagnostic Demo

这个示例用于验证 JadeView Linux/WSLg 运行时能力，尤其是 IPC payload 行为。

## 运行

```bash
cd ~/projects/meto/Jadeui
source .venv-linux/bin/activate
JADEUI_IPC_DEBUG=1 WEBKIT_DISABLE_DMABUF_RENDERER=1 LIBGL_ALWAYS_SOFTWARE=1 python examples/linux_demo/app.py
```

## 判断 IPC payload 问题

页面里的 **IPC payload 探针** 会分别调用：

- `jade.invoke("ipcProbe")`
- `jade.invoke("ipcProbe", "hello-linux")`
- `jade.invoke("ipcProbe", JSON.stringify({...}))`
- `jade.invoke("ipcProbe", {...})`
- `jade.invoke("ipcProbe", 2309)`
- `jade.invoke("ipcProbe:channel")`

已知 WSLg 复测结果：

- 无 payload 调用会进入 Python，`message` 为字面量 `null`，这只是 baseline。
- 带 payload 调用也会进入 Python，但 `message` 仍为字面量 `null`，说明 payload 在进入 Python SDK 之前已经丢失。
- channel-only 调用可以作为固定动作的临时兼容方式。

如果页面显示 `invoke 调用失败`，但终端中能看到 `[ipc] <- channel=...` 和 `[ipc] -> channel=... result=...`，说明后端 handler 已执行，问题在 JadeView Linux bridge 的 invoke 返回路径。这个 demo 会通过 `jade.on("linuxDemo:result")` 接收后端 `ipc.send()` 推送，避免把返回路径问题误判成后端未执行。

固定动作建议使用 `channel:action` 形式，例如 `setLevelLinux:topmost`。任意业务 payload 仍需要等待上游修复或在原生 Linux 桌面复测。
