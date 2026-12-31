/* SPDX-License-Identifier: MIT */
(function () {
  'use strict';

  var NS = 'http://www.w3.org/2000/svg';
  var APP_VERSION = '0.1.7';
  var APP_BUILD = 'Build-261230.22';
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
  var ORBIT_PAUSE_KEY = 'solar.pause';   // 「暂停公转」总开关（批 17 R4-15）
  var HOVER_PAUSE_KEY = 'solar.hoverpause';   // 「悬停暂停公转」可选项，默认关（批 17 修补）
  var SORT_RECENT_KEY = 'solar.sortrecent';   // 批 20 R4-25：列表按「最近 / 常用」排序开关（默认关）
  var PV_SAT_KEY = 'solar.pvsat';       // 星球视图子卫星点大小默认值（px）
  var SAT_SIZES_KEY = 'solar.satsizes'; // 星球视图单颗卫星点大小覆盖（JSON：{"行星id:卫星id": px}，批 17 修补）
  var PV_SAT_MIN = 12;                  // 批 17 修补：下限 12px
  var PV_SAT_MAX = 64;                  // 批 17 修补：上限放大到 64px
  var PV_SAT_DEFAULT = 32;              // 批 17 修补：默认 32px
  var STAR_CELL = 500;            // 星空按 500×500 世界坐标分格：同格星点恒定，缩放/平移不重排
  var STAR_PER_CELL = 35;         // 每格星数（约 0.00014 颗/世界坐标平方，与原基视野密度一致）

  var fmtClock = new Intl.DateTimeFormat('zh-CN', { hour: '2-digit', minute: '2-digit' });
  var fmtDateTime = new Intl.DateTimeFormat('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });

  var state = {
    cfg: null,
    runtime: {},
    jobs: {},
    recent: [],
    metrics: [],
    metricsAt: 0,            // 批 22 P3：上次拿到全量 metrics 的时间（轮询期间每分钟补拉一次）
    fixedR: new Map(),
    selected: null,
    gravity: false,
    kuiperOn: false,
    view: { zoom: 1, cx: CX, cy: CY },
    tool: 'select',
    toolbarOn: false,
    satSize: PV_SAT_DEFAULT,
    satSizes: {},          // 单颗卫星点大小覆盖（键 "行星id:卫星id" → px，批 17 修补）
    hoverPauseOn: false,   // 悬停 / 聚焦暂停公转：默认关，用户可在中枢设置打开（批 17 修补）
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
    sortRecent: false,       // 批 20 R4-25：按最近 / 常用排序（localStorage solar.sortrecent，默认关）
    dupMap: null,            // 批 20 R4-25：重复路径提示（id → 共用路径的其它星球名数组）
    launcherOnline: null,
    lastStatusSig: '',
    lastCheck: 0,
    vb: { x: 0, y: 0, w: 1000, h: 1000 },
    scale: 1,
    labelFs: 13,
    watching: new Map(),
    pollTimer: 0,
    refreshing: null,
    refreshingForce: null,   // 手动「刷新状态」单独的 promise，不与轮询共用（批 17 R4-12）
    statusStale: null,       // /api/status 失败时记 { at, reason }，保留上一份数据（批 17 R4-12）
    resizeRaf: 0,
    mode: 'run',
    remote: false,
    remoteAllow: [],
    touchUi: false,
    zoomTouched: false,
    pinch: null,
    touchPoints: new Map(),
    gateShown: false,
    drawer: null,
    drawerStatusEl: null,
    drawerTrigger: null,     // 打开抽屉前的焦点元素，关闭时回焦（批 17 R4-14）
    editDirty: false,        // 编辑表单有未保存修改（批 17 R4-13）
    leaveBox: null,          // 编辑未保存就地确认条（.confirm-box，批 17 R4-13）
    visibleCount: -1,        // 列表最终可见行数，计数 / 空状态 / aria-live 共用（批 17 R4-17）
    pathsBad: [],            // 路径健康检查结果（/api/state 的 pathsBad[]，批 18 R4-20）
    usageEnabled: true,      // 使用统计是否开启（服务端 usage-events.json 的 enabled，批 19 R4-21）
    usageEvents: [],         // 使用统计事件（GET /api/usage，设置页查看 / 导出）
    lastUsageQ: '',          // 上一次记过 search 事件的关键词（去重，不存词）
    orbitPaused: false,      // 「暂停公转」总开关（localStorage solar.pause，R4-15）
    hoverPause: new Set(),   // 悬停 / 键盘聚焦暂停公转的行星 id 集合（R4-15）
    bhConfirmFocus: null,    // 黑洞世界内确认框的触发按钮（Esc 关确认后回焦，R4-14）
    draftSats: [],
    entryDraft: {},
    planetView: null,
    pvClickTimer: 0,
    pvClickId: null,
    kuiperTimer: 0,
    drag: null,          // 拖拽改轨（编辑模式按住星球拖）
    dragEndAt: 0,        // 刚拖完 300ms 内拦 click（不误开抽屉）
    fx: null,            // 落位 / 回弹 / 流放飞出 的逐帧位置
    exileBox: null,      // 就地流放确认条
    dropBox: null,       // 就地「丢入黑洞」确认条
    bh: { view: false, tab: 'trash' },   // 黑洞世界（同页全屏视图）
    bhDock: { shown: false, hideTimer: 0, dustRaf: 0, dustPhase: 0, fast: false, pulseTimer: 0 }
  };

  var sky, stage, tip, toastEl, searchEl, rowsEl, metaEl, emptyEl, legendEl, paletteLegendEl, recentEl, panelEl, mainEl, btnList, btnRefresh, chkGravity, chkOnlyLit, machineLabel, currentEl, launcherEl, launcherTextEl;
  var verBannerEl, appVerEl;
  var zoomTrackEl, zoomThumbEl, zoomValEl, chkKuiper, kuiperLabelEl, moreKuiperLabel;
  var moreBtn, morePanelEl, moreGravity, moreKuiper, moreRefresh, moreList, moreNarrow, moreVer;
  var chkOrbitPause, moreOrbitPause;
  var pvEl, pvGlobeEl, pvCanvas, pvSvgEl, pvNameEl, pvSubEl, pvHintEl, pvNoglEl, pvOpenBtn, pvResetBtn, pvBackBtn, pvSpinBtn;
  var pvSkyEl, pvGlowEl, pvRingSvg, pvRingBackEl, pvRingFrontEl, pvRingFrontPoly, pvRingBackPoly, pvMobileEl;
  var pvSatsSvg, pvMarkersEl, pvResEl, pvTipEl;   // 子卫星轨道 svg / 球面资源点层 / 左下 chips / 星球视图气泡
  var toolBarEl, toolBtns = [];
  var dragHintEl;
  var bhDockEl, bhWorldEl, bhListEl, bhBlankEl, bhCountTrash, bhCountExile, bhTabTrash, bhTabExile, bhEmptyBtn, bhBackBtn;
  var drawerEl, drawerTitle, drawerSub, drawerBody, dockEl, dockHint, btnNewPlanet, btnNarrowView;
  var gateEl, gateForm, gateCodeInput, gateErrEl, gateSubmitEl, remoteBadgeEl;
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

  /* 隐藏项只在「中枢设置」里可见，星图 / 列表 / 搜索 / 最近打开全部按可见名单过滤；流放（exile）同样不出现，仍保留在 planets.json 里，可在黑洞世界 › 流放区召回 */
  function visPlanets() {
    return state.planets.filter(function (p) { return !p.hidden && !p.exile; });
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
      color2: l.color2 || '',
      custom: typeof l.custom === 'string' && /^tex\/[a-z0-9-]+\.(png|jpg|webp)$/.test(l.custom) ? l.custom : ''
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

  /* 自定义贴图（材质球）——主图 bodyG 里底圆之后、纹理之前铺一张方图，裁在圆内随自转；不接 <pattern> */
  function appendLookTexture(parent, p, pr, lk) {
    if (!lk.custom) return;
    var img = svgEl('image', {
      'class': 'body-tex',
      href: lk.custom,
      x: (-pr).toFixed(1),
      y: (-pr).toFixed(1),
      width: (pr * 2).toFixed(1),
      height: (pr * 2).toFixed(1),
      preserveAspectRatio: 'xMidYMid slice'
    });
    img.style.setProperty('--spin', (9 + ((p.orbit || 1) * 2.2)).toFixed(1) + 's');
    parent.appendChild(img);
  }

  var texBallSeq = 0;   // 材质球 clipPath 的唯一序号（多处同时画不互抢 clip）

  /* 编辑抽屉「贴图」块的 72×72 材质球预览（实时反映 色 / 纹理 / 贴图 / 行星环 / 光晕） */
  function drawTexBall(host, p) {
    if (!host) return;
    host.textContent = '';
    var lk = lookOf(p);
    var pr = 48;
    var svg = svgEl('svg', { viewBox: '-100 -100 200 200', 'aria-hidden': 'true', focusable: 'false' });
    var defs = svgEl('defs');
    texBallSeq += 1;
    var clipId = 'texball-clip-' + texBallSeq;
    var clip = svgEl('clipPath', { id: clipId });
    clip.appendChild(svgEl('circle', { r: String(pr) }));
    defs.appendChild(clip);
    svg.appendChild(defs);
    svg.appendChild(svgEl('circle', {
      r: (pr * (1.35 + lk.glow * 0.9)).toFixed(1),
      fill: planetColor(p),
      opacity: (0.06 + lk.glow * 0.24).toFixed(2)
    }));
    appendLookStroke(svg, p, pr, lk, lk.color2);
    var g = svgEl('g', { 'clip-path': 'url(#' + clipId + ')' });
    g.appendChild(svgEl('circle', { r: String(pr), fill: planetColor(p) }));
    appendLookTexture(g, p, pr, lk);
    appendLookPattern(g, p, pr, lk);
    svg.appendChild(g);
    host.appendChild(svg);
  }

  function planetColor(p) {
    if (p.color) return p.color;
    var tiers = (state.cfg && state.cfg.tiers) || {};
    if (tiers[p.tier] && tiers[p.tier].color) return tiers[p.tier].color;
    return DEFAULT_COLOR[p.tier] || DEFAULT_COLOR.standard;
  }

  /* 状态语义：只有 在线 / 离线 / 未点亮 / 未知（启动中是过程态） */

  function statusOf(p, rt, job) {
    if (job && job.state === 'starting') return { text: '启动中', kind: 'busy', hint: '正在拉起服务，稍候' };
    if (!p.entry || p.tier === 'draft') return { text: '未点亮', kind: 'draft', hint: '空目录或尚未启用' };
    var e = p.entry;
    if (e.type === 'unknown') return { text: '未知', kind: 'unknown', hint: '入口还没核对，先在 planets.json 里补齐' };
    if (typeof rt === 'string') {   // 手机端只拿状态枚举（up / down / unknown / draft / error）
      if (rt === 'up') return { text: '在线', kind: 'up', hint: e.url ? '服务在运行' : '本地入口可用' };
      if (rt === 'down') return { text: '离线', kind: 'down', hint: e.url ? '服务没在运行' : '入口当前不可用' };
      if (rt === 'error') return { text: '未知', kind: 'unknown', hint: '状态暂时拿不到，稍后再看' };
      return { text: '未知', kind: 'unknown', hint: '状态未知' };
    }
    if (rt && rt.exists === false) return { text: '离线', kind: 'down', hint: '配置路径不存在' };
    if (e.url) {
      if (rt && rt.up === true) {
        // 批 20 R4-26：可选 healthUrl 检查——端口亮但页面不可用给明确文案
        if (rt.health === false) return { text: '不可用', kind: 'down', hint: '端口亮但页面不可用（healthUrl 健康检查没通过）' };
        return { text: '在线', kind: 'up', hint: '服务在运行' };
      }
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

  /* 手机端按 ID 授权——默认只放行目录 / 文件 / 网页入口，remote.allow 里的 ID 可遥控 */
  function remoteOpenAllowed(p) {
    if (!p) return false;
    if ((state.remoteAllow || []).indexOf(p.id) !== -1) return true;
    var t = p.entry && p.entry.type;
    return t === 'folder' || t === 'file' || t === 'url';
  }

  function remoteSunAllowed() {
    if ((state.remoteAllow || []).indexOf('sun') !== -1) return true;
    var sd = state.cfg && state.cfg.sun && state.cfg.sun.dblclick;
    var t = sd && sd.type;
    return t === 'folder' || t === 'file' || t === 'url';
  }

  function isRemoteBlocked(p) {
    if (!state.remote || !p) return false;
    if (!p.entry || !p.entry.type || p.entry.type === 'unknown') return false;
    return !remoteOpenAllowed(p);
  }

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

  /* 缩放滑块（自定义 pointer 滑块）状态同步 */
  function zoomTrackFraction(z) {
    return clamp((z - ZOOM_MIN) / (ZOOM_MAX - ZOOM_MIN), 0, 1);
  }

  function syncZoomSlider(z) {
    var v = Math.round(z * 100);
    if (zoomValEl) zoomValEl.textContent = v + '%';
    if (zoomTrackEl) {
      zoomTrackEl.setAttribute('aria-valuenow', String(v));
      zoomTrackEl.setAttribute('aria-valuetext', v + '%');
    }
    if (zoomThumbEl) zoomThumbEl.style.setProperty('--zt', zoomTrackFraction(z).toFixed(3));
  }

  function zoomFromSliderY(clientY) {
    if (!zoomTrackEl) return;
    var rect = zoomTrackEl.getBoundingClientRect();
    var pad = 9;                       // 与 .zoom-thumb 的 9px 上下留边一致：拇指中心贴指针
    var t = 1 - clamp((clientY - rect.top - pad) / Math.max(1, rect.height - pad * 2), 0, 1);
    setZoom(ZOOM_MIN + t * (ZOOM_MAX - ZOOM_MIN));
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
    var minFs = state.touchUi ? 13 : 11;
    state.labelFs = clamp(minFs / state.scale, minFs, 26);
    sky.style.setProperty('--label-fs', state.labelFs.toFixed(1) + 'px');
    var minSunFs = state.touchUi ? 14 : 12;
    sky.style.setProperty('--sun-fs', clamp(minSunFs / state.scale, minSunFs, 26).toFixed(1) + 'px');

    // 触屏：热区按屏幕像素放大（44–48px 量级），方便手指点
    var hitMin = state.touchUi ? 26 : 24;
    var hitR = clamp(hitMin / state.scale, hitMin, state.touchUi ? 60 : 44);
    var satHitR = clamp((state.touchUi ? 14 : 10) / state.scale, state.touchUi ? 12 : 9, state.touchUi ? 22 : 16);
    state.planets.forEach(function (p) {
      var a = state.angles.get(p.id);
      if (!a) return;
      a.hit.setAttribute('r', hitR.toFixed(1));
      a.sats.forEach(function (s) { s.hit.setAttribute('r', satHitR.toFixed(1)); });
    });
    syncZoomSlider(z);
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
    state.stageRect = null;     // 舞台尺寸变了（抽屉开合 / 窗口缩放 / 手机顶栏折叠）→ 缓存的 rect 作废
    var w = Math.max(1, rect.width);
    var h = Math.max(1, rect.height);
    var ratio = w / h;
    var world = state.worldSpan || 1000;
    state.fit = { w: ratio >= 1 ? world * ratio : world, h: ratio >= 1 ? world : world / ratio };
    if (!state.zoomTouched) state.view.zoom = baseZoom();
    state.view.cx = CX;
    state.view.cy = CY;
    applyView();
    scheduleStars();
  }

  /* 以指针所在世界坐标为锚缩放（0.5×–2.5×） */
  function setZoom(z, clientX, clientY) {
    state.zoomTouched = true;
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
    state.zoomTouched = false;
    state.view.zoom = baseZoom();
    state.view.cx = CX;
    state.view.cy = CY;
    applyView();
    scheduleStars();
  }

  /* 窄屏默认放大一点（≤620px 用 1.5×）：星球热区与标签才够手指点 */
  function baseZoom() {
    var rect = stage.getBoundingClientRect();
    return rect.width && rect.width <= 620 ? 1.5 : 1;
  }

  /* 工具栏、缩放刻度等界面控件上的指针事件不当作画布操作 */
  function isChromeTarget(ev) {
    return !!(ev.target && ev.target.closest && ev.target.closest('.zoom-ctl, .tool-bar, .bh-dock'));
  }

  function setTool(t, silent) {
    if (t !== 'select' && t !== 'hand') return;
    var same = state.tool === t;
    state.tool = t;
    if (stage) {
      stage.classList.toggle('tool-hand', t === 'hand');
    }
    if (pvEl) pvEl.classList.toggle('tool-hand', t === 'hand');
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

  /* 批 17 修补：子卫星点大小（默认 32px，可调 12–64px）——
     - 默认值存 solar.pvsat（中枢设置 / 星球视图「全部卫星 · 默认」共用）
     - 每颗卫星可单独覆盖，存 solar.satsizes（键 "行星id:卫星id"）
     - 都只影响本机显示（localStorage），不改 planets.json */
  function applyPvSatSize() {
    if (!document.documentElement) return;
    document.documentElement.style.setProperty('--pv-sat-dot', state.satSize + 'px');
  }

  function setPvSatSize(v, silent) {
    var n = Math.round(Number(v));
    if (!isFinite(n)) n = PV_SAT_DEFAULT;
    state.satSize = clamp(n, PV_SAT_MIN, PV_SAT_MAX);
    try { window.localStorage.setItem(PV_SAT_KEY, String(state.satSize)); } catch (e) { /* 隐私模式忽略 */ }
    applyPvSatSize();
    if (state.planetView) pvSatPanelSync();
    var uiRange = document.getElementById('ui-sat-size');
    if (uiRange && Number(uiRange.value) !== state.satSize) {
      uiRange.value = String(state.satSize);
      var uiOut = document.querySelector('output[for="ui-sat-size"]');
      if (uiOut) uiOut.textContent = String(state.satSize);
    }
    if (!silent && state.planetView) toast('子卫星默认大小：' + state.satSize + ' px', 1600);
  }

  function loadSatSizes() {
    state.satSizes = {};
    try {
      var raw = window.localStorage.getItem(SAT_SIZES_KEY);
      if (!raw) return;
      var obj = JSON.parse(raw);
      if (!obj || typeof obj !== 'object') return;
      Object.keys(obj).forEach(function (k) {
        var n = Math.round(Number(obj[k]));
        if (isFinite(n)) state.satSizes[k] = clamp(n, PV_SAT_MIN, PV_SAT_MAX);
      });
    } catch (e) { state.satSizes = {}; }
  }

  function saveSatSizes() {
    try { window.localStorage.setItem(SAT_SIZES_KEY, JSON.stringify(state.satSizes)); } catch (e) { /* 隐私模式忽略 */ }
  }

  function satSizeKey(pid, sid) { return String(pid) + ':' + String(sid); }

  /* 某颗卫星当前生效的点径（px）：单独设定优先，否则跟随默认 */
  function satSizeOf(pid, sid) {
    var k = satSizeKey(pid, sid);
    return Object.prototype.hasOwnProperty.call(state.satSizes, k) ? state.satSizes[k] : state.satSize;
  }

  function applySatDotStyle(dot, pid, sid) {
    if (!dot || !dot.style) return;
    var k = satSizeKey(pid, sid);
    if (Object.prototype.hasOwnProperty.call(state.satSizes, k)) dot.style.setProperty('--pv-sat-dot', state.satSizes[k] + 'px');
    else dot.style.removeProperty('--pv-sat-dot');
  }

  /* 单颗卫星大小：只改本机覆盖值 + 当前星球视图里的那颗点 + 面板读数 */
  function setSatSizeOverride(pid, sid, v) {
    var n = Math.round(Number(v));
    if (!isFinite(n)) n = state.satSize;
    n = clamp(n, PV_SAT_MIN, PV_SAT_MAX);
    state.satSizes[satSizeKey(pid, sid)] = n;
    saveSatSizes();
    var pv = state.planetView;
    if (pv) {
      (pv.satEls || []).forEach(function (se) {
        if (se && se.sat && se.sat.id === sid) applySatDotStyle(se.dot, pid, sid);
      });
    }
    pvSatPanelSync();
  }

  /* 「本星球恢复默认」：清掉这颗行星全部单颗覆盖，回落到默认值 */
  function clearSatSizesForPlanet(pid) {
    var prefix = String(pid) + ':';
    Object.keys(state.satSizes).forEach(function (k) {
      if (k.indexOf(prefix) === 0) delete state.satSizes[k];
    });
    saveSatSizes();
    var pv = state.planetView;
    if (pv && pv.id === pid) {
      (pv.satEls || []).forEach(function (se) { if (se && se.dot) se.dot.style.removeProperty('--pv-sat-dot'); });
    }
    pvSatPanelSync();
  }

  /* 手机触屏手势：双指缩放 / 单指平移 / 轻点仍算点击 */

  function touchDist(a, b) {
    var dx = a.x - b.x;
    var dy = a.y - b.y;
    return Math.sqrt(dx * dx + dy * dy);
  }

  function touchMid(a, b) {
    return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
  }

  function touchValues() {
    var pts = [];
    state.touchPoints.forEach(function (p) { pts.push(p); });
    return pts;
  }

  function onTouchDown(ev) {
    state.touchPoints.set(ev.pointerId, { x: ev.clientX, y: ev.clientY });
    var pts = touchValues();
    if (pts.length >= 2) {
      // 第二根手指落下：进入双指缩放，放弃单指平移
      if (state.pan) {
        try { stage.releasePointerCapture(state.pan.id); } catch (e) { /* 忽略 */ }
      }
      state.pan = null;
      stage.classList.remove('is-panning');
      state.pinch = { d: touchDist(pts[0], pts[1]), mid: touchMid(pts[0], pts[1]) };
      hideTip();
      try { stage.setPointerCapture(ev.pointerId); } catch (e) { /* 忽略 */ }
      return;
    }
    if (pts.length === 1) {
      // 单指先当「可能的拖动」：不 preventDefault、不抢捕获，轻点仍要能点到星球
      state.pan = {
        id: ev.pointerId, button: 0, touch: true,
        startX: ev.clientX, startY: ev.clientY,
        lastX: ev.clientX, lastY: ev.clientY,
        moved: false
      };
      state.panMoved = false;
    }
  }

  function onTouchPinchMove() {
    var pinch = state.pinch;
    if (!pinch) return;
    var pts = touchValues();
    if (pts.length < 2) return;
    var d = touchDist(pts[0], pts[1]);
    var mid = touchMid(pts[0], pts[1]);
    if (pinch.d > 0 && d > 0) {
      setZoom(state.view.zoom * (d / pinch.d), mid.x, mid.y);
    }
    var rect = stage.getBoundingClientRect();
    var kx = state.vb.w / Math.max(1, rect.width);
    var ky = state.vb.h / Math.max(1, rect.height);
    state.view.cx -= (mid.x - pinch.mid.x) * kx;
    state.view.cy -= (mid.y - pinch.mid.y) * ky;
    pinch.d = d;
    pinch.mid = mid;
    applyView();
    scheduleStars();
  }

  function onStagePointerDown(ev) {
    if (isChromeTarget(ev)) return;
    if (ev.pointerType === 'touch') { onTouchDown(ev); return; }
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
    if (ev.pointerType === 'touch') {
      if (state.touchPoints.has(ev.pointerId)) {
        state.touchPoints.set(ev.pointerId, { x: ev.clientX, y: ev.clientY });
      }
      if (state.pinch) { onTouchPinchMove(); return; }
    }
    var pan = state.pan;
    if (!pan || ev.pointerId !== pan.id) return;
    var dx = ev.clientX - pan.lastX;
    var dy = ev.clientY - pan.lastY;
    var threshold = pan.touch ? 10 : 4;
    if (!pan.moved && Math.abs(ev.clientX - pan.startX) + Math.abs(ev.clientY - pan.startY) > threshold) {
      pan.moved = true;
      if (pan.touch) {
        stage.classList.add('is-panning');
        try { stage.setPointerCapture(ev.pointerId); } catch (e) { /* 忽略 */ }
      }
    }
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
    if (ev.pointerType === 'touch') {
      state.touchPoints.delete(ev.pointerId);
      if (state.pinch) {
        if (state.touchPoints.size < 2) {
          state.pinch = null;
          state.pan = null;
          stage.classList.remove('is-panning');
          try { stage.releasePointerCapture(ev.pointerId); } catch (e) { /* 忽略 */ }
          state.panEndAt = Date.now();
        }
        return;
      }
    }
    var pan = state.pan;
    if (!pan || ev.pointerId !== pan.id) return;
    state.pan = null;
    stage.classList.remove('is-panning');
    try { stage.releasePointerCapture(ev.pointerId); } catch (e) { /* 忽略 */ }
    if (pan.moved) state.panEndAt = Date.now();
  }

  /* 手形工具下，点击星图不应触发星球打开（捕获阶段拦下）；刚拖完的 click 也拦（别误开抽屉） */
  function onStageClickCapture(ev) {
    if (isChromeTarget(ev)) return;
    if (ev.target && ev.target.closest && ev.target.closest('.stage-confirm')) return;   // 流放确认条按钮照常可点
    if (Date.now() - state.panEndAt < 300 || Date.now() - state.dragEndAt < 300) {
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

  var DRAG_THRESHOLD = 5;     // 鼠标移动超过 5px 才算拖（小于它仍是点击开抽屉）
  var DRAG_OUT_PAD = 12;      // 带外判定：指针世界半径 R ≥ kin − 12
  var ORBIT_TWEEN_MS = 300;   // 落位 / 补位动画时长

  /* cubic-bezier(0.22, 1, 0.36, 1) 的 JS 版（与 CSS 落位曲线同款） */
  var dragEase = (function () {
    var x1 = 0.22, y1 = 1, x2 = 0.36, y2 = 1;
    return function (t) {
      if (t <= 0) return 0;
      if (t >= 1) return 1;
      var lo = 0, hi = 1, mid = 0.5, bx = 0;
      for (var i = 0; i < 22; i++) {
        mid = (lo + hi) / 2;
        bx = ((1 - 3 * x2 + 3 * x1) * mid + (3 * x2 - 6 * x1)) * mid * mid + 3 * x1 * mid;
        if (bx < t) lo = mid; else hi = mid;
      }
      var m = (lo + hi) / 2;
      return ((1 - 3 * y2 + 3 * y1) * m + (3 * y2 - 6 * y1)) * m * m + 3 * y1 * m;
    };
  })();

  function clientToWorld(clientX, clientY) {
    if (sky && sky.getScreenCTM && sky.createSVGPoint) {
      try {
        var ctm = sky.getScreenCTM();
        if (ctm) {
          var pt = sky.createSVGPoint();
          pt.x = clientX;
          pt.y = clientY;
          var w = pt.matrixTransform(ctm.inverse());
          if (isFinite(w.x) && isFinite(w.y)) return { x: w.x, y: w.y };
        }
      } catch (e) { /* 回退到 viewBox 换算 */ }
    }
    var rect = stage.getBoundingClientRect();
    return {
      x: state.vb.x + (clientX - rect.left) / Math.max(1, rect.width) * state.vb.w,
      y: state.vb.y + (clientY - rect.top) / Math.max(1, rect.height) * state.vb.h
    };
  }

  /* 能拖：编辑模式 + 选取工具 + 主轨道 + 未锁定（手机端 / 触屏 / 预览运行 / 手形工具都不参与） */
  function planetDragAllowed(p) {
    return !!(p && state.mode === 'edit' && state.tool === 'select' && !state.remote && !state.touchUi
      && !state.planetView && !isKuiper(p) && !p.hidden && !p.exile && !p.locked);
  }

  /* 同段（tier）主轨槽位：按 orbit 升序；idx 就是该段第几轨（0 起） */
  function dragSlotsOf(tier) {
    var list = visPlanets().filter(function (q) { return !isKuiper(q) && q.tier === tier; })
      .slice().sort(function (a, b) { return (Number(a.orbit) || 0) - (Number(b.orbit) || 0); });
    return list.map(function (q, idx) {
      return {
        idx: idx,
        id: q.id,
        name: q.name,
        orbit: Number(q.orbit) || 0,
        r: state.orbitR.get(q.id) || orbitRadius(q.orbit),
        orbitEl: state.orbits.get(q.id) || null
      };
    });
  }

  /* 锁定 = 固定轨道、不参与重排：同段里有锁定星球时这一段不许拖 */
  function dragTierLocked(tier) {
    return visPlanets().some(function (q) { return !isKuiper(q) && q.tier === tier && q.locked; });
  }

  function dragSetDropHighlight(slot) {
    var drag = state.drag;
    if (!drag) return;
    if (drag.hlEl && (!slot || slot.orbitEl !== drag.hlEl)) {
      drag.hlEl.classList.remove('is-drop');
      drag.hlEl = null;
    }
    if (slot && slot.orbitEl && drag.hlEl !== slot.orbitEl) {
      slot.orbitEl.classList.add('is-drop');
      drag.hlEl = slot.orbitEl;
    }
  }

  function showDragHint(ev, text, out) {
    if (!dragHintEl) return;
    dragHintEl.textContent = text;
    dragHintEl.classList.toggle('is-out', !!out);
    var rect = (state.drag && state.drag.rect) ? state.drag.rect : stage.getBoundingClientRect();
    dragHintEl.style.left = (ev.clientX - rect.left) + 'px';
    dragHintEl.style.top = (ev.clientY - rect.top) + 'px';
    // 指针贴近舞台底部时提示条翻到上方（否则被 .stage 的 overflow:hidden 裁掉）
    dragHintEl.classList.toggle('is-up', (ev.clientY - rect.top) > rect.height - 64);
    dragHintEl.hidden = false;
  }

  function hideDragHint() {
    if (dragHintEl) dragHintEl.hidden = true;
  }

  function onPlanetDragDown(ev, pid) {
    if (state.drag) return;
    if (ev.pointerType === 'touch' || ev.button !== 0) return;
    if (ev.target && ev.target.closest && ev.target.closest('.sat-node')) return;   // 点在卫星上不拖星球
    var p = state.byId.get(pid);
    if (!planetDragAllowed(p)) return;
    state.drag = {
      id: pid, pointerId: ev.pointerId,
      startX: ev.clientX, startY: ev.clientY,
      lastClientX: ev.clientX, lastClientY: ev.clientY,
      x: 0, y: 0, sx: 0, sy: 0,
      active: false, tier: p.tier, ownIdx: -1,
      slots: null, slot: null, out: false, overBH: false,
      layer: null, ghostEl: null, boundaryEl: null, hlEl: null
    };
  }

  function dragStart(ev, drag) {
    if (dragTierLocked(drag.tier)) {
      toast('同段里有锁定星球：先在中枢设置里解锁再调整轨道', 3200);
      return false;
    }
    var a = state.angles.get(drag.id);
    if (!a) return false;
    if (state.fx && state.fx.id === drag.id) cancelFx();
    drag.slots = dragSlotsOf(drag.tier);
    drag.ownIdx = -1;
    drag.slots.forEach(function (sl, i) { if (sl.id === drag.id) drag.ownIdx = i; });
    if (drag.ownIdx < 0) return false;
    drag.active = true;
    drag.rect = stageRectCached();   // 拖动期间提示条定位复用这一份（不在每次 pointermove 里再量）
    drag.sx = CX + a.R * Math.cos(a.theta);
    drag.sy = CY + a.R * Math.sin(a.theta);
    var w = clientToWorld(ev.clientX, ev.clientY);
    drag.x = w.x;
    drag.y = w.y;
    try { stage.setPointerCapture(ev.pointerId); } catch (e) { /* 忽略 */ }
    stage.classList.add('is-dragging');
    sky.classList.add('drag-orbits');
    a.group.classList.add('is-dragging');
    if (layers.planets && a.group.parentNode === layers.planets) layers.planets.appendChild(a.group);   // 抬到最上层
    hideTip();
    var band = state.kuiperBand || { in: KUIPER_IN, out: KUIPER_OUT };
    drag.layer = svgEl('g', { 'class': 'drag-layer', 'aria-hidden': 'true' });
    drag.boundaryEl = svgEl('circle', { 'class': 'drag-boundary', cx: CX, cy: CY, r: band.in.toFixed(1) });
    drag.ghostEl = svgEl('circle', { 'class': 'drag-ghost', cx: CX, cy: CY, r: 0 });
    drag.layer.appendChild(drag.boundaryEl);
    drag.layer.appendChild(drag.ghostEl);
    sky.appendChild(drag.layer);
    return true;
  }

  function updateDragHover(ev) {
    var drag = state.drag;
    if (!drag || !drag.ghostEl) return;
    var p = state.byId.get(drag.id);
    var band = state.kuiperBand || { in: KUIPER_IN, out: KUIPER_OUT };
    var R = Math.sqrt(Math.pow(drag.x - CX, 2) + Math.pow(drag.y - CY, 2));
    // 先看黑洞命中区（拖到底部 120px 内 → 入口提前滑入；落进命中区 → 张开态 + 「松手 → 丢入黑洞」）
    var sRect = stageRectCached();
    if (drag.lastClientY >= sRect.bottom - BH_DRAG_ZONE) bhDockShow();
    if (bhDockHit(drag.lastClientX, drag.lastClientY)) {
      drag.out = false;
      drag.overBH = true;
      drag.slot = null;
      dragSetDropHighlight(null);
      drag.boundaryEl.classList.remove('is-out');
      drag.ghostEl.setAttribute('r', '0');
      bhDockSetOpen(true);
      showDragHint(ev, '松手 → 丢入黑洞', false);
      return;
    }
    if (drag.overBH) { drag.overBH = false; bhDockSetOpen(false); }
    if (R >= band.in - DRAG_OUT_PAD) {
      drag.out = true;
      drag.slot = null;
      dragSetDropHighlight(null);
      drag.boundaryEl.classList.add('is-out');
      drag.ghostEl.setAttribute('r', '0');
      showDragHint(ev, '松手 → 流放太阳系之外', true);
      return;
    }
    drag.out = false;
    drag.boundaryEl.classList.remove('is-out');
    var best = null;
    var bestD = Infinity;
    drag.slots.forEach(function (sl) {
      var d = Math.abs(R - sl.r);
      if (d < bestD) { bestD = d; best = sl; }
    });
    drag.slot = best;
    dragSetDropHighlight(best);
    if (!best) {
      drag.ghostEl.setAttribute('r', '0');
      hideDragHint();
      return;
    }
    var ang = Math.atan2(drag.y - CY, drag.x - CX);
    drag.ghostEl.setAttribute('r', planetRadius(p).toFixed(1));
    drag.ghostEl.setAttribute('cx', (CX + best.r * Math.cos(ang)).toFixed(1));
    drag.ghostEl.setAttribute('cy', (CY + best.r * Math.sin(ang)).toFixed(1));
    showDragHint(ev, best.idx === drag.ownIdx ? '松手 → 留在原位' : '松手 → 第 ' + (best.idx + 1) + ' 轨', false);
  }

  function onPlanetDragMove(ev) {
    var drag = state.drag;
    if (!drag || ev.pointerId !== drag.pointerId) return;
    if (!drag.active) {
      var dx = ev.clientX - drag.startX;
      var dy = ev.clientY - drag.startY;
      if (Math.sqrt(dx * dx + dy * dy) <= DRAG_THRESHOLD) return;
      if (!dragStart(ev, drag)) { state.drag = null; state.dragEndAt = Date.now(); return; }
    }
    if (ev.cancelable) ev.preventDefault();
    drag.lastClientX = ev.clientX;
    drag.lastClientY = ev.clientY;
    var w = clientToWorld(ev.clientX, ev.clientY);
    drag.x = w.x;
    drag.y = w.y;
    updateDragHover(ev);
  }

  function endDragVisual(drag) {
    stage.classList.remove('is-dragging');
    sky.classList.remove('drag-orbits');
    bhDockSetOpen(false);
    var a = state.angles.get(drag.id);
    if (a) a.group.classList.remove('is-dragging');
    if (drag.hlEl) { drag.hlEl.classList.remove('is-drop'); drag.hlEl = null; }
    if (drag.layer && drag.layer.parentNode) drag.layer.parentNode.removeChild(drag.layer);
    hideDragHint();
    try { stage.releasePointerCapture(drag.pointerId); } catch (e) { /* 忽略 */ }
  }

  function onPlanetDragEnd(ev, cancelled) {
    var drag = state.drag;
    if (!drag || (ev && ev.pointerId !== drag.pointerId)) return;
    if (!drag.active) { state.drag = null; return; }
    if (!cancelled && ev && typeof ev.clientX === 'number') {
      drag.lastClientX = ev.clientX;
      drag.lastClientY = ev.clientY;
      var w = clientToWorld(ev.clientX, ev.clientY);
      drag.x = w.x;
      drag.y = w.y;
      updateDragHover(ev);
    }
    endDragVisual(drag);
    state.drag = null;
    state.dragEndAt = Date.now();
    if (cancelled) { reboundPlanet(drag, 250); return; }
    if (drag.overBH) { reboundPlanet(drag, 250); openDropConfirm(drag); return; }   // 丢入黑洞 → 就地确认条
    var band = state.kuiperBand || { in: KUIPER_IN, out: KUIPER_OUT };
    var R = Math.sqrt(Math.pow(drag.x - CX, 2) + Math.pow(drag.y - CY, 2));
    if (R >= band.in - DRAG_OUT_PAD) {          // 带外松手 → 回弹 + 就地确认条
      reboundPlanet(drag, 250);
      openExileConfirm(drag);
      return;
    }
    if (!drag.slot || drag.slot.idx === drag.ownIdx) { reboundPlanet(drag, 250); return; }   // 原位：回弹不写盘
    landPlanet(drag);
  }

  function cancelPlanetDrag() {
    var drag = state.drag;
    if (!drag || !drag.active) return;
    endDragVisual(drag);
    state.drag = null;
    state.dragEndAt = Date.now();
    reboundPlanet(drag, 250);
  }

  function cancelFx() {
    if (!state.fx) return;
    var fx = state.fx;
    if (fx.raf) cancelAnimationFrame(fx.raf);
    state.fx = null;
    var a = state.angles.get(fx.id);
    if (a) a.group.style.opacity = '';
  }

  function finishFx(fx) {
    if (state.fx === fx) state.fx = null;
    var a = state.angles.get(fx.id);
    if (a) a.group.style.opacity = '';
    if (fx.done) fx.done();
    draw();
  }

  /* 单颗星的位置动画：x0,y0 → x1,y1（落位 / 回弹 / 流放飞出）；fade = 途中淡出 */
  function startFx(opts) {
    cancelFx();
    var fx = { id: opts.id, x: opts.x0, y: opts.y0, opacity: 1, done: opts.done || null };
    state.fx = fx;
    if (!(opts.dur > 0) || state.reduced) {
      fx.x = opts.x1;
      fx.y = opts.y1;
      fx.opacity = opts.fade ? 0 : 1;
      finishFx(fx);
      return;
    }
    var t0 = performance.now();
    function step(now) {
      if (state.fx !== fx) return;
      var k = clamp((now - t0) / opts.dur, 0, 1);
      var e = dragEase(k);
      fx.x = opts.x0 + (opts.x1 - opts.x0) * e;
      fx.y = opts.y0 + (opts.y1 - opts.y0) * e;
      if (opts.fade) fx.opacity = 1 - e;
      if (k >= 1) { finishFx(fx); return; }
      fx.raf = requestAnimationFrame(step);
    }
    fx.raf = requestAnimationFrame(step);
  }

  function reboundPlanet(drag, dur) {
    var a = state.angles.get(drag.id);
    if (!a) return;
    startFx({
      id: drag.id, dur: dur || 250,
      x0: drag.x, y0: drag.y,
      x1: CX + a.R * Math.cos(a.theta), y1: CY + a.R * Math.sin(a.theta)
    });
  }

  var orbitTweenSeq = 0;

  /* 多颗星半径补位：targets [{ id, fromR, toR }]，同时把轨道环 r 跟着改 */
  function tweenOrbitLayout(targets, dur, done) {
    var seq = ++orbitTweenSeq;
    var items = (targets || []).filter(function (t) { return Math.abs(t.toR - t.fromR) > 0.05; });
    function apply(p) {
      items.forEach(function (t) {
        var a = state.angles.get(t.id);
        if (!a) return;
        a.R = t.fromR + (t.toR - t.fromR) * p;
        if (a.orbit) a.orbit.setAttribute('r', a.R.toFixed(1));
      });
    }
    function finish() {
      if (seq !== orbitTweenSeq) return;
      items.forEach(function (t) {
        var a = state.angles.get(t.id);
        if (!a) return;
        a.R = t.toR;
        if (a.orbit) a.orbit.setAttribute('r', t.toR.toFixed(1));
      });
      if (done) done();
      draw();
    }
    if (!items.length || !(dur > 0) || state.reduced) { apply(1); finish(); return; }
    var t0 = performance.now();
    function step(now) {
      if (seq !== orbitTweenSeq) return;
      var k = clamp((now - t0) / dur, 0, 1);
      apply(dragEase(k));
      if (k < 1) requestAnimationFrame(step); else finish();
    }
    requestAnimationFrame(step);
  }

  function syncOrbitSpeeds() {
    state.planets.forEach(function (q) {
      var qa = state.angles.get(q.id);
      if (!qa || qa.kuiper) return;
      qa.w = 0.16 / Math.pow(Number(q.orbit) || 1, 1.35);
    });
  }

  /* 把 tier 段内原有 orbit 值按升序重新一一分配给 newIds 的顺序（半径集合不变，只是换了主人） */
  function performReorder(tier, newIds, opts) {
    opts = opts || {};
    var slots = dragSlotsOf(tier);
    var curIds = slots.map(function (sl) { return sl.id; });
    if (!newIds || newIds.length !== curIds.length) return;
    var oldOrbits = {};
    state.planets.forEach(function (q) { oldOrbits[q.id] = q.orbit; });
    var beforeR = new Map();
    state.angles.forEach(function (a, id) { beforeR.set(id, a.R); });
    var vals = slots.map(function (sl) { return Number(sl.orbit) || 0; }).slice().sort(function (x, y) { return x - y; });
    newIds.forEach(function (id, i) {
      var q = state.byId.get(id);
      if (q) q.orbit = vals[i];
    });
    computeOrbitLayout();
    var targets = [];
    beforeR.forEach(function (r, id) {
      targets.push({ id: id, fromR: r, toR: state.orbitR.get(id) || r });
    });
    var dur = opts.dur == null ? ORBIT_TWEEN_MS : opts.dur;
    tweenOrbitLayout(targets, dur, syncOrbitSpeeds);
    if (opts.fxFrom) {
      var qa = state.angles.get(opts.fxFrom.id);
      if (qa) {
        var toR = state.orbitR.get(opts.fxFrom.id) || qa.R;
        startFx({
          id: opts.fxFrom.id, dur: dur,
          x0: opts.fxFrom.x, y0: opts.fxFrom.y,
          x1: CX + toR * Math.cos(qa.theta), y1: CY + toR * Math.sin(qa.theta)
        });
      }
    }
    function revert() {
      cancelFx();
      state.planets.forEach(function (q) { q.orbit = oldOrbits[q.id]; });
      computeOrbitLayout();
      var back = [];
      beforeR.forEach(function (r, id) {
        var a = state.angles.get(id);
        if (!a) return;
        back.push({ id: id, fromR: a.R, toR: r });
      });
      tweenOrbitLayout(back, dur, syncOrbitSpeeds);
      toast('调整轨道失败：已恢复原顺序', 4200);
    }
    postJson('/api/edit/reorder', { tier: tier, ids: newIds }, 10000).then(function (data) {
      setLauncherOnline(true);
      if (!data || !data.ok) { revert(); return; }
      if (state.cfg && data.config && data.config.schema) state.cfg.schema = data.config.schema;
      var msg = opts.toastText;
      if (!msg && opts.planetId) {
        var q = state.byId.get(opts.planetId);
        var no = state.orbitOrder && state.orbitOrder.has(opts.planetId) ? state.orbitOrder.get(opts.planetId) + 1 : 0;
        if (q) msg = '已把「' + q.name + '」移到第 ' + no + ' 轨';
      }
      if (msg) {
        toast(msg, 8000, opts.noUndo ? null : { label: '撤销', fn: function () {
          performReorder(tier, curIds, { toastText: '已撤销，恢复原来的轨道顺序', noUndo: true });
        } });
      }
    }).catch(function () {
      setLauncherOnline(false);
      revert();
    });
  }

  function landPlanet(drag) {
    var slots = drag.slots;
    var curIds = slots.map(function (sl) { return sl.id; });
    var rest = curIds.filter(function (id) { return id !== drag.id; });
    var k = clamp(drag.slot.idx, 0, rest.length);
    var newIds = rest.slice(0, k).concat([drag.id], rest.slice(k));
    if (newIds.join(',') === curIds.join(',')) { reboundPlanet(drag, 250); return; }
    performReorder(drag.tier, newIds, {
      planetId: drag.id,
      fxFrom: { id: drag.id, x: drag.x, y: drag.y }
    });
  }

  function closeExileConfirm() {
    if (state.exileBox && state.exileBox.el && state.exileBox.el.parentNode) {
      state.exileBox.el.parentNode.removeChild(state.exileBox.el);
    }
    state.exileBox = null;
  }

  function openExileConfirm(drag) {
    closeExileConfirm();
    var p = state.byId.get(drag.id);
    if (!p) return;
    var box = el('div', 'confirm-box stage-confirm');
    box.setAttribute('role', 'group');
    box.setAttribute('aria-label', '确认流放 ' + p.name);
    box.appendChild(el('p', 'confirm-text', '「' + p.name + '」流放到太阳系之外？'));
    box.appendChild(el('p', 'confirm-sub', '流放后：不再出现在星图、列表、搜索和最近打开里；可在 黑洞世界 › 流放区 召回。'));
    var okBtn = el('button', 'mini-btn mini-danger', '流放');
    okBtn.type = 'button';
    okBtn.addEventListener('click', function () {
      okBtn.disabled = true;
      exilePlanet(p.id, okBtn);
    });
    var cancelBtn = el('button', 'mini-btn', '取消');
    cancelBtn.type = 'button';
    cancelBtn.addEventListener('click', function () { closeExileConfirm(); });
    box.appendChild(okBtn);
    box.appendChild(cancelBtn);
    stage.appendChild(box);
    var rect = stage.getBoundingClientRect();
    box.style.left = '0px';
    box.style.top = '0px';
    var bw = box.offsetWidth;
    var bh = box.offsetHeight;
    var left = clamp((drag.lastClientX || 0) - rect.left + 14, 8, Math.max(8, rect.width - bw - 8));
    var top = clamp((drag.lastClientY || 0) - rect.top + 14, 8, Math.max(8, rect.height - bh - 8));
    box.style.left = left + 'px';
    box.style.top = top + 'px';
    state.exileBox = { el: box, id: p.id };
  }

  function exilePlanet(id, okBtn) {
    var p = state.byId.get(id);
    if (!p) return;
    postJson('/api/edit/exile', { id: id, on: true }, 10000).then(function (data) {
      setLauncherOnline(true);
      if (!data || !data.ok) {
        if (okBtn) okBtn.disabled = false;
        toast((data && data.message) || '流放失败', 4200);
        return;
      }
      closeExileConfirm();
      var a = state.angles.get(id);
      var ang = a ? a.theta : 0;
      var rNow = a ? a.R : 300;
      var cur = state.fx && state.fx.id === id ? state.fx : null;
      var x0 = cur ? cur.x : CX + rNow * Math.cos(ang);
      var y0 = cur ? cur.y : CY + rNow * Math.sin(ang);
      startFx({
        id: id, dur: 400, x0: x0, y0: y0,
        x1: CX + (rNow + 260) * Math.cos(ang), y1: CY + (rNow + 260) * Math.sin(ang),
        fade: true,
        done: function () {
          if (state.drawer && state.drawer.planetId === id) { state.editDirty = false; closeDrawer(true); }
          if (state.selected === id) { state.selected = null; if (currentEl) currentEl.hidden = true; }
          applyConfig(data.config);
          if (state.drawer && state.drawer.type === 'settings') renderSettings();
          toast('已流放「' + p.name + '」· 在黑洞世界 › 流放区可召回', 5200);
        }
      });
    }).catch(function () {
      if (okBtn) okBtn.disabled = false;
      setLauncherOnline(false);
      toast('连不上启动器：请确认「启动-太阳系.cmd」的窗口还开着', 5200);
    });
  }

  var BH_HOT_ZONE = 72;       // 指针进入 .stage 最下 72px → 黑洞滑入
  var BH_DRAG_ZONE = 120;     // 拖拽中指针进入最下 120px → 提前滑入
  var BH_DUST_SPEC = [
    { a: 0.0, r: 0.95 }, { a: 1.3, r: 1.02 }, { a: 2.5, r: 0.82 }, { a: 3.7, r: 0.98 }, { a: 5.0, r: 0.78 }
  ];

  /* 批 17 R4-16（Q9）：只卡手机遥控（remote）—— 触屏 PC / 平板可进黑洞世界；手机端照旧不出现 */
  function bhAvailable() {
    return !!(bhDockEl && !state.remote && !state.planetView);
  }

  function bhApplyAvailability() {
    if (!bhDockEl) return;
    if (bhAvailable()) bhDockEl.removeAttribute('hidden');
    else { bhDockHide(); bhDockEl.setAttribute('hidden', ''); }
  }

  function bhDockShow() {
    var d = state.bhDock;
    if (!bhAvailable() || state.bh.view) return;
    if (d.hideTimer) { clearTimeout(d.hideTimer); d.hideTimer = 0; }
    if (d.shown) return;
    d.shown = true;
    d.rect = null;
    clearTimeout(d.rectTimer);
    d.rectTimer = setTimeout(function () { d.rect = null; }, 240);   // 滑入动画 180ms 后 rect 才稳定 → 再量一次
    bhDockEl.classList.add('is-on');
    document.body.classList.add('bh-dock-open');
    bhDustStart();
  }

  function bhDockHide() {
    var d = state.bhDock;
    if (d.hideTimer) { clearTimeout(d.hideTimer); d.hideTimer = 0; }
    if (!d.shown) return;
    d.shown = false;
    d.rect = null;
    if (bhDockEl) bhDockEl.classList.remove('is-on', 'is-open', 'is-pulse');
    document.body.classList.remove('bh-dock-open');
    bhDustStop();
  }

  function bhDockHideSoon() {
    var d = state.bhDock;
    if (!d.shown || d.hideTimer) return;
    d.hideTimer = setTimeout(function () {
      d.hideTimer = 0;
      if (state.drag && state.drag.active) return;                 // 还在拖 → 先留着
      if (bhDockEl && bhDockEl.matches && bhDockEl.matches(':hover')) return;
      bhDockHide();
    }, 900);
  }

  /* 舞台 rect 缓存（pointermove 里不反复量布局；尺寸变化时 fitViewBox 会清掉缓存） */
  function stageRectCached() {
    if (!state.stageRect && stage) state.stageRect = stage.getBoundingClientRect();
    return state.stageRect;
  }

  /* 指针在 stage 最下 72px 热区里 → 滑入；离开 → 900ms 后滑出 */
  function bhDockHotCheck(cx, cy) {
    if (!bhAvailable() || state.bh.view || !stage) return;
    var r = stageRectCached();
    if (cy >= r.bottom - BH_HOT_ZONE) bhDockShow();
    else bhDockHideSoon();
  }

  /* 黑洞命中区：黑洞元素外扩 20px；或 stage 底部 72px 内且 x 在左 200px 内 */
  function bhDockHit(cx, cy) {
    if (!bhDockEl || !stage) return false;
    var d = state.bhDock.rect || (state.bhDock.rect = bhDockEl.getBoundingClientRect());
    if (cx >= d.left - 20 && cx <= d.right + 20 && cy >= d.top - 20 && cy <= d.bottom + 20) return true;
    var s = stageRectCached();
    return cy >= s.bottom - 72 && cx <= s.left + 200;
  }

  /* 「张开」态：吸积盘放大 1.1、描边变亮（CSS）+ 尘粒加速（JS） */
  function bhDockSetOpen(on) {
    if (!bhDockEl) return;
    state.bhDock.fast = !!on;
    bhDockEl.classList.toggle('is-open', !!on);
  }

  /* 尘粒沿吸积盘椭圆转圈（约 6s 一圈；张开态 3 倍速；降动效时不转） */
  function bhDustStart() {
    var d = state.bhDock;
    if (d.dustRaf || state.reduced || !bhDockEl) return;
    var dots = bhDockEl.querySelectorAll('.bh-dust-dot');
    if (!dots.length) return;
    var last = performance.now();
    function step(now) {
      if (!d.shown) { d.dustRaf = 0; return; }
      var dt = Math.min(64, now - last);
      last = now;
      d.dustPhase += (dt / 6000) * Math.PI * 2 * (d.fast ? 3 : 1);
      Array.prototype.forEach.call(dots, function (dot, i) {
        var sp = BH_DUST_SPEC[i % BH_DUST_SPEC.length];
        var ang = d.dustPhase + sp.a;
        // 尘粒沿新的吸积环圆周（r=15）外缘转，不再沿旧的扁椭圆
        dot.setAttribute('cx', (34 + 17 * sp.r * Math.cos(ang)).toFixed(1));
        dot.setAttribute('cy', (32 + 17 * sp.r * Math.sin(ang)).toFixed(1));
      });
      d.dustRaf = requestAnimationFrame(step);
    }
    d.dustRaf = requestAnimationFrame(step);
  }

  function bhDustStop() {
    var d = state.bhDock;
    if (d.dustRaf) { cancelAnimationFrame(d.dustRaf); d.dustRaf = 0; }
  }

  /* 丢入瞬间：黑洞脉冲 1 → 1.25 → 1 */
  function bhPulse() {
    if (!bhDockEl || state.reduced) return;
    bhDockEl.classList.remove('is-pulse');
    void bhDockEl.offsetWidth;
    bhDockEl.classList.add('is-pulse');
    clearTimeout(state.bhDock.pulseTimer);
    state.bhDock.pulseTimer = setTimeout(function () { bhDockEl.classList.remove('is-pulse'); }, 650);
  }

  /* 把就地确认条放在落点旁（沿用 .confirm-box 样式，不做全屏遮罩） */
  function placeStageConfirm(box, clientX, clientY) {
    stage.appendChild(box);
    var rect = stage.getBoundingClientRect();
    box.style.left = '0px';
    box.style.top = '0px';
    var bw = box.offsetWidth;
    var bh = box.offsetHeight;
    box.style.left = clamp((clientX || 0) - rect.left + 14, 8, Math.max(8, rect.width - bw - 8)) + 'px';
    box.style.top = clamp((clientY || 0) - rect.top + 14, 8, Math.max(8, rect.height - bh - 8)) + 'px';
  }

  function closeDropConfirm() {
    if (state.dropBox && state.dropBox.el && state.dropBox.el.parentNode) {
      state.dropBox.el.parentNode.removeChild(state.dropBox.el);
    }
    state.dropBox = null;
  }

  function openDropConfirm(drag) {
    closeDropConfirm();
    var p = state.byId.get(drag.id);
    if (!p) return;
    var box = el('div', 'confirm-box stage-confirm');
    box.setAttribute('role', 'group');
    box.setAttribute('aria-label', '确认丢入黑洞 ' + p.name);
    box.appendChild(el('p', 'confirm-text', '把「' + p.name + '」丢入黑洞？'));
    box.appendChild(el('p', 'confirm-sub', '黑洞世界＝回收站，可以随时恢复；磁盘目录不会动。'));
    var okBtn = el('button', 'mini-btn mini-danger', '丢入黑洞');
    okBtn.type = 'button';
    okBtn.addEventListener('click', function () {
      okBtn.disabled = true;
      dropPlanet(p.id, okBtn);
    });
    var cancelBtn = el('button', 'mini-btn', '取消');
    cancelBtn.type = 'button';
    cancelBtn.addEventListener('click', function () { closeDropConfirm(); });
    box.appendChild(okBtn);
    box.appendChild(cancelBtn);
    placeStageConfirm(box, drag.lastClientX, drag.lastClientY);
    state.dropBox = { el: box, id: p.id };
  }

  /* 吸入动画约 700ms：向心螺旋（每帧 θ += 0.5rad、r × 0.90、scale × 0.95）卷进黑洞中心 */
  function suctionFx(id, done) {
    var a = state.angles.get(id);
    if (!a) { if (done) done(); return; }
    cancelFx();
    var centre = { x: CX - 360, y: CY + 330 };
    if (bhDockEl && bhDockEl.getBoundingClientRect) {
      var dr = bhDockEl.getBoundingClientRect();
      centre = clientToWorld(dr.left + dr.width / 2, dr.top + dr.height / 2);
    }
    var x0 = CX + a.R * Math.cos(a.theta);
    var y0 = CY + a.R * Math.sin(a.theta);
    var dx = x0 - centre.x;
    var dy = y0 - centre.y;
    var r = Math.sqrt(dx * dx + dy * dy);
    var ang = Math.atan2(dy, dx);
    var fx = { id: id, x: x0, y: y0, opacity: 1, scale: 1, done: done };
    state.fx = fx;
    if (state.reduced) { fx.x = centre.x; fx.y = centre.y; fx.scale = 0.2; fx.opacity = 0; finishFx(fx); return; }
    var dur = 700;
    var t0 = performance.now();
    var last = t0;
    function step(now) {
      if (state.fx !== fx) return;
      var dt = Math.min(64, now - last);
      last = now;
      var k = clamp((now - t0) / dur, 0, 1);
      var f = dt / 16.667;
      ang += 0.5 * f;
      r *= Math.pow(0.9, f);
      fx.scale *= Math.pow(0.95, f);
      fx.x = centre.x + r * Math.cos(ang);
      fx.y = centre.y + r * Math.sin(ang);
      fx.opacity = 1 - k * k;
      if (k >= 1 || r < 4) { finishFx(fx); return; }
      fx.raf = requestAnimationFrame(step);
    }
    fx.raf = requestAnimationFrame(step);
  }

  /* applyConfig + 其余星球 300ms 补位（丢入 / 删除 / 恢复 / 召回 后共用） */
  function applyConfigTweened(cfg) {
    var beforeR = new Map();
    state.angles.forEach(function (a, id) { beforeR.set(id, a.R); });
    applyConfig(cfg);
    var targets = [];
    beforeR.forEach(function (r0, id) {
      var a = state.angles.get(id);
      if (!a) return;
      if (Math.abs(a.R - r0) > 0.05) {
        targets.push({ id: id, fromR: r0, toR: a.R });
        a.R = r0;
        if (a.orbit) a.orbit.setAttribute('r', r0.toFixed(1));
      }
    });
    if (targets.length) tweenOrbitLayout(targets, ORBIT_TWEEN_MS, syncOrbitSpeeds);
    draw();
  }

  function dropPlanet(id, okBtn) {
    var p = state.byId.get(id);
    if (!p) return;
    postJson('/api/edit/drop', { id: id }, 10000).then(function (data) {
      setLauncherOnline(true);
      if (!data || !data.ok) {
        if (okBtn) okBtn.disabled = false;
        toast((data && data.message) || '丢入黑洞失败', 4200);
        return;
      }
      closeDropConfirm();
      suctionFx(id, function () {
        bhPulse();
        applyConfigTweened(data.config);
        if (state.drawer && state.drawer.planetId === id) { state.editDirty = false; closeDrawer(true); }
        if (state.bh.view) renderBhWorld();
        toast('「' + p.name + '」已丢入黑洞 · 去黑洞世界可恢复', 8000, {
          label: '撤销',
          fn: function () { bhRestoreKey(data.key, true); }
        });
      });
    }).catch(function () {
      if (okBtn) okBtn.disabled = false;
      setLauncherOnline(false);
      toast('连不上启动器：请确认「启动-太阳系.cmd」的窗口还开着', 5200);
    });
  }

  var bhPushed = false;

  function bhEntries(reasons) {
    var bh = (state.cfg && state.cfg.blackhole) || [];
    if (!Array.isArray(bh)) return [];
    return bh.filter(function (e) {
      return e && e.planet && e.planet.id && reasons.indexOf(e.reason) !== -1;
    }).slice().sort(function (a, b) { return String(b.at || '').localeCompare(String(a.at || '')); });
  }

  function bhExiledList() {
    return state.planets.filter(function (q) { return !!q.exile; }).slice().sort(function (a, b) {
      return String(b.exiledAt || '').localeCompare(String(a.exiledAt || ''));
    });
  }

  function bhKeyOf(entry) { return String(entry.at || '') + '|' + String((entry.planet || {}).id || ''); }

  function bhOpen(fromHash) {
    if (!bhWorldEl || state.bh.view) return;
    if (state.remote) return;       // 手机端不出现黑洞入口、也看不到黑洞世界（不能改配置的红线）
    if (state.planetView) return;
    state.bh.view = true;
    state.bh.tab = 'trash';
    stopLoop();
    closeExileConfirm();
    closeDropConfirm();
    if (bhDockEl) {
      var dr = bhDockEl.getBoundingClientRect();
      bhWorldEl.style.setProperty('--bh-ox', (dr.left + dr.width / 2).toFixed(0) + 'px');
      bhWorldEl.style.setProperty('--bh-oy', (dr.top + dr.height / 2).toFixed(0) + 'px');
    }
    bhDockHide();
    bhWorldEl.hidden = false;
    document.body.classList.add('bh-world-open');
    renderBhWorld();
    if (!state.reduced) {                            // 从黑洞位置圆形展开 350ms
      bhWorldEl.classList.remove('is-entering');
      void bhWorldEl.offsetWidth;
      bhWorldEl.classList.add('is-entering');
    }
    try {
      if (fromHash) {
        bhPushed = false;
        history.replaceState(null, '', location.pathname + location.search + '#blackhole');
      } else {
        bhPushed = true;
        history.pushState({ bhWorld: 1 }, '', location.pathname + location.search + '#blackhole');
      }
    } catch (e) { /* 忽略 */ }
    if (bhBackBtn) { try { bhBackBtn.focus({ preventScroll: true }); } catch (e2) { /* 忽略 */ } }
  }

  function bhClose(fromPop) {
    if (!state.bh.view) return;
    state.bh.view = false;
    bhWorldEl.hidden = true;
    bhWorldEl.classList.remove('is-entering');
    document.body.classList.remove('bh-world-open');
    startLoop();
    if (fromPop) {
      bhPushed = false;
    } else if (bhPushed) {
      bhPushed = false;
      try { history.back(); } catch (e) { /* 忽略 */ }
    } else if (location.hash === '#blackhole') {
      try { history.replaceState(null, '', location.pathname + location.search); } catch (e2) { /* 忽略 */ }
    }
    bhApplyAvailability();
    if (!fromPop && bhDockEl && bhAvailable()) {
      try { bhDockEl.focus({ preventScroll: true }); } catch (e3) { /* 忽略 */ }
    }
  }

  /* 恢复后 toast 说出去向：「→ 太阳系 · 轨道 3」 */
  function bhHomeSuffix(id) {
    var q = state.byId.get(id);
    if (!q || isKuiper(q)) return ' → 太阳系';
    var no = state.orbitOrder && state.orbitOrder.has(id) ? state.orbitOrder.get(id) + 1 : 0;
    return no ? ' → 太阳系 · 轨道 ' + no : ' → 太阳系';
  }

  function bhRestoreKey(key, isUndo, btn) {
    postJson('/api/blackhole/restore', { key: key }, 10000).then(function (data) {
      setLauncherOnline(true);
      if (!data || !data.ok) {
        if (btn) btn.disabled = false;
        toast((data && data.message) || '恢复失败', 5200);
        return;
      }
      applyConfigTweened(data.config);
      if (state.bh.view) renderBhWorld();
      if (state.drawer && state.drawer.type === 'settings') renderSettings();
      var q = state.byId.get(data.planetId);
      toast((isUndo ? '已撤销：' : '') + '已恢复「' + ((q && q.name) || data.planetId) + '」' + bhHomeSuffix(data.planetId), 5200);
    }).catch(function () {
      if (btn) btn.disabled = false;
      setLauncherOnline(false);
      toast('连不上启动器：请确认「启动-太阳系.cmd」的窗口还开着', 5200);
    });
  }

  function recallExiled(q, btn) {
    postJson('/api/edit/exile', { id: q.id, on: false }, 10000).then(function (data) {
      setLauncherOnline(true);
      if (!data || !data.ok) {
        if (btn) btn.disabled = false;
        toast((data && data.message) || '召回失败', 4200);
        return;
      }
      applyConfigTweened(data.config);
      if (state.bh.view) renderBhWorld();
      if (state.drawer && state.drawer.type === 'settings') renderSettings();
      toast('已召回「' + q.name + '」' + bhHomeSuffix(q.id), 5200);
    }).catch(function () {
      if (btn) btn.disabled = false;
      setLauncherOnline(false);
      toast('连不上启动器：请确认「启动-太阳系.cmd」的窗口还开着', 5200);
    });
  }

  function bhRowBase(p) {
    var row = el('div', 'bh-row');
    var dot = el('span', 'dot');
    dot.style.background = planetColor(p);
    row.appendChild(dot);
    var meta = el('div', 'bh-meta');
    meta.appendChild(el('span', 'bh-name', p.name || p.id));
    row.appendChild(meta);
    return { row: row, meta: meta };
  }

  function bhRowForTrash(entry) {
    var p = entry.planet;
    var key = bhKeyOf(entry);
    var base = bhRowBase(p);
    var info = el('span', 'bh-info');
    info.appendChild(el('span', 'bh-chip', entry.reason === 'dropped' ? '丢入黑洞' : '删除'));
    var at = entry.at ? new Date(entry.at) : null;
    var atText = at && !isNaN(at.getTime()) ? fmtDateTime.format(at) : '时间未知';
    var orbitText = entry.fromOrbit == null ? '未占主轨' : '原轨道 ' + entry.fromOrbit;
    info.appendChild(document.createTextNode(p.id + ' · ' + atText + ' · ' + orbitText));
    base.meta.appendChild(info);
    var acts = el('div', 'bh-acts');
    var resBtn = el('button', 'mini-btn', '恢复');
    resBtn.type = 'button';
    resBtn.setAttribute('aria-label', '恢复 ' + (p.name || p.id));
    resBtn.addEventListener('click', function () {
      resBtn.disabled = true;
      bhRestoreKey(key, false, resBtn);
    });
    var purgeBtn = el('button', 'mini-btn mini-danger', '彻底销毁');
    purgeBtn.type = 'button';
    purgeBtn.setAttribute('aria-label', '彻底销毁 ' + (p.name || p.id));
    purgeBtn.addEventListener('click', function () { bhPurgeConfirm(base.row, entry, key); });
    acts.appendChild(resBtn);
    acts.appendChild(purgeBtn);
    base.row.appendChild(acts);
    return base.row;
  }

  function bhRowForExile(q) {
    var base = bhRowBase(q);
    var info = el('span', 'bh-info');
    info.appendChild(el('span', 'bh-chip', '流放'));
    var ex = q.exiledAt ? new Date(q.exiledAt) : null;
    var exText = ex && !isNaN(ex.getTime()) ? fmtDateTime.format(ex) : '时间未知';
    var orbitText = isKuiper(q) ? '未占主轨' : '原轨道 ' + (Number(q.orbit) || 0);
    info.appendChild(document.createTextNode(q.id + ' · ' + exText + ' · ' + orbitText));
    base.meta.appendChild(info);
    var acts = el('div', 'bh-acts');
    var backBtn = el('button', 'mini-btn', '召回');
    backBtn.type = 'button';
    backBtn.setAttribute('aria-label', '召回 ' + (q.name || q.id));
    backBtn.addEventListener('click', function () {
      backBtn.disabled = true;
      recallExiled(q, backBtn);
    });
    acts.appendChild(backBtn);
    base.row.appendChild(acts);
    return base.row;
  }

  function bhPurgeConfirm(row, entry, key) {
    if (row.querySelector('.confirm-box')) return;
    var p = entry.planet || {};
    var box = el('div', 'confirm-box');
    box.setAttribute('role', 'group');
    box.setAttribute('aria-label', '确认彻底销毁 ' + (p.name || p.id));
    box.appendChild(el('p', 'confirm-text', '彻底销毁「' + (p.name || p.id) + '」？销毁后无法恢复（磁盘目录不会动）。'));
    var okBtn = el('button', 'mini-btn mini-danger', '彻底销毁');
    okBtn.type = 'button';
    okBtn.addEventListener('click', function () {
      okBtn.disabled = true;
      postJson('/api/blackhole/purge', { key: key, confirm: true }, 10000).then(function (data) {
        setLauncherOnline(true);
        if (!data || !data.ok) {
          okBtn.disabled = false;
          toast((data && data.message) || '彻底销毁失败', 4200);
          return;
        }
        applyConfig(data.config);
        renderBhWorld();
        toast(data.message || '已彻底销毁', 3200);
      }).catch(function () {
        okBtn.disabled = false;
        setLauncherOnline(false);
        toast('连不上启动器：请确认「启动-太阳系.cmd」的窗口还开着', 5200);
      });
    });
    var cancelBtn = el('button', 'mini-btn', '取消');
    cancelBtn.type = 'button';
    cancelBtn.addEventListener('click', function () { box.remove(); restoreBhConfirmFocus(); });
    box.appendChild(okBtn);
    box.appendChild(cancelBtn);
    var ae = document.activeElement;
    state.bhConfirmFocus = (ae && bhWorldEl && bhWorldEl.contains(ae)) ? ae : null;
    row.appendChild(box);
    try { cancelBtn.focus({ preventScroll: true }); } catch (e) { /* 忽略 */ }
  }

  function bhEmptyConfirm() {
    var host = bhListEl ? bhListEl.parentNode : null;
    if (!host) return;
    var old = host.querySelector('.bh-empty-confirm');
    if (old) { old.remove(); state.bhConfirmFocus = null; return; }
    var trash = bhEntries(['dropped', 'deleted']);
    if (!trash.length) return;
    var box = el('div', 'confirm-box bh-empty-confirm');
    box.setAttribute('role', 'group');
    box.setAttribute('aria-label', '确认清空回收站');
    box.appendChild(el('p', 'confirm-text', '清空回收站（' + trash.length + ' 颗）？彻底销毁后无法恢复（磁盘目录不会动）。'));
    var okBtn = el('button', 'mini-btn mini-danger', '清空回收站');
    okBtn.type = 'button';
    okBtn.addEventListener('click', function () {
      okBtn.disabled = true;
      postJson('/api/blackhole/empty', { confirm: true }, 10000).then(function (data) {
        setLauncherOnline(true);
        if (!data || !data.ok) {
          okBtn.disabled = false;
          toast((data && data.message) || '清空失败', 4200);
          return;
        }
        applyConfig(data.config);
        renderBhWorld();
        toast(data.message || '已清空回收站', 3600);
      }).catch(function () {
        okBtn.disabled = false;
        setLauncherOnline(false);
        toast('连不上启动器：请确认「启动-太阳系.cmd」的窗口还开着', 5200);
      });
    });
    var cancelBtn = el('button', 'mini-btn', '取消');
    cancelBtn.type = 'button';
    cancelBtn.addEventListener('click', function () { box.remove(); restoreBhConfirmFocus(); });
    box.appendChild(okBtn);
    box.appendChild(cancelBtn);
    state.bhConfirmFocus = bhEmptyBtn;
    host.insertBefore(box, bhListEl);
    try { cancelBtn.focus({ preventScroll: true }); } catch (e) { /* 忽略 */ }
  }

  function bhSetTab(tab) {
    state.bh.tab = tab === 'exile' ? 'exile' : 'trash';
    renderBhWorld();
    var t = state.bh.tab === 'exile' ? bhTabExile : bhTabTrash;
    if (t) { try { t.focus({ preventScroll: true }); } catch (e) { /* 忽略 */ } }
  }

  function renderBhWorld() {
    if (!bhWorldEl || !state.bh.view) return;
    var trash = bhEntries(['dropped', 'deleted']);
    var exiled = bhExiledList();
    var tab = state.bh.tab === 'exile' ? 'exile' : 'trash';
    if (bhTabTrash) {
      bhTabTrash.setAttribute('aria-selected', tab === 'trash' ? 'true' : 'false');
      bhTabTrash.tabIndex = tab === 'trash' ? 0 : -1;
    }
    if (bhTabExile) {
      bhTabExile.setAttribute('aria-selected', tab === 'exile' ? 'true' : 'false');
      bhTabExile.tabIndex = tab === 'exile' ? 0 : -1;
    }
    if (bhCountTrash) bhCountTrash.textContent = String(trash.length);
    if (bhCountExile) bhCountExile.textContent = String(exiled.length);
    if (bhEmptyBtn) {
      bhEmptyBtn.hidden = tab !== 'trash';
      bhEmptyBtn.disabled = !trash.length;
      bhEmptyBtn.textContent = '清空回收站' + (trash.length ? '（' + trash.length + '）' : '');
    }
    if (bhListEl) {
      bhListEl.textContent = '';
      bhListEl.setAttribute('aria-labelledby', tab === 'trash' ? 'bh-tab-trash' : 'bh-tab-exile');
      if (tab === 'trash') trash.forEach(function (e) { bhListEl.appendChild(bhRowForTrash(e)); });
      else exiled.forEach(function (q) { bhListEl.appendChild(bhRowForExile(q)); });
    }
    if (bhBlankEl) {
      bhBlankEl.hidden = !(tab === 'trash' ? !trash.length : !exiled.length);
      bhBlankEl.textContent = tab === 'trash'
        ? '黑洞里目前是空的。被丢入或删除的星球会收在这里，可以恢复。'
        : '目前没有流放的星球。编辑模式下把星球拖出柯伊伯带松手并确认，就会流放到这里。';
    }
  }

  function restoreBhConfirmFocus() {
    var t = state.bhConfirmFocus;
    state.bhConfirmFocus = null;
    if (!t || t.isConnected === false) return;
    try { t.focus({ preventScroll: true }); } catch (e) { /* 忽略 */ }
  }

  /* 批 17 R4-14：确认框开着时 Esc 先关确认并回焦，再按一次才离开黑洞世界 */
  function bhOnKey(ev) {
    if (ev.key !== 'Escape') return;
    ev.preventDefault();
    var box = bhWorldEl ? bhWorldEl.querySelector('.confirm-box') : null;
    if (box) {
      box.remove();
      restoreBhConfirmFocus();
      return;
    }
    bhClose();
  }

  function buildSky() {
    sky.innerHTML = '';
    state.orbits.clear();
    state.angles.clear();
    state.pos.clear();
    state.hoverPause.clear();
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
    layers.gravity = svgEl('g', { 'class': 'gravity-layer', style: state.gravity ? '' : 'display:none' });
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
    sunTitle.textContent = (sunCfg.label || '中枢设置') + '：' + (sunCfg.note || (state.remote ? '手机端：只看状态 + 叫电脑打开；不能改配置' : '单击＝中枢设置')) + sunDblHint;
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
      var dot = svgEl('circle', {
        'class': 'kuiper-dot',
        cx: (CX + r * Math.cos(a)).toFixed(1),
        cy: (CY + r * Math.sin(a)).toFixed(1),
        r: (0.5 + rnd() * 1.1).toFixed(2),
        opacity: (0.18 + rnd() * 0.45).toFixed(2)
      });
      dot.style.animationDelay = (0.02 + (a / (Math.PI * 2)) * 0.32).toFixed(3) + 's';   // 开启时沿圆周渐次淡入
      layer.appendChild(dot);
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
        if (ev.pointerType === 'touch') return;   // 触屏没有悬停：气泡只给鼠标
        node.classList.add('is-hot');
        showSatTip(p.id, s, ev.clientX, ev.clientY);
      });
      hit.addEventListener('pointerleave', function () {
        node.classList.remove('is-hot');
        if (state.tipFor === 'sat:' + s.id) hideTip();
      });
      hit.addEventListener('pointermove', function (ev) {
        if (ev.pointerType === 'touch') return;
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
    appendLookTexture(bodyG, p, pr, lk);   // 自定义贴图（材质球）
    appendLookPattern(bodyG, p, pr, lk);
    core.appendChild(bodyG);

    // 自转标记（有纹理时弱化，避免盖住条纹 / 斑点）
    var spin = svgEl('g', { 'class': 'spin' });
    spin.style.setProperty('--spin', (9 + ((p.orbit || 1) * 2.2)).toFixed(1) + 's');
    if (lk.pattern === 'plain' && !lk.custom) {   // 贴图已在球面上，不再叠自转高光点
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

    group.addEventListener('pointerdown', function (ev) { onPlanetDragDown(ev, p.id); });   // 编辑模式拖拽改轨
    group.addEventListener('click', function () { onPlanetClick(p.id); });
    group.addEventListener('keydown', function (ev) {
      if (ev.key === 'Enter' || ev.key === ' ' || ev.key === 'Spacebar') {
        ev.preventDefault();
        onPlanetClick(p.id);
      }
    });
    group.addEventListener('pointerenter', function (ev) {
      if (ev.pointerType === 'touch') return;   // 触屏没有悬停：气泡只给鼠标
      if (orbit) orbit.classList.add('is-hover');
      state.hoverPause.add(p.id);               // 批 17 R4-15：悬停暂停该行星系公转
      showTip(p.id, ev.clientX, ev.clientY);
    });
    group.addEventListener('pointerleave', function () {
      if (orbit) orbit.classList.remove('is-hover');
      state.hoverPause.delete(p.id);
      if (state.tipFor === p.id) hideTip();
    });
    group.addEventListener('pointermove', function (ev) {
      if (ev.pointerType === 'touch') return;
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
    // 键盘聚焦（focusin / focusout 覆盖组内卫星节点）也暂停该行星系公转
    group.addEventListener('focusin', function () { state.hoverPause.add(p.id); });
    group.addEventListener('focusout', function () { state.hoverPause.delete(p.id); });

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
    var drag = state.drag && state.drag.active ? state.drag : null;
    var fx = state.fx;
    state.planets.forEach(function (p) {
      var a = state.angles.get(p.id);
      if (!a) return;
      var x, y, scaleS = '';
      if (drag && drag.id === p.id) {
        // 被拖星球 1:1 跟手（由拖拽控制器接管位置），这里不再按轨道算
        x = drag.x;
        y = drag.y;
      } else {
        var R = a.R;
        x = CX + R * Math.cos(a.theta);
        y = CY + R * Math.sin(a.theta);
        if (fx && fx.id === p.id) {
          x = fx.x;
          y = fx.y;
          a.group.style.opacity = fx.opacity >= 1 ? '' : fx.opacity.toFixed(3);
          if (fx.scale && Math.abs(fx.scale - 1) > 0.001) scaleS = ' scale(' + fx.scale.toFixed(3) + ')';
        }
      }
      a.group.setAttribute('transform', 'translate(' + x.toFixed(1) + ' ' + y.toFixed(1) + ')' + scaleS);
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
      // 批 17 修补：悬停 / 聚焦暂停改为用户可选项（state.hoverPauseOn，默认关）；总开关照旧
      var hold = state.orbitPaused || (state.hoverPauseOn && state.hoverPause.has(p.id));
      if (!hold) {
        var theta = a.theta + a.w * SPEED * dt;
        a.theta = theta % (Math.PI * 2);
      }
      a.sats.forEach(function (s) { s._dt = hold ? 0 : s.w * dt; });
    });
    draw();
    rafId = requestAnimationFrame(tick);
  }

  function startLoop() {
    if (state.planetView) return;   // 星球视图期间主图循环停住
    if (state.reduced) {            // 降动效 → 主图静止（只画一帧）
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

  var PV_DEFAULT_SCALE = 0.80;      // 球体直径 = min(视口宽, 视口高) × scale
  var PV_MIN_SCALE = 0.50;
  var PV_MAX_SCALE = 1.05;
  var PV_PITCH_MAX = 80 * Math.PI / 180;
  var PV_ROT_K = 0.008;             // 拖动灵敏度：rad / 像素
  var PV_STOP_V = 0.0004;           // 惯性低于此值（rad / 帧）就停
  var PV_TW = 512, PV_TH = 256;     // 球面纹理：512×256 等距柱状，行 0 = 北极
  var PV_MESH_LON = 96, PV_MESH_LAT = 48;
  var pvTexCache = new Map();
  var pvTexImgCache = new Map();    // 自定义贴图（look.custom）加载缓存：path → { state, canvas, cbs }
  var PV_TEX_CACHE_MAX = 4;         // 两个缓存各留最近 4 条，逛很多星球不累积内存
  function pvTrimCache(map, max, busyState) {
    if (map.size <= max) return;
    var drop = [];
    map.forEach(function (v, k) {
      if (map.size - drop.length <= max) return;
      if (busyState && v && v.state === busyState) return;   // 还在加载的条目（回调挂着）先不动
      drop.push(k);
    });
    for (var i = 0; i < drop.length; i++) map.delete(drop[i]);
  }
  var pvRaf = 0, pvLastTs = 0;
  // WebGL 上下文与 GL 对象跨次进入复用（退出时不再主动丢上下文），同一个 canvas 丢掉上下文后第二次进入拿到的是已丢失的上下文 → 球体空白。
  var pvGL = null, pvGLRes = null, pvGLWired = false;
  var pvPushed = false;             // 进入时 pushState 过 #planet/<id>，退出时回退（手机系统返回键）

  function pvIdleYaw() { return 0; }
  function pvIdlePitch() { return -0.2; }

  function pvOpen(id, fromHash) {
    if (state.planetView || !pvEl) return;
    var p = state.byId.get(id);
    if (!p || p.hidden || p.exile) return;
    if (state.pvClickTimer) { clearTimeout(state.pvClickTimer); state.pvClickTimer = 0; state.pvClickId = null; }
    selectPlanet(id, { push: false });
    // 进入前先收起抽屉（手机端抽屉≈整屏，退出时挡住星图，看起来像「退不出来」）
    if (drawerEl && !drawerEl.hidden) closeDrawer();
    var a = state.angles.get(id);
    var sr = (a && a.group) ? a.group.getBoundingClientRect() : null;
    state.planetView = {
      id: id,
      yaw: pvIdleYaw(), pitch: pvIdlePitch(), scale: PV_DEFAULT_SCALE,
      vYaw: 0, vPitch: 0,
      drag: null, closing: false, ctxWired: false, glLost: false, autoSpin: true, pointerOn: false,
      satT: 0, satEls: [], cityEl: null, cityChip: null,   // 子卫星轨道 + 资源点
      gl: null, uYaw: null, uPitch: null, idxCount: 0, texCanvas: null,
      period: 9 + (Number(p.orbit) || 0) * 2.2,
      fromRect: sr ? { left: sr.left, top: sr.top, width: sr.width, height: sr.height } : null
    };
    stopLoop();                       // 进入：停主图 rAF
    hideTip();
    pvEl.hidden = false;
    document.body.classList.add('pv-open');
    if (state.toolbarOn && toolBarEl) pvEl.appendChild(toolBarEl);   // 工具栏按既有设置决定是否在星球视图显示
    pvEl.classList.toggle('tool-hand', state.tool === 'hand');
    pvUpdateInfo(p);
    pvApplyGlow(p);                     // 外部光晕随 look.glow
    pvSkyDrawn.ox = NaN; pvSkyDrawn.oy = NaN;
    if (pvSpinBtn) pvSpinBtn.setAttribute('aria-pressed', 'true');
    pvLayout(state.planetView, true);
    pvResBuild(state.planetView, p);          // 主城点 + 子卫星轨道 + 左下 chips
    pvSatPanelClose(false);
    pvSatPanelBuild(p);                       // 批 17 修补：卫星大小面板（默认收起，点「卫星大小」chip 展开）
    if (sr && !state.reduced) pvFlipIn(sr);
    pvStartLoop();
    try {                              // 记一条历史：手机系统返回键 / 手势、桌面浏览器后退都能退出星球视图
      if (fromHash) {
        pvPushed = false;              // 刷新恢复进入，URL 已带 #planet/<id>，退出时用 replaceState 清掉
      } else {
        history.pushState({ pvPlanet: id }, '', location.pathname + location.search + '#planet/' + encodeURIComponent(id));
        pvPushed = true;
      }
    } catch (e) { pvPushed = false; }
    if (pvBackBtn) pvBackBtn.focus();
  }

  function pvFlipIn(startRect) {
    var w = pvGlobeEl.offsetWidth || 1;
    var rect = pvEl.getBoundingClientRect();
    var dx = (startRect.left + startRect.width / 2) - (rect.left + rect.width * 0.5);
    var dy = (startRect.top + startRect.height / 2) - (rect.top + rect.height * 0.48);
    var k = Math.max(0.02, startRect.width / w);
    pvGlobeEl.style.transition = 'none';
    pvGlobeEl.style.transform = 'translate(-50%, -50%) translate(' + dx.toFixed(1) + 'px, ' + dy.toFixed(1) + 'px) scale(' + k.toFixed(3) + ')';
    void pvGlobeEl.offsetWidth;
    requestAnimationFrame(function () {
      if (!state.planetView) return;
      pvGlobeEl.style.transition = '';
      pvGlobeEl.style.transform = 'translate(-50%, -50%)';
    });
    // 兜底：不管过渡事件是否按时到，0.5 秒后一定落在终态
    setTimeout(function () {
      if (state.planetView && !state.planetView.closing) pvGlobeEl.style.transform = 'translate(-50%, -50%)';
    }, 500);
  }

  function pvLayout(pv, initial) {
    if (!pv || !pvEl) return;
    var rect = pvEl.getBoundingClientRect();
    var vw = Math.max(1, rect.width);
    var vh = Math.max(1, rect.height);
    var d = Math.max(64, Math.round(Math.min(vw, vh) * pv.scale));
    pvGlobeEl.style.width = d + 'px';
    pvGlobeEl.style.height = d + 'px';
    var dpr = Math.min(2, window.devicePixelRatio || 1);
    var px = Math.max(1, Math.round(d * dpr));
    if (pvCanvas.width !== px || pvCanvas.height !== px) {
      pvCanvas.width = px;
      pvCanvas.height = px;
    }
    if (initial) pvSetupGL(pv);
  }

  /* SVG 元素没有 hidden 属性反射：pvSvgEl.hidden = false 只是加了个 JS 属性，标签上的 hidden 还在 → 永远看不见 */
  function pvShowSvg(on) {
    if (!pvSvgEl) return;
    if (on) pvSvgEl.removeAttribute('hidden');
    else pvSvgEl.setAttribute('hidden', '');
  }

  function pvReleaseGL(gl) {
    if (!pvGLRes) return;
    try {
      if (gl && !(gl.isContextLost && gl.isContextLost())) {
        if (pvGLRes.prog) gl.deleteProgram(pvGLRes.prog);
        if (pvGLRes.vbo) gl.deleteBuffer(pvGLRes.vbo);
        if (pvGLRes.ibo) gl.deleteBuffer(pvGLRes.ibo);
        if (pvGLRes.tex) gl.deleteTexture(pvGLRes.tex);
      }
    } catch (e) { /* 忽略 */ }
    pvGLRes = null;
  }

  function pvWireGL() {                      // 上下文丢失监听只挂一次（之前每次进入都挂，会累积）
    if (pvGLWired) return;
    pvGLWired = true;
    pvCanvas.addEventListener('webglcontextlost', function (ev) {
      ev.preventDefault();
      var pv = state.planetView;
      if (!pv || !pv.gl) return;
      pv.glLost = true;
      setTimeout(function () {
        if (state.planetView !== pv || !pv.glLost) return;
        pv.gl = null;                        // 上下文不可恢复：降级为静态 SVG 球
        var pp = state.byId.get(pv.id);
        if (pp) pvFallback(pv, pp, 'lost');
      }, 3000);
    });
    pvCanvas.addEventListener('webglcontextrestored', function () {
      var pv = state.planetView;
      if (!pv) return;
      pv.glLost = false;
      var pp = state.byId.get(pv.id);
      if (!pp) return;
      pv.gl = pvGL || pvCanvas.getContext('webgl');
      try {
        pvReleaseGL(pv.gl);
        pvBuildGLObjects(pv, pp);
        pvCanvas.hidden = false;
        pvShowSvg(false);
        pvNoglEl.hidden = true;
        pvSetFallbackScale(false);
      } catch (e3) { pv.gl = null; pvFallback(pv, pp, 'lost'); }
    });
  }

  function pvSetupGL(pv) {
    var p = state.byId.get(pv.id);
    if (!p || !pvCanvas) return;
    var gl = null;
    try {
      gl = pvGL || pvCanvas.getContext('webgl', { antialias: true, alpha: true, premultipliedAlpha: true })
        || pvCanvas.getContext('experimental-webgl');
    } catch (e) { gl = null; }
    if (!gl) { pvFallback(pv, p, 'nogl'); return; }
    if (gl.isContextLost && gl.isContextLost()) { pvFallback(pv, p, 'lost'); return; }
    pvGL = gl;
    pv.gl = gl;
    pvWireGL();
    pvReleaseGL(gl);
    try {
      pvBuildGLObjects(pv, p);
    } catch (e2) {
      pv.gl = null;
      pvFallback(pv, p, 'lost');
      return;
    }
    pvCanvas.hidden = false;
    pvShowSvg(false);
    pvNoglEl.hidden = true;
    pvSetFallbackScale(false);
  }

  function pvCompile(gl, type, src) {
    var s = gl.createShader(type);
    gl.shaderSource(s, src);
    gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s) || 'shader');
    return s;
  }

  function pvBuildGLObjects(pv, p) {
    var gl = pv.gl;
    var vs = pvCompile(gl, gl.VERTEX_SHADER, [
      'attribute vec3 aPos;',
      'attribute vec2 aUV;',
      'uniform float uYaw, uPitch;',
      'varying vec2 vUV;',
      'varying vec3 vN;',
      'vec3 rot(vec3 p) {',
      '  float cy = cos(uYaw), sy = sin(uYaw), cp = cos(uPitch), sp = sin(uPitch);',
      '  p = vec3(cy * p.x + sy * p.z, p.y, -sy * p.x + cy * p.z);',
      '  p = vec3(p.x, cp * p.y - sp * p.z, sp * p.y + cp * p.z);',
      '  return p;',
      '}',
      'void main() {',
      '  vUV = aUV;',
      '  vec3 p = rot(aPos);',
      '  vN = normalize(p);',
      '  gl_Position = vec4(p.xy, -p.z * 0.5, 1.0);',
      '}'
    ].join('\n'));
    var fs = pvCompile(gl, gl.FRAGMENT_SHADER, [
      'precision mediump float;',
      'uniform sampler2D uTex;',
      'uniform vec3 uSun;',
      'uniform float uRim;',
      'varying vec2 vUV;',
      'varying vec3 vN;',
      'void main() {',
      '  vec3 n = normalize(vN);',
      '  vec3 c = texture2D(uTex, vUV).rgb;',
      '  float d = max(dot(n, uSun), 0.0);',
      '  float lit = pow(d, 1.25);',
      '  float rim = pow(1.0 - n.z, 3.0) * (0.25 + 0.75 * lit);',
      '  vec3 col = c * (0.10 + 0.95 * lit) + vec3(0.25, 0.5, 1.0) * rim * uRim;',
      '  gl_FragColor = vec4(col, 1.0);',
      '}'
    ].join('\n'));
    var prog = gl.createProgram();
    gl.attachShader(prog, vs);
    gl.attachShader(prog, fs);
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(prog) || 'link');
    gl.useProgram(prog);

    // 球面网格：UV 球 96×48（≈9.2k 三角）
    var verts = [], idx = [];
    var SEG_L = PV_MESH_LON, SEG_P = PV_MESH_LAT;
    var j, i;
    for (j = 0; j <= SEG_P; j++) {
      var v = j / SEG_P, th = v * Math.PI;
      for (i = 0; i <= SEG_L; i++) {
        var u = i / SEG_L, ph = u * Math.PI * 2;
        verts.push(Math.sin(th) * Math.cos(ph), Math.cos(th), Math.sin(th) * Math.sin(ph), u, v);
      }
    }
    for (j = 0; j < SEG_P; j++) {
      for (i = 0; i < SEG_L; i++) {
        var a0 = j * (SEG_L + 1) + i, b0 = a0 + 1, c0 = a0 + SEG_L + 1, d0 = c0 + 1;
        idx.push(a0, c0, b0, b0, c0, d0);
      }
    }
    var vbo = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(verts), gl.STATIC_DRAW);
    var ibo = gl.createBuffer();
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ibo);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array(idx), gl.STATIC_DRAW);
    var aPos = gl.getAttribLocation(prog, 'aPos');
    var aUV = gl.getAttribLocation(prog, 'aUV');
    gl.enableVertexAttribArray(aPos);
    gl.vertexAttribPointer(aPos, 3, gl.FLOAT, false, 20, 0);
    gl.enableVertexAttribArray(aUV);
    gl.vertexAttribPointer(aUV, 2, gl.FLOAT, false, 20, 12);
    gl.enable(gl.DEPTH_TEST);

    // 纹理：512×256，行 0 = 北极；mipmap + 各向异性，避免斑马纹（spike v2 修正 2）
    // look.custom 存在时优先用它（异步加载完成后重传；失败回退程序纹理）
    var lk = lookOf(p);
    var texCanvas = pvTexCanvas(p);
    var tex = gl.createTexture();
    pvUploadTex(gl, tex, texCanvas);

    pv.uYaw = gl.getUniformLocation(prog, 'uYaw');
    pv.uPitch = gl.getUniformLocation(prog, 'uPitch');
    gl.uniform3f(gl.getUniformLocation(prog, 'uSun'), -0.55, 0.35, 0.76);
    gl.uniform1f(gl.getUniformLocation(prog, 'uRim'), 0.35 + 0.65 * lk.glow);
    gl.uniform1i(gl.getUniformLocation(prog, 'uTex'), 0);
    pv.idxCount = idx.length;
    pv.texCanvas = texCanvas;
    pvGLRes = { prog: prog, vbo: vbo, ibo: ibo, tex: tex };   // 留着下次进入前释放
    if (lk.custom) pvApplyCustomTex(pv, tex, lk.custom);
  }

  /* 纹理上传（mipmap + 各向异性 4x；程序纹理与自定义贴图共用） */
  function pvUploadTex(gl, tex, src) {
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, src);
    gl.generateMipmap(gl.TEXTURE_2D);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.REPEAT);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    var aniso = gl.getExtension('EXT_texture_filter_anisotropic') || gl.getExtension('WEBKIT_EXT_texture_filter_anisotropic');
    if (aniso) gl.texParameterf(gl.TEXTURE_2D, aniso.TEXTURE_MAX_ANISOTROPY_EXT, Math.min(4, gl.getParameter(aniso.MAX_TEXTURE_MAX_ANISOTROPY_EXT)));
  }

  /* 球面贴图接入 —— look.custom 优先于程序纹理。
     方图当等距柱状用（两极拉伸可接受）：先画进 512×256 画布（2 的幂 → mipmap / REPEAT 合法）；
     new Image() 异步加载，加载完若仍停在这颗星球的 GL 资源上就重传；onerror 回退程序纹理 */
  function pvCustomTexCanvas(img) {
    var cv = document.createElement('canvas');
    cv.width = PV_TW;
    cv.height = PV_TH;
    var ctx = cv.getContext('2d');
    if (!ctx) return null;
    try { ctx.drawImage(img, 0, 0, PV_TW, PV_TH); } catch (e) { return null; }
    return cv;
  }

  function pvApplyCustomTex(pv, tex, path) {
    var hit = pvTexImgCache.get(path);
    if (hit && hit.state === 'ok') {
      if (hit.canvas && pv.gl && !pv.glLost) pvUploadTex(pv.gl, tex, hit.canvas);
      return;
    }
    if (hit && hit.state === 'err') return;   // 加载失败：保留程序纹理
    if (!hit) {
      hit = { state: 'loading', canvas: null, cbs: [] };
      pvTexImgCache.set(path, hit);
      pvTrimCache(pvTexImgCache, PV_TEX_CACHE_MAX, 'loading');
      var img = new Image();
      img.onload = function () {
        var cv = pvCustomTexCanvas(img);
        hit.state = cv ? 'ok' : 'err';
        hit.canvas = cv;
        var cbs = hit.cbs;
        hit.cbs = [];
        for (var i = 0; i < cbs.length; i++) { try { cbs[i](cv); } catch (e) { /* 忽略 */ } }
      };
      img.onerror = function () {
        hit.state = 'err';
        hit.cbs = [];
      };
      img.src = path;
    }
    hit.cbs.push(function (cv) {
      if (!cv || state.planetView !== pv || pv.glLost || !pv.gl) return;
      if (!pvGLRes || pvGLRes.tex !== tex) return;
      pvUploadTex(pv.gl, tex, cv);
      if (state.reduced) pvDraw(pv);   // 降动效没有 rAF：重传后补一帧
    });
  }

  function pvTexCanvas(p) {
    var lk = lookOf(p);
    var key = p.id + '|' + (p.color || '') + '|' + lk.pattern + '|' + lk.color2 + '|' + lk.ring + '|' + lk.glow + '|' + lk.custom;
    var hit = pvTexCache.get(p.id);
    if (hit && hit.key === key) return hit.canvas;
    var cv = document.createElement('canvas');
    cv.width = PV_TW;
    cv.height = PV_TH;
    var ctx = cv.getContext('2d');
    var c2 = lk.color2 || '#ffffff';
    ctx.fillStyle = planetColor(p);
    ctx.fillRect(0, 0, PV_TW, PV_TH);
    var i;
    if (lk.pattern === 'bands') {
      // 3 条纬向带（色 color2，α0.45；纬高 12% / 16% / 10%，行 0 = 北极）
      var bands = [[0.30, 0.12], [0.55, 0.16], [0.78, 0.10]];
      ctx.globalAlpha = 0.45;
      ctx.fillStyle = c2;
      for (i = 0; i < bands.length; i++) {
        ctx.fillRect(0, Math.round(bands[i][0] * PV_TH), PV_TW, Math.round(bands[i][1] * PV_TH));
      }
      ctx.globalAlpha = 1;
    } else if (lk.pattern === 'spots') {
      // 4 块斑（色 color2，α0.42）
      var spots = [[0.30, 0.30, 0.10], [0.62, 0.52, 0.08], [0.48, 0.70, 0.06], [0.80, 0.40, 0.05]];
      ctx.globalAlpha = 0.42;
      ctx.fillStyle = c2;
      for (i = 0; i < spots.length; i++) {
        ctx.beginPath();
        ctx.ellipse(spots[i][0] * PV_TW, spots[i][1] * PV_TH, spots[i][2] * PV_TW, spots[i][2] * PV_TH, 0, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.globalAlpha = 1;
    }
    // 极冠：纬度绝对值 > 76° 混白 α0.35（行 0 = 北极）
    var capH = Math.round(PV_TH * (90 - 76) / 180);
    ctx.globalAlpha = 0.35;
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(0, 0, PV_TW, capH);
    ctx.fillRect(0, PV_TH - capH, PV_TW, capH);
    ctx.globalAlpha = 1;
    pvTexCache.set(p.id, { key: key, canvas: cv });
    pvTrimCache(pvTexCache, PV_TEX_CACHE_MAX, null);
    return cv;
  }

  /* 无 WebGL / 上下文丢失：静态 SVG 球（用现有 color / pattern / ring）+ 一句提示 */
  function pvFallback(pv, p, reason) {
    pv.gl = null;
    pvCanvas.hidden = true;
    if (pvRingSvg) pvRingSvg.style.display = 'none';   // 降级静态球自带环（画在 pv-svg 里），隐藏 WebGL 环
    pvSetFallbackScale(true);                          // 轨道 / 资源点层按静态球 0.48d 缩 0.96
    pvShowSvg(true);
    pvNoglEl.hidden = false;
    pvNoglEl.textContent = reason === 'lost'
      ? '星球的图形渲染上下文丢失，已切换为静态外观（刷新页面可恢复 WebGL）'
      : '此浏览器不支持 WebGL，星球视图只显示外观';
    pvSvgEl.textContent = '';
    var lk = lookOf(p);
    var base = planetColor(p);
    var c2 = lk.color2 || '#ffffff';
    var defs = svgEl('defs', {});
    var clip = svgEl('clipPath', { id: 'pv-clip' });
    clip.appendChild(svgEl('circle', { cx: 0, cy: 0, r: 96 }));
    defs.appendChild(clip);
    pvSvgEl.appendChild(defs);
    pvSvgEl.appendChild(svgEl('circle', { cx: 0, cy: 0, r: 96, fill: base }));
    var g = svgEl('g', { 'clip-path': 'url(#pv-clip)' });
    if (lk.custom) {
      // 无 WebGL 降级球也铺自定义贴图（静态，不随转动）
      g.appendChild(svgEl('image', { 'class': 'body-tex', href: lk.custom, x: -100, y: -100, width: 200, height: 200, preserveAspectRatio: 'xMidYMid slice' }));
    } else if (lk.pattern === 'bands') {
      [[-56, 24], [-18, 32], [26, 20]].forEach(function (b) {
        g.appendChild(svgEl('rect', { x: -100, y: b[0], width: 200, height: b[1], fill: c2, opacity: '.45' }));
      });
    } else if (lk.pattern === 'spots') {
      [[-30, -30, 28], [26, 8, 22], [6, 46, 15], [-42, 36, 13]].forEach(function (s) {
        g.appendChild(svgEl('circle', { cx: s[0], cy: s[1], r: s[2], fill: c2, opacity: '.42' }));
      });
    }
    g.appendChild(svgEl('ellipse', { cx: 0, cy: -88, rx: 84, ry: 26, fill: '#ffffff', opacity: '.35' }));
    g.appendChild(svgEl('ellipse', { cx: 0, cy: 88, rx: 84, ry: 26, fill: '#ffffff', opacity: '.35' }));
    pvSvgEl.appendChild(g);
    if (lk.ring) {
      pvSvgEl.appendChild(svgEl('ellipse', { cx: 0, cy: 0, rx: 182, ry: 50, fill: 'none', stroke: c2, 'stroke-width': 19, opacity: '.62', transform: 'rotate(-18)' }));
    }
  }

  var PV_SKY_PAR = 0.08 / PV_ROT_K;      // 拖动 0.08× 反向视差：1 rad 偏航 ↔ 10px 星空位移（等于拖动距离的 0.08×）
  var pvSkyDrawn = { ox: NaN, oy: NaN };
  var pvSkySprite = null;
  var PVR_G = 105;                       // #pv-ring viewBox 420 单位里球体半径对应的单位数（球满铺 2D 见方）

  function pvSkyGlowTile() {             // 亮星 4px 光晕贴片（24×24 径向渐变，一次生成反复 drawImage）
    if (pvSkySprite) return pvSkySprite;
    var c = document.createElement('canvas');
    c.width = 24;
    c.height = 24;
    var g = c.getContext('2d');
    if (!g) return null;
    var grad = g.createRadialGradient(12, 12, 0, 12, 12, 12);
    grad.addColorStop(0, 'rgba(255, 255, 255, .95)');
    grad.addColorStop(0.3, 'rgba(226, 232, 240, .38)');
    grad.addColorStop(1, 'rgba(226, 232, 240, 0)');
    g.fillStyle = grad;
    g.fillRect(0, 0, 24, 24);
    pvSkySprite = c;
    return c;
  }

  /* 星穹星点：沿用主图星空的世界坐标分格（STAR_CELL / STAR_PER_CELL + starSeed），确定性；
     2 层：细星（小方点）+ 亮星（带光晕）；随 yaw / pitch 反向 0.08× 视差，位移不足 0.05px 不重画 */
  function pvDrawSky(pv, force) {
    if (!pv || !pvSkyEl) return;
    var rect = pvEl.getBoundingClientRect();
    var w = Math.max(1, rect.width);
    var h = Math.max(1, rect.height);
    var dpr = Math.min(2, window.devicePixelRatio || 1);
    var cw = Math.round(w * dpr), ch = Math.round(h * dpr);
    var resized = pvSkyEl.width !== cw || pvSkyEl.height !== ch;
    if (resized) { pvSkyEl.width = cw; pvSkyEl.height = ch; }
    var ox = -pv.yaw * PV_SKY_PAR;
    var oy = -(pv.pitch - pvIdlePitch()) * PV_SKY_PAR;
    if (!force && !resized && Math.abs(ox - pvSkyDrawn.ox) < 0.05 && Math.abs(oy - pvSkyDrawn.oy) < 0.05) return;
    pvSkyDrawn.ox = ox;
    pvSkyDrawn.oy = oy;
    var ctx = pvSkyEl.getContext('2d');
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    var sprite = pvSkyGlowTile();
    var i0 = Math.floor((0 - ox) / STAR_CELL), i1 = Math.floor((w - ox) / STAR_CELL);
    var j0 = Math.floor((0 - oy) / STAR_CELL), j1 = Math.floor((h - oy) / STAR_CELL);
    for (var ci = i0; ci <= i1; ci++) {
      for (var cj = j0; cj <= j1; cj++) {
        var seed = starSeed(ci, cj) || 20261221;
        var bx = ci * STAR_CELL, by = cj * STAR_CELL;
        for (var k = 0; k < STAR_PER_CELL; k++) {
          seed = (Math.imul(seed, 1103515245) + 12345) & 0x7fffffff;
          var wx = bx + (seed / 0x7fffffff) * STAR_CELL;
          seed = (Math.imul(seed, 1103515245) + 12345) & 0x7fffffff;
          var wy = by + (seed / 0x7fffffff) * STAR_CELL;
          seed = (Math.imul(seed, 1103515245) + 12345) & 0x7fffffff;
          var rr = 0.35 + (seed / 0x7fffffff) * 1.1;
          seed = (Math.imul(seed, 1103515245) + 12345) & 0x7fffffff;
          var op = 0.2 + (seed / 0x7fffffff) * 0.6;
          seed = (Math.imul(seed, 1103515245) + 12345) & 0x7fffffff;
          var bright = (seed / 0x7fffffff) < 0.12;
          var sx = wx + ox, sy = wy + oy;
          if (sx < -12 || sx > w + 12 || sy < -12 || sy > h + 12) continue;
          if (bright && sprite) {
            var gsz = 8 + rr * 4;           // 直径 8–12px ≈ 4px 半透明光晕
            ctx.globalAlpha = Math.min(1, op + 0.25);
            ctx.drawImage(sprite, sx - gsz / 2, sy - gsz / 2, gsz, gsz);
            ctx.globalAlpha = 1;
            ctx.fillStyle = '#f8fafc';
            ctx.fillRect(sx - rr * 0.9, sy - rr * 0.9, rr * 1.8, rr * 1.8);
          } else {
            ctx.fillStyle = 'rgba(203, 213, 225, ' + op.toFixed(2) + ')';
            ctx.fillRect(sx - rr * 0.6, sy - rr * 0.6, rr * 1.2, rr * 1.2);
          }
        }
      }
    }
  }

  function hexRgbStr(hex) {
    var s = String(hex || '').trim();
    var m = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(s);
    if (!m) return '';
    var h = m[1];
    if (h.length === 3) h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2];
    return parseInt(h.slice(0, 2), 16) + ', ' + parseInt(h.slice(2, 4), 16) + ', ' + parseInt(h.slice(4, 6), 16);
  }

  /* 外部光晕：随 look.glow，量级 0 0 80px rgba(color, .25) */
  function pvApplyGlow(p) {
    if (!pvGlowEl) return;
    var lk = lookOf(p);
    var rgb = hexRgbStr(planetColor(p));
    if (!rgb) { pvGlowEl.style.boxShadow = 'none'; return; }
    var a = 0.08 + lk.glow * 0.3;         // 0.08–0.38
    var blur = (48 + lk.glow * 64).toFixed(0);   // 48–112px
    var spread = (4 + lk.glow * 12).toFixed(0);
    pvGlowEl.style.boxShadow = '0 0 ' + blur + 'px ' + spread + 'px rgba(' + rgb + ', ' + a.toFixed(2) + ')';
  }

  /* 行星环：和球体同一套旋转矩阵，把赤道面半径 1.9R 的圆环投影成椭圆（画面内倾斜 -18°）；
     整圈画成一个闭合椭圆描边（无断口），再用「过半平面裁切」拆成前半（画在球上）与后半（再过球面 mask → 被球挡）：
     z 在屏幕坐标里是线性的，z=0 对应的直径把椭圆正好切成前/后两半，两半共用同一条切边、不叠色也不留缝 */
  function pvUpdateRing(pv) {
    if (!pvRingSvg) return;
    var p = state.byId.get(pv.id);
    if (!p) return;
    var lk = lookOf(p);
    if (!lk.ring || !pv.gl || pv.glLost) {
      if (pv.ringOff !== true) { pv.ringOff = true; pvRingSvg.style.display = 'none'; }
      return;
    }
    if (pv.ringOff !== false) { pv.ringOff = false; pvRingSvg.style.display = ''; }
    if (!pv.ringStyled) {
      pv.ringStyled = true;
      var color = lk.color2 || planetColor(p);
      var sw = (PVR_G * 0.2).toFixed(1);
      [pvRingBackEl, pvRingFrontEl].forEach(function (node) {
        if (!node) return;
        node.setAttribute('stroke', color);
        node.setAttribute('stroke-width', sw);
        node.setAttribute('opacity', '.62');
        node.setAttribute('stroke-linejoin', 'round');
      });
    }
    var RR = PVR_G * 1.9;
    var cyv = Math.cos(pv.yaw), syv = Math.sin(pv.yaw);
    var cp = Math.cos(pv.pitch), sp = Math.sin(pv.pitch);
    var roll = -18 * Math.PI / 180, cr = Math.cos(roll), sr = Math.sin(roll);
    var N = 128;
    var pts = [];
    for (var k = 0; k < N; k++) {
      var a = k / N * Math.PI * 2;
      var x0 = Math.cos(a) * RR, z0 = Math.sin(a) * RR;
      var x1 = cyv * x0 + syv * z0;
      var z1 = -syv * x0 + cyv * z0;
      var y2 = -sp * z1, z2 = cp * z1;
      var px = x1 * cr - (-y2) * sr, py = x1 * sr + (-y2) * cr;
      pts.push({ x: px, y: py, z: z2 });
    }
    var str = [];
    var cross = null, frontSample = null;
    for (k = 0; k < N; k++) {
      str.push(pts[k].x.toFixed(1) + ' ' + pts[k].y.toFixed(1));
      var s0 = pts[k], s1 = pts[(k + 1) % N];
      if (!frontSample && s0.z >= 0) frontSample = s0;
      if (!cross && (s0.z >= 0) !== (s1.z >= 0)) {
        var t = s0.z / (s0.z - s1.z);
        cross = { x: s0.x + (s1.x - s0.x) * t, y: s0.y + (s1.y - s0.y) * t };
      }
    }
    var d = 'M ' + str.join(' L ') + ' Z';
    if (pvRingFrontEl) pvRingFrontEl.setAttribute('d', d);
    if (pvRingBackEl) pvRingBackEl.setAttribute('d', d);
    if (cross && frontSample) {
      var cl = Math.sqrt(cross.x * cross.x + cross.y * cross.y) || 1;
      var ux = cross.x / cl, uy = cross.y / cl;      // 切边方向（直径）
      var nx = -uy, ny = ux;                         // 法线
      if (frontSample.x * nx + frontSample.y * ny < 0) { nx = -nx; ny = -ny; }   // n 指向 z>0 的前半
      var BIG = 420;
      function quad(sx, sy) {
        var p1 = (-ux * BIG).toFixed(1) + ' ' + (-uy * BIG).toFixed(1);
        var p2 = (ux * BIG).toFixed(1) + ' ' + (uy * BIG).toFixed(1);
        var p3 = (ux * BIG + sx * BIG).toFixed(1) + ' ' + (uy * BIG + sy * BIG).toFixed(1);
        var p4 = (-ux * BIG + sx * BIG).toFixed(1) + ' ' + (-uy * BIG + sy * BIG).toFixed(1);
        return p1 + ' ' + p2 + ' ' + p3 + ' ' + p4;
      }
      if (pvRingFrontPoly) pvRingFrontPoly.setAttribute('points', quad(nx, ny));
      if (pvRingBackPoly) pvRingBackPoly.setAttribute('points', quad(-nx, -ny));
    }
  }

/* 星穹资源排布 M1（主城点 + 子卫星轨道 L8）：
     第三轮口径：卫星 = 每颗一条 3D 倾斜轨道 + 一颗公转卫星点（前段盖球 / 后段被球挡）；
     主城点 = 球面正前方（初始正面）；左下 chips 与球面点双向联动。
     只在星球视图里生效：主图 sat-orbit / sat 一行不改（统合规划 §6 红线 11）。 */
  var PVS_G = 105;                     // 球半径（#pv-sats viewBox 单位；1 单位 = 球直径 / 210 px）
  var PVS_VB = 290;                    // #pv-sats viewBox 半径（±290 能画下 2.55R 上限）
  var PVS_N = 96;                      // 每条轨道采样点数
  var PVS_TILT = [6, -8, 12, -10, 9];  // 倾角（度），各颗小异
  var PVS_NODE_STEP = 67;              // 升交角步进（度）
  var PVS_ROLL = -18 * Math.PI / 180;  // 画面 roll（与行星环同一套）

  function pvsDeg(d) { return d * Math.PI / 180; }

  /* 轨道半径（R）：n=1 → 1.50R；n>1 → 1.35 + step·i（step = min(0.30, 0.80/(n−1))），上限 2.15R；
     look.ring 时落在环带 1.78–2.02R 的改到 2.08R 起（依次 +0.15R，上限 2.55R），不与环叠成粗线 */
  function pvsRadii(n, hasRing) {
    var out = [], i, j;
    if (n <= 0) return out;
    var step = n > 1 ? Math.min(0.30, 0.80 / (n - 1)) : 0;
    for (i = 0; i < n; i++) out.push(n === 1 ? 1.50 : Math.min(2.15, 1.35 + step * i));
    if (!hasRing) return out;
    var moved = 0;
    for (i = 0; i < n; i++) {
      if (out[i] < 1.78 || out[i] > 2.02) continue;
      var r = 2.08 + 0.15 * moved;
      moved++;
      for (var guard = 0; guard < 8; guard++) {
        var clash = false;
        for (j = 0; j < n; j++) {
          if (j !== i && Math.abs(out[j] - r) < 0.15) { clash = true; break; }
        }
        if (!clash) break;
        r += 0.15;
      }
      out[i] = Math.min(2.55, r);
    }
    return out;
  }

  /* 轨道点（3D）：赤道面圆 → 绕 X 倾角 tilt → 绕 Y 升交角 node */
  function pvsOrbitPoint(theta, r, tilt, node) {
    var x = Math.cos(theta) * r, z = Math.sin(theta) * r;
    var ct = Math.cos(tilt), st = Math.sin(tilt);
    var y1 = -st * z, z1 = ct * z;
    var cn = Math.cos(node), sn = Math.sin(node);
    return { x: cn * x + sn * z1, y: y1, z: -sn * x + cn * z1 };
  }

  /* 半平面裁片：切线过中点、法线方向一侧的四边形（clipPath polygon） */
  function pvsQuad(ux, uy, mx, my, nx, ny) {
    var BIG = 600;
    var ax = mx - ux * BIG, ay = my - uy * BIG;
    var bx = mx + ux * BIG, by = my + uy * BIG;
    return ax.toFixed(1) + ' ' + ay.toFixed(1) + ' ' +
      bx.toFixed(1) + ' ' + by.toFixed(1) + ' ' +
      (bx + nx * BIG).toFixed(1) + ' ' + (by + ny * BIG).toFixed(1) + ' ' +
      (ax + nx * BIG).toFixed(1) + ' ' + (ay + ny * BIG).toFixed(1);
  }
  function pvsFullQuad() {
    var B = PVS_VB + 40;
    return (-B) + ' ' + (-B) + ' ' + B + ' ' + (-B) + ' ' + B + ' ' + B + ' ' + (-B) + ' ' + B;
  }

  /* 无 WebGL 降级：静态 SVG 球半径 96/200 = 0.48d（球体是 0.5d）→ 轨道层与资源点层按 0.96 缩一下才对得上 */
  function pvSetFallbackScale(on) {
    if (pvSatsSvg) pvSatsSvg.classList.toggle('is-fallback', !!on);
    if (pvMarkersEl) pvMarkersEl.classList.toggle('is-fallback', !!on);
  }

  /* 星球视图自己的气泡：主图 #tip 在 .main 里（body.pv-open 时被隐藏）→ 星球视图用 #pv-tip */
  function pvTipHide() { if (pvTipEl) pvTipEl.hidden = true; }

  function pvTipAt(cx, cy) {
    if (!pvTipEl || pvTipEl.hidden || !pvEl) return;
    var rect = pvEl.getBoundingClientRect();
    var w = pvTipEl.offsetWidth, h = pvTipEl.offsetHeight;
    var x = cx - rect.left + 16, y = cy - rect.top + 16;
    if (x + w > rect.width - 8) x = cx - rect.left - w - 16;
    if (y + h > rect.height - 8) y = cy - rect.top - h - 16;
    x = Math.max(8, x);
    y = Math.max(8, y);
    pvTipEl.style.transform = 'translate(' + Math.round(x) + 'px,' + Math.round(y) + 'px)';
  }

  function pvSatTipShow(p, sat, cx, cy) {
    if (!pvTipEl) return;
    pvTipEl.textContent = '';
    var h3 = document.createElement('h3');
    h3.textContent = sat.name || sat.id;
    var tag = document.createElement('span');
    tag.className = 'tier';
    tag.textContent = '卫星';
    h3.appendChild(tag);
    pvTipEl.appendChild(h3);
    var q = document.createElement('p');
    q.textContent = '所属：' + p.name;
    pvTipEl.appendChild(q);
    if (sat.path && !state.remote) {           // 手机端不显示路径（沿用 renderSatellite 的 state.remote 处理）
      var pp = document.createElement('p');
      pp.className = 'path';
      pp.setAttribute('translate', 'no');
      pp.textContent = sat.path;
      pvTipEl.appendChild(pp);
    }
    var go = document.createElement('p');
    go.className = 'go';
    go.textContent = state.mode === 'run' ? '点击打开' : state.mode === 'preview' ? '点击查看子模块' : '点击编辑子模块';
    pvTipEl.appendChild(go);
    pvTipEl.hidden = false;
    pvTipAt(cx, cy);
  }

  function pvCityTipShow(p, cx, cy) {
    if (!pvTipEl) return;
    pvTipEl.textContent = '';
    var h3 = document.createElement('h3');
    h3.textContent = p.name;
    var tag = document.createElement('span');
    tag.className = 'tier';
    tag.textContent = '主入口';
    h3.appendChild(tag);
    pvTipEl.appendChild(h3);
    var go = document.createElement('p');
    go.className = 'go';
    go.textContent = state.remote ? '点击让电脑打开中枢' : '点击打开中枢';
    pvTipEl.appendChild(go);
    pvTipEl.hidden = false;
    pvTipAt(cx, cy);
  }

  function pvDotEl() {
    var d = document.createElement('span');
    d.className = 'pv-dot';
    d.setAttribute('aria-hidden', 'true');
    return d;
  }

  function pvChipEl(iconText, name, label) {
    var b = document.createElement('button');
    b.type = 'button';
    b.className = 'pv-chip';
    b.setAttribute('aria-label', label);
    var ic = document.createElement('span');
    ic.className = 'pv-chip-ic';
    ic.setAttribute('aria-hidden', 'true');
    ic.textContent = iconText;
    var nm = document.createElement('span');
    nm.className = 'pv-chip-nm';
    nm.textContent = name;
    b.appendChild(ic);
    b.appendChild(nm);
    return b;
  }

  /* 批 17 修补：星球视图 ·「卫星大小」面板 —— 第一行「全部卫星 · 默认」，下面每颗卫星各一行滑条（12–64px） */
  function pvSatPanelEls() {
    return { panel: $('pv-sat-panel'), rows: $('pv-sat-rows'), btn: $('pv-sat-btn') };
  }

  function pvSatPanelClose(focusBtn) {
    var e = pvSatPanelEls();
    if (e.panel) e.panel.hidden = true;
    if (e.btn) {
      e.btn.setAttribute('aria-expanded', 'false');
      if (focusBtn) { try { e.btn.focus({ preventScroll: true }); } catch (err) { /* 忽略 */ } }
    }
  }

  function pvSatRowEl(labelText, value, onInput) {
    var row = el('label', 'pv-sat-row');
    var nm = el('span', 'pv-sat-row-name', labelText);
    var rng = el('input', 'range pv-sat-range');
    rng.type = 'range';
    rng.min = String(PV_SAT_MIN);
    rng.max = String(PV_SAT_MAX);
    rng.step = '1';
    rng.value = String(value);
    rng.setAttribute('aria-label', labelText + ' 大小（px）');
    var out = el('output', 'pv-sat-row-val', value + 'px');
    rng.addEventListener('input', function () { onInput(Number(rng.value)); });
    row.appendChild(nm);
    row.appendChild(rng);
    row.appendChild(out);
    return { row: row, range: rng, out: out };
  }

  function pvSatPanelBuild(p) {
    var e = pvSatPanelEls();
    if (!e.rows || !e.panel) return;
    e.rows.textContent = '';
    var sats = (p && p.satellites) || [];
    if (!sats.length) { e.panel.hidden = true; return; }
    var all = pvSatRowEl('全部卫星 · 默认', state.satSize, function (v) { setPvSatSize(v, true); });
    all.range.id = 'pv-sat-default';
    e.rows.appendChild(all.row);
    sats.forEach(function (sat) {
      var r = pvSatRowEl(sat.name || sat.id, satSizeOf(p.id, sat.id), function (v) { setSatSizeOverride(p.id, sat.id, v); });
      r.range.dataset.sat = sat.id;
      e.rows.appendChild(r.row);
    });
  }

  /* 面板打开时同步滑条 / 读数：没有单独覆盖的卫星跟随默认值 */
  function pvSatPanelSync() {
    var pv = state.planetView;
    var e = pvSatPanelEls();
    if (!pv || !e.rows || !e.panel || e.panel.hidden) return;
    var ranges = e.rows.querySelectorAll('.pv-sat-range');
    Array.prototype.forEach.call(ranges, function (rng) {
      var sid = rng.dataset ? rng.dataset.sat : '';
      var k = sid ? satSizeKey(pv.id, sid) : '';
      var over = !!(sid && Object.prototype.hasOwnProperty.call(state.satSizes, k));
      var v = over ? state.satSizes[k] : state.satSize;
      if (!over && Number(rng.value) !== v) rng.value = String(v);
      var out = rng.parentNode ? rng.parentNode.querySelector('.pv-sat-row-val') : null;
      if (out) out.textContent = v + 'px';
    });
  }

  function pvSatPanelToggle() {
    var e = pvSatPanelEls();
    if (!e.panel || !e.btn) return;
    if (!e.panel.hidden) { pvSatPanelClose(false); return; }
    var pv = state.planetView;
    var p = pv ? state.byId.get(pv.id) : null;
    if (!p) return;
    pvSatPanelBuild(p);
    e.panel.hidden = false;
    e.btn.setAttribute('aria-expanded', 'true');
  }

  /* 刚拖完（5px 阈值后松手）400ms 内不触发资源点 click：不误开（沿用 justDraggedAt 做法） */
  function pvDragGuard(pv) { return !!(pv && pv.justDraggedAt && Date.now() - pv.justDraggedAt < 400); }

  /* 资源点 ↔ 资源条 chips 的双向高亮：idx < 0 为主城点 */
  function pvSetHot(pv, idx, on) {
    if (!pv) return;
    if (idx < 0) {
      if (pv.cityEl) pv.cityEl.classList.toggle('is-hot', on);
      if (pv.cityChip) pv.cityChip.classList.toggle('is-hot', on);
      return;
    }
    var s = (pv.satEls || [])[idx];
    if (!s) return;
    if (s.dot) s.dot.classList.toggle('is-hot', on);
    if (s.fpath) s.fpath.classList.toggle('is-hot', on);
    if (s.bpath) s.bpath.classList.toggle('is-hot', on);
    if (s.chip) s.chip.classList.toggle('is-hot', on);
  }

  /* 点卫星点 / 卫星 chip：同主图当前模式语义 ——
     预览 → 退出星球视图并打开卫星抽屉；手机端 / 触屏 → 抽屉走 /api/satellite；运行 → openSatellite；编辑 → 抽屉编辑子模块 */
  function pvSatActivate(p, sat) {
    var pv = state.planetView;
    if (!pv || pv.closing || !p || !sat) return;
    if (pvDragGuard(pv)) return;
    pvTipHide();
    pvClose(function () {
      if (state.remote || state.touchUi) {
        selectPlanet(p.id, { push: true });
        openDrawer({ type: 'satellite', planetId: p.id, satId: sat.id });
        return;
      }
      if (state.mode === 'run') { openSatellite(p.id, sat); return; }
      selectPlanet(p.id, { push: true });
      if (state.mode === 'preview') openDrawer({ type: 'satellite', planetId: p.id, satId: sat.id });
      else openDrawer({ type: 'edit', planetId: p.id, focusSat: sat.id });
    });
  }

  /* 建立资源层：主城点（球面）+ 每条卫星一条轨道（L8：整圈 path 拆前后两片，后片 mask 挖球）+ 卫星点 + 左下 chips */
  function pvResBuild(pv, p) {
    pv.satEls = [];
    pv.cityEl = null;
    pv.cityChip = null;
    pv.satT = 0;
    pvTipHide();
    if (pvResEl) pvResEl.textContent = '';
    if (pvMarkersEl) pvMarkersEl.textContent = '';
    if (pvSatsSvg) pvSatsSvg.textContent = '';
    if (!pv || !p) return;
    var sats = p.satellites || [];
    var dead = p.tier === 'draft' || !p.entry || p.entry.type === 'unknown';

    // 主城点 / 主入口 chip（无 entry 的未点亮星不显示）
    if (!dead && pvMarkersEl && pvResEl) {
      var cbtn = document.createElement('button');
      cbtn.type = 'button';
      cbtn.className = 'pv-marker pv-city-marker';
      cbtn.tabIndex = -1;
      cbtn.hidden = true;
      cbtn.setAttribute('aria-label', '打开中枢：' + p.name);
      cbtn.appendChild(pvDotEl());
      cbtn.addEventListener('pointerenter', function (ev) {
        if (ev.pointerType === 'touch') return;
        pvSetHot(pv, -1, true);
        pvCityTipShow(p, ev.clientX, ev.clientY);
      });
      cbtn.addEventListener('pointerleave', function () { pvSetHot(pv, -1, false); pvTipHide(); });
      cbtn.addEventListener('pointermove', function (ev) {
        if (ev.pointerType === 'touch') return;
        if (pvTipEl && !pvTipEl.hidden) pvTipAt(ev.clientX, ev.clientY);
      });
      cbtn.addEventListener('click', function () { if (!pvDragGuard(pv)) openPlanet(p.id); });
      pvMarkersEl.appendChild(cbtn);
      pv.cityEl = cbtn;

      var cchip = pvChipEl('◉', '主入口', '打开中枢：' + p.name);
      cchip.addEventListener('click', function () { if (!pvDragGuard(pv)) openPlanet(p.id); });
      cchip.addEventListener('pointerenter', function (ev) {
        if (ev.pointerType === 'touch') return;
        pvSetHot(pv, -1, true);
        pvCityTipShow(p, ev.clientX, ev.clientY);
      });
      cchip.addEventListener('pointerleave', function () { pvSetHot(pv, -1, false); pvTipHide(); });
      cchip.addEventListener('focus', function () { pvSetHot(pv, -1, true); });
      cchip.addEventListener('blur', function () { pvSetHot(pv, -1, false); pvTipHide(); });
      pvResEl.appendChild(cchip);
      pv.cityChip = cchip;
    }

    if (sats.length && pvSatsSvg && pvMarkersEl && pvResEl) {
      // 批 17 修补：「卫星大小」开关（展开后可调默认值，也能逐颗单独调）
      var sizeChip = pvChipEl('◐', '卫星大小', '调节子卫星点大小（可逐颗单独调）');
      sizeChip.id = 'pv-sat-btn';
      sizeChip.setAttribute('aria-expanded', 'false');
      sizeChip.setAttribute('aria-controls', 'pv-sat-panel');
      sizeChip.addEventListener('click', function () { pvSatPanelToggle(); });
      pvResEl.appendChild(sizeChip);
      var lk = lookOf(p);
      var radii = pvsRadii(sats.length, !!lk.ring);
      var defs = svgEl('defs', {});
      var maskEl = svgEl('mask', { id: 'pvs-mask', maskUnits: 'userSpaceOnUse', x: -PVS_VB, y: -PVS_VB, width: PVS_VB * 2, height: PVS_VB * 2 });
      maskEl.appendChild(svgEl('rect', { x: -PVS_VB, y: -PVS_VB, width: PVS_VB * 2, height: PVS_VB * 2, fill: '#fff' }));
      maskEl.appendChild(svgEl('circle', { cx: 0, cy: 0, r: PVS_G, fill: '#000' }));
      defs.appendChild(maskEl);
      var backG = svgEl('g', { mask: 'url(#pvs-mask)' });
      var frontG = svgEl('g', {});
      var nodeOff = hashNum(p.id, 40);

      sats.forEach(function (sat, i) {
        var fid = 'pvs-f-' + i, bid = 'pvs-b-' + i;
        var fpoly = svgEl('polygon', { points: '0 0 0 0' });
        var bpoly = svgEl('polygon', { points: '0 0 0 0' });
        var fclip = svgEl('clipPath', { id: fid });
        fclip.appendChild(fpoly);
        var bclip = svgEl('clipPath', { id: bid });
        bclip.appendChild(bpoly);
        defs.appendChild(fclip);
        defs.appendChild(bclip);
        var fpath = svgEl('path', { 'class': 'pv-orbit' });
        var bpath = svgEl('path', { 'class': 'pv-orbit' });
        var fg = svgEl('g', { 'clip-path': 'url(#' + fid + ')' });
        fg.appendChild(fpath);
        var bg = svgEl('g', { 'clip-path': 'url(#' + bid + ')' });
        bg.appendChild(bpath);
        frontG.appendChild(fg);
        backG.appendChild(bg);

        // 轨道 3D 采样（只算一次，之后每帧只做视图旋转）
        var rU = radii[i] * PVS_G;
        var tilt = pvsDeg(PVS_TILT[i % PVS_TILT.length]);
        var node = pvsDeg(i * PVS_NODE_STEP + nodeOff);
        var pts = [];
        for (var k = 0; k < PVS_N; k++) pts.push(pvsOrbitPoint(k / PVS_N * Math.PI * 2, rU, tilt, node));

        var dot = document.createElement('button');
        dot.type = 'button';
        dot.className = 'pv-marker pv-sat-marker';
        dot.tabIndex = -1;
        dot.hidden = true;
        dot.setAttribute('aria-label', '卫星：' + (sat.name || sat.id));
        dot.appendChild(pvDotEl());
        dot.addEventListener('pointerenter', function (ev) {
          if (ev.pointerType === 'touch') return;
          pvSetHot(pv, i, true);
          pvSatTipShow(p, sat, ev.clientX, ev.clientY);
        });
        dot.addEventListener('pointerleave', function () { pvSetHot(pv, i, false); pvTipHide(); });
        dot.addEventListener('pointermove', function (ev) {
          if (ev.pointerType === 'touch') return;
          if (pvTipEl && !pvTipEl.hidden) pvTipAt(ev.clientX, ev.clientY);
        });
        dot.addEventListener('click', function () { pvSatActivate(p, sat); });
        pvMarkersEl.appendChild(dot);
        dot.dataset.sat = sat.id;
        applySatDotStyle(dot, p.id, sat.id);   // 批 17 修补：这颗卫星若有单独大小覆盖，落在点上

        var chip = pvChipEl('◆', sat.name || sat.id, '卫星：' + (sat.name || sat.id));
        chip.setAttribute('data-sat', sat.id);
        chip.addEventListener('click', function () { pvSatActivate(p, sat); });
        chip.addEventListener('pointerenter', function (ev) {
          if (ev.pointerType === 'touch') return;
          pvSetHot(pv, i, true);
          pvSatTipShow(p, sat, ev.clientX, ev.clientY);
        });
        chip.addEventListener('pointerleave', function () { pvSetHot(pv, i, false); pvTipHide(); });
        chip.addEventListener('focus', function () {
          pvSetHot(pv, i, true);
          var r = chip.getBoundingClientRect();
          pvSatTipShow(p, sat, r.left + Math.min(r.width, 160), r.top);
        });
        chip.addEventListener('blur', function () { pvSetHot(pv, i, false); pvTipHide(); });
        pvResEl.appendChild(chip);

        pv.satEls.push({
          idx: i, sat: sat, r: rU, tilt: tilt, node: node,
          th0: i * 2.1 + 0.6, w: 0.45 / (1 + 0.25 * i),
          pts: pts,
          px: new Float32Array(PVS_N), py: new Float32Array(PVS_N), pz: new Float32Array(PVS_N),
          fpath: fpath, bpath: bpath, fpoly: fpoly, bpoly: bpoly,
          dot: dot, dotHidden: null, chip: chip
        });
      });

      pvSatsSvg.appendChild(defs);
      pvSatsSvg.appendChild(backG);
      pvSatsSvg.appendChild(frontG);
    } else if (!sats.length && pvResEl) {
      var note = document.createElement('p');
      note.className = 'pv-res-note';
      note.textContent = '还没有卫星：在中枢设置里加子模块后，会出现在星球上';
      pvResEl.appendChild(note);
    }
  }

  /* 每帧：主城点 + 每条轨道的前 / 后两片 + 卫星点（都跟着 pv.yaw / pv.pitch 走） */
  function pvResFrame(pv) {
    if (!pv) return;
    var cy = Math.cos(pv.yaw), sy = Math.sin(pv.yaw);
    var cp = Math.cos(pv.pitch), sp = Math.sin(pv.pitch);
    var cr = Math.cos(PVS_ROLL), sr = Math.sin(PVS_ROLL);

    // 主城点：球面正前方（3D 点 (0,0,1)），与 GL 着色器同一套旋转（球体本身没有画面 roll）
    if (pv.cityEl) {
      var gx = sy, gz1 = cy;
      var gy2 = -sp * gz1, gz2 = cp * gz1;
      pv.cityEl.style.left = (50 + gx * 50).toFixed(2) + '%';
      pv.cityEl.style.top = (50 - gy2 * 50).toFixed(2) + '%';
      var cv = gz2 >= 0.08;                 // 背面 / 贴着边缘 → 隐藏；0.08–0.2 之间淡入
      if (pv.cityEl.hidden === cv) pv.cityEl.hidden = !cv;
      pv.cityEl.style.opacity = cv ? (gz2 >= 0.2 ? '1' : Math.max(0, (gz2 - 0.08) / 0.12).toFixed(2)) : '0';
    }

    var els = pv.satEls || [];
    for (var i = 0; i < els.length; i++) {
      var s = els[i], pts = s.pts, N = pts.length;
      var xs = s.px, ys = s.py, zs = s.pz, k, k2;
      var dstr = [];
      for (k = 0; k < N; k++) {
        var q = pts[k];
        var x1 = cy * q.x + sy * q.z, z1 = -sy * q.x + cy * q.z;
        var y2 = cp * q.y - sp * z1, z2 = sp * q.y + cp * z1;
        var wy = -y2;
        xs[k] = x1 * cr - wy * sr;
        ys[k] = x1 * sr + wy * cr;
        zs[k] = z2;
        dstr.push(xs[k].toFixed(1) + ' ' + ys[k].toFixed(1));
      }
      var d = 'M ' + dstr.join(' L ') + ' Z';
      s.fpath.setAttribute('d', d);
      s.bpath.setAttribute('d', d);

      // 切边 = z=0 与椭圆的弦（两交点连线，不过圆心，不是直径）；法线指向前半
      var hasF = false, hasB = false, fset = false, fx = 0, fy = 0;
      var c1x = 0, c1y = 0, c2x = 0, c2y = 0, cn = 0;
      for (k = 0; k < N; k++) {
        k2 = (k + 1) % N;
        var za = zs[k], zb = zs[k2];
        if (za >= 0) { hasF = true; if (!fset) { fset = true; fx = xs[k]; fy = ys[k]; } } else hasB = true;
        if ((za >= 0) !== (zb >= 0)) {
          var tt = za / (za - zb);
          var ix = xs[k] + (xs[k2] - xs[k]) * tt, iy = ys[k] + (ys[k2] - ys[k]) * tt;
          if (cn === 0) { c1x = ix; c1y = iy; } else if (cn === 1) { c2x = ix; c2y = iy; }
          cn++;
        }
      }
      if (cn >= 2) {
        var ux = c2x - c1x, uy = c2y - c1y;
        var ul = Math.sqrt(ux * ux + uy * uy) || 1;
        ux /= ul; uy /= ul;
        var nx = -uy, ny = ux;
        var mx = (c1x + c2x) / 2, my = (c1y + c2y) / 2;
        if ((fx - mx) * nx + (fy - my) * ny < 0) { nx = -nx; ny = -ny; }
        s.fpoly.setAttribute('points', pvsQuad(ux, uy, mx, my, nx, ny));
        s.bpoly.setAttribute('points', pvsQuad(ux, uy, mx, my, -nx, -ny));
      } else if (hasF && !hasB) {           // 整圈都在前半球（极端角度）：不裁，整片放前层
        s.fpoly.setAttribute('points', pvsFullQuad());
        s.bpoly.setAttribute('points', '0 0 0 0');
      } else if (hasB && !hasF) {           // 整圈都在后半球：后层整片 + mask 挖球（不穿球）
        s.fpoly.setAttribute('points', '0 0 0 0');
        s.bpoly.setAttribute('points', pvsFullQuad());
      } else {                              // 兜底：两片都空（不该出现）
        s.fpoly.setAttribute('points', '0 0 0 0');
        s.bpoly.setAttribute('points', '0 0 0 0');
      }

      // 卫星点：θ = θ0 + ω·t；z<0 且投影落在球内 → 被球挡（hidden + 不可点）
      var th = s.th0 + s.w * (pv.satT || 0);
      var p3 = pvsOrbitPoint(th, s.r, s.tilt, s.node);
      var vx = cy * p3.x + sy * p3.z, vz1 = -sy * p3.x + cy * p3.z;
      var vy2 = cp * p3.y - sp * vz1, vz2 = sp * p3.y + cp * vz1;
      var vwy = -vy2;
      var X = vx * cr - vwy * sr, Y = vx * sr + vwy * cr;
      s.dot.style.left = (50 + X / PVS_G * 50).toFixed(2) + '%';
      s.dot.style.top = (50 + Y / PVS_G * 50).toFixed(2) + '%';
      var hid = vz2 < 0 && Math.sqrt(X * X + Y * Y) < PVS_G;
      if (s.dotHidden !== hid) { s.dot.hidden = hid; s.dotHidden = hid; }
    }
  }

  function pvDraw(pv) {
    if (!pv) return;
    if (pv.gl && !pv.glLost) {
      var gl = pv.gl;
      gl.viewport(0, 0, pvCanvas.width, pvCanvas.height);
      gl.clearColor(0, 0, 0, 0);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      gl.uniform1f(pv.uYaw, pv.yaw);
      gl.uniform1f(pv.uPitch, pv.pitch);
      gl.drawElements(gl.TRIANGLES, pv.idxCount, gl.UNSIGNED_SHORT, 0);
      pvUpdateRing(pv);                 // 行星环（前段盖球 / 后段被球挡）
    }
    pvDrawSky(pv, false);               // 星穹星点 + 0.08× 反向视差
    pvResFrame(pv);                     // 子卫星轨道 + 主城点 / 卫星点（无 GL 降级时同样更新）
  }

  function pvTick(now) {
    var pv = state.planetView;
    if (!pv) { pvRaf = 0; return; }
    var dt = pvLastTs ? Math.min(0.08, (now - pvLastTs) / 1000) : 0.016;
    pvLastTs = now;
    // 批 17 修补：指针停在球面上（仅当用户开了「悬停暂停公转」）/ 拖拽中 / 总开关「暂停公转」→ 不自转、卫星不公转
    var holdSpin = (state.hoverPauseOn && pv.pointerOn) || !!pv.drag || state.orbitPaused;
    if (!pv.drag) {
      if (Math.abs(pv.vYaw) > PV_STOP_V || Math.abs(pv.vPitch) > PV_STOP_V) {
        // 松手惯性：每帧 ×0.94，低于阈值停
        pv.yaw += pv.vYaw;
        pv.pitch = clamp(pv.pitch + pv.vPitch, -PV_PITCH_MAX, PV_PITCH_MAX);
        pv.vYaw *= 0.94;
        pv.vPitch *= 0.94;
        if (Math.abs(pv.vYaw) < PV_STOP_V) pv.vYaw = 0;
        if (Math.abs(pv.vPitch) < PV_STOP_V) pv.vPitch = 0;
      } else if (!state.reduced && pv.autoSpin !== false && !holdSpin) {
        pv.yaw += dt / pv.period;   // 停稳后回到缓慢自转（Q4）；「自转」按钮可暂停
      }
    }
    if (!state.reduced && pv.autoSpin !== false && !holdSpin) pv.satT = (pv.satT || 0) + dt;   // 卫星公转（Q3：与自转同停）
    pvDraw(pv);
    pvRaf = requestAnimationFrame(pvTick);
  }

  function pvStartLoop() {
    var pv = state.planetView;
    if (!pv) return;
    if (state.reduced) { pvDraw(pv); return; }
    if (!pvRaf) { pvLastTs = 0; pvRaf = requestAnimationFrame(pvTick); }
  }

  function pvStopLoop() {
    if (pvRaf) { cancelAnimationFrame(pvRaf); pvRaf = 0; }
  }

  function pvUpdateInfo(p) {
    var st = statusOf(p, state.runtime[p.id] || {}, state.jobs[p.id]);
    if (pvNameEl) pvNameEl.textContent = p.name;
    if (pvSubEl) pvSubEl.textContent = (TIER_LABEL[p.tier] || p.tier) + ' · ' + st.text;
    if (pvHintEl) {
      if (state.touchUi || state.remote) pvHintEl.textContent = '单指拖动旋转 · 点卫星点或左下资源条打开 · 点左上角返回太阳系';
      else pvHintEl.textContent = '中键按住拖动旋转 · 切手形工具（H）后左键拖动旋转 · 滚轮缩放 · 点卫星点或左下资源条打开 · 双击空白或 Home 复位 · Esc 返回';
    }
    if (pvOpenBtn) {
      var dead = p.tier === 'draft' || !p.entry || p.entry.type === 'unknown';
      var blocked = isRemoteBlocked(p);
      pvOpenBtn.disabled = dead || blocked;
      pvOpenBtn.textContent = blocked ? '该入口需在电脑上打开' : (state.remote ? '在电脑上打开' : '打开中枢');
      pvOpenBtn.title = blocked ? '该入口需在电脑上打开' : (dead ? '未点亮或入口未核对，不能打开' : '');
    }
    if (pvMobileEl) {                 // 手机端入口（手机遥控模式且该中枢有 http 入口地址时才出现）
      var mu = state.remote ? mobileUrlOf(p) : '';
      if (mu) {
        pvMobileEl.hidden = false;
        pvMobileEl.href = mu;
        pvMobileEl.setAttribute('aria-label', '在新窗口打开「' + p.name + '」手机端页面');
      } else {
        pvMobileEl.hidden = true;
        pvMobileEl.removeAttribute('href');
      }
    }
  }

  function pvResetView() {
    var pv = state.planetView;
    if (!pv) return;
    pv.yaw = pvIdleYaw();
    pv.pitch = pvIdlePitch();
    pv.scale = PV_DEFAULT_SCALE;
    pv.vYaw = 0;
    pv.vPitch = 0;
    pvLayout(pv, false);
    if (state.reduced) pvDraw(pv);
  }

  function pvZoom(factor) {
    var pv = state.planetView;
    if (!pv) return;
    pv.scale = clamp(pv.scale * factor, PV_MIN_SCALE, PV_MAX_SCALE);
    pvLayout(pv, false);
    if (state.reduced) pvDraw(pv);
  }

  function pvIsUiTarget(ev) {
    var t = ev.target;
    return !!(t && t.closest && t.closest('.pv-head, .pv-actions, .tool-bar, .pv-res, .pv-sat-panel'));
  }

  function pvPointerDown(ev) {
    var pv = state.planetView;
    if (!pv || pv.closing || pvIsUiTarget(ev)) return;
    var rotate = false;
    if (ev.pointerType === 'touch') rotate = true;              // 触屏单指＝旋转
    else if (ev.button === 1) rotate = true;                    // 鼠标中键按住拖动＝旋转
    else if (ev.button === 0 && state.tool === 'hand') rotate = true;   // 手型工具下左键拖动＝旋转
    if (rotate && ev.button !== 1 && ev.target && ev.target.closest && ev.target.closest('.pv-marker, .pv-res')) rotate = false;   // 点资源点 / 资源条不旋转（走 click）
    if (!rotate) return;                                        // 默认（选取工具）左键不旋转
    ev.preventDefault();
    pv.drag = { id: ev.pointerId, startX: ev.clientX, startY: ev.clientY, lastX: ev.clientX, lastY: ev.clientY, moved: false };
    pv.vYaw = 0;
    pv.vPitch = 0;
    pvEl.classList.add('is-dragging');
    try { pvEl.setPointerCapture(ev.pointerId); } catch (e) { /* 忽略 */ }
    hideTip();
    pvTipHide();
  }

  function pvPointerMove(ev) {
    var pv = state.planetView;
    if (!pv || !pv.drag || ev.pointerId !== pv.drag.id) return;
    if (!pv.drag.moved) {
      if (Math.abs(ev.clientX - pv.drag.startX) + Math.abs(ev.clientY - pv.drag.startY) < 5) return;
      pv.drag.moved = true;
    }
    var dx = ev.clientX - pv.drag.lastX;
    var dy = ev.clientY - pv.drag.lastY;
    pv.drag.lastX = ev.clientX;
    pv.drag.lastY = ev.clientY;
    pv.yaw += dx * PV_ROT_K;
    pv.pitch = clamp(pv.pitch + dy * PV_ROT_K, -PV_PITCH_MAX, PV_PITCH_MAX);
    pv.vYaw = dx * PV_ROT_K;
    pv.vPitch = dy * PV_ROT_K;
    if (state.reduced) pvDraw(pv);
  }

  function pvPointerEnd(ev, cancel) {
    var pv = state.planetView;
    if (!pv || !pv.drag) return;
    if (ev && ev.pointerId !== undefined && ev.pointerId !== pv.drag.id) return;
    var d = pv.drag;
    pv.drag = null;
    pvEl.classList.remove('is-dragging');
    try { pvEl.releasePointerCapture(d.id); } catch (e) { /* 忽略 */ }
    if (cancel || !d.moved) { pv.vYaw = 0; pv.vPitch = 0; }
    else pv.justDraggedAt = Date.now();
    if (state.reduced) pvDraw(pv);
  }

  function pvOnWheel(ev) {
    if (!state.planetView) return;
    ev.preventDefault();
    pvZoom(ev.deltaY < 0 ? 1.08 : 0.92);
  }

  function pvOnKey(ev) {
    var pv = state.planetView;
    if (!pv) return;
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    if (ev.key === 'Escape') {
      if (pv.drag) { pvPointerEnd(null, true); return; }   // 拖动中 → 取消拖动
      var satE = pvSatPanelEls();
      if (satE.panel && !satE.panel.hidden) { pvSatPanelClose(true); return; }   // 批 17 修补：Esc 先关「卫星大小」面板并回焦 chip
      pvClose();                                            // 否则退出星球视图
      return;
    }
    if (isTextInputTarget(ev)) return;
    var lk = String(ev.key || '').toLowerCase();
    if (lk === 'h') { ev.preventDefault(); if (!ev.repeat) setTool('hand'); return; }
    if (lk === 'v') { ev.preventDefault(); if (!ev.repeat) setTool('select'); return; }
    var step = 6 * Math.PI / 180;
    if (ev.key === 'ArrowLeft') { ev.preventDefault(); pv.yaw -= step; pv.vYaw = 0; }
    else if (ev.key === 'ArrowRight') { ev.preventDefault(); pv.yaw += step; pv.vYaw = 0; }
    else if (ev.key === 'ArrowUp') { ev.preventDefault(); pv.pitch = clamp(pv.pitch - step, -PV_PITCH_MAX, PV_PITCH_MAX); pv.vPitch = 0; }
    else if (ev.key === 'ArrowDown') { ev.preventDefault(); pv.pitch = clamp(pv.pitch + step, -PV_PITCH_MAX, PV_PITCH_MAX); pv.vPitch = 0; }
    else if (ev.key === '+' || ev.key === '=') { ev.preventDefault(); pvZoom(1.08); }
    else if (ev.key === '-' || ev.key === '_') { ev.preventDefault(); pvZoom(0.92); }
    else if (ev.key === 'Home' || ev.key === '0') { ev.preventDefault(); pvResetView(); return; }
    else return;
    if (state.reduced) pvDraw(pv);
  }

  function pvClose(after) {
    var pv = state.planetView;
    if (!pv || pv.closing) return;
    pv.closing = true;
    pvStopLoop();
    pv.drag = null;
    pvEl.classList.remove('is-dragging');
    var finish = function () {
      if (state.planetView !== pv) return;
      pvSatPanelClose(false);
      state.planetView = null;
      pvEl.hidden = true;
      document.body.classList.remove('pv-open');
      pvGlobeEl.style.transition = '';
      pvGlobeEl.style.transform = 'translate(-50%, -50%)';
      if (toolBarEl && toolBarEl.parentNode === pvEl) stage.appendChild(toolBarEl);
      pv.gl = null;                    // 不主动丢 WebGL 上下文，下次进入复用同一个上下文
      if (pvPushed) {                  // 回退进入时 push 的 #planet/<id>（手机系统返回键 / 手势也能退出）
        pvPushed = false;
        try { history.back(); } catch (e3) { /* 忽略 */ }
      } else if (/^#planet\//.test(location.hash || '')) {
        try { history.replaceState(null, '', location.pathname + location.search); } catch (e4) { /* 忽略 */ }
      }
      startLoop();                     // 退出：恢复主图 rAF（视野 / 缩放 / 选中不变）
      pvTipHide();                     // 星球视图气泡
      var a = state.angles.get(pv.id);
      if (a && a.group && a.group.focus) {
        try { a.group.focus({ preventScroll: true }); } catch (e2) { /* 旧浏览器忽略 */ }
      }
      if (typeof after === 'function') after();   // 退出后再执行（点卫星点 / chip → 回主图开卫星抽屉）
    };
    if (state.reduced || !pv.fromRect) { finish(); return; }
    var rect = pvEl.getBoundingClientRect();
    var w = pvGlobeEl.offsetWidth || 1;
    var fr = pv.fromRect;
    var dx = (fr.left + fr.width / 2) - (rect.left + rect.width * 0.5);
    var dy = (fr.top + fr.height / 2) - (rect.top + rect.height * 0.48);
    var k = Math.max(0.02, fr.width / w);
    pvGlobeEl.style.transition = 'transform .32s cubic-bezier(0.22, 1, 0.36, 1)';
    pvGlobeEl.style.transform = 'translate(-50%, -50%) translate(' + dx.toFixed(1) + 'px, ' + dy.toFixed(1) + 'px) scale(' + k.toFixed(3) + ')';
    var done = false;
    var onEnd = function () {
      if (done) return;
      done = true;
      pvGlobeEl.removeEventListener('transitionend', onEnd);
      finish();
    };
    pvGlobeEl.addEventListener('transitionend', onEnd);
    setTimeout(onEnd, 420);
  }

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
      nameLine.addEventListener('click', function () { onPlanetClick(p.id, 'list'); });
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
      var dupNames = state.dupMap && state.dupMap.get(p.id);   // 批 20 R4-25：重复路径提示
      if (dupNames && dupNames.length) {
        var dupTag = document.createElement('span');
        dupTag.className = 'entry-tag dup-tag';
        dupTag.textContent = '重复路径';
        dupTag.title = '与「' + dupNames.join('」「') + '」共用同一路径';
        subLine.appendChild(dupTag);
      }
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
      btn.addEventListener('click', function () { openPlanet(p.id, 'list'); });
      tdOpen.appendChild(btn);

      tr.appendChild(tdName);
      tr.appendChild(tdTier);
      tr.appendChild(tdStatus);
      tr.appendChild(tdOpen);
      rowsEl.appendChild(tr);

      state.rows.set(p.id, { tr: tr, status: stEl, btn: btn, nameEl: nameEl, pathEl: pathEl });
    });
  }

  /* 批 17 R4-17：列表最终可见行数（按行真实 hidden 状态累计），计数 / 空状态 / aria-live 共用 */
  function countVisibleRows() {
    var n = 0;
    state.rows.forEach(function (ref) {
      if (ref && ref.tr && !ref.tr.hidden) n += 1;
    });
    return n;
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
      var blocked = isRemoteBlocked(p);
      ref.btn.disabled = dead || busy || blocked;
      ref.btn.textContent = busy ? '启动中…' : blocked ? '需在电脑上打开' : '打开';
      ref.btn.title = blocked ? '该入口需在电脑上打开' : '';
      if (busy) ref.btn.setAttribute('aria-busy', 'true');
      else ref.btn.removeAttribute('aria-busy');
      ref.tr.classList.toggle('is-disabled', dead);
      ref.tr.classList.toggle('is-selected', state.selected === p.id);
    });
    state.visibleCount = countVisibleRows();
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
    var hiddenCount = 0;
    var exiledCount = 0;
    state.planets.forEach(function (p) {
      if (p.hidden) hiddenCount += 1;
      if (p.exile) exiledCount += 1;
    });
    var txt = vis.length + ' 个中枢 · 在线 ' + online + ' · 主行星 ' + counts.major;
    if (counts.draft) txt += ' · 未点亮 ' + counts.draft;
    if (hiddenCount) txt += ' · 已隐藏 ' + hiddenCount;
    if (exiledCount) txt += ' · 已流放 ' + exiledCount;
    if (state.visibleCount >= 0 && state.visibleCount !== vis.length) txt += ' · 当前显示 ' + state.visibleCount;
    if (state.lastCheck) txt += ' · 检查 ' + fmtClock.format(new Date(state.lastCheck));
    if (state.statusStale) {
      txt += ' · 数据过期（' + fmtClock.format(new Date(state.statusStale.at)) + ' 失败：' + state.statusStale.reason + '）';
    }
    metaEl.textContent = txt;
    metaEl.classList.toggle('is-stale', !!state.statusStale);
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
      if (!p || p.hidden || p.exile) return;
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
      btn.addEventListener('click', function () { openPlanet(item.p.id, 'list'); });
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
    // 保留 hash（#planet/<id> / #blackhole）—— 否则切模式 / 选中星球会把刷新恢复用的 hash 抹掉
    return location.pathname + (qs ? '?' + qs : '') + (location.hash || '');
  }

  function selectPlanet(id, opts) {
    opts = opts || {};
    var targetPlanet = state.byId.get(id);
    if (targetPlanet && (targetPlanet.hidden || targetPlanet.exile)) return;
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

  /* 批 17 R4-14（Q5）：Esc 清选中 —— state.selected 与 URL 的 p 一起清掉 */
  function clearSelection() {
    var id = state.selected;
    if (!id) return;
    var pa = state.angles.get(id);
    if (pa) {
      pa.group.classList.remove('is-selected');
      if (pa.orbit) pa.orbit.classList.remove('is-selected');
    }
    var prevRow = state.rows.get(id);
    if (prevRow) prevRow.tr.classList.remove('is-selected');
    state.selected = null;
    if (currentEl) { currentEl.textContent = ''; currentEl.hidden = true; }
    try { history.replaceState(null, '', buildUrl({})); } catch (e) { /* 忽略 */ }
    draw();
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

  /* 批 20 R4-25：搜索加权——名称命中 3 分 · 别名命中 2 分 · 路径 / 备注 / 卫星名 1 分 */
  function searchScore(p, q) {
    if (String(p.name || '').toLowerCase().indexOf(q) !== -1) return 3;
    var aliases = p.aliases || [];
    for (var i = 0; i < aliases.length; i++) {
      if (String(aliases[i] || '').toLowerCase().indexOf(q) !== -1) return 2;
    }
    var hay = [p.path || '', p.note || '', p.id, TIER_LABEL[p.tier] || '']
      .concat((p.satellites || []).map(function (s) { return s.name; }))
      .join(' ').toLowerCase();
    return hay.indexOf(q) !== -1 ? 1 : 0;
  }

  /* 批 20 R4-25：最近 / 常用排序——从本机已有的 recent 与 metrics 里汇总（不新增接口） */
  function recentRankMap() {
    var last = {};
    var count = {};
    (state.recent || []).forEach(function (it) {
      if (!it || !it.id) return;
      var t = it.ts ? Date.parse(it.ts) : 0;
      if (!(it.id in last) || (t || 0) > last[it.id]) last[it.id] = t || 0;
      count[it.id] = (count[it.id] || 0) + 1;
    });
    (state.metrics || []).forEach(function (it) {
      if (!it || !it.id) return;
      count[it.id] = (count[it.id] || 0) + 1;
      var t = it.ts ? Date.parse(it.ts) : 0;
      if (!(it.id in last) || (t || 0) > last[it.id]) last[it.id] = t || 0;
    });
    return { last: last, count: count };
  }

  /* 批 20 R4-25：按搜索分数 / 最近常用重排列表行（不改 state.planets 与星图轨道顺序） */
  function orderRows(q) {
    var rank = state.sortRecent ? recentRankMap() : null;
    var baseIdx = {};
    state.planets.forEach(function (p, i) { baseIdx[p.id] = i; });
    var scoreMap = {};
    if (q) state.planets.forEach(function (p) { scoreMap[p.id] = searchScore(p, q); });
    var sorted = state.planets.slice().sort(function (a, b) {
      if (q) {
        var d = (scoreMap[b.id] || 0) - (scoreMap[a.id] || 0);
        if (d) return d;
      }
      if (rank) {
        var la = rank.last[a.id] || 0;
        var lb = rank.last[b.id] || 0;
        if (la !== lb) return lb - la;
        var ca = rank.count[a.id] || 0;
        var cb = rank.count[b.id] || 0;
        if (ca !== cb) return cb - ca;
      }
      return baseIdx[a.id] - baseIdx[b.id];
    });
    // 批 22 P4：DOM 里已经是这个顺序就不重排（每敲一个字母都省掉整表 appendChild）
    var same = rowsEl.children.length === sorted.length;
    for (var si = 0; same && si < sorted.length; si++) {
      var curRef = state.rows.get(sorted[si].id);
      if (!curRef || rowsEl.children[si] !== curRef.tr) same = false;
    }
    if (same) return;
    var frag = document.createDocumentFragment();
    sorted.forEach(function (p) {
      var ref = state.rows.get(p.id);
      if (ref) frag.appendChild(ref.tr);
    });
    rowsEl.appendChild(frag);
  }

  /* 批 20 R4-25：重复路径提示——同 path / 同 target 的两个及以上行星互相标记 */
  function computeDupMap() {
    var groups = {};
    function add(key, p) {
      var k = String(key || '').trim().replace(/[\\/]+$/, '').toLowerCase();
      if (!k) return;
      if (!groups[k]) groups[k] = [];
      if (groups[k].indexOf(p) === -1) groups[k].push(p);
    }
    visPlanets().forEach(function (p) {
      add(p.path, p);
      var e = p.entry || {};
      if (e.type === 'folder') add(e.target, p);
      else if (e.type === 'file') add(e.html, p);
    });
    var map = new Map();
    Object.keys(groups).forEach(function (k) {
      var list = groups[k];
      if (list.length < 2) return;
      list.forEach(function (p) {
        if (!map.has(p.id)) map.set(p.id, []);
        list.forEach(function (other) {
          if (other.id !== p.id && map.get(p.id).indexOf(other.name) === -1) map.get(p.id).push(other.name);
        });
      });
    });
    return map;
  }

  function applyFilters() {
    var q = (state.searchQ || '').trim().toLowerCase();
    var matched = null;
    if (q) {
      matched = new Set();
      visPlanets().forEach(function (p) {
        if (searchScore(p, q) > 0) matched.add(p.id);
      });
    }
    state.matchIds = matched;
    if (q) {
      if (q !== state.lastUsageQ) {
        state.lastUsageQ = q;
        usageSend({ kind: 'search', search: { field: 'all', hit: !!(matched && matched.size), count: matched ? matched.size : 0 } });
      }
    } else {
      state.lastUsageQ = '';
    }

    orderRows(q);
    state.planets.forEach(function (p) {
      var hit = !matched || matched.has(p.id);
      var vis = !p.hidden && !p.exile && !(state.onlyLit && p.tier === 'draft');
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
    state.visibleCount = countVisibleRows();
    if (emptyEl) {
      var noneVisible = state.visibleCount === 0;
      emptyEl.hidden = !noneVisible;
      if (noneVisible) {
        emptyEl.textContent = q ? '没有匹配的中枢，换个关键词试试。'
          : state.onlyLit ? '没有已点亮的中枢：取消「只看已点亮」可看全部。'
            : '还没有可见的中枢：去「中枢设置」新建或恢复一颗星球。';
      }
    }
    updateMeta();
  }

  /* 批 17 R4-12：请求结果统一成「信封」{ok, status, offline, parseError, data, code, message}。
     离线 / 超时也 resolve（不再 reject）：调用方按 offline / parseError / HTTP 状态 / ok:false 区分原因 */
  function requestJson(url, options, timeoutMs) {
    var opts = Object.assign({}, options || {});
    var ctrl = typeof AbortController === 'function' ? new AbortController() : null;
    var timer = 0;
    if (ctrl) {
      opts.signal = ctrl.signal;
      timer = setTimeout(function () { ctrl.abort(); }, timeoutMs || 8000);
    }
    function clearTimer() { if (timer) { clearTimeout(timer); timer = 0; } }
    return fetch(url, opts).then(function (res) {
      clearTimer();
      return res.text().then(function (text) {
        var data = null;
        var parsed = false;
        try { data = JSON.parse(text); parsed = true; } catch (err) { data = null; }
        if (parsed && data && typeof data === 'object' && !Array.isArray(data)) {
          var httpOk = res.status >= 200 && res.status < 300;
          var bodyOk = data.ok !== false;
          return {
            ok: httpOk && bodyOk,
            status: res.status,
            offline: false,
            parseError: false,
            data: data,
            code: data.code || (httpOk ? (bodyOk ? '' : 'failed') : 'http-' + res.status),
            message: data.message || (httpOk ? '' : 'HTTP ' + res.status)
          };
        }
        var msg = '启动器返回了无法解析的内容（HTTP ' + res.status + '）';
        if (res.status === 404) msg += '：启动器可能还是旧版本，请关闭「启动-太阳系.cmd」窗口后重新运行';
        return { ok: false, status: res.status, offline: false, parseError: true, data: null, code: 'parse-error', message: msg };
      });
    }, function (err) {
      clearTimer();
      var timedOut = !!(err && err.name === 'AbortError');
      return {
        ok: false, status: 0, offline: true, parseError: false, data: null,
        code: timedOut ? 'timeout' : 'offline',
        message: timedOut ? '启动器响应超时' : '连不上启动器'
      };
    });
  }

  /* 旧调用点沿用「拿 data 对象」的写法：离线仍抛错（进 .catch → 离线提示）；
     解析失败 / 非 JSON 错误响应没有 data 时合成 {ok:false, code, message}（不删既有 message 口径） */
  function unwrapJson(env) {
    if (env && env.data && typeof env.data === 'object') return env.data;
    return {
      ok: false,
      code: (env && env.code) || 'error',
      httpStatus: env ? env.status : 0,
      message: (env && env.message) || '请求失败'
    };
  }

  function postJson(url, body, timeoutMs) {
    return requestJson(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {})
    }, timeoutMs || 8000).then(function (env) {
      if (env.offline) throw new Error(env.message || 'offline');
      return unwrapJson(env);
    });
  }

  function getJson(url, timeoutMs) {
    return requestJson(url, { cache: 'no-store' }, timeoutMs || 8000).then(function (env) {
      if (env.offline) throw new Error(env.message || 'offline');
      return unwrapJson(env);
    });
  }

  /* 批 19 R4-21：本机使用度量埋点 —— 只上报聚合字段（来源 / 有无结果 / 计数 / 模式 / 抽屉类型），
     不上报搜索词、路径与任何业务文本；手机端页面不上报（手机端动作由启动器记 remote），失败静默 */
  var usageQueue = [];
  var usageTimer = 0;
  /* 批 22 P2：攒 1.5 秒或满 10 条再发一次（后端一次最多收 50 条）；页面隐藏 / 离开时冲掉 */
  function usageFlush() {
    if (usageTimer) { clearTimeout(usageTimer); usageTimer = 0; }
    if (!usageQueue.length) return;
    if (state.remote || state.usageEnabled === false) { usageQueue.length = 0; return; }
    var batch = usageQueue.splice(0, 50);
    try {
      fetch('/api/usage/event', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ events: batch }),
        keepalive: true
      }).catch(function () { /* 统计失败不影响主流程 */ });
    } catch (e) { /* 忽略 */ }
  }
  function usageSend(ev) {
    if (!ev || !ev.kind || state.remote) return;
    if (state.usageEnabled === false) return;
    usageQueue.push(ev);
    if (usageQueue.length >= 10) { usageFlush(); return; }
    if (!usageTimer) usageTimer = setTimeout(usageFlush, 1500);
  }

  /* toast 可带一个动作按钮（如「撤销」，8 秒） */
  function toast(text, ms, action) {
    toastEl.textContent = '';
    toastEl.appendChild(el('span', '', text || ''));
    var hasAct = !!(action && action.label && typeof action.fn === 'function');
    if (hasAct) {
      var actBtn = el('button', 'toast-act', action.label);
      actBtn.type = 'button';
      actBtn.addEventListener('click', function () {
        if (toastEl._timer) { clearTimeout(toastEl._timer); toastEl._timer = 0; }
        toastEl.classList.remove('show');
        action.fn();
      });
      toastEl.appendChild(actBtn);
    }
    toastEl.classList.toggle('has-act', hasAct);
    toastEl.classList.add('show');
    if (toastEl._timer) clearTimeout(toastEl._timer);
    toastEl._timer = setTimeout(function () {
      toastEl.classList.remove('show');
      toastEl._timer = 0;
    }, ms || 4200);
  }

  function paintLauncher(online) {
    launcherEl.classList.toggle('offline', !online);
    launcherTextEl.textContent = online ? '启动器在线' : '启动器离线';
  }

  function applyRemoteMode() {
    state.remote = true;
    state.mode = 'run';
    document.body.classList.add('is-remote');
    syncCompactTop();
    if (remoteBadgeEl) {
      remoteBadgeEl.hidden = false;
      remoteBadgeEl.textContent = '手机遥控';
      remoteBadgeEl.title = '手机端：只看状态 + 叫电脑打开；不能改配置';
    }
    if (dockHint) dockHint.textContent = '手机端：只看状态 + 叫电脑打开；不能改配置';
    bhApplyAvailability();
  }

  function showGate() {
    if (state.gateShown || !gateEl) return;
    state.gateShown = true;
    gateEl.hidden = false;
    document.body.classList.add('has-gate');
    var appEl = document.getElementById('app');
    if (appEl && 'inert' in appEl) appEl.inert = true;   // 闸门显示时后面的页面不可聚焦、不可点
    if (gateErrEl) gateErrEl.textContent = '';
    setTimeout(function () {
      if (gateCodeInput) gateCodeInput.focus();
    }, 60);
  }

  function handleAuthRequired(data) {
    if (data && data.authRequired) {
      showGate();
      return true;
    }
    return false;
  }

  function submitGate(ev) {
    if (ev) ev.preventDefault();
    var code = (gateCodeInput.value || '').replace(/\s+/g, '');
    if (!/^\d{6}$/.test(code)) {
      gateErrEl.textContent = '口令是 6 位数字：看电脑上「启动-太阳系.cmd」窗口里的「手机口令」那一行。';
      gateCodeInput.focus();
      return;
    }
    if (gateSubmitEl) gateSubmitEl.disabled = true;
    postJson('/api/auth', { code: code }, 8000).then(function (data) {
      if (gateSubmitEl) gateSubmitEl.disabled = false;
      if (data && data.ok) {
        location.reload();
        return;
      }
      gateErrEl.textContent = (data && data.message) || '口令不对，再试一次。';
      gateCodeInput.select();
    }).catch(function () {
      if (gateSubmitEl) gateSubmitEl.disabled = false;
      gateErrEl.textContent = '连不上电脑上的启动器：确认「启动-太阳系.cmd」窗口还开着，手机和电脑在同一个 Wi-Fi。';
    });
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
    return requestJson('/api/version', { cache: 'no-store' }, 5000).then(function (env) {
      if (env.offline) {
        showVersionBanner('连不上启动器版本接口：请确认「启动-太阳系.cmd」的窗口还开着；若刚更新过代码，请重启启动器。');
        return;
      }
      var data = env.data;
      if (!env.ok || env.parseError || !data || !data.version) {
        showVersionBanner('页面 ' + VERSION_LABEL + ' 读不到启动器版本：启动器可能还是旧版本。请关闭「启动-太阳系.cmd」窗口后重新双击运行。');
        return;
      }
      var launcherLabel = 'v' + data.version + (data.build ? ' ' + data.build : '');
      if (String(data.version) !== APP_VERSION || String(data.build || '') !== APP_BUILD) {
        showVersionBanner('页面 ' + VERSION_LABEL + ' 与启动器 ' + launcherLabel + ' 版本不一致：请关闭「启动-太阳系.cmd」窗口后重新双击运行。');
        return;
      }
      hideVersionBanner();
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

  /* 批 17 R4-12：状态刷新失败时保留上一份 runtime / jobs / recent（lastCheck 不动），
     只记下 state.statusStale = { at, reason }，由 updateMeta 打「数据过期（HH:MM 失败：原因）」
     手动刷新走 state.refreshingForce，与轮询的 state.refreshing 各自独立 */
  function statusFailReason(env) {
    if (!env) return '未知错误';
    if (env.offline) return env.code === 'timeout' ? '启动器响应超时' : '连不上启动器';
    if (env.parseError) return '返回内容无法解析';
    if (env.status && (env.status < 200 || env.status >= 300)) {
      if (env.code === 'config-broken') return '读不到配置文件';
      return 'HTTP ' + env.status + (env.message && env.message !== 'HTTP ' + env.status ? '：' + env.message : '');
    }
    return env.message || '启动器返回失败';
  }

  function refreshStatus(fresh) {
    if (state.gateShown) return Promise.resolve(null);
    if (fresh) {
      if (state.refreshingForce) return state.refreshingForce;
    } else if (state.refreshing) {
      return state.refreshing;
    }
    // 批 22 P3：平时轮询带 ?lite=1（不回全量 metrics），每 60 秒或手动刷新时拉一次完整版
    var wantMetrics = fresh || !state.metricsAt || (Date.now() - state.metricsAt > 60000);
    var req = requestJson('/api/status' + (fresh ? '?fresh=1' : (wantMetrics ? '?metrics=1' : '?lite=1')), { cache: 'no-store' }, 6000)
      .then(function (env) {
        if (env.data && env.data.authRequired) { showGate(); return null; }
        if (!env.ok) {
          if (env.offline) setLauncherOnline(false);
          var hadStale = !!state.statusStale;
          state.statusStale = { at: Date.now(), reason: statusFailReason(env) };
          updateMeta();     // 立刻打上过期标记；上一份 runtime / jobs / recent 原样保留
          if (!hadStale && !env.offline) toast('状态刷新失败：' + state.statusStale.reason + '（继续显示上一份数据）', 4200);
          return null;
        }
        setLauncherOnline(true);
        state.statusStale = null;
        var data = env.data;
        state.runtime = data.runtime || {};
        state.jobs = data.jobs || {};
        state.recent = data.recent || [];
        if (data.metrics) { state.metrics = data.metrics; state.metricsAt = Date.now(); }   // 批 22 P3
        if (data.remoteAllow) state.remoteAllow = data.remoteAllow;
        var sig = JSON.stringify([state.runtime, state.jobs, state.recent]);
        // 状态没变就跳过整批 DOM 写（配置 / 选中 / 搜索变了时那些函数自己会重画），只需清掉过期标记
        if (sig === state.lastStatusSig) { updateMeta(); return data; }
        state.lastStatusSig = sig;
        state.lastCheck = Date.now();
        updateRows();
        updateBadges();
        updateMeta();
        updateRecent();
        if (state.sortRecent) orderRows((state.searchQ || '').trim().toLowerCase());   // 批 20 R4-25：最近 / 常用排序跟着刷新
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
      .then(function (data) {
        if (fresh) state.refreshingForce = null;
        else state.refreshing = null;
        return data;
      });
    if (fresh) state.refreshingForce = req;
    else state.refreshing = req;
    return req;
  }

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
        toast((state.remote ? '电脑：' : '') + (job.message || (job.ok ? '已打开' : '打开失败')), job.ok ? 3600 : 5200);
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

  /* 手机端跳转入口 —— 把中枢 entry.url 里的 127.0.0.1 / localhost 换成手机当前访问太阳系用的主机，
     例如手机从 192.168.1.20:8799 打开太阳系 → 某个中枢 http://192.168.1.20:8792/ */
  function mobileUrlOf(p) {
    var e = p && p.entry;
    if (!e || !e.url) return '';
    var u;
    try { u = new URL(String(e.url), location.href); } catch (err) { return ''; }
    if (u.protocol !== 'http:' && u.protocol !== 'https:') return '';
    if (/^https?:$/.test(location.protocol) && location.hostname) {
      var h = u.hostname;
      if (h === '127.0.0.1' || h === 'localhost' || h === '::1' || h === '[::1]') u.hostname = location.hostname;
    }
    return u.toString();
  }

  function mobileLinkEl(p, cls) {
    var url = mobileUrlOf(p);
    if (!url) return null;
    var a = el('a', cls || 'btn', null);
    a.href = url;
    a.target = '_blank';
    a.rel = 'noopener';
    a.setAttribute('aria-label', '在新窗口打开「' + p.name + '」手机端页面');
    a.appendChild(document.createTextNode('打开手机端 '));
    var arrow = el('span', 'ext-arrow', '↗');
    arrow.setAttribute('aria-hidden', 'true');
    a.appendChild(arrow);
    return a;
  }

  function openPlanet(id, source) {
    var p = state.byId.get(id);
    if (!p || p.hidden || p.exile) return;
    if (p.tier === 'draft' || !p.entry) {
      toast('「' + p.name + '」未点亮：空目录或尚未启用');
      return;
    }
    if (p.entry.type === 'unknown') {
      toast('「' + p.name + '」入口还没核对，先在 planets.json 里补齐');
      return;
    }
    if (isRemoteBlocked(p)) {
      toast('该入口需在电脑上打开', 3200);
      return;
    }
    var job = state.jobs[id];
    if (job && job.state === 'starting') {
      toast('「' + p.name + '」正在启动中，请稍候…');
      return;
    }
    selectPlanet(id, { push: true });
    toast((state.remote ? '正在让电脑打开「' : '正在打开「') + p.name + '」…', 8000);
    var src = state.remote ? 'mobile' : (source || 'map');
    postJson('/api/open', { id: id, source: src }, 20000).then(function (data) {
      setLauncherOnline(true);
      if (handleAuthRequired(data)) return;
      if (data && data.accepted) {
        watchJob(id);
        refreshStatus();
        return;
      }
      var msg = data.message || (data.ok ? '已打开' : '打开失败');
      if (state.remote && data.ok) msg = '已在电脑上打开「' + p.name + '」';
      toast(msg, 3800);
      refreshStatus();
    }).catch(function () {
      setLauncherOnline(false);
      toast('连不上启动器：请确认「启动-太阳系.cmd」的窗口还开着', 5200);
    });
  }

  function openSatellite(planetId, sat, source) {
    var planet = state.byId.get(planetId);
    if (isRemoteBlocked(planet)) {
      toast('该入口需在电脑上打开', 3200);
      return;
    }
    toast('正在打开卫星「' + (sat.name || sat.id) + '」…', 4000);
    var src = state.remote ? 'mobile' : (source || 'map');
    postJson('/api/satellite', { id: planetId, satellite: sat.id, source: src }, 8000).then(function (data) {
      setLauncherOnline(true);
      if (handleAuthRequired(data)) return;
      var smsg = data.message || (data.ok ? '已打开' : '打开失败');
      if (state.remote && data.ok) smsg = '已在电脑上打开卫星「' + (sat.name || sat.id) + '」';
      toast(smsg, 3600);
    }).catch(function () {
      setLauncherOnline(false);
      toast('连不上启动器：请确认「启动-太阳系.cmd」的窗口还开着', 5200);
    });
  }

  function onPlanetClick(id, source) {
    // 触屏与手机遥控端先开详情抽屉，再点抽屉里的「打开」，防误触
    if (state.remote || state.touchUi) {
      selectPlanet(id, { push: true });
      openDrawer({ type: 'preview', planetId: id });
      return;
    }
    if (state.mode === 'run') { openPlanet(id, source); return; }
    selectPlanet(id, { push: true });
    if (state.mode === 'preview') {
      // 预览模式双击星球＝进入星球视图（250ms 判定；单击＝开预览抽屉，延迟约 250ms）
      if (state.pvClickTimer && state.pvClickId === id) {
        clearTimeout(state.pvClickTimer);
        state.pvClickTimer = 0;
        state.pvClickId = null;
        pvOpen(id);
        return;
      }
      if (state.pvClickTimer) {   // 上一次单击还没结算：先把它的抽屉开出来
        clearTimeout(state.pvClickTimer);
        var prevId = state.pvClickId;
        state.pvClickTimer = 0;
        state.pvClickId = null;
        if (prevId) openDrawer({ type: 'preview', planetId: prevId });
      }
      state.pvClickId = id;
      state.pvClickTimer = setTimeout(function () {
        state.pvClickTimer = 0;
        state.pvClickId = null;
        openDrawer({ type: 'preview', planetId: id });
      }, 250);
      return;
    }
    openDrawer({ type: 'edit', planetId: id });
  }

  function onSatelliteClick(planetId, sat) {
    if (state.remote || state.touchUi) {
      selectPlanet(planetId, { push: true });
      openDrawer({ type: 'satellite', planetId: planetId, satId: sat.id });
      return;
    }
    if (state.mode === 'run') { openSatellite(planetId, sat); return; }
    selectPlanet(planetId, { push: true });
    if (state.mode === 'preview') openDrawer({ type: 'satellite', planetId: planetId, satId: sat.id });
    else openDrawer({ type: 'edit', planetId: planetId, focusSat: sat.id });
  }

  function openSunDblclick() {
    if (state.remote && !remoteSunAllowed()) {
      toast('该入口需在电脑上打开', 3200);
      return;
    }
    postJson('/api/open', { id: 'sun', action: 'dblclick' }, 8000).then(function (data) {
      if (handleAuthRequired(data)) return;
      if (data && data.ok) { toast((state.remote ? '电脑：' : '') + (data.message || '已打开文档库'), 2800); return; }
      toast((data && data.message) || '打开文档库失败', 3600);
    }).catch(function () {
      setLauncherOnline(false);
      toast('连不上启动器：请确认「启动-太阳系.cmd」的窗口还开着', 3200);
    });
  }

  function openSettings() {
    if (state.remote) {
      toast('手机端：只看状态 + 叫电脑打开；不能改配置（中枢设置请在电脑上做）', 3000);
      return;
    }
    openDrawer({ type: 'settings' });
  }

  function setMode(mode) {
    if (!MODE_HINT[mode] || state.mode === mode) return;
    if (state.remote && mode !== 'run') {
      toast('手机端：只看状态 + 叫电脑打开；不能改配置（编辑与预览请在电脑上做）', 3000);
      return;
    }
    if (state.editDirty && !confirmLeaveEdit(function () { setMode(mode); })) return;   // 切模式前确认未保存修改
    var prevMode = state.mode;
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
    usageSend({ kind: 'mode', mode: { from: prevMode, to: mode } });
  }

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  function rememberDrawerTrigger() {
    var ae = document.activeElement;
    if (!ae || ae === document.body || ae === document.documentElement) return;
    if (drawerEl && drawerEl.contains(ae)) return;
    state.drawerTrigger = ae;
  }

  function restoreDrawerFocus() {
    var t = state.drawerTrigger;
    state.drawerTrigger = null;
    if (!t || t.isConnected === false) return;
    try { t.focus({ preventScroll: true }); } catch (e) { /* 旧浏览器忽略 */ }
  }

  /* 批 17 R4-13：编辑表单未保存修改保护 —— 就地确认条（沿用 .confirm-box，不做全屏遮罩） */
  function editFormEl() {
    return drawerBody ? drawerBody.querySelector('.edit-form') : null;
  }

  function markEditDirty() {
    if (!state.drawer || (state.drawer.type !== 'edit' && state.drawer.type !== 'new')) return;
    state.editDirty = true;
  }

  function closeLeaveConfirm(focusBack) {
    if (state.leaveBox && state.leaveBox.parentNode) state.leaveBox.parentNode.removeChild(state.leaveBox);
    state.leaveBox = null;
    if (focusBack) {
      var target = document.getElementById('ed-name') || (editFormEl() ? editFormEl().querySelector('input, select, textarea, button') : null);
      if (target && target.focus) { try { target.focus({ preventScroll: true }); } catch (e) { /* 忽略 */ } }
    }
  }

  function showLeaveConfirm(onLeave) {
    closeLeaveConfirm(false);
    var form = editFormEl();
    if (!form) { onLeave(); return; }
    var box = el('div', 'confirm-box edit-leave-confirm');
    box.setAttribute('role', 'group');
    box.setAttribute('aria-label', '有未保存的修改');
    box.appendChild(el('p', 'confirm-text', '有还没保存的修改：离开会丢掉这些改动。'));
    var stayBtn = el('button', 'mini-btn', '继续编辑');
    stayBtn.type = 'button';
    var leaveBtn = el('button', 'mini-btn mini-danger', '放弃修改并离开');
    leaveBtn.type = 'button';
    stayBtn.addEventListener('click', function () { closeLeaveConfirm(true); });
    leaveBtn.addEventListener('click', function () {
      closeLeaveConfirm(false);
      state.editDirty = false;
      onLeave();
    });
    box.appendChild(stayBtn);
    box.appendChild(leaveBtn);
    state.leaveBox = box;
    form.insertBefore(box, form.firstChild);
    try { box.scrollIntoView({ block: 'nearest' }); } catch (e) { /* 忽略 */ }
    stayBtn.focus();
  }

  /* 返回 true = 可以直接离开；false = 已弹出就地确认条，确认后执行 onLeave */
  function confirmLeaveEdit(onLeave) {
    if (!state.editDirty) return true;
    showLeaveConfirm(onLeave);
    return false;
  }

  function openDrawer(info) {
    if (state.editDirty && !confirmLeaveEdit(function () { openDrawer(info); })) return;
    rememberDrawerTrigger();
    state.editDirty = false;
    state.drawer = info;
    usageSend({
      kind: 'drawer',
      drawer: {
        id: (info && info.planetId) ? info.planetId : (info && info.type === 'settings' ? 'settings' : ''),
        type: info && info.type
      }
    });
    drawerEl.hidden = false;
    document.body.classList.add('has-drawer');
    renderDrawer();
  }

  function closeDrawer(force) {
    if (!force && state.editDirty) {
      confirmLeaveEdit(function () { closeDrawer(true); });
      return;
    }
    closeLeaveConfirm(false);
    state.editDirty = false;
    state.drawer = null;
    state.drawerStatusEl = null;
    drawerEl.hidden = true;
    document.body.classList.remove('has-drawer');
    drawerBody.textContent = '';
    restoreDrawerFocus();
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
    state.leaveBox = null;
    drawerBody.scrollTop = 0;
    if (d.type === 'settings') { renderSettings(); return; }
    if (d.type === 'new') { renderEdit(null); return; }
    var p = state.byId.get(d.planetId);
    if (!p) { closeDrawer(true); return; }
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
    appendLookTexture(bodyG, p, pr, lk);   // 自定义贴图（材质球）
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
    addInfo(card, '目录', p.path || (state.remote ? '（手机端不显示路径）' : '（未配置）'), true);
    if (p.note) addInfo(card, '说明', p.note);
    body.appendChild(card);

    var actions = el('div', 'drawer-actions');
    var blocked = isRemoteBlocked(p);
    var openBtn = el('button', 'btn btn-primary', blocked ? '该入口需在电脑上打开' : (state.remote ? '在电脑上打开' : '打开'));
    openBtn.type = 'button';
    var dead = p.tier === 'draft' || !p.entry || p.entry.type === 'unknown';
    if (blocked) {
      openBtn.disabled = true;
      openBtn.title = '该入口需在电脑上打开（手机端默认只允许目录 / 文件 / 网页入口）';
    } else if (dead) { openBtn.disabled = true; openBtn.title = '未点亮或入口未核对，不能打开'; }
    openBtn.addEventListener('click', function () { openPlanet(p.id, 'list'); });
    actions.appendChild(openBtn);
    if (!state.remote) {
      var editBtn = el('button', 'btn', '编辑这颗星球');
      editBtn.type = 'button';
      editBtn.addEventListener('click', function () { setMode('edit'); openDrawer({ type: 'edit', planetId: p.id }); });
      actions.appendChild(editBtn);
    }
    var pvBtn = el('button', 'btn btn-primary', '进入星球 →');
    pvBtn.type = 'button';
    pvBtn.addEventListener('click', function () { pvOpen(p.id); });
    actions.appendChild(pvBtn);
    var mobA = state.remote ? mobileLinkEl(p, 'btn') : null;      // 手机端直达该中枢的手机端页面
    if (mobA) actions.appendChild(mobA);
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
    var countEl = addInfo(card, '内容', state.remote ? '手机端不读取' : '读取中…');
    addInfo(card, '路径', sat.path || (state.remote ? '（手机端不显示路径）' : '（未配置）'), true);
    if (sat.note) addInfo(card, '说明', sat.note);
    body.appendChild(card);

    var actions = el('div', 'drawer-actions');
    var blocked = isRemoteBlocked(p);
    var openBtn = el('button', 'btn btn-primary', blocked ? '该入口需在电脑上打开' : (state.remote ? '在电脑上打开' : '打开'));
    openBtn.type = 'button';
    if (blocked) {
      openBtn.disabled = true;
      openBtn.title = '该入口需在电脑上打开（手机端默认只允许目录 / 文件 / 网页入口）';
    }
    openBtn.addEventListener('click', function () { openSatellite(p.id, sat); });
    actions.appendChild(openBtn);
    if (!state.remote) {
      var revealBtn = el('button', 'btn', '打开所在位置');
      revealBtn.type = 'button';
      revealBtn.addEventListener('click', function () {
        postJson('/api/satellite/reveal', { id: p.id, satellite: sat.id }, 6000).then(function (data) {
          if (handleAuthRequired(data)) return;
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
    }
    body.appendChild(actions);

    var contents = el('div', 'sat-contents');
    body.appendChild(contents);
    if (state.remote) {
      contents.appendChild(el('p', 'drawer-empty', '手机端：只看状态 + 叫电脑打开；不能改配置（目录内容请在电脑上查看）'));
      return;
    }
    contents.appendChild(el('p', 'drawer-empty', '读取目录内容…'));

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

  /* 删除＝移入黑洞世界（回收站，可恢复）；不再弹确认框，改成 toast「撤销」8 秒 */
  function softDeletePlanet(pid, name, after) {
    postJson('/api/edit/delete', { id: pid }, 10000).then(function (data) {
      setLauncherOnline(true);
      if (!data || !data.ok) {
        toast((data && data.message) || '删除失败', 4600);
        return;
      }
      applyConfigTweened(data.config);
      if (state.drawer && state.drawer.planetId === pid) { state.editDirty = false; closeDrawer(true); }
      if (state.bh.view) renderBhWorld();
      toast('「' + name + '」已移入黑洞世界（回收站）', 8000, {
        label: '撤销',
        fn: function () { bhRestoreKey(data.key, true); }
      });
      if (after) after();
    }).catch(function () {
      setLauncherOnline(false);
      toast('连不上启动器：请确认「启动-太阳系.cmd」的窗口还开着', 5200);
    });
  }

  /* 批 17 R4-17：设置里「隐藏 / 锁定」小操作只刷新这一行，不整页 renderSettings 重建、不整页 applyConfig */
  function mgmtSubText(p) {
    var t = p.id + ' · ' + (TIER_LABEL[p.tier] || p.tier) + (isKuiper(p) ? '（柯伊伯带）' : '');
    if (p.hidden) t += ' · 已隐藏';
    if (p.locked) t += ' · 已锁定';
    return t;
  }

  function applyMgmtRowState(row, p) {
    row.classList.toggle('is-hidden', !!p.hidden);
    var sub = row.querySelector('.mgmt-sub');
    if (sub) sub.textContent = mgmtSubText(p);
    var eye = row.querySelector('.mgmt-flag-eye');
    if (eye) {
      eye.textContent = p.hidden ? '显示' : '隐藏';
      eye.setAttribute('aria-pressed', p.hidden ? 'true' : 'false');
      eye.title = p.hidden ? '恢复显示：重新出现在星图、列表、搜索和最近打开' : '隐藏：从星图、列表、搜索、最近打开中全部消失，只在这里可见、可恢复';
      eye.setAttribute('aria-label', (p.hidden ? '恢复显示 ' : '隐藏 ') + p.name);
    }
    var lock = row.querySelector('.mgmt-flag-lock');
    if (lock) {
      lock.textContent = p.locked ? '解锁' : '锁定';
      lock.setAttribute('aria-pressed', p.locked ? 'true' : 'false');
      lock.title = p.locked ? '解锁：恢复编辑、允许删除、重新参与自动重排' : '锁定：只读 + 禁止删除 + 固定轨道（不参与自动重排）';
      lock.setAttribute('aria-label', (p.locked ? '解锁 ' : '锁定 ') + p.name);
    }
    var edit = row.querySelector('.mgmt-edit');
    if (edit) {
      edit.disabled = !!p.locked;
      edit.title = p.locked ? '已锁定：先解锁再编辑' : '';
    }
    var del = row.querySelector('.mgmt-del');
    if (del) {
      del.disabled = !!p.locked;
      del.title = p.locked ? '已锁定：先解锁再删除' : '';
    }
  }

  function refreshMgmtRow(pid) {
    if (!drawerBody) return;
    var p = state.byId.get(pid);
    if (!p) return;
    var rows = drawerBody.querySelectorAll('.mgmt-row');
    for (var i = 0; i < rows.length; i++) {
      if (rows[i].dataset && rows[i].dataset.id === pid) applyMgmtRowState(rows[i], p);
    }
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
      if (typeof patch.locked === 'boolean') {
        // 锁定 / 解锁：不改排序也不改轨道 → 只改内存里的标记这一行（不整页 applyConfig 重建）
        var p = state.byId.get(pid);
        if (p && data.config) {
          var np = (data.config.planets || []).filter(function (x) { return x && x.id === pid; })[0];
          if (np) p.locked = !!np.locked;
        }
      } else {
        // 隐藏 / 显示会改可见名单与轨道排布 → 重建星图但保留缩放 / 平移，不重建设置抽屉
        applyConfig(data.config, { keepView: true });
      }
      refreshMgmtRow(pid);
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
    getJson('/api/presets', 6000).then(function (data) {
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

  /* 批 18 R4-20：路径健康检查（只读列出；任何修复都必须用户确认后才写，走 /api/edit/planet 的备份 + 校验流程） */
  var HEALTH_KIND_LABEL = { 'planet-path': '行星目录', 'entry-target': '入口目标', 'satellite-path': '卫星路径' };

  function healthItemTitle(it) {
    var kind = HEALTH_KIND_LABEL[it.kind] || it.kind || '路径';
    var name = it.planetName || it.planetId || '';
    if (it.kind === 'satellite-path') name += ' · 卫星 ' + (it.satName || it.satId || '');
    return kind + '：' + name;
  }

  function fillHealthSection(sec) {
    var host = sec.querySelector('.health-body');
    if (!host) return;
    host.textContent = '';
    var items = state.pathsBad || [];
    if (!items.length) {
      host.appendChild(el('p', 'drawer-hint', '路径健康：0 失效（行星目录 / 卫星路径 / 入口目标都存在）。'));
      return;
    }
    host.appendChild(el('p', 'metric-summary', '发现 ' + items.length + ' 处路径失效（只读提示，不会自动改配置）：'));
    var list = el('div', 'health-list');
    items.forEach(function (it) {
      var row = el('div', 'health-row');
      row.dataset.kind = it.kind || '';
      row.dataset.planet = it.planetId || '';
      row.appendChild(el('p', 'health-title', healthItemTitle(it)));
      row.appendChild(el('p', 'health-raw', '字段 ' + (it.field || '') + ' · ' + (it.raw || '（空）')));
      row.appendChild(el('p', 'health-msg', it.message || '路径不存在'));
      var acts = el('div', 'health-acts');
      var editBtn = el('button', 'mini-btn', '去编辑');
      editBtn.type = 'button';
      editBtn.addEventListener('click', function () {
        var p = state.byId.get(it.planetId);
        if (!p) { toast('这颗星球已不在配置里', 3000); return; }
        if (state.mode !== 'edit') setMode('edit');
        openDrawer({ type: 'edit', planetId: it.planetId });
      });
      acts.appendChild(editBtn);
      if (it.kind === 'planet-path' || it.kind === 'satellite-path') {
        var rmBtn = el('button', 'mini-btn mini-danger', it.kind === 'planet-path' ? '移除路径绑定' : '移除该卫星');
        rmBtn.type = 'button';
        rmBtn.addEventListener('click', function () {
          var oldBox = row.querySelector('.confirm-box');
          if (oldBox) oldBox.parentNode.removeChild(oldBox);
          var box = el('div', 'confirm-box health-confirm');
          box.setAttribute('role', 'group');
          box.setAttribute('aria-label', '确认修复路径');
          box.appendChild(el('p', 'confirm-text', it.kind === 'planet-path'
            ? '确认把「' + (it.planetName || it.planetId) + '」的路径绑定移除？只改 planets.json，磁盘目录不会动。'
            : '确认从「' + (it.satName || it.satId) + '」移除卫星绑定？只改 planets.json，磁盘目录不会动。'));
          var cancelBtn = el('button', 'mini-btn', '取消');
          cancelBtn.type = 'button';
          var okBtn = el('button', 'mini-btn mini-danger', '确认移除');
          okBtn.type = 'button';
          cancelBtn.addEventListener('click', function () {
            if (box.parentNode) box.parentNode.removeChild(box);
            rmBtn.focus();
          });
          okBtn.addEventListener('click', function () {
            okBtn.disabled = true;
            fixPathIssue(it, it.kind === 'planet-path' ? 'remove-path' : 'remove-sat');
          });
          box.appendChild(cancelBtn);
          box.appendChild(okBtn);
          row.appendChild(box);
          okBtn.focus();
        });
        acts.appendChild(rmBtn);
      }
      row.appendChild(acts);
      list.appendChild(row);
    });
    host.appendChild(list);
  }

  function buildHealthSection() {
    var sec = el('section', 'drawer-section health-sec');
    sec.id = 'health-section';
    sec.appendChild(el('h3', 'drawer-section-title', '健康检查（路径）'));
    var head = el('div', 'health-head');
    var checkBtn = el('button', 'mini-btn', '重新检查');
    checkBtn.type = 'button';
    checkBtn.id = 'health-check';
    checkBtn.addEventListener('click', function () {
      checkBtn.disabled = true;
      refreshPathsHealth().then(function () { checkBtn.disabled = false; });
    });
    head.appendChild(checkBtn);
    sec.appendChild(head);
    sec.appendChild(el('div', 'health-body'));
    fillHealthSection(sec);
    return sec;
  }

  function refreshPathsHealth() {
    if (state.remote) return Promise.resolve(null);
    return getJson('/api/state', 8000).then(function (data) {
      if (!data || !Array.isArray(data.pathsBad)) return null;
      state.pathsBad = data.pathsBad;
      var sec = document.getElementById('health-section');
      if (sec && state.drawer && state.drawer.type === 'settings') fillHealthSection(sec);
      return data.pathsBad;
    }).catch(function () { return null; });
  }

  function fixPathIssue(it, action) {
    var p = state.byId.get(it.planetId);
    if (!p) { toast('这颗星球已不在配置里', 3000); refreshPathsHealth(); return; }
    var raw = Object.assign({}, p);
    if (action === 'remove-path') raw.path = '';
    if (action === 'remove-sat') raw.satellites = (p.satellites || []).filter(function (s) { return s.id !== it.satId; });
    postJson('/api/edit/planet', { planet: raw }, 12000).then(function (data) {
      setLauncherOnline(true);
      if (!data || !data.ok) {
        toast((data && data.message) || '修复失败', 4200);
        renderSettings();
        return;
      }
      toast(data.message || '已保存修复', 3200);
      applyConfig(data.config);
      renderSettings();
      refreshPathsHealth();
    }).catch(function () {
      setLauncherOnline(false);
      toast('连不上启动器：请确认「启动-太阳系.cmd」的窗口还开着', 4200);
    });
  }

  /* 批 19 R4-21：设置页「使用统计」块（GET /api/usage / 导出 Blob / 清空需确认 / 可关闭统计；不存搜索词与路径） */
  var USAGE_SOURCE_LABEL = { map: '星图', list: '列表', search: '搜索', key: '快捷键', mobile: '手机' };
  var USAGE_RESULT_LABEL = {
    ok: '成功',
    'fail-busy': '启动中（忙）',
    'fail-forbidden': '手机端未放行',
    'fail-missing': '配置里没有',
    'fail-error': '打开失败',
    fail: '失败'
  };

  function usageSummaryLines(events) {
    var list = Array.isArray(events) ? events : [];
    var wk = startOfWeek(new Date());
    var weekOk = 0;
    var okMs = [];
    var okKids7 = {};
    var fail = {};
    var sources = { map: 0, list: 0, search: 0, key: 0, mobile: 0 };
    var sourceTotal = 0;
    var searchTotal = 0;
    var searchHit = 0;
    var weekAgo = Date.now() - 7 * 24 * 3600 * 1000;
    list.forEach(function (ev) {
      if (!ev || !ev.kind) return;
      var d = ev.ts ? new Date(ev.ts) : null;
      var t = d && !isNaN(d.getTime()) ? d.getTime() : 0;
      if (ev.kind === 'open') {
        var op = ev.open || {};
        if (op.result === 'ok') {
          if (d && !isNaN(d.getTime()) && d >= wk) weekOk += 1;
          if (typeof op.ms === 'number') okMs.push(op.ms);
          if (t >= weekAgo && op.kid) okKids7[op.kid] = true;
        } else {
          var key = op.result || 'fail';
          fail[key] = (fail[key] || 0) + 1;
        }
        var src = ev.source || 'map';
        sources[src] = (sources[src] || 0) + 1;
        sourceTotal += 1;
      } else if (ev.kind === 'search') {
        searchTotal += 1;
        if (ev.search && ev.search.hit) searchHit += 1;
      }
    });
    var lines = [];
    lines.push('本周成功打开：' + weekOk + ' 次（自 ' + (wk.getMonth() + 1) + ' 月 ' + wk.getDate() + ' 日周一起）');
    lines.push('打开耗时中位数：' + fmtMs(medianOf(okMs)) + '（成功 ' + okMs.length + ' 次）');
    lines.push('7 天内用过的入口：' + Object.keys(okKids7).length + ' 个');
    var srcParts = Object.keys(sources).filter(function (k) { return sources[k] > 0; }).map(function (k) {
      return (USAGE_SOURCE_LABEL[k] || k) + ' ' + Math.round(sources[k] / sourceTotal * 100) + '%';
    });
    lines.push('来源占比：' + (sourceTotal ? srcParts.join(' · ') : '—'));
    var failKeys = Object.keys(fail);
    lines.push('失败原因：' + (failKeys.length ? failKeys.map(function (k) {
      return (USAGE_RESULT_LABEL[k] || k) + ' × ' + fail[k];
    }).join(' · ') : '无'));
    lines.push('搜索命中率：' + (searchTotal ? Math.round(searchHit / searchTotal * 100) + '%（' + searchHit + ' / ' + searchTotal + ' 次）' : '—'));
    return lines;
  }

  function fillUsageSection(sec) {
    var host = sec.querySelector('.usage-body');
    if (!host) return;
    host.textContent = '';
    var enabled = state.usageEnabled !== false;
    var toggleBtn = sec.querySelector('#usage-toggle');
    if (toggleBtn) toggleBtn.textContent = enabled ? '关闭统计' : '开启统计';
    var exportBtn = sec.querySelector('#usage-export');
    var clearBtn = sec.querySelector('#usage-clear');
    var hasEvents = !!(state.usageEvents && state.usageEvents.length);
    if (exportBtn) exportBtn.disabled = !hasEvents;
    if (clearBtn) clearBtn.disabled = !hasEvents;
    if (!enabled) host.appendChild(el('p', 'drawer-hint', '使用统计已关闭：之后不再写入本机 usage-events.json（0 写盘）。'));
    if (!hasEvents) {
      host.appendChild(el('p', 'drawer-hint', '还没有使用记录：点开中枢、搜索、切模式、开抽屉后会出现（只记聚合字段，不记搜索词与路径）。'));
      return;
    }
    usageSummaryLines(state.usageEvents).forEach(function (line, i) {
      host.appendChild(el('p', i === 0 ? 'metric-summary usage-line' : 'metric-summary', line));
    });
    host.appendChild(el('p', 'drawer-hint', '记录在本机 usage-events.json（最多 ' + (state.usageLimit || 1000) + ' 条，不上云）；导出 JSON 只含事件数组。'));
  }

  function loadUsageSection(sec) {
    return getJson('/api/usage', 8000).then(function (data) {
      if (!data || !data.ok) return;
      state.usageEnabled = data.enabled !== false;
      state.usageEvents = Array.isArray(data.events) ? data.events : [];
      state.usageLimit = data.limit || 1000;
      var host = (sec && sec.isConnected) ? sec : document.getElementById('usage-section');
      if (host) fillUsageSection(host);
    }).catch(function () { /* 读不到统计不打扰 */ });
  }

  function exportUsage() {
    var payload = { exportedAt: new Date().toISOString(), events: state.usageEvents || [] };
    var blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
    var url = URL.createObjectURL(blob);
    var a = document.createElement('a');
    var d = new Date();
    var stamp = d.getFullYear() + String(d.getMonth() + 1).padStart(2, '0') + String(d.getDate()).padStart(2, '0');
    a.href = url;
    a.download = '太阳系-使用统计-' + stamp + '.json';
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
  }

  function buildUsageSection() {
    var sec = el('section', 'drawer-section usage-sec');
    sec.id = 'usage-section';
    sec.appendChild(el('h3', 'drawer-section-title', '使用统计（本机）'));
    var acts = el('div', 'usage-acts');
    var toggleBtn = el('button', 'mini-btn', '关闭统计');
    toggleBtn.type = 'button';
    toggleBtn.id = 'usage-toggle';
    toggleBtn.addEventListener('click', function () {
      var want = state.usageEnabled === false;
      toggleBtn.disabled = true;
      postJson('/api/usage/config', { enabled: want }, 8000).then(function (data) {
        toggleBtn.disabled = false;
        if (!data || !data.ok) { toast((data && data.message) || '切换统计开关失败', 3600); return; }
        state.usageEnabled = data.enabled !== false;
        toast(data.message || (state.usageEnabled ? '已开启使用统计' : '已关闭使用统计'), 2800);
        fillUsageSection(sec);
      }).catch(function () {
        toggleBtn.disabled = false;
        setLauncherOnline(false);
        toast('连不上启动器：请确认「启动-太阳系.cmd」的窗口还开着', 4200);
      });
    });
    var exportBtn = el('button', 'mini-btn', '导出 JSON');
    exportBtn.type = 'button';
    exportBtn.id = 'usage-export';
    exportBtn.addEventListener('click', exportUsage);
    var clearBtn = el('button', 'mini-btn mini-danger', '清空');
    clearBtn.type = 'button';
    clearBtn.id = 'usage-clear';
    clearBtn.addEventListener('click', function () {
      var old = sec.querySelector('.usage-confirm');
      if (old) old.parentNode.removeChild(old);
      var box = el('div', 'confirm-box usage-confirm');
      box.setAttribute('role', 'group');
      box.setAttribute('aria-label', '确认清空使用统计');
      box.appendChild(el('p', 'confirm-text', '确认清空本机使用统计（usage-events.json 里的事件清空，不可撤销）？'));
      var cancelBtn = el('button', 'mini-btn', '取消');
      cancelBtn.type = 'button';
      var okBtn = el('button', 'mini-btn mini-danger', '确认清空');
      okBtn.type = 'button';
      cancelBtn.addEventListener('click', function () {
        if (box.parentNode) box.parentNode.removeChild(box);
        clearBtn.focus();
      });
      okBtn.addEventListener('click', function () {
        okBtn.disabled = true;
        postJson('/api/usage/clear', { confirm: true }, 8000).then(function (data) {
          if (!data || !data.ok) {
            okBtn.disabled = false;
            toast((data && data.message) || '清空失败', 3600);
            return;
          }
          state.usageEvents = [];
          toast(data.message || '已清空使用统计', 2800);
          loadUsageSection(sec);
        }).catch(function () {
          okBtn.disabled = false;
          setLauncherOnline(false);
          toast('连不上启动器：请确认「启动-太阳系.cmd」的窗口还开着', 4200);
        });
      });
      box.appendChild(cancelBtn);
      box.appendChild(okBtn);
      sec.appendChild(box);
      okBtn.focus();
    });
    acts.appendChild(toggleBtn);
    acts.appendChild(exportBtn);
    acts.appendChild(clearBtn);
    sec.appendChild(acts);
    sec.appendChild(el('div', 'usage-body'));
    fillUsageSection(sec);
    loadUsageSection(sec);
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
    var subIn = textInput('sys-subtitle', sysCfg.subtitle || (state.cfg && state.cfg.label) || '', '例如：家用机（最多 24 字）', 24);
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
    var presetHint = el('p', 'drawer-hint', '预设放在 presets/ 目录（每份是一整套 planets.json）；切换前会先给你看差异，确认后才会写入，并把当前配置备份到 _backups。');
    presetSec.appendChild(presetHint);
    var presetErr = el('p', 'form-error');
    presetErr.setAttribute('role', 'alert');
    presetErr.hidden = true;
    presetSec.appendChild(presetErr);
    body.appendChild(presetSec);
    refreshPresetSelect(presetSel, presetBtn, presetHint);

    var presetConfirm = null;
    function clearPresetConfirm() {
      if (presetConfirm && presetConfirm.parentNode) presetConfirm.parentNode.removeChild(presetConfirm);
      presetConfirm = null;
    }
    function showPresetError(msg) {
      presetErr.textContent = msg || '';
      presetErr.hidden = !msg;
    }
    function presetDiffLine(it) {
      var before = it.before || '（无）';
      var after = it.after || '（无）';
      return (it.name || it.id) + ' · ' + it.field + '：' + before + ' → ' + after;
    }
    function showPresetConfirm(name, data) {
      clearPresetConfirm();
      var box = el('div', 'confirm-box preset-confirm');
      box.setAttribute('role', 'group');
      box.setAttribute('aria-label', '确认切换预设');
      box.appendChild(el('p', 'confirm-text', '预设「' + name + '」可能包含启动命令：请先核对差异，勾选确认后再切换。'));
      var diff = (data && data.diff) || {};
      var counts = diff.counts || {};
      box.appendChild(el('p', 'confirm-sub preset-diff-summary',
        '新增 ' + (counts.added || 0) + ' 颗 · 移除 ' + (counts.removed || 0) + ' 颗 · 字段改动 ' + (counts.changed || 0)
        + ' 颗 · 命令 ' + (counts.commands || 0) + ' · 路径 ' + (counts.paths || 0) + ' · URL ' + (counts.urls || 0)));
      var lines = [];
      if (diff.added && diff.added.length) lines.push('新增 ID：' + diff.added.join('、'));
      if (diff.removed && diff.removed.length) lines.push('移除 ID：' + diff.removed.join('、'));
      (diff.commands || []).forEach(function (it) { lines.push('命令 · ' + presetDiffLine(it)); });
      (diff.paths || []).forEach(function (it) { lines.push('路径 · ' + presetDiffLine(it)); });
      (diff.urls || []).forEach(function (it) { lines.push('URL · ' + presetDiffLine(it)); });
      if ((diff.changed || []).length) {
        lines.push('其它字段改动：' + diff.changed.map(function (c) {
          return (c.name || c.id) + '（' + (c.fields || []).join('、') + '）';
        }).join('；'));
      }
      if (!lines.length) lines.push('与原配置没有字段差异（仍会写入同一份配置并生成备份）。');
      var detail = el('div', 'preset-diff');
      lines.slice(0, 40).forEach(function (line) { detail.appendChild(el('p', '', line)); });
      if (lines.length > 40) detail.appendChild(el('p', '', '…还有 ' + (lines.length - 40) + ' 条差异未列出'));
      box.appendChild(detail);
      var chkWrap = el('label', 'f-check preset-ack');
      var chk = document.createElement('input');
      chk.type = 'checkbox';
      chk.id = 'preset-ack';
      chkWrap.appendChild(chk);
      chkWrap.appendChild(el('span', '', '我已看过差异，知道「预设可能包含启动命令」'));
      box.appendChild(chkWrap);
      var cancelBtn = el('button', 'mini-btn', '取消');
      cancelBtn.type = 'button';
      var okBtn = el('button', 'mini-btn mini-danger', '确认切换预设');
      okBtn.type = 'button';
      okBtn.disabled = true;
      chk.addEventListener('change', function () { okBtn.disabled = !chk.checked; });
      cancelBtn.addEventListener('click', function () {
        clearPresetConfirm();
        presetBtn.disabled = false;
        presetBtn.focus();
      });
      okBtn.addEventListener('click', function () {
        if (okBtn.disabled || !chk.checked) return;
        okBtn.disabled = true;
        cancelBtn.disabled = true;
        okBtn.setAttribute('aria-busy', 'true');
        okBtn.textContent = '切换中…';
        postJson('/api/presets/apply', { name: name, confirm: true }, 12000).then(function (res) {
          setLauncherOnline(true);
          if (!res || !res.ok) {
            okBtn.disabled = false;
            cancelBtn.disabled = false;
            okBtn.removeAttribute('aria-busy');
            okBtn.textContent = '确认切换预设';
            var msg = (res && res.message) || '切换预设失败';
            showPresetError(msg);
            toast(msg, 4200);
            return;
          }
          showPresetError('');
          toast(res.message || '已切换预设', 3600);
          applyConfig(res.config);
          renderSettings();
        }).catch(function () {
          okBtn.disabled = false;
          cancelBtn.disabled = false;
          okBtn.removeAttribute('aria-busy');
          okBtn.textContent = '确认切换预设';
          setLauncherOnline(false);
          toast('连不上启动器：请确认「启动-太阳系.cmd」的窗口还开着', 4200);
        });
      });
      box.appendChild(cancelBtn);
      box.appendChild(okBtn);
      presetConfirm = box;
      presetSec.insertBefore(box, presetErr);
      chk.focus();
    }
    presetBtn.addEventListener('click', function () {
      var name = presetSel.value;
      if (!name) return;
      clearPresetConfirm();
      showPresetError('');
      presetBtn.disabled = true;
      presetBtn.setAttribute('aria-busy', 'true');
      presetBtn.textContent = '读取差异…';
      postJson('/api/presets/preview', { name: name }, 12000).then(function (data) {
        setLauncherOnline(true);
        presetBtn.disabled = false;
        presetBtn.removeAttribute('aria-busy');
        presetBtn.textContent = '切换预设';
        if (!data || !data.ok) {
          var msg = (data && data.message) || '读取预设差异失败';
          showPresetError(msg);
          toast(msg, 4200);
          return;
        }
        showPresetConfirm(name, data);
      }).catch(function () {
        presetBtn.disabled = false;
        presetBtn.removeAttribute('aria-busy');
        presetBtn.textContent = '切换预设';
        setLauncherOnline(false);
        toast('连不上启动器：请确认「启动-太阳系.cmd」的窗口还开着', 4200);
      });
    });
    presetSel.addEventListener('change', function () {
      clearPresetConfirm();
      showPresetError('');
      presetBtn.disabled = false;
    });

    /* 界面 —— 左上角工具栏显示开关（默认隐藏，存 localStorage）；触屏（粗指针）整块隐藏 */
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
    var satRow = rangeField('ui-sat-size', '星球视图 · 子卫星点大小（px）', state.satSize, PV_SAT_MIN, PV_SAT_MAX, 1);
    var satRange = satRow.querySelector('input');
    if (satRange) satRange.addEventListener('input', function () { setPvSatSize(satRange.value); });
    uiSec.appendChild(satRow);
    uiSec.appendChild(el('p', 'drawer-hint', '默认 32 px，可调 ' + PV_SAT_MIN + '–' + PV_SAT_MAX + ' px；只影响进入星球后绕球公转的卫星点，立即生效并保存在本机浏览器。进入星球视图后点「卫星大小」还能逐颗单独调。'));
    /* 批 17 R4-15：暂停公转总开关（与顶栏 / ⋯ 面板同一个，localStorage solar.pause） */
    var opRow = el('label', 'ui-check');
    var opChk = el('input');
    opChk.type = 'checkbox';
    opChk.id = 'ui-orbit-pause';
    opChk.checked = !!state.orbitPaused;
    opChk.addEventListener('change', function () { setOrbitPaused(opChk.checked); });
    opRow.appendChild(opChk);
    opRow.appendChild(el('span', '', '暂停公转（主图与星球视图一起停）'));
    uiSec.appendChild(opRow);
    /* 批 17 修补：悬停暂停公转（默认关，localStorage solar.hoverpause） */
    var hpRow = el('label', 'ui-check');
    var hpChk = el('input');
    hpChk.type = 'checkbox';
    hpChk.id = 'ui-hover-pause';
    hpChk.checked = !!state.hoverPauseOn;
    hpChk.addEventListener('change', function () { setHoverPause(hpChk.checked); });
    hpRow.appendChild(hpChk);
    hpRow.appendChild(el('span', '', '悬停暂停公转（默认关：行星不会突然停住；开：主图悬停 / 聚焦行星、星球视图指针停在球面时暂停该行星系公转）'));
    uiSec.appendChild(hpRow);
    body.appendChild(uiSec);
    body.appendChild(buildHealthSection());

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
    body.appendChild(el('p', 'drawer-hint', '删除＝移入黑洞世界（回收站，可恢复）；磁盘目录不会动；每次写入前自动备份到 _backups。'));

    var list = el('div', 'mgmt-list');
    state.planets.filter(function (p) { return !p.exile; }).slice().sort(function (a, b) { return (a.orbit || 0) - (b.orbit || 0); }).forEach(function (p) {
      var row = el('div', 'mgmt-row' + (p.hidden ? ' is-hidden' : ''));
      row.dataset.id = p.id;
      var dot = el('span', 'dot');
      dot.style.background = planetColor(p);
      row.appendChild(dot);
      var meta = el('div', 'mgmt-meta');
      meta.appendChild(el('span', 'mgmt-name', p.name));
      meta.appendChild(el('span', 'mgmt-sub', mgmtSubText(p)));
      row.appendChild(meta);
      /* F8a：隐藏 / 锁定入口只在「中枢设置」这里出现；小操作只刷新这一行（批 17 R4-17） */
      var eyeBtn = el('button', 'mini-btn mgmt-flag mgmt-flag-eye', p.hidden ? '显示' : '隐藏');
      eyeBtn.type = 'button';
      eyeBtn.setAttribute('aria-pressed', p.hidden ? 'true' : 'false');
      eyeBtn.title = p.hidden ? '恢复显示：重新出现在星图、列表、搜索和最近打开' : '隐藏：从星图、列表、搜索、最近打开中全部消失，只在这里可见、可恢复';
      eyeBtn.setAttribute('aria-label', (p.hidden ? '恢复显示 ' : '隐藏 ') + p.name);
      eyeBtn.addEventListener('click', function () {
        var cur = state.byId.get(p.id) || p;
        setPlanetFlag(p.id, { hidden: !cur.hidden });
      });
      row.appendChild(eyeBtn);
      var lockBtn = el('button', 'mini-btn mgmt-flag mgmt-flag-lock', p.locked ? '解锁' : '锁定');
      lockBtn.type = 'button';
      lockBtn.setAttribute('aria-pressed', p.locked ? 'true' : 'false');
      lockBtn.title = p.locked ? '解锁：恢复编辑、允许删除、重新参与自动重排' : '锁定：只读 + 禁止删除 + 固定轨道（不参与自动重排）';
      lockBtn.setAttribute('aria-label', (p.locked ? '解锁 ' : '锁定 ') + p.name);
      lockBtn.addEventListener('click', function () {
        var cur = state.byId.get(p.id) || p;
        setPlanetFlag(p.id, { locked: !cur.locked });
      });
      row.appendChild(lockBtn);
      var editBtn = el('button', 'mini-btn mgmt-edit', '编辑');
      editBtn.type = 'button';
      editBtn.setAttribute('aria-label', '编辑 ' + p.name);
      if (p.locked) { editBtn.disabled = true; editBtn.title = '已锁定：先解锁再编辑'; }
      editBtn.addEventListener('click', function () {
        var cur = state.byId.get(p.id) || p;
        if (cur.locked) return;
        if (state.mode !== 'edit') setMode('edit');
        openDrawer({ type: 'edit', planetId: p.id });
      });
      row.appendChild(editBtn);
      var delBtn = el('button', 'mini-btn mini-danger mgmt-del', '删除');
      delBtn.type = 'button';
      delBtn.setAttribute('aria-label', '删除 ' + p.name);
      if (p.locked) { delBtn.disabled = true; delBtn.title = '已锁定：先解锁再删除'; }
      delBtn.addEventListener('click', function () {
        var cur = state.byId.get(p.id) || p;
        if (cur.locked) return;
        softDeletePlanet(p.id, p.name, function () { renderSettings(); });
      });
      row.appendChild(delBtn);
      list.appendChild(row);
    });
    body.appendChild(list);

    body.appendChild(el('p', 'drawer-hint', '左下角黑洞：鼠标移到星图最下方浮现，双击进入黑洞世界——回收站（丢入 / 删除）与流放区（流放）都在那里恢复。'));
    body.appendChild(buildMetricSection());
    body.appendChild(buildUsageSection());
    refreshPathsHealth();
  }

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

  /* 批 20 R4-24：调本机 tkinter 选择框（/api/pick-dir、/api/pick-file）；失败 / 取消 / 无图形界面都 resolve {ok:false} */
  function pickPath(kind, initial) {
    return postJson(kind === 'dir' ? '/api/pick-dir' : '/api/pick-file', { initial: initial || '' }, 130000).catch(function () {
      return { ok: false, message: '连不上启动器：可以直接手动输入路径' };
    });
  }

  function renderEntryArea(area, type, df) {
    area.textContent = '';
    function addField(id, labelText, key, placeholder, pickKind) {
      var input = textInput(id, df[key] || '', placeholder, 0);
      input.addEventListener('input', function () { df[key] = input.value; });
      if (!pickKind) {
        area.appendChild(makeField(labelText, input));
        return;
      }
      var row = el('div', 'f-row');
      var lab = el('label', 'f-label', labelText);
      lab.htmlFor = id;
      row.appendChild(lab);
      var wrap = el('div', 'f-pick');
      wrap.appendChild(input);
      var pickBtn = el('button', 'mini-btn f-pick-btn', pickKind === 'dir' ? '选择目录…' : '选择文件…');
      pickBtn.type = 'button';
      pickBtn.id = id + '-pick';
      pickBtn.addEventListener('click', function () {
        pickBtn.disabled = true;
        pickPath(pickKind, String(input.value || '').trim()).then(function (res) {
          pickBtn.disabled = false;
          if (res && res.ok && res.path) {
            input.value = res.path;
            df[key] = res.path;
            markEditDirty();
            input.focus();
            return;
          }
          if (res && res.canceled) return;
          toast((res && res.message) || '选择框打不开：可以直接手动输入路径', 3600);
        });
      });
      wrap.appendChild(pickBtn);
      row.appendChild(wrap);
      area.appendChild(row);
    }
    if (type === 'none') {
      area.appendChild(el('p', 'f-hint', '没有入口的星球会放到柯伊伯带（未点亮）。'));
    } else if (type === 'folder') {
      addField('ed-e-target', '目录 target', 'target', '相对 root 或绝对路径，如 文档\\知识库…', 'dir');
    } else if (type === 'file') {
      addField('ed-e-html', '入口页 html', 'html', '如 视觉动效研究室\\index.html…', 'file');
    } else if (type === 'cmd') {
      addField('ed-e-cmd', '启动脚本 cmd', 'cmd', '如 音频工作室\\00_入口\\启动-工作台.cmd…', 'file');
    } else if (type === 'cmd+web') {
      addField('ed-e-url', '服务地址 url', 'url', 'http://127.0.0.1:8790…');
      addField('ed-e-html', '入口页 html（可空）', 'html', '', 'file');
      addField('ed-e-script', '服务脚本 run.script（可空）', 'script', '04_脚本\\wb_server.py…', 'file');
      addField('ed-e-args', '脚本参数（逗号分隔）', 'args', '--ensure…');
      addField('ed-e-cmd', '启动脚本 cmd（可空）', 'cmd', '', 'file');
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
      if (!isKuiper(p) && !p.exile && typeof p.orbit === 'number' && p.orbit > top) top = p.orbit;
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
    state.editDirty = false;
    state.leaveBox = null;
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
    // 批 17 R4-13：任何输入 / 选择改动都置 dirty（贴图文件选择不算，上传成功 / 清除时显式置位）
    form.addEventListener('input', function (ev) {
      if (ev.target && ev.target.id === 'ed-tex') return;
      markEditDirty();
    });
    form.addEventListener('change', function (ev) {
      var tg = ev.target;
      if (tg && tg.tagName === 'INPUT' && String(tg.type || '').toLowerCase() === 'file') return;
      markEditDirty();
    });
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
    var pathRow = el('div', 'f-row');
    var pathLab = el('label', 'f-label', '目录');
    pathLab.htmlFor = 'ed-path';
    pathRow.appendChild(pathLab);
    var pathWrap = el('div', 'f-pick');
    pathWrap.appendChild(pathInput);
    var pathPickBtn = el('button', 'mini-btn f-pick-btn', '选择目录…');
    pathPickBtn.type = 'button';
    pathPickBtn.id = 'ed-path-pick';
    pathWrap.appendChild(pathPickBtn);
    pathRow.appendChild(pathWrap);
    var pathHint = el('p', 'f-hint path-check-hint');
    pathHint.id = 'ed-path-hint';
    pathHint.setAttribute('role', 'status');
    pathHint.textContent = '不会自动建目录：填一个已存在的目录，或留空。';
    pathRow.appendChild(pathHint);
    form.appendChild(pathRow);
    var pathCheckTimer = 0;
    var pathCheckSeq = 0;
    function runPathCheck() {
      var v = String(pathInput.value || '').trim();
      pathCheckSeq += 1;
      var seq = pathCheckSeq;
      if (!v) {
        pathHint.className = 'f-hint path-check-hint';
        pathHint.textContent = '不会自动建目录：填一个已存在的目录，或留空。';
        return;
      }
      postJson('/api/path-check', { path: v }, 6000).then(function (res) {
        if (seq !== pathCheckSeq) return;
        if (!res || !res.ok) {
          pathHint.className = 'f-hint path-check-hint';
          pathHint.textContent = '路径校验暂时不可用：保存时仍会检查目录是否存在。';
          return;
        }
        if (res.empty) {
          pathHint.className = 'f-hint path-check-hint';
          pathHint.textContent = '不会自动建目录：填一个已存在的目录，或留空。';
          return;
        }
        if (!res.exists) {
          pathHint.className = 'f-hint path-check-hint is-err';
          pathHint.textContent = '✗ 不存在：' + (res.resolved || v) + '（不会自动建目录）';
        } else if (res.isDir) {
          pathHint.className = 'f-hint path-check-hint is-ok';
          pathHint.textContent = '✓ 目录存在' + (res.inRoot === true ? '（在 root 内）' : res.inRoot === false ? '（在 root 之外：绝对路径可用）' : '');
        } else {
          pathHint.className = 'f-hint path-check-hint is-err';
          pathHint.textContent = '✗ 这是文件，不是目录：目录字段要填文件夹';
        }
      }).catch(function () { /* 离线不打扰 */ });
    }
    function schedulePathCheck() {
      clearTimeout(pathCheckTimer);
      pathCheckTimer = setTimeout(runPathCheck, 320);
    }
    pathInput.addEventListener('input', schedulePathCheck);
    pathInput.addEventListener('blur', runPathCheck);
    pathPickBtn.addEventListener('click', function () {
      pathPickBtn.disabled = true;
      pickPath('dir', String(pathInput.value || '').trim()).then(function (res) {
        pathPickBtn.disabled = false;
        if (res && res.ok && res.path) {
          pathInput.value = res.path;
          markEditDirty();
          runPathCheck();
          if (state.entryDraft.type === 'folder' && !(state.entryDraft.target || '').trim()) {
            state.entryDraft.target = res.path;   // 目录入口顺手填上同一个目录
            renderEntryArea(entryArea, 'folder', state.entryDraft);
          }
          return;
        }
        if (res && res.canceled) return;
        toast((res && res.message) || '选择框打不开：可以直接手动输入路径', 3600);
      });
    });

    if (isNew) {
      /* 批 20 R4-24：常见入口模板（只预选入口类型并给出字段，不写盘） */
      var tplRow = el('div', 'tpl-row');
      tplRow.appendChild(el('span', 'f-label', '快速模板'));
      [['folder', '静态目录', 'ed-tpl-folder'], ['file', '静态 HTML 页', 'ed-tpl-file'], ['cmd+web', '本地服务', 'ed-tpl-cmd-web']].forEach(function (t) {
        var tb = el('button', 'mini-btn tpl-btn', t[1]);
        tb.type = 'button';
        tb.id = t[2];
        tb.addEventListener('click', function () {
          etypeSel.value = t[0];
          state.entryDraft.type = t[0];
          if (t[0] === 'folder' && !(state.entryDraft.target || '').trim() && pathInput.value.trim()) {
            state.entryDraft.target = pathInput.value.trim();
          }
          renderEntryArea(entryArea, t[0], state.entryDraft);
          syncTier();
          markEditDirty();
          toast('已套用模板：' + t[1] + '（补全下面的入口字段后保存）', 2600);
        });
        tplRow.appendChild(tb);
      });
      form.appendChild(tplRow);
      form.appendChild(el('p', 'f-hint', '模板只是预选入口类型并给出对应字段：静态目录＝打开文件夹；静态 HTML 页＝打开本地网页文件；本地服务＝拉起脚本 / 探测端口（已有服务只填 url 即可）。'));
    }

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

    /* 批 20 R4-26：可选健康检查地址（默认关闭；填了才在端口在线后再探一次页面） */
    form.appendChild(makeField(
      '健康检查地址 healthUrl（可选）',
      textInput('ed-healthurl', draft.healthUrl || '', 'http://127.0.0.1:8790/health…', 0),
      '可选：端口在线后再请求一次这个地址，返回 200–399 才算可用（「端口亮但页面不可用」会标成不可用）；留空只看端口。'
    ));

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

    // 贴图（材质球）—— 72px 材质球预览 + 选择图片 / 清除；上传只传 dataUrl（/api/texture），保存走 /api/edit/planet
    var texHidden = document.createElement('input');
    texHidden.type = 'hidden';
    texHidden.id = 'ed-tex';
    texHidden.value = (draft.look && draft.look.custom) || '';
    form.appendChild(texHidden);
    var texRow = el('div', 'f-row tex-block');
    texRow.appendChild(el('span', 'f-label', '贴图（材质球）'));
    var texPick = el('div', 'tex-pick');
    var texBall = el('div', 'tex-ball');
    texBall.id = 'ed-tex-ball';
    texPick.appendChild(texBall);
    var texActions = el('div', 'tex-pick-actions');
    var texBtnRow = el('div', 'tex-btn-row');
    var texFile = document.createElement('input');
    texFile.type = 'file';
    texFile.id = 'ed-tex-file';
    texFile.accept = 'image/png,image/jpeg,image/webp';
    texFile.hidden = true;
    var texChoose = el('button', 'mini-btn', '选择图片…');
    texChoose.type = 'button';
    texChoose.id = 'ed-tex-choose';
    var texClear = el('button', 'mini-btn', '清除');
    texClear.type = 'button';
    texClear.id = 'ed-tex-clear';
    texBtnRow.appendChild(texFile);
    texBtnRow.appendChild(texChoose);
    texBtnRow.appendChild(texClear);
    texActions.appendChild(texBtnRow);
    texActions.appendChild(el('p', 'f-hint', '建议 256×256 以上；上传后自动裁成圆形显示，随星球自转'));
    texPick.appendChild(texActions);
    texRow.appendChild(texPick);
    var texMsg = el('p', 'f-hint tex-msg');
    texMsg.id = 'ed-tex-msg';
    texMsg.setAttribute('role', 'status');
    texMsg.hidden = true;
    texRow.appendChild(texMsg);
    form.appendChild(texRow);

    function texSay(text, isErr) {
      texMsg.textContent = text || '';
      texMsg.hidden = !text;
      texMsg.classList.toggle('is-err', !!isErr);
    }
    function ballPlanet() {
      var patEl = document.getElementById('ed-pattern');
      var glowEl = document.getElementById('ed-glow');
      return {
        id: draft.id || 'new',
        color: /^#[0-9a-fA-F]{6}$/.test(colorInput.value) ? colorInput.value : '#7cc4ff',
        orbit: draft.orbit || 1,
        look: {
          glow: glowEl ? Number(glowEl.value) : 0.3,
          pattern: patEl ? patEl.value : 'plain',
          ring: !!ringChk.checked,
          color2: /^#[0-9a-fA-F]{6}$/.test(color2Input.value) ? color2Input.value : '',
          custom: texHidden.value
        }
      };
    }
    function updateBall() { drawTexBall(texBall, ballPlanet()); }
    colorInput.addEventListener('input', updateBall);
    color2Input.addEventListener('input', updateBall);
    patSel.addEventListener('change', updateBall);
    ringChk.addEventListener('change', updateBall);
    var texGlowInput = document.getElementById('ed-glow');
    if (texGlowInput) texGlowInput.addEventListener('input', updateBall);
    updateBall();

    function texPidOk() {
      var idEl = document.getElementById('ed-id');
      return /^[a-z0-9][a-z0-9-]{0,31}$/.test(String((idEl && idEl.value) || '').trim());
    }
    texChoose.addEventListener('click', function () {
      if (!texPidOk()) { texSay('先填好 id（小写字母 / 数字 / 连字符）再上传贴图', true); return; }
      texFile.value = '';
      texFile.click();
    });
    texFile.addEventListener('change', function () {
      var file = texFile.files && texFile.files[0];
      texFile.value = '';
      if (!file) return;
      var idEl = document.getElementById('ed-id');
      var pidNow = String((idEl && idEl.value) || '').trim();
      if (!/^[a-z0-9][a-z0-9-]{0,31}$/.test(pidNow)) { texSay('先填好 id（小写字母 / 数字 / 连字符）再上传贴图', true); return; }
      if (file.type && ['image/png', 'image/jpeg', 'image/webp'].indexOf(file.type) < 0) { texSay('只支持 PNG / JPEG / WebP 图片', true); return; }
      if (file.size > 2 * 1024 * 1024) { texSay('图片太大了：请选 2MB 以内的 PNG / JPEG / WebP', true); return; }
      texSay('正在处理图片…', false);
      texChoose.disabled = true;
      texClear.disabled = true;
      var restore = function () { texChoose.disabled = false; texClear.disabled = false; };
      var reader = new FileReader();
      reader.onerror = function () { restore(); texSay('读不出这张图片，换一张试试', true); };
      reader.onload = function () {
        var img = new Image();
        img.onerror = function () { restore(); texSay('这张图片解析不了：可能已损坏或不是 PNG / JPEG / WebP', true); };
        img.onload = function () {
          var dataUrl = '';
          try {
            var w = img.naturalWidth || img.width;
            var h = img.naturalHeight || img.height;
            var side = Math.min(w, h);
            if (!side) throw new Error('empty');
            var cv = document.createElement('canvas');
            cv.width = 256;
            cv.height = 256;
            var ctx = cv.getContext('2d');
            if (!ctx) throw new Error('no 2d');
            ctx.imageSmoothingEnabled = true;
            ctx.imageSmoothingQuality = 'high';
            ctx.drawImage(img, (w - side) / 2, (h - side) / 2, side, side, 0, 0, 256, 256);
            dataUrl = cv.toDataURL('image/png');
          } catch (e) {
            restore();
            texSay('图片处理失败，换一张试试', true);
            return;
          }
          postJson('/api/texture', { id: pidNow, dataUrl: dataUrl, new: isNew }, 20000).then(function (data) {
            restore();
            if (!data || !data.ok || !data.path) {
              texSay((data && data.message) || '贴图上传失败', true);
              return;
            }
            texHidden.value = data.path;
            pvTexImgCache.delete(data.path);   // 同名覆盖：丢掉旧的加载缓存，下次进星球视图重新取图
            markEditDirty();
            updateBall();
            texSay('已上传贴图（点「保存修改」后生效）', false);
          }).catch(function () {
            restore();
            texSay('连不上启动器：请确认「启动-太阳系.cmd」的窗口还开着', true);
          });
        };
        img.src = String(reader.result || '');
      };
      reader.readAsDataURL(file);
    });
    texClear.addEventListener('click', function () {
      if (!texHidden.value) { texSay('当前没有贴图', false); return; }
      texHidden.value = '';
      markEditDirty();
      updateBall();
      texSay('已清除贴图（点「保存修改」后回到纯色 / 条纹 / 斑点）', false);
    });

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

    form.appendChild(el('h3', 'drawer-section-title', '卫星子模块'));
    var satArea = el('div', 'sat-edit-list');
    form.appendChild(satArea);
    form.appendChild(el('p', 'f-hint', '卫星的增删改随「保存修改」一起写入；路径基准是配置里的 root（如 D:\\Projects），也可填绝对路径；相对路径在 root 下找不到时会再按该星球目录解析。'));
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
        var pathIn = textInput('ed-sat-path-' + i, s.path, '路径：相对 root（如 D:\\Projects）或绝对路径…', 0);
        pathIn.setAttribute('aria-label', '第 ' + (i + 1) + ' 颗卫星的路径');
        pathIn.addEventListener('input', function () { s.path = pathIn.value; });
        var del = el('button', 'mini-btn mini-danger', '移除');
        del.type = 'button';
        del.setAttribute('aria-label', '移除卫星 ' + (s.name || s.id));
        del.addEventListener('click', function () {
          if (focusSat && focusSat === s.id) focusSat = null;
          state.draftSats.splice(i, 1);
          markEditDirty();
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
      markEditDirty();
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
        state.editDirty = false;
        softDeletePlanet(draft.id, draft.name || draft.id, function () { closeDrawer(true); });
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
      healthUrl: val('ed-healthurl'),
      entry: entry,
      look: (function () {
        var lk = {
          glow: Number(val('ed-glow')),
          pattern: val('ed-pattern') || 'plain',
          ring: !!document.getElementById('ed-ring').checked,
          color2: val('ed-color2')
        };
        var customTex = val('ed-tex');   // 上传成功后的贴图相对路径（tex/<id>.png），清空则不写
        if (customTex) lk.custom = customTex;
        return lk;
      })(),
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
      state.editDirty = false;
      state.leaveBox = null;
      applyConfig(data.config);
      selectPlanet(obj.id, { push: true });
      openDrawer({ type: 'edit', planetId: obj.id });
    }).catch(function () {
      if (btn) { btn.disabled = false; btn.textContent = isNew ? '创建星球' : '保存修改'; }
      setLauncherOnline(false);
      showErr('连不上启动器：请确认「启动-太阳系.cmd」的窗口还开着');
    });
  }

  function setPanel(open) {
    panelEl.hidden = !open;
    mainEl.classList.toggle('with-panel', open);
    document.body.classList.toggle('has-panel', !!open);
    btnList.setAttribute('aria-expanded', open ? 'true' : 'false');
  }

  /* 手机顶栏折叠 —— ⋯ 面板开关 + compact-top 判定 */
  function openMorePanel(open) {
    if (!morePanelEl || !moreBtn) return;
    morePanelEl.hidden = !open;
    moreBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
  }

  function closeMorePanel() { openMorePanel(false); }

  function syncCompactTop() {
    var narrow = false;
    try { narrow = window.matchMedia('(max-width: 620px)').matches; } catch (e) { narrow = false; }
    var on = !!(state.remote || narrow);
    document.body.classList.toggle('compact-top', on);
    if (!on) closeMorePanel();
  }

  function setGravity(on) {
    state.gravity = on;
    chkGravity.checked = on;
    if (moreGravity) moreGravity.checked = on;
    layers.gravity.style.display = on ? '' : 'none';
    sky.classList.toggle('gravity-on', !!on);
    legendEl.hidden = !on;
  }

  /* 按当前开关重建地图；buildSky 会重建引力线层（display 置回 none），
     所以重建后必须按 state.gravity 重新应用 —— 修「勾着引力线开关柯伊伯带后引力线失效」 */
  function kuiperRebuild() {
    if (state.kuiperTimer) { clearTimeout(state.kuiperTimer); state.kuiperTimer = 0; }
    computeOrbitLayout();
    buildSky();
    fitViewBox();
    setGravity(state.gravity);
    if (state.selected) selectPlanet(state.selected, { push: false });
  }

  /* 柯伊伯带：默认不渲染，图例开关状态存 localStorage；开启渐次淡入、关闭先淡出再重建 */
  function setKuiper(on) {
    on = !!on;
    try { window.localStorage.setItem(KUIPER_KEY, on ? '1' : '0'); } catch (e) { /* 隐私模式禁用 storage 时忽略 */ }
    if (chkKuiper) chkKuiper.checked = on;
    if (moreKuiper) moreKuiper.checked = on;
    if (state.kuiperTimer) { clearTimeout(state.kuiperTimer); state.kuiperTimer = 0; }
    // 关闭：先让柯伊伯带与带内星球淡出 260ms，再重建（减少动态效果时直接切）
    if (!on && state.kuiperOn && !state.reduced && layers.kuiper && layers.kuiper.childElementCount) {
      state.kuiperOn = false;
      layers.kuiper.classList.add('kuiper-out');
      Array.prototype.forEach.call(sky.querySelectorAll('.planet.in-kuiper'), function (g) { g.classList.add('kuiper-out'); });
      state.kuiperTimer = setTimeout(function () {
        state.kuiperTimer = 0;
        kuiperRebuild();
      }, 260);
      return;
    }
    state.kuiperOn = on;
    kuiperRebuild();
    if (on && !state.reduced && layers.kuiper) {
      layers.kuiper.classList.add('kuiper-in');
      Array.prototype.forEach.call(sky.querySelectorAll('.planet.in-kuiper'), function (g, i) {
        g.classList.add('kuiper-in');
        g.style.animationDelay = (0.04 + i * 0.025).toFixed(3) + 's';
      });
    }
  }

  /* 批 17 R4-15：「暂停公转」总开关（存 localStorage solar.pause）；开 = 主图静止 */
  function setOrbitPaused(on, silent) {
    on = !!on;
    state.orbitPaused = on;
    try { window.localStorage.setItem(ORBIT_PAUSE_KEY, on ? '1' : '0'); } catch (e) { /* 隐私模式忽略 */ }
    if (chkOrbitPause) chkOrbitPause.checked = on;
    if (moreOrbitPause) moreOrbitPause.checked = on;
    var uiChk = document.getElementById('ui-orbit-pause');
    if (uiChk) uiChk.checked = on;
    // 不停止 rAF（拖拽跟手 / 落位动画仍要逐帧 draw），只让 tick 跳过所有星球的角度推进
    if (on) {
      state.planets.forEach(function (p) {
        var ra = state.angles.get(p.id);
        if (ra) ra.sats.forEach(function (s) { s._dt = 0; });
      });
      draw();
    } else {
      startLoop();
    }
    if (!silent) toast(on ? '已暂停公转' : '已恢复公转', 1800);
  }

  /* 批 17 修补：悬停 / 聚焦暂停公转改为用户可选项（默认关：行星不会突然停住；主图与星球视图统一受控） */
  function setHoverPause(on, silent) {
    on = !!on;
    state.hoverPauseOn = on;
    try { window.localStorage.setItem(HOVER_PAUSE_KEY, on ? '1' : '0'); } catch (e) { /* 隐私模式忽略 */ }
    var uiChk = document.getElementById('ui-hover-pause');
    if (uiChk) uiChk.checked = on;
    if (!silent) toast(on ? '已开启：悬停 / 聚焦行星时暂停公转' : '已关闭：悬停行星不再暂停公转', 2200);
  }

  /* 文字输入控件（输入框 / textarea / select / contenteditable）：在里面不触发任何单键快捷键 */
  function isTextInputTarget(ev) {
    var t = ev && ev.target;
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

  /* 批 17 R4-14：背景快捷键隔离 —— 文字输入之外，抽屉内任意控件、焦点在按钮类控件（含星球 role=button）上
     也不触发 `/` 与 `1–6`，避免在面板里操作时误开后台入口 */
  function isTypingTarget(ev) {
    if (isTextInputTarget(ev)) return true;
    var t = ev && ev.target;
    if (!t) return false;
    if (drawerEl && drawerEl.contains(t)) return true;
    if (t.closest && t.closest('button, a[href], [role="button"], [role="tab"], [role="slider"], [role="switch"]')) return true;
    return false;
  }

  function initListeners() {
    if (gateForm) gateForm.addEventListener('submit', submitGate);
    dockEl.addEventListener('click', function (ev) {
      var btn = ev.target && ev.target.closest ? ev.target.closest('.dock-btn') : null;
      if (btn) setMode(btn.getAttribute('data-mode'));
    });
    btnNewPlanet.addEventListener('click', function () {
      if (state.mode !== 'edit') setMode('edit');
      openDrawer({ type: 'new' });
    });
    $('btn-detail-close').addEventListener('click', closeDrawer);
    var toggleNarrowList = function () {
      var on = document.body.classList.toggle('narrow-list');
      if (btnNarrowView) {
        btnNarrowView.setAttribute('aria-pressed', on ? 'true' : 'false');
        btnNarrowView.textContent = on ? '回到星图' : '全屏列表';
      }
      if (moreNarrow) {
        moreNarrow.setAttribute('aria-pressed', on ? 'true' : 'false');
        moreNarrow.textContent = on ? '回到星图' : '全屏列表';
      }
    };
    if (btnNarrowView) btnNarrowView.addEventListener('click', toggleNarrowList);

    btnList.addEventListener('click', function () {
      var willOpen = panelEl.hidden;
      setPanel(willOpen);
      if (willOpen && window.matchMedia('(min-width: 901px)').matches) searchEl.focus();
    });

    var doRefresh = function (btn) {
      if (!btn || btn.disabled) return;
      btn.disabled = true;
      btn.textContent = '刷新中…';
      refreshStatus(true).then(function () {   // 手动刷新绕开服务端 30 秒缓存
        btn.disabled = false;
        btn.textContent = '刷新状态';
      });
    };
    btnRefresh.addEventListener('click', function () { doRefresh(btnRefresh); });
    if (moreRefresh) moreRefresh.addEventListener('click', function () { doRefresh(moreRefresh); });
    if (moreGravity) moreGravity.addEventListener('change', function () { setGravity(moreGravity.checked); });
    if (moreKuiper) moreKuiper.addEventListener('change', function () { setKuiper(moreKuiper.checked); });
    if (chkOrbitPause) chkOrbitPause.addEventListener('change', function () { setOrbitPaused(chkOrbitPause.checked); });
    if (moreOrbitPause) moreOrbitPause.addEventListener('change', function () { setOrbitPaused(moreOrbitPause.checked); });
    if (moreList) moreList.addEventListener('click', function () {
      setPanel(true);
      closeMorePanel();
    });
    if (moreNarrow) moreNarrow.addEventListener('click', function () {
      toggleNarrowList();
      closeMorePanel();
    });
    if (moreBtn) moreBtn.addEventListener('click', function () { openMorePanel(!!morePanelEl && morePanelEl.hidden); });
    document.addEventListener('pointerdown', function (ev) {
      if (!morePanelEl || morePanelEl.hidden) return;
      if (ev.target && ev.target.closest && ev.target.closest('.top-more, .more-panel')) return;
      closeMorePanel();
    }, true);
    if (window.matchMedia) {
      var mqCompact = window.matchMedia('(max-width: 620px)');
      if (mqCompact.addEventListener) mqCompact.addEventListener('change', syncCompactTop);
      else if (mqCompact.addListener) mqCompact.addListener(syncCompactTop);
    }
    syncCompactTop();

    chkGravity.addEventListener('change', function () {
      setGravity(chkGravity.checked);
    });
    if (chkKuiper) chkKuiper.addEventListener('change', function () { setKuiper(chkKuiper.checked); });
    if (zoomTrackEl) {
      var zoomDragId = null;
      var zoomDragEnd = function (ev) {
        if (zoomDragId !== ev.pointerId) return;
        zoomDragId = null;
        zoomTrackEl.classList.remove('is-dragging');
        try { zoomTrackEl.releasePointerCapture(ev.pointerId); } catch (e) { /* 忽略 */ }
      };
      zoomTrackEl.addEventListener('pointerdown', function (ev) {
        if (ev.pointerType === 'mouse' && ev.button !== 0) return;
        ev.preventDefault();
        zoomDragId = ev.pointerId;
        zoomTrackEl.classList.add('is-dragging');
        try { zoomTrackEl.setPointerCapture(ev.pointerId); } catch (e) { /* 忽略 */ }
        zoomFromSliderY(ev.clientY);
      });
      zoomTrackEl.addEventListener('pointermove', function (ev) {
        if (zoomDragId !== ev.pointerId) return;
        ev.preventDefault();
        zoomFromSliderY(ev.clientY);
      });
      zoomTrackEl.addEventListener('pointerup', zoomDragEnd);
      zoomTrackEl.addEventListener('pointercancel', zoomDragEnd);
      zoomTrackEl.addEventListener('keydown', function (ev) {
        var k = ev.key;
        if (k === 'ArrowUp' || k === 'ArrowRight') { ev.preventDefault(); setZoom(state.view.zoom + 0.05); }
        else if (k === 'ArrowDown' || k === 'ArrowLeft') { ev.preventDefault(); setZoom(state.view.zoom - 0.05); }
      });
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
      if (homeBtn) homeBtn.addEventListener('click', function () {
        if (state.planetView) pvResetView(); else resetView();
      });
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
    /* 编辑模式拖拽改轨（阈值 / 指针捕获 / 取消 / 落位）；点别处关掉流放确认条 */
    stage.addEventListener('pointerdown', function (ev) {
      if (state.dropBox && !(ev.target && ev.target.closest && ev.target.closest('.stage-confirm'))) closeDropConfirm();
      if (state.exileBox && !(ev.target && ev.target.closest && ev.target.closest('.stage-confirm'))) closeExileConfirm();
    });
    stage.addEventListener('pointermove', onPlanetDragMove);
    stage.addEventListener('pointerup', function (ev) { onPlanetDragEnd(ev, false); });
    stage.addEventListener('pointercancel', function (ev) { onPlanetDragEnd(ev, true); });
    stage.addEventListener('lostpointercapture', function (ev) { onPlanetDragEnd(ev, true); });
    stage.addEventListener('click', onStageClickCapture, true);
    stage.addEventListener('dblclick', onStageDblClickCapture, true);

    /* 黑洞入口（左下角）—— 鼠标单击不动作、双击进入；键盘 Tab 聚焦 + Enter / 空格进入 */
    if (bhDockEl) {
      bhDockEl.addEventListener('click', function (ev) {
        if (ev.detail === 0) bhOpen();
      });
      bhDockEl.addEventListener('dblclick', function (ev) { ev.preventDefault(); bhOpen(); });
      bhDockEl.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); bhOpen(); }
      });
    }
    /* 黑洞世界的返回 / 标签页（左右方向键切换）/ 清空回收站 */
    if (bhBackBtn) bhBackBtn.addEventListener('click', function () { bhClose(); });
    if (bhEmptyBtn) bhEmptyBtn.addEventListener('click', bhEmptyConfirm);
    if (bhTabTrash && bhTabExile) {
      [bhTabTrash, bhTabExile].forEach(function (t, i) {
        t.addEventListener('click', function () { bhSetTab(i === 0 ? 'trash' : 'exile'); });
        t.addEventListener('keydown', function (ev) {
          if (ev.key === 'ArrowRight' || ev.key === 'ArrowLeft' || ev.key === 'ArrowDown' || ev.key === 'ArrowUp') {
            ev.preventDefault();
            bhSetTab(i === 0 ? 'exile' : 'trash');
          }
        });
      });
    }

    chkOnlyLit.addEventListener('change', function () {
      state.onlyLit = chkOnlyLit.checked;
      applyFilters();
    });

    /* 批 20 R4-25：列表按「最近 / 常用」排序开关（默认关；存 localStorage solar.sortrecent） */
    var chkSortRecent = $('chk-sort-recent');
    if (chkSortRecent) {
      chkSortRecent.checked = !!state.sortRecent;
      chkSortRecent.addEventListener('change', function () {
        state.sortRecent = chkSortRecent.checked;
        try { window.localStorage.setItem(SORT_RECENT_KEY, state.sortRecent ? '1' : '0'); } catch (e) { /* 隐私模式忽略 */ }
        applyFilters();
      });
    }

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
      if (first) openPlanet(first.id, 'search');
    });

    document.addEventListener('keydown', function (ev) {
      if (state.bh.view) { bhOnKey(ev); return; }       // 黑洞世界（Esc：先关确认框 → 返回太阳系）
      if (state.planetView) { pvOnKey(ev); return; }   // 星球视图键盘分支排在现有 Esc 处理之前
      if (ev.key === 'Escape') {
        // 批 17 R4-14（Q5）Esc 层级：确认条 / 浮层 → 更多面板 → 抽屉 → 选中 → 列表面板
        if (state.leaveBox && state.leaveBox.parentNode) { ev.preventDefault(); closeLeaveConfirm(true); return; }   // 编辑未保存确认条
        if (state.drag && state.drag.active) { ev.preventDefault(); cancelPlanetDrag(); return; }   // 取消拖拽
        if (state.exileBox) { ev.preventDefault(); closeExileConfirm(); return; }                  // 关流放确认条
        if (state.dropBox) { ev.preventDefault(); closeDropConfirm(); return; }                    // 关丢入确认条
        if (morePanelEl && !morePanelEl.hidden) {
          closeMorePanel();
          if (moreBtn) { try { moreBtn.focus({ preventScroll: true }); } catch (e) { /* 忽略 */ } }
          return;
        }
        if (state.drawer) { closeDrawer(); return; }      // 有未保存修改时 closeDrawer 自己弹就地确认条
        if (state.selected) { clearSelection(); return; } // 清 state.selected + URL 的 p
        if (!panelEl.hidden) setPanel(false);
        return;
      }
      if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
      if (isTextInputTarget(ev)) return;                  // 文字输入中：不触发任何单键快捷键
      if (ev.key === '/') {
        if (isTypingTarget(ev)) return;                   // 抽屉内 / 焦点在按钮类控件上：不触发
        ev.preventDefault();
        setPanel(true);
        searchEl.focus();
        return;
      }
      if (/^[1-6]$/.test(ev.key)) {
        if (isTypingTarget(ev)) return;                   // 抽屉内 / 焦点在按钮类控件上：不触发
        var major = state.majors[Number(ev.key) - 1];
        if (major) {
          ev.preventDefault();
          openPlanet(major.id, 'key');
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

    // 批 17 R4-13：编辑表单有未保存修改时，刷新 / 关标签页由浏览器拦一下
    window.addEventListener('beforeunload', function (ev) {
      if (!state.editDirty) return;
      ev.preventDefault();
      ev.returnValue = '';
    });

    // 批 22 P2：离开页面 / 标签页隐藏时把攒着的使用统计发掉（keepalive）
    window.addEventListener('pagehide', usageFlush);

    stage.addEventListener('pointermove', function (ev) {
      if (ev.pointerType === 'touch') return;
      if (state.tipFor) placeTip(ev.clientX, ev.clientY);
      bhDockHotCheck(ev.clientX, ev.clientY);     // 指针到最下方 → 黑洞滑入
    });

    document.addEventListener('visibilitychange', function () {
      if (state.bh.view) return;          // 黑洞世界开着时不跑主图 rAF
      if (state.planetView) {
        if (document.hidden) pvStopLoop(); else pvStartLoop();
        return;
      }
      if (document.hidden) { usageFlush(); stopLoop(); }
      else startLoop();
    });

    /* 星球视图 —— 视角交互（中键拖 / 手形左键拖 / 触屏单指）+ 滚轮 + 按钮 */
    if (pvGlobeEl) {
      // 批 17 R4-15：指针停在球面上 → 暂停自转与卫星公转（移开恢复）
      pvGlobeEl.addEventListener('pointerenter', function () { if (state.planetView) state.planetView.pointerOn = true; });
      pvGlobeEl.addEventListener('pointerleave', function () { if (state.planetView) state.planetView.pointerOn = false; });
    }
    if (pvEl) {
      pvEl.addEventListener('pointerdown', pvPointerDown);
      pvEl.addEventListener('pointermove', pvPointerMove);
      pvEl.addEventListener('pointerup', function (ev) { pvPointerEnd(ev, false); });
      pvEl.addEventListener('pointercancel', function (ev) { pvPointerEnd(ev, true); });
      pvEl.addEventListener('lostpointercapture', function (ev) { pvPointerEnd(ev, false); });
      pvEl.addEventListener('wheel', pvOnWheel, { passive: false });
      if (pvBackBtn) pvBackBtn.addEventListener('click', pvClose);
      if (pvResetBtn) pvResetBtn.addEventListener('click', pvResetView);
      if (pvSpinBtn) pvSpinBtn.addEventListener('click', function () {
        var pv = state.planetView;
        if (!pv) return;
        pv.autoSpin = pv.autoSpin === false;
        pvSpinBtn.setAttribute('aria-pressed', pv.autoSpin ? 'true' : 'false');
      });
      if (pvOpenBtn) pvOpenBtn.addEventListener('click', function () {
        if (state.planetView) openPlanet(state.planetView.id, 'map');
      });
      // 批 17 修补：「卫星大小」面板 · 本星球恢复默认
      var pvSatResetBtn = $('pv-sat-reset');
      if (pvSatResetBtn) pvSatResetBtn.addEventListener('click', function () {
        if (state.planetView && state.planetView.id) clearSatSizesForPlanet(state.planetView.id);
      });
      if (pvGlobeEl) pvGlobeEl.addEventListener('dblclick', function (ev) {
        if (ev.target && ev.target.closest && ev.target.closest('.pv-marker')) return;
        pvResetView();
      });
      window.addEventListener('resize', function () {
        if (!state.planetView) return;
        pvLayout(state.planetView, false);
        if (state.reduced) pvDraw(state.planetView);
      });
      window.addEventListener('popstate', function () {   // 手机系统返回键 / 手势 → 退出星球视图
        if (state.bh.view) { bhClose(true); return; }     // 浏览器后退也退出黑洞世界
        if (state.planetView) { pvPushed = false; pvClose(); }
      });
    }

    var mq = window.matchMedia('(prefers-reduced-motion: reduce)');
    var onMq = function () {
      state.reduced = mq.matches;
      if (state.planetView) {
        if (state.reduced) { pvStopLoop(); pvDraw(state.planetView); }
        else pvStartLoop();
        return;
      }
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

  function applyConfig(cfg, opts) {
    opts = opts || {};
    var keepView = opts.keepView ? { zoom: state.view.zoom, cx: state.view.cx, cy: state.view.cy, zoomTouched: state.zoomTouched } : null;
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
    state.dupMap = computeDupMap();   // 批 20 R4-25：重复路径提示（同 path / 同 target）
    var sysCfg = cfg.system || {};
    var subLabel = sysCfg.subtitle || cfg.label || '';
    machineLabel.textContent = (subLabel ? subLabel + ' · ' : '') + visPlanets().length + ' 个中枢';
    applySystemTitle();
    if (kuiperLabelEl) {
      var kuiperCount = visPlanets().filter(function (p) { return isKuiper(p); }).length;
      kuiperLabelEl.textContent = '柯伊伯带（' + kuiperCount + '）';
      if (moreKuiperLabel) moreKuiperLabel.textContent = '柯伊伯带（' + kuiperCount + '）';
    }
    if (chkKuiper) chkKuiper.checked = !!state.kuiperOn;
    computeOrbitLayout();
    buildSky();
    buildRows();
    buildPaletteLegend();
    fitViewBox();
    if (keepView) {
      // 批 17 R4-17：小操作（隐藏 / 显示）重建星图时保留缩放与平移，不把视野拉回中心
      state.view.zoom = clamp(keepView.zoom, ZOOM_MIN, ZOOM_MAX);
      state.view.cx = keepView.cx;
      state.view.cy = keepView.cy;
      state.zoomTouched = keepView.zoomTouched;
      applyView();
    }
    updateRows();
    updateBadges();
    updateRecent();
    updateMeta();
    setGravity(state.gravity);
    if (state.selected) {
      if (!state.byId.has(state.selected) || state.byId.get(state.selected).hidden || state.byId.get(state.selected).exile) {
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
    if (state.bh && state.bh.view) renderBhWorld();
  }

  function init(cfg, runtime, jobs, recent, metrics) {
    state.runtime = runtime || {};
    state.jobs = jobs || {};
    state.recent = recent || [];
    state.metrics = metrics || [];
    state.metricsAt = Date.now();   // 批 22 P3：/api/state 拿到的是全量 metrics
    state.selected = null;
    applyConfig(cfg);
    startLoop();

    var params = new URLSearchParams(location.search);
    var wantMode = params.get('mode');
    if (wantMode && MODE_HINT[wantMode] && wantMode !== 'run') setMode(wantMode);
    var pid = params.get('p');
    if (pid && state.byId.has(pid) && !state.byId.get(pid).hidden && !state.byId.get(pid).exile) {
      selectPlanet(pid, { push: false, scroll: true });
      if (state.mode === 'preview') openDrawer({ type: 'preview', planetId: pid });
      else if (state.mode === 'edit') openDrawer({ type: 'edit', planetId: pid });
    }
    // 刷新 / 直接打开 #planet/<id> 时恢复星球视图
    var hm = /^#planet\/(.+)$/.exec(location.hash || '');
    if (hm) {
      var hid = '';
      try { hid = decodeURIComponent(hm[1]); } catch (e) { hid = hm[1]; }
      var hp = state.byId.get(hid);
      if (hp && !hp.hidden) pvOpen(hid, true);
      else { try { history.replaceState(null, '', location.pathname + location.search); } catch (e2) { /* 忽略 */ } }
    }
    // 刷新 / 直接打开 #blackhole 时恢复黑洞世界
    if (location.hash === '#blackhole' && !state.remote && !state.planetView) bhOpen(true);

    setInterval(function () {
      if (!document.hidden) refreshStatus();
    }, STATUS_EVERY_MS);
  }

  function cfgRecoveryRow(item) {
    var row = el('div', 'cfg-recovery-row');
    var mainBox = el('div', 'cfg-recovery-main');
    mainBox.appendChild(el('p', 'cfg-recovery-time', item.time || item.name || '备份'));
    var detail = item.parseable
      ? (item.planets + ' 颗星')
      : '读不出来（不可解析）';
    if (item.bytes) detail += ' · ' + Math.max(1, Math.round(item.bytes / 1024)) + ' KB';
    if (item.title) detail += ' · ' + item.title;
    mainBox.appendChild(el('p', 'cfg-recovery-sub', detail));
    row.appendChild(mainBox);
    if (!item.parseable) return row;
    var names = (item.names || []).join('、');
    if (item.planets > (item.names || []).length) names += ' …';
    var preview = el('p', 'cfg-recovery-names', names);
    preview.hidden = true;
    row.appendChild(preview);
    var acts = el('div', 'cfg-recovery-acts');
    var pvBtn = el('button', 'mini-btn', '预览');
    pvBtn.type = 'button';
    pvBtn.setAttribute('aria-expanded', 'false');
    var okBtn = el('button', 'mini-btn cfg-recovery-restore', '确认恢复这份');
    okBtn.type = 'button';
    okBtn.hidden = true;
    pvBtn.addEventListener('click', function () {
      preview.hidden = !preview.hidden;
      pvBtn.textContent = preview.hidden ? '预览' : '收起';
      pvBtn.setAttribute('aria-expanded', preview.hidden ? 'false' : 'true');
      okBtn.hidden = preview.hidden;
    });
    okBtn.addEventListener('click', function () {
      okBtn.disabled = true;
      postJson('/api/config/restore', { file: item.name, confirm: true }, 10000).then(function (data) {
        if (!data || !data.ok) {
          okBtn.disabled = false;
          toast((data && data.message) || '恢复失败', 4200);
          return;
        }
        toast(data.message || '已恢复配置', 3000);
        setTimeout(function () { location.reload(); }, 700);
      }, function () {
        okBtn.disabled = false;
        toast('恢复请求失败：启动器没有响应', 3000);
      });
    });
    acts.appendChild(pvBtn);
    acts.appendChild(okBtn);
    row.appendChild(acts);
    return row;
  }

  function fillCfgRecovery(backups) {
    var listEl = $('cfg-recovery-list');
    var emptyEl = $('cfg-recovery-empty');
    if (!listEl) return;
    listEl.innerHTML = '';
    var items = backups || [];
    for (var i = 0; i < items.length; i++) listEl.appendChild(cfgRecoveryRow(items[i]));
    if (emptyEl) emptyEl.hidden = items.length > 0;
    // 批 22 B2：只留「重新读取 / 刷新页面」是死路——没有备份时给出「另存坏文件后重新开始」
    var startOver = $('cfg-recovery-startover');
    if (startOver) {
      startOver.hidden = items.length > 0;
      if (!items.length) {
        startOver.disabled = false;
        startOver.setAttribute('data-armed', '0');
        startOver.textContent = '把这份坏文件另存一份，用欢迎向导重新开始';
      }
    }
  }

  function bindCfgRecoveryOnce() {
    var box = $('cfg-recovery');
    if (!box || box.getAttribute('data-bound') === '1') return;
    box.setAttribute('data-bound', '1');
    var refreshBtn = $('cfg-recovery-refresh');
    if (refreshBtn) {
      refreshBtn.addEventListener('click', function () {
        getJson('/api/config/backups', 6000).then(function (data) {
          if (data && data.backups) fillCfgRecovery(data.backups);
        }, function () {
          toast('读不到备份列表：启动器没有响应', 3000);
        });
      });
    }
    var reloadBtn = $('cfg-recovery-reload');
    if (reloadBtn) reloadBtn.addEventListener('click', function () { location.reload(); });
    // 批 22 B2：坏配置且没有备份时的出口——先就地二次确认，再 POST /api/config/discard（另存 .corrupt-… 后移除）
    var startOver = $('cfg-recovery-startover');
    if (startOver) {
      startOver.addEventListener('click', function () {
        if (startOver.getAttribute('data-armed') !== '1') {
          startOver.setAttribute('data-armed', '1');
          startOver.textContent = '再点一次确认：另存坏文件并重新开始';
          return;
        }
        startOver.disabled = true;
        postJson('/api/config/discard', { confirm: true }, 10000).then(function (data) {
          if (!data || !data.ok) {
            startOver.disabled = false;
            startOver.setAttribute('data-armed', '0');
            toast((data && data.message) || '另存坏文件失败', 3600);
            return;
          }
          toast(data.message || '已另存坏文件，正在进入欢迎向导…', 2600);
          setTimeout(function () { location.reload(); }, 500);
        }).catch(function () {
          startOver.disabled = false;
          startOver.setAttribute('data-armed', '0');
          toast('连不上启动器：请确认「启动-太阳系.cmd」的窗口还开着', 3600);
        });
      });
    }
  }

  /* 批 20 R4-23：首次启动空状态引导——没有 planets.json 时用示例星域或自选目录创建（确认才写盘） */
  function initConfigFromWelcome(payload, msgEl, btn) {
    if (btn) btn.disabled = true;
    postJson('/api/config/init', payload, 12000).then(function (data) {
      if (!data || !data.ok) {
        if (btn) btn.disabled = false;
        if (msgEl) { msgEl.textContent = (data && data.message) || '创建配置失败'; msgEl.className = 'welcome-msg is-err'; }
        return;
      }
      if (msgEl) { msgEl.textContent = data.message || '已创建 planets.json，正在进入…'; msgEl.className = 'welcome-msg is-ok'; }
      toast(data.message || '已创建 planets.json', 2600);
      setTimeout(function () { location.reload(); }, 500);
    }).catch(function () {
      if (btn) btn.disabled = false;
      if (msgEl) { msgEl.textContent = '连不上启动器：请确认「启动-太阳系.cmd」的窗口还开着'; msgEl.className = 'welcome-msg is-err'; }
    });
  }

  function showWelcome() {
    var box = $('welcome');
    if (!box) return;
    setLauncherOnline(true);
    var msgEl = $('welcome-msg');
    var exampleBtn = $('welcome-example');
    var pickBtn = $('welcome-pick');
    var dirInput = $('welcome-dir');
    var createBtn = $('welcome-create');
    if (exampleBtn && exampleBtn.getAttribute('data-bound') !== '1') {
      exampleBtn.setAttribute('data-bound', '1');
      exampleBtn.addEventListener('click', function () {
        initConfigFromWelcome({ source: 'example' }, msgEl, exampleBtn);
      });
      if (pickBtn) {
        pickBtn.addEventListener('click', function () {
          pickBtn.disabled = true;
          pickPath('dir', String((dirInput && dirInput.value) || '').trim()).then(function (res) {
            pickBtn.disabled = false;
            if (res && res.ok && res.path) {
              if (dirInput) dirInput.value = res.path;
              return;
            }
            if (res && res.canceled) return;
            if (msgEl) { msgEl.textContent = (res && res.message) || '选择框打不开：请手动填目录路径'; msgEl.className = 'welcome-msg is-err'; }
          });
        });
      }
      if (createBtn) {
        createBtn.addEventListener('click', function () {
          var dir = String((dirInput && dirInput.value) || '').trim();
          if (!dir) {
            if (msgEl) { msgEl.textContent = '请先选择或填写一个已存在的目录路径'; msgEl.className = 'welcome-msg is-err'; }
            if (dirInput) dirInput.focus();
            return;
          }
          initConfigFromWelcome({ source: 'folder', dir: dir }, msgEl, createBtn);
        });
      }
    }
    box.hidden = false;
  }

  function showConfigRecovery(info) {
    var box = $('cfg-recovery');
    if (!box) return;
    bindCfgRecoveryOnce();
    var msgEl = $('cfg-recovery-msg');
    if (msgEl) msgEl.textContent = (info && info.message) || '读不到 planets.json';
    setLauncherOnline(true);
    fillCfgRecovery((info && info.backups) || []);
    box.hidden = false;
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
    gateEl = $('gate');
    gateForm = $('gate-form');
    gateCodeInput = $('gate-code');
    gateErrEl = $('gate-err');
    gateSubmitEl = $('gate-submit');
    remoteBadgeEl = $('remote-badge');
    try { state.touchUi = window.matchMedia('(pointer: coarse)').matches; } catch (e) { state.touchUi = false; }
    bhApplyAvailability();     // 手机遥控端不显示黑洞入口（触屏 PC / 平板可用，批 17 R4-16）
    drawerEl = $('detail-panel');
    drawerTitle = $('detail-title');
    drawerSub = $('detail-sub');
    drawerBody = $('detail-body');
    dockEl = $('mode-dock');
    dockHint = $('mode-hint');
    btnNewPlanet = $('btn-new-planet');
    btnNarrowView = $('btn-narrow-view');
    toolBarEl = $('tool-bar');
    dragHintEl = $('drag-hint');
    bhDockEl = $('bh-dock');
    bhWorldEl = $('bh-world');
    bhListEl = $('bh-list');
    bhBlankEl = $('bh-blank');
    bhCountTrash = $('bh-count-trash');
    bhCountExile = $('bh-count-exile');
    bhTabTrash = $('bh-tab-trash');
    bhTabExile = $('bh-tab-exile');
    bhEmptyBtn = $('bh-empty-btn');
    bhBackBtn = $('bh-back');
    chkKuiper = $('chk-kuiper');
    kuiperLabelEl = $('kuiper-label');
    zoomTrackEl = $('zoom-track');
    zoomThumbEl = $('zoom-thumb');
    zoomValEl = $('zoom-val');
    moreBtn = $('btn-more');
    morePanelEl = $('more-panel');
    moreGravity = $('more-gravity');
    moreKuiper = $('more-kuiper');
    moreKuiperLabel = $('more-kuiper-label');
    moreRefresh = $('more-refresh');
    moreList = $('more-list');
    moreNarrow = $('more-narrow');
    moreVer = $('more-ver');
    chkOrbitPause = $('chk-orbit-pause');
    moreOrbitPause = $('more-orbit-pause');
    pvEl = $('planet-view');
    pvGlobeEl = $('pv-globe');
    pvCanvas = $('pv-gl');
    pvSvgEl = $('pv-svg');
    pvNameEl = $('pv-name');
    pvSubEl = $('pv-sub');
    pvHintEl = $('pv-hint');
    pvNoglEl = $('pv-nogl');
    pvOpenBtn = $('pv-open');
    pvResetBtn = $('pv-reset');
    pvBackBtn = $('pv-back');
    pvSpinBtn = $('pv-spin');
    pvSkyEl = $('pv-sky');
    pvGlowEl = $('pv-glow');
    pvRingSvg = $('pv-ring');
    pvRingBackEl = $('pv-ring-back');
    pvRingFrontEl = $('pv-ring-front');
    pvRingFrontPoly = $('pv-ring-front-poly');
    pvRingBackPoly = $('pv-ring-back-poly');
    pvMobileEl = $('pv-mobile');
    pvSatsSvg = $('pv-sats');
    pvMarkersEl = $('pv-markers');
    pvResEl = $('pv-res');
    pvTipEl = $('pv-tip');
    try { state.kuiperOn = window.localStorage.getItem(KUIPER_KEY) === '1'; } catch (e) { state.kuiperOn = false; }
    try { state.toolbarOn = window.localStorage.getItem(TOOLBAR_KEY) === '1'; } catch (e) { state.toolbarOn = false; }
    try { state.orbitPaused = window.localStorage.getItem(ORBIT_PAUSE_KEY) === '1'; } catch (e) { state.orbitPaused = false; }
    if (chkOrbitPause) chkOrbitPause.checked = state.orbitPaused;
    if (moreOrbitPause) moreOrbitPause.checked = state.orbitPaused;
    try { state.hoverPauseOn = window.localStorage.getItem(HOVER_PAUSE_KEY) === '1'; } catch (e) { state.hoverPauseOn = false; }
    try { state.sortRecent = window.localStorage.getItem(SORT_RECENT_KEY) === '1'; } catch (e) { state.sortRecent = false; }
    try {
      var satSaved = parseInt(window.localStorage.getItem(PV_SAT_KEY), 10);
      if (!isNaN(satSaved)) state.satSize = clamp(satSaved, PV_SAT_MIN, PV_SAT_MAX);
    } catch (e) { /* 隐私模式忽略 */ }
    loadSatSizes();
    if (satSaved === 16) {   // 批 17 修补：旧默认 16px → 新默认 32px（只迁旧默认值，不覆盖用户改过的其它值）
      state.satSize = PV_SAT_DEFAULT;
      try { window.localStorage.setItem(PV_SAT_KEY, String(state.satSize)); } catch (e) { /* 隐私模式忽略 */ }
    }
    if (toolBarEl) toolBarEl.hidden = !state.toolbarOn;
    applyPvSatSize();
    if (moreVer) moreVer.textContent = VERSION_LABEL;
    document.body.classList.toggle('has-panel', !panelEl.hidden);

    initListeners();

    checkVersion();
    getJson('/api/state', 8000)
      .then(function (data) {
        if (handleAuthRequired(data)) return;
        if (data && data.code === 'config-broken') {
          // 批 20 R4-23：配置缺失且没有可恢复备份 → 首次启动欢迎向导；其它损坏 → 备份恢复面板
          if (data.reason === 'missing' && !(data.backups && data.backups.length)) showWelcome();
          else showConfigRecovery(data);
          return;
        }
        if (!data || !data.config) throw new Error('bad state');
        if (data.remote) applyRemoteMode();
        state.remoteAllow = data.remoteAllow || [];
        state.pathsBad = Array.isArray(data.pathsBad) ? data.pathsBad : [];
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