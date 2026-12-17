"""
JadeUI DLL Manager

Handles loading and function binding for the JadeView DLL.
"""

from __future__ import annotations

import ctypes
import logging
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, List, Optional

from ..exceptions import DLLLoadError
from .types import (
    JADE_ABI_VERSION,
    FileDialogParams,
    JadeAbiInfo,
    JadeContextMenuItemDesc,
    JadeEvent,
    JadeEventCallback,
    JadeMenuItemDesc,
    JadeMenuPosition,
    JadeObjectState,
    JadeRequestResult,
    JadeWindowFeatures,
    JapkMountCapabilities,
    JapkMountState,
    MessageBoxParams,
    NotificationParams,
    PermissionCallback,
    ResourceCapabilities,
    ResourceDeliveryInfo,
    ResourceOptions,
    TrayMenuItemDesc,
    WebViewBounds,
    WebViewBoundsResult,
    WebViewIdArray,
    WebViewSettings,
    WebViewWindowOptions,
)

if TYPE_CHECKING:
    from ctypes import CDLL

logger = logging.getLogger(__name__)


class DLLManager:
    """Manager for JadeView DLL loading and function binding

    Handles automatic discovery, loading, and function binding for the
    JadeView DLL. Functions that don't exist in the DLL are gracefully
    handled with stub implementations.
    """

    # Singleton instance
    _instance: Optional["DLLManager"] = None

    def __new__(cls, dll_path: Optional[str] = None) -> "DLLManager":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._init_instance(dll_path)
        return cls._instance

    def _init_instance(self, dll_path: Optional[str] = None) -> None:
        """Initialize instance attributes"""
        self.dll_path = dll_path or self._find_dll()
        self.dll: Optional["CDLL"] = None
        self._loaded = False
        self._available_functions: set[str] = set()
        self._unavailable_functions: set[str] = set()
        self.abi_version: Optional[int] = None

    def __init__(self, dll_path: Optional[str] = None):
        # __init__ is called after __new__, but we already initialized in _init_instance
        pass

    def _find_dll(self) -> str:
        """Find the JadeView DLL in common locations

        If DLL is not found, attempts to download it automatically.
        """
        from ..downloader import (
            ensure_dll,
            find_dll,
            get_architecture,
            get_dist_dir_name,
            get_dll_filename,
        )

        # Try to find existing DLL
        dll_path = find_dll()
        if dll_path:
            return str(dll_path)

        # Current naming convention
        arch = get_architecture()
        dist_dir = get_dist_dir_name(arch)
        dll_name = get_dll_filename(arch)

        # Try PyInstaller/Nuitka paths
        try:
            base_path = sys._MEIPASS  # type: ignore
            meipass_paths = [
                Path(base_path) / dist_dir / dll_name,
                Path(base_path) / "lib" / dist_dir / dll_name,
            ]
            for path in meipass_paths:
                if path.exists():
                    return str(path)
        except AttributeError:
            pass

        # DLL not found - attempt to download
        try:
            dll_path = ensure_dll()
            return str(dll_path)
        except Exception as e:
            logger.error(f"Failed to ensure DLL: {e}")
            # Return default path (will fail later with better error message)
            return str(Path(__file__).parent.parent / "dll" / dist_dir / dll_name)

    def load(self) -> None:
        """Load the DLL and bind functions"""
        if self._loaded:
            return

        if not os.path.exists(self.dll_path):
            raise DLLLoadError(f"DLL not found at: {self.dll_path}")

        try:
            # 使用 WinDLL (stdcall) - JadeView DLL 使用 stdcall 调用约定
            if sys.platform == "win32":
                self.dll = ctypes.WinDLL(self.dll_path)
            else:
                self.dll = ctypes.CDLL(self.dll_path)
            self._bind_functions()
            self._verify_abi()
            self._loaded = True
            logger.info(f"DLL loaded from: {self.dll_path}")
            if self._unavailable_functions:
                logger.debug(
                    f"Unavailable functions: {', '.join(sorted(self._unavailable_functions))}"
                )
        except DLLLoadError:
            raise
        except Exception as e:
            raise DLLLoadError(f"Failed to load DLL: {e}")

    def _try_bind(
        self,
        name: str,
        argtypes: List[Any],
        restype: Any,
        required: bool = False,
    ) -> bool:
        """Try to bind a function from the DLL

        Args:
            name: Function name
            argtypes: Argument types
            restype: Return type
            required: If True, raise error if function not found

        Returns:
            True if function was bound successfully
        """
        assert self.dll is not None

        try:
            func = getattr(self.dll, name)
            func.argtypes = argtypes
            func.restype = restype
            self._available_functions.add(name)
            return True
        except AttributeError:
            if required:
                raise DLLLoadError(f"Required function '{name}' not found in DLL")
            self._unavailable_functions.add(name)
            return False

    def _verify_abi(self) -> None:
        """校验运行库 ABI 与 SDK 结构体布局是否匹配

        JadeView 3.x 起配置结构体带 ``struct_size`` / ``abi_version`` 头，
        版本不符时调用会被静默拒绝（返回 0），所以加载阶段先做硬校验。
        """
        assert self.dll is not None

        if not self.has_function("jade_get_abi_info"):
            logger.warning(
                "JadeView 运行库缺少 jade_get_abi_info，可能早于 3.x；"
                "jadeui 已按 ABI 0x%08X 适配，配置结构可能被拒绝",
                JADE_ABI_VERSION,
            )
            return

        info = JadeAbiInfo()
        result = self.dll.jade_get_abi_info(ctypes.byref(info), ctypes.sizeof(info))
        if result != 0:
            raise DLLLoadError(f"jade_get_abi_info failed with code {result}")

        expected_bits = ctypes.sizeof(ctypes.c_void_p) * 8
        if info.abi_version != JADE_ABI_VERSION or info.pointer_bits != expected_bits:
            raise DLLLoadError(
                "JadeView ABI mismatch: runtime reports "
                f"0x{info.abi_version:08X}/{info.pointer_bits}bit, "
                f"SDK expects 0x{JADE_ABI_VERSION:08X}/{expected_bits}bit"
            )

        options_size = ctypes.sizeof(WebViewWindowOptions)
        settings_size = ctypes.sizeof(WebViewSettings)
        if info.window_options_size < options_size or info.webview_settings_size < settings_size:
            raise DLLLoadError(
                "JadeView configuration layout mismatch: runtime "
                f"{info.window_options_size}/{info.webview_settings_size}, "
                f"SDK {options_size}/{settings_size}"
            )

        self.abi_version = info.abi_version
        logger.info(
            "JadeView ABI 0x%08X (%d bit) verified, options=%d settings=%d",
            info.abi_version,
            info.pointer_bits,
            info.window_options_size,
            info.webview_settings_size,
        )

    def _bind_functions(self) -> None:
        """Bind all DLL functions with proper signatures"""
        dll = self.dll
        assert dll is not None, "DLL must be loaded before binding functions"

        # ==================== Required Functions ====================
        # These must exist for the SDK to work

        # Initialization (JadeView 2.x: 6 个参数)
        # JadeView_init(enable_devmod, log_path, data_directory,
        #               app_name, app_signature, single_instance)
        self._try_bind(
            "JadeView_init",
            [
                ctypes.c_int,
                ctypes.c_char_p,
                ctypes.c_char_p,
                ctypes.c_char_p,
                ctypes.c_char_p,
                ctypes.c_int,
            ],
            ctypes.c_int,
            required=True,
        )

        # Event handling (v1.0+ jade_on returns callback_id)
        self._try_bind(
            "jade_on",
            [ctypes.c_char_p, ctypes.c_void_p],
            ctypes.c_uint32,  # Returns callback_id for jade_off
            required=True,
        )

        # Message loop
        self._try_bind("run_message_loop", [], None, required=True)

        # Cleanup / exit (JadeView 2.x: 推荐 jadeview_exit, cleanup_all_windows 已废弃)
        self._try_bind("jadeview_exit", [], ctypes.c_int)
        # 3.x: 显式超时等待事件循环与后台线程退出
        self._try_bind("jadeview_exit_wait", [ctypes.c_uint32], ctypes.c_int)
        self._try_bind("cleanup_all_windows", [], ctypes.c_int)

        # Window management (JadeView 3.x: 增加 features 参数)
        self._try_bind(
            "create_webview_window",
            [
                ctypes.c_char_p,
                ctypes.c_uint32,
                ctypes.POINTER(WebViewWindowOptions),
                ctypes.POINTER(WebViewSettings),
                ctypes.POINTER(JadeWindowFeatures),
            ],
            ctypes.c_uint32,
            required=True,
        )

        # ABI 协商（3.x 起必需）
        self._try_bind(
            "jade_get_abi_info",
            [ctypes.POINTER(JadeAbiInfo), ctypes.c_size_t],
            ctypes.c_int,
        )

        # 按运行库当前版本写入配置结构体默认值（只在 capacity 内写）
        self._try_bind(
            "window_options_default",
            [ctypes.POINTER(WebViewWindowOptions), ctypes.c_size_t],
            ctypes.c_int,
        )
        self._try_bind(
            "webview_settings_default",
            [ctypes.POINTER(WebViewSettings), ctypes.c_size_t],
            ctypes.c_int,
        )

        # 窗口 ID -> 默认 WebView ID（3.x 部分接口改为按 WebView ID 调用）
        self._try_bind("get_default_webview", [ctypes.c_uint32], ctypes.c_uint32)

        self._try_bind("close_window", [ctypes.c_uint32], ctypes.c_int, required=True)

        # Deprecated: set_window_event_handlers will be removed in JadeView 0.2.1
        # Use jade_on as replacement. Keep for backward compatibility with older DLLs.
        self._try_bind(
            "set_window_event_handlers",
            [ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p],
            ctypes.c_int,
        )

        # ==================== Optional Functions ====================
        # These are optional and the SDK will work without them

        self._try_bind("get_window_count", [], ctypes.c_uint32)

        # Window operations
        self._try_bind("minimize_window", [ctypes.c_uint32], ctypes.c_int)
        self._try_bind("toggle_maximize_window", [ctypes.c_uint32], ctypes.c_int)
        self._try_bind("set_window_theme", [ctypes.c_uint32, ctypes.c_char_p], ctypes.c_int)
        self._try_bind("set_window_backdrop", [ctypes.c_uint32, ctypes.c_char_p], ctypes.c_int)

        # Local server (JadeView 2.x: create_local_server 改名 set_protocol_service_path,
        # 去掉 appname，新增 hot_reload 参数)
        self._try_bind(
            "set_protocol_service_path",
            [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_int],
            ctypes.c_int,
        )

        # IPC
        self._try_bind(
            "register_ipc_handler",
            [ctypes.c_char_p, ctypes.c_void_p],
            ctypes.c_int,
        )
        self._try_bind(
            "send_ipc_message",
            [ctypes.c_uint32, ctypes.c_char_p, ctypes.c_char_p],
            ctypes.c_int,
        )

        # Additional window properties
        self._try_bind(
            "set_window_title",
            [ctypes.c_uint32, ctypes.c_char_p],
            ctypes.c_int,
        )
        self._try_bind(
            "set_window_size",
            [ctypes.c_uint32, ctypes.c_int, ctypes.c_int],
            ctypes.c_int,
        )
        self._try_bind(
            "set_window_position",
            [ctypes.c_uint32, ctypes.c_int, ctypes.c_int],
            ctypes.c_int,
        )
        self._try_bind(
            "set_window_visible",
            [ctypes.c_uint32, ctypes.c_int],
            ctypes.c_int,
        )
        self._try_bind(
            "set_window_always_on_top",
            [ctypes.c_uint32, ctypes.c_int],
            ctypes.c_int,
        )
        # get_window_theme(window_id) -> int (1=Dark, 0=Light)
        self._try_bind(
            "get_window_theme",
            [ctypes.c_uint32],
            ctypes.c_int,
        )

        # WebView navigation (JadeView 2.x: navigate_to_url 新增 headers_json 参数)
        self._try_bind(
            "navigate_to_url",
            [ctypes.c_uint32, ctypes.c_char_p, ctypes.c_char_p],
            ctypes.c_int,
        )
        self._try_bind(
            "execute_javascript",
            [ctypes.c_uint32, ctypes.c_char_p],
            ctypes.c_int,
        )
        # 刷新页面（正确函数名为 reload_webview_window）
        self._try_bind(
            "reload_webview_window",
            [ctypes.c_uint32],
            ctypes.c_int,
        )
        # JadeView 3.x: 执行脚本改为按 WebView ID 的异步请求接口
        self._try_bind(
            "execute_webview_script",
            [ctypes.c_uint32, ctypes.c_char_p],
            ctypes.c_uint64,
        )
        # JadeView 3.x: 运行时修改标题栏样式（替代 set_window_frame_style）
        self._try_bind(
            "set_window_frame",
            [ctypes.c_uint32, ctypes.c_char_p],
            ctypes.c_int,
        )

        # Event system (v1.0+ jade_off requires callback_id)
        self._try_bind(
            "jade_off",
            [ctypes.c_char_p, ctypes.c_uint32],  # event_name, callback_id
            ctypes.c_int,
        )
        # 3.x: 注销并返回请求，等已开始的回调全部返回后才完成
        self._try_bind(
            "jade_off_wait",
            [ctypes.c_char_p, ctypes.c_uint32],  # event_name, callback_id
            ctypes.c_uint64,
        )

        # Memory management tools (v1.2.0+)
        # jade_text_create: Create a safe text pointer for callback return values
        # 注意: restype 必须是 c_void_p，不能是 c_char_p，否则 ctypes 会自动转换为 bytes
        self._try_bind(
            "jade_text_create",
            [ctypes.c_char_p],
            ctypes.c_void_p,  # Returns void* pointer (不能用 c_char_p!)
        )
        # jade_text_free: Free a text pointer created by jade_text_create
        self._try_bind(
            "jade_text_free",
            [ctypes.c_void_p],
            None,
        )

        # Window state queries
        self._try_bind("is_window_maximized", [ctypes.c_uint32], ctypes.c_int)
        self._try_bind("is_window_minimized", [ctypes.c_uint32], ctypes.c_int)
        self._try_bind("is_window_visible", [ctypes.c_uint32], ctypes.c_int)
        self._try_bind("is_window_focused", [ctypes.c_uint32], ctypes.c_int)
        self._try_bind("is_window_fullscreen", [ctypes.c_uint32], ctypes.c_int)

        # Window focus (正确函数名为 set_window_focus)
        self._try_bind("set_window_focus", [ctypes.c_uint32], ctypes.c_int)
        self._try_bind("set_window_skip_taskbar", [ctypes.c_uint32, ctypes.c_int], ctypes.c_int)
        self._try_bind("set_window_no_activate", [ctypes.c_uint32, ctypes.c_int], ctypes.c_int)
        self._try_bind("set_window_level", [ctypes.c_uint32, ctypes.c_char_p], ctypes.c_int)
        self._try_bind(
            "set_window_fullscreen",
            [ctypes.c_uint32, ctypes.c_int],
            ctypes.c_int,
        )
        self._try_bind(
            "set_window_resizable",
            [ctypes.c_uint32, ctypes.c_int],
            ctypes.c_int,
        )
        self._try_bind(
            "set_window_min_size",
            [ctypes.c_uint32, ctypes.c_int, ctypes.c_int],
            ctypes.c_int,
        )
        self._try_bind(
            "set_window_max_size",
            [ctypes.c_uint32, ctypes.c_int, ctypes.c_int],
            ctypes.c_int,
        )

        # WebView info
        self._try_bind(
            "get_webview_version",
            [ctypes.c_char_p, ctypes.c_size_t],
            ctypes.c_int,
        )

        # ==================== New in JadeView 2.x ====================
        # JAPK 签名 / 加载
        self._try_bind("JadeView_set_public_key", [ctypes.c_char_p], ctypes.c_int)
        self._try_bind(
            "JadeView_load_from_bytes",
            [ctypes.POINTER(ctypes.c_uint8), ctypes.c_size_t],
            ctypes.c_int,
        )
        self._try_bind("JadeView_is_loaded", [], ctypes.c_int)
        self._try_bind("JadeView_get_app_signature", [], ctypes.c_void_p)
        self._try_bind("JadeView_get_signature_info", [], ctypes.c_void_p)
        self._try_bind("JadeView_unload", [], ctypes.c_int)

        # 动态内容保护、缩放、重绘、启用/禁用窗口
        self._try_bind("set_content_protection", [ctypes.c_uint32, ctypes.c_int], ctypes.c_int)
        self._try_bind("set_webview_zoom", [ctypes.c_uint32, ctypes.c_double], ctypes.c_int)
        self._try_bind("request_redraw", [ctypes.c_uint32], ctypes.c_int)
        self._try_bind("set_window_enabled", [ctypes.c_uint32, ctypes.c_int], ctypes.c_int)
        self._try_bind(
            "set_window_background_color", [ctypes.c_uint32, ctypes.c_char_p], ctypes.c_int
        )
        self._try_bind("set_window_frame_style", [ctypes.c_uint32, ctypes.c_char_p], ctypes.c_int)
        # 系统信息 / 版本
        self._try_bind("is_windows_11", [], ctypes.c_int)
        self._try_bind("jadeview_version", [ctypes.c_char_p, ctypes.c_size_t], ctypes.c_int)
        self._try_bind(
            "get_webview_url", [ctypes.c_uint32, ctypes.c_char_p, ctypes.c_int], ctypes.c_int
        )

        # ==================== Dialog API (JadeView 2.x) ====================
        # 参考: https://jade.run/docs/api
        # 同步函数返回 char*（结果 JSON 字符串，需 jade_text_free 释放）。
        # restype 用 c_void_p 以便手动读取并释放，避免 ctypes 自动转 bytes 丢失指针。

        # char* jade_dialog_show_open_dialog(const FileDialogParams* params);
        self._try_bind(
            "jade_dialog_show_open_dialog",
            [ctypes.POINTER(FileDialogParams)],
            ctypes.c_void_p,
        )
        # char* jade_dialog_show_save_dialog(const FileDialogParams* params);
        self._try_bind(
            "jade_dialog_show_save_dialog",
            [ctypes.POINTER(FileDialogParams)],
            ctypes.c_void_p,
        )
        # char* jade_dialog_show_message_box(const MessageBoxParams* params);
        self._try_bind(
            "jade_dialog_show_message_box",
            [ctypes.POINTER(MessageBoxParams)],
            ctypes.c_void_p,
        )

        # 异步变体: int fn(const Params* params, void(*callback)(const char*));
        self._try_bind(
            "jade_dialog_show_open_dialog_async",
            [ctypes.POINTER(FileDialogParams), ctypes.c_void_p],
            ctypes.c_int,
        )
        self._try_bind(
            "jade_dialog_show_save_dialog_async",
            [ctypes.POINTER(FileDialogParams), ctypes.c_void_p],
            ctypes.c_int,
        )
        self._try_bind(
            "jade_dialog_show_message_box_async",
            [ctypes.POINTER(MessageBoxParams), ctypes.c_void_p],
            ctypes.c_int,
        )

        # 显示错误框（简化的消息框）
        # int jade_dialog_show_error_box(u32 window_id, const char* title, const char* content);
        self._try_bind(
            "jade_dialog_show_error_box",
            [ctypes.c_uint32, ctypes.c_char_p, ctypes.c_char_p],  # window_id, title, content
            ctypes.c_int,
        )

        # ==================== Notification API (v1.3.0+) ====================
        # 参考: https://jade.run/guides/notification

        # 注册通知应用到 Windows 注册表
        # int set_notification_app_registry(const char* app_name, const char* icon_path);
        self._try_bind(
            "set_notification_app_registry",
            [ctypes.c_char_p, ctypes.c_char_p],  # app_name, icon_path
            ctypes.c_int,  # 返回 1 成功，0 失败
        )

        # 显示桌面通知
        # int show_notification(const NotificationParams* params);
        self._try_bind(
            "show_notification",
            [ctypes.POINTER(NotificationParams)],
            ctypes.c_int,  # 返回 1 成功，0 失败
        )

        self._bind_p3_functions()
        self._bind_object_functions()

    def _bind_object_functions(self) -> None:
        """绑定 3.x 的对象/事件/请求接口（多 WebView、状态、订阅）"""
        u32 = ctypes.c_uint32
        u64 = ctypes.c_uint64
        i32 = ctypes.c_int
        cp = ctypes.c_char_p

        # ---- 多 WebView 与布局 ----
        self._try_bind(
            "add_webview",
            [u32, cp, ctypes.POINTER(WebViewSettings), ctypes.POINTER(WebViewBounds)],
            u32,
        )
        self._try_bind(
            "add_webview_to_window",
            [u32, u32, ctypes.POINTER(WebViewBounds)],
            u64,
        )
        self._try_bind("set_webview_bounds", [u32, ctypes.POINTER(WebViewBounds)], u64)
        self._try_bind("set_webview_visible", [u32, i32], u64)
        self._try_bind("focus_webview", [u32], u64)
        self._try_bind("destroy_webview", [u32], u64)
        self._try_bind(
            "recreate_webview",
            [u32, cp, ctypes.POINTER(WebViewSettings)],
            u64,
        )
        self._try_bind("navigate_webview", [u32, cp], u64)
        self._try_bind("reload_webview", [u32], u64)
        self._try_bind("set_default_webview", [u32, u32], i32)
        self._try_bind("get_window_webviews", [u32, ctypes.POINTER(WebViewIdArray)], i32)
        self._try_bind("free_webview_id_array", [ctypes.POINTER(WebViewIdArray)], None)
        self._try_bind("get_webview_parent_window_id", [u32], u32)
        self._try_bind("get_webview_state", [u32, ctypes.POINTER(JadeObjectState)], i32)
        self._try_bind("get_window_state", [u32, ctypes.POINTER(JadeObjectState)], i32)
        self._try_bind("get_webview_bounds", [u32, ctypes.POINTER(WebViewBoundsResult)], i32)
        self._try_bind("free_webview_bounds_result", [ctypes.POINTER(WebViewBoundsResult)], None)
        self._try_bind("webview_go_back", [u32], i32)
        self._try_bind("webview_go_forward", [u32], i32)
        self._try_bind("webview_can_go_back", [u32], i32)
        self._try_bind("webview_can_go_forward", [u32], i32)
        self._try_bind("set_webview_permission_handler", [PermissionCallback], i32)
        self._try_bind("clear_webview_permission_handler", [], i32)

        # ---- 对象事件订阅 ----
        self._try_bind(
            "on_app_event",
            [u32, JadeEventCallback, ctypes.c_void_p],
            u64,
        )
        self._try_bind(
            "on_window_event",
            [u32, u32, JadeEventCallback, ctypes.c_void_p],
            u64,
        )
        self._try_bind(
            "on_webview_event",
            [u32, u32, JadeEventCallback, ctypes.c_void_p],
            u64,
        )
        self._try_bind("unsubscribe_event", [u64], u64)

        # ---- 回调内事件深拷贝（生命周期超出回调时使用） ----
        self._try_bind(
            "event_clone",
            [ctypes.POINTER(JadeEvent)],
            ctypes.POINTER(JadeEvent),
        )
        self._try_bind("event_free", [ctypes.POINTER(JadeEvent)], None)

        # ---- 异步请求 ----
        self._try_bind("get_request_result", [u64, ctypes.POINTER(JadeRequestResult)], i32)
        self._try_bind("free_request_result", [ctypes.POINTER(JadeRequestResult)], None)
        self._try_bind("release_request", [u64], i32)

        # ---- 菜单栏 / 弹出菜单（3.x 声明式） ----
        self._try_bind(
            "jade_menu_popup",
            [u32, ctypes.POINTER(JadeMenuItemDesc), u32, ctypes.POINTER(JadeMenuPosition)],
            i32,
        )
        self._try_bind(
            "jade_window_set_menu",
            [u32, ctypes.POINTER(JadeMenuItemDesc), u32],
            i32,
        )
        self._try_bind(
            "jade_set_application_menu",
            [ctypes.POINTER(JadeMenuItemDesc), u32],
            i32,
        )

        # ---- 错误信息 ----
        self._try_bind("jade_last_error_code", [], i32)
        self._try_bind("jade_last_error_message", [], ctypes.c_void_p)

        # ---- 其他对象接口 ----
        self._try_bind(
            "create_window",
            [u32, ctypes.POINTER(WebViewWindowOptions), ctypes.POINTER(JadeWindowFeatures)],
            u32,
        )
        self._try_bind("set_window_border_color", [u32, cp], i32)
        self._try_bind(
            "set_titlebar_components",
            [u32, i32, i32, i32, i32, i32],
            i32,
        )
        self._try_bind(
            "get_japk_mount_capabilities",
            [ctypes.POINTER(JapkMountCapabilities)],
            i32,
        )

        # ---- JAPK 3.x 包注册 / 挂载（host_fs） ----
        self._try_bind("register_japk", [cp], u64)
        self._try_bind("unregister_japk", [u64], i32)
        self._try_bind("mount_japk", [u64, cp], u64)
        self._try_bind("unmount_japk", [u64], i32)
        # char* 由运行库分配，必须用 jade_text_free 释放，因此取 c_void_p
        self._try_bind("get_japk_mount_root", [u64], ctypes.c_void_p)
        self._try_bind(
            "get_japk_mount_state",
            [u64, ctypes.POINTER(JapkMountState)],
            i32,
        )
        self._try_bind("register_loaded_japk", [], u64)

        # ---- 资源诊断 ----
        self._try_bind(
            "get_resource_capabilities",
            [u32, ctypes.POINTER(ResourceCapabilities)],
            i32,
        )
        self._try_bind(
            "get_resource_delivery_info",
            [
                cp,
                u32,
                ctypes.POINTER(ResourceDeliveryInfo),
                ctypes.c_size_t,
            ],
            i32,
        )
        self._try_bind(
            "free_resource_delivery_info",
            [ctypes.POINTER(ResourceDeliveryInfo)],
            None,
        )

        # ---- 资源投递模式（3.x） ----
        self._try_bind(
            "register_resource_ex",
            [cp, u32, u32, ctypes.POINTER(ResourceOptions), cp, ctypes.c_size_t],
            i32,
        )
        self._try_bind(
            "get_resource_delivery_mode",
            [cp, u32, ctypes.POINTER(ctypes.c_uint32)],
            i32,
        )

    def _bind_p3_functions(self) -> None:
        """Bind JadeView 2.x extended functions (tray/menu/hotkey/clipboard/...)"""
        u32 = ctypes.c_uint32
        i32 = ctypes.c_int
        cp = ctypes.c_char_p
        sz = ctypes.c_size_t

        # ---- System tray ----
        self._try_bind("tray_create", [], u32)
        self._try_bind("tray_destroy", [u32], i32)
        self._try_bind("tray_set_visible", [u32, i32], i32)
        self._try_bind("tray_set_tooltip", [u32, cp], i32)
        self._try_bind("tray_set_icon_from_file", [u32, cp], i32)
        self._try_bind(
            "tray_set_menu_items",
            [u32, ctypes.POINTER(TrayMenuItemDesc), u32],
            i32,
        )
        self._try_bind(
            "set_tray_icon_from_data",
            [u32, ctypes.POINTER(ctypes.c_uint8), u32],
            i32,
        )

        # ---- Native / context menu ----
        self._try_bind("jade_menu_item_create", [cp, i32, u32, i32], u32)
        self._try_bind("jade_menu_item_set_enabled", [u32, i32], i32)
        self._try_bind("jade_menu_item_set_checked", [u32, i32], i32)
        self._try_bind("jade_menu_item_destroy", [u32], i32)
        self._try_bind(
            "jade_set_context_menu_items",
            [u32, ctypes.POINTER(u32), i32],
            i32,
        )
        # JadeView 3.x 声明式右键菜单（按 WebView ID 设置模板）
        self._try_bind(
            "jade_webview_set_context_menu",
            [u32, ctypes.POINTER(JadeContextMenuItemDesc), u32],
            i32,
        )
        self._try_bind("jade_webview_clear_context_menu", [u32], i32)

        # ---- Global hotkeys ----
        self._try_bind("register_global_hotkey", [u32, u32], u32)
        self._try_bind("unregister_global_hotkey", [u32], i32)

        # ---- Clipboard ----
        self._try_bind("clipboard_read_text", [cp, i32], i32)
        self._try_bind("clipboard_write_text", [cp], i32)

        # ---- Window extras ----
        self._try_bind("get_window_hwnd", [u32], sz)
        self._try_bind("get_window_id", [sz], u32)
        self._try_bind("get_window_bounds", [u32, cp, i32], i32)
        self._try_bind("set_window_ignore_cursor_events", [u32, i32], i32)
        self._try_bind("set_window_progress", [u32, i32, i32], i32)
        self._try_bind("flash_window", [u32, u32], i32)
        self._try_bind("open_devtools", [u32], i32)
        self._try_bind("close_devtools", [u32], i32)
        self._try_bind("is_devtools_open", [u32], i32)
        self._try_bind("clear_browsing_data", [u32], i32)
        self._try_bind("show_about_dialog", [u32], i32)
        self._try_bind("set_titlebar_overlay_style", [u32, i32, cp, cp], i32)
        # JadeView 3.x 的标题栏样式接口（高度 + 5 个颜色）
        self._try_bind(
            "set_titlebar_style",
            [u32, i32, cp, cp, cp, cp, cp],
            i32,
        )
        self._try_bind(
            "create_borderless_webview_window",
            [cp, ctypes.POINTER(WebViewSettings)],
            u32,
        )

        # ---- System info ----
        self._try_bind("get_displays_info", [cp, sz], i32)
        self._try_bind("getLocale", [cp, sz], i32)
        self._try_bind("getPath", [cp, cp, sz], i32)
        self._try_bind("get_cursor_position", [cp, i32], i32)
        self._try_bind("clear_data_directory", [cp], i32)
        self._try_bind("set_login_autostart", [i32, cp], i32)
        self._try_bind("get_login_autostart", [], i32)
        self._try_bind("get_file_icon", [cp, i32, u32, u32, cp, sz], i32)
        self._try_bind("jade_ntp_now", [cp], ctypes.c_int64)
        self._try_bind(
            "smart_convert_encoding",
            [
                ctypes.POINTER(ctypes.c_uint8),
                i32,
                cp,
                cp,
                i32,
                cp,
                i32,
            ],
            i32,
        )
        # 发布包额外导出的简易编码转换：
        # int gbk_to_utf8(const char* input, char* output, int output_size);
        # int utf8_to_gbk(const char* input, char* output, int output_size);
        self._try_bind("gbk_to_utf8", [cp, cp, i32], i32)
        self._try_bind("utf8_to_gbk", [cp, cp, i32], i32)

        # ---- YAML storage ----
        self._try_bind("yaml_set", [cp, cp, cp], i32)
        self._try_bind("yaml_get", [cp, cp, cp, sz], i32)
        self._try_bind("yaml_set_str", [cp, cp, cp], i32)
        self._try_bind("yaml_get_str", [cp, cp], ctypes.c_void_p)
        self._try_bind("yaml_get_all", [cp, cp, sz], i32)
        self._try_bind("yaml_has", [cp, cp], i32)
        self._try_bind("yaml_delete", [cp, cp], i32)
        self._try_bind("yaml_clear", [cp], i32)
        self._try_bind("yaml_delete_file", [cp], i32)
        self._try_bind("yaml_keys", [cp, cp, cp, sz], i32)
        self._try_bind("yaml_len", [cp, cp], i32)

        # ---- Printing ----
        self._try_bind("jade_print", [u32], i32)
        self._try_bind("jade_print_dialog", [cp], i32)
        self._try_bind("jade_get_printer_list", [cp, i32], i32)

        # ---- URL scheme / file association ----
        self._try_bind("register_url_scheme", [cp], i32)
        self._try_bind("unregister_url_scheme", [cp], i32)
        self._try_bind("register_file_association", [cp, cp], i32)
        self._try_bind("unregister_file_association", [cp], i32)

        # ---- Secure resources (jade://) ----
        self._try_bind("register_resource", [cp, u32, u32, cp, sz], i32)
        self._try_bind("unregister_resource", [cp], i32)
        self._try_bind("clear_window_resources", [u32], i32)

    # ==================== JadeView 3.x 兼容包装 ====================
    # 3.x 把部分接口从「窗口 ID」改为「WebView ID」，并移除了一些旧函数。
    # jadeui 上层始终传窗口 ID，这里统一解析到窗口的默认 WebView，保持旧签名。

    def window_id_for_view(self, webview_id: int) -> int:
        """将 3.x 页面事件的来源转换为 Python 窗口回调使用的窗口 ID。"""
        if self.has_function("get_webview_parent_window_id"):
            return int(self.dll.get_webview_parent_window_id(webview_id))
        return webview_id

    def _default_webview_id(self, window_id: int) -> int:
        """把窗口 ID 解析为该窗口的默认 WebView ID

        WebView 尚未创建时（创建请求是异步的）回退到窗口 ID，
        与 2.x 的行为一致。
        """
        if not window_id or self.dll is None or not self.has_function("get_default_webview"):
            return window_id
        try:
            webview_id = int(self.dll.get_default_webview(window_id))
        except Exception as e:  # pragma: no cover - 运行库异常时保守回退
            logger.debug(f"get_default_webview failed: {e}")
            return window_id
        return webview_id or window_id

    def send_ipc_message(self, window_id: int, message_type: bytes, message_content: bytes) -> int:
        """发送 IPC 消息（3.x 按 WebView ID 发送）"""
        webview_id = self._default_webview_id(window_id)
        return self.dll.send_ipc_message(webview_id, message_type, message_content)

    def jade_print(self, window_id: int) -> int:
        return self.dll.jade_print(self._default_webview_id(window_id))

    def register_resource(
        self, path: bytes, window_id: int, ttl: int, buffer: Any, size: int
    ) -> int:
        return self.dll.register_resource(
            path, self._default_webview_id(window_id), ttl, buffer, size
        )

    def get_file_icon(
        self, path: bytes, icon_size: int, window_id: int, ttl: int, buffer: Any, size: int
    ) -> int:
        return self.dll.get_file_icon(
            path, icon_size, self._default_webview_id(window_id), ttl, buffer, size
        )

    def clear_window_resources(self, window_id: int) -> int:
        return self.dll.clear_window_resources(self._default_webview_id(window_id))

    def navigate_to_url(
        self,
        window_id: int,
        url: bytes,
        headers_json: Optional[bytes] = None,
    ) -> int:
        """导航到 URL（3.x 按 WebView ID 导航）"""
        webview_id = self._default_webview_id(window_id)
        return self.dll.navigate_to_url(webview_id, url, headers_json)

    def reload_webview_window(self, window_id: int) -> int:
        """刷新页面（3.x 按 WebView ID 刷新）"""
        return self.dll.reload_webview_window(self._default_webview_id(window_id))

    def execute_javascript(self, window_id: int, script: bytes) -> int:
        """执行 JavaScript

        3.x 用 ``execute_webview_script`` 取代 ``execute_javascript``，
        返回异步请求 ID（0 表示失败）。
        """
        if not self.has_function("execute_webview_script"):
            logger.warning("execute_webview_script 不可用，无法执行 JavaScript")
            return 0
        return self.dll.execute_webview_script(self._default_webview_id(window_id), script)

    def set_webview_zoom(self, window_id: int, level: Any) -> int:
        """设置 WebView 缩放（3.x 按 WebView ID 设置）"""
        return self.dll.set_webview_zoom(self._default_webview_id(window_id), level)

    def get_webview_url(self, window_id: int, buffer: Any, buffer_size: int) -> int:
        """读取当前 URL（3.x 按 WebView ID 查询）"""
        return self.dll.get_webview_url(self._default_webview_id(window_id), buffer, buffer_size)

    def open_devtools(self, window_id: int) -> int:
        """打开开发者工具（3.x 按 WebView ID 打开）"""
        return self.dll.open_devtools(self._default_webview_id(window_id))

    def close_devtools(self, window_id: int) -> int:
        """关闭开发者工具（3.x 按 WebView ID 关闭）"""
        return self.dll.close_devtools(self._default_webview_id(window_id))

    def is_devtools_open(self, window_id: int) -> int:
        """查询开发者工具状态（3.x 按 WebView ID 查询）"""
        return self.dll.is_devtools_open(self._default_webview_id(window_id))

    def clear_browsing_data(self, window_id: int) -> int:
        """清理浏览数据（3.x 按 WebView ID 清理）"""
        return self.dll.clear_browsing_data(self._default_webview_id(window_id))

    def set_window_frame_style(self, window_id: int, style: bytes) -> int:
        """设置窗口边框样式（把 2.x 的 frame_style 映射到 3.x set_window_frame）"""
        if not self.has_function("set_window_frame"):
            logger.warning("set_window_frame 不可用，无法修改窗口边框样式")
            return 0
        if isinstance(style, bytes):
            style = style.decode("utf-8", "replace")
        mapping = {
            "normal": "default",
            "no-titlebar": "hidden",
            "title-overlay": "BarOverlay",
            "default": "default",
            "hidden": "hidden",
            "BarOverlay": "BarOverlay",
            "BarOverlay_Rounded": "BarOverlay_Rounded",
        }
        if style == "borderless":
            logger.warning("3.x 不支持运行时切换无边框，borderless 仅能在创建窗口时指定")
            return 0
        return self.dll.set_window_frame(window_id, mapping.get(style, "default").encode("utf-8"))

    def set_titlebar_overlay_style(
        self,
        window_id: int,
        height: int,
        icon_color: Optional[bytes] = None,
        hover_bg: Optional[bytes] = None,
    ) -> int:
        """设置标题栏覆盖层样式（映射到 3.x set_titlebar_style）"""
        if not self.has_function("set_titlebar_style"):
            logger.warning("set_titlebar_style 不可用，无法修改标题栏覆盖层")
            return 0
        return self.dll.set_titlebar_style(
            window_id,
            int(height),
            None,
            icon_color,
            None,
            hover_bg,
            None,
        )

    def is_loaded(self) -> bool:
        """Check if DLL is loaded"""
        return self._loaded

    def last_error(self) -> "tuple[int, str]":
        """读取运行库最近一次错误码与描述（线程内）"""
        if self.dll is None:
            return (0, "")
        code = 0
        message = ""
        try:
            if self.has_function("jade_last_error_code"):
                code = int(self.dll.jade_last_error_code())
            if self.has_function("jade_last_error_message"):
                pointer = self.dll.jade_last_error_message()
                if pointer:
                    message = ctypes.string_at(pointer).decode("utf-8", "replace")
                    if self.has_function("jade_text_free"):
                        self.dll.jade_text_free(pointer)
        except Exception as e:  # pragma: no cover - 运行库已退出
            logger.debug(f"last_error failed: {e}")
        return (code, message)

    def has_function(self, name: str) -> bool:
        """Check if a function is available in the DLL

        Args:
            name: Function name

        Returns:
            True if function is available
        """
        return name in self._available_functions

    def get_available_functions(self) -> set[str]:
        """Get set of available function names"""
        return self._available_functions.copy()

    def get_unavailable_functions(self) -> set[str]:
        """Get set of unavailable function names"""
        return self._unavailable_functions.copy()

    def __getattr__(self, name: str) -> Any:
        """Delegate attribute access to the DLL

        For unavailable functions, returns a no-op stub that logs a warning.
        """
        if name.startswith("_"):
            raise AttributeError(f"'{type(self).__name__}' has no attribute '{name}'")

        if self.dll is None:
            raise DLLLoadError("DLL not loaded. Call load() first.")

        # Check if function is unavailable
        if name in self._unavailable_functions:
            # Return a stub function
            def stub(*args, **kwargs):
                logger.debug(f"Called unavailable DLL function: {name}")
                return 0  # Return 0 for int functions, harmless for None

            return stub

        return getattr(self.dll, name)
