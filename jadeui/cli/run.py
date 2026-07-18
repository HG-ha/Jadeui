"""Run the current JadeUI project entry script."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path


def run_app(args: argparse.Namespace) -> int:
    from .project import load_project_meta, resolve_entry

    meta = load_project_meta(Path.cwd())
    script_name, script_from = resolve_entry(args.script, meta, default="app.py")
    script = Path(script_name)
    if not script.is_file():
        print(f"错误: 入口脚本不存在: {script}")
        print("提示: 先执行 jadeui init，或指定脚本: jadeui run path/to/app.py")
        if meta.pyproject:
            print(f"已读取项目配置: {meta.pyproject}")
        return 1

    env = os.environ.copy()
    if args.hot_reload:
        env["JADEUI_HOT_RELOAD"] = "1"
        print("已设置 JADEUI_HOT_RELOAD=1（应用需自行读取该环境变量启用热重载）")

    print(f"入口脚本: {script}  (来自 {script_from})")
    print(f"运行: {sys.executable} {script}")
    return subprocess.call([sys.executable, str(script)], env=env, cwd=str(script.parent))
