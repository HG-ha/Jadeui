"""
JadeUI Window

Window management for JadeUI applications.
"""

from __future__ import annotations

import ctypes
import inspect
import logging
import time
from json import dumps as _json_dumps
from json import loads as _json_loads
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Tuple, TypeVar, Union

from .core import DLLManager
from .core.types import (
    RGBA,
    FileDropCallback,
    GenericWindowEventCallback,
    WebViewSettings,
    WebViewWindowOptions,
    rgba_to_hex,
)
from .events import EventEmitter
from .exceptions import WindowCreationError

if TYPE_CHECKING:
    from .ipc import IPCManager
    from .webview import WebView

# Type variables for callback decorators
F = TypeVar("F", bound=Callable[..., Any])

logger = logging.getLogger(__name__)


def _json_object(data_str: str) -> Dict[str, Any]:
    """Parse JSON event data and coerce non-object payloads to an empty dict."""
    if not data_str:
        return {}
    try:
        data = _json_loads(data_str)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


# Theme constants
class Theme:
    """Window theme constants"""

    LIGHT = "Light"
    DARK = "Dark"
    SYSTEM = "System"


# Backdrop material constants (Windows 11)
class Backdrop:
    """Window backdrop material constants for Windows 11

    Note: Window must have transparent=True for backdrop effects to work.
    """

    MICA = "mica"  # Mica 效果，Windows 11 默认背景材料
    MICA_ALT = "micaAlt"  # Mica Alt 效果，Mica 的替代版本
    ACRYLIC = "acrylic"  # Acrylic 效果，半透明模糊背景


# ==================== Event Parameter Extractors ====================
# Pre-compiled extractors for high-performance event argument parsing.
# Format: event_name -> (extractor_func, is_dict_passthrough)
# - extractor_func: lambda that extracts args tuple from parsed JSON dict
# - is_dict_passthrough: if True, pass the entire dict to callback


def _extract_none(d: Dict) -> tuple:
    return ()


def _extract_resize(d: Dict) -> tuple:
    return (d.get("width", 0), d.get("height", 0))


def _extract_move(d: Dict) -> tuple:
    return (d.get("x", 0), d.get("y", 0))


def _extract_state(d: Dict) -> tuple:
    return (d.get("isMaximized", False),)


def _extract_fullscreen(d: Dict) -> tuple:
    return (d.get("fullscreen", False),)


def _extract_url(d: Dict) -> tuple:
    return (d.get("url", ""),)


def _extract_title(d: Dict) -> tuple:
    return (d.get("title", ""),)


def _extract_new_window(d: Dict) -> tuple:
    return (d.get("url", ""), d.get("frame_name", ""))


def _extract_favicon(d: Dict) -> tuple:
    return (d.get("favicon", ""),)


def _extract_js_result(d: Dict) -> tuple:
    # 官方 javascript-result 使用 id；SDK 自封装路径可能带 callbackId
    return (d.get("id", d.get("callbackId")), d.get("result"))


def _extract_download(d: Dict) -> tuple:
    return (
        d.get("url", ""),
        d.get("filename", d.get("fileName", d.get("suggested_filename", ""))),
    )


def _extract_payload(d: Dict) -> tuple:
    """把事件 payload 原样作为单个参数传给回调"""
    return (d,)


def _accepts_arguments(callback: Callable[..., Any]) -> bool:
    """回调是否接受位置参数（用于给 window-closing 追加 payload 时保持兼容）"""
    try:
        parameters = inspect.signature(callback).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(
        parameter.kind
        in (
            parameter.POSITIONAL_ONLY,
            parameter.POSITIONAL_OR_KEYWORD,
            parameter.VAR_POSITIONAL,
        )
        for parameter in parameters
    )


# Event extractors mapping: event_name -> (extractor, pass_dict_if_no_extractor)
_EVENT_EXTRACTORS: Dict[str, Callable[[Dict], tuple]] = {
    # Window events
    "window-resized": _extract_resize,
    "window-moved": _extract_move,
    "window-state-changed": _extract_state,
    "window-fullscreen": _extract_fullscreen,  # v1.2+
    "window-focused": _extract_none,
    "window-blurred": _extract_none,
    "window-closing": _extract_payload,
    "window-created": _extract_none,
    "window-closed": _extract_none,
    "window-destroyed": _extract_none,
    # WebView events
    "webview-will-navigate": _extract_url,
    "webview-did-start-loading": _extract_url,
    "webview-did-finish-load": _extract_url,
    "webview-new-window": _extract_new_window,
    "webview-page-title-updated": _extract_title,
    "favicon-updated": _extract_favicon,
    "webview-page-favicon-updated": _extract_favicon,  # JadeView 2.x 名称
    "webview-download-started": _extract_download,  # v0.3.1+
    "webview-download-completed": _extract_download,  # JadeView 2.x 名称
    # Other events
    "javascript-result": _extract_js_result,
}


class Window(EventEmitter):
    """A WebView window in JadeUI

    Represents a single window containing a WebView. Windows can be created,
    configured, and controlled through this class.

    Example:
        window = Window(title="My App", width=1024, height=768)
        window.load_url("https://example.com")
        window.show()

    Events:
        - 'close': Fired when window is about to close
        - 'closed': Fired when window is closed
        - 'focus': Fired when window gains focus
        - 'blur': Fired when window loses focus
        - 'resize': Fired when window is resized
        - 'move': Fired when window is moved
        - 'page-loaded': Fired when page finishes loading
        - 'file-drop': Fired when files are dropped on window
                       Args: (files: List[str], x: float, y: float)
                       Note: 使用此事件会接管 WebView 的拖拽事件处理，
                             导致前端无法收到原生拖拽事件。
    """

    # Class-level window registry
    _windows: dict[int, "Window"] = {}
    _drag_ipc: Optional["IPCManager"] = None

    # Class-level flag to track if global event handlers are registered
    _global_handlers_registered: bool = False
    # Class-level callback references to prevent garbage collection
    _global_callbacks: list = []

    def __init__(
        self,
        title: str = "Window",
        width: int = 800,
        height: int = 600,
        url: Optional[str] = None,
        dll_manager: Optional[DLLManager] = None,
        **options,
    ):
        """Create a new window

        Args:
            title: Window title
            width: Window width in pixels
            height: Window height in pixels
            url: URL to load (optional, can be set later)
            dll_manager: DLL manager instance (uses global if None)
            **options: Additional window options:
                - resizable (bool): Allow window resizing (default: True)
                - remove_titlebar (bool): Remove native title bar (default: False)
                - drag_regions (bool): Enable HTML data-drag-handle areas, excluding
                  controls and data-no-drag elements (default: False)
                - transparent (bool): Enable window transparency (default: False)
                - background_color (RGBA): Window background color
                - always_on_top (bool): Keep window always on top (default: False)
                - theme (str): Window theme ('Light', 'Dark', 'System')
                - maximized (bool): Start maximized (default: False)
                - maximizable (bool): Allow maximize (default: True)
                - minimizable (bool): Allow minimize (default: True)
                - x (int): Window X position (-1 for center)
                - y (int): Window Y position (-1 for center)
                - min_width (int): Minimum window width
                - min_height (int): Minimum window height
                - max_width (int): Maximum window width (0 for no limit)
                - max_height (int): Maximum window height (0 for no limit)
                - fullscreen (bool): Start in fullscreen (default: False)
                - focus (bool): Focus window on creation (default: True)
                - hide_window (bool): Create hidden (default: False)
                - use_page_icon (bool): Use page favicon as window icon (default: True)
                - skip_taskbar (bool): Hide from taskbar/Alt-Tab (default: False)
                - no_activate (bool): Show/click without activating window (default: False)
                - frame_style (str): "normal" / "no-titlebar" / "borderless" / "title-overlay"
                - native_borderless (bool): Use ``create_borderless_webview_window``
                    (historically required for a valid HWND on older builds; default: False)
                - autoplay (bool): Allow media autoplay (default: False)
                - disable_right_click (bool): Disable right-click menu (default: True)
                - user_agent (str): Custom user agent string
                - preload_js (str): JavaScript to run before page load
                - allow_fullscreen (bool): Allow page to enter fullscreen (default: True)
                    Note: Requires JadeView DLL 0.2.1+
                - postmessage_whitelist (str): PostMessage whitelist, comma-separated origins
                    Example: "https://example.com,https://another.com"
                    Note: Requires JadeView DLL 1.0.2+
        """
        super().__init__()

        self.dll_manager = dll_manager or DLLManager()
        if not self.dll_manager.is_loaded():
            self.dll_manager.load()

        self.id: Optional[int] = None
        self._title = title
        self._width = width
        self._height = height
        self._url = url

        # Store options for later use
        self._options = options.copy()
        self._drag_origin: Optional[dict] = None
        self._options.setdefault("resizable", True)
        self._options.setdefault("remove_titlebar", False)
        self._options.setdefault("transparent", False)
        self._options.setdefault("background_color", RGBA(255, 255, 255, 255))
        self._options.setdefault("always_on_top", False)
        self._options.setdefault("theme", Theme.SYSTEM)
        self._options.setdefault("maximized", False)
        self._options.setdefault("maximizable", True)
        self._options.setdefault("minimizable", True)
        self._options.setdefault("x", -1)
        self._options.setdefault("y", -1)
        self._options.setdefault("min_width", 0)
        self._options.setdefault("min_height", 0)
        self._options.setdefault("max_width", 0)
        self._options.setdefault("max_height", 0)
        self._options.setdefault("fullscreen", False)
        self._options.setdefault("focus", True)
        self._options.setdefault("hide_window", False)
        self._options.setdefault("use_page_icon", True)
        self._options.setdefault("borderless", False)
        self._options.setdefault("frame_style", None)  # JadeView 2.x: 显式覆盖 titlebar/borderless
        self._options.setdefault("native_borderless", False)
        self._options.setdefault("content_protection", False)
        self._options.setdefault("auto_save_state", False)  # JadeView 2.x: 自动保存窗口状态
        self._options.setdefault("skip_taskbar", False)  # JadeView 2.3: 不进任务栏/Alt-Tab
        self._options.setdefault("no_activate", False)  # JadeView 2.3: 不抢焦点

        # 参数冲突检测：borderless 与 remove_titlebar/transparent 不能同时使用
        # 参考：JadeView DLL v1.2.0 已知问题
        if self._options.get("borderless"):
            conflicts = []
            if self._options.get("remove_titlebar"):
                conflicts.append("remove_titlebar")
            if self._options.get("transparent"):
                conflicts.append("transparent")
            if conflicts:
                raise ValueError(
                    f"参数冲突: 'borderless=True' 不能与 {', '.join(conflicts)} 同时使用。"
                    f"\n提示: borderless 会移除边框和系统阴影，与 remove_titlebar/transparent 功能冲突，"
                    f"可能导致 DLL 崩溃。请选择其中一种方式。"
                )

        # 参数冲突检测：content_protection 与 maximizable/minimizable 冲突
        # 参考：JadeView DLL 已知问题
        if self._options.get("content_protection"):
            conflicts = []
            if self._options.get("maximizable", True):  # 默认为 True
                conflicts.append("maximizable")
            if self._options.get("minimizable", True):  # 默认为 True
                conflicts.append("minimizable")
            if conflicts:
                raise ValueError(
                    f"参数冲突: 'content_protection=True' 不能与 {', '.join(conflicts)} 同时使用。"
                    f"\n提示: 启用内容保护时，请设置 maximizable=False 和 minimizable=False。"
                )

        # WebView settings
        self._options.setdefault("autoplay", False)
        self._options.setdefault("background_throttling", False)
        self._options.setdefault("disable_right_click", False)
        self._options.setdefault("user_agent", None)
        self._options.setdefault("preload_js", None)
        self._options.setdefault("allow_fullscreen", True)  # JadeView 0.2.1+

        # Callback references to prevent garbage collection
        self._callbacks: list = []

        # 通过 jade_on 注册的事件标志
        self._registered_jade_events: set[str] = set()

        # 待应用的设置（在窗口创建前设置的属性）
        self._pending_backdrop: Optional[str] = None

        # JavaScript 执行回调注册表: callbackId -> callback
        self._js_callbacks: Dict[int, Callable[[Any], Any]] = {}
        self._js_callback_id_counter: int = 0

        # 通过 add_webview 创建的附加视图（默认视图按需查询）
        self._webviews: List[Any] = []

    # 需要通过 jade_on 注册到 DLL 的事件列表
    # 参考: https://jade.run/guides/communication-api
    JADE_ON_EVENTS = {
        # 窗口事件
        "window-resized",  # {"width": 宽度, "height": 高度}
        "window-moved",  # {"x": x坐标, "y": y坐标}
        "window-state-changed",  # {"isMaximized": 布尔值}
        "window-fullscreen",  # {"fullscreen": 布尔值} (v1.2+)
        "window-focused",  # {}
        "window-blurred",  # {}
        "window-closing",  # {} - 可返回 "1" 阻止关闭
        "window-created",  # {}
        "window-closed",  # {}
        "window-destroyed",  # {}
        "resized",  # "宽度,高度" (旧兼容格式)
        # WebView 事件
        "webview-will-navigate",  # {"url": "目标URL", "window_id": 窗口ID}
        "webview-did-start-loading",  # {"url": "加载URL", "window_id": 窗口ID}
        "webview-did-finish-load",  # {"url": "加载URL", "window_id": 窗口ID}
        "webview-new-window",  # {"url": "新窗口URL", "frame_name": "_blank"}
        "webview-page-title-updated",  # {"title": "新标题", "window_id": 窗口ID}
        "webview-page-icon-updated",  # JSON对象
        "webview-page-favicon-updated",  # JadeView 2.x favicon
        "favicon-updated",  # {"favicon": "图标URL"}
        "webview-download-started",  # {"url": "下载URL", ...} 可返回"1"阻止 (v0.3.1+)
        "webview-download-completed",  # 下载完成 (JadeView 2.x)
        "postmessage-received",  # PostMessage 消息 (v1.0.2+)
        # 其他事件
        "theme-changed",  # {}
        "window-bounds",  # get_window_bounds 回报
        "update-window-icon",
        "javascript-result",  # {"callbackId": 回调ID, "result": 执行结果}
    }

    def on(self, event: str, callback: Optional[Callable[..., Any]] = None) -> Callable[..., Any]:
        """Register an event listener

        Automatically registers events with DLL via jade_on when needed.
        Supported events: https://jade.run/guides/events/event-types

        Args:
            event: Event name to listen for
            callback: Function to call when event is emitted

        Returns:
            The callback function (for decorator usage)
        """
        # file-drop / drag-drop 有特殊的回调签名，单独处理
        if event == "file-drop":
            if callback is None:

                def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
                    self._register_file_drop_handler(fn)
                    return fn

                return decorator
            else:
                self._register_file_drop_handler(callback)
                return callback

        if event == "drag-drop":
            if callback is None:

                def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
                    self._register_drag_drop_handler(fn)
                    return fn

                return decorator
            else:
                self._register_drag_drop_handler(callback)
                return callback

        # 其他需要通过 jade_on 注册的事件
        if event in self.JADE_ON_EVENTS:
            if callback is None:

                def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
                    self._register_jade_on_event(event, fn)
                    return fn

                return decorator
            else:
                self._register_jade_on_event(event, callback)
                return callback

        # 其他事件使用父类的 on 方法
        return super().on(event, callback)

    # ==================== Typed Event Decorators ====================
    # These provide IDE type hints for event callback parameters

    def on_resized(self, callback: Callable[[int, int], Any]) -> Callable[[int, int], Any]:
        """Register a callback for window resize events.

        Args:
            callback: Function to call when window is resized.
                - width (int): New window width in pixels
                - height (int): New window height in pixels

        Example:
            @window.on_resized
            def handle_resize(width: int, height: int):
                print(f"Window resized to {width}x{height}")
        """
        self._register_jade_on_event("window-resized", callback)
        return callback

    def on_moved(self, callback: Callable[[int, int], Any]) -> Callable[[int, int], Any]:
        """Register a callback for window move events.

        Args:
            callback: Function to call when window is moved.
                - x (int): New X position in pixels
                - y (int): New Y position in pixels

        Example:
            @window.on_moved
            def handle_move(x: int, y: int):
                print(f"Window moved to ({x}, {y})")
        """
        self._register_jade_on_event("window-moved", callback)
        return callback

    def on_focused(self, callback: Callable[[], Any]) -> Callable[[], Any]:
        """Register a callback for window focus events.

        Args:
            callback: Function to call when window gains focus (no parameters).

        Example:
            @window.on_focused
            def handle_focus():
                print("Window focused")
        """
        self._register_jade_on_event("window-focused", callback)
        return callback

    def on_blurred(self, callback: Callable[[], Any]) -> Callable[[], Any]:
        """Register a callback for window blur events.

        Args:
            callback: Function to call when window loses focus (no parameters).

        Example:
            @window.on_blurred
            def handle_blur():
                print("Window lost focus")
        """
        self._register_jade_on_event("window-blurred", callback)
        return callback

    def on_closing(
        self, callback: Callable[..., Union[bool, int, None]]
    ) -> Callable[..., Union[bool, int, None]]:
        """Register a callback for window closing events.

        Return True or 1 to prevent the window from closing.

        Args:
            callback: Function to call when window is about to close.
                可声明 ``payload`` 参数接收事件内容（如 ``{"source": "system"}``），
                无参回调保持原有写法。
                Returns: True/1 to prevent closing, False/0/None to allow.

        Example:
            @window.on_closing
            def handle_closing(payload):
                print("closing from", payload.get("source"))
                return False  # Allow closing
        """
        if _accepts_arguments(callback):
            self._register_jade_on_event("window-closing", callback)
        else:

            def _closing_adapter(_payload: Optional[Dict[str, Any]] = None):
                return callback()

            self._register_jade_on_event("window-closing", _closing_adapter)
        return callback

    def on_state_changed(self, callback: Callable[[bool], Any]) -> Callable[[bool], Any]:
        """Register a callback for window state change events.

        Args:
            callback: Function to call when window state changes.
                - is_maximized (bool): Whether window is maximized

        Example:
            @window.on_state_changed
            def handle_state(is_maximized: bool):
                print(f"Maximized: {is_maximized}")
        """
        self._register_jade_on_event("window-state-changed", callback)
        return callback

    def on_fullscreen_changed(self, callback: Callable[[bool], Any]) -> Callable[[bool], Any]:
        """Register a callback for window fullscreen state change events.

        Note:
            Requires JadeView DLL version 1.2 or above.

        Args:
            callback: Function to call when fullscreen state changes.
                - is_fullscreen (bool): Whether window is in fullscreen mode

        Example:
            @window.on_fullscreen_changed
            def handle_fullscreen(is_fullscreen: bool):
                print(f"Fullscreen: {is_fullscreen}")
        """
        self._register_jade_on_event("window-fullscreen", callback)
        return callback

    def on_file_dropped(
        self, callback: Callable[[List[str], int, int], Any]
    ) -> Callable[[List[str], int, int], Any]:
        """Register a callback for file drop events.

        Note: Using this event will intercept WebView's drag events,
              preventing the frontend from receiving native drag events.

        Args:
            callback: Function to call when files are dropped.
                - files (List[str]): List of dropped file paths
                - x (int): Drop X position
                - y (int): Drop Y position

        Example:
            @window.on_file_dropped
            def handle_drop(files: list, x: int, y: int):
                print(f"Dropped {len(files)} files at ({x}, {y})")
                for f in files:
                    print(f"  - {f}")
        """
        self._register_file_drop_handler(callback)
        return callback

    def on_drag_drop(
        self, callback: Callable[[Dict[str, Any]], Any]
    ) -> Callable[[Dict[str, Any]], Any]:
        """Register a callback for full drag-drop lifecycle (JadeView 2.x).

        Args:
            callback: ``callback(data)`` where ``data`` has ``type``
                (``enter``/``over``/``drop``/``leave``), optional ``paths``/``x``/``y``.
                For ``enter``/``drop``, return True/non-empty to intercept (v2.3+).
        """
        self._register_drag_drop_handler(callback)
        return callback

    def on_navigate(
        self, callback: Callable[[str], Union[bool, int, None]]
    ) -> Callable[[str], Union[bool, int, None]]:
        """Register a callback for navigation events.

        Return True or 1 to prevent navigation.

        Args:
            callback: Function to call before navigation.
                - url (str): Target URL
                Returns: True/1 to prevent navigation, False/0/None to allow.

        Example:
            @window.on_navigate
            def handle_navigate(url: str):
                if "dangerous" in url:
                    return True  # Block navigation
                print(f"Navigating to: {url}")
        """
        self._register_jade_on_event("webview-will-navigate", callback)
        return callback

    def on_page_loaded(self, callback: Callable[[str], Any]) -> Callable[[str], Any]:
        """Register a callback for page load complete events.

        Args:
            callback: Function to call when page finishes loading.
                - url (str): Loaded page URL

        Example:
            @window.on_page_loaded
            def handle_loaded(url: str):
                print(f"Page loaded: {url}")
        """
        self._register_jade_on_event("webview-did-finish-load", callback)
        return callback

    def on_title_updated(self, callback: Callable[[str], Any]) -> Callable[[str], Any]:
        """Register a callback for page title update events.

        Args:
            callback: Function to call when page title changes.
                - title (str): New page title

        Example:
            @window.on_title_updated
            def handle_title(title: str):
                print(f"Title changed to: {title}")
        """
        self._register_jade_on_event("webview-page-title-updated", callback)
        return callback

    def on_new_window(
        self, callback: Callable[[str, str], Union[bool, int, None]]
    ) -> Callable[[str, str], Union[bool, int, None]]:
        """Register a callback for new window request events.

        Return True or 1 to prevent opening new window.

        Args:
            callback: Function to call when new window is requested.
                - url (str): URL for new window
                - frame_name (str): Target frame name (e.g., "_blank")
                Returns: True/1 to prevent, False/0/None to allow.

        Example:
            @window.on_new_window
            def handle_new_window(url: str, frame_name: str):
                print(f"New window requested: {url}")
                # Open in same window instead
                window.navigate(url)
                return True  # Prevent new window
        """
        self._register_jade_on_event("webview-new-window", callback)
        return callback

    def on_js_result(self, callback: Callable[[int, Any], Any]) -> Callable[[int, Any], Any]:
        """Register a callback for JavaScript execution result events.

        This listens to the native javascript-result event from the DLL.
        For simpler usage, consider using execute_js() with a callback parameter.

        Args:
            callback: Function to call when JS execution completes.
                - callback_id (int): The callback ID
                - result (Any): The execution result

        Example:
            @window.on_js_result
            def handle_js_result(callback_id: int, result):
                print(f"JS result [{callback_id}]: {result}")
        """
        self._register_jade_on_event("javascript-result", callback)
        return callback

    def on_download_started(
        self, callback: Callable[[str, str], Union[bool, int, None]]
    ) -> Callable[[str, str], Union[bool, int, None]]:
        """Register a callback for download started events.

        Return True or 1 to prevent the download.

        Note:
            Requires JadeView DLL version 0.3.1 or above.
            原生默认拦截下载；注册本回调后，返回 ``None``/``False``/``0`` 表示允许。

        Args:
            callback: Function to call when a download starts.
                - url (str): Download URL
                - filename (str): Suggested filename
                Returns: True/1 to prevent download, False/0/None to allow.

        Example:
            @window.on_download_started
            def handle_download(url: str, filename: str):
                print(f"Download: {filename} from {url}")
                if filename.endswith(".exe"):
                    return True  # Block exe downloads
                return False  # Allow download
        """
        self._register_jade_on_event("webview-download-started", callback)
        return callback

    def on_download_completed(
        self, callback: Callable[[str, str], Any]
    ) -> Callable[[str, str], Any]:
        """Register a callback for download completed events (JadeView 2.x).

        Args:
            callback: ``callback(url, filename)``
        """
        self._register_jade_on_event("webview-download-completed", callback)
        return callback

    # ==================== Internal Event Registration ====================

    def _callback_result_to_ptr(self, result: Any) -> Optional[int]:
        """Convert a Python callback return value to a JadeView callback pointer."""
        if result is None or result is False or result == 0:
            return None
        if result is True:
            data = b"1"
        elif isinstance(result, bytes):
            data = result
        else:
            data = str(result).encode("utf-8")
        if self.dll_manager.has_function("jade_text_create"):
            return self.dll_manager.jade_text_create(data)
        return None

    def _register_jade_on_event(self, event: str, callback: Callable[..., Any]) -> None:
        """通用的 jade_on 事件注册器

        Uses pre-compiled extractors for high-performance event argument parsing.

        JadeView 1.0+: 返回值使用 jade_text_create 创建安全指针
        - 返回 NULL: 允许操作
        - 返回 "1": 阻止操作
        """
        # 添加到本地监听器
        self._listeners[event].append(callback)

        # 只注册一次到 DLL
        if event in self._registered_jade_events:
            return

        # 获取预编译的参数提取器（O(1) 查找）
        extractor = _EVENT_EXTRACTORS.get(event)

        # 创建 ctypes 回调 (返回 void*)
        @GenericWindowEventCallback
        def event_callback(source_id: int, json_data: bytes):
            response_ptr = None
            try:
                window_id = (
                    self.dll_manager.window_id_for_view(source_id)
                    if event.startswith("webview-")
                    else source_id
                )
                if window_id != self.id:
                    return None
                # 解析 JSON
                data_str = json_data.decode("utf-8") if json_data else "{}"
                data_dict = _json_object(data_str)
                logger.debug(f"Event {event}: window={window_id}, data={data_str}")

                # 提取参数
                if extractor is not None:
                    args = extractor(data_dict)
                else:
                    # 未知事件：传递解析后的字典
                    args = (data_dict,)

                # 调用所有监听器
                for cb in list(self._listeners.get(event, [])):
                    try:
                        result = cb(*args)
                        ptr = self._callback_result_to_ptr(result)
                        if ptr:
                            response_ptr = ptr
                            break
                    except Exception as e:
                        logger.error(f"Error in {event} callback: {e}")
            except Exception as e:
                logger.error(f"Error in {event} event handler: {e}")
            return response_ptr

        # 保存引用防止垃圾回收
        self._callbacks.append(event_callback)

        # 通过 jade_on 注册到 DLL (v1.0+: 返回 callback_id)
        callback_id = self.dll_manager.jade_on(
            event.encode("utf-8"),
            ctypes.cast(event_callback, ctypes.c_void_p),
        )

        # 保存 callback_id 用于后续 jade_off
        if not hasattr(self, "_jade_callback_ids"):
            self._jade_callback_ids: Dict[str, int] = {}
        self._jade_callback_ids[event] = callback_id

        self._registered_jade_events.add(event)
        logger.info(f"{event} event handler registered with DLL (callback_id={callback_id})")

    def _register_drag_drop_handler(self, callback: Callable[..., Any]) -> None:
        """注册底层 drag-drop 事件处理器。

        回调接收原始事件字典。v2.3 起，enter/drop 阶段返回 True/非空值会
        回传给原生层，用于拒绝拖拽或消费 drop。
        """
        self._listeners["drag-drop"].append(callback)
        self._ensure_drag_drop_handler()

    def _ensure_drag_drop_handler(self) -> None:
        """Ensure the native drag-drop handler is registered exactly once."""
        if "drag-drop" in self._registered_jade_events:
            return

        @FileDropCallback
        def drag_drop_callback(window_id: int, json_data: bytes):
            return self._on_file_drop(window_id, json_data)

        # 保存引用防止垃圾回收
        self._callbacks.append(drag_drop_callback)

        # 通过 jade_on 注册到 DLL (v1.0+: 返回 callback_id)
        callback_id = self.dll_manager.jade_on(
            b"drag-drop",
            ctypes.cast(drag_drop_callback, ctypes.c_void_p),
        )

        # 保存 callback_id 用于后续 jade_off
        if not hasattr(self, "_jade_callback_ids"):
            self._jade_callback_ids: Dict[str, int] = {}
        self._jade_callback_ids["drag-drop"] = callback_id

        self._registered_jade_events.add("drag-drop")
        logger.info(f"drag-drop event handler registered with DLL (callback_id={callback_id})")

    def _register_file_drop_handler(self, callback: Callable[..., Any]) -> None:
        """注册文件拖放事件处理器到 DLL

        JadeView 2.x: 原生事件名为 ``drag-drop``（含 enter/over/drop/leave 阶段），
        旧版为 ``file-drop``。这里注册 ``drag-drop``，并在收到 ``type=="drop"`` 时
        以兼容的 ``file-drop`` Python 事件分发给用户回调。
        """
        # 添加到本地监听器（对外仍用 file-drop 事件名，保持向后兼容）
        self._listeners["file-drop"].append(callback)
        self._ensure_drag_drop_handler()

    # ==================== Window Lifecycle ====================

    def show(self, url: Optional[str] = None) -> "Window":
        """Show the window

        Args:
            url: Optional URL to load

        Returns:
            Self for chaining
        """
        if url:
            self._url = url

        if self.id is None:
            self._create_window()
        else:
            self.set_visible(True)

        return self

    def hide(self) -> "Window":
        """Hide the window

        Returns:
            Self for chaining
        """
        if self.id is not None:
            self.set_visible(False)
        return self

    def close(self) -> None:
        """Close the window"""
        if self.id is not None:
            result = self.dll_manager.close_window(self.id)
            if result == 1:
                logger.info(f"Window {self.id} closed")
                self._on_closed()
            else:
                logger.error(f"Failed to close window {self.id}")

    def destroy(self) -> None:
        """Force destroy the window (alias for close)"""
        self.close()

    def run(
        self,
        url: Optional[str] = None,
        web_dir: Optional[str] = None,
        entry: str = "index.html",
        enable_dev_tools: bool = False,
        japk: Optional[str] = None,
        japk_public_key: Optional[str] = None,
        japk_into_memory: bool = False,
        hot_reload: bool = False,
    ) -> None:
        """Run the window with automatic app initialization

        This is a convenience method for simple single-window applications.
        It automatically initializes JadeUIApp if needed, shows the window,
        and runs the message loop.

        Also registers default IPC handlers for window actions (close, minimize, maximize).

        Priority when resolving content: ``url`` > ``japk`` > ``web_dir`` > auto ``web/``.

        Args:
            url: URL to load (takes precedence over web_dir / japk)
            web_dir: Local web directory path. If provided, automatically starts
                    a local server. Can be:
                    - Absolute path: "C:/myapp/web"
                    - Relative path: "web" (relative to caller's directory)
                    - None: auto-detect "web" folder in caller's directory
            entry: Entry HTML file when using web_dir (default: "index.html")
            enable_dev_tools: Whether to enable developer tools (F12)
            japk: Path to a ``.japk`` resource package
            japk_public_key: Optional Ed25519 public key (Base64) for signed packages
            japk_into_memory: Load JAPK via ``JadeView_load_from_bytes`` then empty path
            hot_reload: Enable hot reload for directory mode only

        Example:
            # Simplest - auto-detect web folder
            from jadeui import Window
            Window(title="My App").run()

            # With explicit web directory
            Window(title="My App").run(web_dir="web")

            # With JAPK package
            Window(title="My App").run(japk="dist/app.japk")

            # With remote URL
            Window(title="My App").run(url="https://example.com")
        """
        import inspect
        import os

        from .app import JadeUIApp
        from .ipc import IPCManager
        from .japk import Japk
        from .server import LocalServer

        # 获取调用者的目录
        caller_frame = inspect.stack()[1]
        caller_dir = os.path.dirname(os.path.abspath(caller_frame.filename))

        # LocalServer 也会触发初始化，先应用 run() 指定的设置。
        app = JadeUIApp.get_instance() or JadeUIApp()
        if not app.is_ready():
            app.initialize(enable_dev_tools=enable_dev_tools)

        # 处理 url / japk / web_dir
        if url:
            self._url = url
        elif japk is not None:
            japk_path = japk if os.path.isabs(japk) else os.path.join(caller_dir, japk)
            use_memory = bool(japk_into_memory or japk_public_key)
            if use_memory:
                Japk.load_file(japk_path, public_key=japk_public_key, into_memory=True)
                server = LocalServer()
                server_url = server.start("app", from_memory=True)
                self._url = server_url.rstrip("/") + "/"
            else:
                server = LocalServer()
                server_url = server.start("app", japk=japk_path, hot_reload=False)
                self._url = server_url.rstrip("/") + "/"
        elif web_dir is not None:
            # 使用指定的 web 目录
            if not os.path.isabs(web_dir):
                web_dir = os.path.join(caller_dir, web_dir)
            if not os.path.isdir(web_dir):
                raise ValueError(f"web 目录不存在: {web_dir}")
            server = LocalServer()
            server_url = server.start("app", web_dir, hot_reload=hot_reload)
            self._url = f"{server_url.rstrip('/')}/{entry}"
        elif self._url is None:
            # 自动检测 web 目录，其次 dist/app.japk
            auto_web_dir = os.path.join(caller_dir, "web")
            auto_japk = os.path.join(caller_dir, "dist", "app.japk")
            if os.path.isdir(auto_web_dir):
                server = LocalServer()
                server_url = server.start("app", auto_web_dir, hot_reload=hot_reload)
                self._url = f"{server_url.rstrip('/')}/{entry}"
            elif os.path.isfile(auto_japk):
                server = LocalServer()
                server_url = server.start("app", japk=auto_japk)
                self._url = server_url.rstrip("/") + "/"
            else:
                raise ValueError(
                    f"未指定 url / japk / web_dir，且未在 {caller_dir} 下找到 web 或 dist/app.japk。\n"
                    "请指定 url、japk 或 web_dir，或创建 web 目录。"
                )

        # 注册默认的窗口操作 IPC 处理器
        ipc = IPCManager()

        def _handle_window_action_value(window_id: int, action: str) -> str:
            logger.debug(f"windowAction received: window_id={window_id}, action={action}")
            win = Window.get_window_by_id(window_id)
            if win:
                if action == "close":
                    win.close()
                elif action == "minimize":
                    win.minimize()
                elif action == "maximize":
                    win.maximize()
            else:
                logger.warning(f"Window not found: {window_id}")
            return '{"success": true}'

        @ipc.on("windowAction")
        def _handle_window_action(window_id: int, action: str) -> str:
            return _handle_window_action_value(window_id, action)

        for _action_name in ("minimize", "maximize", "close"):

            @ipc.on(f"windowAction:{_action_name}")
            def _handle_window_action_channel(
                window_id: int,
                _message: str,
                action: str = _action_name,
            ) -> str:
                return _handle_window_action_value(window_id, action)

        # 保存 window 引用，在 on_ready 中显示
        window = self

        # 注册 on_ready 回调来显示窗口
        @app.on_ready
        def _show_window():
            window.show()

        # Run message loop
        app.run()

    # ==================== WebView 对象（JadeView 3.x） ====================

    @property
    def default_webview(self) -> Optional["WebView"]:
        """窗口的默认 WebView（窗口就绪后可用）"""
        from .webview import WebView

        if self.id is None or not self.dll_manager.has_function("get_default_webview"):
            return None
        view_id = int(self.dll_manager.get_default_webview(self.id))
        return WebView(view_id, self) if view_id else None

    @property
    def webviews(self) -> List["WebView"]:
        """本窗口下的全部 WebView"""
        from .core.types import WebViewIdArray
        from .webview import WebView

        if self.id is None or not self.dll_manager.has_function("get_window_webviews"):
            return []
        ids = WebViewIdArray()
        if self.dll_manager.get_window_webviews(self.id, ctypes.byref(ids)) != 0:
            return []
        try:
            return [WebView(int(ids.ids[index]), self) for index in range(ids.count)]
        finally:
            self.dll_manager.free_webview_id_array(ctypes.byref(ids))

    def add_webview(
        self,
        url: str = "about:blank",
        *,
        bounds: Any = None,
        settings: Optional[WebViewSettings] = None,
    ) -> "WebView":
        """在本窗口追加 WebView

        Args:
            url: 初始地址
            bounds: 布局，支持 dict / ``(x, y, width, height)`` / ``WebViewBounds``；
                    省略表示铺满窗口
            settings: ``WebViewSettings``，省略使用默认设置
        """
        from .webview import WebView, to_bounds

        if self.id is None:
            raise WindowCreationError("窗口尚未创建，无法添加 WebView")
        if settings is None:
            settings = WebViewSettings()
        box = to_bounds(bounds)
        view_id = int(
            self.dll_manager.add_webview(
                self.id,
                url.encode("utf-8"),
                ctypes.byref(settings),
                ctypes.byref(box),
            )
        )
        if not view_id:
            code, message = self.dll_manager.last_error()
            raise WindowCreationError(f"add_webview 被运行库拒绝 ({code}): {message}")
        view = WebView(view_id, self)
        self._webviews.append(view)
        return view

    def set_default_webview(self, webview: Any) -> bool:
        """把指定 WebView 设为窗口默认视图"""
        if self.id is None:
            return False
        view_id = int(getattr(webview, "id", webview))
        # 运行库成功返回 0（失败为负错误码）
        return self.dll_manager.set_default_webview(self.id, view_id) == 0

    def state(self) -> Any:
        """窗口对象状态（``JadeObjectState``）"""
        from .core.types import JadeObjectState

        if self.id is None:
            raise WindowCreationError("窗口尚未创建")
        state = JadeObjectState()
        code = self.dll_manager.get_window_state(self.id, ctypes.byref(state))
        if code != 0:
            raise RuntimeError(f"get_window_state 失败: {code}")
        return state

    def wait_ready(self, timeout: float = 30.0) -> Any:
        """等待窗口进入 READY 状态"""
        from .core.types import (
            STATE_CRASHED,
            STATE_DESTROYED,
            STATE_DESTROYING,
            STATE_FAILED,
            STATE_READY,
        )

        deadline = time.monotonic() + timeout
        while True:
            state = self.state()
            if state.state == STATE_READY:
                return state
            if state.state in (
                STATE_DESTROYING,
                STATE_DESTROYED,
                STATE_FAILED,
                STATE_CRASHED,
            ):
                raise WindowCreationError(
                    f"窗口 {self.id} 未能就绪（state={state.state}, error={state.error_code}）"
                )
            if time.monotonic() >= deadline:
                raise TimeoutError(f"窗口 {self.id} 创建仍在等待")
            time.sleep(0.01)

    def focus(self) -> "Window":
        """Focus the window

        Returns:
            Self for chaining
        """
        if self.id is not None:
            self.dll_manager.set_window_focus(self.id)
        return self

    # ==================== Window State ====================

    def minimize(self) -> "Window":
        """Minimize the window

        Returns:
            Self for chaining
        """
        if self.id is not None:
            self.dll_manager.minimize_window(self.id)
        return self

    def maximize(self) -> "Window":
        """Toggle maximize/restore for the window

        Returns:
            Self for chaining
        """
        if self.id is not None:
            self.dll_manager.toggle_maximize_window(self.id)
        return self

    def restore(self) -> "Window":
        """Restore the window from minimized/maximized state

        Returns:
            Self for chaining
        """
        # If maximized, toggle to restore
        if self.is_maximized:
            self.dll_manager.toggle_maximize_window(self.id)
        return self

    def set_fullscreen(self, fullscreen: bool) -> "Window":
        """Set fullscreen mode

        Note:
            Requires JadeView DLL version 0.2.1 or above.

        Args:
            fullscreen: Whether to enable fullscreen

        Returns:
            Self for chaining
        """
        self._options["fullscreen"] = fullscreen
        if self.id is not None:
            self.dll_manager.set_window_fullscreen(self.id, 1 if fullscreen else 0)
        return self

    def toggle_fullscreen(self) -> "Window":
        """Toggle fullscreen mode

        Returns:
            Self for chaining
        """
        return self.set_fullscreen(not self.is_fullscreen)

    # ==================== Window Properties ====================

    @property
    def title(self) -> str:
        """Get window title"""
        return self._title

    @title.setter
    def title(self, value: str) -> None:
        """Set window title"""
        self.set_title(value)

    def set_title(self, title: str) -> "Window":
        """Set the window title

        Args:
            title: New window title

        Returns:
            Self for chaining
        """
        self._title = title
        if self.id is not None:
            self.dll_manager.set_window_title(self.id, title.encode("utf-8"))
        return self

    @property
    def size(self) -> Tuple[int, int]:
        """Get window size as (width, height)"""
        return (self._width, self._height)

    def set_size(self, width: int, height: int) -> "Window":
        """Set the window size

        Args:
            width: New width in pixels
            height: New height in pixels

        Returns:
            Self for chaining
        """
        self._width = width
        self._height = height
        if self.id is not None:
            self.dll_manager.set_window_size(self.id, width, height)
        return self

    def set_min_size(self, width: int, height: int) -> "Window":
        """Set minimum window size

        Args:
            width: Minimum width
            height: Minimum height

        Returns:
            Self for chaining
        """
        if self.id is not None:
            self.dll_manager.set_window_min_size(self.id, width, height)
        return self

    def set_max_size(self, width: int, height: int) -> "Window":
        """Set maximum window size

        Args:
            width: Maximum width (0 for no limit)
            height: Maximum height (0 for no limit)

        Returns:
            Self for chaining
        """
        if self.id is not None:
            self.dll_manager.set_window_max_size(self.id, width, height)
        return self

    @property
    def position(self) -> Tuple[int, int]:
        """Get window position as (x, y)"""
        return (self._options.get("x", -1), self._options.get("y", -1))

    def set_position(self, x: int, y: int) -> "Window":
        """Set the window position

        Args:
            x: X position
            y: Y position

        Returns:
            Self for chaining
        """
        self._options["x"] = x
        self._options["y"] = y
        if self.id is not None:
            self.dll_manager.set_window_position(self.id, x, y)
        return self

    def center(self) -> "Window":
        """Center the window on screen

        Returns:
            Self for chaining
        """
        return self.set_position(-1, -1)

    def set_visible(self, visible: bool) -> "Window":
        """Set window visibility

        Args:
            visible: Whether window should be visible

        Returns:
            Self for chaining
        """
        if self.id is not None:
            self.dll_manager.set_window_visible(self.id, 1 if visible else 0)
        return self

    def set_always_on_top(self, on_top: bool) -> "Window":
        """Set always on top

        Args:
            on_top: Whether window should stay on top

        Returns:
            Self for chaining
        """
        if self.id is not None:
            self.dll_manager.set_window_always_on_top(self.id, 1 if on_top else 0)
        return self

    def set_skip_taskbar(self, skip: bool = True) -> "Window":
        """设置窗口不显示在任务栏/Alt-Tab 中（JadeView 2.3+）。"""
        self._options["skip_taskbar"] = skip
        if self.id is not None and self.dll_manager.has_function("set_window_skip_taskbar"):
            self.dll_manager.set_window_skip_taskbar(self.id, 1 if skip else 0)
        return self

    def set_no_activate(self, no_activate: bool = True) -> "Window":
        """设置窗口显示或点击时不抢焦点（JadeView 2.3+）。"""
        self._options["no_activate"] = no_activate
        if self.id is not None and self.dll_manager.has_function("set_window_no_activate"):
            self.dll_manager.set_window_no_activate(self.id, 1 if no_activate else 0)
        return self

    def set_level(self, level: str) -> "Window":
        """设置窗口层级：topmost / normal / bottom / desktop（JadeView 2.3+）。"""
        allowed = {"topmost", "normal", "bottom", "desktop"}
        if level not in allowed:
            raise ValueError(f"Unsupported window level: {level!r}")
        if self.id is not None and self.dll_manager.has_function("set_window_level"):
            self.dll_manager.set_window_level(self.id, level.encode("utf-8"))
        return self

    def set_resizable(self, resizable: bool) -> "Window":
        """Set whether window is resizable

        Args:
            resizable: Whether window can be resized

        Returns:
            Self for chaining
        """
        if self.id is not None:
            self.dll_manager.set_window_resizable(self.id, 1 if resizable else 0)
        return self

    # ==================== Theme & Appearance ====================

    def set_theme(self, theme: str) -> "Window":
        """Set window theme

        Args:
            theme: Theme name ('Light', 'Dark', 'System')

        Returns:
            Self for chaining
        """
        if self.id is not None:
            self.dll_manager.set_window_theme(self.id, theme.encode("utf-8"))
        return self

    def get_theme(self) -> str:
        """Get current window theme

        JadeView 2.x: ``get_window_theme(window_id)`` 直接返回整数
        (1=Dark, 0=Light)，表示当前实际生效的外观。

        Returns:
            ``Theme.DARK`` 或 ``Theme.LIGHT``；窗口未创建时回退 ``Theme.SYSTEM``。
        """
        if self.id is not None:
            result = self.dll_manager.get_window_theme(self.id)
            return Theme.DARK if result == 1 else Theme.LIGHT
        return Theme.SYSTEM

    def set_backdrop(self, backdrop: str) -> "Window":
        """Set window backdrop material (Windows 11)

        Args:
            backdrop: Backdrop type ('mica', 'micaalt', 'acrylic')

        Returns:
            Self for chaining
        """
        if self.id is not None:
            self.dll_manager.set_window_backdrop(self.id, backdrop.encode("utf-8"))
        else:
            # 保存设置，在窗口创建后应用
            self._pending_backdrop = backdrop
        return self

    # ==================== Window Extras (JadeView 2.x) ====================

    def set_zoom(self, level: float) -> "Window":
        """设置 WebView 缩放级别 (1.0 = 100%)"""
        if self.id is not None:
            self.dll_manager.set_webview_zoom(self.id, ctypes.c_double(level))
        return self

    def set_content_protection(self, enabled: bool = True) -> "Window":
        """动态开关内容保护（禁止截图/录屏）"""
        if self.id is not None:
            self.dll_manager.set_content_protection(self.id, 1 if enabled else 0)
        return self

    def set_enabled(self, enabled: bool = True) -> "Window":
        """启用/禁用窗口（禁用时不响应输入）"""
        if self.id is not None:
            self.dll_manager.set_window_enabled(self.id, 1 if enabled else 0)
        return self

    def request_redraw(self) -> "Window":
        """请求窗口重绘"""
        if self.id is not None:
            self.dll_manager.request_redraw(self.id)
        return self

    def set_background_color(self, color: Any) -> "Window":
        """设置窗口纯色背景（接受 RGBA / dict / "#RRGGBBAA" 字符串）"""
        if self.id is not None:
            hex_color = rgba_to_hex(color)
            if hex_color is not None:
                self.dll_manager.set_window_background_color(self.id, hex_color)
        return self

    def set_frame_style(self, style: str) -> "Window":
        """设置窗口边框样式：normal / no-titlebar / borderless"""
        if self.id is not None:
            self.dll_manager.set_window_frame_style(self.id, style.encode("utf-8"))
        return self

    def get_bounds(self) -> Optional[dict]:
        """获取窗口位置与尺寸 (JSON: 含 x/y/width/height 等)"""
        if self.id is None or not self.dll_manager.has_function("get_window_bounds"):
            return None
        buf = ctypes.create_string_buffer(512)
        if self.dll_manager.get_window_bounds(self.id, buf, 512) > 0:
            try:
                return _json_loads(buf.value.decode("utf-8", "replace"))
            except ValueError:
                return None
        return None

    def get_hwnd(self) -> int:
        """获取原生窗口句柄 HWND

        JadeView 2.3 起，所有创建方式的窗口都可返回有效句柄。
        """
        if self.id is not None and self.dll_manager.has_function("get_window_hwnd"):
            return int(self.dll_manager.get_window_hwnd(self.id))
        return 0

    def set_ignore_cursor_events(self, ignore: bool = True) -> "Window":
        """设置鼠标穿透（忽略光标事件）"""
        if self.id is not None:
            self.dll_manager.set_window_ignore_cursor_events(self.id, 1 if ignore else 0)
        return self

    def set_progress(self, progress: int, state: Optional[int] = None) -> "Window":
        """设置任务栏进度

        Args:
            progress: 进度值 (0-100)
            state: 进度状态（JadeView 官方语义）：
                ``0``=无进度，``1``=正常，``2``=暂停(黄)，``3``=错误(红)，``4``=不确定。
                省略时：``progress>0`` 用正常(1)，否则无进度(0)。
        """
        if self.id is not None:
            if state is None:
                state = 1 if progress > 0 else 0
            self.dll_manager.set_window_progress(self.id, int(progress), int(state))
        return self

    def flash(self, count: int = 1) -> "Window":
        """任务栏图标闪烁以提示用户

        Args:
            count: 闪烁次数
        """
        if self.id is not None:
            self.dll_manager.flash_window(self.id, count)
        return self

    def open_devtools(self) -> "Window":
        """打开开发者工具"""
        if self.id is not None:
            self.dll_manager.open_devtools(self.id)
        return self

    def close_devtools(self) -> "Window":
        """关闭开发者工具"""
        if self.id is not None:
            self.dll_manager.close_devtools(self.id)
        return self

    @property
    def is_devtools_open(self) -> bool:
        """开发者工具是否已打开"""
        if self.id is not None and self.dll_manager.has_function("is_devtools_open"):
            return self.dll_manager.is_devtools_open(self.id) == 1
        return False

    def get_current_url(self) -> Optional[str]:
        """获取当前 WebView 实际 URL"""
        if self.id is None or not self.dll_manager.has_function("get_webview_url"):
            return None
        buf = ctypes.create_string_buffer(4096)
        if self.dll_manager.get_webview_url(self.id, buf, 4096) > 0:
            return buf.value.decode("utf-8", "replace")
        return None

    def clear_browsing_data(self) -> "Window":
        """清除该窗口 WebView 的浏览数据（缓存/cookie 等）"""
        if self.id is not None:
            self.dll_manager.clear_browsing_data(self.id)
        return self

    def print_page(self) -> "Window":
        """打开打印对话框打印当前页面（WebView2 内置）"""
        if self.id is not None and self.dll_manager.has_function("jade_print"):
            self.dll_manager.jade_print(self.id)
        return self

    def show_about(self) -> "Window":
        """显示原生关于对话框（JadeView 2.x）。"""
        if self.id is not None and self.dll_manager.has_function("show_about_dialog"):
            self.dll_manager.show_about_dialog(self.id)
        return self

    def register_resource(
        self,
        path: str,
        ttl_seconds: Optional[int] = None,
        buffer_size: int = 4096,
    ) -> Optional[str]:
        """将本地文件注册为归属本窗口的安全资源 URL。

        详见 :meth:`jadeui.System.register_resource`。
        """
        from .system import System

        if self.id is None:
            return None
        return System.register_resource(
            path,
            window_id=int(self.id),
            ttl_seconds=ttl_seconds,
            buffer_size=buffer_size,
        )

    def clear_resources(self) -> int:
        """清理本窗口已注册的安全资源，返回清理数量。"""
        from .system import System

        if self.id is None:
            return 0
        return System.clear_window_resources(int(self.id))

    def set_titlebar_style(
        self,
        height: int = -1,
        *,
        background_color: Optional[str] = None,
        foreground_color: Optional[str] = None,
        button_background_color: Optional[str] = None,
        button_hover_background_color: Optional[str] = None,
        button_hover_foreground_color: Optional[str] = None,
    ) -> "Window":
        """设置 Windows 默认标题栏 / BarOverlay 的样式

        Args:
            height: ``-1`` 保持高度，``0`` 复位，``20~100`` 设置 DIP 高度
            background_color: 标题栏底色
            foreground_color: 标题与按钮字形颜色
            button_background_color: 按钮底色
            button_hover_background_color: 按钮悬浮底色
            button_hover_foreground_color: 按钮悬浮字形颜色

        每次调用更新全部颜色，传 ``None`` 或 ``""`` 恢复主题默认颜色。
        """
        if self.id is None or not self.dll_manager.has_function("set_titlebar_style"):
            return self

        def _color(value: Optional[str]) -> Optional[bytes]:
            return value.encode("utf-8") if value else None

        self.dll_manager.dll.set_titlebar_style(
            self.id,
            int(height),
            _color(background_color),
            _color(foreground_color),
            _color(button_background_color),
            _color(button_hover_background_color),
            _color(button_hover_foreground_color),
        )
        return self

    def set_titlebar_overlay(
        self, height: int = 0, icon_color: str = "", hover_bg: str = ""
    ) -> "Window":
        """设置标题栏覆盖层样式（兼容旧接口，映射到 :meth:`set_titlebar_style`）

        Args:
            height: 覆盖层高度（<=0 不修改）
            icon_color: 图标颜色十六进制（如 "#FFFFFF"）
            hover_bg: 悬浮背景色十六进制
        """
        return self.set_titlebar_style(
            height if height > 0 else -1,
            foreground_color=icon_color or None,
            button_hover_background_color=hover_bg or None,
        )

    def set_titlebar_components(
        self,
        back: bool = True,
        refresh: bool = True,
        icon: bool = True,
        minimize: bool = True,
        maximize: bool = True,
    ) -> "Window":
        """设置 Windows 默认标题栏/覆盖层的按钮开关"""
        if self.id is not None and self.dll_manager.has_function("set_titlebar_components"):
            self.dll_manager.set_titlebar_components(
                self.id,
                int(back),
                int(refresh),
                int(icon),
                int(minimize),
                int(maximize),
            )
        return self

    def set_border_color(self, color: str) -> "Window":
        """设置自绘窗口边框颜色；传空字符串恢复默认"""
        if self.id is not None and self.dll_manager.has_function("set_window_border_color"):
            self.dll_manager.set_window_border_color(
                self.id, color.encode("utf-8") if color else b""
            )
        return self

    # ==================== WebView Operations ====================

    def load_url(
        self,
        url: str,
        headers: Optional[Dict[str, str]] = None,
    ) -> "Window":
        """Navigate to a URL

        Args:
            url: URL to load
            headers: Optional HTTP request headers (JadeView 2.2+),
                e.g. ``{"Authorization": "Bearer xxx"}``

        Returns:
            Self for chaining
        """
        self._url = url
        if self.id is not None:
            headers_json = None
            if headers:
                headers_json = _json_dumps(headers, ensure_ascii=False).encode("utf-8")
            # JadeView 2.x: navigate_to_url(window_id, url, headers_json)
            self.dll_manager.navigate_to_url(self.id, url.encode("utf-8"), headers_json)
        return self

    def navigate(
        self,
        url: str,
        headers: Optional[Dict[str, str]] = None,
    ) -> "Window":
        """Navigate to a URL (alias for load_url)

        Args:
            url: URL to load
            headers: Optional HTTP request headers (JadeView 2.2+)

        Returns:
            Self for chaining
        """
        return self.load_url(url, headers=headers)

    def execute_js(
        self,
        script: str,
        callback: Optional[Callable[[Any], Any]] = None,
    ) -> "Window":
        """Execute JavaScript in the window

        Args:
            script: JavaScript code to execute
            callback: Optional callback function to receive the result.
                      Will be called with the JavaScript execution result.
                      Note: Requires registering javascript-result event handler.

        Returns:
            Self for chaining

        Example:
            # Without callback
            window.execute_js("console.log('Hello')")

            # With callback
            def on_result(result):
                print(f"Result: {result}")
            window.execute_js("1 + 1", callback=on_result)
        """
        if self.id is not None:
            if callback is not None:
                # 生成唯一的 callbackId 并注册回调
                self._js_callback_id_counter += 1
                callback_id = self._js_callback_id_counter
                self._js_callbacks[callback_id] = callback

                # 确保已注册 javascript-result 事件处理器
                self._ensure_js_result_handler()

                # 包装脚本以返回 callbackId
                # 3.x 页面可能引入官方 Web SDK（window.jade），也可能直接用运行库桥
                wrapped_script = f"""
(function() {{
    function report(payload) {{
        var body = JSON.stringify(payload);
        if (typeof jade !== 'undefined' && jade && jade.invoke) {{
            jade.invoke('__js_result__', body);
        }} else if (window.__JADEVIEW_INTERNALS__
                   && window.__JADEVIEW_INTERNALS__.request) {{
            window.__JADEVIEW_INTERNALS__.request('__js_result__', body);
        }} else {{
            console.warn('[jadeui] no JadeView bridge available for JS result');
        }}
    }}
    try {{
        var result = eval({repr(script)});
        report({{ callbackId: {callback_id}, result: result }});
    }} catch (e) {{
        report({{ callbackId: {callback_id}, error: e.message }});
    }}
}})();
"""
                self.dll_manager.execute_javascript(self.id, wrapped_script.encode("utf-8"))
            else:
                self.dll_manager.execute_javascript(self.id, script.encode("utf-8"))
        return self

    def _ensure_js_result_handler(self) -> None:
        """确保已注册 JavaScript 结果处理器"""
        if "__js_result__" in self._registered_jade_events:
            return

        from .ipc import IPCManager

        ipc = IPCManager(self.dll_manager)

        @ipc.on("__js_result__")
        def handle_js_result(window_id: int, message: str) -> int:
            try:
                data = _json_object(message)
                callback_id = data.get("callbackId")
                result = data.get("result")
                error = data.get("error")

                if callback_id and callback_id in self._js_callbacks:
                    callback = self._js_callbacks.pop(callback_id)
                    if error:
                        logger.error(f"JS execution error: {error}")
                        callback(None)
                    else:
                        callback(result)
            except Exception as e:
                logger.error(f"Error handling JS result: {e}")
            return 1

        self._registered_jade_events.add("__js_result__")
        logger.info("JavaScript result handler registered")

    def eval(self, script: str, callback: Optional[Callable[[Any], Any]] = None) -> "Window":
        """Execute JavaScript (alias for execute_js)

        Args:
            script: JavaScript code to execute
            callback: Optional callback function to receive the result

        Returns:
            Self for chaining
        """
        return self.execute_js(script, callback)

    def reload(self) -> "Window":
        """Reload the current page in the WebView

        Reloads the current page content, equivalent to browser's refresh button.

        Note:
            Requires JadeView DLL version 0.2 or above.

        Returns:
            Self for chaining
        """
        if self.id is not None:
            self.dll_manager.reload_webview_window(self.id)
        return self

    def refresh(self) -> "Window":
        """Refresh the current page (alias for reload)

        Returns:
            Self for chaining
        """
        return self.reload()

    # ==================== State Queries ====================

    @property
    def is_visible(self) -> bool:
        """Check if window is visible"""
        if self.id is not None:
            return self.dll_manager.is_window_visible(self.id) == 1
        return False

    @property
    def is_maximized(self) -> bool:
        """Check if window is maximized"""
        if self.id is not None:
            return self.dll_manager.is_window_maximized(self.id) == 1
        return False

    @property
    def is_minimized(self) -> bool:
        """Check if window is minimized"""
        if self.id is not None:
            return self.dll_manager.is_window_minimized(self.id) == 1
        return False

    @property
    def is_focused(self) -> bool:
        """Check if window is focused"""
        if self.id is not None:
            return self.dll_manager.is_window_focused(self.id) == 1
        return False

    @property
    def is_fullscreen(self) -> bool:
        """Check if window is in fullscreen mode

        Note:
            Requires JadeView DLL version 0.2.1 or above for accurate query.
            Falls back to local state tracking for older versions.
        """
        if self.id is not None:
            # Try to query DLL first (JadeView 0.2.1+)
            if self.dll_manager.has_function("is_window_fullscreen"):
                return self.dll_manager.is_window_fullscreen(self.id) == 1
        # Fallback to local tracking
        return self._options.get("fullscreen", False)

    # ==================== Window Creation ====================

    def _create_window(self) -> None:
        """Create the actual window using the DLL"""
        # Prepare background color (JadeView 2.x: 改为 "#RRGGBBAA" 字符串)
        background_color = rgba_to_hex(self._options.get("background_color"))

        # Prepare theme
        theme = self._options.get("theme", Theme.SYSTEM)
        if isinstance(theme, str):
            theme = theme.encode("utf-8")

        # Resolve frame_style (JadeView 2.x: 合并 remove_titlebar / borderless)
        # 优先使用显式 frame_style；否则从旧选项推导。
        frame_style = self._options.get("frame_style")
        if frame_style is None:
            if self._options.get("borderless") or self._options.get("native_borderless"):
                frame_style = "borderless"
            elif self._options.get("remove_titlebar"):
                frame_style = "no-titlebar"
            else:
                frame_style = "normal"
        if isinstance(frame_style, str):
            frame_style = frame_style.encode("utf-8")

        # JadeView 3.x 的创建期样式：显式传入时优先生效（frame_style 作为回退）
        title_bar_style = self._options.get("title_bar_style")
        if isinstance(title_bar_style, str):
            title_bar_style = title_bar_style.encode("utf-8")
        background_material = self._options.get("background_material")
        if isinstance(background_material, str):
            background_material = background_material.encode("utf-8")

        # Create window options (JadeView 3.x)
        window_options = WebViewWindowOptions(
            title=self._title.encode("utf-8"),
            width=self._width,
            height=self._height,
            resizable=self._options.get("resizable", True),
            frame_style=frame_style,
            noframe=self._options.get("noframe"),
            title_bar_style=title_bar_style,
            background_material=background_material,
            titlebar_back=self._options.get("titlebar_back", 1),
            titlebar_refresh=self._options.get("titlebar_refresh", 1),
            titlebar_icon=self._options.get("titlebar_icon", 1),
            transparent=self._options.get("transparent", False),
            background_color=background_color,
            always_on_top=self._options.get("always_on_top", False),
            theme=theme,
            maximized=self._options.get("maximized", False),
            maximizable=self._options.get("maximizable", True),
            minimizable=self._options.get("minimizable", True),
            x=self._options.get("x", -1),
            y=self._options.get("y", -1),
            min_width=self._options.get("min_width", 0),
            min_height=self._options.get("min_height", 0),
            max_width=self._options.get("max_width", 0),
            max_height=self._options.get("max_height", 0),
            fullscreen=self._options.get("fullscreen", False),
            focus=self._options.get("focus", True),
            hide_window=self._options.get("hide_window", False),
            use_page_icon=self._options.get("use_page_icon", True),
            content_protection=self._options.get("content_protection", False),
            auto_save_state=self._options.get("auto_save_state", False),
            skip_taskbar=self._options.get("skip_taskbar", False),
            no_activate=self._options.get("no_activate", False),
        )

        # Prepare WebView settings
        user_agent = self._options.get("user_agent")
        preload_js = self._options.get("preload_js")
        if self._options.get("drag_regions"):
            from ._window_drag import DRAG_PRELOAD, handle_drag
            from .ipc import IPCManager

            # IPC channels are shared by the runtime. Keep the callback alive across windows.
            if Window._drag_ipc is None:
                drag_ipc = IPCManager(self.dll_manager)
                drag_ipc.register_handler("__jadeui_drag_window__", handle_drag)
                Window._drag_ipc = drag_ipc
            preload_js = (preload_js or "") + "\n" + DRAG_PRELOAD
        postmessage_whitelist = self._options.get("postmessage_whitelist")
        cors_whitelist = self._options.get("cors_whitelist")
        proxy_url = self._options.get("proxy_url")

        # JadeView 2.x: 语义由 disable_right_click 反转为 allow_right_click
        allow_right_click = self._options.get(
            "allow_right_click", not self._options.get("disable_right_click", False)
        )

        settings = WebViewSettings(
            autoplay=self._options.get("autoplay", False),
            background_throttling=self._options.get("background_throttling", False),
            allow_right_click=allow_right_click,
            ua=user_agent.encode("utf-8") if user_agent else None,
            # JadeView 3.3 不再注入 window.jade，页面需自行引入官方 Web SDK
            preload_js=preload_js.encode("utf-8") if preload_js else None,
            allow_fullscreen=self._options.get("allow_fullscreen", True),
            postmessage_whitelist=postmessage_whitelist.encode("utf-8")
            if postmessage_whitelist
            else None,
            cors_whitelist=cors_whitelist.encode("utf-8") if cors_whitelist else None,
            autofill=self._options.get("autofill", False),
            general_autofill_enabled=self._options.get("general_autofill_enabled", False),
            incognito=self._options.get("incognito", False),
            disable_clipboard=self._options.get("disable_clipboard", False),
            proxy_url=proxy_url.encode("utf-8") if proxy_url else None,
            focused=self._options.get("focused", self._options.get("focus", True)),
        )

        # Prepare URL
        url_bytes = self._url.encode("utf-8") if self._url else b""

        # JadeView 3.x: 内容保护/状态保存/闪屏/圆角走独立的 features 结构
        window_features = window_options.to_features(
            splash=self._options.get("splash"),
            corner_radius=int(self._options.get("corner_radius", 0) or 0),
        )

        # Create window
        try:
            use_native_borderless = bool(self._options.get("native_borderless"))
            if not self._options.get("with_webview", True) and self.dll_manager.has_function(
                "create_window"
            ):
                # 只建原生窗口，不附带 WebView（后续可用 add_webview 挂载）
                self.id = self.dll_manager.create_window(
                    0,
                    ctypes.byref(window_options),
                    ctypes.byref(window_features),
                )
            elif use_native_borderless and self.dll_manager.has_function(
                "create_borderless_webview_window"
            ):
                # 专用无边框 API：仅接受 url + WebViewSettings（无 WindowOptions）
                self.id = self.dll_manager.create_borderless_webview_window(
                    url_bytes,
                    ctypes.byref(settings),
                )
            else:
                if use_native_borderless:
                    logger.warning(
                        "create_borderless_webview_window 不可用，回退 create_webview_window"
                    )
                self.id = self.dll_manager.create_webview_window(
                    url_bytes,
                    0,  # parent window ID
                    ctypes.byref(window_options),
                    ctypes.byref(settings),
                    ctypes.byref(window_features),
                )

            if self.id == 0:
                raise WindowCreationError("Failed to create window")

            logger.info(f"Window created with ID: {self.id}")

            # Register in window registry
            Window._windows[self.id] = self

            # Apply theme and backdrop after creation
            if theme:
                self.dll_manager.set_window_theme(self.id, theme)

            # 应用 backdrop（优先使用 set_backdrop 设置的值）
            backdrop = self._pending_backdrop or self._options.get("backdrop")
            if backdrop:
                self.dll_manager.set_window_backdrop(self.id, backdrop.encode("utf-8"))
                self._pending_backdrop = None  # 清除待处理设置

            # Set up event handlers
            self._setup_event_handlers()

            # Emit created event
            self.emit("created", self)

        except Exception as e:
            raise WindowCreationError(f"Failed to create window: {e}")

    def _setup_event_handlers(self) -> None:
        """Set up event handlers for the window

        Uses jade_on to register global event handlers (only once per class).
        This replaces the deprecated set_window_event_handlers API.
        """
        if self.id is None:
            return

        # Register global handlers only once (class-level)
        if not Window._global_handlers_registered:
            self._register_global_event_handlers()
            Window._global_handlers_registered = True

    @classmethod
    def _register_global_event_handlers(cls) -> None:
        """Register global event handlers using jade_on

        This replaces the deprecated set_window_event_handlers API.
        All window events are now handled through jade_on.
        """
        dll = DLLManager()

        # Register window-closed event handler
        @GenericWindowEventCallback
        def window_closed_callback(window_id: int, json_data: bytes) -> int:
            try:
                window = cls._windows.get(window_id)
                if window:
                    window._on_closed()
            except Exception as e:
                logger.error(f"Error in window-closed handler: {e}")
            return 0

        cls._global_callbacks.append(window_closed_callback)
        cls._global_callback_ids = getattr(cls, "_global_callback_ids", {})
        cls._global_callback_ids["window-closed"] = dll.jade_on(
            b"window-closed",
            ctypes.cast(window_closed_callback, ctypes.c_void_p),
        )

        # Register page load events via jade_on
        # webview-did-finish-load: {"url": "...", "window_id": ...}
        @GenericWindowEventCallback
        def page_load_callback(webview_id: int, json_data: bytes) -> int:
            try:
                data_str = json_data.decode("utf-8") if json_data else "{}"
                window_id = dll.window_id_for_view(webview_id)
                window = cls._windows.get(window_id)
                if window:
                    data = _json_object(data_str)
                    url = data.get("url", "")
                    logger.debug(f"Page load: {window_id}, {url}")
                    window.emit("page-loaded", url, "complete")
            except Exception as e:
                logger.error(f"Error in page-load handler: {e}")
            return 0

        cls._global_callbacks.append(page_load_callback)
        cls._global_callback_ids["webview-did-finish-load"] = dll.jade_on(
            b"webview-did-finish-load",
            ctypes.cast(page_load_callback, ctypes.c_void_p),
        )

        logger.info("Global event handlers registered via jade_on")

    def _on_closed(self) -> None:
        """Handle window closed"""
        if self.id is not None:
            self._drag_origin = None
            if self.id in Window._windows:
                del Window._windows[self.id]
            self.emit("closed")
            self.id = None

    def _on_file_drop(self, window_id: int, json_data: bytes):
        """Handle drag-drop events

        JadeView 2.x 数据格式:
            {"type": "enter"|"over"|"drop"|"leave", "paths": [...], "x": x, "y": y}
        其中 ``paths`` 仅在 enter/drop 阶段存在。仅在 ``drop`` 阶段对外分发
        ``file-drop`` 事件（携带文件路径列表与坐标）。同时分发底层 ``drag-drop``
        事件以便需要 enter/over/leave 阶段的高级用法。

        兼容旧格式 ``{"files": [...], "x", "y"}``（无 type 字段时按 drop 处理）。
        """
        try:
            data_str = json_data.decode("utf-8") if json_data else "{}"
            data = _json_object(data_str)

            phase = data.get("type")
            x = data.get("x", 0)
            y = data.get("y", 0)
            paths = data.get("paths", data.get("files", []))

            response_ptr = None

            # 透传底层 drag-drop 事件（enter/over/drop/leave）
            for cb in list(self._listeners.get("drag-drop", [])):
                try:
                    ptr = self._callback_result_to_ptr(cb(data))
                    if ptr:
                        response_ptr = ptr
                        break
                except Exception as e:
                    logger.error(f"Error in drag-drop callback: {e}")

            # 仅在 drop 阶段（或旧格式无 type）时触发兼容的 file-drop 回调
            if response_ptr is None and (phase is None or phase == "drop"):
                logger.debug(f"File drop: window={window_id}, paths={paths}, x={x}, y={y}")
                for cb in list(self._listeners.get("file-drop", [])):
                    try:
                        ptr = self._callback_result_to_ptr(cb(paths, x, y))
                        if ptr:
                            response_ptr = ptr
                            break
                    except Exception as e:
                        logger.error(f"Error in file-drop callback: {e}")

            return response_ptr or 0
        except Exception as e:
            logger.error(f"Error parsing drag-drop data: {e}")
            return 0

    # ==================== Static Methods ====================

    @staticmethod
    def get_window_count() -> int:
        """Get the number of active windows

        Returns:
            Number of active windows
        """
        dll = DLLManager()
        if dll.is_loaded():
            return dll.get_window_count()
        return 0

    @staticmethod
    def get_window_by_id(window_id: int) -> Optional["Window"]:
        """Get a window by its ID

        Args:
            window_id: Window ID

        Returns:
            Window instance or None
        """
        return Window._windows.get(window_id)

    @staticmethod
    def get_id_from_hwnd(hwnd: int) -> int:
        """根据原生 HWND 获取 JadeView window_id（JadeView 2.3+）。"""
        dll = DLLManager()
        if not dll.is_loaded():
            dll.load()
        if dll.has_function("get_window_id"):
            return int(dll.get_window_id(hwnd))
        return 0

    @staticmethod
    def get_all_windows() -> list["Window"]:
        """Get all active windows

        Returns:
            List of active Window instances
        """
        return list(Window._windows.values())

    # ==================== Dunder Methods ====================

    def __repr__(self) -> str:
        return f"Window(id={self.id}, title='{self._title}', size={self._width}x{self._height})"

    def __enter__(self) -> "Window":
        """Context manager entry"""
        if self.id is None:
            self._create_window()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        """Context manager exit"""
        self.close()
