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
     <script src="market_heat.js?v=20261211a" defer></script>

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
    ".vmh-box.glow-up::after{content:'★';position:absolute;top:2px;right:3px;font-size:10px;color:#ffd35c;text-shadow:0 0 4px rgba(255,211,92,.9);}",
    ".vmh-fund-tag{font-size:11px;color:var(--vmh-accent);border:1px solid rgba(184,41,255,.45);border-radius:5px;padding:2px 8px;cursor:pointer;white-space:nowrap;}",
    ".vmh-fund-tag.on{background:rgba(184,41,255,.18);color:#fff;}",
    ".vmh-modal{position:fixed;z-index:10000;left:0;top:0;right:0;bottom:0;background:rgba(6,8,14,.74);display:flex;align-items:center;justify-content:center;padding:18px;}",
    ".vmh-modal-card{background:#161a24;border:1px solid rgba(255,255,255,.16);border-radius:12px;padding:16px;max-width:940px;width:100%;max-height:86vh;overflow:auto;color:#e3e6ee;font-size:13px;}",
    ".vmh-modal-head{display:flex;align-items:center;gap:12px;margin-bottom:12px;flex-wrap:wrap;}",
    ".vmh-modal-head b{font-size:15px;}",
    ".vmh-modal-x,.vmh-modal-k,.vmh-modal-play{background:rgba(255,255,255,.06);border:1px solid rgba(255,255,255,.18);color:#e3e6ee;border-radius:6px;padding:3px 10px;cursor:pointer;font-size:12px;font-family:inherit;}",
    ".vmh-modal-x{margin-left:auto;}",
    ".vmh-fmatrix{display:flex;flex-wrap:wrap;gap:3px;padding:4px 0 10px;}",
    ".vmh-fcell{flex:0 0 48px;min-height:60px;border-radius:5px;border:1px solid rgba(0,0,0,.25);display:flex;flex-direction:column;align-items:center;justify-content:center;color:#fff;cursor:pointer;font-size:11px;line-height:1.35;}",
    ".vmh-fcell.sel{outline:2px solid #ffd35c;outline-offset:-1px;}",
    ".vmh-fcell .d{font-size:10px;opacity:.85;}",
    ".vmh-fcell .v{font-size:12px;font-weight:600;}",
    ".vmh-fsum{margin-top:8px;padding:8px 10px;background:rgba(255,255,255,.045);border-radius:6px;line-height:1.8;}",
    ".vmh-fsum b{color:#fff;}"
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

  /* ============================ \u8d44\u91d1\u6d41\u6570\u636e\u5c42\uff08\u65b0\u6d6a jsonp_v2\uff09 ============================
     \u63a5\u53e3\uff1aMoneyFlow.ssl_qsfx_zjlrqs?daima=sh600519 \u2192 var mf=([\u9010\u65e5\u6570\u7ec4])
     \u6bcf\u65e5\u5b57\u6bb5\uff1aopendate / r0_net(\u4e3b\u529b\u51c0\u989d,\u5143) / r0_ratio(\u4e3b\u529b\u51c0\u5360\u6bd4,\u5c0f\u6570)
                    netamount(\u51c0\u6d41\u5165\u989d) / ratioamount(\u51c0\u5360\u6bd4)
     \u6ce8\uff1avar \u58f0\u660e\u7684\u5168\u5c40\u5c5e\u6027\u4e0d\u53ef delete\uff0c\u53ea\u80fd\u7f6e undefined\uff1b\u4e14\u8bfb\u503c\u5fc5\u987b\u5728 cleanup \u4e4b\u524d\u3002 */
  function fetchFundFlow(code6) {
    return new Promise(function (resolve) {
      var vn = "__vmhff" + Date.now() + Math.floor(Math.random() * 1e5);
      var s = document.createElement("script");
      /* \u6e05\u7406\u65f6\u5148\u8bfb\u503c\uff08\u89c1\u4e0a\u6ce8\uff09\uff0c\u518d\u7f6e undefined */
      var cleanup = function () { try { window[vn] = undefined; } catch (e) {} s.remove(); clearTimeout(timer); };
      var timer = setTimeout(function () { cleanup(); resolve(null); }, 5000);
      s.onload = function () {
        clearTimeout(timer);
        try {
          var d = window[vn];
          var rows = null;
          if (d && d.length) {
            rows = d.map(function (x) {
              return {
                date: String(x.opendate || ""),
                net: parseFloat(x.r0_net) || 0,          // \u4e3b\u529b\u51c0\u989d\uff08\u5143\uff09
                ratio: parseFloat(x.r0_ratio) || 0,      // \u4e3b\u529b\u51c0\u5360\u6bd4\uff08\u5c0f\u6570\uff0c\u5982 0.044=4.4%\uff09
                amount: parseFloat(x.netamount) || 0     // \u51c0\u6d41\u5165\u989d\uff08\u5143\uff09
              };
            }).filter(function (x) { return x.date; });
          }
          cleanup();
          resolve(rows && rows.length ? rows : null);
        } catch (e) { cleanup(); resolve(null); }
      };
      s.onerror = function () { cleanup(); resolve(null); };
      s.src = "https://vip.stock.finance.sina.com.cn/quotes_service/api/jsonp_v2.php/" +
        "var%20" + vn + "=/MoneyFlow.ssl_qsfx_zjlrqs?daima=" + encodeURIComponent(toTCode(code6)) +
        "&r=" + Date.now();
      document.head.appendChild(s);
    });
  }

  /* \u4e00\u6279\u4e2a\u80a1\u8865\u62c9\u8d44\u91d1\uff0c\u5e76\u53d1\u9650\u5236\u5728 6 \u4e2a\uff0c\u907f\u514d\u77ed\u65f6\u95f4\u5927\u91cf jsonp \u88ab\u9650\u6d41\u3002
     \u8fd4\u56de true \u8868\u793a\u6709\u65b0\u6570\u636e\u843d\u5730\uff08\u9700\u91cd\u7ed8\uff09\u3002 */
  function ensureFundBatch(stocks) {
    var need = stocks.filter(function (s) {
      var f = fundCache[s.code];
      return !f || (Date.now() - f.at > FUND_TTL);
    });
    if (!need.length || fundLoading) return Promise.resolve(false);
    fundLoading = true;
    var idx = 0, got = 0;
    function next() {
      if (idx >= need.length) {
        fundLoading = false;
        return Promise.resolve(got > 0);
      }
      var batch = need.slice(idx, idx + 6);
      idx += 6;
      return Promise.all(batch.map(function (st) {
        return fetchFundFlow(st.code).then(function (rows) {
          if (rows) { fundCache[st.code] = { at: Date.now(), rows: rows }; got++; }
        });
      })).then(next);
    }
    return next();
  }
  function p95(vals) {
    if (!vals || !vals.length) return 0;
    var a = vals.slice().map(function (v) { return Math.abs(Number(v) || 0); })
      .sort(function (x, y) { return x - y; });
    var v = a[Math.min(a.length - 1, Math.floor(a.length * 0.95))];
    return v > 0 ? v : 0;
  }
  /* \u53d1\u6563\u8272\u9636\uff1a\u4e2d\u70b9 0 \u843d\u4e2d\u6027\u6df1\u7070\uff0c\u51c0\u6d41\u5165\u6696\u7ea2(hue 6)\u3001\u51c0\u6d41\u51fa\u51b7\u7eff(hue 158)\u3002
     base=\u5f53\u524d\u89c6\u56fe |ratio| \u7684 P95\uff0c\u4e24\u4e2a\u89c6\u56fe\u5206\u522b\u8ba1\u7b97\uff0c\u4e0d\u6df7\u7528\u57fa\u51c6\u3002
     \u65b9\u5411\u4e0d\u53ea\u9760\u989c\u8272\uff1a\u6587\u672c\u4e2d\u52a0 \u25b2/\u25bc \u7b26\u53f7\u5197\u4f59\u7f16\u7801\uff08\u8272\u76f2\u53cb\u597d\uff09\u3002 */
  function flowColor(ratio, base) {
    var r = Number(ratio) || 0;
    if (!base) base = 0.02;
    var n = r / base;
    if (!isFinite(n)) n = 0;
    n = Math.max(-1, Math.min(1, n));
    var a = Math.abs(n);
    if (a < 0.06) return "rgba(40,52,72,0.72)";   // \u96f6\u503c\u9644\u8fd1\u2192\u4e2d\u6027\u6df1\u7070
    var step = a < 0.35 ? 0 : (a < 0.7 ? 1 : 2);   // \u4e09\u6863
    var hue = r > 0 ? 6 : 158;
    var sat = [44, 60, 76][step];
    var light = [70, 54, 40][step];
    return "hsla(" + hue + "," + sat + "%," + light + "%,0.92)";
  }
  function flowSym(ratio) {
    var r = Number(ratio) || 0;
    if (r > 0.0005) return "\u25b2";   // \u25b2 \u51c0\u6d41\u5165
    if (r < -0.0005) return "\u25bc"; // \u25bc \u51c0\u6d41\u51fa
    return "\u2014";
  }
  /* \u91d1\u989d\u683c\u5f0f\u5316\uff1a\u5143 \u2192 \u4e07/\u4ebf\uff0c\u5e26\u7b26\u53f7 */
  function fmtMoney(v) {
    var n = Number(v) || 0;
    var sign = n > 0 ? "+" : (n < 0 ? "-" : "");
    var a = Math.abs(n);
    if (a >= 1e8) return sign + fmt(a / 1e8, 2) + "\u4ebf";
    if (a >= 1e4) return sign + fmt(a / 1e4, 0) + "\u4e07";
    return sign + a.toFixed(0);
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
  var flowOn = false;                // 个股资金色开关：默认关，保持原有涨跌上色 / 点击看K线
  var fundCache = {};                // { code6: { at, rows:[{date,net,ratio,amount}] } } 新浪逐日主力资金
  var FUND_TTL = 10 * 60 * 1000;     // 资金数据内存缓存 10 分钟
  var fundLoading = false;           // 防止并发补拉重入
  var fundTeardown = null;           // 当前资金矩阵浮层的销毁函数（防止监听/定时器泄漏）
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
    elWrap.innerHTML =
      '<div class="vmh-title" style="grid-column:1/-1"><span>' +
      (focusBoard ? focusBoard.name + ' · 成分股' : '全部板块 · 头部成分股') +
      '<span class="vmh-src" style="margin-left:8px">' + (stockSrcNote || '数据加载中') + '</span></span>' +
      '<span style="display:flex;align-items:center;gap:8px;margin-left:auto">' +
      '<span class="vmh-fund-tag' + (flowOn ? ' on' : '') + '">' + (flowOn ? '资金色 开' : '资金色 关') + '</span>' +
      (focusBoard ? '<button class="vmh-back">← 返回全部板块</button>' : '') +
      '</span></div>' +
      stockHeatCache.map(function (g, gi) {
        return '<div class="vmh-group"' + (g.big ? ' style="grid-column:1/-1"' : "") + '><div class="vmh-title"><span>' + g.name +
          '</span><span>' + g.stocks.length + ' 只 · 点击看K线</span></div><div class="vmh-canvas' + (g.big ? " big" : "") + '" data-gi="' + gi + '"></div></div>';
      }).join("");
    var back = elWrap.querySelector(".vmh-back");
    if (back) back.onclick = boardCloseFn ? boardCloseFn : function () { focusBoard = null; refreshStockHeatmap(); };
    var fundTag = elWrap.querySelector(".vmh-fund-tag");
    if (fundTag) fundTag.onclick = function () {
      flowOn = !flowOn;
      if (flowOn) {
        var all = [];
        stockHeatCache.forEach(function (g) { g.stocks.forEach(function (s) { all.push(s); }); });
        renderStockHeatmap();                                   // 先渲染（无数据的格子显示中性色）
        ensureFundBatch(all).then(function (changed) { if (changed) renderStockHeatmap(); });
      } else {
        renderStockHeatmap();
      }
    };
    stockHeatCache.forEach(function (g, gi) {
      var cv = elWrap.querySelector('.vmh-canvas[data-gi="' + gi + '"]');
      if (!cv) return;
      var W = cv.clientWidth || 310, H = cv.clientHeight || 200;
      var items = g.stocks.filter(function (s) { return s.mv > 0; }).map(function (s) { return { code: s.code, name: s.name, pct: s.pct, mv: s.mv, v: s.mv }; });
      if (!items.length) items = g.stocks.map(function (s) { return { code: s.code, name: s.name, pct: s.pct, mv: s.mv, v: 1 }; });
      items.sort(function (a, b) { return b.v - a.v; });
      /* 资金色：截面 P95 基准（仅本 group 股票），与时序矩阵的个股自身基准分开 */
      var flowBase = 0;
      if (flowOn) {
        var ratios = items.map(function (it) {
          var f = fundCache[it.code];
          return (f && f.rows && f.rows.length) ? f.rows[0].ratio : 0;
        });
        flowBase = p95(ratios) || 0.02;
      }
      var rects = tmLayout(items, W, H);
      cv.innerHTML = rects.map(function (r) {
        var sz = (r.w > 84 && r.h > 48) ? "sz-l" : ((r.w > 42 && r.h > 26) ? "sz-m" : "sz-s");
        var nameFit = r.name.length * (sz === "sz-m" ? 12 : 10) < r.w - 6;
        var showVal = r.w > 20 && r.h > 16;
        var showName = showVal && nameFit;
        var f = fundCache[r.code];
        var hasF = !!(f && f.rows && f.rows.length);
        var frac = hasF ? f.rows[0].ratio : null;      // 最新交易日主力净占比
        var fnet = hasF ? f.rows[0].net : null;
        var useF = flowOn && hasF;
        var bg, valTxt, tipPlain, tipRich;
        if (useF) {
          bg = flowColor(frac, flowBase);
          var _sym = flowSym(frac);
          valTxt = _sym === "\u2014" ? "\u2014" : _sym + fmt(Math.abs(frac) * 100, 1) + '%';
          tipPlain = r.name + ' ' + r.code + '  主力净占比 ' + flowSym(frac) + fmt(frac * 100, 2) + '%  主力净额 ' + fmtMoney(fnet) + '  点击看资金时间矩阵';
          tipRich = '<b>' + r.name + '</b> <span style="color:var(--vmh-dim)">' + r.code + '</span>'
            + '<div>主力净占比 <b style="color:' + (frac > 0 ? 'var(--vmh-up)' : (frac < 0 ? 'var(--vmh-down)' : 'var(--vmh-dim)')) + '">' + flowSym(frac) + ' ' + fmt(frac * 100, 2) + '%</b></div>'
            + '<div>主力净额 <b style="color:' + (fnet > 0 ? 'var(--vmh-up)' : (fnet < 0 ? 'var(--vmh-down)' : 'var(--vmh-dim)')) + '">' + fmtMoney(fnet) + '</b></div>'
            + '<div>当日涨跌 <b style="color:' + (r.pct > 0 ? "var(--vmh-up)" : "var(--vmh-down)") + '">' + sign(r.pct) + fmt(r.pct) + '%</b></div>'
            + '<div>流通市值 ' + (r.mv / 1e8).toFixed(0) + '亿</div>'
            + '<div style="color:var(--vmh-dim);margin-top:3px">点击看资金时间矩阵</div>';
        } else if (flowOn && !hasF) {
          bg = "rgba(40,52,72,0.72)";
          valTxt = '…';   // 资金加载中
          tipPlain = r.name + ' ' + r.code + '  资金数据加载中…';
          tipRich = '<b>' + r.name + '</b> <span style="color:var(--vmh-dim)">' + r.code + '</span>'
            + '<div style="color:var(--vmh-dim)">资金数据加载中，稍后自动更新</div>';
        } else {
          bg = tmColor(r.pct);
          valTxt = sign(r.pct) + fmt(r.pct) + '%';
          tipPlain = r.name + ' ' + r.code + '  ' + sign(r.pct) + fmt(r.pct) + '%  流通市值:' + (r.mv / 1e8).toFixed(0) + '亿  点击看K线';
          tipRich = '<b>' + r.name + '</b> <span style="color:var(--vmh-dim)">' + r.code + '</span>'
            + '<div>当日涨跌 <b style="color:' + (r.pct > 0 ? "var(--vmh-up)" : "var(--vmh-down)") + '">' + sign(r.pct) + fmt(r.pct) + '%</b></div>'
            + '<div>流通市值 ' + (r.mv / 1e8).toFixed(0) + '亿</div>'
            + '<div style="color:var(--vmh-dim);margin-top:3px">点击看K线</div>';
        }
        var glow = (!flowOn && r.pct >= 9.8) ? ' glow-up' : '';     // 涨停发光（资金视角不用，用 ▲▼ 代替）
        return '<div class="vmh-box ' + sz + glow + '" style="left:' + (r.x / W * 100) + '%;top:' + (r.y / H * 100) + '%;width:' + (r.w / W * 100) +
          '%;height:' + (r.h / H * 100) + '%;background:' + bg + '" title="' + tipPlain + '" data-code="' + r.code + '" data-name="' + r.name + '" data-tip="' + tipRich.replace(/"/g, "&quot;") + '">' +
          (showName ? '<div class="tn">' + r.name + '</div>' : "") + (showVal ? '<div class="tp">' + valTxt + '</div>' : "") + '</div>';
      }).join("");
      Array.prototype.forEach.call(cv.querySelectorAll(".vmh-box"), function (el) {
        if (el.dataset.tip) bindTip(el, el.dataset.tip);
        el.onclick = function () {
          var code6 = String(el.dataset.code), name = el.dataset.name;
          if (flowOn) {
            var fd = fundCache[code6];
            if (fd && fd.rows && fd.rows.length) { renderFundModal(name, code6, fd.rows); return; }
            /* 暂无资金数据：现拉一次，拉到就弹矩阵，拉不到退回看K线 */
            fetchFundFlow(code6).then(function (rows) {
              if (rows && rows.length) { fundCache[code6] = { at: Date.now(), rows: rows }; renderFundModal(name, code6, rows); return; }
              if (typeof OPT.onPick === "function") { OPT.onPick(code6, name); return; }
              if (typeof window.openKline === "function") { window.openKline(toTCode(code6), name); }
            });
            return;
          }
          if (typeof OPT.onPick === "function") { OPT.onPick(code6, name); return; }
          if (typeof window.openKline === "function") { window.openKline(toTCode(code6), name); }
        };
      });
    });
  }

  /* ============================ \u8d44\u91d1\u65f6\u95f4\u77e9\u9635\uff08\u7b2c\u4e8c\u5c42\uff09 ============================
     \u7eb5\u8f74=\u4ea4\u6613\u65e5\uff08\u65b0\u2192\u65e7\uff09\uff0c\u6bcf\u683c\u989c\u8272=\u5f53\u65e5\u4e3b\u529b\u51c0\u5360\u6bd4\uff0c
     \u57fa\u51c6\u7528\u8be5\u80a1\u81ea\u8eab\u5386\u53f2 |ratio| \u7684 P95\uff08\u4e0e\u622a\u9762 treemap \u57fa\u51c6\u5206\u5f00\uff09\u3002
     \u4ea4\u4e92\uff1a\u6307\u6807\u533a\u62c9\u9009\u7d2f\u8ba1\u3001\u56de\u653e\u6bcf\u65e5\u63a8\u8fdb\u3001\u70b9\u77e9\u9635\u770bK\u7ebf\u3002 */
  function renderFundModal(name, code6, rows) {
    /* \u539f\u59cb\u6309\u65e5\u671f\u964d\u5e8f\uff08\u65b0\u2192\u65e7\uff09\uff0c\u53d6\u6700\u8fd1 30 \u4e2a\u4ea4\u6613\u65e5 */
    var days = rows.slice(0, 30);
    var base = p95(days.map(function (x) { return x.ratio; })) || 0.02;
    var total = days.reduce(function (s, x) { return s + x.net; }, 0);
    var upDays = days.filter(function (x) { return x.ratio > 0.0005; }).length;

    var cells = days.map(function (x, i) {
      var d = x.date || "";
      var md = d.length >= 10 ? d.slice(5) : d;                 // 2026-12-10 -> 12-10
      return '<div class="vmh-fcell" data-i="' + i + '" title="' + d +
        ' \u4e3b\u529b\u51c0\u989d ' + fmtMoney(x.net) +
        ' \u51c0\u5360\u6bd4 ' + flowSym(x.ratio) + ' ' + fmt(x.ratio * 100, 2) + '%"' +
        ' style="background:' + flowColor(x.ratio, base) + '">' +
        '<div class="d">' + md + '</div>' +
        '<div class="v">' + (flowSym(x.ratio) === "\u2014" ? "\u2014"
          : flowSym(x.ratio) + fmt(Math.abs(x.ratio) * 100, 1) + '%') + '</div></div>';
    }).join("");

    var html = '<div class="vmh-modal-card">' +
      '<div class="vmh-modal-head"><b>' + name + '</b>' +
      '<span style="color:var(--vmh-dim)">' + code6 + ' \u00b7 \u8fd1 ' + days.length + ' \u4e2a\u4ea4\u6613\u65e5\u4e3b\u529b\u8d44\u91d1</span>' +
      '<button class="vmh-modal-play">\u25b6 \u56de\u653e</button>' +
      '<button class="vmh-modal-k">\u770bK\u7ebf</button>' +
      '<button class="vmh-modal-x">\u5173\u95ed</button></div>' +
      '<div class="vmh-fmatrix">' + cells + '</div>' +
      '<div class="vmh-fsum" id="vmh-fsum">\u533a\u95f4\u7d2f\u8ba1\u4e3b\u529b\u51c0\u989d <b>' + fmtMoney(total) +
      '</b> \u00b7 \u51c0\u6d41\u5165 ' + upDays + '/' + days.length + ' \u65e5 \u00b7 \u62c9\u9009\u683c\u5b50\u770b\u533a\u95f4\u7d2f\u8ba1\u3001\u989c\u8272\u57fa\u51c6|P95|=' + fmt(base * 100, 2) + '%</div>' +
      '</div>';

    if (fundTeardown) { try { fundTeardown(); } catch (e) {} fundTeardown = null; }
    var old = document.getElementById("vmhFundModal");
    if (old && old.parentNode) old.parentNode.removeChild(old);
    var modal = document.createElement("div");
    modal.id = "vmhFundModal";
    modal.className = "vmh-modal";
    modal.innerHTML = html;
    document.body.appendChild(modal);

    var matrix = modal.querySelector(".vmh-fmatrix");
    var sumEl = modal.querySelector("#vmh-fsum");
    var selStart = -1;

    function showRange(a, b) {
      var lo = Math.min(a, b), hi = Math.max(a, b);
      var seg = days.slice(lo, hi + 1);
      var s = seg.reduce(function (acc, x) { return acc + x.net; }, 0);
      var u = seg.filter(function (x) { return x.ratio > 0.0005; }).length;
      sumEl.innerHTML = seg[0].date + ' \u2192 ' + seg[seg.length - 1].date +
        ' \u7d2f\u8ba1 <b>' + fmtMoney(s) + '</b> \u00b7 \u51c0\u6d41\u5165 ' + u + '/' + seg.length + ' \u65e5';
    }
    Array.prototype.forEach.call(matrix.querySelectorAll(".vmh-fcell"), function (el) {
      el.addEventListener("mousedown", function (e) {
        e.preventDefault(); selStart = parseInt(el.dataset.i, 10);
        Array.prototype.forEach.call(matrix.querySelectorAll(".vmh-fcell"), function (x) { x.classList.remove("sel"); });
        el.classList.add("sel"); showRange(selStart, selStart);
      });
      el.addEventListener("mouseenter", function () {
        if (selStart < 0) return;
        var i = parseInt(el.dataset.i, 10);
        Array.prototype.forEach.call(matrix.querySelectorAll(".vmh-fcell"), function (x, j) {
          var lo = Math.min(selStart, i), hi = Math.max(selStart, i);
          x.classList.toggle("sel", j >= lo && j <= hi);
        });
        showRange(selStart, i);
      });
    });
    var clearSel = function () { selStart = -1; };
    document.addEventListener("mouseup", clearSel);

    var playBtn = modal.querySelector(".vmh-modal-play");
    var playTimer = null;
    function destroyModal() {
      if (playTimer) { clearInterval(playTimer); playTimer = null; }
      document.removeEventListener("mouseup", clearSel);
      if (modal.parentNode) modal.parentNode.removeChild(modal);
      fundTeardown = null;
    }
    fundTeardown = destroyModal;
    playBtn.onclick = function () {
      if (playTimer) { clearInterval(playTimer); playTimer = null; playBtn.textContent = "\u25b6 \u56de\u653e"; return; }
      var cells2 = matrix.querySelectorAll(".vmh-fcell"), k = 0;
      playBtn.textContent = "\u23f8 \u6682\u505c";
      playTimer = setInterval(function () {
        Array.prototype.forEach.call(cells2, function (x) { x.style.outline = ""; });
        if (k >= cells2.length) {
          clearInterval(playTimer); playTimer = null; playBtn.textContent = "\u25b6 \u56de\u653e"; return;
        }
        cells2[k].style.outline = "2px solid #ffd35c";
        cells2[k].scrollIntoView && cells2[k].scrollIntoView({ block: "nearest", inline: "center" });
        showRange(k, k); k++;
      }, 260);
    };
    modal.querySelector(".vmh-modal-x").onclick = destroyModal;
    modal.querySelector(".vmh-modal-k").onclick = function () {
      destroyModal();
      if (typeof OPT.onPick === "function") { OPT.onPick(code6, name); return; }
      if (typeof window.openKline === "function") { window.openKline(toTCode(code6), name); }
    };
    modal.onclick = function (e) {
      if (e.target === modal) destroyModal();
    };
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

  /* ---------------------------- 对外 API ---------------------------- */
  var api = {
    mount: mount,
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
