# -*- coding: utf-8 -*-
"""写入可靠性、配置恢复、输入边界、判活与跨进程写保护（R4-3…R4-7）。

覆盖：
- R4-3 备份失败即中止写入（单元 + HTTP 两层）
- R4-4 配置坏了：/api/state 回 500 + code=config-broken + 备份列表；/api/config/backups、/api/config/restore
- R4-5 probe_port 三态（none / solar / other）
- R4-6 请求体 411 / 413 / 400；黑洞清空 / 彻底销毁要 confirm；中文口令不 500；单颗行星异常隔离
- R4-7 单实例锁；rev 乐观锁（conflict）；唯一临时文件
- 四个基础安全响应头
"""
from __future__ import annotations

import http.client
import json
import os
import socket
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import LauncherTestCase  # noqa: E402
from test_security import _TempServer  # noqa: E402

JSON_HEAD = {"Content-Type": "application/json"}


class BackupAbortTest(LauncherTestCase):
    """R4-3：备份失败 → 中止写入，原配置一个字节都不动。"""

    def test_save_aborts_when_backup_dir_is_a_file(self) -> None:
        self.use_fixture()
        before = self.mod.CONFIG_PATH.read_bytes()
        self.mod.BACKUP_DIR.write_text("我是文件，不是目录", encoding="utf-8")
        ok, err, code = self.mod.save_config(self.mod.load_config())
        self.assertFalse(ok)
        self.assertEqual(code, "backup-failed")
        self.assertIn("备份失败", err)
        self.assertEqual(self.mod.CONFIG_PATH.read_bytes(), before)

    def test_backup_failure_over_http_writes_nothing(self) -> None:
        self.use_fixture()
        before = self.mod.CONFIG_PATH.read_bytes()
        self.mod.BACKUP_DIR.write_text("我是文件，不是目录", encoding="utf-8")
        with _TempServer(self.mod, "local") as server:
            code, data = server.request(
                "POST",
                "/api/edit/flags",
                body=json.dumps({"id": "demo-docs", "locked": True}),
                headers=JSON_HEAD,
            )
        self.assertEqual(code, 500)
        self.assertFalse(data.get("ok"))
        self.assertEqual(data.get("code"), "backup-failed")
        self.assertIn("备份失败", data.get("message", ""))
        self.assertEqual(self.mod.CONFIG_PATH.read_bytes(), before)


class ConfigRevTest(LauncherTestCase):
    """R4-7：rev 乐观锁。"""

    def test_first_save_adds_rev_then_increments(self) -> None:
        cfg = self.use_fixture()
        self.assertNotIn("rev", cfg)
        ok, err, _code = self.mod.save_config(cfg)
        self.assertTrue(ok, err)
        self.assertEqual(self.mod.load_config()["rev"], 1)
        ok, err, _code = self.mod.save_config(self.mod.load_config())
        self.assertTrue(ok, err)
        self.assertEqual(self.mod.load_config()["rev"], 2)

    def test_stale_rev_is_reported_as_conflict(self) -> None:
        self.use_fixture()
        self.assertTrue(self.mod.save_config(self.mod.load_config())[0])   # rev 1
        stale = self.mod.load_config()                                     # 读到 rev 1
        other = self.mod.load_config()
        other["label"] = "别人改的"
        self.assertTrue(self.mod.save_config(other)[0])                    # rev 2
        stale["label"] = "我手里这份是旧的"
        ok, err, code = self.mod.save_config(stale)
        self.assertFalse(ok)
        self.assertEqual(code, "conflict")
        self.assertIn("被改动", err)
        self.assertEqual(self.mod.load_config()["label"], "别人改的")

    def test_cfg_without_rev_skips_cas(self) -> None:
        # 老配置（没有 rev 字段）第一次写入不做 CAS，照样成功
        old = self.use_fixture()
        self.assertTrue(self.mod.save_config(old)[0])
        self.assertTrue(self.mod.save_config(old)[0])   # 同一份 dict 已经带上 rev，仍能写
        self.assertEqual(self.mod.load_config()["rev"], 2)

    def test_no_tmp_left_after_save(self) -> None:
        self.use_fixture()
        self.assertTrue(self.mod.save_config(self.mod.load_config())[0])
        self.assertEqual(list(self.tmp.glob("planets.json.*.tmp")), [])


class BodyBoundaryTest(LauncherTestCase):
    """R4-6：请求体边界 411 / 413 / 400。"""

    def test_empty_body_is_411(self) -> None:
        self.use_fixture()
        with _TempServer(self.mod, "local") as server:
            code, data = server.request("POST", "/api/edit/flags", body="", headers=JSON_HEAD)
        self.assertEqual(code, 411)
        self.assertEqual(data.get("code"), "length-required")

    def test_broken_json_is_400(self) -> None:
        self.use_fixture()
        with _TempServer(self.mod, "local") as server:
            code, data = server.request("POST", "/api/edit/flags", body=b"{ broken", headers=JSON_HEAD)
        self.assertEqual(code, 400)
        self.assertEqual(data.get("code"), "bad-json")

    def test_non_object_json_is_400(self) -> None:
        self.use_fixture()
        with _TempServer(self.mod, "local") as server:
            code, data = server.request("POST", "/api/edit/flags", body="[1, 2, 3]", headers=JSON_HEAD)
        self.assertEqual(code, 400)
        self.assertEqual(data.get("code"), "bad-json")

    def test_too_large_body_is_413(self) -> None:
        self.use_fixture()
        big = json.dumps({"pad": "x" * (self.mod.JSON_BODY_LIMIT + 100)})
        with _TempServer(self.mod, "local") as server:
            code, data = server.request("POST", "/api/edit/flags", body=big, headers=JSON_HEAD)
        self.assertEqual(code, 413)
        self.assertEqual(data.get("code"), "too-large")

    def test_normal_post_still_works(self) -> None:
        self.use_fixture()
        with _TempServer(self.mod, "local") as server:
            code, data = server.request(
                "POST",
                "/api/edit/flags",
                body=json.dumps({"id": "demo-docs", "locked": True}),
                headers=JSON_HEAD,
            )
        self.assertEqual(code, 200)
        self.assertTrue(data.get("ok"))
        self.assertTrue(self.mod.load_config()["planets"][0].get("locked"))


class ConfirmRequiredTest(LauncherTestCase):
    """R4-6：黑洞清空 / 彻底销毁必须带 confirm: true。"""

    def test_empty_without_confirm_is_400(self) -> None:
        self.use_fixture()
        with _TempServer(self.mod, "local") as server:
            code, data = server.request("POST", "/api/blackhole/empty", body="{}", headers=JSON_HEAD)
        self.assertEqual(code, 400)
        self.assertEqual(data.get("code"), "confirm-required")

    def test_purge_without_confirm_is_400(self) -> None:
        self.use_fixture()
        with _TempServer(self.mod, "local") as server:
            code, data = server.request(
                "POST",
                "/api/blackhole/purge",
                body=json.dumps({"key": "任意"}),
                headers=JSON_HEAD,
            )
        self.assertEqual(code, 400)
        self.assertEqual(data.get("code"), "confirm-required")

    def test_confirm_get_through_to_the_real_handler(self) -> None:
        self.use_fixture()   # 示例配置的回收站是空的 → 业务层 400「回收站里没有可清空的星球」
        with _TempServer(self.mod, "local") as server:
            code, data = server.request(
                "POST",
                "/api/blackhole/empty",
                body=json.dumps({"confirm": True}),
                headers=JSON_HEAD,
            )
        self.assertEqual(code, 400)
        self.assertNotEqual(data.get("code"), "confirm-required")


class AuthBoundaryTest(LauncherTestCase):
    """R4-6：口令比较传 bytes，中文口令正常回 401，不再 500。"""

    def test_non_ascii_code_is_401_not_500(self) -> None:
        self.use_fixture()
        self.mod.LAN_ENABLED = True
        self.addCleanup(setattr, self.mod, "LAN_ENABLED", False)
        self.mod._auth_code = "123456"
        self.addCleanup(setattr, self.mod, "_auth_code", "")
        self.mod._auth_fails = 0
        self.mod._auth_lock_until = 0.0
        self.addCleanup(setattr, self.mod, "_auth_fails", 0)
        self.addCleanup(setattr, self.mod, "_auth_lock_until", 0.0)
        with _TempServer(self.mod, "guest") as server:
            code, data = server.request(
                "POST",
                "/api/auth",
                body=json.dumps({"code": "中文口令"}),
                headers=JSON_HEAD,
            )
        self.assertEqual(code, 401)
        self.assertFalse(data.get("ok"))

    def test_empty_auth_body_is_411(self) -> None:
        self.use_fixture()
        self.mod.LAN_ENABLED = True
        self.addCleanup(setattr, self.mod, "LAN_ENABLED", False)
        self.mod._auth_code = "123456"
        self.addCleanup(setattr, self.mod, "_auth_code", "")
        with _TempServer(self.mod, "guest") as server:
            code, data = server.request("POST", "/api/auth", body="", headers=JSON_HEAD)
        self.assertEqual(code, 411)
        self.assertEqual(data.get("code"), "length-required")


class ConfigBrokenTest(LauncherTestCase):
    """R4-4：配置坏了要能读得懂、有路可回。"""

    def _make_one_backup(self) -> dict:
        self.use_fixture()
        self.assertTrue(self.mod.save_config(self.mod.load_config())[0])   # 写前备份一份好的
        return json.loads(self.mod.CONFIG_PATH.read_text(encoding="utf-8"))

    def test_state_reports_config_broken_with_backups(self) -> None:
        good = self._make_one_backup()
        self.mod.CONFIG_PATH.write_text("{ 坏了", encoding="utf-8")
        with _TempServer(self.mod, "local") as server:
            code, data = server.request("GET", "/api/state")
        self.assertEqual(code, 500)
        self.assertEqual(data.get("code"), "config-broken")
        self.assertEqual(data.get("reason"), "syntax")
        self.assertIn("JSON", data.get("message", ""))
        backups = data.get("backups") or []
        self.assertTrue(backups)
        self.assertTrue(backups[0].get("parseable"))
        self.assertEqual(backups[0].get("planets"), len(good["planets"]))
        self.assertTrue(backups[0].get("names"))

    def test_status_and_presets_also_report_config_broken(self) -> None:
        self._make_one_backup()
        self.mod.CONFIG_PATH.write_text("{ 坏了", encoding="utf-8")
        with _TempServer(self.mod, "local") as server:
            code_s, data_s = server.request("GET", "/api/status")
            code_p, data_p = server.request("GET", "/api/presets")
        self.assertEqual(code_s, 500)
        self.assertEqual(data_s.get("code"), "config-broken")
        self.assertEqual(code_p, 500)
        self.assertEqual(data_p.get("code"), "config-broken")

    def test_missing_config_is_reported_not_silently_emptied(self) -> None:
        with _TempServer(self.mod, "local") as server:
            code, data = server.request("GET", "/api/state")
        self.assertEqual(code, 500)
        self.assertEqual(data.get("code"), "config-broken")
        self.assertEqual(data.get("reason"), "missing")
        self.assertFalse(self.mod.CONFIG_PATH.exists())   # 不静默建空配置

    def test_backups_listing_and_restore(self) -> None:
        good = self._make_one_backup()
        self.mod.CONFIG_PATH.write_text("{ 坏了", encoding="utf-8")
        with _TempServer(self.mod, "local") as server:
            code, listing = server.request("GET", "/api/config/backups")
            self.assertEqual(code, 200)
            items = listing.get("backups") or []
            self.assertTrue(items)
            name = [it for it in items if it.get("parseable")][0]["name"]

            code_ng, data_ng = server.request(
                "POST", "/api/config/restore", body=json.dumps({"file": name}), headers=JSON_HEAD
            )
            self.assertEqual(code_ng, 400)
            self.assertEqual(data_ng.get("code"), "confirm-required")

            code_ok, data_ok = server.request(
                "POST",
                "/api/config/restore",
                body=json.dumps({"file": name, "confirm": True}),
                headers=JSON_HEAD,
            )
        self.assertEqual(code_ok, 200, data_ok)
        self.assertTrue(data_ok.get("ok"))
        restored = json.loads(self.mod.CONFIG_PATH.read_text(encoding="utf-8"))
        self.assertEqual(restored["label"], good["label"])
        self.assertEqual(len(restored["planets"]), len(good["planets"]))
        # 坏文件留了副本
        self.assertTrue(list(self.tmp.glob("planets.json.corrupt-*")))
        # 恢复后 /api/state 能正常读
        with _TempServer(self.mod, "local") as server:
            code, state = server.request("GET", "/api/state")
        self.assertEqual(code, 200)
        self.assertIn("config", state)

    def test_restore_rejects_bad_file_names_and_missing(self) -> None:
        self._make_one_backup()
        with _TempServer(self.mod, "local") as server:
            for bad in ("../planets.json", "", "a/b.json", "planets.whatever.json", "planets.json"):
                code, data = server.request(
                    "POST",
                    "/api/config/restore",
                    body=json.dumps({"file": bad, "confirm": True}),
                    headers=JSON_HEAD,
                )
                self.assertEqual(code, 400, bad)
            for missing in ("planets.19990101-000000.json", "planets.19990101-000000-9.json"):
                code, data = server.request(
                    "POST",
                    "/api/config/restore",
                    body=json.dumps({"file": missing, "confirm": True}),
                    headers=JSON_HEAD,
                )
                self.assertEqual(code, 404, missing)

    def test_remote_cannot_list_or_restore_backups(self) -> None:
        self._make_one_backup()
        with _TempServer(self.mod, "remote") as server:
            code, _ = server.request("GET", "/api/config/backups")
            self.assertEqual(code, 403)
            code2, _ = server.request(
                "POST",
                "/api/config/restore",
                body=json.dumps({"file": "planets.20260101-000000.json", "confirm": True}),
                headers=JSON_HEAD,
            )
            self.assertEqual(code2, 403)


class ProbePortTest(LauncherTestCase):
    """R4-5：判活看协议不看端口。"""

    def test_none_when_nothing_listens(self) -> None:
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        self.assertEqual(self.mod.probe_port(port), "none")

    def test_solar_when_version_protocol_matches(self) -> None:
        self.use_fixture()
        with _TempServer(self.mod, "local") as server:
            self.assertEqual(self.mod.probe_port(server.port), "solar")
            self.assertTrue(self.mod.already_running(server.port))

    def test_other_when_port_answers_garbage(self) -> None:
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]

        def _accept_once() -> None:
            try:
                conn, _ = srv.accept()
                conn.sendall(b"HELLO not http\r\n")
                conn.close()
            except OSError:
                pass

        threading.Thread(target=_accept_once, daemon=True).start()
        self.addCleanup(srv.close)
        self.assertEqual(self.mod.probe_port(port), "other")


class InstanceLockTest(LauncherTestCase):
    """R4-7：单实例锁。"""

    def _cleanup_lock(self) -> None:
        try:
            self.mod.release_instance_lock()
        except Exception:
            pass

    def test_second_acquire_in_same_process_fails(self) -> None:
        self.addCleanup(self._cleanup_lock)
        ok, msg = self.mod.acquire_instance_lock()
        self.assertTrue(ok, msg)
        ok2, msg2 = self.mod.acquire_instance_lock()
        self.assertFalse(ok2)
        self.assertTrue(msg2)
        self.mod.release_instance_lock()
        ok3, msg3 = self.mod.acquire_instance_lock()
        self.assertTrue(ok3, msg3)

    def test_os_lock_rejects_second_handle(self) -> None:
        if os.name != "nt":
            self.skipTest("POSIX 的 fcntl.lockf 按进程加锁，同进程内验证不了第二把锁")
        self.addCleanup(self._cleanup_lock)
        ok, msg = self.mod.acquire_instance_lock()
        self.assertTrue(ok, msg)
        held = self.mod._instance_lock_fh
        self.mod._instance_lock_fh = None   # 骗过进程内短路，直接试 OS 锁
        ok2, _msg2 = self.mod.acquire_instance_lock()
        self.mod._instance_lock_fh = held
        self.assertFalse(ok2)


class RuntimeIsolationTest(LauncherTestCase):
    """R4-6：单颗行星的配置异常不拖垮 /api/state 与 /api/status。"""

    def test_invalid_port_url_returns_none(self) -> None:
        self.assertIsNone(self.mod.url_port("http://127.0.0.1:99999/"))

    def test_one_planet_failure_is_isolated(self) -> None:
        cfg = self.use_fixture()
        real = self.mod.runtime_for

        def boom(planet, config):
            if planet.get("id") == "demo-docs":
                raise RuntimeError("故意炸一下")
            return real(planet, config)

        self.patch("runtime_for", boom)
        data = self.mod.all_runtime(cfg, fresh=True)
        self.assertEqual(data["demo-docs"].get("status"), "error")
        self.assertIn("exists", data["demo-docs"])
        self.assertIn("demo-web", data)

    def test_state_endpoint_survives_one_bad_planet(self) -> None:
        cfg = self.use_fixture()
        cfg["planets"][0]["entry"] = {"type": "cmd+web", "url": "http://127.0.0.1:99999/"}
        self.write_config(cfg)
        self.mod.invalidate_runtime_cache()
        with _TempServer(self.mod, "local") as server:
            code, data = server.request("GET", "/api/state")
        self.assertEqual(code, 200)
        self.assertIn("runtime", data)


class SecurityHeadersTest(LauncherTestCase):
    """四个基础安全响应头，静态页与 JSON 接口都带。"""

    def _headers(self, server, path: str) -> dict:
        conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
        conn.request("GET", path)
        res = conn.getresponse()
        res.read()
        headers = {k.lower(): v for k, v in res.getheaders()}
        conn.close()
        return headers

    def test_api_and_static_carry_headers(self) -> None:
        self.use_fixture()
        with _TempServer(self.mod, "local") as server:
            for path in ("/api/version", "/"):
                headers = self._headers(server, path)
                self.assertEqual(headers.get("x-frame-options"), "DENY", path)
                self.assertEqual(headers.get("x-content-type-options"), "nosniff", path)
                self.assertEqual(headers.get("referrer-policy"), "no-referrer", path)
                csp = headers.get("content-security-policy", "")
                self.assertIn("frame-ancestors 'none'", csp, path)
                self.assertNotIn("default-src", csp, path)


if __name__ == "__main__":
    unittest.main()