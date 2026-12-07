# -*- coding: utf-8 -*-
"""V2每日跟踪看板云端引擎（GitHub Actions 版）
================================================================
移植自 shortline_lab/daily_v2.py（管线判定逐字同口径）+ 复用 lab/engine.py 数据层。

管线（V2 口径，与回测完全一致）：
  阶段1 首板T：涨幅5-9.5%、阳线、非一字、量比>=2.5、换手5-10%、市值>=30亿
  阶段2 回踩：T+1~T+3 缩量回踩（阴/十字，守住实体一半，量<T量60%）
  阶段3 突破：回踩后1-5日放量收盘突破首板最高 → 次日开盘买入候选
状态机：待回踩 / 回踩中·待突破 / 突破确认(次日候选) / 已突破·信号已过 / 已失效

用法：python lab/daily_engine.py   → king/daily.html
输出：king/daily.html（含 king 统一导航 9 项，GitHub Pages 直接可见）。
防重：lab/daily_state.json 记录已生成过的"数据截至日"；指数末交易日未变则跳过
     （耗时约15分钟的全市场拉取不做无用功）。FORCE=1 环境变量可强制重跑。
盘中保护：交易日 15:00 前运行时，剔除当日未收盘的半根K线，绝不拿盘中数据当收盘判定。
"""
import json
import os
import sys
import time

from engine import (  # noqa: F401  数据层与口径常量全部复用
    fetch_universe, fetch_all_klines, fetch_index, http_get,
    pct, volume_ratio, turnover_pct, is_yizi, now_bj,
    CHG_MIN, CHG_MAX, VOLRATIO_MIN, TURN_MIN, TURN_MAX,
    PULL_VOL_RATIO, PULL_DAYS, BREAK_VOL_RATIO, BREAK_VS_T, MIN_MKT_CAP,
    DATALEN, KWORKERS, TZ,
)

BASE = os.path.dirname(os.path.abspath(__file__))
OUT_PATH = os.path.join(BASE, "..", "king", "daily.html")
STATE_PATH = os.path.join(BASE, "daily_state.json")
LOOKBACK_T = 10          # 首板回看交易日数（与本地 daily_v2 一致）

NAV = '''<nav class="nav">
    <a href="index.html">K线分析</a>
    <a href="sim.html">近似走势<i>找相似</i></a>
    <a href="formula_backtest.html">选股公式<i>回测优化</i></a>
    <a href="abc_pool.html">选股公式<i>ABC优化</i></a>
    <a href="index.html?tab=dragon">金鳞化龙<i>平台突破</i></a>
    <a href="strategy_backtest.html">回测平台<i>信号叠加</i></a>
    <a href="ab_signal.html">A/B 信号<i>筹码回踩</i></a>
    <a href="daily.html" class="on">每日跟踪<i>V2管线</i></a>
    <a href="paper.html">模拟盘<i>100万狙击枪</i></a>
  </nav>'''
NAV_CSS = '''<style>
.nav{display:flex;gap:8px;flex-wrap:wrap;margin:0 0 16px}
.nav a{display:inline-block;padding:9px 15px;border-radius:10px;background:#0d1424;border:1px solid #1e2740;color:#8b95b8;text-decoration:none;font-size:.85em;line-height:1.2;transition:filter .15s,color .15s,border-color .15s}
.nav a:hover{filter:brightness(1.18);color:#c6d4f0}
.nav a.on{background:linear-gradient(180deg,#1d3b66,#16294a);border-color:#2b4a7d;color:#dceaff;font-weight:600}
.nav a i{font-style:normal;font-size:.86em;color:#6b7799;margin-left:4px}
.nav a.on i{color:#8fb4e0}
@media(max-width:600px){.nav a{padding:8px 10px;font-size:.8em}}
</style>'''

# 阶段配色（深色主题）：红涨绿跌体系，候选红、回踩橙、待回踩蓝、失效灰
STAGE_STYLE = {
    "突破确认·次日候选": ("#f85149", 0),
    "回踩中·待突破": ("#f0883e", 1),
    "首板·待回踩": ("#58a6ff", 2),
    "已突破·信号已过": ("#8b949e", 3),
    "已失效·破首板低": ("#6e7681", 4),
    "已失效·窗口超时": ("#6e7681", 5),
}
STAGE_ORDER = {k: v[1] for k, v in STAGE_STYLE.items()}


def _esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ---------------------------------------------------------------- 管线判定（与 daily_v2.py 逐字同口径）

def first_board_ok(rows, i, fs, nmc):
    """V2 首板条件（与 find_signals 完全一致）。"""
    if nmc and nmc < MIN_MKT_CAP:
        return None
    t = rows[i]
    prev = rows[i - 1]
    chg = pct(t["close"], prev["close"])
    if not (CHG_MIN <= chg <= CHG_MAX):
        return None
    if t["close"] <= t["open"]:
        return None
    if is_yizi(t, prev["close"]):
        return None
    vr = volume_ratio(rows, i)
    if vr < VOLRATIO_MIN:
        return None
    to = turnover_pct(t, fs)
    if to is not None and not (TURN_MIN <= to <= TURN_MAX):
        return None
    return {"chg": round(chg, 2), "vr": round(vr, 2),
            "to": round(to, 2) if to is not None else None}


def classify(rows, i, last_idx):
    """对首板事件 rows[i] 分类管线状态。返回 (state, detail)。"""
    t = rows[i]
    t_high, t_low = t["high"], t["low"]
    mid = (t["open"] + t["close"]) / 2.0
    pull_idx = None
    broken_low = False
    for j in range(i + 1, last_idx + 1):
        p = rows[j]
        if p["close"] < t_low:
            broken_low = True
        if pull_idx is None:
            if j <= i + PULL_DAYS and not broken_low:
                if (p["close"] <= p["open"] and p["low"] >= mid
                        and p["volume"] < t["volume"] * PULL_VOL_RATIO):
                    pull_idx = j
            elif j > i + PULL_DAYS and pull_idx is None:
                if broken_low:
                    return "已失效·破首板低", {}
                return "已失效·窗口超时", {}
        if broken_low:
            return "已失效·破首板低", {}
        if pull_idx is not None:
            b0 = pull_idx + 1
            b1 = min(last_idx, pull_idx + 5)
            for b in range(b0, b1 + 1):
                brk = rows[b]
                if brk["close"] < t_low:
                    return "已失效·破首板低", {}
                if brk["close"] > t_high and not is_yizi(brk, rows[b - 1]["close"]) \
                        and brk["volume"] >= rows[pull_idx]["volume"] * BREAK_VOL_RATIO \
                        and brk["volume"] >= t["volume"] * BREAK_VS_T:
                    detail = {"pull_date": rows[pull_idx]["date"],
                              "pull_close": rows[pull_idx]["close"],
                              "break_date": brk["date"],
                              "break_close": brk["close"]}
                    return ("突破确认·次日候选" if brk["date"] == rows[last_idx]["date"]
                            else "已突破·信号已过"), detail
            if pull_idx + 5 > last_idx:
                detail = {"pull_date": rows[pull_idx]["date"],
                          "pull_close": rows[pull_idx]["close"]}
                return "回踩中·待突破", detail
            return "已失效·窗口超时", {}
    if i + PULL_DAYS > last_idx and not broken_low:
        return "首板·待回踩", {}
    return "已失效·窗口超时", {}


def build_pipeline(uni, data):
    last_date = max(r[-1]["date"] for r in data.values() if r)
    ref = max(data.values(), key=len)
    dates = [x["date"] for x in ref]
    t_start = dates[-LOOKBACK_T] if len(dates) >= LOOKBACK_T else dates[0]
    pipe = []
    for code, rows in data.items():
        s = uni.get(code, {})
        nmc = s.get("nmc", 0)
        price = s.get("price", 0)
        fs = (nmc * 1e8 / price) if price else 0
        n = len(rows)
        start_i = max(6, n - LOOKBACK_T - 2)
        for i in range(start_i, n):
            t = rows[i]
            if t["date"] < t_start:
                continue
            fb = first_board_ok(rows, i, fs, nmc)
            if not fb:
                continue
            state, detail = classify(rows, i, n - 1)
            # 数据未到全局末日的票，突破不可能成为"次日候选"（防陈旧数据误判）
            if state == "突破确认·次日候选" and rows[-1]["date"] != last_date:
                state = "已突破·信号已过"
            last = rows[-1]
            pipe.append({
                "code": code, "name": s.get("name", code),
                "nmc": nmc, "state": state,
                "t_date": t["date"], "t_chg": fb["chg"], "vr": fb["vr"],
                "to": fb["to"], "t_high": t["high"], "t_low": t["low"],
                "last_close": last["close"],
                "dist_high": round(pct(last["close"], t["high"]), 2),
                "last_vr": round(volume_ratio(rows, n - 1), 2),
                **detail,
            })
    return last_date, pipe


def sentiment(data, last_date):
    """市场快照：末交易日涨/跌停家数、昨日涨停今日平均溢价。"""
    prev_date = None
    lu_today = ld_today = 0
    prem = []
    for rows in data.values():
        if len(rows) < 2:
            continue
        k = len(rows) - 1
        if rows[k]["date"] != last_date:
            continue
        if k >= 1:
            prev_date = rows[k - 1]["date"]
            chg_t = pct(rows[k]["close"], rows[k - 1]["close"])
            if chg_t >= 9.5:
                lu_today += 1
            elif chg_t <= -9.5:
                ld_today += 1
        if k >= 2:
            chg_y = pct(rows[k - 1]["close"], rows[k - 2]["close"])
            if chg_y >= 9.5:
                prem.append(pct(rows[k]["close"], rows[k - 1]["close"]))
    avg_prem = round(sum(prem) / len(prem), 2) if prem else None
    return {"lu": lu_today, "ld": ld_today, "n_lu_yest": len(prem),
            "premium": avg_prem, "prev_date": prev_date}


def index_snapshot(idx_rows):
    """上证指数：MA5/10/20 → 多头排列 / 空头排列 / 纠缠。"""
    closes = [x["close"] for x in idx_rows]
    if len(closes) < 20:
        return ("无数据", 0, 0, 0, 0)

    def ma(nn):
        return sum(closes[-nn:]) / nn

    ma5, ma10, ma20 = ma(5), ma(10), ma(20)
    c = closes[-1]
    bull = ma5 > ma10 > ma20 and c > ma5
    bear = ma5 < ma10 < ma20 and c < ma5
    return ("多头排列" if bull else ("空头排列" if bear else "纠缠"),
            round(c, 0), round(ma5, 0), round(ma10, 0), round(ma20, 0))


def drop_partial_today(data):
    """交易日 15:00 前运行时，剔除当日未收盘的半根K线（绝不拿盘中数据当收盘判定）。"""
    now = now_bj()
    if now.hour >= 15:
        return data, False
    today = now.strftime("%Y%m%d")
    dropped = 0
    for code in list(data):
        rows = data[code]
        if rows and rows[-1]["date"] == today:
            data[code] = rows[:-1]
            dropped += 1
        if not data[code]:
            del data[code]
    return data, dropped > 0


# ---------------------------------------------------------------- 页面渲染（king 深色壳，与 paper.html 同风格）

def render(last_date, pipe, sent, idxs, n_universe):
    now = now_bj().strftime("%Y-%m-%d %H:%M")
    groups = {}
    for x in pipe:
        groups.setdefault(x["state"], []).append(x)
    order = sorted(groups, key=lambda k: STAGE_ORDER.get(k, 9))

    funnel = {"首板·待回踩": 0, "回踩中·待突破": 0, "突破确认·次日候选": 0}
    for x in pipe:
        if x["state"] in funnel:
            funnel[x["state"]] += 1
    n_invalid = sum(1 for x in pipe if x["state"].startswith("已失效"))

    sections = []
    for st in order:
        color, _ = STAGE_STYLE.get(st, ("#8b949e", 9))
        lst = sorted(groups[st], key=lambda x: -x["nmc"])
        rows = []
        for x in lst:
            note = ""
            if x["state"] == "突破确认·次日候选":
                note = "买点=次日开盘 · 硬止损线 %s" % _esc(x["t_low"])
            elif "pull_date" in x:
                note = "回踩日 %s" % _esc(x.get("pull_date", "—"))
            sym = x["code"]
            pure = sym[2:] if sym[:2].lower() in ("sh", "sz", "bj") else sym
            rows.append(
                "<tr data-kline-code='%s' data-kline-sym='%s' data-kline-name='%s' data-tag='%s'>"
                "<td><b class='stock-name'>%s</b></td><td class='stock-code'>%s</td><td>%.0f亿</td>"
                "<td>%s</td><td style='color:%s'>%+.2f%%</td>"
                "<td>%.2f</td><td>%s%%</td>"
                "<td>%.2f / %.2f</td><td style='color:%s'>%+.2f%%</td>"
                "<td>%.2f</td><td class='muted'>%s</td></tr>" % (
                    _esc(pure), _esc(sym), _esc(x["name"]), _esc(st.split("·")[-1].strip()),
                    _esc(x["name"]), _esc(sym), x["nmc"] or 0,
                    _esc(x["t_date"]),
                    "#f85149" if x["t_chg"] > 0 else ("#3fb950" if x["t_chg"] < 0 else "#8b949e"),
                    x["t_chg"],
                    x["vr"], x["to"] if x["to"] is not None else "—",
                    x["t_high"], x["t_low"],
                    "#f85149" if x["dist_high"] > 0 else ("#3fb950" if x["dist_high"] < 0 else "#8b949e"),
                    x["dist_high"], x["last_vr"], note))
        sections.append(
            "<h2 style='border-color:%s'>%s（%d）</h2>"
            "<table><tr><th>名称</th><th>代码</th><th>流通市值</th>"
            "<th>首板日</th><th>首板涨幅</th><th>首板量比</th><th>换手%%</th>"
            "<th>首板高/低</th><th>现价距首板高</th><th>最新量比</th><th>备注</th></tr>%s</table>" % (
                color, st.replace("·", " · "), len(lst),
                "".join(rows) or "<tr><td colspan='11' class='muted'>无</td></tr>"))

    def _pcolor(v):
        return "#f85149" if v > 0 else ("#3fb950" if v < 0 else "#8b949e")

    prem_txt = ("%+.2f%%" % sent["premium"]) if sent["premium"] is not None else "—"
    prem_color = _pcolor(sent["premium"] or 0)
    gate_html = ""
    if sent["premium"] is not None and sent["premium"] < 0:
        gate_html = ("<div class='note' style='border-color:#f85149;background:#2d1517'>"
                     "<b class='red'>竞价闸门预警：昨日涨停股今日平均溢价 %+.2f%% &lt; 0 —— "
                     "按铁律，次日竞价闸门直接关闸，全部候选作废。</b></div>" % sent["premium"])

    html = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>V2每日跟踪看板 · 管线状态机</title>
%(nav_css)s
<style>
:root{--bg:#0d1117;--card:#161b22;--border:#30363d;--text:#e6edf3;--muted:#8b949e;
--red:#f85149;--green:#3fb950;--accent:#58a6ff;--gold:#d29922}
*{box-sizing:border-box;margin:0;padding:0}
body{background:var(--bg);color:var(--text);font-family:-apple-system,"Microsoft YaHei",sans-serif;line-height:1.7;padding:28px 20px}
.wrap{max-width:1280px;margin:0 auto}
h1{font-size:24px;margin-bottom:6px}
.sub{color:var(--muted);font-size:13px;margin-bottom:20px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin-bottom:18px}
.card{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px 16px}
.card b{display:block;font-size:24px;color:var(--accent)} .card span{font-size:12px;color:var(--muted)}
h2{font-size:16px;margin:22px 0 10px;color:var(--text);border-left:3px solid var(--accent);padding-left:10px}
table{width:100%%;border-collapse:collapse;font-size:13px;margin:8px 0}
th,td{padding:8px 10px;text-align:left;border-bottom:1px solid var(--border)}
th{color:var(--muted);font-weight:600;background:#0d1117;white-space:nowrap}
tr:nth-child(even){background:#10161f}
.red{color:var(--red)} .green{color:var(--green)} .muted{color:var(--muted);font-size:12px}
tr[data-kline-code] td{cursor:pointer}
tr[data-kline-code]:hover{background:#1b2431}
.note{background:#161b22;border:1px dashed var(--gold);border-radius:10px;padding:14px 16px;font-size:13px;color:#c9a86b;margin:14px 0}
.foot{color:var(--muted);font-size:12px;text-align:center;margin-top:26px}
</style></head><body><div class="wrap">
%(nav)s
<h1>V2每日跟踪看板 <span style="font-size:15px;color:var(--gold)">· 首板→回踩→突破 管线</span></h1>
<div class="sub">数据截至 %(day)s ｜ V2口径：首板爆量→缩量回踩→放量突破（次日开盘买入） ｜ 红涨绿跌 ｜ GitHub Actions 自动同步 ｜ 生成 %(now)s</div>

<div class="cards">
  <div class="card"><b>%(n_uni)d</b><span>全市场在册</span></div>
  <div class="card"><b>%(n_pipe)d</b><span>管线内标的(近%(lb)d日首板)</span></div>
  <div class="card"><b style="color:#f85149">%(n_cand)d</b><span>突破确认·次日候选</span></div>
  <div class="card"><b>%(n_pull)d</b><span>回踩中·待突破</span></div>
  <div class="card"><b>%(n_wait)d</b><span>首板·待回踩</span></div>
  <div class="card"><b>%(n_invalid)d</b><span>已失效出局</span></div>
  <div class="card"><b>%(lu)d / %(ld)d</b><span>末日涨幅/跌幅≥9.5%%家数</span></div>
  <div class="card"><b style="color:%(prem_color)s">%(prem)s</b><span>昨日涨停今日溢价(%(nlu_y)d只)</span></div>
</div>

<div class="note"><b>市场快照：</b>上证 %(idx_c).0f ｜ MA5 %(ma5).0f / MA10 %(ma10).0f / MA20 %(ma20).0f → <b>%(idx_st)s</b>。
情绪规则：跌幅≥9.5%%家数&gt;5 或空头排列→空仓；涨幅≥9.5%%家数&gt;50 且指数放量上攻→才允许开仓（与回测口径一致，含20cm板深跌/深涨的近似）。溢价率&lt;0 → 次日竞价闸门关闸。</div>
%(gate)s

<h2>管线漏斗</h2>
<div class="note">近%(lb)d个交易日全市场首板（全条件）共 %(n_pipe)d 笔 → 其中回踩中 %(n_pull)d / 突破确认 %(n_cand)d / 失效 %(n_invalid)d。
V2 为收盘确认口径：<b>突破日收盘才确认，次日开盘买入</b>；盘中不追。频率参考：回测全过滤后一年约十几次信号，管线大部分时间为空属正常。</div>
%(sections)s

<div class="note">口径说明：数据为新浪日K（不复权原始量，换手率=原始量/快照流通股本）；判定与 V2 回测引擎逐字同口径；
失效=收盘跌破首板最低（硬止损线）或窗口超时（回踩T+3内未现、回踩后5日内未突破）。「已突破·信号已过」为历史突破记录（已进入模拟盘持仓/平仓流程），不再跟踪。</div>

<div class="foot">云端引擎 lab/daily_engine.py（GitHub Actions 托管）：交易日 15:35 自动生成并同步本页 ｜ 数据来自新浪公开接口 ｜ 仅供研究，不构成投资建议</div>

<script>
/* K线弹窗：本页管线表所有股票行可点击，A 版全量副图标签（与 king 全站一致） */
window.KLINE_CONFIG = {
  rowSelectors: ['table tr[data-kline-code]'],
  triggerSelectors: ['table tr[data-kline-code] td'],
  defaultOpts: { tables: 'all' },
  forceRealtimeDay: true
};
</script>
<script src="../kline_popup.js?v=20261207a" defer></script>

</div></body></html>""" % {
        "nav_css": NAV_CSS, "nav": NAV,
        "day": last_date, "now": now, "lb": LOOKBACK_T,
        "n_uni": n_universe, "n_pipe": len(pipe),
        "n_cand": funnel["突破确认·次日候选"], "n_pull": funnel["回踩中·待突破"],
        "n_wait": funnel["首板·待回踩"], "n_invalid": n_invalid,
        "lu": sent["lu"], "ld": sent["ld"],
        "nlu_y": sent["n_lu_yest"], "prem": prem_txt, "prem_color": prem_color,
        "idx_c": idxs[1], "ma5": idxs[2], "ma10": idxs[3], "ma20": idxs[4],
        "idx_st": idxs[0], "gate": gate_html,
        "sections": "".join(sections),
    }
    with open(OUT_PATH, "w", encoding="utf-8", newline="\n") as f:
        f.write(html)
    return OUT_PATH


# ---------------------------------------------------------------- 主流程

def main(force=False):
    t0 = time.time()
    force = force or bool(os.environ.get("FORCE"))
    # 廉价防重：先用指数末交易日判断（1 个请求），没到新交易日就不花 15 分钟
    idx_rows = fetch_index()
    idx_last = idx_rows[-1]["date"]
    state = {}
    if os.path.exists(STATE_PATH):
        state = json.load(open(STATE_PATH, encoding="utf-8"))
    if state.get("last_date") == idx_last and not force:
        print("[daily] 数据截至 %s 已生成过（可能为节假日/重复触发），跳过。" % idx_last)
        return
    print("[daily] 拉取全市场快照...", flush=True)
    uni = fetch_universe()
    print("[daily] universe %d 只（沪深A股，剔除ST/新股）" % len(uni), flush=True)
    print("[daily] 现拉新浪日K datalen=%d 并发%d（约12-15分钟）..." % (DATALEN, KWORKERS), flush=True)
    data, failed = fetch_all_klines(list(uni))
    if not data:
        print("[daily] 无数据，中止")
        sys.exit(1)
    data, dropped = drop_partial_today(data)
    if dropped:
        print("[daily] 盘中运行：已剔除 %d 只当日未收盘K线" % dropped, flush=True)
    last_date = max(r[-1]["date"] for r in data.values())
    print("[daily] 数据截至 %s（共 %d 只，失败 %d）" % (last_date, len(data), len(failed)), flush=True)
    if last_date != idx_last:
        print("[daily] 警告：个股末交易日(%s)与指数末交易日(%s)不一致，继续生成" % (last_date, idx_last), flush=True)
    last_date, pipe = build_pipeline(uni, data)
    sent = sentiment(data, last_date)
    idxs = index_snapshot(idx_rows)
    path = render(last_date, pipe, sent, idxs, len(uni))
    json.dump({"last_date": last_date,
               "generated": now_bj().strftime("%Y-%m-%d %H:%M"),
               "universe": len(uni)},
              open(STATE_PATH, "w", encoding="utf-8"), ensure_ascii=False)
    from collections import Counter
    print("[daily] 管线 %d 笔 %s" % (len(pipe), dict(Counter(x["state"] for x in pipe))), flush=True)
    print("[daily] 溢价 %s ｜ 指数 %s ｜ OK → %s（%.0fs）"
          % (sent["premium"], idxs[0], path, time.time() - t0), flush=True)


if __name__ == "__main__":
    main(force="--force" in sys.argv or bool(os.environ.get("FORCE")))
