"""
JadeUI Local Server

Built-in HTTP server for serving web content.
"""

import ctypes
import logging
from typing import Optional

from .core import DLLManager
from .exceptions import ServerError

logger = logging.getLogger(__name__)


class LocalServer:
    """Local HTTP server for serving web content

    Provides a built-in HTTP server that can serve static web content
    to the WebView. Falls back to file:// protocol if server creation fails.

    Example:
        server = LocalServer()
        url = server.start("./web", "myapp")
        print(f"Server running at: {url}")
    """

    def __init__(self, dll_manager: Optional[DLLManager] = None):
        """Initialize local server

        Args:
            dll_manager: DLL manager instance (uses global if None)
        """
        self.dll_manager = dll_manager or DLLManager()
        if not self.dll_manager.is_loaded():
            self.dll_manager.load()

        self._root_path: Optional[str] = None
        self._app_name: Optional[str] = None
        self._url: Optional[str] = None
        self._running = False

    def start(self, app_name: str = "app", root_path: str = "web", hot_reload: bool = False) -> str:
        """Start the local protocol service

        JadeView 2.x: 底层 ``create_local_server`` 已改名 ``set_protocol_service_path``，
        不再需要 ``app_name``，并新增 ``hot_reload``（热重载，仅文件系统模式有效）。
        ``app_name`` 参数保留用于向后兼容，不再传给底层。

        Args:
            app_name: 应用标识（兼容保留，底层不再使用）
            root_path: Root directory to serve files from.
                      If relative, resolved relative to the caller's directory.
                      Default: "web"
            hot_reload: 是否启用热重载（修改文件自动刷新）

        Returns:
            Server URL if successful, file:// URL as fallback

        Raises:
            ServerError: If server creation fails and fallback is not available
        """
        import inspect
        import os

        # 如果是相对路径，相对于调用者目录解析
        if not os.path.isabs(root_path):
            # 遍历调用栈找到第一个不是 jadeui 包内的文件
            jadeui_dir = os.path.dirname(__file__)
            caller_dir = None
            for frame_info in inspect.stack()[1:]:
                frame_file = os.path.abspath(frame_info.filename)
                if not frame_file.startswith(jadeui_dir):
                    caller_dir = os.path.dirname(frame_file)
                    break
            if caller_dir:
                root_path = os.path.join(caller_dir, root_path)

        if not os.path.exists(root_path):
            raise ServerError(f"Root path does not exist: {root_path}")

        self._root_path = os.path.abspath(root_path)
        self._app_name = app_name

        # Try to start the protocol service (JadeView 2.x: set_protocol_service_path)
        url_buffer = ctypes.create_string_buffer(128)

        result = self.dll_manager.set_protocol_service_path(
            self._root_path.encode("utf-8"),
            url_buffer,
            ctypes.sizeof(url_buffer),
            1 if hot_reload else 0,
        )

        if result == 1:
            self._url = url_buffer.value.decode("utf-8")
            self._running = True
            logger.info(f"Local server started at: {self._url}")
            return self._url
        else:
            # Fallback to file:// protocol
            logger.warning("Local server creation failed, falling back to file:// protocol")
            return self._fallback_url()

    def stop(self) -> None:
        """Stop the local server"""
        # Note: DLL doesn't provide a stop function, server stops with app cleanup
        self._running = False
        self._url = None
        logger.info("Local server stopped")

    def get_url(self, path: str = "index.html") -> str:
        """Get the full URL for a path

        Args:
            path: Relative path to the file

        Returns:
            Full URL to the file
        """
        if self._url and self._running:
            return f"{self._url}/{path}"
        else:
            # Fallback URL
            return self._fallback_url(path)

    def _fallback_url(self, path: str = "index.html") -> str:
        """Generate fallback file:// URL

        Args:
            path: Relative path to the file

        Returns:
            file:// URL
        """
        import os

        if self._root_path:
            file_path = os.path.join(self._root_path, path)
            abs_path = os.path.abspath(file_path)
            # Convert backslashes to forward slashes for file:// URL
            url_path = abs_path.replace(os.sep, "/")
            return f"file:///{url_path}"
        else:
            raise ServerError("No root path set for fallback URL")

    @property
    def is_running(self) -> bool:
        """Check if server is running"""
        return self._running

    @property
    def url(self) -> Optional[str]:
        """Get the server URL"""
        return self._url

    def __repr__(self) -> str:
        status = "running" if self._running else "stopped"
        return f"LocalServer(status={status}, url={self._url})"
