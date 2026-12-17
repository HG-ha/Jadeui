"""
JadeUI Type Definitions

ctypes structures and callback type definitions for JadeView DLL interface.

JadeView 1.0+ 重要变更:
回调函数返回 const char* 类型，需使用 jade_text_create 创建安全指针。
- 返回 NULL (None): 允许操作
- 返回 "1": 阻止操作
- 返回其他文本: IPC 响应数据
"""

import ctypes

# ==================== Callback Function Types ====================
# JadeView: 回调类型定义
# 使用 WINFUNCTYPE (stdcall) - JadeView DLL 使用 stdcall 调用约定
import sys
from typing import Callable, Optional

if sys.platform == "win32":
    _FUNCTYPE = ctypes.WINFUNCTYPE
else:
    _FUNCTYPE = ctypes.CFUNCTYPE

# 事件回调: window_id, event_data -> void*
# 用于通过 jade_on 注册的所有事件 (app-ready, load, file-drop 等)
GenericWindowEventCallback = _FUNCTYPE(
    ctypes.c_void_p,
    ctypes.c_uint,
    ctypes.c_char_p,
)

# IPC 回调 (jade.invoke): webview_id, message -> void*
# 返回 jade_text_create 创建的指针，或 0/NULL 表示无返回
IpcCallback = _FUNCTYPE(
    ctypes.c_void_p,  # 返回 void*
    ctypes.c_uint,
    ctypes.c_char_p,
)

# 应用就绪回调: 与通用事件回调相同
AppReadyCallback = GenericWindowEventCallback

# 所有窗口关闭回调: 与通用事件回调相同
WindowAllClosedCallback = GenericWindowEventCallback

# file-drop 事件回调: 与通用事件回调相同
FileDropCallback = GenericWindowEventCallback

# ==================== Legacy Callback Types ====================

WindowEventCallback = ctypes.CFUNCTYPE(
    ctypes.c_int, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_char_p
)
PageLoadCallback = ctypes.CFUNCTYPE(None, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_char_p)


# Data structures
class RGBA(ctypes.Structure):
    """RGBA color structure

    JadeView 2.x 起，原生 ``WebViewWindowOptions.background_color`` 改为
    ``#RRGGBBAA`` 十六进制字符串。RGBA 仍保留作为 Python 侧便捷类型，
    通过 :func:`rgba_to_hex` 转换为底层所需的字符串。
    """

    _fields_ = [
        ("r", ctypes.c_int),
        ("g", ctypes.c_int),
        ("b", ctypes.c_int),
        ("a", ctypes.c_int),
    ]

    def __init__(self, r: int = 255, g: int = 255, b: int = 255, a: int = 255):
        super().__init__(r, g, b, a)

    def to_hex(self) -> str:
        """转换为 ``#RRGGBBAA`` 十六进制字符串"""
        return f"#{self.r & 0xFF:02x}{self.g & 0xFF:02x}{self.b & 0xFF:02x}{self.a & 0xFF:02x}"

    def __repr__(self) -> str:
        return f"RGBA(r={self.r}, g={self.g}, b={self.b}, a={self.a})"


def rgba_to_hex(color: object) -> Optional[bytes]:
    """将多种背景色表示转换为底层所需的 ``#RRGGBBAA`` 字节串。

    支持:
        - ``RGBA`` 实例
        - ``dict``，如 ``{"r":255,"g":255,"b":255,"a":255}``
        - ``str``/``bytes`` 十六进制字符串（``"#RRGGBBAA"`` / ``"#RRGGBB"``）
        - ``None`` -> ``None``（底层使用默认值）
    """
    if color is None:
        return None
    if isinstance(color, RGBA):
        return color.to_hex().encode("utf-8")
    if isinstance(color, dict):
        return (
            RGBA(
                color.get("r", 255),
                color.get("g", 255),
                color.get("b", 255),
                color.get("a", 255),
            )
            .to_hex()
            .encode("utf-8")
        )
    if isinstance(color, bytes):
        return color
    if isinstance(color, str):
        return color.encode("utf-8")
    raise TypeError(f"Unsupported background_color type: {type(color)!r}")


# ==================== JadeView 3.x ABI ====================

# 对应 JadeView.h 的 JADE_ABI_VERSION（JadeView 3.3 / ABI 0x00030004）。
# 3.x 起所有配置结构体都以 struct_size + abi_version 开头，缺一不可。
JADE_ABI_VERSION = 0x00030004

# jadeui 的 frame_style -> (noframe, title_bar_style)
_FRAME_STYLE_MAP = {
    "normal": (0, None),
    "no-titlebar": (0, b"hidden"),
    "borderless": (1, None),
    "title-overlay": (0, b"BarOverlay"),
}


class JadeAbiInfo(ctypes.Structure):
    """运行库 ABI 信息（jade_get_abi_info）"""

    _fields_ = [
        ("abi_version", ctypes.c_uint32),
        ("pointer_bits", ctypes.c_uint32),
        ("window_options_size", ctypes.c_uint32),
        ("webview_settings_size", ctypes.c_uint32),
    ]


class JadeSplashOptions(ctypes.Structure):
    """窗口启动闪屏选项（JadeView 3.x，可选）

    颜色为 ``0xAARRGGBB``；``flags`` bit0 置位表示禁用闪屏。
    """

    _fields_ = [
        ("struct_size", ctypes.c_uint32),
        ("abi_version", ctypes.c_uint32),
        ("flags", ctypes.c_uint32),
        ("logo_path", ctypes.c_char_p),
        ("logo_data", ctypes.c_void_p),
        ("logo_data_size", ctypes.c_size_t),
        ("background_color", ctypes.c_uint32),
        ("accent_color", ctypes.c_uint32),
        ("minimum_ms", ctypes.c_uint32),
    ]

    def __init__(
        self,
        logo_path: Optional[bytes] = None,
        logo_data: Optional[bytes] = None,
        background_color: int = 0,
        accent_color: int = 0,
        minimum_ms: int = 0,
        enabled: bool = True,
    ):
        super().__init__()
        self.struct_size = ctypes.sizeof(type(self))
        self.abi_version = JADE_ABI_VERSION
        self.flags = 0 if enabled else 1
        self.background_color = background_color
        self.accent_color = accent_color
        self.minimum_ms = minimum_ms
        if logo_path is not None:
            self.logo_path = logo_path
        if logo_data is not None:
            data = bytes(logo_data)
            self._logo_buffer = ctypes.create_string_buffer(data)
            self.logo_data = ctypes.cast(self._logo_buffer, ctypes.c_void_p)
            self.logo_data_size = len(data)


class JadeWindowFeatures(ctypes.Structure):
    """窗口附加特性（JadeView 3.x）

    ``content_protection`` / ``auto_save_state`` 从 ``WebViewWindowOptions``
    移到这里，创建窗口时作为独立参数传入；传 ``None`` 表示特性全部默认关闭。
    """

    _fields_ = [
        ("struct_size", ctypes.c_uint32),
        ("abi_version", ctypes.c_uint32),
        ("content_protection", ctypes.c_int),
        ("auto_save_state", ctypes.c_int),
        ("splash", ctypes.POINTER(JadeSplashOptions)),
        ("corner_radius", ctypes.c_uint32),
    ]

    def __init__(
        self,
        content_protection: bool = False,
        auto_save_state: bool = False,
        splash: Optional["JadeSplashOptions"] = None,
        corner_radius: int = 0,
    ):
        super().__init__()
        self.struct_size = ctypes.sizeof(type(self))
        self.abi_version = JADE_ABI_VERSION
        self.content_protection = int(content_protection)
        self.auto_save_state = int(auto_save_state)
        self.corner_radius = int(corner_radius)
        if splash is not None:
            # 防止闪屏配置在创建调用返回前被回收
            self.splash_options = splash
            self.splash = ctypes.pointer(splash)


class WebViewWindowOptions(ctypes.Structure):
    """WebView window configuration options

    字段顺序与 JadeView 3.x 原生头文件 ``WebViewWindowOptions`` 完全一致。

    与 2.x 的破坏性变更（jadeui 参数保持不变，内部做映射）:
        - 头部新增 ``struct_size`` / ``abi_version``
        - ``frame_style`` 拆分为 ``noframe`` + ``title_bar_style``
        - ``content_protection`` / ``auto_save_state`` 移到 ``JadeWindowFeatures``
        - 新增 ``background_material`` / ``titlebar_back`` / ``titlebar_refresh``
          / ``titlebar_icon``
    """

    _fields_ = [
        ("struct_size", ctypes.c_uint32),
        ("abi_version", ctypes.c_uint32),
        ("title", ctypes.c_char_p),
        ("width", ctypes.c_int),
        ("height", ctypes.c_int),
        ("resizable", ctypes.c_int),
        ("noframe", ctypes.c_int),  # 1=无边框
        # default / hidden / BarOverlay / BarOverlay_Rounded；NULL=default
        ("title_bar_style", ctypes.c_char_p),
        ("transparent", ctypes.c_int),
        ("background_color", ctypes.c_char_p),  # "#RRGGBBAA"
        ("always_on_top", ctypes.c_int),
        ("theme", ctypes.c_char_p),
        ("maximized", ctypes.c_int),
        ("maximizable", ctypes.c_int),
        ("minimizable", ctypes.c_int),
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("min_width", ctypes.c_int),
        ("min_height", ctypes.c_int),
        ("max_width", ctypes.c_int),
        ("max_height", ctypes.c_int),
        ("fullscreen", ctypes.c_int),
        ("focus", ctypes.c_int),
        ("hide_window", ctypes.c_int),
        ("use_page_icon", ctypes.c_int),
        ("skip_taskbar", ctypes.c_int),  # 不进任务栏/Alt-Tab
        ("no_activate", ctypes.c_int),  # 显示/点击时不抢焦点
        # default / mica / micaAlt / jademica / acrylic；NULL=默认
        ("background_material", ctypes.c_char_p),
        ("titlebar_back", ctypes.c_int),
        ("titlebar_refresh", ctypes.c_int),
        ("titlebar_icon", ctypes.c_int),
    ]

    def __init__(
        self,
        title: bytes = b"Window",
        width: int = 800,
        height: int = 600,
        resizable: bool = True,
        frame_style: bytes = b"normal",
        transparent: bool = False,
        background_color: Optional[bytes] = None,
        always_on_top: bool = False,
        theme: bytes = b"System",
        maximized: bool = False,
        maximizable: bool = True,
        minimizable: bool = True,
        x: int = -1,
        y: int = -1,
        min_width: int = 0,
        min_height: int = 0,
        max_width: int = 0,
        max_height: int = 0,
        fullscreen: bool = False,
        focus: bool = True,
        hide_window: bool = False,
        use_page_icon: bool = True,
        content_protection: bool = False,
        auto_save_state: bool = False,
        skip_taskbar: bool = False,
        no_activate: bool = False,
        noframe: Optional[int] = None,
        title_bar_style: Optional[bytes] = None,
        background_material: Optional[bytes] = None,
        titlebar_back: int = 1,
        titlebar_refresh: int = 1,
        titlebar_icon: int = 1,
    ):
        super().__init__()
        self.struct_size = ctypes.sizeof(type(self))
        self.abi_version = JADE_ABI_VERSION

        if isinstance(frame_style, str):
            frame_style = frame_style.encode("utf-8")
        mapped_noframe, mapped_style = _FRAME_STYLE_MAP.get(
            (frame_style or b"normal").decode("utf-8", "replace"),
            (0, None),
        )

        self.title = title
        self.width = width
        self.height = height
        self.resizable = int(resizable)
        self.noframe = int(mapped_noframe if noframe is None else noframe)
        self.title_bar_style = mapped_style if title_bar_style is None else title_bar_style
        self.transparent = int(transparent)
        self.background_color = background_color
        self.always_on_top = int(always_on_top)
        self.theme = theme
        self.maximized = int(maximized)
        self.maximizable = int(maximizable)
        self.minimizable = int(minimizable)
        self.x = x
        self.y = y
        self.min_width = min_width
        self.min_height = min_height
        self.max_width = max_width
        self.max_height = max_height
        self.fullscreen = int(fullscreen)
        self.focus = int(focus)
        self.hide_window = int(hide_window)
        self.use_page_icon = int(use_page_icon)
        self.skip_taskbar = int(skip_taskbar)
        self.no_activate = int(no_activate)
        self.background_material = background_material
        self.titlebar_back = int(titlebar_back)
        self.titlebar_refresh = int(titlebar_refresh)
        self.titlebar_icon = int(titlebar_icon)

        # 3.x 已移入 JadeWindowFeatures；保留为 Python 属性，
        # 便于 Window 构造 features 或旧调用方读取。
        self.content_protection = int(content_protection)
        self.auto_save_state = int(auto_save_state)
        self.frame_style = frame_style

    def to_features(
        self,
        splash: Optional[JadeSplashOptions] = None,
        corner_radius: int = 0,
    ) -> JadeWindowFeatures:
        """按本选项生成创建窗口所需的 ``JadeWindowFeatures``"""
        return JadeWindowFeatures(
            content_protection=bool(self.content_protection),
            auto_save_state=bool(self.auto_save_state),
            splash=splash,
            corner_radius=corner_radius,
        )


def _merge_origins(*values: Optional[bytes]) -> Optional[bytes]:
    """把 2.x 的来源白名单参数合并为 3.x 的 ``ipc_allowed_origins``"""
    origins: list = []
    for value in values:
        if not value:
            continue
        text = value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)
        for part in text.replace(";", ",").split(","):
            item = part.strip()
            if item and item not in origins:
                origins.append(item)
    return ",".join(origins).encode("utf-8") if origins else None


class WebViewSettings(ctypes.Structure):
    """WebView behavior settings

    字段顺序与 JadeView 3.x 原生头文件 ``WebViewSettings`` 完全一致。

    与 2.x 的破坏性变更（jadeui 参数保持不变，内部做映射）:
        - 头部新增 ``struct_size`` / ``abi_version``
        - ``ua`` 更名为 ``user_agent``
        - ``postmessage_whitelist`` + ``cors_whitelist`` 合并为 ``ipc_allowed_origins``
        - ``autofill`` 更名为 ``password_autofill``
        - ``general_autofill_enabled`` 更名为 ``form_autofill``
        - 新增 ``profile_name`` / ``devtools`` / ``zoom_factor`` / ``background_color``
    """

    _fields_ = [
        ("struct_size", ctypes.c_uint32),
        ("abi_version", ctypes.c_uint32),
        ("autoplay", ctypes.c_int),
        # 0/2=引擎默认，1=禁用后台定时器节流
        ("background_throttling", ctypes.c_int),
        ("allow_right_click", ctypes.c_int),  # 1=允许右键菜单, 0=禁用
        ("user_agent", ctypes.c_char_p),
        ("preload_js", ctypes.c_char_p),
        ("allow_fullscreen", ctypes.c_int),
        ("ipc_allowed_origins", ctypes.c_char_p),  # 逗号或分号分隔的来源白名单
        ("password_autofill", ctypes.c_int),  # 账号/密码自动填充
        ("form_autofill", ctypes.c_int),  # 通用表单自动填充
        ("incognito", ctypes.c_int),  # 无痕模式
        ("disable_clipboard", ctypes.c_int),  # 禁用剪贴板读写
        ("proxy_url", ctypes.c_char_p),  # 代理 URL，如 "http://host:port"
        ("focused", ctypes.c_int),  # 初始是否自动获取焦点
        ("profile_name", ctypes.c_char_p),  # Linux 命名 Profile
        ("devtools", ctypes.c_int),  # 0=跟随全局 devmod, 1=启用, 2=禁用
        ("zoom_factor", ctypes.c_double),  # 0=默认 1.0
        ("background_color", ctypes.c_char_p),  # "#RRGGBB" / "#RRGGBBAA"
    ]

    def __init__(
        self,
        autoplay: bool = False,
        background_throttling: bool = False,
        allow_right_click: bool = True,
        ua: Optional[bytes] = None,
        preload_js: Optional[bytes] = None,
        allow_fullscreen: bool = True,
        postmessage_whitelist: Optional[bytes] = None,
        cors_whitelist: Optional[bytes] = None,
        autofill: bool = False,
        general_autofill_enabled: bool = False,
        incognito: bool = False,
        disable_clipboard: bool = False,
        proxy_url: Optional[bytes] = None,
        focused: bool = True,
        profile_name: Optional[bytes] = None,
        devtools: int = 0,
        zoom_factor: float = 0.0,
        background_color: Optional[bytes] = None,
    ):
        super().__init__()
        self.struct_size = ctypes.sizeof(type(self))
        self.abi_version = JADE_ABI_VERSION
        self.autoplay = int(autoplay)
        self.background_throttling = int(background_throttling)
        self.allow_right_click = int(allow_right_click)
        self.user_agent = ua
        self.preload_js = preload_js
        self.allow_fullscreen = int(allow_fullscreen)
        self.ipc_allowed_origins = _merge_origins(postmessage_whitelist, cors_whitelist)
        self.password_autofill = int(autofill)
        self.form_autofill = int(general_autofill_enabled)
        self.incognito = int(incognito)
        self.disable_clipboard = int(disable_clipboard)
        self.proxy_url = proxy_url
        self.focused = int(focused)
        self.profile_name = profile_name
        self.devtools = int(devtools)
        self.zoom_factor = float(zoom_factor)
        self.background_color = background_color

        # 兼容旧代码按 2.x 字段名读取
        self.ua = ua
        self.postmessage_whitelist = postmessage_whitelist
        self.cors_whitelist = cors_whitelist
        self.autofill = int(autofill)
        self.general_autofill_enabled = int(general_autofill_enabled)


# ==================== Menus (JadeView 3.x) ====================


class JadeMenuIconDesc(ctypes.Structure):
    """菜单项图标（3.x）：图片路径、内嵌字节，或图标字体码点"""

    _fields_ = [
        ("icon_path", ctypes.c_char_p),
        ("icon_data", ctypes.c_void_p),
        ("icon_data_size", ctypes.c_size_t),
        ("icon_codepoint", ctypes.c_uint32),
    ]


class JadeContextMenuItemDesc(ctypes.Structure):
    """网页右键菜单模板项（3.x）

    ``kind``: 0=命令, 1=子菜单, 2=分隔线, 3=复选, 4=单选。
    ``flags``: bit0=禁用, bit1=选中, bit2=危险色。
    不带 ``role`` 的项被点击后触发 ``context-menu-click`` 事件。
    """

    _fields_ = [
        ("struct_size", ctypes.c_uint32),
        ("id", ctypes.c_char_p),
        ("parent_id", ctypes.c_char_p),
        ("label", ctypes.c_char_p),
        ("accelerator", ctypes.c_char_p),
        ("role", ctypes.c_char_p),
        ("kind", ctypes.c_uint32),
        ("flags", ctypes.c_uint32),
        ("icon", JadeMenuIconDesc),
    ]

    def __init__(
        self,
        item_id: bytes,
        parent_id: Optional[bytes] = None,
        label: Optional[bytes] = None,
        accelerator: Optional[bytes] = None,
        role: Optional[bytes] = None,
        kind: int = 0,
        flags: int = 0,
    ):
        super().__init__()
        self.struct_size = ctypes.sizeof(type(self))
        self.id = item_id
        self.parent_id = parent_id
        self.label = label
        self.accelerator = accelerator
        self.role = role
        self.kind = int(kind)
        self.flags = int(flags)


# ==================== Objects / Events / Requests (JadeView 3.x) ====================

# JadeEvent.event_type
EVENT_ALL = 0
EVENT_CREATED = 1
EVENT_CREATING = 2
EVENT_CREATE_FAILED = 3
EVENT_DESTROYED = 4
EVENT_LOAD_STARTED = 5
EVENT_LOAD_FINISHED = 6
EVENT_CRASHED = 7
EVENT_OPERATION_COMPLETED = 8
EVENT_OPERATION_FAILED = 9
EVENT_OTHER = 100

# JadeObjectState.state
STATE_RESERVED = 1
STATE_CONFIGURED = 2
STATE_CREATING = 3
STATE_READY = 4
STATE_CLOSING = 5
STATE_DESTROYING = 6
STATE_DESTROYED = 7
STATE_FAILED = 8
STATE_CRASHED = 9

# JadeObjectState.kind
KIND_WINDOW = 1
KIND_WEBVIEW = 2

# 请求结果状态
REQUEST_ACCEPTED = 1
REQUEST_WAITING = 2
REQUEST_SUCCEEDED = 3
REQUEST_FAILED = 4
REQUEST_CANCELLED = 5


class JadeEvent(ctypes.Structure):
    """运行库事件（on_app_event / on_window_event / on_webview_event）"""

    _fields_ = [
        ("event_type", ctypes.c_uint32),
        ("source_kind", ctypes.c_uint32),
        ("source_id", ctypes.c_uint64),
        ("window_id", ctypes.c_uint32),
        ("webview_id", ctypes.c_uint32),
        ("sequence", ctypes.c_uint64),
        ("request_id", ctypes.c_uint64),
        ("flags", ctypes.c_uint32),
        ("state", ctypes.c_uint32),
        ("error_code", ctypes.c_int32),
        ("name", ctypes.c_char_p),
        ("data", ctypes.POINTER(ctypes.c_uint8)),
        ("data_size", ctypes.c_size_t),
    ]


class JadeObjectState(ctypes.Structure):
    """窗口 / WebView 对象状态"""

    _fields_ = [
        ("kind", ctypes.c_uint32),
        ("state", ctypes.c_uint32),
        ("parent_window_id", ctypes.c_uint32),
        ("default_webview_id", ctypes.c_uint32),
        ("error_code", ctypes.c_int32),
    ]


class WebViewBounds(ctypes.Structure):
    """WebView 布局：字符串尺寸，支持像素与百分比"""

    _fields_ = [
        ("x", ctypes.c_char_p),
        ("y", ctypes.c_char_p),
        ("width", ctypes.c_char_p),
        ("height", ctypes.c_char_p),
    ]

    def __init__(
        self,
        x: bytes = b"0",
        y: bytes = b"0",
        width: bytes = b"100%",
        height: bytes = b"100%",
    ):
        # ctypes 持有引用，这里保存一份编码后的 bytes 防止被回收
        self._values = tuple(
            value if isinstance(value, bytes) else str(value).encode("utf-8")
            for value in (x, y, width, height)
        )
        super().__init__(*self._values)


class WebViewIdArray(ctypes.Structure):
    """WebView ID 数组（由运行库分配，需 free_webview_id_array 释放）"""

    _fields_ = [
        ("ids", ctypes.POINTER(ctypes.c_uint32)),
        ("count", ctypes.c_size_t),
    ]


class LogicalRect(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_double),
        ("y", ctypes.c_double),
        ("width", ctypes.c_double),
        ("height", ctypes.c_double),
    ]


class PhysicalRect(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_int32),
        ("y", ctypes.c_int32),
        ("width", ctypes.c_uint32),
        ("height", ctypes.c_uint32),
    ]


class WebViewBoundsResult(ctypes.Structure):
    """get_webview_bounds 的输出（逻辑/物理像素）"""

    _fields_ = [
        ("bounds", WebViewBounds),
        ("logical", LogicalRect),
        ("physical", PhysicalRect),
    ]


class JadeRequestResult(ctypes.Structure):
    """异步请求结果（get_request_result）"""

    _fields_ = [
        ("state", ctypes.c_uint32),
        ("error_code", ctypes.c_int32),
        ("object_id", ctypes.c_uint32),
        ("message", ctypes.c_void_p),
    ]


class JapkMountCapabilities(ctypes.Structure):
    """JAPK 挂载能力"""

    _fields_ = [
        ("backend", ctypes.c_uint32),
        ("available", ctypes.c_int32),
        ("read_only", ctypes.c_int32),
        ("caches_plaintext_to_disk", ctypes.c_int32),
        ("original_archive_prefix", ctypes.c_int32),
    ]


class JapkMountState(ctypes.Structure):
    """JAPK 挂载状态（get_japk_mount_state）"""

    _fields_ = [
        ("healthy", ctypes.c_int32),
        ("active_handles", ctypes.c_size_t),
    ]


class ResourceOptions(ctypes.Structure):
    """``register_resource_ex`` 的投递方式选项

    ``mode``: ``0``=controlled（默认，JadeView 严格资源处理器），
    ``1``=native file（原生文件模式）。
    """

    _fields_ = [
        ("mode", ctypes.c_uint32),
    ]


class ResourceDeliveryInfo(ctypes.Structure):
    """资源实际投递方式与回退原因（get_resource_delivery_info）

    ``message`` 由运行库分配，需用 ``free_resource_delivery_info`` 释放。
    """

    _fields_ = [
        ("mode", ctypes.c_uint32),
        ("reason", ctypes.c_uint32),
        ("native_error_code", ctypes.c_int32),
        ("message", ctypes.c_void_p),
    ]


class ResourceCapabilities(ctypes.Structure):
    """单个 WebView 的资源投递能力（get_resource_capabilities）"""

    _fields_ = [
        ("supported_modes", ctypes.c_uint32),
        ("native_requires_private_view", ctypes.c_uint32),
        ("native_requires_permanent", ctypes.c_uint32),
        ("native_requires_dedicated_profile", ctypes.c_uint32),
        ("native_registered", ctypes.c_uint32),
        ("native_pending_cleanup", ctypes.c_uint32),
    ]


# 事件回调: void (*)(const JadeEvent*, void*)
JadeEventCallback = _FUNCTYPE(None, ctypes.POINTER(JadeEvent), ctypes.c_void_p)

# 权限回调: int (*)(webview_id, request_json) -> 1 允许 / 0 拒绝
PermissionCallback = _FUNCTYPE(ctypes.c_int, ctypes.c_uint32, ctypes.c_char_p)


class JadeMenuPosition(ctypes.Structure):
    """菜单弹出位置（客户端逻辑像素；窗口 ID 为 0 时使用桌面坐标）"""

    _fields_ = [
        ("x", ctypes.c_int32),
        ("y", ctypes.c_int32),
    ]


class JadeMenuItemDesc(ctypes.Structure):
    """菜单栏 / 弹出菜单项（3.x）

    ``kind``: 0=命令, 1=子菜单, 2=分隔线, 3=复选, 4=单选。
    ``flags``: bit0=禁用, bit1=选中, bit2=危险色。
    菜单栏顶层项必须全部是子菜单。
    """

    _fields_ = [
        ("id", ctypes.c_char_p),
        ("parent_id", ctypes.c_char_p),
        ("label", ctypes.c_char_p),
        ("accelerator", ctypes.c_char_p),
        ("kind", ctypes.c_uint32),
        ("flags", ctypes.c_uint32),
        ("icon", JadeMenuIconDesc),
    ]

    def __init__(
        self,
        item_id: bytes,
        parent_id: Optional[bytes] = None,
        label: Optional[bytes] = None,
        accelerator: Optional[bytes] = None,
        kind: int = 0,
        flags: int = 0,
    ):
        super().__init__()
        self.id = item_id
        self.parent_id = parent_id
        self.label = label
        self.accelerator = accelerator
        self.kind = int(kind)
        self.flags = int(flags)


# ==================== Dialog Params (v1.3.0+) ====================
# 根据官方文档: https://jade.run/guides/dialog-api#结构体定义

# 对话框回调函数类型: void (*callback)(const char*)
DialogCallback = _FUNCTYPE(None, ctypes.c_char_p)


class FileDialogParams(ctypes.Structure):
    """文件对话框参数结构体（打开/保存共用）

    用于 jade_dialog_show_open_dialog / jade_dialog_show_save_dialog
    及其 ``*_async`` 变体。

    JadeView 2.x 破坏性变更:
        - 打开/保存合并为单一结构体
        - 移除 ``blocking`` / ``callback`` 字段（同步函数直接返回结果，
          异步走独立的 ``*_async`` 函数并显式传入回调）
        - ``properties`` 改为 JSON 格式
    """

    _fields_ = [
        ("window_id", ctypes.c_uint32),  # 关联窗口 ID
        ("title", ctypes.c_char_p),  # 对话框标题
        ("default_path", ctypes.c_char_p),  # 默认路径
        ("button_label", ctypes.c_char_p),  # 确认按钮文本
        ("filters", ctypes.c_char_p),  # 文件过滤器（JSON格式）
        ("properties", ctypes.c_char_p),  # 对话框属性（JSON格式）
    ]

    def __init__(
        self,
        window_id: int = 0,
        title: Optional[bytes] = None,
        default_path: Optional[bytes] = None,
        button_label: Optional[bytes] = None,
        filters: Optional[bytes] = None,
        properties: Optional[bytes] = None,
    ):
        super().__init__(
            window_id,
            title,
            default_path,
            button_label,
            filters,
            properties,
        )


# 向后兼容别名（1.x 中分别为 Open/Save 两个结构体）
OpenDialogParams = FileDialogParams
SaveDialogParams = FileDialogParams


class MessageBoxParams(ctypes.Structure):
    """消息框参数结构体

    用于 jade_dialog_show_message_box 及其 ``_async`` 变体。

    JadeView 2.x 破坏性变更:
        - 移除 ``blocking`` / ``callback`` 字段
        - ``buttons`` 改为 JSON 格式（1.x 为 ``|`` 分隔）
    """

    _fields_ = [
        ("window_id", ctypes.c_uint32),  # 窗口 ID
        ("title", ctypes.c_char_p),  # 消息框标题
        ("message", ctypes.c_char_p),  # 消息正文
        ("detail", ctypes.c_char_p),  # 详细信息
        ("buttons", ctypes.c_char_p),  # 按钮列表（JSON格式，如 ["确定","取消"]）
        ("default_id", ctypes.c_int),  # 默认选中的按钮索引
        ("cancel_id", ctypes.c_int),  # 取消按钮的索引
        ("type_", ctypes.c_char_p),  # 类型: none / info / warning / error
    ]

    def __init__(
        self,
        window_id: int = 0,
        title: Optional[bytes] = None,
        message: Optional[bytes] = None,
        detail: Optional[bytes] = None,
        buttons: Optional[bytes] = None,
        default_id: int = 0,
        cancel_id: int = -1,
        type_: Optional[bytes] = None,
    ):
        super().__init__(
            window_id,
            title,
            message,
            detail,
            buttons,
            default_id,
            cancel_id,
            type_,
        )


# ==================== Notification Params (v1.3.0+) ====================
# 根据官方文档: https://jade.run/guides/notification


class NotificationParams(ctypes.Structure):
    """通知参数结构体

    用于 show_notification 函数。
    支持 Windows 桌面通知。

    JadeView 1.3.0+
    参考: https://jade.run/guides/notification#数据结构
    """

    _fields_ = [
        ("summary", ctypes.c_char_p),  # 通知标题（必填字段，不能为空）
        ("body", ctypes.c_char_p),  # 通知内容（可选）
        ("icon", ctypes.c_char_p),  # 图标路径（绝对路径，可选）
        ("timeout", ctypes.c_int),  # 超时时间（毫秒，<= 0 时使用默认超时）
        ("button1", ctypes.c_char_p),  # 第一个按钮文本（可选）
        ("button2", ctypes.c_char_p),  # 第二个按钮文本（可选）
        ("text3", ctypes.c_char_p),  # 第三行文本（可选）
        ("action", ctypes.c_char_p),  # 动作参数（可选，会以 arguments 传参）
    ]

    def __init__(
        self,
        summary: Optional[bytes] = None,
        body: Optional[bytes] = None,
        icon: Optional[bytes] = None,
        timeout: int = 0,
        button1: Optional[bytes] = None,
        button2: Optional[bytes] = None,
        text3: Optional[bytes] = None,
        action: Optional[bytes] = None,
    ):
        super().__init__(
            summary,
            body,
            icon,
            timeout,
            button1,
            button2,
            text3,
            action,
        )


# ==================== Tray Menu (JadeView 2.x) ====================


class TrayMenuItemDesc(ctypes.Structure):
    """托盘菜单项描述（扁平表，用 parent_key 指向父项的 key）

    JadeView 2.x。用于 tray_set_menu_items。

    item_type: 0=NORMAL, 1=SUBMENU, 2=DIVIDER, 3=GROUP
    key: 全表唯一、非空 UTF-8（分隔线也需唯一 key）
    parent_key: NULL/空=根下子项；否则须等于某 SUBMENU/GROUP 行的 key
    """

    _fields_ = [
        ("item_type", ctypes.c_int),
        ("key", ctypes.c_char_p),
        ("label", ctypes.c_char_p),
        ("parent_key", ctypes.c_char_p),
        ("disabled", ctypes.c_int),
        ("dangerous", ctypes.c_int),
    ]

    def __init__(
        self,
        item_type: int = 0,
        key: Optional[bytes] = None,
        label: Optional[bytes] = None,
        parent_key: Optional[bytes] = None,
        disabled: int = 0,
        dangerous: int = 0,
    ):
        super().__init__(item_type, key, label, parent_key, int(disabled), int(dangerous))


# Python callback types for user code
WindowEventHandler = Callable[[int, str, str], int]
PageLoadHandler = Callable[[int, str, str], None]
FileDropHandler = Callable[[int, str, str, float, float], None]
AppReadyHandler = Callable[[int, str], int]
IPCHandler = Callable[[int, str], int]
WindowAllClosedHandler = Callable[[], int]
