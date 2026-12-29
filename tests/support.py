# -*- coding: utf-8 -*-
"""测试公共支撑：加载 launcher.py、把落盘路径改到临时目录。

约定：
- 所有用例都继承 LauncherTestCase：每个用例一个独立临时目录，启动器模块的
  BASE / CONFIG_PATH / BACKUP_DIR / RECENT_PATH / METRICS_PATH / USAGE_PATH / PRESETS_DIR / TEX_DIR
  全部指到临时目录，绝不触达真实 planets.json / _backups / recent-opens.json / open-metrics.json / usage-events.json；
  批 19 起每个用例前后调用 usage_reset() 清空内存缓冲与定时器；
- 断言只描述「现在的行为」（给现状拍 X 光）；发现的问题记待办，不改产品代码。
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LAUNCHER_PATH = ROOT / "launcher.py"
FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "planets.test.json"

ENV_GLOBALS = (
    "BASE",
    "CONFIG_PATH",
    "BACKUP_DIR",
    "RECENT_PATH",
    "METRICS_PATH",
    "USAGE_PATH",
    "PRESETS_DIR",
    "TEX_DIR",
    "LOCK_PATH",
)

_launcher = None


def load_launcher():
    """把 launcher.py 按文件路径加载成模块（只加载一次；文件名含中文，不能用普通 import）。"""
    global _launcher
    if _launcher is None:
        spec = importlib.util.spec_from_file_location("solar_launcher", str(LAUNCHER_PATH))
        module = importlib.util.module_from_spec(spec)
        sys.modules["solar_launcher"] = module
        spec.loader.exec_module(module)
        _launcher = module
    return _launcher


def load_fixture() -> dict:
    """读虚构测试配置（tests/fixtures/planets.test.json）。"""
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


class LauncherTestCase(unittest.TestCase):
    """所有用例的基类：临时目录 + 恢复启动器模块全局变量。"""

    def setUp(self) -> None:
        self.mod = load_launcher()
        self._tmp = tempfile.TemporaryDirectory(prefix="solar-test-")
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

        self._saved = {name: getattr(self.mod, name) for name in ENV_GLOBALS}
        self.addCleanup(self._restore_env)

        self.mod.BASE = self.tmp
        self.mod.CONFIG_PATH = self.tmp / "planets.json"
        self.mod.BACKUP_DIR = self.tmp / "_backups"
        self.mod.RECENT_PATH = self.tmp / "recent-opens.json"
        self.mod.METRICS_PATH = self.tmp / "open-metrics.json"
        self.mod.USAGE_PATH = self.tmp / "usage-events.json"
        self.mod.PRESETS_DIR = self.tmp / "presets"
        self.mod.TEX_DIR = self.tmp / "tex"
        self.mod.LOCK_PATH = self.tmp / ".solar.lock"
        self.mod.invalidate_runtime_cache()
        self.mod._jobs.clear()
        self.mod._job_generations.clear()
        self.mod._proc_handles.clear()
        self.mod._set_current_job(None)
        self.mod._auth_fails_by_ip.clear()
        self.mod._auth_lock_by_ip.clear()
        self.mod.usage_reset()

        # 安全闸：确认落盘路径都在临时目录里（防止误碰真实配置）
        for name in ENV_GLOBALS:
            value = getattr(self.mod, name)
            self.assertTrue(
                str(value).startswith(str(self.tmp)),
                "测试环境未隔离：%s=%s" % (name, value),
            )

    def _restore_env(self) -> None:
        for name, value in self._saved.items():
            setattr(self.mod, name, value)
        self.mod.invalidate_runtime_cache()
        self.mod._jobs.clear()
        self.mod._job_generations.clear()
        self.mod._proc_handles.clear()
        self.mod._set_current_job(None)
        self.mod._auth_fails_by_ip.clear()
        self.mod._auth_lock_by_ip.clear()
        self.mod.usage_reset()

    def patch(self, name: str, value) -> None:
        """临时替换启动器模块里的函数 / 全局（用例结束后自动恢复）。"""
        saved = getattr(self.mod, name)
        setattr(self.mod, name, value)
        self.addCleanup(setattr, self.mod, name, saved)

    def write_config(self, data: dict) -> Path:
        self.mod.CONFIG_PATH.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return self.mod.CONFIG_PATH

    def use_fixture(self) -> dict:
        data = load_fixture()
        self.write_config(data)
        return data