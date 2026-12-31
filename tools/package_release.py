#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
"""太阳系发行包打包（批 21 R4-30，零依赖）：生成便携 ZIP + SHA-256 校验文件。

Release 固定项（只打白名单，不碰本机私有数据）：
  launcher.py / index.html / solar-system.css / solar-system.js
  启动-太阳系.cmd / 初始化配置.cmd / README.md / LICENSE
  planets.example.json / CONTRIBUTING.md / SECURITY.md / CHANGELOG.md
  tools/check_version.py / tools/package_release.py / docs/*（存在才打，docs/demo.gif 不入包）

绝不入包：planets.json、_backups/、presets/、tex/、recent-opens.json、open-metrics.json、
          usage-events.json、demo/、tests/、.git/、dist/、docs/demo.gif

用法：
  python tools/package_release.py                 # 产物写到 <项目根>/dist/
  python tools/package_release.py --out D:\\out   # 自定义输出目录
  python tools/package_release.py --root <目录>   # 指定项目根（默认本脚本上一级）
产物：<out>/solar-system-v<version>.zip 与 <out>/solar-system-v<version>.zip.sha256
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
import zipfile
from datetime import datetime
from pathlib import Path

REQUIRED_FILES = (
    "launcher.py",
    "index.html",
    "solar-system.css",
    "solar-system.js",
    "启动-太阳系.cmd",
    "初始化配置.cmd",
    "README.md",
    "LICENSE",
    "planets.example.json",
)
OPTIONAL_FILES = (
    "CONTRIBUTING.md",
    "SECURITY.md",
    "CHANGELOG.md",
    "tools/check_version.py",
    "tools/package_release.py",
)
OPTIONAL_DIRS = ("docs",)
EXCLUDE_NAMES = {"planets.json", "recent-opens.json", "open-metrics.json", "usage-events.json"}
EXCLUDE_RELPATHS = {"docs/demo.gif"}   # 批 22 B4 旁注：README 演示动图不进便携包（与发布副本一致）
EXCLUDE_SUFFIXES = (".pyc", ".pyo", ".tmp", ".lock")


def read_version(root: Path) -> str:
    text = (root / "launcher.py").read_text(encoding="utf-8")
    m = re.search(r"^APP_VERSION\s*=\s*[\"']([^\"']+)[\"']", text, re.M)
    if not m:
        raise ValueError("launcher.py 里找不到 APP_VERSION")
    return m.group(1)


def collect_files(root: Path) -> tuple[list[Path], list[str]]:
    """返回 (要打包的绝对路径列表, 缺失的必需文件列表)。"""
    files: list[Path] = []
    missing: list[str] = []
    for rel in REQUIRED_FILES:
        p = root / rel
        if p.is_file():
            files.append(p)
        else:
            missing.append(rel)
    for rel in OPTIONAL_FILES:
        p = root / rel
        if p.is_file():
            files.append(p)
    for d in OPTIONAL_DIRS:
        folder = root / d
        if not folder.is_dir():
            continue
        for p in sorted(folder.rglob("*")):
            if not p.is_file():
                continue
            if p.name in EXCLUDE_NAMES or p.name.endswith(EXCLUDE_SUFFIXES):
                continue
            if p.relative_to(root).as_posix() in EXCLUDE_RELPATHS:
                continue
            if p.parent.name == "__pycache__":
                continue
            files.append(p)
    return files, missing


def build_zip(root: Path, out_dir: Path, version: str) -> tuple[Path, Path, list[str]]:
    files, missing = collect_files(root)
    if missing:
        raise FileNotFoundError("缺少必需文件：" + "、".join(missing))
    out_dir.mkdir(parents=True, exist_ok=True)
    zip_path = out_dir / f"solar-system-v{version}.zip"
    top = f"solar-system-v{version}"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in files:
            rel = p.relative_to(root).as_posix()
            info = zipfile.ZipInfo(f"{top}/{rel}", date_time=datetime.now().timetuple()[:6])
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, p.read_bytes())
    digest = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    sha_path = out_dir / (zip_path.name + ".sha256")
    sha_path.write_text(f"{digest}  {zip_path.name}\n", encoding="utf-8")
    return zip_path, sha_path, [p.relative_to(root).as_posix() for p in files]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="太阳系发行包打包（零依赖）")
    parser.add_argument("--root", default="", help="项目根目录（默认本脚本上一级目录）")
    parser.add_argument("--out", default="", help="输出目录（默认 <项目根>/dist）")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parent.parent
    out_dir = Path(args.out).resolve() if args.out else root / "dist"
    try:
        version = read_version(root)
        zip_path, sha_path, names = build_zip(root, out_dir, version)
    except (OSError, ValueError) as exc:
        print(f"打包失败：{exc}", file=sys.stderr)
        return 1
    digest = sha_path.read_text(encoding="utf-8").split()[0]
    print(f"已生成：{zip_path}（{zip_path.stat().st_size} 字节，{len(names)} 个文件）")
    for name in names:
        print(f"  - {name}")
    print(f"SHA-256：{digest}（写入 {sha_path.name}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
