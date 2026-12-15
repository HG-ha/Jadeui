"""JAPK runtime helpers (load file / memory, protocol URL).

Aligned with official docs:
https://jade.run/docs/api/japk
https://jade.run/docs/api/japk-load-memory
"""

from __future__ import annotations

import ctypes
import logging
from pathlib import Path
from typing import Optional, Union

from .core import DLLManager
from .exceptions import JadeUIError, ServerError
from .utils import jade_text_free

logger = logging.getLogger(__name__)

# Official error codes (subset)
JADEVIEW_JAPK_OK = 0


class JapkError(JadeUIError):
    """Raised when JAPK load / protocol setup fails."""

    def __init__(self, message: str, code: Optional[int] = None):
        super().__init__(message)
        self.code = code


class Japk:
    """High-level JAPK loading API.

    Typical memory-load flow (after JadeUIApp.initialize / JadeView_init):

        Japk.set_public_key(pubkey)  # optional, signed packages only
        Japk.load_bytes(data)
        url = Japk.protocol_url()    # then create Window with that URL
    """

    @staticmethod
    def _dll() -> DLLManager:
        dll = DLLManager()
        if not dll.is_loaded():
            dll.load()
        return dll

    @classmethod
    def mount_capabilities(cls) -> Optional[dict]:
        """查询当前平台的 JAPK 挂载能力（JadeView 3.x）

        Returns:
            ``{"backend": int, "available": bool, "read_only": bool,
            "caches_plaintext_to_disk": bool, "original_archive_prefix": bool}``；
            运行库缺少该接口时返回 ``None``。
        """
        from .core.types import JapkMountCapabilities

        dll = cls._dll()
        if not dll.has_function("get_japk_mount_capabilities"):
            return None
        caps = JapkMountCapabilities()
        if dll.get_japk_mount_capabilities(ctypes.byref(caps)) != 0:
            return None
        return {
            "backend": caps.backend,
            "available": bool(caps.available),
            "read_only": bool(caps.read_only),
            "caches_plaintext_to_disk": bool(caps.caches_plaintext_to_disk),
            "original_archive_prefix": bool(caps.original_archive_prefix),
        }

    @classmethod
    def register(cls, path: Union[str, Path]) -> int:
        """校验（并按需解密）一个 JAPK 包，返回 ``archive_id``（JadeView 3.x）

        包保持原位、不整体解压；失败抛出 :class:`JapkError`
        （含 ``jade_last_error_code`` / ``jade_last_error_message``）。

        Args:
            path: ``.japk`` 文件路径

        Returns:
            ``archive_id``，用于 :meth:`mount` / :meth:`unregister`
        """
        dll = cls._dll()
        if not dll.has_function("register_japk"):
            raise JapkError("当前 DLL 不支持 register_japk")
        archive_path = Path(path).resolve()
        if not archive_path.is_file():
            raise JapkError(f"JAPK 文件不存在: {archive_path}")
        archive_id = int(dll.register_japk(str(archive_path).encode("utf-8")))
        if not archive_id:
            code, message = dll.last_error()
            raise JapkError(f"register_japk 失败 ({code}): {message}", code=code)
        return archive_id

    @classmethod
    def register_loaded(cls) -> int:
        """把已加载的内存包登记为可挂载包，返回 ``archive_id``（JadeView 3.x）

        不会再次解密；内存包在 :meth:`mount` 时必须显式传 ``mount_root``。
        """
        dll = cls._dll()
        if not dll.has_function("register_loaded_japk"):
            raise JapkError("当前 DLL 不支持 register_loaded_japk")
        archive_id = int(dll.register_loaded_japk())
        if not archive_id:
            code, message = dll.last_error()
            raise JapkError(f"register_loaded_japk 失败 ({code}): {message}", code=code)
        return archive_id

    @classmethod
    def unregister(cls, archive_id: int) -> bool:
        """退役已登记的包；挂载点需另行 :meth:`unmount`（JadeView 3.x）

        已打开的原生句柄保持可用，挂载点只是不再接受新的打开请求。
        """
        dll = cls._dll()
        if not dll.has_function("unregister_japk"):
            raise JapkError("当前 DLL 不支持 unregister_japk")
        return dll.unregister_japk(int(archive_id)) == 0

    @classmethod
    def mount(cls, archive_id: int, mount_root: Optional[Union[str, Path]] = None) -> int:
        """把已登记的包挂载为虚拟目录，返回 ``mount_id``（JadeView 3.x）

        Args:
            archive_id: :meth:`register` / :meth:`register_loaded` 的返回值
            mount_root: 挂载点；``None`` 使用包路径去掉 ``.japk``（``app.japk`` → ``app/``）

        Returns:
            ``mount_id``；失败抛出 :class:`JapkError`（含最近一次错误码与描述）
        """
        dll = cls._dll()
        if not dll.has_function("mount_japk"):
            raise JapkError("当前 DLL 不支持 mount_japk")
        root = str(Path(mount_root).resolve()).encode("utf-8") if mount_root else None
        mount_id = int(dll.mount_japk(int(archive_id), root))
        if not mount_id:
            code, message = dll.last_error()
            raise JapkError(f"mount_japk 失败 ({code}): {message}", code=code)
        return mount_id

    @classmethod
    def unmount(cls, mount_id: int) -> bool:
        """卸载挂载点（JadeView 3.x）

        ``BUSY`` 表示仍有文件/目录迭代器/映射占用：释放后重试。
        """
        dll = cls._dll()
        if not dll.has_function("unmount_japk"):
            raise JapkError("当前 DLL 不支持 unmount_japk")
        return dll.unmount_japk(int(mount_id)) == 0

    @classmethod
    def mount_root(cls, mount_id: int) -> Optional[str]:
        """返回挂载点路径（JadeView 3.x），未知 ``mount_id`` 返回 ``None``"""
        dll = cls._dll()
        if not dll.has_function("get_japk_mount_root"):
            return None
        ptr = dll.get_japk_mount_root(int(mount_id))
        if not ptr:
            return None
        try:
            return ctypes.cast(ptr, ctypes.c_char_p).value.decode("utf-8")
        finally:
            jade_text_free(ptr)

    @classmethod
    def mount_state(cls, mount_id: int) -> Optional[dict]:
        """查询挂载点健康状态（JadeView 3.x）

        Returns:
            ``{"healthy": bool, "active_handles": int}``；未知 ``mount_id`` 返回 ``None``。
        """
        from .core.types import JapkMountState

        dll = cls._dll()
        if not dll.has_function("get_japk_mount_state"):
            return None
        state = JapkMountState()
        if dll.get_japk_mount_state(int(mount_id), ctypes.byref(state)) != 0:
            return None
        return {
            "healthy": bool(state.healthy),
            "active_handles": state.active_handles,
        }

    @classmethod
    def set_public_key(cls, public_key: str) -> None:
        """Set Ed25519 public key (Base64). After this, only signed packages are accepted."""
        dll = cls._dll()
        if not dll.has_function("JadeView_set_public_key"):
            raise JapkError("当前 DLL 不支持 JadeView_set_public_key")
        rc = dll.JadeView_set_public_key(public_key.encode("utf-8"))
        if rc != 0:
            raise JapkError(f"JadeView_set_public_key failed: {rc}", code=rc)

    @classmethod
    def load_bytes(
        cls,
        data: bytes,
        public_key: Optional[str] = None,
    ) -> None:
        """Load JAPK from memory bytes.

        Args:
            data: Raw JAPK bytes
            public_key: Optional Base64 Ed25519 public key for signed packages
        """
        if not data:
            raise JapkError("JAPK data is empty", code=-1)
        dll = cls._dll()
        if not dll.has_function("JadeView_load_from_bytes"):
            raise JapkError("当前 DLL 不支持 JadeView_load_from_bytes")

        if public_key:
            cls.set_public_key(public_key)

        buf = (ctypes.c_uint8 * len(data)).from_buffer_copy(data)
        rc = dll.JadeView_load_from_bytes(buf, len(data))
        if rc != 0:
            raise JapkError(f"JadeView_load_from_bytes failed: {rc}", code=rc)
        logger.info("JAPK loaded from memory (%s bytes)", len(data))

    @classmethod
    def load_file(
        cls,
        path: Union[str, Path],
        public_key: Optional[str] = None,
        into_memory: bool = False,
    ) -> Optional[str]:
        """Load a JAPK file.

        Args:
            path: Path to ``.japk``
            public_key: Optional public key for signed memory loads
            into_memory: If True, read file and call ``load_from_bytes``;
                if False, return absolute path for ``set_protocol_service_path``

        Returns:
            Absolute path when ``into_memory`` is False; None when loaded into memory.
        """
        japk_path = Path(path).resolve()
        if not japk_path.is_file():
            raise JapkError(f"JAPK 文件不存在: {japk_path}")

        if into_memory or public_key:
            cls.load_bytes(japk_path.read_bytes(), public_key=public_key)
            return None
        return str(japk_path)

    @classmethod
    def is_loaded(cls) -> bool:
        dll = cls._dll()
        if not dll.has_function("JadeView_is_loaded"):
            return False
        return bool(dll.JadeView_is_loaded())

    @classmethod
    def unload(cls) -> None:
        dll = cls._dll()
        if not dll.has_function("JadeView_unload"):
            raise JapkError("当前 DLL 不支持 JadeView_unload")
        rc = dll.JadeView_unload()
        if rc != 0:
            raise JapkError(f"JadeView_unload failed: {rc}", code=rc)

    @classmethod
    def get_app_signature(cls) -> Optional[str]:
        dll = cls._dll()
        if not dll.has_function("JadeView_get_app_signature"):
            return None
        ptr = dll.JadeView_get_app_signature()
        if not ptr:
            return None
        try:
            return ctypes.cast(ptr, ctypes.c_char_p).value.decode("utf-8")
        finally:
            jade_text_free(ptr)

    @classmethod
    def signature_info(cls) -> Optional[str]:
        """Return signature info JSON for signed packages, or None."""
        dll = cls._dll()
        if not dll.has_function("JadeView_get_signature_info"):
            return None
        ptr = dll.JadeView_get_signature_info()
        if not ptr:
            return None
        try:
            raw = ctypes.cast(ptr, ctypes.c_char_p).value
            return raw.decode("utf-8") if raw else None
        finally:
            jade_text_free(ptr)

    @classmethod
    def protocol_url(cls, hot_reload: bool = False) -> str:
        """Get protocol URL after memory load (path must be empty string)."""
        dll = cls._dll()
        if not dll.has_function("set_protocol_service_path"):
            raise ServerError("当前 DLL 不支持 set_protocol_service_path")
        url_buffer = ctypes.create_string_buffer(256)
        result = dll.set_protocol_service_path(
            b"",
            url_buffer,
            ctypes.sizeof(url_buffer),
            1 if hot_reload else 0,
        )
        if result != 1:
            raise ServerError("set_protocol_service_path failed for in-memory JAPK")
        return url_buffer.value.decode("utf-8")
