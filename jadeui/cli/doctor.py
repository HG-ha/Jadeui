"""Environment diagnostics for JadeUI development and packaging."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Tuple


def _ok(msg: str) -> None:
    print(f"[OK]   {msg}")


def _warn(msg: str) -> None:
    print(f"[WARN] {msg}")


def _fail(msg: str) -> None:
    print(f"[FAIL] {msg}")


def _run_version(cmd: List[str]) -> Tuple[bool, str]:
    try:
        result = subprocess.run(cmd, capture_output=True, text=True)
        text = (result.stdout or result.stderr or "").strip().split("\n")[0]
        return result.returncode == 0, text
    except Exception as exc:
        return False, str(exc)


def run_doctor(_args: argparse.Namespace) -> int:
    blocking = 0
    print("JadeUI 环境检查")
    print("=" * 50)

    # Python
    arch_bits = 64 if sys.maxsize > 2**32 else 32
    print(f"Python: {sys.version.split()[0]} ({sys.executable})")
    try:
        from jadeui.downloader import get_architecture

        arch = get_architecture()
        _ok(f"解释器架构: {arch} ({arch_bits}-bit)")
    except Exception as exc:
        _warn(f"无法检测架构: {exc}")
        arch = "unknown"

    # jadeui / DLL versions
    try:
        from jadeui import DLL_API_VERSION, DLL_BUILD, __version__
        from jadeui.downloader import find_dll

        _ok(f"jadeui {__version__} (DLL API {DLL_API_VERSION}, build {DLL_BUILD})")
        dll = find_dll()
        if dll:
            _ok(f"JadeView DLL: {dll}")
        else:
            _fail("未找到 JadeView DLL")
            print("       修复: jadeui download")
            blocking += 1
    except Exception as exc:
        _fail(f"jadeui 导入失败: {exc}")
        blocking += 1

    # Nuitka
    from .build import NUITKA_INSTALL_CMD, _nuitka_major, check_nuitka

    ok, ver = check_nuitka()
    if ok:
        note = ""
        if (_nuitka_major(ver) or 0) < 4:
            note = "（建议升级到 >=4.0，onefile 才不依赖目标机 VC++ 运行时）"
        _ok(f"Nuitka: {ver}{note}")
    else:
        _warn("未安装 Nuitka（jadeui build 默认会自动安装 nuitka>=4.0）")
        print(f"       也可手动: {NUITKA_INSTALL_CMD}")

    # PyInstaller
    from .build import check_pyinstaller

    ok, ver = check_pyinstaller()
    if ok:
        _ok(f"PyInstaller: {ver}")
    else:
        _warn("未安装 PyInstaller（jadeui build --packager pyinstaller 时会自动安装）")
        print("       也可手动: pip install pyinstaller")

    # MSVC / clang hints
    if sys.platform == "win32":
        vswhere = Path(r"C:\Program Files (x86)\Microsoft Visual Studio\Installer\vswhere.exe")
        cl = shutil.which("cl")
        clang = shutil.which("clang")
        if vswhere.exists() or cl:
            _ok("检测到 MSVC / Visual Studio 构建工具迹象")
        elif clang:
            _ok(f"检测到 clang: {clang}")
        else:
            _warn("未明显检测到 MSVC（Nuitka 编译通常需要 C 编译器）")
            print("       可安装 Visual Studio Build Tools (Desktop development with C++)")

    # Node / asar
    node = shutil.which("node")
    npm = shutil.which("npm")
    asar = shutil.which("asar")
    if node:
        ok, ver = _run_version([node, "--version"])
        if ok:
            _ok(f"Node.js: {ver}")
        else:
            _warn("node 存在但无法读取版本")
    else:
        _warn("未安装 Node.js（jadeui japk 需要）")
        print("       安装: https://nodejs.org （LTS）")

    if npm:
        _ok(f"npm: {npm}")
    else:
        _warn("未找到 npm")

    if asar:
        ok, ver = _run_version([asar, "--version"])
        if ok:
            _ok(f"asar: {ver}")
        else:
            _ok(f"asar: {asar}")
    else:
        _warn("未安装 @electron/asar（明文 JAPK CLI）")
        print("       安装: npm install -g @electron/asar")
        print("       文档: https://jade.run/docs/api/japk")

    print("=" * 50)
    if blocking:
        print(f"发现 {blocking} 个阻断问题，请先修复后再开发/打包。")
        return 1
    print("基础环境可用。宿主打包与 JAPK 依赖见上方 WARN 项。")
    return 0
