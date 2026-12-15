"""
JadeUI Native Menu / Context Menu API

原生右键菜单（JadeView 3.x 声明式模板）。

3.x 移除了命令式菜单项 API（``jade_menu_item_create`` 等），改为一次性提交
菜单模板：``jade_webview_set_context_menu(webview_id, items, count)``。
本模块把 jadeui 的声明式列表转换成模板并挂到窗口的默认 WebView，
点击由运行库通过 ``context-menu-click`` 事件回传。

Example:
    from jadeui import Menu, Window

    win = Window(title="Demo")

    Menu.attach_context_menu(win, [
        {"label": "刷新", "on_click": lambda: win.reload()},
        {"type": "separator"},
        {"type": "native", "label": "copy"},  # 原生角色 (role)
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
from .core.types import (
    GenericWindowEventCallback,
    JadeContextMenuItemDesc,
    JadeMenuItemDesc,
)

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

# JadeView 3.x 声明式菜单 kind 取值：0 命令 / 1 子菜单 / 2 分隔线 / 3 复选 / 4 单选
_V3_KIND_BY_NAME = {
    "normal": 0,
    "separator": 2,
    "divider": 2,
    "checkbox": 3,
    "radio": 4,
    "submenu": 1,
}

MenuItemSpec = Dict[str, Any]
MenuItems = Union[List[MenuItemSpec], Callable[[dict], List[MenuItemSpec]]]


class Menu:
    """原生右键菜单管理（JadeView 3.x）

    使用 :meth:`attach_context_menu` 声明菜单；本模块把声明转换成 3.x 的
    ``JadeContextMenuItemDesc`` 模板，挂到窗口默认 WebView 上。
    """
    KIND_NORMAL = KIND_NORMAL
    KIND_SEPARATOR = KIND_SEPARATOR
    KIND_CHECKBOX = KIND_CHECKBOX
    KIND_RADIO = KIND_RADIO
    KIND_SUBMENU = KIND_SUBMENU
    KIND_NATIVE = KIND_NATIVE

    _callbacks: Dict[str, Callable[[], None]] = {}  # item_id -> 回调
    _window_specs: Dict[int, List[MenuItemSpec]] = {}  # window_id -> 菜单声明
    _pending: Dict[int, tuple] = {}  # id(window_obj) -> (window, specs)
    _applied: Dict[int, bool] = {}  # window_id -> 模板已挂载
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
        """已废弃：JadeView 3.x 移除了命令式菜单项 API

        3.x 改为声明式模板（``jade_webview_set_context_menu`` 等），
        请改用 :meth:`attach_context_menu`。
        """
        logger.warning(
            "create_item 在 JadeView 3.x 已不可用，请改用 Menu.attach_context_menu"
        )
        return 0

    @classmethod
    def set_enabled(cls, menu_id: int, enabled: bool = True) -> bool:
        logger.warning("set_enabled 在 JadeView 3.x 已不可用（菜单为声明式模板）")
        return False

    @classmethod
    def set_checked(cls, menu_id: int, checked: bool = True) -> bool:
        logger.warning("set_checked 在 JadeView 3.x 已不可用（菜单为声明式模板）")
        return False

    @classmethod
    def destroy(cls, menu_id: int) -> bool:
        logger.warning("destroy 在 JadeView 3.x 已不可用（菜单为声明式模板）")
        return False

    @classmethod
    def _build_v3_items(
        cls,
        items: List[MenuItemSpec],
        parent_id: Optional[str] = None,
        depth: int = 0,
    ) -> List[JadeContextMenuItemDesc]:
        """把 jadeui 菜单声明转换成 3.x 的 JadeContextMenuItemDesc 列表"""
        if depth > 3:
            raise ValueError("菜单最多支持 3 层子菜单")

        rows: List[JadeContextMenuItemDesc] = []
        for it in items:
            children = it.get("children")
            t = it.get("type")
            if t is None:
                t = "submenu" if children else "normal"
            kind_name = str(t)
            is_native = kind_name in ("native", "default")
            kind = 1 if children else _V3_KIND_BY_NAME.get(
                "normal" if is_native else kind_name, 0
            )
            label = it.get("label", "") or it.get("name", "")

            cls._next_item_id += 1
            item_key = str(it.get("item_id") or f"jadeui-{cls._next_item_id}")
            callback = it.get("on_click")
            if callback is not None and not is_native:
                cls._callbacks[item_key] = callback

            disabled = bool(it.get("disabled", False)) or it.get("enabled", True) is False
            flags = int(disabled) | (int(bool(it.get("checked", False))) << 1)
            row = JadeContextMenuItemDesc(
                item_id=item_key.encode("utf-8"),
                parent_id=parent_id.encode("utf-8") if parent_id else None,
                label=str(label).encode("utf-8") if label else None,
                accelerator=(
                    str(it["accelerator"]).encode("utf-8")
                    if it.get("accelerator")
                    else None
                ),
                # 3.x 把 WebView2 原生项统一成 role（如 copy / paste / reload）
                role=str(label).encode("utf-8") if is_native and label else None,
                kind=kind,
                flags=flags,
            )
            _apply_icon(row, it)
            rows.append(row)
            if children:
                rows.extend(cls._build_v3_items(children, item_key, depth + 1))
        return rows

    @classmethod
    def attach_context_menu(
        cls,
        window: Union[int, Any],
        items: MenuItems,
    ) -> None:
        """为窗口绑定网页右键菜单（JadeView 3.x 声明式模板）

        Args:
            window: Window 实例或 window_id
            items: 菜单项列表，或 ``(context_dict) -> list`` 动态构建函数。
                   字段：``label`` / ``on_click`` / ``type`` / ``children`` /
                   ``disabled`` / ``checked`` / ``item_id`` / ``accelerator``。
                   ``type="native"`` 时 ``label`` 为原生动作名（如 copy / reload）。
        """
        cls._ensure_event_handler()
        if callable(items):
            # 3.x 的菜单是静态模板：动态函数只在附加时求值一次
            logger.debug("3.x 右键菜单为静态模板，动态构建函数仅在附加时求值一次")
            items = items({})

        specs = list(items or [])
        if isinstance(window, int):
            cls._window_specs[int(window)] = specs
            cls._schedule_apply(int(window))
            return

        wid = getattr(window, "id", None)
        if wid:
            cls._window_specs[int(wid)] = specs
            cls._schedule_apply(int(wid))
            return

        cls._pending[id(window)] = (window, specs)

        def _on_created(win: Any, _specs: List[MenuItemSpec] = specs) -> None:
            if getattr(win, "id", None):
                cls._window_specs[int(win.id)] = _specs
                cls._schedule_apply(int(win.id))

        try:
            window.on("created", _on_created)
        except Exception as e:
            logger.warning(f"无法监听窗口创建事件: {e}")

    @classmethod
    def _schedule_apply(cls, window_id: int, attempts: int = 50) -> None:
        """WebView 创建是异步的，轮询等待其就绪后再挂模板"""
        import threading
        import time

        if cls._applied.get(int(window_id)):
            return

        def worker() -> None:
            for _ in range(attempts):
                if cls._apply_context_menu(int(window_id)):
                    return
                time.sleep(0.1)
            logger.warning(f"右键菜单模板挂载超时 (window_id={window_id})")

        threading.Thread(target=worker, daemon=True).start()

    @classmethod
    def _apply_context_menu(cls, window_id: int) -> bool:
        """把已登记的声明挂到窗口默认 WebView 上"""
        dll = cls._dll()
        if not dll.has_function("jade_webview_set_context_menu"):
            logger.warning("jade_webview_set_context_menu 不可用，右键菜单需要 JadeView 3.x")
            return False
        specs = cls._window_specs.get(int(window_id))
        if not specs:
            return False

        view_id = 0
        if dll.has_function("get_default_webview"):
            view_id = int(dll.get_default_webview(int(window_id)) or 0)
        if not view_id:
            return False

        rows = cls._build_v3_items(list(specs))
        if not rows:
            return False
        array = (JadeContextMenuItemDesc * len(rows))(*rows)
        if dll.jade_webview_set_context_menu(view_id, array, len(rows)) != 1:
            logger.debug(
                "jade_webview_set_context_menu 失败 (window_id=%s, webview_id=%s, count=%s)",
                window_id,
                view_id,
                len(rows),
            )
            return False
        cls._applied[int(window_id)] = True
        logger.info(f"右键菜单已挂载 (window_id={window_id}, webview_id={view_id})")
        return True

    @classmethod
    def show_context_menu(cls, window: Union[int, Any], menu_ids: List[int]) -> bool:
        """兼容旧接口：3.x 模板挂载后由运行库自动在右键时弹出"""
        window_id = int(getattr(window, "id", window) or 0)
        if not window_id:
            return False
        return cls._apply_context_menu(window_id)

    # ---------- 菜单栏 / 弹出菜单（JadeView 3.x） ----------

    @classmethod
    def set_application_menu(cls, items: List[MenuItemSpec]) -> bool:
        """设置应用菜单栏；传空列表隐藏

        3.x 要求顶层项都是子菜单（``children``）。
        """
        dll = cls._dll()
        if not dll.has_function("jade_set_application_menu"):
            logger.warning("jade_set_application_menu 不可用，需要 JadeView 3.x")
            return False
        rows = build_menu_rows(list(items or []))
        array = (type(rows[0]) * len(rows))(*rows) if rows else None
        return dll.jade_set_application_menu(array, len(rows)) == 1

    @classmethod
    def set_window_menu(cls, window: Union[int, Any], items: List[MenuItemSpec]) -> bool:
        """设置窗口菜单栏；传空列表隐藏"""
        dll = cls._dll()
        window_id = int(getattr(window, "id", window) or 0)
        if not window_id or not dll.has_function("jade_window_set_menu"):
            return False
        rows = build_menu_rows(list(items or []))
        array = (type(rows[0]) * len(rows))(*rows) if rows else None
        return dll.jade_window_set_menu(window_id, array, len(rows)) == 1

    @classmethod
    def popup(
        cls,
        items: List[MenuItemSpec],
        window: Optional[Union[int, Any]] = None,
        x: Optional[int] = None,
        y: Optional[int] = None,
    ) -> bool:
        """弹出独立菜单；不传坐标时用鼠标位置"""
        from .core.types import JadeMenuPosition

        dll = cls._dll()
        if not dll.has_function("jade_menu_popup"):
            logger.warning("jade_menu_popup 不可用，需要 JadeView 3.x")
            return False
        rows = build_menu_rows(list(items or []))
        if not rows:
            return False
        array = (type(rows[0]) * len(rows))(*rows)
        window_id = int(getattr(window, "id", window) or 0) if window is not None else 0
        position = None
        if x is not None and y is not None:
            position = JadeMenuPosition(int(x), int(y))
        return (
            dll.jade_menu_popup(
                window_id,
                array,
                len(rows),
                ctypes.byref(position) if position is not None else None,
            )
            == 1
        )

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

        cls._cb_refs.append(_on_clicked)
        dll.jade_on(b"context-menu-click", ctypes.cast(_on_clicked, ctypes.c_void_p))
        # 菜单栏 / 弹出菜单的选中事件
        dll.jade_on(b"menu-command", ctypes.cast(_on_clicked, ctypes.c_void_p))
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
        # 3.x: context-menu-click 形如 {"window_id":1,"webview_id":2,"item_id":"..."}；
        # menu-command 可能是 JSON、纯文本 id，或 {"item_id": "..."}
        text = data.decode("utf-8", "replace") if data else ""
        try:
            parsed = json.loads(text)
        except (ValueError, TypeError):
            parsed = None
        if isinstance(parsed, dict):
            raw = parsed.get("item_id", parsed.get("itemId", parsed.get("id")))
        elif parsed is not None:
            raw = parsed
        else:
            raw = text
        if raw is None or raw == "":
            logger.debug("菜单事件缺少 item_id: %r", text)
            return

        cb = cls._callbacks.get(str(raw))
        if cb:
            try:
                cb()
            except Exception as e:
                logger.error(f"菜单回调异常: {e}")


def build_context_menu_rows(
    items: List[MenuItemSpec],
    parent_id: Optional[str] = None,
    depth: int = 0,
) -> List[JadeContextMenuItemDesc]:
    """把 jadeui 菜单声明转换成 3.x 的右键菜单模板行

    供 :meth:`jadeui.WebView.set_context_menu` 等直接复用。
    """
    return Menu._build_v3_items(list(items), parent_id, depth)


_MENU_KIND_BY_NAME = {
    "normal": 0,
    "command": 0,
    "submenu": 1,
    "separator": 2,
    "divider": 2,
    "checkbox": 3,
    "radio": 4,
}


def _apply_icon(desc: Any, item: MenuItemSpec) -> None:
    """按声明填充菜单项图标

    优先级：``icon_codepoint``（图标字体码点）> ``icon_data``（内嵌字节）>
    ``icon_path``（PNG/ICO 或字体文件路径）。
    """
    codepoint = int(item.get("icon_codepoint") or 0)
    data = item.get("icon_data")
    path = item.get("icon_path")
    if codepoint:
        desc.icon.icon_codepoint = codepoint
    elif data is not None:
        payload = bytes(data)
        buffer = ctypes.create_string_buffer(payload)
        # 运行库在调用期间读取图标字节，引用随结构体一起保活
        desc._icon_buffer = buffer
        desc.icon.icon_data = ctypes.cast(buffer, ctypes.c_void_p)
        desc.icon.icon_data_size = len(payload)
    elif path:
        encoded = str(path).encode("utf-8")
        desc._icon_path = encoded
        desc.icon.icon_path = encoded


def build_menu_rows(
    items: List[MenuItemSpec],
    parent_id: Optional[str] = None,
    depth: int = 0,
) -> List["JadeMenuItemDesc"]:
    """把 jadeui 菜单声明转换成 3.x 的菜单栏 / 弹出菜单行

    字段：``label`` / ``type`` / ``children`` / ``disabled`` / ``checked`` /
    ``danger`` / ``accelerator`` / ``on_click`` / ``id``。
    """
    if depth > 3:
        raise ValueError("菜单最多支持 3 层子菜单")

    rows: List[JadeMenuItemDesc] = []
    for item in items:
        children = item.get("children")
        kind_name = str(item.get("type") or ("submenu" if children else "normal"))
        kind = _MENU_KIND_BY_NAME.get(kind_name, 0)
        if children:
            kind = 1
        label = item.get("label", "") or item.get("name", "")

        Menu._next_item_id += 1
        item_id = str(item.get("id") or item.get("key") or f"jadeui-menu-{Menu._next_item_id}")
        callback = item.get("on_click")
        if callback is not None:
            Menu._callbacks[item_id] = callback
            Menu._ensure_event_handler()

        flags = (
            (1 if item.get("disabled") else 0)
            | (2 if item.get("checked") else 0)
            | (4 if item.get("danger") else 0)
        )
        # 旧托盘菜单的 group 是纯视觉分组：3.x 没有对应类型，
        # 无子项时降级为禁用项，避免运行库拒绝无内容的子菜单。
        if kind_name == "group" and not children:
            kind = 0
            flags |= 1
        row = JadeMenuItemDesc(
            item_id=item_id.encode("utf-8"),
            parent_id=parent_id.encode("utf-8") if parent_id else None,
            label=str(label).encode("utf-8") if label else None,
            accelerator=(
                str(item["accelerator"]).encode("utf-8")
                if item.get("accelerator")
                else None
            ),
            kind=kind,
            flags=flags,
        )
        _apply_icon(row, item)
        rows.append(row)
        if children:
            rows.extend(build_menu_rows(children, item_id, depth + 1))
    return rows
