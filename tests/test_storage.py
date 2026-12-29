# -*- coding: utf-8 -*-
"""备份、原子写与 save_config（R4-1「storage」）。

backup_config() 返回 (ok, 名字或错误)；save_config() 返回 (ok, 错误, code)，
备份失败即中止写入，rev 乐观锁写回（conflict → 409）。
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import LauncherTestCase  # noqa: E402


class BackupTest(LauncherTestCase):
    def test_backup_creates_copy_with_same_content(self) -> None:
        data = self.use_fixture()
        ok, name = self.mod.backup_config()
        self.assertTrue(ok, name)
        self.assertTrue(name.startswith("planets."), name)
        saved = self.mod.BACKUP_DIR / name
        self.assertTrue(saved.is_file())
        self.assertEqual(json.loads(saved.read_text(encoding="utf-8")), data)

    def test_backup_without_config_needs_no_backup(self) -> None:
        self.assertEqual(self.mod.backup_config(), (True, ""))
        self.assertFalse(self.mod.BACKUP_DIR.exists())

    def test_backup_rotation_keeps_limit(self) -> None:
        self.use_fixture()
        saved_keep = self.mod.BACKUP_KEEP
        self.addCleanup(setattr, self.mod, "BACKUP_KEEP", saved_keep)
        self.mod.BACKUP_KEEP = 3
        for _ in range(5):
            ok, _name = self.mod.backup_config()
            self.assertTrue(ok)
        kept = sorted(self.mod.BACKUP_DIR.glob("planets.*.json"))
        self.assertEqual(len(kept), 3)


class WriteJsonAtomicTest(LauncherTestCase):
    def test_writes_and_leaves_no_tmp(self) -> None:
        target = self.tmp / "记录.json"
        self.mod.write_json_atomic(target, [{"名字": "中文"}])
        self.assertEqual(json.loads(target.read_text(encoding="utf-8")), [{"名字": "中文"}])
        self.assertFalse((self.tmp / "记录.json.tmp").exists())

    def test_overwrites_existing_file(self) -> None:
        target = self.tmp / "记录.json"
        target.write_text("[\"旧\"]", encoding="utf-8")
        self.mod.write_json_atomic(target, ["新"])
        self.assertEqual(json.loads(target.read_text(encoding="utf-8")), ["新"])


class SaveConfigTest(LauncherTestCase):
    def test_save_writes_config_and_stamps_today(self) -> None:
        cfg = self.use_fixture()
        cfg["label"] = "改过的名字"
        ok, err, code = self.mod.save_config(cfg)
        self.assertTrue(ok, err)
        self.assertEqual(code, "")
        saved = self.mod.load_config()
        self.assertEqual(saved["label"], "改过的名字")
        self.assertEqual(saved["updated"], self.mod.datetime.now().strftime("%Y-%m-%d"))

    def test_save_backs_up_old_content_before_writing(self) -> None:
        cfg = self.use_fixture()
        seen = []

        def _spy():
            seen.append(json.loads(self.mod.CONFIG_PATH.read_text(encoding="utf-8")))
            return True, "planets.spy.json"

        saved_backup = self.mod.backup_config
        self.addCleanup(setattr, self.mod, "backup_config", saved_backup)
        self.mod.backup_config = _spy
        cfg["label"] = "新名字"
        ok, _err, _code = self.mod.save_config(cfg)
        self.assertTrue(ok)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]["label"], "示例星域")  # 备份拿到的是写之前的旧内容

    def test_save_aborts_when_backup_fails(self) -> None:
        """备份失败 → 中止写入，原 planets.json 一个字节都不动。"""
        cfg = self.use_fixture()
        before = self.mod.CONFIG_PATH.read_bytes()
        saved_backup = self.mod.backup_config
        self.addCleanup(setattr, self.mod, "backup_config", saved_backup)
        self.mod.backup_config = lambda: (False, "磁盘只读")
        cfg["label"] = "备份失败不该写进去"
        ok, err, code = self.mod.save_config(cfg)
        self.assertFalse(ok)
        self.assertEqual(code, "backup-failed")
        self.assertIn("备份失败", err)
        self.assertEqual(self.mod.CONFIG_PATH.read_bytes(), before)

    def test_save_failure_leaves_original_file(self) -> None:
        # 现状：写盘失败（这里把配置文件改成只读）时返回失败，原文件保持完整
        self.use_fixture()
        original = self.mod.CONFIG_PATH.read_text(encoding="utf-8")
        self._make_config_unwritable()
        ok, err, code = self.mod.save_config(self.mod.load_config())
        if ok:
            self.skipTest("当前环境无法模拟写盘失败（例如 Linux 允许替换只读文件）")
        self.assertTrue(err)
        self.assertEqual(code, "write-failed")
        self.assertIn("写入配置失败", err)
        self.assertEqual(self.mod.CONFIG_PATH.read_text(encoding="utf-8"), original)

    def _make_config_unwritable(self) -> None:
        import os

        self._mode = self.mod.CONFIG_PATH.stat().st_mode
        os.chmod(self.mod.CONFIG_PATH, 0o444)
        self.addCleanup(self._restore_perm)

    def _restore_perm(self) -> None:
        import os

        if getattr(self, "_mode", None) is not None:
            try:
                os.chmod(self.mod.CONFIG_PATH, self._mode)
            except OSError:
                pass


class RecentMetricsTest(LauncherTestCase):
    def test_record_recent_keeps_newest_first_and_limited(self) -> None:
        planet = {"id": "a", "name": "A"}
        for i in range(self.mod.RECENT_LIMIT + 3):
            self.mod.record_recent({"id": "p%d" % i, "name": "P%d" % i}, 10)
        items = self.mod.load_recent()
        self.assertEqual(len(items), self.mod.RECENT_LIMIT)
        self.assertEqual(items[0]["id"], "p%d" % (self.mod.RECENT_LIMIT + 2))
        self.assertNotIn("p0", [it["id"] for it in items])

    def test_record_recent_moves_same_id_to_front(self) -> None:
        self.mod.record_recent({"id": "a", "name": "A"}, 5)
        self.mod.record_recent({"id": "b", "name": "B"}, 5)
        self.mod.record_recent({"id": "a", "name": "A"}, 7)
        ids = [it["id"] for it in self.mod.load_recent()]
        self.assertEqual(ids, ["a", "b"])

    def test_record_metric_fields_and_limit(self) -> None:
        self.mod.record_metric({"id": "a", "name": "A"}, 12, "ok", "opened-folder")
        self.mod.record_metric({"id": "b", "name": "B"}, -5, "weird", "x" * 60)
        items = self.mod.load_metrics()
        self.assertEqual(items[1]["id"], "a")
        self.assertEqual(items[1]["action"], "opened-folder")
        self.assertEqual(items[0]["open_ms"], 0)          # 负数被钳到 0
        self.assertEqual(items[0]["result"], "fail")      # 非 ok / fail 一律记 fail
        self.assertLessEqual(len(items[0]["action"]), 40)

    def test_load_helpers_tolerate_missing_and_broken_files(self) -> None:
        self.assertEqual(self.mod.load_recent(), [])
        self.assertEqual(self.mod.load_metrics(), [])
        self.mod.RECENT_PATH.write_text("{ 坏文件", encoding="utf-8")
        self.mod.METRICS_PATH.write_text("{\"a\": 1}", encoding="utf-8")
        self.assertEqual(self.mod.load_recent(), [])
        self.assertEqual(self.mod.load_metrics(), [])


class PresetFileTest(LauncherTestCase):
    def test_preset_name_whitelist(self) -> None:
        for good in ("默认", "work", "my-preset 1", "a"):
            self.assertIsNotNone(self.mod.preset_file(good), good)
        for bad in ("", ".", "..", "../evil", "a/b", "a\\b", "x" * 41, "a<b"):
            self.assertIsNone(self.mod.preset_file(bad), bad)

    def test_list_presets_reports_broken_json(self) -> None:
        self.mod.PRESETS_DIR.mkdir(parents=True, exist_ok=True)
        (self.mod.PRESETS_DIR / "坏预设.json").write_text("{ 坏", encoding="utf-8")
        (self.mod.PRESETS_DIR / "好预设.json").write_text(
            json.dumps({"planets": [{"id": "a"}], "updated": "2026-12-27"}, ensure_ascii=False),
            encoding="utf-8",
        )
        listing = {item["name"]: item for item in self.mod.list_presets()}
        self.assertEqual(listing["坏预设"].get("error"), "读不出 JSON")
        self.assertEqual(listing["好预设"]["planets"], 1)


if __name__ == "__main__":
    unittest.main()