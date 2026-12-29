## 改了什么

（一两句话；不要写版本号）

## 为什么

（对应 Issue 或要解决的问题）

## 怎么验证

- [ ] `python -m unittest discover -s tests -v` 通过
- [ ] `python tools/check_version.py` 通过
- [ ] `node --check solar-system.js` 通过
- [ ] 界面改动：按 `tests/web-smoke/手测清单.md` 里受影响的条目手测过（写明哪几条）

## 自查

- [ ] 没提交 `planets.json` / `_backups/` / `presets/` / `tex/` / 统计文件等私有数据
- [ ] 没引入第三方依赖、外链资源或网络请求
- [ ] 写接口仍只收 JSON、本机 only、写前校验 + 写前备份
- [ ] 没改文件头的 `SPDX-License-Identifier: MIT`
- [ ] 新动画照顾了 `prefers-reduced-motion`；确认条用就地 `.confirm-box`，没加全屏遮罩
