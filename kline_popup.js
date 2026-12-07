/*!

 * kline_popup.js — 全站通用「点击看K线」弹窗（无外部依赖，纯手绘 SVG）

 *

 * 用法：在页面 </body> 前引入

 *   <script src="kline_popup.js?v=1" defer></script>

 *

 * 可选配置（必须在引入本脚本之前定义）：

 *   <script>window.KLINE_CONFIG = { rowSelectors:['#watchBody tr'], triggerSelectors:['#watchBody tr'] };</script>

 *

 *   可选 defaultOpts：本页所有弹窗调用的默认附加选项（显式传参优先），如 king 系 A 版全量副图：
 *   window.KLINE_CONFIG = { rowSelectors:[...], defaultOpts:{ tables:'all' } };

 *

 * 设计要点：

 *  1) 只认 6 位纯数字代码 → 美股（AAPL 之类）天然被排除，无需逐页判断；

 *  2) 数据四级兜底：kline_cache.json → 腾讯 newfqkline(JSONP) → 腾讯 proxy.finance(JSONP)；板块走 ai_analysis_board_kline.json → 东财

 *     → 东财 push2his(JSONP)。**跨域一律走 <script> JSONP**，不用 fetch：

 *     github.io 上腾讯老接口 fqkline 已被 WAF 拦（501 HTML，浏览器报 CORS）；

 *     push2his 在部分网络下 ERR_EMPTY_RESPONSE，所以只当最后兜底。

 *  3) 红涨绿跌（A股习惯）、MA5/MA10/MA20、成交量、十字光标悬浮读数；

 *  4) 支持 日K / 周K / 月K 切换，同一次会话内缓存结果。

 */

(function () {

  'use strict';

  if (window.__KLINE_POPUP_READY__) return;

  window.__KLINE_POPUP_READY__ = true;



  /* 本脚本自身所在目录（用于拼同目录资源，如 kline_indicator.js / kline_cache.json）。
   * 必须用它而不是相对路径：像 /k/ 这种子目录页面若用相对路径，会被解析到 /k/xxx 而 404。 */
  var SELF_BASE = (function () {
    try {
      var d = document.currentScript;
      if (!d || !d.src) {
        var ss = document.getElementsByTagName('script');
        for (var i = ss.length - 1; i >= 0; i--) {
          if (/kline_popup\.js/.test(ss[i].src || '')) { d = ss[i]; break; }
        }
      }
      if (d && d.src) return d.src.replace(/[?#].*$/, '').replace(/[^/]*$/, '');
    } catch (e) { }
    return '';
  })();



  /* ────────────────────────── 配置 ────────────────────────── */



  var CFG = Object.assign({

    // 「一行股票」的容器（点击后据此取代码/名称）

    rowSelectors: ['.picks-row', '.stock-item', 'tr[data-kline-code]', '[data-kline-row]', 'tr[data-kline-sym]'],

    // 行内「可以被点击」的元素；命中后才打开弹窗，避免误伤同页其它表格

    triggerSelectors: [

      'a.picks-link', '.picks-code',

      'a.stock-name', 'a.stock-code', '.stock-code',

      'a[href*="quote.eastmoney.com"]',

      'a[href*="finance.sina.com.cn/realstock"]',

      // 行业板块行 / 指数卡片 / 慢热板块标签等本身带 data-kline-sym 的元素（及其子元素）也可点

      '[data-kline-sym]', '[data-kline-sym] *'

    ],

    // 明确不处理的区域（美股面板等）

    excludeSelectors: [

      '#us-stock-list', '.us-stock-panel', '.us-stock-container',

      '.us-table-wrap', '.us-table', '.us-picks-header', '[data-no-kline]'

    ],

    bars: 120,         // 默认取最近多少个交易日（图表显示根数；下限 80）
    // 指标计算用的历史深度：ZIG/PEAKBARS/TROUGHBARS 是重绘函数，依赖完整历史，
    // 只用 60 根会在窗口左边缘产生假信号（与通达信不一致）。日线按此深度多取一些，
    // 计算后由 TDXIndicator.trim() 裁回 bars 根显示。
    historyBars: 420,

    // 日线是否强制跳过 kline_cache.json 直连远端实时（默认 false=缓存优先，保持全站行为不变）。
    // 用于「表格价格走实时行情、K线缓存却滞后一天」的页面（如 week.html）：置 true 后日线永远最新。
    forceRealtimeDay: false,

    hint: '点击查看K线'

  }, window.KLINE_CONFIG || {});



  var CACHE_URL = SELF_BASE + 'kline_cache.json';



  /* ────────────────────────── 样式 ────────────────────────── */



  var CSS = [

    '.kl-pop-overlay{display:none;position:fixed;inset:0;z-index:99999;background:rgba(3,6,14,.74);',

    '-webkit-backdrop-filter:blur(3px);backdrop-filter:blur(3px);align-items:center;justify-content:center;padding:14px}',

    '.kl-pop-overlay.show{display:flex}',

    '.kl-pop{background:linear-gradient(165deg,#141b30 0%,#0b1020 100%);border:1px solid #27314f;border-radius:14px;',

    'width:100%;max-width:660px;max-height:90vh;overflow-y:auto;color:#e6e9f2;box-shadow:0 26px 64px rgba(0,0,0,.62);',

    'animation:klIn .16s ease-out}',

    '@keyframes klIn{from{transform:translateY(12px) scale(.985);opacity:0}to{transform:none;opacity:1}}',

    /* 全屏：整块面板撑满视口（弹窗与 /k 内联面板共用） */
    '.kl-pop.kl-fs{max-width:none;max-height:none;width:100vw;height:100vh;border-radius:0;border-left:none;border-right:none}',
    '.kl-pop-overlay.kl-fs{padding:0;align-items:stretch;justify-content:stretch;-webkit-backdrop-filter:none;backdrop-filter:none}',
    '.kl-pop.kl-fs .kl-chart{margin:12px 16px 0}',
    '.kl-pop.kl-fs .kl-sub,.kl-pop.kl-fs .kl-tblbox{margin-left:16px;margin-right:16px}',
    '[data-kl-panel].kl-fs{position:fixed !important;inset:0 !important;z-index:99998 !important;background:#0a0f1d !important;padding:14px 16px !important;margin:0 !important;overflow:auto !important;border-radius:0 !important;max-width:none !important;max-height:none !important;width:auto !important;height:auto !important;border:none !important}',
    '.kl-fsbtn{margin-left:8px;background:#232b49;border:none;color:#cfd6ea;border-radius:8px;min-width:28px;height:28px;padding:0 8px;cursor:pointer;font-size:13px;line-height:1}',

    '.kl-head{display:flex;align-items:baseline;gap:9px;flex-wrap:wrap;padding:15px 18px 11px;border-bottom:1px solid #232c47}',

    '.kl-head h3{margin:0;font-size:1.16em;color:#ffb74d;font-weight:700}',

    '.kl-head .kl-code{font-family:ui-monospace,Consolas,monospace;font-size:.86em;color:#7b85a8}',

    '.kl-head .kl-live{font-size:.72em;padding:1px 7px;border-radius:6px;background:#123024;color:#4ade80}',

    // 「融」= 融资融券标的徽章（弹窗头部 kl-head 与内联面板 kl-embed-title 共用）
    '.kl-margin{font-size:11px;padding:1px 6px;border-radius:5px;background:#a8551f;color:#ffd54f;font-weight:700;letter-spacing:.08em;line-height:1.6;cursor:help;white-space:nowrap}',

    '.kl-close{margin-left:auto;background:#232b49;border:none;color:#cfd6ea;border-radius:8px;width:28px;height:28px;',

    'cursor:pointer;font-size:15px;line-height:1}',

    '.kl-close:hover{background:#2e3860}',

    '.kl-stats{display:flex;flex-wrap:wrap;gap:6px;padding:11px 18px 0}',

    '.kl-stat{background:#111829;border:1px solid #222b45;border-radius:8px;padding:5px 10px;min-width:74px}',

    '.kl-stat b{display:block;font-size:.95em;font-weight:700;font-variant-numeric:tabular-nums}',

    '.kl-stat span{font-size:.68em;color:#7b85a8}',

    '.kl-tabs{display:flex;gap:6px;padding:12px 18px 0}',

    '.kl-tab{background:#151d33;border:1px solid #27314f;color:#8f9ab8;border-radius:7px;padding:4px 13px;',

    'font-size:.79em;cursor:pointer}',

    '.kl-tab.on{background:#25325c;border-color:#3d5490;color:#dbe6ff}',

    '.kl-chart{position:relative;margin:10px 12px 0;background:#0a0f1d;border:1px solid #1e2740;border-radius:10px;',

    'padding:4px 2px 1px}',

    '.kl-chart svg{width:100%;height:auto;display:block}',

    '.kl-tip{position:absolute;display:none;pointer-events:none;background:rgba(9,14,28,.96);border:1px solid #33405f;',

    'border-radius:8px;padding:7px 10px;font-size:.73em;line-height:1.65;white-space:nowrap;z-index:3;',

    'box-shadow:0 8px 22px rgba(0,0,0,.5);font-variant-numeric:tabular-nums}',

    '.kl-tip i{font-style:normal;color:#7b85a8;display:inline-block;min-width:26px}',

    '.kl-legend{display:flex;flex-wrap:wrap;gap:12px;padding:6px 18px 0;font-size:.73em;color:#8b95b5}',

    '.kl-legend em{font-style:normal;display:inline-flex;align-items:center;gap:5px}',

    '.kl-legend i{width:14px;height:2px;border-radius:2px;display:inline-block}',

    '.kl-note{padding:9px 18px 0;font-size:.72em;color:#6b7494;line-height:1.6}',

    '.kl-foot{display:flex;align-items:center;gap:10px;padding:13px 18px 16px;border-top:1px solid #232c47;margin-top:13px}',

    '.kl-btn{background:#1a3a5e;color:#7fd3ff;text-decoration:none;border:none;border-radius:8px;padding:7px 15px;',

    'font-size:.83em;cursor:pointer}',

    '.kl-btn.ghost{background:#232b49;color:#cfd6ea}',

    '.kl-btn:hover{filter:brightness(1.15)}',

    '.kl-warn{margin-left:auto;text-align:right;font-size:.71em;color:#6b7494;line-height:1.5}',

    '.kl-loading,.kl-err{padding:52px 20px;text-align:center;color:#7b85a8;font-size:.88em}',

    '.kl-err .kl-errsub{margin-top:7px;font-size:.82em;color:#5f6a8c}',

    '.kl-spin{width:22px;height:22px;margin:0 auto 12px;border:2px solid #2a3358;border-top-color:#7fd3ff;',

    'border-radius:50%;animation:klSpin .8s linear infinite}',

    '@keyframes klSpin{to{transform:rotate(360deg)}}',

    /* 可点击提示 */

    'a.picks-link,a.stock-name,a.stock-code,.picks-code{cursor:pointer}',

    'a.picks-link:hover{filter:brightness(1.4)}',

    '.picks-code:hover,a.stock-name:hover,a.stock-code:hover{color:#ffb74d !important}',

    '.kl-clickable{cursor:pointer}',

    '.kl-clickable:hover{background:rgba(90,130,230,.09)}',

    'tr.kl-clickable:hover td{background:rgba(90,130,230,.09)}',

    '.kl-sub{margin:10px 12px 0;background:#0a0f1d;border:1px solid #1e2740;border-radius:10px;padding:4px 2px 1px}',
    '.kl-sub svg{width:100%;height:auto;display:block}',
    '.kl-sub-label{font-size:.72em;color:#7b85a8;padding:6px 10px 0}',
    '.kl-embed-title{display:flex;align-items:center;gap:8px;font-size:.9em;color:#dfe6ff;padding:2px 2px 6px}',
    '.kl-embed-title b{color:#ffb74d;font-weight:700;font-size:1.12em;letter-spacing:.02em}',
    '.kl-embed-title .kl-margin{color:#ffd54f}',
    '.kl-embed-title span{color:#5f6b8f;font-family:ui-monospace,Consolas,monospace;font-size:.92em}',
    '.kl-embed-title em{font-style:normal;font-size:.8em;color:#8A93B0;border:1px solid #24304d;border-radius:4px;padding:1px 6px}',
    '@media(max-width:560px){.kl-stat{min-width:62px;padding:4px 8px}.kl-tip{font-size:.68em}}',

    /* A/B 通用：表格标签页（1/2/3），纯 CSS 单选切换，随周期重渲染自动复位到 1 */
    '.kl-tbltabs-wrap{margin:6px 12px 0}',
    '.kl-tbltabs-wrap>input{position:absolute;width:0;height:0;opacity:0;pointer-events:none}',
    '.kl-tbltabs-wrap>label{cursor:pointer;display:inline-block;background:#151d33;border:1px solid #27314f;color:#8f9ab8;padding:5px 18px;font-size:.8em;border-radius:7px 7px 0 0;margin-right:4px;user-select:none}',
    '.kl-tbltabs-wrap>input:checked+label{background:#25325c;border-color:#3d5490;color:#dbe6ff}',
    '.kl-tblpanel{display:none}',
    '.kl-tbltabs-wrap>input:nth-of-type(1):checked~.kl-tblpanel[data-tab="1"]{display:block}',
    '.kl-tbltabs-wrap>input:nth-of-type(2):checked~.kl-tblpanel[data-tab="2"]{display:block}',
    '.kl-tbltabs-wrap>input:nth-of-type(3):checked~.kl-tblpanel[data-tab="3"]{display:block}',
    '.kl-tbltabs-wrap>input:nth-of-type(4):checked~.kl-tblpanel[data-tab="4"]{display:block}',
    '.kl-tbltabs-wrap>input:nth-of-type(5):checked~.kl-tblpanel[data-tab="5"]{display:block}',
    '.kl-tbltabs-wrap>input:nth-of-type(6):checked~.kl-tblpanel[data-tab="6"]{display:block}',
    '.kl-box-ov{display:block}',
    /* A 弹窗：AI 通道开关 + 板块反向下钻（2026-11-28 新增，仅 A 内联面板使用） */
    '[data-chan-btn].on{background:#16304f;color:#7fd3ff}',
    '.kl-board-chip{margin-left:8px;background:#232b49;border:1px solid #33405f;color:#7fd3ff;border-radius:8px;height:26px;padding:0 10px;cursor:pointer;font-size:.78em;font-family:inherit;white-space:nowrap;max-width:180px;overflow:hidden;text-overflow:ellipsis}',
    '.kl-board-chip:hover{filter:brightness(1.2)}',
    '.kl-board-heat{margin:8px 12px 0;background:#0a0f1d;border:1px solid #1e2740;border-radius:10px;padding:8px 12px;font-size:.78em;color:#8f9ab8;line-height:2}',
    '.kl-heat-row{margin:1px 0}',
    '.kl-heat-lab{color:#5f6b8f;margin-right:4px;font-size:.94em}',
    '.kl-heat-chip{display:inline-block;background:#101a2e;border:1px solid #22304f;border-radius:999px;padding:1px 9px;margin:2px 5px 2px 0;cursor:pointer;color:#cfd9f2;white-space:nowrap;font-family:ui-monospace,Consolas,"Microsoft YaHei",monospace;font-size:.94em}',
    '.kl-heat-chip:hover{border-color:#3d5490;color:#e6efff}',
    '.kl-heat-chip.up{color:#ff5252}',
    '.kl-heat-chip.dn{color:#00e676}',
    '.kl-heat-chip.cur{border-color:#ffb74d;color:#ffb74d}',
    '.kl-heat-chip.on{background:#16273f;border-color:#2d4a7a;color:#bcd6ff}',
    '.kl-heat-chip .kb{color:#7fd3ff;margin-left:5px;font-weight:700}'
  ].join('');



  function injectStyle() {

    if (document.getElementById('kl-pop-style')) return;

    var st = document.createElement('style');

    st.id = 'kl-pop-style';

    st.textContent = CSS;

    (document.head || document.documentElement).appendChild(st);

  }



  /* ────────────────────────── 工具 ────────────────────────── */



  function hex6(v) { return String(v == null ? '' : v).toUpperCase(); }



  // 6 位纯数字 = A股/北交所；美股代码、指数等一律不处理

  function isAShare(code) { return /^\d{6}$/.test(code); }

  // 完整符号（如 sh000300 / sz399006）：用于指数、ETF 等前缀与个股不同的品种

  function isSym(code) { return /^(sh|sz|bj)\d{6}$/.test(code) || /^bk\d{4,6}$/i.test(code); }

  // 把代码拆成 {交易所前缀, 6位代码}：同时支持纯6位与完整符号

  function splitSym(code) {

    var m = /^(sh|sz|bj)(\d{6})$/.exec(code);

    if (m) return { ex: m[1], num: m[2] };

    return { ex: (/^(4|8|92)/.test(code) ? 'bj' : (code.charAt(0) === '6' ? 'sh' : 'sz')), num: code };

  }



  // 交易所前缀（腾讯用）

  function txPrefix(code) { return splitSym(code).ex; }

  // 东方财富 secid

  function emSecid(code) {

    var bk = /^bk(\d{4,6})$/i.exec(code);



    if (bk) return '90.BK' + bk[1];



    var s = splitSym(code);

    if (s.ex === 'bj') return '0.' + s.num;

    return (s.ex === 'sh' ? '1.' : '0.') + s.num;

  }

  function emUrl(code) {

    var bk = /^bk(\d{4,6})$/i.exec(code);



    // 板块用东财 unify 行情页（如 90.BK1277），旧的 /bk/BKxxxx.html 会 404
    if (bk) return 'https://quote.eastmoney.com/unify/cr/90.BK' + bk[1];



    var s = splitSym(code);

    if (s.ex === 'bj') return 'https://quote.eastmoney.com/bj/' + s.num + '.html';

    return 'https://quote.eastmoney.com/' + s.ex + s.num + '.html';

  }

  function num(v) { var n = parseFloat(v); return isFinite(n) ? n : 0; }

  function cls(v) { return v > 0 ? 'kl-up' : (v < 0 ? 'kl-down' : ''); }

  function pct(v, nd) {

    if (!isFinite(v)) return '—';

    return (v > 0 ? '+' : '') + v.toFixed(nd == null ? 2 : nd) + '%';

  }



  /* ── 换手率支持 ──
   * 流通股本来自腾讯行情 qt.gtimg.cn（<script> 方式绕 CORS，返回值挂到全局 v_<sym>）：
   *   parts[3]=现价  parts[6]=当日成交量  parts[38]=当日换手率%  parts[44]=流通市值(亿)
   * 流通股本(股) = 流通市值 * 1e8 / 现价。
   * K线量的单位随数据源不同（腾讯=股，东财兜底=手），用官方换手率 × 当日K线量自校准 factor(1或100)，
   * 换手率%(某日) = 该日K线量 * factor / 流通股本 * 100。
   */
  var toCache = {};   // code -> {shares:流通股本(股), factor:量单位系数, to:当日换手率%}

  function parseQtQuote(raw) {
    try {
      var p = String(raw).split('~');
      var price = parseFloat(p[3]);
      var mcap = parseFloat(p[44]);
      if (!(price > 0) || !(mcap > 0)) return null;
      return {
        shares: mcap * 1e8 / price,
        factor: 1,
        to: parseFloat(p[38]) || 0,
        qv: parseFloat(p[6]) || 0
      };
    } catch (e) { return null; }
  }

  function getTurnoverInfo(code) {
    code = hex6(code);
    if (!isAShare(code)) return Promise.resolve(null);   // 指数/ETF符号/美股不取
    if (toCache[code] !== undefined) return Promise.resolve(toCache[code]);
    // 单次 JSONP：成功 resolve({shares,factor,to,qv})，失败/超时 resolve(null)
    function fetchOnce() {
      return new Promise(function (resolve) {
        var sym = txPrefix(code) + splitSym(code).num;
        var g = 'v_' + sym;
        var sc = document.createElement('script');
        var done = false;
        var timer = setTimeout(function () { fin(null); }, 6000);
        function fin(val) {
          if (done) return;
          done = true;
          clearTimeout(timer);
          if (sc.parentNode) sc.parentNode.removeChild(sc);
          try { delete window[g]; } catch (e) { window[g] = undefined; }
          resolve(val || null);
        }
        sc.onload = function () {
          var raw = null;
          try { raw = window[g]; } catch (e) { }
          fin(raw ? parseQtQuote(raw) : null);
        };
        sc.onerror = function () { fin(null); };
        sc.src = 'https://qt.gtimg.cn/q=' + sym + '&r=' + Math.random();
        document.head.appendChild(sc);
      });
    }
    // 失败(null)不缓存、自动重试 2 次（间隔 2.5s）：qt.gtimg 偶发超时不该让整个会话丢换手黄线
    function attempt(left) {
      return fetchOnce().then(function (v) {
        if (v) { toCache[code] = v; return v; }
        if (left <= 0) return null;
        return new Promise(function (res) { setTimeout(function () { res(attempt(left - 1)); }, 2500); });
      });
    }
    return attempt(2);
  }

  /* ───────── 基本面 / 行业数据（AI 简评的「业绩」「行业景气」两段）─────────
   * 东财接口无 CORS 头，一律走 JSONP（fetch 会被拦）：
   *   ① push2 stock/get   → 名称 / 所属行业 / PE(动) / PB / 换手 / 涨跌幅 / 振幅 / ROE / 主力净流入
   *   ② datacenter F10    → 最新报告期 营收同比 / 净利同比 / ROE / 毛利率 / EPS
   *   ③ searchapi suggest → 行业名 → 行业板块 BK 代码
   *   ④ push2 ulist.np    → 行业板块当日涨跌幅 + 主力净流入
   * 结果挂到 ind.fund，供引擎 aiBrief() 使用。任一环缺失都自动降级，不影响技术面段
   * （技术面完全由本地 K 线算出）。成功才缓存；失败不缓存，下次查看会重试。
   */
  var fundCache = {};

  function jsonp(url, cbName, timeoutMs) {
    return new Promise(function (resolve) {
      var cb = 'klj' + Math.floor(Math.random() * 1e9);
      var sc = document.createElement('script');
      var done = false;
      var timer = setTimeout(function () { fin(null); }, timeoutMs || 8000);
      function fin(v) {
        if (done) return;
        done = true;
        clearTimeout(timer);
        if (sc.parentNode) sc.parentNode.removeChild(sc);
        try { delete window[cb]; } catch (e) { window[cb] = undefined; }
        resolve(v);
      }
      window[cb] = function (d) { fin(d); };
      sc.onerror = function () { fin(null); };
      sc.src = url + (url.indexOf('?') >= 0 ? '&' : '?') + cbName + '=' + cb;
      document.head.appendChild(sc);
    });
  }

  function num2(v) { var x = parseFloat(v); return isFinite(x) ? x : null; }

  /* ───────── 融资融券标的（「融」徽章）─────────
   * 数据源：东财 RPTA_WEB_RZRQ_GGMX —— 逐日逐股两融明细（覆盖沪深主板/创业板/科创板/ETF）。
   * 判定：该股最新一条两融记录的日期在近 20 天内 → 当前为两融标的。
   *   · 调出两融的股票不再披露当日明细，最新日期会停在调出日 → 自动过期
   *   · 20 天窗口覆盖春节/国庆长假（最长连续休市约 11 天）
   * 结果内存缓存；查询失败不缓存（下次重试）且静默不显示徽章，绝不阻塞 K 线渲染。
   */
  var marginCache = {};

  function marginCode6(code) {
    var raw = String(code == null ? '' : code).trim().toLowerCase();
    var n = raw.replace(/^(sh|sz|bj)/, '');
    if (!/^\d{6}$/.test(n)) return null;          // 板块 / 美股 / 期货 / 外汇 → 不标
    if (/^sh(000|999)/.test(raw)) return null;    // 上证指数类，与深市个股同号
    return n;
  }

  function getMarginFlag(code) {
    var n = marginCode6(code);
    if (!n) return Promise.resolve(false);
    if (marginCache[n] !== undefined) return Promise.resolve(marginCache[n]);
    return new Promise(function (resolve) {
      jsonp('https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPTA_WEB_RZRQ_GGMX' +
        '&columns=DATE,SCODE&filter=(SCODE%3D%22' + n + '%22)&pageSize=1' +
        '&sortColumns=DATE&sortTypes=-1', 'callback', 8000).then(function (r) {
          var row = r && r.result && r.result.data && r.result.data[0];
          var ok = false;
          if (row && row.DATE) {
            var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(row.DATE));
            if (m) ok = (Date.now() - Date.UTC(+m[1], +m[2] - 1, +m[3])) <= 20 * 86400000;
          }
          marginCache[n] = ok;
          resolve(ok);
        }).catch(function () { resolve(false); });   // 失败不缓存，下次重试
    });
  }

  /* 点亮当前 DOM 内所有未处理的「融」占位（弹窗头部 / 内联面板标题都预置了 data-margin-code） */
  function applyMarginBadges(scope) {
    var root = scope || document;
    var els = root.querySelectorAll('[data-margin-code]');
    for (var i = 0; i < els.length; i++) {
      var el = els[i];
      if (el.getAttribute('data-margin-done')) continue;
      el.setAttribute('data-margin-done', '1');
      (function (node) {
        getMarginFlag(node.getAttribute('data-margin-code')).then(function (isM) {
          if (!node.isConnected) return;
          if (isM) { node.hidden = false; }
          else if (node.parentNode) { node.parentNode.removeChild(node); }
        });
      })(el);
    }
  }

  /* 归一化到 6 位 A 股代码：A 页传的是 sh600111 这类全符号（splitSym 只认小写前缀，
   * 故此处不能用会大写的 hex6），指数/ETF/板块一律返回 null */
  function normAShare(code) {
    var raw = String(code == null ? '' : code).trim().toLowerCase();
    var s = splitSym(raw);
    if (!(s && s.num && /^\d{6}$/.test(s.num))) return null;
    // 显式 sh000xxx / sh999xxx = 上证指数类，不是个股（避免误取同号个股的财报）
    if (/^sh(000|999)/.test(raw)) return null;
    return s.num;
  }

  /* 东财 push2 多域名轮询：单域名在部分网络/插件环境下会被阻断（K 线取数同款兜底策略） */
  var EM_PUSH_HOSTS = ['push2.eastmoney.com', '82.push2.eastmoney.com', 'push2delay.eastmoney.com'];
  function push2Any(pathQuery, timeoutMs) {
    var i = 0;
    function next() {
      if (i >= EM_PUSH_HOSTS.length) return Promise.resolve(null);
      var host = EM_PUSH_HOSTS[i++];
      return jsonp('https://' + host + pathQuery, 'cb', timeoutMs || 6000).then(function (r) {
        return (r && r.data) ? r : next();
      });
    }
    return next();
  }

  function getFundInfo(code) {
    var a6 = normAShare(code);
    if (!a6) return Promise.resolve(null);
    code = a6;
    if (fundCache[code] !== undefined) return Promise.resolve(fundCache[code]);
    var secid = emSecid(code);
    var suf = splitSym(code).ex === 'sh' ? 'SH' : (splitSym(code).ex === 'bj' ? 'BJ' : 'SZ');
    var out = { code: code };

    // ① 公司资料（datacenter 域名稳定）：行业名取东财行业链第二段，如「有色金属-小金属-稀土」→ 小金属
    var p0 = jsonp('https://datacenter.eastmoney.com/securities/api/data/v1/get?reportName=RPT_F10_BASIC_ORGINFO' +
      '&columns=SECUCODE,SECURITY_NAME_ABBR,EM2016,BOARD_NAME_LEVEL,INDUSTRYCSRC1,LISTING_DATE' +
      '&filter=(SECUCODE%3D%22' + code + '.' + suf + '%22)&pageSize=1', 'callback', 9000).then(function (r) {
        var row = r && r.result && r.result.data && r.result.data[0];
        if (!row) return;
        if (row.SECURITY_NAME_ABBR) out.name = row.SECURITY_NAME_ABBR;
        var chain = String(row.BOARD_NAME_LEVEL || row.EM2016 || '');
        var seg = chain.split('-');
        if (chain) out.industryChain = chain;
        out.industry = (seg.length > 1 ? seg[1] : seg[0]) || null;
        out.industryTop = seg[0] || null;
        out.csrc = row.INDUSTRYCSRC1 || null;
        out.listed = row.LISTING_DATE ? String(row.LISTING_DATE).slice(0, 10) : null;
      });

    // ② 个股快照（估值 + 资金；push2 域名在部分网络偶发不通，失败即降级）
    var p1 = push2Any('/api/qt/stock/get?secid=' + secid +
      '&fields=f57,f58,f127,f162,f167,f168,f170,f171,f173,f116,f140', 6000).then(function (r) {
        var d = r && r.data;
        if (!d) return;
        if (d.f58) out.name = out.name || d.f58;
        if (!out.industry) out.industry = d.f127 || null;   // ① 已给行业链时以①为准
        var pe = num2(d.f162), pb = num2(d.f167), to = num2(d.f168), chg = num2(d.f170), amp = num2(d.f171);
        out.pe = pe != null ? pe / 100 : null;      // 东财未带 fltt=2 时价格类字段放大 100 倍
        out.pb = pb != null ? pb / 100 : null;
        out.turnover = to != null ? to / 100 : null;
        out.chg = chg != null ? chg / 100 : null;
        out.amp = amp != null ? amp / 100 : null;
        out.roe = num2(d.f173);                     // ROE 原值（不缩放）
        var mc = num2(d.f116); out.mcap = mc != null ? mc / 1e8 : null;
        out.mainIn = num2(d.f140);                  // 主力净流入（元）
      });

    // ③ F10 主要财务指标（最新报告期）
    var p2 = jsonp('https://datacenter.eastmoney.com/securities/api/data/v1/get?reportName=RPT_F10_FINANCE_MAINFINADATA' +
      '&columns=SECUCODE,REPORT_DATE,TOTALOPERATEREVE,PARENTNETPROFIT,TOTALOPERATEREVETZ,PARENTNETPROFITTZ,ROEJQ,XSMLL,EPSJB' +
      '&filter=(SECUCODE%3D%22' + code + '.' + suf + '%22)&pageSize=1&sortColumns=REPORT_DATE&sortTypes=-1',
      'callback', 9000).then(function (r) {
        var row = r && r.result && r.result.data && r.result.data[0];
        if (!row) return;
        out.revTZ = num2(row.TOTALOPERATEREVETZ);
        out.profitTZ = num2(row.PARENTNETPROFITTZ);
        var roeQ = num2(row.ROEJQ);
        if (roeQ != null) out.roe = roeQ;
        out.grossMargin = num2(row.XSMLL);
        out.eps = num2(row.EPSJB);
        out.rev = num2(row.TOTALOPERATEREVE);
        var dt = String(row.REPORT_DATE || '').slice(0, 10), mm = dt.slice(5, 7), yy = dt.slice(0, 4);
        var lbl = mm === '03' ? '一季报' : (mm === '06' ? '中报' : (mm === '09' ? '三季报' : (mm === '12' ? '年报' : '')));
        if (yy) out.reportDate = yy + (lbl || ('-' + mm));
      });

    // ④ 行业名 → 板块代码 → ⑤ 板块行情（涨跌幅 + 主力净流入；ulist 不通时用板块日K 兜底算涨跌幅）
    function findBK(name) {
      if (!name) return Promise.resolve(null);
      return jsonp('https://searchapi.eastmoney.com/api/suggest/get?input=' + encodeURIComponent(name) +
        '&type=14&count=8&token=D43BF722C8E33BDC906FB84D85E326E8', 'cb', 7000).then(function (r) {
          var arr = r && r.QuotationCodeTable && r.QuotationCodeTable.Data;
          if (!arr || !arr.length) return null;
          for (var i = 0; i < arr.length; i++) if (arr[i].Classify === 'BK' && arr[i].Name === name) return arr[i].Code;
          for (var j = 0; j < arr.length; j++) if (arr[j].Classify === 'BK' && String(arr[j].SecurityType) === '9') return arr[j].Code;
          return null;
        });
    }
    var p3 = Promise.all([p0, p1]).then(function () {
      if (!out.industry) return null;
      return findBK(out.industry).then(function (bk) {
        // 二级行业名（如「白酒Ⅱ」）查不到板块时，退回一级（如「食品饮料」）
        if (bk || !out.industryTop || out.industryTop === out.industry) return bk;
        return findBK(out.industryTop);
      });
    }).then(function (bk) {
      if (!bk) return null;
      out.boardCode = bk;
      return push2Any('/api/qt/ulist.np/get?secids=90.' + bk + '&fields=f2,f3,f12,f14,f62', 6000).then(function (r) {
        var d = r && r.data && r.data.diff && r.data.diff[0];
        if (!d) return null;
        out.boardCode = d.f12 || bk;
        out.boardName = d.f14 || null;
        var c = num2(d.f3); out.boardChg = c != null ? c / 100 : null;
        out.boardMain = num2(d.f62);
      }).then(function () {
        if (out.boardChg != null) return null;
        return jsonp('https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=90.' + bk +
          '&fields1=f1&fields2=f51,f53&klt=101&fqt=0&end=20500101&lmt=2', 'cb', 7000).then(function (r) {
            var ks = r && r.data && r.data.klines;
            if (!ks || ks.length < 2) return null;
            var a0 = num2(String(ks[0]).split(',')[1]), b0 = num2(String(ks[1]).split(',')[1]);
            if (a0 && b0) out.boardChg = (b0 / a0 - 1) * 100;
          });
      });
    });

    return Promise.all([p0, p1, p2, p3]).then(function () {
      var ok = !!(out.industry || out.pe != null || out.revTZ != null || out.profitTZ != null || out.roe != null);
      if (!ok) return null;
      out.ts = Date.now();
      fundCache[code] = out;
      return out;
    }).catch(function () { return null; });
  }

  /* 卡片局部刷新：基本面到位后只换 .kl-ai-card，不动 K 线/副图 */
  function patchAiCard(scope, ind) {
    if (!window.TDXIndicator || typeof window.TDXIndicator.aiBrief !== 'function') return;
    var list = (scope || document).querySelectorAll('.kl-ai-card');
    if (!list.length) return;
    var tmp = document.createElement('div');
    tmp.innerHTML = window.TDXIndicator.aiBrief(ind);
    var fresh = tmp.firstChild;
    if (!fresh) return;
    for (var i = 0; i < list.length; i++) if (list[i].parentNode) list[i].parentNode.replaceChild(fresh.cloneNode(true), list[i]);
  }

  /* 渲染时先给「拉取中」占位，异步到位后局部替换；失败则回落到「未取到」文案 */
  function fundPlaceholder(code) {
    var a6 = normAShare(code);
    var c = a6 ? fundCache[a6] : null;
    return c || { pending: true };
  }

  function loadFundFor(scope, code, ind, onFund) {
    if (!window.TDXIndicator || typeof window.TDXIndicator.aiBrief !== 'function') return;
    if (!normAShare(code)) return;
    getFundInfo(code).then(function (fu) {
      ind.fund = fu;
      patchAiCard(scope, ind);
      /* A 面板板块反向下钻兜底：fund 链解析出行业板块代码后通知调用方
       * （board_members.json 未收录该股时用它出热力；B 弹窗不传 onFund，行为不变） */
      if (typeof onFund === 'function') { try { onFund(fu); } catch (e) { } }
    });
  }

  // 用官方换手率校准 K 线量单位（股=1 / 手=100）；对比基准差异悬殊(100倍)，日内错位不影响判定
  function calibFactor(info, lastVol) {
    if (!info || !info.shares || !(info.to > 0) || !(lastVol > 0)) return;
    var r1 = Math.abs(lastVol / info.shares * 100 - info.to);
    var r100 = Math.abs(lastVol * 100 / info.shares * 100 - info.to);
    info.factor = r100 < r1 ? 100 : 1;
  }

  function toPctStr(v, info) {
    if (!info || !info.shares || !(v > 0)) return null;
    return (v * (info.factor || 1) / info.shares * 100).toFixed(2) + '%';
  }

  // 量展示：单位跟随校准结果（腾讯各品种量单位不统一：多为手，科创板等返回股）
  function volStr(v, info) {
    var unit = (info && info.factor === 1) ? '股' : '手';
    return v > 99999 ? (v / 10000).toFixed(1) + '万' + unit : v.toFixed(0) + unit;
  }



  /* ────────────────────────── 数据层 ────────────────────────── */



  var memCache = {};     // code -> {name, kline:[[d,o,c,l,h,v],...]} (kline_cache 格式)

  var cacheJson = null;  // kline_cache.json 整体

  var cachePromise = null;



  function loadCacheJson() {

    if (cachePromise) return cachePromise;

    cachePromise = fetch(CACHE_URL + '?t=' + Date.now())

      .then(function (r) { return r.ok ? r.json() : null; })

      .then(function (j) { cacheJson = (j && j.stocks) ? j.stocks : null; return cacheJson; })

      .catch(function () { return null; });

    return cachePromise;

  }



  // kline_cache.json 行格式：[date, open, close, low, high, volume]

  function fromCache(code) {

    var rec = cacheJson && cacheJson[code];

    if (!rec || !rec.kline || rec.kline.length < 2) return null;

    return {

      name: rec.name || '',

      bars: rec.kline.map(function (a) {

        return { d: String(a[0]), o: num(a[1]), c: num(a[2]), l: num(a[3]), h: num(a[4]), v: num(a[5]) };

      })

    };

  }



  // ── 腾讯K线：**必须走 JSONP**（<script> 不受 CORS 约束）

  //    URL: newfqkline/get?_var=NAME&param=<sym>,<per>,,,<n>,qfq

  //    返回 NAME = {data:{"sh600000":{qfqday|qfqweek|qfqmonth:[d,o,c,h,l,v,...], qt:{"sh600000":[..,名称,..]}}}}

  //    ⚠ 老接口 appstock/app/fqkline/get 已被腾讯 WAF 拦截：返回 501 HTML，

  //      浏览器侧表现为 "No 'Access-Control-Allow-Origin'" —— 不要再用 fetch 调它。

  var JSONP_SEQ = 0;



  function jsonpVar(url, timeoutMs) {

    return new Promise(function (resolve) {

      var cb = 'klq' + (++JSONP_SEQ) + '_' + Math.floor(Math.random() * 1e6);

      var sc = document.createElement('script');

      var done = false;

      var timer = setTimeout(function () { finish(null); }, timeoutMs || 9000);

      function finish(val) {

        if (done) return;

        done = true;

        clearTimeout(timer);

        try { delete window[cb]; } catch (e) { window[cb] = undefined; }

        if (sc.parentNode) sc.parentNode.removeChild(sc);

        resolve(val);

      }

      sc.onerror = function () { finish(null); };

      sc.onload = function () {

        var v = null;

        try { v = window[cb]; } catch (e) { }

        finish(v === undefined ? null : v);

      };

      sc.src = url.replace('__CB__', cb);

      document.head.appendChild(sc);

    });

  }



  function parseTencent(j, sym, per) {

    var node = j && j.data && j.data[sym];

    if (!node) return null;

    var arr = node['qfq' + per] || node[per] ||

              node.qfqday || node.qfqweek || node.qfqmonth ||

              node.day || node.week || node.month;

    if (!arr || arr.length < 2) return null;

    var bars = [];

    // mkline 分钟日期为 '202609301130'（12位无分隔），格式化为 '2026-09-30 11:30'；日/周/月原样
    function minDate(s) {
      s = String(s);
      return (/^\d{12}$/.test(s)) ? s.slice(0, 4) + '-' + s.slice(4, 6) + '-' + s.slice(6, 8) + ' ' + s.slice(8, 10) + ':' + s.slice(10, 12) : s;
    }

    for (var i = 0; i < arr.length; i++) {

      var a = arr[i];

      if (!a || a.length < 5) continue;

      var o = num(a[1]), c = num(a[2]), h = num(a[3]), l = num(a[4]);

      if (!o || !c) continue;

      // 分钟线 d 保留完整时间（'2026-09-30 11:30'）；日/周/月只有日期

      bars.push({ d: minDate(a[0]), o: o, c: c, h: h || Math.max(o, c), l: l || Math.min(o, c), v: num(a[5]) });

    }

    if (bars.length < 2) return null;

    var nm = '';

    try { nm = (node.qt && node.qt[sym] && node.qt[sym][1]) || ''; } catch (e) { }

    return { name: nm, bars: bars };

  }



  function fromTencent(code, period) {

    // 腾讯周期串：day/week/month；分钟线为 m15/m30/m60

    var per = period === 'week' ? 'week' : (period === 'month' ? 'month' :

      (period === '15m' ? 'm15' : (period === '30m' ? 'm30' : (period === '60m' ? 'm60' : 'day'))));

    var s = splitSym(code);

    var sym = s.ex + s.num;

    var n = Math.max(CFG.bars, 80);

    // 日线多取历史用于指标计算（周/月保持原样，避免响应体过大）
    if (per === 'day') n = Math.max(n, CFG.historyBars || 0);

    // 分钟线多取一些，保证副图指标有足够计算深度
    if (isMin(period)) n = Math.max(n, 320);

    // 依次尝试：日线/周/月 → 前复权(主) → 备用域名 → 不复权；分钟线 → mkline 专用端点（无复权概念）
    var urls = isMin(period) ? [
      'https://ifzq.gtimg.cn/appstock/app/kline/mkline?_var=__CB__&param=' + sym + ',' + per + ',,' + n,
      'https://proxy.finance.qq.com/ifzqgtimg/appstock/app/kline/mkline?_var=__CB__&param=' + sym + ',' + per + ',,' + n
    ] : [
      'https://web.ifzq.gtimg.cn/appstock/app/newfqkline/get?_var=__CB__&param=' + sym + ',' + per + ',,,' + n + ',qfq',
      'https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get?_var=__CB__&param=' + sym + ',' + per + ',,,' + n + ',qfq',
      'https://web.ifzq.gtimg.cn/appstock/app/kline/kline?_var=__CB__&param=' + sym + ',' + per + ',,,' + n
    ];

    var i = 0;

    function step() {

      if (i >= urls.length) return Promise.resolve(null);

      return jsonpVar(urls[i++]).then(function (j) {

        return parseTencent(j, sym, per) || step();

      });

    }

    return step();

  }



  function isMin(p) { return p === '15m' || p === '30m' || p === '60m'; }

  // 东方财富K线（JSONP，跨域无限制）：data.klines = ["date,open,close,high,low,volume,amount",...]

  function fromEastmoneyOne(code, period, base, secid) {

    // klt：101日 102周 103月；分钟线直接用分钟数（15/30/60）

    var klt = period === 'week' ? 102 : (period === 'month' ? 103 :

      (period === '15m' ? 15 : (period === '30m' ? 30 : (period === '60m' ? 60 : 101))));

    var cb = 'kljsonp_' + Math.floor(Math.random() * 1e9);

    var url = base + '/api/qt/stock/kline/get?secid=' + secid +

      '&fields1=f1,f2,f3,f4,f5,f6&fields2=f51,f52,f53,f54,f55,f56,f57&klt=' + klt +

      '&fqt=1&end=20500101&lmt=' + Math.max(CFG.bars, 60, (period === 'day' ? (CFG.historyBars || 0) : 0), (isMin(period) ? 320 : 0)) + '&cb=' + cb;

    return new Promise(function (resolve) {

      var timer = setTimeout(function () { cleanup(); resolve(null); }, 7000);

      var sc = document.createElement('script');

      function cleanup() {

        clearTimeout(timer);

        try { delete window[cb]; } catch (e) { window[cb] = undefined; }

        if (sc.parentNode) sc.parentNode.removeChild(sc);

      }

      window[cb] = function (j) {

        cleanup();

        var d = j && j.data;

        if (!d || !d.klines || d.klines.length < 2) { resolve(null); return; }

        var bars = [];

        for (var i = 0; i < d.klines.length; i++) {

          var p = String(d.klines[i]).split(',');

          if (p.length < 6) continue;

          bars.push({ d: p[0], o: num(p[1]), c: num(p[2]), h: num(p[3]), l: num(p[4]), v: num(p[5]) });

        }

        resolve(bars.length >= 2 ? { name: d.name || '', bars: bars } : null);

      };

      sc.src = url;

      sc.onerror = function () { cleanup(); resolve(null); };

      document.head.appendChild(sc);

    });

  }



  function fromEastmoney(code, period) {

    // 多域名 + 多 secid 兜底：东财各域名在部分网络/插件环境下会被阻断

    var secids = [emSecid(code)];

    var bk = /^bk(\d{4,6})$/i.exec(code);

    if (bk && secids[0].indexOf('90.') !== 0) secids.unshift('90.BK' + bk[1]);

    var bases = ['https://push2his.eastmoney.com', 'https://push2.eastmoney.com', 'https://push2new.eastmoney.com'];

    var p = Promise.resolve(null);

    for (var i = 0; i < bases.length; i++) {

      for (var s = 0; s < secids.length; s++) {

        (function (base, sid) {

          p = p.then(function (prev) {

            if (prev) return prev;

            return fromEastmoneyOne(code, period, base, sid);

          });

        })(bases[i], secids[s]);

      }

    }

    return p;

  }



  var ramCache = {};   // code+period -> {name, bars}



  /* ────────────────────── 指标计算缓存（compute 结果） ──────────────────────
   * TDXIndicator.compute() 的复杂度约 O(n²)（实测：60根≈10ms、200根≈130ms、
   * 420根≈615ms、800根≈2500ms）。切换「显示根数」(60/120/200根) 时 K 线序列、
   * 换手率信息、大盘指数全部未变，compute 的输入完全一致 —— 属于纯重复计算。
   *
   * 缓存「未 trim 的原始 compute 结果」，命中时只重新 trim 到目标根数（trim 本身 <1ms）。
   * 缓存键 = 代码|周期|序列指纹|换手率指纹|大盘指数指纹|名称。
   *
   * 副作用安全��（已实测）：
   *   · TDXIndicator.trim(ind, n) 返回**新对象**，不修改入参 → 缓存的原始结果不会被裁剪破坏。
   *   · 但 trim 后的数组与原数组**共享元素引用**，所以绝不能把 trim 结果写回缓存。
   *   · TDXIndicator.renderTabbedSub(ind) 只会给 ind 追加一个 score 字段，
   *     其余字段（bars/draws/icons/texts/series/sigs/box/boxwm/ql/daming…）不变。
   *     为稳妥，命中缓存后先浅拷贝再渲染，避免 score 写脏缓存。
   */
  var indCache = {};        // key -> 原始 compute 结果（未 trim）
  var indCacheOrder = [];   // LRU 顺序
  var IND_CACHE_MAX = 24;   // 最多缓存 24 组（每组一根标的的一个周期）

  /* 序列指纹：长度 + 首末日期 + 末根收盘价。足以区分「同代码同周期但数据更新了」的情况。 */
  function indSeriesSig(bars) {
    if (!bars || !bars.length) return 'empty';
    var f = bars[0], l = bars[bars.length - 1];
    return bars.length + '~' + f.d + '~' + l.d + '~' + l.c;
  }

  /* 换手率信息指纹：股本/系数/换手率任一变化都会影响副图换手率线。 */
  function indTurnoverSig(info) {
    if (!info) return 'no';
    return [info.shares || 0, info.factor || 1, info.to || 0].join('/');
  }

  /* 大盘指数指纹：指数序列长度 + 末根收盘价（idxCArr 已按 all 对齐）。 */
  function indIdxSig(idxCArr) {
    if (!idxCArr || !idxCArr.length) return 'no';
    var last = idxCArr[idxCArr.length - 1];
    return idxCArr.length + '~' + last;
  }

  function indCacheGet(key) {
    if (!Object.prototype.hasOwnProperty.call(indCache, key)) return null;
    var v = indCache[key];
    // LRU：命中则移到队尾
    var i = indCacheOrder.indexOf(key);
    if (i >= 0) indCacheOrder.splice(i, 1);
    indCacheOrder.push(key);
    return v;
  }

  function indCacheSet(key, val) {
    if (!Object.prototype.hasOwnProperty.call(indCache, key)) {
      indCacheOrder.push(key);
    }
    indCache[key] = val;
    // 超量淘汰最旧的
    while (indCacheOrder.length > IND_CACHE_MAX) {
      var old = indCacheOrder.shift();
      delete indCache[old];
    }
  }



    /* ────────────────────── 板块K线（同源缓存 + 日K聚合） ────────────────────── */



  var BOARD_URL_FULL = SELF_BASE + 'ai_analysis_board_kline.json';  /* Phase ②: 整文件仅作兜底 */
  var BOARD_INDEX_URL = SELF_BASE + 'board_kline/index.json';      /* Phase ②: 轻量索引 */
  var BOARD_DIR = SELF_BASE + 'board_kline/';                      /* Phase ②: 单板块文件目录 */
  var boardJson = {};                                             /* per-board 缓存: lowercased bk -> rec */
  var boardIndexPromise = null, boardIndex = null, fullBoardPromise = null;
  var wholeUpdatedPromise = null;                                 /* 整文件 updated 时间戳（Range 尾部 400B，每页一次） */



  function loadBoardCache() {  /* Phase ②: 仅加载轻量索引；单板块日K由 loadBoardRec 按需懒加载 */
    if (boardIndexPromise) return boardIndexPromise;
    boardIndexPromise = fetch(BOARD_INDEX_URL)
      .then(function (r) { return r.ok ? r.json() : null; })
      .catch(function () { return null; });
    return boardIndexPromise;
  }

  function wholeFileUpdated() {  /* 整文件 updated（HTTP Range 只拉尾部 ~400B，避开 10MB 全量）；
                                    整文件每 15min 由 sync 推送，日期永远最新 */
    if (wholeUpdatedPromise) return wholeUpdatedPromise;
    wholeUpdatedPromise = fetch(BOARD_URL_FULL + '?r=' + Date.now(), { headers: { 'Range': 'bytes=-400' } })
      .then(function (r) { return r.ok ? r.text() : ''; })
      .then(function (txt) {
        var m = txt.match(/"updated"\s*:\s*"([^"]+)"/);
        return m ? m[1] : '';
      })
      .catch(function () { return ''; });
    return wholeUpdatedPromise;
  }

  function loadFullBoardFile() {  /* 兜底：整文件（极少触发） */
    if (fullBoardPromise) return fullBoardPromise;
    fullBoardPromise = fetch(BOARD_URL_FULL + '?t=' + Date.now())
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (j) { return (j && j.stocks) ? j.stocks : null; })
      .catch(function () { return null; });
    return fullBoardPromise;
  }

  function loadBoardRec(code) {  /* 懒加载单个板块日K：优先 board_kline/<bk>.json，失败兜底整文件 */
    var lc = String(code).toLowerCase();
    if (boardJson[lc]) return Promise.resolve(boardJson[lc]);
    return loadBoardCache().then(function (idx) {
      var bk = null;
      if (idx && idx.boards) {
        for (var i = 0; i < idx.boards.length; i++) {
          if (String(idx.boards[i].bk).toLowerCase() === lc) { bk = idx.boards[i]; break; }
        }
      }
      var url = bk ? BOARD_DIR + bk.bk + '.json' : null;
      var p = url
        ? fetch(url).then(function (r) { return r.ok ? r.json() : null; })
            .then(function (rec) { return (rec && rec.kline && rec.kline.length >= 2) ? rec : null; })
        : Promise.resolve(null);
      return p.catch(function () { return null; }).then(function (rec) {
        if (rec) {
          /* 新鲜度门控：整文件每 15min 推送（updated 日期最新）；拆分仅工作日 16:35 夜更推送。
             若整文件 updated 日期 > 拆分末根K线日期 → 拆分落后（盘中夜更未推 / 夜更失败）
             → 走整文件兜底，保证盘中也能看到当天实时K线。判定失败（Range 不可用等）时
             保守使用拆分，行为同改造前。 */
          return wholeFileUpdated().then(function (wu) {
            var lastBar = (rec.kline && rec.kline.length) ? String(rec.kline[rec.kline.length - 1][0]) : '';
            if (wu && lastBar && String(wu).slice(0, 10) > lastBar) {
              return loadFullBoardFile().then(function (all) {
                if (!all) { boardJson[lc] = rec; return rec; }
                var fr = all[lc] || all[code] || all[String(code).toUpperCase()] || null;
                if (fr && fr.kline && fr.kline.length >= 2) { boardJson[lc] = fr; return fr; }
                boardJson[lc] = rec; return rec;
              });
            }
            boardJson[lc] = rec; return rec;
          });
        }
        return loadFullBoardFile().then(function (all) {
          if (!all) return null;
          var r = all[lc] || all[code] || all[String(code).toUpperCase()] || null;
          if (r && r.kline && r.kline.length >= 2) { boardJson[lc] = r; return r; }
          return null;
        });
      });
    });
  }



  // 板块日K缓存行格式：[date, open, close, low, high, volume]（前复权、指数点位）



  function fromBoardCache(code, period) {  /* Phase ②: 异步，按需懒加载单板块 */
    return loadBoardRec(code).then(function (rec) {
      if (!rec || !rec.kline || rec.kline.length < 2) return null;
      var bars = rec.kline.map(function (a) {
        return { d: String(a[0]), o: num(a[1]), c: num(a[2]), l: num(a[3]), h: num(a[4]), v: num(a[5]) };
      });
      if (isMin(period)) return null;
      if (period !== 'day') bars = aggBars(bars, period);
      return { name: rec.name || '', bars: bars };
    });
  }



  // 日K -> 周/月K 聚合（板块无腾讯周月源，由日线合成）



  function aggBars(bars, period) {



    var out = [], key = '';



    for (var i = 0; i < bars.length; i++) {



      var b = bars[i], k;



      if (period === 'month') {



        k = String(b.d).slice(0, 7);



      } else {



        var dt = new Date(String(b.d).replace(/-/g, '/'));



        var mon = new Date(dt); mon.setDate(dt.getDate() - ((dt.getDay() + 6) % 7));



        k = mon.getFullYear() + '-' + ('0' + (mon.getMonth() + 1)).slice(-2) + '-' + ('0' + mon.getDate()).slice(-2);



      }



      if (k !== key) { out.push({ d: b.d, o: b.o, c: b.c, h: b.h, l: b.l, v: b.v }); key = k; }



      else {



        var t = out[out.length - 1];



        t.c = b.c; t.h = Math.max(t.h, b.h); t.l = Math.min(t.l, b.l); t.v += b.v; t.d = b.d;



      }



    }



    return out;



  }





  /* ────────────────────── 板块成员（board_members.json：个股↔板块反查 + 成员热力格） ──────────────────────
   * 数据由 gen_board_members.py 每日更新（东财 datacenter，行业+概念）。
   * boards: { bk1296: {n:板块名, t:industry|concept, c:['300413',...]} }。
   * 用途：A 内联面板「板块反向下钻」——个股 → 所属板块列表 → 板块成员涨跌热力 → 板块K线。 */
  var BOARD_MEMBERS_URL = SELF_BASE + 'board_members.json';
  var boardMembersData = null, boardMembersPromise = null;

  function loadBoardMembers() {
    if (boardMembersPromise) return boardMembersPromise;
    boardMembersPromise = fetch(BOARD_MEMBERS_URL + '?t=' + Date.now())
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (j) { boardMembersData = (j && j.boards) ? j : null; return boardMembersData; })
      .catch(function () { return null; });
    return boardMembersPromise;
  }

  var stockBoardsIdx = null;
  /* 个股 → 所属板块列表（首次调用时全量倒排一次，后续 O(1)） */
  function stockBoards(code6) {
    if (!boardMembersData) return [];
    if (!stockBoardsIdx) {
      stockBoardsIdx = {};
      var bs = boardMembersData.boards;
      for (var bk in bs) {
        if (!Object.prototype.hasOwnProperty.call(bs, bk)) continue;
        var arr = bs[bk].c || [];
        for (var i = 0; i < arr.length; i++) {
          var c6 = String(arr[i]);
          (stockBoardsIdx[c6] || (stockBoardsIdx[c6] = [])).push({ bk: bk, n: bs[bk].n || bk, t: bs[bk].t || '' });
        }
      }
    }
    return stockBoardsIdx[String(code6)] || [];
  }

  /* 成员涨跌：push2 ulist 批量（fltt=2 → f3 已是百分数）；失败回落 kline_cache.json 尾两根收盘 */
  function fetchMemberQuotes(members) {
    var cap = members.slice(0, 80);
    var secids = [];
    for (var i = 0; i < cap.length; i++) secids.push(emSecid(cap[i]));
    return push2Any('/api/qt/ulist.np/get?fltt=2&secids=' + secids.join(',') + '&fields=f3,f12,f14', 6000).then(function (r) {
      var d = r && r.data && r.data.diff;
      if (!d) return null;
      var out = {};
      var arr = Array.isArray(d) ? d : Object.keys(d).map(function (k) { return d[k]; });
      for (var j = 0; j < arr.length; j++) {
        out[String(arr[j].f12)] = { chg: num2(arr[j].f3), name: String(arr[j].f14 || '') };
      }
      return out;
    });
  }

  function cacheMemberChg(code6) {
    var rec = cacheJson && cacheJson[code6];
    var kl = rec && rec.kline;
    if (!kl || kl.length < 2) return null;
    var a = num(kl[kl.length - 2][2]), b = num(kl[kl.length - 1][2]);
    if (!(a > 0) || !(b > 0)) return null;
    return (b / a - 1) * 100;
  }

  /* 大明真图「智能解盘」用：个股 → 其所属市场大盘指数（沪=上证指数 sh000001 / 深=深证成指 sz399001）。
   * 指数、ETF、板块、北交所、美股不取（公式对 C>500 走「大盘」分支，本就不需要相对强度）。 */
  function marketIndexSym(code) {
    if (!isAShare(hex6(code))) return null;
    var s = splitSym(code);
    if (s.ex === 'bj') return null;
    return s.ex === 'sh' ? 'sh000001' : 'sz399001';
  }
  /* 大盘指数收盘按日期对齐到 bars（缺失日期沿用上一根；起点之前用第一个可用值） */
  function alignIdxClose(idxBars, bars) {
    var map = {}, i, k;
    for (i = 0; i < idxBars.length; i++) map[String(idxBars[i].d)] = idxBars[i].c;
    var out = new Array(bars.length), last = null;
    for (i = 0; i < bars.length; i++) {
      k = String(bars[i].d);
      if (map[k] != null) last = map[k];
      out[i] = last;
    }
    var first = null;
    for (i = 0; i < out.length; i++) if (out[i] != null) { first = out[i]; break; }
    if (first != null) for (i = 0; i < out.length; i++) { if (out[i] == null) out[i] = first; else break; }
    return out;
  }
/* 缓存是收盘快照：kline_cache.json 由 CI 每日生成，盘中/跨日会缺当天那根。
   用「最近应有交易日」近似判断缓存新鲜度（不引入交易日历，节假日最多多打一次实时请求）。 */
function lastTradingDayGuess() {
  var now = new Date();
  var d = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  var opened = now.getHours() > 9 || (now.getHours() === 9 && now.getMinutes() >= 30);
  var wd = d.getDay();
  if (!(wd >= 1 && wd <= 5 && opened)) {
    do { d.setDate(d.getDate() - 1); wd = d.getDay(); } while (wd === 0 || wd === 6);
  }
  var m = d.getMonth() + 1, dd = d.getDate();
  return d.getFullYear() + '-' + (m < 10 ? '0' + m : m) + '-' + (dd < 10 ? '0' + dd : dd);
}

function isDayCacheStale(res) {
  var bars = res && res.bars;
  if (!bars || !bars.length) return false;
  var last = String(bars[bars.length - 1].d || "").slice(0, 10);
  return !!last && last < lastTradingDayGuess();
}

/* 板块缓存记录形如 {name, kline:[[date,o,c,l,h,v],...]}，取末根日期用于比新旧 */
function latestBarDate(rec) {
  var kl = rec && rec.kline;
  return (kl && kl.length) ? String(kl[kl.length - 1][0]).slice(0, 10) : "";
}

/* 两份板块缓存同 key 时取末根更新的那份（旧文件不得盖住新文件） */
function pickNewerBoard(a, b) {
  if (!a) return b;
  if (!b) return a;
  return latestBarDate(b) > latestBarDate(a) ? b : a;
}

/* 给可能长时间挂起的实时请求加上限，超时按失败处理（后续回落缓存） */
function withTimeout(p, ms) {
  return new Promise(function (resolve) {
    var done = false, t = setTimeout(function () { if (!done) { done = true; resolve(null); } }, ms);
    p.then(function (r) { if (!done) { done = true; clearTimeout(t); resolve(r); } },
           function () { if (!done) { done = true; clearTimeout(t); resolve(null); } });
  });
}

function getKline(code, period) {

    var key = code + '|' + period;

    if (ramCache[key]) return Promise.resolve(ramCache[key]);

    // 日线优先命中 kline_cache.json（同源、秒开）

    var isBk = /^bk\d{4,6}$/i.test(code);



    var head;



    if (isBk) {



      // 板块：同源缓存(日K)优先；周/月由日K聚合；最后兜底东财(部分网络不可达)



      head = fromBoardCache(code, period);



    } else {



      head = period === 'day'



        ? (CFG.forceRealtimeDay ? Promise.resolve(null) : loadCacheJson().then(function () { return fromCache(code); }))



        : Promise.resolve(null);



    }



    return head



      .then(function (hit) {



        // 缓存陈旧（缺当天那根）→ 改走实时源，缓存留作失败兜底（个股 / 板块通用）
        var stale = null;

        if (hit && isDayCacheStale(hit)) { stale = hit; hit = null; }

        if (hit) return hit;

        if (isBk) return withTimeout(fromEastmoney(code, period), 4500).then(function (r) { return r || stale; });



        return fromTencent(code, period).then(function (r) {

          return r || fromEastmoney(code, period);

        }).then(function (r) { return r || stale; });



      })

      .then(function (res) {

        // 统一在这里拆分：bars = 图表显示用；allBars = 指标计算用全量历史。
        // 显示根数沿用取数下限 max(CFG.bars,80)，保持弹窗/嵌入图表观感不变。
        if (res && res.bars && res.bars.length >= 2) {
          if (!res.allBars) {
            res.allBars = res.bars;
            var showN = Math.max(CFG.bars, 80);
            if (res.bars.length > showN) res.bars = res.bars.slice(-showN);
          }
          ramCache[key] = res;
        }

        return res;

      });

  }



  /* ────────────────────────── 绘图 ────────────────────────── */



  var W = 640, H = 330;

  var PL = 6, PR = 58;                 // 左右留白（右侧留给价格刻度）

  var PT = 14, PB = 236;               // 价格区上下边界

  var VT = 254, VB = 314;              // 成交量区上下边界



  function ma(bars, n, i) {

    if (i < n - 1) return null;

    var s = 0;

    for (var k = 0; k < n; k++) s += bars[i - k].c;

    return s / n;

  }



  function buildChart(bars) {

    var n = bars.length;

    var plotW = W - PL - PR;

    var slot = plotW / n;

    var cw = Math.max(1.5, Math.min(9, slot * 0.64));

    var hi = -Infinity, lo = Infinity, vhi = 0, i, b;

    for (i = 0; i < n; i++) {

      b = bars[i];

      if (b.h > hi) hi = b.h;

      if (b.l < lo) lo = b.l;

      if (b.v > vhi) vhi = b.v;

    }

    if (!isFinite(hi) || !isFinite(lo) || hi === lo) return { svg: '' };

    var padP = (hi - lo) * 0.07 || Math.max(0.05, hi * 0.01);

    hi += padP; lo -= padP;

    var pH = PB - PT;

    function py(p) { return PT + (hi - p) / (hi - lo) * pH; }

    function px(j) { return PL + slot * j + slot / 2; }



    var s = '<svg viewBox="0 0 ' + W + ' ' + H + '" xmlns="http://www.w3.org/2000/svg">';

    s += '<rect x="0" y="0" width="' + W + '" height="' + H + '" fill="#0a0f1d"/>';



    // 横向网格 + 右侧价格刻度

    for (var g = 0; g <= 4; g++) {

      var pv = hi - (hi - lo) * g / 4, gy = py(pv);

      s += '<line x1="' + PL + '" y1="' + gy.toFixed(1) + '" x2="' + (W - PR) + '" y2="' + gy.toFixed(1) +

        '" stroke="#1b2440" stroke-width="1"/>';

      s += '<text x="' + (W - PR + 5) + '" y="' + (gy + 3.4).toFixed(1) + '" fill="#6b7494" font-size="10">' +

        pv.toFixed(pv >= 100 ? 1 : 2) + '</text>';

    }

    // 成交量区背景与分隔

    s += '<line x1="' + PL + '" y1="' + (VT - 8) + '" x2="' + (W - PR) + '" y2="' + (VT - 8) +

      '" stroke="#1b2440" stroke-width="1"/>';

    s += '<text x="' + PL + '" y="' + (VT - 12) + '" fill="#4e5878" font-size="9">成交量</text>';



    // K线 + 成交量

    for (i = 0; i < n; i++) {

      b = bars[i];

      var up = b.c >= b.o;

      var col = up ? '#ff5252' : '#00e676';

      var x = px(i);

      var yh = py(b.h), yl = py(b.l), yo = py(b.o), yc = py(b.c);

      s += '<line x1="' + x.toFixed(1) + '" y1="' + yh.toFixed(1) + '" x2="' + x.toFixed(1) + '" y2="' + yl.toFixed(1) +

        '" stroke="' + col + '" stroke-width="1"/>';

      var top = Math.min(yo, yc), hh = Math.max(1, Math.abs(yc - yo));

      s += '<rect x="' + (x - cw / 2).toFixed(1) + '" y="' + top.toFixed(1) + '" width="' + cw.toFixed(1) +

        '" height="' + hh.toFixed(1) + '" fill="' + col + '"/>';

      var vh = vhi ? (b.v / vhi) * (VB - VT) : 0;

      s += '<rect x="' + (x - cw / 2).toFixed(1) + '" y="' + (VB - vh).toFixed(1) + '" width="' + cw.toFixed(1) +

        '" height="' + Math.max(0.6, vh).toFixed(1) + '" fill="' + col + '" opacity="0.45"/>';

      if (i === 0 || i % Math.ceil(n / 6) === 0 || i === n - 1) {

        s += '<text x="' + x.toFixed(1) + '" y="' + (H - 4) + '" fill="#565f80" font-size="9" text-anchor="middle">' +

          String(b.d).slice(5) + '</text>';

      }

    }



    // 均线

    var mas = [{ n: 5, c: '#ffb74d' }, { n: 10, c: '#4dd0e1' }, { n: 20, c: '#b07cf0' }];

    for (var m = 0; m < mas.length; m++) {

      var pts = [];

      for (i = 0; i < n; i++) {

        var v = ma(bars, mas[m].n, i);

        if (v == null) continue;

        pts.push(px(i).toFixed(1) + ',' + py(v).toFixed(1));

      }

      if (pts.length > 1) {

        s += '<polyline points="' + pts.join(' ') + '" fill="none" stroke="' + mas[m].c +

          '" stroke-width="1.3" opacity="0.9"/>';

      }

    }



    // 最新收盘虚线

    var last = bars[n - 1];

    s += '<line x1="' + PL + '" y1="' + py(last.c).toFixed(1) + '" x2="' + (W - PR) + '" y2="' + py(last.c).toFixed(1) +

      '" stroke="#ffb74d" stroke-width="1" stroke-dasharray="3,3" opacity="0.55"/>';



    // 十字光标（默认隐藏）

    s += '<g id="kl-cross" style="display:none">' +

      '<line id="kl-cx" x1="0" y1="' + PT + '" x2="0" y2="' + VB + '" stroke="#7b85a8" stroke-width="1" stroke-dasharray="2,3"/>' +

      '<line id="kl-cy" x1="' + PL + '" y1="0" x2="' + (W - PR) + '" y2="0" stroke="#7b85a8" stroke-width="1" stroke-dasharray="2,3"/>' +

      '</g>';

    s += '</svg>';

    return { svg: s, px: px, py: py, slot: slot, plotW: plotW, W: W, H: H, PL: PL, PR: PR, bars: bars };

  }

  /* 箱体主图叠加：把 ind.box（价格量纲）画成主图上的半透明箱体带 + 顶/底线。
   * 价格→y 用 buildChart 的 py；索引→x 用 chart.px。仅在存在箱体段时输出。 */
  function boxOverlaySVG(chart, ind) {
    if (!chart || !ind) return '';
    var py = chart.py, px = chart.px, W = chart.W, H = chart.H;
    // 主图固定只保留「箱体标识」= ind.box 的箱顶/箱底（黄/绿两态），与标签无关；
    // 九转 / 高顶出货 统一叠加到主图 K 线（用户要求从 3 个副图移出）：
    //   九转 = HHV(H,60)*1.03（箱体操盘WM 的 DeMark 九转 bw.jj）；高顶出货 = HHV(H,60)（ind.sigs['高顶']）
    var band = '', extra = '';
    if (ind.box) {
      var b = ind.box, n = b.top.length;
      for (var i = 0; i < n; i++) {
        if (!b.start[i]) continue;
        var top = b.top[i], bot = b.bot[i];
        if (top == null || bot == null || top <= 0) continue;
        // 箱体终点 = 其后 40 根内最近的 breakHi（突破高点）
        var end = i;
        for (var k = i; k < n && k <= i + 40; k++) { if (b.end[k]) { end = k; break; } }
        var col = (b.hasX && b.hasX[i]) ? '#077807' : '#FFA400';
        // 2026-10-10 用户要求：箱体「上下边」统一换白色 #FFFFFF 更醒目（填充带仍保留 col 两态色）
        var edge = '#FFFFFF';
        var x1 = px(i), x2 = px(end);
        var yT = py(top), yB = py(bot);
        var yTop = Math.min(yT, yB), hgt = Math.max(2, Math.abs(yT - yB));
        band += '<rect x="' + x1.toFixed(1) + '" y="' + yTop.toFixed(1) + '" width="' + Math.max(1, x2 - x1).toFixed(1) + '" height="' + hgt.toFixed(1) + '" fill="' + col + '" opacity="0.10"/>';
        band += '<line x1="' + x1.toFixed(1) + '" y1="' + yT.toFixed(1) + '" x2="' + x2.toFixed(1) + '" y2="' + yT.toFixed(1) + '" stroke="' + edge + '" stroke-width="2" opacity="0.92"/>';
        band += '<line x1="' + x1.toFixed(1) + '" y1="' + yB.toFixed(1) + '" x2="' + x2.toFixed(1) + '" y2="' + yB.toFixed(1) + '" stroke="' + edge + '" stroke-width="2" opacity="0.92"/>';
        i = end;
      }
    }
    if (ind.bars && ind.bars.length) {
      var Hb = [], hn = ind.bars.length, top60 = 0;
      for (var hi = Math.max(0, hn - 60); hi < hn; hi++) { Hb.push(ind.bars[hi].h); if (ind.bars[hi].h > top60) top60 = ind.bars[hi].h; }
      if (top60 > 0) {
        // 叠加标记锚定到绘图区上界 PT 内侧固定像素偏移，避免 py(top60*1.03) 越界被上框裁切
        // （60 根视图最易触发：top60==整窗最高，*1.03 越过 PT=14 → 九转/红绿点/高顶出货「加载不上」或「上方被切」）
        var yJz = PT + 12;            // 九转数字基线（紧贴上框内侧，永不被裁）
        var yGd = PT + 24;            // 高顶出货文字（下移一行，避免与九转数字重叠）
        // 钱龙买卖点（ZIG(3,5) 转折确认 icUp/icDn）统一画到主图九转位置：圆点，买绿#00E676 / 卖红#FF2D2D（2026-10-03 用户指定：从钱龙副图移出）
        if (ind.ql && ind.ql.icUp) for (var bi2 = 0; bi2 < hn; bi2++) {
          if (ind.ql.icUp[bi2]) extra += '<circle cx="' + px(bi2).toFixed(1) + '" cy="' + Math.max(PT + 4, yJz - 8).toFixed(1) + '" r="3.2" fill="#00E676" stroke="#0a0f1d" stroke-width="1"/>';
          if (ind.ql.icDn[bi2]) extra += '<circle cx="' + px(bi2).toFixed(1) + '" cy="' + Math.max(PT + 4, yJz - 8).toFixed(1) + '" r="3.2" fill="#FF2D2D" stroke="#0a0f1d" stroke-width="1"/>';
        }
        // 高顶出货（ind.sigs['高顶']，与四合一/箱体操盘WM 同源：PEAKBARS(Cl,0.15)<10）
        if (ind.sigs && ind.sigs['高顶']) for (var gi = 0; gi < hn; gi++) if (ind.sigs['高顶'][gi]) extra += '<text x="' + px(gi).toFixed(1) + '" y="' + yGd.toFixed(1) + '" fill="#00E676" font-size="9" text-anchor="middle" font-weight="700" style="paint-order:stroke;stroke:#0a0f1d;stroke-width:2px">高顶出货</text>';
        // 九转（箱体操盘WM bw.jj：1-9 数字 + ◇）
        if (ind.boxwm && ind.boxwm.jj) for (var ji2 = 0; ji2 < ind.boxwm.jj.length; ji2++) { var jj = ind.boxwm.jj[ji2]; if (jj && jj.i != null) extra += '<text x="' + px(jj.i).toFixed(1) + '" y="' + yJz.toFixed(1) + '" fill="' + (jj.c || '#00E676') + '" font-size="9" text-anchor="middle">' + String(jj.s != null ? jj.s : '') + '</text>'; }
      }
    }
    if (!band && !extra) return '';
    var s = '<svg class="kl-box-ov kl-fml-ov" viewBox="0 0 ' + W + ' ' + H + '" preserveAspectRatio="none" style="position:absolute;left:0;top:0;width:100%;height:100%;pointer-events:none;z-index:2">';
    s += band + extra;
    s += '</svg>';
    return s;
  }
  /* 主图叠加注入：先清除所有 .kl-fml-ov，再插入箱体标识 SVG。
   * 主图现在固定只画箱体（不随标签切换叠加缠论/寒梅等公式线）。 */
  function injectFormulaOverlay(chartEl, svg) {
    if (!chartEl) return;
    var all = chartEl.querySelectorAll('.kl-fml-ov');
    for (var i = 0; i < all.length; i++) if (all[i].parentNode) all[i].parentNode.removeChild(all[i]);
    if (svg) chartEl.insertAdjacentHTML('beforeend', svg);
  }
  function injectBoxOverlay(chartEl, chart, ind) {
    injectFormulaOverlay(chartEl, boxOverlaySVG(chart, ind));
    /* 2026-10-04 圆点像素尺寸归一：叠加 SVG viewBox 固定宽（760），preserveAspectRatio=none 拉伸到容器，
     * B 弹窗主图容器窄（~470px），r=3.2 会被缩到 ~2px，用户反馈 B 主图"看不到"买卖圆点。
     * 注入后按容器实际宽高换算 circle 的 rx/ry，使 A / B 屏幕上半径一致（目标 ≈4.5px）。 */
    try {
      var ovEl = chartEl && chartEl.querySelector ? chartEl.querySelector('svg.kl-fml-ov') : null;
      var dw = chartEl ? chartEl.clientWidth : 0, dh = chartEl ? chartEl.clientHeight : 0;
      if (ovEl && dw > 40 && dh > 40 && chart && chart.W && chart.H && ovEl.getAttribute('viewBox')) {
        var rxN = 4.5 * chart.W / dw, ryN = 4.5 * chart.H / dh;
        var cts = ovEl.querySelectorAll('circle');
        for (var q = 0; q < cts.length; q++) {
          cts[q].setAttribute('rx', rxN.toFixed(2));
          cts[q].setAttribute('ry', ryN.toFixed(2));
        }
      }
    } catch (e) { /* 尺寸归一失败不影响叠加 */ }
  }
  /* 缠论 / 寒梅傲雪 主图叠加（A 页切标签联动；引擎内两公式各自的绘制函数，互不共享）。
   * m 把 buildChart 的坐标映射交给引擎：px/py 为索引/价格→像素，top/bot 为价格区上下界，
   * x0/x1 为绘图区左右界（寒梅箱体带全宽提示条用）。 */
  function formulaOverlayMap(chart) {
    return { px: chart.px, py: chart.py, top: PT, bot: PB, x0: PL, x1: W - PR };
  }
  function fmlOverlaySVG(inner) {
    if (!inner) return '';
    return '<svg class="kl-fml-ov" viewBox="0 0 ' + W + ' ' + H + '" preserveAspectRatio="none" style="position:absolute;left:0;top:0;width:100%;height:100%;pointer-events:none;z-index:2">' + inner + '</svg>';
  }
  function chanOverlaySVG(chart, ind) {
    if (!window.TDXIndicator || typeof window.TDXIndicator.renderChanOverlay !== 'function') return '';
    return fmlOverlaySVG(window.TDXIndicator.renderChanOverlay(ind, formulaOverlayMap(chart)));
  }
  function hanmeiOverlaySVG(chart, ind) {
    if (!window.TDXIndicator || typeof window.TDXIndicator.renderHanmeiOverlay !== 'function') return '';
    return fmlOverlaySVG(window.TDXIndicator.renderHanmeiOverlay(ind, formulaOverlayMap(chart)));
  }

  /* ───────── AI 通道（2026-11-28）：主图叠加自动趋势通道 ─────────
   * 确定性算法（非 LLM）：显示窗口内枢轴（fractal 高/低点，左右各3根）→ 高点序列 / 低点序列
   * 各做一次线性回归 → 上/下轨虚线 + 方向标注（上升/下降/横盘，收敛=蓄势）。
   * 纯本地计算、无数据依赖、结果可复现；枢轴不足（<3个高/低点）时不出图。
   * 仅 A 内联面板提供开关按钮（默认关，避免与箱体标识视觉冲突）。 */
  function computeChannel(bars) {
    var n = bars.length;
    if (n < 14) return null;
    var k = 3, hiX = [], hiY = [], loX = [], loY = [], i, j;
    for (i = k; i < n - k; i++) {
      var isH = true, isL = true;
      for (j = i - k; j <= i + k; j++) {
        if (j === i) continue;
        if (bars[j].h >= bars[i].h) isH = false;
        if (bars[j].l <= bars[i].l) isL = false;
        if (!isH && !isL) break;
      }
      if (isH) { hiX.push(i); hiY.push(bars[i].h); }
      if (isL) { loX.push(i); loY.push(bars[i].l); }
    }
    if (hiX.length < 3 || loX.length < 3) return null;
    function reg(xs, ys) {
      var m = xs.length, sx = 0, sy = 0, sxy = 0, sxx = 0, q;
      for (q = 0; q < m; q++) { sx += xs[q]; sy += ys[q]; sxy += xs[q] * ys[q]; sxx += xs[q] * xs[q]; }
      var den = m * sxx - sx * sx;
      if (!den) return null;
      var a = (m * sxy - sx * sy) / den, b = (sy - a * sx) / m;
      var ssr = 0, sst = 0, mean = sy / m;
      for (q = 0; q < m; q++) { var f = a * xs[q] + b; ssr += (ys[q] - f) * (ys[q] - f); sst += (ys[q] - mean) * (ys[q] - mean); }
      return { a: a, b: b, r2: sst > 0 ? 1 - ssr / sst : 0 };
    }
    var up = reg(hiX, hiY), dn = reg(loX, loY);
    if (!up || !dn) return null;
    var lastC = bars[n - 1].c;
    var slopePct = lastC > 0 ? (up.a + dn.a) / 2 / lastC * 100 : 0;   // 中轨斜率（% / 每根K线）
    var dir = slopePct > 0.05 ? 'up' : (slopePct < -0.05 ? 'dn' : 'flat');
    var gapL = up.b - dn.b, gapR = (up.a * (n - 1) + up.b) - (dn.a * (n - 1) + dn.b);
    var conv = gapR > 0 && gapL > 0 && gapR < gapL * 0.7;             // 右端缺口收窄 → 收敛（蓄势）
    return { up: up, dn: dn, n: n, dir: dir, conv: conv, slopePct: slopePct };
  }
  function channelOverlaySVG(chart) {
    if (!chart || !chart.bars) return '';
    var ch = computeChannel(chart.bars);
    if (!ch) return '';
    var px = chart.px, py = chart.py, n = ch.n;
    function line(reg) {
      var y1 = py(reg.a * 0 + reg.b), y2 = py(reg.a * (n - 1) + reg.b);
      return '<line x1="' + px(0).toFixed(1) + '" y1="' + y1.toFixed(1) + '" x2="' + px(n - 1).toFixed(1) +
        '" y2="' + y2.toFixed(1) + '" stroke="#7fd3ff" stroke-width="1.4" stroke-dasharray="6,4" opacity="0.85"/>';
    }
    var label = ch.dir === 'up' ? '上升通道' : (ch.dir === 'dn' ? '下降通道' : (ch.conv ? '横盘收敛' : '横盘通道'));
    var s = '<svg class="kl-chan-ov" viewBox="0 0 ' + chart.W + ' ' + chart.H + '" preserveAspectRatio="none" style="position:absolute;left:0;top:0;width:100%;height:100%;pointer-events:none;z-index:2">';
    s += line(ch.up) + line(ch.dn);
    // 标签挂在通道上轨右端（跟随线走，避免与顶部固定的九转/高顶出货文字行重叠）
    var ly = py(ch.up.a * (n - 1) + ch.up.b) - 6;
    if (ly < PT + 11) ly = PT + 11;
    s += '<text x="' + px(n - 1).toFixed(1) + '" y="' + ly.toFixed(1) + '" fill="#7fd3ff" font-size="11" font-weight="700" text-anchor="end" style="paint-order:stroke;stroke:#0a0f1d;stroke-width:3px">AI通道 · ' + label + '</text>';
    s += '</svg>';
    return s;
  }



  /* ────────────────────────── 弹窗 ────────────────────────── */



  var state = { code: '', name: '', period: 'day', chart: null, data: null, toInfo: null };



  function ensureModal() {

    if (document.getElementById('kl-pop-overlay')) return;

    var ov = document.createElement('div');

    ov.id = 'kl-pop-overlay';

    ov.className = 'kl-pop-overlay';

    ov.addEventListener('click', function (e) { if (e.target === ov) close(); });

    ov.innerHTML = '<div class="kl-pop" id="kl-pop-body" role="dialog" aria-modal="true"></div>';

    document.body.appendChild(ov);

  }



  function close() {

    var ov = document.getElementById('kl-pop-overlay');

    if (ov) ov.classList.remove('show');

  }

  window.closeKlineModal = close;



  function statHtml(label, val, color, sub) {

    return '<div class="kl-stat"><b style="color:' + (color || '#e6e9f2') + '">' + val + '</b><span>' +

      (sub || label) + '</span></div>';

  }



  // 把最新一日的换手率填进顶部指标卡（流通股本异步到达后调用，或渲染完成后立即刷新）
  function updateTurnoverStat() {

    var el = document.getElementById('kl-to-stat');

    var bars = state.data && state.data.bars;

    if (!el || !bars || !bars.length) return;

    if (state.period !== 'day') { el.innerHTML = '<b style="color:#cfd6ea">—</b><span>换手率</span>'; return; }

    var last = bars[bars.length - 1];

    var s = toPctStr(last.v, state.toInfo);

    if (s) el.innerHTML = '<b style="color:#cfd6ea">' + s + '</b><span>换手率·最新日</span>';

  }



  /* ───────── 副图：通达信「箱体操盘 + 四合一」指标 ─────────
   * kline_indicator.js 与本文件同目录；若未加载则按需动态引入一次，
   * 这样全站引用弹窗的页面无需逐个加 <script> 标签。
   */
  var indPromise = null;
  function ensureIndicator() {
    if (window.TDXIndicator) return Promise.resolve(true);
    if (indPromise) return indPromise;
    indPromise = new Promise(function (resolve) {
      var sc = document.createElement('script');
      sc.src = SELF_BASE + 'kline_indicator.js?v=48';
      sc.onload = function () { resolve(!!window.TDXIndicator); };
      sc.onerror = function () { resolve(false); };
      document.head.appendChild(sc);
    });
    return indPromise;
  }
  function renderIndicator() {
    var wrap = document.getElementById('kl-sub-wrap');
    if (!wrap) return;
    if (!state.data || !state.data.bars || state.data.bars.length < 2) { wrap.innerHTML = ''; return; }
    ensureIndicator().then(function (ok) {
      if (!ok || !window.TDXIndicator) {
        wrap.innerHTML = '<div class="kl-note">指标引擎未加载（kline_indicator.js）</div>';
        return;
      }
      try {
        var all = (state.data.allBars && state.data.allBars.length >= 2) ? state.data.allBars : state.data.bars;
        var ind = window.TDXIndicator.compute(all, state.toInfo);
        // ZIG 类函数需长历史计算，但只显示主图那一段，保证逐根对齐
        if (window.TDXIndicator.trim && state.data.bars && all.length > state.data.bars.length) {
          ind = window.TDXIndicator.trim(ind, state.data.bars.length);
        }
        // B（全站弹窗）默认 = A 的阉割版：只保留「当前这批表格」，永远屏蔽后续新增表格。
        // 例外：调用方显式传 { tables:'all' }（如近似走势页）才用 renderTabbedSub 出全部副图标签；
        // 不传的页面行为与改动前完全一致。
        ind.fund = fundPlaceholder(state.code);
        var wantAll = !!(state.opts && state.opts.tables === 'all');
        wrap.innerHTML = (wantAll && typeof window.TDXIndicator.renderTabbedSub === 'function')
          ? window.TDXIndicator.renderTabbedSub(ind)
          : window.TDXIndicator.render(ind, { tables: wantAll ? 'all' : 'current' });
        injectBoxOverlay(document.getElementById('kl-chart-wrap'), state.chart, ind);
        loadFundFor(wrap, state.code, ind, function (fu) {
          /* B 弹窗板块反向下钻兜底：board_members 未收录的个股，fund 链解析出行业板块后出热力 */
          if (typeof modalFundCb === 'function') { try { modalFundCb(fu); } catch (e) { } }
        });
      } catch (e) {
        wrap.innerHTML = '<div class="kl-note">副图计算异常：' + (e && e.message ? e.message : e) + '</div>';
      }
    });
  }


  /* 补拉长历史供指标计算：主图已用短序列画好，这里只补 allBars 并刷新副图。
   * 通过与主图末根日期对齐裁剪，保证副图与主图逐根对应（缓存可能滞后一天）。 */
  function fetchHistoryForIndicator(code, period) {
    fromTencent(code, period).then(function (deep) {
      if (!deep || !deep.bars || deep.bars.length < 2) return;
      if (state.code !== code || state.period !== period) return;   // 用户已切走
      var cur = state.data;
      if (!cur || !cur.bars || !cur.bars.length) return;
      var lastD = String(cur.bars[cur.bars.length - 1].d);
      var idx = -1;
      for (var i = deep.bars.length - 1; i >= 0; i--) {
        if (String(deep.bars[i].d) === lastD) { idx = i; break; }
      }
      if (idx < 0) return;                                          // 对不上就不动，宁可不换
      cur.allBars = deep.bars.slice(0, idx + 1);
      if (cur.allBars.length > cur.bars.length) renderIndicator();
    }).catch(function () { });
  }

  /* ── B 弹窗：AI通道 + 板块反向下钻（2026-11-28，与 A 弹窗同款） ──
   * 每次 render() 后调用：标题按钮/热力容器都是新建 DOM，监听器随 DOM 重建，无需解绑。
   * 异步回调用 heatBox.isConnected 守卫：用户切周期/切股票后 DOM 已换，旧回调直接丢弃。 */
  var modalFundCb = null;
  function wireModalExtras() {
    var body = document.getElementById('kl-pop-body');
    if (!body || !state.chart) return;
    var chart = state.chart, code = state.code, nm = state.name || '';
    var opts = state.opts || {};

    /* 1) AI 通道开关（与 A 弹窗共用 localStorage kl_chan_on；叠加层 class kl-chan-ov
     *    不参与 injectFormulaOverlay 的「清除全部 .kl-fml-ov」逻辑，切副图不会冲掉） */
    var chanBtn = body.querySelector('[data-chan-btn]');
    function drawChan(on) {
      var el = document.getElementById('kl-chart-wrap');
      if (!el) return false;
      var old = el.querySelector('svg.kl-chan-ov');
      if (old && old.parentNode) old.parentNode.removeChild(old);
      if (!on) return false;
      var csvg = channelOverlaySVG(chart);
      if (!csvg) return false;
      el.insertAdjacentHTML('beforeend', csvg);
      return true;
    }
    if (chanBtn) {
      chanBtn.addEventListener('click', function () {
        var el = document.getElementById('kl-chart-wrap');
        var on = !!(el && el.querySelector('svg.kl-chan-ov'));
        var ok = drawChan(!on);
        chanBtn.classList.toggle('on', ok);
        try { localStorage.setItem('kl_chan_on', ok ? '1' : '0'); } catch (e) { }
        if (!ok && !on) chanBtn.title = 'AI通道：本窗口枢轴不足（需≥3个高/低点），未画出';
      });
      try {
        if (localStorage.getItem('kl_chan_on') === '1' && drawChan(true)) chanBtn.classList.add('on');
      } catch (e) { }
    }

    /* 2) 板块反向下钻 */
    var chipBtn = body.querySelector('[data-board-chip]');
    var heatBox = body.querySelector('[data-board-heat]');
    if (!chipBtn || !heatBox) return;
    var curBk = '', curBkName = '';
    function setChip(text, show) {
      if (!show) { chipBtn.hidden = true; chipBtn.textContent = ''; chipBtn.title = ''; return; }
      chipBtn.textContent = text; chipBtn.title = text; chipBtn.hidden = false;
    }
    function heatRow(lab, inner) {
      return '<div class="kl-heat-row"><span class="kl-heat-lab">' + lab + '</span>' + inner + '</div>';
    }
    function chipHtml(attrs, text, cls2) {
      return '<button class="kl-heat-chip' + (cls2 ? ' ' + cls2 : '') + '"' + attrs + '>' + text + '</button>';
    }
    function openBoardKline(bk, bkName) {
      window.openKlineModal(bk, bkName || '', { tables: 'all', origin: { code: code, name: nm, period: 'day' } });
    }
    function renderHeatFor(bk, bkName, isStockView) {
      curBk = bk; curBkName = bkName || '';
      loadBoardMembers().then(function (bm) {
        if (!heatBox.isConnected || curBk !== bk) return;
        var rec = bm && bm.boards && bm.boards[bk];
        if (!rec) {
          heatBox.hidden = false;
          heatBox.innerHTML = heatRow('成员热力', '<span class="kl-heat-lab">' + escapeHtml(bk.toUpperCase()) + ' 未收录成员</span>');
          return;
        }
        var members = rec.c || [];
        heatBox.hidden = false;
        heatBox.innerHTML = heatRow('成员热力', '<span class="kl-heat-lab">' + escapeHtml(bkName || rec.n || bk) + ' · ' + members.length + '只 · 涨跌加载中…</span>');
        loadCacheJson().then(function () { return fetchMemberQuotes(members); }).then(function (quotes) {
          if (!heatBox.isConnected || curBk !== bk) return;
          var cur6 = normAShare(code) || '';
          var list = members.slice(0, 120), enriched = [], i;
          for (i = 0; i < list.length; i++) {
            var c6 = String(list[i]);
            var q = quotes && quotes[c6];
            enriched.push({ c: c6, n: (q && q.name) || '', chg: (q && q.chg != null) ? q.chg : cacheMemberChg(c6) });
          }
          enriched.sort(function (a, b2) {
            if (a.chg == null && b2.chg == null) return 0;
            if (a.chg == null) return 1;
            if (b2.chg == null) return -1;
            return b2.chg - a.chg;
          });
          var cap = 40, shown = [];
          for (i = 0; i < enriched.length; i++) {
            if (i < cap || enriched[i].c === cur6) shown.push(enriched[i]);
          }
          var note = enriched.length > shown.length ? '（涨跌前' + cap + '）' : '';
          var chips = '';
          for (i = 0; i < shown.length; i++) {
            var it = shown[i];
            var cc = it.chg == null ? '' : (it.chg > 0 ? 'up' : (it.chg < 0 ? 'dn' : ''));
            if (it.c === cur6) cc += ' cur';
            var txt = (it.n ? it.n + ' ' : '') + it.c + (it.chg == null ? '' : ' ' + pct(it.chg));
            chips += chipHtml(' data-mem="' + escapeHtml(it.c) + '" title="查看K线"', escapeHtml(txt), cc);
          }
          chips += chipHtml(' data-kline="1" title="切到该板块K线"', '看板块K线 ▸');
          var html2 = heatRow('成员热力' + note, chips);
          if (isStockView) {
            var bl = stockBoards(cur6);
            if (bl.length > 1) {
              var bchips = '';
              for (i = 0; i < bl.length; i++) {
                bchips += chipHtml(' data-bk="' + escapeHtml(bl[i].bk) + '" data-bkn="' + escapeHtml(bl[i].n) + '"', escapeHtml(bl[i].n), bl[i].bk === bk ? 'on' : '');
              }
              html2 = heatRow('所属板块', bchips) + html2;
            }
          }
          heatBox.innerHTML = html2;
        });
      });
    }
    heatBox.addEventListener('click', function (e) {
      var t = e.target && e.target.closest ? e.target.closest('.kl-heat-chip') : null;
      if (!t) return;
      if (t.getAttribute('data-kline')) { openBoardKline(curBk, curBkName); return; }
      if (t.getAttribute('data-bk')) { renderHeatFor(t.getAttribute('data-bk'), t.getAttribute('data-bkn'), true); return; }
      if (t.getAttribute('data-mem')) {
        var mc = t.getAttribute('data-mem');
        window.openKlineModal(mc, '', { tables: 'all' });
      }
    });
    chipBtn.addEventListener('click', function () {
      if (opts.origin) {
        window.openKlineModal(opts.origin.code, opts.origin.name || '', { tables: 'all' });
      } else if (curBk) {
        openBoardKline(curBk, curBkName);
      }
    });
    /* fund 链兜底：board_members 未收录该股时，getFundInfo 解析出的行业板块出热力 */
    modalFundCb = function (fu) {
      if (!fu || !heatBox.isConnected) return;
      if (curBk || !fu.boardCode || !/^bk/i.test(String(fu.boardCode))) return;
      renderHeatFor(String(fu.boardCode).toLowerCase(), fu.boardName || '', true);
    };
    /* 初始化：板块视图（含 origin 返回芯片）→ 直接出成员热力；个股 → board_members 倒排 */
    if (opts.origin || /^bk/i.test(code)) {
      setChip(opts.origin ? ('← 返回 ' + (opts.origin.name || '') + ' ' + opts.origin.code) : '', !!opts.origin);
      renderHeatFor(String(code).toLowerCase(), nm, /^bk/i.test(code));
      return;
    }
    var code6 = normAShare(code) || '';
    if (!code6) return;
    loadBoardMembers().then(function (bm) {
      if (!heatBox.isConnected) return;
      var bl = bm ? stockBoards(code6) : [];
      if (!bl.length) return;   // 未收录 → 等 fund 链兜底（modalFundCb）
      bl.sort(function (a, b2) { return (a.t === 'industry' ? 0 : 1) - (b2.t === 'industry' ? 0 : 1); });
      renderHeatFor(bl[0].bk, bl[0].n, true);
    });
  }

  function render() {

    var body = document.getElementById('kl-pop-body');

    if (!body) return;

    var bars = state.data && state.data.bars;

    var name = state.name || (state.data && state.data.name) || state.code;



    if (!bars || bars.length < 2) {

      body.innerHTML = headHtml(name) +

        '<div class="kl-err">暂无K线数据<div class="kl-errsub">可能是新股 / 已停牌 / 数据源临时不可用<br>也可点下方「东方财富行情」直接查看</div></div>' + footHtml();

      bind();

      return;

    }



    var n = bars.length, last = bars[n - 1], first = bars[0];

    var prev = bars[n - 2];

    var chg = prev && prev.c ? (last.c - prev.c) / prev.c * 100 : 0;

    var chg5 = bars.length > 6 ? (last.c - bars[n - 6].c) / bars[n - 6].c * 100 : NaN;

    var chg20 = bars.length > 21 ? (last.c - bars[n - 21].c) / bars[n - 21].c * 100 : NaN;

    var hi = -Infinity, lo = Infinity;

    for (var i = 0; i < n; i++) { if (bars[i].h > hi) hi = bars[i].h; if (bars[i].l < lo) lo = bars[i].l; }

    var upCol = '#ff5252', downCol = '#00e676';

    var cCol = chg >= 0 ? upCol : downCol;



    var html = headHtml(name);

    html += '<div class="kl-stats">' +

      statHtml('最新收盘', last.c.toFixed(2), cCol, last.d) +

      statHtml('日涨跌', pct(chg), chg >= 0 ? upCol : downCol) +

      statHtml('近5日', pct(chg5), chg5 >= 0 ? upCol : downCol) +

      statHtml('近20日', pct(chg20), chg20 >= 0 ? upCol : downCol) +

      statHtml('区间高/低', hi.toFixed(2) + ' / ' + lo.toFixed(2), '#cfd6ea', '近' + n + '根') +

      (isAShare(hex6(state.code)) ? '<div class="kl-stat" id="kl-to-stat"><b style="color:#cfd6ea">—</b><span>换手率</span></div>' : '') +

      '</div>';

    html += '<div class="kl-tabs">' +

      tab('day', '日K') + tab('week', '周K') + tab('month', '月K') +
      tab('15m', '15分') + tab('30m', '30分') + tab('60m', '60分') +

      '<span style="margin-left:auto;font-size:.72em;color:#6b7494;align-self:center">' +

      (state.period === 'day' ? '日线·前复权' : (state.period === 'week' ? '周线·前复权' :
        (state.period === 'month' ? '月线·前复权' : (state.period === '15m' ? '15分钟·前复权' :
          (state.period === '30m' ? '30分钟·前复权' : '60分钟·前复权'))))) +

      '</span></div>';

    html += '<div class="kl-chart" id="kl-chart-wrap">' +

      (state.chart ? state.chart.svg : '') +

      '<div class="kl-tip" id="kl-tipbox"></div></div>';
    // 主图下方：通达信「箱体操盘 + 四合一副图」独立面板（由 kline_indicator.js 渲染）
    html += '<div class="kl-board-heat" data-board-heat hidden></div>';
    html += '<div class="kl-sub-label">' + (state.opts && state.opts.tables === 'all'
      ? '副图（四合一 / 缠论 / 寒梅傲雪 / 钱龙风格线 / MACD / 大观顾蓝）· 点标签切换'
      : '箱体操盘 · 四合一副图（MACD/量比/换手率/RSI + 箱体/买卖点）') + '</div>';
    html += '<div class="kl-sub" id="kl-sub-wrap"></div>';

    var mv = function (k) { return ma(bars, k, n - 1); };

    html += '<div class="kl-legend">' +

      '<em><i style="background:#ffb74d"></i>MA5 ' + (mv(5) ? mv(5).toFixed(2) : '—') + '</em>' +

      '<em><i style="background:#4dd0e1"></i>MA10 ' + (mv(10) ? mv(10).toFixed(2) : '—') + '</em>' +

      '<em><i style="background:#b07cf0"></i>MA20 ' + (mv(20) ? mv(20).toFixed(2) : '—') + '</em>' +

      '<em><i style="background:#ff5252"></i>红涨</em><em><i style="background:#00e676"></i>绿跌</em>' +

      '</div>';

    var perLabel = state.period === 'day' ? '日K·前复权'

      : (state.period === 'week' ? '周K·前复权' :
        (state.period === 'month' ? '月K·前复权' :
          (state.period === '15m' ? '15分钟K·前复权' :
            (state.period === '30m' ? '30分钟K·前复权' : '60分钟K·前复权'))));

    html += '<div class="kl-note">蜡烛=' + perLabel +

      ' · 橙线=MA5 · 虚线=最新收盘 · 悬停查看单根开高低收/换手率</div>';

    html += footHtml();

    body.innerHTML = html;

    bind();

    updateTurnoverStat();

    renderIndicator();

    wireModalExtras();


    // 钩子：渲染完毕后通知调用方，让调用方可以注入侧栏 / 额外数据；未定义此函数则完全无影响（保持向后兼容）。
    if (typeof window.__KLINE_POPUP_RENDERED__ === 'function') {
      try { window.__KLINE_POPUP_RENDERED__(body, state.code, state.name); }
      catch (e) { window.console && window.console.warn && window.console.warn('[kline_popup] rendered hook:', e); }
    }
  }



    /* ── A类清单：弹窗一键收藏，回测平台「A类」列表读取同一 localStorage（同源共享） ── */

  var ACLASS_KEY = 'vibe_aclass';

  function aclassList() {

    try { var v = JSON.parse(localStorage.getItem(ACLASS_KEY) || '[]'); return Array.isArray(v) ? v : []; }

    catch (e) { return []; }

  }

  function aclassCode(code) {

    var c = String(code || state.code || '');

    var m = c.match(/(\d{6})$/);          /* sh600000 / 600000 → 600000；非A股返回 null */

    return m ? m[1] : null;

  }

  function syncAcBtn() {

    var btn = document.getElementById('kl-acbtn');

    if (!btn) return;

    var pure = aclassCode();

    if (!pure) { btn.style.display = 'none'; return; }   /* 非A股/指数：隐藏收藏钮 */

    var on = aclassList().some(function (s) { return s.code === pure; });

    btn.style.display = '';

    btn.textContent = on ? '★' : '☆';

    btn.style.color = on ? '#ffd400' : '';

    btn.title = on ? '移出A类清单（当前 ' + aclassList().length + ' 只）' : '加入A类清单（回测平台「A类」列表）';

  }

  window.klToggleAclass = function () {

    var pure = aclassCode();

    if (!pure) return;

    var name = state.name || (state.data && state.data.name) || pure;

    var list = aclassList();

    var i = -1;

    for (var k = 0; k < list.length; k++) { if (list[k].code === pure) { i = k; break; } }

    if (i >= 0) list.splice(i, 1);

    else list.unshift({ code: pure, name: name, ts: new Date().toISOString().slice(0, 10) });

    try { localStorage.setItem(ACLASS_KEY, JSON.stringify(list)); } catch (e) { return; }

    syncAcBtn();

  };

function headHtml(name) {

    var mc = hex6(state.code);

    setTimeout(function () { applyMarginBadges(); syncAcBtn(); }, 0);

    return '<div class="kl-head"><h3>' + name + '</h3>' +

      '<span class="kl-code">' + mc + '</span>' +

      '<span class="kl-margin" data-margin-code="' + mc + '" hidden title="融资融券标的">融</span>' +

      '<span class="kl-live">K线弹窗</span>' +

      '<button class="kl-fsbtn" id="kl-acbtn" title="加入A类清单（回测平台「A类」列表）" onclick="klToggleAclass()">☆</button>' +

      '<button class="kl-fsbtn" data-chan-btn title="AI通道：枢轴回归自动画通道（开关）">AI通道</button>' +

      '<button class="kl-board-chip" data-board-chip hidden></button>' +

      '<button class="kl-fsbtn" title="全屏" onclick="klToggleFullscreen(this)">⛶</button>' +

      '<button class="kl-close" title="关闭" onclick="closeKlineModal()">✕</button></div>';

  }



  // 加载态（保留日/周/月切换，避免切换时闪一下「暂无数据」）

  function loading(label) {

    var body = document.getElementById('kl-pop-body');

    if (!body) return;

    body.innerHTML = headHtml(state.name || state.code) +

      '<div class="kl-tabs">' + tab('day', '日K') + tab('week', '周K') + tab('month', '月K') +
      tab('15m', '15分') + tab('30m', '30分') + tab('60m', '60分') + '</div>' +

      '<div class="kl-loading"><div class="kl-spin"></div>' + (label || '正在获取K线…') + '</div>' + footHtml();

    bind();

  }

  function tab(p, label) {

    return '<button class="kl-tab' + (state.period === p ? ' on' : '') + '" data-kl-period="' + p + '">' + label + '</button>';

  }

  function footHtml() {

    return '<div class="kl-foot">' +

      '<a class="kl-btn" href="' + emUrl(state.code) + '" target="_blank" rel="noopener">东方财富行情 ↗</a>' +

      '<button class="kl-btn ghost" onclick="closeKlineModal()">关闭</button>' +

      '<span class="kl-warn">红涨绿跌（A股习惯）<br>仅供研究，不构成投资建议</span></div>';

  }



  function bind() {

    var body = document.getElementById('kl-pop-body');

    if (!body) return;

    var tabs = body.querySelectorAll('[data-kl-period]');

    for (var i = 0; i < tabs.length; i++) {

      tabs[i].addEventListener('click', function () {

        var p = this.getAttribute('data-kl-period');

        if (p === state.period) return;

        state.period = p;

        state.chart = null;

        state.data = null;

        loading('正在获取' + (p === 'day' ? '日K' : (p === 'week' ? '周K' : '月K')) + '…');

        loadAndRender();

      });

    }

    bindCrosshair();

  }



  function bindCrosshair() {

    var wrap = document.getElementById('kl-chart-wrap');

    var tip = document.getElementById('kl-tipbox');

    if (!wrap || !tip || !state.chart || !state.chart.svg) return;

    var svg = wrap.querySelector('svg');

    var cross = svg && svg.querySelector('#kl-cross');

    var cx = svg && svg.querySelector('#kl-cx');

    var cy = svg && svg.querySelector('#kl-cy');

    if (!svg || !cross || !cx || !cy || !state.chart.slot) return;

    var bars = state.chart.bars;

    var n = bars.length;



    function hide() { tip.style.display = 'none'; cross.style.display = 'none'; }

    wrap.addEventListener('mouseleave', hide);

    wrap.addEventListener('mousemove', function (e) {

      var r = svg.getBoundingClientRect();

      if (!r.width) return;

      var x = (e.clientX - r.left) / r.width * W;      // 还原到 viewBox 坐标

      var y = (e.clientY - r.top) / r.height * H;

      var idx = Math.floor((x - PL) / state.chart.slot);

      if (idx < 0) idx = 0; if (idx > n - 1) idx = n - 1;

      var b = bars[idx];

      if (!b) { hide(); return; }

      cross.style.display = '';

      cx.setAttribute('x1', state.chart.px(idx).toFixed(1));

      cx.setAttribute('x2', state.chart.px(idx).toFixed(1));

      cy.setAttribute('y1', y.toFixed(1));

      cy.setAttribute('y2', y.toFixed(1));



      var pc = idx > 0 && bars[idx - 1].c ? (b.c - bars[idx - 1].c) / bars[idx - 1].c * 100 : 0;

      var col = pc >= 0 ? '#ff5252' : '#00e676';

      tip.innerHTML =

        '<b>' + b.d + '</b><br>' +

        '<i>开</i>' + b.o.toFixed(2) + '　<i>高</i>' + b.h.toFixed(2) + '<br>' +

        '<i>低</i>' + b.l.toFixed(2) + '　<i>收</i><b style="color:' + col + '">' + b.c.toFixed(2) + '</b><br>' +

        '<i>涨跌</i><b style="color:' + col + '">' + pct(pc) + '</b><br>' +

        '<i>量</i>' + volStr(b.v, state.toInfo) +

        (toPctStr(b.v, state.toInfo) ? '　<i>换手</i>' + toPctStr(b.v, state.toInfo) : '');

      tip.style.display = 'block';

      var px = e.clientX - r.left, py = e.clientY - r.top;

      var tw = tip.offsetWidth, th = tip.offsetHeight;

      tip.style.left = Math.min(Math.max(6, px + 14), Math.max(6, r.width - tw - 6)) + 'px';

      tip.style.top = Math.min(Math.max(6, py - th - 10), Math.max(6, r.height - th - 6)) + 'px';

    });

  }



  function loadAndRender() {

    var code = state.code, period = state.period;

    getKline(code, period).then(function (res) {

      if (code !== state.code || period !== state.period) return;   // 期间用户切了别的

      state.data = res;

      state.chart = res && res.bars && res.bars.length >= 2 ? buildChart(res.bars) : null;

      render();

      // 日线历史不足（例如命中只存 30 根的 kline_cache.json）：后台补拉长历史专供指标计算。
      // 主图仍用即时可得的短序列先画出来，不阻塞；长历史到达后只刷新副图。
      if (res && period === 'day' && res.bars && res.bars.length >= 2 &&
        res.bars.length < (CFG.historyBars || 0)) {
        fetchHistoryForIndicator(code, period);
      }

      // 异步取流通股本（换手率）：到达后校准量单位并刷新指标卡与浮层
      if (res && res.bars && res.bars.length >= 2 && isAShare(hex6(code))) {
        getTurnoverInfo(code).then(function (info) {
          if (state.code !== code) return;
          if (info) {
            calibFactor(info, res.bars[res.bars.length - 1].v);
            state.toInfo = info;
            updateTurnoverStat();
            renderIndicator();   // 流通股本到达后刷新副图（换手率依赖它）
          }
        });
      }

    });

  }



  function open(code, name, opts) {

    code = String(code || '').trim();

    if (!isAShare(code) && !isSym(code)) return false;      // 美股 / 非A股：不做K线弹窗

    ensureModal();

    state.code = code;

    state.name = name || '';

    var mopts = Object.assign({}, CFG.defaultOpts || {}, opts || {});   // 页面级默认（CFG.defaultOpts，如 king 系 A版 tables:'all'）+ 调用方覆盖
    state.opts = Object.keys(mopts).length ? mopts : null;   // 调用方附加选项（如 { tables:'all' } 要全量副图标签）；不传则维持默认阉割版

    state.period = 'day';

    state.data = null;

    state.chart = null;

    state.toInfo = null;

    var ov = document.getElementById('kl-pop-overlay');

    ov.classList.add('show');

    // 每次打开都回到常规尺寸（避免上次的全屏状态残留）
    ov.classList.remove('kl-fs');

    var pnl = document.getElementById('kl-pop-body');

    if (pnl) pnl.classList.remove('kl-fs');

    loading();

    loadAndRender();

    return true;

  }

  window.openKlineModal = open;

  window.showKline = open;

  /* ── 全站统一入口路由 ──────────────────────────────────────────────
   * A股（6 位 / sh|sz|bj 前缀）、东财板块（BK）→ 本弹窗；
   * 其它代码（gb_dji / hf_ / int_ / b_ / hk 等全球市场、期货、外汇）→ 旧弹窗兜底
   * （markets 的全球市场表数据源不同，属「特殊要求的K线」）。
   * 盗火线走 openKlineModal，不受此处影响。
   */
  window.openKline = function (code, name, opts) {
    var c = String(code == null ? '' : code).trim();
    if (/^\d{6}$/.test(c) || /^(sh|sz|bj)\d{6}$/i.test(c) || /^bk\d{4,6}$/i.test(c)) { open(c, name, opts); return true; }
    if (typeof window.__KGP_OPEN__ === 'function') { window.__KGP_OPEN__(c, name); return true; }
    return false;
  };

  window.KlinePopup = { open: window.openKline, openModal: open, isSupported: function (code) { var c = String(code == null ? '' : code).trim(); return /^\d{6}$/.test(c) || /^(sh|sz|bj)\d{6}$/i.test(c) || /^bk\d{4,6}$/i.test(c); } };

  /* 暴露统一的「融」判定与点亮逻辑，供其他页面（如 strong.html 内嵌弹窗 dhx-head）复用，
   * 避免两套实现漂移：主站 B 模板（kl-head）走内部直接调用，strong.html 的 dhx-head 走 window 复用同一份。 */
  window.getMarginFlag = getMarginFlag;
  window.applyMarginBadges = applyMarginBadges;

  /* 面板全屏切换：弹窗（.kl-pop）与 /k 内联面板（[data-kl-panel]）共用 */
  window.klToggleFullscreen = function (btn) {
    var panel = (btn && btn.closest) ? btn.closest('.kl-pop') : null;
    if (panel) {
      var on = panel.classList.toggle('kl-fs');
      var ov = document.getElementById('kl-pop-overlay');
      if (ov) ov.classList.toggle('kl-fs', on);
      if (btn) { btn.textContent = on ? '⤡' : '⛶'; btn.title = on ? '还原' : '全屏'; }
      return on;
    }
    var host = (btn && btn.closest) ? btn.closest('[data-kl-panel]') : null;
    if (host) {
      var on2 = host.classList.toggle('kl-fs');
      if (btn) { btn.textContent = on2 ? '⤡' : '⛶'; btn.title = on2 ? '还原' : '全屏'; }
      return on2;
    }
    return false;
  };



  /* ───────────────── 嵌入模式：把 K 线直接渲染进调用方指定的容器 ───────────────── */

  // 用法：renderKlineInto(containerEl, code, name)

  //   复用本文件的四级兜底取数 + buildChart 手绘，但不开独立弹窗，

  //   适合把 K 线嵌到其它页面已有的弹窗里（如升速排行的个股弹窗）。

  window.renderKlineInto = function (container, code, name) {

    code = String(code || '').trim();

    if (!container) return;

    if (!isAShare(code) && !isSym(code)) {

      container.innerHTML = '<div class="empty">非A股代码，无K线数据</div>';

      return;

    }

    container.innerHTML = '<div class="kl-loading"><div class="kl-spin"></div>加载K线…</div>';

    getKline(code, 'day').then(function (res) {

      if (!res || !res.bars || res.bars.length < 2) {

        container.innerHTML = '<div class="empty">暂无K线数据（新股 / 停牌 / 数据源暂不可达）</div>';

        return;

      }

      var chart = buildChart(res.bars);

      // 换手率：异步取流通股本，到达后挂到 chart 上（十字光标闭包每次读取，无需重渲染）
      if (isAShare(hex6(code))) {
        getTurnoverInfo(code).then(function (info) {
          if (info) { calibFactor(info, res.bars[res.bars.length - 1].v); chart.toInfo = info; }
        });
      }

      container.innerHTML = '<div class="kl-chart" style="margin:6px 0 0">' + chart.svg +

        '<div class="kl-tip" data-tip></div></div>';

      bindEmbedCrosshair(container, chart);

    });

  };



  /* ───────── 页面内联面板：主图 + 通达信副图（供 /k 独立页调用） ─────────
   * 与弹窗同一条取数链路（含 420 根历史 + 缓存补拉），但不开弹窗，上下结构直接铺在容器里。
   * 返回 Promise<boolean>。
   */

  /* 内联面板渲染代次计数器：切换周期/根数时自增，用于丢弃上一代渲染的迟到异步回调。 */
  var klPanelSeq = 0;

  window.renderKlinePanelInto = function (container, code, opts) {

    opts = opts || {};

    var period = (opts.period === 'week' || opts.period === 'month' || isMin(opts.period)) ? opts.period : 'day';

    code = String(code || '').trim();

    if (!container) return Promise.resolve(false);

    if (!isAShare(code) && !isSym(code) && !/^bk\d{4,6}$/i.test(code)) {
      container.innerHTML = '<div class="empty">代码无法识别（A股 6 位数字 / sh600000 / BK 板块代码）</div>';
      return Promise.resolve(false);
    }

    container.innerHTML = '<div class="kl-loading"><div class="kl-spin"></div>加载K线…</div>';

    // 渲染代次：每次进入都自增。异步回调（换手率/指数/长历史）回来时若代次已变，
    // 说明用户已经切到别的周期/根数 → 丢弃这次迟到回调，避免旧数据覆盖新面板。
    var mySeq = ++klPanelSeq;

    return getKline(code, period).then(function (res) {

      if (mySeq !== klPanelSeq) return false;   // 期间已切换 → 丢弃

      if (!res || !res.bars || res.bars.length < 2) {
        container.innerHTML = '<div class="empty">暂无K线数据（新股 / 停牌 / 数据源暂不可达）</div>';
        return false;
      }

      var nm = (res.name || opts.name || '').trim();

      // 显示根数：本页可传 displayBars（默认用 CFG.bars，下限 30，支持 60 根短窗口）；all = 指标计算用的全量历史
      var all = (res.allBars && res.allBars.length >= 2) ? res.allBars : res.bars;

      var showN = Math.max(30, Math.min(opts.displayBars || CFG.bars, all.length));

      var bars = all.slice(-showN);

      var chart = buildChart(bars);

      function setSub(html) { var w = container.querySelector('[data-sub]'); if (w) w.innerHTML = html; }

      var pTitle = period === 'day' ? '日线' : (period === 'week' ? '周线' :
        (period === 'month' ? '月线' : (period === '15m' ? '15分钟' :
          (period === '30m' ? '30分钟' : '60分钟'))));

      container.setAttribute('data-kl-panel', '1');

      container.innerHTML =
        '<div class="kl-embed-title">' + (nm ? '<b>' + escapeHtml(nm) + '</b> ' : '') + '<span>' + escapeHtml(code) + '</span>' +
        '<span class="kl-margin" data-margin-code="' + escapeHtml(String(code)) + '" hidden title="融资融券标的">融</span><em>' + pTitle + ' · ' + bars.length + '根</em>' +
        '<button class="kl-fsbtn" data-chan-btn title="AI通道：枢轴回归自动画通道（开关）" style="margin-left:auto">AI通道</button>' +
        '<button class="kl-board-chip" data-board-chip hidden></button>' +
        '<button class="kl-fsbtn" title="全屏" onclick="klToggleFullscreen(this)">⛶ 全屏</button></div>' +
        '<div class="kl-chart" id="kl-embed-chart">' + chart.svg + '<div class="kl-tip" data-tip></div></div>' +
        '<div class="kl-board-heat" data-board-heat hidden></div>' +
        '<div class="kl-sub-label" data-sub-label>箱体操盘 · 四合一副图（MACD/量比/换手率/RSI）</div>' +
        '<div class="kl-sub" data-sub></div>';

      bindEmbedCrosshair(container, chart);

      setTimeout(function () { applyMarginBadges(container); }, 0);

      // ── 标签联动图表（仅 A 内联面板）：副图+表格整体标签化（引擎 renderTabbedSub，
      //    纯 CSS 切换 Tab1 四合一 / Tab2 箱体操盘WM / Tab3 寒梅傲雪 的 pane+表格）。
      //    切换只改「K线下方的副图区」；主图固定只保留箱体标识（箱顶/箱底），不叠加任何公式线。
      var curTab = 0, curInd = null;
      var SUB_LABELS = [
        '箱体操盘 · 四合一副图（MACD/量比/换手率/RSI）',
        '缠论 · 笔线/中枢/买卖点/圆弧/止盈/★擒妖量拉升',
        '寒梅傲雪 · 忘川/腾龙/伏虎 + 潮汐RSI',
        '钱龙风警线 · HDY风险值/生命线/控盘线/买卖圆点',
        'MACD · 前大后小金叉就搞，前高后低放量就跑',
        '大明真图 · 趋势/跃龙门/街道村道带/足迹河道/主趋势带/伏妖猎手/开天之剑'
      ];
      function applyOverlay(t) {
        if (!curInd) return;
        var el = container.querySelector('#kl-embed-chart');
        // 主图固定只画箱体标识；切换标签只换下方副图区，主图不叠加公式线
        try { injectBoxOverlay(el, chart, curInd); } catch (e) { /* 叠加失败不阻塞主图 */ }
        var lb = container.querySelector('[data-sub-label]');
        if (lb && SUB_LABELS[t]) lb.textContent = SUB_LABELS[t];
      }
      // 周期切换会重建面板内容，但 container 监听器只挂一次；经 container 转发到最新闭包
      container.__klApplyView = applyOverlay;
      if (!container.getAttribute('data-kl-tabwired')) {
        container.setAttribute('data-kl-tabwired', '1');
        container.addEventListener('change', function (e) {
          var t = e.target;
          if (!t || t.type !== 'radio' || String(t.name || '').indexOf('klt') !== 0) return;
          var idx = parseInt(String(t.id).split('_').pop(), 10) - 1;
          if (idx >= 0 && typeof container.__klApplyView === 'function') container.__klApplyView(idx);
        });
      }

      /* ── AI 通道开关（A 弹窗，2026-11-28） ──
       * 默认关。叠加层用独立 class（kl-chan-ov），不参与 injectFormulaOverlay 的
       * 「清除全部 .kl-fml-ov」逻辑，切副图标签/异步刷新都不会把它冲掉。 */
      var chanBtn = container.querySelector('[data-chan-btn]');
      function toggleChannel() {
        var el = container.querySelector('#kl-embed-chart');
        if (!el) return;
        var on = !!el.querySelector('svg.kl-chan-ov');
        var old = el.querySelector('svg.kl-chan-ov');
        if (old && old.parentNode) old.parentNode.removeChild(old);
        if (chanBtn) chanBtn.classList.toggle('on', !on);
        try { localStorage.setItem('kl_chan_on', !on ? '1' : '0'); } catch (e) { }
        if (!on) {
          var csvg = channelOverlaySVG(chart);
          if (csvg) el.insertAdjacentHTML('beforeend', csvg);
          else if (chanBtn) { chanBtn.classList.remove('on'); chanBtn.title = 'AI通道：本窗口枢轴不足（需≥3个高/低点），未画出'; }
        }
      }
      if (chanBtn) {
        chanBtn.addEventListener('click', toggleChannel);
        // 开关状态跨面板重建保留（周期/根数切换、板块↔个股切换后自动恢复）
        try {
          if (localStorage.getItem('kl_chan_on') === '1') {
            var el0 = container.querySelector('#kl-embed-chart'), s0 = channelOverlaySVG(chart);
            if (el0 && s0) { el0.insertAdjacentHTML('beforeend', s0); chanBtn.classList.add('on'); }
          }
        } catch (e) { }
      }

      /* ── 板块反向下钻（A 弹窗，2026-11-28） ──
       * 个股视图：board_members.json 倒排 → 所属板块(行业+概念) chips + 默认板块成员涨跌热力格
       *           + 标题「板块 ▸K」芯片（点开板块K线，origin 记录原个股便于返回）。
       * 板块视图（opts.origin 存在）：标题芯片变「← 返回原个股」，热力格直接显示本板块成员。
       * 成员涨跌走 push2 ulist 批量（前 80 只一次请求），失败回落 kline_cache.json 尾两根收盘。 */
      var chipBtn = container.querySelector('[data-board-chip]');
      var heatBox = container.querySelector('[data-board-heat]');
      var curBk = '', curBkName = '';
      function setChip(text, show) {
        if (!chipBtn) return;
        if (!show) { chipBtn.hidden = true; chipBtn.textContent = ''; chipBtn.title = ''; return; }
        chipBtn.textContent = text;
        chipBtn.title = text;
        chipBtn.hidden = false;
      }
      function openBoardKline(bk, bkName) {
        window.renderKlinePanelInto(container, bk, {
          period: 'day', tables: 'all', name: bkName || '',
          origin: { code: code, name: nm, period: period }
        });
      }
      function heatRow(lab, inner) {
        return '<div class="kl-heat-row"><span class="kl-heat-lab">' + lab + '</span>' + inner + '</div>';
      }
      function chipHtml(attrs, text, cls2) {
        return '<button class="kl-heat-chip' + (cls2 ? ' ' + cls2 : '') + '"' + attrs + '>' + text + '</button>';
      }
      function renderHeatFor(bk, bkName, isStockView) {
        curBk = bk; curBkName = bkName || '';
        if (!heatBox) return;
        loadBoardMembers().then(function (bm) {
          if (mySeq !== klPanelSeq || curBk !== bk) return;
          var rec = bm && bm.boards && bm.boards[bk];
          if (!rec) {
            heatBox.hidden = false;
            heatBox.innerHTML = heatRow('成员热力', '<span class="kl-heat-lab">' + escapeHtml(bk.toUpperCase()) + ' 未收录成员</span>');
            return;
          }
          var members = rec.c || [];
          heatBox.hidden = false;
          heatBox.innerHTML = heatRow('成员热力', '<span class="kl-heat-lab">' + escapeHtml(bkName || rec.n || bk) + ' · ' + members.length + '只 · 涨跌加载中…</span>');
          loadCacheJson().then(function () { return fetchMemberQuotes(members); }).then(function (quotes) {
            if (mySeq !== klPanelSeq || curBk !== bk) return;
            var cur6 = normAShare(code) || '';
            var list = members.slice(0, 120), enriched = [], i;
            for (i = 0; i < list.length; i++) {
              var c6 = String(list[i]);
              var q = quotes && quotes[c6];
              enriched.push({ c: c6, n: (q && q.name) || '', chg: (q && q.chg != null) ? q.chg : cacheMemberChg(c6) });
            }
            enriched.sort(function (a, b2) {
              if (a.chg == null && b2.chg == null) return 0;
              if (a.chg == null) return 1;
              if (b2.chg == null) return -1;
              return b2.chg - a.chg;
            });
            // 涨跌前 40 只入列；当前查看的个股即便排在后面也强制保留
            var cap = 40, shown = [];
            for (i = 0; i < enriched.length; i++) {
              if (i < cap || enriched[i].c === cur6) shown.push(enriched[i]);
            }
            var note = enriched.length > shown.length ? '（涨跌前' + cap + '）' : '';
            var chips = '';
            for (i = 0; i < shown.length; i++) {
              var it = shown[i];
              var cc = it.chg == null ? '' : (it.chg > 0 ? 'up' : (it.chg < 0 ? 'dn' : ''));
              if (it.c === cur6) cc += ' cur';
              var txt = (it.n ? it.n + ' ' : '') + it.c + (it.chg == null ? '' : ' ' + pct(it.chg));
              chips += chipHtml(' data-mem="' + escapeHtml(it.c) + '" title="查看K线"', escapeHtml(txt), cc);
            }
            chips += chipHtml(' data-kline="1" title="切到该板块K线"', '看板块K线 ▸');
            var html2 = heatRow('成员热力' + note, chips);
            if (isStockView) {
              var bl = stockBoards(cur6);
              if (bl.length > 1) {
                var bchips = '';
                for (i = 0; i < bl.length; i++) {
                  bchips += chipHtml(' data-bk="' + escapeHtml(bl[i].bk) + '" data-bkn="' + escapeHtml(bl[i].n) + '"', escapeHtml(bl[i].n), bl[i].bk === bk ? 'on' : '');
                }
                html2 = heatRow('所属板块', bchips) + html2;
              }
            }
            heatBox.innerHTML = html2;
          });
        });
      }
      if (heatBox) {
        heatBox.addEventListener('click', function (e) {
          var t = e.target && e.target.closest ? e.target.closest('.kl-heat-chip') : null;
          if (!t) return;
          if (t.getAttribute('data-kline')) { openBoardKline(curBk, curBkName); return; }
          if (t.getAttribute('data-bk')) { renderHeatFor(t.getAttribute('data-bk'), t.getAttribute('data-bkn'), true); return; }
          if (t.getAttribute('data-mem')) {
            var mc = t.getAttribute('data-mem');
            window.renderKlinePanelInto(container, mc, { period: period, tables: 'all', origin: /^bk/i.test(code) ? opts.origin : undefined });
          }
        });
      }
      if (chipBtn) {
        chipBtn.addEventListener('click', function () {
          if (opts.origin) {
            window.renderKlinePanelInto(container, opts.origin.code, { period: opts.origin.period || 'day', tables: 'all' });
          } else if (curBk) {
            openBoardKline(curBk, curBkName);
          }
        });
      }
      // fund 链兜底：board_members 未收录该股时，用 getFundInfo 解析出的行业板块出热力
      function onFundReady(fu) {
        if (!fu || mySeq !== klPanelSeq) return;
        if (curBk || !fu.boardCode || !/^bk/i.test(String(fu.boardCode))) return;
        renderHeatFor(String(fu.boardCode).toLowerCase(), fu.boardName || '', true);
      }
      // 初始化：个股 → board_members 倒排；板块 → 直接出成员热力 + 返回芯片
      (function initBoardDrill() {
        if (opts.origin || /^bk/i.test(code)) {
          var bkKey = String(code).toLowerCase();
          setChip(opts.origin ? ('← 返回 ' + (opts.origin.name || '') + ' ' + opts.origin.code) : '', !!opts.origin);
          renderHeatFor(bkKey, nm, /^bk/i.test(code));
          return;
        }
        var code6 = normAShare(code) || '';
        if (!code6) return;
        loadBoardMembers().then(function (bm) {
          if (mySeq !== klPanelSeq) return;
          var bl = bm ? stockBoards(code6) : [];
          if (!bl.length) return;   // board_members 未收录 → 等 fund 链兜底（onFundReady）
          bl.sort(function (a, b2) { return (a.t === 'industry' ? 0 : 1) - (b2.t === 'industry' ? 0 : 1); });
          renderHeatFor(bl[0].bk, bl[0].n, true);
        });
      })();

      var idxBars = null;   // 智能解盘：大盘指数原始日K（每次渲染按当前 all 重新对齐；取不到则 null → 引擎按条件成立处理）

      /* 副图重绘调度：把「引擎就绪 / 换手率到位 / 大盘指数到位 / 补拉长历史」多次触发合并成一次。
       * 原因：这些异步源几乎同时到位，原实现每触发一次就跑一遍 O(n²) 的 compute（420根日线单次≈600ms），
       * 一次切换可累积 4~6 次重算，主线程被连续长任务占满 → 页面看起来「卡住」。
       * 同时用「渲染代次」守卫丢弃过期渲染的迟到回调，避免旧面板覆盖新面板。 */
      var paintPending = false;
      function paintNow() {
        paintPending = false;
        if (mySeq !== klPanelSeq) return;   // 已切换到别的渲染 → 丢弃
        paintSub();
      }
      function schedulePaint() {
        if (paintPending) return;
        paintPending = true;
        // 先让浏览器把主图画出来，再做重计算：rAF 回调在绘制前执行，
        // 其中的 setTimeout 任务会排到本次绘制之后 → 主图先可见，副图随后补齐。
        if (typeof window.requestAnimationFrame === 'function') {
          window.requestAnimationFrame(function () { setTimeout(paintNow, 0); });
          setTimeout(paintNow, 800);   // 兜底：页面在后台时 rAF 被节流，800ms 后直接跑
        } else {
          setTimeout(paintNow, 0);
        }
      }

      function paintSub() {
        if (!window.TDXIndicator) return;
        try {
          var idxCArr = idxBars ? alignIdxClose(idxBars, all) : null;
          // 缓存键覆盖 compute 的全部输入：代码|周期|序列指纹|换手率指纹|大盘指数指纹|名称。
          // 切「根数」时这些输入完全不变 → 直接命中，只重新 trim，避免重复跑 O(n²) 的 compute。
          var ckey = [code, period, indSeriesSig(all), indTurnoverSig(chart.toInfo), indIdxSig(idxCArr), nm].join('|');
          var raw = indCacheGet(ckey);
          if (!raw) {
            raw = window.TDXIndicator.compute(all, chart.toInfo, nm, idxCArr);
            indCacheSet(ckey, raw);
          }
          // 浅拷贝：renderTabbedSub 会往 ind 上追加 score 字段，浅拷贝可隔离渲染副作用，
          // 保证缓存里的原始结果不被写脏（trim 本身不改入参，已实测）。
          var ind = Object.assign({}, raw);
          if (window.TDXIndicator.trim && all.length > bars.length) {
            ind = window.TDXIndicator.trim(ind, bars.length);
          }
          curInd = ind;
          // ── P1 只读回调（2026-11-12）：把引擎结果暴露给「缠论结构」面板做八门自检。
          //    纯增量、惰性触发；未定义该回调时完全无影响，不修改 ind、不改任何公式、不抽共享 helper。
          //    ctx 带 code/period 供调用方丢弃过期代次的迟到回调（异步源会多次触发 paintSub）。
          if (typeof window.__KLINE_IND_READY__ === 'function') {
            try {
              window.__KLINE_IND_READY__(ind, {
                code: code, period: period, shown: bars.length, all: all.length, name: nm
              });
            } catch (e) { /* 回调异常不得影响副图渲染 */ }
          }
          // AI 简评：行业/业绩两段异步补（技术面立刻出，到位后只刷新卡片）
          ind.fund = fundPlaceholder(code);
          if (typeof window.TDXIndicator.renderTabbedSub === 'function' && opts.tables !== 'current') {
            // A（/k 独立页等内联面板）= 全量版：副图+表格整体标签化（四合一/缠论/寒梅傲雪/钱龙风警线）
            setSub(window.TDXIndicator.renderTabbedSub(ind));
          } else {
            setSub(window.TDXIndicator.render(ind, { tables: opts.tables === 'current' ? 'current' : 'all' }));
          }
          loadFundFor(container, code, ind, onFundReady);
          if (typeof container.__klApplyView === 'function') container.__klApplyView(curTab);
        } catch (e) {
          setSub('<div class="kl-note">副图计算异常：' + (e && e.message ? e.message : e) + '</div>');
        }
      }

      // 智能解盘需要 DSLX=C/INDEXC（相对大盘强度）：异步取对应大盘指数，到了再重绘一次。
      // 非阻塞 + 失败静默：取不到就保持 idxCArr=null（引擎按「DSLX≥DSLX1 成立」处理并在表格里标注），主图不受影响。
      //
      // ── 异步输入就绪屏障 ──
      // 「换手率(流通股本) / 大盘指数 / 补拉长历史」三个源会先后到达，每到达一次就触发一次
      // 整段重算。compute 是 O(n²)（420 根日线单次 ≈600ms），叠加后主线程被连续长任务占满，
      // 浏览器连主图都来不及绘制 → 表现为「切换后长时间无反应」。
      // 这里把三个源汇总成一个就绪信号：全部到位后只算一次；超过 ASYNC_WAIT_MS 仍未齐则先算一次，
      // 迟到者再补一次（保证换手率线最终一定补上）。
      var asyncJobs = [];

      (function () {
        try {
          var isym = marketIndexSym(code);
          if (!isym) return;
          asyncJobs.push(getKline(isym, period).then(function (r) {
            if (!r || !r.bars || !r.bars.length) return;
            idxBars = r.bars;
          }).catch(function () { }));
        } catch (e) { /* 忽略：指数取数失败不影响主图 */ }
      })();

      // 流通股本（换手率）异步到达后挂到 chart 上供十字光标读取
      if (isAShare(hex6(code))) {
        asyncJobs.push(getTurnoverInfo(code).then(function (info) {
          if (info) {
            calibFactor(info, bars[bars.length - 1].v);
            chart.toInfo = info;
          }
        }).catch(function () { }));
      }

      // 日线历史不足（命中缓存）时补拉长历史
      if (period === 'day' && all.length < (CFG.historyBars || 0)) {
        asyncJobs.push(fromTencent(code, period).then(function (deep) {
          if (!deep || !deep.bars || deep.bars.length < 2) return;
          var lastD = String(bars[bars.length - 1].d), idx = -1;
          for (var i = deep.bars.length - 1; i >= 0; i--) {
            if (String(deep.bars[i].d) === lastD) { idx = i; break; }
          }
          if (idx < 0) return;
          all = deep.bars.slice(0, idx + 1);
          res.allBars = all;
        }).catch(function () { }));
      }

      // 指标引擎就绪（首次访问要下载 310KB 引擎脚本）
      asyncJobs.push(ensureIndicator().then(function () { }));

      /* 等异步输入就绪（有上限）→ 只做一次指标计算。
       * 这里的等待是「空闲等待」而非阻塞：主图 SVG 在上面已经写进容器，
       * 浏览器可在等待期间把主图绘制出来，用户能先看到 K 线，再等副图补齐。 */
      var ASYNC_WAIT_MS = 450;
      var waitCap = new Promise(function (resolve) { setTimeout(resolve, ASYNC_WAIT_MS); });
      Promise.race([Promise.all(asyncJobs), waitCap]).then(function () {
        schedulePaint();
      }).catch(function () { schedulePaint(); });

      return true;

    });

  };

  function escapeHtml(s) {
    return String(s).replace(/[&<>"]/g, function (c) {
      return c === '&' ? '&amp;' : c === '<' ? '&lt;' : c === '>' ? '&gt;' : '&quot;';
    });
  }



  // 通用：把任意 bars（[{d,o,h,l,c,v}, ...]，d=YYYY-MM-DD）按本弹窗同款样式渲染进指定容器。

  // 供全球指数/贵金属弹窗（kline_global_popup.js）复用：东财拉数据 + 本文件手绘 SVG。

  window.renderKlineBarsInto = function (container, bars, period) {

    if (!container) return false;

    if (!bars || bars.length < 2) {

      container.innerHTML = '<div class="empty">暂无K线数据</div>';

      return false;

    }

    var bs = (period && period !== 'day') ? aggBars(bars, period) : bars;

    if (!bs || bs.length < 2) {

      container.innerHTML = '<div class="empty">该周期数据不足</div>';

      return false;

    }

    var chart = buildChart(bs);

    container.innerHTML = '<div class="kl-chart" style="margin:6px 0 0">' + chart.svg +

      '<div class="kl-tip" data-tip></div></div>';

    bindEmbedCrosshair(container, chart);

    return true;

  };



  // 嵌入容器的十字光标（作用域限定在 container 内，避免与独立弹窗的全局 id 冲突）

  function bindEmbedCrosshair(container, chart) {

    var wrap = container.querySelector('.kl-chart');

    var tip = container.querySelector('[data-tip]');

    var svg = wrap && wrap.querySelector('svg');

    var cross = svg && svg.querySelector('#kl-cross');

    var cx = svg && svg.querySelector('#kl-cx');

    var cy = svg && svg.querySelector('#kl-cy');

    if (!svg || !cross || !cx || !cy || !chart.slot) return;

    var bars = chart.bars, n = bars.length;

    function hide() { if (tip) tip.style.display = 'none'; cross.style.display = 'none'; }

    wrap.addEventListener('mouseleave', hide);

    wrap.addEventListener('mousemove', function (e) {

      var r = svg.getBoundingClientRect();

      if (!r.width) return;

      var x = (e.clientX - r.left) / r.width * W;

      var idx = Math.floor((x - PL) / chart.slot);

      if (idx < 0) idx = 0; if (idx > n - 1) idx = n - 1;

      var b = bars[idx];

      if (!b) { hide(); return; }

      cross.style.display = '';

      cx.setAttribute('x1', chart.px(idx).toFixed(1));

      cx.setAttribute('x2', chart.px(idx).toFixed(1));

      var my = (e.clientY - r.top) / r.height * H;

      cy.setAttribute('y1', my.toFixed(1));

      cy.setAttribute('y2', my.toFixed(1));

      var pc = idx > 0 && bars[idx - 1].c ? (b.c - bars[idx - 1].c) / bars[idx - 1].c * 100 : 0;

      var col = pc >= 0 ? '#ff5252' : '#00e676';

      if (tip) {

        tip.innerHTML = '<b>' + b.d + '</b><br>' +

          '<i>开</i>' + b.o.toFixed(2) + '　<i>高</i>' + b.h.toFixed(2) + '<br>' +

          '<i>低</i>' + b.l.toFixed(2) + '　<i>收</i><b style="color:' + col + '">' + b.c.toFixed(2) + '</b><br>' +

          '<i>涨跌</i><b style="color:' + col + '">' + pct(pc) + '</b><br>' +

          '<i>量</i>' + volStr(b.v, chart.toInfo) +

          (toPctStr(b.v, chart.toInfo) ? '　<i>换手</i>' + toPctStr(b.v, chart.toInfo) : '');

        tip.style.display = 'block';

        var px = e.clientX - r.left, py = e.clientY - r.top, tw = tip.offsetWidth, th = tip.offsetHeight;

        tip.style.left = Math.min(Math.max(6, px + 14), Math.max(6, r.width - tw - 6)) + 'px';

        tip.style.top = Math.min(Math.max(6, py - th - 10), Math.max(6, r.height - th - 6)) + 'px';

      }

    });

  }



  /* ────────────────────────── 取值与事件委托 ────────────────────────── */



  function matches(el, sels) {

    if (!el || el.nodeType !== 1) return null;

    for (var i = 0; i < sels.length; i++) {

      if (el.matches && el.matches(sels[i])) return el;

    }

    return null;

  }

  function closestAny(el, sels) {

    var node = el;

    while (node && node.nodeType === 1) {

      var hit = matches(node, sels);

      if (hit) return hit;

      node = node.parentElement;

    }

    return null;

  }

  function isExcluded(el) {

    return !!closestAny(el, CFG.excludeSelectors);

  }



  function pickCode(row, clicked) {

    // 优先：显式完整符号（指数 / ETF 等），命中即用，避免与个股 6 位代码冲突

    var node = clicked || row;

    while (node && node.nodeType === 1) {

      var sa = node.getAttribute && node.getAttribute('data-kline-sym');

      if (sa && isSym(sa)) return sa;

      if (node === row) break;

      node = node.parentElement;

    }

    var dc = row.getAttribute('data-kline-code') || row.getAttribute('data-code') || '';

    if (isAShare(dc)) return dc;

    var holder = row.querySelector('.picks-code, .stock-code, td:first-child');

    if (holder) {

      var m = (holder.textContent || '').match(/(\d{6})/);

      if (m) return m[1];

    }

    var a = (clicked && clicked.closest && clicked.closest('a[href]')) || row.querySelector('a[href]');

    if (a) {

      var m2 = (a.getAttribute('href') || '').match(/(\d{6})/);

      if (m2) return m2[1];

    }

    var m3 = (row.textContent || '').match(/(\d{6})/);

    return m3 ? m3[1] : '';

  }



  function pickName(row, code) {

    var el = row.querySelector('.stock-name, .picks-code, td:nth-child(2)');

    var t = el ? (el.textContent || '') : '';

    t = t.replace(code, '').replace(/[+\-]?\d+(\.\d+)?%/g, '').trim();

    return t;

  }



  function onClick(e) {

    if (e.defaultPrevented) return;

    if (e.button !== 0 && e.button !== undefined) return;

    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;   // 允许新窗口打开

    var trig = closestAny(e.target, CFG.triggerSelectors);

    if (!trig) return;

    if (isExcluded(trig)) return;

    var row = closestAny(trig, CFG.rowSelectors) || trig.parentElement;

    if (!row) return;

    var code = pickCode(row, trig);

    if (!isAShare(code) && !isSym(code)) return; // 关键：非6位数字/非完整符号（含美股）直接放行原链接

    e.preventDefault();

    e.stopPropagation();

    // 名称兜底：慢热板块标签 / 指数卡片等没有 .stock-name 列时，优先用 data-kline-name

    var name = pickName(row, code);

    if (!name) {

      var nm = (trig.getAttribute && trig.getAttribute('data-kline-name')) || '';

      if (!nm && trig.closest) {

        var p = trig.closest('[data-kline-name]');

        if (p) nm = p.getAttribute('data-kline-name') || '';

      }

      if (nm) name = nm;

    }

    open(code, name);

  }



  // 让可点击的行有 hover 反馈 + 提示（不依赖重复渲染）

  function decorate() {

    var rows = document.querySelectorAll(CFG.rowSelectors.join(','));

    for (var i = 0; i < rows.length; i++) {

      var r = rows[i];

      if (isExcluded(r)) { r.classList.remove('kl-clickable'); continue; }

      if (!/^\d{6}$/.test(pickCode(r, null))) continue;

      if (!r.classList.contains('kl-clickable')) r.classList.add('kl-clickable');

      r.setAttribute('data-kline-hint', '1');

    }

  }



  function boot() {

    injectStyle();

    ensureModal();

    document.addEventListener('click', onClick, true);

    document.addEventListener('keydown', function (e) {

      if (e.key === 'Escape' || e.keyCode === 27) close();

    });

    // 提示文案（hover 时补 title，避免重复渲染时反复写 DOM）

    document.addEventListener('mouseover', function (e) {

      var trig = closestAny(e.target, CFG.triggerSelectors);

      if (!trig || isExcluded(trig)) return;

      var row = closestAny(trig, CFG.rowSelectors);

      if (!row) return;

      if (!row.getAttribute('data-kl-titled')) {

        row.setAttribute('data-kl-titled', '1');

        if (!row.getAttribute('title')) row.setAttribute('title', CFG.hint);

      }

    });

    // 数据是异步渲染的：低频巡检给新出现的行加可点击标记

    decorate();

    setInterval(decorate, 4000);

    window.addEventListener('load', decorate);

  }



  if (document.readyState === 'loading') {

    document.addEventListener('DOMContentLoaded', boot);

  } else {

    boot();

  }

})();

