/* ============================================================================
   market_heat.js — 市场热力 treemap（板块 / 个股）· 自包含模块
   ----------------------------------------------------------------------------
   从 terminal.html 抽出，自带样式 + 数据层 + 渲染，不依赖宿主页面的全局变量。

   数据源链（逐级自动兜底）：
     ① 东财 push2.eastmoney.com   —— 主源，板块带流通市值 f21、成分股带 f21
     ② 新浪 vip.stock.finance.sina.com.cn —— jsonp_v2（var 变量赋值），
        成分股带 changepercent + nmc（流通市值，万元）；板块无市值 → 方块降级为成交额
     ③ 腾讯 web.ifzq.gtimg.cn/appstock/app/mktHs/rank（_var 变量赋值）
        —— 仅板块列表（无市值/成分股）→ 方块等大；下钻时按板块名匹配新浪/东财

   挂载：
     <div id="marketHeat"></div>
     <script src="market_heat.js?v=20261210a" defer></script>

   可选配置（在脚本加载前定义 window.MARKET_HEAT_OPTIONS）：
     defaultView : 'sectors' | 'stocks'     默认 'sectors'
     onPick      : function(code6, name){}  点击个股方块时触发；
                   默认调用宿主页面的 window.openKline(code, name)（若存在）
   ============================================================================ */
(function () {
  "use strict";

  var OPT = (typeof window !== "undefined" && window.MARKET_HEAT_OPTIONS) || {};
  var CSS_ID = "vmh-style";

  /* ---------------------------- 样式（自带，作用域 .vmh） ---------------------------- */
  var CSS = [
    ".vmh{--vmh-line:rgba(255,255,255,.10);--vmh-panel:rgba(255,255,255,.045);",
    "--vmh-txt:#e3e6ee;--vmh-dim:#8b95a5;--vmh-accent:#b829ff;--vmh-up:#ef5350;--vmh-down:#26c281;",
    "color:var(--vmh-txt);font-size:14px;font-family:inherit;}",
    ".vmh *{box-sizing:border-box;}",
    ".vmh-head{display:flex;align-items:center;gap:10px;margin-bottom:10px;flex-wrap:wrap;}",
    ".vmh-seg{display:flex;gap:3px;background:var(--vmh-panel);border:1px solid var(--vmh-line);border-radius:8px;padding:2px;}",
    ".vmh-seg button{background:transparent;border:0;color:var(--vmh-dim);padding:4px 12px;border-radius:6px;cursor:pointer;font-size:13px;font-family:inherit;}",
    ".vmh-seg button.on{background:var(--vmh-accent);color:#fff;}",
    ".vmh-src{margin-left:auto;font-size:11px;color:var(--vmh-dim);border:1px solid var(--vmh-line);border-radius:5px;padding:1px 6px;white-space:nowrap;}",
    ".vmh-wrap{display:grid;grid-template-columns:repeat(auto-fill,minmax(310px,1fr));gap:12px;}",
    ".vmh-group{background:var(--vmh-panel);border:1px solid var(--vmh-line);border-radius:10px;padding:8px;}",
    ".vmh-title{font-size:12px;font-weight:600;color:var(--vmh-dim);margin-bottom:6px;display:flex;justify-content:space-between;align-items:center;gap:8px;}",
    ".vmh-back{background:var(--vmh-panel);border:1px solid var(--vmh-line);color:var(--vmh-accent);border-radius:6px;padding:2px 10px;cursor:pointer;font-size:12px;font-family:inherit;}",
    ".vmh-canvas{position:relative;height:200px;border-radius:6px;overflow:hidden;background:rgba(0,0,0,.28);}",
    ".vmh-canvas.big{height:340px;}",
    ".vmh-box{position:absolute;border:1px solid rgba(0,0,0,.22);border-radius:3px;cursor:pointer;overflow:hidden;display:flex;flex-direction:column;align-items:center;justify-content:center;color:#fff;}",
    ".vmh-box:hover{outline:2px solid rgba(255,255,255,.85);z-index:2;}",
    ".vmh-box.hl-board{outline:3px solid #ffd35c;outline-offset:-1px;z-index:3;box-shadow:0 0 14px rgba(255,211,92,.75);animation:vmhPulse 1s ease-in-out infinite;}",
    "@keyframes vmhPulse{0%,100%{filter:brightness(1)}50%{filter:brightness(1.4)}}",
    ".vmh-box .tn{font-size:11px;font-weight:600;line-height:1.15;white-space:nowrap;text-shadow:0 1px 2px rgba(0,0,0,.5);}",
    ".vmh-box .tp{font-size:11px;margin-top:2px;font-variant-numeric:tabular-nums;text-shadow:0 1px 2px rgba(0,0,0,.5);}",
    ".vmh-loading{grid-column:1/-1;padding:30px;text-align:center;color:var(--vmh-dim);font-size:13px;}",
    ".vmh-err{grid-column:1/-1;padding:26px;text-align:center;color:var(--vmh-dim);font-size:13px;line-height:2;}",
    ".vmh-tip{position:fixed;z-index:9999;pointer-events:none;display:none;background:#1e1e26;border:1px solid rgba(255,255,255,.14);border-radius:8px;padding:9px 12px;font-size:12px;line-height:1.65;color:#e6e7eb;box-shadow:0 6px 22px rgba(0,0,0,.55);white-space:nowrap;}",
    ".vmh-tip b{font-size:13px;color:#fff;}",
    ".vmh-legend{display:flex;align-items:center;gap:5px;font-size:11px;color:var(--vmh-dim);white-space:nowrap;}",
    ".vmh-legend-bar{display:inline-block;width:88px;height:9px;border-radius:3px;border:1px solid var(--vmh-line);}",
    ".vmh-box.sz-l .tn{font-size:15px}.vmh-box.sz-l .tp{font-size:13px;margin-top:4px}",
    ".vmh-box.sz-m .tn{font-size:12px}.vmh-box.sz-m .tp{font-size:12px}",
    ".vmh-box.sz-s .tn{font-size:10px}.vmh-box.sz-s .tp{font-size:10px;margin-top:0}",
    ".vmh-box.glow-up{box-shadow:0 0 12px 2px rgba(255,196,54,.72);outline:1px solid rgba(255,211,92,.85);outline-offset:-1px;z-index:3;}",
    ".vmh-box.glow-up::after{content:'★';position:absolute;top:2px;right:3px;font-size:10px;color:#ffd35c;text-shadow:0 0 4px rgba(255,211,92,.9);}"
  ].join("");

  function injectCss() {
    if (document.getElementById(CSS_ID)) return;
    var st = document.createElement("style");
    st.id = CSS_ID; st.textContent = CSS;
    document.head.appendChild(st);
  }

  var _tipEl = null;
  function tipEl() {
    if (!_tipEl) {
      _tipEl = document.createElement("div");
      _tipEl.className = "vmh-tip";
      document.body.appendChild(_tipEl);
    }
    return _tipEl;
  }
  function bindTip(el, html) {
    el.addEventListener("mouseenter", function (e) {
      var t = tipEl(); t.innerHTML = html; t.style.display = "block";
      t.style.left = Math.min(e.clientX + 14, window.innerWidth - t.offsetWidth - 8) + "px";
      t.style.top = Math.min(e.clientY + 14, window.innerHeight - t.offsetHeight - 8) + "px";
    });
    el.addEventListener("mousemove", function (e) {
      var t = tipEl();
      t.style.left = Math.min(e.clientX + 14, window.innerWidth - t.offsetWidth - 8) + "px";
      t.style.top = Math.min(e.clientY + 14, window.innerHeight - t.offsetHeight - 8) + "px";
    });
    el.addEventListener("mouseleave", function () { tipEl().style.display = "none"; });
    window.addEventListener("scroll", function () { if (_tipEl) _tipEl.style.display = "none"; }, true);
  }

  /* ---------------------------- 工具 ---------------------------- */
  function sign(v) { return v > 0 ? "+" : ""; }
  function fmt(n, d) { return Number(n).toFixed(d === undefined ? 2 : d); }
  function toTCode(c6) {
    var c = String(c6);
    if (/^(6|9)/.test(c)) return "sh" + c;
    if (/^(0|2|3)/.test(c)) return "sz" + c;
    return "sh" + c;
  }
  /* 柔和分档色阶（A股口径）：涨=暖红(暗→亮)，跌=冷绿(深→翠)，幅度封顶 5%；
     红绿只表达涨跌；平盘/无数据用深灰偏蓝，避免长时间盯盘的视觉疲劳。
     四档离散而非连续渐变：微(0~1)/小(1~3)/中(3~5)/强(>5)，微跌与深跌区分度更明显。 */
  function tmColor(pct) {
    var v = Number(pct) || 0;
    if (Math.abs(v) < 0.005) return "rgba(40,52,72,0.72)";   // 深灰偏蓝
    var a = Math.abs(v);
    var step = a < 1 ? 0 : (a < 3 ? 1 : (a < 5 ? 2 : 3));    // 四档
    var hue = v > 0 ? 6 : 158;                                 // 暖红 / 冷绿
    var sat = [36, 50, 64, 76][step];                          // 饱和度温和递增
    var light = [72, 60, 47, 38][step];                        // 明度递减
    return "hsla(" + hue + "," + sat + "%," + light + "%,0.90)";
  }

  /* RPS 分位色阶（与 rps.html 的 rpsTone 同一套 hue）：红=强主线，灰=中性，青/蓝=弱 */
  function rpsFill(v) {
    if (v === null || v === undefined || isNaN(v)) return "rgba(40,52,72,0.62)"; // 深灰偏蓝
    if (v >= 90) return "rgba(214,48,49,0.82)";   // 暖红·强主线
    if (v >= 80) return "rgba(224,102,52,0.76)";
    if (v >= 70) return "rgba(198,148,60,0.70)";
    if (v >= 50) return "rgba(118,132,148,0.48)"; // 中性
    if (v >= 40) return "rgba(38,150,142,0.60)";
    return "rgba(52,112,164,0.66)";               // 冷蓝·弱
  }
  function rpsText(v) {
    if (v === null || v === undefined || isNaN(v)) return "#8b95a5";
    if (v >= 90) return "#ff2d2d";
    if (v >= 80) return "#ff6b35";
    if (v >= 70) return "#ffb333";
    if (v >= 50) return "#39ff14";
    if (v >= 40) return "#22bbaa";
    return "#4488cc";
  }
  /* 按板块代码查 RPS（东财 BK#### 归一化小写）；新浪源代码对不上时退回按名称匹配 */
  function rpsOf(code, name) {
    if (!rpsMap) return null;
    var k = String(code || "").toLowerCase();
    if (rpsMap[k]) return rpsMap[k];
    if (name && rpsNameIdx) {
      var nk = String(name).replace(/\s+/g, "");
      if (rpsNameIdx[nk]) return rpsNameIdx[nk];
    }
    return null;
  }

  /* ---------------------------- squarified treemap ---------------------------- */
  function tmWorst(row, len) {
    var s = 0, i;
    for (i = 0; i < row.length; i++) s += row[i].v;
    var mx = -Infinity, mn = Infinity;
    for (i = 0; i < row.length; i++) { if (row[i].v > mx) mx = row[i].v; if (row[i].v < mn) mn = row[i].v; }
    var s2 = s * s, l2 = len * len;
    return Math.max((l2 * mx) / s2, s2 / (l2 * mn));
  }
  function squarify(items, x, y, w, h, out) {
    items = items.slice();
    while (items.length && w > 0.5 && h > 0.5) {
      var len = Math.max(w, h);
      var row = [items.shift()];
      var best = tmWorst(row, len);
      while (items.length) {
        var nx = tmWorst(row.concat(items[0]), len);
        if (nx <= best) { row.push(items.shift()); best = nx; } else break;
      }
      var total = 0;
      for (var i = 0; i < row.length; i++) total += row[i].v;
      if (w >= h) {
        var rw = total / h, cy = y;
        row.forEach(function (it) { var hh = it.v / rw; out.push({ code: it.code, name: it.name, pct: it.pct, mv: it.mv, x: x, y: cy, w: rw, h: hh }); cy += hh; });
        x += rw; w -= rw;
      } else {
        var rh = total / w, cx = x;
        row.forEach(function (it) { var ww = it.v / rh; out.push({ code: it.code, name: it.name, pct: it.pct, mv: it.mv, x: cx, y: y, w: ww, h: rh }); cx += ww; });
        y += rh; h -= rh;
      }
    }
    return out;
  }
  function tmLayout(items, W, H) {
    var total = 0;
    for (var i = 0; i < items.length; i++) total += items[i].v;
    if (!total) total = 1;
    var scale = W * H / total;
    return squarify(items.map(function (i) {
      return { code: i.code, name: i.name, pct: i.pct, mv: i.mv, v: i.v * scale };
    }), 0, 0, W, H, []);
  }

  /* ---------------------------- 状态 ---------------------------- */
  var elWrap = null;                 // 本次挂载的 .vmh-wrap 容器
  var heatView = OPT.defaultView === "stocks" ? "stocks" : "sectors";
  var focusBoard = null;
  var sectorType = "industry";
  var sectorCache = { industry: [], concept: [] };
  var sectorSrc = { industry: "em", concept: "em" };
  var rpsEmTried = 0;      /* RPS 模式下拉回东财源的时间戳（60s 内不重复） */
  var srcStatus = { em: "—", sina: "—", tx: "—" };
  var sectorLoaded = false;
  var heatAutoRetried = false;
  var stockHeatCache = null;
  var stockSrcNote = "";             // 当前个股热力图的来源说明（快照名单 / 实时源）
  /* 名单异常状态：null 正常 / {kind:'missing', updated} 快照未收录 / {kind:'loadfail'} 文件没读到。
     两种原因与「行情接口不可达」完全不同，不能都提示用户去检查网络代理。 */
  var snapIssue = null;
  var STOCK_BOX_MAX = 60;            // 单个板块热力图最多画多少个方块（太多名字挤成一团）
  var boardCloseFn = null;           // 单板块弹窗模式下的「关闭」回调（替代「返回全部板块」）
  var colorMode = "rps";             // 板块上色口径：'rps'=RPS 分位 / 'pct'=当日涨跌幅
  var rpsPeriod = 60;                // RPS 上色周期：5 / 20 / 60 / 120
  var rpsMap = null;                 // { codeLower: {n,r60,r20,r5,r120,f} }，由宿主页面内联
  var rpsNameIdx = null;             // 名称 → 条目（新浪源的板块代码与东财不同，按名称兜底）
  var rpsAsOf = "";                  // RPS 基准日（仅用于标注）
  (function initRps() {
    var raw = (typeof window !== "undefined" && window.__BOARD_RPS__) || null;
    if (!raw) return;
    var boards = raw.boards || raw;
    rpsMap = {}; rpsNameIdx = {};
    for (var k in boards) {
      if (!Object.prototype.hasOwnProperty.call(boards, k)) continue;
      var it = boards[k];
      if (!it || typeof it !== "object") continue;
      if (typeof it === "number") it = { r60: it };
      rpsMap[String(k).toLowerCase()] = it;
      if (it.n) rpsNameIdx[String(it.n).replace(/\s+/g, "")] = it;
    }
    rpsAsOf = raw.asof || raw.date || "";
    if (OPT.defaultColorMode === "pct") colorMode = "pct";
  })();
  var timers = [];

  /* ---------------------------- 数据层：东财 ---------------------------- */
  /* 通用东财 clist 拉取（JSONP 函数回调）：fs 如 m:90+t:2 / b:BK0475 */
  function fetchEMList(fs, fields, fid, pz) {
    return new Promise(function (resolve) {
      var cb = "__vmh" + Date.now() + Math.floor(Math.random() * 1e5);
      var url = "https://push2.eastmoney.com/api/qt/clist/get?pn=1&pz=" + pz + "&po=1&np=1&fltt=2&invt=2&fs=" +
        encodeURIComponent(fs) + "&fields=" + fields + "&fid=" + fid + "&cb=" + cb;
      var s = document.createElement("script");
      var cleanup = function () { try { delete window[cb]; } catch (e) { window[cb] = undefined; } s.remove(); clearTimeout(timer); };
      var timer = setTimeout(function () { cleanup(); resolve(null); }, 3000);
      window[cb] = function (d) {
        cleanup();
        try {
          var diff = (d && d.data && d.data.diff) || [];
          var out = diff.filter(function (x) { return x.f14 && x.f3 !== null && x.f3 !== undefined; })
            .map(function (x) { return { code: x.f12, name: x.f14, pct: parseFloat(x.f3), mv: x.f21 !== undefined ? parseFloat(x.f21) : 0 }; });
          resolve(out.length ? out : null);
        } catch (e) { resolve(null); }
      };
      s.onerror = function () { cleanup(); resolve(null); };
      s.src = url; document.head.appendChild(s);
    });
  }
  function fetchSectors(type) {
    return new Promise(function (resolve) {
      var fs = type === "concept" ? "m:90+t:3" : "m:90+t:2";
      var cb = "__vmhs" + Date.now() + Math.floor(Math.random() * 1e4);
      var url = "https://push2.eastmoney.com/api/qt/clist/get?pn=1&pz=80&po=1&np=1&fltt=2&invt=2&fs=" +
        encodeURIComponent(fs) + "&fields=f12,f14,f3,f21&fid=f3&cb=" + cb;
      var s = document.createElement("script");
      var cleanup = function () { try { delete window[cb]; } catch (e) { window[cb] = undefined; } s.remove(); clearTimeout(timer); };
      var timer = setTimeout(function () { cleanup(); resolve(null); }, 3000);
      window[cb] = function (d) {
        cleanup();
        try {
          var diff = (d && d.data && d.data.diff) || [];
          var out = diff.filter(function (x) { return x.f14 && x.f3 !== null && x.f3 !== undefined; })
            .map(function (x) { return { code: x.f12, name: x.f14, pct: parseFloat(x.f3), mv: x.f21 !== undefined ? parseFloat(x.f21) : 0 }; });
          resolve(out.length ? out : null);
        } catch (e) { resolve(null); }
      };
      s.onerror = function () { cleanup(); resolve(null); };
      s.src = url; document.head.appendChild(s);
    });
  }

  /* ---------------------------- 数据层：新浪（jsonp_v2，var 变量赋值） ----------------------------
     - 行业列表 /q/view/newSinaHy.php          → var S_Finance_bankuai_sinaindustry={...}（GBK）
     - 概念列表 /q/view/newFLJK.php?param=class → var S_Finance_bankuai_class={...}（GBK）
       值格式 "code,名称,家数,均价,?,涨跌%,成交量,成交额,领涨股代码,..."
     - 成分股   /quotes_service/api/jsonp_v2.php/var%20<名>=/Market_Center.getHQNodeData?node=...
       返回 var <名>=([...])，字段 changepercent(涨跌%) + nmc(流通市值,万元)
     注意：var 声明的全局属性不可 delete，只能置 undefined；且读值必须在 cleanup 之前 */
  function fetchScript(src, charset) {
    return new Promise(function (resolve) {
      var s = document.createElement("script");
      if (charset) s.charset = charset;
      var cleanup = function () { clearTimeout(timer); s.remove(); };
      var timer = setTimeout(function () { cleanup(); resolve(false); }, 4000);
      s.onload = function () { cleanup(); resolve(true); };
      s.onerror = function () { cleanup(); resolve(false); };
      s.src = src; document.head.appendChild(s);
    });
  }
  function fetchSinaBoards(type) {
    return new Promise(function (resolve) {
      var gname = type === "concept" ? "S_Finance_bankuai_class" : "S_Finance_bankuai_sinaindustry";
      try { window[gname] = null; } catch (e) { }
      fetchScript("https://vip.stock.finance.sina.com.cn/q/view/" +
        (type === "concept" ? "newFLJK.php?param=class" : "newSinaHy.php") + "&r=" + Date.now(), "GBK")
        .then(function (ok) {
          var raw = ok ? window[gname] : null;
          if (!raw) { resolve(null); return; }
          var out = [];
          for (var k in raw) {
            var f = String(raw[k]).split(",");
            if (f.length < 8) continue;
            var pct = parseFloat(f[5]), amt = parseFloat(f[7]);
            if (f[1] && !isNaN(pct)) out.push({ code: f[0], name: f[1], pct: pct, mv: isNaN(amt) ? 0 : amt });
          }
          resolve(out.length ? out : null);
        });
    });
  }
  function fetchSinaConstituents(node) {
    return new Promise(function (resolve) {
      var vn = "__vmhsn" + Date.now() + Math.floor(Math.random() * 1e5);
      var s = document.createElement("script");
      var cleanup = function () { try { window[vn] = undefined; } catch (e) { } s.remove(); clearTimeout(timer); };
      var timer = setTimeout(function () { cleanup(); resolve(null); }, 4000);
      s.onload = function () {
        clearTimeout(timer);
        try {
          var d = window[vn];
          cleanup();
          if (!d || !d.length) { resolve(null); return; }
          var out = d.map(function (x) {
            return { code: x.code, name: x.name, pct: parseFloat(x.changepercent), mv: (parseFloat(x.nmc) || 0) * 1e4 };
          }).filter(function (x) { return x.name && !isNaN(x.pct) && x.mv > 0; });
          resolve(out.length ? out : null);
        } catch (e) { resolve(null); }
      };
      s.onerror = function () { cleanup(); resolve(null); };
      s.src = "https://vip.stock.finance.sina.com.cn/quotes_service/api/jsonp_v2.php/" +
        "var%20" + vn + "=/Market_Center.getHQNodeData?page=1&num=100&sort=amount&asc=0&node=" +
        encodeURIComponent(node) + "&r=" + Date.now();
      document.head.appendChild(s);
    });
  }

  /* ---------------------------- 数据层：腾讯 mktHs（第三源，仅板块列表） ----------------------------
     t=01/averatio=行业、t=02/averatio=概念。返回 {code,msg,data:[{bd_name,bd_code,bd_zdf,...}]} 整包 */
  function fetchTencentBoards(type) {
    return new Promise(function (resolve) {
      var vn = "__vmhtb" + Date.now() + Math.floor(Math.random() * 1e5);
      var s = document.createElement("script");
      var t = type === "concept" ? "02" : "01";
      var cleanup = function () { try { window[vn] = undefined; } catch (e) { } s.remove(); clearTimeout(timer); };
      var timer = setTimeout(function () { cleanup(); resolve(null); }, 4000);
      s.onload = function () {
        clearTimeout(timer);
        try {
          var d = window[vn]; cleanup();
          var arr = d && d.data;
          if (!arr || !arr.length || !arr[0] || !arr[0].bd_code) { resolve(null); return; }
          var out = arr.map(function (x) {
            var pct = parseFloat(x.bd_zdf);
            return (x.bd_code && x.bd_name && !isNaN(pct)) ? { code: x.bd_code, name: x.bd_name, pct: pct, mv: 0 } : null;
          }).filter(Boolean);
          resolve(out.length ? out : null);
        } catch (e) { resolve(null); }
      };
      s.onerror = function () { cleanup(); resolve(null); };
      s.src = "https://web.ifzq.gtimg.cn/appstock/app/mktHs/rank?l=80&p=1&t=" + t +
        "/averatio&ordertype=zdf&direct=down&_var=" + vn + "&r=" + Date.now();
      document.head.appendChild(s);
    });
  }

  /* ---------------------------- 数据层：成分股名单快照 + 腾讯实时价 ----------------------------
     为什么要有这一层（2026-10-27）：
       用户网络下东财 push2 整段被断连（curl / 浏览器 JSONP 全部 RemoteDisconnected），
       新浪板块只有 49 个一级行业 + 175 个概念，与东财 100 个细分行业（会展服务 /
       其他数字媒体 / 烘焙食品 …）名字精确重合仅 3/100 —— 于是「市场异动」卡片点击后
       只能看到「数据源不可达」。
     解法：名单慢、行情快，分开取。
       · 名单：同源静态文件 board_members.json（gen_board_members.py 生成，逐日更新）
       · 行情：腾讯 qt.gtimg.cn 批量报价（用户网络可达，站点其它面板本来就在用）
     名单里找不到时才回落到老的 东财 → 新浪 链路。 */
  var membersSnap = null, membersLoading = null, membersAt = 0;
  var MEMBERS_TTL = 10 * 60 * 1000;

  function loadMembers() {
    if (membersSnap && Date.now() - membersAt < MEMBERS_TTL) return Promise.resolve(membersSnap);
    if (membersLoading) return membersLoading;
    membersLoading = fetch("board_members.json?_=" + Date.now(), { cache: "no-store" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        membersAt = Date.now(); membersLoading = null;
        membersSnap = (d && d.boards) ? d : null;
        return membersSnap;
      })
      .catch(function () { membersAt = Date.now(); membersLoading = null; return null; });
    return membersLoading;
  }
  /* 「重新加载名单」按钮用：绕过 10 分钟内存缓存与 CDN 缓存，立刻向服务端要最新快照。
     原「重试」只调 refreshStockHeatmap()，命中缓存后什么都不会重新拉取 —— 这是它永远无效的根因。 */
  function reloadMembers() {
    membersSnap = null; membersLoading = null; membersAt = 0;
    return loadMembers();
  }
  /* 先按板块代码查，再按名称兜底（概念板块的腾讯代码与东财代码不同） */
  function membersLookup(snap, code, name) {
    if (!snap) return null;
    var k = String(code || "").toLowerCase();
    var b = snap.boards && snap.boards[k];
    if (!b && name && snap.nameIndex) {
      var nk = snap.nameIndex[String(name).replace(/\s+/g, "")];
      if (nk) b = snap.boards[nk];
    }
    return (b && b.c && b.c.length) ? b : null;
  }
  function txId(c6) {
    var c = String(c6);
    if (/^(6|9)/.test(c)) return "sh" + c;
    if (/^(0|2|3)/.test(c)) return "sz" + c;
    return "bj" + c;
  }
  /* 腾讯批量报价：一次 60 只，script 标签读 v_<code> 全局变量（GBK） */
  function fetchTxQuotes(codes) {
    var out = {}, chunks = [], i;
    for (i = 0; i < codes.length; i += 60) chunks.push(codes.slice(i, i + 60));
    return chunks.reduce(function (p, chunk) {
      return p.then(function () {
        var ids = chunk.map(txId);
        return fetchScript("https://qt.gtimg.cn/q=" + ids.join(",") + "&r=" + Date.now(), "GBK")
          .then(function () {
            ids.forEach(function (id) {
              var raw = window["v_" + id];
              if (!raw) return;
              var f = String(raw).split("~");
              if (f.length < 45) return;
              var pct = parseFloat(f[32]), mv = parseFloat(f[44]);
              out[String(f[2])] = {
                name: f[1],
                pct: isNaN(pct) ? null : pct,
                mv: isNaN(mv) ? 0 : mv * 1e8
              };
            });
          });
      });
    }, Promise.resolve()).then(function () { return out; });
  }

  /* ---------------------------- 板块列表刷新（三源轮换 + 自动重试一次） ---------------------------- */
  function refreshSectors(isAutoRetry) {
    var tryEM = function () { return fetchSectors(sectorType).then(function (d) { srcStatus.em = d && d.length ? "OK" : "无响应(被服务端断连)"; return d && d.length ? { src: "em", d: d } : null; }); };
    var trySina = function () { return fetchSinaBoards(sectorType).then(function (d) { srcStatus.sina = d && d.length ? "OK" : "脚本加载失败/超时"; return d && d.length ? { src: "sina", d: d } : null; }); };
    var tryTx = function () { return fetchTencentBoards(sectorType).then(function (d) { srcStatus.tx = d && d.length ? "OK" : "接口无数据/超时"; return d && d.length ? { src: "tx", d: d } : null; }); };
    var order = sectorSrc[sectorType] === "sina" ? [trySina, tryEM, tryTx]
      : sectorSrc[sectorType] === "tx" ? [tryTx, trySina, tryEM]
        : [tryEM, trySina, tryTx];
    function step(i, acc) {
      if (i >= order.length) return Promise.resolve(acc);
      return order[i]().then(function (r) { return r || step(i + 1, acc); });
    }
    return step(0, null).then(function (r) {
      if (!r && !isAutoRetry && !heatAutoRetried) {          // 三源全挂 → 1.5s 后自动重试一次（瞬时抖动）
        heatAutoRetried = true;
        if (heatView === "sectors") renderBoardTreemap();
        setTimeout(function () { refreshSectors(true); }, 1500);
        return;
      }
      if (r) { heatAutoRetried = false; sectorSrc[sectorType] = r.src; sectorCache[sectorType] = r.d; sectorLoaded = true; }
      if (heatView === "sectors") renderBoardTreemap();
    });
  }

  /* ---------------------------- 渲染：错误面板（不放假数据） ----------------------------
     两类问题分开渲染，不再混用「数据源不可达 + 检查网络」：
       · 名单快照未收录 / 文件没读到 → renderMembersIssue（与浏览器网络无关）
       · 东财/新浪/腾讯 板块行情三源全挂 → renderHeatError（才该提示网络与重试） */
  function renderHeatError(name) {
    if (!elWrap) return;
    var detail = ["em", "sina", "tx"].map(function (k) {
      var label = k === "em" ? "东财" : (k === "sina" ? "新浪" : "腾讯");
      var st = srcStatus[k];
      return st && st !== "OK" ? label + ":" + st : null;
    }).filter(Boolean).join(" · ") || "东财 · 新浪 · 腾讯 均未返回数据";
    elWrap.innerHTML = '<div class="vmh-group" style="grid-column:1/-1">' +
      '<div class="vmh-title"><span>' + (name ? name + " · " : "") + '行情接口未返回</span>' +
      '<button class="vmh-back">↻ 重试</button></div>' +
      '<div class="vmh-canvas big vmh-err">' + detail +
      '<br>这是板块行情接口本轮未响应，可稍后点「重试」重新拉取；若持续失败再排查网络/代理/广告拦截。</div></div>';
    var btn = elWrap.querySelector(".vmh-back");
    if (btn) btn.onclick = function () {
      if (focusBoard) refreshStockHeatmap();
      else { refreshSectors(); if (heatView === "stocks") refreshStockHeatmap(); }
    };
  }

  /* 名单类问题专用面板：说清「名单未收录」不是网络故障，并给真实可行动作 */
  function renderMembersIssue(name, issue) {
    if (!elWrap) return;
    var missing = issue && issue.kind === "missing";
    var title = missing ? ((name ? "「" + name + "」" : "该板块") + "暂无成分名单") : "成分名单加载失败";
    var detail = missing
      ? "成分名单快照（更新于 " + (issue.updated || "未标注时间") + "）尚未收录" +
        (name ? "「" + name + "」" : "该板块") + "；实时兜底（东财 / 新浪）本轮也未返回成分股。" +
        "<br>这属于名单覆盖问题，不是浏览器网络故障 —— 检查代理、广告拦截或反复重试都不会改变结果。" +
        "<br>名单在服务端每个交易日 15:38 刷新，新板块会在下一次刷新后自动补齐；" +
        "若刚更新过，点「↻ 重新加载名单」可立即生效。也可先查看其它已有名单的板块。"
      : "同源文件 board_members.json 未能读取，可能与网络或页面缓存有关。" +
        "<br>点「↻ 重新加载名单」重新拉取；若持续失败再检查网络/代理。";
    elWrap.innerHTML = '<div class="vmh-group" style="grid-column:1/-1">' +
      '<div class="vmh-title"><span>' + title + '</span>' +
      '<button class="vmh-back">↻ 重新加载名单</button></div>' +
      '<div class="vmh-canvas big vmh-err">' + detail + '</div></div>';
    var btn = elWrap.querySelector(".vmh-back");
    if (btn) btn.onclick = function () {
      btn.disabled = true;
      btn.textContent = "重新加载中…";
      reloadMembers().then(function () { refreshStockHeatmap(); });
    };
  }

  /* ---------------------------- 渲染：板块 treemap ---------------------------- */
  function renderBoardTreemap() {
    if (!elWrap) return;
    var list = sectorCache[sectorType] || [];
    if (!list.length) {
      elWrap.innerHTML = sectorLoaded
        ? '<div class="vmh-loading">板块数据源不可达（东财/新浪/腾讯 均未返回）· <button class="vmh-back" style="display:inline">↻ 重试</button></div>'
        : '<div class="vmh-loading">加载板块数据中…</div>';
      var rb = elWrap.querySelector(".vmh-back");
      if (rb) rb.onclick = function () { refreshSectors(); };
      return;
    }
    var items = list.map(function (s) { return { code: s.code, name: s.name, pct: s.pct, mv: s.mv || 0, v: s.mv || 1 }; })
      .sort(function (a, b) { return b.v - a.v; });
    var src = sectorSrc[sectorType];
    var mvLabel = src === "sina" ? "成交额(新浪源)" : (src === "tx" ? "等大(腾讯源)" : "流通市值");
    var useRps = (colorMode === "rps" && !!rpsMap);
    var matched = 0;
    if (useRps) {
      items.forEach(function (it) { if (rpsOf(it.code, it.name)) matched++; });
      if (src !== "em" && Date.now() - rpsEmTried > 60000) {   /* RPS 池是东财 BK 代码，回退源对不上 → 拉回东财源 */
        rpsEmTried = Date.now();
        fetchSectors(sectorType).then(function (d) {
          if (d && d.length) { sectorSrc[sectorType] = "em"; sectorCache[sectorType] = d; sectorLoaded = true; renderBoardTreemap(); }
        });
      }
    }
    var srcLabel = src === "sina" ? "新浪" : (src === "tx" ? "腾讯" : "东财");
    var colorLabel = useRps
      ? ("RPS" + rpsPeriod + " 强弱" + (rpsAsOf ? "（基准 " + rpsAsOf + "）" : "")
        + (matched < items.length * 0.6 && src !== "em"
          ? " · 板块源=" + srcLabel + "，仅名称匹配 " + matched + "/" + items.length + "，尝试东财源中…"
          : (matched < items.length ? " · RPS 已匹配 " + matched + "/" + items.length : "")))
      : "当日涨跌幅";
    var periodBtns = [5, 20, 60, 120].map(function (p) {
      return '<button data-cm="rps" data-p="' + p + '"' + (useRps && rpsPeriod === p ? ' class="on"' : '') +
        (rpsMap ? '' : ' disabled title="未内联 RPS 数据"') + '>' + p + '日</button>';
    }).join("");
    var legend = useRps
      ? '<span class="vmh-legend">弱<span class="vmh-legend-bar" style="background:linear-gradient(90deg,#346ca4,#26968e,#768494,#c6943c,#d66634,#d63031)"></span>强</span>'
      : '<span class="vmh-legend">跌<span class="vmh-legend-bar" style="background:linear-gradient(90deg,hsl(158,76%,38%),hsl(158,50%,60%),#283448,hsl(6,50%,60%),hsl(6,76%,38%))"></span>涨</span>';
    elWrap.innerHTML =
      '<div class="vmh-group" style="grid-column:1/-1">' +
      '<div class="vmh-title"><span>' + (sectorType === "industry" ? "行业" : "概念") + '板块 · ' + items.length +
      '个 · 方块大小=' + mvLabel + ' / 颜色=' + colorLabel + '</span>' +
      '<span style="display:flex;align-items:center;gap:8px;margin-left:auto">' + legend +
      '<span class="vmh-seg" style="display:inline-flex;border:1px solid var(--vmh-line);border-radius:7px;overflow:hidden">' +
      periodBtns +
      '<button data-cm="pct"' + (useRps ? '' : ' class="on"') + '>当日涨幅</button></span>' +
      '<span class="vmh-src">点击板块 → 成分股</span></span></div>' +
      '<div class="vmh-canvas big"></div></div>';
    var cv = elWrap.querySelector(".vmh-canvas");
    var W = cv.clientWidth || 900, H = cv.clientHeight || 340;
    var rects = tmLayout(items, W, H);
    cv.innerHTML = rects.map(function (r) {
      var ri = rpsOf(r.code, r.name);
      var rpv = ri ? ri["r" + rpsPeriod] : null;
      var sel = rpv != null ? rpv : null;
      /* 三档字号 + 名称宽度守卫：窄块放不下中文名就只留数值，靠 hover 看全名 */
      var nameFit = r.name.length * (r.w > 48 && r.h > 30 ? 12 : 10) < r.w - 8;
      var showVal = r.w > 34 && r.h > 20;
      var showName = showVal && nameFit;
      var sz = (r.w > 92 && r.h > 52) ? "sz-l" : ((r.w > 48 && r.h > 30) ? "sz-m" : "sz-s");
      /* RPS 缺失兜底：用当日涨跌幅着色，不再一片灰 */
      var bg = useRps ? (sel != null ? rpsFill(sel) : tmColor(r.pct)) : tmColor(r.pct);
      var txt = useRps
        ? (sel != null ? ("RPS " + sel) : (r.pct != null ? sign(r.pct) + fmt(r.pct) + "%" : "—"))
        : (sign(r.pct) + fmt(r.pct) + "%");
      var tipPlain = r.name + "  " + txt
        + (useRps && ri && ri.r20 != null ? ("  (20日 " + ri.r20 + (ri.f != null ? "  动能 " + (ri.f > 0 ? "+" : "") + ri.f : "") + ")") : "")
        + "  " + mvLabel + ":" + (r.mv ? (r.mv / 1e8).toFixed(0) + "亿" : "—") + "  点击看成分股";
      var pctLine = (r.pct != null)
        ? '<div>当日涨跌 <b style="color:' + (r.pct > 0 ? "var(--vmh-up)" : "var(--vmh-down)") + '">' + sign(r.pct) + fmt(r.pct) + '%</b></div>' : '';
      var rpsLine = useRps && ri
        ? '<div>5/20/60/120日 <b>' + [ri.r5, ri.r20, ri.r60, ri.r120].map(function (x) { return x == null ? "—" : x; }).join(' / ') + '</b>'
          + (ri.f != null ? ' · 动能 <b>' + (ri.f > 0 ? "+" : "") + ri.f + '</b>' : '')
          + (sel == null ? ' <span style="color:var(--vmh-dim)">(本板块无RPS，按涨跌着色)</span>' : '') + '</div>' : '';
      var tipRich = '<b>' + r.name + '</b>' + pctLine + rpsLine
        + '<div>' + mvLabel + ' ' + (r.mv ? (r.mv / 1e8).toFixed(0) + '亿' : '—') + '</div>'
        + (useRps && rpsAsOf ? '<div style="color:var(--vmh-dim)">RPS 基准 ' + rpsAsOf + '</div>' : '')
        + '<div style="color:var(--vmh-dim);margin-top:3px">点击看成分股</div>';
      var glow = (!useRps && r.pct != null && r.pct >= 9.8) ? ' glow-up' : '';   // 涨停/接近涨停发光
      return '<div class="vmh-box ' + sz + glow + '" style="left:' + (r.x / W * 100) + '%;top:' + (r.y / H * 100) + '%;width:' + (r.w / W * 100) +
        '%;height:' + (r.h / H * 100) + '%;background:' + bg + '" title="' + tipPlain + '" data-code="' + r.code + '" data-name="' + r.name + '" data-tip="' + tipRich.replace(/"/g, "&quot;") + '">' +
        (showName ? '<div class="tn">' + r.name + '</div>' : "") + (showVal ? '<div class="tp">' + txt + '</div>' : "") + '</div>';
    }).join("");
    Array.prototype.forEach.call(cv.querySelectorAll(".vmh-box"), function (el) {
      el.onclick = function () {
        focusBoard = { code: el.dataset.code, name: el.dataset.name, src: sectorSrc[sectorType] };
        // 联动估值面板：高亮该板块的估值行（本页已监听 vibe:focusBoard）
        try { window.dispatchEvent(new CustomEvent("vibe:focusBoard", { detail: { name: el.dataset.name, code: el.dataset.code } })); } catch (e) {}
        setHeatView("stocks");
      };
      if (el.dataset.tip) bindTip(el, el.dataset.tip);
    });
    Array.prototype.forEach.call(elWrap.querySelectorAll(".vmh-seg button"), function (btn) {
      btn.onclick = function (ev) {
        ev.stopPropagation();
        if (btn.disabled) return;
        colorMode = btn.dataset.cm;
        if (colorMode === "rps" && btn.dataset.p) {
          var p = parseInt(btn.dataset.p, 10);
          if (p) rpsPeriod = p;                    // 切换 5/20/60/120 日周期
        }
        renderBoardTreemap();
      };
    });
  }

  /* ---------------------------- 渲染：个股 treemap（成分股） ---------------------------- */
  function refreshStockHeatmap() {
    var src = focusBoard ? (focusBoard.src || sectorSrc[sectorType]) : sectorSrc[sectorType];
    if (focusBoard) {
      var fb = focusBoard;
      /* ① 快照名单 + 腾讯实时价（用户网络下唯一稳定的一条） */
      return loadMembers().then(function (snap) {
        var m = membersLookup(snap, fb.code, fb.name);
        if (!m) {
          snapIssue = snap ? { kind: "missing", updated: snap.updated || "" } : { kind: "loadfail" };
          return legacyBoardStocks(fb);
        }
        return fetchTxQuotes(m.c).then(function (q) {
          var stocks = [];
          m.c.forEach(function (c) {
            var it = q[c];
            if (!it) return;
            stocks.push({ code: c, name: it.name, pct: it.pct == null ? 0 : it.pct, mv: it.mv || 0 });
          });
          /* 名单齐全但腾讯行情一只都没返回 → 属行情类故障，交给通用错误面板，别误报「未收录」 */
          if (!stocks.length) { snapIssue = null; return legacyBoardStocks(fb); }
          snapIssue = null;
          var total = stocks.length, capped = "";
          if (total > STOCK_BOX_MAX) {           /* 大方块墙肉眼读不动，按流通市值取前 N 只 */
            stocks.sort(function (a, b) { return (b.mv || 0) - (a.mv || 0); });
            stocks = stocks.slice(0, STOCK_BOX_MAX);
            capped = "，按流通市值取前 " + STOCK_BOX_MAX;
          }
          stockHeatCache = [{ code: fb.code, name: fb.name, stocks: stocks, big: true }];
          stockSrcNote = (m.s === "p2" ? "东财全量成分" : "东财成分名单") + " " + total + " 只" + capped
            + " · 腾讯实时价" + (snap.updated ? "（名单 " + snap.updated + "）" : "");
          renderStockHeatmap();
        });
      });
    }
    return refreshAllBoardStocks(src);
  }

  /* 老链路：东财 push2 单板块 → 新浪按名称匹配（用户网络下基本拿不到，留作兜底） */
  function legacyBoardStocks(fb) {
    var src = fb.src || sectorSrc[sectorType];
    var p;
    if (src === "sina") {
      p = fetchSinaConstituents(fb.code);
    } else if (src === "tx") {
      p = fetchSinaBoards(sectorType).then(function (sb) {
        var b = sb && sb.filter(function (g) { return g.name === fb.name; })[0];
        if (b) {
          sectorSrc[sectorType] = "sina"; sectorCache[sectorType] = sb;
          focusBoard = { code: b.code, name: b.name, src: "sina" };
          return fetchSinaConstituents(b.code);
        }
        return fetchEMList(sectorType === "industry" ? "m:90+t:2" : "m:90+t:3", "f12,f14,f3,f21", "f21", 90).then(function (eb) {
          var e = eb && eb.filter(function (g) { return g.name === fb.name; })[0];
          if (!e) return null;
          return fetchEMList("b:" + e.code, "f12,f14,f3,f21", "f21", 30).then(function (st) {
            if (!st) return null;
            sectorSrc[sectorType] = "em"; sectorCache[sectorType] = eb;
            focusBoard = { code: e.code, name: e.name, src: "em" };
            return st;
          });
        });
      });
    } else {
      p = fetchEMList("b:" + fb.code, "f12,f14,f3,f21", "f21", 30).then(function (stocks) {
        if (stocks) return stocks;
        return fetchSinaBoards(sectorType).then(function (sb) {          // 东财单板块失败 → 整体切新浪源
          var b = sb && sb.filter(function (g) { return g.name === fb.name; })[0];
          if (sb) { sectorSrc[sectorType] = "sina"; sectorCache[sectorType] = sb; }
          if (!b) return null;
          focusBoard = { code: b.code, name: b.name, src: "sina" };
          return fetchSinaConstituents(b.code);
        });
      });
    }
    return p.then(function (stocks) {
      if (!stocks) {
        if (snapIssue) renderMembersIssue(fb.name, snapIssue);
        else renderHeatError(fb.name);
        return;
      }
      snapIssue = null;
      stockHeatCache = [{ code: fb.code, name: fb.name, stocks: stocks, big: true }];
      stockSrcNote = "东财 / 新浪 实时";
      renderStockHeatmap();
    });
  }

  /* 全部板块视图：取前 9 个板块的头部成分股 */
  function refreshAllBoardStocks(src) {
    /* 全部板块：取前 9 个板块的头部成分股 */
    var s2 = src, head;
    if (s2 === "sina") {
      head = fetchSinaBoards(sectorType);
    } else if (s2 === "tx") {
      head = fetchSinaBoards(sectorType).then(function (sb) {                      // 腾讯源无成分股 → 先试新浪恢复
        if (sb) { s2 = "sina"; sectorSrc[sectorType] = "sina"; sectorCache[sectorType] = sb; return sb; }
        return null;
      });
    } else {
      head = fetchEMList(sectorType === "industry" ? "m:90+t:2" : "m:90+t:3", "f12,f14,f3,f21", "f21", 9)
        .then(function (inds) {
          if (inds) return inds;
          return fetchSinaBoards(sectorType).then(function (sb) {                  // 东财失败 → 切新浪源
            if (sb) { s2 = "sina"; sectorSrc[sectorType] = "sina"; sectorCache[sectorType] = sb; }
            return sb;
          });
        });
    }
    return head.then(function (inds) {
      if (!inds) { renderHeatError(null); return; }
      return Promise.all(inds.slice(0, 9).map(function (ind) {
        var q = s2 === "sina"
          ? fetchSinaConstituents(ind.code)
          : fetchEMList("b:" + ind.code, "f12,f14,f3,f21", "f21", 10);
        return q.then(function (stocks) { return stocks ? { code: ind.code, name: ind.name, stocks: stocks } : null; });
      })).then(function (groups) {
        groups = groups.filter(Boolean);            // 拉不到的板块直接跳过，不放假数据
        if (!groups.length) { renderHeatError(null); return; }
        stockHeatCache = groups;
        renderStockHeatmap();
      });
    });
  }
  function renderStockHeatmap() {
    if (!elWrap) return;
    if (!stockHeatCache) { elWrap.innerHTML = '<div class="vmh-loading">加载个股热力图中…</div>'; return; }
    elWrap.innerHTML = (focusBoard ? '<div class="vmh-title" style="grid-column:1/-1"><span>' + focusBoard.name +
      ' · 成分股<span class="vmh-src" style="margin-left:8px">' + (stockSrcNote || '数据加载中') +
      '</span></span><button class="vmh-back">← 返回全部板块</button></div>' : "") +
      stockHeatCache.map(function (g, gi) {
        return '<div class="vmh-group"' + (g.big ? ' style="grid-column:1/-1"' : "") + '><div class="vmh-title"><span>' + g.name +
          '</span><span>' + g.stocks.length + ' 只 · 点击看K线</span></div><div class="vmh-canvas' + (g.big ? " big" : "") + '" data-gi="' + gi + '"></div></div>';
      }).join("");
    var back = elWrap.querySelector(".vmh-back");
    if (back) back.onclick = boardCloseFn ? boardCloseFn : function () { focusBoard = null; refreshStockHeatmap(); };
    stockHeatCache.forEach(function (g, gi) {
      var cv = elWrap.querySelector('.vmh-canvas[data-gi="' + gi + '"]');
      if (!cv) return;
      var W = cv.clientWidth || 310, H = cv.clientHeight || 200;
      var items = g.stocks.filter(function (s) { return s.mv > 0; }).map(function (s) { return { code: s.code, name: s.name, pct: s.pct, mv: s.mv, v: s.mv }; });
      if (!items.length) items = g.stocks.map(function (s) { return { code: s.code, name: s.name, pct: s.pct, mv: s.mv, v: 1 }; });
      items.sort(function (a, b) { return b.v - a.v; });
      var rects = tmLayout(items, W, H);
      cv.innerHTML = rects.map(function (r) {
        var sz = (r.w > 84 && r.h > 48) ? "sz-l" : ((r.w > 42 && r.h > 26) ? "sz-m" : "sz-s");
        var nameFit = r.name.length * (sz === "sz-m" ? 12 : 10) < r.w - 6;
        var showVal = r.w > 20 && r.h > 16;
        var showName = showVal && nameFit;
        var tipPlain = r.name + ' ' + r.code + '  ' + sign(r.pct) + fmt(r.pct) + '%  流通市值:' + (r.mv / 1e8).toFixed(0) + '亿  点击看K线';
        var tipRich = '<b>' + r.name + '</b> <span style="color:var(--vmh-dim)">' + r.code + '</span>'
          + '<div>当日涨跌 <b style="color:' + (r.pct > 0 ? "var(--vmh-up)" : "var(--vmh-down)") + '">' + sign(r.pct) + fmt(r.pct) + '%</b></div>'
          + '<div>流通市值 ' + (r.mv / 1e8).toFixed(0) + '亿</div>'
          + '<div style="color:var(--vmh-dim);margin-top:3px">点击看K线</div>';
        var glow = (r.pct >= 9.8) ? ' glow-up' : '';                 // 涨停发光 + 星标
        return '<div class="vmh-box ' + sz + glow + '" style="left:' + (r.x / W * 100) + '%;top:' + (r.y / H * 100) + '%;width:' + (r.w / W * 100) +
          '%;height:' + (r.h / H * 100) + '%;background:' + tmColor(r.pct) + '" title="' + tipPlain + '" data-code="' + r.code + '" data-name="' + r.name + '" data-tip="' + tipRich.replace(/"/g, "&quot;") + '">' +
          (showName ? '<div class="tn">' + r.name + '</div>' : "") + (showVal ? '<div class="tp">' + sign(r.pct) + fmt(r.pct) + '%</div>' : "") + '</div>';
      }).join("");
      Array.prototype.forEach.call(cv.querySelectorAll(".vmh-box"), function (el) {
        if (el.dataset.tip) bindTip(el, el.dataset.tip);
        el.onclick = function () {
          var code6 = String(el.dataset.code), name = el.dataset.name;
          if (typeof OPT.onPick === "function") { OPT.onPick(code6, name); return; }
          if (typeof window.openKline === "function") { window.openKline(toTCode(code6), name); }
        };
      });
    });
  }

  /* ---------------------------- 视图切换 ---------------------------- */
  function setHeatView(v) {
    heatView = v;
    var a = elWrap && elWrap.parentNode.querySelector(".vmh-seg-view");
    if (a) Array.prototype.forEach.call(a.querySelectorAll("button"), function (b) { b.classList.toggle("on", b.dataset.v === v); });
    if (v === "stocks") {
      if (focusBoard || !stockHeatCache) refreshStockHeatmap();
      else renderStockHeatmap();
    } else {
      renderBoardTreemap();
    }
  }

  /* ---------------------------- 挂载 ---------------------------- */
  function mount(host) {
    if (typeof host === "string") host = document.getElementById(host);
    if (!host) { return null; }
    injectCss();
    host.innerHTML =
      '<div class="vmh">' +
      '<div class="vmh-head">' +
      '<div class="vmh-seg vmh-seg-view">' +
      '<button data-v="sectors" class="' + (heatView === "sectors" ? "on" : "") + '">板块</button>' +
      '<button data-v="stocks" class="' + (heatView === "stocks" ? "on" : "") + '">个股</button></div>' +
      '<div class="vmh-seg vmh-seg-type">' +
      '<button data-t="industry" class="on">行业</button>' +
      '<button data-t="concept">概念</button></div>' +
      '<span class="vmh-src">东财 / 新浪 / 腾讯 三源自动切换</span>' +
      '</div>' +
      '<div class="vmh-wrap"></div>' +
      '</div>';
    elWrap = host.querySelector(".vmh-wrap");

    var segView = host.querySelector(".vmh-seg-view");
    var segType = host.querySelector(".vmh-seg-type");
    Array.prototype.forEach.call(segView.querySelectorAll("button"), function (b) {
      b.onclick = function () { focusBoard = null; setHeatView(b.dataset.v); };
    });
    Array.prototype.forEach.call(segType.querySelectorAll("button"), function (b) {
      b.onclick = function () {
        sectorType = b.dataset.t; focusBoard = null;
        Array.prototype.forEach.call(segType.querySelectorAll("button"), function (x) { x.classList.toggle("on", x === b); });
        refreshSectors();
        if (heatView === "stocks") refreshStockHeatmap();
      };
    });

    renderBoardTreemap();
    refreshSectors();
    /* 定时刷新：板块 30s、个股热力 60s；窗口尺寸变化时重排 treemap */
    timers.push(setInterval(function () { if (heatView === "sectors") refreshSectors(); }, 30000));
    timers.push(setInterval(function () { if (heatView === "stocks") refreshStockHeatmap(); }, 60000));
    var rz;
    window.addEventListener("resize", function () {
      clearTimeout(rz);
      rz = setTimeout(function () {
        if (!elWrap || !elWrap.isConnected) return;
        if (heatView === "sectors") renderBoardTreemap();
        else if (stockHeatCache) renderStockHeatmap();
      }, 250);
    });
    return api;
  }

  /* ---------------------------- 独立渲染入口（宿主页局部挂载，如首页「板块热度追踪」） ----------------------------
     与 mount / mountBoard 完全隔离：不写 elWrap / focusBoard / heatView / sectorType / sectorCache / timers 等单例，
     避免与首页已有的「市场异动 → 成分股热力图」弹窗互相顶掉状态。
     数据三源串行（东财→新浪→腾讯）；宿主页未内联 RPS，故只用当日涨跌幅配色。
     opts: { type:'industry'|'concept', onPick(code,name,type), onStatus(msg) } */
  function renderBoardGrid(host, opts) {
    opts = opts || {};
    if (typeof host === "string") host = document.getElementById(host);
    if (!host) return Promise.resolve(null);
    var type = opts.type === "concept" ? "concept" : "industry";
    injectCss();
    /* 静默刷新：已有画布时不先清空（避免 30s 定时重绘闪一下），数据回来后整块替换 */
    var hadCanvas = !!host.querySelector(".vmh-canvas");
    if (!hadCanvas) {
      host.innerHTML = '<div class="vmh"><div class="vmh-wrap" style="display:block">' +
        '<div class="vmh-group"><div class="vmh-title"><span>加载板块数据中…</span></div>' +
        '<div class="vmh-canvas" style="height:300px"></div></div></div></div>';
    }

    var tries = [
      function () { return fetchSectors(type).then(function (d) { return d && d.length ? { src: "em", d: d } : null; }); },
      function () { return fetchSinaBoards(type).then(function (d) { return d && d.length ? { src: "sina", d: d } : null; }); },
      function () { return fetchTencentBoards(type).then(function (d) { return d && d.length ? { src: "tx", d: d } : null; }); }
    ];
    function step(i) {
      if (i >= tries.length) return Promise.resolve(null);
      return tries[i]().then(function (r) { return r || step(i + 1); });
    }
    return step(0).then(function (r) {
      if (!r) {
        host.innerHTML = '<div class="vmh"><div class="vmh-loading">板块数据源不可达（东财/新浪/腾讯均未返回）' +
          '<br><button class="vmh-back" style="margin-top:8px">↻ 重试</button></div></div>';
        var rb = host.querySelector(".vmh-back");
        if (rb) rb.onclick = function () { renderBoardGrid(host, opts); };
        if (typeof opts.onStatus === "function") opts.onStatus("数据源不可达");
        return null;
      }
      var mvLabel = r.src === "sina" ? "成交额(新浪源)" : (r.src === "tx" ? "等大(腾讯源)" : "流通市值");
      var srcLabel = r.src === "sina" ? "新浪" : (r.src === "tx" ? "腾讯" : "东财");
      var items = r.d.map(function (s) { return { code: s.code, name: s.name, pct: s.pct, mv: s.mv || 0, v: s.mv || 1 }; })
        .sort(function (a, b) { return b.v - a.v; });
      var legend = '<span class="vmh-legend">跌<span class="vmh-legend-bar" style="background:linear-gradient(90deg,hsl(158,76%,38%),hsl(158,50%,60%),#283448,hsl(6,50%,60%),hsl(6,76%,38%))"></span>涨</span>';
      host.innerHTML = '<div class="vmh"><div class="vmh-wrap" style="display:block">' +
        '<div class="vmh-group"><div class="vmh-title"><span>' + (type === "industry" ? "行业" : "概念") + '板块 · ' + items.length +
        '个 · 方块大小=' + mvLabel + ' / 颜色=当日涨跌幅</span>' +
        '<span style="display:flex;align-items:center;gap:8px;margin-left:auto">' + legend +
        '<span class="vmh-src">' + srcLabel + ' · 点击看成分股</span></span></div>' +
        '<div class="vmh-canvas" style="height:300px"></div></div></div></div>';
      var cv = host.querySelector(".vmh-canvas");
      var W = cv.clientWidth || 640, H = cv.clientHeight || 300;
      var rects = tmLayout(items, W, H);
      cv.innerHTML = rects.map(function (b) {
        var nameFit = b.name.length * (b.w > 48 && b.h > 30 ? 12 : 10) < b.w - 8;
        var showVal = b.w > 34 && b.h > 20;
        var showName = showVal && nameFit;
        var sz = (b.w > 92 && b.h > 52) ? "sz-l" : ((b.w > 48 && b.h > 30) ? "sz-m" : "sz-s");
        var bg = tmColor(b.pct);
        var txt = (b.pct != null) ? sign(b.pct) + fmt(b.pct) + "%" : "—";
        var tip = '<b>' + b.name + '</b>' +
          '<div>当日涨跌 <b style="color:' + (b.pct > 0 ? "var(--vmh-up)" : "var(--vmh-down)") + '">' + txt + '</b></div>' +
          '<div>' + mvLabel + ' ' + (b.mv ? (b.mv / 1e8).toFixed(0) + '亿' : '—') + '</div>' +
          '<div style="color:var(--vmh-dim);margin-top:3px">点击查看成分股热力图</div>';
        var glow = (b.pct != null && b.pct >= 9.8) ? ' glow-up' : '';
        return '<div class="vmh-box ' + sz + glow + '" style="left:' + (b.x / W * 100) + '%;top:' + (b.y / H * 100) +
          '%;width:' + (b.w / W * 100) + '%;height:' + (b.h / H * 100) + '%;background:' + bg + '"' +
          ' data-code="' + b.code + '" data-name="' + b.name + '" data-tip="' + tip.replace(/"/g, "&quot;") + '">' +
          (showName ? '<div class="tn">' + b.name + '</div>' : "") + (showVal ? '<div class="tp">' + txt + '</div>' : "") + '</div>';
      }).join("");
      Array.prototype.forEach.call(cv.querySelectorAll(".vmh-box"), function (el) {
        if (el.dataset.tip) bindTip(el, el.dataset.tip);
        el.onclick = function () {
          if (typeof opts.onPick === "function") opts.onPick(el.dataset.code, el.dataset.name, type);
        };
      });
      if (typeof opts.onStatus === "function") opts.onStatus("OK " + items.length + "个 · " + srcLabel);
      return r;
    });
  }

  /* ---------------------------- 对外 API ---------------------------- */
  var api = {
    mount: mount,
    renderBoardGrid: renderBoardGrid,
    refresh: function () { return refreshSectors(); },
    setView: setHeatView,
    setType: function (t) { sectorType = t === "concept" ? "concept" : "industry"; },
    destroy: function () { timers.forEach(clearInterval); timers = []; elWrap = null; boardCloseFn = null; },
    /* 单板块弹窗：直接渲染某个板块的成分股热力图（东财→新浪兜底），点击个股弹K线。
       opts: { code, name, type:'industry'|'concept', onClose } */
    mountBoard: function (host, opts) {
      opts = opts || {};
      if (typeof host === "string") host = document.getElementById(host);
      if (!host) return null;
      injectCss();
      boardCloseFn = (typeof opts.onClose === "function") ? opts.onClose : null;
      host.innerHTML = '<div class="vmh"><div class="vmh-wrap"></div></div>';
      elWrap = host.querySelector(".vmh-wrap");
      focusBoard = { code: String(opts.code || ""), name: String(opts.name || ""), src: "em" };
      sectorType = opts.type === "concept" ? "concept" : "industry";
      heatView = "stocks";
      stockHeatCache = null;
      stockSrcNote = "";
      snapIssue = null;
      elWrap.innerHTML = '<div class="vmh-loading">加载个股热力图中…</div>';
      refreshStockHeatmap();
      return api;
    }
  };
  window.VibeMarketHeat = api;

  /* 跨面板联动：估值表 hover 板块 → 高亮热力图同名/近似色块（仅视觉，不改钻取状态） */
  function clearBoardHighlight() {
    var boxes = document.querySelectorAll(".vmh-box.hl-board");
    for (var i = 0; i < boxes.length; i++) boxes[i].classList.remove("hl-board");
  }
  window.addEventListener("vibe:hoverBoard", function (e) {
    try {
      clearBoardHighlight();
      var name = ((e.detail && e.detail.name) || "").trim();
      if (!name) return;
      var boxes = document.querySelectorAll(".vmh-box[data-name]");
      for (var i = 0; i < boxes.length; i++) {
        var n = boxes[i].getAttribute("data-name") || "";
        if (n === name || n.indexOf(name) >= 0 || name.indexOf(n) >= 0) boxes[i].classList.add("hl-board");
      }
    } catch (err) {}
  });

  /* ---------------------------- 自动挂载 ---------------------------- */
  function autoMount() {
    var host = document.getElementById("marketHeat") || document.querySelector("[data-market-heat]");
    if (host) mount(host);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", autoMount);
  else autoMount();
})();
