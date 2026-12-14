"""
JadeUI System Tray API

系统托盘图标（JadeView 3.x）。

3.x 只保留托盘图标本身（创建/图标/提示/显示/点击事件），移除了托盘菜单接口。
托盘右键菜单请改用 3.x 的菜单方案：在 ``tray-event`` 中按需调用菜单弹出，
或由页面使用 Web SDK 的 Menu。

Example:
    from jadeui import Tray

    tray = Tray()
    tray.set_icon("C:/path/to/icon.ico")
    tray.set_tooltip("我的应用")
    tray.on_click(lambda event: print(event))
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
        """托盘菜单在 JadeView 3.x 已移除，此方法不再生效

        3.x 不再提供 ``tray_set_menu_items``，托盘右键菜单改由 3.x 的菜单方案处理：
        在 ``on_click("right")`` 回调里按需弹出菜单，或由页面使用 Web SDK 的 Menu。
        为兼容旧代码保留该签名，只输出一次告警。
        """
        if not getattr(self, "_menu_warned", False):
            logger.warning(
                "JadeView 3.x 已移除托盘菜单接口，set_menu 不再生效；"
                "请在托盘点击回调中按需弹出菜单（3.x 菜单方案）"
            )
            self._menu_warned = True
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
