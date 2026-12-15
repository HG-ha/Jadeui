"""
JadeUI v2.3 能力演示

展示 JadeView 2.3 适配后的常用能力：
- YAML 存储（读写 / 强制字符串 / 清空）
- 窗口：HWND、跳过任务栏、不抢焦点、窗口层级
- 系统：文件图标、开机自启状态、NTP、打印机列表
- 拖拽：drag-drop 阶段事件
- 自定义标题栏：data-drag-handle / data-no-drag

运行方式:
    python examples/v23_demo/app.py
"""

from __future__ import annotations

import json
import sys
import time
from typing import List, Optional

from jadeui import (
    DLL_API_VERSION,
    DLL_BUILD,
    IPCManager,
    JadeUIApp,
    LocalServer,
    Storage,
    System,
    Window,
    __version__,
)

app = JadeUIApp()
ipc = IPCManager()
server = LocalServer()
window: Optional[Window] = None

# UI 状态（仅演示用）
skip_taskbar = False
no_activate = False
window_level = "normal"
drop_events: List[dict] = []


def ok(**data) -> str:
    return json.dumps({"ok": True, **data}, ensure_ascii=False)


def win() -> Window:
    if window is None or window.id is None:
        raise RuntimeError("窗口尚未就绪")
    return window


@ipc.on("windowAction")
def handle_window_action(_window_id: int, action: str) -> str:
    w = win()
    if action == "close":
        w.close()
    elif action == "minimize":
        w.minimize()
    elif action == "maximize":
        w.restore() if w.is_maximized else w.maximize()
    return ok(action=action)


@ipc.on("versionInfo")
def handle_version_info(_window_id: int, _message: str) -> str:
    return ok(
        sdk=__version__,
        apiVersion=DLL_API_VERSION,
        build=DLL_BUILD,
        jadeview=System.jadeview_version(),
        webview=System.webview_version(),
    )


@ipc.on("storageWrite")
def handle_storage_write(_window_id: int, _message: str) -> str:
    stamp = int(time.time())
    Storage.set(
        "v23_demo",
        "profile",
        {
            "name": "JadeUI v2.3 demo",
            "updatedAt": stamp,
            "features": ["yaml", "window-level", "file-icon"],
        },
    )
    Storage.set_str("v23_demo", "note", "literal string: true")
    return ok(data=Storage.get_all("v23_demo", {}))


@ipc.on("storageRead")
def handle_storage_read(_window_id: int, _message: str) -> str:
    return ok(
        data=Storage.get_all("v23_demo", {}),
        keys=Storage.keys("v23_demo"),
        profileKeys=Storage.keys("v23_demo", "profile"),
        profileLen=Storage.length("v23_demo", "profile"),
        hasNote=Storage.has("v23_demo", "note"),
        note=Storage.get_str("v23_demo", "note"),
    )


@ipc.on("storageClear")
def handle_storage_clear(_window_id: int, _message: str) -> str:
    return ok(deleted=Storage.delete_file("v23_demo"), data=Storage.get_all("v23_demo", {}))


@ipc.on("hwndInfo")
def handle_hwnd_info(_window_id: int, _message: str) -> str:
    w = win()
    hwnd = w.get_hwnd()
    return ok(
        windowId=w.id,
        hwnd=hwnd,
        resolvedId=Window.get_id_from_hwnd(hwnd) if hwnd else 0,
    )


@ipc.on("toggleSkipTaskbar")
def handle_toggle_skip_taskbar(_window_id: int, _message: str) -> str:
    global skip_taskbar
    skip_taskbar = not skip_taskbar
    win().set_skip_taskbar(skip_taskbar)
    return ok(skipTaskbar=skip_taskbar)


@ipc.on("toggleNoActivate")
def handle_toggle_no_activate(_window_id: int, _message: str) -> str:
    global no_activate
    no_activate = not no_activate
    win().set_no_activate(no_activate)
    return ok(noActivate=no_activate)


@ipc.on("setWindowLevel")
def handle_set_window_level(_window_id: int, level: str) -> str:
    global window_level
    window_level = level
    win().set_level(level)
    return ok(level=level)


@ipc.on("fileIcon")
def handle_file_icon(_window_id: int, _message: str) -> str:
    w = win()
    icon = System.get_file_icon(sys.executable, size=64, window_id=w.id or 0, ttl_seconds=60)
    return ok(python=sys.executable, icon=icon)


@ipc.on("autostartStatus")
def handle_autostart_status(_window_id: int, _message: str) -> str:
    return ok(enabled=System.get_login_autostart())


@ipc.on("ntpNow")
def handle_ntp_now(_window_id: int, message: str) -> str:
    server_name = message.strip() or None
    return ok(server=server_name or "default", utcMs=System.ntp_now(server_name))


@ipc.on("systemExtras")
def handle_system_extras(_window_id: int, _message: str) -> str:
    printers = System.printer_list()
    converted = System.gbk_to_utf8("你好 JadeUI".encode("gbk"))
    return ok(
        locale=System.locale(),
        printerCount=len(printers),
        printers=printers[:5],
        gbkRoundtrip=converted.decode("utf-8") if converted else None,
    )


@ipc.on("dropEvents")
def handle_drop_events(_window_id: int, _message: str) -> str:
    return ok(events=drop_events[-8:])


@app.on_ready
def on_ready() -> None:
    global window

    url = server.start("v23_demo")
    print(f"JadeUI {__version__} / JadeView {System.jadeview_version()}")
    print(f"本地资源: {url}")

    window = Window(
        title="JadeUI v2.3 Demo",
        width=940,
        height=700,
        url=f"{url}/index.html",
        remove_titlebar=True,
        drag_regions=True,
        min_width=760,
        min_height=560,
    )

    @window.on_drag_drop
    def on_drag_drop(data: dict) -> None:
        item = {
            "type": data.get("type", "drop"),
            "paths": data.get("paths", data.get("files", [])),
            "x": data.get("x", 0),
            "y": data.get("y", 0),
        }
        drop_events.append(item)
        if window and window.id is not None:
            ipc.send(window.id, "dragDropEvent", json.dumps(item, ensure_ascii=False))

    window.show()


if __name__ == "__main__":
    app.initialize()
    app.run()
