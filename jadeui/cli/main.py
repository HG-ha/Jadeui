"""JadeUI unified CLI entry point."""

from __future__ import annotations

import argparse
import sys
from typing import List, Optional, Sequence

_COMMANDS = ("init", "build", "japk", "doctor", "run", "download", "clean")


def _normalize_argv(argv: Optional[Sequence[str]]) -> List[str]:
    """Accept common typos like ``-build`` / ``--build`` as subcommands."""
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        return args

    first = args[0]
    for prefix in ("--", "-"):
        if first.startswith(prefix):
            name = first[len(prefix) :]
            if name in _COMMANDS:
                args[0] = name
                break
    return args


def _add_subparser(sub, name: str, *, help: str, description: str, epilog: str):
    return sub.add_parser(
        name,
        help=help,
        description=description,
        epilog=epilog,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jadeui",
        description="JadeUI 命令行工具 - 初始化项目、环境检查、JAPK 与宿主打包",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  jadeui init my-app --frontend html
  jadeui doctor
  jadeui run
  jadeui japk
  jadeui build
  jadeui build --packager pyinstaller
  jadeui download
  jadeui clean

查看子命令完整参数:
  jadeui <command> --help
  jadeui build --help

项目约定 (pyproject.toml):
  输出名 / 入口 / 图标等优先读 [tool.jadeui]，再回退 [project].name；
  CLI 显式参数始终优先。详见 jadeui build --help。
        """,
    )
    parser.add_argument(
        "-V",
        "--version",
        action="store_true",
        help="显示 jadeui 版本",
    )

    sub = parser.add_subparsers(
        dest="command",
        title="commands",
        metavar="COMMAND",
    )

    # ---- init ----
    p_init = _add_subparser(
        sub,
        "init",
        help="初始化 JadeUI 项目脚手架",
        description="从内置模板创建 JadeUI 项目（html / vue / react）。",
        epilog="""
示例:
  jadeui init my-app
  jadeui init my-app --frontend html
  jadeui init my-app --frontend vue --title "My App"
  jadeui init . --frontend react --force
        """,
    )
    p_init.add_argument("name", nargs="?", default=".", help="项目目录名（默认当前目录）")
    p_init.add_argument(
        "--frontend",
        choices=["html", "vue", "react"],
        default=None,
        help="前端栈（默认交互选择，非交互环境为 html）",
    )
    p_init.add_argument("--force", action="store_true", help="覆盖已存在文件")
    p_init.add_argument("--title", default=None, help="窗口标题（默认由项目名推导）")

    # ---- build ----
    p_build = _add_subparser(
        sub,
        "build",
        help="打包 Python 宿主为可执行文件",
        description=(
            "将 Python 入口脚本打包为独立可执行文件（默认 Nuitka，可选 PyInstaller）。\n"
            "未指定的参数会从 pyproject.toml 读取："
            "CLI → [tool.jadeui] → [project].name → 默认值。"
        ),
        epilog="""
示例:
  jadeui build
  jadeui build app.py
  jadeui build --packager pyinstaller
  jadeui build -i app.ico -o MyApp --output-dir dist
  jadeui build --include-data-dir web=web --console
  jadeui build --no-onefile -c 2

默认会在缺少打包器时自动安装（Nuitka>=4.0 / PyInstaller，均来自 PyPI）。
可用 --no-auto-deps 关闭。

输出名优先级:
  -o → tool.jadeui.output / tool.jadeui.name → project.name → 源文件名
        """,
    )
    p_build.add_argument(
        "source",
        nargs="?",
        default=None,
        help="源文件（默认: tool.jadeui.entry 或 app.py）",
    )
    p_build.add_argument(
        "--packager",
        choices=["nuitka", "pyinstaller"],
        default=None,
        help="打包器（默认: tool.jadeui.packager 或 nuitka）",
    )
    p_build.add_argument(
        "-i",
        "--icon",
        help="图标文件 (.ico / .png；默认: tool.jadeui.icon 或 web/favicon.png)",
    )
    p_build.add_argument(
        "-o",
        "--output",
        help="输出可执行文件名（不含扩展名；默认跟随 pyproject.toml）",
    )
    p_build.add_argument("--output-dir", default="dist", help="输出目录（默认 dist）")
    p_build.add_argument(
        "--include-data-dir",
        action="append",
        dest="data_dirs",
        metavar="SRC=DEST",
        help="包含数据目录（可多次）",
    )
    p_build.add_argument(
        "--include-data-file",
        action="append",
        dest="data_files",
        metavar="SRC=DEST",
        help="包含数据文件（可多次）",
    )
    p_build.add_argument("--console", action="store_true", help="显示控制台窗口")
    p_build.add_argument("--upx", action="store_true", help="启用 UPX（Nuitka）")
    p_build.add_argument("--no-jadeui-dll", action="store_true", help="不自动包含 JadeView DLL")
    p_build.add_argument(
        "-c",
        "--compress",
        type=int,
        choices=[0, 1, 2, 3],
        default=1,
        help="Nuitka 压缩级别 0-3（默认 1）",
    )
    p_build.add_argument(
        "--no-onefile",
        action="store_true",
        help="打包为目录而非单文件",
    )
    p_build.add_argument(
        "--no-auto-deps",
        action="store_true",
        help="禁止自动安装缺失的打包器（Nuitka / PyInstaller）",
    )

    # ---- japk ----
    p_japk = _add_subparser(
        sub,
        "japk",
        help="用 @electron/asar 打包前端为明文 JAPK（官方 CLI 路径）",
        description=(
            "将前端静态资源打包为明文 JAPK（ASAR 兼容）。"
            "生产环境签名/混淆包请使用 JadePack 桌面客户端。"
        ),
        epilog="""
示例:
  jadeui japk
  jadeui japk --src web -o dist/app.japk
  jadeui japk --list dist/app.japk

依赖:
  需已安装 Node.js，并执行: npm install -g @electron/asar

未指定时:
  --src 读 tool.jadeui.frontend（默认 web）
  -o 默认为 dist/<project.name>.japk
        """,
    )
    p_japk.add_argument(
        "--src",
        default=None,
        help="前端目录（默认: tool.jadeui.frontend 或 web）",
    )
    p_japk.add_argument(
        "-o",
        "--output",
        default=None,
        help="输出路径（默认: dist/<project.name>.japk）",
    )
    p_japk.add_argument("--list", metavar="JAPK", help="列出已有 JAPK 内容")

    # ---- doctor ----
    _add_subparser(
        sub,
        "doctor",
        help="检查开发 / 打包环境",
        description="检查 Python、JadeView DLL、Nuitka、Node.js / asar 等本地环境是否就绪。",
        epilog="""
示例:
  jadeui doctor
        """,
    )

    # ---- run ----
    p_run = _add_subparser(
        sub,
        "run",
        help="运行当前项目",
        description=(
            "运行当前目录下的 JadeUI 入口脚本。未指定时读 tool.jadeui.entry，否则 app.py。"
        ),
        epilog="""
示例:
  jadeui run
  jadeui run app.py
  jadeui run main.py
        """,
    )
    p_run.add_argument(
        "script",
        nargs="?",
        default=None,
        help="入口脚本（默认: tool.jadeui.entry 或 app.py）",
    )
    p_run.add_argument(
        "--hot-reload",
        action="store_true",
        help="提示：在应用内对 LocalServer 启用热重载（需代码支持）",
    )

    # ---- download ----
    p_dl = _add_subparser(
        sub,
        "download",
        help="下载 JadeView 原生库",
        description="下载当前 SDK 适配版本的 JadeView 原生库（也可指定版本 / 架构 / 构建号）。",
        epilog="""
示例:
  jadeui download
  jadeui download --build 26G02
  jadeui download -a x64 -b 26G02
  jadeui download --check
  jadeui download -d ./vendor/jadeview

兼容旧入口:
  jadeui-download
        """,
    )
    p_dl.add_argument("-v", "--version", default=None, help="DLL 版本号（默认 SDK 适配版本）")
    p_dl.add_argument(
        "-a",
        "--arch",
        choices=["x86", "x64", "arm64"],
        default=None,
        help="架构（默认跟随当前 Python）",
    )
    p_dl.add_argument("-b", "--build", default=None, help="构建号（默认同版本最新）")
    p_dl.add_argument(
        "--no-latest-build",
        action="store_true",
        help="不查询同版本最新构建号",
    )
    p_dl.add_argument("-d", "--dir", type=str, help="安装目录")
    p_dl.add_argument("--check", action="store_true", help="仅检查 DLL 是否存在")

    # ---- clean ----
    _add_subparser(
        sub,
        "clean",
        help="清理 jadeui 包 __pycache__",
        description="清理 jadeui 包内的 __pycache__ 缓存目录。",
        epilog="""
示例:
  jadeui clean

兼容旧入口:
  jadeui-clean
        """,
    )

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(_normalize_argv(argv))

    if args.version:
        from jadeui import __version__

        print(f"jadeui {__version__}")
        return 0

    if not args.command:
        parser.print_help()
        return 0

    if args.command == "init":
        from .init import run_init

        return run_init(args)
    if args.command == "build":
        from .build import run_build

        return run_build(args)
    if args.command == "japk":
        from .japk import run_japk

        return run_japk(args)
    if args.command == "doctor":
        from .doctor import run_doctor

        return run_doctor(args)
    if args.command == "run":
        from .run import run_app

        return run_app(args)
    if args.command == "download":
        return _run_download(args)
    if args.command == "clean":
        from jadeui.utils import clean_cache

        clean_cache()
        return 0

    parser.print_help()
    return 1


def _run_download(args: argparse.Namespace) -> int:
    from pathlib import Path

    from jadeui.downloader import (
        DLL_API_VERSION,
        download_dll,
        find_dll,
        get_architecture,
    )

    if args.check:
        dll_path = find_dll()
        if dll_path:
            print(f"找到 DLL: {dll_path}")
            return 0
        print("未找到 DLL")
        return 1

    try:
        download_dll(
            version=args.version or DLL_API_VERSION,
            arch=args.arch or get_architecture(),
            build=args.build,
            install_dir=Path(args.dir) if args.dir else None,
            latest_build=not args.no_latest_build,
        )
        return 0
    except Exception as exc:
        print(f"错误: {exc}")
        return 1


def download_entry() -> None:
    """Backward-compatible ``jadeui-download`` entry."""
    # Preserve historical flag surface by forwarding remaining argv under download.
    argv = ["download"] + sys.argv[1:]
    raise SystemExit(main(argv))


def clean_entry() -> None:
    """Backward-compatible ``jadeui-clean`` entry."""
    raise SystemExit(main(["clean"]))


if __name__ == "__main__":
    raise SystemExit(main())
