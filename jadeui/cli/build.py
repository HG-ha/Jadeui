"""Host packaging: Nuitka (default) and optional PyInstaller."""

from __future__ import annotations

import argparse
import platform
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Tuple

# Nuitka 4.0+ 已在正式版修复 onefile 缺 VCRUNTIME140 的问题（#3706）
NUITKA_PIP_SPEC = "nuitka>=4.0"
NUITKA_INSTALL_CMD = f'pip install "{NUITKA_PIP_SPEC}"'
PYINSTALLER_INSTALL_CMD = "pip install pyinstaller"


def _nuitka_major(version_line: Optional[str]) -> Optional[int]:
    """Parse major version from ``nuitka --version`` first line (e.g. ``4.1.3``)."""
    if not version_line:
        return None
    token = version_line.strip().split()[0]
    # Accept 4.1.3 / 4.0rc7 / 4.0.0.post1
    major = ""
    for ch in token:
        if ch.isdigit():
            major += ch
        elif ch == "." and major:
            break
        else:
            break
    try:
        return int(major) if major else None
    except ValueError:
        return None


def check_nuitka() -> Tuple[bool, Optional[str]]:
    try:
        result = subprocess.run(
            [sys.executable, "-m", "nuitka", "--version"],
            capture_output=True,
            text=True,
        )
        if result.returncode == 0:
            version_line = result.stdout.strip().split("\n")[0]
            return True, version_line
        return False, None
    except Exception:
        return False, None


def check_pyinstaller() -> Tuple[bool, Optional[str]]:
    try:
        result = subprocess.run(
            [sys.executable, "-m", "PyInstaller", "--version"],
            capture_output=True,
            text=True,
        )
        if result.returncode == 0:
            return True, result.stdout.strip() or result.stderr.strip()
        return False, None
    except Exception:
        return False, None


def _pip_install(*packages: str) -> bool:
    cmd = [sys.executable, "-m", "pip", "install", *packages]
    print("执行:", " ".join(cmd))
    code = subprocess.call(cmd)
    return code == 0


def ensure_nuitka(*, auto_install: bool = True) -> Tuple[bool, Optional[str]]:
    """Ensure Nuitka >= 4.0 is available; auto-install from PyPI when missing."""
    ok, ver = check_nuitka()
    if ok:
        return True, ver
    if not auto_install:
        print("错误: 未安装 Nuitka")
        print(f"  安装: {NUITKA_INSTALL_CMD}")
        return False, None

    print(f"未检测到 Nuitka，正在自动安装 {NUITKA_PIP_SPEC} …")
    print("（Nuitka 4.0+ 已修复 onefile 在纯净 Windows 上缺 VC++ 运行时的问题）")
    if not _pip_install(NUITKA_PIP_SPEC):
        print("错误: Nuitka 自动安装失败")
        print(f"  请手动执行: {NUITKA_INSTALL_CMD}")
        return False, None

    ok, ver = check_nuitka()
    if not ok:
        print("错误: Nuitka 安装后仍不可用，请检查当前 Python 环境")
        return False, None
    print(f"已安装 Nuitka: {ver}")
    return True, ver


def ensure_pyinstaller(*, auto_install: bool = True) -> Tuple[bool, Optional[str]]:
    """Ensure PyInstaller is available; auto-install when missing."""
    ok, ver = check_pyinstaller()
    if ok:
        return True, ver
    if not auto_install:
        print("错误: 未安装 PyInstaller")
        print(f"  安装: {PYINSTALLER_INSTALL_CMD}")
        print("  # 或: pip install jadeui[pyinstaller]")
        return False, None

    print("未检测到 PyInstaller，正在自动安装 …")
    if not _pip_install("pyinstaller"):
        print("错误: PyInstaller 自动安装失败")
        print(f"  请手动执行: {PYINSTALLER_INSTALL_CMD}")
        return False, None

    ok, ver = check_pyinstaller()
    if not ok:
        print("错误: PyInstaller 安装后仍不可用，请检查当前 Python 环境")
        return False, None
    print(f"已安装 PyInstaller: {ver}")
    return True, ver


def get_jadeui_dll_path() -> Optional[Path]:
    try:
        from jadeui.downloader import find_dll

        dll_path = find_dll()
        if dll_path:
            return dll_path.parent
    except ImportError:
        pass

    machine = platform.machine().lower()
    if machine in ("arm64", "aarch64"):
        arch = "arm64"
    elif machine in ("amd64", "x86_64") or machine.endswith("64"):
        arch = "x64"
    else:
        arch = "x86"

    def find_matching_dir(base_path: Path) -> Optional[Path]:
        if not base_path.exists():
            return None
        for pattern in [
            f"JadeView_win_{arch}_static_*",
            f"JadeView_win_{arch}_dynamic_*",
            f"JadeView_win_{arch}_*",
        ]:
            matches = list(base_path.glob(pattern))
            if matches:
                return sorted(matches)[-1]
        return None

    try:
        import jadeui

        package_path = Path(jadeui.__file__).parent
        for subdir in ["dll", "lib"]:
            dll_dir = find_matching_dir(package_path / subdir)
            if dll_dir:
                return dll_dir
    except ImportError:
        pass

    search_bases = [
        Path.cwd() / "jadeui" / "dll",
        Path.cwd() / "jadeui" / "lib",
        Path.cwd() / "lib",
        Path(__file__).resolve().parents[2] / "dll",
        Path(__file__).resolve().parents[2] / "lib",
        Path.cwd(),
    ]
    for base in search_bases:
        dll_dir = find_matching_dir(base)
        if dll_dir:
            return dll_dir
    return None


def get_jadeui_dll_files(dll_dir: Path) -> List[Tuple[Path, str]]:
    files: List[Tuple[Path, str]] = []
    dest_dir = dll_dir.name
    for file_path in dll_dir.iterdir():
        if file_path.is_file() and file_path.suffix.lower() == ".dll":
            files.append((file_path, f"{dest_dir}/{file_path.name}"))
    return files


def _collect_common_assets(
    source_path: Path,
    icon: Optional[str],
    include_data_dirs: Optional[List[str]],
    include_data_files: Optional[List[str]],
    include_jadeui_dll: bool,
) -> Tuple[List[str], List[str], Optional[str], List[Tuple[Path, str]]]:
    source_dir = source_path.parent
    data_dirs = list(include_data_dirs) if include_data_dirs else []
    data_files = list(include_data_files) if include_data_files else []

    web_dir = source_dir / "web"
    if web_dir.exists() and web_dir.is_dir():
        has_web_dir = any("web=" in d or d.startswith("web=") for d in data_dirs)
        if not has_web_dir:
            data_dirs.append(f"{web_dir}=web")
            print(f"自动包含 web 目录: {web_dir}")

    resolved_icon = icon
    if resolved_icon is None:
        default_icon = source_dir / "web" / "favicon.png"
        if default_icon.exists():
            resolved_icon = str(default_icon)
            print(f"自动使用图标: {resolved_icon}")

    jadeui_dll_files: List[Tuple[Path, str]] = []
    if include_jadeui_dll:
        jadeui_dll_path = get_jadeui_dll_path()
        if jadeui_dll_path:
            jadeui_dll_files = get_jadeui_dll_files(jadeui_dll_path)
            print(f"找到 JadeUI DLL 目录: {jadeui_dll_path}")
            for src, dest in jadeui_dll_files:
                print(f"   {src.name} -> {dest}")
        else:
            print("警告: 未找到 JadeUI DLL，打包后的程序可能无法运行")

    return data_dirs, data_files, resolved_icon, jadeui_dll_files


def build_nuitka(
    source_file: str,
    icon: Optional[str] = None,
    output_name: Optional[str] = None,
    output_dir: str = "dist",
    include_data_dirs: Optional[List[str]] = None,
    include_data_files: Optional[List[str]] = None,
    show_console: bool = False,
    use_upx: bool = False,
    include_jadeui_dll: bool = True,
    compression_level: int = 1,
    onefile: bool = True,
    auto_install_deps: bool = True,
) -> int:
    source_path = Path(source_file)
    if not source_path.exists():
        print(f"错误: 源文件不存在: {source_file}")
        return 1

    nuitka_installed, nuitka_version = ensure_nuitka(auto_install=auto_install_deps)
    if not nuitka_installed:
        return 1

    major = _nuitka_major(nuitka_version)
    if onefile and (major is None or major < 4):
        print(f"提示: 当前 Nuitka 版本 ({nuitka_version}) 低于 4.0")
        print("  onefile 在纯净 Windows 上可能缺少 VCRUNTIME140.dll")
        if auto_install_deps:
            print(f"  正在升级到 {NUITKA_PIP_SPEC} …")
            if _pip_install("--upgrade", NUITKA_PIP_SPEC):
                ok, ver = check_nuitka()
                if ok and (_nuitka_major(ver) or 0) >= 4:
                    nuitka_version = ver
                    print(f"已升级 Nuitka: {nuitka_version}")
                else:
                    print(f"  升级后仍不足 4.0，请手动执行: {NUITKA_INSTALL_CMD}")
            else:
                print(f"  升级失败，请手动执行: {NUITKA_INSTALL_CMD}")
        else:
            print(f"  推荐升级: {NUITKA_INSTALL_CMD}")
        print()

    if output_name is None:
        output_name = source_path.stem

    data_dirs, data_files, icon, jadeui_dll_files = _collect_common_assets(
        source_path, icon, include_data_dirs, include_data_files, include_jadeui_dll
    )

    cmd = [
        sys.executable,
        "-m",
        "nuitka",
        "--standalone",
        f"--output-dir={output_dir}",
        "--remove-output",
        "--assume-yes-for-downloads",
        "--show-progress",
        "--nofollow-import-to=pytest,unittest,setuptools,pip,wheel,distutils",
    ]

    if onefile:
        cmd.append("--onefile")
        cmd.append(f"--output-filename={output_name}.exe")

    if compression_level >= 1:
        cmd.append("--lto=yes")
    if compression_level >= 2:
        cmd.append("--python-flag=no_docstrings")
        cmd.append("--python-flag=no_asserts")
    if compression_level >= 3:
        cmd.append("--python-flag=-OO")

    if sys.platform == "win32":
        if not show_console:
            cmd.append("--windows-disable-console")
            cmd.append("--disable-console")
        if icon:
            if not Path(icon).exists():
                print(f"警告: 图标文件不存在: {icon}")
            else:
                cmd.append(f"--windows-icon-from-ico={icon}")

    if use_upx:
        cmd.append("--enable-plugin=upx")

    for data_dir in data_dirs:
        cmd.append(f"--include-data-dir={data_dir}")
    for data_file in data_files:
        cmd.append(f"--include-data-files={data_file}")
    for src, dest in jadeui_dll_files:
        cmd.append(f"--include-data-files={src}={dest}")

    cmd.append(source_file)

    print("=" * 60)
    print("JadeUI 应用打包 (Nuitka)")
    print("=" * 60)
    print(f"源文件: {source_file}")
    print(f"输出目录: {output_dir}")
    print(f"打包模式: {'单文件 (onefile)' if onefile else '目录 (standalone)'}")
    print("执行命令:")
    print(" ".join(cmd))
    print("=" * 60)
    return subprocess.call(cmd)


def build_pyinstaller(
    source_file: str,
    icon: Optional[str] = None,
    output_name: Optional[str] = None,
    output_dir: str = "dist",
    include_data_dirs: Optional[List[str]] = None,
    include_data_files: Optional[List[str]] = None,
    show_console: bool = False,
    include_jadeui_dll: bool = True,
    onefile: bool = True,
    auto_install_deps: bool = True,
) -> int:
    source_path = Path(source_file)
    if not source_path.exists():
        print(f"错误: 源文件不存在: {source_file}")
        return 1

    installed, version = ensure_pyinstaller(auto_install=auto_install_deps)
    if not installed:
        return 1

    if output_name is None:
        output_name = source_path.stem

    data_dirs, data_files, icon, jadeui_dll_files = _collect_common_assets(
        source_path, icon, include_data_dirs, include_data_files, include_jadeui_dll
    )

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        f"--distpath={output_dir}",
        f"--name={output_name}",
    ]
    if onefile:
        cmd.append("--onefile")
    else:
        cmd.append("--onedir")

    if sys.platform == "win32" and not show_console:
        cmd.append("--noconsole")
        cmd.append("--windowed")

    if icon and Path(icon).exists():
        cmd.append(f"--icon={icon}")

    # PyInstaller add-data uses os.pathsep: src;dest on Windows, src:dest elsewhere
    sep = ";" if sys.platform == "win32" else ":"

    for mapping in data_dirs:
        if "=" not in mapping:
            print(f"警告: 忽略无效 data-dir: {mapping}")
            continue
        src, dest = mapping.split("=", 1)
        cmd.append(f"--add-data={src}{sep}{dest}")

    for mapping in data_files:
        if "=" not in mapping:
            print(f"警告: 忽略无效 data-file: {mapping}")
            continue
        src, dest = mapping.split("=", 1)
        cmd.append(f"--add-data={src}{sep}{dest}")

    for src, dest in jadeui_dll_files:
        cmd.append(f"--add-data={src}{sep}{dest}")

    cmd.append(str(source_path))

    print("=" * 60)
    print(f"JadeUI 应用打包 (PyInstaller {version})")
    print("=" * 60)
    print(f"源文件: {source_file}")
    print(f"输出目录: {output_dir}")
    print(f"打包模式: {'单文件 (onefile)' if onefile else '目录 (onedir)'}")
    print("执行命令:")
    print(" ".join(cmd))
    print("=" * 60)
    return subprocess.call(cmd)


def build(
    source_file: str,
    packager: str = "nuitka",
    icon: Optional[str] = None,
    output_name: Optional[str] = None,
    output_dir: str = "dist",
    include_data_dirs: Optional[List[str]] = None,
    include_data_files: Optional[List[str]] = None,
    show_console: bool = False,
    use_upx: bool = False,
    include_jadeui_dll: bool = True,
    compression_level: int = 1,
    onefile: bool = True,
    auto_install_deps: bool = True,
) -> int:
    if packager == "pyinstaller":
        return build_pyinstaller(
            source_file=source_file,
            icon=icon,
            output_name=output_name,
            output_dir=output_dir,
            include_data_dirs=include_data_dirs,
            include_data_files=include_data_files,
            show_console=show_console,
            include_jadeui_dll=include_jadeui_dll,
            onefile=onefile,
            auto_install_deps=auto_install_deps,
        )
    return build_nuitka(
        source_file=source_file,
        icon=icon,
        output_name=output_name,
        output_dir=output_dir,
        include_data_dirs=include_data_dirs,
        include_data_files=include_data_files,
        show_console=show_console,
        use_upx=use_upx,
        include_jadeui_dll=include_jadeui_dll,
        compression_level=compression_level,
        onefile=onefile,
        auto_install_deps=auto_install_deps,
    )


def run_build(args: argparse.Namespace) -> int:
    from .project import load_project_meta, resolve_entry, resolve_optional, resolve_output_name

    start = Path(args.source) if args.source else Path.cwd()
    meta = load_project_meta(start if Path(start).exists() else Path.cwd())

    source, source_from = resolve_entry(args.source, meta, default="app.py")
    packager, packager_from = resolve_optional(
        args.packager,
        meta.packager,
        meta.sources.get("packager", "tool.jadeui.packager"),
        default="nuitka",
    )
    if packager not in ("nuitka", "pyinstaller"):
        print(f"错误: 不支持的打包器 {packager!r}，可选: nuitka, pyinstaller")
        return 1

    icon, icon_from = resolve_optional(
        args.icon,
        meta.icon,
        meta.sources.get("icon", "tool.jadeui.icon"),
        default=None,
    )

    source_path = Path(source)
    output_name, output_from = resolve_output_name(args.output, meta, source_path.stem)

    if meta.pyproject:
        print(f"项目配置: {meta.pyproject}")
    print(f"入口脚本: {source}  (来自 {source_from})")
    print(f"输出文件名: {output_name}  (来自 {output_from})")
    print(f"打包器: {packager}  (来自 {packager_from})")
    if icon:
        print(f"图标: {icon}  (来自 {icon_from})")

    return build(
        source_file=source,
        packager=packager,
        icon=icon,
        output_name=output_name,
        output_dir=args.output_dir,
        include_data_dirs=args.data_dirs,
        include_data_files=args.data_files,
        show_console=args.console,
        use_upx=args.upx,
        include_jadeui_dll=not args.no_jadeui_dll,
        compression_level=args.compress,
        onefile=not args.no_onefile,
        auto_install_deps=not getattr(args, "no_auto_deps", False),
    )
