/* SPDX-License-Identifier: MIT */
(function () {
  'use strict';

  var NS = 'http://www.w3.org/2000/svg';
  var APP_VERSION = '0.1.3';
  var APP_BUILD = 'Build-261223.8';
  var VERSION_LABEL = 'v' + APP_VERSION + ' ' + APP_BUILD;
  var CX = 500;
  var CY = 500;
  var SPEED = 1.0;
  var TIER_LABEL = { major: '主行星', standard: '行星', draft: '未点亮' };
  var ENTRY_LABEL = { 'cmd+web': '服务', file: '文件', folder: '目录', cmd: '脚本', obsidian: 'Obsidian', unknown: '未核对' };
  var ENTRY_HINT = { 'cmd+web': '本地服务或网页', file: '本地入口页', folder: '目录', cmd: '脚本', obsidian: 'Obsidian 库（点开唤起 Obsidian）', unknown: '入口还没核对' };
  var STATUS_EVERY_MS = 15000;
  var POLL_FAST_MS = 1000;
  var WATCH_MAX_MS = 16000;
  var DEFAULT_COLOR = { major: '#ffd166', standard: '#7cc4ff', draft: '#6b7280' };
  var KUIPER_IN = 428;
  var KUIPER_OUT = 470;
  var KUIPER_R = (KUIPER_IN + KUIPER_OUT) / 2;
  var ORBIT_MIN_STEP = 10;
  var SAT_ORBIT_START = 12;
  var SAT_ORBIT_STEP = 6;
  var SAT_RING_MAX = 4;
  var MODE_HINT = { run: '点击星球直接打开', preview: '点击星球只预览，不启动', edit: '点击星球打开编辑面板' };
  var ZOOM_MIN = 0.5;
  var ZOOM_MAX = 2.5;
  var SUN_DBLCLICK_DELAY_MS = 180;
  var KUIPER_KEY = 'solar.kuiper';
  var TOOLBAR_KEY = 'solar.toolbar';
  var STAR_CELL = 500;            // 星空按 500×500 世界坐标分格：同格星点恒定，缩放/平移不重排
  var STAR_PER_CELL = 35;         // 每格星数（约 0.00014 颗/世界坐标平方，与原基视野密度一致）

  var fmtClock = new Intl.DateTimeFormat('zh-CN', { hour: '2-digit', minute: '2-digit' });

  var state = {
    cfg: null,
    runtime: {},
    jobs: {},
    recent: [],
    metrics: [],
    fixedR: new Map(),
    selected: null,
    gravity: false,
    kuiperOn: false,
    view: { zoom: 1, cx: CX, cy: CY },
    tool: 'select',
    toolbarOn: false,
    pan: null,
    panMoved: false,
    panEndAt: 0,
    fit: null,
    radialLines: [],
    starsTimer: 0,
    sunClickTimer: 0,
    reduced: false,
    planets: [],
    majors: [],
    byId: new Map(),
    rows: new Map(),
    orbits: new Map(),
    angles: new Map(),
    pos: new Map(),
    orbitR: new Map(),
    orbitOrder: new Map(),
    worldSpan: 1000,
    kuiperBand: { in: KUIPER_IN, out: KUIPER_OUT },
    tipFor: null,
    tipW: 0,
    tipH: 0,
    matchIds: null,
    searchQ: '',
    onlyLit: false,
    launcherOnline: null,
    lastStatusSig: '',
    lastCheck: 0,
    vb: { x: 0, y: 0, w: 1000, h: 1000 },
    scale: 1,
    labelFs: 13,
    watching: new Map(),
    pollTimer: 0,
    refreshing: null,
    resizeRaf: 0,
    mode: 'run',
    drawer: null,
    drawerStatusEl: null,
    draftSats: [],
    entryDraft: {}
  };

  var sky, stage, tip, toastEl, searchEl, rowsEl, metaEl, emptyEl, legendEl, paletteLegendEl, recentEl, panelEl, mainEl, btnList, btnRefresh, chkGravity, chkOnlyLit, machineLabel, currentEl, launcherEl, launcherTextEl;
  var verBannerEl, appVerEl;
  var zoomRangeEl, zoomValEl, chkKuiper, kuiperLabelEl;
  var toolBarEl, toolBtns = [];
  var drawerEl, drawerTitle, drawerSub, drawerBody, dockEl, dockHint, btnNewPlanet, btnNarrowView;
  var layers = {};

  function $(id) { return document.getElementById(id); }

  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }

  function svgEl(tag, attrs) {
    var el = document.createElementNS(NS, tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) { el.setAttribute(k, attrs[k]); });
    }
    return el;
  }

  function hashNum(id, mod) {
    var h = 2166136261;
    for (var i = 0; i < id.length; i++) {
      h ^= id.charCodeAt(i);
      h = Math.imul(h, 16777619) >>> 0;
    }
    return h % mod;
  }

  function hashAngle(id) {
    return hashNum(id, 360) / 180 * Math.PI;
  }

  /* 柯伊伯带：未点亮 / 没有入口 / 没有归属的星球放外圈带里，不再占主轨道 */
  function isKuiper(p) {
    return p.tier === 'draft' || !p.entry || !p.entry.type || p.entry.type === 'none';
  }

  /* 批 3：隐藏项只在「中枢设置」里可见，星图 / 列表 / 搜索 / 最近打开全部按可见名单过滤 */
  function visPlanets() {
    return state.planets.filter(function (p) { return !p.hidden; });
  }

  function orbitRadius(o) { return 60 + (Number(o) || 0) * 50; }
  function kuiperRadius(p) {
    var band = state.kuiperBand || { in: KUIPER_IN, out: KUIPER_OUT };
    return band.in + 3 + hashNum(p.id, 29);
  }
  function planetRadius(p) { return Math.max(5, (p.size || 1) * 11); }

  /* 轨道布局：按当前名单累计展开，相邻轨道最小间距 = 两颗行星半径 + ORBIT_MIN_STEP，
     保证任意时刻两颗行星不会重叠（orbit 字段只当排序权重） */
  function computeOrbitLayout() {
    var layout = new Map();
    var order = new Map();
    var list = visPlanets().filter(function (p) { return !isKuiper(p); }).slice().sort(function (a, b) {
      var ma = a.tier === 'major' ? 0 : 1;
      var mb = b.tier === 'major' ? 0 : 1;
      if (ma !== mb) return ma - mb;
      return (Number(a.orbit) || 0) - (Number(b.orbit) || 0);
    });
    var prevR = 0;
    var prevPr = 0;
    var maxR = 0;
    list.forEach(function (p, i) {
      var base = orbitRadius(p.orbit);
      var pr = planetRadius(p);
      var r = i === 0 ? Math.max(110, base) : Math.max(base, prevR + prevPr + pr + ORBIT_MIN_STEP);
      /* F8a 锁定：半径固定在锁定时的位置，新增行星不把它往外挤；只有前方避不开重叠才让位 */
      if (p.locked && state.fixedR.has(p.id)) {
        r = Math.max(state.fixedR.get(p.id), prevR + prevPr + pr + ORBIT_MIN_STEP);
        state.fixedR.set(p.id, r);
      } else if (p.locked) {
        state.fixedR.set(p.id, r);
      }
      layout.set(p.id, r);
      order.set(p.id, i);
      prevR = r;
      prevPr = pr;
      maxR = r;
    });
    state.orbitR = layout;
    state.orbitOrder = order;
    /* 柯伊伯带随主轨道外沿外扩，整个坐标系跟着放大后自适应视野 */
    var kin = Math.max(KUIPER_IN, maxR + 42);
    var kout = kin + (KUIPER_OUT - KUIPER_IN);
    state.kuiperBand = { in: kin, out: kout };
    state.worldSpan = Math.max(1000, Math.ceil((2 * (kout + 30)) / 50) * 50);
  }

  /* 外观：主色/大小/轨道是旧字段，look 是新增的可选外观（光晕 / 纹理 / 行星环 / 次色） */
  function lookOf(p) {
    var l = p.look || {};
    var glow = typeof l.glow === 'number' ? l.glow : 0.3;
    return {
      glow: clamp(glow, 0, 1),
      pattern: l.pattern || 'plain',
      ring: !!l.ring,
      color2: l.color2 || ''
    };
  }

  function appendLookStroke(parent, p, pr, lk, c2) {
    if (!lk.ring) return;
    parent.appendChild(svgEl('ellipse', {
      'class': 'planet-ring',
      cx: 0,
      cy: 0,
      rx: (pr * 1.9).toFixed(1),
      ry: (pr * 0.52).toFixed(1),
      fill: 'none',
      stroke: c2 || planetColor(p),
      'stroke-width': Math.max(1.4, pr * 0.2).toFixed(1),
      opacity: '.62',
      transform: 'rotate(-18)'
    }));
  }

  function appendLookPattern(parent, p, pr, lk) {
    var c2 = lk.color2 || '#ffffff';
    var i;
    if (lk.pattern === 'bands') {
      for (i = 0; i < 3; i++) {
        var y = [-pr * 0.68, -pr * 0.16, pr * 0.38][i];
        var h = [pr * 0.26, pr * 0.34, pr * 0.2][i];
        parent.appendChild(svgEl('rect', {
          x: (-pr * 1.3).toFixed(1),
          y: y.toFixed(1),
          width: (pr * 2.6).toFixed(1),
          height: h.toFixed(1),
          fill: c2,
          opacity: '.45',
          transform: 'rotate(-14)'
        }));
      }
    } else if (lk.pattern === 'spots') {
      var spots = [
        [-0.32, -0.3, 0.3],
        [0.28, 0.12, 0.24],
        [0.05, 0.52, 0.16],
        [-0.42, 0.42, 0.14]
      ];
      spots.forEach(function (s) {
        parent.appendChild(svgEl('circle', {
          cx: (pr * s[0]).toFixed(1),
          cy: (pr * s[1]).toFixed(1),
          r: (pr * s[2]).toFixed(1),
          fill: c2,
          opacity: '.42'
        }));
      });
    }
  }

  function planetColor(p) {
    if (p.color) return p.color;
    var tiers = (state.cfg && state.cfg.tiers) || {};
    if (tiers[p.tier] && tiers[p.tier].color) return tiers[p.tier].color;
    return DEFAULT_COLOR[p.tier] || DEFAULT_COLOR.standard;
  }

  /* ---------- 状态语义：状态只有 在线 / 离线 / 未点亮 / 未知（启动中是过程态） ---------- */

  function statusOf(p, rt, job) {
    if (job && job.state === 'starting') return { text: '启动中', kind: 'busy', hint: '正在拉起服务，稍候' };
    if (!p.entry || p.tier === 'draft') return { text: '未点亮', kind: 'draft', hint: '空目录或尚未启用' };
    var e = p.entry;
    if (e.type === 'unknown') return { text: '未知', kind: 'unknown', hint: '入口还没核对，先在 planets.json 里补齐' };
    if (rt && rt.exists === false) return { text: '离线', kind: 'down', hint: '配置路径不存在' };
    if (e.url) {
      if (rt && rt.up === true) return { text: '在线', kind: 'up', hint: '服务在运行' };
      if (rt && rt.up === false) return { text: '离线', kind: 'down', hint: '服务没在运行，点击会尝试拉起' };
      return { text: '未知', kind: 'unknown', hint: '服务状态未知' };
    }
    if (rt && rt.exists === true) return { text: '在线', kind: 'up', hint: '本地入口，路径存在' };
    return { text: '未知', kind: 'unknown', hint: '拿不到路径状态' };
  }

  function badgeClass(kind) {
    if (kind === 'up') return 'badge-up';
    if (kind === 'down') return 'badge-down';
    if (kind === 'busy') return 'badge-busy';
    if (kind === 'draft') return 'badge-draft';
    return 'badge-na';
  }

  function entryTypeOf(p) {
    var e = p.entry;
    if (!e || !e.type) return null;
    return { label: ENTRY_LABEL[e.type] || e.type, hint: ENTRY_HINT[e.type] || e.type };
  }

  /* ---------- 视野与缩放 ---------- */

  /* 星点按世界坐标分格生成：同一格的种子只取格子坐标，换视野/缩放/平移只换「画哪些格子」，
     不会重新随机，也不会只覆盖固定一块；视野外扩半格做缓冲，拖动补格不突兀 */
  function starSeed(ci, cj) {
    var h = (Math.imul(ci, 374761393) + Math.imul(cj, 668265263) + 20261221) | 0;
    h = Math.imul(h ^ (h >>> 13), 1274126177);
    return (h ^ (h >>> 16)) >>> 0;
  }

  function rebuildStars() {
    if (!layers.stars) return;
    layers.stars.textContent = '';
    var vb = state.vb;
    var pad = STAR_CELL / 2;
    var i0 = Math.floor((vb.x - pad) / STAR_CELL);
    var i1 = Math.floor((vb.x + vb.w + pad) / STAR_CELL);
    var j0 = Math.floor((vb.y - pad) / STAR_CELL);
    var j1 = Math.floor((vb.y + vb.h + pad) / STAR_CELL);
    for (var ci = i0; ci <= i1; ci++) {
      for (var cj = j0; cj <= j1; cj++) {
        var seed = starSeed(ci, cj) || 20261221;
        var ox = ci * STAR_CELL;
        var oy = cj * STAR_CELL;
        for (var k = 0; k < STAR_PER_CELL; k++) {
          seed = (Math.imul(seed, 1103515245) + 12345) & 0x7fffffff;
          var px = ox + (seed / 0x7fffffff) * STAR_CELL;
          seed = (Math.imul(seed, 1103515245) + 12345) & 0x7fffffff;
          var py = oy + (seed / 0x7fffffff) * STAR_CELL;
          seed = (Math.imul(seed, 1103515245) + 12345) & 0x7fffffff;
          var rr = 0.35 + (seed / 0x7fffffff) * 1.0;
          seed = (Math.imul(seed, 1103515245) + 12345) & 0x7fffffff;
          var op = 0.18 + (seed / 0x7fffffff) * 0.55;
          layers.stars.appendChild(svgEl('circle', {
            'class': 'star',
            cx: px.toFixed(1),
            cy: py.toFixed(1),
            r: rr.toFixed(2),
            opacity: op.toFixed(2)
          }));
        }
      }
    }
  }

  /* 按当前 zoom / 中心点把 viewBox、字号、热区一起算出来并重绘 */
  function applyView() {
    if (!state.fit) return;
    var z = clamp(state.view.zoom || 1, ZOOM_MIN, ZOOM_MAX);
    state.view.zoom = z;
    var vw = state.fit.w / z;
    var vh = state.fit.h / z;
    state.vb = { x: state.view.cx - vw / 2, y: state.view.cy - vh / 2, w: vw, h: vh };
    var rect = stage.getBoundingClientRect();
    var w = Math.max(1, rect.width);
    state.scale = w / vw;
    sky.setAttribute('viewBox', state.vb.x.toFixed(1) + ' ' + state.vb.y.toFixed(1) + ' ' + state.vb.w.toFixed(1) + ' ' + state.vb.h.toFixed(1));
    state.labelFs = clamp(11 / state.scale, 11, 26);
    sky.style.setProperty('--label-fs', state.labelFs.toFixed(1) + 'px');
    sky.style.setProperty('--sun-fs', clamp(12 / state.scale, 12, 26).toFixed(1) + 'px');

    var hitR = clamp(24 / state.scale, 24, 44);
    var satHitR = clamp(10 / state.scale, 9, 16);
    state.planets.forEach(function (p) {
      var a = state.angles.get(p.id);
      if (!a) return;
      a.hit.setAttribute('r', hitR.toFixed(1));
      a.sats.forEach(function (s) { s.hit.setAttribute('r', satHitR.toFixed(1)); });
    });
    if (zoomRangeEl) zoomRangeEl.value = String(Math.round(z * 100));
    if (zoomValEl) zoomValEl.textContent = Math.round(z * 100) + '%';
    draw();
  }

  /* 星空随视野密度重建：缩放过程中 debounce 150ms，避免每帧造星 */
  function scheduleStars() {
    clearTimeout(state.starsTimer);
    state.starsTimer = setTimeout(rebuildStars, 150);
  }

  /* 全图 fit：算出 zoom=1 时的基准视野；中心点回到世界中心 */
  function fitViewBox() {
    var rect = stage.getBoundingClientRect();
    var w = Math.max(1, rect.width);
    var h = Math.max(1, rect.height);
    var ratio = w / h;
    var world = state.worldSpan || 1000;
    state.fit = { w: ratio >= 1 ? world * ratio : world, h: ratio >= 1 ? world : world / ratio };
    state.view.cx = CX;
    state.view.cy = CY;
    applyView();
    scheduleStars();
  }

  /* 以指针所在世界坐标为锚缩放（0.5×–2.5×） */
  function setZoom(z, clientX, clientY) {
    var rect = sky.getBoundingClientRect();
    if (typeof clientX !== 'number') {
      clientX = rect.left + rect.width / 2;
      clientY = rect.top + rect.height / 2;
    }
    var oldZ = state.view.zoom || 1;
    var vb = state.vb;
    var fx = (clientX - rect.left) / Math.max(1, rect.width);
    var fy = (clientY - rect.top) / Math.max(1, rect.height);
    var wx = vb.x + fx * vb.w;
    var wy = vb.y + fy * vb.h;
    var nz = clamp(z, ZOOM_MIN, ZOOM_MAX);
    state.view.cx = wx - (wx - state.view.cx) * (oldZ / nz);
    state.view.cy = wy - (wy - state.view.cy) * (oldZ / nz);
    state.view.zoom = nz;
    applyView();
    scheduleStars();
  }

  function resetView() {
    state.view.zoom = 1;
    state.view.cx = CX;
    state.view.cy = CY;
    applyView();
    scheduleStars();
  }

  /* ---------- 2026-12-23 增补：视图工具（选取 V / 手形 H）+ 中键拖动平移 ---------- */

  /* 工具栏、缩放刻度等界面控件上的指针事件不当作画布操作 */
  function isChromeTarget(ev) {
    return !!(ev.target && ev.target.closest && ev.target.closest('.zoom-ctl, .tool-bar'));
  }

  function setTool(t, silent) {
    if (t !== 'select' && t !== 'hand') return;
    var same = state.tool === t;
    state.tool = t;
    if (stage) {
      stage.classList.toggle('tool-hand', t === 'hand');
    }
    toolBtns.forEach(function (b) {
      var on = b.getAttribute('data-tool') === t;
      b.classList.toggle('is-active', on);
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
    if (silent || same) return;      // 已是该工具（连按 H / V）不再重复弹提示
    if (t === 'select') toast('选取工具（V）：点星球、列表照常操作', 1800);
    else toast('手形工具（H）：按住左键拖动平移画布；按 V 回到选取', 2400);
  }

  function setToolbar(on) {
    state.toolbarOn = !!on;
    if (toolBarEl) toolBarEl.hidden = !state.toolbarOn;
    try { window.localStorage.setItem(TOOLBAR_KEY, state.toolbarOn ? '1' : '0'); } catch (e) { /* 隐私模式忽略 */ }
  }

  function onStagePointerDown(ev) {
    if (isChromeTarget(ev)) return;
    var middle = ev.button === 1;
    var handLeft = ev.button === 0 && state.tool === 'hand';
    if (!middle && !handLeft) return;
    ev.preventDefault();
    state.pan = {
      id: ev.pointerId, button: ev.button,
      startX: ev.clientX, startY: ev.clientY,
      lastX: ev.clientX, lastY: ev.clientY,
      moved: false
    };
    state.panMoved = false;
    stage.classList.add('is-panning');
    hideTip();
    try { stage.setPointerCapture(ev.pointerId); } catch (e) { /* 忽略 */ }
  }

  function onStagePanMove(ev) {
    var pan = state.pan;
    if (!pan || ev.pointerId !== pan.id) return;
    var dx = ev.clientX - pan.lastX;
    var dy = ev.clientY - pan.lastY;
    if (!pan.moved && Math.abs(ev.clientX - pan.startX) + Math.abs(ev.clientY - pan.startY) > 4) pan.moved = true;
    pan.lastX = ev.clientX;
    pan.lastY = ev.clientY;
    if (!pan.moved) return;
    var rect = stage.getBoundingClientRect();
    var kx = state.vb.w / Math.max(1, rect.width);
    var ky = state.vb.h / Math.max(1, rect.height);
    state.view.cx -= dx * kx;
    state.view.cy -= dy * ky;
    state.panMoved = true;
    applyView();
    scheduleStars();                 // 视野变了：按新可见范围补格子（分格生成，位置不变）
  }

  function onStagePanEnd(ev) {
    var pan = state.pan;
    if (!pan || ev.pointerId !== pan.id) return;
    state.pan = null;
    stage.classList.remove('is-panning');
    try { stage.releasePointerCapture(ev.pointerId); } catch (e) { /* 忽略 */ }
    if (pan.moved) state.panEndAt = Date.now();
  }

  /* 手形工具下，点击星图不应触发星球打开（捕获阶段拦下） */
  function onStageClickCapture(ev) {
    if (isChromeTarget(ev)) return;
    if (Date.now() - state.panEndAt < 300) {
      ev.stopPropagation(); ev.preventDefault();
      return;
    }
    if (state.tool === 'hand') { ev.stopPropagation(); ev.preventDefault(); }
  }

  function onStageDblClickCapture(ev) {
    if (isChromeTarget(ev)) return;
    if (state.tool !== 'select' || Date.now() - state.panEndAt < 300) {
      ev.stopPropagation(); ev.preventDefault();
    }
  }

  /* ---------- 构建地图 ---------- */

  function buildSky() {
    sky.innerHTML = '';
    state.orbits.clear();
    state.angles.clear();
    state.pos.clear();
    state.radialLines = [];
    layers = {};

    var defs = svgEl('defs');
    var grad = svgEl('radialGradient', { id: 'sunGrad', cx: '50%', cy: '50%', r: '50%' });
    grad.appendChild(svgEl('stop', { offset: '0%', 'stop-color': '#fff6cc' }));
    grad.appendChild(svgEl('stop', { offset: '45%', 'stop-color': '#ffd166' }));
    grad.appendChild(svgEl('stop', { offset: '78%', 'stop-color': '#f59e0b' }));
    grad.appendChild(svgEl('stop', { offset: '100%', 'stop-color': '#f59e0b', 'stop-opacity': '0' }));
    defs.appendChild(grad);
    sky.appendChild(defs);
    layers.defs = defs;

    layers.stars = svgEl('g', { 'class': 'stars' });
    layers.kuiper = svgEl('g', { 'class': 'kuiper-layer', 'aria-hidden': 'true' });
    layers.orbits = svgEl('g', { 'class': 'orbit-layer' });
    layers.gravity = svgEl('g', { 'class': 'gravity-layer', style: 'display:none' });
    layers.sun = svgEl('g', { 'class': 'sun-layer' });
    layers.planets = svgEl('g', { 'class': 'planet-layer' });
    sky.appendChild(layers.stars);
    sky.appendChild(layers.kuiper);
    sky.appendChild(layers.orbits);
    sky.appendChild(layers.gravity);
    sky.appendChild(layers.sun);
    sky.appendChild(layers.planets);

    if (state.kuiperOn) buildKuiperBelt(layers.kuiper);

    // 太阳：点击打开中枢设置（管理行星的地点）
    var sunCfg = state.cfg.sun || {};
    var sunTitle = svgEl('title');
    var sunDblHint = (sunCfg.dblclick && sunCfg.dblclick.type && sunCfg.dblclick.type !== 'none')
      ? (sunCfg.dblclick.vault ? ' · 双击＝文档库（' + sunCfg.dblclick.vault + '）' : ' · 双击＝打开文档库')
      : '';
    sunTitle.textContent = (sunCfg.label || '中枢设置') + '：' + (sunCfg.note || '单击＝中枢设置') + sunDblHint;
    layers.sun.appendChild(sunTitle);
    layers.sun.appendChild(svgEl('circle', { 'class': 'sun-core', cx: CX, cy: CY, r: 46 }));
    layers.sun.appendChild(svgEl('circle', { cx: CX, cy: CY, r: 28, fill: '#ffe9a8', opacity: '.85' }));
    var sunLabel = sunCfg.label || '中枢设置';
    var sunText = svgEl('text', { 'class': 'sun-label', x: CX, y: CY + 70 });
    sunText.textContent = sunLabel;
    layers.sun.appendChild(sunText);
    // 热区放最上层，保证点太阳任何位置都能打开中枢设置
    var sunHit = svgEl('circle', {
      'class': 'sun-hit',
      cx: CX,
      cy: CY,
      r: 58,
      tabindex: '0',
      role: 'button',
      'aria-label': sunLabel + '：管理行星、新建与删除星球'
    });
    // 单击＝中枢设置（延迟 180ms 判定，避免双击先闪开设置）；双击＝文档库（sun.dblclick）；回车＝直接开设置
    var sunDbl = (sunCfg.dblclick && sunCfg.dblclick.type && sunCfg.dblclick.type !== 'none') ? sunCfg.dblclick : null;
    sunHit.addEventListener('click', function () {
      if (!sunDbl) { openSettings(); return; }
      if (state.sunClickTimer) clearTimeout(state.sunClickTimer);
      state.sunClickTimer = setTimeout(function () {
        state.sunClickTimer = 0;
        openSettings();
      }, SUN_DBLCLICK_DELAY_MS);
    });
    sunHit.addEventListener('dblclick', function () {
      if (!sunDbl) return;
      if (state.sunClickTimer) { clearTimeout(state.sunClickTimer); state.sunClickTimer = 0; }
      openSunDblclick();
    });
    sunHit.addEventListener('keydown', function (ev) {
      if (ev.key === 'Enter' || ev.key === ' ' || ev.key === 'Spacebar') {
        ev.preventDefault();
        openSettings();
      }
    });
    layers.sun.appendChild(sunHit);

    // 轨道：主轨道只画已点亮 / 已归属的行星；柯伊伯带里的星球不画主轨道
    var sorted = visPlanets().slice().sort(function (a, b) { return (b.orbit || 0) - (a.orbit || 0); });
    sorted.forEach(function (p) {
      if (isKuiper(p)) return;
      var r = state.orbitR.get(p.id) || orbitRadius(p.orbit);
      var orbit = svgEl('circle', { 'class': 'orbit tier-' + p.tier, cx: CX, cy: CY, r: r.toFixed(1) });
      layers.orbits.appendChild(orbit);
      state.orbits.set(p.id, orbit);
    });
    sorted.forEach(function (p) {
      if (isKuiper(p) && !state.kuiperOn) return;
      layers.planets.appendChild(buildPlanet(p));
    });

    // 引力线（默认关闭）：太阳→行星的径向淡线；卫星轨道环即行星→卫星的引力。
    // 旧的行星↔行星候选线（gravities）已弃用：字段保留读入，但不再绘制。
    sorted.forEach(function (p) {
      if (!state.angles.get(p.id)) return;
      var line = svgEl('line', { 'class': 'gravity-radial', x1: CX, y1: CY, x2: CX, y2: CY });
      layers.gravity.appendChild(line);
      state.radialLines.push({ el: line, id: p.id });
    });
  }

  function buildKuiperBelt(layer) {
    var band = state.kuiperBand || { in: KUIPER_IN, out: KUIPER_OUT };
    var kIn = band.in;
    var kOut = band.out;
    var kR = (kIn + kOut) / 2;
    layer.appendChild(svgEl('circle', {
      'class': 'kuiper-band',
      cx: CX,
      cy: CY,
      r: kR.toFixed(1),
      'stroke-width': (kOut - kIn).toFixed(1)
    }));
    layer.appendChild(svgEl('circle', { 'class': 'kuiper-edge', cx: CX, cy: CY, r: kIn.toFixed(1) }));
    layer.appendChild(svgEl('circle', { 'class': 'kuiper-edge', cx: CX, cy: CY, r: kOut.toFixed(1) }));
    var seed = 20261222;
    function rnd() {
      seed = (Math.imul(seed, 1103515245) + 12345) & 0x7fffffff;
      return seed / 0x7fffffff;
    }
    for (var i = 0; i < 190; i++) {
      var a = rnd() * Math.PI * 2;
      var r = kIn + 3 + rnd() * (kOut - kIn - 6);
      layer.appendChild(svgEl('circle', {
        'class': 'kuiper-dot',
        cx: (CX + r * Math.cos(a)).toFixed(1),
        cy: (CY + r * Math.sin(a)).toFixed(1),
        r: (0.5 + rnd() * 1.1).toFixed(2),
        opacity: (0.18 + rnd() * 0.45).toFixed(2)
      }));
    }
    var label = svgEl('text', { 'class': 'kuiper-label', x: CX, y: (CY - kR + 4).toFixed(1) });
    label.textContent = '柯伊伯带';
    layer.appendChild(label);
  }

  function buildPlanet(p) {
    var pr = planetRadius(p);
    var lk = lookOf(p);
    var kuiper = isKuiper(p);
    var group = svgEl('g', {
      'class': 'planet tier-' + p.tier + (kuiper ? ' in-kuiper' : ''),
      'data-id': p.id,
      tabindex: '0',
      role: 'button',
      'aria-label': p.name + '，' + (TIER_LABEL[p.tier] || p.tier)
    });

    // 卫星：独立热区，可悬停看名字、可点击打开
    var sats = p.satellites || [];
    var satEls = [];
    sats.forEach(function (s, idx) {
      var sr = pr + SAT_ORBIT_START + idx * SAT_ORBIT_STEP;
      if (idx < SAT_RING_MAX) {
        group.appendChild(svgEl('circle', { 'class': 'sat-orbit', cx: 0, cy: 0, r: sr.toFixed(1) }));
      }
      var node = svgEl('g', {
        'class': 'sat-node',
        'data-sat': s.id,
        tabindex: '0',
        role: 'button',
        'aria-label': '打开卫星：' + (s.name || s.id)
      });
      var hit = svgEl('circle', { 'class': 'sat-hit', r: 9 });
      var dot = svgEl('circle', { 'class': 'sat', r: 1.8 });
      node.appendChild(hit);
      node.appendChild(dot);
      hit.addEventListener('click', function (ev) {
        ev.stopPropagation();
        onSatelliteClick(p.id, s);
      });
      node.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter' || ev.key === ' ' || ev.key === 'Spacebar') {
          ev.preventDefault();
          ev.stopPropagation();
          onSatelliteClick(p.id, s);
        }
      });
      hit.addEventListener('pointerenter', function (ev) {
        node.classList.add('is-hot');
        showSatTip(p.id, s, ev.clientX, ev.clientY);
      });
      hit.addEventListener('pointerleave', function () {
        node.classList.remove('is-hot');
        if (state.tipFor === 'sat:' + s.id) hideTip();
      });
      hit.addEventListener('pointermove', function (ev) {
        if (state.tipFor === 'sat:' + s.id) placeTip(ev.clientX, ev.clientY);
      });
      group.appendChild(node);
      satEls.push({ node: node, hit: hit, r: sr, theta: (idx * 2.1 + 0.6), w: (0.9 / (1 + idx * 0.25)) });
    });

    // 行星环画在球体背后
    appendLookStroke(group, p, pr, lk, lk.color2);

    var core = svgEl('g', { 'class': 'core' });
    var hit = svgEl('circle', { 'class': 'hit', r: 24 });
    var ring = svgEl('circle', { 'class': 'ring', r: (pr + 6).toFixed(1) });
    var halo = svgEl('circle', { 'class': 'halo', r: (pr + 11).toFixed(1) });
    var glow = svgEl('circle', {
      'class': 'planet-glow',
      r: (pr * (1.35 + lk.glow * 0.9)).toFixed(1),
      fill: planetColor(p),
      opacity: (0.05 + lk.glow * 0.22).toFixed(2)
    });
    core.appendChild(hit);
    core.appendChild(glow);
    core.appendChild(halo);
    core.appendChild(ring);

    // 外观：主色 + 可选纹理（条纹 / 斑点）+ 行星环，纹理裁在圆内
    var clipId = 'pc-' + p.id;
    var clip = svgEl('clipPath', { id: clipId });
    clip.appendChild(svgEl('circle', { r: pr.toFixed(1) }));
    if (layers.defs) layers.defs.appendChild(clip);
    var bodyG = svgEl('g', { 'class': 'body-art', 'clip-path': 'url(#' + clipId + ')' });
    bodyG.appendChild(svgEl('circle', { 'class': 'body', r: pr.toFixed(1), fill: planetColor(p) }));
    appendLookPattern(bodyG, p, pr, lk);
    core.appendChild(bodyG);

    // 自转标记（有纹理时弱化，避免盖住条纹 / 斑点）
    var spin = svgEl('g', { 'class': 'spin' });
    spin.style.setProperty('--spin', (9 + ((p.orbit || 1) * 2.2)).toFixed(1) + 's');
    if (lk.pattern === 'plain') {
      spin.appendChild(svgEl('circle', { cx: (pr * 0.42).toFixed(1), cy: (-pr * 0.12).toFixed(1), r: (pr * 0.24).toFixed(1), fill: '#ffffff', opacity: '.42' }));
      spin.appendChild(svgEl('circle', { cx: (-pr * 0.42).toFixed(1), cy: (pr * 0.25).toFixed(1), r: (pr * 0.16).toFixed(1), fill: '#000000', opacity: '.26' }));
    }
    core.appendChild(spin);

    // 状态角标：圆形=在线，方形=离线，虚线小圆=未知（形状不单靠颜色）
    var badgeB = p.tier === 'draft' ? 4.4 : 6;
    var badgeCx = pr * 0.8;
    var badgeCy = -pr * 0.8;
    var badgeEl = svgEl('rect', {
      'class': 'badge badge-na',
      x: (badgeCx - badgeB / 2).toFixed(1),
      y: (badgeCy - badgeB / 2).toFixed(1),
      width: badgeB.toFixed(1),
      height: badgeB.toFixed(1),
      rx: (badgeB / 2).toFixed(1)
    });
    core.appendChild(badgeEl);

    group.appendChild(core);

    var label = svgEl('text', { 'class': 'label', x: 0, y: (-pr - 10).toFixed(1), 'text-anchor': 'middle' });
    label.textContent = p.name;
    group.appendChild(label);

    var orbit = state.orbits.get(p.id);

    group.addEventListener('click', function () { onPlanetClick(p.id); });
    group.addEventListener('keydown', function (ev) {
      if (ev.key === 'Enter' || ev.key === ' ' || ev.key === 'Spacebar') {
        ev.preventDefault();
        onPlanetClick(p.id);
      }
    });
    group.addEventListener('pointerenter', function (ev) {
      if (orbit) orbit.classList.add('is-hover');
      showTip(p.id, ev.clientX, ev.clientY);
    });
    group.addEventListener('pointerleave', function () {
      if (orbit) orbit.classList.remove('is-hover');
      if (state.tipFor === p.id) hideTip();
    });
    group.addEventListener('pointermove', function (ev) {
      if (state.tipFor === p.id) placeTip(ev.clientX, ev.clientY);
    });
    group.addEventListener('focus', function () {
      var rect = group.getBoundingClientRect();
      if (orbit) orbit.classList.add('is-hover');
      showTip(p.id, rect.left + rect.width / 2, rect.top + rect.height / 2);
    });
    group.addEventListener('blur', function () {
      if (orbit) orbit.classList.remove('is-hover');
      if (state.tipFor === p.id) hideTip();
    });

    var orbitIdx = state.orbitOrder && state.orbitOrder.has(p.id) ? state.orbitOrder.get(p.id) : 0;
    var theta0 = kuiper ? hashAngle(p.id) : (hashAngle(p.id) + orbitIdx * 0.618) % (Math.PI * 2);
    state.angles.set(p.id, {
      group: group,
      label: label,
      orbit: orbit,
      hit: hit,
      halo: halo,
      ring: ring,
      badge: { el: badgeEl, b: badgeB, cx: badgeCx, cy: badgeCy },
      theta: theta0,
      w: kuiper ? 0.012 : 0.16 / Math.pow(p.orbit, 1.35),
      kuiper: kuiper,
      R: kuiper ? kuiperRadius(p) : (state.orbitR.get(p.id) || orbitRadius(p.orbit)),
      pr: pr,
      sats: satEls
    });

    return group;
  }

  /* ---------- 动画与绘制 ---------- */

  function preferredLabel(p, a, x, y) {
    var dirX = Math.cos(a.theta);
    var dirY = Math.sin(a.theta);
    var gap = a.pr + 11;
    var fs = state.labelFs;
    var vb = state.vb;
    var anchor, lx, ly;
    var estW = p.name.length * fs;

    if (Math.abs(dirX) >= 0.5) {
      anchor = dirX > 0 ? 'start' : 'end';
      lx = dirX > 0 ? gap : -gap;
      ly = -a.pr * 0.25;
      if (dirX > 0 && x + gap + estW > vb.x + vb.w - 8) { anchor = 'end'; lx = -gap; }
      else if (dirX < 0 && x - gap - estW < vb.x + 8) { anchor = 'start'; lx = gap; }
    } else {
      anchor = 'middle';
      lx = 0;
      ly = dirY >= 0 ? gap + fs * 0.7 : -(gap + fs * 0.7);
      if (dirY >= 0 && y + Math.abs(ly) + fs > vb.y + vb.h - 8) ly = -(gap + fs * 0.7);
      else if (dirY < 0 && y - Math.abs(ly) - fs < vb.y + 8) ly = gap + fs * 0.7;
    }
    return { anchor: anchor, lx: lx, ly: ly };
  }

  function labelBox(name, pos, fs) {
    var w = Math.max(fs, name.length * fs * 0.96);
    var h = fs * 1.12;
    var left = pos.lx;
    if (pos.anchor === 'middle') left = pos.lx - w / 2;
    else if (pos.anchor === 'end') left = pos.lx - w;
    return { x: left, y: pos.ly - h / 2, w: w, h: h };
  }

  function boxesOverlap(a, b, gap) {
    return a.x < b.x + b.w + gap && b.x < a.x + a.w + gap && a.y < b.y + b.h + gap && b.y < a.y + a.h + gap;
  }

  /* 标签候选位置：原位 → 翻边 → 上下错行 → 翻边 + 错行 */
  function labelCandidates(pref, fs) {
    var flipAnchor = pref.anchor === 'start' ? 'end' : pref.anchor === 'end' ? 'start' : 'middle';
    var flipLx = pref.anchor === 'middle' ? pref.lx : -pref.lx;
    var flipLy = pref.anchor === 'middle' ? -pref.ly : pref.ly;
    var step = fs * 1.2;
    return [
      { anchor: pref.anchor, lx: pref.lx, ly: pref.ly },
      { anchor: flipAnchor, lx: flipLx, ly: flipLy },
      { anchor: pref.anchor, lx: pref.lx, ly: pref.ly - step },
      { anchor: pref.anchor, lx: pref.lx, ly: pref.ly + step },
      { anchor: flipAnchor, lx: flipLx, ly: flipLy - step },
      { anchor: flipAnchor, lx: flipLx, ly: flipLy + step }
    ];
  }

  function draw() {
    var entries = [];
    state.planets.forEach(function (p) {
      var a = state.angles.get(p.id);
      if (!a) return;
      var R = a.R;
      var x = CX + R * Math.cos(a.theta);
      var y = CY + R * Math.sin(a.theta);
      a.group.setAttribute('transform', 'translate(' + x.toFixed(1) + ' ' + y.toFixed(1) + ')');
      state.pos.set(p.id, { x: x, y: y });
      a.sats.forEach(function (s) {
        s.theta += s._dt || 0;
        s.node.setAttribute('transform', 'translate(' + (s.r * Math.cos(s.theta)).toFixed(1) + ' ' + (s.r * Math.sin(s.theta)).toFixed(1) + ')');
      });
      entries.push({ p: p, a: a, x: x, y: y });
    });

    // 标签避让：hover / 选中的星球先占原位，其余逐个试候选位置
    var fs = state.labelFs;
    var vb = state.vb;
    entries.sort(function (e1, e2) {
      function prio(e) {
        if (state.tipFor === e.p.id) return 2;
        if (state.selected === e.p.id) return 1;
        return 0;
      }
      return prio(e2) - prio(e1);
    });
    var placed = [];
    entries.forEach(function (e) {
      var pref = preferredLabel(e.p, e.a, e.x, e.y);
      var cands = labelCandidates(pref, fs);
      var picked = null;
      var pickedBox = null;
      var fallbackBox = null;
      for (var i = 0; i < cands.length; i++) {
        var c = cands[i];
        var lb = labelBox(e.p.name, c, fs);
        var box = { x: e.x + lb.x, y: e.y + lb.y, w: lb.w, h: lb.h };
        if (i === 0) fallbackBox = box;
        var inside = box.x >= vb.x + 4 && box.y >= vb.y + 4 && box.x + box.w <= vb.x + vb.w - 4 && box.y + box.h <= vb.y + vb.h - 4;
        if (!inside) continue;
        var clash = false;
        for (var j = 0; j < placed.length; j++) {
          if (boxesOverlap(box, placed[j], 2)) { clash = true; break; }
        }
        if (!clash) { picked = c; pickedBox = box; break; }
      }
      if (!picked) { picked = pref; pickedBox = fallbackBox; }
      placed.push(pickedBox);
      e.a.label.setAttribute('x', picked.lx.toFixed(1));
      e.a.label.setAttribute('y', picked.ly.toFixed(1));
      e.a.label.setAttribute('text-anchor', picked.anchor);
    });

    state.radialLines.forEach(function (gl) {
      var pp = state.pos.get(gl.id);
      if (!pp) return;
      gl.el.setAttribute('x2', pp.x.toFixed(1));
      gl.el.setAttribute('y2', pp.y.toFixed(1));
      var hot = state.tipFor === gl.id || state.selected === gl.id;
      if (hot !== gl.hot) {
        gl.hot = hot;
        gl.el.classList.toggle('is-hot', hot);
      }
    });
  }

  var lastTs = 0;
  var rafId = 0;

  function tick(now) {
    if (!lastTs) lastTs = now;
    var dt = Math.min(0.08, (now - lastTs) / 1000);
    lastTs = now;
    state.planets.forEach(function (p) {
      var a = state.angles.get(p.id);
      if (!a) return;
      var theta = a.theta + a.w * SPEED * dt;
      a.theta = theta % (Math.PI * 2);
      a.sats.forEach(function (s) { s._dt = s.w * dt; });
    });
    draw();
    rafId = requestAnimationFrame(tick);
  }

  function startLoop() {
    if (state.reduced) {
      state.planets.forEach(function (p) {
        var ra = state.angles.get(p.id);
        if (ra) ra.sats.forEach(function (s) { s._dt = 0; });
      });
      draw();
      return;
    }
    if (!rafId) { lastTs = 0; rafId = requestAnimationFrame(tick); }
  }

  function stopLoop() {
    if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
  }

  /* ---------- 提示框 ---------- */

  function clearTip() {
    tip.textContent = '';
    tip.hidden = false;
  }

  function finishTip() {
    state.tipW = tip.offsetWidth;
    state.tipH = tip.offsetHeight;
  }

  function addTipLine(text) {
    var p = document.createElement('p');
    p.textContent = text;
    tip.appendChild(p);
  }

  function showTip(id, clientX, clientY) {
    var p = state.byId.get(id);
    if (!p) return;
    state.tipFor = id;
    var st = statusOf(p, state.runtime[id] || {}, state.jobs[id]);
    clearTip();

    var h3 = document.createElement('h3');
    h3.textContent = p.name;
    var tag = document.createElement('span');
    tag.className = 'tier';
    tag.textContent = TIER_LABEL[p.tier] || p.tier;
    h3.appendChild(tag);
    tip.appendChild(h3);

    addTipLine('状态：' + st.text + (st.hint ? '（' + st.hint + '）' : ''));
    var et = entryTypeOf(p);
    if (et) addTipLine('入口：' + et.hint + (p.entry.url ? ' · ' + p.entry.url : ''));
    if (p.note) addTipLine(p.note);

    var pathP = document.createElement('p');
    pathP.className = 'path';
    pathP.setAttribute('translate', 'no');
    pathP.textContent = p.path || '';
    tip.appendChild(pathP);

    var sats = p.satellites || [];
    if (sats.length) addTipLine('卫星：' + sats.map(function (s) { return s.name; }).join('、') + '（在图上可直接点）');

    var go = document.createElement('p');
    go.className = 'go';
    if (state.mode === 'run') {
      if (st.kind === 'busy') go.textContent = '正在启动中，稍候…';
      else go.textContent = (p.tier === 'draft' || !p.entry || p.entry.type === 'unknown') ? '未点亮：暂不可打开' : '点击打开';
    } else if (state.mode === 'preview') {
      go.textContent = '点击预览外观与运行状态';
    } else {
      go.textContent = '点击编辑这颗星球';
    }
    tip.appendChild(go);

    finishTip();
    placeTip(clientX, clientY);
  }

  function showSatTip(planetId, sat, clientX, clientY) {
    var p = state.byId.get(planetId);
    if (!p) return;
    state.tipFor = 'sat:' + sat.id;
    clearTip();

    var h3 = document.createElement('h3');
    h3.textContent = sat.name || sat.id;
    var tag = document.createElement('span');
    tag.className = 'tier';
    tag.textContent = '卫星';
    h3.appendChild(tag);
    tip.appendChild(h3);

    addTipLine('所属：' + p.name);
    var pathP = document.createElement('p');
    pathP.className = 'path';
    pathP.setAttribute('translate', 'no');
    pathP.textContent = sat.path || '';
    tip.appendChild(pathP);
    var go = document.createElement('p');
    go.className = 'go';
    go.textContent = state.mode === 'run' ? '点击打开' : state.mode === 'preview' ? '点击查看子模块' : '点击编辑子模块';
    tip.appendChild(go);

    finishTip();
    placeTip(clientX, clientY);
  }

  function placeTip(clientX, clientY) {
    if (tip.hidden) return;
    var rect = stage.getBoundingClientRect();
    var w = state.tipW || tip.offsetWidth;
    var h = state.tipH || tip.offsetHeight;
    var x = clientX - rect.left + 16;
    var y = clientY - rect.top + 16;
    if (x + w > rect.width - 8) x = clientX - rect.left - w - 16;
    if (y + h > rect.height - 8) y = clientY - rect.top - h - 16;
    x = Math.max(8, x);
    y = Math.max(8, y);
    tip.style.transform = 'translate(' + Math.round(x) + 'px,' + Math.round(y) + 'px)';
  }

  function hideTip() {
    state.tipFor = null;
    tip.hidden = true;
  }

  /* ---------- 列表 ---------- */

  function buildRows() {
    rowsEl.textContent = '';
    state.rows.clear();

    visPlanets().forEach(function (p) {
      var tr = document.createElement('tr');
      tr.dataset.id = p.id;

      var tdName = document.createElement('td');
      tdName.className = 'name-cell';
      var nameLine = document.createElement('button');
      nameLine.type = 'button';
      nameLine.className = 'hub-name name-btn';
      nameLine.setAttribute('aria-label', p.name);
      nameLine.title = p.name;
      var dot = document.createElement('span');
      dot.className = 'dot';
      dot.style.background = planetColor(p);
      var nameEl = document.createElement('span');
      nameEl.className = 'name-text';
      nameEl.textContent = p.name;
      nameLine.appendChild(dot);
      nameLine.appendChild(nameEl);
      nameLine.addEventListener('click', function () { onPlanetClick(p.id); });
      tdName.appendChild(nameLine);

      var subLine = document.createElement('div');
      subLine.className = 'hub-sub';
      var et = entryTypeOf(p);
      var tagEl = null;
      if (et) {
        tagEl = document.createElement('span');
        tagEl.className = 'entry-tag';
        tagEl.textContent = et.label;
        tagEl.title = et.hint;
        subLine.appendChild(tagEl);
      }
      var pathEl = document.createElement('span');
      pathEl.className = 'path-text';
      pathEl.setAttribute('translate', 'no');
      pathEl.textContent = p.path || '';
      pathEl.title = p.path || '';
      subLine.appendChild(pathEl);
      tdName.appendChild(subLine);

      var tdTier = document.createElement('td');
      var tierTag = document.createElement('span');
      tierTag.className = 'tier-tag' + (p.tier === 'major' ? ' major' : '');
      tierTag.textContent = TIER_LABEL[p.tier] || p.tier;
      tdTier.appendChild(tierTag);

      var tdStatus = document.createElement('td');
      var stEl = document.createElement('span');
      stEl.className = 'status';
      tdStatus.appendChild(stEl);

      var tdOpen = document.createElement('td');
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'open-btn';
      btn.textContent = '打开';
      btn.setAttribute('aria-label', '打开 ' + p.name);
      if (p.tier === 'draft' || !p.entry) btn.disabled = true;
      btn.addEventListener('click', function () { openPlanet(p.id); });
      tdOpen.appendChild(btn);

      tr.appendChild(tdName);
      tr.appendChild(tdTier);
      tr.appendChild(tdStatus);
      tr.appendChild(tdOpen);
      rowsEl.appendChild(tr);

      state.rows.set(p.id, { tr: tr, status: stEl, btn: btn, nameEl: nameEl, pathEl: pathEl });
    });
  }

  function updateRows() {
    state.planets.forEach(function (p) {
      var ref = state.rows.get(p.id);
      if (!ref) return;
      var st = statusOf(p, state.runtime[p.id], state.jobs[p.id]);
      var dead = p.tier === 'draft' || !p.entry || (p.entry && p.entry.type === 'unknown');
      ref.status.className = 'status ' + st.kind;
      ref.status.textContent = st.text;
      ref.status.title = st.hint || '';
      var busy = st.kind === 'busy';
      ref.btn.disabled = dead || busy;
      ref.btn.textContent = busy ? '启动中…' : '打开';
      if (busy) ref.btn.setAttribute('aria-busy', 'true');
      else ref.btn.removeAttribute('aria-busy');
      ref.tr.classList.toggle('is-disabled', dead);
      ref.tr.classList.toggle('is-selected', state.selected === p.id);
    });
  }

  function updateMeta() {
    if (!state.cfg) return;
    var counts = { major: 0, standard: 0, draft: 0 };
    var online = 0;
    var vis = visPlanets();
    vis.forEach(function (p) {
      counts[p.tier] = (counts[p.tier] || 0) + 1;
      if (statusOf(p, state.runtime[p.id], state.jobs[p.id]).kind === 'up') online += 1;
    });
    var hiddenCount = state.planets.length - vis.length;
    var txt = vis.length + ' 个中枢 · 在线 ' + online + ' · 主行星 ' + counts.major;
    if (counts.draft) txt += ' · 未点亮 ' + counts.draft;
    if (hiddenCount) txt += ' · 已隐藏 ' + hiddenCount;
    if (state.matchIds) txt += ' · 匹配 ' + state.matchIds.size;
    if (state.lastCheck) txt += ' · 检查 ' + fmtClock.format(new Date(state.lastCheck));
    metaEl.textContent = txt;
  }

  function updateBadges() {
    state.planets.forEach(function (p) {
      var a = state.angles.get(p.id);
      if (!a) return;
      var st = statusOf(p, state.runtime[p.id], state.jobs[p.id]);
      a.badge.el.setAttribute('class', 'badge ' + badgeClass(st.kind));
      var b = a.badge.b;
      a.badge.el.setAttribute('rx', st.kind === 'down' ? (b * 0.16).toFixed(1) : (b / 2).toFixed(1));
      var modeTip = state.mode === 'run' ? '点击打开' : state.mode === 'preview' ? '点击预览' : '点击编辑';
      a.group.setAttribute('aria-label', p.name + '，' + (TIER_LABEL[p.tier] || p.tier) + '，' + st.text + '，' + modeTip);
    });
  }

  function updateRecent() {
    recentEl.textContent = '';
    var seen = new Set();
    var items = [];
    state.recent.forEach(function (it) {
      if (!it || !it.id || seen.has(it.id)) return;
      var p = state.byId.get(it.id);
      if (!p || p.hidden) return;
      seen.add(it.id);
      items.push({ p: p, ts: it.ts });
    });
    items = items.slice(0, 5);
    if (!items.length) {
      recentEl.hidden = true;
      return;
    }
    recentEl.hidden = false;
    var title = document.createElement('span');
    title.className = 'recent-title';
    title.textContent = '最近';
    recentEl.appendChild(title);
    items.forEach(function (item) {
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'recent-chip';
      btn.textContent = item.p.name;
      var t = document.createElement('time');
      var d = item.ts ? new Date(item.ts) : null;
      t.textContent = d && !isNaN(d.getTime()) ? fmtClock.format(d) : '';
      btn.appendChild(t);
      btn.setAttribute('aria-label', '打开最近使用的中枢：' + item.p.name);
      btn.addEventListener('click', function () { openPlanet(item.p.id); });
      recentEl.appendChild(btn);
    });
  }

  function buildPaletteLegend() {
    var palettes = (state.cfg && state.cfg.palettes) || {};
    var keys = Object.keys(palettes);
    paletteLegendEl.textContent = '';
    if (!keys.length) {
      paletteLegendEl.hidden = true;
      return;
    }
    paletteLegendEl.hidden = false;
    var head = document.createElement('span');
    head.textContent = '行星配色：';
    paletteLegendEl.appendChild(head);
    keys.forEach(function (k) {
      var item = document.createElement('span');
      item.className = 'palette-item';
      var dot = document.createElement('span');
      dot.className = 'palette-dot';
      dot.style.background = palettes[k].color || DEFAULT_COLOR.standard;
      var label = document.createElement('span');
      label.textContent = palettes[k].label || k;
      item.appendChild(dot);
      item.appendChild(label);
      paletteLegendEl.appendChild(item);
    });
  }

  function buildUrl(extra) {
    var params = new URLSearchParams();
    if (extra && extra.p) params.set('p', extra.p);
    if (state.mode && state.mode !== 'run') params.set('mode', state.mode);
    var qs = params.toString();
    return location.pathname + (qs ? '?' + qs : '');
  }

  /* ---------- 选中 / 搜索 / 过滤 ---------- */

  function selectPlanet(id, opts) {
    opts = opts || {};
    var targetPlanet = state.byId.get(id);
    if (targetPlanet && targetPlanet.hidden) return;
    if (state.selected && state.selected !== id) {
      var pa = state.angles.get(state.selected);
      if (pa) {
        pa.group.classList.remove('is-selected');
        if (pa.orbit) pa.orbit.classList.remove('is-selected');
      }
      var prevRow = state.rows.get(state.selected);
      if (prevRow) prevRow.tr.classList.remove('is-selected');
    }
    state.selected = id;
    var a = state.angles.get(id);
    if (a) {
      a.group.classList.add('is-selected');
      if (a.orbit) a.orbit.classList.add('is-selected');
    }
    var ref = state.rows.get(id);
    if (ref) {
      ref.tr.classList.add('is-selected');
      if (opts.scroll) ref.tr.scrollIntoView({ block: 'nearest' });
    }
    var p = state.byId.get(id);
    if (p) {
      currentEl.textContent = '当前：' + p.name;
      currentEl.hidden = false;
    }
    if (opts.push !== false) {
      history.replaceState(null, '', buildUrl({ p: id }));
    }
  }

  function setMarked(el, text, q) {
    el.textContent = '';
    if (!q) {
      el.textContent = text;
      return;
    }
    var lower = text.toLowerCase();
    var at = lower.indexOf(q);
    if (at === -1) {
      el.textContent = text;
      return;
    }
    el.appendChild(document.createTextNode(text.slice(0, at)));
    var mark = document.createElement('mark');
    mark.textContent = text.slice(at, at + q.length);
    el.appendChild(mark);
    el.appendChild(document.createTextNode(text.slice(at + q.length)));
  }

  function applyFilters() {
    var q = (state.searchQ || '').trim().toLowerCase();
    var matched = null;
    if (q) {
      matched = new Set();
      visPlanets().forEach(function (p) {
        var hay = [p.name, p.path || '', p.note || '', p.id, TIER_LABEL[p.tier] || '']
          .concat(p.aliases || [])
          .concat((p.satellites || []).map(function (s) { return s.name; }))
          .join(' ').toLowerCase();
        if (hay.indexOf(q) !== -1) matched.add(p.id);
      });
    }
    state.matchIds = matched;

    state.planets.forEach(function (p) {
      var hit = !matched || matched.has(p.id);
      var vis = !p.hidden && !(state.onlyLit && p.tier === 'draft');
      var ref = state.rows.get(p.id);
      if (ref) {
        ref.tr.hidden = !(hit && vis);
        setMarked(ref.nameEl, p.name, q);
        setMarked(ref.pathEl, p.path || '', q);
      }
      var a = state.angles.get(p.id);
      if (a) {
        a.group.classList.toggle('matched', hit);
        a.group.classList.toggle('is-off', !vis);
        if (a.orbit) a.orbit.style.display = vis ? '' : 'none';
      }
    });
    sky.classList.toggle('dimming', !!q);
    emptyEl.hidden = !q || matched.size > 0;
    updateMeta();
  }

  /* ---------- 网络 ---------- */

  function requestJson(url, options, timeoutMs) {
    var opts = Object.assign({}, options || {});
    var ctrl = typeof AbortController === 'function' ? new AbortController() : null;
    var timer = 0;
    if (ctrl) {
      opts.signal = ctrl.signal;
      timer = setTimeout(function () { ctrl.abort(); }, timeoutMs || 8000);
    }
    return fetch(url, opts).then(function (res) {
      if (timer) clearTimeout(timer);
      return res.text().then(function (text) {
        var data = null;
        try { data = JSON.parse(text); } catch (err) { data = null; }
        if (data && typeof data === 'object') return data;
        var msg = '启动器返回了无法解析的内容（HTTP ' + res.status + '）';
        if (res.status === 404) msg += '：启动器可能还是旧版本，请关闭「启动-太阳系.cmd」窗口后重新运行';
        return { ok: false, httpStatus: res.status, message: msg };
      });
    }, function (err) {
      if (timer) clearTimeout(timer);
      throw err;
    });
  }

  function postJson(url, body, timeoutMs) {
    return requestJson(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {})
    }, timeoutMs || 8000);
  }

  /* ---------- Toast / 启动器在线状态 ---------- */

  function toast(text, ms) {
    toastEl.textContent = text || '';
    toastEl.classList.add('show');
    if (toastEl._timer) clearTimeout(toastEl._timer);
    toastEl._timer = setTimeout(function () { toastEl.classList.remove('show'); }, ms || 4200);
  }

  function paintLauncher(online) {
    launcherEl.classList.toggle('offline', !online);
    launcherTextEl.textContent = online ? '启动器在线' : '启动器离线';
  }

  function showVersionBanner(text) {
    if (!verBannerEl) return;
    verBannerEl.textContent = text;
    verBannerEl.hidden = false;
    document.documentElement.style.setProperty('--ver-banner-h', verBannerEl.offsetHeight + 'px');
    document.documentElement.style.overflowY = 'hidden';
    document.body.classList.add('has-ver-banner');
  }

  function hideVersionBanner() {
    if (!verBannerEl) return;
    verBannerEl.hidden = true;
    verBannerEl.textContent = '';
    document.documentElement.style.removeProperty('--ver-banner-h');
    document.documentElement.style.overflowY = '';
    document.body.classList.remove('has-ver-banner');
  }

  /* 版本握手：页面与启动器版本不一致（典型场景：页面已刷新、启动器还是旧进程）时置顶红条 */
  function checkVersion() {
    return requestJson('/api/version', { cache: 'no-store' }, 5000).then(function (data) {
      if (!data || !data.ok || !data.version) {
        showVersionBanner('页面 ' + VERSION_LABEL + ' 读不到启动器版本：启动器可能还是旧版本。请关闭「启动-太阳系.cmd」窗口后重新双击运行。');
        return;
      }
      var launcherLabel = 'v' + data.version + (data.build ? ' ' + data.build : '');
      if (String(data.version) !== APP_VERSION || String(data.build || '') !== APP_BUILD) {
        showVersionBanner('页面 ' + VERSION_LABEL + ' 与启动器 ' + launcherLabel + ' 版本不一致：请关闭「启动-太阳系.cmd」窗口后重新双击运行。');
        return;
      }
      hideVersionBanner();
    }).catch(function () {
      showVersionBanner('连不上启动器版本接口：请确认「启动-太阳系.cmd」的窗口还开着；若刚更新过代码，请重启启动器。');
    });
  }

  function setLauncherOnline(online) {
    if (state.launcherOnline === online) return;
    var prev = state.launcherOnline;
    state.launcherOnline = online;
    paintLauncher(online);
    if (!online) {
      if (prev !== false) toast('启动器离线了：确认「启动-太阳系.cmd」窗口还开着；离线期间点星球不会生效', 5200);
    } else if (prev === false) {
      toast('启动器已重新连上', 2800);
    }
  }

  /* ---------- 刷新状态 ---------- */

  function refreshStatus() {
    if (state.refreshing) return state.refreshing;
    state.refreshing = requestJson('/api/status', { cache: 'no-store' }, 6000)
      .then(function (data) {
        setLauncherOnline(true);
        state.runtime = data.runtime || {};
        state.jobs = data.jobs || {};
        state.recent = data.recent || [];
        if (data.metrics) state.metrics = data.metrics;
        var sig = JSON.stringify([state.runtime, state.jobs, state.recent]);
        if (sig !== state.lastStatusSig) {
          state.lastStatusSig = sig;
          state.lastCheck = Date.now();
        }
        updateRows();
        updateBadges();
        updateMeta();
        updateRecent();
        if (state.tipFor && state.tipFor.indexOf('sat:') !== 0) {
          // 悬停中状态变了就顺带刷新提示框里的状态文字
          var openId = state.tipFor;
          var p = state.byId.get(openId);
          if (p) {
            var st = statusOf(p, state.runtime[openId] || {}, state.jobs[openId]);
            var first = tip.querySelector('p');
            if (first) first.textContent = '状态：' + st.text + (st.hint ? '（' + st.hint + '）' : '');
          }
        }
        if (state.drawerStatusEl && state.drawer && state.drawer.type === 'preview') {
          var dp = state.byId.get(state.drawer.planetId);
          if (dp) {
            var dst = statusOf(dp, state.runtime[dp.id] || {}, state.jobs[dp.id]);
            state.drawerStatusEl.textContent = dst.text + (dst.hint ? '（' + dst.hint + '）' : '');
          }
        }
        return data;
      })
      .catch(function () {
        setLauncherOnline(false);
        return null;
      })
      .then(function (data) {
        state.refreshing = null;
        return data;
      });
    return state.refreshing;
  }

  /* ---------- 后台任务轮询 ---------- */

  function schedulePoll() {
    if (state.pollTimer || !state.watching.size) return;
    state.pollTimer = setTimeout(function () {
      state.pollTimer = 0;
      refreshStatus().then(afterPoll);
    }, POLL_FAST_MS);
  }

  function afterPoll() {
    state.watching.forEach(function (rec, id) {
      var job = state.jobs[id];
      if (job && job.state === 'done' && (job.finished_at || 0) * 1000 >= rec.startedAt - 1500) {
        state.watching.delete(id);
        toast(job.message || (job.ok ? '已打开' : '打开失败'), job.ok ? 3600 : 5200);
        return;
      }
      if (Date.now() > rec.deadline) {
        state.watching.delete(id);
        toast('启动结果还没回来：可点「刷新状态」再看一眼', 4600);
      }
    });
    if (state.watching.size) schedulePoll();
  }

  function watchJob(id) {
    state.watching.set(id, { startedAt: Date.now(), deadline: Date.now() + WATCH_MAX_MS });
    schedulePoll();
  }

  /* ---------- 打开中枢 / 卫星 ---------- */

  function openPlanet(id) {
    var p = state.byId.get(id);
    if (!p || p.hidden) return;
    if (p.tier === 'draft' || !p.entry) {
      toast('「' + p.name + '」未点亮：空目录或尚未启用');
      return;
    }
    if (p.entry.type === 'unknown') {
      toast('「' + p.name + '」入口还没核对，先在 planets.json 里补齐');
      return;
    }
    var job = state.jobs[id];
    if (job && job.state === 'starting') {
      toast('「' + p.name + '」正在启动中，请稍候…');
      return;
    }
    selectPlanet(id, { push: true });
    toast('正在打开「' + p.name + '」…', 8000);
    postJson('/api/open', { id: id }, 20000).then(function (data) {
      setLauncherOnline(true);
      if (data && data.accepted) {
        watchJob(id);
        refreshStatus();
        return;
      }
      toast(data.message || (data.ok ? '已打开' : '打开失败'), 3800);
      refreshStatus();
    }).catch(function () {
      setLauncherOnline(false);
      toast('连不上启动器：请确认「启动-太阳系.cmd」的窗口还开着', 5200);
    });
  }

  function openSatellite(planetId, sat) {
    toast('正在打开卫星「' + (sat.name || sat.id) + '」…', 4000);
    postJson('/api/satellite', { id: planetId, satellite: sat.id }, 8000).then(function (data) {
      setLauncherOnline(true);
      toast(data.message || (data.ok ? '已打开' : '打开失败'), 3600);
    }).catch(function () {
      setLauncherOnline(false);
      toast('连不上启动器：请确认「启动-太阳系.cmd」的窗口还开着', 5200);
    });
  }

  /* ---------- 模式与点击路由 ---------- */

  function onPlanetClick(id) {
    if (state.mode === 'run') { openPlanet(id); return; }
    selectPlanet(id, { push: true });
    if (state.mode === 'preview') openDrawer({ type: 'preview', planetId: id });
    else openDrawer({ type: 'edit', planetId: id });
  }

  function onSatelliteClick(planetId, sat) {
    if (state.mode === 'run') { openSatellite(planetId, sat); return; }
    selectPlanet(planetId, { push: true });
    if (state.mode === 'preview') openDrawer({ type: 'satellite', planetId: planetId, satId: sat.id });
    else openDrawer({ type: 'edit', planetId: planetId, focusSat: sat.id });
  }

  function openSunDblclick() {
    postJson('/api/open', { id: 'sun', action: 'dblclick' }, 8000).then(function (data) {
      if (data && data.ok) { toast(data.message || '已打开文档库', 2800); return; }
      toast((data && data.message) || '打开文档库失败', 3600);
    }).catch(function () {
      setLauncherOnline(false);
      toast('连不上启动器：请确认「启动-太阳系.cmd」的窗口还开着', 3200);
    });
  }

  function openSettings() {
    openDrawer({ type: 'settings' });
  }

  function setMode(mode) {
    if (!MODE_HINT[mode] || state.mode === mode) return;
    state.mode = mode;
    var btns = dockEl.querySelectorAll('.dock-btn');
    Array.prototype.forEach.call(btns, function (b) {
      var on = b.getAttribute('data-mode') === mode;
      b.classList.toggle('is-active', on);
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
    dockHint.textContent = MODE_HINT[mode];
    btnNewPlanet.hidden = mode !== 'edit';
    updateBadges();
    history.replaceState(null, '', buildUrl({ p: state.selected }));
    // 抽屉跟随模式
    if (state.drawer) {
      var d = state.drawer;
      if (d.type === 'settings') return;
      if (d.type === 'new') { if (mode !== 'edit') closeDrawer(); return; }
      if (mode === 'run') { closeDrawer(); return; }
      if (mode === 'preview') {
        if (d.type === 'satellite') openDrawer({ type: 'satellite', planetId: d.planetId, satId: d.satId });
        else openDrawer({ type: 'preview', planetId: d.planetId });
      } else {
        openDrawer({ type: 'edit', planetId: d.planetId });
      }
    }
  }

  /* ---------- 抽屉：预览 / 编辑 / 中枢设置 ---------- */

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  function openDrawer(info) {
    state.drawer = info;
    drawerEl.hidden = false;
    document.body.classList.add('has-drawer');
    renderDrawer();
  }

  function closeDrawer() {
    state.drawer = null;
    state.drawerStatusEl = null;
    drawerEl.hidden = true;
    document.body.classList.remove('has-drawer');
    drawerBody.textContent = '';
  }

  function setDrawerHead(title, sub) {
    drawerTitle.textContent = title;
    drawerSub.textContent = sub || '';
  }

  function addInfo(container, key, value, mono) {
    var row = el('div', 'info-row');
    row.appendChild(el('span', 'info-k', key));
    var v = el('span', 'info-v' + (mono ? ' mono' : ''), value);
    if (mono) v.setAttribute('translate', 'no');
    row.appendChild(v);
    container.appendChild(row);
    return v;
  }

  function renderDrawer() {
    var d = state.drawer;
    if (!d) return;
    state.drawerStatusEl = null;
    drawerBody.scrollTop = 0;
    if (d.type === 'settings') { renderSettings(); return; }
    if (d.type === 'new') { renderEdit(null); return; }
    var p = state.byId.get(d.planetId);
    if (!p) { closeDrawer(); return; }
    if (d.type === 'edit') { renderEdit(p, d.focusSat); return; }
    if (d.type === 'satellite') {
      var sat = (p.satellites || []).filter(function (s) { return s.id === d.satId; })[0];
      if (sat) { renderSatellite(p, sat); return; }
      openDrawer({ type: 'preview', planetId: p.id });
      return;
    }
    renderPreview(p);
  }

  function buildPreviewSvg(p) {
    var lk = lookOf(p);
    var pr = clamp((p.size || 1) * 17, 10, 40);
    var svg = svgEl('svg', {
      'class': 'pv-art',
      viewBox: '-100 -100 200 200',
      role: 'img',
      'aria-label': p.name + ' 外观预览'
    });
    var defs = svgEl('defs');
    var clipId = 'pvclip-' + p.id;
    var clip = svgEl('clipPath', { id: clipId });
    clip.appendChild(svgEl('circle', { r: pr.toFixed(1) }));
    defs.appendChild(clip);
    svg.appendChild(defs);

    svg.appendChild(svgEl('circle', {
      cx: 0,
      cy: 0,
      r: (pr * (1.35 + lk.glow * 0.9)).toFixed(1),
      fill: planetColor(p),
      opacity: (0.06 + lk.glow * 0.24).toFixed(2)
    }));
    appendLookStroke(svg, p, pr, lk, lk.color2);

    var bodyG = svgEl('g', { 'clip-path': 'url(#' + clipId + ')' });
    bodyG.appendChild(svgEl('circle', { cx: 0, cy: 0, r: pr.toFixed(1), fill: planetColor(p) }));
    appendLookPattern(bodyG, p, pr, lk);
    svg.appendChild(bodyG);

    var sats = p.satellites || [];
    sats.forEach(function (s, idx) {
      var sr = Math.min(94, pr + 15 + idx * 9);
      svg.appendChild(svgEl('circle', { 'class': 'pv-sat-orbit', cx: 0, cy: 0, r: sr.toFixed(1) }));
      var ang = idx * 2.1 + 0.6;
      // 每颗卫星独立绕中心 (0,0) 旋转；SMIL 不跟随 prefers-reduced-motion，降动效时不加动画
      var node = svgEl('g', { 'class': 'pv-sat-node' });
      node.appendChild(svgEl('circle', {
        'class': 'pv-sat',
        cx: (sr * Math.cos(ang)).toFixed(1),
        cy: (sr * Math.sin(ang)).toFixed(1),
        r: 2.6
      }));
      if (!state.reduced) {
        node.appendChild(svgEl('animateTransform', {
          attributeName: 'transform',
          type: 'rotate',
          from: '0 0 0',
          to: '360 0 0',
          dur: '20s',
          begin: '0s',
          repeatCount: 'indefinite'
        }));
      }
      svg.appendChild(node);
    });
    return svg;
  }

  function renderPreview(p) {
    setDrawerHead(p.name, '预览模式：只看外观和运行状态，不启动服务');
    var body = drawerBody;
    body.textContent = '';
    var pvSvg = buildPreviewSvg(p);
    body.appendChild(pvSvg);
    // 动态插入的 SMIL 动画在部分浏览器里不会自动开始，等一帧绘制完成后再显式启动
    requestAnimationFrame(function () {
      var pvAnims = pvSvg.querySelectorAll('animateTransform');
      Array.prototype.forEach.call(pvAnims, function (a) {
        if (typeof a.beginElement === 'function') {
          try { a.beginElement(); } catch (err) { /* 不支持时保持静止 */ }
        }
      });
    });

    var card = el('div', 'info-card');
    var st = statusOf(p, state.runtime[p.id] || {}, state.jobs[p.id]);
    state.drawerStatusEl = addInfo(card, '运行状态', st.text + (st.hint ? '（' + st.hint + '）' : ''));
    addInfo(card, '级别', (TIER_LABEL[p.tier] || p.tier) + (isKuiper(p) ? '（在柯伊伯带）' : ''));
    var et = entryTypeOf(p);
    var entryText = '未配置（未点亮）';
    if (et) {
      entryText = et.hint;
      if (p.entry && p.entry.url) entryText += ' · ' + p.entry.url;
      if (p.entry && p.entry.vault) entryText += ' · 库名「' + p.entry.vault + '」';
    }
    addInfo(card, '入口', entryText);
    addInfo(card, '目录', p.path || '（未配置）', true);
    if (p.note) addInfo(card, '说明', p.note);
    body.appendChild(card);

    var actions = el('div', 'drawer-actions');
    var openBtn = el('button', 'btn btn-primary', '打开');
    openBtn.type = 'button';
    var dead = p.tier === 'draft' || !p.entry || p.entry.type === 'unknown';
    if (dead) { openBtn.disabled = true; openBtn.title = '未点亮或入口未核对，不能打开'; }
    openBtn.addEventListener('click', function () { openPlanet(p.id); });
    actions.appendChild(openBtn);
    var editBtn = el('button', 'btn', '编辑这颗星球');
    editBtn.type = 'button';
    editBtn.addEventListener('click', function () { setMode('edit'); openDrawer({ type: 'edit', planetId: p.id }); });
    actions.appendChild(editBtn);
    body.appendChild(actions);

    var sats = p.satellites || [];
    body.appendChild(el('h3', 'drawer-section-title', '卫星子模块（' + sats.length + '）'));
    if (!sats.length) {
      body.appendChild(el('p', 'drawer-empty', '这颗星球还没有卫星子模块。切到编辑模式可以添加。'));
    } else {
      var list = el('div', 'sat-list');
      sats.forEach(function (s) {
        var b = el('button', 'sat-item');
        b.type = 'button';
        b.setAttribute('aria-label', '查看卫星子模块：' + (s.name || s.id));
        b.appendChild(el('span', 'sat-item-name', s.name || s.id));
        var sub = el('span', 'sat-item-path', s.path || '');
        sub.setAttribute('translate', 'no');
        b.appendChild(sub);
        b.addEventListener('click', function () { openDrawer({ type: 'satellite', planetId: p.id, satId: s.id }); });
        list.appendChild(b);
      });
      body.appendChild(list);
    }
  }

  function renderSatellite(p, sat) {
    setDrawerHead(sat.name || sat.id, '卫星子模块 · 所属：' + p.name);
    var body = drawerBody;
    body.textContent = '';

    var back = el('button', 'link-btn', '← 返回 ' + p.name);
    back.type = 'button';
    back.addEventListener('click', function () { openDrawer({ type: 'preview', planetId: p.id }); });
    body.appendChild(back);

    var card = el('div', 'info-card');
    var countEl = addInfo(card, '内容', '读取中…');
    addInfo(card, '路径', sat.path || '（未配置）', true);
    if (sat.note) addInfo(card, '说明', sat.note);
    body.appendChild(card);

    var actions = el('div', 'drawer-actions');
    var openBtn = el('button', 'btn btn-primary', '打开');
    openBtn.type = 'button';
    openBtn.addEventListener('click', function () { openSatellite(p.id, sat); });
    actions.appendChild(openBtn);
    var revealBtn = el('button', 'btn', '打开所在位置');
    revealBtn.type = 'button';
    revealBtn.addEventListener('click', function () {
      postJson('/api/satellite/reveal', { id: p.id, satellite: sat.id }, 6000).then(function (data) {
        setLauncherOnline(true);
        toast((data && data.message) || (data && data.ok ? '已定位' : '定位失败'), 3200);
      }).catch(function () {
        setLauncherOnline(false);
        toast('连不上启动器：请确认「启动-太阳系.cmd」的窗口还开着', 5200);
      });
    });
    actions.appendChild(revealBtn);
    var editBtn = el('button', 'btn', '编辑子模块');
    editBtn.type = 'button';
    editBtn.addEventListener('click', function () { setMode('edit'); openDrawer({ type: 'edit', planetId: p.id, focusSat: sat.id }); });
    actions.appendChild(editBtn);
    body.appendChild(actions);

    var contents = el('div', 'sat-contents');
    contents.appendChild(el('p', 'drawer-empty', '读取目录内容…'));
    body.appendChild(contents);

    postJson('/api/satellite/list', { id: p.id, satellite: sat.id }, 8000).then(function (data) {
      contents.textContent = '';
      if (!data || !data.ok) {
        countEl.textContent = '读不到';
        contents.appendChild(el('p', 'form-error', (data && data.message) || '读不到这个卫星的路径'));
        return;
      }
      if (data.kind !== 'dir') {
        countEl.textContent = '单个文件';
        contents.appendChild(el('p', 'drawer-empty', '这是一个文件，点「打开」直接用默认程序打开。'));
        return;
      }
      countEl.textContent = data.total + ' 项' + (data.truncated ? '（只显示前 ' + data.entries.length + ' 项）' : '');
      if (!data.entries.length) {
        contents.appendChild(el('p', 'drawer-empty', '这个目录是空的。'));
        return;
      }
      var ul = el('div', 'sat-contents-list');
      data.entries.forEach(function (entry) {
        var b = el('button', 'sat-content-item');
        b.type = 'button';
        b.setAttribute('aria-label', '打开 ' + entry.name);
        b.appendChild(el('span', 'kind-tag', entry.kind === 'dir' ? '目录' : '文件'));
        var nm = el('span', 'content-name', entry.name);
        nm.setAttribute('translate', 'no');
        b.appendChild(nm);
        b.addEventListener('click', function () {
          postJson('/api/satellite/item', { id: p.id, satellite: sat.id, name: entry.name }, 8000).then(function (res) {
            setLauncherOnline(true);
            toast((res && res.message) || (res && res.ok ? '已打开' : '打开失败'), 3200);
          }).catch(function () {
            setLauncherOnline(false);
            toast('连不上启动器：请确认「启动-太阳系.cmd」的窗口还开着', 5200);
          });
        });
        ul.appendChild(b);
      });
      contents.appendChild(ul);
    }).catch(function () {
      contents.textContent = '';
      countEl.textContent = '连不上';
      contents.appendChild(el('p', 'form-error', '连不上启动器，读不到目录内容'));
    });
  }

  function confirmDelete(host, pid, name, after) {
    if (host.querySelector('.confirm-box')) return;
    var box = el('div', 'confirm-box');
    box.setAttribute('role', 'group');
    box.setAttribute('aria-label', '确认删除 ' + name);
    box.appendChild(el('p', 'confirm-text', '删除「' + name + '」？只从 planets.json 移除，磁盘目录不会动。'));
    var okBtn = el('button', 'mini-btn mini-danger', '确认删除');
    okBtn.type = 'button';
    okBtn.addEventListener('click', function () {
      okBtn.disabled = true;
      postJson('/api/edit/delete', { id: pid }, 10000).then(function (data) {
        setLauncherOnline(true);
        if (!data || !data.ok) {
          toast((data && data.message) || '删除失败', 4200);
          okBtn.disabled = false;
          return;
        }
        toast(data.message || '已删除', 3200);
        applyConfig(data.config);
        if (state.drawer && state.drawer.planetId === pid) closeDrawer();
        if (after) after();
      }).catch(function () {
        okBtn.disabled = false;
        setLauncherOnline(false);
        toast('连不上启动器：请确认「启动-太阳系.cmd」的窗口还开着', 5200);
      });
    });
    var cancelBtn = el('button', 'mini-btn', '取消');
    cancelBtn.type = 'button';
    cancelBtn.addEventListener('click', function () { box.remove(); });
    box.appendChild(okBtn);
    box.appendChild(cancelBtn);
    host.appendChild(box);
  }

  function setPlanetFlag(pid, patch, after) {
    postJson('/api/edit/flags', Object.assign({ id: pid }, patch), 8000).then(function (data) {
      setLauncherOnline(true);
      if (!data || !data.ok) {
        toast((data && data.message) || '修改失败', 3600);
        if (after) after();
        return;
      }
      if (typeof patch.locked === 'boolean') {
        if (patch.locked) state.fixedR.set(pid, state.orbitR.get(pid) || 0);
        else state.fixedR.delete(pid);
      }
      toast(data.message || '已保存', 2800);
      applyConfig(data.config);
      if (after) after();
    }).catch(function () {
      setLauncherOnline(false);
      toast('连不上启动器：请确认「启动-太阳系.cmd」的窗口还开着', 4200);
      if (after) after();
    });
  }

  function saveSystemName(title, subtitle, btn) {
    btn.disabled = true;
    postJson('/api/edit/system', { title: title, subtitle: subtitle }, 8000).then(function (data) {
      setLauncherOnline(true);
      btn.disabled = false;
      if (!data || !data.ok) {
        toast((data && data.message) || '保存失败', 3600);
        return;
      }
      toast(data.message || '已保存星系名称', 2800);
      applyConfig(data.config);
      renderSettings();
    }).catch(function () {
      btn.disabled = false;
      setLauncherOnline(false);
      toast('连不上启动器：请确认「启动-太阳系.cmd」的窗口还开着', 4200);
    });
  }

  function refreshPresetSelect(sel, btn, hint) {
    requestJson('/api/presets', { cache: 'no-store' }, 6000).then(function (data) {
      if (!data || !data.ok) throw new Error('bad');
      var items = data.presets || [];
      sel.textContent = '';
      if (!items.length) {
        var none = el('option', '', '（presets/ 里还没有预设）');
        none.value = '';
        sel.appendChild(none);
        btn.disabled = true;
        hint.textContent = 'presets/ 目录里没有 .json 预设文件；放一份完整 planets.json 进去就能在这里切换。';
        return;
      }
      items.forEach(function (it) {
        var label = it.name + (it.planets != null ? ' · ' + it.planets + ' 颗' : '') + (it.name === data.current ? '（当前）' : '');
        var opt = el('option', '', label);
        opt.value = it.name;
        if (it.name === data.current) opt.selected = true;
        sel.appendChild(opt);
      });
      btn.disabled = false;
    }).catch(function () {
      hint.textContent = '连不上启动器，读不到预设列表。';
      btn.disabled = true;
    });
  }

  function medianOf(nums) {
    if (!nums.length) return null;
    var arr = nums.slice().sort(function (a, b) { return a - b; });
    var mid = Math.floor(arr.length / 2);
    return arr.length % 2 ? arr[mid] : Math.round((arr[mid - 1] + arr[mid]) / 2);
  }

  function startOfWeek(d) {
    var x = new Date(d.getFullYear(), d.getMonth(), d.getDate());
    var day = (x.getDay() + 6) % 7;
    x.setDate(x.getDate() - day);
    return x;
  }

  function fmtMs(ms) {
    if (ms == null) return '—';
    if (ms < 1000) return ms + ' ms';
    return (ms / 1000).toFixed(1) + ' s';
  }

  /* L1 5 秒实测 + L2 停损跟踪：读 open-metrics.json（经 /api/state、/api/status） */
  function buildMetricSection() {
    var sec = el('section', 'drawer-section');
    sec.appendChild(el('h3', 'drawer-section-title', '打开统计（L1 / L2）'));
    var metrics = state.metrics || [];
    var recent = metrics.slice(0, 20);
    if (!recent.length) {
      sec.appendChild(el('p', 'drawer-hint', '还没有打开记录：从星图或列表点开一次中枢就会出现（记录在本机 open-metrics.json）。'));
      return sec;
    }
    var okMs = recent.filter(function (m) { return m && m.result === 'ok' && typeof m.open_ms === 'number'; })
      .map(function (m) { return m.open_ms; });
    var min = okMs.length ? Math.min.apply(null, okMs) : null;
    var max = okMs.length ? Math.max.apply(null, okMs) : null;
    var summary = el('p', 'metric-summary');
    summary.textContent = '最近 20 次成功打开：中位数 ' + fmtMs(medianOf(okMs)) + ' · 最快 ' + fmtMs(min) + ' · 最慢 ' + fmtMs(max)
      + '（成功 ' + okMs.length + ' / 共 ' + recent.length + '）';
    sec.appendChild(summary);
    var wk = startOfWeek(new Date());
    var weekCount = metrics.filter(function (m) {
      var d = m && m.ts ? new Date(m.ts) : null;
      return d && !isNaN(d.getTime()) && d >= wk;
    }).length;
    var weekLine = el('p', 'metric-summary');
    weekLine.textContent = '本周通过太阳系页打开 ' + weekCount + ' 次（自 ' + (wk.getMonth() + 1) + ' 月 ' + wk.getDate()
      + ' 日周一起；来源：启动器 /api/open，替代桌面快捷方式就用这一行回看）';
    sec.appendChild(weekLine);
    var list = el('ol', 'metric-list');
    recent.forEach(function (m) {
      var d = m.ts ? new Date(m.ts) : null;
      var when = d && !isNaN(d.getTime()) ? fmtClock.format(d) : '';
      var li = el('li', 'metric-item' + (m.result === 'ok' ? '' : ' is-fail'));
      li.textContent = when + ' · ' + (m.name || m.id) + ' · ' + fmtMs(m.open_ms) + ' · ' + (m.result === 'ok' ? '成功' : '失败');
      list.appendChild(li);
    });
    sec.appendChild(list);
    sec.appendChild(el('p', 'drawer-hint', '记录在本机 open-metrics.json（最多 200 条，不上云）。'));
    return sec;
  }

  function renderSettings() {
    setDrawerHead('中枢设置', '管理太阳系里的行星：新建 / 编辑 / 隐藏 / 锁定 / 删除；改动写回 planets.json');
    var body = drawerBody;
    body.textContent = '';

    /* F9 星系名称 */
    var sysCfg = (state.cfg && state.cfg.system) || {};
    var sysSec = el('section', 'drawer-section');
    sysSec.appendChild(el('h3', 'drawer-section-title', '星系名称'));
    var sysForm = el('div', 'sys-form');
    var titleIn = textInput('sys-title', sysCfg.title || '太阳系', '例如：太阳系 / 快乐星球（最多 24 字）', 24);
    titleIn.setAttribute('aria-label', '星系名称');
    var subIn = textInput('sys-subtitle', sysCfg.subtitle || (state.cfg && state.cfg.label) || '', '例如：这台机器（最多 24 字）', 24);
    subIn.setAttribute('aria-label', '副标题（机器名）');
    sysForm.appendChild(makeField('名称（左上标题 + 网页标题）', titleIn));
    sysForm.appendChild(makeField('副标题（机器名）', subIn));
    var sysSave = el('button', 'btn', '保存星系名称');
    sysSave.type = 'button';
    sysSave.addEventListener('click', function () { saveSystemName(titleIn.value, subIn.value, sysSave); });
    sysForm.appendChild(sysSave);
    sysSec.appendChild(sysForm);
    body.appendChild(sysSec);

    /* F8b 配置预设 */
    var presetSec = el('section', 'drawer-section');
    presetSec.appendChild(el('h3', 'drawer-section-title', '配置预设'));
    var presetRow = el('div', 'preset-row');
    var presetSel = el('select', 'input');
    presetSel.id = 'preset-select';
    presetSel.setAttribute('aria-label', '选择配置预设');
    var presetBtn = el('button', 'btn', '切换预设');
    presetBtn.type = 'button';
    presetRow.appendChild(presetSel);
    presetRow.appendChild(presetBtn);
    presetSec.appendChild(presetRow);
    var presetHint = el('p', 'drawer-hint', '预设放在 presets/ 目录（每份是一整套 planets.json）；切换前会把当前配置备份到 _backups。');
    presetSec.appendChild(presetHint);
    body.appendChild(presetSec);
    refreshPresetSelect(presetSel, presetBtn, presetHint);
    presetBtn.addEventListener('click', function () {
      var name = presetSel.value;
      if (!name) return;
      presetBtn.disabled = true;
      postJson('/api/presets/apply', { name: name }, 12000).then(function (data) {
        setLauncherOnline(true);
        presetBtn.disabled = false;
        if (!data || !data.ok) {
          toast((data && data.message) || '切换预设失败', 4200);
          return;
        }
        toast(data.message || '已切换预设', 3600);
        applyConfig(data.config);
        renderSettings();
      }).catch(function () {
        presetBtn.disabled = false;
        setLauncherOnline(false);
        toast('连不上启动器：请确认「启动-太阳系.cmd」的窗口还开着', 4200);
      });
    });

    /* 2026-12-23：界面 —— 左上角工具栏显示开关（默认隐藏，存 localStorage）；触屏（粗指针）整块隐藏 */
    var uiSec = el('section', 'drawer-section ui-sec');
    uiSec.appendChild(el('h3', 'drawer-section-title', '界面'));
    var tbRow = el('label', 'ui-check');
    var tbChk = el('input');
    tbChk.type = 'checkbox';
    tbChk.id = 'chk-toolbar';
    tbChk.checked = !!state.toolbarOn;
    tbChk.addEventListener('change', function () {
      setToolbar(tbChk.checked);
      toast(tbChk.checked ? '已显示左上角工具栏' : '已隐藏左上角工具栏', 1800);
    });
    tbRow.appendChild(tbChk);
    tbRow.appendChild(el('span', '', '显示左上角工具栏（主页 / 选取 V / 手形 H）'));
    uiSec.appendChild(tbRow);
    uiSec.appendChild(el('p', 'drawer-hint', '默认隐藏。按住鼠标中键拖动＝随时平移视图；中键单击＝回到默认视图；Home＝回到默认视图。'));
    body.appendChild(uiSec);

    var actions = el('div', 'drawer-actions');
    var newBtn = el('button', 'btn btn-primary', '＋ 新建星球');
    newBtn.type = 'button';
    newBtn.addEventListener('click', function () {
      if (state.mode !== 'edit') setMode('edit');
      openDrawer({ type: 'new' });
    });
    var sunDblCfg = (state.cfg && state.cfg.sun && state.cfg.sun.dblclick) || null;
    if (sunDblCfg && sunDblCfg.type && sunDblCfg.type !== 'none') {
      var docBtn = el('button', 'btn', sunDblCfg.vault ? '打开文档库「' + sunDblCfg.vault + '」' : '打开文档库');
      docBtn.type = 'button';
      docBtn.id = 'btn-open-doc';
      docBtn.addEventListener('click', openSunDblclick);
      actions.appendChild(docBtn);
    }
    actions.appendChild(newBtn);
    body.appendChild(actions);
    body.appendChild(el('p', 'drawer-hint', '删除只从配置移除，磁盘目录不会动；每次写入前自动备份到 _backups。'));

    var list = el('div', 'mgmt-list');
    state.planets.slice().sort(function (a, b) { return (a.orbit || 0) - (b.orbit || 0); }).forEach(function (p) {
      var row = el('div', 'mgmt-row' + (p.hidden ? ' is-hidden' : ''));
      var dot = el('span', 'dot');
      dot.style.background = planetColor(p);
      row.appendChild(dot);
      var meta = el('div', 'mgmt-meta');
      meta.appendChild(el('span', 'mgmt-name', p.name));
      var subText = p.id + ' · ' + (TIER_LABEL[p.tier] || p.tier) + (isKuiper(p) ? '（柯伊伯带）' : '');
      if (p.hidden) subText += ' · 已隐藏';
      if (p.locked) subText += ' · 已锁定';
      meta.appendChild(el('span', 'mgmt-sub', subText));
      row.appendChild(meta);
      /* F8a：隐藏 / 锁定入口只在「中枢设置」这里出现 */
      var eyeBtn = el('button', 'mini-btn mgmt-flag', p.hidden ? '显示' : '隐藏');
      eyeBtn.type = 'button';
      eyeBtn.setAttribute('aria-pressed', p.hidden ? 'true' : 'false');
      eyeBtn.title = p.hidden ? '恢复显示：重新出现在星图、列表、搜索和最近打开' : '隐藏：从星图、列表、搜索、最近打开中全部消失，只在这里可见、可恢复';
      eyeBtn.setAttribute('aria-label', (p.hidden ? '恢复显示 ' : '隐藏 ') + p.name);
      eyeBtn.addEventListener('click', function () { setPlanetFlag(p.id, { hidden: !p.hidden }, renderSettings); });
      row.appendChild(eyeBtn);
      var lockBtn = el('button', 'mini-btn mgmt-flag', p.locked ? '解锁' : '锁定');
      lockBtn.type = 'button';
      lockBtn.setAttribute('aria-pressed', p.locked ? 'true' : 'false');
      lockBtn.title = p.locked ? '解锁：恢复编辑、允许删除、重新参与自动重排' : '锁定：只读 + 禁止删除 + 固定轨道（不参与自动重排）';
      lockBtn.setAttribute('aria-label', (p.locked ? '解锁 ' : '锁定 ') + p.name);
      lockBtn.addEventListener('click', function () { setPlanetFlag(p.id, { locked: !p.locked }, renderSettings); });
      row.appendChild(lockBtn);
      var editBtn = el('button', 'mini-btn', '编辑');
      editBtn.type = 'button';
      editBtn.setAttribute('aria-label', '编辑 ' + p.name);
      if (p.locked) { editBtn.disabled = true; editBtn.title = '已锁定：先解锁再编辑'; }
      editBtn.addEventListener('click', function () {
        if (p.locked) return;
        if (state.mode !== 'edit') setMode('edit');
        openDrawer({ type: 'edit', planetId: p.id });
      });
      row.appendChild(editBtn);
      var delBtn = el('button', 'mini-btn mini-danger', '删除');
      delBtn.type = 'button';
      delBtn.setAttribute('aria-label', '删除 ' + p.name);
      if (p.locked) { delBtn.disabled = true; delBtn.title = '已锁定：先解锁再删除'; }
      delBtn.addEventListener('click', function () {
        if (p.locked) return;
        confirmDelete(row, p.id, p.name, function () { renderSettings(); });
      });
      row.appendChild(delBtn);
      list.appendChild(row);
    });
    body.appendChild(list);
    body.appendChild(buildMetricSection());
  }

  /* ---------- 编辑表单 ---------- */

  function textInput(id, value, placeholder, maxlength) {
    var input = el('input', 'input');
    input.type = 'text';
    input.id = id;
    input.name = id.replace(/^ed-/, '');
    input.value = value == null ? '' : value;
    if (placeholder) input.placeholder = placeholder;
    input.autocomplete = 'off';
    input.spellcheck = false;
    if (maxlength) input.setAttribute('maxlength', String(maxlength));
    return input;
  }

  function makeField(labelText, control, hint) {
    var row = el('div', 'f-row');
    var lab = el('label', 'f-label', labelText);
    lab.htmlFor = control.id;
    row.appendChild(lab);
    row.appendChild(control);
    if (hint) row.appendChild(el('p', 'f-hint', hint));
    return row;
  }

  function rangeField(id, labelText, value, min, max, step) {
    var row = el('div', 'f-row');
    var head = el('div', 'f-range-head');
    var lab = el('label', 'f-label', labelText);
    lab.htmlFor = id;
    var out = el('output', 'f-range-val', String(value));
    out.setAttribute('for', id);
    head.appendChild(lab);
    head.appendChild(out);
    row.appendChild(head);
    var input = el('input', 'range');
    input.type = 'range';
    input.id = id;
    input.name = id.replace(/^ed-/, '');
    input.min = String(min);
    input.max = String(max);
    input.step = String(step);
    input.value = String(value);
    input.addEventListener('input', function () { out.textContent = input.value; });
    row.appendChild(input);
    return row;
  }

  function entryToFields(entry) {
    entry = entry || {};
    return {
      type: entry.type || 'none',
      url: entry.url || '',
      html: entry.html || '',
      cmd: entry.cmd || '',
      target: entry.target || '',
      vault: entry.vault || '',
      script: (entry.run && entry.run.script) || '',
      args: entry.run && Array.isArray(entry.run.args) ? entry.run.args.join(', ') : '',
      openHtml: !!entry.openHtml
    };
  }

  function renderEntryArea(area, type, df) {
    area.textContent = '';
    function addField(id, labelText, key, placeholder) {
      var input = textInput(id, df[key] || '', placeholder, 0);
      input.addEventListener('input', function () { df[key] = input.value; });
      area.appendChild(makeField(labelText, input));
    }
    if (type === 'none') {
      area.appendChild(el('p', 'f-hint', '没有入口的星球会放到柯伊伯带（未点亮）。'));
    } else if (type === 'folder') {
      addField('ed-e-target', '目录 target', 'target', '相对 root 或绝对路径，如 文档\\知识库…');
    } else if (type === 'file') {
      addField('ed-e-html', '入口页 html', 'html', '如 视觉动效研究室\\index.html…');
    } else if (type === 'cmd') {
      addField('ed-e-cmd', '启动脚本 cmd', 'cmd', '如 音频工作室\\00_入口\\启动-工作台.cmd…');
    } else if (type === 'cmd+web') {
      addField('ed-e-url', '服务地址 url', 'url', 'http://127.0.0.1:8790…');
      addField('ed-e-html', '入口页 html（可空）', 'html', '');
      addField('ed-e-script', '服务脚本 run.script（可空）', 'script', '04_脚本\\wb_server.py…');
      addField('ed-e-args', '脚本参数（逗号分隔）', 'args', '--ensure…');
      addField('ed-e-cmd', '启动脚本 cmd（可空）', 'cmd', '');
      var chkWrap = el('label', 'check f-check');
      chkWrap.htmlFor = 'ed-e-openhtml';
      var chk = document.createElement('input');
      chk.type = 'checkbox';
      chk.id = 'ed-e-openhtml';
      chk.name = 'openhtml';
      chk.checked = !!df.openHtml;
      chk.addEventListener('change', function () { df.openHtml = chk.checked; });
      chkWrap.appendChild(chk);
      chkWrap.appendChild(el('span', '', '启动后自动打开页面（openHtml）'));
      area.appendChild(chkWrap);
    } else if (type === 'obsidian') {
      addField('ed-e-vault', 'Obsidian 库名', 'vault', '例如：知识库…');
      area.appendChild(el('p', 'f-hint', '点开时用 obsidian://open?vault=库名 唤起 Obsidian。'));
    } else if (type === 'unknown') {
      area.appendChild(el('p', 'f-hint', '入口还没核对：点击时只提示未核对，不会启动。'));
    }
  }

  function buildEntryFromForm(etype) {
    var f = state.entryDraft || {};
    if (!etype || etype === 'none') return null;
    var e = { type: etype };
    if (etype === 'folder') {
      if ((f.target || '').trim()) e.target = f.target.trim();
    } else if (etype === 'file') {
      if ((f.html || '').trim()) e.html = f.html.trim();
    } else if (etype === 'cmd') {
      if ((f.cmd || '').trim()) e.cmd = f.cmd.trim();
    } else if (etype === 'obsidian') {
      e.vault = (f.vault || '').trim();
    } else if (etype === 'cmd+web') {
      if ((f.url || '').trim()) e.url = f.url.trim();
      if ((f.html || '').trim()) e.html = f.html.trim();
      if ((f.cmd || '').trim()) e.cmd = f.cmd.trim();
      var script = (f.script || '').trim();
      if (script) {
        var args = (f.args || '').split(/[,\s]+/).map(function (s) { return s.trim(); }).filter(Boolean);
        e.run = { script: script, args: args };
      }
      if (f.openHtml) e.openHtml = true;
    }
    return e;
  }

  function newPlanetTemplate() {
    var tiers = (state.cfg && state.cfg.tiers) || {};
    var std = tiers.standard || {};
    var top = 0.6;
    state.planets.forEach(function (p) {
      if (!isKuiper(p) && typeof p.orbit === 'number' && p.orbit > top) top = p.orbit;
    });
    return {
      id: '',
      name: '',
      tier: 'standard',
      orbit: Math.min(7.3, Math.round((top + 0.25) * 100) / 100),
      size: std.size || 1,
      color: std.color || '#7cc4ff',
      path: '',
      entry: null,
      look: { glow: 0.3, pattern: 'plain', ring: false, color2: '' },
      satellites: [],
      note: '',
      aliases: []
    };
  }

  function renderEdit(p, focusSat) {
    var isNew = !p;
    var draft = isNew ? newPlanetTemplate() : JSON.parse(JSON.stringify(p));
    state.draftSats = (draft.satellites || []).map(function (s) { return { id: s.id, name: s.name || '', path: s.path || '', note: s.note || '' }; });
    state.entryDraft = entryToFields(draft.entry || null);
    setDrawerHead(isNew ? '新建星球' : (draft.name || draft.id), isNew ? '填写后写入 planets.json；不自动建目录' : '编辑模式：改完点「保存修改」写回 planets.json');
    var body = drawerBody;
    body.textContent = '';

    var errBox = el('p', 'form-error');
    errBox.setAttribute('role', 'alert');
    errBox.hidden = true;
    body.appendChild(errBox);
    function showErr(msg) {
      errBox.textContent = msg || '';
      errBox.hidden = !msg;
      if (msg) errBox.scrollIntoView({ block: 'nearest' });
    }

    var form = el('form', 'edit-form');
    form.noValidate = true;
    form.addEventListener('submit', function (ev) { ev.preventDefault(); saveDraft(isNew, showErr); });
    body.appendChild(form);

    form.appendChild(makeField('名称', textInput('ed-name', draft.name || '', '例如：知识库管理（最多 40 字）…', 40)));
    var idInput = textInput('ed-id', draft.id || '', '小写字母 / 数字 / 连字符，如 my-hub…', 32);
    idInput.readOnly = !isNew;
    if (!isNew) idInput.classList.add('is-readonly');
    form.appendChild(makeField(isNew ? 'id（英文）' : 'id（创建后不可改）', idInput));

    var tierSel = el('select', 'input');
    tierSel.id = 'ed-tier';
    tierSel.name = 'tier';
    [['major', '主行星'], ['standard', '行星'], ['draft', '未点亮（进柯伊伯带）']].forEach(function (t) {
      var opt = el('option', '', t[1]);
      opt.value = t[0];
      if ((draft.tier || 'standard') === t[0]) opt.selected = true;
      tierSel.appendChild(opt);
    });
    var tierRow = makeField('级别', tierSel);
    var tierHint = el('p', 'f-hint');
    tierRow.appendChild(tierHint);
    form.appendChild(tierRow);

    var pathInput = textInput('ed-path', draft.path || '', 'D:\\Projects\\…（只绑已有目录）', 0);
    form.appendChild(makeField('目录', pathInput, '不会自动建目录：填一个已存在的目录，或留空。'));

    var etypeSel = el('select', 'input');
    etypeSel.id = 'ed-etype';
    etypeSel.name = 'etype';
    [['none', '无（未点亮）'], ['folder', '目录'], ['file', '本地入口页'], ['cmd+web', '本地服务 + 网页'], ['cmd', '启动脚本'], ['obsidian', 'Obsidian 库'], ['unknown', '未核对']].forEach(function (t) {
      var opt = el('option', '', t[1]);
      opt.value = t[0];
      if (state.entryDraft.type === t[0]) opt.selected = true;
      etypeSel.appendChild(opt);
    });
    form.appendChild(makeField('入口类型', etypeSel));
    var entryArea = el('div', 'entry-area');
    form.appendChild(entryArea);
    renderEntryArea(entryArea, state.entryDraft.type, state.entryDraft);
    etypeSel.addEventListener('change', function () {
      state.entryDraft.type = etypeSel.value;
      renderEntryArea(entryArea, etypeSel.value, state.entryDraft);
    });

    // 外观
    form.appendChild(el('h3', 'drawer-section-title', '外观'));
    var colorInput = document.createElement('input');
    colorInput.type = 'color';
    colorInput.className = 'input color-input';
    colorInput.id = 'ed-color';
    colorInput.name = 'color';
    colorInput.value = /^#[0-9a-fA-F]{6}$/.test(draft.color || '') ? draft.color : '#7cc4ff';
    form.appendChild(makeField('主色', colorInput));
    var color2Input = document.createElement('input');
    color2Input.type = 'color';
    color2Input.className = 'input color-input';
    color2Input.id = 'ed-color2';
    color2Input.name = 'color2';
    color2Input.value = /^#[0-9a-fA-F]{6}$/.test((draft.look && draft.look.color2) || '') ? draft.look.color2 : '#ffffff';
    form.appendChild(makeField('次色（条纹 / 斑点 / 行星环）', color2Input));

    var sizeField = rangeField('ed-size', '大小', draft.size || 1, 0.3, 3, 0.05);
    form.appendChild(sizeField);

    var orbitField = rangeField('ed-orbit', '轨道', draft.orbit || 1, 0.6, 7.3, 0.05);
    form.appendChild(orbitField);
    var orbitInput = document.getElementById('ed-orbit');

    function syncTier() {
      var isDraft = tierSel.value === 'draft';
      orbitInput.disabled = isDraft;
      orbitField.classList.toggle('is-disabled', isDraft);
      tierHint.textContent = isDraft ? '未点亮：会被放进柯伊伯带，不占主轨道，轨道值不生效。' : '';
      var etypeNow = etypeSel.value;
      if (isDraft && etypeNow !== 'none') {
        tierHint.textContent += ' 注意：入口不是「无」时，这颗星球仍会按已点亮显示。';
      }
    }
    tierSel.addEventListener('change', syncTier);
    etypeSel.addEventListener('change', syncTier);
    syncTier();

    form.appendChild(rangeField('ed-glow', '光晕强度', draft.look && typeof draft.look.glow === 'number' ? draft.look.glow : 0.3, 0, 1, 0.05));

    var patSel = el('select', 'input');
    patSel.id = 'ed-pattern';
    patSel.name = 'pattern';
    [['plain', '纯色'], ['bands', '条纹'], ['spots', '斑点']].forEach(function (t) {
      var opt = el('option', '', t[1]);
      opt.value = t[0];
      if (((draft.look && draft.look.pattern) || 'plain') === t[0]) opt.selected = true;
      patSel.appendChild(opt);
    });
    form.appendChild(makeField('纹理', patSel));

    var ringWrap = el('label', 'check f-check');
    ringWrap.htmlFor = 'ed-ring';
    var ringChk = document.createElement('input');
    ringChk.type = 'checkbox';
    ringChk.id = 'ed-ring';
    ringChk.name = 'ring';
    ringChk.checked = !!(draft.look && draft.look.ring);
    ringWrap.appendChild(ringChk);
    ringWrap.appendChild(el('span', '', '带行星环'));
    form.appendChild(ringWrap);

    form.appendChild(makeField('备注', (function () {
      var ta = el('textarea', 'input');
      ta.id = 'ed-note';
      ta.name = 'note';
      ta.rows = 2;
      ta.maxLength = 200;
      ta.value = draft.note || '';
      return ta;
    })()));
    form.appendChild(makeField('搜索别名（逗号分隔）', textInput('ed-aliases', (draft.aliases || []).join(', '), '可留空…', 0)));

    // 卫星子模块
    form.appendChild(el('h3', 'drawer-section-title', '卫星子模块'));
    var satArea = el('div', 'sat-edit-list');
    form.appendChild(satArea);
    form.appendChild(el('p', 'f-hint', '卫星的增删改随「保存修改」一起写入；路径基准是 planets.json 里的 root，也可填绝对路径；相对路径在 root 下找不到时会再按该星球目录解析。'));
    var addSatBtn = el('button', 'mini-btn', '＋ 新增卫星');
    addSatBtn.type = 'button';
    form.appendChild(addSatBtn);

    function renderSatRows(focusIdx) {
      satArea.textContent = '';
      if (!state.draftSats.length) {
        satArea.appendChild(el('p', 'drawer-empty', '还没有卫星。'));
        return;
      }
      state.draftSats.forEach(function (s, i) {
        var box = el('div', 'sat-edit-row');
        var nameIn = textInput('ed-sat-name-' + i, s.name, '卫星名称…', 40);
        nameIn.setAttribute('aria-label', '第 ' + (i + 1) + ' 颗卫星的名称');
        nameIn.addEventListener('input', function () { s.name = nameIn.value; });
        var pathIn = textInput('ed-sat-path-' + i, s.path, '路径：相对 root 或绝对路径…', 0);
        pathIn.setAttribute('aria-label', '第 ' + (i + 1) + ' 颗卫星的路径');
        pathIn.addEventListener('input', function () { s.path = pathIn.value; });
        var del = el('button', 'mini-btn mini-danger', '移除');
        del.type = 'button';
        del.setAttribute('aria-label', '移除卫星 ' + (s.name || s.id));
        del.addEventListener('click', function () {
          if (focusSat && focusSat === s.id) focusSat = null;
          state.draftSats.splice(i, 1);
          renderSatRows();
        });
        box.appendChild(nameIn);
        box.appendChild(pathIn);
        box.appendChild(del);
        satArea.appendChild(box);
        if (focusIdx === i && nameIn.focus) { nameIn.focus(); }
      });
    }
    renderSatRows();
    addSatBtn.addEventListener('click', function () {
      state.draftSats.push({ id: 'sat-' + Math.random().toString(36).slice(2, 7), name: '', path: '', note: '' });
      renderSatRows(state.draftSats.length - 1);
    });

    var formActions = el('div', 'drawer-actions');
    var saveBtn = el('button', 'btn btn-primary', isNew ? '创建星球' : '保存修改');
    saveBtn.type = 'submit';
    saveBtn.id = 'ed-save';
    formActions.appendChild(saveBtn);
    var cancelBtn = el('button', 'btn', '取消');
    cancelBtn.type = 'button';
    cancelBtn.addEventListener('click', function () { closeDrawer(); });
    formActions.appendChild(cancelBtn);
    form.appendChild(formActions);

    if (!isNew) {
      var dangerRow = el('div', 'danger-row');
      var delPlanet = el('button', 'mini-btn mini-danger', '删除这颗星球');
      delPlanet.type = 'button';
      delPlanet.addEventListener('click', function () {
        delPlanet.hidden = true;
        confirmDelete(dangerRow, draft.id, draft.name || draft.id, function () { closeDrawer(); });
      });
      dangerRow.appendChild(delPlanet);
      body.appendChild(dangerRow);
    }
    if (!isNew && draft.locked) {
      var lockBanner = el('p', 'form-error', '这颗星球已锁定：只读、禁止删除、轨道固定。先回到「中枢设置」解锁再编辑。');
      body.insertBefore(lockBanner, form);
      Array.prototype.forEach.call(form.querySelectorAll('input, select, textarea, button'), function (c) { c.disabled = true; });
      if (cancelBtn) cancelBtn.disabled = false;
    }
  }

  function saveDraft(isNew, showErr) {
    function val(id) {
      var n = document.getElementById(id);
      return n ? String(n.value).trim() : '';
    }
    var pid = val('ed-id');
    var name = val('ed-name');
    if (!name) { showErr('名称不能为空'); document.getElementById('ed-name').focus(); return; }
    if (isNew && !/^[a-z0-9][a-z0-9-]{0,31}$/.test(pid)) {
      showErr('id 只能用小写字母、数字、连字符（如 my-hub），且不能为空');
      document.getElementById('ed-id').focus();
      return;
    }
    var etype = val('ed-etype') || 'none';
    var entry = buildEntryFromForm(etype);
    if (etype === 'obsidian' && !(entry && entry.vault)) { showErr('Obsidian 入口必须填库名（例如：知识库）'); return; }
    if (etype !== 'none' && etype !== 'unknown') {
      var hasTarget = entry && (entry.target || entry.html || entry.cmd || entry.url || entry.vault);
      if (etype !== 'cmd+web' && !hasTarget) { showErr('入口填了类型，但里面还没有填具体地址 / 路径'); return; }
      if (etype === 'cmd+web' && !(entry && (entry.url || entry.cmd))) { showErr('本地服务入口至少要填服务地址 url 或启动脚本 cmd'); return; }
    }
    for (var i = 0; i < state.draftSats.length; i++) {
      var s = state.draftSats[i];
      if (!(s.name || '').trim() || !(s.path || '').trim()) {
        showErr('第 ' + (i + 1) + ' 颗卫星还缺名称或路径，补全或移除它');
        var f = document.getElementById('ed-sat-name-' + i) || document.getElementById('ed-sat-path-' + i);
        if (f) f.focus();
        return;
      }
    }
    var aliases = val('ed-aliases').split(/[,，]/).map(function (x) { return x.trim(); }).filter(Boolean);
    var obj = {
      id: pid,
      name: name,
      tier: val('ed-tier') || 'standard',
      orbit: Number(val('ed-orbit')),
      size: Number(val('ed-size')),
      color: val('ed-color'),
      path: val('ed-path'),
      entry: entry,
      look: {
        glow: Number(val('ed-glow')),
        pattern: val('ed-pattern') || 'plain',
        ring: !!document.getElementById('ed-ring').checked,
        color2: val('ed-color2')
      },
      satellites: state.draftSats.map(function (s) {
        return { id: s.id, name: (s.name || '').trim(), path: (s.path || '').trim(), note: (s.note || '').trim() };
      }),
      note: val('ed-note'),
      aliases: aliases
    };
    var btn = document.getElementById('ed-save');
    if (btn) { btn.disabled = true; btn.textContent = '保存中…'; }
    postJson('/api/edit/planet', { planet: obj }, 12000).then(function (data) {
      setLauncherOnline(true);
      if (!data || !data.ok) {
        if (btn) { btn.disabled = false; btn.textContent = isNew ? '创建星球' : '保存修改'; }
        showErr((data && data.message) || '保存失败');
        return;
      }
      toast(data.message || '已保存', 3200);
      state.entryDraft = {};
      applyConfig(data.config);
      selectPlanet(obj.id, { push: true });
      openDrawer({ type: 'edit', planetId: obj.id });
    }).catch(function () {
      if (btn) { btn.disabled = false; btn.textContent = isNew ? '创建星球' : '保存修改'; }
      setLauncherOnline(false);
      showErr('连不上启动器：请确认「启动-太阳系.cmd」的窗口还开着');
    });
  }

  /* ---------- 面板 / 引力 ---------- */

  function setPanel(open) {
    panelEl.hidden = !open;
    mainEl.classList.toggle('with-panel', open);
    document.body.classList.toggle('has-panel', !!open);
    btnList.setAttribute('aria-expanded', open ? 'true' : 'false');
  }

  function setGravity(on) {
    state.gravity = on;
    chkGravity.checked = on;
    layers.gravity.style.display = on ? '' : 'none';
    sky.classList.toggle('gravity-on', !!on);
    legendEl.hidden = !on;
  }

  /* 柯伊伯带：默认不渲染，图例开关状态存 localStorage */
  function setKuiper(on) {
    state.kuiperOn = !!on;
    try { window.localStorage.setItem(KUIPER_KEY, on ? '1' : '0'); } catch (e) { /* 隐私模式禁用 storage 时忽略 */ }
    if (chkKuiper) chkKuiper.checked = !!on;
    computeOrbitLayout();
    buildSky();
    fitViewBox();
    if (state.selected) selectPlanet(state.selected, { push: false });
  }

  /* ---------- 初始化 ---------- */

  function isTypingTarget(ev) {
    var t = ev.target;
    if (!t) return false;
    var tag = t.tagName || '';
    if (tag === 'TEXTAREA' || tag === 'SELECT') return true;
    if (tag === 'INPUT') {
      // 复选框、滑条等非文字输入框里按 H / V / Home 仍应切工具、回默认视图
      var type = String(t.type || '').toLowerCase();
      return !(type === 'checkbox' || type === 'radio' || type === 'range' || type === 'button' || type === 'submit' || type === 'reset' || type === 'file');
    }
    return !!t.isContentEditable;
  }

  function initListeners() {
    dockEl.addEventListener('click', function (ev) {
      var btn = ev.target && ev.target.closest ? ev.target.closest('.dock-btn') : null;
      if (btn) setMode(btn.getAttribute('data-mode'));
    });
    btnNewPlanet.addEventListener('click', function () {
      if (state.mode !== 'edit') setMode('edit');
      openDrawer({ type: 'new' });
    });
    $('btn-detail-close').addEventListener('click', closeDrawer);
    if (btnNarrowView) {
      btnNarrowView.addEventListener('click', function () {
        var on = document.body.classList.toggle('narrow-list');
        btnNarrowView.setAttribute('aria-pressed', on ? 'true' : 'false');
        btnNarrowView.textContent = on ? '回到星图' : '全屏列表';
      });
    }

    btnList.addEventListener('click', function () {
      var willOpen = panelEl.hidden;
      setPanel(willOpen);
      if (willOpen && window.matchMedia('(min-width: 901px)').matches) searchEl.focus();
    });

    btnRefresh.addEventListener('click', function () {
      btnRefresh.disabled = true;
      btnRefresh.textContent = '刷新中…';
      refreshStatus().then(function () {
        btnRefresh.disabled = false;
        btnRefresh.textContent = '刷新状态';
      });
    });

    chkGravity.addEventListener('change', function () {
      setGravity(chkGravity.checked);
    });
    if (chkKuiper) chkKuiper.addEventListener('change', function () { setKuiper(chkKuiper.checked); });
    if (zoomRangeEl) {
      zoomRangeEl.addEventListener('input', function () { setZoom(Number(zoomRangeEl.value) / 100); });
    }
    $('btn-zoom-in').addEventListener('click', function () { setZoom(state.view.zoom * 1.2); });
    $('btn-zoom-out').addEventListener('click', function () { setZoom(state.view.zoom / 1.2); });
    $('btn-zoom-reset').addEventListener('click', resetView);
    stage.addEventListener('wheel', function (ev) {
      if (ev.ctrlKey) return;                       // 浏览器页内缩放（Ctrl+滚轮）留给浏览器
      if (isChromeTarget(ev)) return;
      ev.preventDefault();
      setZoom(state.view.zoom * Math.pow(1.0015, -ev.deltaY), ev.clientX, ev.clientY);
    }, { passive: false });
    stage.addEventListener('auxclick', function (ev) {
      if (ev.button !== 1) return;
      ev.preventDefault();
      if (isChromeTarget(ev)) return;       // 工具栏 / 缩放刻度上的中键不动作画布
      if (state.panMoved) { state.panMoved = false; return; }   // 刚才是「按住中键拖动平移」，不当作单击重置
      resetView();                           // 中键单击（没拖动）仍回默认视图
    });
    stage.addEventListener('mousedown', function (ev) {
      if (ev.button === 1) ev.preventDefault();
    });
    if (toolBarEl) {
      var homeBtn = $('btn-tool-home');
      if (homeBtn) homeBtn.addEventListener('click', resetView);
      toolBtns = Array.prototype.slice.call(toolBarEl.querySelectorAll('.tool-btn[data-tool]'));
      toolBtns.forEach(function (b) {
        b.addEventListener('click', function () { setTool(b.getAttribute('data-tool')); });
      });
      // role="toolbar" 的方向键漫游：左右键在按钮间移动焦点
      toolBarEl.addEventListener('keydown', function (ev) {
        if (ev.key !== 'ArrowLeft' && ev.key !== 'ArrowRight') return;
        var all = Array.prototype.slice.call(toolBarEl.querySelectorAll('.tool-btn'));
        var idx = all.indexOf(document.activeElement);
        if (idx < 0) return;
        ev.preventDefault();
        var step = ev.key === 'ArrowRight' ? 1 : -1;
        all[(idx + step + all.length) % all.length].focus();
      });
    }
    setTool(state.tool, true);
    stage.addEventListener('pointerdown', onStagePointerDown);
    stage.addEventListener('pointermove', onStagePanMove);
    stage.addEventListener('pointerup', onStagePanEnd);
    stage.addEventListener('pointercancel', onStagePanEnd);
    stage.addEventListener('lostpointercapture', onStagePanEnd);   // 拖动中指针被系统抢走时也能收尾
    stage.addEventListener('click', onStageClickCapture, true);
    stage.addEventListener('dblclick', onStageDblClickCapture, true);

    chkOnlyLit.addEventListener('change', function () {
      state.onlyLit = chkOnlyLit.checked;
      applyFilters();
    });

    var searchTimer = 0;
    searchEl.addEventListener('input', function () {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(function () {
        state.searchQ = searchEl.value;
        applyFilters();
      }, 120);
    });
    searchEl.addEventListener('keydown', function (ev) {
      if (ev.key === 'Escape') {
        if (searchEl.value) {
          searchEl.value = '';
          state.searchQ = '';
          applyFilters();
          ev.stopPropagation();
          return;
        }
        setPanel(false);
        searchEl.blur();
        ev.stopPropagation();
        return;
      }
      if (ev.key !== 'Enter') return;
      var first = null;
      state.planets.some(function (p) {
        var ref = state.rows.get(p.id);
        if (ref && !ref.tr.hidden) { first = p; return true; }
        return false;
      });
      if (first) openPlanet(first.id);
    });

    document.addEventListener('keydown', function (ev) {
      if (ev.key === 'Escape') {
        if (state.drawer) { closeDrawer(); return; }
        if (!panelEl.hidden) setPanel(false);
        return;
      }
      if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
      if (isTypingTarget(ev)) return;
      if (ev.key === '/') {
        ev.preventDefault();
        setPanel(true);
        searchEl.focus();
        return;
      }
      if (/^[1-6]$/.test(ev.key)) {
        var major = state.majors[Number(ev.key) - 1];
        if (major) {
          ev.preventDefault();
          openPlanet(major.id);
          return;
        }
      }
      if (ev.key === '+' || ev.key === '=') { ev.preventDefault(); setZoom(state.view.zoom * 1.15); return; }
      if (ev.key === '-' || ev.key === '_') { ev.preventDefault(); setZoom(state.view.zoom / 1.15); return; }
      if (ev.key === '0') { ev.preventDefault(); resetView(); return; }
      if (ev.key === 'Home') { ev.preventDefault(); resetView(); return; }
      var lk = String(ev.key || '').toLowerCase();
      if (lk === 'v') { ev.preventDefault(); if (!ev.repeat) setTool('select'); return; }
      if (lk === 'h') { ev.preventDefault(); if (!ev.repeat) setTool('hand'); return; }
    });

    stage.addEventListener('pointermove', function (ev) {
      if (state.tipFor) placeTip(ev.clientX, ev.clientY);
    });

    document.addEventListener('visibilitychange', function () {
      if (document.hidden) stopLoop();
      else startLoop();
    });

    var mq = window.matchMedia('(prefers-reduced-motion: reduce)');
    var onMq = function () {
      state.reduced = mq.matches;
      if (state.reduced) stopLoop();
      startLoop();
    };
    if (mq.addEventListener) mq.addEventListener('change', onMq);
    state.reduced = mq.matches;

    if (window.ResizeObserver) {
      var ro = new ResizeObserver(function () {
        if (state.resizeRaf) return;
        state.resizeRaf = requestAnimationFrame(function () {
          state.resizeRaf = 0;
          fitViewBox();
        });
      });
      ro.observe(stage);
    } else {
      window.addEventListener('resize', function () {
        if (state.resizeRaf) return;
        state.resizeRaf = requestAnimationFrame(function () {
          state.resizeRaf = 0;
          fitViewBox();
        });
      });
    }
  }

  function applySystemTitle() {
    var sysCfg = (state.cfg && state.cfg.system) || {};
    var title = sysCfg.title || '太阳系';
    var h1 = document.querySelector('.brand h1');
    if (h1) h1.textContent = title;
    document.title = title + ' · 中枢总入口';
  }

  function applyConfig(cfg) {
    state.cfg = cfg;
    state.planets = (cfg.planets || []).slice().sort(function (a, b) {
      var ka = isKuiper(a) ? 1 : 0;
      var kb = isKuiper(b) ? 1 : 0;
      if (ka !== kb) return ka - kb;
      return (a.orbit || 0) - (b.orbit || 0);
    });
    state.majors = visPlanets().filter(function (p) { return p.tier === 'major'; }).slice(0, 6);
    state.byId = new Map();
    state.planets.forEach(function (p) { state.byId.set(p.id, p); });
    var sysCfg = cfg.system || {};
    var subLabel = sysCfg.subtitle || cfg.label || '';
    machineLabel.textContent = (subLabel ? subLabel + ' · ' : '') + visPlanets().length + ' 个中枢';
    applySystemTitle();
    if (kuiperLabelEl) {
      var kuiperCount = visPlanets().filter(function (p) { return isKuiper(p); }).length;
      kuiperLabelEl.textContent = '柯伊伯带（' + kuiperCount + '）';
    }
    if (chkKuiper) chkKuiper.checked = !!state.kuiperOn;
    computeOrbitLayout();
    buildSky();
    buildRows();
    buildPaletteLegend();
    fitViewBox();
    updateRows();
    updateBadges();
    updateRecent();
    updateMeta();
    setGravity(state.gravity);
    if (state.selected) {
      if (!state.byId.has(state.selected) || state.byId.get(state.selected).hidden) {
        state.selected = null;
        currentEl.hidden = true;
      } else {
        var a = state.angles.get(state.selected);
        if (a) {
          a.group.classList.add('is-selected');
          if (a.orbit) a.orbit.classList.add('is-selected');
        }
        var ref = state.rows.get(state.selected);
        if (ref) ref.tr.classList.add('is-selected');
      }
    }
    applyFilters();
  }

  function init(cfg, runtime, jobs, recent, metrics) {
    state.runtime = runtime || {};
    state.jobs = jobs || {};
    state.recent = recent || [];
    state.metrics = metrics || [];
    state.selected = null;
    applyConfig(cfg);
    startLoop();

    var params = new URLSearchParams(location.search);
    var wantMode = params.get('mode');
    if (wantMode && MODE_HINT[wantMode] && wantMode !== 'run') setMode(wantMode);
    var pid = params.get('p');
    if (pid && state.byId.has(pid) && !state.byId.get(pid).hidden) {
      selectPlanet(pid, { push: false, scroll: true });
      if (state.mode === 'preview') openDrawer({ type: 'preview', planetId: pid });
      else if (state.mode === 'edit') openDrawer({ type: 'edit', planetId: pid });
    }

    setInterval(function () {
      if (!document.hidden) refreshStatus();
    }, STATUS_EVERY_MS);
  }

  function boot() {
    sky = $('sky');
    stage = document.querySelector('.stage');
    tip = $('tip');
    toastEl = $('toast');
    searchEl = $('search');
    rowsEl = $('hub-rows');
    metaEl = $('panel-meta');
    emptyEl = $('panel-empty');
    legendEl = $('gravity-legend');
    paletteLegendEl = $('palette-legend');
    recentEl = $('recent');
    panelEl = $('hub-panel');
    mainEl = document.querySelector('.main');
    btnList = $('btn-list');
    btnRefresh = $('btn-refresh');
    chkGravity = $('chk-gravity');
    chkOnlyLit = $('chk-only-lit');
    machineLabel = $('machine-label');
    currentEl = $('current-planet');
    launcherEl = $('launcher-state');
    launcherTextEl = $('launcher-text');
    verBannerEl = $('ver-banner');
    appVerEl = $('app-ver');
    if (appVerEl) appVerEl.textContent = VERSION_LABEL;
    drawerEl = $('detail-panel');
    drawerTitle = $('detail-title');
    drawerSub = $('detail-sub');
    drawerBody = $('detail-body');
    dockEl = $('mode-dock');
    dockHint = $('mode-hint');
    btnNewPlanet = $('btn-new-planet');
    btnNarrowView = $('btn-narrow-view');
    toolBarEl = $('tool-bar');
    chkKuiper = $('chk-kuiper');
    kuiperLabelEl = $('kuiper-label');
    zoomRangeEl = $('zoom-range');
    zoomValEl = $('zoom-val');
    try { state.kuiperOn = window.localStorage.getItem(KUIPER_KEY) === '1'; } catch (e) { state.kuiperOn = false; }
    try { state.toolbarOn = window.localStorage.getItem(TOOLBAR_KEY) === '1'; } catch (e) { state.toolbarOn = false; }
    if (toolBarEl) toolBarEl.hidden = !state.toolbarOn;
    document.body.classList.toggle('has-panel', !panelEl.hidden);

    initListeners();

    checkVersion();
    requestJson('/api/state', { cache: 'no-store' }, 8000)
      .then(function (data) {
        if (!data || !data.config) throw new Error('bad state');
        setLauncherOnline(true);
        state.lastCheck = Date.parse(data.now) || Date.now();
        init(data.config, data.runtime, data.jobs, data.recent, data.metrics);
        state.lastStatusSig = JSON.stringify([state.runtime, state.jobs, state.recent]);
        updateMeta();
      })
      .catch(function () {
        setLauncherOnline(false);
        stage.insertAdjacentHTML('afterbegin', '<p class="legend" style="left:16px;top:16px;text-align:left;color:#fca5a5">读不到 planets.json：请用「启动-太阳系.cmd」启动后再打开此页面。</p>');
      });
  }

  document.addEventListener('DOMContentLoaded', boot);
})();