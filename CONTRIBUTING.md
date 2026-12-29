# 参与贡献

感谢愿意一起把太阳系做得更好。先说明项目边界，再写怎么跑、怎么改、怎么提。

## 项目边界（先看这几条）

- **运行时零第三方依赖**：`launcher.py` 只用 Python 3 标准库；页面是原生 HTML / CSS / JS，无构建、无框架、无 CDN。
- **纯本机**：只监听 `127.0.0.1`，不发任何外网请求，不加遥测。
- **配置即数据**：所有功能都围绕 `planets.json`；不要引入数据库或额外服务。
- **不提交私有数据**：`planets.json`、`_backups/`、`presets/`、`tex/`、`recent-opens.json`、`open-metrics.json`、`usage-events.json`、`demo/` 都在 `.gitignore` 里，别用 `git add -f` 带进来。

## 本地跑起来

需要 Python 3.9+（Windows 10/11）与 Node.js（只用于语法检查，可选）。

```bat
copy planets.example.json planets.json
python launcher.py --port 8799
```

浏览器打开 <http://127.0.0.1:8799>。也可以直接双击 `初始化配置.cmd` + `启动-太阳系.cmd`。

## 跑测试与检查

在仓库根目录执行（全部只用标准库 `unittest`，不需要 `pip install`）：

```bat
python -m unittest discover -s tests -v
python tools/check_version.py
node --check solar-system.js
```

- `tests/` 里每个用例都在临时目录里跑，不会碰你的 `planets.json`。
- `tools/check_version.py` 校验启动器 / 页面 / 示例配置 / 版本记录是否一致。
- CI（`.github/workflows/ci.yml`）在 windows-latest + Python 3.9 / 3.12 上跑同一套命令。
- 页面交互没有自动化用例的部分，按 `tests/web-smoke/手测清单.md` 手测。

## 代码风格

- 中文注释、中文界面文案（面向中文用户）；注释写「为什么」，不复述代码。
- Python：单文件 `launcher.py`，标准库优先；新增写接口必须：只接受 JSON、本机 only、写前校验 + 写前备份、错误响应带 `code` 与 `message`。
- 前端：`solar-system.js` 单文件 IIFE，原生 DOM；不引外链资源；新动画要照顾 `prefers-reduced-motion`。
- 安全口径见 [SECURITY.md](SECURITY.md)：不接受前端传入的任意路径；手机端默认只放行目录 / 文件 / 网页入口。
- 不要改各文件头部的 `SPDX-License-Identifier: MIT`。

## 提交与 PR

1. 小改动直接提 PR；较大的功能或行为变化，先在 Issue 里说一声，对齐做法再动手。
2. 提交信息写「改了什么、为什么」，**不把版本号写进标题**（版本号由维护者在发行时统一更新）。
3. 一个 PR 只做一件事；附带对应的测试或说明为什么不需要测试。
4. PR 描述里写清楚：改了什么 / 为什么 / 怎么验证（跑了哪些命令、手测了哪些步骤）。
5. 涉及界面的改动，附一张截图或说明受影响的页面状态。
6. 不要在 PR 里改 `历史版本/`、`评审和规划/` 这类只在维护者本地存在的目录。

## 报告问题

用 Issue 模板（Bug 报告 / 功能建议）。安全问题**不要**公开提 Issue，按 [SECURITY.md](SECURITY.md) 私下报告。

## 许可

提交贡献即表示同意以 [MIT](LICENSE) 许可发布。
