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
10. 手机端（2026-12-24）：--lan 开启时监听 0.0.0.0，局域网设备用电脑窗口里的 6 位口令换 HttpOnly Cookie；
   手机端只读遥控：能读状态、能叫电脑打开中枢，编辑 / 删除 / 预设 / 卫星目录一律 403，配置里的本机路径不下发。
11. 批 6 / 批 7（2026-12-24）：手机端修复（自定义缩放滑块、顶栏折叠、只看已点亮放大、隐藏配色图例）与星球视图骨架
   （预览抽屉「进入星球」+ 双击星球进入、WebGL 球体、中键 / 手形左键 / 触屏单指旋转、降级 SVG）——全部在页面侧，启动器无新接口。
12. 批 8（2026-12-25）：星穹外观细化（星点 + 0.08× 反向视差、行星环前后遮挡、外部光晕、自转、#planet/<id> 刷新恢复）、
   柯伊伯带平滑显隐、勾选引力线后开关柯伊伯带引力线失效修复、手机端「打开手机端」跳转中枢手机端页面入口
   ——全部在页面侧，启动器只改版本号，无新接口。
13. 批 9（2026-12-25）：编辑模式拖拽改轨（同级变序插入）+ 流放太阳系之外：
   POST /api/edit/reorder {tier, ids}（校验 ids 是该级别主轨道全部星球、锁定星球位置不动、按原 orbit 值升序重新分配）、
   POST /api/edit/exile {id, on}（设 / 清 exile + exiledAt，锁定拒 409；召回时原轨被占 → 排到同级末尾）；
   sanitize_planet 的 flags 循环加 exile / exiledAt；planets.json schema 升 0.5（向后兼容 0.4，旧数据无 exile 按 false）。
   两接口不在 REMOTE_POST_ALLOWED（手机只读照旧拦得住）。
14. 批 10（2026-12-25）：黑洞 = 回收站。POST /api/edit/drop {id}（移入 blackhole[]，reason=dropped，锁定 409）、
   /api/edit/delete 改成「移入 blackhole[]，reason=deleted」（不再 pop；磁盘目录仍不动，锁定仍 409）、
   POST /api/blackhole/restore {key}（放回 planets，清 hidden / exile / exiledAt，id 冲突 409，原轨被占 → 同级末尾）、
   POST /api/blackhole/purge {key}（彻底销毁单条）、POST /api/blackhole/empty {}（只清回收站，不动流放区）。
   blackhole[] 条目 {planet, reason, at, fromOrbit}；key = "<at>|<planet.id>"。remote_config 不下发 blackhole。
   以上接口都不在 REMOTE_POST_ALLOWED（手机只读照旧拦得住）。
15. 批 12（2026-12-25）：材质球 + 球面贴图接入。POST /api/texture {id, dataUrl}（只收 dataUrl，前缀白名单
   png / jpeg / webp、base64 解码 ≤512KB、魔术字节校验 → 写 tex/<id>.<ext>，同名覆盖；锁定星球拒 409；
   不进 REMOTE_POST_ALLOWED）、GET /tex/<file>（同源只读贴图，Cache-Control: no-store）、sanitize_look 白名单
   加 look.custom（^tex/[a-z0-9-]+\\.(png|jpg|webp)$ 且文件存在）；tex/ 按需创建，不进 _backups。

启动：python 启动器.py --port 8799
手机端：python 启动器.py --port 8799 --lan（同 Wi-Fi 手机打开 http://<电脑局域网IP>:8799/，输入窗口里的手机口令）
版本：APP_VERSION（v0.1.5，三段式 0.1.5）+ APP_BUILD（Build-261225.15，年份后两位+月+日.累计构建次数），与页面 太阳系.js 保持一致，
通过 GET /api/version 握手，版本不一致时页面顶部给出重启提示。
"""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import os
import re
import secrets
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
TEX_DIR = BASE / "tex"
APP_VERSION = "0.1.5"
APP_BUILD = "Build-261225.15"
VERSION_TEXT = f"v{APP_VERSION} {APP_BUILD}"
STARTED_AT = datetime.now().isoformat(timespec="seconds")
DEFAULT_PORT = 8799
PROBE_TIMEOUT = 0.35
START_WAIT_SECONDS = 12
STATUS_TTL_SECONDS = 30   # 2026-12-26 性能：与页面 15 秒轮询对齐（30s 内复用探测结果）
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
LOOK_CUSTOM_RE = re.compile(r"^tex/[a-z0-9-]+\.(png|jpg|webp)$")
TEX_NAME_RE = re.compile(r"^[a-z0-9-]+\.(png|jpg|webp)$")
TEX_DATAURL_RE = re.compile(r"^data:image/(png|jpeg|jpg|webp);base64,([A-Za-z0-9+/]+={0,2})$")
TEXTURE_MAX_BYTES = 512 * 1024
TEXTURE_BODY_LIMIT = 2 * 1024 * 1024
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_config_lock = threading.Lock()

# 允许跨源调用本服务的来源，由 main() 按实际端口写入
ALLOWED_ORIGINS: set[str] = set()

# 手机端（--lan）：默认关闭；开启后由 main() 生成 6 位口令，会话令牌只放内存，不落盘
LAN_ENABLED = False
_auth_code = ""
_auth_tokens: dict[str, float] = {}
_auth_fails = 0
_auth_lock_until = 0.0
_auth_lock = threading.Lock()
AUTH_COOKIE = "solar_remote"
AUTH_MAX_FAILS = 5
AUTH_LOCK_SECONDS = 60
AUTH_TOKEN_TTL_SECONDS = 12 * 3600
REMOTE_POST_ALLOWED = {"/api/open", "/api/satellite"}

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

# 2026-12-26 性能：静态文件 / 贴图按 (mtime_ns, size) 缓存，文件没改就不重复读盘（no-store 语义不变）
_file_cache_lock = threading.Lock()
_file_cache: dict[str, tuple[int, int, bytes]] = {}


def cached_file_bytes(path: Path) -> bytes:
    """读文件字节；同一路径、mtime_ns 与大小都没变时直接用内存缓存。"""
    st = path.stat()
    key = str(path)
    with _file_cache_lock:
        hit = _file_cache.get(key)
        if hit is not None and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
            return hit[2]
    data = path.read_bytes()
    with _file_cache_lock:
        _file_cache[key] = (st.st_mtime_ns, st.st_size, data)
    return data

_jobs_lock = threading.Lock()
_jobs: dict[str, dict] = {}

_recent_lock = threading.Lock()


def log(msg: str) -> None:
    stamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{stamp}] {msg}", flush=True)


def lan_ips() -> list[str]:
    """列出本机可能的局域网 IPv4 地址，只用于在启动器窗口打印手机地址。"""
    ips: list[str] = []

    def usable(ip: str) -> bool:
        # 跳过回环、APIPA（169.254.*）与基准测试段（198.18./198.19.，常见于代理 TUN 网卡）
        return bool(ip) and not ip.startswith(("127.", "169.254.", "198.18.", "198.19."))

    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("10.255.255.255", 1))
        ip = probe.getsockname()[0]
        if usable(ip) and ip not in ips:
            ips.append(ip)
    except OSError:
        pass
    finally:
        probe.close()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if usable(ip) and ip not in ips:
                ips.append(ip)
    except OSError:
        pass
    return ips


def issue_token() -> str:
    token = secrets.token_urlsafe(24)
    now = time.time()
    with _auth_lock:
        for key in [k for k, exp in _auth_tokens.items() if exp < now]:
            _auth_tokens.pop(key, None)
        _auth_tokens[token] = now + AUTH_TOKEN_TTL_SECONDS
    return token


def token_valid(token: str) -> bool:
    if not token:
        return False
    now = time.time()
    with _auth_lock:
        exp = _auth_tokens.get(token)
        if exp is None:
            return False
        if exp < now:
            _auth_tokens.pop(token, None)
            return False
        return True


def remote_config(cfg: dict) -> dict:
    """手机端拿到的配置：去掉本机绝对路径与启动命令，只留展示与遥控必需的字段。"""
    out = json.loads(json.dumps(cfg, ensure_ascii=False))
    for key in ("root", "machine", "excluded", "blackhole"):
        out.pop(key, None)
    sun = out.get("sun")
    if isinstance(sun, dict):
        sun.pop("entry", None)
    for planet in out.get("planets") or []:
        if not isinstance(planet, dict):
            continue
        planet.pop("path", None)
        entry = planet.get("entry")
        if isinstance(entry, dict):
            for key in ("cmd", "html", "path", "run", "args"):
                entry.pop(key, None)
        for sat in planet.get("satellites") or []:
            if isinstance(sat, dict):
                sat.pop("path", None)
    return out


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
    """所有行星的运行时状态：30 秒 TTL 缓存 + 多线程并行探测，避免串行等待。"""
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


def write_json_atomic(path: Path, data) -> None:
    """2026-12-26 修补：原子写 JSON（tmp + os.replace）——写一半被打断也不会把整份记录清空。"""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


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
            write_json_atomic(RECENT_PATH, items)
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
            write_json_atomic(METRICS_PATH, items)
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


def blackhole_list(cfg: dict) -> list:
    """批 10：回收站（blackhole[]）条目列表；旧数据没有这个字段按 [] 处理。"""
    bh = cfg.get("blackhole")
    return bh if isinstance(bh, list) else []


def blackhole_key(entry: dict) -> str:
    """批 10：黑洞条目的前端句柄 = "<at>|<planet.id>"（at 精确到秒，同一颗星两次丢入不会同秒）。"""
    planet = entry.get("planet") if isinstance(entry.get("planet"), dict) else {}
    return f"{entry.get('at') or ''}|{planet.get('id') or ''}"


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def is_kuiper_planet(p: dict) -> bool:
    """与前端 isKuiper() 同口径：未点亮 / 没有入口 / 入口类型 none 的星球在柯伊伯带，不占主轨（批 9）。"""
    entry = p.get("entry")
    return (
        p.get("tier") == "draft"
        or not isinstance(entry, dict)
        or not entry.get("type")
        or entry.get("type") == "none"
    )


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


def prune_texture_siblings(cfg: dict, pid: str, keep: str) -> None:
    """2026-12-26 修补：换格式覆盖后，删掉同 id 其它后缀的旧贴图（配置与黑洞记录里没人引用的才删）。"""
    refs = {keep}
    for p in cfg.get("planets") or []:
        lk = p.get("look") if isinstance(p, dict) else None
        if isinstance(lk, dict) and isinstance(lk.get("custom"), str):
            refs.add(lk["custom"])
    for e in blackhole_list(cfg):
        pl = e.get("planet") if isinstance(e, dict) else None
        lk = pl.get("look") if isinstance(pl, dict) else None
        if isinstance(lk, dict) and isinstance(lk.get("custom"), str):
            refs.add(lk["custom"])   # 黑洞世界里的记录恢复后还要用，不能删
    for other in ("png", "jpg", "webp"):
        rel = f"tex/{pid}.{other}"
        if rel in refs:
            continue
        stale = TEX_DIR / f"{pid}.{other}"
        try:
            if stale.is_file():
                stale.unlink()
                log(f"texture {pid}: 清掉旧后缀贴图 {rel}")
        except OSError:
            pass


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


def texture_magic_ok(ext: str, data: bytes) -> bool:
    """批 12：贴图魔术字节校验（png / jpg / webp），不接受伪装成图片的其它内容。"""
    if ext == "png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == "jpg":
        return data.startswith(b"\xff\xd8\xff")
    if ext == "webp":
        return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return False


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
    # 批 12：自定义贴图（材质球）——只认 tex/<英文 id>.<png|jpg|webp> 且文件真实存在
    custom = _s(raw.get("custom"))
    if custom:
        if not LOOK_CUSTOM_RE.match(custom):
            return None, "贴图路径不合法：只能是 tex/<英文 id>.png|jpg|webp"
        try:
            tex_file = (BASE / custom).resolve()
            tex_ok = tex_file.parent == TEX_DIR.resolve() and tex_file.is_file()
        except OSError:
            tex_ok = False
        if not tex_ok:
            return None, f"贴图文件不存在：{custom}（请重新选择图片上传）"
        look["custom"] = custom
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
    # 批 9：流放（exile + exiledAt）
    for flag in ("hidden", "locked", "exile"):
        if flag in raw:
            if raw.get(flag):
                planet[flag] = True
            else:
                planet.pop(flag, None)
    if "exiledAt" in raw:
        at = _s(raw.get("exiledAt"))
        if at and planet.get("exile"):
            planet["exiledAt"] = at[:40]
        else:
            planet.pop("exiledAt", None)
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

    def _client_is_loopback(self) -> bool:
        addr = self.client_address[0] if self.client_address else ""
        return addr.startswith("127.") or addr in ("::1", "::ffff:127.0.0.1")

    def _local_only(self) -> bool:
        # 本机 = Host 是回环地址且连接来源也是回环（--lan 下挡住局域网伪造 Host: 127.0.0.1 的请求）
        host = (self.headers.get("Host") or "").lower()
        if not (host.startswith("127.0.0.1:") or host.startswith("localhost:")):
            return False
        return self._client_is_loopback()

    def _origin_ok(self) -> bool:
        # 没有 Origin 头视为本机脚本/直接访问；有 Origin 则必须在白名单里
        origin = self.headers.get("Origin")
        if not origin:
            return True
        return origin in ALLOWED_ORIGINS

    def _cookie_token_ok(self) -> bool:
        cookie = self.headers.get("Cookie") or ""
        for part in cookie.split(";"):
            name, _, value = part.strip().partition("=")
            if name == AUTH_COOKIE and token_valid(value):
                return True
        return False

    def _resolve_role(self) -> str:
        """local = 本机；remote = 手机端口令已通过；guest = 局域网里还没认证。"""
        if self._local_only():
            return "local"
        if LAN_ENABLED and self._cookie_token_ok():
            return "remote"
        return "guest"

    def _same_host_origin(self) -> bool:
        # 手机端 POST 必须带与 Host 完全一致的 Origin，挡住跨站表单与第三方脚本
        origin = self.headers.get("Origin") or ""
        host = self.headers.get("Host") or ""
        return bool(origin) and bool(host) and origin == "http://" + host

    def _deny_guest(self) -> None:
        self._send_json({
            "ok": False,
            "authRequired": True,
            "message": "手机端需要口令：看电脑上「启动-太阳系.cmd」窗口里打印的 6 位手机口令",
        }, 401)

    def _deny_remote(self) -> None:
        self._send_json({"ok": False, "message": "手机端只读：这项操作请到电脑上做"}, 403)

    def _send_json(self, payload: dict, code: int = 200, headers: dict | None = None) -> None:
        if getattr(self, "remote", False) and isinstance(payload, dict):
            payload = dict(payload)
            payload.setdefault("via", "remote")
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _send_static(self, filename: str, ctype: str) -> None:
        path = BASE / filename
        try:
            data = cached_file_bytes(path)   # 2026-12-26 性能：按 mtime 缓存，不重复读整文件
        except OSError:
            self._send_json({"ok": False, "message": f"静态文件不存在：{filename}"}, 404)
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _send_texture_file(self, path: str) -> bool:
        """批 12：同源只读贴图 tex/<id>.<png|jpg|webp>；no-store 保证同名覆盖后立刻拿到新图。"""
        name = path[len("/tex/"):]
        if not TEX_NAME_RE.match(name):
            return False
        target = TEX_DIR / name
        try:
            if not target.is_file() or target.resolve().parent != TEX_DIR.resolve():
                return False
            data = cached_file_bytes(target)   # 2026-12-26 性能：贴图按 mtime 缓存（同名覆盖后 mtime 变 → 取新图）
        except OSError:
            return False
        ctype = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp"}[name.rsplit(".", 1)[1]]
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)
        return True

    def _read_json(self, limit: int = JSON_BODY_LIMIT) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > limit:
            return {}
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    def _state_payload(self, cfg: dict, remote: bool = False, fresh: bool = False) -> dict:
        return {
            "runtime": all_runtime(cfg, fresh),
            "jobs": job_snapshot(),
            "recent": load_recent(),
            "metrics": load_metrics(),
            "preset": str(cfg.get("preset") or ""),
            "remote": bool(remote),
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
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        role = self._resolve_role()
        self.remote = role == "remote"
        if role == "local" and not self._origin_ok():
            self._send_json({"ok": False, "message": "只接受本机太阳系页面访问"}, 403)
            return
        if role == "guest" and not LAN_ENABLED:
            self._send_json({"ok": False, "message": "只接受本机太阳系页面访问"}, 403)
            return
        if path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        if path in STATIC_FILES:
            # --lan 下静态页面也发给未认证设备：页面自己弹口令闸门
            self._send_static(*STATIC_FILES[path])
            return
        if role == "guest" and path != "/api/version":
            self._deny_guest()
            return
        if path.startswith("/tex/"):
            if not self._send_texture_file(path):
                self._send_json({"ok": False, "message": "贴图不存在"}, 404)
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
            payload = self._state_payload(cfg, self.remote)
            payload["config"] = remote_config(cfg) if self.remote else cfg
            self._send_json(payload)
            return
        if path == "/api/status":
            # 2026-12-26：默认吃 30 秒缓存；页面「刷新状态」按钮带 ?fresh=1 才强制重新探测端口
            fresh = "1" in urllib.parse.parse_qs(parsed.query).get("fresh", [])
            self._send_json(self._state_payload(load_config(), self.remote, fresh))
            return
        if path == "/api/presets":
            if self.remote:
                self._deny_remote()
                return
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
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        role = self._resolve_role()
        self.remote = role == "remote"
        if role == "guest":
            if LAN_ENABLED and path == "/api/auth":
                if not self._same_host_origin():
                    self._send_json({"ok": False, "message": "手机端请求来源不对，已拒绝"}, 403)
                    return
                self._handle_auth(self._read_json())
                return
            if LAN_ENABLED:
                self._deny_guest()
            else:
                self._send_json({"ok": False, "message": "只接受本机太阳系页面访问"}, 403)
            return
        if role == "local" and not self._origin_ok():
            self._send_json({"ok": False, "message": "只接受本机太阳系页面访问"}, 403)
            return
        if role == "remote" and not self._same_host_origin():
            self._send_json({"ok": False, "message": "手机端请求来源不对，已拒绝"}, 403)
            return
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
            "/api/edit/reorder",
            "/api/edit/exile",
            "/api/edit/drop",
            "/api/texture",
            "/api/blackhole/restore",
            "/api/blackhole/purge",
            "/api/blackhole/empty",
            "/api/presets/apply",
        ):
            # 只接受 JSON 请求体，挡住跨站表单式请求
            ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if ctype != "application/json":
                self._send_json({"ok": False, "message": "只接受 application/json 请求"}, 415)
                return
        if path == "/api/auth":
            self._send_json({"ok": False, "message": "本机访问不需要口令"}, 400)
            return
        if role == "remote" and path not in REMOTE_POST_ALLOWED:
            self._deny_remote()
            return
        payload = self._read_json(TEXTURE_BODY_LIMIT if path == "/api/texture" else JSON_BODY_LIMIT)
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

        if path == "/api/edit/reorder":
            self._handle_edit_reorder(payload)
            return

        if path == "/api/edit/exile":
            self._handle_edit_exile(payload)
            return

        if path == "/api/edit/drop":
            self._handle_edit_drop(payload)
            return

        if path == "/api/texture":
            self._handle_texture(payload)
            return

        if path == "/api/blackhole/restore":
            self._handle_blackhole_restore(payload)
            return

        if path == "/api/blackhole/purge":
            self._handle_blackhole_purge(payload)
            return

        if path == "/api/blackhole/empty":
            self._handle_blackhole_empty(payload)
            return

        if path == "/api/presets/apply":
            self._handle_apply_preset(payload)
            return

        self._send_json({"ok": False, "message": f"接口不存在：{path}（启动器版本 {VERSION_TEXT}，可关闭窗口后重新运行「启动-太阳系.cmd」）"}, 404)

    def _handle_auth(self, payload: dict) -> None:
        """手机端口令换 Cookie：连续错 5 次锁 60 秒；口令只在启动器窗口里显示。"""
        global _auth_fails, _auth_lock_until
        code = str(payload.get("code") or "").strip()
        now = time.time()
        locked = 0
        ok = False
        with _auth_lock:
            if now < _auth_lock_until:
                locked = int(_auth_lock_until - now) + 1
            else:
                ok = bool(code) and secrets.compare_digest(code, _auth_code)
                if ok:
                    _auth_fails = 0
                else:
                    _auth_fails += 1
                    if _auth_fails >= AUTH_MAX_FAILS:
                        _auth_fails = 0
                        _auth_lock_until = now + AUTH_LOCK_SECONDS
                        log("手机口令连续输错 5 次：锁定 60 秒")
        if locked:
            self._send_json({
                "ok": False,
                "authRequired": True,
                "message": f"口令输错次数过多，请 {locked} 秒后再试",
            }, 429)
            return
        if not ok:
            log("手机口令输入错误")
            self._send_json({
                "ok": False,
                "authRequired": True,
                "message": "口令不对：看电脑上「启动-太阳系.cmd」窗口里的 6 位手机口令",
            }, 401)
            return
        token = issue_token()
        log("手机端口令验证通过")
        cookie = f"{AUTH_COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={AUTH_TOKEN_TTL_SECONDS}"
        self._send_json({"ok": True, "message": "口令正确"}, 200, {"Set-Cookie": cookie})

    def _handle_texture(self, payload: dict) -> None:
        """批 12：上传自定义贴图（材质球）——只收 dataUrl（不收路径），校验后写 tex/<id>.<ext>（同名覆盖）。"""
        pid = str(payload.get("id") or "").strip()
        if not ID_RE.match(pid):
            self._send_json({"ok": False, "message": "星球 id 不合法：只能用小写字母、数字、连字符"}, 400)
            return
        data_url = payload.get("dataUrl")
        if not isinstance(data_url, str) or not data_url:
            self._send_json({"ok": False, "message": "缺少 dataUrl：只收前端上传的图片数据，不收路径"}, 400)
            return
        m = TEX_DATAURL_RE.match(data_url.strip())
        if not m:
            self._send_json({"ok": False, "message": "图片格式不对：只支持 PNG / JPEG / WebP（dataUrl）"}, 400)
            return
        sub = m.group(1).lower()
        ext = "jpg" if sub in ("jpeg", "jpg") else sub
        try:
            raw = base64.b64decode(m.group(2), validate=True)
        except (binascii.Error, ValueError):
            self._send_json({"ok": False, "message": "图片数据不是合法的 base64"}, 400)
            return
        if not raw:
            self._send_json({"ok": False, "message": "图片数据是空的"}, 400)
            return
        if len(raw) > TEXTURE_MAX_BYTES:
            self._send_json({"ok": False, "message": f"图片太大：{len(raw) // 1024}KB，上限 512KB（请换小一点的图）"}, 413)
            return
        if not texture_magic_ok(ext, raw):
            self._send_json({"ok": False, "message": f"图片内容是坏的：不是有效的 {ext.upper()} 图片"}, 400)
            return
        with _config_lock:
            cfg = load_config()
            _, existing = find_planet(cfg, pid)
            if existing is None and payload.get("new") is not True:
                # 2026-12-26 修补：配置里没有这颗星就拒绝，避免误调接口写出孤儿贴图；
                # 编辑抽屉「新建星球」上传时带 new: true，照旧可以先传贴图再保存
                self._send_json(
                    {"ok": False, "message": f"行星不在配置里：{pid}（先保存星球再传贴图）"},
                    400,
                )
                return
            if existing is not None and existing.get("locked"):
                self._send_json(
                    {"ok": False, "message": f"{existing.get('name') or pid} 已锁定：先在中枢设置里解锁再编辑"},
                    409,
                )
                return
        target = TEX_DIR / (pid + "." + ext)
        tmp = None
        try:
            TEX_DIR.mkdir(exist_ok=True)
            tmp = target.with_name(target.name + ".tmp")
            tmp.write_bytes(raw)
            os.replace(tmp, target)
        except OSError as exc:
            if tmp is not None:
                try:
                    tmp.unlink()
                except OSError:
                    pass
            self._send_json({"ok": False, "message": f"贴图写不进去：{exc}"}, 500)
            return
        rel = f"tex/{pid}.{ext}"
        log(f"texture {pid}: 写入 {rel}（{len(raw)} 字节）")
        self._send_json({"ok": True, "path": rel, "size": len(raw), "message": f"贴图已上传（{rel}）"})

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
            lk_saved = planet.get("look") if isinstance(planet.get("look"), dict) else {}
            keep_tex = lk_saved.get("custom") if isinstance(lk_saved.get("custom"), str) else ""
            if keep_tex:
                prune_texture_siblings(cfg, planet["id"], keep_tex)   # B2：换格式覆盖后清旧后缀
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

    def _to_blackhole(self, cfg: dict, idx: int, planet: dict, reason: str) -> dict:
        """批 10：把 planets[idx] 移进 blackhole[]（回收站），返回新条目。调用方持锁、负责写盘。"""
        planets = cfg.get("planets") or []
        planets.pop(idx)
        bh = blackhole_list(cfg)
        orbit = planet.get("orbit")
        entry = {
            "planet": planet,
            "reason": reason,                       # "dropped" 丢入黑洞 / "deleted" 删除
            "at": now_iso(),
            "fromOrbit": round(float(orbit), 2) if isinstance(orbit, (int, float)) else None,
        }
        bh.append(entry)
        cfg["blackhole"] = bh
        cfg["schema"] = "solar-system/planets@0.5"
        return entry

    def _handle_delete_planet(self, payload: dict) -> None:
        """批 10：删除改成软删 —— 从 planets 移入黑洞世界（回收站），reason=deleted；磁盘目录不动。"""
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
            entry = self._to_blackhole(cfg, idx, existing, "deleted")
            ok, err = save_config(cfg)
            if not ok:
                self._send_json({"ok": False, "message": err}, 500)
                return
        label = existing.get("name") or pid
        log(f"edit planet {pid}: 删除「{label}」→ 移入黑洞世界（回收站，可恢复）")
        self._send_json({
            "ok": True,
            "message": f"已把「{label}」移入黑洞世界（回收站，可恢复）",
            "key": blackhole_key(entry),
            "config": cfg,
        })

    def _handle_edit_drop(self, payload: dict) -> None:
        """批 10：把星球丢入黑洞（拖到左下角黑洞松手确认后调）→ 移入 blackhole[]，reason=dropped。"""
        pid = str(payload.get("id") or "").strip()
        with _config_lock:
            cfg = load_config()
            idx, existing = find_planet(cfg, pid)
            if existing is None:
                self._send_json({"ok": False, "message": "行星不在配置里"}, 404)
                return
            if existing.get("locked"):
                self._send_json(
                    {"ok": False, "message": f"{existing.get('name') or pid} 已锁定：先在中枢设置里解锁再丢入黑洞"},
                    409,
                )
                return
            entry = self._to_blackhole(cfg, idx, existing, "dropped")
            ok, err = save_config(cfg)
            if not ok:
                self._send_json({"ok": False, "message": err}, 500)
                return
        label = existing.get("name") or pid
        log(f"edit planet {pid}: 丢入黑洞「{label}」→ 回收站")
        self._send_json({
            "ok": True,
            "message": f"已把「{label}」丢入黑洞（在黑洞世界可恢复）",
            "key": blackhole_key(entry),
            "config": cfg,
        })

    def _handle_blackhole_restore(self, payload: dict) -> None:
        """批 10：从黑洞世界恢复 / 召回一条记录 → 放回 planets（清 hidden / exile / exiledAt）。"""
        key = str(payload.get("key") or "").strip()
        with _config_lock:
            cfg = load_config()
            bh = blackhole_list(cfg)
            pos = -1
            for i, e in enumerate(bh):
                if isinstance(e, dict) and blackhole_key(e) == key:
                    pos = i
                    break
            if pos < 0:
                self._send_json({"ok": False, "message": "黑洞世界里没有这条记录（可能已被彻底销毁）"}, 404)
                return
            planet = bh[pos].get("planet")
            if not isinstance(planet, dict) or not ID_RE.match(_s(planet.get("id"))):
                self._send_json({"ok": False, "message": "这条记录坏了：缺少星球数据"}, 400)
                return
            pid = str(planet.get("id"))
            _, clash = find_planet(cfg, pid)
            if clash is not None:
                self._send_json({
                    "ok": False,
                    "message": f"太阳系里已有 id 为「{pid}」的星球（{clash.get('name') or pid}）：先改它的 id 或彻底销毁这条",
                }, 409)
                return
            planet.pop("hidden", None)
            planet.pop("exile", None)
            planet.pop("exiledAt", None)
            note = ""
            tier = planet.get("tier")
            if not is_kuiper_planet(planet):
                cur = round(float(planet.get("orbit") or 0), 2)
                others = sorted(
                    round(float(q.get("orbit") or 0), 2)
                    for q in cfg.get("planets") or []
                    if isinstance(q, dict)
                    and q.get("id") != pid
                    and q.get("tier") == tier
                    and not is_kuiper_planet(q)
                    and not q.get("hidden")
                    and not q.get("exile")
                )
                if any(abs(o - cur) < 1e-9 for o in others):
                    planet["orbit"] = round((max(others) if others else cur) + 0.25, 2)
                    note = f"原轨被占，排到同级末尾（{tier}）"
            bh.pop(pos)
            cfg["blackhole"] = bh
            cfg.setdefault("planets", []).append(planet)
            cfg["schema"] = "solar-system/planets@0.5"
            ok, err = save_config(cfg)
            if not ok:
                self._send_json({"ok": False, "message": err}, 500)
                return
        label = planet.get("name") or pid
        log(f"blackhole restore {pid}: 恢复「{label}」到太阳系{('（' + note + '）') if note else ''}")
        self._send_json({
            "ok": True,
            "message": f"已恢复「{label}」到太阳系" + (f"（{note}）" if note else ""),
            "planetId": pid,
            "config": cfg,
        })

    def _handle_blackhole_purge(self, payload: dict) -> None:
        """批 10：彻底销毁黑洞世界里的一条记录（不可恢复；磁盘目录不动）。"""
        key = str(payload.get("key") or "").strip()
        with _config_lock:
            cfg = load_config()
            bh = blackhole_list(cfg)
            pos = -1
            for i, e in enumerate(bh):
                if isinstance(e, dict) and blackhole_key(e) == key:
                    pos = i
                    break
            if pos < 0:
                self._send_json({"ok": False, "message": "黑洞世界里没有这条记录"}, 404)
                return
            entry = bh.pop(pos)
            planet = entry.get("planet") if isinstance(entry.get("planet"), dict) else {}
            label = planet.get("name") or planet.get("id") or "（无名）"
            cfg["blackhole"] = bh
            cfg["schema"] = "solar-system/planets@0.5"
            ok, err = save_config(cfg)
            if not ok:
                self._send_json({"ok": False, "message": err}, 500)
                return
        log(f"blackhole purge: 彻底销毁「{label}」的记录（磁盘目录没动）")
        self._send_json({
            "ok": True,
            "message": f"已彻底销毁「{label}」的记录（磁盘目录没动）",
            "config": cfg,
        })

    def _handle_blackhole_empty(self, payload: dict) -> None:
        """批 10：清空回收站（只清 reason=dropped / deleted，不动流放区）。"""
        with _config_lock:
            cfg = load_config()
            bh = blackhole_list(cfg)
            removed = [e for e in bh if isinstance(e, dict) and e.get("reason") in ("dropped", "deleted")]
            if not removed:
                self._send_json({"ok": False, "message": "回收站里没有可清空的星球"}, 400)
                return
            cfg["blackhole"] = [e for e in bh if not (isinstance(e, dict) and e.get("reason") in ("dropped", "deleted"))]
            cfg["schema"] = "solar-system/planets@0.5"
            ok, err = save_config(cfg)
            if not ok:
                self._send_json({"ok": False, "message": err}, 500)
                return
            n = len(removed)
        log(f"blackhole empty: 清空回收站 {n} 条（流放区未动）")
        self._send_json({
            "ok": True,
            "message": f"已清空回收站（{n} 颗）· 流放区未动",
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

    def _handle_edit_reorder(self, payload: dict) -> None:
        """批 9：拖拽改轨 —— 同级变序插入。
        {tier, ids}：ids 是该级别主轨道（非柯伊伯带、未隐藏、未流放）全部星球的新顺序；
        把该级别原有的 orbit 值按升序重新一一分配（半径集合不变，只是换了主人）；锁定星球位置必须不动（409）。"""
        tier = str(payload.get("tier") or "").strip()
        ids = payload.get("ids")
        if tier not in TIER_KEYS:
            self._send_json({"ok": False, "message": f"不支持的级别：{tier or '（空）'}"}, 400)
            return
        if not isinstance(ids, list) or not ids or not all(isinstance(x, str) and ID_RE.match(x) for x in ids):
            self._send_json({"ok": False, "message": "ids 必须是非空的星球 id 列表"}, 400)
            return
        if len(set(ids)) != len(ids):
            self._send_json({"ok": False, "message": "ids 里有重复的星球 id"}, 400)
            return
        with _config_lock:
            cfg = load_config()
            planets = cfg.get("planets") or []
            members = [
                p for p in planets
                if isinstance(p, dict)
                and p.get("tier") == tier
                and not is_kuiper_planet(p)
                and not p.get("hidden")
                and not p.get("exile")
            ]
            member_ids = [str(p.get("id")) for p in members]
            if len(ids) != len(member_ids) or sorted(ids) != sorted(member_ids):
                self._send_json(
                    {"ok": False, "message": f"ids 必须是「{tier}」级别主轨道上的全部星球（{len(member_ids)} 颗）：不能多、不能少、不能换别的级别"},
                    400,
                )
                return
            before = sorted(members, key=lambda p: float(p.get("orbit") or 0))
            for i, p in enumerate(before):
                if p.get("locked") and ids[i] != p.get("id"):
                    self._send_json(
                        {"ok": False, "message": f"{p.get('name') or p.get('id')} 已锁定：先在中枢设置里解锁再调整轨道"},
                        409,
                    )
                    return
            values = sorted(round(float(p.get("orbit") or 0), 2) for p in members)
            by_id = {str(p.get("id")): p for p in members}
            for pid, val in zip(ids, values):
                by_id[pid]["orbit"] = val
            cfg["schema"] = "solar-system/planets@0.5"
            ok, err = save_config(cfg)
            if not ok:
                self._send_json({"ok": False, "message": err}, 500)
                return
        log(f"edit reorder {tier}: {' → '.join(ids)}（原轨值不变、换主人）")
        self._send_json({"ok": True, "message": f"已调整「{tier}」级别的轨道顺序", "tier": tier, "ids": ids, "config": cfg})

    def _handle_edit_exile(self, payload: dict) -> None:
        """批 9：流放太阳系之外 / 召回。
        {id, on:true} → exile:true + exiledAt；{id, on:false} → 清 exile / exiledAt（原轨被占 → 排到同级末尾）。"""
        pid = str(payload.get("id") or "").strip()
        on = payload.get("on", True)
        if not isinstance(on, bool):
            self._send_json({"ok": False, "message": "on 必须是 true / false"}, 400)
            return
        note = ""
        with _config_lock:
            cfg = load_config()
            idx, existing = find_planet(cfg, pid)
            if existing is None:
                self._send_json({"ok": False, "message": "行星不在配置里"}, 404)
                return
            if existing.get("locked"):
                self._send_json(
                    {"ok": False, "message": f"{existing.get('name') or pid} 已锁定：先在中枢设置里解锁再流放 / 召回"},
                    409,
                )
                return
            if on:
                existing["exile"] = True
                existing["exiledAt"] = datetime.now().astimezone().isoformat(timespec="seconds")
            else:
                existing.pop("exile", None)
                existing.pop("exiledAt", None)
                tier = existing.get("tier")
                cur = round(float(existing.get("orbit") or 0), 2)
                others = sorted(
                    round(float(q.get("orbit") or 0), 2)
                    for q in cfg.get("planets") or []
                    if isinstance(q, dict)
                    and q.get("id") != pid
                    and q.get("tier") == tier
                    and not is_kuiper_planet(q)
                    and not q.get("hidden")
                    and not q.get("exile")
                )
                if any(abs(o - cur) < 1e-9 for o in others):
                    existing["orbit"] = round((max(others) if others else cur) + 0.25, 2)
                    note = f"原轨被占，排到同级末尾（{tier}）"
            cfg["schema"] = "solar-system/planets@0.5"
            ok, err = save_config(cfg)
            if not ok:
                self._send_json({"ok": False, "message": err}, 500)
                return
        label = existing.get("name") or pid
        if on:
            log(f"edit planet {pid}: 流放到太阳系之外「{label}」")
            self._send_json({
                "ok": True,
                "message": f"已流放「{label}」到太阳系之外（可在黑洞世界 › 流放区召回）",
                "config": cfg,
            })
            return
        log(f"edit planet {pid}: 召回「{label}」{('（' + note + '）') if note else ''}")
        self._send_json({
            "ok": True,
            "message": f"已召回「{label}」" + (f"（{note}）" if note else ""),
            "config": cfg,
        })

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
    parser.add_argument("--lan", action="store_true", help="允许同 Wi-Fi 手机用 6 位口令只读访问并遥控打开（默认关闭）")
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

    global LAN_ENABLED, _auth_code
    bind_host = "127.0.0.1"
    if args.lan:
        LAN_ENABLED = True
        _auth_code = f"{secrets.randbelow(1000000):06d}"
        bind_host = "0.0.0.0"
    httpd = ThreadingHTTPServer((bind_host, args.port), Handler)
    httpd.daemon_threads = True

    log("太阳系本地启动器已启动")
    log(f"页面地址：{url}")
    log(f"配置文件：{CONFIG_PATH}")
    if args.lan:
        ips = lan_ips()
        if ips:
            for ip in ips:
                log(f"手机地址（同一 Wi-Fi 的浏览器打开）：http://{ip}:{args.port}/")
        else:
            log("没找到局域网 IP：确认电脑已连 Wi-Fi / 网线")
        log(f"手机口令：{_auth_code}（只显示在本窗口；手机端只读遥控，编辑只能在电脑上做）")
        log("已开启 --lan：监听 0.0.0.0，关闭此窗口即停止。")
    else:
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