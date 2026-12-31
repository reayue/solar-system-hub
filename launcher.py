# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
"""
太阳系本地启动器。

职责：
1. 在 127.0.0.1:8799 提供太阳系页面与配置读写接口；
2. 按 planets.json 白名单执行「打开中枢」：拉起对应的 .cmd 服务 / 打开入口页 / 打开目录；不接受前端传入的任意路径；
3. 并行探测各中枢服务端口是否在线；需要等待端口就绪的启动走后台任务，/api/open 立即返回，前端轮询 /api/status；
4. 编辑模式写回 planets.json（写前备份到 _backups，失败即中止；rev 乐观锁；唯一临时文件 + fsync；写前统一校验）；
5. 卫星子模块：打开、定位、列目录、打开目录子项（只接受配置里的卫星路径）；
6. 手机端（--lan）：监听 0.0.0.0，局域网设备用窗口里的 6 位口令换 HttpOnly Cookie；只能看状态 + 叫电脑打开，
   不能改配置（编辑 / 删除 / 预设 / 卫星目录一律 403），配置里的本机路径、命令与备注不下发。

启动：python launcher.py --port 8799
手机端：python launcher.py --port 8799 --lan（同 Wi-Fi 手机打开 http://<电脑局域网IP>:8799/，输入窗口里的手机口令）
数据位置：python launcher.py --data-dir D:\\solar-data（planets.json / _backups / presets / tex / 统计都在这里）；
          python launcher.py --config D:\\somewhere\\planets.json（只换配置文件路径）
版本：APP_VERSION（v0.1.7，三段式 0.1.7）+ APP_BUILD（Build-261230.22，年份后两位+月+日.累计构建次数），与页面 solar-system.js 保持一致，
通过 GET /api/version 握手，版本不一致时页面顶部给出重启提示。
"""

from __future__ import annotations

import argparse
import base64
import binascii
import copy
import http.client
import json
import math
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
import uuid
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:  # 跨平台文件锁（Windows 用 msvcrt，POSIX 用 fcntl）
    import msvcrt
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None
try:
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None

BASE = Path(__file__).resolve().parent
CONFIG_PATH = BASE / "planets.json"
RECENT_PATH = BASE / "recent-opens.json"
METRICS_PATH = BASE / "open-metrics.json"
USAGE_PATH = BASE / "usage-events.json"   # 批 19：本机使用度量（聚合字段、不存搜索词与路径、不联网）
PRESETS_DIR = BASE / "presets"
TEX_DIR = BASE / "tex"
APP_VERSION = "0.1.7"
APP_BUILD = "Build-261230.22"
VERSION_TEXT = f"v{APP_VERSION} {APP_BUILD}"
STARTED_AT = datetime.now().isoformat(timespec="seconds")
DEFAULT_PORT = 8799
PROBE_TIMEOUT = 0.35
START_WAIT_SECONDS = 12
STATUS_TTL_SECONDS = 30   # 与页面 15 秒轮询对齐（30s 内复用探测结果）
JOB_TIMEOUT_SECONDS = START_WAIT_SECONDS + 6
RECENT_LIMIT = 20
METRIC_LIMIT = 200
USAGE_LIMIT = 1000          # usage-events.json 封顶条数（超出滚动丢最旧）
USAGE_BATCH = 20            # 内存攒满 20 条立即落盘
USAGE_FLUSH_SECONDS = 5     # 或最多等 5 秒落盘
USAGE_KINDS = ("open", "search", "mode", "drawer", "remote")
USAGE_SOURCES = ("map", "list", "search", "key", "mobile")
USAGE_MODES = ("run", "preview", "edit")
USAGE_DRAWER_TYPES = ("preview", "edit", "new", "satellite", "settings")
USAGE_RESULTS = ("ok", "fail", "fail-busy", "fail-forbidden", "fail-missing", "fail-error")
PRESET_RE = re.compile(r"^[\w\u4e00-\u9fff][\w\u4e00-\u9fff .-]{0,39}$")
MAX_PROBE_WORKERS = 8
JSON_BODY_LIMIT = 65536
BACKUP_NAME_RE = re.compile(r"^planets\.\d{8}-\d{6}(-\d+)?\.json$")   # 只认 _backups 的备份文件名
BACKUP_DIR = BASE / "_backups"
BACKUP_KEEP = 10
LOCK_PATH = BASE / ".solar.lock"   # 单实例锁文件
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
SAT_KID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}:[a-z0-9][a-z0-9-]{0,31}$")
HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_config_lock = threading.Lock()
_usage_lock = threading.Lock()
_usage_buffer: list[dict] = []
_usage_timer = None
_usage_state = {"loaded": False, "enabled": True}

# 允许跨源调用本服务的来源，由 main() 按实际端口写入
ALLOWED_ORIGINS: set[str] = set()

# 手机端（--lan）：默认关闭；开启后由 main() 生成 6 位口令，会话令牌只放内存，不落盘
LAN_ENABLED = False
_auth_code = ""
_auth_tokens: dict[str, float] = {}
_auth_fails_by_ip: dict[str, int] = {}       # 口令失败计数按客户端 IP 分开，误输不会把别的设备一起锁住
_auth_lock_by_ip: dict[str, float] = {}
_auth_lock = threading.Lock()
AUTH_COOKIE = "solar_remote"
AUTH_MAX_FAILS = 5
AUTH_LOCK_SECONDS = 60
AUTH_TOKEN_TTL_SECONDS = 12 * 3600
REMOTE_POST_ALLOWED = {"/api/open", "/api/satellite"}
REMOTE_DEFAULT_ALLOW_TYPES = ("folder", "file", "url")   # 手机端默认可遥控的入口类型（cmd / cmd+web / 程序类默认禁）

STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/solar-system.css": ("solar-system.css", "text/css; charset=utf-8"),
    "/solar-system.js": ("solar-system.js", "application/javascript; charset=utf-8"),
}

# 启动子进程时把控制台最小化，避免抢焦点
_SI = None
if os.name == "nt":
    _SI = subprocess.STARTUPINFO()
    _SI.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    _SI.wShowWindow = 7  # SW_SHOWMINNOACTIVE

_runtime_lock = threading.Lock()
_runtime_cache: dict = {"at": 0.0, "mtime": 0.0, "data": None}

# 静态文件 / 贴图按 (mtime_ns, size) 缓存，文件没改就不重复读盘（no-store 语义不变）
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
_job_generations: dict[str, int] = {}
_proc_handles: dict[str, object] = {}   # run_id → Popen 句柄（保留最近 32 个）
_proc_lock = threading.Lock()
_open_job_ctx = threading.local()       # 当前执行中的 job（{id, run_id}），供 spawn_python / launch_cmd 记录 PID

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


def _safe_str(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _is_finite_num(value) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def _remote_sun(sun: dict) -> dict:
    """太阳只留展示字段与双击入口类型（不带 note / entry / vault）。"""
    out: dict = {}
    for key in ("label", "name", "title"):
        val = _safe_str(sun.get(key))
        if val:
            out[key] = val
    dbl = sun.get("dblclick")
    if isinstance(dbl, dict):
        etype = _safe_str(dbl.get("type"))
        if etype and etype != "none":
            out["dblclick"] = {"type": etype}
    return out


def _remote_look(raw) -> dict:
    out: dict = {}
    if not isinstance(raw, dict):
        return out
    if _is_finite_num(raw.get("glow")):
        out["glow"] = raw["glow"]
    pattern = _safe_str(raw.get("pattern"))
    if pattern:
        out["pattern"] = pattern
    if isinstance(raw.get("ring"), bool):
        out["ring"] = raw["ring"]
    color2 = _safe_str(raw.get("color2"))
    if color2 and HEX_RE.match(color2):
        out["color2"] = color2
    custom = _safe_str(raw.get("custom"))
    if custom and LOOK_CUSTOM_RE.match(custom):
        out["custom"] = custom
    return out


def _remote_entry(raw) -> dict | None:
    """入口只留 type 与 http(s) 地址；cmd / html / target / run / vault 等一律不下发。"""
    if not isinstance(raw, dict):
        return None
    etype = _safe_str(raw.get("type"))
    if not etype or etype == "none":
        return None
    out: dict = {"type": etype}
    url = _safe_str(raw.get("url"))
    if url.startswith(("http://", "https://")):
        out["url"] = url
    return out


def _remote_satellites(raw) -> list:
    out: list = []
    if not isinstance(raw, list):
        return out
    for item in raw[:30]:
        if not isinstance(item, dict):
            continue
        sid = _safe_str(item.get("id"))
        sname = _safe_str(item.get("name"))
        if sid and sname:
            out.append({"id": sid, "name": sname})
    return out


def _remote_planet(p: dict) -> dict:
    """单颗行星的递归字段白名单（不 copy 未知字段，未来新字段默认不下发）。"""
    out: dict = {}
    for key in ("id", "name", "tier", "color", "status"):
        val = _safe_str(p.get(key))
        if val:
            out[key] = val
    for key in ("orbit", "size"):
        if _is_finite_num(p.get(key)):
            out[key] = p[key]
    if isinstance(p.get("look"), dict):
        look = _remote_look(p["look"])
        if look:
            out["look"] = look
    aliases = p.get("aliases")
    if isinstance(aliases, list):
        out["aliases"] = [a.strip() for a in aliases if isinstance(a, str) and a.strip()][:10]
    entry = _remote_entry(p.get("entry"))
    if entry is not None:
        out["entry"] = entry
    out["satellites"] = _remote_satellites(p.get("satellites"))
    for flag in ("hidden", "locked", "exile"):
        if p.get(flag) is True:
            out[flag] = True
    return out


def remote_config(cfg: dict) -> dict:
    """手机端配置改「递归字段白名单」——只回展示与遥控必需的字段。

    不下发：root / machine / excluded / blackhole / gravities / gravity、path、
    entry.{cmd,html,target,vault,run,args}、note / basis 等备注字段，以及任何未来新字段。
    """
    sun_in = cfg.get("sun") if isinstance(cfg.get("sun"), dict) else {}
    sys_in = cfg.get("system") if isinstance(cfg.get("system"), dict) else {}
    out: dict = {
        "sun": _remote_sun(sun_in),
        "system": {},
        "tiers": {},
        "palettes": {},
        "planets": [],
    }
    for key in ("title", "subtitle"):
        val = _safe_str(sys_in.get(key))
        if val:
            out["system"][key] = val
    tiers_in = cfg.get("tiers") if isinstance(cfg.get("tiers"), dict) else {}
    for tkey in TIER_KEYS:
        tcfg = tiers_in.get(tkey)
        if not isinstance(tcfg, dict):
            continue
        item: dict = {}
        label = _safe_str(tcfg.get("label"))
        if label:
            item["label"] = label
        if _is_finite_num(tcfg.get("size")):
            item["size"] = tcfg["size"]
        color = _safe_str(tcfg.get("color"))
        if color:
            item["color"] = color
        out["tiers"][tkey] = item
    palettes_in = cfg.get("palettes") if isinstance(cfg.get("palettes"), dict) else {}
    for pname, pcfg in palettes_in.items():
        if not isinstance(pname, str) or not isinstance(pcfg, dict):
            continue
        item = {}
        for key in ("label", "color"):
            val = _safe_str(pcfg.get(key))
            if val:
                item[key] = val
        out["palettes"][pname] = item
    for planet in cfg.get("planets") or []:
        if isinstance(planet, dict):
            pid = _safe_str(planet.get("id"))
            if pid:
                out["planets"].append(_remote_planet(planet))
    return out


def remote_allow_ids(cfg: dict) -> list[str]:
    """planets.json 顶层可选字段 remote.allow（允许手机遥控的 ID 列表）。"""
    remote = cfg.get("remote")
    if not isinstance(remote, dict):
        return []
    allow = remote.get("allow")
    if not isinstance(allow, list):
        return []
    out: list[str] = []
    for item in allow:
        if isinstance(item, str):
            val = item.strip()
            if val and val not in out:
                out.append(val)
    return out


def remote_open_allowed(cfg: dict, pid: str, planet: dict | None = None) -> bool:
    """某个 ID 是否允许手机遥控打开。

    默认按入口类型：folder / file / url 允许；cmd / cmd+web / 程序类（obsidian 等）默认禁。
    remote.allow 里显式列出的 ID 可放行（sun 用同样规则）。
    """
    if pid in remote_allow_ids(cfg):
        return True
    if not isinstance(planet, dict):
        return False
    entry = planet.get("entry")
    etype = _safe_str(entry.get("type")) if isinstance(entry, dict) else ""
    return etype in REMOTE_DEFAULT_ALLOW_TYPES


class ConfigLoadError(Exception):
    """配置文件读不出来。kind：missing / syntax / shape / io。"""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind
        self.message = message


class BodyError(Exception):
    """请求体不合法（带 HTTP 状态码与机器可读 code）。"""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def load_config() -> dict:
    """读 planets.json；读不出来一律抛 ConfigLoadError（不静默当成空配置）。"""
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        raise ConfigLoadError("missing", f"找不到配置文件 {CONFIG_PATH.name}：请确认它在太阳系目录里") from None
    except json.JSONDecodeError as exc:
        raise ConfigLoadError(
            "syntax", f"{CONFIG_PATH.name} 不是合法的 JSON（第 {exc.lineno} 行第 {exc.colno} 列）：{exc.msg}"
        ) from None
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigLoadError("io", f"读不出 {CONFIG_PATH.name}：{exc}") from None
    if not isinstance(data, dict):
        raise ConfigLoadError("shape", f"{CONFIG_PATH.name} 最外层必须是对象（{{ ... }}）")
    if not isinstance(data.get("planets"), list):
        raise ConfigLoadError("shape", f"{CONFIG_PATH.name} 缺少 planets 列表")
    return data


def config_mtime() -> float:
    try:
        return CONFIG_PATH.stat().st_mtime
    except OSError:
        return 0.0


def apply_data_paths(config_path: str = "", data_dir: str = "") -> None:
    """批 20 R4-28：把「程序目录 BASE」与「数据位置」解耦（--data-dir / --config）。

    --data-dir 移动整套运行数据（planets.json / _backups / presets / tex / 统计 / 锁）；
    --config 单独指定配置文件路径（优先于 --data-dir 里的 planets.json）。
    都不传时保持原样：全部在 BASE 下。
    """
    global CONFIG_PATH, BACKUP_DIR, RECENT_PATH, METRICS_PATH, USAGE_PATH, PRESETS_DIR, TEX_DIR, LOCK_PATH
    if data_dir:
        d = Path(data_dir).expanduser().resolve()
        try:
            d.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        CONFIG_PATH = d / "planets.json"
        BACKUP_DIR = d / "_backups"
        RECENT_PATH = d / "recent-opens.json"
        METRICS_PATH = d / "open-metrics.json"
        USAGE_PATH = d / "usage-events.json"
        PRESETS_DIR = d / "presets"
        TEX_DIR = d / "tex"
        LOCK_PATH = d / ".solar.lock"
    if config_path:
        CONFIG_PATH = Path(config_path).expanduser().resolve()


def root_path(cfg: dict) -> Path:
    """路径基准：显式绝对路径照用；相对值固定相对 BASE（程序所在目录），不随启动时的当前工作目录漂移（批 20 R4-28）。"""
    root = cfg.get("root") or "."
    p = Path(root)
    return p if p.is_absolute() else (BASE / p)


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


def path_check(raw: str, cfg: dict | None = None) -> dict:
    """批 20 R4-24：编辑表单路径实时校验（只读，不建目录、不写盘）。"""
    value = _s(raw)
    out: dict = {
        "ok": True,
        "empty": not bool(value),
        "exists": False,
        "isDir": False,
        "isFile": False,
        "inRoot": None,
        "resolved": "",
    }
    if not value:
        return out
    p = Path(value)
    if not p.is_absolute():
        p = (root_path(cfg) if isinstance(cfg, dict) else BASE) / value
    try:
        exists = p.exists()
        out["exists"] = bool(exists)
        out["isDir"] = bool(p.is_dir()) if exists else False
        out["isFile"] = bool(p.is_file()) if exists else False
    except OSError:
        pass
    out["resolved"] = str(p)
    try:
        root = (root_path(cfg) if isinstance(cfg, dict) else BASE).resolve()
        target = p.resolve()
        out["inRoot"] = target == root or root in target.parents
    except OSError:
        out["inRoot"] = None
    return out


_pick_lock = threading.Lock()   # 批 22 B6：同一时间只允许一个原生选择框（拿到锁的 worker 结束时释放）


def pick_dialog(kind: str, initial: str = "", timeout: float = 120.0) -> dict:
    """批 20 R4-24：tkinter 原生目录 / 文件选择框（独立线程 + 超时）。

    无图形环境 / tkinter 不可用 / 取消 → {ok: False, canceled, message}，前端回退手动输入。
    只在服务端本机回环调用（/api/pick-dir、/api/pick-file，手机端 403）。
    批 22 B6：同时只弹一个框（_pick_lock 由 worker 结束 / 超时后迟到 / 出异常时释放），
    超时后再点会直接告诉前端「选择框还开着」，不再叠出第二个 Tk 实例。
    """
    if os.name != "nt" and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        return {"ok": False, "canceled": False, "message": "当前环境没有图形界面：请直接手动输入路径"}
    try:
        import tkinter as tk
        from tkinter import filedialog
    except Exception as exc:   # pragma: no cover - 取决于本机 Python 是否带 tkinter
        return {"ok": False, "canceled": False, "message": f"tkinter 不可用（{exc}）：请直接手动输入路径"}
    if not _pick_lock.acquire(blocking=False):
        return {"ok": False, "canceled": False, "message": "选择框已经开着：请先在那个框里选好或取消，再点这里"}
    result: dict = {"ok": False, "canceled": False, "message": ""}
    start = initial.strip() if isinstance(initial, str) else ""
    if start:
        try:
            if os.path.isfile(start):
                start = os.path.dirname(start)
        except OSError:
            start = ""

    def run() -> None:   # pragma: no cover - 真实弹窗在测试里被替换
        try:
            try:
                root = tk.Tk()
                root.withdraw()
                try:
                    root.attributes("-topmost", True)
                except Exception:
                    pass
                if kind == "dir":
                    chosen = filedialog.askdirectory(title="选择目录", initialdir=start or str(BASE))
                else:
                    chosen = filedialog.askopenfilename(title="选择文件", initialdir=start or str(BASE))
                root.destroy()
                if chosen:
                    result["ok"] = True
                    result["path"] = str(Path(chosen))
                else:
                    result["canceled"] = True
                    result["message"] = "已取消选择"
            except Exception as exc:
                result["message"] = f"打开选择框失败：{exc}"
        finally:
            _pick_lock.release()   # 正常结束 / 超时后迟到 / 出异常都释放，锁不能漏

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        return {"ok": False, "canceled": False, "message": "选择框等待超时：请直接手动输入路径（那个框还开着时不会叠出第二个）"}
    return result




INIT_DEFAULT_TIERS = {
    "major": {"label": "主行星", "size": 1.6, "color": "#ffd166"},
    "standard": {"label": "行星", "size": 1.0, "color": "#7cc4ff"},
    "draft": {"label": "未点亮", "size": 0.55, "color": "#6b7280"},
}


def build_start_config(dir_value: str) -> tuple[dict | None, str]:
    """批 20 R4-23：「选一个目录开始」生成草稿配置（一个目录入口 = 一颗行星）。"""
    raw = _s(dir_value)
    if not raw:
        return None, "请先选一个目录（或手动填目录路径）"
    p = Path(raw)
    if not p.is_absolute():
        p = BASE / raw
    try:
        if not p.exists():
            return None, f"目录不存在：{raw}"
        if not p.is_dir():
            return None, f"这不是目录：{raw}"
        p = p.resolve()
    except OSError as exc:
        return None, f"读不到这个目录：{exc}"
    name = (p.name or "我的中枢")[:40]
    parent = p.parent if p.name else p
    cfg = {
        "schema": "solar-system/planets@0.5",
        "system": {"title": "太阳系", "subtitle": ""},
        "root": str(parent),
        "sun": {"label": "太阳", "dblclick": {"type": "none"}},
        "tiers": copy.deepcopy(INIT_DEFAULT_TIERS),
        "palettes": {},
        "planets": [{
            "id": "first-hub",
            "name": name,
            "tier": "standard",
            "orbit": 1.0,
            "size": 1.0,
            "color": "#7cc4ff",
            "status": "folder",
            "path": str(p),
            "entry": {"type": "folder", "target": str(p)},
            "note": "第一个中枢：由首次启动向导创建；之后可在「编辑」模式里继续添加",
            "satellites": [],
            "aliases": [name[:30]],
        }],
        "blackhole": [],
    }
    ok_v, errs_v, normalized = validate_planets_config(cfg)
    if not ok_v or normalized is None:
        return None, "生成的草稿没通过校验：" + "；".join(errs_v[:3])
    return normalized, ""


def build_example_start_config() -> tuple[dict | None, str]:
    """批 20 R4-23：「用示例星域开始」= 读 planets.example.json 并过统一校验。"""
    src = BASE / "planets.example.json"
    if not src.is_file():
        return None, f"找不到示例配置 {src.name}：请确认它和 launcher.py 在同一个目录"
    try:
        raw = json.loads(src.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        return None, f"示例配置读不出来：{exc}"
    ok_v, errs_v, normalized = validate_planets_config(raw)
    if not ok_v or normalized is None:
        return None, "示例配置没通过校验：" + "；".join(errs_v[:3])
    return normalized, ""


def ensure_example_dirs(cfg: dict) -> list[str]:
    """示例星域的占位目录（等价于 初始化配置.cmd 的 mkdir 段）：只在相对路径下建，失败静默。"""
    made: list[str] = []
    root = root_path(cfg)
    try:
        root_res = root.resolve()
    except OSError:
        return made
    for planet in cfg.get("planets") or []:
        if not isinstance(planet, dict):
            continue
        raw = _s(planet.get("path"))
        if not raw or os.path.isabs(raw) or raw.startswith("{root}"):
            continue
        try:
            target = (root / raw).resolve()
            if target != root_res and root_res not in target.parents:
                continue   # 只建 root 之内的相对目录，不碰别处
            target.mkdir(parents=True, exist_ok=True)
            made.append(raw)
        except OSError:
            continue
        for sat in planet.get("satellites") or []:
            sraw = _s(sat.get("path")) if isinstance(sat, dict) else ""
            if not sraw or os.path.isabs(sraw) or sraw.startswith("{root}"):
                continue
            try:
                starget = (root / sraw).resolve()
                if starget != root_res and root_res not in starget.parents:
                    continue
                starget.mkdir(parents=True, exist_ok=True)
                made.append(sraw)
            except OSError:
                continue
    return made


def entry_target(planet: dict, key: str, cfg: dict) -> Path | None:
    entry = planet.get("entry") or {}
    return resolve_planet_file(planet, entry.get(key), cfg)


def _entry_path_like(value: str) -> bool:
    """入口字段是不是「路径样式」（盘符绝对路径 / {root} 前缀 / 带分隔符）。"""
    return os.path.isabs(value) or value.startswith("{root}") or ("/" in value) or ("\\" in value)


def paths_health(cfg: dict) -> list:
    """只读路径健康检查（不写盘、不自动修）：行星 path / 卫星路径 / entry 目标是否存在。

    只报真正指向路径的失效项；`id:"1"` 这种没有 path、只有裸目录名 entry.target 的旧形态
    按历史兼容跳过（H5：合法既有配置不能误报）。
    """
    items: list = []
    for planet in cfg.get("planets") or []:
        if not isinstance(planet, dict):
            continue
        pid = _s(planet.get("id"))
        if not pid:
            continue
        pname = _s(planet.get("name")) or pid
        raw_path = _s(planet.get("path"))
        if raw_path:
            target = resolve(raw_path, cfg)
            try:
                exists = bool(target and target.exists())
            except OSError:
                exists = False
            if not exists:
                items.append({
                    "kind": "planet-path",
                    "planetId": pid,
                    "planetName": pname,
                    "satId": "",
                    "satName": "",
                    "field": "path",
                    "raw": raw_path,
                    "message": "行星目录不存在",
                })
        entry = planet.get("entry") if isinstance(planet.get("entry"), dict) else {}
        entry_checks: list = []
        for key in ("target", "html", "cmd"):
            value = _s(entry.get(key))
            if not value:
                continue
            if key == "target" and not raw_path and not _entry_path_like(value):
                continue   # 裸目录名 + 没有行星 path：不误报（H5）
            entry_checks.append(("entry." + key, value))
        run = entry.get("run") if isinstance(entry.get("run"), dict) else {}
        script = _s(run.get("script"))
        if script:
            entry_checks.append(("entry.run.script", script))
        for field, value in entry_checks:
            target = resolve_planet_file(planet, value, cfg)
            try:
                exists = bool(target and target.exists())
            except OSError:
                exists = False
            if not exists:
                items.append({
                    "kind": "entry-target",
                    "planetId": pid,
                    "planetName": pname,
                    "satId": "",
                    "satName": "",
                    "field": field,
                    "raw": value,
                    "message": "入口目标不存在",
                })
        for sat in planet.get("satellites") or []:
            if not isinstance(sat, dict):
                continue
            sid = _s(sat.get("id"))
            if not sid:
                continue
            raw = _s(sat.get("path"))
            target = satellite_target(cfg, planet, sat) if raw else None
            try:
                exists = bool(target and target.exists())
            except OSError:
                exists = False
            if not exists:
                items.append({
                    "kind": "satellite-path",
                    "planetId": pid,
                    "planetName": pname,
                    "satId": sid,
                    "satName": _s(sat.get("name")) or sid,
                    "field": "satellites[].path",
                    "raw": raw,
                    "message": "卫星路径不存在",
                })
    return items


def url_port(url: str | None) -> tuple[str, int] | None:
    if not url:
        return None
    parsed = urllib.parse.urlparse(url)
    host = parsed.hostname or "127.0.0.1"
    if host == "localhost":
        host = "127.0.0.1"
    try:
        port = parsed.port
    except ValueError:   # 非法端口（如 :99999）只让这颗行星没有端口状态，不拖垮整个接口
        return None
    if port is None:
        port = 443 if parsed.scheme == "https" else 80
    return host, port


def port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=PROBE_TIMEOUT):
            return True
    except OSError:
        return False


def http_health_ok(url: str, timeout: float = 0.8) -> bool:
    """批 20 R4-26：可选健康检查——端口在线后再请求一次 healthUrl，200–399 才算可用；HEAD 不支持时退回 GET。"""
    try:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return False
        cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        for method in ("HEAD", "GET"):
            conn = cls(parsed.hostname, port, timeout=timeout)
            try:
                conn.request(method, path)
                res = conn.getresponse()
                status = res.status
            finally:
                conn.close()
            if method == "HEAD" and status in (405, 501):
                continue   # 有些服务不认 HEAD：换 GET 再试一次
            return 200 <= status < 400
        return False
    except (OSError, ValueError, http.client.HTTPException):
        return False


def runtime_for(planet: dict, cfg: dict) -> dict:
    """单个行星的运行状态：路径是否存在、端口是否在线、可选 healthUrl 健康检查（R4-26）。"""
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
        health_url = _s(planet.get("healthUrl"))
        if info["up"] is True and health_url:
            # 端口亮着再看页面能不能用（结果随 all_runtime 的 30 秒 TTL 一起缓存）
            info["health"] = http_health_ok(health_url)
    return info


_probe_pool_lock = threading.Lock()
_probe_pool = None   # 批 22 P6：惰性创建的常驻探测线程池（缓存过期时不再每次新建 / 销毁线程）


def _get_probe_pool():
    """批 22 P6：复用同一个 ThreadPoolExecutor（max_workers = MAX_PROBE_WORKERS）。"""
    global _probe_pool
    with _probe_pool_lock:
        if _probe_pool is None:
            _probe_pool = ThreadPoolExecutor(max_workers=MAX_PROBE_WORKERS, thread_name_prefix="solar-probe")
        return _probe_pool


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
        def _safe_runtime(planet) -> dict:
            # 单颗行星的配置异常（非法 URL / 端口等）只标成 error，不拖垮 /api/state 与 /api/status
            try:
                return runtime_for(planet, cfg)
            except Exception as exc:
                pid = planet.get("id") if isinstance(planet, dict) else "?"
                log(f"行星 {pid} 状态探测异常：{exc}")
                return {"exists": None, "port": None, "up": None, "status": "error"}

        results = list(_get_probe_pool().map(_safe_runtime, planets))   # 批 22 P6：复用常驻线程池
        data = {(p.get("id") if isinstance(p, dict) else "?"): rt for p, rt in zip(planets, results)}
    else:
        data = {}

    with _runtime_lock:
        _runtime_cache.update({"at": time.time(), "mtime": mtime, "data": data})
    return data


def invalidate_runtime_cache() -> None:
    with _runtime_lock:
        _runtime_cache.update({"at": 0.0, "data": None})


def job_snapshot() -> dict:
    with _jobs_lock:
        return {k: dict(v) for k, v in _jobs.items()}


def _job_busy_locked(pid: str) -> bool:
    job = _jobs.get(pid)
    if not job or job.get("state") != "starting":
        return False
    return time.time() - job.get("started_at", 0.0) <= JOB_TIMEOUT_SECONDS


def job_busy(pid: str) -> bool:
    with _jobs_lock:
        return _job_busy_locked(pid)


def reserve_job(pid: str, planet: dict) -> dict | None:
    """把「忙检查 + 占位 + 建任务」合并到同一把 _jobs_lock 内一次完成。

    已有未超时的 starting 任务 → 返回 None（调用方回 409 busy）；过期任务可被新任务覆盖。
    新任务带 run_id（uuid）与递增的 generation；迟到线程用旧 run_id 调 finish_job 不会覆盖新任务。
    """
    with _jobs_lock:
        prev = _jobs.get(pid)
        if prev is not None and prev.get("state") == "starting":
            if time.time() - prev.get("started_at", 0.0) <= JOB_TIMEOUT_SECONDS:
                return None
        gen = max(int(prev.get("generation") or 0) if prev else 0, _job_generations.get(pid, 0)) + 1
        _job_generations[pid] = gen
        job = {
            "id": pid,
            "name": planet.get("name") or pid,
            "state": "starting",
            "ok": None,
            "action": None,
            "message": "",
            "started_at": time.time(),
            "finished_at": None,
            "run_id": uuid.uuid4().hex,
            "generation": gen,
            "proc_pid": None,
        }
        _jobs[pid] = job
        return dict(job)


def finish_job(pid: str, result: dict, run_id: str | None = None) -> bool:
    """结束任务；传了 run_id 时必须与当前任务一致，避免迟到结果覆盖新任务。返回是否写入。"""
    with _jobs_lock:
        job = _jobs.get(pid)
        if job is None:
            return False
        if run_id is not None and job.get("run_id") != run_id:
            return False
        job.update(
            {
                "state": "done",
                "ok": bool(result.get("ok")),
                "action": result.get("action"),
                "message": result.get("message") or "",
                "finished_at": time.time(),
            }
        )
        return True


def _set_current_job(job: dict | None) -> None:
    _open_job_ctx.job = job


def _current_job() -> dict | None:
    return getattr(_open_job_ctx, "job", None)


def _remember_proc(job: dict | None, proc) -> None:
    """记录 Popen 的 PID 与句柄；只在 run_id 仍是当前任务时写回 job。"""
    if not isinstance(job, dict):
        return
    run_id = job.get("run_id")
    pid = job.get("id")
    proc_pid = getattr(proc, "pid", None)
    if isinstance(run_id, str) and run_id:
        with _proc_lock:
            _proc_handles[run_id] = proc
            while len(_proc_handles) > 32:
                oldest = next(iter(_proc_handles))
                _proc_handles.pop(oldest, None)
    with _jobs_lock:
        cur = _jobs.get(pid)
        if cur is not None and run_id and cur.get("run_id") == run_id:
            cur["proc_pid"] = proc_pid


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


def run_open_job(
    pid: str,
    planet: dict,
    cfg: dict,
    t0: float | None = None,
    run_id: str | None = None,
    source: str = "map",
) -> None:
    _set_current_job({"id": pid, "run_id": run_id} if run_id else None)
    try:
        result = open_planet(planet, cfg)
    except Exception as exc:  # 后台线程兜底，不让异常静默消失
        result = {"ok": False, "message": f"启动异常：{exc}"}
    finally:
        _set_current_job(None)
    ms = int((time.time() - (t0 or time.time())) * 1000)
    record_metric(planet, ms, "ok" if result.get("ok") else "fail", result.get("action") or "")
    usage_record({
        "kind": "open",
        "source": source,
        "open": {"kid": pid, "result": "ok" if result.get("ok") else "fail", "ms": ms},
    })
    if result.get("ok"):
        record_recent(planet, ms)
    finish_job(pid, result, run_id)
    invalidate_runtime_cache()
    log(f"open {pid}: {result.get('message')}")


def write_json_atomic(path: Path, data) -> None:
    """原子写 JSON（tmp + os.replace）——写一半被打断也不会把整份记录清空；临时文件名带 pid + 随机串，避免两个进程共用同一个 .tmp 互相踩。"""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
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


# 打开耗时度量（L1 / L2；仅本机文件，不上云）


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


# ---- 批 19 R4-21：本机使用度量（usage-events.json；只存聚合字段，不存搜索词 / 路径，不联网）----


def _usage_load_file() -> dict:
    """读 usage-events.json → {"enabled": bool, "events": [...]}；坏文件 / 不存在按默认（开启、空）处理。"""
    default = {"enabled": True, "events": []}
    if not USAGE_PATH.exists():
        return default
    try:
        data = json.loads(USAGE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return default
    if isinstance(data, list):   # 兼容裸事件数组
        return {"enabled": True, "events": [e for e in data if isinstance(e, dict)][-USAGE_LIMIT:]}
    if not isinstance(data, dict):
        return default
    events = data.get("events")
    return {
        "enabled": data.get("enabled") is not False,
        "events": [e for e in events if isinstance(e, dict)][-USAGE_LIMIT:] if isinstance(events, list) else [],
    }


def _usage_ensure_loaded_locked() -> None:
    if not _usage_state["loaded"]:
        _usage_state["enabled"] = _usage_load_file()["enabled"]
        _usage_state["loaded"] = True


def _usage_clean_event(raw) -> dict | None:
    """白名单裁剪一条事件：只保留聚合字段（绝不复制搜索词 / 路径 / 任意字符串）。"""
    if not isinstance(raw, dict):
        return None
    kind = raw.get("kind")
    if kind not in USAGE_KINDS:
        return None
    ev: dict = {"ts": datetime.now().isoformat(timespec="seconds"), "kind": kind}
    if kind == "open":
        op = raw.get("open") if isinstance(raw.get("open"), dict) else {}
        kid = _s(op.get("kid"))
        if not (kid == "sun" or ID_RE.match(kid) or SAT_KID_RE.match(kid)):
            return None
        result = op.get("result")
        if result not in USAGE_RESULTS:
            result = "ok" if op.get("ok") is True else "fail"
        try:
            ms = int(op.get("ms") or 0)
        except (TypeError, ValueError):
            ms = 0
        src = raw.get("source") if raw.get("source") in USAGE_SOURCES else "map"
        ev["source"] = src
        ev["open"] = {"kid": kid, "result": result, "ms": max(0, min(ms, 600000))}
        return ev
    if kind == "search":
        sc = raw.get("search") if isinstance(raw.get("search"), dict) else {}
        try:
            count = int(sc.get("count") or 0)
        except (TypeError, ValueError):
            count = 0
        ev["source"] = "search"
        ev["search"] = {
            "field": _s(sc.get("field"))[:20] or "all",
            "hit": bool(sc.get("hit")),
            "count": max(0, min(count, 10000)),
        }
        return ev
    if kind == "mode":
        md = raw.get("mode") if isinstance(raw.get("mode"), dict) else {}
        frm, to = md.get("from"), md.get("to")
        if frm not in USAGE_MODES or to not in USAGE_MODES or frm == to:
            return None
        if raw.get("source") in USAGE_SOURCES:
            ev["source"] = raw.get("source")
        ev["mode"] = {"from": frm, "to": to}
        return ev
    if kind == "drawer":
        dr = raw.get("drawer") if isinstance(raw.get("drawer"), dict) else {}
        dtype = dr.get("type")
        if dtype not in USAGE_DRAWER_TYPES:
            return None
        did = _s(dr.get("id"))
        if did and did != "sun" and not ID_RE.match(did):
            did = ""
        if raw.get("source") in USAGE_SOURCES:
            ev["source"] = raw.get("source")
        ev["drawer"] = {"id": did, "type": dtype}
        return ev
    if kind == "remote":
        rm = raw.get("remote") if isinstance(raw.get("remote"), dict) else {}
        act = _s(rm.get("action"))
        if act not in ("open", "satellite", "auth"):
            return None
        ev["source"] = "mobile"
        ev["remote"] = {"action": act}
        return ev
    return None


def _usage_save_locked(enabled: bool, extra: list | None = None, replace: bool = False) -> bool:
    st = _usage_load_file() if USAGE_PATH.exists() else {"enabled": True, "events": []}
    events = list(extra or []) if replace else (st["events"] + list(extra or []))
    events = events[-USAGE_LIMIT:]
    payload = {
        "enabled": bool(enabled),
        "events": events,
        "updated": datetime.now().isoformat(timespec="seconds"),
    }
    try:
        write_json_atomic(USAGE_PATH, payload)
    except OSError as exc:
        log(f"写入使用统计失败：{exc}")
        return False
    return True


def _usage_flush_locked() -> bool:
    global _usage_timer
    if _usage_timer is not None:
        _usage_timer.cancel()
        _usage_timer = None
    if not _usage_buffer:
        return False
    if _usage_save_locked(_usage_state["enabled"], _usage_buffer):
        _usage_buffer.clear()
        return True
    return False


def _usage_timer_fire() -> None:
    global _usage_timer
    with _usage_lock:
        _usage_timer = None
        _usage_flush_locked()


def usage_record(raw) -> bool:
    """记一条使用事件进内存缓冲（满 20 条或最多 5 秒后原子落盘）；统计关闭时直接丢弃、0 写盘。"""
    global _usage_timer
    ev = _usage_clean_event(raw)
    if ev is None:
        return False
    with _usage_lock:
        _usage_ensure_loaded_locked()
        if not _usage_state["enabled"]:
            return False
        _usage_buffer.append(ev)
        if len(_usage_buffer) >= USAGE_BATCH:
            _usage_flush_locked()
        elif _usage_timer is None:
            _usage_timer = threading.Timer(USAGE_FLUSH_SECONDS, _usage_timer_fire)
            _usage_timer.daemon = True
            _usage_timer.start()
        return True


def usage_flush() -> bool:
    with _usage_lock:
        _usage_ensure_loaded_locked()
        return _usage_flush_locked()


def usage_enabled() -> bool:
    with _usage_lock:
        _usage_ensure_loaded_locked()
        return bool(_usage_state["enabled"])


def usage_events() -> dict:
    """返回 {enabled, events}（先把内存缓冲冲盘；空缓冲不新建文件）。"""
    with _usage_lock:
        _usage_ensure_loaded_locked()
        _usage_flush_locked()
        st = _usage_load_file()
        return {"enabled": bool(_usage_state["enabled"]), "events": st["events"]}


def usage_clear() -> None:
    global _usage_timer
    with _usage_lock:
        _usage_ensure_loaded_locked()
        if _usage_timer is not None:
            _usage_timer.cancel()
            _usage_timer = None
        _usage_buffer.clear()
        _usage_save_locked(_usage_state["enabled"], [], replace=True)


def usage_set_enabled(on: bool) -> tuple[bool, bool]:
    """开关使用统计；返回 (ok, 当前生效状态)。批 22 B5：写盘失败不清缓冲、状态不变、ok=False。"""
    global _usage_timer
    with _usage_lock:
        _usage_ensure_loaded_locked()
        on = bool(on)
        if _usage_timer is not None:
            _usage_timer.cancel()
            _usage_timer = None
        if not _usage_save_locked(on, _usage_buffer):
            return False, bool(_usage_state["enabled"])
        _usage_buffer.clear()
        _usage_state["enabled"] = on
        return True, on


def usage_reset() -> None:
    """测试隔离用：取消定时器、清空内存缓冲与状态缓存（不碰磁盘文件）。"""
    global _usage_timer
    with _usage_lock:
        if _usage_timer is not None:
            _usage_timer.cancel()
            _usage_timer = None
        _usage_buffer.clear()
        _usage_state["loaded"] = False
        _usage_state["enabled"] = True


def usage_source_of(payload: dict, remote: bool = False, default: str = "map") -> str:
    """从请求体取来源（只认白名单）；手机端一律记为 mobile。"""
    if remote:
        return "mobile"
    raw = payload.get("source") if isinstance(payload, dict) else None
    return raw if raw in USAGE_SOURCES else default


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
        proc = subprocess.Popen(args, cwd=str(base), creationflags=flags, startupinfo=_SI)
        _remember_proc(_current_job(), proc)
        return True, "已拉起 Python 服务脚本"
    except OSError as exc:
        return False, f"拉起服务脚本失败：{exc}"


def launch_cmd(cmd_path: Path) -> tuple[bool, str]:
    if not cmd_path.exists():
        return False, f"启动脚本不存在：{cmd_path}"
    try:
        flags = subprocess.CREATE_NEW_CONSOLE if os.name == "nt" else 0
        proc = subprocess.Popen(
            ["cmd.exe", "/c", str(cmd_path)],
            cwd=str(cmd_path.parent),
            creationflags=flags,
            startupinfo=_SI,
        )
        _remember_proc(_current_job(), proc)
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
        except Exception as exc:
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
    """回收站（blackhole[]）条目列表；旧数据没有这个字段按 [] 处理。"""
    bh = cfg.get("blackhole")
    return bh if isinstance(bh, list) else []


def blackhole_key(entry: dict) -> str:
    """黑洞条目的前端句柄 = "<at>|<planet.id>"（at 精确到秒，同一颗星两次丢入不会同秒）。"""
    planet = entry.get("planet") if isinstance(entry.get("planet"), dict) else {}
    return f"{entry.get('at') or ''}|{planet.get('id') or ''}"


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def is_kuiper_planet(p: dict) -> bool:
    """与前端 isKuiper() 同口径：未点亮 / 没有入口 / 入口类型 none 的星球在柯伊伯带，不占主轨。"""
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


def prune_texture_siblings(cfg: dict, pid: str, keep: str) -> None:
    """换格式覆盖后，删掉同 id 其它后缀的旧贴图（配置与黑洞记录里没人引用的才删）。"""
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


def validate_entry_url(url) -> str:
    """服务地址校验（协议 + 主机名 + 端口 1–65535）。合法返回 ""。"""
    if url is None or url == "":
        return ""
    if not isinstance(url, str):
        return "服务地址必须是字符串"
    if not url.startswith(("http://", "https://")):
        return "服务地址必须以 http:// 或 https:// 开头"
    try:
        parsed = urllib.parse.urlparse(url)
        port = parsed.port
    except ValueError:
        return f"服务地址端口不合法：{url}"
    if not parsed.hostname:
        return "服务地址缺少主机名"
    if port is not None and not (1 <= port <= 65535):
        return f"服务地址端口不合法：{url}"
    return ""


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
    url_err = validate_entry_url(entry.get("url"))
    if url_err:
        return None, url_err
    if etype == "obsidian" and not entry.get("vault"):
        return None, "Obsidian 入口必须填库名（例如：知识库）"
    run = raw.get("run")
    if run is not None:
        if not isinstance(run, dict):
            return None, "服务脚本配置（run）格式不对：应为对象"
        args = run.get("args")
        if args is not None and not isinstance(args, list):
            return None, "服务脚本参数（run.args）必须是列表"
        if run and not _s(run.get("script")):
            return None, "服务脚本配置（run）缺少 script"
        if _s(run.get("script")):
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
    """贴图魔术字节校验（png / jpg / webp），不接受伪装成图片的其它内容。"""
    if ext == "png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == "jpg":
        return data.startswith(b"\xff\xd8\xff")
    if ext == "webp":
        return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return False


def sanitize_look(raw, strict_fs: bool = True) -> tuple[dict | None, str]:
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
    # 自定义贴图（材质球）——只认 tex/<英文 id>.<png|jpg|webp> 且文件真实存在
    custom = _s(raw.get("custom"))
    if custom:
        if not LOOK_CUSTOM_RE.match(custom):
            return None, "贴图路径不合法：只能是 tex/<英文 id>.png|jpg|webp"
        if strict_fs:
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


def sanitize_planet(raw: dict, existing: dict | None, cfg: dict, strict_fs: bool = True) -> tuple[dict | None, str]:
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
    if strict_fs and path != _s(base.get("path")) and path and not Path(path).exists():
        return None, f"目录不存在：{path}（不会自动建目录，请先建好或绑定已有目录）"
    if path:
        planet["path"] = path
    else:
        planet.pop("path", None)
    entry, err = sanitize_entry(raw.get("entry") if "entry" in raw else base.get("entry"))
    if err:
        return None, err
    planet["entry"] = entry
    if "healthUrl" in raw:
        # 批 20 R4-26：可选健康检查地址（端口在线后再探一次页面）；留空 / 不传即清除
        hurl = _s(raw.get("healthUrl"))
        if hurl:
            herr = validate_entry_url(hurl)
            if herr:
                return None, f"健康检查地址不合法：{herr}"
            if len(hurl) > 300:
                return None, "健康检查地址太长（最多 300 字符）"
            planet["healthUrl"] = hurl
        else:
            planet.pop("healthUrl", None)
    if "look" in raw:
        look, err = sanitize_look(raw.get("look"), strict_fs=strict_fs)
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
    # 隐藏 / 锁定（只在显式传入时改，编辑表单不传就保留原值）
    # 流放（exile + exiledAt）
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


def _find_non_finite(value, path: str = "") -> list[str]:
    """递归找 NaN / Infinity（JSON 解析器默认放行它们，写盘前必须拒绝）。"""
    found: list[str] = []
    if isinstance(value, float) and not math.isfinite(value):
        found.append(path or "配置")
    elif isinstance(value, dict):
        for key, item in value.items():
            child = f"{path}.{key}" if path else str(key)
            found.extend(_find_non_finite(item, child))
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            found.extend(_find_non_finite(item, f"{path}[{idx}]"))
    return found


def validate_planets_config(data: dict) -> tuple[bool, list[str], dict | None]:
    """整份配置的统一校验入口（编辑 / 预设 / 恢复 / 迁移 / 保存共用）。

    复用 sanitize_planet / sanitize_entry / sanitize_look / sanitize_satellites；
    只校结构与语义，不要求本机目录 / 贴图文件真实存在（预设可能来自另一台机器）。
    返回 (ok, errs, normalized)：errs 为中文错误列表；ok 时 normalized 是规范化后的整份配置。
    """
    errs: list[str] = []
    if not isinstance(data, dict):
        return False, ["配置最外层必须是对象（{ ... }）"], None
    planets = data.get("planets")
    if not isinstance(planets, list):
        return False, ["缺少 planets 列表"], None
    for top_key, expected in (("sun", dict), ("system", dict), ("tiers", dict), ("palettes", dict), ("blackhole", list)):
        if top_key in data and data[top_key] is not None and not isinstance(data[top_key], expected):
            errs.append(f"{top_key} 类型不对：应为 {expected.__name__}")
    for bad_path in _find_non_finite(data):
        errs.append(f"{bad_path} 不是有限数字（NaN / Infinity 不允许）")
    seen_ids: set[str] = set()
    normalized_planets: list = []
    for idx, raw in enumerate(planets):
        label = f"第 {idx + 1} 颗星球"
        if not isinstance(raw, dict):
            errs.append(f"{label}不是对象")
            continue
        rid = _s(raw.get("id"))
        if rid:
            label = f"星球「{rid}」"
            if rid in seen_ids:
                errs.append(f"星球 id 重复：{rid}")
            else:
                seen_ids.add(rid)
        for key, typ, desc in (
            ("path", str, "目录必须是字符串"),
            ("note", str, "说明必须是字符串"),
            ("status", str, "状态必须是字符串"),
            ("healthUrl", str, "健康检查地址必须是字符串"),
            ("aliases", list, "aliases 必须是字符串列表"),
            ("hidden", bool, "hidden 必须是布尔值"),
            ("locked", bool, "locked 必须是布尔值"),
            ("exile", bool, "exile 必须是布尔值"),
            ("exiledAt", str, "exiledAt 必须是字符串"),
        ):
            if key in raw and raw[key] is not None and not isinstance(raw[key], typ):
                errs.append(f"{label}：{desc}")
        if isinstance(raw.get("aliases"), list) and not all(isinstance(a, str) for a in raw["aliases"]):
            errs.append(f"{label}：aliases 必须是字符串列表")
        entry_raw = raw.get("entry")
        if isinstance(entry_raw, dict):
            run_raw = entry_raw.get("run")
            if run_raw is not None and not isinstance(run_raw, dict):
                errs.append(f"{label}：entry.run 格式不对（应为对象）")
        planet, err = sanitize_planet(raw, dict(raw), data, strict_fs=False)
        if err:
            errs.append(f"{label}：{err}")
            continue
        normalized_planets.append(planet)
    sun = data.get("sun")
    if isinstance(sun, dict):
        for skey in ("entry", "dblclick"):
            sval = sun.get(skey)
            if isinstance(sval, dict):
                _, serr = sanitize_entry(sval)
                if serr:
                    errs.append(f"sun.{skey}：{serr}")
    if errs:
        return False, errs[:30], None
    normalized = copy.deepcopy(data)
    normalized["planets"] = normalized_planets
    return True, [], normalized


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


def preset_diff(current: dict, new: dict) -> dict:
    """预设与当前配置的差异摘要（本机确认条用）。

    只返回差异项：新增 / 删除的星球 ID，以及命令 / 路径 / URL 三类字段的 before → after。
    """
    def _planet_map(cfg: dict) -> dict:
        out: dict = {}
        for p in cfg.get("planets") or []:
            if isinstance(p, dict) and isinstance(p.get("id"), str) and p["id"]:
                out[p["id"]] = p
        return out

    def _entry(p: dict) -> dict:
        return p.get("entry") if isinstance(p.get("entry"), dict) else {}

    def _cmd(p: dict) -> str:
        e = _entry(p)
        parts: list[str] = []
        cmd = _s(e.get("cmd"))
        if cmd:
            parts.append(cmd)
        run = e.get("run") if isinstance(e.get("run"), dict) else {}
        script = _s(run.get("script"))
        if script:
            args = run.get("args") if isinstance(run.get("args"), list) else []
            parts.append(" ".join([script] + [str(a) for a in args]))
        return " · ".join(parts)

    def _paths(p: dict) -> dict:
        vals: dict = {}
        path = _s(p.get("path"))
        if path:
            vals["path"] = path
        e = _entry(p)
        for key in ("target", "html"):
            val = _s(e.get(key))
            if val:
                vals["entry." + key] = val
        for sat in p.get("satellites") or []:
            if isinstance(sat, dict):
                sp = _s(sat.get("path"))
                if sp:
                    vals["satellite." + str(sat.get("id") or "?")] = sp
        return vals

    def _url(p: dict) -> str:
        return _s(_entry(p).get("url"))

    def _item(pid: str, name: str, field: str, before: str, after: str) -> dict:
        return {"id": pid, "name": name, "field": field, "before": before, "after": after}

    cur, nxt = _planet_map(current), _planet_map(new)
    added = [pid for pid in nxt if pid not in cur]
    removed = [pid for pid in cur if pid not in nxt]
    changed: list = []
    commands: list = []
    paths: list = []
    urls: list = []
    for pid in added:
        p = nxt[pid]
        nm = str(p.get("name") or pid)
        cmd = _cmd(p)
        if cmd:
            commands.append(_item(pid, nm, "entry.cmd", "", cmd))
        for field, val in _paths(p).items():
            paths.append(_item(pid, nm, field, "", val))
        url = _url(p)
        if url:
            urls.append(_item(pid, nm, "entry.url", "", url))
    for pid in removed:
        p = cur[pid]
        nm = str(p.get("name") or pid)
        cmd = _cmd(p)
        if cmd:
            commands.append(_item(pid, nm, "entry.cmd", cmd, ""))
        for field, val in _paths(p).items():
            paths.append(_item(pid, nm, field, val, ""))
        url = _url(p)
        if url:
            urls.append(_item(pid, nm, "entry.url", url, ""))
    for pid in nxt:
        if pid not in cur:
            continue
        a, b = cur[pid], nxt[pid]
        nm = str(b.get("name") or a.get("name") or pid)
        fields: list[str] = []
        ca, cb = _cmd(a), _cmd(b)
        if ca != cb:
            commands.append(_item(pid, nm, "entry.cmd", ca, cb))
            fields.append("entry.cmd")
        pa, pb = _paths(a), _paths(b)
        if pa != pb:
            for field in sorted(set(pa) | set(pb)):
                if pa.get(field, "") != pb.get(field, ""):
                    paths.append(_item(pid, nm, field, pa.get(field, ""), pb.get(field, "")))
            fields.append("path")
        ua, ub = _url(a), _url(b)
        if ua != ub:
            urls.append(_item(pid, nm, "entry.url", ua, ub))
            fields.append("entry.url")
        for key in ("name", "tier", "orbit", "size", "color", "look", "hidden", "locked", "exile", "satellites"):
            va = [s.get("id") for s in (a.get("satellites") or []) if isinstance(s, dict)] if key == "satellites" else a.get(key)
            vb = [s.get("id") for s in (b.get("satellites") or []) if isinstance(s, dict)] if key == "satellites" else b.get(key)
            if va != vb:
                fields.append(key)
        if _entry(a).get("type") != _entry(b).get("type"):
            fields.append("entry.type")
        if fields:
            changed.append({"id": pid, "name": nm, "fields": sorted(set(fields))})
    return {
        "added": added,
        "removed": removed,
        "changed": changed,
        "commands": commands,
        "paths": paths,
        "urls": urls,
        "counts": {
            "added": len(added),
            "removed": len(removed),
            "changed": len(changed),
            "commands": len(commands),
            "paths": len(paths),
            "urls": len(urls),
        },
    }


def backup_config() -> tuple[bool, str]:
    """写盘前备份当前 planets.json，保留最近 BACKUP_KEEP 份。

    返回 (ok, 备份文件名 或 错误说明)。配置文件不存在时返回 (True, "")（新建场景，无需备份）。
    """
    if not CONFIG_PATH.exists():
        return True, ""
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
        return True, target.name
    except OSError as exc:
        log(f"备份配置失败：{exc}")
        return False, str(exc)


def _disk_rev() -> int | None:
    """磁盘上当前配置的 rev；文件不存在 / 读不出来返回 None（此时不做 CAS 判定）。"""
    if not CONFIG_PATH.exists():
        return None
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    try:
        return int(data.get("rev") or 0)
    except (TypeError, ValueError):
        return 0


INTERNAL_ERROR_PAYLOAD = {"ok": False, "code": "internal", "message": "服务器内部错误：详情见启动器窗口日志"}


_backups_cache_lock = threading.Lock()
_backups_cache: dict = {}   # 批 22 P5：name → (mtime_ns, size, 摘要)；文件没变就不重读 JSON


def config_backups(limit: int = 20) -> list:
    """列出 _backups 里可恢复的配置备份（新 → 旧；只回文件名，不回本机路径）。

    批 22 P5：摘要按 (mtime_ns, size) 缓存——配置坏的时候不再每次把 20 份备份全文读一遍。
    """
    items: list = []
    rows: list = []
    try:
        for f in BACKUP_DIR.glob("planets.*.json"):
            try:
                rows.append((f.stat(), f))
            except OSError:
                continue
    except OSError:
        rows = []
    rows.sort(key=lambda r: r[0].st_mtime, reverse=True)
    seen: set = set()
    for st, f in rows[:limit]:
        seen.add(str(f))
        with _backups_cache_lock:
            hit = _backups_cache.get(str(f))
        if hit is not None and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
            cached = hit[2]
            item = dict(cached)
            item["names"] = list(cached.get("names") or [])
            items.append(item)
            continue
        item = {"name": f.name, "time": "", "bytes": 0, "planets": 0, "parseable": False, "title": "", "names": []}
        try:
            raw = f.read_bytes()
            item["bytes"] = len(raw)
            item["time"] = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
            data = json.loads(raw.decode("utf-8"))
            if isinstance(data, dict) and isinstance(data.get("planets"), list):
                item["parseable"] = True
                item["planets"] = len(data["planets"])
                system = data.get("system") if isinstance(data.get("system"), dict) else {}
                item["title"] = str(system.get("title") or data.get("label") or "")
                item["names"] = [str(p.get("name") or p.get("id")) for p in data["planets"][:8] if isinstance(p, dict)]
        except (OSError, ValueError, UnicodeDecodeError):
            pass
        with _backups_cache_lock:
            _backups_cache[str(f)] = (st.st_mtime_ns, st.st_size, item)
        items.append(item)
    with _backups_cache_lock:   # 清掉已不存在的备份（保留缓存不膨胀）
        for name in [n for n in _backups_cache if n not in seen]:
            _backups_cache.pop(name, None)
    return items


def remote_runtime(cfg: dict, runtime: dict | None = None) -> dict:
    """手机端只拿状态枚举（up / down / unknown / draft / error），不带端口与本机路径。"""
    rt_map = runtime if isinstance(runtime, dict) else all_runtime(cfg)
    out: dict = {}
    for planet in cfg.get("planets") or []:
        if not isinstance(planet, dict):
            continue
        pid = _s(planet.get("id"))
        if not pid:
            continue
        rt = rt_map.get(pid) if isinstance(rt_map.get(pid), dict) else {}
        entry = planet.get("entry") if isinstance(planet.get("entry"), dict) else {}
        etype = _s(entry.get("type"))
        if rt.get("status") == "error":
            out[pid] = "error"
        elif planet.get("tier") == "draft" or not etype or etype == "none":
            out[pid] = "draft"
        elif etype == "unknown":
            out[pid] = "unknown"
        elif etype == "cmd+web" or entry.get("url"):
            if rt.get("up") is True:
                out[pid] = "up"
            elif rt.get("up") is False:
                out[pid] = "down"
            else:
                out[pid] = "unknown"
        elif rt.get("exists") is True:
            out[pid] = "up"
        elif rt.get("exists") is False:
            out[pid] = "down"
        else:
            out[pid] = "unknown"
    return out


def remote_jobs(snapshot: dict) -> dict:
    """手机端任务只留名称 + 状态等最小字段，不带 message 原文 / run_id / PID。"""
    out: dict = {}
    for pid, job in snapshot.items():
        if not isinstance(job, dict):
            continue
        item: dict = {}
        for key in ("id", "name", "state", "ok", "started_at", "finished_at"):
            if key in job:
                item[key] = job[key]
        out[pid] = item
    return out


def remote_recent(items: list) -> list:
    """手机端最近记录只留名称 / 时间 / 耗时（+ id 供点开详情）。"""
    out: list = []
    if not isinstance(items, list):
        return out
    for it in items:
        if not isinstance(it, dict):
            continue
        rec: dict = {}
        for key in ("id", "name", "ts", "open_ms"):
            if key in it:
                rec[key] = it[key]
        out.append(rec)
    return out


def config_broken_payload(exc: ConfigLoadError, remote: bool = False) -> dict:
    """读不到配置时的统一响应；remote 只给通用文案，不给本机路径与备份文件名。"""
    if remote:
        return {
            "ok": False,
            "code": "config-broken",
            "message": "服务器配置暂时读不出来：请在电脑上查看启动器窗口或稍后重试",
            "backups": [],
        }
    return {
        "ok": False,
        "code": "config-broken",
        "reason": exc.kind,
        "message": exc.message,
        "backups": config_backups(),
    }


def save_error_status(code: str) -> int:
    """save_config 的失败 code → HTTP 状态码（冲突 409 / 校验失败 400 / 其余 500）。"""
    if code == "conflict":
        return 409
    if code == "invalid-config":
        return 400
    return 500


def save_config(cfg: dict) -> tuple[bool, str, str]:
    """写回 planets.json（先备份、备份失败即中止；rev 乐观锁；唯一临时文件 + fsync；写前统一校验）。

    返回 (ok, 错误说明, code)：code 为 ""（成功）/ "conflict" / "invalid-config" / "backup-failed" / "write-failed"。
    """
    ok_v, errs_v, _normalized = validate_planets_config(cfg)
    if not ok_v:
        return False, "配置校验失败：" + "；".join(errs_v[:3]), "invalid-config"
    disk_rev = _disk_rev()
    if "rev" in cfg and disk_rev is not None:
        try:
            cur_rev = int(cfg.get("rev") or 0)
        except (TypeError, ValueError):
            cur_rev = -1
        if cur_rev != disk_rev:
            return False, "配置在你操作的期间被改动了（可能开了第二个启动器窗口）：请刷新页面后重试", "conflict"
    ok, info = backup_config()
    if not ok:
        return False, f"备份失败，已中止写入（原配置未动）：{info}", "backup-failed"
    cfg["rev"] = (disk_rev or 0) + 1
    cfg["updated"] = datetime.now().strftime("%Y-%m-%d")
    tmp = CONFIG_PATH.with_name(f"{CONFIG_PATH.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(cfg, ensure_ascii=False, indent=2))
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, CONFIG_PATH)
    except OSError as exc:
        try:
            tmp.unlink()
        except OSError:
            pass
        return False, f"写入配置失败：{exc}", "write-failed"
    invalidate_runtime_cache()
    return True, "", ""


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
        self._send_json({
            "ok": False,
            "code": "forbidden-remote",
            "message": "手机端：只看状态 + 叫电脑打开；不能改配置（这项操作请到电脑上做）",
        }, 403)

    def _deny_remote_open(self) -> None:
        """该 ID 不允许手机遥控打开（默认只放行目录 / 文件 / 网页入口）。"""
        self._send_json({
            "ok": False,
            "code": "forbidden-remote",
            "message": "手机端：只看状态 + 叫电脑打开；不能改配置——该入口需在电脑上打开",
        }, 403)

    def end_headers(self) -> None:
        """四个基础安全响应头一次加齐（所有响应都带；CSP 不加 default-src，避免破页面内联脚本 / 样式）。"""
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'; base-uri 'none'; object-src 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()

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
        if self.command != "HEAD":   # 批 22 B1：HEAD 只发头
            self.wfile.write(body)

    def _send_static(self, filename: str, ctype: str) -> None:
        path = BASE / filename
        try:
            st = path.stat()
            data = cached_file_bytes(path)   # 按 mtime 缓存，不重复读整文件
        except OSError:
            self._send_json({"ok": False, "message": f"静态文件不存在：{filename}"}, 404)
            return
        etag = f'"{st.st_mtime_ns:x}-{st.st_size:x}"'   # 批 22 P1：mtime_ns + size 派生 ETag
        inm = self.headers.get("If-None-Match") or ""
        if etag in [t.strip() for t in inm.split(",")]:
            self.send_response(304)   # 没改过 → 只回头，不重下 400KB 的 JS/CSS
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("ETag", etag)
        self.send_header("Cache-Control", "no-cache")   # 每次带 If-None-Match 复核：改了文件立刻拿到新的
        self.end_headers()
        if self.command != "HEAD":   # 批 22 B1：HEAD 只发头
            self.wfile.write(data)

    def _send_texture_file(self, path: str) -> bool:
        """同源只读贴图 tex/<id>.<png|jpg|webp>；no-store 保证同名覆盖后立刻拿到新图。"""
        name = path[len("/tex/"):]
        if not TEX_NAME_RE.match(name):
            return False
        target = TEX_DIR / name
        try:
            if not target.is_file() or target.resolve().parent != TEX_DIR.resolve():
                return False
            data = cached_file_bytes(target)   # 贴图按 mtime 缓存（同名覆盖后 mtime 变 → 取新图）
        except OSError:
            return False
        ctype = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp"}[name.rsplit(".", 1)[1]]
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":   # 批 22 B1：HEAD 只发头
            self.wfile.write(data)
        return True

    def _read_json(self, limit: int = JSON_BODY_LIMIT) -> dict:
        """空体 → 411、超大 → 413、坏 JSON / 非对象 → 400（不再静默返回 {}）。"""
        raw_len = self.headers.get("Content-Length")
        try:
            length = int(raw_len or 0)
        except ValueError:
            raise BodyError(400, "bad-length", "Content-Length 不合法") from None
        if length <= 0:
            raise BodyError(411, "length-required", "请求体为空：这个接口需要带 Content-Length 的 JSON 请求体")
        if length > limit:
            raise BodyError(413, "too-large", f"请求体太大：{length} 字节，上限 {limit} 字节")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise BodyError(400, "bad-json", "请求体不是合法的 JSON") from None
        if not isinstance(data, dict):
            raise BodyError(400, "bad-json", "请求体必须是 JSON 对象（{ ... }）")
        return data

    def _state_payload(self, cfg: dict, remote: bool = False, fresh: bool = False, lite: bool = False) -> dict:
        if remote:
            # 手机端按角色裁剪——runtime 状态枚举、jobs 去 message、recent 只留名称/时间/耗时、不下发 metrics
            runtime = all_runtime(cfg, fresh)
            return {
                "runtime": remote_runtime(cfg, runtime),
                "jobs": remote_jobs(job_snapshot()),
                "recent": remote_recent(load_recent()),
                "remote": True,
                "remoteAllow": remote_allow_ids(cfg),
                "now": datetime.now().isoformat(timespec="seconds"),
            }
        payload = {
            "runtime": all_runtime(cfg, fresh),
            "jobs": job_snapshot(),
            "recent": load_recent(),
            "preset": str(cfg.get("preset") or ""),
            "remote": False,
            "now": datetime.now().isoformat(timespec="seconds"),
        }
        if not lite:
            # 批 22 P3：15 秒轮询带 ?lite=1 时省掉全量 metrics（前端每 60 秒单独拉一次完整版）
            payload["metrics"] = load_metrics()
        return payload

    def do_HEAD(self) -> None:  # noqa: N802
        """批 22 B1：HEAD 与 GET 同路由、只发响应头不发正文（curl -I / 探活 / 预取代理用）。"""
        self.do_GET()

    def do_GET(self) -> None:  # noqa: N802
        try:
            self._route_get()
        except (BrokenPipeError, ConnectionResetError):
            return
        except ConfigLoadError as exc:   # 配置读不出来 → 结构化 config-broken + 备份列表
            log(f"GET {self.path} 读配置失败：{exc}")
            try:
                self._send_json(config_broken_payload(exc, remote=getattr(self, "remote", False)), 500)
            except OSError:
                pass
        except Exception as exc:  # 未捕获异常统一回 JSON 500（详情只进日志，不回给页面）
            log(f"GET {self.path} 处理异常：{exc}")
            try:
                self._send_json(dict(INTERNAL_ERROR_PAYLOAD), 500)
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
        if path == "/api/config/backups":
            if self.remote:   # 备份列表只给本机，手机端不给
                self._deny_remote()
                return
            self._send_json({"ok": True, "backups": config_backups()})
            return
        if path == "/api/usage":
            if self.remote:   # 使用统计只给本机，手机端不给
                self._deny_remote()
                return
            info = usage_events()
            self._send_json({
                "ok": True,
                "enabled": info["enabled"],
                "events": info["events"],
                "total": len(info["events"]),
                "limit": USAGE_LIMIT,
            })
            return
        if path == "/api/state":
            cfg = load_config()
            payload = self._state_payload(cfg, self.remote)
            payload["config"] = remote_config(cfg) if self.remote else cfg
            if not self.remote:
                payload["pathsBad"] = paths_health(cfg)   # 批 18 R4-20：路径健康只读检查（手机端不下发）
            self._send_json(payload)
            return
        if path == "/api/status":
            # 默认吃 30 秒缓存；页面「刷新状态」按钮带 ?fresh=1 才强制重新探测端口
            # 批 22 P3：?lite=1 时不回全量 metrics（轮询省解析，前端每分钟主动拉一次完整版）
            qs = urllib.parse.parse_qs(parsed.query)
            fresh = "1" in qs.get("fresh", [])
            lite = "1" in qs.get("lite", [])
            self._send_json(self._state_payload(load_config(), self.remote, fresh, lite=lite))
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
        except ConfigLoadError as exc:   # 配置读不出来 → 结构化 config-broken + 备份列表
            log(f"POST {self.path} 读配置失败：{exc}")
            try:
                self._send_json(config_broken_payload(exc, remote=getattr(self, "remote", False)), 500)
            except OSError:
                pass
        except Exception as exc:
            log(f"POST {self.path} 处理异常：{exc}")
            try:
                self._send_json(dict(INTERNAL_ERROR_PAYLOAD), 500)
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
                try:
                    auth_body = self._read_json()
                except BodyError as exc:
                    self._send_json({"ok": False, "code": exc.code, "message": exc.message}, exc.status)
                    return
                self._handle_auth(auth_body)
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
            "/api/presets/preview",
            "/api/presets/apply",
            "/api/config/restore",
            "/api/config/discard",
            "/api/usage/event",
            "/api/usage/clear",
            "/api/usage/config",
            "/api/config/init",
            "/api/pick-dir",
            "/api/pick-file",
            "/api/path-check",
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
        try:
            payload = self._read_json(TEXTURE_BODY_LIMIT if path == "/api/texture" else JSON_BODY_LIMIT)
        except BodyError as exc:
            self._send_json({"ok": False, "code": exc.code, "message": exc.message}, exc.status)
            return
        if path in ("/api/blackhole/empty", "/api/blackhole/purge") and payload.get("confirm") is not True:
            # 不可撤销的操作必须显式 confirm: true
            self._send_json({
                "ok": False,
                "code": "confirm-required",
                "message": "这个操作不可撤销：请在请求里带 confirm: true 确认",
            }, 400)
            return
        if path == "/api/config/restore":
            # 从备份恢复配置（配置坏了也要能恢复，所以放在 load_config 之前）
            self._handle_config_restore(payload)
            return
        if path == "/api/usage/event":
            evs = payload.get("events")
            if isinstance(evs, dict):
                evs = [evs]
            elif not isinstance(evs, list):
                evs = [payload]   # 允许把单条事件直接放请求体顶层
            accepted = 0
            for item in evs[:50]:
                if usage_record(item):
                    accepted += 1
            self._send_json({"ok": True, "accepted": accepted, "enabled": usage_enabled()})
            return
        if path == "/api/usage/clear":
            if payload.get("confirm") is not True:
                self._send_json({
                    "ok": False,
                    "code": "confirm-required",
                    "message": "清空使用统计不可撤销：请带 confirm: true 确认",
                }, 400)
                return
            usage_clear()
            self._send_json({"ok": True, "message": "已清空使用统计"})
            return
        if path == "/api/usage/config":
            if not isinstance(payload.get("enabled"), bool):
                self._send_json({"ok": False, "message": "enabled 必须是 true / false"}, 400)
                return
            ok, on = usage_set_enabled(payload.get("enabled"))
            if not ok:
                # 批 22 B5：写盘失败 → 明确回失败（缓冲里的事件保留，不算关掉）
                self._send_json({
                    "ok": False,
                    "code": "write-failed",
                    "enabled": on,
                    "message": "使用统计开关没有保存（写盘失败）；已有事件还在缓冲里，请稍后重试",
                }, 500)
                return
            self._send_json({
                "ok": True,
                "enabled": on,
                "message": "已开启使用统计" if on else "已关闭使用统计（之后 0 写盘）",
            })
            return
        if path == "/api/config/init":
            # 批 20 R4-23：首次启动创建 planets.json（配置不存在时才允许，不覆盖已有配置）
            self._handle_config_init(payload)
            return
        if path == "/api/config/discard":
            # 批 22 B2：坏配置另存 .corrupt-<ts> 后移除（恢复面板没备份时的出口 → 欢迎向导）
            self._handle_config_discard(payload)
            return
        if path in ("/api/pick-dir", "/api/pick-file"):
            # 批 20 R4-24：tkinter 原生选择框（本机 only；手机端已在 REMOTE_POST_ALLOWED 处 403）
            initial = str(payload.get("initial") or "")
            res = pick_dialog("dir" if path == "/api/pick-dir" else "file", initial)
            self._send_json(res)
            return
        if path == "/api/path-check":
            # 批 20 R4-24：路径实时校验（只读）；配置读不出来也能校验（inRoot 退回 BASE）
            try:
                cfg_now = load_config()
            except ConfigLoadError:
                cfg_now = None
            self._send_json(path_check(str(payload.get("path") or ""), cfg_now))
            return
        cfg = load_config()

        if path == "/api/open":
            pid = payload.get("id")
            source = usage_source_of(payload, self.remote, "map")
            if pid == "sun":
                if self.remote:
                    sun = cfg.get("sun") if isinstance(cfg.get("sun"), dict) else {}
                    action = str(payload.get("action") or "dblclick")
                    entry = sun.get("dblclick") if action == "dblclick" else sun.get("entry")
                    etype = _s(entry.get("type")) if isinstance(entry, dict) else ""
                    if etype and etype != "none" and not remote_open_allowed(cfg, "sun", {"entry": entry}):
                        self._deny_remote_open()
                        return
                self._handle_sun_open(payload)
                return
            planet = next((p for p in cfg.get("planets", []) if p.get("id") == pid), None)
            if planet is None:
                usage_record({"kind": "open", "source": source, "open": {"kid": str(pid or ""), "result": "fail-missing", "ms": 0}})
                self._send_json({"ok": False, "message": "行星不在配置里"}, 404)
                return
            if self.remote and (
                planet.get("hidden") is True
                or planet.get("exile") is True
                or not remote_open_allowed(cfg, str(pid), planet)
            ):
                # 手机端按 ID 授权；hidden / exile 照旧不可见、不可遥控
                usage_record({"kind": "open", "source": source, "open": {"kid": str(pid), "result": "fail-forbidden", "ms": 0}})
                self._deny_remote_open()
                return
            job = reserve_job(str(pid), planet)
            if job is None:
                usage_record({"kind": "open", "source": source, "open": {"kid": str(pid), "result": "fail-busy", "ms": 0}})
                self._send_json(
                    {"ok": False, "busy": True, "message": f"{planet.get('name') or pid} 正在启动中，请稍候…"},
                    409,
                )
                return
            if needs_wait(planet):
                t_async = time.time()
                threading.Thread(
                    target=run_open_job,
                    args=(pid, planet, cfg, t_async, job["run_id"], source),
                    daemon=True,
                ).start()
                if self.remote:
                    usage_record({"kind": "remote", "remote": {"action": "open"}})
                log(f"open {pid}: 后台启动中（run {job['run_id']}）")
                self._send_json(
                    {"ok": True, "accepted": True, "message": f"正在启动「{planet.get('name') or pid}」…"},
                    200,
                )
                return
            t0 = time.time()
            _set_current_job(job)
            try:
                result = open_planet(planet, cfg)
            except Exception as exc:
                log(f"open {pid}: 同步打开异常：{exc}")
                result = {"ok": False, "message": "打开失败：请查看启动器窗口日志"}
            finally:
                _set_current_job(None)
            ms = int((time.time() - t0) * 1000)
            finish_job(pid, result, job["run_id"])
            record_metric(planet, ms, "ok" if result.get("ok") else "fail", result.get("action") or "")
            usage_record({
                "kind": "open",
                "source": source,
                "open": {"kid": str(pid), "result": "ok" if result.get("ok") else "fail", "ms": ms},
            })
            if self.remote:
                usage_record({"kind": "remote", "remote": {"action": "open"}})
            if result.get("ok"):
                record_recent(planet, ms)
            invalidate_runtime_cache()
            log(f"open {pid}: {result.get('message')}")
            if self.remote and not result.get("ok"):
                result = {"ok": False, "action": result.get("action"), "message": "打开失败：请在电脑上检查入口配置或稍后重试"}
            self._send_json(result, 200 if result.get("ok") else 409)
            return

        if path == "/api/satellite":
            source = usage_source_of(payload, self.remote, "map")
            if self.remote:
                pid = str(payload.get("id") or "")
                _, planet = find_planet(cfg, pid)
                if planet is not None and (
                    planet.get("hidden") is True
                    or planet.get("exile") is True
                    or not remote_open_allowed(cfg, pid, planet)
                ):
                    self._deny_remote_open()
                    return
            t_sat = time.time()
            result = open_satellite(cfg, payload.get("id", ""), payload.get("satellite", ""))
            usage_record({
                "kind": "open",
                "source": source,
                "open": {
                    "kid": str(payload.get("id") or "") + ":" + str(payload.get("satellite") or ""),
                    "result": "ok" if result.get("ok") else "fail",
                    "ms": int((time.time() - t_sat) * 1000),
                },
            })
            if self.remote:
                usage_record({"kind": "remote", "remote": {"action": "satellite"}})
            if self.remote and not result.get("ok"):
                result = {"ok": False, "message": "打开卫星失败：请在电脑上检查入口配置或稍后重试"}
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

        if path == "/api/presets/preview":
            self._handle_preset_preview(payload)
            return

        if path == "/api/presets/apply":
            self._handle_apply_preset(payload)
            return

        self._send_json({"ok": False, "message": f"接口不存在：{path}（启动器版本 {VERSION_TEXT}，可关闭窗口后重新运行「启动-太阳系.cmd」）"}, 404)

    def _handle_config_init(self, payload: dict) -> None:
        """批 20 R4-23：首次启动创建 planets.json（本机 only；已存在 → 409 不覆盖）。"""
        source = str(payload.get("source") or "").strip()
        with _config_lock:
            if CONFIG_PATH.exists():
                self._send_json({
                    "ok": False,
                    "code": "conflict",
                    "message": f"{CONFIG_PATH.name} 已经存在：不会覆盖，请直接使用或到「编辑」模式里修改",
                }, 409)
                return
            if source == "example":
                data, err = build_example_start_config()
            elif source == "folder":
                data, err = build_start_config(str(payload.get("dir") or ""))
            else:
                self._send_json({
                    "ok": False,
                    "code": "bad-json",
                    "message": "source 只支持 example（示例星域）或 folder（用所选目录开始）",
                }, 400)
                return
            if err or data is None:
                self._send_json({"ok": False, "code": "invalid-config", "message": err or "生成配置失败"}, 400)
                return
            if source == "example":
                # 批 22 B3：示例星域的 root 落在配置所在的数据目录（--data-dir 时不再把 demo/* 建到程序目录）
                data["root"] = str(CONFIG_PATH.parent)
            ok, err2, code = save_config(data)
            if not ok:
                self._send_json({"ok": False, "code": code, "message": err2}, save_error_status(code))
                return
            if source == "example":
                # 批 22 B4：保存成功后再建占位目录（保存失败时不留空 demo/）
                ensure_example_dirs(data)
        log(f"config init: 首次创建 {CONFIG_PATH.name}（source={source}，{len(data.get('planets') or [])} 颗）")
        self._send_json({
            "ok": True,
            "message": "已创建 planets.json：示例星域" if source == "example" else "已创建 planets.json：用你选的目录开始",
            "config": data,
        })

    def _handle_config_discard(self, payload: dict) -> None:
        """批 22 B2：把读不出来的 planets.json 另存 .corrupt-<ts> 后移除，让页面回到首次启动欢迎向导。"""
        if payload.get("confirm") is not True:
            self._send_json({
                "ok": False,
                "code": "confirm-required",
                "message": "会移除当前 planets.json（先另存一份 planets.json.corrupt-…）：请带 confirm: true 确认",
            }, 400)
            return
        with _config_lock:
            if not CONFIG_PATH.exists():
                self._send_json({"ok": True, "message": "没有 planets.json：刷新页面就会进入首次启动向导", "kept": ""})
                return
            kept = ""
            try:
                stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
                target = CONFIG_PATH.with_name(f"{CONFIG_PATH.name}.corrupt-{stamp}")
                n = 1
                while target.exists():
                    target = CONFIG_PATH.with_name(f"{CONFIG_PATH.name}.corrupt-{stamp}-{n}")
                    n += 1
                shutil.copy2(CONFIG_PATH, target)
                kept = target.name
                CONFIG_PATH.unlink()
            except OSError as exc:
                self._send_json({"ok": False, "message": f"另存 / 移除失败，原文件没动：{exc}"}, 500)
                return
        log(f"config discard: 已另存 {kept} 并移除 {CONFIG_PATH.name}")
        self._send_json({"ok": True, "message": f"已把坏文件另存为 {kept}：刷新页面后用欢迎向导重新开始", "kept": kept})

    def _handle_config_restore(self, payload: dict) -> None:
        """从 _backups 里挑一份备份覆盖当前 planets.json（先把当前文件另存 .corrupt-<ts>）。"""
        name = str(payload.get("file") or "").strip()
        if payload.get("confirm") is not True:
            self._send_json({
                "ok": False,
                "code": "confirm-required",
                "message": "恢复会覆盖当前 planets.json：请带 confirm: true 确认",
            }, 400)
            return
        if not name or "/" in name or "\\" in name or not BACKUP_NAME_RE.match(name):
            self._send_json({"ok": False, "message": "备份文件名不合法（只接受 _backups 里的 planets.<日期>-<时间>.json）"}, 400)
            return
        src = BACKUP_DIR / name
        try:
            inside = src.resolve().parent == BACKUP_DIR.resolve() and src.is_file()
        except OSError:
            inside = False
        if not inside:
            self._send_json({"ok": False, "message": f"备份不存在：{name}"}, 404)
            return
        with _config_lock:
            try:
                data = json.loads(src.read_text(encoding="utf-8"))
            except (OSError, ValueError, UnicodeDecodeError) as exc:
                self._send_json({"ok": False, "message": f"这份备份读不出来（{name}）：{exc}"}, 400)
                return
            ok_v, errs_v, normalized = validate_planets_config(data)
            if not ok_v or not isinstance(data, dict) or not isinstance(data.get("planets"), list) or not data["planets"]:
                # 恢复也走统一校验（与 load_config / 编辑 / 预设同口径）
                detail = "；".join(errs_v[:3]) if errs_v else "需要含 planets 列表的完整配置"
                self._send_json({"ok": False, "code": "invalid-config", "message": f"这份备份没通过校验：{detail}"}, 400)
                return
            data = normalized
            kept = ""
            try:
                if CONFIG_PATH.exists():
                    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
                    target = CONFIG_PATH.with_name(f"{CONFIG_PATH.name}.corrupt-{stamp}")
                    n = 1
                    while target.exists():
                        target = CONFIG_PATH.with_name(f"{CONFIG_PATH.name}.corrupt-{stamp}-{n}")
                        n += 1
                    shutil.copy2(CONFIG_PATH, target)
                    kept = target.name
            except OSError as exc:
                self._send_json({"ok": False, "message": f"当前配置留副本失败，已中止恢复：{exc}"}, 500)
                return
            data.pop("rev", None)   # 恢复后 rev 从 1 重新起算（save_config 里会写）
            ok, err, code = save_config(data)
            if not ok:
                self._send_json({"ok": False, "code": code, "message": err}, save_error_status(code))
                return
        log(f"config restore: 已从备份 {name} 恢复；原文件另存 {kept or '（无）'}")
        self._send_json({
            "ok": True,
            "message": f"已从备份「{name}」恢复配置" + (f"（原文件另存为 {kept}）" if kept else ""),
            "config": data,
            "replaced": kept,
        })

    def _handle_auth(self, payload: dict) -> None:
        """手机端口令换 Cookie：同一 IP 连续错 5 次锁 60 秒（按 IP 分开，误输不连累别的设备）。"""
        code = str(payload.get("code") or "").strip()
        ip = str(self.client_address[0]) if getattr(self, "client_address", None) else "unknown"
        now = time.time()
        locked = 0
        ok = False
        with _auth_lock:
            # 清理已过期的锁与失败计数，避免字典无限增长
            for key in [k for k, until in _auth_lock_by_ip.items() if until <= now]:
                _auth_lock_by_ip.pop(key, None)
                _auth_fails_by_ip.pop(key, None)
            lock_until = _auth_lock_by_ip.get(ip, 0.0)
            if now < lock_until:
                locked = int(lock_until - now) + 1
            else:
                # compare_digest 传 bytes——非 ASCII 口令不再抛 TypeError 变成 500
                ok = bool(code) and secrets.compare_digest(code.encode("utf-8"), _auth_code.encode("utf-8"))
                if ok:
                    _auth_fails_by_ip.pop(ip, None)
                else:
                    fails = _auth_fails_by_ip.get(ip, 0) + 1
                    if fails >= AUTH_MAX_FAILS:
                        _auth_fails_by_ip.pop(ip, None)
                        _auth_lock_by_ip[ip] = now + AUTH_LOCK_SECONDS
                        log(f"手机口令连续输错 {AUTH_MAX_FAILS} 次（{ip}）：锁定 {AUTH_LOCK_SECONDS} 秒（只影响该设备）")
                    else:
                        _auth_fails_by_ip[ip] = fails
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
        usage_record({"kind": "remote", "remote": {"action": "auth"}})
        cookie = f"{AUTH_COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={AUTH_TOKEN_TTL_SECONDS}"
        self._send_json({"ok": True, "message": "口令正确"}, 200, {"Set-Cookie": cookie})

    def _handle_texture(self, payload: dict) -> None:
        """上传自定义贴图（材质球）——只收 dataUrl（不收路径），校验后写 tex/<id>.<ext>（同名覆盖）。"""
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
                # 配置里没有这颗星就拒绝，避免误调接口写出孤儿贴图；编辑抽屉「新建星球」上传时带 new: true，可先传贴图再保存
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
            ok_v, errs_v, _norm = validate_planets_config(cfg)   # 编辑也走统一校验
            if not ok_v:
                self._send_json({"ok": False, "code": "invalid-config", "message": "配置校验失败：" + "；".join(errs_v[:3])}, 400)
                return
            ok, err, code = save_config(cfg)
            if not ok:
                self._send_json({"ok": False, "code": code, "message": err}, save_error_status(code))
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
        t0 = time.time()
        result = open_planet(pseudo, cfg)
        usage_record({
            "kind": "open",
            "source": usage_source_of(payload, self.remote, "map"),
            "open": {"kid": "sun", "result": "ok" if result.get("ok") else "fail", "ms": int((time.time() - t0) * 1000)},
        })
        if self.remote:
            usage_record({"kind": "remote", "remote": {"action": "open"}})
        log(f"open sun({action}): {result.get('message')}")
        if self.remote and not result.get("ok"):
            result = {"ok": False, "action": result.get("action"), "message": "打开失败：请在电脑上检查入口配置或稍后重试"}
        self._send_json(result, 200 if result.get("ok") else 409)

    def _to_blackhole(self, cfg: dict, idx: int, planet: dict, reason: str) -> dict:
        """把 planets[idx] 移进 blackhole[]（回收站），返回新条目。调用方持锁、负责写盘。"""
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
        """删除改成软删 —— 从 planets 移入黑洞世界（回收站），reason=deleted；磁盘目录不动。"""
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
            ok, err, code = save_config(cfg)
            if not ok:
                self._send_json({"ok": False, "code": code, "message": err}, save_error_status(code))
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
        """把星球丢入黑洞（拖到左下角黑洞松手确认后调）→ 移入 blackhole[]，reason=dropped。"""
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
            ok, err, code = save_config(cfg)
            if not ok:
                self._send_json({"ok": False, "code": code, "message": err}, save_error_status(code))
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
        """从黑洞世界恢复 / 召回一条记录 → 放回 planets（清 hidden / exile / exiledAt）。"""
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
            ok, err, code = save_config(cfg)
            if not ok:
                self._send_json({"ok": False, "code": code, "message": err}, save_error_status(code))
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
        """彻底销毁黑洞世界里的一条记录（不可恢复；磁盘目录不动）。"""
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
            ok, err, code = save_config(cfg)
            if not ok:
                self._send_json({"ok": False, "code": code, "message": err}, save_error_status(code))
                return
        log(f"blackhole purge: 彻底销毁「{label}」的记录（磁盘目录没动）")
        self._send_json({
            "ok": True,
            "message": f"已彻底销毁「{label}」的记录（磁盘目录没动）",
            "config": cfg,
        })

    def _handle_blackhole_empty(self, payload: dict) -> None:
        """清空回收站（只清 reason=dropped / deleted，不动流放区）。"""
        with _config_lock:
            cfg = load_config()
            bh = blackhole_list(cfg)
            removed = [e for e in bh if isinstance(e, dict) and e.get("reason") in ("dropped", "deleted")]
            if not removed:
                self._send_json({"ok": False, "message": "回收站里没有可清空的星球"}, 400)
                return
            cfg["blackhole"] = [e for e in bh if not (isinstance(e, dict) and e.get("reason") in ("dropped", "deleted"))]
            cfg["schema"] = "solar-system/planets@0.5"
            ok, err, code = save_config(cfg)
            if not ok:
                self._send_json({"ok": False, "code": code, "message": err}, save_error_status(code))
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
            ok, err, code = save_config(cfg)
            if not ok:
                self._send_json({"ok": False, "code": code, "message": err}, save_error_status(code))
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
            ok, err, code = save_config(cfg)
            if not ok:
                self._send_json({"ok": False, "code": code, "message": err}, save_error_status(code))
                return
        log(f"edit system: 星系名称「{title}」")
        self._send_json({"ok": True, "message": f"星系名称已改为「{title}」", "config": cfg})

    def _handle_edit_reorder(self, payload: dict) -> None:
        """拖拽改轨 —— 同级变序插入。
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
            ok, err, code = save_config(cfg)
            if not ok:
                self._send_json({"ok": False, "code": code, "message": err}, save_error_status(code))
                return
        log(f"edit reorder {tier}: {' → '.join(ids)}（原轨值不变、换主人）")
        self._send_json({"ok": True, "message": f"已调整「{tier}」级别的轨道顺序", "tier": tier, "ids": ids, "config": cfg})

    def _handle_edit_exile(self, payload: dict) -> None:
        """流放太阳系之外 / 召回。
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
            ok, err, code = save_config(cfg)
            if not ok:
                self._send_json({"ok": False, "code": code, "message": err}, save_error_status(code))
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

    def _load_preset_validated(self, name: str) -> tuple[dict | None, str]:
        """读预设并走统一校验；通过时返回规范化后的整份配置。"""
        src = preset_file(name)
        if src is None or not src.exists():
            return None, f"预设不存在：{name or '（空）'}"
        try:
            raw = json.loads(src.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            return None, f"预设读不出来：{exc}"
        ok_v, errs_v, data = validate_planets_config(raw)
        if not ok_v or not isinstance(data, dict):
            return None, "预设没通过校验：" + "；".join((errs_v or ["格式不对"])[:3])
        if not data.get("planets"):
            return None, "预设格式不对：需要含 planets 列表的完整配置"
        if not isinstance(data.get("system"), dict):
            data["system"] = {"title": "太阳系", "subtitle": str(data.get("label") or "")}
        return data, ""

    def _handle_preset_preview(self, payload: dict) -> None:
        """切换预设前先返回与当前配置的差异预览（不写盘）。"""
        name = str(payload.get("name") or "").strip()
        data, err = self._load_preset_validated(name)
        if err:
            code = 404 if err.startswith("预设不存在") else 400
            self._send_json({"ok": False, "code": "invalid-config" if code == 400 else "not-found", "message": err}, code)
            return
        try:
            current = load_config()
        except ConfigLoadError:
            current = {"planets": []}
        diff = preset_diff(current, data)
        self._send_json({
            "ok": True,
            "name": name,
            "planets": len(data.get("planets") or []),
            "diff": diff,
            "warning": "预设可能包含启动命令：请逐项核对下面的差异，确认后再切换",
            "message": "请先核对差异并勾选确认，再切换预设",
        })

    def _handle_apply_preset(self, payload: dict) -> None:
        """配置预设（F8b）：统一校验 + 差异摘要 + 必须 confirm: true 才整套写回。"""
        name = str(payload.get("name") or "").strip()
        data, err = self._load_preset_validated(name)
        if err:
            code = 404 if err.startswith("预设不存在") else 400
            self._send_json({"ok": False, "code": "invalid-config" if code == 400 else "not-found", "message": err}, code)
            return
        if payload.get("confirm") is not True:
            self._send_json({
                "ok": False,
                "code": "confirm-required",
                "message": "切换预设会覆盖当前配置：请先看差异预览，确认「预设可能包含启动命令」后带 confirm: true 再切换",
            }, 400)
            return
        with _config_lock:
            try:
                current = load_config()
            except ConfigLoadError:
                current = {"planets": []}
            diff = preset_diff(current, data)
            data["preset"] = name
            ok, err2, code = save_config(data)
            if not ok:
                self._send_json({"ok": False, "code": code, "message": err2}, save_error_status(code))
                return
            cfg = data
        log(f"preset apply: {name}（{len(cfg.get('planets') or [])} 颗；原配置已备份到 _backups）")
        self._send_json({
            "ok": True,
            "message": f"已切换到预设「{name}」（原配置已备份到 _backups）",
            "config": cfg,
            "preset": name,
            "diff": diff,
            "warning": "预设可能包含启动命令",
        })


def probe_port(port: int) -> str:
    """判活看协议不看端口。none=没人监听；solar=太阳系启动器；other=别的程序占了端口。"""
    if not port_open("127.0.0.1", port):
        return "none"
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1.0)
        conn.request("GET", "/api/version")
        res = conn.getresponse()
        raw = res.read(65536)
        conn.close()
        data = json.loads(raw.decode("utf-8", "replace"))
        if res.status == 200 and isinstance(data, dict) and data.get("protocol") == "solar-system":
            return "solar"
    except (OSError, ValueError, http.client.HTTPException):
        pass
    return "other"


def already_running(port: int) -> bool:
    """太阳系启动器是否已在该端口运行（要 /api/version 的 protocol 确认过才算，别的程序占端口不算）。"""
    return probe_port(port) == "solar"


_instance_lock_fh = None


def acquire_instance_lock() -> tuple[bool, str]:
    """单实例锁（BASE/.solar.lock 独占字节锁）。返回 (ok, 说明)；锁文件打不开时放行（fail-open）。"""
    global _instance_lock_fh
    if _instance_lock_fh is not None:
        return False, "本进程已经持有一把锁"
    try:
        fh = open(LOCK_PATH, "a+b")
    except OSError as exc:
        log(f"单实例锁文件打不开（跳过单实例检查）：{exc}")
        return True, ""
    try:
        fh.seek(0)
        if fh.read(1) == b"":
            fh.write(b"0")
            fh.flush()
        fh.seek(0)
        if msvcrt is not None:
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        elif fcntl is not None:
            fcntl.lockf(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return False, f"{LOCK_PATH.name} 被另一个太阳系启动器占用"
    _instance_lock_fh = fh
    return True, ""


def release_instance_lock() -> None:
    """释放单实例锁（退出 / 测试用）。"""
    global _instance_lock_fh
    fh = _instance_lock_fh
    _instance_lock_fh = None
    if fh is None:
        return
    try:
        fh.seek(0)
        if msvcrt is not None:
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        elif fcntl is not None:
            fcntl.lockf(fh, fcntl.LOCK_UN)
    except OSError:
        pass
    try:
        fh.close()
    except OSError:
        pass


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    parser = argparse.ArgumentParser(description="太阳系本地启动器")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--lan", action="store_true", help="允许同 Wi-Fi 手机用 6 位口令遥控访问：只看状态 + 叫电脑打开，不能改配置（默认关闭）")
    parser.add_argument("--data-dir", default="", help="数据目录：planets.json / _backups / presets / tex / 统计都放这里（默认程序所在目录）")
    parser.add_argument("--config", default="", help="单独指定配置文件路径（默认 数据目录/planets.json）")
    args = parser.parse_args()
    if args.data_dir or args.config:
        apply_data_paths(args.config, args.data_dir)

    ALLOWED_ORIGINS.update(
        {
            f"http://127.0.0.1:{args.port}",
            f"http://localhost:{args.port}",
        }
    )

    url = f"http://127.0.0.1:{args.port}/"

    probe = probe_port(args.port)
    if probe == "solar":
        log(f"太阳系页面已在运行：{url}，直接打开浏览器")
        if not args.no_browser:
            webbrowser.open(url, new=2)
        return 0
    if probe == "other":
        log(f"端口 {args.port} 被其他程序占用：关掉占用它的程序，或加 --port 换一个端口（例如 --port 8800）")
        return 2

    ok_lock, lock_msg = acquire_instance_lock()
    if not ok_lock:
        log(f"已有一个太阳系启动器在运行（{lock_msg}），本窗口退出")
        log("如果看不到它的窗口：到任务管理器结束那个 python 进程后再试")
        return 2

    if not CONFIG_PATH.exists():
        # 批 20 R4-23：配置缺失不再退出——服务照常起来，页面进「欢迎向导」创建第一份配置
        log(f"还没有配置文件：{CONFIG_PATH}（打开页面后会进入首次启动向导）")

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
        log(f"手机口令：{_auth_code}（只显示在本窗口；手机端：只看状态 + 叫电脑打开；不能改配置）")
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