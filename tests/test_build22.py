# -*- coding: utf-8 -*-
"""Build-261230.22 审查修补：B1–B6 轻微缺陷 + P1–P6 性能 / 健壮优化（审查报告 2026-12-30）。

覆盖：
- B1：HEAD 与 GET 同路由、只发响应头不发正文
- B2：POST /api/config/discard（坏配置另存 .corrupt-… 后移除；必须 confirm；本机 only）+ 恢复面板出口按钮
- B3：init example 把 root 写到数据目录（--data-dir 时占位目录不再建到程序目录）
- B4：init example 保存失败时不留空 demo/；发行包只打白名单（docs/ 与开源套件不进包）
- B5：usage_set_enabled 写盘失败不清缓冲、接口回 ok:false / 500
- B6：pick_dialog 同一时间只允许一个选择框
- P1：静态文件 ETag → If-None-Match 命中 304；文件改过 → 重新 200
- P2：usageSend 攒批（1.5 秒 / 10 条）+ pagehide / 隐藏标签页冲刷
- P3：/api/status?lite=1 不回 metrics；前端平时走 lite、每 60 秒补拉完整版
- P4：orderRows 顺序没变不动 DOM
- P5：config_backups 摘要按 (mtime_ns, size) 缓存（键 = 完整路径）
- P6：all_runtime 复用常驻探测线程池
"""
from __future__ import annotations

import http.client
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import ROOT, LauncherTestCase  # noqa: E402
from test_security import _TempServer  # noqa: E402


def _json_headers() -> dict:
    return {"Content-Type": "application/json"}


def _raw(port: int, method: str, path: str, headers: dict | None = None):
    """原始请求：返回 (状态码, 响应头小写字典, 正文字节) —— 用来验 HEAD / 304 的头与正文。"""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request(method, path, headers=headers or {})
    res = conn.getresponse()
    body = res.read()
    hdrs = {k.lower(): v for k, v in res.getheaders()}
    conn.close()
    return res.status, hdrs, body


class HeadFixTest(LauncherTestCase):
    """B1：HEAD 不再 501。"""

    def test_head_sends_headers_without_body(self) -> None:
        self.use_fixture()
        (self.tmp / "index.html").write_text("<html>hi</html>", encoding="utf-8")
        with _TempServer(self.mod, "local") as server:
            status, hdrs, body = _raw(server.port, "HEAD", "/")
            self.assertEqual(status, 200)
            self.assertEqual(body, b"", "HEAD 不应发正文")
            self.assertIn("text/html", hdrs.get("content-type", ""))
            self.assertGreater(int(hdrs.get("content-length", "0")), 0)

            status, hdrs, body = _raw(server.port, "HEAD", "/api/version")
            self.assertEqual(status, 200)
            self.assertEqual(body, b"")
            self.assertIn("application/json", hdrs.get("content-type", ""))

            status, _, body = _raw(server.port, "HEAD", "/api/nope")
            self.assertEqual(status, 404)
            self.assertEqual(body, b"")


class StaticEtgaTest(LauncherTestCase):
    """P1：静态文件 ETag / 304。"""

    def test_etag_and_304_then_revalidate_after_change(self) -> None:
        page = self.tmp / "index.html"
        page.write_text("<html>hi</html>", encoding="utf-8")
        with _TempServer(self.mod, "local") as server:
            status, hdrs, body = _raw(server.port, "GET", "/")
            self.assertEqual(status, 200)
            etag = hdrs.get("etag")
            self.assertTrue(etag, "静态响应应带 ETag")
            self.assertEqual(hdrs.get("cache-control"), "no-cache")
            self.assertEqual(int(hdrs.get("content-length", "0")), len(body))

            status, hdrs2, body2 = _raw(server.port, "GET", "/", {"If-None-Match": etag})
            self.assertEqual(status, 304, "ETag 命中应回 304")
            self.assertEqual(body2, b"")

            page.write_text("<html>hi-2</html>", encoding="utf-8")   # 改文件 → mtime / size 变
            status, hdrs3, body3 = _raw(server.port, "GET", "/", {"If-None-Match": etag})
            self.assertEqual(status, 200, "文件改过应重新 200")
            self.assertNotEqual(hdrs3.get("etag"), etag)
            self.assertIn(b"hi-2", body3)


class StatusLiteTest(LauncherTestCase):
    """P3：?lite=1 省掉全量 metrics。"""

    def test_lite_omits_metrics_default_keeps_it(self) -> None:
        self.use_fixture()
        with _TempServer(self.mod, "local") as server:
            code, data = server.request("GET", "/api/status?lite=1")
            self.assertEqual(code, 200)
            self.assertNotIn("metrics", data)
            self.assertIn("runtime", data)
            code, data = server.request("GET", "/api/status?metrics=1")
            self.assertEqual(code, 200)
            self.assertIn("metrics", data)
            code, data = server.request("GET", "/api/status")
            self.assertIn("metrics", data, "不带参数保持原样（兼容旧调用）")


class ConfigDiscardTest(LauncherTestCase):
    """B2：坏配置另存 .corrupt-… 后移除。"""

    def test_discard_requires_confirm_then_renames(self) -> None:
        self.use_fixture()
        with _TempServer(self.mod, "local") as server:
            code, data = server.request("POST", "/api/config/discard", body="{}", headers=_json_headers())
            self.assertEqual(code, 400)
            self.assertEqual(data["code"], "confirm-required")
            self.assertTrue(self.mod.CONFIG_PATH.exists(), "没确认前不能动文件")

            code, data = server.request("POST", "/api/config/discard", body='{"confirm": true}', headers=_json_headers())
            self.assertEqual(code, 200)
            self.assertTrue(data["ok"])
            self.assertFalse(self.mod.CONFIG_PATH.exists())
            kept = sorted(self.tmp.glob("planets.json.corrupt-*"))
            self.assertEqual(len(kept), 1, "坏文件应另存为 planets.json.corrupt-…")
            self.assertEqual(kept[0].name, data["kept"])

            code, data = server.request("POST", "/api/config/discard", body='{"confirm": true}', headers=_json_headers())
            self.assertEqual(code, 200, "已经没有 planets.json 时也算成功（刷新即回首启向导）")

        with _TempServer(self.mod, "remote") as server:
            code, data = server.request("POST", "/api/config/discard", body="", headers=_json_headers())
            self.assertEqual(code, 403, "手机端不可用")
        self.assertNotIn("/api/config/discard", self.mod.REMOTE_POST_ALLOWED)


class ExampleInitFixTest(LauncherTestCase):
    """B3 / B4：示例星域的 root 落在数据目录；保存失败不留空 demo/。"""

    def _copy_example(self) -> None:
        src = ROOT / "planets.example.json"
        (self.tmp / "planets.example.json").write_text(src.read_text(encoding="utf-8"), encoding="utf-8")

    def test_example_root_lands_in_data_dir(self) -> None:
        self._copy_example()
        data_dir = self.tmp / "solar-data"
        self.mod.apply_data_paths("", str(data_dir))
        with _TempServer(self.mod, "local") as server:
            code, data = server.request("POST", "/api/config/init", body='{"source": "example"}', headers=_json_headers())
            self.assertEqual(code, 200, data)
        cfg = json.loads(self.mod.CONFIG_PATH.read_text(encoding="utf-8"))
        self.assertEqual(cfg["root"], str(self.mod.CONFIG_PATH.parent), "root 应指向数据目录")
        self.assertTrue((data_dir / "demo" / "工作台").is_dir(), "示例占位目录应建在数据目录里")
        self.assertFalse((self.tmp / "demo").exists(), "不应再建到程序目录 BASE")

    def test_failed_save_leaves_no_demo_dirs(self) -> None:
        self._copy_example()
        self.patch("save_config", lambda cfg: (False, "备份失败，已中止写入（原配置未动）：模拟", "backup-failed"))
        with _TempServer(self.mod, "local") as server:
            code, data = server.request("POST", "/api/config/init", body='{"source": "example"}', headers=_json_headers())
            self.assertEqual(code, 500)
            self.assertFalse(data["ok"])
        self.assertFalse((self.tmp / "demo").exists(), "保存失败不应留下空 demo/")

    def test_package_release_only_whitelists_runtime_files(self) -> None:
        """docs/ 与开源套件（CONTRIBUTING.md、tests/、tools/、.github/）整个不进发行包。

        B4 原本只排除 docs/demo.gif；后续按用户口径改成「发行包不放 docs、不放开源套件」，
        于是目录扫描与逐条排除（OPTIONAL_DIRS / EXCLUDE_RELPATHS / EXCLUDE_NAMES）都撤掉，只留白名单。
        """
        src = (ROOT / "tools" / "package_release.py").read_text(encoding="utf-8")
        self.assertNotIn("OPTIONAL_DIRS", src)
        self.assertNotIn("EXCLUDE_RELPATHS", src)
        self.assertNotIn("EXCLUDE_NAMES", src)
        head = src.split('OPTIONAL_FILES', 1)[1].split(')', 1)[0]
        self.assertIn('SECURITY.md', head)
        self.assertIn('CHANGELOG.md', head)
        self.assertNotIn('"docs"', src)


class UsageToggleFixTest(LauncherTestCase):
    """B5：usage_set_enabled 按写盘结果返回 (ok, 状态)，失败不清缓冲。"""

    def test_returns_tuple_and_keeps_buffer_on_write_failure(self) -> None:
        self.mod.usage_record({"kind": "search", "search": {"field": "all", "hit": True, "count": 1}})
        self.assertEqual(len(self.mod._usage_buffer), 1)
        self.patch("_usage_save_locked", lambda *a, **k: False)
        ok, on = self.mod.usage_set_enabled(False)
        self.assertFalse(ok, "写盘失败应回 ok=False")
        self.assertTrue(on, "状态不应改掉")
        self.assertTrue(self.mod.usage_enabled())
        self.assertEqual(len(self.mod._usage_buffer), 1, "缓冲里的事件不能静默丢")

    def test_http_config_reports_write_failure(self) -> None:
        self.use_fixture()
        self.patch("_usage_save_locked", lambda *a, **k: False)
        with _TempServer(self.mod, "local") as server:
            code, data = server.request("POST", "/api/usage/config", body='{"enabled": false}', headers=_json_headers())
            self.assertEqual(code, 500)
            self.assertFalse(data["ok"])
            self.assertEqual(data["code"], "write-failed")

    def test_normal_toggle_still_works(self) -> None:
        ok, on = self.mod.usage_set_enabled(False)
        self.assertTrue(ok)
        self.assertFalse(on)
        ok, on = self.mod.usage_set_enabled(True)
        self.assertTrue(ok)
        self.assertTrue(on)


class PickDialogLockTest(LauncherTestCase):
    """B6：同一时间只允许一个原生选择框。"""

    def test_second_call_while_open_is_refused(self) -> None:
        self.assertTrue(self.mod._pick_lock.acquire(blocking=False))
        try:
            res = self.mod.pick_dialog("dir")
        finally:
            self.mod._pick_lock.release()
        msg = res.get("message", "")
        if "图形界面" in msg or "tkinter" in msg:
            self.skipTest("本机没有图形环境 / tkinter：" + msg)
        self.assertFalse(res["ok"])
        self.assertIn("选择框已经开着", msg)


class BackupsCacheTest(LauncherTestCase):
    """P5：config_backups 摘要缓存。"""

    def setUp(self) -> None:
        super().setUp()
        self.mod._backups_cache.clear()
        self.addCleanup(self.mod._backups_cache.clear)

    def test_summary_cached_and_invalidated(self) -> None:
        self.mod.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        f = self.mod.BACKUP_DIR / "planets.20261230-010101.json"
        f.write_text(json.dumps({"planets": [{"id": "a", "name": "甲"}]}, ensure_ascii=False), encoding="utf-8")
        first = self.mod.config_backups()
        self.assertEqual([it["name"] for it in first], [f.name])
        self.assertEqual(first[0]["names"], ["甲"])
        self.assertTrue(self.mod._backups_cache, "摘要应进缓存")
        self.assertEqual(self.mod.config_backups(), first)

        f.write_text(json.dumps({"planets": [{"id": "b", "name": "乙乙"}]}, ensure_ascii=False), encoding="utf-8")
        third = self.mod.config_backups()
        self.assertEqual(third[0]["names"], ["乙乙"], "文件变了应重新解析")

        f.unlink()
        self.assertEqual(self.mod.config_backups(), [])
        self.assertEqual(self.mod._backups_cache, {}, "已删掉的备份要从缓存里清掉")


class ProbePoolTest(LauncherTestCase):
    """P6：常驻探测线程池复用。"""

    def test_pool_reused_across_calls(self) -> None:
        pool1 = self.mod._get_probe_pool()
        self.assertIs(self.mod._get_probe_pool(), pool1)
        self.use_fixture()
        self.mod.invalidate_runtime_cache()
        rt = self.mod.all_runtime(self.mod.load_config(), fresh=True)
        self.assertTrue({"demo-docs", "demo-svc"} <= set(rt.keys()))
        self.assertIs(self.mod._get_probe_pool(), pool1, "缓存过期重探不应新建线程池")


class Build22FrontendStaticTest(LauncherTestCase):
    """B2 / P2 / P3 / P4 的前端落点（静态检查）。"""

    def test_frontend_markers(self) -> None:
        js = (ROOT / "solar-system.js").read_text(encoding="utf-8")
        for needle in (
            "var usageQueue = [];",
            "function usageFlush()",
            "window.addEventListener('pagehide', usageFlush)",
            "rowsEl.children.length === sorted.length",
            "'?lite=1'",
            "metricsAt",
            "/api/config/discard",
            "cfg-recovery-startover",
        ):
            self.assertIn(needle, js, needle)
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="cfg-recovery-startover"', html)


if __name__ == "__main__":
    unittest.main()
