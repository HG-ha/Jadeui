"""
JadeUI IPC Manager

Inter-process communication between Python backend and web frontend.
"""

from __future__ import annotations

import logging
import os
import weakref
from typing import Any, Callable, Dict, Optional, Tuple

from .core import DLLManager
from .core.types import IpcCallback, IPCHandler
from .exceptions import IPCError

logger = logging.getLogger(__name__)


def _ipc_debug_enabled() -> bool:
    return os.environ.get("JADEUI_IPC_DEBUG", "").lower() in {"1", "true", "yes", "on"}


def _ipc_message_preview(message: str, limit: int = 512) -> str:
    """Return a bounded log representation for potentially large IPC payloads."""
    if len(message) <= limit:
        return message
    return f"{message[:limit]}... <truncated, chars={len(message)}>"


class IPCManager:
    """Manager for inter-process communication

    Handles IPC channels for communication between Python backend and web frontend.
    Allows registering handlers for different message types and sending messages to windows.

    Example:
        ipc = IPCManager()

        @ipc.on('chat')
        def handle_chat(window_id, message):
            print(f"Received: {message}")
            return f"Echo: {message}"

        ipc.send(window_id, 'chat', 'Hello from Python!')
    """

    _instances: weakref.WeakSet["IPCManager"] = weakref.WeakSet()

    def __init__(self, dll_manager: Optional[DLLManager] = None):
        """Initialize IPC manager

        Args:
            dll_manager: DLL manager instance (uses global if None)
        """
        self.dll_manager = dll_manager or DLLManager()
        if not self.dll_manager.is_loaded():
            self.dll_manager.load()

        self._handlers: Dict[str, Tuple[Callable[[int, str], Any], bool]] = {}
        self._ipc_callbacks: Dict[str, IpcCallback] = {}
        self._callbacks = []  # Prevent garbage collection
        self._instances.add(self)

    def register_handler(
        self, channel: str, handler: IPCHandler, *, source_webview: bool = False
    ) -> None:
        """Register an IPC message handler

        Args:
            channel: IPC channel name
            handler: Function receiving the source ID and the message
            source_webview: Pass the originating WebView ID instead of the default parent window ID

        Raises:
            IPCError: If handler registration fails
        """
        if channel in self._handlers:
            logger.warning(f"Handler for channel '{channel}' already exists, replacing")

        self._handlers[channel] = (handler, source_webview)
        self._bind_handler(channel)

    def _bind_handler(self, channel: str) -> None:
        """Bind one registered handler to the native runtime."""
        if channel not in self._handlers:
            raise IPCError(f"No IPC handler registered for channel '{channel}'")

        # Create ctypes callback (返回 void* - jade_text_create 指针)
        @IpcCallback
        def ipc_callback(webview_id, message):
            # 与 JadeView.h 一致：invoke 来源就是发起请求的 WebView ID。
            return self._handle_message(webview_id, channel, message)

        old_callback = self._ipc_callbacks.get(channel)
        if old_callback is not None:
            try:
                self._callbacks.remove(old_callback)
            except ValueError:
                pass

        self._ipc_callbacks[channel] = ipc_callback
        self._callbacks.append(ipc_callback)

        # Register with DLL
        import ctypes

        result = self.dll_manager.register_ipc_handler(
            channel.encode("utf-8"),
            ctypes.cast(ipc_callback, ctypes.c_void_p),  # type: ignore
        )

        if result != 1:
            raise IPCError(f"Failed to register IPC handler for channel '{channel}'")

        logger.info(f"Registered IPC handler for channel: {channel}")

    def rebind_handlers(self) -> None:
        """Re-register all handlers after JadeView initialization."""
        for channel in list(self._handlers):
            self._bind_handler(channel)

    @classmethod
    def rebind_all(cls) -> None:
        """Re-register handlers for all IPC managers."""
        for manager in list(cls._instances):
            manager.rebind_handlers()

    def send(self, window_id: int, channel: str, message: str) -> None:
        """Send an IPC message to a window

        This method is safe to call from within IPC handlers.

        Args:
            window_id: Target window ID
            channel: IPC channel name
            message: Message content

        Raises:
            IPCError: If message sending fails
        """
        import ctypes

        # 使用 jade_text_create 创建 DLL 管理的安全指针
        # 这解决了在 IPC 回调中调用 send() 时的内存管理问题
        message_bytes = message.encode("utf-8")
        message_ptr = self.dll_manager.jade_text_create(message_bytes)

        if message_ptr:
            # 将 void* 转换为 c_char_p
            message_char_p = ctypes.cast(message_ptr, ctypes.c_char_p)
            result = self.dll_manager.send_ipc_message(
                window_id, channel.encode("utf-8"), message_char_p
            )
        else:
            # 回退到直接传递
            result = self.dll_manager.send_ipc_message(
                window_id, channel.encode("utf-8"), message_bytes
            )

        if result != 1:
            raise IPCError(f"Failed to send IPC message on channel '{channel}'")

        logger.debug(f"Sent IPC message to window {window_id} on channel '{channel}': {message}")

    def broadcast(self, channel: str, message: str) -> None:
        """Broadcast an IPC message to all windows (not implemented)"""
        logger.warning("broadcast() not implemented - would need window enumeration")

    def send_to_view(self, webview_id: int, channel: str, message: str) -> None:
        """向指定 WebView 发送 IPC 消息（多 WebView 场景）

        Args:
            webview_id: 目标 WebView ID
            channel: IPC 通道名
            message: 消息内容

        Raises:
            IPCError: If message sending fails
        """
        dll = self.dll_manager.dll
        if dll is None:
            raise IPCError("DLL not loaded")
        message_bytes = message.encode("utf-8")
        pointer = self.dll_manager.jade_text_create(message_bytes)
        content = message_bytes
        if pointer:
            import ctypes as _ctypes

            content = _ctypes.cast(pointer, _ctypes.c_char_p)
        result = dll.send_ipc_message(
            int(webview_id),
            channel.encode("utf-8"),
            content,
        )
        if result != 1:
            raise IPCError(f"Failed to send IPC message to webview {webview_id} on '{channel}'")

    def _handle_message(self, webview_id: int, channel: str, message: bytes):
        """Internal message handler dispatcher

        JadeView 传入 WebView ID；默认按 Python SDK 的窗口接口约定转换为父窗口 ID。
        IPC 回调返回 void* (jade_text_create 创建的指针，或 0 表示无返回)
        """
        try:
            message_str = message.decode("utf-8") if message else ""
            if logger.isEnabledFor(logging.DEBUG):
                logger.debug(
                    "IPC message received: channel=%s, webview_id=%s, message=%s",
                    channel,
                    webview_id,
                    _ipc_message_preview(message_str),
                )
            if _ipc_debug_enabled():
                print(
                    f"[ipc] <- channel={channel} webview_id={webview_id} "
                    f"message={_ipc_message_preview(message_str)}",
                    flush=True,
                )

            registration = self._handlers.get(channel)
            if registration is not None:
                handler, source_webview = registration
                source_id = (
                    webview_id
                    if source_webview
                    else self.dll_manager.window_id_for_view(webview_id)
                )
                result = handler(source_id, message_str)
                if logger.isEnabledFor(logging.DEBUG):
                    logger.debug(
                        "IPC handler for '%s' returned: %s",
                        channel,
                        _ipc_message_preview(str(result)),
                    )
                if _ipc_debug_enabled():
                    print(
                        f"[ipc] -> channel={channel} result={_ipc_message_preview(str(result))}",
                        flush=True,
                    )

                # 如果有返回值，使用 jade_text_create 创建文本
                if result is not None:
                    response = str(result)
                    response_bytes = response.encode("utf-8")

                    # jade_text_create 现在返回 c_void_p，可以直接返回
                    ptr = self.dll_manager.jade_text_create(response_bytes)
                    if ptr:
                        return ptr

                return 0  # 无返回数据

            else:
                logger.warning(f"No handler registered for IPC channel: {channel}")
                return 0

        except Exception as e:
            logger.error(f"Error in IPC handler for channel '{channel}': {e}")
            import traceback

            traceback.print_exc()
            if _ipc_debug_enabled():
                response = f"IPC handler error on '{channel}': {type(e).__name__}: {e}"
                ptr = self.dll_manager.jade_text_create(response.encode("utf-8"))
                if ptr:
                    return ptr
            return 0

    def on(
        self, channel: str, *, source_webview: bool = False
    ) -> Callable[[IPCHandler], IPCHandler]:
        """Decorator to register an IPC handler

        Args:
            channel: IPC channel name
            source_webview: Pass the originating WebView ID instead of the default parent window ID

        Returns:
            Decorator function

        Example:
            ipc = IPCManager()

            @ipc.on('chat')
            def handle_chat(window_id, message):
                return f"Echo: {message}"
        """

        def decorator(handler: IPCHandler) -> IPCHandler:
            self.register_handler(channel, handler, source_webview=source_webview)
            return handler

        return decorator

    def remove_handler(self, channel: str) -> None:
        """Remove an IPC handler

        Args:
            channel: IPC channel name
        """
        if channel in self._handlers:
            del self._handlers[channel]
            logger.info(f"Removed IPC handler for channel: {channel}")
        else:
            logger.warning(f"No handler found for channel: {channel}")

    def list_handlers(self) -> list[str]:
        """List all registered IPC channels

        Returns:
            List of channel names
        """
        return list(self._handlers.keys())
