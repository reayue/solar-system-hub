# solar-system-hub

![太阳系运行效果：行星绕太阳公转，悬停看状态，点开直达](docs/demo.gif)

把本机上一堆散落的文件夹、本地服务、文档库，变成一张**能转的太阳系图**：
一个目录 / 服务 = 一颗行星，绕「太阳」公转，行星还能带自己的卫星。
悬停看状态，点一下直接打开；找不到就搜。

- 纯本机：只监听 `127.0.0.1`，不联网、不上报。
- 零依赖：Python 3 标准库 + 单页 HTML/CSS/JS，不用装框架、不用数据库。
- 配置即数据：一颗行星 = `planets.json` 里一条记录。
- 可离线：页面不引 CDN / 字体 / 外链资源。

> 当前版本 **v0.1.7**（Windows 10/11 + Python 3.9+）

界面截图（示例星域，也就是 `初始化配置.cmd` 建出来的那 8 颗行星）：

![示例星域：悬停「本地服务」，显示状态与入口](docs/shot-starmap.png)
![星球视图（星穹）：球体、卫星轨道与资源点](docs/shot-planetview.png)
![黑洞世界：回收站与流放区，磁盘目录不动](docs/shot-blackhole.png)

## 跟网页导航页有什么不一样

Homepage、Homer、Sun-Panel 那类工具管的是服务器 / NAS 上的网页书签，要 Docker，页面得一直有个服务撑着。
太阳系管的是你自己这台电脑：目录、文件、本地服务三合一，点一下本地服务会先帮你把它拉起来，再打开页面。
只监听 `127.0.0.1`、不引外链、零依赖，一个 `planets.json` 就是全部配置。

---

## 快速开始

1. 装 Python 3（Windows 安装时勾选 **Add python.exe to PATH**）。
2. 把本仓库放到任意目录，比如 `D:\solar-system-hub`。
3. 双击 `启动-太阳系.cmd`，或者：

   ```bat
   python launcher.py --port 8799
   ```

4. 浏览器打开 <http://127.0.0.1:8799>。

还没有 `planets.json` 时页面会进入**欢迎向导**：一键「用示例星域开始」（生成 8 颗示例行星，占位目录在 `demo/`），
或「选一个目录开始」（把你自己选的一个目录变成第一颗行星）。也可以先双击 `初始化配置.cmd`（等价于 `copy planets.example.json planets.json`）再启动。

第一次打开是示例的 8 颗行星（工作台 / 本地服务 / 知识库 / 项目 / 素材 / 归档，外加柯伊伯带里的待启用、占位），
挂在 `demo/` 占位目录下。把 `planets.json` 里的 `path` / `entry` 换成你自己的目录，
或者进「编辑」模式在页面上改。试用完 `demo/` 可以整个删掉。

`planets.json` 每台机器一份，`.gitignore` 已排除，不入库。想把它放到别的盘（不跟程序放一起）也可以：

```bat
python launcher.py --port 8799 --data-dir D:\solar-data
python launcher.py --port 8799 --config D:\somewhere\planets.json
```

`--data-dir` 会把 `planets.json`、`_backups/`、`presets/`、`tex/` 和统计文件一起搬过去；`--config` 只换配置文件路径。

---

## 怎么用

页面右侧常驻**列表与搜索**（按 `/` 聚焦），底部是**运行 / 预览 / 编辑**三个模式：

| 模式 | 点击行星 | 能改配置吗 |
|---|---|---|
| 运行 | 直接打开（拉起服务或打开目录） | 否（只读） |
| 预览 | 看详情，不真开 | 否 |
| 编辑 | 看详情 + 改字段、加行星、加卫星 | 是（写回 `planets.json`，写前自动备份） |

**看和缩放**：滚轮或右侧刻度 50%–250%（指针为锚）；按住中键拖动平移，中键单击 / `0` / `Home` 回默认视图，`+` `-` 也能缩。

**顶栏**：「引力线」（太阳→行星的径向线）和「柯伊伯带」默认关，状态记在浏览器里。太阳单击开「中枢设置」，双击开文档库（`sun.dblclick` 配）。

**中枢设置**：新建 / 编辑 / 隐藏 / 锁定 / 删除行星，改星系名称，切换配置预设（`presets/` 里一份就是整套配置），看打开统计（最近 20 次耗时的中位数 / 最快 / 最慢，只记本机）。
隐藏的行星从星图、列表、搜索里消失；锁定的行星只读、不能删、轨道位置不动。

**编辑模式**：抽屉里直接改字段；拖行星改轨（轨道内 = 同级换序，拖出柯伊伯带 = 流放），锁定的拖不动；外观能调光晕、纹理、行星环、次色，还能贴自己的图。
新建行星时，目录 / 文件可以用「选择目录… / 选择文件…」直接挑，路径边填边校验（存在 / 是不是目录 / 在不在 `root` 内）；还提供「静态目录 / 静态 HTML 页 / 本地服务」三个快速模板。

**列表增强**：搜索按「名称 > 别名 > 路径 / 备注」加权；勾上「最近常用优先」按最近打开与打开次数排序；两个行星共用同一路径时会在列表里标「重复路径」。
行星还可以配一个可选的 `healthUrl`：端口在线后再请求一次这个地址，返回 200–399 才算可用，否则状态显示「不可用（端口亮但页面不可用）」。默认不配，只看端口。

**星球视图**：预览模式双击行星（或抽屉里「进入星球 →」）进 WebGL 球体——拖动旋转、滚轮缩放、`Esc` 退出；球面上有主城点和子卫星轨道，点卫星点就打开那颗卫星。不支持 WebGL 时自动换成静态球。

**贴图（材质球）**：编辑抽屉「外观」里有 72px 材质球实时预览；选 PNG / JPEG / WebP（≤2MB，居中裁方缩到 256×256）存成 `tex/<id>.png|jpg|webp`，主图和球面都会铺上；「清除」移除。

**黑洞世界**（左下角，鼠标移到星图最下方时浮现）：拖进黑洞或删掉的行星都移到这里（回收站，可恢复 / 彻底销毁 / 清空），另有「流放区」召回被流放的行星。**磁盘上的目录一直不动。**

**小屏**：窗口宽度 ≤900px 时顶栏出现「全屏列表 / 回星图」切换。

---

## 手机端（同一 Wi-Fi 只读遥控，默认关）

```bat
python launcher.py --port 8799 --lan
```

开启后监听 `0.0.0.0`，手机连同一个 Wi-Fi，打开 `http://<电脑的局域网IP>:8799/`，填电脑窗口里打印的 6 位口令（12 小时有效，连错 5 次锁 60 秒）。

手机端只能看和「让电脑打开」，写操作一律 403；编辑、拖拽、黑洞世界只在电脑上出现。

---

## 配置：`planets.json`

`planets.json` 是唯一真源（`.gitignore` 已排除）。顶层字段：

| 字段 | 说明 |
|---|---|
| `schema` | 配置格式版本，当前 `solar-system/planets@0.5`（`@0.2` / `@0.4` 也能读） |
| `machine` / `label` | 机器标识与显示名 |
| `system` | 星系名称 `{title, subtitle}`，缺省为「太阳系」 |
| `preset` | 当前生效的预设名 |
| `root` | 路径基准目录，相对路径都相对它解析 |
| `sun` | 太阳（总控台）：`label` / `note` / `entry` / `dblclick`（双击入口，如 `{"type":"obsidian","vault":"文档"}`） |
| `tiers` | 三档级别 `major` / `standard` / `draft` 的显示参数 |
| `palettes` | 可选配色分组（认知 / 生产 / 生活 之类） |
| `planets` | **行星数组**，见下表 |
| `gravities` | 行星↔行星候选引力（已弃用，保留读入、不再绘制） |
| `excluded` | 排除名单 `{name, reason}` |
| `gravity.status` | 引力定义状态（已定：太阳吸行星 + 行星吸卫星） |
| `blackhole` | 黑洞世界记录 `{planet, reason, at, fromOrbit}`：`reason` 为 `dropped`（拖入）/ `deleted`（删除） |

一颗行星：

| 字段 | 必填 | 说明 |
|---|---|---|
| `id` | 是 | 小写字母 / 数字 / 连字符，≤32 字符，唯一 |
| `name` | 是 | 显示名 |
| `tier` | 是 | `major` / `standard` / `draft` |
| `status` | 建议 | `service`（有本地服务）/ `folder` / `file` / `empty` |
| `path` | 建议 | 绝对路径、相对 `root`，或 `{root}` 前缀 |
| `entry` | 建议 | 打开方式，见下 |
| `orbit` / `size` / `color` | 否 | `color` 要 `#RRGGBB` |
| `satellites` | 否 | 卫星数组 `{id, name, path}`，最多 30 颗 |
| `aliases` | 否 | 搜索别名 |
| `note` | 否 | 备注（悬停 / 详情里显示） |
| `look` | 否 | 外观覆盖 `{glow, pattern, ring, color2, custom}`；`custom` 是贴图 `tex/<id>.png|jpg|webp` |
| `healthUrl` | 否 | 可选健康检查地址（http/https）：端口在线后再请求一次，200–399 才算可用；不配只看端口 |
| `hidden` | 否 | `true` 时从星图、列表、搜索里消失 |
| `locked` | 否 | `true` 时只读、禁止删除、轨道位置不动 |
| `exile` / `exiledAt` | 否 | 流放标记与时间（黑洞世界 › 流放区可召回） |

`entry.type` 支持的入口：

| type | 作用 | 关键字段 |
|---|---|---|
| `cmd+web` | 拉起本地服务并打开页面 | `url`、`cmd`、`html`、`run: {script, args, hidden}`、`openHtml` |
| `folder` | 打开目录 | `target` |
| `file` | 打开文件 | `target` |
| `cmd` | 运行脚本 | `cmd` |
| `obsidian` | 用 Obsidian 打开指定库 | `vault`（库名） |

`presets/` 里放整套配置（每份就是一份完整的 `planets.json`），在「中枢设置 → 配置预设」切换。预设名只收字母 / 数字 / 中文 / 空格 / 点 / 连字符，切换前会先备份到 `_backups/`。

---

## 安全设计

- 启动器只监听 `127.0.0.1`，不对外暴露；跨源白名单按实际端口动态生成。
- 不接受前端传来的任意路径：要打开的路径必须先出现在 `planets.json` 里，启动器按白名单校验；预设切换也只认白名单文件名。
- 编辑只写白名单字段，写盘前自动备份到 `_backups/`（留最近 10 份），用临时文件替换避免写坏。
- 贴图上传只收 dataUrl（PNG / JPEG / WebP，解码后 ≤512KB，验魔术字节），只写 `tex/<id>.<ext>`。
- 手机端（`--lan`）：默认关；开启后写操作一律 403，6 位口令换 HttpOnly Cookie（12 小时，连错 5 次锁 60 秒）。
- 锁定的行星拒绝编辑、删除、拖拽（409）。
- 没有账号、没有遥测、没有网络请求；`recent-opens.json`、`open-metrics.json` 只存本机。

风险提示：`cmd+web` / `cmd` 入口会执行配置里写的脚本路径。**不要拿别人给的 `planets.json` 直接跑。**
完整的信任边界与漏洞报告方式见 [SECURITY.md](SECURITY.md)。

本地服务「只认配置里出现过的路径」属通用安全模式（CWE-22 / OWASP Path Traversal），实现参照了作者另一个本地项目；其余代码为作者原创，页面不引外链资源，各文件头标了 `SPDX-License-Identifier: MIT`。

---

## 目录结构

```
solar-system-hub/
├─ launcher.py                 # 本地服务：静态页 + 白名单接口 + 端口探活
├─ index.html / .css / .js  # 单页星图（无构建、无框架）
├─ 启动-太阳系.cmd           # Windows 一键启动
├─ 初始化配置.cmd            # 首次生成 planets.json（从示例复制）
├─ planets.example.json     # 配置示例
├─ CONTRIBUTING.md          # 参与贡献：边界、跑测试、提交与 PR 约定
├─ SECURITY.md              # 信任边界与漏洞报告方式
├─ CHANGELOG.md             # 各版本变化（人话版）
├─ tests/                   # 标准库 unittest（含 web-smoke/手测清单.md）
├─ tools/                   # check_version.py 版本一致性 + package_release.py 打包
├─ .github/                 # CI 工作流 + Issue / PR 模板
└─ docs/                    # README 用图：demo.gif 演示动图 + 3 张界面截图

运行时生成、不入库：planets.json（你自己的配置）、demo/、presets/、tex/、_backups/、recent-opens.json、open-metrics.json、usage-events.json、dist/
```

---

## 常见问题

**页面顶部出现红条「版本不一致，请重启启动器」？**
`launcher.py`、`solar-system.js`、`index.html` 三处版本号必须一致（当前都是 v0.1.7）。关掉终端重新双击 `启动-太阳系.cmd`。

**行星不亮？** `status: service` 的行星靠 `entry.url` 探活（超时 0.35s）。服务没起或端口不对就显示离线。

**改完配置没生效？** 运行模式读的是服务端配置，刷新页面即可；编辑模式的改动会立刻写回。

**配置坏了又没备份？** 页面会进入恢复面板，可以「把这份坏文件另存一份，用欢迎向导重新开始」（坏文件留成 `planets.json.corrupt-…`，不会丢）。

**不是 Windows 能用吗？** 核心是 Python 标准库 + 浏览器，理论上可用；但 `启动-太阳系.cmd`、打开目录、唤起 Obsidian 是按 Windows 写的，其他平台要自己改。

---

## 贡献

发现 BUG 或想加功能，直接提 [Issue](https://github.com/reayue/solar-system-hub/issues)；想提 PR 前先在 Issue 里说一声，细节看 [CONTRIBUTING.md](CONTRIBUTING.md)，安全问题看 [SECURITY.md](SECURITY.md)。

验证只用标准库，不需要装任何东西：

```bat
python -m unittest discover -s tests -v
python tools/check_version.py
node --check solar-system.js
```

界面交互按 `tests/web-smoke/手测清单.md` 手测。发行打包用 `python tools/package_release.py`（生成便携 ZIP + SHA-256 到 `dist/`）。

发行包只装运行必需的文件，另带 `README.md`、`LICENSE`、`SECURITY.md`、`CHANGELOG.md`；截图与演示动图、测试、协作文档（`CONTRIBUTING.md`、`tests/`、`.github/`、`tools/`）只在仓库里，不进下载包（Release 页的 Source code 压缩包也一样，贡献者请 clone 仓库）。

## English

A local-first launcher for Windows. Every folder, file, Obsidian vault or local service becomes a planet orbiting the sun: hover to see its state, click to open it (a local service is started for you if it isn't running), press `/` to search.

- Never leaves `127.0.0.1`: no external requests, no telemetry.
- Zero dependencies: Python 3 standard library plus one HTML/CSS/JS page, no build step, no CDN.
- One `planets.json` is the whole configuration.
- Windows 10/11, Python 3.9+.

Quick start: install Python 3 → double-click `初始化配置.cmd` (copies the example config and creates a `demo/` folder) → double-click `启动-太阳系.cmd` → open http://127.0.0.1:8799.

MIT licensed. Issues in English are welcome.

## 许可

[MIT](LICENSE)。