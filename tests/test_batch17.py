# -*- coding: utf-8 -*-
"""批 17（R4-12…R4-17）前端止损与可访问性：静态断言。

批 17 只改前端（solar-system.js / .html / .css）+ 版本串，启动器后端行为不变；
本机没装 Playwright，浏览器表现按 tests/web-smoke/手测清单.md 手测，这里用
函数体 / 标签结构断言把「必须有的落点」与「不该再出现的写法」钉住。
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import ROOT, LauncherTestCase  # noqa: E402


def _js() -> str:
    return (ROOT / "solar-system.js").read_text(encoding="utf-8")


def _html() -> str:
    return (ROOT / "index.html").read_text(encoding="utf-8")


def _css() -> str:
    return (ROOT / "solar-system.css").read_text(encoding="utf-8")


def _fn_body(src: str, name: str) -> str:
    """按大括号配对截出 function <name>(...) { ... } 的整段（跳过字符串里的括号）。"""
    m = re.search(r"function\s+" + re.escape(name) + r"\s*\(", src)
    if not m:
        raise AssertionError("找不到函数：" + name)
    i = src.find("{", m.end())
    if i < 0:
        raise AssertionError("函数没有函数体：" + name)
    depth = 0
    quote = ""
    j = i
    n = len(src)
    while j < n:
        ch = src[j]
        if quote:
            if ch == "\\":
                j += 2
                continue
            if ch == quote:
                quote = ""
        else:
            if ch in ("'", '"', "`"):
                quote = ch
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return src[m.start():j + 1]
        j += 1
    raise AssertionError("函数体大括号不配对：" + name)


class VersionBumpTest(LauncherTestCase):
    def test_build_bumped_in_all_three_files(self) -> None:
        # 版本串随发行更新（v0.1.6 Build-261227.20）
        self.assertEqual(self.mod.APP_BUILD, "Build-261227.20")
        self.assertIn("Build-261227.20", self.mod.__doc__)
        js = _js()
        self.assertIn("var APP_BUILD = 'Build-261227.20';", js)
        html = _html()
        self.assertEqual(html.count("v0.1.6 Build-261227.20"), 2)
        self.assertNotIn("Build-261229.21", html)


class RequestNormalizationTest(LauncherTestCase):
    """R4-12：requestJson 统一信封；失败保留上一份数据并打「数据过期」。"""

    def test_request_json_returns_unified_envelope(self) -> None:
        body = _fn_body(_js(), "requestJson")
        for needle in ("ok: httpOk && bodyOk", "status: res.status", "offline: false", "parseError: false",
                       "data: data", "code: data.code", "offline: true", "parseError: true", "data: null"):
            self.assertIn(needle, body)
        self.assertIn("httpOk = res.status >= 200 && res.status < 300", body)
        self.assertIn("bodyOk = data.ok !== false", body)
        # 离线 / 超时也 resolve（不再 throw）：调用方按 offline 区分
        self.assertNotIn("throw err", body)

    def test_post_json_keeps_legacy_shape_and_rejects_only_offline(self) -> None:
        js = _js()
        post = _fn_body(js, "postJson")
        self.assertIn("if (env.offline) throw", post)
        self.assertIn("return unwrapJson(env)", post)
        get = _fn_body(js, "getJson")
        self.assertIn("if (env.offline) throw", get)
        self.assertIn("return unwrapJson(env)", get)
        self.assertIn("getJson('/api/state', 8000)", js)
        self.assertIn("getJson('/api/presets', 6000)", js)
        self.assertIn("getJson('/api/config/backups', 6000)", js)

    def test_refresh_failure_keeps_previous_state_and_marks_stale(self) -> None:
        js = _js()
        body = _fn_body(js, "refreshStatus")
        fail_at = body.index("if (!env.ok)")
        runtime_at = body.index("state.runtime = data.runtime")
        self.assertLess(fail_at, runtime_at, "失败分支必须在覆盖 runtime 之前返回")
        fail_block = body[fail_at:runtime_at]
        self.assertIn("state.statusStale = { at: Date.now(), reason: statusFailReason(env) }", fail_block)
        self.assertIn("return null", fail_block)
        self.assertNotIn("state.lastCheck", fail_block)
        self.assertNotIn("state.runtime =", fail_block)
        self.assertNotIn("state.jobs =", fail_block)
        self.assertNotIn("state.recent =", fail_block)
        # 成功：清掉过期标记，数据变了才更新 lastCheck
        self.assertIn("state.statusStale = null", body)
        self.assertIn("if (sig === state.lastStatusSig) { updateMeta(); return data; }", body)
        # 失败原因区分离线 / 解析 / HTTP / ok:false
        reason = _fn_body(js, "statusFailReason")
        for needle in ("env.offline", "env.parseError", "env.status", "env.message"):
            self.assertIn(needle, reason)

    def test_force_refresh_has_its_own_promise(self) -> None:
        js = _js()
        body = _fn_body(js, "refreshStatus")
        self.assertIn("if (state.refreshingForce) return state.refreshingForce;", body)
        self.assertIn("if (state.refreshingForce)", body)
        self.assertIn("refreshingForce: null", js)
        self.assertIn("state.refreshingForce = req", body)
        self.assertIn("state.refreshing = req", body)

    def test_stale_marker_uses_same_visible_wording(self) -> None:
        js = _js()
        meta = _fn_body(js, "updateMeta")
        self.assertIn("数据过期（", meta)
        self.assertIn("失败：", meta)
        self.assertIn("state.statusStale", meta)
        self.assertIn("metaEl.classList.toggle('is-stale', !!state.statusStale)", meta)
        self.assertIn(".panel-meta.is-stale", _css())
        self.assertIn('id="panel-meta"', _html())
        self.assertIn('aria-live="polite"', _html().split('id="panel-meta"')[1])


class EditDirtyTest(LauncherTestCase):
    """R4-13：编辑表单未保存修改保护（就地确认条，不加全屏遮罩）。"""

    def test_dirty_state_and_helpers_exist(self) -> None:
        js = _js()
        self.assertIn("editDirty: false", js)
        for fn in ("markEditDirty", "confirmLeaveEdit", "showLeaveConfirm", "closeLeaveConfirm"):
            self.assertIn("function " + fn, js)
        box = _fn_body(js, "showLeaveConfirm")
        self.assertIn("confirm-box edit-leave-confirm", box)
        self.assertIn("放弃修改并离开", box)
        self.assertIn("继续编辑", box)
        self.assertIn("state.leaveBox = box;", box)
        self.assertIn("stayBtn.focus();", box)

    def test_every_leave_path_goes_through_confirm(self) -> None:
        js = _js()
        close = _fn_body(js, "closeDrawer")
        self.assertIn("if (!force && state.editDirty)", close)
        self.assertIn("confirmLeaveEdit(function () { closeDrawer(true); })", close)
        mode = _fn_body(js, "setMode")
        self.assertIn("if (state.editDirty && !confirmLeaveEdit(function () { setMode(mode); })) return;", mode)
        opener = _fn_body(js, "openDrawer")
        self.assertIn("if (state.editDirty && !confirmLeaveEdit(function () { openDrawer(info); })) return;", opener)
        self.assertIn("addEventListener('beforeunload'", js)
        self.assertIn("if (!state.editDirty) return;", js)
        self.assertIn("ev.returnValue = '';", js)

    def test_form_inputs_and_satellite_ops_mark_dirty_and_save_clears(self) -> None:
        js = _js()
        edit = _fn_body(js, "renderEdit")
        self.assertIn("form.addEventListener('input'", edit)
        self.assertIn("form.addEventListener('change'", edit)
        self.assertGreaterEqual(edit.count("markEditDirty();"), 4)   # input / change / 卫星增删 / 贴图 / 清除
        save = _fn_body(js, "saveDraft")
        self.assertIn("state.editDirty = false;", save)
        esc = _fn_body(js, "initListeners")
        self.assertIn("if (state.leaveBox && state.leaveBox.parentNode)", esc)

    def test_no_fullscreen_mask_or_aria_modal(self) -> None:
        self.assertNotIn("aria-modal", _html())
        self.assertNotIn("aria-modal", _js())


class EscFocusTest(LauncherTestCase):
    """R4-14：Esc 层级、焦点回触发元素、背景快捷键隔离、黑洞确认 Esc、抽屉 aria。"""

    def test_esc_layer_order(self) -> None:
        js = _js()
        listeners = _fn_body(js, "initListeners")
        start = listeners.index("document.addEventListener('keydown'")
        block = listeners[start:]
        esc = block[block.index("if (ev.key === 'Escape')"):block.index("if (ev.ctrlKey || ev.metaKey || ev.altKey) return;")]
        keys = [
            "state.leaveBox && state.leaveBox.parentNode",
            "state.drag && state.drag.active",
            "state.exileBox",
            "state.dropBox",
            "morePanelEl && !morePanelEl.hidden",
            "if (state.drawer) { closeDrawer(); return; }",
            "if (state.selected) { clearSelection(); return; }",
            "if (!panelEl.hidden) setPanel(false);",
        ]
        pos = [esc.index(k) for k in keys]
        self.assertEqual(pos, sorted(pos), "Esc 层级顺序必须从确认条 → 抽屉 → 选中 → 列表面板")

    def test_drawer_focus_returns_to_trigger(self) -> None:
        js = _js()
        self.assertIn("drawerTrigger: null", js)
        opener = _fn_body(js, "openDrawer")
        self.assertIn("rememberDrawerTrigger();", opener)
        closer = _fn_body(js, "closeDrawer")
        self.assertIn("restoreDrawerFocus();", closer)
        trig = _fn_body(js, "rememberDrawerTrigger")
        self.assertIn("state.drawerTrigger = ae;", trig)
        self.assertIn("drawerEl.contains(ae)", trig)
        restore = _fn_body(js, "restoreDrawerFocus")
        self.assertIn("t.focus({ preventScroll: true })", restore)

    def test_clear_selection_clears_state_and_url_p(self) -> None:
        js = _js()
        body = _fn_body(js, "clearSelection")
        self.assertIn("state.selected = null;", body)
        self.assertIn("currentEl.hidden = true;", body)
        self.assertIn("history.replaceState(null, '', buildUrl({}))", body)

    def test_shortcut_isolation_in_drawer_and_role_button(self) -> None:
        js = _js()
        typing = _fn_body(js, "isTypingTarget")
        self.assertIn("if (isTextInputTarget(ev)) return true;", typing)
        self.assertIn("drawerEl && drawerEl.contains(t)", typing)
        self.assertIn('[role="button"]', typing)
        self.assertIn("button, a[href]", typing)
        text_in = _fn_body(js, "isTextInputTarget")
        self.assertIn("TEXTAREA", text_in)
        self.assertIn("isContentEditable", text_in)
        listeners = _fn_body(js, "initListeners")
        self.assertIn("if (isTypingTarget(ev)) return;", listeners)
        self.assertIn("if (isTextInputTarget(ev)) return;", listeners)
        pv = _fn_body(js, "pvOnKey")
        self.assertIn("if (isTextInputTarget(ev)) return;", pv)   # 星球视图里焦点在按钮上不拦方向键 / H / V

    def test_blackhole_confirm_esc_closes_confirm_first_and_restores_focus(self) -> None:
        js = _js()
        body = _fn_body(js, "bhOnKey")
        self.assertIn("querySelector('.confirm-box')", body)
        self.assertIn("box.remove();", body)
        self.assertIn("restoreBhConfirmFocus();", body)
        self.assertLess(body.index("restoreBhConfirmFocus();"), body.index("bhClose();"))
        empty = _fn_body(js, "bhEmptyConfirm")
        self.assertIn("state.bhConfirmFocus = bhEmptyBtn;", empty)
        purge = _fn_body(js, "bhPurgeConfirm")
        self.assertIn("state.bhConfirmFocus", purge)

    def test_drawer_aria_targets_existing_ids(self) -> None:
        html = _html()
        aside = re.search(r'<aside class="drawer" id="detail-panel"[^>]*>', html)
        self.assertIsNotNone(aside)
        tag = aside.group(0)
        self.assertIn('aria-labelledby="detail-title"', tag)
        self.assertIn('aria-describedby="detail-sub"', tag)
        self.assertNotIn("aria-modal", tag)
        self.assertIn('id="detail-title"', html)
        self.assertIn('id="detail-sub"', html)


class OrbitPauseTest(LauncherTestCase):
    """R4-15：悬停 / 聚焦暂停该行星系公转 + 「暂停公转」总开关 + reduced-motion 静止。"""

    def test_toggle_key_and_controls(self) -> None:
        js = _js()
        html = _html()
        self.assertIn("var ORBIT_PAUSE_KEY = 'solar.pause';", js)
        self.assertIn("orbitPaused: false", js)
        self.assertIn('id="chk-orbit-pause"', html)
        self.assertIn('id="more-orbit-pause"', html)
        self.assertIn("暂停公转", html)
        self.assertIn("ui-orbit-pause", js)
        boot = _fn_body(js, "boot")
        self.assertIn("window.localStorage.getItem(ORBIT_PAUSE_KEY) === '1'", boot)
        pause = _fn_body(js, "setOrbitPaused")
        self.assertIn("window.localStorage.setItem(ORBIT_PAUSE_KEY, on ? '1' : '0')", pause)
        self.assertIn("chkOrbitPause.checked = on;", pause)
        self.assertIn("moreOrbitPause.checked = on;", pause)

    def test_tick_skips_paused_planets_and_satellites(self) -> None:
        js = _js()
        tick = _fn_body(js, "tick")
        self.assertIn("state.orbitPaused || (state.hoverPauseOn && state.hoverPause.has(p.id))", tick)
        self.assertIn("if (!hold) {", tick)
        self.assertIn("s._dt = hold ? 0 : s.w * dt;", tick)
        build = _fn_body(js, "buildPlanet")
        self.assertIn("state.hoverPause.add(p.id)", build)
        self.assertIn("state.hoverPause.delete(p.id)", build)
        self.assertIn("group.addEventListener('focusin'", build)
        self.assertIn("group.addEventListener('focusout'", build)
        sky = _fn_body(js, "buildSky")
        self.assertIn("state.hoverPause.clear();", sky)

    def test_reduced_motion_stays_static(self) -> None:
        loop = _fn_body(_js(), "startLoop")
        reduced_at = loop.index("if (state.reduced)")
        ret_at = loop.index("return;", reduced_at)
        raf_at = loop.index("requestAnimationFrame(tick)")
        self.assertLess(ret_at, raf_at, "reduced-motion 下 startLoop 不再起 rAF（公转默认静止）")

    def test_planet_view_pauses_on_pointer_or_drag_or_global(self) -> None:
        js = _js()
        tick = _fn_body(js, "pvTick")
        self.assertIn("var holdSpin = (state.hoverPauseOn && pv.pointerOn) || !!pv.drag || state.orbitPaused;", tick)
        self.assertIn("&& !holdSpin", tick)
        self.assertGreaterEqual(tick.count("!holdSpin"), 2)
        opener = _fn_body(js, "pvOpen")
        self.assertIn("pointerOn: false", opener)
        listeners = _fn_body(js, "initListeners")
        self.assertIn("state.planetView.pointerOn = true", listeners)
        self.assertIn("state.planetView.pointerOn = false", listeners)


class TouchRemoteDecoupleTest(LauncherTestCase):
    """R4-16（Q9）：触屏与 remote 解耦 —— 黑洞 / 星球视图只卡 !state.remote。"""

    def test_bh_available_only_blocks_remote(self) -> None:
        body = _fn_body(_js(), "bhAvailable")
        self.assertNotIn("touchUi", body)
        self.assertIn("!state.remote", body)
        self.assertIn("!state.planetView", body)

    def test_bh_open_and_hash_restore_only_block_remote(self) -> None:
        js = _js()
        body = _fn_body(js, "bhOpen")
        self.assertIn("if (state.remote) return;", body)
        self.assertNotIn("touchUi", body)
        self.assertIn("if (location.hash === '#blackhole' && !state.remote && !state.planetView) bhOpen(true);", js)

    def test_remote_still_cannot_enter(self) -> None:
        js = _js()
        self.assertIn("return !!(bhDockEl && !state.remote && !state.planetView);", js)
        launch = _fn_body(js, "applyRemoteMode")
        self.assertIn("bhApplyAvailability();", launch)


class VisibleCountTest(LauncherTestCase):
    """R4-17：visibleCount 统一驱动计数 / 空状态 / aria-live；小操作局部改行不整页重建。"""

    def test_visible_count_helper_and_consumers(self) -> None:
        js = _js()
        helper = _fn_body(js, "countVisibleRows")
        self.assertIn("!ref.tr.hidden", helper)
        self.assertIn("state.visibleCount = countVisibleRows();", _fn_body(js, "updateRows"))
        filters = _fn_body(js, "applyFilters")
        self.assertIn("state.visibleCount = countVisibleRows();", filters)
        self.assertIn("var noneVisible = state.visibleCount === 0;", filters)
        self.assertIn("emptyEl.hidden = !noneVisible;", filters)
        self.assertIn("没有已点亮的中枢", filters)
        self.assertIn("还没有可见的中枢", filters)
        meta = _fn_body(js, "updateMeta")
        self.assertIn("' · 当前显示 ' + state.visibleCount", meta)
        self.assertNotIn("state.matchIds.size", meta)

    def test_set_flag_updates_row_locally_without_full_rebuild(self) -> None:
        js = _js()
        body = _fn_body(js, "setPlanetFlag")
        self.assertIn("refreshMgmtRow(pid);", body)
        lock_block = body[body.index("if (typeof patch.locked === 'boolean')"):body.index("refreshMgmtRow(pid);")]
        self.assertIn("p.locked = !!np.locked;", lock_block)
        self.assertNotIn("applyConfig(data.config)", lock_block, "锁定 / 解锁不应整页 applyConfig 重建")
        self.assertIn("applyConfig(data.config, { keepView: true })", body)
        settings = _fn_body(js, "renderSettings")
        self.assertIn("mgmt-flag-eye", settings)
        self.assertIn("mgmt-flag-lock", settings)
        self.assertIn("setPlanetFlag(p.id, { hidden: !cur.hidden })", settings)
        self.assertIn("setPlanetFlag(p.id, { locked: !cur.locked })", settings)
        self.assertNotIn("setPlanetFlag(p.id, { hidden: !p.hidden }, renderSettings)", settings)
        self.assertNotIn("setPlanetFlag(p.id, { locked: !p.locked }, renderSettings)", settings)
        self.assertIn("function refreshMgmtRow", js)
        self.assertIn("function applyMgmtRowState", js)

    def test_apply_config_keepview_preserves_zoom_and_pan(self) -> None:
        body = _fn_body(_js(), "applyConfig")
        self.assertIn("opts.keepView ?", body)
        self.assertIn("state.view.cx = keepView.cx;", body)
        self.assertIn("state.view.zoom = clamp(keepView.zoom, ZOOM_MIN, ZOOM_MAX);", body)


class HoverPauseChoiceTest(LauncherTestCase):
    """批 17 修补：悬停暂停公转改成设置里的可选项（默认关，主图与星球视图统一受控）。"""

    def test_default_off_and_key(self) -> None:
        js = _js()
        self.assertIn("var HOVER_PAUSE_KEY = 'solar.hoverpause';", js)
        self.assertIn("hoverPauseOn: false", js)
        boot = _fn_body(js, "boot")
        self.assertIn("window.localStorage.getItem(HOVER_PAUSE_KEY) === '1'", boot)
        setter = _fn_body(js, "setHoverPause")
        self.assertIn("window.localStorage.setItem(HOVER_PAUSE_KEY, on ? '1' : '0')", setter)
        self.assertIn("ui-hover-pause", setter)

    def test_main_map_and_planet_view_both_gated_by_switch(self) -> None:
        js = _js()
        tick = _fn_body(js, "tick")
        self.assertIn("state.orbitPaused || (state.hoverPauseOn && state.hoverPause.has(p.id))", tick)
        pv = _fn_body(js, "pvTick")
        self.assertIn("var holdSpin = (state.hoverPauseOn && pv.pointerOn) || !!pv.drag || state.orbitPaused;", pv)

    def test_settings_checkbox_row_exists(self) -> None:
        settings = _fn_body(_js(), "renderSettings")
        self.assertIn("hpChk.id = 'ui-hover-pause'", settings)
        self.assertIn("setHoverPause(hpChk.checked)", settings)
        self.assertIn("悬停暂停公转（默认关", settings)


class SatSizePatchTest(LauncherTestCase):
    """批 17 修补：子卫星默认 32px / 可调 12–64px；星球视图可逐颗单独调大小。"""

    def test_defaults_and_bounds(self) -> None:
        js = _js()
        self.assertIn("var PV_SAT_MIN = 12;", js)
        self.assertIn("var PV_SAT_MAX = 64;", js)
        self.assertIn("var PV_SAT_DEFAULT = 32;", js)
        self.assertIn("--pv-sat-dot: 32px;", _css())
        self.assertIn("默认 32 px，可调 ' + PV_SAT_MIN + '–' + PV_SAT_MAX + ' px", js)

    def test_old_default_16_migrates_to_32(self) -> None:
        boot = _fn_body(_js(), "boot")
        self.assertIn("loadSatSizes();", boot)
        self.assertIn("if (satSaved === 16)", boot)
        self.assertIn("state.satSize = PV_SAT_DEFAULT;", boot)

    def test_per_satellite_override_helpers(self) -> None:
        js = _js()
        self.assertIn("var SAT_SIZES_KEY = 'solar.satsizes';", js)
        self.assertIn("satSizes: {},", js)
        for fn in ("loadSatSizes", "saveSatSizes", "satSizeKey", "satSizeOf", "applySatDotStyle",
                   "setSatSizeOverride", "clearSatSizesForPlanet"):
            self.assertIn("function " + fn, js)
        over = _fn_body(js, "setSatSizeOverride")
        self.assertIn("state.satSizes[satSizeKey(pid, sid)] = n;", over)
        self.assertIn("applySatDotStyle(se.dot, pid, sid)", over)
        self.assertIn("pvSatPanelSync();", over)
        clr = _fn_body(js, "clearSatSizesForPlanet")
        self.assertIn("delete state.satSizes[k];", clr)
        self.assertIn("removeProperty('--pv-sat-dot')", clr)

    def test_planet_view_panel_and_markers(self) -> None:
        js = _js()
        html = _html()
        for needle in ('id="pv-sat-panel"', 'id="pv-sat-rows"', 'id="pv-sat-reset"'):
            self.assertIn(needle, html)
        res = _fn_body(js, "pvResBuild")
        self.assertIn("sizeChip.id = 'pv-sat-btn';", res)
        self.assertIn("dot.dataset.sat = sat.id;", res)
        self.assertIn("applySatDotStyle(dot, p.id, sat.id);", res)
        build = _fn_body(js, "pvSatPanelBuild")
        self.assertIn("'全部卫星 · 默认'", build)
        self.assertIn("setSatSizeOverride(p.id, sat.id, v)", build)
        self.assertIn("all.range.id = 'pv-sat-default'", build)
        toggle = _fn_body(js, "pvSatPanelToggle")
        self.assertIn("pvSatPanelBuild(p);", toggle)
        self.assertIn("e.btn.setAttribute('aria-expanded', 'true');", toggle)
        self.assertIn(".pv-res, .pv-sat-panel", js)
        pv_key = _fn_body(js, "pvOnKey")
        self.assertIn("if (satE.panel && !satE.panel.hidden) { pvSatPanelClose(true); return; }", pv_key)
        self.assertLess(pv_key.index("pvSatPanelClose(true)"), pv_key.index("pvClose();"))
        self.assertIn("if (state.planetView) pvSatPanelSync();", _fn_body(js, "setPvSatSize"))
        self.assertIn("pvSatPanelBuild(p);", _fn_body(js, "pvOpen"))
        self.assertIn("pvSatPanelClose(false);", _fn_body(js, "pvClose"))

    def test_panel_reset_button_bound(self) -> None:
        listeners = _fn_body(_js(), "initListeners")
        self.assertIn("$('pv-sat-reset')", listeners)
        self.assertIn("clearSatSizesForPlanet(state.planetView.id)", listeners)

    def test_panel_css_and_dot_override_var(self) -> None:
        css = _css()
        self.assertIn(".pv-sat-panel", css)
        self.assertIn(".pv-sat-panel[hidden] { display: none; }", css)
        self.assertIn(".pv-sat-row", css)
        self.assertIn("--pv-sat-dot", css)


if __name__ == "__main__":
    unittest.main()
