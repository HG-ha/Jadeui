"""
JadeUI Python SDK - Desktop Application Framework

A Python SDK for creating desktop applications using JadeView's WebView technology.
Provides a clean, object-oriented API for window management, IPC communication,
and web frontend integration.

Quick Start (simplest):
    from jadeui import Window

    Window(title="My App", url="https://example.com").run()

Local App (auto-detect web folder):
    from jadeui import Window

    Window(title="My App").run()  # Loads web/index.html

Full Mode (multi-window, events):
    from jadeui import JadeUIApp, Window

    app = JadeUIApp()

    @app.on_ready
    def on_ready():
        Window(title="Window 1", url="https://example.com").show()
        Window(title="Window 2", url="https://google.com").show()

    app.run()

With IPC:
    from jadeui import IPCManager, Window

    ipc = IPCManager()

    @ipc.on("message")
    def handle_message(window_id, message):
        print(f"Received: {message}")
        ipc.send(window_id, "message", f"Echo: {message}")
        return 1

    Window(title="IPC Demo").run(web_dir="web")
"""

from . import utils
from .app import JadeUIApp
from .clipboard import Clipboard
from .core.types import RGBA, WebViewSettings, WebViewWindowOptions
from .dialog import Dialog, MessageBoxType, OpenDialogProperties
from .downloader import (
    DLL_API_VERSION,
    DLL_BUILD,
    download_dll,
    ensure_dll,
    find_dll,
    get_architecture,
)
from .downloader import (
    VERSION as DLL_VERSION,
)
from .events import EventEmitter, Events
from .exceptions import (
    DLLLoadError,
    InitializationError,
    IPCError,
    JadeUIError,
    ServerError,
    WindowCreationError,
)
from .hotkey import HotKey
from .ipc import IPCManager
from .japk import Japk, JapkError
from .menu import Menu
from .notification import Notification
from .router import Router
from .server import LocalServer
from .storage import Storage
from .system import CLEAR_DATA_CONFIRM_TOKEN, System
from .tray import Tray
from .webview import (
    EventSubscription,
    Request,
    WebView,
    WebViewBounds,
    on_app_event,
    on_webview_event,
    on_window_event,
)
from .window import Backdrop, Theme, Window

__version__ = "3.3.0"
__author__ = "JadeView Team"
__license__ = "MIT"

__all__ = [
    # Main classes
    "JadeUIApp",
    "Window",
    "IPCManager",
    "LocalServer",
    "Router",
    # Dialog API (v1.3.0+)
    "Dialog",
    "MessageBoxType",
    "OpenDialogProperties",
    # Notification API (v1.3.0+)
    "Notification",
    # P3 APIs (JadeView 2.x)
    "Clipboard",
    "System",
    "CLEAR_DATA_CONFIRM_TOKEN",
    "Storage",
    "HotKey",
    "Tray",
    "Menu",
    # JAPK
    "Japk",
    "JapkError",
    # Constants
    "Theme",
    "Backdrop",
    "Events",
    # Types
    "RGBA",
    "WebViewWindowOptions",
    "WebViewSettings",
    # WebView / 请求 / 事件订阅 (JadeView 3.x)
    "WebView",
    "WebViewBounds",
    "Request",
    "EventSubscription",
    "on_app_event",
    "on_window_event",
    "on_webview_event",
    # Events
    "EventEmitter",
    # Exceptions
    "JadeUIError",
    "DLLLoadError",
    "WindowCreationError",
    "IPCError",
    "ServerError",
    "InitializationError",
    # DLL Downloader
    "download_dll",
    "ensure_dll",
    "find_dll",
    "get_architecture",
    "DLL_API_VERSION",
    "DLL_VERSION",
    "DLL_BUILD",
    # Utilities
    "utils",
    # Memory management (v1.0+)
    "jade_text_create",
    "jade_text_free",
]


# Import memory management functions
from .utils import jade_text_create, jade_text_free


def create_app(
    enable_dev_tools: bool = False,
    user_data_dir: str = None,
    log_file: str = None,
) -> JadeUIApp:
    """Create and initialize a JadeUI application

    Convenience function for quick app creation.

    Args:
        enable_dev_tools: Whether to enable developer tools
        user_data_dir: Directory for user data storage
        log_file: Path to log file

    Returns:
        Initialized JadeUIApp instance

    Example:
        from jadeui import create_app, Window

        app = create_app()

        @app.on_ready
        def setup():
            Window(title="My App", url="https://example.com").show()

        app.run()
    """
    app = JadeUIApp()
    app.initialize(
        enable_dev_tools=enable_dev_tools,
        user_data_dir=user_data_dir,
        log_file=log_file,
    )
    return app
