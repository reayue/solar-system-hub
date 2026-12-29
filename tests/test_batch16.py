# -*- coding: utf-8 -*-
"""手机端权限与口径、统一校验与预设确认、启动任务原子性。

覆盖：
- R4-8 remote_config 递归白名单；remote 的 /api/state、/api/status 裁剪（状态枚举 / jobs 去 message / recent 瘦身 / 无 metrics）
- R4-9 文案统一；/api/open /api/satellite 按 ID 授权（默认只放行 folder/file/url，remote.allow 放行，sun 同规则）；口令失败 per-IP
- R4-10 validate_planets_config（含真实 planets.json 与全部 presets 必须通过）；预设预览差异 + confirm: true
- R4-11 reserve_job 原子占位 / run_id / generation；迟到 finish_job 不覆盖新任务；Popen 记录 pid + 句柄
"""
from __future__ import annotations

import copy
import http.client
import json
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import ROOT, LauncherTestCase  # noqa: E402
from test_security import _TempServer  # noqa: E402


def _json_headers() -> dict:
    return {"Content-Type": "application/json"}


class RemoteConfigWhitelistTest(LauncherTestCase):
    def _rich_cfg(self) -> dict:
        return {
            "schema": 1,
            "label": "标签",
            "root": "E:\\SECRET-ROOT",
            "machine": "SECRET-MACHINE",
            "excluded": ["E:\\SECRET-EXCLUDED"],
            "blackhole": [{"planet": {"id": "bh", "cmd": "SECRET-CMD"}}],
            "gravity": {"x": 1},
            "gravities": [{"to": "x"}],
            "system": {"title": "系统标题", "subtitle": "系统副标题", "root": "E:\\SECRET-SYS", "secret": "SECRET-SYSTEM-FUTURE"},
            "sun": {
                "label": "总控台",
                "name": "太阳",
                "note": "SECRET-SUN-NOTE",
                "entry": {"type": "obsidian", "vault": "SECRET-SUN-VAULT"},
                "dblclick": {"type": "obsidian", "vault": "SECRET-SUN-VAULT"},
            },
            "tiers": {
                "standard": {"label": "行星", "size": 2.2, "color": "#7cc4ff", "secret": "SECRET-TIER-FUTURE"},
                "draft": {"label": "未点亮", "size": 1.2, "color": "#8b93a7"},
            },
            "palettes": {"classic": {"label": "经典", "color": "#ffffff", "secret": "SECRET-PALETTE-FUTURE"}},
            "planets": [
                {
                    "id": "a",
                    "name": "A",
                    "tier": "standard",
                    "orbit": 2.5,
                    "size": 1.1,
                    "color": "#ffcc00",
                    "status": "ready",
                    "path": "E:\\SECRET-PLANET-PATH",
                    "note": "SECRET-NOTE",
                    "basis": "SECRET-BASIS",
                    "palette": "classic",
                    "futureField": "SECRET-FUTURE",
                    "aliases": ["别名甲", " 别名乙 "],
                    "hidden": True,
                    "locked": True,
                    "exile": True,
                    "exiledAt": "2026-12-27",
                    "look": {
                        "glow": 0.6,
                        "pattern": "bands",
                        "ring": True,
                        "color2": "#112233",
                        "custom": "tex/secret.png",
                        "futureLook": "SECRET-LOOK-FUTURE",
                    },
                    "entry": {
                        "type": "cmd+web",
                        "cmd": "SECRET-START.cmd",
                        "html": "SECRET.html",
                        "target": "E:\\SECRET-TARGET",
                        "url": "http://127.0.0.1:8790/app",
                        "vault": "SECRET-VAULT",
                        "run": {"script": "SECRET.py", "args": ["--token", "SECRET-ARG"]},
                        "futureEntry": "SECRET-ENTRY-FUTURE",
                    },
                    "satellites": [
                        {
                            "id": "s1",
                            "name": "卫星一",
                            "path": "E:\\SECRET-SAT",
                            "note": "SECRET-SAT-NOTE",
                            "futureSat": "SECRET-SAT-FUTURE",
                        }
                    ],
                }
            ],
        }

    def test_recursive_whitelist_drops_secrets_and_future_fields(self) -> None:
        out = self.mod.remote_config(self._rich_cfg())
        raw = json.dumps(out, ensure_ascii=False)
        for secret in (
            "SECRET",
            "E:\\\\",
            '"root"',
            '"machine"',
            '"excluded"',
            '"blackhole"',
            '"gravity"',
            '"gravities"',
            '"note"',
            '"basis"',
            '"path"',
            '"cmd"',
            '"html"',
            '"target"',
            '"run"',
            '"args"',
            '"vault"',
            '"futureField"',
            '"futureLook"',
            '"futureEntry"',
            '"futureSat"',
            '"secret"',
        ):
            self.assertNotIn(secret, raw, secret)
        self.assertEqual(set(out.keys()), {"sun", "system", "tiers", "palettes", "planets"})
        self.assertEqual(out["system"], {"title": "系统标题", "subtitle": "系统副标题"})
        self.assertEqual(out["sun"]["label"], "总控台")
        self.assertEqual(out["sun"]["name"], "太阳")
        self.assertEqual(out["sun"]["dblclick"], {"type": "obsidian"})
        self.assertEqual(out["tiers"]["standard"], {"label": "行星", "size": 2.2, "color": "#7cc4ff"})
        self.assertEqual(out["palettes"]["classic"], {"label": "经典", "color": "#ffffff"})
        p = out["planets"][0]
        self.assertEqual(p["id"], "a")
        self.assertEqual(p["name"], "A")
        self.assertEqual(p["orbit"], 2.5)
        self.assertEqual(p["size"], 1.1)
        self.assertEqual(p["color"], "#ffcc00")
        self.assertEqual(p["look"], {"glow": 0.6, "pattern": "bands", "ring": True, "color2": "#112233", "custom": "tex/secret.png"})
        self.assertEqual(p["aliases"], ["别名甲", "别名乙"])
        self.assertEqual(p["entry"], {"type": "cmd+web", "url": "http://127.0.0.1:8790/app"})
        self.assertEqual(p["satellites"], [{"id": "s1", "name": "卫星一"}])
        self.assertIs(p["hidden"], True)
        self.assertIs(p["locked"], True)
        self.assertIs(p["exile"], True)
        self.assertNotIn("palette", p)

    def test_remote_state_and_status_are_trimmed(self) -> None:
        cfg = self.use_fixture()
        self.write_config(cfg)
        planet = next(p for p in cfg["planets"] if p["id"] == "demo-docs")
        self.mod.record_metric(planet, 42, "ok", "opened-folder")
        self.mod.record_recent(planet, 42)
        job = self.mod.reserve_job("demo-docs", planet)
        self.mod._jobs["demo-docs"]["message"] = "E:\\SECRET-JOB-MESSAGE"
        self.mod._jobs["demo-docs"]["run_id"] = job["run_id"]
        self.mod._jobs["demo-docs"]["proc_pid"] = 4321
        self.addCleanup(self.mod._jobs.clear)
        self.patch("port_open", lambda host, port: False)
        with _TempServer(self.mod, "remote") as server:
            for route in ("/api/state", "/api/status"):
                code, data = server.request("GET", route)
                self.assertEqual(code, 200, route)
                raw = json.dumps(data, ensure_ascii=False)
                self.assertTrue(data.get("remote"), route)
                self.assertNotIn("metrics", data, route)
                self.assertNotIn("metrics", raw, route)
                self.assertNotIn("blackhole", raw, route)
                self.assertNotIn("SECRET", raw, route)
                self.assertNotIn(str(self.tmp), raw, route)
                self.assertNotIn("E:\\\\", raw, route)
                self.assertIn("remoteAllow", data, route)
                allowed = {"up", "down", "unknown", "draft", "error"}
                self.assertTrue(all(isinstance(v, str) and v in allowed for v in data["runtime"].values()), data["runtime"])
                job_out = data["jobs"]["demo-docs"]
                self.assertEqual(set(job_out.keys()), {"id", "name", "state", "ok", "started_at", "finished_at"})
                self.assertNotIn("message", job_out)
                self.assertNotIn("run_id", job_out)
                self.assertNotIn("proc_pid", job_out)
                self.assertNotIn("generation", job_out)
                self.assertEqual(data["recent"][0]["id"], "demo-docs")
                self.assertEqual(set(data["recent"][0].keys()), {"id", "name", "ts", "open_ms"})
                self.assertNotIn("result", data["recent"][0])
        # 本机请求仍保持原形状（含 metrics / 带 structure 的 runtime）
        with _TempServer(self.mod, "local") as server:
            code, data = server.request("GET", "/api/status")
            self.assertEqual(code, 200)
            self.assertIn("metrics", data)
            self.assertFalse(data.get("remote"))
            self.assertNotIn("remoteAllow", data)
            self.assertEqual(self.mod.job_snapshot()["demo-docs"]["message"], "E:\\SECRET-JOB-MESSAGE")

    def test_remote_config_broken_payload_is_generic(self) -> None:
        cfg = self.use_fixture()
        self.write_config(cfg)
        self.mod.CONFIG_PATH.write_text("{坏掉的 json", encoding="utf-8")
        with _TempServer(self.mod, "remote") as server:
            code, data = server.request("GET", "/api/state")
            self.assertEqual(code, 500)
            self.assertEqual(data.get("code"), "config-broken")
            self.assertEqual(data.get("backups"), [])
            self.assertNotIn(str(self.tmp), json.dumps(data, ensure_ascii=False))
            self.assertNotIn("planets.json", data.get("message", ""))


class RemoteAuthorizationTest(LauncherTestCase):
    def _post(self, server, path: str, payload: dict):
        return server.request("POST", path, body=json.dumps(payload), headers=_json_headers())

    def test_wording_is_unified(self) -> None:
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "solar-system.js").read_text(encoding="utf-8")
        self.assertIn("手机端：只看状态 + 叫电脑打开；不能改配置", html)
        self.assertNotIn("手机只读", html)
        self.assertNotIn("手机端只读", js)
        self.use_fixture()
        with _TempServer(self.mod, "remote") as server:
            code, data = self._post(server, "/api/edit/planet", {"planet": {"id": "x"}})
            self.assertEqual(code, 403)
            self.assertIn("手机端", data.get("message", ""))
            self.assertIn("不能改配置", data.get("message", ""))
            self.assertNotIn("只读", data.get("message", ""))
            code, data = server.request("GET", "/api/config/backups")
            self.assertEqual(code, 403)

    def test_open_blocks_cmd_web_by_default(self) -> None:
        cfg = self.use_fixture()
        self.write_config(cfg)
        calls = []
        self.patch("open_planet", lambda p, c: calls.append(p["id"]) or {"ok": True, "message": "已打开"})
        with _TempServer(self.mod, "remote") as server:
            code, data = self._post(server, "/api/open", {"id": "demo-svc"})
            self.assertEqual(code, 403)
            self.assertEqual(data.get("code"), "forbidden-remote")
            self.assertIn("该入口需在电脑上打开", data.get("message", ""))
            self.assertEqual(calls, [])

    def test_open_allows_folder_and_hidden_is_denied(self) -> None:
        cfg = self.use_fixture()
        self.write_config(cfg)
        calls = []
        self.patch("open_planet", lambda p, c: calls.append(p["id"]) or {"ok": True, "message": "已打开"})
        with _TempServer(self.mod, "remote") as server:
            code, data = self._post(server, "/api/open", {"id": "demo-docs"})
            self.assertEqual(code, 200, data)
            self.assertTrue(data.get("ok"))
            self.assertEqual(calls, ["demo-docs"])
            # hidden 照旧不可见、不可遥控
            cfg2 = self.use_fixture()
            for p in cfg2["planets"]:
                if p["id"] == "demo-web":
                    p["hidden"] = True
            self.write_config(cfg2)
            code, data = self._post(server, "/api/open", {"id": "demo-web"})
            self.assertEqual(code, 403)
            self.assertEqual(calls, ["demo-docs"])

    def test_remote_allow_releases_cmd_web_and_sun(self) -> None:
        cfg = self.use_fixture()
        cfg["remote"] = {"allow": ["demo-svc", "sun"]}
        cfg["sun"]["dblclick"] = {"type": "obsidian", "vault": "秘密库"}
        self.write_config(cfg)
        calls = []
        self.patch("open_planet", lambda p, c: calls.append(p["id"]) or {"ok": True, "message": "已打开"})
        with _TempServer(self.mod, "remote") as server:
            code, data = self._post(server, "/api/open", {"id": "demo-svc"})
            self.assertEqual(code, 200, data)
            code, data = self._post(server, "/api/open", {"id": "sun", "action": "dblclick"})
            self.assertEqual(code, 200, data)
            code, data = server.request("GET", "/api/state")
            self.assertEqual(code, 200)
            self.assertEqual(data.get("remoteAllow"), ["demo-svc", "sun"])
        self.assertEqual(calls, ["demo-svc", "sun"])

    def test_sun_obsidian_is_denied_by_default(self) -> None:
        cfg = self.use_fixture()
        cfg["sun"]["dblclick"] = {"type": "obsidian", "vault": "秘密库"}
        self.write_config(cfg)
        self.patch("open_planet", lambda p, c: {"ok": True, "message": "不应被调用"})
        with _TempServer(self.mod, "remote") as server:
            code, data = self._post(server, "/api/open", {"id": "sun", "action": "dblclick"})
            self.assertEqual(code, 403)
            self.assertEqual(data.get("code"), "forbidden-remote")
            self.assertIn("该入口需在电脑上打开", data.get("message", ""))

    def test_satellite_follows_planet_authorization(self) -> None:
        cfg = self.use_fixture()
        planet = next(p for p in cfg["planets"] if p["id"] == "demo-web")
        sat = planet["satellites"][0]
        # demo-web 是 file 类型（默认允许），先把入口改成 cmd+web 验证拦截；再加 remote.allow 放行
        planet["entry"] = {"type": "cmd+web", "url": "http://127.0.0.1:1/"}
        self.write_config(cfg)
        calls = []
        self.patch("open_satellite", lambda c, pid, sid: calls.append((pid, sid)) or {"ok": True, "message": "已打开卫星"})
        with _TempServer(self.mod, "remote") as server:
            code, data = self._post(server, "/api/satellite", {"id": "demo-web", "satellite": sat["id"]})
            self.assertEqual(code, 403)
            self.assertEqual(calls, [])
            cfg["remote"] = {"allow": ["demo-web"]}
            self.write_config(cfg)
            code, data = self._post(server, "/api/satellite", {"id": "demo-web", "satellite": sat["id"]})
            self.assertEqual(code, 200, data)
            self.assertEqual(calls, [("demo-web", sat["id"])])


class PerIpAuthTest(LauncherTestCase):
    def _handler(self, ip: str):
        h = object.__new__(self.mod.Handler)
        h.client_address = (ip, 12345)
        h.calls = []
        h._send_json = lambda payload, code=200, headers=None: h.calls.append((code, payload, headers or {}))
        return h

    def test_failures_are_isolated_per_ip(self) -> None:
        self.patch("_auth_code", "123456")
        self.addCleanup(self.mod._auth_tokens.clear)
        a = self._handler("10.0.0.1")
        for _ in range(5):
            self.mod.Handler._handle_auth(a, {"code": "999999"})
        self.assertEqual([c[0] for c in a.calls], [401] * 5)
        self.mod.Handler._handle_auth(a, {"code": "123456"})
        self.assertEqual(a.calls[-1][0], 429)   # A 已被锁，输入正确也不放行
        b = self._handler("10.0.0.2")
        self.mod.Handler._handle_auth(b, {"code": "000000"})
        self.assertEqual(b.calls[-1][0], 401)
        self.mod.Handler._handle_auth(b, {"code": "123456"})
        self.assertEqual(b.calls[-1][0], 200)   # 另一台设备不受 A 影响，错 1 次后正确即可
        self.assertIn("Set-Cookie", b.calls[-1][2])
        # A 的锁过期后自动恢复
        self.mod._auth_lock_by_ip["10.0.0.1"] = time.time() - 1
        self.mod.Handler._handle_auth(a, {"code": "123456"})
        self.assertEqual(a.calls[-1][0], 200)


class ValidatorTest(LauncherTestCase):
    def test_existing_config_and_all_presets_pass(self) -> None:
        cfg_file = ROOT / "planets.json"
        if not cfg_file.is_file():
            self.skipTest("本机私有 planets.json 不在当前目录（发布副本 / CI 只跑虚构 fixture）")
        files = [cfg_file] + sorted((ROOT / "presets").glob("*.json"))
        self.assertGreaterEqual(len(files), 1)
        for path in files:
            data = json.loads(path.read_text(encoding="utf-8"))
            ok, errs, normalized = self.mod.validate_planets_config(data)
            self.assertTrue(ok, f"{path.name}: {errs[:3]}")
            self.assertEqual(errs, [])
            self.assertEqual(len(normalized["planets"]), len(data["planets"]))

    def test_fixture_passes_and_normalized_is_a_copy(self) -> None:
        cfg = self.use_fixture()
        ok, errs, normalized = self.mod.validate_planets_config(cfg)
        self.assertTrue(ok, errs)
        self.assertIsNot(normalized, cfg)
        self.assertIsNot(normalized["planets"], cfg["planets"])

    def test_duplicate_id_port_nan_empty_nested_rejected(self) -> None:
        base = self.use_fixture()

        dup = copy.deepcopy(base)
        dup["planets"].append(copy.deepcopy(dup["planets"][0]))
        ok, errs, _ = self.mod.validate_planets_config(dup)
        self.assertFalse(ok)
        self.assertTrue(any("重复" in e for e in errs), errs)

        bad_port = copy.deepcopy(base)
        for p in bad_port["planets"]:
            if p["id"] == "demo-svc":
                p["entry"]["url"] = "http://127.0.0.1:99999/"
        ok, errs, _ = self.mod.validate_planets_config(bad_port)
        self.assertFalse(ok)
        self.assertTrue(any("端口" in e for e in errs), errs)

        bad_port2 = copy.deepcopy(base)
        for p in bad_port2["planets"]:
            if p["id"] == "demo-svc":
                p["entry"]["url"] = "http://127.0.0.1:abc/"
        ok, errs, _ = self.mod.validate_planets_config(bad_port2)
        self.assertFalse(ok)
        self.assertTrue(any("端口" in e for e in errs), errs)

        nan = copy.deepcopy(base)
        nan["planets"][0]["orbit"] = float("nan")
        ok, errs, _ = self.mod.validate_planets_config(nan)
        self.assertFalse(ok)
        self.assertTrue(any("有限数字" in e for e in errs), errs)

        empty_name = copy.deepcopy(base)
        empty_name["planets"][0]["name"] = ""
        ok, errs, _ = self.mod.validate_planets_config(empty_name)
        self.assertFalse(ok)
        self.assertTrue(any("名称" in e for e in errs), errs)

        bad_run = copy.deepcopy(base)
        for p in bad_run["planets"]:
            if p["id"] == "demo-svc":
                p["entry"]["run"] = "不是对象"
        ok, errs, _ = self.mod.validate_planets_config(bad_run)
        self.assertFalse(ok)
        self.assertTrue(any("run" in e for e in errs), errs)

        bad_look = copy.deepcopy(base)
        bad_look["planets"][0]["look"] = "不是对象"
        ok, errs, _ = self.mod.validate_planets_config(bad_look)
        self.assertFalse(ok)
        self.assertTrue(errs)

        bad_sats = copy.deepcopy(base)
        bad_sats["planets"][0]["satellites"] = "不是列表"
        ok, errs, _ = self.mod.validate_planets_config(bad_sats)
        self.assertFalse(ok)
        self.assertTrue(errs)

    def test_save_config_rejects_invalid_without_touching_disk(self) -> None:
        cfg = self.use_fixture()
        self.write_config(cfg)
        before = self.mod.CONFIG_PATH.read_bytes()
        bad = copy.deepcopy(cfg)
        bad["planets"].append(copy.deepcopy(bad["planets"][0]))
        ok, msg, code = self.mod.save_config(bad)
        self.assertFalse(ok)
        self.assertEqual(code, "invalid-config")
        self.assertIn("校验失败", msg)
        self.assertEqual(self.mod.CONFIG_PATH.read_bytes(), before)
        self.assertFalse(self.mod.BACKUP_DIR.exists())


class PresetFlowTest(LauncherTestCase):
    def _write_preset(self, name: str, data: dict | str) -> None:
        self.mod.PRESETS_DIR.mkdir(exist_ok=True)
        path = self.mod.PRESETS_DIR / f"{name}.json"
        if isinstance(data, str):
            path.write_text(data, encoding="utf-8")
        else:
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def _preset_cfg(self) -> dict:
        cfg = self.use_fixture()
        cfg["preset"] = "next"
        for p in cfg["planets"]:
            if p["id"] == "demo-svc":
                p["entry"]["cmd"] = "新服务.cmd"
                p["entry"]["url"] = "http://127.0.0.1:9876/"
            if p["id"] == "demo-docs":
                p["path"] = "E:\\预设路径\\docs"
        cfg["planets"].append(
            {
                "id": "new-cmd",
                "name": "新脚本星",
                "tier": "standard",
                "orbit": 3.1,
                "size": 1.0,
                "color": "#ffffff",
                "entry": {"type": "cmd", "cmd": "新脚本.cmd"},
            }
        )
        cfg["planets"] = [p for p in cfg["planets"] if p["id"] != "1"]
        return cfg

    def test_preview_diff_confirm_and_apply(self) -> None:
        current = self.use_fixture()
        self.write_config(current)
        before = self.mod.CONFIG_PATH.read_bytes()
        self._write_preset("next", self._preset_cfg())
        with _TempServer(self.mod, "local") as server:
            code, data = server.request(
                "POST", "/api/presets/preview", body=json.dumps({"name": "next"}), headers=_json_headers()
            )
            self.assertEqual(code, 200, data)
            self.assertTrue(data.get("ok"))
            diff = data.get("diff") or {}
            self.assertIn("new-cmd", diff.get("added", []))
            self.assertIn("1", diff.get("removed", []))
            self.assertTrue(any(it["id"] == "new-cmd" and it["field"] == "entry.cmd" for it in diff.get("commands", [])))
            self.assertTrue(any(it["id"] == "demo-docs" and it["field"] == "path" for it in diff.get("paths", [])))
            self.assertTrue(any(it["id"] == "demo-svc" and it["field"] == "entry.url" for it in diff.get("urls", [])))
            self.assertIn("启动命令", data.get("warning", ""))
            self.assertEqual(self.mod.CONFIG_PATH.read_bytes(), before)

            code, data = server.request(
                "POST", "/api/presets/apply", body=json.dumps({"name": "next"}), headers=_json_headers()
            )
            self.assertEqual(code, 400)
            self.assertEqual(data.get("code"), "confirm-required")
            self.assertEqual(self.mod.CONFIG_PATH.read_bytes(), before)

            code, data = server.request(
                "POST", "/api/presets/apply", body=json.dumps({"name": "next", "confirm": True}), headers=_json_headers()
            )
            self.assertEqual(code, 200, data)
            self.assertTrue(data.get("ok"))
            self.assertIn("diff", data)
            self.assertEqual(self.mod.CONFIG_PATH.read_bytes() != before, True)
            saved = self.mod.load_config()
            self.assertEqual(saved.get("preset"), "next")
            self.assertTrue(any(p["id"] == "new-cmd" for p in saved["planets"]))
            self.assertTrue(any(b.name.startswith("planets.") for b in self.mod.BACKUP_DIR.glob("planets.*.json")))

    def test_invalid_presets_return_400_and_dont_write(self) -> None:
        current = self.use_fixture()
        self.write_config(current)
        before = self.mod.CONFIG_PATH.read_bytes()
        bad_port = self._preset_cfg()
        for p in bad_port["planets"]:
            if p["id"] == "demo-svc":
                p["entry"]["url"] = "http://127.0.0.1:99999/"
        self._write_preset("bad-port", bad_port)
        dup = self._preset_cfg()
        dup["planets"].append(copy.deepcopy(dup["planets"][0]))
        self._write_preset("dup", dup)
        nan_preset = self._preset_cfg()
        nan_preset["planets"][0]["orbit"] = float("nan")
        self.mod.PRESETS_DIR.mkdir(exist_ok=True)
        (self.mod.PRESETS_DIR / "nan.json").write_text(json.dumps(nan_preset, ensure_ascii=False), encoding="utf-8")
        with _TempServer(self.mod, "local") as server:
            for name, token in (("bad-port", "端口"), ("dup", "重复"), ("nan", "有限数字")):
                code, data = server.request(
                    "POST", "/api/presets/preview", body=json.dumps({"name": name}), headers=_json_headers()
                )
                self.assertEqual(code, 400, name)
                self.assertEqual(data.get("code"), "invalid-config", name)
                self.assertIn(token, data.get("message", ""), name)
                code, data = server.request(
                    "POST",
                    "/api/presets/apply",
                    body=json.dumps({"name": name, "confirm": True}),
                    headers=_json_headers(),
                )
                self.assertEqual(code, 400, name)
                self.assertEqual(data.get("code"), "invalid-config", name)
            self.assertEqual(self.mod.CONFIG_PATH.read_bytes(), before)

    def test_restore_runs_unified_validation(self) -> None:
        cfg = self.use_fixture()
        self.write_config(cfg)
        before = self.mod.CONFIG_PATH.read_bytes()
        self.mod.BACKUP_DIR.mkdir(exist_ok=True)
        bad = self._preset_cfg()
        bad["planets"].append(copy.deepcopy(bad["planets"][0]))
        backup = self.mod.BACKUP_DIR / "planets.20261227-030000.json"
        backup.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
        with _TempServer(self.mod, "local") as server:
            code, data = server.request(
                "POST",
                "/api/config/restore",
                body=json.dumps({"file": backup.name, "confirm": True}),
                headers=_json_headers(),
            )
            self.assertEqual(code, 400, data)
            self.assertEqual(data.get("code"), "invalid-config")
            self.assertIn("重复", data.get("message", ""))
        self.assertEqual(self.mod.CONFIG_PATH.read_bytes(), before)


class JobAtomicityTest(LauncherTestCase):
    def test_finish_job_with_stale_run_id_does_not_overwrite(self) -> None:
        job1 = self.mod.reserve_job("p", {"name": "P"})
        self.assertTrue(self.mod.finish_job("p", {"ok": True, "message": "第一次"}, job1["run_id"]))
        job2 = self.mod.reserve_job("p", {"name": "P"})
        self.assertEqual(job2["generation"], 2)
        self.assertFalse(self.mod.finish_job("p", {"ok": False, "message": "迟到线程"}, job1["run_id"]))
        snap = self.mod.job_snapshot()["p"]
        self.assertEqual(snap["run_id"], job2["run_id"])
        self.assertEqual(snap["state"], "starting")

    def test_launch_cmd_records_proc_pid_and_handle(self) -> None:
        cmd_path = self.tmp / "演示.cmd"
        cmd_path.write_text("@echo off\r\n", encoding="utf-8")

        class _FakeProc:
            pid = 43210

        fake = _FakeProc()
        saved_popen = self.mod.subprocess.Popen
        self.mod.subprocess.Popen = lambda *a, **k: fake
        self.addCleanup(setattr, self.mod.subprocess, "Popen", saved_popen)
        job = self.mod.reserve_job("p", {"name": "P"})
        self.mod._set_current_job(job)
        try:
            ok, msg = self.mod.launch_cmd(cmd_path)
        finally:
            self.mod._set_current_job(None)
        self.assertTrue(ok, msg)
        self.assertEqual(self.mod.job_snapshot()["p"]["proc_pid"], 43210)
        self.assertIs(self.mod._proc_handles[job["run_id"]], fake)

    def test_concurrent_http_open_only_starts_once(self) -> None:
        cfg = self.use_fixture()
        self.write_config(cfg)
        self.patch("needs_wait", lambda planet: True)
        started = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)
        calls = []

        def _fake_open(p, c):
            calls.append(p["id"])
            started.set()
            release.wait(5)
            return {"ok": True, "action": "started", "message": "已启动"}

        self.patch("open_planet", _fake_open)
        results = []
        lock = threading.Lock()
        barrier = threading.Barrier(6)
        with _TempServer(self.mod, "local") as server:
            def _client():
                barrier.wait()
                code, data = server.request(
                    "POST", "/api/open", body=json.dumps({"id": "demo-svc"}), headers=_json_headers()
                )
                with lock:
                    results.append((code, data))

            threads = [threading.Thread(target=_client) for _ in range(6)]
            for t in threads:
                t.start()
            self.assertTrue(started.wait(2), "后台启动线程没有跑起来")
            for t in threads:
                t.join(timeout=5)
            codes = sorted(code for code, _ in results)
            self.assertEqual(codes, [200, 409, 409, 409, 409, 409])
            self.assertTrue(any(data.get("accepted") for code, data in results if code == 200))
            release.set()
            deadline = time.time() + 3
            while time.time() < deadline:
                if self.mod.job_snapshot()["demo-svc"]["state"] == "done":
                    break
                time.sleep(0.02)
            snap = self.mod.job_snapshot()["demo-svc"]
            self.assertEqual(snap["state"], "done")
            self.assertEqual(snap["generation"], 1)
            self.assertTrue(snap["ok"])
        self.assertEqual(calls, ["demo-svc"])


if __name__ == "__main__":
    unittest.main()
