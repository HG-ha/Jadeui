"""
JadeUI Native Menu / Context Menu API

原生菜单与右键菜单 (JadeView 2.x)。

官方约定：菜单项须在 ``context-menu`` 事件回调内创建，再调用
``jade_set_context_menu_items``；提前创建会失败（返回 0）。
本模块在收到右键事件时再按声明构建菜单。

Example:
    from jadeui import Menu, Window

    win = Window(title="Demo")

    Menu.attach_context_menu(win, [
        {"label": "刷新", "on_click": lambda: win.reload()},
        {"type": "separator"},
        {"type": "native", "label": "copy"},  # WebView2 原生项 (kind=5)
        {"label": "开发者工具", "on_click": lambda: win.open_devtools()},
        {"label": "更多", "children": [
            {"label": "关于", "on_click": lambda: win.show_about()},
        ]},
    ])
    win.run()
"""

from __future__ import annotations

import ctypes
import json
import logging
from typing import Any, Callable, Dict, List, Optional, Union

from .core import DLLManager
from .core.types import GenericWindowEventCallback

logger = logging.getLogger(__name__)

# jade_menu_item_create kind 取值
KIND_NORMAL = 0
KIND_SEPARATOR = 1
KIND_CHECKBOX = 2
KIND_RADIO = 3
KIND_SUBMENU = 4
KIND_NATIVE = 5  # WebView2 默认菜单项，label 填原生 Name

_KIND_BY_NAME = {
    "normal": KIND_NORMAL,
    "separator": KIND_SEPARATOR,
    "divider": KIND_SEPARATOR,
    "checkbox": KIND_CHECKBOX,
    "radio": KIND_RADIO,
    "submenu": KIND_SUBMENU,
    "native": KIND_NATIVE,
    "default": KIND_NATIVE,
}

MenuItemSpec = Dict[str, Any]
MenuItems = Union[List[MenuItemSpec], Callable[[dict], List[MenuItemSpec]]]


class Menu:
    """原生菜单管理（JadeView 2.x）

    使用 :meth:`attach_context_menu` 声明菜单；真正的 ``jade_menu_item_create``
    在 ``context-menu`` 回调里执行，符合官方流程。
    """

    KIND_NORMAL = KIND_NORMAL
    KIND_SEPARATOR = KIND_SEPARATOR
    KIND_CHECKBOX = KIND_CHECKBOX
    KIND_RADIO = KIND_RADIO
    KIND_SUBMENU = KIND_SUBMENU
    KIND_NATIVE = KIND_NATIVE

    _callbacks: Dict[int, Callable[[], None]] = {}  # item_id -> 回调
    _window_menus: Dict[int, List[int]] = {}  # window_id -> 上次创建的 menu_id
    _window_specs: Dict[int, MenuItems] = {}  # window_id -> 菜单声明
    _pending: Dict[int, tuple] = {}  # id(window_obj) -> (window, specs)
    _event_registered: bool = False
    _cb_refs: List[Any] = []
    _next_item_id: int = 1000

    @staticmethod
    def _dll() -> DLLManager:
        dll = DLLManager()
        if not dll.is_loaded():
            dll.load()
        return dll

    @classmethod
    def create_item(
        cls,
        label: str = "",
        on_click: Optional[Callable[[], None]] = None,
        kind: int = KIND_NORMAL,
        parent_menu_id: int = 0,
        enabled: bool = True,
        checked: bool = False,
        item_id: Optional[int] = None,
    ) -> int:
        """创建一个菜单项，返回 menu_id（0=失败）

        注意：按官方文档，应在 ``context-menu`` 回调内调用；
        应用层一般使用 :meth:`attach_context_menu` 即可。
        """
        dll = cls._dll()
        if not dll.has_function("jade_menu_item_create"):
            logger.warning("jade_menu_item_create 不可用，需要 JadeView 2.x")
            return 0

        if item_id is None:
            cls._next_item_id += 1
            item_id = cls._next_item_id

        menu_id = int(
            dll.jade_menu_item_create(
                label.encode("utf-8"),
                int(kind),
                int(parent_menu_id),
                int(item_id),
            )
        )
        if not menu_id:
            logger.debug(
                "jade_menu_item_create 返回 0 (label=%r kind=%s parent=%s)",
                label,
                kind,
                parent_menu_id,
            )
            return 0

        if on_click is not None and kind != KIND_NATIVE:
            cls._callbacks[int(item_id)] = on_click
            cls._ensure_event_handler()
        if not enabled and kind != KIND_NATIVE:
            dll.jade_menu_item_set_enabled(menu_id, 0)
        if checked and kind in (KIND_CHECKBOX, KIND_RADIO):
            dll.jade_menu_item_set_checked(menu_id, 1)
        return menu_id

    @classmethod
    def set_enabled(cls, menu_id: int, enabled: bool = True) -> bool:
        dll = cls._dll()
        if not dll.has_function("jade_menu_item_set_enabled"):
            return False
        return dll.jade_menu_item_set_enabled(menu_id, 1 if enabled else 0) == 1

    @classmethod
    def set_checked(cls, menu_id: int, checked: bool = True) -> bool:
        dll = cls._dll()
        if not dll.has_function("jade_menu_item_set_checked"):
            return False
        return dll.jade_menu_item_set_checked(menu_id, 1 if checked else 0) == 1

    @classmethod
    def destroy(cls, menu_id: int) -> bool:
        dll = cls._dll()
        if not dll.has_function("jade_menu_item_destroy"):
            return False
        return dll.jade_menu_item_destroy(menu_id) == 1

    @classmethod
    def _build_items(
        cls, items: List[MenuItemSpec], parent_menu_id: int = 0
    ) -> List[int]:
        """在 context-menu 回调内递归构建菜单项，返回该层级的 menu_id 列表。"""
        ids: List[int] = []
        for it in items:
            children = it.get("children")
            t = it.get("type")
            if t is None:
                t = "submenu" if children else "normal"
            kind = _KIND_BY_NAME.get(str(t), KIND_NORMAL)
            # native 项：label 填 WebView2 Name（如 copy / reload）
            label = it.get("label", "") or it.get("name", "")
            mid = cls.create_item(
                label=label,
                on_click=it.get("on_click"),
                kind=kind,
                parent_menu_id=parent_menu_id,
                enabled=not it.get("disabled", False),
                checked=bool(it.get("checked", False)),
                item_id=it.get("item_id"),
            )
            if mid and children:
                cls._build_items(children, mid)
            if mid:
                ids.append(mid)
        return ids

    @classmethod
    def attach_context_menu(
        cls,
        window: Union[int, Any],
        items: MenuItems,
    ) -> None:
        """为窗口绑定右键菜单（延迟到 context-menu 事件中创建）

        Args:
            window: Window 实例或 window_id
            items: 菜单项列表，或 ``(context_dict) -> list`` 动态构建函数。
                   字段：``label`` / ``on_click`` / ``type`` / ``children`` /
                   ``disabled`` / ``checked`` / ``item_id``。
                   ``type="native"`` 时 ``label`` 为 WebView2 原生 Name。
        """
        cls._ensure_event_handler()
        if isinstance(window, int):
            cls._window_specs[window] = items
            return

        wid = getattr(window, "id", None)
        if wid:
            cls._window_specs[int(wid)] = items
        # 窗口可能尚未 create：同时记 pending，待右键时按对象 id 解析
        cls._pending[id(window)] = (window, items)

    @classmethod
    def show_context_menu(cls, window: Union[int, Any], menu_ids: List[int]) -> bool:
        """立即为窗口设置要显示的右键菜单项（在 context-menu 回调中调用）"""
        dll = cls._dll()
        if not dll.has_function("jade_set_context_menu_items"):
            return False
        window_id = int(getattr(window, "id", window) or 0)
        if not menu_ids:
            return False
        arr = (ctypes.c_uint32 * len(menu_ids))(*menu_ids)
        return dll.jade_set_context_menu_items(window_id, arr, len(menu_ids)) == 1

    @classmethod
    def _resolve_specs(cls, window_id: int) -> Optional[MenuItems]:
        specs = cls._window_specs.get(int(window_id))
        if specs is not None:
            return specs
        for _oid, (win, items) in list(cls._pending.items()):
            wid = getattr(win, "id", None)
            if wid is not None and int(wid) == int(window_id):
                cls._window_specs[int(window_id)] = items
                return items
        return None

    @classmethod
    def _destroy_window_menus(cls, window_id: int) -> None:
        for mid in cls._window_menus.pop(int(window_id), []):
            try:
                cls.destroy(mid)
            except Exception:
                pass

    # ---------- 事件 ----------

    @classmethod
    def _ensure_event_handler(cls) -> None:
        if cls._event_registered:
            return
        dll = cls._dll()

        @GenericWindowEventCallback
        def _on_clicked(window_id: int, data: bytes):
            cls._dispatch_click(data)
            return None

        @GenericWindowEventCallback
        def _on_context(window_id: int, data: bytes):
            cls._on_context_menu(window_id, data)
            return None

        cls._cb_refs.extend([_on_clicked, _on_context])
        dll.jade_on(b"menu-item-clicked", ctypes.cast(_on_clicked, ctypes.c_void_p))
        dll.jade_on(b"context-menu", ctypes.cast(_on_context, ctypes.c_void_p))
        cls._event_registered = True

    @staticmethod
    def _parse_context(data: bytes) -> dict:
        try:
            d = json.loads(data.decode("utf-8")) if data else {}
            return d if isinstance(d, dict) else {}
        except (ValueError, UnicodeDecodeError):
            return {}

    @classmethod
    def _dispatch_click(cls, data: bytes) -> None:
        # 官方：event_data 为创建时传入的 item_id 字符串；兼容 JSON 形态
        text = data.decode("utf-8") if data else ""
        item_id: Optional[int] = None
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                raw = parsed.get("item_id", parsed.get("itemId", parsed.get("id")))
                if raw is not None:
                    item_id = int(raw)
            elif isinstance(parsed, (int, float)):
                item_id = int(parsed)
            elif isinstance(parsed, str) and parsed.strip().lstrip("-").isdigit():
                item_id = int(parsed.strip())
        except (ValueError, TypeError):
            pass
        if item_id is None:
            try:
                item_id = int(text.strip())
            except (ValueError, TypeError):
                logger.debug("无法解析 menu-item-clicked: %r", text)
                return

        cb = cls._callbacks.get(item_id)
        if cb:
            try:
                cb()
            except Exception as e:
                logger.error(f"菜单回调异常: {e}")

    @classmethod
    def _on_context_menu(cls, window_id: int, data: bytes) -> None:
        """在右键回调内创建菜单并交给原生弹出。"""
        specs = cls._resolve_specs(int(window_id))
        if specs is None:
            return

        ctx = cls._parse_context(data)
        try:
            items = specs(ctx) if callable(specs) else specs
        except Exception as e:
            logger.error(f"动态构建右键菜单失败: {e}")
            return

        if not items:
            return

        # 销毁上一次为该窗口创建的项，避免泄漏
        cls._destroy_window_menus(int(window_id))
        top_ids = cls._build_items(list(items), 0)
        cls._window_menus[int(window_id)] = top_ids
        if top_ids:
            ok = cls.show_context_menu(window_id, top_ids)
            if not ok:
                logger.warning(
                    "jade_set_context_menu_items 失败 (window_id=%s, count=%s)",
                    window_id,
                    len(top_ids),
                )
