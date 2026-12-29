# -*- coding: utf-8 -*-
"""打开动作与后台任务（R4-1「launcher」）。

一律不打真实外部程序：open_path / launch_cmd / spawn_python / port_open 用替身函数替换。
"""
from __future__ import annotations

import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import LauncherTestCase  # noqa: E402


class OpenPlanetTest(LauncherTestCase):
    def test_no_entry_returns_readable_message(self) -> None:
        cfg = self.use_fixture()
        planet = {"id": "p", "name": "空星球"}
        result = self.mod.open_planet(planet, cfg)
        self.assertFalse(result["ok"])
        self.assertIn("还没有配置入口", result["message"])

    def test_unknown_entry_type_is_not_supported(self) -> None:
        cfg = self.use_fixture()
        planet = {"id": "p", "name": "未知", "entry": {"type": "unknown"}}
        result = self.mod.open_planet(planet, cfg)
        self.assertFalse(result["ok"])
        self.assertIn("暂不支持", result["message"])

    def test_obsidian_without_vault(self) -> None:
        cfg = self.use_fixture()
        planet = {"id": "p", "name": "文档", "entry": {"type": "obsidian"}}
        result = self.mod.open_planet(planet, cfg)
        self.assertFalse(result["ok"])
        self.assertIn("Obsidian 库名", result["message"])

    def test_folder_entry_opens_target(self) -> None:
        cfg = self.use_fixture()
        planet = {"id": "p", "name": "目录", "entry": {"type": "folder", "target": "docs-demo"}}
        calls = []
        self.patch("open_path", lambda path: (calls.append(path) or (True, "")))
        result = self.mod.open_planet(planet, cfg)
        self.assertTrue(result["ok"])
        self.assertEqual(result["action"], "opened-folder")
        self.assertEqual(len(calls), 1)
        self.assertTrue(str(calls[0]).endswith("docs-demo"))

    def test_folder_entry_failure_message_is_passed_through(self) -> None:
        cfg = self.use_fixture()
        planet = {"id": "p", "name": "目录", "entry": {"type": "folder", "target": "docs-demo"}}
        self.patch("open_path", lambda path: (False, "打不开这个目录"))
        result = self.mod.open_planet(planet, cfg)
        self.assertFalse(result["ok"])
        self.assertEqual(result["message"], "打不开这个目录")

    def test_folder_entry_without_target_or_path(self) -> None:
        cfg = self.use_fixture()
        planet = {"id": "p", "name": "目录", "entry": {"type": "folder"}}
        result = self.mod.open_planet(planet, cfg)
        self.assertFalse(result["ok"])
        self.assertIn("没有配置目录", result["message"])

    def test_cmd_entry_uses_launch_cmd(self) -> None:
        cfg = self.use_fixture()
        planet = {"id": "p", "name": "脚本", "entry": {"type": "cmd", "cmd": "run.cmd"}}
        seen = []
        self.patch("launch_cmd", lambda path: (seen.append(path) or (True, "")))
        result = self.mod.open_planet(planet, cfg)
        self.assertTrue(result["ok"])
        self.assertEqual(result["action"], "started-cmd")
        self.assertTrue(str(seen[0]).endswith("run.cmd"))

    def test_cmd_entry_without_cmd(self) -> None:
        cfg = self.use_fixture()
        planet = {"id": "p", "name": "脚本", "entry": {"type": "cmd"}}
        result = self.mod.open_planet(planet, cfg)
        self.assertFalse(result["ok"])
        self.assertIn("没有配置脚本", result["message"])


class NeedsWaitTest(LauncherTestCase):
    def test_only_cmd_web_with_run_and_url(self) -> None:
        self.patch("port_open", lambda host, port: False)
        self.assertFalse(self.mod.needs_wait({"entry": {"type": "folder", "target": "x"}}))
        self.assertFalse(self.mod.needs_wait({"entry": {"type": "cmd+web", "url": "http://127.0.0.1:1/"}}))
        self.assertFalse(self.mod.needs_wait({"entry": {"type": "cmd+web", "run": {"script": "a.py"}}}))
        self.assertTrue(
            self.mod.needs_wait(
                {"entry": {"type": "cmd+web", "url": "http://127.0.0.1:1/", "run": {"script": "a.py"}}}
            )
        )
        self.assertFalse(self.mod.needs_wait({}))

    def test_online_service_does_not_need_wait(self) -> None:
        self.patch("port_open", lambda host, port: True)
        self.assertFalse(
            self.mod.needs_wait(
                {"entry": {"type": "cmd+web", "url": "http://127.0.0.1:1/", "run": {"script": "a.py"}}}
            )
        )


class JobLifecycleTest(LauncherTestCase):
    def test_reserve_job_then_busy_then_finish(self) -> None:
        job = self.mod.reserve_job("demo-docs", {"name": "演示文档"})
        self.assertIsNotNone(job)
        self.assertTrue(job["run_id"])
        self.assertEqual(job["generation"], 1)
        self.assertIsNone(self.mod.job_snapshot()["demo-docs"]["proc_pid"])
        snapshot = self.mod.job_snapshot()
        self.assertEqual(snapshot["demo-docs"]["state"], "starting")
        self.assertEqual(snapshot["demo-docs"]["name"], "演示文档")
        self.assertIsNone(self.mod.reserve_job("demo-docs", {"name": "抢同一个"}))
        self.assertTrue(self.mod.job_busy("demo-docs"))
        self.assertFalse(self.mod.job_busy("never-started"))
        self.assertTrue(self.mod.finish_job("demo-docs", {"ok": True, "action": "started", "message": "已启动"}, job["run_id"]))
        done = self.mod.job_snapshot()["demo-docs"]
        self.assertEqual(done["state"], "done")
        self.assertTrue(done["ok"])
        self.assertEqual(done["message"], "已启动")
        self.assertFalse(self.mod.job_busy("demo-docs"))
        second = self.mod.reserve_job("demo-docs", {"name": "演示文档"})
        self.assertIsNotNone(second)
        self.assertEqual(second["generation"], 2)
        self.assertNotEqual(second["run_id"], job["run_id"])

    def test_expired_job_is_not_busy(self) -> None:
        self.mod.reserve_job("p", {"name": "P"})
        self.mod._jobs["p"]["started_at"] -= self.mod.JOB_TIMEOUT_SECONDS + 1
        self.assertFalse(self.mod.job_busy("p"))
        fresh = self.mod.reserve_job("p", {"name": "P2"})
        self.assertIsNotNone(fresh)
        self.assertEqual(fresh["generation"], 2)

    def test_finish_unknown_job_is_noop(self) -> None:
        self.assertFalse(self.mod.finish_job("不存在", {"ok": True}))
        self.assertEqual(self.mod.job_snapshot(), {})

    def test_run_open_job_records_metric_and_recent(self) -> None:
        cfg = self.use_fixture()
        planet = cfg["planets"][0]
        self.patch("open_planet", lambda p, c: {"ok": True, "action": "opened-folder", "message": "已打开"})
        job = self.mod.reserve_job(planet["id"], planet)
        self.mod.run_open_job(planet["id"], planet, cfg, run_id=job["run_id"])
        done = self.mod.job_snapshot()[planet["id"]]
        self.assertEqual(done["state"], "done")
        self.assertTrue(done["ok"])
        self.assertEqual(self.mod.load_recent()[0]["id"], planet["id"])
        metric = self.mod.load_metrics()[0]
        self.assertEqual(metric["result"], "ok")
        self.assertEqual(metric["action"], "opened-folder")

    def test_run_open_job_survives_exception(self) -> None:
        cfg = self.use_fixture()
        planet = cfg["planets"][0]
        def _boom(p, c):
            raise RuntimeError("故意炸一下")

        self.patch("open_planet", _boom)
        job = self.mod.reserve_job(planet["id"], planet)
        self.mod.run_open_job(planet["id"], planet, cfg, run_id=job["run_id"])
        done = self.mod.job_snapshot()[planet["id"]]
        self.assertEqual(done["state"], "done")
        self.assertFalse(done["ok"])
        self.assertIn("启动异常", done["message"])


class ConcurrentOpenTest(LauncherTestCase):
    """reserve_job 在同一把锁内完成忙检查与占位，并发只有 1 个成功。"""

    def test_parallel_reserve_job_only_one_wins(self) -> None:
        results = []
        lock = threading.Lock()
        barrier = threading.Barrier(8)

        def _worker(i: int) -> None:
            barrier.wait()
            job = self.mod.reserve_job("same-id", {"name": "同名 %d" % i})
            with lock:
                results.append(job is not None)

        threads = [threading.Thread(target=_worker, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        self.assertEqual(results.count(True), 1)
        self.assertEqual(results.count(False), 7)
        snapshot = self.mod.job_snapshot()
        self.assertEqual(list(snapshot.keys()), ["same-id"])
        self.assertEqual(snapshot["same-id"]["state"], "starting")
        self.assertEqual(snapshot["same-id"]["generation"], 1)


class RuntimeTest(LauncherTestCase):
    def test_runtime_for_reports_path_existence(self) -> None:
        cfg = self.use_fixture()
        exists = self.mod.runtime_for({"id": "a", "path": str(self.tmp)}, cfg)
        self.assertTrue(exists["exists"])
        self.assertIsNone(exists["port"])
        missing = self.mod.runtime_for({"id": "a", "path": str(self.tmp / "没有")}, cfg)
        self.assertFalse(missing["exists"])

    def test_all_runtime_caches_until_invalidated(self) -> None:
        cfg = self.use_fixture()
        self.patch("port_open", lambda host, port: False)
        data = self.mod.all_runtime(cfg)
        self.assertIn("demo-svc", data)
        self.assertEqual(data["demo-svc"]["port"], 1)
        self.assertFalse(data["demo-svc"]["up"])
        self.assertIs(self.mod.all_runtime(cfg), data)  # 命中 30 秒缓存，返回同一对象
        self.mod.invalidate_runtime_cache()
        self.assertIsNot(self.mod.all_runtime(cfg), data)


if __name__ == "__main__":
    unittest.main()