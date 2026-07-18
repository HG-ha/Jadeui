"""Resolve JadeUI project metadata from pyproject.toml."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional, Tuple


@dataclass
class ProjectMeta:
    """Resolved project fields (may be partially empty)."""

    root: Optional[Path] = None
    pyproject: Optional[Path] = None
    name: Optional[str] = None
    version: Optional[str] = None
    entry: Optional[str] = None
    output: Optional[str] = None
    icon: Optional[str] = None
    frontend: Optional[str] = None
    packager: Optional[str] = None
    sources: Dict[str, str] = field(default_factory=dict)


def sanitize_output_name(name: str) -> str:
    """Make a value safe as an executable basename (keep letters/digits/._-)."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "-", name.strip())
    cleaned = cleaned.strip(" .")
    return cleaned or "app"


def find_pyproject(start: Optional[Path] = None, *, max_up: int = 4) -> Optional[Path]:
    """Walk upward from *start* (default cwd) looking for pyproject.toml."""
    cur = (start or Path.cwd()).resolve()
    if cur.is_file():
        cur = cur.parent
    for _ in range(max_up + 1):
        candidate = cur / "pyproject.toml"
        if candidate.is_file():
            return candidate
        if cur.parent == cur:
            break
        cur = cur.parent
    return None


def _load_toml(path: Path) -> Dict[str, Any]:
    raw = path.read_text(encoding="utf-8")
    try:
        import tomllib  # Python 3.11+

        return tomllib.loads(raw)
    except ImportError:
        pass
    try:
        import tomli  # type: ignore

        return tomli.loads(raw)
    except ImportError:
        pass
    return _parse_toml_fallback(raw)


def _parse_toml_fallback(text: str) -> Dict[str, Any]:
    """Minimal extractor for [project] and [tool.jadeui] string keys."""
    data: Dict[str, Any] = {"project": {}, "tool": {"jadeui": {}}}
    section: Optional[str] = None
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        sec = re.match(r"^\[([^\]]+)\]\s*$", stripped)
        if sec:
            section = sec.group(1).strip()
            continue
        if section not in ("project", "tool.jadeui"):
            continue
        m = re.match(
            r'^([A-Za-z0-9_-]+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\')\s*$',
            stripped,
        )
        if not m:
            continue
        key = m.group(1)
        value = m.group(2) if m.group(2) is not None else m.group(3)
        if section == "project":
            data["project"][key] = value
        else:
            data["tool"]["jadeui"][key] = value
    return data


def load_project_meta(start: Optional[Path] = None) -> ProjectMeta:
    start_dir = (start or Path.cwd()).resolve()
    if start_dir.is_file():
        start_dir = start_dir.parent

    path = find_pyproject(start_dir)
    meta = ProjectMeta()
    if path is None:
        return meta

    try:
        data = _load_toml(path)
    except Exception as exc:
        print(f"警告: 无法解析 {path}: {exc}")
        return meta

    tool = data.get("tool") or {}
    jadeui = {}
    if isinstance(tool, dict):
        raw = tool.get("jadeui")
        if isinstance(raw, dict):
            jadeui = raw

    # 仅当 pyproject 就在起始目录时，才允许只用 [project].name；
    # 祖先目录里没有 [tool.jadeui] 的 pyproject（如 SDK 仓库根）不继承，
    # 避免 examples/* 在仓库内被打成 jadeui.exe。
    is_local = path.parent.resolve() == start_dir
    if not jadeui and not is_local:
        return meta

    meta.pyproject = path
    meta.root = path.parent

    project = data.get("project") or {}
    if isinstance(project, dict):
        name = project.get("name")
        version = project.get("version")
        if isinstance(name, str) and name.strip():
            meta.name = name.strip()
            meta.sources["name"] = "project.name"
        if isinstance(version, str) and version.strip():
            meta.version = version.strip()
            meta.sources["version"] = "project.version"

    for key in ("entry", "output", "name", "icon", "frontend", "packager"):
        value = jadeui.get(key)
        if not isinstance(value, str) or not value.strip():
            continue
        value = value.strip()
        if key == "name":
            # tool.jadeui.name aliases output preference before project.name
            meta.output = meta.output or value
            meta.sources.setdefault("output", "tool.jadeui.name")
            continue
        if key == "output":
            meta.output = value
            meta.sources["output"] = "tool.jadeui.output"
            continue
        setattr(meta, key, value)
        meta.sources[key] = f"tool.jadeui.{key}"

    return meta


def resolve_output_name(
    cli_output: Optional[str],
    meta: ProjectMeta,
    source_stem: str,
) -> Tuple[str, str]:
    """Return (output_name, source_label)."""
    if cli_output:
        return sanitize_output_name(cli_output), "-o/--output"
    if meta.output:
        src = meta.sources.get("output", "tool.jadeui.output")
        return sanitize_output_name(meta.output), src
    if meta.name:
        return sanitize_output_name(meta.name), meta.sources.get("name", "project.name")
    return sanitize_output_name(source_stem), "source stem"


def resolve_entry(
    cli_script: Optional[str], meta: ProjectMeta, default: str = "app.py"
) -> Tuple[str, str]:
    if cli_script:
        return cli_script, "CLI"
    if meta.entry:
        return meta.entry, meta.sources.get("entry", "tool.jadeui.entry")
    return default, "default"


def resolve_optional(
    cli_value: Optional[str],
    meta_value: Optional[str],
    meta_source: str,
    default: Optional[str] = None,
) -> Tuple[Optional[str], str]:
    if cli_value is not None:
        return cli_value, "CLI"
    if meta_value:
        return meta_value, meta_source
    return default, "default"
