# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
"""
太阳系本地启动器。

职责：
1. 在 127.0.0.1:8799 提供太阳系页面与只读配置接口；
2. 按 planets.json 白名单执行「打开中枢」：拉起对应的 .cmd 服务 / 打开入口页 / 打开目录；
3. 并行探测各中枢服务端口是否在线，状态结果缓存 5 秒；
4. 需要等待端口就绪的启动走后台任务，/api/open 立即返回，前端轮询 /api/status 拿结果；
5. 记录最近打开（recent-opens.json，仅本机，不上云）；
6. 不接受前端传入的任意路径，所有路径都必须先出现在 planets.json 里；
7. 编辑模式写回 planets.json（只写白名单字段，写前自动备份到 _backups，写盘用临时文件替换）；
8. 卫星子模块接口：打开、定位、列目录、打开目录子项（只接受配置里的卫星路径）；
9. 批 3/4 能力：行星 hidden / locked 标记（/api/edit/flags，锁定拒删）、星系名称（/api/edit/system）、
   配置预设 presets/（GET /api/presets、POST /api/presets/apply，切换前自动备份）、打开耗时度量（open-metrics.json）。

启动：python 启动器.py --port 8799
版本：APP_VERSION（v0.1.3，三段式 0.1.3）+ APP_BUILD（Build-261223.8，年份后两位+月+日.累计构建次数），与页面 太阳系.js 保持一致，
通过 GET /api/version 握手，版本不一致时页面顶部给出重启提示。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = Path(__file__).resolve().parent
CONFIG_PATH = BASE / "planets.json"
RECENT_PATH = BASE / "recent-opens.json"
METRICS_PATH = BASE / "open-metrics.json"
PRESETS_DIR = BASE / "presets"
APP_VERSION = "0.1.3"
APP_BUILD = "Build-261223.8"
VERSION_TEXT = f"v{APP_VERSION} {APP_BUILD}"
STARTED_AT = datetime.now().isoformat(timespec="seconds")
DEFAULT_PORT = 8799
PROBE_TIMEOUT = 0.35
START_WAIT_SECONDS = 12
STATUS_TTL_SECONDS = 5
JOB_TIMEOUT_SECONDS = START_WAIT_SECONDS + 6
RECENT_LIMIT = 20
METRIC_LIMIT = 200
PRESET_RE = re.compile(r"^[\w\u4e00-\u9fff][\w\u4e00-\u9fff .-]{0,39}$")
MAX_PROBE_WORKERS = 8
JSON_BODY_LIMIT = 65536
BACKUP_DIR = BASE / "_backups"
BACKUP_KEEP = 10
SAT_LIST_LIMIT = 40
ENTRY_TYPES = ("cmd+web", "file", "folder", "cmd", "obsidian", "unknown")
TIER_KEYS = ("major", "standard", "draft")
LOOK_PATTERNS = ("plain", "bands", "spots")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_config_lock = threading.Lock()

# 允许跨源调用本服务的来源，由 main() 按实际端口写入
ALLOWED_ORIGINS: set[str] = set()

STATIC_FILES = {
    "/": ("太阳系.html", "text/html; charset=utf-8"),
    "/太阳系.html": ("太阳系.html", "text/html; charset=utf-8"),
    "/太阳系.css": ("太阳系.css", "text/css; charset=utf-8"),
    "/太阳系.js": ("太阳系.js", "application/javascript; charset=utf-8"),
}

# 启动子进程时把控制台最小化，避免抢焦点
_SI = None
if os.name == "nt":
    _SI = subprocess.STARTUPINFO()
    _SI.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    _SI.wShowWindow = 7  # SW_SHOWMINNOACTIVE

_runtime_lock = threading.Lock()
_runtime_cache: dict = {"at": 0.0, "mtime": 0.0, "data": None}

_jobs_lock = threading.Lock()
_jobs: dict[str, dict] = {}

_recent_lock = threading.Lock()


def log(msg: str) -> None:
    stamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{stamp}] {msg}", flush=True)


def load_config() -> dict:
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def config_mtime() -> float:
    try:
        return CONFIG_PATH.stat().st_mtime
    except OSError:
        return 0.0


def root_path(cfg: dict) -> Path:
    root = cfg.get("root") or "."
    return Path(root)


def resolve(raw: str | None, cfg: dict) -> Path | None:
    """把配置里的路径解析成绝对路径；相对路径一律相对 cfg.root。"""
    if not raw:
        return None
    if os.path.isabs(raw):
        return Path(raw)
    return root_path(cfg) / raw


def resolve_planet_file(planet: dict, value: str | None, cfg: dict) -> Path | None:
    """配置路径统一解析：支持绝对路径与 {root} 前缀；相对路径先按 root 找、再按行星目录找。"""
    if not value:
        return None
    root = root_path(cfg)
    if value.startswith("{root}"):
        return Path(value.replace("{root}", str(root), 1))
    if os.path.isabs(value):
        return Path(value)
    base = resolve(planet.get("path"), cfg)
    candidates = [root / value]
    if base:
        candidates.append(base / value)
    for cand in candidates:
        if cand.exists():
            return cand
    return (base or root) / value


def entry_target(planet: dict, key: str, cfg: dict) -> Path | None:
    entry = planet.get("entry") or {}
    return resolve_planet_file(planet, entry.get(key), cfg)


def url_port(url: str | None) -> tuple[str, int] | None:
    if not url:
        return None
    parsed = urllib.parse.urlparse(url)
    host = parsed.hostname or "127.0.0.1"
    if host == "localhost":
        host = "127.0.0.1"
    port = parsed.port
    if port is None:
        port = 443 if parsed.scheme == "https" else 80
    return host, port


def port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=PROBE_TIMEOUT):
            return True
    except OSError:
        return False


def runtime_for(planet: dict, cfg: dict) -> dict:
    """单个行星的运行状态：路径是否存在、端口是否在线。"""
    path = resolve(planet.get("path"), cfg)
    info: dict = {
        "exists": bool(path and path.exists()),
        "port": None,
        "up": None,
    }
    entry = planet.get("entry") or {}
    target = url_port(entry.get("url"))
    if target:
        host, port = target
        info["port"] = port
        info["up"] = port_open(host, port)
    return info


def all_runtime(cfg: dict, fresh: bool = False) -> dict:
    """所有行星的运行时状态：5 秒 TTL 缓存 + 多线程并行探测，避免串行等待。"""
    mtime = config_mtime()
    with _runtime_lock:
        cached = _runtime_cache["data"]
        if (
            not fresh
            and cached is not None
            and _runtime_cache["mtime"] == mtime
            and time.time() - _runtime_cache["at"] < STATUS_TTL_SECONDS
        ):
            return cached

    planets = cfg.get("planets", [])
    if planets:
        workers = max(1, min(MAX_PROBE_WORKERS, len(planets)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(lambda p: runtime_for(p, cfg), planets))
        data = {p["id"]: rt for p, rt in zip(planets, results)}
    else:
        data = {}

    with _runtime_lock:
        _runtime_cache.update({"at": time.time(), "mtime": mtime, "data": data})
    return data


def invalidate_runtime_cache() -> None:
    with _runtime_lock:
        _runtime_cache.update({"at": 0.0, "data": None})


# ---------- 后台打开任务 ----------


def job_snapshot() -> dict:
    with _jobs_lock:
        return {k: dict(v) for k, v in _jobs.items()}


def create_job(pid: str, planet: dict) -> dict:
    job = {
        "id": pid,
        "name": planet.get("name") or pid,
        "state": "starting",
        "ok": None,
        "action": None,
        "message": "",
        "started_at": time.time(),
        "finished_at": None,
    }
    with _jobs_lock:
        _jobs[pid] = job
    return dict(job)


def finish_job(pid: str, result: dict) -> None:
    with _jobs_lock:
        job = _jobs.get(pid)
        if job is None:
            return
        job.update(
            {
                "state": "done",
                "ok": bool(result.get("ok")),
                "action": result.get("action"),
                "message": result.get("message") or "",
                "finished_at": time.time(),
            }
        )


def job_busy(pid: str) -> bool:
    with _jobs_lock:
        job = _jobs.get(pid)
        if not job or job.get("state") != "starting":
            return False
        return time.time() - job.get("started_at", 0.0) <= JOB_TIMEOUT_SECONDS


def needs_wait(planet: dict) -> bool:
    """只有「要拉起服务且服务还没起来」的 cmd+web 才需要后台等待，其余都同步完成。"""
    entry = planet.get("entry") or {}
    if entry.get("type") != "cmd+web":
        return False
    if not entry.get("run") and not entry.get("cmd"):
        return False
    target = url_port(entry.get("url"))
    if not target:
        return False
    return not port_open(*target)


def run_open_job(pid: str, planet: dict, cfg: dict, t0: float | None = None) -> None:
    try:
        result = open_planet(planet, cfg)
    except Exception as exc:  # 后台线程兜底，不让异常静默消失
        result = {"ok": False, "message": f"启动异常：{exc}"}
    ms = int((time.time() - (t0 or time.time())) * 1000)
    record_metric(planet, ms, "ok" if result.get("ok") else "fail", result.get("action") or "")
    if result.get("ok"):
        record_recent(planet, ms)
    finish_job(pid, result)
    invalidate_runtime_cache()
    log(f"open {pid}: {result.get('message')}")


# ---------- 最近打开 ----------


def load_recent() -> list:
    if not RECENT_PATH.exists():
        return []
    try:
        data = json.loads(RECENT_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return data if isinstance(data, list) else []


def record_recent(planet: dict, open_ms: int | None = None) -> None:
    pid = planet.get("id")
    if not pid:
        return
    name = planet.get("name") or pid
    rec: dict = {"id": pid, "name": name, "ts": datetime.now().isoformat(timespec="seconds")}
    if open_ms is not None:
        rec["open_ms"] = int(open_ms)
        rec["result"] = "ok"
    with _recent_lock:
        items = [it for it in load_recent() if isinstance(it, dict) and it.get("id") != pid]
        items.insert(0, rec)
        items = items[:RECENT_LIMIT]
        try:
            RECENT_PATH.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as exc:
            log(f"写入最近打开失败：{exc}")


# ---------- 打开耗时度量（L1 / L2，本机文件，不上云） ----------


def load_metrics() -> list:
    if not METRICS_PATH.exists():
        return []
    try:
        data = json.loads(METRICS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return data if isinstance(data, list) else []


def record_metric(planet: dict, open_ms: int, result: str, action: str = "") -> None:
    pid = planet.get("id")
    if not pid:
        return
    rec = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "id": pid,
        "name": planet.get("name") or pid,
        "open_ms": max(0, int(open_ms)),
        "result": result if result in ("ok", "fail") else "fail",
        "action": action[:40],
    }
    with _recent_lock:
        items = load_metrics()
        items.insert(0, rec)
        items = items[:METRIC_LIMIT]
        try:
            METRICS_PATH.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as exc:
            log(f"写入打开度量失败：{exc}")


# ---------- 打开动作 ----------


def spawn_python(planet: dict, run: dict, cfg: dict) -> tuple[bool, str]:
    """直接跑行星自带的 Python 服务脚本，避开 .cmd 在中文控制台的编码/换行兼容问题。"""
    scale = run.get("script")
    if not scale:
        return False, "run 配置缺少 script"
    base = resolve(planet.get("path"), cfg) or root_path(cfg)
    script = resolve_planet_file(planet, scale, cfg)
    if script is None or not script.exists():
        return False, f"服务脚本不存在：{script}"
    args = [sys.executable, str(script)] + [str(a) for a in run.get("args", [])]
    try:
        flags = subprocess.CREATE_NEW_CONSOLE if os.name == "nt" else 0
        if run.get("hidden"):
            flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        subprocess.Popen(args, cwd=str(base), creationflags=flags, startupinfo=_SI)
        return True, "已拉起 Python 服务脚本"
    except OSError as exc:
        return False, f"拉起服务脚本失败：{exc}"


def launch_cmd(cmd_path: Path) -> tuple[bool, str]:
    if not cmd_path.exists():
        return False, f"启动脚本不存在：{cmd_path}"
    try:
        flags = subprocess.CREATE_NEW_CONSOLE if os.name == "nt" else 0
        subprocess.Popen(
            ["cmd.exe", "/c", str(cmd_path)],
            cwd=str(cmd_path.parent),
            creationflags=flags,
            startupinfo=_SI,
        )
        return True, "已拉起启动脚本"
    except OSError as exc:
        return False, f"拉起启动脚本失败：{exc}"


def open_path(path: Path) -> tuple[bool, str]:
    if not path.exists():
        return False, f"目标不存在：{path}"
    try:
        os.startfile(str(path))  # type: ignore[attr-defined]
        return True, "已打开"
    except OSError as exc:
        return False, f"打开失败：{exc}"


def wait_port(host: str, port: int, timeout: int = START_WAIT_SECONDS) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if port_open(host, port):
            return True
        time.sleep(0.35)
    return False


def open_planet(planet: dict, cfg: dict) -> dict:
    """执行一颗行星的打开动作。只接受配置里的 entry，不接受外部路径。"""
    entry = planet.get("entry") or {}
    etype = entry.get("type")
    name = planet.get("name") or planet.get("id")

    if not entry or not etype:
        return {"ok": False, "message": f"{name} 还没有配置入口（未点亮或待补充）"}

    if etype == "cmd+web":
        url = entry.get("url")
        target = url_port(url)
        already_up = bool(target and port_open(*target))
        html_path = entry_target(planet, "html", cfg)
        can_fallback_html = bool(entry.get("openHtml")) and bool(html_path and html_path.exists())

        # 服务在线：优先打开真实服务地址，静态入口页最多只做降级
        if already_up:
            webbrowser.open(url, new=2)
            return {"ok": True, "action": "opened-service", "message": f"{name} 服务在线，已在浏览器打开 {url}"}

        run = entry.get("run")
        if run:
            ok, msg = spawn_python(planet, run, cfg)
        else:
            cmd_path = entry_target(planet, "cmd", cfg)
            if cmd_path is None:
                return {"ok": False, "message": f"{name} 没有配置启动脚本"}
            ok, msg = launch_cmd(cmd_path)
        if not ok:
            return {"ok": False, "message": msg}

        started = False
        if target:
            host, port = target
            started = wait_port(host, port)
        if started:
            # 启动后帮开页面：openHtml 或 openAfterLaunch 任一为真就打开真实地址
            if entry.get("openHtml") or entry.get("openAfterLaunch"):
                webbrowser.open(url, new=2)
                return {"ok": True, "action": "started-and-opened", "message": f"{name} 服务已就绪，已打开 {url}"}
            return {"ok": True, "action": "started", "message": f"{name} 已启动，页面由它自己的服务脚本打开"}
        if can_fallback_html:
            webbrowser.open(html_path.as_uri(), new=2)
            return {
                "ok": True,
                "action": "fallback-html",
                "message": f"{name} 服务未在 {START_WAIT_SECONDS} 秒内就绪，已改开静态入口页（只读）",
            }
        return {
            "ok": False,
            "message": f"{name} 服务启动超时（{START_WAIT_SECONDS} 秒）：可能端口被占用或服务脚本报错，可再点一次重试；仍失败请看最小化的命令行窗口",
        }

    if etype == "obsidian":
        vault = (entry.get("vault") or "").strip()
        if not vault:
            return {"ok": False, "message": f"{name} 没有配置 Obsidian 库名"}
        uri = "obsidian://open?vault=" + urllib.parse.quote(vault)
        try:
            webbrowser.open(uri, new=2)
            return {"ok": True, "action": "opened-obsidian", "message": f"已在 Obsidian 打开「{vault}」库"}
        except Exception as exc:  # 唤起外部程序失败时给出可读原因
            return {"ok": False, "message": f"唤起 Obsidian 失败：{exc}（确认本机装了 Obsidian 且库名是「{vault}」）"}

    if etype == "file":
        html_path = entry_target(planet, "html", cfg)
        if html_path is None:
            return {"ok": False, "message": f"{name} 没有配置入口页"}
        ok, msg = open_path(html_path)
        if ok:
            note = "（写盘助手需另行双击启动脚本）" if entry.get("cmd") else ""
            return {"ok": True, "action": "opened-file", "message": f"已打开 {name} 入口页{note}"}
        return {"ok": False, "message": msg}

    if etype == "cmd":
        cmd_path = entry_target(planet, "cmd", cfg)
        if cmd_path is None:
            return {"ok": False, "message": f"{name} 没有配置脚本"}
        ok, msg = launch_cmd(cmd_path)
        return {"ok": ok, "action": "started-cmd", "message": f"{name} 脚本已启动" if ok else msg}

    if etype == "folder":
        path = entry_target(planet, "target", cfg) or resolve(planet.get("path"), cfg)
        if path is None:
            return {"ok": False, "message": f"{name} 没有配置目录"}
        ok, msg = open_path(path)
        return {"ok": ok, "action": "opened-folder" if ok else "error", "message": f"已打开 {name} 目录" if ok else msg}

    return {"ok": False, "message": f"{name} 的入口类型暂不支持：{etype}"}


def find_planet(cfg: dict, pid: str) -> tuple[int, dict | None]:
    for idx, planet in enumerate(cfg.get("planets", [])):
        if planet.get("id") == pid:
            return idx, planet
    return -1, None


def find_satellite(cfg: dict, planet_id: str, sat_id: str) -> tuple[dict | None, dict | None, str]:
    _, planet = find_planet(cfg, planet_id)
    if planet is None:
        return None, None, "行星不在配置里"
    for sat in planet.get("satellites", []):
        if sat.get("id") == sat_id:
            return planet, sat, ""
    return planet, None, "卫星不在该行星的配置里"


def satellite_target(cfg: dict, planet: dict, sat: dict) -> Path | None:
    """卫星路径基准（与编辑表单口径一致）：绝对路径或 {root} 前缀直接用；
    相对路径先按 cfg.root 解析，找不到时再按该行星目录解析。"""
    raw = sat.get("path")
    if not raw:
        return None
    root = root_path(cfg)
    if raw.startswith("{root}"):
        return Path(raw.replace("{root}", str(root), 1))
    if os.path.isabs(raw):
        return Path(raw)
    cand = root / raw
    if cand.exists():
        return cand
    base = resolve(planet.get("path"), cfg)
    if base:
        inner = base / raw
        if inner.exists():
            return inner
    return cand


def open_satellite(cfg: dict, planet_id: str, satellite_id: str) -> dict:
    planet, sat, err = find_satellite(cfg, planet_id, satellite_id)
    if sat is None:
        return {"ok": False, "message": err}
    path = satellite_target(cfg, planet, sat)
    if path is None:
        return {"ok": False, "message": "卫星没有配置路径"}
    ok, msg = open_path(path)
    label = sat.get("name") or satellite_id
    return {"ok": ok, "message": f"已打开卫星 {label}" if ok else msg}


def reveal_path(path: Path) -> tuple[bool, str]:
    if not path.exists():
        return False, f"目标不存在：{path}"
    try:
        subprocess.Popen(["explorer.exe", f"/select,{path}"])
        return True, "已在资源管理器里定位"
    except OSError as exc:
        return False, f"定位失败：{exc}"


def list_satellite_dir(path: Path) -> dict:
    """列出卫星目录内容；只返回名字与类型，打开子项时由启动器再校验一次。"""
    if not path.exists():
        return {"ok": False, "message": "配置的路径不存在"}
    if not path.is_dir():
        return {"ok": True, "kind": "file", "entries": [], "total": 0, "truncated": False}
    try:
        items = list(path.iterdir())
    except OSError as exc:
        return {"ok": False, "message": f"读取目录失败：{exc}"}
    dirs = sorted([i for i in items if i.is_dir()], key=lambda i: i.name.lower())
    files = sorted([i for i in items if not i.is_dir()], key=lambda i: i.name.lower())
    ordered = dirs + files
    shown = ordered[:SAT_LIST_LIMIT]
    return {
        "ok": True,
        "kind": "dir",
        "total": len(ordered),
        "truncated": len(ordered) > len(shown),
        "entries": [{"name": i.name, "kind": "dir" if i.is_dir() else "file"} for i in shown],
    }


def open_satellite_item(cfg: dict, planet_id: str, sat_id: str, name: str) -> dict:
    planet, sat, err = find_satellite(cfg, planet_id, sat_id)
    if sat is None:
        return {"ok": False, "message": err}
    base = satellite_target(cfg, planet, sat)
    if base is None or not base.is_dir():
        return {"ok": False, "message": "卫星不是目录，不能打开子项"}
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        return {"ok": False, "message": "子项名称不合法"}
    child = base / name
    try:
        child_res = child.resolve()
        base_res = base.resolve()
    except OSError:
        return {"ok": False, "message": "路径解析失败"}
    if child_res.parent != base_res or not child_res.exists():
        return {"ok": False, "message": "目录里没有这个子项，或路径越界"}
    ok, msg = open_path(child_res)
    return {"ok": ok, "message": f"已打开 {name}" if ok else msg}


# ---------- 配置写回（编辑模式） ----------


def next_orbit(cfg: dict) -> float:
    vals = [
        p.get("orbit")
        for p in cfg.get("planets", [])
        if p.get("tier") != "draft" and isinstance(p.get("orbit"), (int, float))
    ]
    top = max(vals) if vals else 1.0
    return round(min(8.0, top + 0.25), 2)


def _s(val) -> str:
    return val.strip() if isinstance(val, str) else ""


def _num(val, default: float, lo: float, hi: float) -> float:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    if num != num:  # NaN
        return default
    return max(lo, min(hi, num))


def sanitize_entry(raw) -> tuple[dict | None, str]:
    if raw is None:
        return None, ""
    if not isinstance(raw, dict):
        return None, "入口配置格式不对"
    etype = _s(raw.get("type"))
    if etype in ("", "none"):
        return None, ""
    if etype not in ENTRY_TYPES:
        return None, f"不支持的入口类型：{etype}"
    entry: dict = {"type": etype}
    for key in ("url", "html", "cmd", "target", "vault"):
        val = _s(raw.get(key))
        if val:
            entry[key] = val
    if entry.get("url") and not entry["url"].startswith(("http://", "https://")):
        return None, "服务地址必须以 http:// 或 https:// 开头"
    if etype == "obsidian" and not entry.get("vault"):
        return None, "Obsidian 入口必须填库名（例如：知识库）"
    run = raw.get("run")
    if isinstance(run, dict) and _s(run.get("script")):
        args = run.get("args")
        clean_args = [str(a) for a in args][:10] if isinstance(args, list) else []
        entry["run"] = {"script": _s(run.get("script")), "args": clean_args}
        if run.get("hidden"):
            entry["run"]["hidden"] = True
    if raw.get("openHtml"):
        entry["openHtml"] = True
    if raw.get("openAfterLaunch"):
        entry["openAfterLaunch"] = True
    return entry, ""


def sanitize_look(raw) -> tuple[dict | None, str]:
    if raw is None:
        return None, ""
    if not isinstance(raw, dict):
        return None, "外观配置格式不对"
    look: dict = {
        "glow": round(_num(raw.get("glow"), 0.35, 0.0, 1.0), 2),
        "pattern": _s(raw.get("pattern")) or "plain",
        "ring": bool(raw.get("ring")),
    }
    if look["pattern"] not in LOOK_PATTERNS:
        return None, f"不支持的外观纹理：{look['pattern']}"
    color2 = _s(raw.get("color2"))
    if color2:
        if not HEX_RE.match(color2):
            return None, "次色必须是 #RRGGBB 格式"
        look["color2"] = color2
    return look, ""


def sanitize_satellites(raw, existing: list) -> tuple[list, str]:
    if raw is None:
        return existing, ""
    if not isinstance(raw, list):
        return existing, "卫星列表格式不对"
    if len(raw) > 30:
        return existing, "卫星数量超过上限（30）"
    seen: set[str] = set()
    out: list = []
    for idx, item in enumerate(raw):
        if not isinstance(item, dict):
            return existing, f"第 {idx + 1} 颗卫星格式不对"
        sid = _s(item.get("id"))
        if not ID_RE.match(sid):
            return existing, f"第 {idx + 1} 颗卫星 id 不合法（小写字母 / 数字 / 连字符）"
        if sid in seen:
            return existing, f"卫星 id 重复：{sid}"
        seen.add(sid)
        name = _s(item.get("name"))
        if not name or len(name) > 40:
            return existing, f"卫星 {sid} 的名称不能为空且不超过 40 字"
        path = _s(item.get("path"))
        if not path:
            return existing, f"卫星「{name}」没有填路径"
        sat = {"id": sid, "name": name, "path": path}
        note = _s(item.get("note"))
        if note:
            sat["note"] = note[:120]
        out.append(sat)
    return out, ""


def sanitize_planet(raw: dict, existing: dict | None, cfg: dict) -> tuple[dict | None, str]:
    tiers = cfg.get("tiers") or {}
    base = dict(existing) if existing else {}
    pid = _s(raw.get("id")) or _s(base.get("id"))
    if not ID_RE.match(pid):
        return None, "星球 id 不合法：只能用小写字母、数字、连字符（如 my-hub）"
    if pid == "sun":
        return None, "sun 是保留 id，换一个"
    name = _s(raw.get("name"))
    if not name or len(name) > 40:
        return None, "名称不能为空且不超过 40 字"
    tier = _s(raw.get("tier")) or base.get("tier") or "standard"
    if tier not in TIER_KEYS:
        return None, f"不支持的级别：{tier}"
    tier_cfg = tiers.get(tier) or {}
    default_size = _num(tier_cfg.get("size"), 1.0, 0.3, 3.0)
    default_color = _s(tier_cfg.get("color")) or "#7cc4ff"
    orbit_default = _num(base.get("orbit"), next_orbit(cfg), 0.6, 8.0)
    planet: dict = dict(base)
    planet["id"] = pid
    planet["name"] = name
    planet["tier"] = tier
    planet["orbit"] = round(_num(raw.get("orbit"), orbit_default, 0.6, 8.0), 2)
    planet["size"] = round(_num(raw.get("size"), default_size, 0.3, 3.0), 2)
    color = _s(raw.get("color")) or default_color
    if not HEX_RE.match(color):
        return None, "主色必须是 #RRGGBB 格式"
    planet["color"] = color
    path = _s(raw.get("path"))
    if path != _s(base.get("path")) and path and not Path(path).exists():
        return None, f"目录不存在：{path}（不会自动建目录，请先建好或绑定已有目录）"
    if path:
        planet["path"] = path
    else:
        planet.pop("path", None)
    entry, err = sanitize_entry(raw.get("entry") if "entry" in raw else base.get("entry"))
    if err:
        return None, err
    planet["entry"] = entry
    if "look" in raw:
        look, err = sanitize_look(raw.get("look"))
        if err:
            return None, err
        if look:
            planet["look"] = look
        else:
            planet.pop("look", None)
    sats, err = sanitize_satellites(raw.get("satellites"), list(base.get("satellites") or []))
    if err:
        return None, err
    planet["satellites"] = sats
    if "note" in raw:
        note = _s(raw.get("note"))
        if note:
            planet["note"] = note[:200]
        else:
            planet.pop("note", None)
    if isinstance(raw.get("aliases"), list):
        planet["aliases"] = [a.strip()[:30] for a in raw["aliases"] if isinstance(a, str) and a.strip()][:10]
    # 批 3：隐藏 / 锁定（只在显式传入时改，编辑表单不传就保留原值）
    for flag in ("hidden", "locked"):
        if flag in raw:
            if raw.get(flag):
                planet[flag] = True
            else:
                planet.pop(flag, None)
    return planet, ""


def preset_file(name: str) -> Path | None:
    """预设名 → presets/<name>.json；只接受白名单文件名，不接受路径。"""
    name = (name or "").strip()
    if not name or name in (".", "..") or not PRESET_RE.match(name):
        return None
    return PRESETS_DIR / (name + ".json")


def list_presets() -> list:
    if not PRESETS_DIR.is_dir():
        return []
    out: list = []
    for f in sorted(PRESETS_DIR.glob("*.json")):
        if preset_file(f.stem) is None:
            continue
        info: dict = {"name": f.stem, "file": f.name}
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            info["error"] = "读不出 JSON"
            out.append(info)
            continue
        if isinstance(data, dict):
            info["planets"] = len(data.get("planets") or [])
            info["updated"] = str(data.get("updated") or "")
            sys_cfg = data.get("system") if isinstance(data.get("system"), dict) else {}
            info["title"] = str(sys_cfg.get("title") or "")
            info["label"] = str(sys_cfg.get("subtitle") or data.get("label") or "")
        out.append(info)
    return out


def backup_config() -> str:
    """写盘前备份当前 planets.json，保留最近 BACKUP_KEEP 份。"""
    if not CONFIG_PATH.exists():
        return ""
    try:
        BACKUP_DIR.mkdir(exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        target = BACKUP_DIR / f"planets.{stamp}.json"
        n = 1
        while target.exists():
            target = BACKUP_DIR / f"planets.{stamp}-{n}.json"
            n += 1
        shutil.copy2(CONFIG_PATH, target)
        olds = sorted(BACKUP_DIR.glob("planets.*.json"))
        for old in olds[:-BACKUP_KEEP]:
            try:
                old.unlink()
            except OSError:
                pass
        return target.name
    except OSError as exc:
        log(f"备份配置失败：{exc}")
        return ""


def save_config(cfg: dict) -> tuple[bool, str]:
    backup_config()
    cfg["updated"] = datetime.now().strftime("%Y-%m-%d")
    tmp = CONFIG_PATH.with_name(CONFIG_PATH.name + ".tmp")
    try:
        tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, CONFIG_PATH)
    except OSError as exc:
        try:
            tmp.unlink()
        except OSError:
            pass
        return False, f"写入配置失败：{exc}"
    invalidate_runtime_cache()
    return True, ""


class Handler(BaseHTTPRequestHandler):
    server_version = f"SolarLauncher/{APP_VERSION}-{APP_BUILD}"

    def log_message(self, fmt: str, *args) -> None:  # 静默默认访问日志，避免刷屏
        return

    def _local_only(self) -> bool:
        host = self.headers.get("Host", "")
        return host.startswith("127.0.0.1:") or host.startswith("localhost:")

    def _origin_ok(self) -> bool:
        # 没有 Origin 头视为本机脚本/直接访问；有 Origin 则必须在白名单里
        origin = self.headers.get("Origin")
        if not origin:
            return True
        return origin in ALLOWED_ORIGINS

    def _guard_local(self) -> bool:
        if self._local_only() and self._origin_ok():
            return True
        self._send_json({"ok": False, "message": "只接受本机太阳系页面访问"}, 403)
        return False

    def _send_json(self, payload: dict, code: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_static(self, filename: str, ctype: str) -> None:
        path = BASE / filename
        if not path.exists():
            self._send_json({"ok": False, "message": f"静态文件不存在：{filename}"}, 404)
            return
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > JSON_BODY_LIMIT:
            return {}
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    def _state_payload(self, cfg: dict) -> dict:
        return {
            "runtime": all_runtime(cfg),
            "jobs": job_snapshot(),
            "recent": load_recent(),
            "metrics": load_metrics(),
            "preset": str(cfg.get("preset") or ""),
            "now": datetime.now().isoformat(timespec="seconds"),
        }

    def do_GET(self) -> None:  # noqa: N802
        try:
            self._route_get()
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:  # 未捕获异常统一回 JSON 500，页面才能读到可读信息
            log(f"GET {self.path} 处理异常：{exc}")
            try:
                self._send_json({"ok": False, "message": f"启动器内部错误：{exc}"}, 500)
            except OSError:
                pass

    def _route_get(self) -> None:
        if not self._guard_local():
            return
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        if path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        if path in STATIC_FILES:
            self._send_static(*STATIC_FILES[path])
            return
        if path == "/api/version":
            self._send_json({
                "ok": True,
                "version": APP_VERSION,
                "build": APP_BUILD,
                "protocol": "solar-system",
                "pid": os.getpid(),
                "started": STARTED_AT,
            })
            return
        if path == "/api/state":
            cfg = load_config()
            payload = self._state_payload(cfg)
            payload["config"] = cfg
            self._send_json(payload)
            return
        if path == "/api/status":
            self._send_json(self._state_payload(load_config()))
            return
        if path == "/api/presets":
            cfg = load_config()
            self._send_json({"ok": True, "presets": list_presets(), "current": str(cfg.get("preset") or "")})
            return
        self._send_json({"ok": False, "message": f"接口不存在：{path}（启动器版本 {VERSION_TEXT}，可关闭窗口后重新运行「启动-太阳系.cmd」）"}, 404)

    def do_POST(self) -> None:  # noqa: N802
        try:
            self._route_post()
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:
            log(f"POST {self.path} 处理异常：{exc}")
            try:
                self._send_json({"ok": False, "message": f"启动器内部错误：{exc}"}, 500)
            except OSError:
                pass

    def _route_post(self) -> None:
        if not self._guard_local():
            return
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        if path in (
            "/api/open",
            "/api/satellite",
            "/api/satellite/reveal",
            "/api/satellite/list",
            "/api/satellite/item",
            "/api/edit/planet",
            "/api/edit/delete",
            "/api/edit/flags",
            "/api/edit/system",
            "/api/presets/apply",
        ):
            # 只接受 JSON 请求体，挡住跨站表单式请求
            ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if ctype != "application/json":
                self._send_json({"ok": False, "message": "只接受 application/json 请求"}, 415)
                return
        payload = self._read_json()
        cfg = load_config()

        if path == "/api/open":
            pid = payload.get("id")
            if pid == "sun":
                self._handle_sun_open(payload)
                return
            planet = next((p for p in cfg.get("planets", []) if p.get("id") == pid), None)
            if planet is None:
                self._send_json({"ok": False, "message": "行星不在配置里"}, 404)
                return
            if job_busy(pid):
                self._send_json(
                    {"ok": False, "busy": True, "message": f"{planet.get('name') or pid} 正在启动中，请稍候…"},
                    409,
                )
                return
            if needs_wait(planet):
                create_job(pid, planet)
                t_async = time.time()
                threading.Thread(target=run_open_job, args=(pid, planet, cfg, t_async), daemon=True).start()
                log(f"open {pid}: 后台启动中")
                self._send_json(
                    {"ok": True, "accepted": True, "message": f"正在启动「{planet.get('name') or pid}」…"},
                    200,
                )
                return
            t0 = time.time()
            result = open_planet(planet, cfg)
            ms = int((time.time() - t0) * 1000)
            create_job(pid, planet)
            finish_job(pid, result)
            record_metric(planet, ms, "ok" if result.get("ok") else "fail", result.get("action") or "")
            if result.get("ok"):
                record_recent(planet, ms)
            invalidate_runtime_cache()
            log(f"open {pid}: {result.get('message')}")
            self._send_json(result, 200 if result.get("ok") else 409)
            return

        if path == "/api/satellite":
            result = open_satellite(cfg, payload.get("id", ""), payload.get("satellite", ""))
            self._send_json(result, 200 if result.get("ok") else 404)
            return

        if path == "/api/satellite/reveal":
            planet, sat, err = find_satellite(cfg, str(payload.get("id") or ""), str(payload.get("satellite") or ""))
            if sat is None:
                self._send_json({"ok": False, "message": err}, 404)
                return
            target = satellite_target(cfg, planet, sat)
            if target is None:
                self._send_json({"ok": False, "message": "卫星没有配置路径"}, 400)
                return
            ok, msg = reveal_path(target)
            self._send_json({"ok": ok, "message": msg}, 200 if ok else 404)
            return

        if path == "/api/satellite/list":
            planet, sat, err = find_satellite(cfg, str(payload.get("id") or ""), str(payload.get("satellite") or ""))
            if sat is None:
                self._send_json({"ok": False, "message": err}, 404)
                return
            target = satellite_target(cfg, planet, sat)
            if target is None:
                self._send_json({"ok": False, "message": "卫星没有配置路径"}, 400)
                return
            result = list_satellite_dir(target)
            self._send_json(result, 200 if result.get("ok") else 404)
            return

        if path == "/api/satellite/item":
            result = open_satellite_item(
                cfg,
                str(payload.get("id") or ""),
                str(payload.get("satellite") or ""),
                str(payload.get("name") or ""),
            )
            self._send_json(result, 200 if result.get("ok") else 404)
            return

        if path == "/api/edit/planet":
            self._handle_edit_planet(payload)
            return

        if path == "/api/edit/delete":
            self._handle_delete_planet(payload)
            return

        if path == "/api/edit/flags":
            self._handle_edit_flags(payload)
            return

        if path == "/api/edit/system":
            self._handle_edit_system(payload)
            return

        if path == "/api/presets/apply":
            self._handle_apply_preset(payload)
            return

        self._send_json({"ok": False, "message": f"接口不存在：{path}（启动器版本 {VERSION_TEXT}，可关闭窗口后重新运行「启动-太阳系.cmd」）"}, 404)

    def _handle_edit_planet(self, payload: dict) -> None:
        raw = payload.get("planet")
        if not isinstance(raw, dict):
            self._send_json({"ok": False, "message": "请求里缺少 planet 对象"}, 400)
            return
        with _config_lock:
            cfg = load_config()
            pid = _s(raw.get("id"))
            idx, existing = find_planet(cfg, pid)
            if existing is not None and existing.get("locked"):
                self._send_json(
                    {"ok": False, "message": f"{existing.get('name') or pid} 已锁定：先在中枢设置里解锁再编辑"},
                    409,
                )
                return
            planet, err = sanitize_planet(raw, existing, cfg)
            if err:
                self._send_json({"ok": False, "message": err}, 400)
                return
            planets = cfg.setdefault("planets", [])
            is_new = existing is None
            if is_new:
                planets.append(planet)
            else:
                planets[idx] = planet
            ok, err = save_config(cfg)
            if not ok:
                self._send_json({"ok": False, "message": err}, 500)
                return
        log(f"edit planet {planet['id']}: {'新建' if is_new else '更新'}「{planet['name']}」")
        self._send_json({
            "ok": True,
            "created": is_new,
            "message": f"已{'新建' if is_new else '保存'}「{planet['name']}」",
            "config": cfg,
        })

    def _handle_sun_open(self, payload: dict) -> None:
        """太阳的打开动作：action=dblclick 用 sun.dblclick 的入口（当前＝Obsidian 打开「文档」库）。"""
        action = str(payload.get("action") or "dblclick")
        cfg = load_config()
        sun = cfg.get("sun") or {}
        entry = sun.get("dblclick") if action == "dblclick" else sun.get("entry")
        if not isinstance(entry, dict) or not entry.get("type") or entry.get("type") == "none":
            self._send_json({"ok": False, "message": "太阳没有配置双击入口（planets.json 的 sun.dblclick）"}, 404)
            return
        pseudo = {"id": "sun", "name": sun.get("label") or "太阳", "entry": entry}
        result = open_planet(pseudo, cfg)
        log(f"open sun({action}): {result.get('message')}")
        self._send_json(result, 200 if result.get("ok") else 409)

    def _handle_delete_planet(self, payload: dict) -> None:
        pid = str(payload.get("id") or "").strip()
        with _config_lock:
            cfg = load_config()
            idx, existing = find_planet(cfg, pid)
            if existing is None:
                self._send_json({"ok": False, "message": "行星不在配置里"}, 404)
                return
            if existing.get("locked"):
                self._send_json(
                    {"ok": False, "message": f"{existing.get('name') or pid} 已锁定：先在中枢设置里解锁再删除"},
                    409,
                )
                return
            cfg.get("planets", []).pop(idx)
            grads = cfg.get("gravities") or []
            cfg["gravities"] = [
                g for g in grads if not (isinstance(g, dict) and (g.get("a") == pid or g.get("b") == pid))
            ]
            ok, err = save_config(cfg)
            if not ok:
                self._send_json({"ok": False, "message": err}, 500)
                return
        label = existing.get("name") or pid
        log(f"edit planet {pid}: 删除「{label}」（只删配置，不动目录）")
        self._send_json({
            "ok": True,
            "message": f"已删除「{label}」（只删配置，磁盘目录没动）",
            "config": cfg,
        })

    def _handle_edit_flags(self, payload: dict) -> None:
        """隐藏 / 锁定：只改这两个布尔字段，其它字段原样保留。"""
        pid = str(payload.get("id") or "").strip()
        if not any(k in payload for k in ("hidden", "locked")):
            self._send_json({"ok": False, "message": "请求里既没有 hidden 也没有 locked"}, 400)
            return
        with _config_lock:
            cfg = load_config()
            idx, existing = find_planet(cfg, pid)
            if existing is None:
                self._send_json({"ok": False, "message": "行星不在配置里"}, 404)
                return
            msgs = []
            for key, on_text, off_text in (("hidden", "已隐藏", "已恢复显示"), ("locked", "已锁定", "已解锁")):
                if key not in payload:
                    continue
                if payload.get(key):
                    existing[key] = True
                    msgs.append(on_text)
                else:
                    existing.pop(key, None)
                    msgs.append(off_text)
            ok, err = save_config(cfg)
            if not ok:
                self._send_json({"ok": False, "message": err}, 500)
                return
        label = existing.get("name") or pid
        log(f"edit planet {pid}: {'/'.join(msgs)}「{label}」")
        self._send_json({"ok": True, "message": f"「{label}」{'、'.join(msgs)}", "config": cfg})

    def _handle_edit_system(self, payload: dict) -> None:
        """星系名称（F9）：system.title / system.subtitle。"""
        title = _s(payload.get("title"))
        subtitle = _s(payload.get("subtitle"))
        if not title:
            self._send_json({"ok": False, "message": "星系名称不能为空"}, 400)
            return
        if len(title) > 24:
            self._send_json({"ok": False, "message": "星系名称最多 24 字"}, 400)
            return
        if len(subtitle) > 24:
            self._send_json({"ok": False, "message": "副标题最多 24 字"}, 400)
            return
        with _config_lock:
            cfg = load_config()
            sys_cfg = cfg.get("system") if isinstance(cfg.get("system"), dict) else {}
            sys_cfg["title"] = title
            if subtitle:
                sys_cfg["subtitle"] = subtitle
            else:
                sys_cfg.pop("subtitle", None)
            cfg["system"] = sys_cfg
            ok, err = save_config(cfg)
            if not ok:
                self._send_json({"ok": False, "message": err}, 500)
                return
        log(f"edit system: 星系名称「{title}」")
        self._send_json({"ok": True, "message": f"星系名称已改为「{title}」", "config": cfg})

    def _handle_apply_preset(self, payload: dict) -> None:
        """配置预设（F8b）：把 presets/<name>.json 整套写回 planets.json，写前自动备份。"""
        name = str(payload.get("name") or "").strip()
        src = preset_file(name)
        if src is None or not src.exists():
            self._send_json({"ok": False, "message": f"预设不存在：{name or '（空）'}"}, 404)
            return
        with _config_lock:
            try:
                data = json.loads(src.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                self._send_json({"ok": False, "message": f"预设读不出来：{exc}"}, 400)
                return
            if not isinstance(data, dict) or not isinstance(data.get("planets"), list) or not data.get("planets"):
                self._send_json({"ok": False, "message": "预设格式不对：需要含 planets 列表的完整配置"}, 400)
                return
            for p in data["planets"]:
                if not isinstance(p, dict) or not ID_RE.match(_s(p.get("id"))):
                    self._send_json({"ok": False, "message": "预设里有不合法的星球 id"}, 400)
                    return
            if not isinstance(data.get("system"), dict):
                data["system"] = {"title": "太阳系", "subtitle": str(data.get("label") or "")}
            data["preset"] = name
            ok, err = save_config(data)
            if not ok:
                self._send_json({"ok": False, "message": err}, 500)
                return
            cfg = data
        log(f"preset apply: {name}（{len(cfg.get('planets') or [])} 颗；原配置已备份到 _backups）")
        self._send_json({
            "ok": True,
            "message": f"已切换到预设「{name}」（原配置已备份到 _backups）",
            "config": cfg,
            "preset": name,
        })


def already_running(port: int) -> bool:
    return port_open("127.0.0.1", port)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    parser = argparse.ArgumentParser(description="太阳系本地启动器")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    ALLOWED_ORIGINS.update(
        {
            f"http://127.0.0.1:{args.port}",
            f"http://localhost:{args.port}",
        }
    )

    url = f"http://127.0.0.1:{args.port}/"

    if already_running(args.port):
        log(f"太阳系页面已在运行：{url}，直接打开浏览器")
        if not args.no_browser:
            webbrowser.open(url, new=2)
        return 0

    if not CONFIG_PATH.exists():
        log(f"找不到配置文件：{CONFIG_PATH}")
        return 1

    httpd = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    httpd.daemon_threads = True

    log("太阳系本地启动器已启动")
    log(f"页面地址：{url}")
    log(f"配置文件：{CONFIG_PATH}")
    log("只监听本机 127.0.0.1；关闭此窗口即停止。")

    if not args.no_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url, new=2)).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        log("已停止")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())