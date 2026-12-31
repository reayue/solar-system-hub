# -*- coding: utf-8 -*-
"""批 20（R4-23…R4-28）+ 批 21（R4-29 / R4-30）：新手闭环 + 开源协作设施。

覆盖：
- R4-28：--data-dir / --config 解耦数据位置；root 相对路径固定相对 BASE，不随 CWD 漂移
- R4-23：首次启动 config init（example / folder 两种来源；已存在 409 不覆盖；示例占位目录自动建）
- R4-24：pick-dir / pick-file / path-check（本机 only；remote 403；非 JSON 415；无 tkinter 回退提示）
- R4-26：healthUrl 白名单校验、runtime_for 探活（端口在线才探；HEAD 405 回退 GET；无 healthUrl 形状不变）
- 前端静态检查：欢迎向导、选择按钮 / 路径校验 / 模板、搜索加权 / 最近常用排序 / 重复路径、healthUrl 字段与文案
- 批 21：协作文档 + Issue/PR 模板 + 打包脚本（便携 ZIP + SHA-256）
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sys
import tempfile
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import ROOT, LauncherTestCase  # noqa: E402
from test_security import _TempServer  # noqa: E402


def _json_headers() -> dict:
    return {"Content-Type": "application/json"}


class DataPathsTest(LauncherTestCase):
    """R4-28：--data-dir / --config 解耦数据位置 + root 相对路径固定 BASE。"""

    def test_data_dir_moves_all_runtime_paths(self) -> None:
        d = self.tmp / "solar-data"
        self.mod.apply_data_paths("", str(d))
        dd = d.resolve()
        self.assertTrue(d.exists(), "--data-dir 目录应自动建好")
        self.assertEqual(self.mod.CONFIG_PATH, dd / "planets.json")
        self.assertEqual(self.mod.BACKUP_DIR, dd / "_backups")
        self.assertEqual(self.mod.PRESETS_DIR, dd / "presets")
        self.assertEqual(self.mod.TEX_DIR, dd / "tex")
        self.assertEqual(self.mod.LOCK_PATH, dd / ".solar.lock")
        self.assertEqual(self.mod.RECENT_PATH, dd / "recent-opens.json")
        self.assertEqual(self.mod.METRICS_PATH, dd / "open-metrics.json")
        self.assertEqual(self.mod.USAGE_PATH, dd / "usage-events.json")

    def test_config_override_wins_over_data_dir(self) -> None:
        d = self.tmp / "solar-data"
        cfgp = self.tmp / "elsewhere" / "custom.json"
        self.mod.apply_data_paths(str(cfgp), str(d))
        self.assertEqual(self.mod.CONFIG_PATH, cfgp.resolve())
        self.assertEqual(self.mod.BACKUP_DIR, d.resolve() / "_backups")

    def test_relative_root_does_not_drift_with_cwd(self) -> None:
        other = self.tmp / "elsewhere"
        other.mkdir()
        (self.tmp / "sub").mkdir()
        (self.tmp / "sub" / "x").mkdir()
        old = os.getcwd()
        self.addCleanup(os.chdir, old)
        os.chdir(other)
        self.assertEqual(self.mod.root_path({"root": "sub"}), self.mod.BASE / "sub")
        self.assertEqual(self.mod.root_path({}), self.mod.BASE)
        resolved = self.mod.resolve("x", {"root": "sub"})
        self.assertEqual(resolved, self.tmp / "sub" / "x", "相对 root 按 BASE 解析，不看 CWD")
        self.assertTrue(resolved.exists())


class PathCheckTest(LauncherTestCase):
    """R4-24：路径实时校验（只读）。"""

    def test_dir_file_missing_and_root_flag(self) -> None:
        (self.tmp / "docs").mkdir()
        (self.tmp / "note.txt").write_text("x", encoding="utf-8")
        cfg = {"root": str(self.tmp)}

        res = self.mod.path_check("docs", cfg)
        self.assertTrue(res["ok"])
        self.assertFalse(res["empty"])
        self.assertTrue(res["exists"])
        self.assertTrue(res["isDir"])
        self.assertFalse(res["isFile"])
        self.assertTrue(res["inRoot"])
        self.assertEqual(res["resolved"], str(self.tmp / "docs"))

        res = self.mod.path_check(str(self.tmp / "note.txt"), cfg)
        self.assertTrue(res["isFile"])
        self.assertFalse(res["isDir"])

        res = self.mod.path_check("no-such-dir", cfg)
        self.assertFalse(res["exists"])
        self.assertFalse(res["isDir"])
        self.assertFalse(res["isFile"])

        res = self.mod.path_check("", cfg)
        self.assertTrue(res["empty"])
        self.assertFalse(res["exists"])

    def test_outside_root_flagged(self) -> None:
        outside = tempfile.TemporaryDirectory(prefix="solar-outside-")
        self.addCleanup(outside.cleanup)
        res = self.mod.path_check(outside.name, {"root": str(self.tmp)})
        self.assertTrue(res["exists"])
        self.assertTrue(res["isDir"])
        self.assertFalse(res["inRoot"])

    def test_without_config_uses_base(self) -> None:
        (self.tmp / "x").mkdir()
        res = self.mod.path_check("x", None)
        self.assertTrue(res["exists"])
        self.assertEqual(res["resolved"], str(self.tmp / "x"))
        self.assertTrue(res["inRoot"])


class PickDialogTest(LauncherTestCase):
    """R4-24：原生选择框（本机 only；无 tkinter 时回退提示）。"""

    def test_without_tkinter_returns_fallback(self) -> None:
        saved = sys.modules.get("tkinter", "__absent__")
        sys.modules["tkinter"] = None   # 让 import tkinter 抛 ImportError

        def restore() -> None:
            if saved == "__absent__":
                sys.modules.pop("tkinter", None)
            else:
                sys.modules["tkinter"] = saved

        self.addCleanup(restore)
        res = self.mod.pick_dialog("dir")
        self.assertFalse(res["ok"])
        self.assertFalse(res["canceled"])
        self.assertIn("手动输入", res["message"])

    def test_pick_endpoints_local_only(self) -> None:
        self.use_fixture()
        calls = []

        def fake_pick(kind, initial="", timeout=120.0):
            calls.append((kind, initial))
            return {"ok": True, "path": "D:\\demo" if kind == "dir" else "D:\\demo\\index.html"}

        self.patch("pick_dialog", fake_pick)
        with _TempServer(self.mod, "local") as server:
            code, data = server.request("POST", "/api/pick-dir", body=json.dumps({"initial": "D:\\x"}), headers=_json_headers())
            self.assertEqual(code, 200)
            self.assertTrue(data["ok"])
            self.assertEqual(data["path"], "D:\\demo")
            code, data = server.request("POST", "/api/pick-file", body="{}", headers=_json_headers())
            self.assertEqual(code, 200)
            self.assertEqual(data["path"], "D:\\demo\\index.html")
            self.assertEqual(calls, [("dir", "D:\\x"), ("file", "")])
            code, _ = server.request("POST", "/api/pick-dir", body="x", headers={"Content-Type": "text/plain"})
            self.assertEqual(code, 415, "非 JSON 必须 415")

            code, data = server.request("POST", "/api/path-check", body='{"path": "demo"}', headers=_json_headers())
            self.assertEqual(code, 200)
            self.assertIn("exists", data)

        with _TempServer(self.mod, "remote") as server:
            for path in ("/api/pick-dir", "/api/pick-file", "/api/path-check", "/api/config/init"):
                code, data = server.request("POST", path, body="{}", headers=_json_headers())
                self.assertEqual(code, 403, path)
        self.assertEqual(self.mod.REMOTE_POST_ALLOWED, {"/api/open", "/api/satellite"})


class ConfigInitTest(LauncherTestCase):
    """R4-23：首次启动创建 planets.json。"""

    def _copy_example(self) -> None:
        src = ROOT / "planets.example.json"
        (self.tmp / "planets.example.json").write_text(src.read_text(encoding="utf-8"), encoding="utf-8")

    def test_init_from_example_creates_config_and_demo_dirs(self) -> None:
        self._copy_example()
        self.assertFalse(self.mod.CONFIG_PATH.exists())
        with _TempServer(self.mod, "local") as server:
            code, data = server.request("POST", "/api/config/init", body='{"source": "example"}', headers=_json_headers())
            self.assertEqual(code, 200)
            self.assertTrue(data["ok"])
            self.assertTrue(self.mod.CONFIG_PATH.exists())
            cfg = json.loads(self.mod.CONFIG_PATH.read_text(encoding="utf-8"))
            self.assertEqual(cfg["schema"], "solar-system/planets@0.5")
            self.assertGreaterEqual(len(cfg["planets"]), 8)
            self.assertTrue((self.tmp / "demo" / "工作台").is_dir(), "示例占位目录应自动建好")

            code, data = server.request("POST", "/api/config/init", body='{"source": "example"}', headers=_json_headers())
            self.assertEqual(code, 409, "已有配置绝不覆盖")
            self.assertEqual(data["code"], "conflict")

    def test_init_from_folder_builds_first_planet(self) -> None:
        target = self.tmp / "my-hub"
        target.mkdir()
        with _TempServer(self.mod, "local") as server:
            code, data = server.request(
                "POST", "/api/config/init",
                body=json.dumps({"source": "folder", "dir": str(target)}),
                headers=_json_headers(),
            )
            self.assertEqual(code, 200)
            self.assertTrue(data["ok"])
            cfg = json.loads(self.mod.CONFIG_PATH.read_text(encoding="utf-8"))
            self.assertEqual(len(cfg["planets"]), 1)
            planet = cfg["planets"][0]
            self.assertEqual(planet["name"], "my-hub")
            self.assertEqual(planet["path"], str(target.resolve()))
            self.assertEqual(planet["entry"], {"type": "folder", "target": str(target.resolve())})
            self.assertEqual(cfg["root"], str(target.resolve().parent))
            ok, errs, norm = self.mod.validate_planets_config(cfg)
            self.assertTrue(ok, errs)
            self.assertIsNotNone(norm)

    def test_init_rejects_bad_source_and_missing_dir(self) -> None:
        with _TempServer(self.mod, "local") as server:
            code, data = server.request("POST", "/api/config/init", body='{"source": "magic"}', headers=_json_headers())
            self.assertEqual(code, 400)
            self.assertEqual(data["code"], "bad-json")

            code, data = server.request(
                "POST", "/api/config/init",
                body=json.dumps({"source": "folder", "dir": str(self.tmp / "nope")}),
                headers=_json_headers(),
            )
            self.assertEqual(code, 400)
            self.assertEqual(data["code"], "invalid-config")
            self.assertFalse(self.mod.CONFIG_PATH.exists(), "失败不留下半个配置")

            note = self.tmp / "a.txt"
            note.write_text("x", encoding="utf-8")
            code, data = server.request(
                "POST", "/api/config/init",
                body=json.dumps({"source": "folder", "dir": str(note)}),
                headers=_json_headers(),
            )
            self.assertEqual(code, 400, "文件不是目录")

    def test_build_start_config_direct(self) -> None:
        data, err = self.mod.build_start_config("")
        self.assertIsNone(data)
        self.assertIn("目录", err)
        data, err = self.mod.build_start_config(str(self.tmp / "missing"))
        self.assertIsNone(data)
        self.assertIn("不存在", err)

    def test_main_keeps_running_when_config_missing(self) -> None:
        """R4-23：配置缺失时 main() 不再提前 return 1（否则欢迎向导永远打不开）。"""
        src = (ROOT / "launcher.py").read_text(encoding="utf-8")
        self.assertNotIn("找不到配置文件：", src)
        self.assertIn("还没有配置文件：", src)
        self.assertIn("打开页面后会进入首次启动向导", src)


class _HealthHandler(BaseHTTPRequestHandler):
    """假服务：/ok 200、/bad 500、/nohead 对 HEAD 405 对 GET 200。"""

    def _handle(self, head: bool) -> None:
        if self.path == "/bad":
            self.send_response(500)
        elif self.path == "/nohead" and head:
            self.send_response(405)
        else:
            self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_HEAD(self) -> None:
        self._handle(True)

    def do_GET(self) -> None:
        self._handle(False)

    def log_message(self, *args) -> None:
        pass


class HealthUrlTest(LauncherTestCase):
    """R4-26：可选 healthUrl——端口在线后再探一次页面。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _HealthHandler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def _planet(self, health: str) -> dict:
        return {
            "id": "svc",
            "name": "服务",
            "tier": "standard",
            "status": "service",
            "path": str(self.tmp),
            "entry": {"type": "cmd+web", "url": "http://127.0.0.1:%d/" % self.port},
            "healthUrl": health,
        }

    def test_sanitize_accepts_valid_and_strips_empty(self) -> None:
        cfg = {"planets": [], "root": str(self.tmp)}
        planet, err = self.mod.sanitize_planet(self._planet("http://127.0.0.1:%d/ok" % self.port), None, cfg, strict_fs=False)
        self.assertEqual(err, "")
        self.assertIsNotNone(planet)
        self.assertEqual(planet["healthUrl"], "http://127.0.0.1:%d/ok" % self.port)

        planet, err = self.mod.sanitize_planet(self._planet(""), None, cfg, strict_fs=False)
        self.assertEqual(err, "")
        self.assertIsNotNone(planet)
        self.assertNotIn("healthUrl", planet, "留空即清除")

        planet, err = self.mod.sanitize_planet(self._planet("javascript:alert(1)"), None, cfg, strict_fs=False)
        self.assertIsNone(planet)
        self.assertIn("健康检查地址", err)

        planet, err = self.mod.sanitize_planet(self._planet("ftp://127.0.0.1/x"), None, cfg, strict_fs=False)
        self.assertIsNone(planet)

    def test_validate_rejects_non_string_healthurl(self) -> None:
        cfg = {
            "schema": "solar-system/planets@0.5",
            "root": str(self.tmp),
            "planets": [dict(self._planet(""), healthUrl=123)],
        }
        ok, errs, _ = self.mod.validate_planets_config(cfg)
        self.assertFalse(ok)
        self.assertTrue(any("健康检查地址" in e for e in errs), errs)

    def test_runtime_health_ok_bad_and_head_fallback(self) -> None:
        cfg = {"root": str(self.tmp)}
        rt = self.mod.runtime_for(self._planet("http://127.0.0.1:%d/ok" % self.port), cfg)
        self.assertTrue(rt["up"])
        self.assertTrue(rt["health"])

        rt = self.mod.runtime_for(self._planet("http://127.0.0.1:%d/bad" % self.port), cfg)
        self.assertTrue(rt["up"], "端口在线")
        self.assertFalse(rt["health"], "页面 500 → 不可用")

        self.assertTrue(self.mod.http_health_ok("http://127.0.0.1:%d/nohead" % self.port), "HEAD 405 应回退 GET")
        self.assertFalse(self.mod.http_health_ok("http://127.0.0.1:%d/bad" % self.port))

    def test_no_healthurl_keeps_old_shape(self) -> None:
        cfg = {"root": str(self.tmp)}
        planet = self._planet("")
        planet.pop("healthUrl")
        rt = self.mod.runtime_for(planet, cfg)
        self.assertEqual(set(rt.keys()), {"exists", "port", "up"})

    def test_no_probe_when_port_closed(self) -> None:
        cfg = {"root": str(self.tmp)}
        planet = self._planet("http://127.0.0.1:%d/ok" % self.port)
        planet["entry"]["url"] = "http://127.0.0.1:1/"   # 端口 1 必然连不上
        called = []
        self.patch("http_health_ok", lambda url, timeout=0.8: called.append(url) or True)
        rt = self.mod.runtime_for(planet, cfg)
        self.assertFalse(rt["up"])
        self.assertNotIn("health", rt)
        self.assertEqual(called, [], "端口没亮不该再探 healthUrl")


class Batch20FrontendTest(unittest.TestCase):
    """批 20 前端静态检查（欢迎向导 / 选择器 / 搜索增强 / healthUrl）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.js = (ROOT / "solar-system.js").read_text(encoding="utf-8")
        cls.html = (ROOT / "index.html").read_text(encoding="utf-8")
        cls.css = (ROOT / "solar-system.css").read_text(encoding="utf-8")

    def test_welcome_flow_present(self) -> None:
        for needle in ('id="welcome"', 'id="welcome-example"', 'id="welcome-pick"', 'id="welcome-dir"', 'id="welcome-create"'):
            self.assertIn(needle, self.html)
        for needle in ("function showWelcome", "function initConfigFromWelcome", "/api/config/init", "data.reason === 'missing'"):
            self.assertIn(needle, self.js)
        self.assertIn(".welcome {", self.css)

    def test_pickers_path_check_and_templates(self) -> None:
        for needle in ("function pickPath", "/api/pick-dir", "/api/pick-file", "/api/path-check", "ed-path-pick", "ed-path-hint"):
            self.assertIn(needle, self.js)
        for needle in ("ed-tpl-folder", "ed-tpl-file", "ed-tpl-cmd-web", "静态目录", "静态 HTML 页", "本地服务"):
            self.assertIn(needle, self.js)
        for needle in (".f-pick", ".tpl-row", ".path-check-hint.is-ok", ".path-check-hint.is-err"):
            self.assertIn(needle, self.css)

    def test_search_enhancements(self) -> None:
        for needle in ("function searchScore", "function orderRows", "function recentRankMap", "function computeDupMap", "SORT_RECENT_KEY", "重复路径"):
            self.assertIn(needle, self.js)
        self.assertIn('id="chk-sort-recent"', self.html)
        self.assertIn("最近常用优先", self.html)
        self.assertIn(".dup-tag", self.css)
        # 别名命中 2 分、名称 3 分（加权口径）
        self.assertIn("return 3;", self.js)
        self.assertIn("return 2;", self.js)

    def test_health_url_field_and_status_copy(self) -> None:
        self.assertIn("ed-healthurl", self.js)
        self.assertIn("healthUrl", self.js)
        self.assertIn("端口亮但页面不可用", self.js)
        self.assertIn("rt.health === false", self.js)

    def test_versions_bumped_to_0_1_7(self) -> None:
        self.assertIn("APP_VERSION = '0.1.7'", self.js)
        self.assertIn("APP_BUILD = 'Build-261230.22'", self.js)
        self.assertEqual(self.html.count("v0.1.7 Build-261230.22"), 2)


class Batch21CollabTest(unittest.TestCase):
    """批 21（R4-29 / R4-30）：开源协作设施 + 打包脚本。"""

    def test_collab_docs_and_templates_exist(self) -> None:
        for rel in (
            "CONTRIBUTING.md",
            "SECURITY.md",
            "CHANGELOG.md",
            ".github/ISSUE_TEMPLATE/bug_report.md",
            ".github/ISSUE_TEMPLATE/feature_request.md",
            ".github/pull_request_template.md",
            "tools/package_release.py",
        ):
            p = ROOT / rel
            self.assertTrue(p.is_file(), "缺少 " + rel)
            self.assertGreater(p.stat().st_size, 200, rel + " 内容太短")

    def test_docs_cover_required_points(self) -> None:
        contrib = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
        self.assertIn("unittest discover -s tests", contrib)
        self.assertIn("check_version.py", contrib)
        self.assertIn("SPDX-License-Identifier", contrib)
        sec = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
        self.assertIn("--lan", sec)
        self.assertIn("127.0.0.1", sec)
        self.assertIn("不要公开提 Issue", sec)
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn("## v0.1.7", changelog)
        self.assertIn("v0.1.5", changelog)
        pr = (ROOT / ".github" / "pull_request_template.md").read_text(encoding="utf-8")
        self.assertIn("unittest discover", pr)
        bug = (ROOT / ".github" / "ISSUE_TEMPLATE" / "bug_report.md").read_text(encoding="utf-8")
        self.assertIn("复现步骤", bug)
        self.assertIn("planets.json", bug)

    def _load_package_tool(self):
        path = ROOT / "tools" / "package_release.py"
        spec = importlib.util.spec_from_file_location("solar_package_release", str(path))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_package_release_builds_zip_and_sha256(self) -> None:
        tool = self._load_package_tool()
        with tempfile.TemporaryDirectory(prefix="solar-pkg-") as td:
            root = Path(td) / "proj"
            root.mkdir()
            (root / "launcher.py").write_text('APP_VERSION = "9.9.9"\nAPP_BUILD = "Build-x"\n', encoding="utf-8")
            for name in ("index.html", "solar-system.css", "solar-system.js", "启动-太阳系.cmd", "初始化配置.cmd", "README.md", "LICENSE", "planets.example.json"):
                (root / name).write_text("x" * 20, encoding="utf-8")
            (root / "SECURITY.md").write_text("security", encoding="utf-8")
            (root / "CHANGELOG.md").write_text("changelog", encoding="utf-8")
            (root / "CONTRIBUTING.md").write_text("contrib", encoding="utf-8")
            (root / "docs").mkdir()
            (root / "docs" / "demo.gif").write_bytes(b"GIF89a")
            (root / "tests").mkdir()
            (root / "tests" / "t.py").write_text("x", encoding="utf-8")
            (root / "tools").mkdir()
            (root / "tools" / "package_release.py").write_text("x", encoding="utf-8")
            (root / "planets.json").write_text("{}", encoding="utf-8")
            (root / "_backups").mkdir()
            (root / "_backups" / "b.json").write_text("{}", encoding="utf-8")
            out = Path(td) / "dist"
            zip_path, sha_path, names = tool.build_zip(root, out, "9.9.9")
            self.assertTrue(zip_path.is_file())
            self.assertEqual(zip_path.name, "solar-system-v9.9.9.zip")
            digest = hashlib.sha256(zip_path.read_bytes()).hexdigest()
            self.assertEqual(sha_path.read_text(encoding="utf-8").strip(), f"{digest}  solar-system-v9.9.9.zip")
            with zipfile.ZipFile(zip_path) as zf:
                entries = zf.namelist()
            self.assertIn("solar-system-v9.9.9/launcher.py", entries)
            self.assertIn("solar-system-v9.9.9/planets.example.json", entries)
            # 发行包只打运行必需 + README / LICENSE / SECURITY / CHANGELOG：
            # docs/ 与开源套件（CONTRIBUTING.md、tests/、tools/、.github/）一律不进包。
            self.assertIn("solar-system-v9.9.9/SECURITY.md", entries)
            self.assertIn("solar-system-v9.9.9/CHANGELOG.md", entries)
            self.assertNotIn("solar-system-v9.9.9/CONTRIBUTING.md", entries)
            self.assertFalse(any("/docs/" in e for e in entries), "docs 不进发行包")
            self.assertFalse(any("/tests/" in e for e in entries))
            self.assertFalse(any("/tools/" in e for e in entries))
            self.assertFalse(any("planets.json" in e and "example" not in e for e in entries), "私有配置不入包")
            self.assertFalse(any("_backups" in e for e in entries))
            self.assertNotIn("planets.json", names)

    def test_package_release_missing_required_raises(self) -> None:
        tool = self._load_package_tool()
        with tempfile.TemporaryDirectory(prefix="solar-pkg-") as td:
            root = Path(td)
            (root / "launcher.py").write_text('APP_VERSION = "9.9.9"\n', encoding="utf-8")
            with self.assertRaises(FileNotFoundError):
                tool.build_zip(root, root / "dist", "9.9.9")
            self.assertFalse((root / "dist" / "solar-system-v9.9.9.zip").exists())


if __name__ == "__main__":
    unittest.main()
