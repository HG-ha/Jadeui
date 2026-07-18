#!/usr/bin/env python
"""
JadeUI 应用打包脚本（兼容入口）

推荐使用统一 CLI：
    jadeui build app.py -o your_app

本脚本保留为薄包装，转发到 ``jadeui.cli.build``。
"""

from __future__ import annotations

import argparse
import sys


def main() -> None:
    parser = argparse.ArgumentParser(
        description="JadeUI 应用打包工具（兼容 scripts/build.py；推荐使用 jadeui build）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("source", help="要编译的 Python 源文件")
    parser.add_argument(
        "--packager",
        choices=["nuitka", "pyinstaller"],
        default="nuitka",
        help="打包器（默认 nuitka）",
    )
    parser.add_argument("-i", "--icon", help="应用程序图标文件 (.ico 或 .png)")
    parser.add_argument("-o", "--output", help="输出的可执行文件名（不含 .exe 扩展名）")
    parser.add_argument("--output-dir", default="dist", help="输出目录（默认: dist）")
    parser.add_argument(
        "--include-data-dir",
        action="append",
        dest="data_dirs",
        metavar="SRC=DEST",
        help="包含数据目录，格式: 源目录=目标目录（可多次使用）",
    )
    parser.add_argument(
        "--include-data-file",
        action="append",
        dest="data_files",
        metavar="SRC=DEST",
        help="包含数据文件，格式: 源文件=目标文件（可多次使用）",
    )
    parser.add_argument("--console", action="store_true", help="显示控制台窗口（默认隐藏）")
    parser.add_argument("--upx", action="store_true", help="启用 UPX 压缩（默认禁用）")
    parser.add_argument(
        "--no-jadeui-dll",
        action="store_true",
        help="不自动包含 JadeUI DLL（默认自动包含）",
    )
    parser.add_argument(
        "-c",
        "--compress",
        type=int,
        choices=[0, 1, 2, 3],
        default=1,
        metavar="LEVEL",
        help="压缩级别 0-3（Nuitka）默认: 1",
    )
    parser.add_argument(
        "--no-onefile",
        action="store_true",
        help="不打包为单个可执行文件，而是生成目录",
    )

    args = parser.parse_args()
    from jadeui.cli.build import build

    result = build(
        source_file=args.source,
        packager=args.packager,
        icon=args.icon,
        output_name=args.output,
        output_dir=args.output_dir,
        include_data_dirs=args.data_dirs,
        include_data_files=args.data_files,
        show_console=args.console,
        use_upx=args.upx,
        include_jadeui_dll=not args.no_jadeui_dll,
        compression_level=args.compress,
        onefile=not args.no_onefile,
    )
    sys.exit(result)


if __name__ == "__main__":
    main()
