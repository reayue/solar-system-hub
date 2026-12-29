# -*- coding: utf-8 -*-
"""路径解析、ID 白名单、角色 / Origin / Host / Content-Type 检查（R4-1 安全项）。

说明：角色矩阵用例起一个真实的 127.0.0.1 临时端口 HTTP 服务（ThreadingHTTPServer + Handler 子类），
用子类覆写 _resolve_role 模拟 remote / guest 角色；因为 remote 请求在 REMOTE_POST_ALLOWED 判定处
就被 403 拦下，不会触达任何打开动作。
"""
from __future__ import annotations

import http.client
import json
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import LauncherTestCase  # noqa: E402

# 写接口白名单：remote 角色对这些路径必须 403（除 REMOTE_POST_ALLOWED 里的两个）
WRITE_ROUTES = (
    "/api/satellite/reveal",
    "/api/satellite/list",
    "/api/satellite/item",
    "/api/edit/planet",
    "/api/edit/delete",
    "/api/edit/flags",
    "/api/edit/system",
    "/api/edit/reorder",
    "/api/edit/exile",
    "/api/edit/drop",
    "/api/texture",
    "/api/blackhole/restore",
    "/api/blackhole/purge",
    "/api/blackhole/empty",
    "/api/presets/preview",
    "/api/presets/apply",
)


class ResolveTest(LauncherTestCase):
    def test_empty_returns_none(self) -> None:
        cfg = {"root": str(self.tmp)}
        self.assertIsNone(self.mod.resolve(None, cfg))
        self.assertIsNone(self.mod.resolve("", cfg))

    def test_absolute_path_passes_through(self) -> None:
        cfg = {"root": str(self.tmp)}
        target = str(self.tmp / "abs")
        self.assertEqual(self.mod.resolve(target, cfg), Path(target))

    def test_relative_path_joins_root(self) -> None:
        cfg = {"root": str(self.tmp)}
        self.assertEqual(self.mod.resolve("子目录", cfg), self.tmp / "子目录")

    def test_root_path_relative_returns_as_is(self) -> None:
        # 现状记录：root 缺省 / 相对路径原样返回 Path（相对当前工作目录）；显式绝对路径照用
        self.assertEqual(self.mod.root_path({}), Path("."))
        self.assertEqual(self.mod.root_path({"root": "."}), Path("."))
        self.assertEqual(self.mod.root_path({"root": "D:\\某盘"}), Path("D:\\某盘"))

    def test_resolve_does_not_clamp_dotdot(self) -> None:
        # 现状记录：resolve() 只做拼接、不做越界拦截；真正的越界拦截在 open_satellite_item
        cfg = {"root": str(self.tmp / "inside")}
        got = self.mod.resolve("../outside", cfg).resolve()
        self.assertEqual(got, (self.tmp / "outside").resolve())

    def test_resolve_planet_file_root_prefix_and_fallback(self) -> None:
        cfg = {"root": str(self.tmp), "planets": []}
        planet = {"id": "p", "path": str(self.tmp / "planet-dir")}
        (self.tmp / "planet-dir").mkdir()
        (self.tmp / "under-root.txt").write_text("x", encoding="utf-8")
        (self.tmp / "planet-dir" / "inside.txt").write_text("x", encoding="utf-8")
        self.assertEqual(
            self.mod.resolve_planet_file(planet, "{root}/under-root.txt", cfg),
            Path(str(self.tmp) + "/under-root.txt"),
        )
        self.assertEqual(self.mod.resolve_planet_file(planet, "under-root.txt", cfg), self.tmp / "under-root.txt")
        self.assertEqual(
            self.mod.resolve_planet_file(planet, "inside.txt", cfg), self.tmp / "planet-dir" / "inside.txt"
        )
        self.assertIsNone(self.mod.resolve_planet_file(planet, None, cfg))


class IdRegexTest(LauncherTestCase):
    def test_valid_ids(self) -> None:
        for value in ("a", "abc-1", "1", "demo-1234567890"):
            self.assertRegex(value, self.mod.ID_RE)

    def test_invalid_ids(self) -> None:
        for value in ("ABC", "-a", "", "a_b", "a" * 33, "太阳", "a b"):
            self.assertNotRegex(value, self.mod.ID_RE)


class HandlerChecksTest(LauncherTestCase):
    """不开端口，直接对 Handler 的三件套方法做单元断言。"""

    def _handler(self, headers: dict, client: tuple = ("127.0.0.1", 51234)):
        handler = object.__new__(self.mod.Handler)
        handler.headers = headers
        handler.client_address = client
        return handler

    def test_local_only_requires_loopback_host_and_client(self) -> None:
        ok = self._handler({"Host": "127.0.0.1:8799"})
        self.assertTrue(ok._local_only())
        lan = self._handler({"Host": "192.168.1.50:8799"}, ("192.168.1.20", 1))
        self.assertFalse(lan._local_only())
        # --lan 下局域网来源伪造 Host: 127.0.0.1 也必须被挡
        spoof = self._handler({"Host": "127.0.0.1:8799"}, ("192.168.1.20", 1))
        self.assertFalse(spoof._local_only())

    def test_origin_ok_whitelist(self) -> None:
        saved = set(self.mod.ALLOWED_ORIGINS)
        self.addCleanup(lambda: (self.mod.ALLOWED_ORIGINS.clear(), self.mod.ALLOWED_ORIGINS.update(saved)))
        self.mod.ALLOWED_ORIGINS.update({"http://127.0.0.1:8799"})
        self.assertTrue(self._handler({})._origin_ok())  # 无 Origin = 本机脚本 / 直接访问
        self.assertTrue(self._handler({"Origin": "http://127.0.0.1:8799"})._origin_ok())
        self.assertFalse(self._handler({"Origin": "https://evil.example"})._origin_ok())

    def test_same_host_origin_for_remote(self) -> None:
        good = self._handler({"Origin": "http://192.168.1.50:8799", "Host": "192.168.1.50:8799"})
        self.assertTrue(good._same_host_origin())
        self.assertFalse(self._handler({"Host": "192.168.1.50:8799"})._same_host_origin())
        bad = self._handler({"Origin": "http://evil.example", "Host": "192.168.1.50:8799"})
        self.assertFalse(bad._same_host_origin())

    def test_resolve_role_local_guest_remote(self) -> None:
        saved_lan = self.mod.LAN_ENABLED
        self.addCleanup(setattr, self.mod, "LAN_ENABLED", saved_lan)
        self.mod.LAN_ENABLED = False
        local = self._handler({"Host": "127.0.0.1:8799"})
        self.assertEqual(local._resolve_role(), "local")
        guest = self._handler({"Host": "192.168.1.50:8799"}, ("192.168.1.20", 1))
        self.assertEqual(guest._resolve_role(), "guest")

        self.mod.LAN_ENABLED = True
        self.assertEqual(guest._resolve_role(), "guest")
        token = self.mod.issue_token()
        self.addCleanup(self.mod._auth_tokens.clear)
        remote = self._handler(
            {"Host": "192.168.1.50:8799", "Cookie": "other=1; %s=%s" % (self.mod.AUTH_COOKIE, token)},
            ("192.168.1.20", 1),
        )
        self.assertEqual(remote._resolve_role(), "remote")
        stale = self._handler(
            {"Host": "192.168.1.50:8799", "Cookie": "%s=not-a-token" % self.mod.AUTH_COOKIE},
            ("192.168.1.20", 1),
        )
        self.assertEqual(stale._resolve_role(), "guest")

    def test_remote_post_allowed_is_exactly_two_routes(self) -> None:
        # 红线 7：手机端能 POST 的只有打开与卫星打开两个接口
        self.assertEqual(self.mod.REMOTE_POST_ALLOWED, {"/api/open", "/api/satellite"})


class _TempServer:
    """临时端口 HTTP 服务：用 Handler 子类模拟角色，日志静默。"""

    def __init__(self, mod, role: str):
        self.mod = mod
        self.role = role
        outer = self

        class _RoleHandler(mod.Handler):
            def _resolve_role(self_inner) -> str:  # noqa: N805
                return outer.role

            def _same_host_origin(self_inner) -> bool:  # noqa: N805
                return True

            def _origin_ok(self_inner) -> bool:  # noqa: N805
                return True

            def log_message(self_inner, fmt, *args) -> None:  # noqa: N805
                return

        self.httpd = mod.ThreadingHTTPServer(("127.0.0.1", 0), _RoleHandler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)
        return False

    def request(self, method: str, path: str, body: str | None = None, headers: dict | None = None):
        """发一个请求并解析 JSON 响应；body 传空串表示 Content-Length: 0（服务端拒绝时不会读 body）。"""
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request(method, path, body=body, headers=headers or {})
        res = conn.getresponse()
        raw = res.read().decode("utf-8")
        conn.close()
        try:
            return res.status, json.loads(raw)
        except ValueError:
            return res.status, raw


class RoleMatrixTest(LauncherTestCase):
    """角色矩阵：remote 不能调任何写接口（除白名单两接口）；guest 拿不到数据。"""

    def test_remote_is_denied_on_all_write_routes(self) -> None:
        self.use_fixture()
        with _TempServer(self.mod, "remote") as server:
            for path in WRITE_ROUTES:
                # 空请求体：服务端在拒绝时不会去读 body，带 body 会触发连接重置（Windows 下读响应偶发 RST）
                code, data = server.request(
                    "POST", path, body="", headers={"Content-Type": "application/json"}
                )
                self.assertEqual(code, 403, path)
                self.assertIn("手机端", data.get("message", ""), path)
                self.assertEqual(data.get("via"), "remote", path)

    def test_remote_cannot_read_presets(self) -> None:
        self.use_fixture()
        with _TempServer(self.mod, "remote") as server:
            code, data = server.request("GET", "/api/presets")
            self.assertEqual(code, 403)
            self.assertFalse(data.get("ok"))

    def test_guest_without_lan_is_rejected(self) -> None:
        self.use_fixture()
        with _TempServer(self.mod, "guest") as server:
            code, _ = server.request("GET", "/api/state")
            self.assertEqual(code, 403)

    def test_guest_with_lan_gets_auth_required(self) -> None:
        self.use_fixture()
        saved_lan = self.mod.LAN_ENABLED
        self.addCleanup(setattr, self.mod, "LAN_ENABLED", saved_lan)
        self.mod.LAN_ENABLED = True
        with _TempServer(self.mod, "guest") as server:
            code, data = server.request("GET", "/api/version")
            self.assertEqual(code, 200)
            self.assertEqual(data.get("protocol"), "solar-system")
            code, data = server.request("GET", "/api/state")
            self.assertEqual(code, 401)
            self.assertTrue(data.get("authRequired"))
            code, _ = server.request(
                "POST", "/api/edit/planet", body="", headers={"Content-Type": "application/json"}
            )
            self.assertEqual(code, 401)

    def test_local_post_requires_json_content_type(self) -> None:
        self.use_fixture()
        with _TempServer(self.mod, "local") as server:
            code, data = server.request("POST", "/api/edit/planet", body="", headers={"Content-Type": "text/plain"})
            self.assertEqual(code, 415)
            self.assertFalse(data.get("ok"))

    def test_local_post_bad_planet_payload_is_400(self) -> None:
        self.use_fixture()
        with _TempServer(self.mod, "local") as server:
            code, data = server.request(
                "POST",
                "/api/edit/planet",
                body=json.dumps({"planet": {"id": "Bad Id", "name": "名字", "tier": "standard"}}),
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(code, 400)
            self.assertFalse(data.get("ok"))
            self.assertIn("id 不合法", data.get("message", ""))

    def test_unknown_route_is_404_json(self) -> None:
        self.use_fixture()
        with _TempServer(self.mod, "local") as server:
            code, data = server.request("GET", "/api/nope")
            self.assertEqual(code, 404)
            self.assertIn("接口不存在", data.get("message", ""))


class SatelliteBoundaryTest(LauncherTestCase):
    """卫星子项越界拦截与目录列举（open_satellite_item py:768 起）。"""

    def _setup(self):
        sat_dir = self.tmp / "sat"
        sat_dir.mkdir()
        (sat_dir / "ok.txt").write_text("ok", encoding="utf-8")
        (sat_dir / "子目录").mkdir()
        cfg = {
            "root": str(self.tmp),
            "planets": [
                {
                    "id": "p",
                    "name": "P",
                    "path": str(self.tmp),
                    "satellites": [{"id": "s1", "name": "卫星一", "path": "sat"}],
                }
            ],
        }
        return cfg, sat_dir

    def test_open_item_ok(self) -> None:
        cfg, sat_dir = self._setup()
        calls = []
        saved = self.mod.open_path
        self.addCleanup(setattr, self.mod, "open_path", saved)
        self.mod.open_path = lambda path: (calls.append(path) or (True, ""))
        result = self.mod.open_satellite_item(cfg, "p", "s1", "ok.txt")
        self.assertTrue(result["ok"])
        self.assertEqual(calls[0], (sat_dir / "ok.txt").resolve())

    def test_open_item_traversal_is_rejected(self) -> None:
        cfg, _ = self._setup()
        for bad in ("../x.txt", "..\\x.txt", "..", ".", "", "子目录/../ok.txt"):
            result = self.mod.open_satellite_item(cfg, "p", "s1", bad)
            self.assertFalse(result["ok"], bad)
            self.assertIn("不合法", result.get("message", ""), bad)

    def test_open_item_missing_is_rejected(self) -> None:
        cfg, _ = self._setup()
        result = self.mod.open_satellite_item(cfg, "p", "s1", "没有这个.txt")
        self.assertFalse(result["ok"])
        self.assertIn("目录里没有这个子项", result.get("message", ""))

    def test_unknown_planet_and_satellite(self) -> None:
        cfg, _ = self._setup()
        self.assertIn("行星不在配置里", self.mod.open_satellite_item(cfg, "nope", "s1", "ok.txt")["message"])
        self.assertIn("卫星不在该行星", self.mod.open_satellite_item(cfg, "p", "nope", "ok.txt")["message"])

    def test_list_directory(self) -> None:
        cfg, _ = self._setup()
        result = self.mod.list_satellite_dir(self.tmp / "sat")
        self.assertTrue(result["ok"])
        self.assertEqual(result["kind"], "dir")
        names = [e["name"] for e in result["entries"]]
        self.assertEqual(names[0], "子目录")  # 目录排在文件前
        self.assertIn("ok.txt", names)
        self.assertEqual(result["total"], 2)
        self.assertFalse(result["truncated"])

    def test_list_directory_missing_and_file(self) -> None:
        cfg, _ = self._setup()
        missing = self.mod.list_satellite_dir(self.tmp / "没有这个目录")
        self.assertFalse(missing["ok"])
        as_file = self.mod.list_satellite_dir(self.tmp / "sat" / "ok.txt")
        self.assertTrue(as_file["ok"])
        self.assertEqual(as_file["kind"], "file")


if __name__ == "__main__":
    unittest.main()