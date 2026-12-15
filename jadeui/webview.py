"""
JadeUI WebView / 请求 / 事件订阅

JadeView 3.x 公共能力：一个窗口可挂多个 WebView，每个 WebView 支持独立布局；
所有异步操作返回 :class:`Request`，可按需等待或轮询；
应用 / 窗口 / WebView 事件通过 ``on_*_event`` 订阅，返回可取消的句柄。
"""

from __future__ import annotations

import ctypes
import json
import logging
import re
import threading
import time
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Tuple, Union

from .core import DLLManager
from .core.types import (
    REQUEST_CANCELLED,
    REQUEST_FAILED,
    REQUEST_SUCCEEDED,
    STATE_CLOSING,
    STATE_CRASHED,
    STATE_DESTROYED,
    STATE_DESTROYING,
    STATE_FAILED,
    STATE_READY,
    JadeEventCallback,
    JadeObjectState,
    JadeRequestResult,
    WebViewBounds,
    WebViewBoundsResult,
    WebViewSettings,
)

if TYPE_CHECKING:
    from .window import Window

logger = logging.getLogger(__name__)

# 终止态：请求已有结果
_TERMINAL_REQUEST_STATES = (REQUEST_SUCCEEDED, REQUEST_FAILED, REQUEST_CANCELLED)
# 终止态：对象已不可用
_TERMINAL_OBJECT_STATES = (
    STATE_CLOSING,
    STATE_DESTROYING,
    STATE_DESTROYED,
    STATE_FAILED,
    STATE_CRASHED,
)


def _encode(value: Union[str, bytes]) -> bytes:
    return value.encode("utf-8") if isinstance(value, str) else value


def _dimension(value: Any, default: str) -> bytes:
    """把单个布局值转换成运行库要求的字符串

    运行库要求非零长度必须带单位（``px`` 或 ``%``），纯数字会被拒绝；
    这里把数字与数字字符串统一补成 ``px``。
    """
    if value is None:
        return default.encode("utf-8")
    if isinstance(value, bool):
        value = int(value)
    if isinstance(value, (int, float)):
        text = f"{value:g}"
    else:
        text = str(value).strip()
    if not text:
        return default.encode("utf-8")
    if text in ("0", "-0", "0.0"):
        return b"0"
    if re.fullmatch(r"-?\d+(?:\.\d+)?", text):
        return f"{text}px".encode("utf-8")
    return text.encode("utf-8")


def to_bounds(value: Any = None) -> WebViewBounds:
    """把多种布局写法转换成 ``WebViewBounds``

    支持 ``None``（铺满）、``WebViewBounds``、``dict``（x/y/width/height）、
    ``(x, y, width, height)`` 元组；数字按像素处理（自动补 ``px``），
    带单位的字符串原样传递。
    """
    if value is None:
        return WebViewBounds()
    if isinstance(value, WebViewBounds):
        return value
    if isinstance(value, dict):
        items = (
            value.get("x", 0),
            value.get("y", 0),
            value.get("width", "100%"),
            value.get("height", "100%"),
        )
    else:
        items = tuple(value)
        if len(items) != 4:
            raise ValueError("bounds 需要 4 个值: x, y, width, height")
    return WebViewBounds(
        _dimension(items[0], "0"),
        _dimension(items[1], "0"),
        _dimension(items[2], "100%"),
        _dimension(items[3], "100%"),
    )


class Request:
    """运行库异步请求

    ``execute_webview_script`` / ``set_webview_bounds`` 等接口返回请求 ID，
    这里封装成可等待对象；``wait()`` 返回运行库给出的结果文本（通常是 JSON）。
    """

    def __init__(self, request_id: int, dll: Optional[DLLManager] = None):
        self.id = int(request_id)
        self._dll = dll or DLLManager()
        self._finished = False
        self._value: Optional[str] = None
        self._error: Optional[str] = None

    @property
    def ok(self) -> bool:
        """运行库是否接受了该请求"""
        return bool(self.id)

    def poll(self) -> Tuple[bool, Optional[str]]:
        """查询一次结果，返回 ``(是否终止, 结果文本)``"""
        if self._finished:
            if self._error:
                raise RuntimeError(self._error)
            return True, self._value
        if not self.id:
            return True, None

        result = JadeRequestResult()
        code = self._dll.get_request_result(self.id, ctypes.byref(result))
        if code != 0:
            self._finished = True
            self._error = f"请求 {self.id} 不可用（可能已过期）"
            raise RuntimeError(self._error)
        try:
            if result.state not in _TERMINAL_REQUEST_STATES:
                return False, None
            message = (
                ctypes.string_at(result.message).decode("utf-8", "replace")
                if result.message
                else ""
            )
            if result.state != REQUEST_SUCCEEDED or result.error_code:
                self._error = message or f"request failed ({result.error_code})"
                raise RuntimeError(self._error)
            self._value = message
            return True, message
        finally:
            terminal = result.state in _TERMINAL_REQUEST_STATES
            self._dll.free_request_result(ctypes.byref(result))
            if terminal:
                try:
                    self._dll.release_request(self.id)
                except Exception:  # pragma: no cover - 释放失败不影响结果
                    pass
                self._finished = True

    def wait(self, timeout: float = 35.0) -> Optional[str]:
        """阻塞到请求终止，返回结果文本；超时抛 ``TimeoutError``"""
        deadline = time.monotonic() + timeout
        while True:
            ready, value = self.poll()
            if ready:
                return value
            if time.monotonic() >= deadline:
                raise TimeoutError(f"请求 {self.id} 仍未完成")
            time.sleep(0.01)

    async def _wait_async(self) -> Optional[str]:
        import asyncio

        while True:
            ready, value = self.poll()
            if ready:
                return value
            await asyncio.sleep(0.01)

    def __await__(self):
        return self._wait_async().__await__()

    def __bool__(self) -> bool:
        return self.ok

    def __repr__(self) -> str:
        return f"Request(id={self.id}, finished={self._finished})"


class EventSubscription:
    """事件订阅句柄；``unsubscribe()`` 或上下文退出时取消"""

    def __init__(
        self,
        subscription_id: int,
        dll: Optional[DLLManager] = None,
        keepalive: Any = None,
    ):
        self.id = int(subscription_id)
        self._dll = dll or DLLManager()
        self._keepalive = keepalive
        self._active = bool(self.id)

    def unsubscribe(self) -> bool:
        """提交注销请求。成功受理后，保留回调直至运行库确认没有在途调用。"""
        if not self._active:
            return False
        self._active = False
        try:
            request = Request(self._dll.unsubscribe_event(self.id), self._dll)
            if not request:
                self._active = True
                return False
            if request.poll()[0]:
                self._release_callback()
            else:
                # 回调可注销自身，不能在回调线程上等待它自己返回。
                threading.Thread(
                    target=self._finish_unsubscribe, args=(request,), daemon=True
                ).start()
            return True
        except Exception as e:
            self._active = True
            logger.warning(f"unsubscribe_event failed: {e}")
            return False

    def _finish_unsubscribe(self, request: Request) -> None:
        try:
            request.wait()
        except Exception as e:
            # 超时或失败时不能断定原生回调已经结束。
            self._active = True
            logger.warning(f"unsubscribe_event failed: {e}")
            return
        self._release_callback()

    def _release_callback(self) -> None:
        _ACTIVE_SUBSCRIPTIONS.pop(self.id, None)
        self._keepalive = None

    def __enter__(self) -> "EventSubscription":
        return self

    def __exit__(self, *_: Any) -> None:
        self.unsubscribe()

    def __repr__(self) -> str:
        return f"EventSubscription(id={self.id}, active={self._active})"


# 运行库保留回调指针，必须由 Python 侧持有引用直到取消订阅，
# 否则 ctypes 回调被回收后运行库再触发就会崩溃。
_ACTIVE_SUBSCRIPTIONS: Dict[int, "EventSubscription"] = {}


def _make_event_handler(callback: Callable[[Dict[str, Any]], Any]) -> JadeEventCallback:
    def _decode_data(event: Any) -> Any:
        try:
            raw = ctypes.string_at(event.data, event.data_size) if event.data else b""
        except (ValueError, OSError):  # pragma: no cover - 数据已失效
            return None
        if not raw:
            return None
        text = raw.decode("utf-8", "replace")
        try:
            return json.loads(text)
        except (ValueError, TypeError):
            return text

    @JadeEventCallback
    def handler(event_ptr: Any, _user: Any) -> None:
        try:
            event = event_ptr.contents
            payload = {
                "name": event.name.decode("utf-8") if event.name else "",
                "event_type": event.event_type,
                "source_kind": event.source_kind,
                "source_id": event.source_id,
                "window_id": event.window_id,
                "webview_id": event.webview_id,
                "sequence": event.sequence,
                "request_id": event.request_id,
                "state": event.state,
                "flags": event.flags,
                "error": event.error_code,
                "replayed": bool(event.flags & 1),
                "data": _decode_data(event),
            }
            callback(payload)
        except Exception as e:  # pragma: no cover - 回调异常不能抛回运行库
            logger.error(f"事件回调异常: {e}")

    return handler


def _subscribe(subscription_id: int, handler: Any, manager: DLLManager) -> EventSubscription:
    """登记订阅句柄，并持有 ctypes 回调引用直到取消"""
    subscription = EventSubscription(subscription_id, manager, keepalive=handler)
    if subscription_id:
        _ACTIVE_SUBSCRIPTIONS[subscription_id] = subscription
    else:
        logger.warning("运行库未接受事件订阅")
    return subscription


def _event_manager(dll: Optional[DLLManager]) -> DLLManager:
    manager = dll or DLLManager()
    if not manager.is_loaded():
        manager.load()
    return manager


def on_app_event(
    event_type: int,
    callback: Callable[[Dict[str, Any]], Any],
    dll: Optional[DLLManager] = None,
) -> EventSubscription:
    """订阅应用级事件（``event_type=0`` 表示全部）"""
    manager = _event_manager(dll)
    handler = _make_event_handler(callback)
    subscription_id = manager.on_app_event(event_type, handler, None)
    return _subscribe(subscription_id, handler, manager)


def on_window_event(
    window_id: int,
    event_type: int,
    callback: Callable[[Dict[str, Any]], Any],
    dll: Optional[DLLManager] = None,
) -> EventSubscription:
    """订阅指定窗口的事件"""
    manager = _event_manager(dll)
    handler = _make_event_handler(callback)
    subscription_id = manager.on_window_event(window_id, event_type, handler, None)
    return _subscribe(subscription_id, handler, manager)


def on_webview_event(
    webview_id: int,
    event_type: int,
    callback: Callable[[Dict[str, Any]], Any],
    dll: Optional[DLLManager] = None,
) -> EventSubscription:
    """订阅指定 WebView 的事件"""
    manager = _event_manager(dll)
    handler = _make_event_handler(callback)
    subscription_id = manager.on_webview_event(webview_id, event_type, handler, None)
    return _subscribe(subscription_id, handler, manager)


class WebView:
    """JadeView 3.x WebView 对象

    通过 :meth:`Window.add_webview` 或 :attr:`Window.default_webview` 获取。
    所有异步接口返回 :class:`Request`，可 ``.wait()`` 或 ``await``。
    """

    def __init__(
        self,
        webview_id: int,
        window: Optional["Window"] = None,
        dll: Optional[DLLManager] = None,
    ):
        self.id = int(webview_id)
        self.window = window
        self.dll_manager = dll or (window.dll_manager if window else DLLManager())

    # ---------- 导航 ----------

    def navigate(self, url: str) -> Request:
        """导航到指定 URL"""
        return Request(self.dll_manager.navigate_webview(self.id, _encode(url)), self.dll_manager)

    def reload(self) -> Request:
        """刷新页面"""
        return Request(self.dll_manager.reload_webview(self.id), self.dll_manager)

    def evaluate(self, script: str) -> Request:
        """执行 JavaScript，结果通过 ``Request.wait()`` 获取"""
        return Request(
            self.dll_manager.execute_webview_script(self.id, _encode(script)),
            self.dll_manager,
        )

    def go_back(self) -> bool:
        return self.dll_manager.webview_go_back(self.id) == 1

    def go_forward(self) -> bool:
        return self.dll_manager.webview_go_forward(self.id) == 1

    def can_go_back(self) -> bool:
        return self.dll_manager.webview_can_go_back(self.id) == 1

    def can_go_forward(self) -> bool:
        return self.dll_manager.webview_can_go_forward(self.id) == 1

    def get_url(self, buffer_size: int = 4096) -> Optional[str]:
        buffer = ctypes.create_string_buffer(buffer_size)
        if self.dll_manager.get_webview_url(self.id, buffer, buffer_size) > 0:
            return buffer.value.decode("utf-8", "replace")
        return None

    # ---------- 布局与可见性 ----------

    def set_bounds(self, bounds: Any) -> Request:
        """设置布局；支持 dict / 元组 / ``WebViewBounds``"""
        return Request(
            self.dll_manager.set_webview_bounds(self.id, ctypes.byref(to_bounds(bounds))),
            self.dll_manager,
        )

    def get_bounds(self) -> Optional[Dict[str, Any]]:
        result = WebViewBoundsResult()
        if self.dll_manager.get_webview_bounds(self.id, ctypes.byref(result)) != 0:
            return None
        try:
            return {
                "x": result.logical.x,
                "y": result.logical.y,
                "width": result.logical.width,
                "height": result.logical.height,
                "physical": {
                    "x": result.physical.x,
                    "y": result.physical.y,
                    "width": result.physical.width,
                    "height": result.physical.height,
                },
            }
        finally:
            self.dll_manager.free_webview_bounds_result(ctypes.byref(result))

    def set_visible(self, visible: bool = True) -> Request:
        return Request(
            self.dll_manager.set_webview_visible(self.id, 1 if visible else 0), self.dll_manager
        )

    def focus(self) -> Request:
        return Request(self.dll_manager.focus_webview(self.id), self.dll_manager)

    def destroy(self) -> Request:
        return Request(self.dll_manager.destroy_webview(self.id), self.dll_manager)

    def recreate(
        self, url: str = "about:blank", settings: Optional[WebViewSettings] = None
    ) -> Request:
        return Request(
            self.dll_manager.recreate_webview(
                self.id,
                _encode(url),
                ctypes.byref(settings) if settings is not None else None,
            ),
            self.dll_manager,
        )

    # ---------- 其他 ----------

    def set_zoom(self, level: float) -> bool:
        return self.dll_manager.set_webview_zoom(self.id, float(level)) == 1

    def open_devtools(self) -> bool:
        return self.dll_manager.open_devtools(self.id) == 1

    def close_devtools(self) -> bool:
        return self.dll_manager.close_devtools(self.id) == 1

    def set_context_menu(self, items: List[Any]) -> bool:
        """设置页面右键菜单（声明式模板）"""
        from .menu import build_context_menu_rows

        rows = build_context_menu_rows(items)
        if not rows:
            return self.dll_manager.jade_webview_clear_context_menu(self.id) == 1
        array = (type(rows[0]) * len(rows))(*rows)
        return self.dll_manager.jade_webview_set_context_menu(self.id, array, len(rows)) == 1

    def state(self) -> JadeObjectState:
        """当前对象状态（``JadeObjectState``）"""
        state = JadeObjectState()
        code = self.dll_manager.get_webview_state(self.id, ctypes.byref(state))
        if code != 0:
            raise RuntimeError(f"get_webview_state 失败: {code}")
        return state

    def wait_ready(self, timeout: float = 30.0) -> JadeObjectState:
        """等待 WebView 进入 READY"""
        deadline = time.monotonic() + timeout
        while True:
            state = self.state()
            if state.state == STATE_READY:
                return state
            if state.state in _TERMINAL_OBJECT_STATES:
                raise RuntimeError(
                    f"WebView {self.id} 未能就绪（state={state.state}, error={state.error_code}）"
                )
            if time.monotonic() >= deadline:
                raise TimeoutError(f"WebView {self.id} 创建仍在等待")
            time.sleep(0.01)

    @property
    def parent_window_id(self) -> int:
        return int(self.dll_manager.get_webview_parent_window_id(self.id))

    def __repr__(self) -> str:
        return f"WebView(id={self.id})"
