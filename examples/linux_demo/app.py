"""
Linux / WSLg diagnostic demo for JadeUI v2.3.

This demo intentionally keeps two kinds of IPC calls:
- stable channel-only calls, used by Linux-compatible feature buttons;
- payload probe calls, used to verify whether JadeView forwards
  jade.invoke(channel, payload) correctly on the current runtime.
"""

from __future__ import annotations

import json
import os
import platform
import sys
import time
from typing import Any

HERE = os.path.dirname(__file__)
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from jadeui import (  # noqa: E402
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

state: dict[str, Any] = {
    "win": None,
    "skip_taskbar": False,
    "no_activate": False,
    "level": "normal",
}
RESULT_CHANNEL = "linuxDemo:result"


def respond(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False)


def publish(window_id: int, title: str, result: dict[str, Any]) -> str:
    envelope = {"title": title, "result": result}
    if window_id:
        ipc.send(window_id, RESULT_CHANNEL, respond(envelope))
    return respond(envelope)


def current_window() -> Window:
    win = state.get("win")
    if not isinstance(win, Window):
        raise RuntimeError("Window is not ready")
    return win


def parse_message(message: str) -> Any:
    if message == "":
        return ""
    try:
        return json.loads(message)
    except json.JSONDecodeError:
        return message


@ipc.on("envInfo")
def env_info(window_id: int, _message: str) -> str:
    dll = current_window().dll_manager
    return publish(
        window_id,
        "环境与原生能力",
        {
            "sdk": __version__,
            "apiVersion": DLL_API_VERSION,
            "build": DLL_BUILD,
            "jadeview": System.jadeview_version(),
            "webview": System.webview_version(),
            "platform": sys.platform,
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python": sys.version.split()[0],
            "executable": sys.executable,
            "dllPath": str(dll.dll_path),
            "hasFileIcon": dll.has_function("get_file_icon"),
            "hasSkipTaskbar": dll.has_function("set_window_skip_taskbar"),
            "hasNoActivate": dll.has_function("set_window_no_activate"),
            "hasWindowLevel": dll.has_function("set_window_level"),
        },
    )


def make_probe_result(title: str, message: str, expected: str, has_payload: bool) -> dict[str, Any]:
    parsed = parse_message(message)
    if has_payload:
        note = (
            "This call passed a payload. If receivedRaw is null, the payload was lost "
            "before Python received the IPC callback."
        )
    else:
        note = (
            "This call intentionally passed no payload. A null message is the Linux "
            "baseline and is not a payload-loss signal by itself."
        )
    return {
        "probe": title,
        "expected": expected,
        "hasPayload": has_payload,
        "receivedRaw": message,
        "receivedType": type(parsed).__name__,
        "receivedParsed": parsed,
        "length": len(message),
        "isEmpty": message == "",
        "isLiteralNull": message == "null",
        "note": note,
    }


@ipc.on("ipcProbe")
def ipc_probe(window_id: int, message: str) -> str:
    return publish(
        window_id,
        "IPC probe: generic",
        make_probe_result("generic", message, "caller-defined payload", True),
    )


for _probe_channel, _probe_title, _probe_expected, _has_payload in (
    ("ipcProbe:noPayload", "no payload", "no payload", False),
    ("ipcProbe:string", "string payload", "hello-linux", True),
    ("ipcProbe:jsonString", "json string payload", '{"source":"linux-demo",...}', True),
    ("ipcProbe:object", "object payload", '{source:"linux-demo",...}', True),
    ("ipcProbe:number", "number payload", "2309", True),
):

    @ipc.on(_probe_channel)
    def ipc_probe_case(
        window_id: int,
        message: str,
        title: str = _probe_title,
        expected: str = _probe_expected,
        has_payload: bool = _has_payload,
    ) -> str:
        return publish(
            window_id,
            f"IPC probe: {title}",
            make_probe_result(title, message, expected, has_payload),
        )


@ipc.on("ipcProbe:channel")
def ipc_probe_channel(window_id: int, _message: str) -> str:
    return publish(
        window_id,
        "IPC probe: channel carrying data",
        {
            "receivedRaw": "",
            "receivedType": "channel",
            "receivedParsed": "ok",
            "length": 0,
            "isEmpty": True,
            "isLiteralNull": False,
            "note": "Channel-only invoke succeeded. This is the recommended Linux-safe path for fixed actions.",
        },
    )


@ipc.on("storageWriteLinux")
def storage_write(window_id: int, _message: str) -> str:
    ok = Storage.set(
        "linux_demo",
        "lastRun",
        {
            "time": int(time.time()),
            "platform": sys.platform,
            "machine": platform.machine(),
        },
    )
    return publish(window_id, "写入 YAML", {"ok": bool(ok), "data": Storage.get_all("linux_demo", {})})


@ipc.on("storageReadLinux")
def storage_read(window_id: int, _message: str) -> str:
    return publish(
        window_id,
        "读取 YAML",
        {"data": Storage.get_all("linux_demo", {}), "keys": Storage.keys("linux_demo")},
    )


@ipc.on("fileIconLinux")
def file_icon(window_id: int, _message: str) -> str:
    win = current_window()
    icon_url = System.get_file_icon(sys.executable, size=64, window_id=win.id or 0, ttl_seconds=60)
    return publish(window_id, "文件图标", {"path": sys.executable, "icon": icon_url})


@ipc.on("toggleSkipTaskbarLinux")
def toggle_skip_taskbar(window_id: int, _message: str) -> str:
    win = current_window()
    state["skip_taskbar"] = not bool(state["skip_taskbar"])
    win.set_skip_taskbar(bool(state["skip_taskbar"]))
    return publish(window_id, "切换任务栏", {"skipTaskbar": state["skip_taskbar"]})


@ipc.on("toggleNoActivateLinux")
def toggle_no_activate(window_id: int, _message: str) -> str:
    win = current_window()
    state["no_activate"] = not bool(state["no_activate"])
    win.set_no_activate(bool(state["no_activate"]))
    return publish(window_id, "切换不抢焦点", {"noActivate": state["no_activate"]})


def set_level(window_id: int, level: str) -> str:
    win = current_window()
    win.set_level(level)
    state["level"] = level
    return publish(window_id, f"窗口层级: {level}", {"level": level})


for _level_name in ("normal", "topmost", "bottom", "desktop"):

    @ipc.on(f"setLevelLinux:{_level_name}")
    def set_level_channel(_window_id: int, _message: str, level: str = _level_name) -> str:
        return set_level(_window_id, level)


@ipc.on("closeLinuxDemo")
def close_demo(_window_id: int, _message: str) -> str:
    win = current_window()
    win.close()
    return respond({"ok": True})


@app.on_ready
def on_ready() -> None:
    server = LocalServer()
    server_url = server.start("linuxdemo", os.path.join(HERE, "web"))
    win = Window(
        title="JadeUI Linux Diagnostic Demo",
        width=980,
        height=760,
        min_width=760,
        min_height=560,
        url=f"{server_url}/index.html?v={int(time.time())}",
    )
    state["win"] = win
    print(
        f"[ready] Linux demo: JadeUI SDK {__version__}, "
        f"JadeView {System.jadeview_version()}, WebView {System.webview_version()}",
        flush=True,
    )
    win.show()


app.run()
