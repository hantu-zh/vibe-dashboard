(function () {
  "use strict";

  var CACHE = {};

  function q(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;" }[c];
    });
  }
  function pct(x) {
    var n = Number(x);
    return isFinite(n) ? (n * 100).toFixed(2) + "%" : "—";
  }
  function num(x, d) {
    var n = Number(x);
    return isFinite(n) ? n.toFixed(d == null ? 2 : d) : "—";
  }

  function normalize(raw) {
    var s = String(raw == null ? "" : raw).trim().toLowerCase();
    var m = s.match(/(?:sh|sz|bj)?(\d{6})/);
    if (!m) return null;
    var c = m[1];
    var full = m[0].slice(0, 2);
    if (full !== "sh" && full !== "sz" && full !== "bj") {
      full = /^(60|68|9)/.test(c) ? "sh" : (/^(4|8|92)/.test(c) ? "bj" : "sz");
    }
    return { code6: c, full: full + c };
  }

  function fetchJSON(path) {
    if (CACHE[path]) return CACHE[path];
    CACHE[path] = fetch(path + "?cb=" + Date.now())
      .then(function (r) { return r.ok ? r.json() : null; })
      .catch(function () { return null; });
    return CACHE[path];
  }

  function loadKline(full) {
    return new Promise(function (resolve) {
      var vn = "__SR_K_" + full + "_" + Date.now();
      var script = document.createElement("script");
      var done = false;
      var timer = setTimeout(function () { finish(null); }, 7000);

      function finish(arr) {
        if (done) return;
        done = true;
        clearTimeout(timer);
        try { window[vn] = undefined; } catch (e) {}
        if (script.parentNode) script.parentNode.removeChild(script);
        resolve(arr || null);
      }

      script.src = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=" +
        full + ",day,,,320,qfq&_var=" + vn;
      script.onload = function () {
        try {
          var o = window[vn];
          var node = o && o.data && o.data[full];
          var rows = node && (node.qfqday || node.day);
          if (!Array.isArray(rows)) return finish(null);
          var out = rows.map(function (r) {
            return {
              date: String(r[0] || ""), open: Number(r[1]), close: Number(r[2]),
              high: Number(r[3]), low: Number(r[4]), volume: Number(r[5])
            };
          }).filter(function (r) { return isFinite(r.close) && r.close > 0; });
          finish(out.length ? out : null);
        } catch (e) { finish(null); }
      };
      script.onerror = function () { finish(null); };
      document.head.appendChild(script);
    });
  }

  function klineSummary(arr) {
    if (!arr || arr.length < 2) return null;
    var last = arr[arr.length - 1];
    var prev = arr[arr.length - 2];
    function ma(n) {
      if (arr.length < n) return null;
      var s = 0;
      for (var i = arr.length - n; i < arr.length; i++) s += arr[i].close;
      return s / n;
    }
    var r5 = arr.length >= 6 ? (last.close / arr[arr.length - 6].close - 1) : null;
    return {
      date: last.date,
      close: last.close,
      change: prev.close ? (last.close / prev.close - 1) : null,
      ret5: r5,
      ma20: ma(20),
      ma60: ma(60)
    };
  }

  function findHits(report, code6) {
    var out = [];
    ((report && report.strategies) || []).forEach(function (s) {
      ((s.latest_signals) || []).forEach(function (x) {
        if (String(x.code || "").slice(-6) === code6) {
          out.push({ strategy: s, signal: x });
        }
      });
    });
    return out;
  }

  function findAudit(text, code6) {
    var lines = String(text || "").trim().split("\n").filter(Boolean);
    var hit = null;
    lines.forEach(function (line) {
      try {
        var a = JSON.parse(line);
        if (String(a.target || "").indexOf(code6) >= 0) hit = a;
      } catch (e) {}
    });
    return hit;
  }

  function findDragon(dragon, code6) {
    var hits = [];
    (((dragon && dragon.days) || [])).forEach(function (d) {
      Object.keys(d).forEach(function (k) {
        var arr = d[k];
        if (!Array.isArray(arr)) return;
        arr.forEach(function (x) {
          if (String(x.code || "").slice(-6) === code6) {
            hits.push({ date: d.date, group: k, type: x.type, pct: x.pct, name: x.name });
          }
        });
      });
    });
    return hits;
  }

  function findPicks(picks, code6) {
    var out = [];
    ["records", "recent60"].forEach(function (k) {
      ((picks && picks[k]) || []).forEach(function (x) {
        if (String(x.code || "").slice(-6) === code6) {
          out.push({ bucket: k, date: x.date, close: x.close, vol_ratio: x.vol_ratio, name: x.name });
        }
      });
    });
    return out;
  }

  function sec(n, title, body) {
    return '<div class="sr-sec"><div class="sr-h"><span class="sr-n">' + n + '</span>' + esc(title) + '</div><div class="sr-b">' + body + '</div></div>';
  }
  function kv(k, v) {
    return '<div class="sr-kv"><span>' + esc(k) + '</span><b>' + esc(v) + '</b></div>';
  }
  function list(items, empty) {
    if (!items || !items.length) return '<div class="sr-empty">' + esc(empty || "暂无") + '</div>';
    return '<ul class="sr-list">' + items.map(function (x) { return '<li>' + x + '</li>'; }).join("") + '</ul>';
  }

  function openK(code, name) {
    var w = (window.parent && window.parent !== window) ? window.parent : window;
    if (w.openKlineModal) w.openKlineModal(code, name || "", { tables: "all" });
    else if (w.openKline) w.openKline(code, name || "", { tables: "all" });
  }

  function render(data, input) {
    var norm = normalize(input);
    if (!norm) {
      q("srStatus").textContent = "代码格式不对，请输入 6 位代码，如 300199";
      q("srStatus").className = "sr-status bad";
      q("srOut").innerHTML = "";
      return;
    }

    q("srStatus").textContent = "正在汇总 " + norm.full + " …";
    q("srStatus").className = "sr-status";

    var report = data.report || {};
    var dragon = data.dragon || {};
    var picks = data.picks || {};
    var breadth = data.breadth || {};
    var market = data.market || {};
    var audit = data.audit || "";

    Promise.all([
      loadKline(norm.full),
      Promise.resolve()
    ]).then(function (res) {
      var k = klineSummary(res[0]);
      var hits = findHits(report, norm.code6);
      var auditHit = findAudit(audit, norm.code6);
      var dHits = findDragon(dragon, norm.code6);
      var pHits = findPicks(picks, norm.code6);
      var name = "";
      if (hits.length) name = hits[0].signal.name || "";
      if (!name && dHits.length) name = dHits[0].name || "";
      if (!name && pHits.length) name = pHits[0].name || "";
      var close = k ? k.close : (hits.length ? hits[0].signal.close : (pHits.length ? pHits[0].close : null));

      var h1 = kv("代码", norm.full) + kv("名称", name || "未识别") +
        kv("最新收盘", close == null ? "—" : num(close)) +
        kv("当日涨跌", k ? pct(k.change) : "—") +
        kv("数据日期", k ? k.date : (hits.length ? hits[0].signal.date : (picks.data_date || "—")));

      var h2 = list(hits.map(function (h) {
        return '<b>' + esc(h.strategy.name) + '</b> · ' + esc(h.signal.date) +
          ' · 收盘 ' + num(h.signal.close) + ' · 策略 ' + esc(h.strategy.status) +
          '（' + esc(h.strategy.score) + ' 分）';
      }), "当前策略报告未命中该股。");

      var h3 = hits.length ? list(hits.map(function (h) {
        var c = h.strategy.contract || {};
        return '<b>' + esc(h.strategy.name) + '</b> · 仓位上限 ' + pct(h.strategy.position_cap) +
          ' · 周期 ' + esc(c.timeframe || "—") + ' · 入场 ' + esc(c.entry_rule || "—") +
          ' · 出场 ' + esc(c.exit_rule || "—");
      }), "无策略背景。") : '<div class="sr-empty">未命中任何策略，因此没有策略级背景。</div>';

      var tech = [];
      if (k) {
        tech.push(kv("MA20", k.ma20 == null ? "—" : num(k.ma20)));
        tech.push(kv("MA60", k.ma60 == null ? "—" : num(k.ma60)));
        tech.push(kv("近5日", pct(k.ret5)));
        tech.push(kv("均线位置", k.ma20 == null ? "—" : (k.close > k.ma20 ? "收盘在 MA20 上方" : "收盘在 MA20 下方")));
      } else {
        tech.push('<div class="sr-empty">K线数据未加载，弹窗内仍可查看。</div>');
      }
      tech.push('<button class="sr-open" onclick="SR.openK(\'' + norm.full + '\',\'' + esc(name) + '\')">打开 B 版 K线（含中枢 / 笔 / 买卖点）</button>');
      var h4 = tech.join("");

      var ev = [];
      if (dHits.length) ev.push('龙虎榜命中：' + dHits.map(function (x) { return esc(x.date) + ' ' + esc(x.group) + ' ' + esc(x.type || "上榜"); }).join("；"));
      else ev.push('龙虎榜：当前清单未命中');
      if (pHits.length) ev.push('月线池命中：' + pHits.map(function (x) { return esc(x.date) + ' 收盘 ' + num(x.close) + (x.vol_ratio ? ' 量比 ' + num(x.vol_ratio) : ""); }).join("；"));
      else ev.push('月线池：当前清单未命中');
      ev.push('市场温度：' + esc(breadth.level || "—") + '（' + esc(breadth.score == null ? "—" : breadth.score) + '）');
      var sectors = (market.sectors || []).slice(0, 3).map(function (s) { return esc(s.name || "板块") + ' ' + (isFinite(Number(s.chg)) ? num(s.chg) + '%' : esc(s.zdf || s.bd_zdf || "—")); });
      ev.push('领涨板块：' + (sectors.length ? sectors.join("；") : "暂无数据"));
      var h5 = list(ev, "暂无证据");

      var conf, confSrc, cap, status;
      if (auditHit) {
        conf = Number(auditHit.confidence);
        confSrc = '审计记录 ' + (auditHit.id || "—");
      } else if (hits.length) {
        var sum = hits.reduce(function (a, h) { return a + (Number(h.strategy.score) || 0); }, 0);
        conf = Math.min(0.95, sum / hits.length / 100);
        confSrc = '策略综合分映射（非个股胜率）';
      } else {
        conf = 0;
        confSrc = '未命中策略';
      }
      cap = hits.length ? Math.min.apply(null, hits.map(function (h) { return Number(h.strategy.position_cap) || 0; })) : 0;
      status = hits.length ? "观察" : "未命中";
      var h6 = kv("治理状态", status) + kv("置信度", isFinite(conf) ? pct(conf) : "—") +
        kv("置信度来源", confSrc) + kv("建议仓位上限", pct(cap)) +
        kv("审计编号", auditHit ? (auditHit.id || "—") : "本次未写入") +
        '<div class="sr-note">策略级统计，不构成个股买卖建议；置信度仅用于校准与仓位约束。</div>';

      q("srOut").innerHTML =
        '<div class="sr-meta">报告对象 <b>' + esc(norm.full) + '</b> · 生成 ' + esc(new Date().toLocaleString("zh-CN", { hour12: false })) +
        ' · 数据源 strategy_lab / king / jinlin / breadth / market</div>' +
        sec("1", "身份与行情", h1) + sec("2", "命中信号", h2) + sec("3", "策略背景", h3) +
        sec("4", "技术图", h4) + sec("5", "证据链", h5) + sec("6", "治理结论", h6);
      q("srStatus").textContent = "已生成 " + norm.full + " 的六段报告";
      q("srStatus").className = "sr-status ok";
    }).catch(function (e) {
      q("srStatus").textContent = "报告生成失败：" + (e && e.message ? e.message : "未知错误");
      q("srStatus").className = "sr-status bad";
    });
  }

  function generate() {
    var input = q("srCode") ? q("srCode").value : "";
    if (!input || !String(input).trim()) {
      q("srStatus").textContent = "请输入股票代码";
      q("srStatus").className = "sr-status bad";
      return;
    }
    q("srStatus").textContent = "加载数据…";
    q("srStatus").className = "sr-status";
    Promise.all([
      fetchJSON("strategy_lab/report.json"),
      fetchJSON("breadth_snapshot.json"),
      fetchJSON("market_review.json"),
      fetchJSON("jinlin_dragon.json"),
      fetchJSON("king/picks.json"),
      fetch("strategy_lab/audit.jsonl?cb=" + Date.now()).then(function (r) { return r.ok ? r.text() : ""; }).catch(function () { return ""; })
    ]).then(function (a) {
      render({
        report: a[0], breadth: a[1], market: a[2], dragon: a[3], picks: a[4], audit: a[5]
      }, input);
    });
  }

  function boot() {
    if (!q("srCode") || !q("srOut")) return;
    q("srBtn").addEventListener("click", generate);
    q("srCode").addEventListener("keydown", function (e) { if (e.key === "Enter") generate(); });
  }

  window.SR = { generate: generate, openK: openK, normalize: normalize };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
