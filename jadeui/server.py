"""
JadeUI Local Server

Built-in protocol service for serving web content (directory or JAPK).
"""

from __future__ import annotations

import ctypes
import logging
import os
from typing import Optional

from .core import DLLManager
from .exceptions import ServerError

logger = logging.getLogger(__name__)


def _expected_protocol_url(app_signature: Optional[str]) -> Optional[str]:
    """推导 JadeView 3.x 的 JADE:// 域名（对应运行库 ``protocol_domain``）

    域名格式为 ``<app_signature 规范化>.v``：非字母数字（除 ``-``）替换为 ``-``，
    主机名统一小写。签名含非 ASCII 时返回 ``None``（交给运行库自己决定）。
    """
    if not app_signature or not app_signature.isascii():
        return None
    raw = "".join(ch if (ch.isalnum() or ch == "-") else "-" for ch in app_signature)
    if not raw:
        return None
    return f"JADE://{raw.lower()}.v"


class LocalServer:
    """Local protocol service for serving web content

    Supports:
    - Directory root (development)
    - ``.japk`` file path (plaintext ASAR or JadePack packages)
    - In-memory JAPK already loaded via ``Japk.load_bytes`` (empty path)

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
        self._memory_mode = False
        # app-ready 前排队等待注册的协议服务参数
        self._pending_protocol: Optional[tuple] = None

    def start(
        self,
        app_name: str = "app",
        root_path: str = "web",
        hot_reload: bool = False,
        *,
        japk: Optional[str] = None,
        from_memory: bool = False,
    ) -> str:
        """Start the local protocol service

        JadeView 2.x: 底层 ``create_local_server`` 已改名 ``set_protocol_service_path``，
        不再需要 ``app_name``，并新增 ``hot_reload``（热重载，仅文件系统目录模式有效）。
        ``app_name`` 参数保留用于向后兼容，不再传给底层。

        Args:
            app_name: 应用标识（兼容保留，底层不再使用）
            root_path: Root directory to serve files from.
                      If relative, resolved relative to the caller's directory.
                      Default: "web"
            hot_reload: 是否启用热重载（修改文件自动刷新；JAPK/内存模式应传 False）
            japk: Optional path to a ``.japk`` file (overrides ``root_path``)
            from_memory: If True, call ``set_protocol_service_path("")`` for
                an already memory-loaded JAPK (see ``jadeui.japk.Japk``)

        Returns:
            Server URL if successful, file:// URL as fallback (directory only)

        Raises:
            ServerError: If server creation fails and fallback is not available
        """
        import inspect

        self._app_name = app_name
        self._memory_mode = from_memory

        if from_memory:
            return self._start_protocol(b"", hot_reload=False)

        path = japk if japk is not None else root_path

        # 如果是相对路径，相对于调用者目录解析
        if path and not os.path.isabs(path):
            jadeui_dir = os.path.dirname(__file__)
            caller_dir = None
            for frame_info in inspect.stack()[1:]:
                frame_file = os.path.abspath(frame_info.filename)
                if not frame_file.startswith(jadeui_dir):
                    caller_dir = os.path.dirname(frame_file)
                    break
            if caller_dir:
                path = os.path.join(caller_dir, path)

        if not path or not os.path.exists(path):
            raise ServerError(f"Root path does not exist: {path}")

        self._root_path = os.path.abspath(path)
        is_japk_file = os.path.isfile(self._root_path) and self._root_path.lower().endswith(".japk")
        # hot_reload only valid for directory mode per official docs
        effective_hot_reload = bool(hot_reload) and not is_japk_file

        return self._start_protocol(
            self._root_path.encode("utf-8"),
            hot_reload=effective_hot_reload,
            allow_file_fallback=not is_japk_file,
        )

    def _start_protocol(
        self,
        path_bytes: bytes,
        hot_reload: bool = False,
        allow_file_fallback: bool = True,
    ) -> str:
        # JadeView 3.x: JADE:// 的域名由 app_signature 派生，而 app_signature
        # 要等 app-ready 才写入运行库配置。提前注册会落到占位域名
        # （JADE://jadeview.v），之后导航必定变成 chrome-error。
        # 因此未就绪时先排队，等 app-ready 再真正注册，并立即返回预期 URL。
        from .app import JadeUIApp

        app = JadeUIApp.get_instance() or JadeUIApp()
        if not app.is_ready():
            app.initialize()

        expected = _expected_protocol_url(getattr(app, "_app_signature", None))
        if expected and not app.is_app_ready():
            self._pending_protocol = (path_bytes, bool(hot_reload), allow_file_fallback)
            self._url = expected
            self._running = True
            app.on_ready(self._register_pending_protocol)
            if not self._url:
                raise ServerError("set_protocol_service_path failed")
            logger.info(f"Local server queued until app-ready: {self._url}")
            return self._url

        return self._register_protocol(path_bytes, hot_reload, allow_file_fallback)

    def _register_protocol(
        self,
        path_bytes: bytes,
        hot_reload: bool = False,
        allow_file_fallback: bool = True,
    ) -> str:
        url_buffer = ctypes.create_string_buffer(256)

        result = self.dll_manager.set_protocol_service_path(
            path_bytes,
            url_buffer,
            ctypes.sizeof(url_buffer),
            1 if hot_reload else 0,
        )

        if result == 1:
            self._url = url_buffer.value.decode("utf-8")
            self._running = True
            logger.info(f"Local server started at: {self._url}")
            return self._url

        if allow_file_fallback and self._root_path and os.path.isdir(self._root_path):
            logger.warning("Local server creation failed, falling back to file:// protocol")
            return self._fallback_url()

        raise ServerError("set_protocol_service_path failed")

    def _register_pending_protocol(self) -> None:
        """app-ready 后把排队的协议服务真正注册到运行库"""
        pending = self._pending_protocol
        if not pending:
            return
        self._pending_protocol = None
        path_bytes, hot_reload, allow_file_fallback = pending
        expected = self._url
        try:
            url = self._register_protocol(path_bytes, hot_reload, allow_file_fallback)
        except ServerError as e:
            self._running = False
            self._url = None
            logger.error(f"app-ready 后注册协议服务失败: {e}")
            return
        if url != expected:
            logger.warning(f"协议服务域名与预期不一致: 预期 {expected}, 实际 {url}")
        self._url = url

    def stop(self) -> None:
        """Stop the local server"""
        # Note: DLL doesn't provide a stop function, server stops with app cleanup
        self._pending_protocol = None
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
            base = self._url.rstrip("/")
            if not path:
                return base + "/"
            return f"{base}/{path.lstrip('/')}"
        return self._fallback_url(path)

    def _fallback_url(self, path: str = "index.html") -> str:
        """Generate fallback file:// URL

        Args:
            path: Relative path to the file

        Returns:
            file:// URL
        """
        if self._root_path and os.path.isdir(self._root_path):
            file_path = os.path.join(self._root_path, path)
            abs_path = os.path.abspath(file_path)
            url_path = abs_path.replace(os.sep, "/")
            return f"file:///{url_path}"
        raise ServerError("No directory root path set for fallback URL")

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
