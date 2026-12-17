"""
JadeUI System Utilities

系统信息与平台相关工具 (JadeView 2.x)：显示器、语言、系统路径、协议关联、
安全资源、打印、编码转换等。

Example:
    from jadeui import System

    print(System.is_windows_11())
    print(System.locale())
    print(System.displays())
    print(System.get_path("desktop"))
    System.register_url_scheme("myapp")
"""

from __future__ import annotations

import ctypes
import json
import logging
from typing import Any, Dict, List, Optional, Tuple, Union

from .core import DLLManager

logger = logging.getLogger(__name__)

# clear_data_directory 必须传入的确认令牌（与原生常量一致）
CLEAR_DATA_CONFIRM_TOKEN = "I_UNDERSTAND_CLEAR_DATA"

# register_resource / get_file_icon：永不过期（unsigned 语义下的 -1）
_TTL_NEVER = 0xFFFFFFFF

# register_resource_ex 的投递方式（对应 JADE_RESOURCE_CONTROLLED / JADE_RESOURCE_NATIVE）
RESOURCE_MODE_CONTROLLED = 0
RESOURCE_MODE_NATIVE = 1


def _dll() -> DLLManager:
    dll = DLLManager()
    if not dll.is_loaded():
        dll.load()
    return dll


def _read_into_buffer(fn_name: str, size: int = 8192) -> Optional[str]:
    """调用 ``fn(buffer, size)`` 形式的函数并返回字符串。"""
    dll = _dll()
    if not dll.has_function(fn_name):
        logger.warning(f"{fn_name} 不可用，需要 JadeView 2.x")
        return None
    buf = ctypes.create_string_buffer(size)
    result = getattr(dll, fn_name)(buf, size)
    if result <= 0:
        return None
    return buf.value.decode("utf-8", "replace")


def _normalize_ttl(ttl_seconds: Optional[int]) -> int:
    """将 Python 侧 TTL 转为原生 unsigned 秒数。

    - ``None`` / ``0``：默认（约 6 秒）
    - ``-1``：永不过期
    - 其它正整数：按秒过期
    """
    if ttl_seconds is None or ttl_seconds == 0:
        return 0
    if ttl_seconds < 0:
        return _TTL_NEVER
    return int(ttl_seconds)


class System:
    """系统信息与系统集成工具（JadeView 2.x，静态方法）"""

    @staticmethod
    def is_windows_11() -> bool:
        """当前系统是否为 Windows 11"""
        dll = _dll()
        if not dll.has_function("is_windows_11"):
            return False
        return dll.is_windows_11() == 1

    @staticmethod
    def locale() -> Optional[str]:
        """系统语言（BCP 47，如 ``zh-CN``）"""
        return _read_into_buffer("getLocale", 64)

    @staticmethod
    def displays() -> List[dict]:
        """显示器信息列表

        每项含 bounds、work_area、scale_factor、dpi_x/y、is_primary。
        """
        text = _read_into_buffer("get_displays_info", 1 << 14)
        if not text:
            return []
        try:
            data = json.loads(text)
            return data if isinstance(data, list) else [data]
        except (ValueError, TypeError):
            return []

    @staticmethod
    def cursor_position() -> Optional[dict]:
        """当前鼠标光标位置"""
        text = _read_into_buffer("get_cursor_position", 256)
        if not text:
            return None
        try:
            return json.loads(text)
        except (ValueError, TypeError):
            return None

    @staticmethod
    def get_path(name: str, buffer_size: int = 4096) -> Optional[str]:
        """获取系统路径

        Args:
            name: 路径名称（如 "desktop"、"documents"、"appData"、"temp"、"exe" 等，
                  具体支持名称以 JadeView 文档为准）
        """
        dll = _dll()
        if not dll.has_function("getPath"):
            logger.warning("getPath 不可用，需要 JadeView 2.x")
            return None
        buf = ctypes.create_string_buffer(buffer_size)
        result = dll.getPath(name.encode("utf-8"), buf, buffer_size)
        if result <= 0:
            return None
        return buf.value.decode("utf-8", "replace")

    @staticmethod
    def webview_version() -> Optional[str]:
        """WebView2 运行时版本"""
        return _read_into_buffer("get_webview_version", 256)

    @staticmethod
    def jadeview_version() -> Optional[str]:
        """JadeView 原生 DLL 版本（语义版本 + 构建号）"""
        return _read_into_buffer("jadeview_version", 128)

    @staticmethod
    def set_login_autostart(enable: bool = True, args: Optional[str] = None) -> bool:
        """启用或取消开机自启（JadeView 2.3+）。"""
        dll = _dll()
        if not dll.has_function("set_login_autostart"):
            logger.warning("set_login_autostart 不可用，需要 JadeView 2.3+")
            return False
        args_bytes = args.encode("utf-8") if args else None
        return dll.set_login_autostart(1 if enable else 0, args_bytes) == 1

    @staticmethod
    def get_login_autostart() -> bool:
        """查询是否已启用开机自启（JadeView 2.3+）。"""
        dll = _dll()
        if not dll.has_function("get_login_autostart"):
            return False
        return dll.get_login_autostart() == 1

    @staticmethod
    def get_file_icon(
        path: str,
        size: int = 48,
        window_id: int = 0,
        ttl_seconds: int = 0,
        buffer_size: int = 4096,
    ) -> Optional[str]:
        """提取文件/目录系统图标，返回 ``jade://`` 安全资源 URL（JadeView 2.3+）。"""
        dll = _dll()
        if not dll.has_function("get_file_icon"):
            logger.warning("get_file_icon 不可用，需要 JadeView 2.3+")
            return None
        buf = ctypes.create_string_buffer(buffer_size)
        result = dll.get_file_icon(
            path.encode("utf-8"),
            int(size),
            int(window_id),
            _normalize_ttl(ttl_seconds),
            buf,
            buffer_size,
        )
        if result != 1:
            return None
        return buf.value.decode("utf-8", "replace")

    @staticmethod
    def ntp_now(server: Optional[str] = None) -> Optional[int]:
        """获取 NTP UTC 毫秒时间戳（JadeView 2.3+）。网络失败返回 ``None``。"""
        dll = _dll()
        if not dll.has_function("jade_ntp_now"):
            logger.warning("jade_ntp_now 不可用，需要 JadeView 2.3+")
            return None
        server_bytes = server.encode("utf-8") if server else None
        result = int(dll.jade_ntp_now(server_bytes))
        return result if result >= 0 else None

    # ==================== 协议与文件关联 ====================

    @staticmethod
    def register_url_scheme(scheme: str) -> bool:
        """注册自定义 URL 协议（如 ``myapp`` → ``myapp://...``）。

        须在 ``JadeView_init`` / ``app-ready`` 成功之后调用。
        配合单实例时，二次启动可通过 ``second-instance`` 拿到命令行。
        """
        dll = _dll()
        if not dll.has_function("register_url_scheme"):
            logger.warning("register_url_scheme 不可用，需要 JadeView 2.x")
            return False
        return dll.register_url_scheme(scheme.encode("utf-8")) == 1

    @staticmethod
    def unregister_url_scheme(scheme: str) -> bool:
        """取消自定义 URL 协议登记。"""
        dll = _dll()
        if not dll.has_function("unregister_url_scheme"):
            return False
        return dll.unregister_url_scheme(scheme.encode("utf-8")) == 1

    @staticmethod
    def register_file_association(extension: str, friendly_name: str) -> bool:
        """注册文件扩展名关联（双击用本应用打开）。

        Args:
            extension: 扩展名，可带或不带前导点（如 ``.mydata`` / ``mydata``）
            friendly_name: 「打开方式」中显示的友好名称
        """
        dll = _dll()
        if not dll.has_function("register_file_association"):
            logger.warning("register_file_association 不可用，需要 JadeView 2.x")
            return False
        return (
            dll.register_file_association(
                extension.encode("utf-8"),
                friendly_name.encode("utf-8"),
            )
            == 1
        )

    @staticmethod
    def unregister_file_association(extension: str) -> bool:
        """取消文件扩展名关联。"""
        dll = _dll()
        if not dll.has_function("unregister_file_association"):
            return False
        return dll.unregister_file_association(extension.encode("utf-8")) == 1

    # ==================== 安全资源 (jade:// token) ====================

    @staticmethod
    def register_resource(
        path: str,
        window_id: int = 0,
        ttl_seconds: Optional[int] = None,
        buffer_size: int = 4096,
    ) -> Optional[str]:
        """将本地文件注册为安全资源，返回前端可用的 token URL。

        Args:
            path: 本地文件绝对路径（不可为目录）
            window_id: 归属窗口；``0`` 表示全局
            ttl_seconds: 过期秒数；``None``/``0`` 用默认（约 6 秒），``-1`` 永不过期
            buffer_size: URL 输出缓冲大小

        Returns:
            形如 ``/---jade---resource--?token=...`` 的路径，失败返回 ``None``
        """
        dll = _dll()
        if not dll.has_function("register_resource"):
            logger.warning("register_resource 不可用，需要 JadeView 2.x")
            return None
        buf = ctypes.create_string_buffer(buffer_size)
        result = dll.register_resource(
            path.encode("utf-8"),
            int(window_id),
            _normalize_ttl(ttl_seconds),
            buf,
            buffer_size,
        )
        if result != 1:
            return None
        return buf.value.decode("utf-8", "replace")

    @staticmethod
    def register_resource_ex(
        path: str,
        webview_id: int = 0,
        ttl_seconds: Optional[int] = None,
        mode: Union[str, int] = "controlled",
        buffer_size: int = 4096,
    ) -> Optional[str]:
        """按显式投递方式注册安全资源（JadeView 3.x）

        Args:
            path: 本地文件绝对路径（不可为目录）
            webview_id: 归属 WebView；``0`` 表示全局（原生模式不支持全局）
            ttl_seconds: 过期秒数；``None``/``0`` 用默认（约 6 秒），``-1`` 永不过期
                （原生模式要求永不过期）
            mode: ``"controlled"``（严格资源处理器）或 ``"native"``（原生文件模式；
                仅 Windows，需私有就绪 WebView、独占命名 Profile 与硬链接支持）
            buffer_size: URL 输出缓冲大小

        Returns:
            资源 URL；失败返回 ``None``（原生模式为 HTTPS，受控模式为 ``jade://`` 路径）
        """
        from .core.types import ResourceOptions

        dll = _dll()
        if not dll.has_function("register_resource_ex"):
            logger.warning("register_resource_ex 不可用，需要 JadeView 3.x")
            return None

        if isinstance(mode, str):
            name = mode.lower()
            modes = {
                "controlled": RESOURCE_MODE_CONTROLLED,
                "native": RESOURCE_MODE_NATIVE,
            }
            if name not in modes:
                raise ValueError(f"不支持的安全资源投递方式: {mode!r}")
            mode_value = modes[name]
        else:
            mode_value = int(mode)

        options = ResourceOptions(mode_value)
        buf = ctypes.create_string_buffer(buffer_size)
        result = dll.register_resource_ex(
            path.encode("utf-8"),
            int(webview_id),
            _normalize_ttl(ttl_seconds),
            ctypes.byref(options),
            buf,
            buffer_size,
        )
        if result != 1:
            return None
        return buf.value.decode("utf-8", "replace")

    @staticmethod
    def unregister_resource(token_or_url: str) -> bool:
        """注销已注册的安全资源（传 token 或完整 URL）。"""
        dll = _dll()
        if not dll.has_function("unregister_resource"):
            return False
        return dll.unregister_resource(token_or_url.encode("utf-8")) == 1

    @staticmethod
    def clear_window_resources(window_id: int) -> int:
        """清理指定窗口的全部安全资源，返回清理数量。"""
        dll = _dll()
        if not dll.has_function("clear_window_resources"):
            return 0
        return int(dll.clear_window_resources(int(window_id)))

    @staticmethod
    def get_resource_capabilities(webview_id: int) -> Optional[Dict[str, Any]]:
        """查询指定 WebView 的资源投递能力（JadeView 3.x）

        Returns:
            ``{"controlled": bool, "native": bool, "supported_modes": int, ...}``；
            运行库不支持时返回 ``None``。
        """
        from .core.types import ResourceCapabilities

        dll = _dll()
        if not dll.has_function("get_resource_capabilities"):
            return None
        caps = ResourceCapabilities()
        if dll.get_resource_capabilities(int(webview_id), ctypes.byref(caps)) != 0:
            return None
        return {
            "supported_modes": caps.supported_modes,
            "controlled": bool(caps.supported_modes & 1),
            "native": bool(caps.supported_modes & 2),
            "native_requires_private_view": bool(caps.native_requires_private_view),
            "native_requires_permanent": bool(caps.native_requires_permanent),
            "native_requires_dedicated_profile": bool(caps.native_requires_dedicated_profile),
            "native_registered": caps.native_registered,
            "native_pending_cleanup": caps.native_pending_cleanup,
        }

    @staticmethod
    def get_resource_delivery_info(
        url: str,
        webview_id: int = 0,
    ) -> Optional[Dict[str, Any]]:
        """查询资源实际投递方式与回退原因（JadeView 3.x）

        Args:
            url: 注册时返回的资源 URL（或 token）
            webview_id: 归属 WebView；``0`` 表示全局查询

        Returns:
            ``{"mode": "native"|"controlled", "reason": int,
            "native_error_code": int, "message": str}``；不可用时返回 ``None``。
        """
        from .core.types import ResourceDeliveryInfo

        dll = _dll()
        if not dll.has_function("get_resource_delivery_info"):
            return None
        info = ResourceDeliveryInfo()
        code = dll.get_resource_delivery_info(
            url.encode("utf-8"),
            int(webview_id),
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        if code != 0:
            return None
        try:
            return {
                "mode": "native" if info.mode == 1 else "controlled",
                "reason": info.reason,
                "native_error_code": info.native_error_code,
                "message": (
                    ctypes.string_at(info.message).decode("utf-8", "replace")
                    if info.message
                    else ""
                ),
            }
        finally:
            dll.free_resource_delivery_info(ctypes.byref(info))

    @staticmethod
    def get_resource_delivery_mode(url: str, webview_id: int = 0) -> Optional[str]:
        """查询已注册资源的实际投递方式（JadeView 3.x）

        Args:
            url: 注册时返回的完整资源 URL
            webview_id: 归属 WebView；全局资源用 ``0``

        Returns:
            ``"native"`` 或 ``"controlled"``；未注册或运行库不支持时返回 ``None``
        """
        dll = _dll()
        if not dll.has_function("get_resource_delivery_mode"):
            return None
        mode = ctypes.c_uint32(0)
        result = dll.get_resource_delivery_mode(
            url.encode("utf-8"),
            int(webview_id),
            ctypes.byref(mode),
        )
        if result != 0:
            return None
        return "native" if mode.value == RESOURCE_MODE_NATIVE else "controlled"

    # ==================== 打印 ====================

    @staticmethod
    def printer_list(buffer_size: int = 1 << 14) -> List[str]:
        """获取系统打印机名称列表。"""
        dll = _dll()
        if not dll.has_function("jade_get_printer_list"):
            logger.warning("jade_get_printer_list 不可用，需要 JadeView 2.x")
            return []
        buf = ctypes.create_string_buffer(buffer_size)
        count = dll.jade_get_printer_list(buf, buffer_size)
        if count <= 0:
            return []
        text = buf.value.decode("utf-8", "replace")
        try:
            data = json.loads(text)
            if isinstance(data, list):
                return [str(x) for x in data]
        except (ValueError, TypeError):
            pass
        return []

    @staticmethod
    def print_file(file_path: str) -> bool:
        """用系统关联程序打印磁盘上的文件（不经 WebView）。"""
        dll = _dll()
        if not dll.has_function("jade_print_dialog"):
            logger.warning("jade_print_dialog 不可用，需要 JadeView 2.x")
            return False
        if not file_path:
            return False
        return dll.jade_print_dialog(file_path.encode("utf-8")) == 1

    # ==================== 数据与编码 ====================

    @staticmethod
    def clear_data_directory(confirm: bool = False) -> bool:
        """清空当前应用数据目录（缓存/本地配置等）。

        必须显式传入 ``confirm=True``，内部会提交官方确认令牌
        ``I_UNDERSTAND_CLEAR_DATA``，防止误触。
        """
        if not confirm:
            logger.warning("clear_data_directory 需要 confirm=True")
            return False
        dll = _dll()
        if not dll.has_function("clear_data_directory"):
            logger.warning("clear_data_directory 不可用，需要 JadeView 2.x")
            return False
        return dll.clear_data_directory(CLEAR_DATA_CONFIRM_TOKEN.encode("utf-8")) == 1

    @staticmethod
    def convert_encoding(
        data: Union[bytes, bytearray, memoryview],
        target_encoding: str = "utf-8",
    ) -> Optional[Tuple[bytes, Optional[str]]]:
        """智能检测输入编码并转换为目标编码。

        Args:
            data: 原始字节
            target_encoding: 目标编码名（如 ``utf-8``、``gbk``）

        Returns:
            ``(转换后字节, 检测到的源编码)``；失败返回 ``None``。
            若缓冲区不足会自动按原生返回的所需大小重试一次。
        """
        dll = _dll()
        if not dll.has_function("smart_convert_encoding"):
            logger.warning("smart_convert_encoding 不可用，需要 JadeView 2.x")
            return None

        raw = bytes(data)
        if not raw:
            return b"", None

        input_buf = (ctypes.c_uint8 * len(raw)).from_buffer_copy(raw)
        target = target_encoding.encode("utf-8")
        detected_size = 64

        def _call(out_size: int) -> Tuple[int, bytes, Optional[str]]:
            out = ctypes.create_string_buffer(out_size)
            detected = ctypes.create_string_buffer(detected_size)
            n = dll.smart_convert_encoding(
                input_buf,
                len(raw),
                target,
                out,
                out_size,
                detected,
                detected_size,
            )
            src = detected.value.decode("utf-8", "replace") or None
            if n > 0:
                return n, out.raw[:n], src
            return int(n), b"", src

        # 先按输入长度 * 4 + 256 预估
        n, out_bytes, src = _call(max(len(raw) * 4 + 256, 1024))
        if n > 0:
            return out_bytes, src
        if n < 0:
            # 绝对值为所需缓冲
            n2, out_bytes, src = _call(abs(n) + 16)
            if n2 > 0:
                return out_bytes, src
        return None

    @staticmethod
    def gbk_to_utf8(data: Union[bytes, bytearray, memoryview]) -> Optional[bytes]:
        """GBK 字节转 UTF-8（DLL 导出辅助；NUL 结尾输入）。"""
        return System._nul_terminated_codec("gbk_to_utf8", bytes(data))

    @staticmethod
    def utf8_to_gbk(data: Union[bytes, bytearray, memoryview, str]) -> Optional[bytes]:
        """UTF-8 转 GBK 字节（DLL 导出辅助；NUL 结尾输入）。"""
        if isinstance(data, str):
            raw = data.encode("utf-8")
        else:
            raw = bytes(data)
        return System._nul_terminated_codec("utf8_to_gbk", raw)

    @staticmethod
    def _nul_terminated_codec(fn_name: str, raw: bytes) -> Optional[bytes]:
        """调用 ``fn(const char* input, char* output, int output_size)``。"""
        dll = _dll()
        if not dll.has_function(fn_name):
            logger.warning(f"{fn_name} 不可用")
            return None
        if not raw:
            return b""
        # 原生按 C 字符串读取，嵌入 NUL 会截断
        if b"\x00" in raw:
            logger.warning(f"{fn_name} 不支持含 NUL 的输入")
            return None
        out_size = max(len(raw) * 4 + 64, 256)
        out = ctypes.create_string_buffer(out_size)
        n = getattr(dll, fn_name)(raw, out, out_size)
        if n > 0:
            return out.raw[:n]
        if n < 0:
            out_size = abs(n) + 16
            out = ctypes.create_string_buffer(out_size)
            n = getattr(dll, fn_name)(raw, out, out_size)
            if n > 0:
                return out.raw[:n]
        return None
