"""
JadeUI Application

Main application class for JadeUI desktop applications.
"""

import ctypes
import logging
import signal
import sys
import threading
import time
from typing import Any, Callable, Optional

from .core import DLLManager, LifecycleManager
from .core.types import (
    AppReadyCallback,
    GenericWindowEventCallback,
    WindowAllClosedCallback,
)
from .events import EventEmitter, Events, GlobalEventManager
from .exceptions import InitializationError

logger = logging.getLogger(__name__)


class JadeUIApp(EventEmitter):
    """Main JadeUI application class

    This is the central class for JadeUI applications. It manages the application
    lifecycle, DLL loading, and global event handling.

    Example:
        app = JadeUIApp()

        @app.on('ready')
        def on_ready():
            # Create windows here
            window = Window("My App")
            window.show()

        app.run()

    Events:
        - 'ready': Fired when app is initialized and ready
        - 'error': Fired when an error occurs
        - 'window-all-closed': Fired when all windows are closed
        - 'before-quit': Fired before app quits
        - 'second-instance': Fired on the first instance when another process starts
          (requires ``single_instance=True``); payload is ``{"argv": [...]}``
        - 'crash': Fired on SEH / panic / WebView2 process crash; payload is error code str

    Attributes:
        dll_manager: The DLL manager instance
        lifecycle_manager: The lifecycle manager instance
    """

    _instance: Optional["JadeUIApp"] = None

    def __new__(cls) -> "JadeUIApp":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self):
        if hasattr(self, "_initialized") and self._initialized:
            return

        super().__init__()
        self._initialized = False
        self.dll_manager = DLLManager()
        self.lifecycle_manager = LifecycleManager()
        self._dev_tools_enabled = False
        self._log_file: Optional[str] = None
        self._data_directory: Optional[str] = None
        self._shutting_down = False
        self._app_ready = False
        self._run_stop_event = threading.Event()

        # Callback references to prevent garbage collection
        self._callbacks: list = []
        # WebView 权限决策回调（3.x）
        self._permission_callback: Any = None

        # Global event manager
        self._global_events: Optional[GlobalEventManager] = None

    def _get_app_name(self) -> str:
        """获取应用名称用于数据目录隔离

        使用 JadeUI_ 前缀 + 随机名称，便于清理旧缓存

        Returns:
            应用名称字符串
        """
        import uuid

        return f"JadeUI_{uuid.uuid4().hex[:8]}"

    def _cleanup_old_data_dirs(self) -> None:
        """清理旧的 JadeUI 数据目录"""
        import os
        import shutil

        temp_dir = os.environ.get("TEMP", os.environ.get("TMP", ""))
        if not temp_dir:
            return

        jadeui_base = os.path.join(temp_dir, "JadeUI")
        if not os.path.exists(jadeui_base):
            return

        try:
            # 删除所有 JadeUI_ 开头的目录
            for name in os.listdir(jadeui_base):
                if name.startswith("JadeUI_"):
                    dir_path = os.path.join(jadeui_base, name)
                    if os.path.isdir(dir_path):
                        try:
                            shutil.rmtree(dir_path)
                            logger.debug(f"Cleaned up old data dir: {dir_path}")
                        except Exception as e:
                            logger.debug(f"Failed to clean {dir_path}: {e}")
        except Exception as e:
            logger.debug(f"Error during cleanup: {e}")

    @classmethod
    def get_instance(cls) -> Optional["JadeUIApp"]:
        """Get the singleton instance of the app

        Returns:
            The app instance or None if not created
        """
        return cls._instance

    def initialize(
        self,
        enable_dev_tools: bool = False,
        log_file: Optional[str] = None,
        data_directory: Optional[str] = None,
        app_name: Optional[str] = None,
        app_signature: Optional[str] = None,
        single_instance: bool = False,
    ) -> "JadeUIApp":
        """Initialize the JadeUI application

        Args:
            enable_dev_tools: Whether to enable developer tools (F12)
            log_file: Path to log file (None disables file logging)
            data_directory: WebView data directory
                           (None uses default: %LOCALAPPDATA%/JadeUI/<random>)
            app_name: Application name (JadeView 2.x; None 时自动推导).
                      用于 JAPK 签名包校验与通知等。
            app_signature: JAPK 签名包的 app_signature (JadeView 2.x，可选)
            single_instance: 是否启用单实例模式 (JadeView 2.x).
                      第二个实例启动时会触发 ``second-instance`` 事件。

        Returns:
            Self for chaining

        Raises:
            InitializationError: If initialization fails
        """
        if self._initialized:
            return self

        try:
            # Store configuration
            self._dev_tools_enabled = enable_dev_tools
            self._log_file = log_file

            # 清理旧的数据目录
            self._cleanup_old_data_dirs()

            # 设置默认数据目录: %TEMP%/JadeUI/<app_name>
            if data_directory is None:
                import os

                app_name = self._get_app_name()

                temp_dir = os.environ.get("TEMP", os.environ.get("TMP", ""))
                if temp_dir:
                    data_directory = os.path.join(temp_dir, "JadeUI", app_name)

            self._data_directory = data_directory

            # Initialize lifecycle manager
            self.lifecycle_manager.initialize()
            self.lifecycle_manager.add_cleanup_callback(self._cleanup)

            # Load DLL
            self.dll_manager.load()

            # Create global event manager
            self._global_events = GlobalEventManager(self.dll_manager)

            # 官方要求：jade_on("app-ready") 必须在 JadeView_init 之前注册，否则会漏掉首条通知
            self._register_global_events()

            # Initialize JadeView DLL
            # API (JadeView 2.x): JadeView_init(enable_devmod, log_path, data_directory,
            #                                   app_name, app_signature, single_instance)
            if app_name is None:
                app_name = self._get_app_name()
            self._app_name = app_name
            # JadeView 2.x 要求 app_signature 必须非空、合法 UTF-8，且 trim 后 >= 6 个字符。
            # 非 JAPK 应用没有专门签名时，回退使用 app_name 作为占位签名，并保证长度达标。
            if not app_signature:
                app_signature = app_name
            if len((app_signature or "").strip()) < 6:
                # 用固定后缀补足，保证 trim 后 >= 6 字符
                app_signature = f"{(app_signature or '').strip()}_jadeui_app"
            self._app_signature = app_signature
            result = self.dll_manager.JadeView_init(
                1 if enable_dev_tools else 0,
                log_file.encode("utf-8") if log_file else None,
                data_directory.encode("utf-8") if data_directory else None,
                app_name.encode("utf-8"),
                app_signature.encode("utf-8"),
                1 if single_instance else 0,
            )

            if result == 0:
                if single_instance:
                    raise InitializationError(
                        "JadeView DLL initialization failed "
                        "(another instance may already be running with single_instance=True)"
                    )
                raise InitializationError("JadeView DLL initialization failed")

            # Some runtimes clear IPC registrations during JadeView_init. Restore any
            # handlers that user code registered before app.run()/initialize().
            try:
                from .ipc import IPCManager

                IPCManager.rebind_all()
            except Exception as e:
                logger.warning(f"Failed to rebind IPC handlers after initialization: {e}")

            self._initialized = True
            logger.info("JadeUI application initialized successfully")
            return self

        except Exception as e:
            raise InitializationError(f"Failed to initialize JadeUI: {e}")

    def get_webview_version(self) -> Optional[str]:
        """Get the WebView engine version

        Returns:
            Version string (e.g., "120.0.2210.144") or None if not available
        """
        if not self._initialized:
            return None

        if not self.dll_manager.has_function("get_webview_version"):
            logger.debug("get_webview_version not available in DLL")
            return None

        try:
            buffer = ctypes.create_string_buffer(256)
            result = self.dll_manager.get_webview_version(buffer, 256)
            if result == 1:
                return buffer.value.decode("utf-8")
            return None
        except Exception as e:
            logger.debug(f"Failed to get WebView version: {e}")
            return None

    def _register_global_events(self) -> None:
        """Register global event handlers with the DLL

        事件回调签名: (window_id, event_data) -> void*
        """

        # Create app-ready callback
        # 官方：成功优先看 window_id == 1；同时兼容 JSON {"ok":true} / 旧纯文本
        @AppReadyCallback
        def app_ready_callback(window_id: int, event_data: ctypes.c_char_p):
            data_str = event_data.decode("utf-8") if event_data else ""
            logger.info(f"app-ready: window_id={window_id}, data={data_str!r}")

            if window_id == 1:
                self._on_app_ready(1, "success")
                return None

            try:
                import json as _json

                d = _json.loads(data_str)
                if isinstance(d, dict):
                    if d.get("ok"):
                        self._on_app_ready(1, d.get("message", "success"))
                        return None
                    self._on_app_ready(0, d.get("message", data_str or "unknown"))
                    return None
            except (ValueError, TypeError):
                pass

            if data_str.startswith("success") or "app-ready" in data_str:
                self._on_app_ready(1, "success")
                return None

            # window_id==0 且非成功形态：视为失败
            if window_id == 0:
                self._on_app_ready(0, data_str or "unknown")
                return None

            # 其它非 0 window_id：保守按成功处理（兼容异常实现）
            self._on_app_ready(1, data_str or "success")
            return None

        @WindowAllClosedCallback
        def window_all_closed_callback(window_id: int, event_data: ctypes.c_char_p):
            self._on_window_all_closed()
            return None

        @GenericWindowEventCallback
        def second_instance_callback(window_id: int, event_data: ctypes.c_char_p):
            self._on_second_instance(event_data)
            return None

        @GenericWindowEventCallback
        def crash_callback(window_id: int, event_data: ctypes.c_char_p):
            code = event_data.decode("utf-8") if event_data else ""
            logger.error(f"JadeView crash event: {code}")
            try:
                self.emit("crash", code)
                self.emit(Events.CRASH, code)
            except Exception as e:
                logger.error(f"Error in crash handler: {e}")
            return None

        # Store references to prevent garbage collection
        self._callbacks.append(app_ready_callback)
        self._callbacks.append(window_all_closed_callback)
        self._callbacks.append(second_instance_callback)
        self._callbacks.append(crash_callback)

        # Register with DLL (v1.0+: jade_on returns callback_id)
        self._app_ready_callback_id = self.dll_manager.jade_on(
            b"app-ready",
            app_ready_callback,
        )
        self._window_all_closed_callback_id = self.dll_manager.jade_on(
            b"window-all-closed",
            window_all_closed_callback,
        )
        self._second_instance_callback_id = self.dll_manager.jade_on(
            b"second-instance",
            second_instance_callback,
        )
        self._crash_callback_id = self.dll_manager.jade_on(
            b"crash",
            crash_callback,
        )

        logger.info("Global event handlers registered")

    def _on_second_instance(self, event_data: ctypes.c_char_p) -> None:
        """Handle second-instance event (single_instance mode)."""
        import json as _json

        data_str = event_data.decode("utf-8") if event_data else "{}"
        payload: Any
        try:
            parsed = _json.loads(data_str)
            payload = parsed if isinstance(parsed, dict) else {"argv": parsed}
        except (ValueError, TypeError):
            payload = {"argv": [data_str] if data_str else []}
        try:
            self.emit("second-instance", payload)
            self.emit(Events.SECOND_INSTANCE, payload)
        except Exception as e:
            logger.error(f"Error in second-instance handler: {e}")

    def _on_app_ready(self, success: int, reason: str) -> None:
        """Handle app-ready event"""
        try:
            if success == 1 and reason == "success":
                self._app_ready = True
                logger.info("JadeUI app ready")
                self.emit("ready")
            else:
                logger.error(f"JadeUI app failed to initialize: {reason}")
                self.emit(
                    "error",
                    InitializationError(f"App initialization failed: {reason}"),
                )
        except Exception as e:
            logger.error(f"Error in app-ready handler: {e}")

    def _on_window_all_closed(self) -> None:
        """Handle window-all-closed event"""
        logger.info("All windows closed")
        self._run_stop_event.set()
        self.emit("window-all-closed")
        # Default behavior: cleanup when all windows are closed
        self._cleanup()

    def _active_window_count(self) -> int:
        """Return the number of Python-tracked active windows."""
        try:
            from .window import Window

            return len(Window.get_all_windows())
        except Exception as e:
            logger.debug(f"Could not read active window count: {e}")
            return 0

    def _native_window_count(self) -> Optional[int]:
        """Return the native window count when the runtime exposes it."""
        try:
            if self.dll_manager.has_function("get_window_count"):
                return int(self.dll_manager.get_window_count())
        except Exception as e:
            logger.debug(f"Could not read native window count: {e}")
        return None

    def _wait_for_windows_after_native_loop_return(self, elapsed_seconds: float) -> None:
        """Keep non-Windows apps alive if the native loop returns with open windows."""
        if sys.platform == "win32" or self._active_window_count() == 0:
            return

        logger.warning(
            "Native message loop returned after %.3fs with active windows; "
            "waiting in Python fallback loop",
            elapsed_seconds,
        )
        while not self._shutting_down and self._active_window_count() > 0:
            native_count = self._native_window_count()
            if native_count == 0:
                logger.info("No native windows remain; leaving Python fallback loop")
                break
            if self._run_stop_event.wait(0.05):
                break

    def run(self) -> None:
        """Start the application message loop

        This method blocks until all windows are closed.
        Call this after setting up event handlers and windows.

        Supports Ctrl+C to terminate the application.
        """
        if not self._initialized:
            self.initialize()

        # 设置信号处理器
        self._setup_signal_handlers()

        logger.info("Starting JadeUI message loop")
        try:
            self._run_stop_event.clear()
            started_at = time.monotonic()
            self.dll_manager.run_message_loop()
            self._wait_for_windows_after_native_loop_return(
                time.monotonic() - started_at,
            )
        except KeyboardInterrupt:
            logger.info("Application interrupted by user (Ctrl+C)")
        finally:
            self._cleanup()

    def _setup_signal_handlers(self) -> None:
        """设置信号处理器以支持 Ctrl+C"""
        self._shutting_down = False

        def signal_handler(signum, frame):
            if self._shutting_down:
                return
            self._shutting_down = True
            logger.info(f"Received signal {signum}, shutting down...")
            self._force_quit()

        # 注册 SIGINT (Ctrl+C) 和 SIGTERM
        signal.signal(signal.SIGINT, signal_handler)
        signal.signal(signal.SIGTERM, signal_handler)

        # Windows: 设置控制台控制处理器
        if sys.platform == "win32":
            self._setup_windows_console_handler()

    def _setup_windows_console_handler(self) -> None:
        """设置 Windows 控制台控制处理器"""
        try:
            # 使用 ctypes 直接调用 Windows API
            kernel32 = ctypes.windll.kernel32

            # BOOL WINAPI HandlerRoutine(DWORD dwCtrlType)
            HANDLER_ROUTINE = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_ulong)

            CTRL_C_EVENT = 0
            CTRL_BREAK_EVENT = 1
            CTRL_CLOSE_EVENT = 2

            @HANDLER_ROUTINE
            def console_handler(ctrl_type):
                if ctrl_type in (CTRL_C_EVENT, CTRL_BREAK_EVENT, CTRL_CLOSE_EVENT):
                    if not self._shutting_down:
                        self._shutting_down = True
                        logger.info("Console control event received, shutting down...")
                        # 在新线程中执行清理，避免阻塞
                        threading.Thread(target=self._force_quit, daemon=True).start()
                    return True
                return False

            # 保存引用防止垃圾回收
            self._console_handler = console_handler
            kernel32.SetConsoleCtrlHandler(console_handler, True)
            logger.debug("Windows console handler registered")
        except Exception as e:
            logger.warning(f"Could not set Windows console handler: {e}")

    def _dll_exit(self) -> None:
        """清理所有窗口并结束消息循环

        JadeView 2.x 推荐 ``jadeview_exit``；旧 DLL 回退到 ``cleanup_all_windows``。
        """
        if self.dll_manager.has_function("jadeview_exit"):
            self.dll_manager.jadeview_exit()
        else:
            self.dll_manager.cleanup_all_windows()

    def _force_quit(self) -> None:
        """强制退出应用"""
        try:
            # 清理窗口
            self._dll_exit()

            # Windows: 发送退出消息到消息循环
            if sys.platform == "win32":
                try:
                    user32 = ctypes.windll.user32
                    # PostQuitMessage 会导致 GetMessage 返回 0，从而退出消息循环
                    user32.PostQuitMessage(0)
                except Exception as e:
                    logger.warning(f"PostQuitMessage failed: {e}")

        except Exception as e:
            logger.error(f"Error during force quit: {e}")
        finally:
            # 确保进程退出
            import os

            os._exit(0)

    def quit(self) -> None:
        """Quit the application

        Cleans up all resources and exits the message loop.
        """
        logger.info("Quitting JadeUI application")
        self._shutting_down = True
        self._run_stop_event.set()
        self.emit("before-quit")
        self._cleanup()

    def _cleanup(self) -> None:
        """Clean up application resources"""
        if not self._initialized:
            return

        try:
            self._dll_exit()
            logger.info("Application resources cleaned up")
        except Exception as e:
            logger.error(f"Error during cleanup: {e}")

    def set_permission_handler(
        self,
        handler: Optional[Callable[[int, str], Any]],
    ) -> "JadeUIApp":
        """设置 WebView 权限决策回调（JadeView 3.x）

        Args:
            handler: ``handler(webview_id, request_json)``，可返回：

                     - ``True`` 允许 / ``False`` 走运行库默认
                     - ``1`` 允许 / ``0`` 默认 / ``-1`` 拒绝（原样透传）

                     传 None 清除回调。
        """
        dll = self.dll_manager
        if not dll.has_function("set_webview_permission_handler"):
            logger.warning("set_webview_permission_handler 不可用，需要 JadeView 3.x")
            return self

        if handler is None:
            self._permission_callback = None
            if dll.has_function("clear_webview_permission_handler"):
                dll.clear_webview_permission_handler()
            return self

        from .core.types import PermissionCallback

        @PermissionCallback
        def _permission(webview_id: int, request: bytes) -> int:
            try:
                payload = request.decode("utf-8", "replace") if request else ""
                decision = handler(int(webview_id), payload)
                if isinstance(decision, bool):
                    return 1 if decision else 0
                if isinstance(decision, int) and decision in (-1, 0, 1):
                    return decision
                return 0
            except Exception as e:
                logger.error(f"权限回调异常: {e}")
                return 0

        self._permission_callback = _permission
        dll.set_webview_permission_handler(_permission)
        return self

    def is_ready(self) -> bool:
        """Check if the application is initialized and ready

        Returns:
            True if app is ready
        """
        return self._initialized

    def is_app_ready(self) -> bool:
        """是否已收到运行库的 app-ready（窗口/协议服务可安全创建）

        ``JadeView_init`` 会立即返回并异步启动 GUI 线程，``app_signature``
        等配置要等 app-ready 才生效，因此依赖这些配置的调用要等这个状态。
        """
        return self._app_ready

    @property
    def dev_tools_enabled(self) -> bool:
        """Check if developer tools are enabled"""
        return self._dev_tools_enabled

    def on_ready(self, callback: Callable[[], Any]) -> Callable[[], Any]:
        """Decorator for ready event

        Args:
            callback: Function to call when app is ready

        Returns:
            The callback function

        Example:
            @app.on_ready
            def setup():
                window = Window("My App")
                window.show()
        """
        self.on("ready", callback)
        return callback

    def on_window_all_closed(self, callback: Callable[[], Any]) -> Callable[[], Any]:
        """Decorator for window-all-closed event

        Args:
            callback: Function to call when all windows are closed

        Returns:
            The callback function
        """
        self.on("window-all-closed", callback)
        return callback

    def on_second_instance(self, callback: Callable[[Any], Any]) -> Callable[[Any], Any]:
        """Decorator for second-instance event (requires ``single_instance=True``).

        Args:
            callback: ``callback(payload)`` where payload is typically
                ``{"argv": ["...", ...]}`` from the second process.

        Example:
            app = JadeUIApp()
            app.initialize(single_instance=True, app_name="MyApp", app_signature="com.example.myapp")

            @app.on_second_instance
            def focus_main(payload):
                print("second launch argv:", payload.get("argv"))
        """
        self.on("second-instance", callback)
        return callback

    def on_crash(self, callback: Callable[[str], Any]) -> Callable[[str], Any]:
        """Decorator for crash event (SEH / panic / WebView2 process failure).

        Args:
            callback: ``callback(error_code: str)``
        """
        self.on("crash", callback)
        return callback

    def __enter__(self) -> "JadeUIApp":
        """Context manager entry"""
        if not self._initialized:
            self.initialize()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        """Context manager exit"""
        self._cleanup()

    def __repr__(self) -> str:
        status = "ready" if self._initialized else "not initialized"
        return f"JadeUIApp(status={status}, dev_tools={self._dev_tools_enabled})"
