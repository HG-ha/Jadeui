"""
JadeUI System Tray API

系统托盘图标（JadeView 3.x）。

3.x 只保留托盘图标本身（创建/图标/提示/显示/点击事件），没有常驻托盘菜单接口。
:meth:`Tray.set_menu` 保存菜单声明，在收到 ``right-click`` 时用 ``Menu.popup``
弹出，用法与旧版一致。

Example:
    from jadeui import Tray

    tray = Tray()
    tray.set_icon("C:/path/to/icon.ico")
    tray.set_tooltip("我的应用")
    tray.set_menu([
        {"key": "open", "label": "打开主界面", "on_click": lambda: print("open")},
        {"type": "separator", "key": "sep"},
        {"key": "quit", "label": "退出", "danger": True, "on_click": lambda: print("quit")},
    ])
    tray.show()
"""

from __future__ import annotations

import ctypes
import json
import logging
from typing import Any, Callable, Dict, List, Optional

from .core import DLLManager
from .core.types import GenericWindowEventCallback

logger = logging.getLogger(__name__)


class Tray:
    """系统托盘图标（JadeView 3.x）

    需要在 JadeView 初始化、消息循环运行后使用（通常在 app ready 之后创建）。
    3.x 不含托盘菜单接口，详见 :meth:`set_menu`。
    """

    # tray-event 事件回调（全局注册一次）
    _event_registered: bool = False
    _cb_refs: List[Any] = []
    # tray_id -> Tray 实例，用于事件分发
    _instances: Dict[int, "Tray"] = {}

    def __init__(self) -> None:
        self._dll = DLLManager()
        if not self._dll.is_loaded():
            self._dll.load()

        if not self._dll.has_function("tray_create"):
            logger.warning("tray_create 不可用，需要 JadeView 3.x")
            self.id = 0
        else:
            self.id = int(self._dll.tray_create())

        self._click_callback: Optional[Callable[[str], None]] = None
        # 右键托盘时弹出的菜单声明（3.x 由 Menu.popup 弹出）
        self._menu_items: List[Dict[str, Any]] = []

        if self.id:
            Tray._instances[self.id] = self
            self._ensure_event_handler()

    # ---------- 基本属性 ----------

    def set_tooltip(self, text: str) -> "Tray":
        """设置悬浮提示文本"""
        if self.id:
            self._dll.tray_set_tooltip(self.id, text.encode("utf-8"))
        return self

    def set_icon(self, icon_path: str) -> "Tray":
        """从文件设置托盘图标"""
        if self.id:
            self._dll.tray_set_icon_from_file(self.id, icon_path.encode("utf-8"))
        return self

    def set_icon_from_bytes(self, data: bytes) -> "Tray":
        """从内存字节设置托盘图标"""
        if self.id and self._dll.has_function("set_tray_icon_from_data"):
            arr = (ctypes.c_uint8 * len(data)).from_buffer_copy(data)
            self._dll.set_tray_icon_from_data(self.id, arr, len(data))
        return self

    def show(self) -> "Tray":
        """显示托盘图标"""
        if self.id:
            self._dll.tray_set_visible(self.id, 1)
        return self

    def hide(self) -> "Tray":
        """隐藏托盘图标"""
        if self.id:
            self._dll.tray_set_visible(self.id, 0)
        return self

    def destroy(self) -> None:
        """销毁托盘图标"""
        if self.id:
            self._dll.tray_destroy(self.id)
            Tray._instances.pop(self.id, None)
            self.id = 0

    def on_click(self, callback: Callable[[str], None]) -> "Tray":
        """设置托盘图标点击回调

        回调接收事件类型字符串（如 "left" / "right" / "double"，具体以底层为准）。
        """
        self._click_callback = callback
        return self

    # ---------- 菜单 ----------

    def set_menu(self, items: List[Dict[str, Any]]) -> "Tray":
        """设置托盘菜单（JadeView 3.x 语义：右键托盘时弹出）

        3.x 没有常驻托盘菜单接口，这里把声明保存下来，在收到 ``right-click``
        时用 ``Menu.popup`` 弹出。菜单项字段与 :meth:`jadeui.Menu.popup` 一致：
        ``label`` / ``type``（normal/separator/checkbox/radio/submenu/group）/
        ``children`` / ``on_click`` / ``disabled`` / ``checked`` / ``danger`` /
        ``accelerator`` / ``icon_path`` / ``icon_codepoint``。

        传入空列表表示不再弹出菜单。
        """
        self._menu_items = list(items or [])
        return self

    # ---------- 事件 ----------

    @classmethod
    def _ensure_event_handler(cls) -> None:
        if cls._event_registered:
            return
        dll = DLLManager()

        @GenericWindowEventCallback
        def _on_tray_event(window_id: int, data: bytes):
            cls._dispatch_click(data)

        cls._cb_refs.append(_on_tray_event)
        dll.jade_on(b"tray-event", ctypes.cast(_on_tray_event, ctypes.c_void_p))
        cls._event_registered = True

    @staticmethod
    def _parse(data: bytes) -> dict:
        try:
            d = json.loads(data.decode("utf-8")) if data else {}
            return d if isinstance(d, dict) else {}
        except (ValueError, UnicodeDecodeError):
            return {}

    @classmethod
    def _dispatch_click(cls, data: bytes) -> None:
        d = cls._parse(data)
        tray_id = d.get("tray_id") or d.get("trayId")
        event = d.get("event") or d.get("type") or ""
        instances = (
            [cls._instances[tray_id]]
            if tray_id in cls._instances
            else list(cls._instances.values())
        )
        for inst in instances:
            if inst._click_callback:
                try:
                    inst._click_callback(event)
                except Exception as e:
                    logger.error(f"托盘点击回调异常: {e}")
            # 3.x 没有常驻托盘菜单：右键时按声明弹出
            if inst._menu_items and event in ("right-click", "double-click-right"):
                try:
                    from .menu import Menu

                    Menu.popup(inst._menu_items)
                except Exception as e:
                    logger.error(f"托盘菜单弹出失败: {e}")
