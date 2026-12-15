#!/usr/bin/env python
"""
Build JadeUI wheel packages

This script builds platform-specific wheel packages containing the DLL.

Usage:
    python scripts/build_wheels.py

Build process:
    1. Auto-download DLL from GitHub releases
    2. Build platform-specific wheel packages
    3. Build source distribution

Output:
    dist/
    ├── jadeui-x.x.x-py3-none-win_amd64.whl  (64-bit Windows)
    ├── jadeui-x.x.x-py3-none-win_arm64.whl (ARM64 Windows)
    └── jadeui-x.x.x.tar.gz                   (source)
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Tuple

# Project root directory
ROOT_DIR = Path(__file__).parent.parent
JADEUI_DIR = ROOT_DIR / "jadeui"
DLL_DIR = JADEUI_DIR / "dll"
DIST_DIR = ROOT_DIR / "dist"

# Allow importing local package metadata / download helpers
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from jadeui.downloader import (  # noqa: E402
    DLL_API_VERSION,
    DLL_BUILD,
    GITHUB_REPO,
    get_asset_name,
    get_dist_dir_name,
    get_dll_filename,
    get_download_url,
    get_latest_build,
)


def get_dll_version_and_build() -> Tuple[str, str]:
    """Read adapted DLL API version and preferred build from downloader."""
    version = DLL_API_VERSION
    try:
        build = get_latest_build(version, "x64", "win")
    except Exception:
        build = DLL_BUILD
    return version, build


def download_dll(arch: str, version: str, build: str) -> bool:
    """Download DLL from GitHub for one architecture."""
    asset_name = get_asset_name(version, arch, build, "win")
    url = get_download_url(version, arch, build, "win")
    target_dir = ROOT_DIR / get_dist_dir_name(arch, version, build, "win")
    dll_name = get_dll_filename(arch, "win")

    print(f"[*] Downloading {arch} DLL (v{version}.{build})...")
    print(f"    URL: {url}")

    try:
        with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp_file:
            tmp_path = Path(tmp_file.name)

            request = urllib.request.Request(url, headers={"User-Agent": f"jadeui-build/{version}"})

            with urllib.request.urlopen(request, timeout=60) as response:
                total_size = int(response.headers.get("Content-Length", 0))
                downloaded = 0
                chunk_size = 8192

                while True:
                    chunk = response.read(chunk_size)
                    if not chunk:
                        break
                    tmp_file.write(chunk)
                    downloaded += len(chunk)

                    if total_size > 0:
                        percent = (downloaded / total_size) * 100
                        bar = "#" * int(percent // 5) + "-" * (20 - int(percent // 5))
                        print(f"\r    [{bar}] {percent:.1f}%", end="", flush=True)

                print()

        temp_extract = ROOT_DIR / f"temp_extract_{arch}"
        print("[*] Extracting...")

        if temp_extract.exists():
            shutil.rmtree(temp_extract)

        with zipfile.ZipFile(tmp_path, "r") as zip_ref:
            zip_ref.extractall(temp_extract)

        tmp_path.unlink()

        dll_file = None
        for path in temp_extract.rglob(dll_name):
            dll_file = path
            break

        if not dll_file:
            # Fallback: any JadeView_*.dll
            for path in temp_extract.rglob("JadeView_*.dll"):
                dll_file = path
                break

        if not dll_file:
            print(f"[ERROR] DLL not found in archive: {dll_name}")
            shutil.rmtree(temp_extract)
            return False

        source_dir = dll_file.parent
        if target_dir.exists():
            shutil.rmtree(target_dir)
        target_dir.mkdir(parents=True, exist_ok=True)

        for item in source_dir.iterdir():
            if item.is_file():
                shutil.copy2(item, target_dir / item.name)
            elif item.is_dir():
                shutil.copytree(item, target_dir / item.name)

        shutil.rmtree(temp_extract)

        print(f"[OK] {arch} DLL downloaded to {target_dir}")
        return True

    except urllib.error.HTTPError as e:
        print(f"\n[ERROR] Download failed: HTTP {e.code} - {e.reason}")
        print(f"    Asset: {asset_name}")
        return False
    except urllib.error.URLError as e:
        print(f"\n[ERROR] Network error: {e.reason}")
        return False
    except Exception as e:
        print(f"\n[ERROR] Download failed: {e}")
        return False


def get_arch_config(version: str, build: str) -> dict:
    """Get architecture config with version/build."""
    return {
        "x64": {
            "src_dir": get_dist_dir_name("x64", version, build, "win"),
            "wheel_tag": "win_amd64",
            "dll_name": get_dll_filename("x64", "win"),
        },
        "x86": {
            "src_dir": get_dist_dir_name("x86", version, build, "win"),
            "wheel_tag": "win32",
            "dll_name": get_dll_filename("x86", "win"),
        },
        "arm64": {
            "src_dir": get_dist_dir_name("arm64", version, build, "win"),
            "wheel_tag": "win_arm64",
            "dll_name": get_dll_filename("arm64", "win"),
        },
    }


def clean():
    """Clean build directories"""
    print("[*] Cleaning build directories...")

    if DLL_DIR.exists():
        shutil.rmtree(DLL_DIR)

    if DIST_DIR.exists():
        shutil.rmtree(DIST_DIR)

    build_dir = ROOT_DIR / "build"
    if build_dir.exists():
        shutil.rmtree(build_dir)

    for p in ROOT_DIR.glob("*.egg-info"):
        shutil.rmtree(p)


def prepare_dll(arch: str, version: str, build: str) -> bool:
    """Copy downloaded DLL tree into jadeui/dll for wheel packaging."""
    config = get_arch_config(version, build)[arch]
    src_dir = ROOT_DIR / config["src_dir"]

    if not src_dir.exists():
        print(f"[WARN] Not found: {src_dir}")
        return False

    target_dir = DLL_DIR / config["src_dir"]
    target_dir.mkdir(parents=True, exist_ok=True)

    for src_file in src_dir.iterdir():
        dst_file = target_dir / src_file.name
        if src_file.is_file():
            shutil.copy2(src_file, dst_file)
            print(f"       Copied: {src_file.name}")

    dll_path = target_dir / config["dll_name"]
    if not dll_path.exists():
        print(f"[ERROR] DLL not found: {dll_path}")
        return False

    print(f"[OK] {arch} DLL prepared")
    return True


def build_wheel(arch: str, version: str, build: str) -> bool:
    """Build wheel for specific architecture."""
    config = get_arch_config(version, build)[arch]

    print(f"\n[*] Building {arch} wheel...")

    if DLL_DIR.exists():
        shutil.rmtree(DLL_DIR)

    if not prepare_dll(arch, version, build):
        return False

    try:
        result = subprocess.run(
            [sys.executable, "-m", "build", "--wheel"],
            cwd=ROOT_DIR,
            capture_output=True,
            text=True,
        )

        if result.returncode != 0:
            print("[ERROR] Build failed:")
            print(result.stderr or result.stdout)
            return False

    except FileNotFoundError:
        print("[ERROR] Please install build first: pip install build")
        return False

    wheels = list(DIST_DIR.glob("jadeui-*-any.whl"))
    if len(wheels) != 1:
        print(f"[ERROR] Expected one untagged wheel, found {len(wheels)}")
        return False

    # Update the filename, WHEEL metadata and RECORD together.
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "wheel",
            "tags",
            "--remove",
            "--platform-tag",
            config["wheel_tag"],
            str(wheels[0]),
        ],
        cwd=ROOT_DIR,
    )
    return result.returncode == 0


def build_sdist() -> bool:
    """Build source distribution"""
    print("\n[*] Building source distribution...")

    if DLL_DIR.exists():
        shutil.rmtree(DLL_DIR)

    try:
        result = subprocess.run(
            [sys.executable, "-m", "build", "--sdist"],
            cwd=ROOT_DIR,
            capture_output=True,
            text=True,
        )

        if result.returncode != 0:
            print("[ERROR] Build failed:")
            print(result.stderr or result.stdout)
            return False

        print("[OK] Source distribution built")
        return True

    except FileNotFoundError:
        print("[ERROR] Please install build first: pip install build")
        return False


def main():
    """Main function"""
    print("=" * 50)
    print("JadeUI Wheel Build Tool")
    print("=" * 50)

    try:
        dll_version, dll_build = get_dll_version_and_build()
        print(f"\nDLL Version: v{dll_version}.{dll_build}")
    except Exception as e:
        print(f"\n[ERROR] {e}")
        return 1

    clean()

    BUILD_ARCHS = ["x64", "arm64"]  # Add "x86" if 32-bit support needed

    arch_config = get_arch_config(dll_version, dll_build)
    arch_status = {}

    for arch in BUILD_ARCHS:
        has_dll = (ROOT_DIR / arch_config[arch]["src_dir"]).exists()
        if not has_dll:
            print(f"\n{arch} DLL not found, downloading...")
            has_dll = download_dll(arch, dll_version, dll_build)
        arch_status[arch] = has_dll

    if not all(arch_status.values()):
        print("\n[ERROR] Missing DLL for a required release architecture!")
        print(f"\nPlease download DLL manually (v{dll_version}.{dll_build}):")
        print(f"  1. Visit https://github.com/{GITHUB_REPO}/releases/tag/v{dll_version}")
        for arch in BUILD_ARCHS:
            print(f"  2. Download {get_asset_name(dll_version, arch, dll_build, 'win')}")
        print("  3. Extract to project root directory")
        return 1

    print("\nAvailable DLLs:")
    for arch in BUILD_ARCHS:
        if arch_status.get(arch, False):
            print(f"  [OK] {arch} ({arch_config[arch]['src_dir']})")
        else:
            print(f"  [--] {arch} not found")

    DIST_DIR.mkdir(exist_ok=True)

    success = True

    for arch in BUILD_ARCHS:
        if arch_status.get(arch, False):
            if not build_wheel(arch, dll_version, dll_build):
                success = False

    if not build_sdist():
        success = False

    if DLL_DIR.exists():
        shutil.rmtree(DLL_DIR)

    print("\n" + "=" * 50)
    if success:
        print("[SUCCESS] Build completed!")
        print(f"\nOutput directory: {DIST_DIR}")
        for f in sorted(DIST_DIR.iterdir()):
            size_mb = f.stat().st_size / 1024 / 1024
            print(f"  - {f.name} ({size_mb:.1f} MB)")

        print("\nUpload to PyPI:")
        print("  twine upload dist/*")

        print("\nUpload to TestPyPI:")
        print("  twine upload --repository testpypi dist/*")
    else:
        print("[FAILED] Build failed, please check error messages")
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
