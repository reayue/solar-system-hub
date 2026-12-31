# -*- coding: utf-8 -*-
"""批 19（R4-21 / R4-22）：本机使用度量 usage-events.json + 设置页查看 / 导出 / 清空 / 关闭。

覆盖：
- 事件白名单清洗：只留聚合字段（不存搜索词 / 路径）；非法事件丢弃；封顶滚动
- 批量落盘：20 条立即写；不足 20 条要等 flush（5 秒定时器）；关闭统计后 0 写盘
- 清空需 confirm: true；清空保留开关状态；坏文件不崩
- HTTP：GET /api/usage 本地 200 / remote 403；POST /api/usage/event、/api/usage/clear、/api/usage/config 本地可用、remote 403；
  非 JSON 415；/api/open 记 open 事件（含 source，失败记 fail-*）；REMOTE_POST_ALLOWED 仍只有两个接口
- 前端静态检查：usageSend 不上报搜索词 / 路径；埋点覆盖 open / search / mode / drawer；设置页有使用统计块与导出 / 清空 / 关闭按钮
- R4-22 两周观察方案文档存在
"""
from __future__ import annotations

import copy
import json
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import ROOT, LauncherTestCase, load_fixture  # noqa: E402
from test_security import _TempServer  # noqa: E402


def _json_headers() -> dict:
    return {"Content-Type": "application/json"}


class UsageStoreTest(LauncherTestCase):
    """R4-21：usage-events.json 落盘、清洗、封顶、关闭 0 写盘。"""

    def test_batches_flush_at_20_and_returns_events(self) -> None:
        self.assertFalse(self.mod.USAGE_PATH.exists())
        ok = self.mod.usage_record({"kind": "search", "search": {"field": "all", "hit": True, "count": 2}})
        self.assertTrue(ok)
        self.assertFalse(self.mod.USAGE_PATH.exists(), "不足 20 条先放内存缓冲，不立即写盘")
        self.assertEqual(self.mod.usage_events()["events"][0]["kind"], "search")
        self.assertTrue(self.mod.USAGE_PATH.exists())

        for i in range(20):
            self.mod.usage_record({
                "kind": "open",
                "source": "list",
                "open": {"kid": "demo-docs", "result": "ok", "ms": i},
            })
        data = json.loads(self.mod.USAGE_PATH.read_text(encoding="utf-8"))
        self.assertTrue(data["enabled"])
        self.assertEqual(len(data["events"]), 21, "满 20 条应自动落盘")
        self.assertEqual([e["kind"] for e in data["events"][:2]], ["search", "open"])
        self.assertEqual(data["events"][-1]["open"]["ms"], 19)

    def test_privacy_whitelist_strips_search_words_and_paths(self) -> None:
        self.mod.usage_record({
            "kind": "search",
            "search": {"field": "all", "hit": False, "count": 0, "q": "绝密搜索词"},
            "q": "绝密搜索词",
            "path": "E:\\绝对秘密路径",
            "note": "不该出现的备注",
        })
        self.mod.usage_record({
            "kind": "open",
            "source": "search",
            "open": {"kid": "demo-docs", "result": "ok", "ms": "15", "path": "E:\\绝对秘密路径"},
            "query": "绝密搜索词",
        })
        self.mod.usage_flush()
        raw = self.mod.USAGE_PATH.read_text(encoding="utf-8")
        self.assertNotIn("绝密搜索词", raw)
        self.assertNotIn("绝对秘密路径", raw)
        self.assertNotIn("不该出现的备注", raw)
        data = json.loads(raw)
        search_ev = data["events"][0]
        self.assertEqual(set(search_ev.keys()), {"ts", "kind", "source", "search"})
        self.assertEqual(set(search_ev["search"].keys()), {"field", "hit", "count"})
        open_ev = data["events"][1]
        self.assertEqual(set(open_ev.keys()), {"ts", "kind", "source", "open"})
        self.assertEqual(set(open_ev["open"].keys()), {"kid", "result", "ms"})
        self.assertEqual(open_ev["open"]["ms"], 15)

    def test_invalid_events_rejected(self) -> None:
        self.assertFalse(self.mod.usage_record("not-a-dict"))
        self.assertFalse(self.mod.usage_record({"kind": "unknown"}))
        self.assertFalse(self.mod.usage_record({"kind": "open", "open": {"kid": "../etc/passwd", "result": "ok", "ms": 1}}))
        self.assertFalse(self.mod.usage_record({"kind": "mode", "mode": {"from": "run", "to": "run"}}))
        self.assertFalse(self.mod.usage_record({"kind": "drawer", "drawer": {"id": "x", "type": "evil"}}))
        self.assertFalse(self.mod.usage_record({"kind": "remote", "remote": {"action": "rm -rf"}}))
        self.assertEqual(self.mod.usage_events()["events"], [])
        self.assertTrue(self.mod.usage_record({"kind": "remote", "remote": {"action": "auth"}}))
        self.assertTrue(self.mod.usage_record({"kind": "mode", "mode": {"from": "run", "to": "preview"}}))
        self.assertTrue(self.mod.usage_record({"kind": "drawer", "drawer": {"id": "demo-docs", "type": "preview"}}))
        self.assertTrue(self.mod.usage_record({"kind": "open", "open": {"kid": "sun", "result": "ok", "ms": 3}}))
        self.assertTrue(self.mod.usage_record({"kind": "open", "open": {"kid": "demo-web:sat-readme", "result": "fail", "ms": 4}}))
        self.assertEqual(len(self.mod.usage_events()["events"]), 5)

    def test_rolling_cap(self) -> None:
        self.patch("USAGE_LIMIT", 5)
        for i in range(8):
            self.mod.usage_record({"kind": "search", "search": {"field": "all", "hit": i % 2 == 0, "count": i}})
            self.mod.usage_flush()
        events = self.mod.usage_events()["events"]
        self.assertEqual(len(events), 5)
        self.assertEqual([e["search"]["count"] for e in events], [3, 4, 5, 6, 7])

    def test_disabled_writes_nothing(self) -> None:
        ok, enabled = self.mod.usage_set_enabled(False)   # 批 22 B5：返回 (ok, 生效状态)
        self.assertTrue(ok)
        self.assertFalse(enabled)
        self.assertFalse(self.mod.usage_enabled())
        before = self.mod.USAGE_PATH.read_text(encoding="utf-8")
        self.assertFalse(self.mod.usage_record({"kind": "open", "open": {"kid": "sun", "result": "ok", "ms": 1}}))
        for _ in range(25):
            self.mod.usage_record({"kind": "search", "search": {"field": "all", "hit": True, "count": 1}})
        self.assertFalse(self.mod.usage_flush())
        time.sleep(0.05)
        self.assertEqual(self.mod.USAGE_PATH.read_text(encoding="utf-8"), before, "关闭后应 0 写盘")
        self.assertEqual(json.loads(before)["events"], [])
        self.assertFalse(json.loads(before)["enabled"])

        ok, enabled = self.mod.usage_set_enabled(True)
        self.assertTrue(ok)
        self.assertTrue(enabled)
        self.assertTrue(self.mod.usage_enabled())
        self.assertTrue(self.mod.usage_record({"kind": "open", "open": {"kid": "sun", "result": "ok", "ms": 7}}))
        self.assertEqual(len(self.mod.usage_events()["events"]), 1)

    def test_clear_keeps_enabled_flag_and_survives_corrupt_file(self) -> None:
        self.mod.usage_record({"kind": "search", "search": {"field": "all", "hit": True, "count": 1}})
        self.mod.usage_flush()
        self.mod.usage_clear()
        data = json.loads(self.mod.USAGE_PATH.read_text(encoding="utf-8"))
        self.assertEqual(data["events"], [])
        self.assertTrue(data["enabled"])

        self.mod.USAGE_PATH.write_text("{ 坏文件", encoding="utf-8")
        self.mod.usage_reset()
        self.assertEqual(self.mod.usage_events(), {"enabled": True, "events": []})
        self.assertTrue(self.mod.usage_record({"kind": "search", "search": {"field": "all", "hit": True, "count": 1}}))
        self.mod.usage_flush()
        self.assertEqual(len(json.loads(self.mod.USAGE_PATH.read_text(encoding="utf-8"))["events"]), 1)


class UsageHttpTest(LauncherTestCase):
    """R4-21：/api/usage* 接口 + /api/open 埋点 + 权限边界。"""

    def test_local_usage_endpoints_flow(self) -> None:
        self.use_fixture()
        with _TempServer(self.mod, "local") as server:
            code, data = server.request(
                "POST",
                "/api/usage/event",
                body=json.dumps({"events": [{"kind": "search", "search": {"field": "all", "hit": True, "count": 1}}]}),
                headers=_json_headers(),
            )
            self.assertEqual(code, 200)
            self.assertEqual(data["accepted"], 1)

            code, data = server.request("GET", "/api/usage")
            self.assertEqual(code, 200)
            self.assertTrue(data["ok"])
            self.assertTrue(data["enabled"])
            self.assertEqual(data["total"], 1)
            self.assertEqual(data["events"][0]["search"]["hit"], True)
            self.assertEqual(data["limit"], self.mod.USAGE_LIMIT)

            code, data = server.request("POST", "/api/usage/clear", body="{}", headers=_json_headers())
            self.assertEqual(code, 400)
            self.assertEqual(data["code"], "confirm-required")
            code, data = server.request("GET", "/api/usage")
            self.assertEqual(data["total"], 1, "未确认不能清空")

            code, data = server.request("POST", "/api/usage/clear", body='{"confirm": true}', headers=_json_headers())
            self.assertEqual(code, 200)
            self.assertTrue(data["ok"])
            code, data = server.request("GET", "/api/usage")
            self.assertEqual(data["total"], 0)

            code, data = server.request("POST", "/api/usage/config", body='{"enabled": false}', headers=_json_headers())
            self.assertEqual(code, 200)
            self.assertFalse(data["enabled"])
            code, data = server.request(
                "POST",
                "/api/usage/event",
                body=json.dumps({"kind": "search", "search": {"field": "all", "hit": True, "count": 1}}),
                headers=_json_headers(),
            )
            self.assertEqual(code, 200)
            self.assertEqual(data["accepted"], 0)
            self.assertFalse(data["enabled"])

            code, data = server.request("POST", "/api/usage/config", body='{"enabled": "yes"}', headers=_json_headers())
            self.assertEqual(code, 400)

            code, _ = server.request("POST", "/api/usage/event", body="", headers={"Content-Type": "text/plain"})
            self.assertEqual(code, 415)

    def test_remote_denied_on_usage_and_paths_bad_hidden(self) -> None:
        self.use_fixture()
        with _TempServer(self.mod, "remote") as server:
            code, data = server.request("GET", "/api/usage")
            self.assertEqual(code, 403)
            self.assertFalse(data.get("ok"))
            for path in ("/api/usage/event", "/api/usage/clear", "/api/usage/config"):
                code, data = server.request("POST", path, body="", headers=_json_headers())
                self.assertEqual(code, 403, path)
            code, data = server.request("GET", "/api/state")
            self.assertEqual(code, 200)
            self.assertNotIn("usage", json.dumps(data))
            self.assertNotIn("pathsBad", data)
        self.assertEqual(self.mod.REMOTE_POST_ALLOWED, {"/api/open", "/api/satellite"})

    def test_open_records_usage_with_source(self) -> None:
        self.use_fixture()
        self.patch("open_planet", lambda planet, cfg: {"ok": True, "action": "test", "message": "已打开"})
        with _TempServer(self.mod, "local") as server:
            code, data = server.request(
                "POST", "/api/open", body=json.dumps({"id": "demo-docs", "source": "list"}), headers=_json_headers()
            )
            self.assertEqual(code, 200)
            self.assertTrue(data.get("ok"))
            code, data = server.request(
                "POST", "/api/open", body=json.dumps({"id": "no-such", "source": "map"}), headers=_json_headers()
            )
            self.assertEqual(code, 404)
            code, data = server.request("GET", "/api/usage")
            self.assertEqual(code, 200)
            opens = [e for e in data["events"] if e["kind"] == "open"]
            self.assertEqual(len(opens), 2)
            ok_ev = [e for e in opens if e["open"]["result"] == "ok"][0]
            self.assertEqual(ok_ev["source"], "list")
            self.assertEqual(ok_ev["open"]["kid"], "demo-docs")
            self.assertGreaterEqual(ok_ev["open"]["ms"], 0)
            miss = [e for e in opens if e["open"]["result"] == "fail-missing"][0]
            self.assertEqual(miss["open"]["kid"], "no-such")

    def test_open_metrics_unchanged_and_usage_file_independent(self) -> None:
        cfg = load_fixture()
        cfg = copy.deepcopy(cfg)
        cfg["root"] = str(self.tmp)
        self.write_config(cfg)
        (self.tmp / "docs-demo").mkdir()
        (self.tmp / "docs-demo" / "README.md").write_text("# demo\n", encoding="utf-8")
        (self.tmp / "demo").mkdir()
        (self.tmp / "demo" / "index.html").write_text("<h1>demo</h1>", encoding="utf-8")
        (self.tmp / "demo" / "serve.py").write_text("print('demo')\n", encoding="utf-8")
        self.mod.METRICS_PATH.write_text(
            json.dumps([{"id": "demo-docs", "name": "演示文档", "ok": True, "ms": 12, "action": "test", "at": "2026-12-27T00:00:00"}], ensure_ascii=False),
            encoding="utf-8",
        )
        with _TempServer(self.mod, "local") as server:
            code, data = server.request("GET", "/api/state")
            self.assertEqual(code, 200)
            self.assertEqual(len(data.get("metrics") or []), 1)
            self.assertIn("pathsBad", data)
            self.assertEqual(data["pathsBad"], [])


class UsageFrontendTest(unittest.TestCase):
    """前端埋点与设置页 UI 的静态检查（JS 里必须存在，且搜索事件不携带词）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.js = (ROOT / "solar-system.js").read_text(encoding="utf-8")

    def test_usage_send_is_fire_and_forget_and_local_only(self) -> None:
        self.assertIn("function usageSend(ev)", self.js)
        self.assertIn("if (!ev || !ev.kind || state.remote) return;", self.js)
        self.assertIn("if (state.usageEnabled === false) return;", self.js)
        self.assertIn("fetch('/api/usage/event'", self.js)
        self.assertIn("keepalive: true", self.js)
        self.assertIn(".catch(function () { /* 统计失败不影响主流程 */ });", self.js)

    def test_search_event_has_no_query_text(self) -> None:
        self.assertIn(
            "usageSend({ kind: 'search', search: { field: 'all', hit: !!(matched && matched.size), count: matched ? matched.size : 0 } });",
            self.js,
        )
        idx = self.js.index("usageSend({ kind: 'search'")
        snippet = self.js[idx:idx + 180]
        self.assertNotIn("searchQ", snippet)
        self.assertNotIn("value", snippet)

    def test_instrumentation_covers_open_mode_drawer(self) -> None:
        self.assertIn("var src = state.remote ? 'mobile' : (source || 'map');", self.js)
        self.assertIn("postJson('/api/open', { id: id, source: src }", self.js)
        self.assertIn("postJson('/api/satellite', { id: planetId, satellite: sat.id, source: src }", self.js)
        self.assertIn("usageSend({ kind: 'mode', mode: { from: prevMode, to: mode } });", self.js)
        self.assertIn("kind: 'drawer',", self.js)
        self.assertIn("openPlanet(first.id, 'search')", self.js)
        self.assertIn("openPlanet(major.id, 'key')", self.js)
        self.assertIn("onPlanetClick(p.id, 'list')", self.js)

    def test_settings_usage_section_ui(self) -> None:
        for token in (
            "function buildUsageSection()",
            "function loadUsageSection(sec)",
            "function exportUsage()",
            "function usageSummaryLines(events)",
            "sec.id = 'usage-section'",
            "toggleBtn.id = 'usage-toggle'",
            "exportBtn.id = 'usage-export'",
            "clearBtn.id = 'usage-clear'",
            "本周成功打开",
            "打开耗时中位数",
            "7 天内用过的入口",
            "来源占比",
            "失败原因",
            "搜索命中率",
            "postJson('/api/usage/clear', { confirm: true }",
            "postJson('/api/usage/config', { enabled: want }",
            "body.appendChild(buildUsageSection());",
        ):
            self.assertIn(token, self.js, token)
        # 清空走确认条（不直接删）
        self.assertIn("确认清空本机使用统计", self.js)

    def test_settings_health_section_ui(self) -> None:
        for token in (
            "function buildHealthSection()",
            "function fillHealthSection(sec)",
            "function refreshPathsHealth()",
            "function fixPathIssue(it, action)",
            "sec.id = 'health-section'",
            "checkBtn.id = 'health-check'",
            "'去编辑'",
            "'移除路径绑定'",
            "'移除该卫星'",
            "postJson('/api/edit/planet', { planet: raw }",
            "body.appendChild(buildHealthSection());",
            "state.pathsBad = Array.isArray(data.pathsBad) ? data.pathsBad : [];",
        ):
            self.assertIn(token, self.js, token)

    def test_two_week_observation_doc_exists(self) -> None:
        doc = ROOT / "评审和规划" / "太阳系_两周观察方案_2026-12-27.md"
        if not doc.is_file():
            self.skipTest("评审和规划/ 不在当前目录（发布副本）")
        text = doc.read_text(encoding="utf-8")
        for kw in ("北极星", "每周成功打开次数", "打开耗时中位数", "搜索命中率", "候选池", "usage-events.json"):
            self.assertIn(kw, text)


if __name__ == "__main__":
    unittest.main()
