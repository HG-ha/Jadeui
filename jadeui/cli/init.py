"""Project scaffolding for ``jadeui init``."""

from __future__ import annotations

import argparse
import re
import shutil
from pathlib import Path
from typing import Dict, Optional

SCAFFOLDS_DIR = Path(__file__).resolve().parent.parent / "scaffolds"
FRONTENDS = ("html", "vue", "react")


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", name.strip()).strip("-").lower()
    return slug or "my-app"


def _prompt_frontend() -> str:
    print("选择前端栈:")
    print("  1) html   - 纯 HTML + JS（默认，开箱即用）")
    print("  2) vue    - Vue 3 + Vite")
    print("  3) react  - React + Vite")
    choice = input("请输入序号或名称 [1/html]: ").strip().lower()
    mapping = {
        "": "html",
        "1": "html",
        "html": "html",
        "2": "vue",
        "vue": "vue",
        "3": "react",
        "react": "react",
    }
    frontend = mapping.get(choice)
    if frontend is None:
        print(f"未知选项 {choice!r}，使用 html")
        return "html"
    return frontend


def _render(text: str, variables: Dict[str, str]) -> str:
    for key, value in variables.items():
        text = text.replace("{{" + key + "}}", value)
    return text


def _iter_scaffold_files(src: Path):
    """Yield all files under src, including dotfiles pathlib rglob('*') may skip."""
    for dirpath, dirnames, filenames in __import__("os").walk(src):
        # Skip common junk if present in templates
        dirnames[:] = [d for d in dirnames if d not in {".git", "node_modules", "__pycache__"}]
        base = Path(dirpath)
        for name in filenames:
            yield base / name


def _copy_scaffold(
    template: str,
    dest: Path,
    variables: Dict[str, str],
    force: bool,
) -> None:
    src = SCAFFOLDS_DIR / template
    if not src.is_dir():
        raise FileNotFoundError(f"脚手架不存在: {src}")

    for path in _iter_scaffold_files(src):
        rel = path.relative_to(src)
        target = dest / rel
        if target.exists() and not force:
            raise FileExistsError(f"已存在: {target}（使用 --force 覆盖）")
        target.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix in {".png", ".ico", ".jpg", ".jpeg", ".gif", ".webp"}:
            shutil.copy2(path, target)
            continue
        content = path.read_text(encoding="utf-8")
        target.write_text(_render(content, variables), encoding="utf-8")


def run_init(args: argparse.Namespace) -> int:
    name_arg = args.name or "."
    if name_arg == ".":
        dest = Path.cwd()
        app_name = dest.name
    else:
        dest = Path.cwd() / name_arg
        app_name = Path(name_arg).name

    frontend: Optional[str] = args.frontend
    if frontend is None:
        import sys

        if sys.stdin.isatty():
            frontend = _prompt_frontend()
        else:
            frontend = "html"

    if frontend not in FRONTENDS:
        print(f"错误: 不支持的前端栈 {frontend!r}，可选: {', '.join(FRONTENDS)}")
        return 1

    slug = _slugify(app_name)
    title = args.title or " ".join(app_name.replace("-", " ").replace("_", " ").split()).title()
    variables = {
        "APP_NAME": slug,
        "TITLE": title,
        "PACKAGE_NAME": slug.replace("-", "_"),
    }

    try:
        dest.mkdir(parents=True, exist_ok=True)
        _copy_scaffold(frontend, dest, variables, force=args.force)
    except (FileExistsError, FileNotFoundError) as exc:
        print(f"错误: {exc}")
        return 1

    print(f"已创建 JadeUI 项目: {dest}")
    print(f"  前端: {frontend}")
    print()
    if frontend == "html":
        print("下一步:")
        print(f"  cd {dest if name_arg != '.' else '.'}")
        print("  jadeui doctor")
        print("  jadeui run")
    else:
        print("下一步:")
        print(f"  cd {dest if name_arg != '.' else '.'}")
        print("  cd frontend && npm install && npm run build && cd ..")
        print("  jadeui doctor")
        print("  jadeui run")
    print()
    print("打包前端资源（明文 JAPK）: jadeui japk")
    print("打包宿主 exe（默认 Nuitka）: jadeui build")
    return 0
