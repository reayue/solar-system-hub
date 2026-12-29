# -*- coding: utf-8 -*-
"""配置读取 / 校验相关测试（配置加载、sanitize_* 正反例）。"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import LauncherTestCase, load_fixture  # noqa: E402


class ConfigLoadTest(LauncherTestCase):
    """load_config / config_mtime 的现状。"""

    def test_load_config_returns_dict_from_file(self) -> None:
        data = self.use_fixture()
        self.assertEqual(self.mod.load_config(), data)

    def test_load_config_missing_file_raises_config_load_error(self) -> None:
        # 没有 planets.json → ConfigLoadError（kind=missing），不再是裸 FileNotFoundError
        with self.assertRaises(self.mod.ConfigLoadError) as ctx:
            self.mod.load_config()
        self.assertEqual(ctx.exception.kind, "missing")

    def test_load_config_broken_json_raises_config_load_error(self) -> None:
        # 坏 JSON → ConfigLoadError（kind=syntax），接口层回 500 + code=config-broken
        self.mod.CONFIG_PATH.write_text("{ 这不是合法 JSON", encoding="utf-8")
        with self.assertRaises(self.mod.ConfigLoadError) as ctx:
            self.mod.load_config()
        self.assertEqual(ctx.exception.kind, "syntax")

    def test_load_config_non_object_json_is_shape_error(self) -> None:
        self.mod.CONFIG_PATH.write_text("[1, 2, 3]", encoding="utf-8")
        with self.assertRaises(self.mod.ConfigLoadError) as ctx:
            self.mod.load_config()
        self.assertEqual(ctx.exception.kind, "shape")

    def test_load_config_without_planets_list_is_shape_error(self) -> None:
        self.mod.CONFIG_PATH.write_text(json.dumps({"label": "没有 planets"}), encoding="utf-8")
        with self.assertRaises(self.mod.ConfigLoadError) as ctx:
            self.mod.load_config()
        self.assertEqual(ctx.exception.kind, "shape")

    def test_load_config_keeps_legacy_schema_untouched(self) -> None:
        # 现状：加载不做 schema 迁移，旧 schema 与未知字段原样读回
        legacy = {
            "schema": "solar-system/planets@0.2",
            "root": ".",
            "planets": [{"id": "old-one", "name": "旧星球", "tier": "standard", "orbit": 1.0}],
        }
        self.write_config(legacy)
        loaded = self.mod.load_config()
        self.assertEqual(loaded["schema"], "solar-system/planets@0.2")
        self.assertEqual(loaded, legacy)

    def test_config_mtime_zero_when_missing(self) -> None:
        self.assertEqual(self.mod.config_mtime(), 0.0)

    def test_remote_config_strips_local_fields(self) -> None:
        # remote_config 改递归字段白名单——path / note / cmd / html / vault / 未来字段全部不下发
        cfg = {
            "root": "E:\\某目录",
            "machine": "本机",
            "blackhole": [{"planet": {"id": "x"}}],
            "sun": {"name": "太阳", "note": "太阳备注", "entry": {"type": "obsidian", "vault": "文档"}},
            "planets": [
                {
                    "id": "a",
                    "name": "A",
                    "tier": "standard",
                    "orbit": 2.0,
                    "size": 1.0,
                    "color": "#7cc4ff",
                    "path": "E:\\某目录\\a",
                    "note": "本机备注",
                    "futureField": "未来字段",
                    "entry": {"type": "cmd", "cmd": "启动.cmd", "url": "http://127.0.0.1:1/"},
                    "satellites": [{"id": "s", "name": "S", "path": "E:\\某目录\\s", "note": "卫星备注"}],
                }
            ],
        }
        out = self.mod.remote_config(cfg)
        self.assertNotIn("root", out)
        self.assertNotIn("machine", out)
        self.assertNotIn("blackhole", out)
        self.assertNotIn("note", out["sun"])
        self.assertNotIn("entry", out["sun"])
        self.assertTrue(out["sun"]["name"])
        self.assertEqual(out["sun"]["dblclick"], {"type": "obsidian"}) if "dblclick" in out["sun"] else None
        planet = out["planets"][0]
        self.assertNotIn("path", planet)
        self.assertNotIn("note", planet)
        self.assertNotIn("futureField", planet)
        self.assertNotIn("cmd", planet["entry"])
        self.assertEqual(planet["entry"].get("url"), "http://127.0.0.1:1/")
        self.assertNotIn("path", planet["satellites"][0])
        self.assertNotIn("note", planet["satellites"][0])
        self.assertEqual(set(planet["satellites"][0].keys()), {"id", "name"})


class FixtureShapeTest(LauncherTestCase):
    """虚构测试配置本身要合法（H5 的基础）。"""

    def test_fixture_ids_are_unique_and_valid(self) -> None:
        data = load_fixture()
        ids = [p["id"] for p in data["planets"]]
        self.assertEqual(len(ids), len(set(ids)))
        for pid in ids:
            self.assertRegex(pid, self.mod.ID_RE)

    def test_fixture_has_blackhole_list(self) -> None:
        data = load_fixture()
        self.assertIsInstance(data.get("blackhole"), list)

    def test_fixture_planet_without_path_is_allowed(self) -> None:
        # 真实配置里 id:"1" 这颗无 path、只靠 entry.target；不能误判为非法
        data = load_fixture()
        bare = next(p for p in data["planets"] if p["id"] == "1")
        self.assertNotIn("path", bare)
        planet, err = self.mod.sanitize_planet(bare, None, data)
        self.assertEqual(err, "")
        self.assertIsNotNone(planet)
        self.assertEqual(planet["id"], "1")


class SanitizeEntryTest(LauncherTestCase):
    def test_none_and_none_type_are_empty(self) -> None:
        self.assertEqual(self.mod.sanitize_entry(None), (None, ""))
        self.assertEqual(self.mod.sanitize_entry({"type": "none"}), (None, ""))
        self.assertEqual(self.mod.sanitize_entry({"type": ""}), (None, ""))

    def test_non_dict_is_rejected(self) -> None:
        entry, err = self.mod.sanitize_entry("文件夹")
        self.assertIsNone(entry)
        self.assertIn("格式不对", err)

    def test_supported_types_pass(self) -> None:
        for etype in ("folder", "file", "cmd", "unknown"):
            entry, err = self.mod.sanitize_entry({"type": etype})
            self.assertEqual(err, "", etype)
            self.assertEqual(entry, {"type": etype})

    def test_unsupported_type_is_rejected(self) -> None:
        entry, err = self.mod.sanitize_entry({"type": "url"})
        self.assertIsNone(entry)
        self.assertIn("不支持的入口类型", err)

    def test_url_must_be_http_or_https(self) -> None:
        entry, err = self.mod.sanitize_entry({"type": "cmd+web", "url": "ftp://127.0.0.1:1/"})
        self.assertIsNone(entry)
        self.assertIn("http://", err)

    def test_obsidian_requires_vault(self) -> None:
        entry, err = self.mod.sanitize_entry({"type": "obsidian"})
        self.assertIsNone(entry)
        self.assertIn("库名", err)
        entry, err = self.mod.sanitize_entry({"type": "obsidian", "vault": "文档"})
        self.assertEqual(err, "")
        self.assertEqual(entry["vault"], "文档")

    def test_run_args_limited_to_ten(self) -> None:
        raw = {"type": "cmd+web", "run": {"script": "demo/serve.py", "args": list(range(12))}}
        entry, err = self.mod.sanitize_entry(raw)
        self.assertEqual(err, "")
        self.assertEqual(len(entry["run"]["args"]), 10)
        self.assertTrue(all(isinstance(a, str) for a in entry["run"]["args"]))

    def test_html_flags_are_stripped_to_booleans(self) -> None:
        entry, err = self.mod.sanitize_entry({"type": "cmd+web", "openHtml": 1, "openAfterLaunch": "yes"})
        self.assertEqual(err, "")
        self.assertIs(entry["openHtml"], True)
        self.assertIs(entry["openAfterLaunch"], True)


class SanitizeLookTest(LauncherTestCase):
    def test_defaults_when_empty(self) -> None:
        look, err = self.mod.sanitize_look({})
        self.assertEqual(err, "")
        self.assertEqual(look["glow"], 0.35)
        self.assertEqual(look["pattern"], "plain")
        self.assertFalse(look["ring"])

    def test_glow_is_clamped_and_nan_falls_back(self) -> None:
        self.assertEqual(self.mod.sanitize_look({"glow": 9})[0]["glow"], 1.0)
        self.assertEqual(self.mod.sanitize_look({"glow": -3})[0]["glow"], 0.0)
        self.assertEqual(self.mod.sanitize_look({"glow": "亮"})[0]["glow"], 0.35)

    def test_unknown_pattern_is_rejected(self) -> None:
        look, err = self.mod.sanitize_look({"pattern": "stars"})
        self.assertIsNone(look)
        self.assertIn("不支持的外观纹理", err)

    def test_secondary_color_format(self) -> None:
        look, err = self.mod.sanitize_look({"color2": "白色"})
        self.assertIsNone(look)
        self.assertIn("#RRGGBB", err)
        look, err = self.mod.sanitize_look({"color2": "#FFFFFF"})
        self.assertEqual(err, "")
        self.assertEqual(look["color2"], "#FFFFFF")

    def test_custom_texture_requires_existing_file_under_tex(self) -> None:
        self.mod.TEX_DIR.mkdir(parents=True, exist_ok=True)
        (self.mod.TEX_DIR / "pigeon.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        look, err = self.mod.sanitize_look({"custom": "tex/pigeon.png"})
        self.assertEqual(err, "")
        self.assertEqual(look["custom"], "tex/pigeon.png")

    def test_custom_texture_bad_path_is_rejected(self) -> None:
        look, err = self.mod.sanitize_look({"custom": "tex/../evil.png"})
        self.assertIsNone(look)
        self.assertIn("贴图路径不合法", err)

    def test_custom_texture_missing_file_is_rejected(self) -> None:
        look, err = self.mod.sanitize_look({"custom": "tex/none.png"})
        self.assertIsNone(look)
        self.assertIn("贴图文件不存在", err)


class SanitizeSatellitesTest(LauncherTestCase):
    def test_none_keeps_existing(self) -> None:
        existing = [{"id": "s1", "name": "S1", "path": "p"}]
        out, err = self.mod.sanitize_satellites(None, existing)
        self.assertEqual(err, "")
        self.assertEqual(out, existing)

    def test_non_list_keeps_existing_with_error(self) -> None:
        out, err = self.mod.sanitize_satellites("x", [])
        self.assertEqual(out, [])
        self.assertIn("格式不对", err)

    def test_valid_list_is_normalized(self) -> None:
        out, err = self.mod.sanitize_satellites(
            [{"id": "s1", "name": "说明", "path": "docs-demo/README.md", "note": "备注"}], []
        )
        self.assertEqual(err, "")
        self.assertEqual(out[0]["id"], "s1")
        self.assertEqual(out[0]["note"], "备注")

    def test_duplicate_id_is_rejected(self) -> None:
        raw = [{"id": "s1", "name": "A", "path": "a"}, {"id": "s1", "name": "B", "path": "b"}]
        out, err = self.mod.sanitize_satellites(raw, [])
        self.assertEqual(out, [])
        self.assertIn("重复", err)

    def test_bad_id_is_rejected(self) -> None:
        out, err = self.mod.sanitize_satellites([{"id": "S1", "name": "A", "path": "a"}], [])
        self.assertEqual(out, [])
        self.assertIn("id 不合法", err)

    def test_missing_path_is_rejected(self) -> None:
        out, err = self.mod.sanitize_satellites([{"id": "s1", "name": "A"}], [])
        self.assertEqual(out, [])
        self.assertIn("没有填路径", err)

    def test_empty_name_is_rejected(self) -> None:
        out, err = self.mod.sanitize_satellites([{"id": "s1", "name": "", "path": "a"}], [])
        self.assertEqual(out, [])
        self.assertIn("名称不能为空", err)

    def test_too_many_satellites_is_rejected(self) -> None:
        raw = [{"id": "s%d" % i, "name": "N%d" % i, "path": "p%d" % i} for i in range(31)]
        out, err = self.mod.sanitize_satellites(raw, [])
        self.assertEqual(out, [])
        self.assertIn("上限", err)


class SanitizePlanetTest(LauncherTestCase):
    def test_new_planet_defaults(self) -> None:
        cfg = self.use_fixture()
        planet, err = self.mod.sanitize_planet(
            {"id": "demo-new", "name": "新星球", "tier": "standard"}, None, cfg
        )
        self.assertEqual(err, "")
        self.assertEqual(planet["id"], "demo-new")
        self.assertEqual(planet["tier"], "standard")
        self.assertEqual(planet["color"], cfg["tiers"]["standard"]["color"])
        self.assertEqual(planet["size"], cfg["tiers"]["standard"]["size"])
        self.assertEqual(planet["orbit"], self.mod.next_orbit(cfg))

    def test_bad_id_and_reserved_sun_are_rejected(self) -> None:
        cfg = self.use_fixture()
        _, err = self.mod.sanitize_planet({"id": "Demo", "name": "N", "tier": "standard"}, None, cfg)
        self.assertIn("id 不合法", err)
        _, err = self.mod.sanitize_planet({"id": "sun", "name": "N", "tier": "standard"}, None, cfg)
        self.assertIn("保留 id", err)

    def test_name_and_tier_and_color_are_validated(self) -> None:
        cfg = self.use_fixture()
        _, err = self.mod.sanitize_planet({"id": "a", "name": "", "tier": "standard"}, None, cfg)
        self.assertIn("名称不能为空", err)
        _, err = self.mod.sanitize_planet({"id": "a", "name": "N", "tier": "legend"}, None, cfg)
        self.assertIn("不支持的级别", err)
        _, err = self.mod.sanitize_planet({"id": "a", "name": "N", "tier": "standard", "color": "蓝"}, None, cfg)
        self.assertIn("#RRGGBB", err)

    def test_nonexistent_path_is_rejected_and_existing_path_kept(self) -> None:
        cfg = self.use_fixture()
        missing = str(self.tmp / "不存在的目录")
        _, err = self.mod.sanitize_planet(
            {"id": "a", "name": "N", "tier": "standard", "path": missing}, None, cfg
        )
        self.assertIn("目录不存在", err)
        planet, err = self.mod.sanitize_planet(
            {"id": "a", "name": "N", "tier": "standard", "path": str(self.tmp)}, None, cfg
        )
        self.assertEqual(err, "")
        self.assertEqual(planet["path"], str(self.tmp))

    def test_entry_error_is_propagated(self) -> None:
        cfg = self.use_fixture()
        _, err = self.mod.sanitize_planet(
            {"id": "a", "name": "N", "tier": "standard", "entry": {"type": "url"}}, None, cfg
        )
        self.assertIn("不支持的入口类型", err)

    def test_flags_and_exile_fields(self) -> None:
        cfg = self.use_fixture()
        planet, err = self.mod.sanitize_planet(
            {"id": "a", "name": "N", "tier": "standard", "hidden": True, "exile": True, "exiledAt": "2026-12-27 01:00"},
            None,
            cfg,
        )
        self.assertEqual(err, "")
        self.assertTrue(planet["hidden"])
        self.assertTrue(planet["exile"])
        self.assertEqual(planet["exiledAt"], "2026-12-27 01:00")
        # exiledAt 只在 exile 为真时保留
        planet, err = self.mod.sanitize_planet(
            {"id": "a", "name": "N", "tier": "standard", "exile": False, "exiledAt": "x"}, None, cfg
        )
        self.assertEqual(err, "")
        self.assertNotIn("exile", planet)
        self.assertNotIn("exiledAt", planet)

    def test_aliases_and_note_are_trimmed(self) -> None:
        cfg = self.use_fixture()
        planet, err = self.mod.sanitize_planet(
            {
                "id": "a",
                "name": "N",
                "tier": "standard",
                "aliases": [" 别名 ", "", 12, "别名"] + ["a%d" % i for i in range(12)],
                "note": "备" * 300,
            },
            None,
            cfg,
        )
        self.assertEqual(err, "")
        self.assertEqual(len(planet["aliases"]), 10)
        self.assertEqual(planet["aliases"][0], "别名")
        self.assertEqual(len(planet["note"]), 200)

    def test_update_keeps_existing_fields_not_in_raw(self) -> None:
        cfg = self.use_fixture()
        existing = dict(cfg["planets"][0])
        planet, err = self.mod.sanitize_planet({"id": "demo-docs", "name": "改个名"}, existing, cfg)
        self.assertEqual(err, "")
        self.assertEqual(planet["name"], "改个名")
        self.assertEqual(planet["orbit"], existing["orbit"])
        self.assertEqual(planet["entry"], existing["entry"])
        self.assertEqual(planet["aliases"], existing["aliases"])


if __name__ == "__main__":
    unittest.main()