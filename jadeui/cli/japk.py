"""CLI wrapper for official plaintext JAPK via @electron/asar."""

from __future__ import annotations

import argparse
import shutil
import subprocess
from pathlib import Path
from typing import List, Optional


ASAR_INSTALL_HINT = "npm install -g @electron/asar"
JADEPACK_URL = "https://jade.run/jadepack"
JAPK_DOCS_URL = "https://jade.run/docs/api/japk"


def find_asar() -> Optional[str]:
    return shutil.which("asar")


def _run(cmd: List[str]) -> int:
    print("执行:", " ".join(cmd))
    return subprocess.call(cmd)


def pack_japk(src: str, output: str) -> int:
    asar = find_asar()
    if not asar:
        print("错误: 未找到 asar 命令（官方明文 JAPK 依赖 @electron/asar）")
        print("  1. 安装 Node.js LTS: https://nodejs.org")
        print(f"  2. {ASAR_INSTALL_HINT}")
        print(f"说明文档: {JAPK_DOCS_URL}")
        return 1

    src_path = Path(src)
    if not src_path.is_dir():
        print(f"错误: 前端目录不存在: {src_path}")
        return 1
    if not (src_path / "index.html").exists():
        print(f"警告: {src_path}/index.html 不存在（JadeView 加载 JAPK 时默认打开 index.html）")

    out_path = Path(output)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    code = _run([asar, "pack", str(src_path), str(out_path)])
    if code == 0:
        print()
        print(f"已生成明文 JAPK: {out_path.resolve()}")
        print("注意: 此包为 Electron ASAR 兼容明文包，适合开发/内部工具。")
        print(f"生产签名/混淆包请使用 JadePack: {JADEPACK_URL}")
    return code


def list_japk(japk_path: str) -> int:
    asar = find_asar()
    if not asar:
        print("错误: 未找到 asar 命令")
        print(f"  {ASAR_INSTALL_HINT}")
        return 1
    path = Path(japk_path)
    if not path.is_file():
        print(f"错误: 文件不存在: {path}")
        return 1
    return _run([asar, "list", str(path)])


def run_japk(args: argparse.Namespace) -> int:
    if args.list:
        return list_japk(args.list)

    from .project import load_project_meta, resolve_optional, resolve_output_name

    meta = load_project_meta(Path.cwd())
    src, src_from = resolve_optional(
        args.src,
        meta.frontend,
        meta.sources.get("frontend", "tool.jadeui.frontend"),
        default="web",
    )
    assert src is not None

    if args.output:
        output, output_from = args.output, "CLI"
    else:
        name, name_from = resolve_output_name(None, meta, "app")
        output, output_from = f"dist/{name}.japk", name_from

    if meta.pyproject:
        print(f"项目配置: {meta.pyproject}")
    print(f"前端目录: {src}  (来自 {src_from})")
    print(f"输出路径: {output}  (来自 {output_from})")
    return pack_japk(src, output)
