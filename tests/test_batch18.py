# -*- coding: utf-8 -*-
"""批 18（R4-18 / R4-19 / R4-20）：版本一致性、发布清单、路径健康与文案脱敏。

覆盖：
- R4-18 tools/check_version.py：一致通过；js / html / schema / 版本记录 / 改动说明 不一致时退出码 1
- R4-20 paths_health：行星 path / 卫星路径 / entry 目标失效都能列出；id:"1" 无 path 只裸目录名不误报；
  只读不写盘；/api/state 本地带 pathsBad，remote 不下发
- R4-20 根目录本地文案脱敏：solar-system.js 不再含本机私有目录 / 旧内网 IP
- R4-19 发布检查清单文档存在且覆盖五项
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import ROOT, LauncherTestCase  # noqa: E402
from test_security import _TempServer  # noqa: E402

CHECK_SCRIPT = ROOT / "tools" / "check_version.py"


def _run_check(root: Path) -> tuple[int, str]:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        [sys.executable, str(CHECK_SCRIPT), "--root", str(root)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


class CheckVersionTest(LauncherTestCase):
    """R4-18：version 单一来源校验脚本（零依赖）。"""

    def _make_tree(self) -> Path:
        root = self.tmp / "repo"
        (root / "历史版本").mkdir(parents=True)
        (root / "评审和规划").mkdir(parents=True)
        (root / "launcher.py").write_text(
            '# -*- coding: utf-8 -*-\nAPP_VERSION = "0.1.5"\nAPP_BUILD = "Build-261227.20"\n'
            'SCHEMA = "solar-system/planets@0.5"\n',
            encoding="utf-8",
        )
        (root / "solar-system.js").write_text(
            "/* x */\nvar APP_VERSION = '0.1.5';\nvar APP_BUILD = 'Build-261227.20';\n",
            encoding="utf-8",
        )
        (root / "index.html").write_text(
            '<span id="a">v0.1.5 Build-261227.20</span>\n<span id="b">v0.1.5 Build-261227.20</span>\n',
            encoding="utf-8",
        )
        (root / "planets.example.json").write_text(
            json.dumps({"schema": "solar-system/planets@0.5"}, ensure_ascii=False),
            encoding="utf-8",
        )
        (root / "历史版本" / "版本记录.md").write_text(
            "| 版本 | 构建 | 说明 |\n|---|---|---|\n"
            "| v0.1.5 | Build-261227.19（累计第 19 次） | 旧 |\n"
            "| v0.1.5 | Build-261227.20（累计第 20 次；同 Build 补记） | 新 |\n",
            encoding="utf-8",
        )
        (root / "评审和规划" / "太阳系_批18批19改动说明_v0.1.5-build20_2026-12-27.md").write_text(
            "# 说明\n", encoding="utf-8"
        )
        return root

    def test_valid_tree_passes(self) -> None:
        root = self._make_tree()
        code, out = _run_check(root)
        self.assertEqual(code, 0, out)
        self.assertIn("版本一致性检查通过", out)
        self.assertNotIn("[FAIL]", out)

    def test_js_version_mismatch_fails(self) -> None:
        root = self._make_tree()
        js = root / "solar-system.js"
        js.write_text(js.read_text(encoding="utf-8").replace("Build-261227.20", "Build-261227.19"), encoding="utf-8")
        code, out = _run_check(root)
        self.assertEqual(code, 1, out)
        self.assertIn("[FAIL] solar-system.js 与 launcher.py 一致", out)

    def test_html_version_mismatch_fails(self) -> None:
        root = self._make_tree()
        html = root / "index.html"
        html.write_text(html.read_text(encoding="utf-8").replace("v0.1.5 Build-261227.20", "v0.1.4 Build-261227.18", 1), encoding="utf-8")
        code, out = _run_check(root)
        self.assertEqual(code, 1, out)
        self.assertIn("[FAIL] index.html 版本串一致", out)

    def test_schema_mismatch_fails(self) -> None:
        root = self._make_tree()
        (root / "planets.example.json").write_text('{"schema":"solar-system/planets@0.6"}', encoding="utf-8")
        code, out = _run_check(root)
        self.assertEqual(code, 1, out)
        self.assertIn("[FAIL] 配置 schema 一致", out)

    def test_version_record_latest_row_mismatch_fails(self) -> None:
        root = self._make_tree()
        rec = root / "历史版本" / "版本记录.md"
        rec.write_text(
            "| 版本 | 构建 | 说明 |\n|---|---|---|\n"
            "| v0.1.5 | Build-261227.19（累计第 19 次） | 旧 |\n"
            "| v0.1.5 | Build-261227.18（累计第 18 次） | 更旧 |\n",
            encoding="utf-8",
        )
        code, out = _run_check(root)
        self.assertEqual(code, 1, out)
        self.assertIn("[FAIL] 版本记录.md 最新行一致", out)

    def test_change_note_filename_mismatch_fails(self) -> None:
        root = self._make_tree()
        for f in (root / "评审和规划").glob("*.md"):
            f.unlink()
        (root / "评审和规划" / "太阳系_批17改动说明_v0.1.5-build19_2026-12-27.md").write_text("# x\n", encoding="utf-8")
        code, out = _run_check(root)
        self.assertEqual(code, 1, out)
        self.assertIn("[FAIL] 最新改动说明文件名一致", out)

    def test_public_repo_without_private_dirs_skips_notes(self) -> None:
        root = self._make_tree()
        (root / "历史版本" / "版本记录.md").unlink()
        for f in (root / "评审和规划").glob("*.md"):
            f.unlink()
        for d in ("历史版本", "评审和规划"):
            (root / d).rmdir()
        code, out = _run_check(root)
        self.assertEqual(code, 0, out)
        self.assertIn("[SKIP] 版本记录.md 最新行一致", out)
        self.assertIn("[SKIP] 最新改动说明文件名一致", out)

    def test_real_repo_passes(self) -> None:
        if not CHECK_SCRIPT.is_file():
            self.skipTest("当前目录没有 tools/check_version.py")
        code, out = _run_check(ROOT)
        self.assertEqual(code, 0, out)
        self.assertNotIn("[FAIL]", out)


class PathsHealthTest(LauncherTestCase):
    """R4-20：paths_health 只读检查 + /api/state 的 pathsBad[]。"""

    def _base_cfg(self) -> tuple[dict, Path]:
        good = self.tmp / "p-ok"
        (good / "target").mkdir(parents=True)
        (good / "sat").mkdir(parents=True)
        cfg = {
            "schema": "solar-system/planets@0.5",
            "root": str(self.tmp),
            "sun": {"dblclick": {"type": "none"}},
            "tiers": {"standard": {"size": 1.0, "color": "#7cc4ff"}},
            "planets": [
                {
                    "id": "ok-one",
                    "name": "正常行星",
                    "path": str(good),
                    "entry": {"type": "folder", "target": str(good / "target")},
                    "satellites": [{"id": "ok-sat", "name": "正常卫星", "path": str(good / "sat")}],
                },
                {
                    "id": "1",
                    "name": "1",
                    "entry": {"type": "folder", "target": "游戏"},
                    "satellites": [],
                },
            ],
        }
        return cfg, good

    def test_all_valid_returns_empty_and_does_not_write(self) -> None:
        cfg, _ = self._base_cfg()
        before = sorted(p.name for p in self.tmp.iterdir())
        items = self.mod.paths_health(cfg)
        self.assertEqual(items, [])
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), before)
        self.assertFalse(self.mod.USAGE_PATH.exists())

    def test_h5_id1_without_path_is_not_reported(self) -> None:
        # id:"1" 没有 path、只有裸目录名 entry.target → 不能误报
        cfg, _ = self._base_cfg()
        cfg["planets"].append({
            "id": "one-only",
            "name": "旧入口",
            "entry": {"type": "folder", "target": "某个裸目录名"},
            "satellites": [],
        })
        items = self.mod.paths_health(cfg)
        self.assertFalse([x for x in items if x["planetId"] in ("1", "one-only")])

    def test_missing_planet_path_satellite_and_entry_target(self) -> None:
        cfg, good = self._base_cfg()
        cfg["planets"].append({
            "id": "bad-path",
            "name": "坏路径",
            "path": str(self.tmp / "nope-dir"),
            "entry": {"type": "none"},
            "satellites": [],
        })
        cfg["planets"].append({
            "id": "bad-sat",
            "name": "坏卫星",
            "path": str(good),
            "entry": {"type": "none"},
            "satellites": [{"id": "sat-x", "name": "失联卫星", "path": str(self.tmp / "nope-sat")}],
        })
        cfg["planets"].append({
            "id": "bad-target",
            "name": "坏目标",
            "path": str(good),
            "entry": {"type": "folder", "target": str(self.tmp / "nope-target")},
            "satellites": [],
        })
        cfg["planets"].append({
            "id": "bad-cmd",
            "name": "坏命令",
            "entry": {"type": "cmd", "cmd": str(self.tmp / "nope.cmd")},
            "satellites": [],
        })
        cfg["planets"].append({
            "id": "path-like-target",
            "name": "裸路径目标",
            "entry": {"type": "folder", "target": "no/such/dir"},
            "satellites": [],
        })
        items = self.mod.paths_health(cfg)
        kinds = {(x["kind"], x["planetId"], x.get("satId", ""), x["field"]) for x in items}
        self.assertIn(("planet-path", "bad-path", "", "path"), kinds)
        self.assertIn(("satellite-path", "bad-sat", "sat-x", "satellites[].path"), kinds)
        self.assertIn(("entry-target", "bad-target", "", "entry.target"), kinds)
        self.assertIn(("entry-target", "bad-cmd", "", "entry.cmd"), kinds)
        self.assertIn(("entry-target", "path-like-target", "", "entry.target"), kinds)
        bad_sat = [x for x in items if x["kind"] == "satellite-path"][0]
        self.assertEqual(bad_sat["satName"], "失联卫星")
        self.assertEqual(bad_sat["planetName"], "坏卫星")
        self.assertTrue(all(x.get("message") for x in items))
        self.assertTrue(all("raw" in x for x in items))

    def test_state_exposes_paths_bad_locally_only(self) -> None:
        cfg, good = self._base_cfg()
        cfg["planets"].append({
            "id": "bad-sat",
            "name": "坏卫星",
            "path": str(good),
            "entry": {"type": "none"},
            "satellites": [{"id": "sat-x", "name": "失联卫星", "path": str(self.tmp / "nope-sat")}],
        })
        self.write_config(cfg)
        with _TempServer(self.mod, "local") as server:
            code, data = server.request("GET", "/api/state")
            self.assertEqual(code, 200)
            self.assertIn("pathsBad", data)
            self.assertEqual(len(data["pathsBad"]), 1)
            self.assertEqual(data["pathsBad"][0]["kind"], "satellite-path")
            self.assertNotIn("pathsBad", json.dumps(self.mod.paths_health(cfg)), "健康检查应为只读")
        with _TempServer(self.mod, "remote") as server:
            code, data = server.request("GET", "/api/state")
            self.assertEqual(code, 200)
            self.assertNotIn("pathsBad", data)
        # 检查过程不写盘：配置与备份目录原样
        self.assertFalse(self.mod.BACKUP_DIR.exists())
        self.assertEqual(json.loads(self.mod.CONFIG_PATH.read_text(encoding="utf-8"))["planets"][-1]["id"], "bad-sat")


class SanitizeLocalTextTest(LauncherTestCase):
    """R4-20：根目录 4 处本地文案脱敏（3 处本机目录 + 1 处旧内网 IP）。"""

    def test_js_has_no_local_paths_or_intranet_ip(self) -> None:
        js = (ROOT / "solar-system.js").read_text(encoding="utf-8")
        tag = "YL" + "J"
        local_path = "E:" + "\\\\" + tag
        old_ip = "192.168." + "6" + ".180"
        self.assertNotIn(local_path, js)
        self.assertNotIn(old_ip, js)
        self.assertNotIn(tag, js)
        self.assertIn("D:\\\\Projects\\\\…（只绑已有目录）", js)
        self.assertIn("192.168.1.20:8799 打开太阳系 → 某个中枢", js)
        self.assertIn("路径基准是配置里的 root", js)
        self.assertIn("相对 root（如 D:\\\\Projects）或绝对路径", js)

    def test_checklist_doc_exists(self) -> None:
        doc = ROOT / "评审和规划" / "太阳系_发布检查清单_2026-12-27.md"
        if not doc.is_file():
            self.skipTest("评审和规划/ 不在当前目录（发布副本）")
        text = doc.read_text(encoding="utf-8")
        for kw in ("SPDX", "干净环境", "敏感", "初始化配置.cmd", "check_version.py"):
            self.assertIn(kw, text)


class InitCmdEncodingTest(LauncherTestCase):
    """R4-19：初始化配置.cmd 为 UTF-8 无 BOM + chcp 65001（发布副本里有才测）。"""

    def test_init_cmd_encoding(self) -> None:
        hub_cmd = ROOT.parent / "solar-system-hub" / "初始化配置.cmd"
        if not hub_cmd.is_file():
            self.skipTest("发布副本不在旁边")
        raw = hub_cmd.read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"), "不应带 UTF-8 BOM")
        text = raw.decode("utf-8")   # 必须能按 UTF-8 解码
        self.assertIn("chcp 65001", text)
        self.assertIn("SPDX-License-Identifier: MIT", text)
        # GBK 解码会失败或出现乱码 → 确认不是旧 GBK 字节
        try:
            gbk_text = raw.decode("gbk")
        except UnicodeDecodeError:
            gbk_text = ""
        self.assertNotIn("初始化", gbk_text, "旧 GBK 编码应已移除")


if __name__ == "__main__":
    unittest.main()
