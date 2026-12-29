#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
"""太阳系版本一致性检查（R4-18，零依赖；本地与 CI 都跑）。

比对：
  launcher.py 的 APP_VERSION / APP_BUILD
  ↔ solar-system.js 的 APP_VERSION / APP_BUILD
  ↔ index.html 的版本串（v<版本> Build-<…>）
  ↔ planets.example.json（缺失时退回 planets.json）的 schema ↔ launcher.py 里的 schema 字面量
  ↔ 历史版本/版本记录.md 最新一行（构建号最大的一行）
  ↔ 评审和规划/ 下最新改动说明文件名（v<版本>-build<累计次数>）

不一致就打印期望 / 实际并退出码 1；全部一致退出码 0。

用法：python tools/check_version.py [--root <项目根目录>]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

BUILD_RE = re.compile(r"Build-(\d{6})\.(\d+)")
NOTE_RE = re.compile(r"v(\d+\.\d+\.\d+)-build(\d+)")
SCHEMA_RE = re.compile(r"solar-system/planets@[0-9A-Za-z.]+")


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _py_const(text: str, name: str) -> str:
    m = re.search(r"^" + re.escape(name) + r"\s*=\s*[\"']([^\"']+)[\"']", text, re.M)
    return m.group(1) if m else ""


def _js_const(text: str, name: str) -> str:
    m = re.search(r"\bvar\s+" + re.escape(name) + r"\s*=\s*['\"]([^'\"]+)['\"]", text)
    return m.group(1) if m else ""


def _latest_version_record(text: str) -> tuple[str, str, int]:
    """返回表格里（构建累计次数最大，同号取靠后行）那一行的 (版本, Build-日期.次数, 累计次数)。"""
    best = ("", "", -1, -1)
    for idx, line in enumerate(text.splitlines()):
        if not line.strip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 3:
            continue
        ver_m = re.search(r"v(\d+\.\d+\.\d+)", cells[0])
        build_m = BUILD_RE.search(cells[1])
        if not ver_m or not build_m:
            continue
        cum = int(build_m.group(2))
        key = (cum, idx)
        if key > (best[2], best[3]):
            best = ("v" + ver_m.group(1), build_m.group(0), cum, idx)
    return best[0], best[1], best[2]


def _latest_change_note(folder: Path) -> tuple[str, int, str]:
    """评审和规划/ 里构建累计次数最大的改动说明：返回 (版本, 累计次数, 文件名)。"""
    best = ("", -1, "")
    if not folder.is_dir():
        return best
    for f in folder.glob("*改动说明*v*-build*.md"):
        m = NOTE_RE.search(f.name)
        if not m:
            continue
        ver, build_no = "v" + m.group(1), int(m.group(2))
        if build_no > best[1]:
            best = (ver, build_no, f.name)
    return best


def check(root: Path) -> list[tuple[str, str, str]]:
    """返回 [(检查项, 状态 OK/FAIL/SKIP, 说明)]。"""
    results: list[tuple[str, str, str]] = []

    def add(label: str, ok: bool, detail: str) -> None:
        results.append((label, "OK" if ok else "FAIL", detail))

    def skip(label: str, detail: str) -> None:
        results.append((label, "SKIP", detail))

    launcher_path = root / "launcher.py"
    js_path = root / "solar-system.js"
    html_path = root / "index.html"
    launcher = _read_text(launcher_path) if launcher_path.is_file() else ""
    js = _read_text(js_path) if js_path.is_file() else ""
    html = _read_text(html_path) if html_path.is_file() else ""

    py_ver, py_build = _py_const(launcher, "APP_VERSION"), _py_const(launcher, "APP_BUILD")
    expected_build_m = BUILD_RE.fullmatch(py_build)
    add(
        "launcher.py 常量",
        bool(py_ver and expected_build_m),
        f"APP_VERSION={py_ver or '（缺）'} / APP_BUILD={py_build or '（缺）'}",
    )

    js_ver, js_build = _js_const(js, "APP_VERSION"), _js_const(js, "APP_BUILD")
    add(
        "solar-system.js 与 launcher.py 一致",
        bool(js_ver and js_build) and js_ver == py_ver and js_build == py_build,
        f"js: v{js_ver or '（缺）'} {js_build or '（缺）'} ↔ py: v{py_ver or '（缺）'} {py_build or '（缺）'}",
    )

    labels = re.findall(r"v\d+\.\d+\.\d+\s+Build-\d{6}\.\d+", html)
    want_label = f"v{py_ver} {py_build}"
    bad_labels = sorted({x for x in labels if x != want_label})
    add(
        "index.html 版本串一致",
        bool(labels) and not bad_labels,
        f"共 {len(labels)} 处版本串" + (f"，不一致：{bad_labels}" if bad_labels else f"，均为 {want_label}"),
    )

    cfg_path = root / "planets.example.json"
    if not cfg_path.is_file():
        cfg_path = root / "planets.json"
    schema = ""
    if cfg_path.is_file():
        try:
            data = json.loads(_read_text(cfg_path))
            schema = str(data.get("schema") or "") if isinstance(data, dict) else ""
        except (ValueError, UnicodeDecodeError):
            schema = ""
    py_schemas = sorted(set(SCHEMA_RE.findall(launcher)))
    schema_ok = bool(schema) and bool(py_schemas) and all(s == schema for s in py_schemas)
    add(
        "配置 schema 一致",
        schema_ok,
        f"{cfg_path.name}: {schema or '（缺）'} ↔ launcher.py: {', '.join(py_schemas) or '（缺）'}",
    )

    record_path = root / "历史版本" / "版本记录.md"
    want_cum = int(expected_build_m.group(2)) if expected_build_m else -1
    if record_path.is_file():
        rec_ver, rec_build, _rec_cum = _latest_version_record(_read_text(record_path))
        add(
            "版本记录.md 最新行一致",
            bool(rec_ver) and rec_ver == f"v{py_ver}" and rec_build == py_build,
            f"最新行: {rec_ver or '（缺）'} {rec_build or '（缺）'} ↔ {want_label}",
        )
    else:
        skip("版本记录.md 最新行一致", "跳过：历史版本/版本记录.md 不在当前目录（发布副本 / CI 里只检查代码内版本串）")

    notes_dir = root / "评审和规划"
    if notes_dir.is_dir():
        note_ver, note_cum, note_name = _latest_change_note(notes_dir)
        note_ok = bool(note_name) and note_ver == f"v{py_ver}" and note_cum == want_cum
        add(
            "最新改动说明文件名一致",
            note_ok,
            f"{note_name or '（缺）'}" + (f" → {note_ver} build{note_cum}" if note_name else "") + f" ↔ {want_label}（build{want_cum}）",
        )
    else:
        skip("最新改动说明文件名一致", "跳过：评审和规划/ 不在当前目录（发布副本 / CI 里只检查代码内版本串）")

    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="太阳系版本一致性检查（零依赖）")
    parser.add_argument("--root", default="", help="项目根目录（默认取本脚本上一级目录）")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parent.parent

    try:
        results = check(root)
    except OSError as exc:
        print(f"读取文件失败：{exc}", file=sys.stderr)
        return 1

    failed = 0
    for label, mark, detail in results:
        print(f"[{mark}] {label}：{detail}")
        if mark == "FAIL":
            failed += 1
    if failed:
        print(f"版本一致性检查未通过：{failed} 项不一致（根目录：{root}）", file=sys.stderr)
        return 1
    print(f"版本一致性检查通过（根目录：{root}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
