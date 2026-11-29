# -*- coding: utf-8 -*-
"""M4（多策略版）：把多个 L1 回测结果渲染成自包含 HTML 报告页（暗色 / 涨红跌绿）。

输入：out/{strategy}_signals.csv（run_all.py 产物，威震天/盗火线/四周新高各一份）
输出：out_deploy/backtest.html（单文件，PNG 以 base64 内嵌；与线上 backtest_report.html 多策略回测相互独立）

用法： python gen_page.py
"""
import base64
import io
import json
import os
import sys
import time

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C
from report import _stats, portfolio_daily_returns, _mdd
from forward_returns import load_klines
from strategies import STRATEGIES, seg_axes

OUT = C.OUT_DIR
DEPLOY_DIR = os.path.join(C.BASE, "out_deploy")

RED = "#f85149"      # 涨（A股惯例）
GREEN = "#3fb950"    # 跌
INK = "#c9d1d9"
MUTED = "#8b949e"


def _cls(v):
    if v is None or (isinstance(v, float) and v != v):
        return "<td>—</td>"
    c = RED if v > 0 else (GREEN if v < 0 else INK)
    return f'<td style="color:{c}">{v:+.2f}</td>'


def render_equity_png(enriched, store):
    """英文标签净值曲线：组合红、基准灰虚线。返回 base64（无则 None）。"""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception as e:
        print("matplotlib 不可用:", e)
        return None
    fig, ax = plt.subplots(figsize=(11, 4.6), facecolor="#11151c")
    ax.set_facecolor("#11151c")
    drew = False
    for N in [10, 20]:
        ds, pr = portfolio_daily_returns(enriched, store, N)
        if not len(pr):
            continue
        cum = np.cumprod(1 + pr)
        ax.plot(pd.to_datetime(ds), cum, color=RED if N == 10 else "#ff9b98",
                lw=1.6, label=f"Portfolio (equal-weight, hold {N}d)")
        drew = True
    if not drew:
        plt.close(fig)
        return None
    bp = os.path.join(C.DATA_BENCH, "399006.csv")
    if os.path.exists(bp):
        b = pd.read_csv(bp)
        ds, _ = portfolio_daily_returns(enriched, store, 10)
        if len(ds):
            d0 = pd.to_datetime(b["date"].astype(str))
            mask = (d0 >= pd.to_datetime(ds[0])) & (d0 <= pd.to_datetime(ds[-1]))
            bc = b["close"].to_numpy(dtype=float)[mask.values]
            if len(bc) > 1:
                ax.plot(d0[mask], bc / bc[0], color=MUTED, lw=1.2, ls="--",
                        label="Benchmark 399006", alpha=0.85)
    ax.set_title("L1 Backtest - Portfolio Equity (Convention A, equal-weight)", color="#e6edf3", fontsize=13)
    ax.set_xlabel("Date", color=MUTED)
    ax.set_ylabel("Cumulative return (x)", color=MUTED)
    ax.tick_params(colors=MUTED)
    for s in ax.spines.values():
        s.set_color("#30363d")
    ax.grid(alpha=0.25, color="#30363d")
    leg = ax.legend(facecolor="#161b22", edgecolor="#30363d")
    for t in leg.get_texts():
        t.set_color("#c9d1d9")
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=110, facecolor="#11151c")
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode()


def main_rows(sig, store):
    rows = ""
    for conv, fcol, bcol in [("A · 信号日收盘买", "fwdA", "benchA"), ("B · 次日开盘买", "fwdB", "benchB")]:
        for N in C.HOLDING_N:
            s, b = sig[fcol + f"_{N}"], sig[bcol + f"_{N}"]
            st = _stats(s, conv)
            excess = float((s - b).mean() * 100) if s.notna().any() and b.notna().any() else float("nan")
            mdd = "—"
            if conv.startswith("A"):
                _, pr = portfolio_daily_returns(sig, store, N)
                mdd = f"{_mdd(pr) * 100:.1f}" if len(pr) else "—"
            rows += (
                f"<tr><td class='sname'>{conv}</td><td>{N}</td><td>{st.get('样本','—')}</td>"
                f"<td>{st.get('胜率%','—')}</td>"
                + _cls(st.get("均值%")) + _cls(st.get("中位%"))
                + _cls(st.get("P10%")) + _cls(st.get("P90%"))
                + f"<td>{st.get('盈亏比','—')}</td>" + _cls(round(excess, 2) if excess == excess else None)
                + f"<td>{mdd}</td></tr>")
    return rows


def add_env_column(sig):
    """给 sig 加 env 列：信号日创业板指是否在 MA250 上方（与 report.py 2.3 同口径）。"""
    bp = os.path.join(C.DATA_BENCH, "399006.csv")
    if not os.path.exists(bp):
        return sig
    b = pd.read_csv(bp)
    s_close = pd.Series(b["close"].to_numpy(dtype=float),
                        index=pd.to_datetime(b["date"].astype(str)))
    ma = s_close.rolling(250, min_periods=120).mean()
    d = pd.to_datetime(sig["date_D"])
    uniq = pd.DatetimeIndex(sorted(d.unique()))          # 信号日期去重后再做 asof 对齐
    idx = s_close.index.union(uniq).sort_values()
    c = s_close.reindex(idx).ffill().reindex(uniq).to_numpy()
    m = ma.reindex(idx).ffill().reindex(uniq).to_numpy()
    env_map = {}
    for u, cc, mm in zip(uniq, c, m):
        env_map[u] = ("上方" if cc > mm else "下方") if (np.isfinite(cc) and np.isfinite(mm)) else None
    sig = sig.copy()
    sig["env"] = d.map(env_map)
    return sig


def seg_rows(sig, axes):
    out = ""
    for ai, (title, segs) in enumerate(axes, start=1):
        out += f'<h3 style="font-size:13px;color:{MUTED};margin:16px 0 8px">2.{ai} {title}</h3>'
        out += ('<table class="tbl seg"><thead><tr><th>分组</th><th>样本</th><th>胜率%</th>'
                '<th>均值%</th><th>盈亏比</th></tr></thead><tbody>')
        for lbl, mask in segs:
            m = mask.fillna(False) if hasattr(mask, "fillna") else mask
            st = _stats(sig.loc[m, "fwdA_10"], "")
            out += (f"<tr><td>{lbl}</td><td>{st.get('样本','—')}</td><td>{st.get('胜率%','—')}</td>"
                    + _cls(st.get("均值%")) + f"<td>{st.get('盈亏比','—')}</td></tr>")
        out += "</tbody></table>"
    return out


def month_bars(sig):
    mm = pd.to_datetime(sig["date_D"]).dt.strftime("%Y-%m").value_counts().sort_index()
    mx = int(mm.max()) if len(mm) else 1
    bars = ""
    for k, v in mm.items():
        bars += (f"<div class='mrow'><span class='mlabel'>{k}</span>"
                 f"<span class='mbar' style='width:{v/mx*100:.0f}%'></span>"
                 f"<span class='mval'>{v}</span></div>")
    return bars


def pane_l1(strat, sig, store):
    spec = STRATEGIES[strat]
    n_sig = len(sig)
    n_stocks = sig["code"].nunique()
    yrs = pd.to_datetime(sig["date_D"]).dt.year.value_counts().sort_index()
    span = (pd.to_datetime(sig["date_D"]).max() - pd.to_datetime(sig["date_D"]).min()).days / 365.25
    png_b64 = render_equity_png(sig, store)
    png_tag = (f"<img class='equity' src='data:image/png;base64,{png_b64}' alt='净值曲线'>"
               if png_b64 else "<p class='foot'>（净值曲线渲染失败）</p>")
    yr_chips = " ".join(f"<span class='chip'>{int(y)} 年 <b>{v}</b> 条</span>" for y, v in yrs.items())
    axes = seg_axes(strat, sig)
    seg = seg_rows(sig, axes)
    extra = spec.get("notes_extra")
    notes_extra_li = f"<li>{extra}</li>" if extra else ""
    # 除权/新股跳空剔除计数（jumps.py 检测：|日涨跌幅|>22%，超出创业板/科创板 ±20% 限制）
    mpath = os.path.join(OUT, f"{strat}_meta.json")
    jump_li = ""
    if os.path.exists(mpath):
        m = json.load(open(mpath, encoding="utf-8"))
        n_jump = m.get("excluded_jump", 0)
        n_tail = m.get("excluded_tail", 0)
        if n_jump or n_tail:
            jump_li = (
                f"<li>已剔除 <b>{n_jump}</b> 条持有期内出现<b>价格跳空</b>的信号"
                f"（|日涨跌幅|&gt;22%，超出创业板/科创板 ±20% 涨跌幅限制，属除权除息或新股上市首日，"
                f"不复权价格下的涨跌幅并非真实可交易收益）；另剔除 <b>{n_tail}</b> 条数据末尾前向期不足的信号。"
                f"净值曲线与 MDD 同样剔除了这些不可信单日收益。</li>")

    return f"""
<div id="pane-{strat}" class="pane" style="display:none">
<h2 style="margin-top:0">{spec['title']}<span class="tag">{spec['tag']}</span></h2>
<p class="sub">生成时间：{time.strftime('%Y-%m-%d %H:%M')}｜数据区间 {C.START_DATE} ~ {C.END_DATE}｜股票池：创业板 300/301 + 科创板 688｜价格口径：不复权（与生产同花顺01一致）</p>

<div class="cards">
  <div class="card"><div class="k">有效信号</div><div class="v">{n_sig}<small> 条</small></div></div>
  <div class="card"><div class="k">覆盖个股</div><div class="v">{n_stocks}<small> 只</small></div></div>
  <div class="card"><div class="k">信号密度</div><div class="v">{n_sig/max(span,0.5):.0f}<small> 条/年（全池）</small></div></div>
  <div class="card"><div class="k">回溯跨度</div><div class="v">{span:.1f}<small> 年</small></div></div>
</div>
<p style="margin:10px 0 0">{yr_chips}</p>

<h2>1. 主表：买入口径 × 持有期</h2>
<table class="tbl main11"><thead><tr>
<th>口径</th><th>N(日)</th><th>样本</th><th>胜率%</th><th>均值%</th><th>中位%</th><th>P10%</th><th>P90%</th><th>盈亏比</th><th>超额%(vs399006)</th><th>组合MDD%</th>
</tr></thead><tbody>{main_rows(sig, store)}</tbody></table>
<p class="foot">口径A＝信号日收盘价买入（乐观上界）；口径B＝次日开盘价买入（更接近可执行）。超额＝信号收益 − 创业板指同期收益。</p>

<h2>2. 分档单调性（口径A，持有10日）</h2>
{seg}

<h2>3. 组合净值曲线与信号月度分布</h2>
{png_tag}
<div style="margin-top:16px">{month_bars(sig)}</div>

<h2>4. 诚实性备注（先读这个再看结论）</h2>
<div class="notes"><ol>
<li>口径A（信号日收盘价买入）为<b>乐观上界</b>；口径B（次日开盘）更接近真实，两者差距即可执行性损耗的粗估。</li>
<li>未建模：涨跌停一字买不进、T+1 限制、滑点与手续费、止损止盈/仓位管理（L2 范围）。</li>
<li>价格为不复权口径，收益＝价格收益，未计入分红再投资（创业板/科创板分红稀疏，年化影响 &lt;0.1%）。</li>
<li>组合净值采用<b>固定名义敞口</b>口径：分母固定为全期平均活跃持仓数 P，未部署部分视为现金（收益计 0），
使逐日复利的资本基数恒定。若改用「当日平均单票收益」复利，会因活跃持仓数在窗口期/非窗口期相差可达百倍、
用不同资本基数相乘而把曲线与 MDD 严重放大（本策略族实测可从真实量级放大到 −99% 量级）。</li>
<li>分档若不单调（如某区间显著差），说明规则有效性依赖特定参数段——这正是 L3 参数高原图要回答的问题。</li>
<li>本页由本地流水线生成：日K 取自新浪/同花顺（与 baostock 不复权口径抽样零差异），换手率/成交额为「成交量÷流通股本」近似值（规则主条件仅用相对量比/相对价位，不受影响）。</li>
<li>数据末尾约 20 个交易日内发出的信号因前向期不足被剔除，故最新月份信号数偏低；分档子样本量差异大，分档结论统计力有限，以主表全样本为准。</li>
<li>组合 MDD 由上述固定敞口净值曲线算出（未做组合再平衡/去重/市值加权）。信号高度集中在特定窗口的策略
（如财报季），其「活跃持仓数」波动大，MDD 对窗口分布敏感，仅供量级参考，不应作为真实资金曲线的直接外推。</li>
{notes_extra_li}{jump_li}</ol></div>

<h2>5. 规则复刻说明</h2>
<div class="notes">
规则从生产源码 <code>{spec['rule_src']}</code> 逐行复刻（非口述版）：{spec['rule_text']}
</div>
</div>"""


def main():
    codes = json_load_universe()
    names = {}
    if os.path.exists(C.NAME_MAP_JSON):
        import json
        names = json.load(open(C.NAME_MAP_JSON, encoding="utf-8"))
    store = load_klines(codes)

    panes = ""
    for strat in STRATEGIES:
        p = os.path.join(OUT, f"{strat}_signals.csv")
        if not os.path.exists(p):
            print(f"[warn] 缺 {p}，跳过 {strat}")
            continue
        sig = pd.read_csv(p)
        sig["code"] = sig["code"].astype(str)
        sig["date_D"] = sig["date_D"].astype(str)
        sig = add_env_column(sig)
        print(f"渲染 {strat}: {len(sig)} 条信号", flush=True)
        panes += pane_l1(strat, sig, store)

    multi_pane = """
<div id="pane-multi" class="pane" style="display:none">
<h2 style="margin-top:0">🧭 多策略受控回测<span class="tag">backtest.yml 每周五 00:30 自动重新生成</span></h2>
<p class="sub">本标签内嵌展示 <code>backtest_report.html</code> 的最新版本（自动更新），也可 <a href="backtest_report.html" target="_blank" rel="noopener">新窗口打开原页 →</a></p>
<iframe src="backtest_report.html" loading="lazy" title="多策略回测报告"></iframe>
</div>"""

    tab_labels = {"multi": "🧭 多策略受控回测"}
    tab_labels.update({sid: STRATEGIES[sid]["tab_label"] + " 规则回测" for sid in STRATEGIES})
    tabs = "".join(f'<button class="tab" id="tab-{sid}">{tab_labels[sid]}</button>'
                   for sid in ["multi"] + list(STRATEGIES.keys()))
    js_order = "','".join(["multi"] + list(STRATEGIES.keys()))

    html = f"""<!doctype html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>策略回测中心 · vibe-dashboard</title>
<style>
body{{font-family:-apple-system,"Segoe UI",Roboto,"Microsoft YaHei",sans-serif;background:#0b0e14;color:{INK};margin:0;padding:24px;max-width:1180px;}}
h1{{font-size:20px;margin:0 0 4px;color:#e6edf3;}} .sub{{font-size:11px;color:{MUTED};margin:0 0 18px;}}
h2{{font-size:16px;margin:30px 0 10px;color:#e6edf3;border-left:4px solid #58a6ff;padding-left:8px;}}
.cards{{display:flex;gap:12px;flex-wrap:wrap;margin:14px 0 6px;}}
.card{{background:#11151c;border:1px solid #21262d;border-radius:10px;padding:12px 18px;min-width:130px;}}
.card .k{{font-size:11px;color:{MUTED};}} .card .v{{font-size:22px;color:#e6edf3;font-weight:700;margin-top:2px;}}
.card .v small{{font-size:11px;color:{MUTED};font-weight:400;}}
.tbl{{border-collapse:collapse;width:100%;background:#11151c;border:1px solid #21262d;font-size:13px;}}
.tbl th{{background:#161b22;color:{MUTED};padding:8px 12px;text-align:right;font-weight:600;border-bottom:2px solid #30363d;font-variant-numeric:tabular-nums;}}
.tbl td{{padding:7px 12px;text-align:right;border-bottom:1px solid #21262d;font-variant-numeric:tabular-nums;}}
.tbl th:first-child,.tbl td:first-child{{text-align:left;}}
.tbl td.sname{{text-align:left;font-weight:600;color:#e6edf3;white-space:nowrap;}}
/* 固定列宽：同页同类表格列位置完全一致，避免上下两张表同名列错位 */
.tbl.seg{{table-layout:fixed;}}
.tbl.seg th:nth-child(1),.tbl.seg td:nth-child(1){{width:46%;}}
.tbl.seg th:nth-child(n+2),.tbl.seg td:nth-child(n+2){{width:13.5%;}}
.tbl.main11{{table-layout:fixed;}}
.tbl.main11 th:nth-child(1),.tbl.main11 td:nth-child(1){{width:17%;}}
.tbl.main11 th:nth-child(2),.tbl.main11 td:nth-child(2){{width:6%;}}
.tbl.main11 th:nth-child(3),.tbl.main11 td:nth-child(3){{width:6.5%;}}
.tbl.main11 th:nth-child(4),.tbl.main11 td:nth-child(4){{width:7%;}}
.tbl.main11 th:nth-child(5),.tbl.main11 td:nth-child(5){{width:7%;}}
.tbl.main11 th:nth-child(6),.tbl.main11 td:nth-child(6){{width:7%;}}
.tbl.main11 th:nth-child(7),.tbl.main11 td:nth-child(7){{width:6.5%;}}
.tbl.main11 th:nth-child(8),.tbl.main11 td:nth-child(8){{width:6.5%;}}
.tbl.main11 th:nth-child(9),.tbl.main11 td:nth-child(9){{width:8%;}}
.tbl.main11 th:nth-child(10),.tbl.main11 td:nth-child(10){{width:14.5%;}}
.tbl.main11 th:nth-child(11),.tbl.main11 td:nth-child(11){{width:10%;}}
.tbl tr:hover td{{background:#1c2230;}}
.equity{{width:100%;border:1px solid #21262d;border-radius:10px;background:#11151c;}}
.mrow{{display:flex;align-items:center;gap:8px;margin:3px 0;font-size:12px;}}
.mlabel{{width:70px;color:{MUTED};text-align:right;}}
.mbar{{height:10px;background:linear-gradient(90deg,#58a6ff,#79c0ff);border-radius:3px;min-width:2px;}}
.mval{{color:#e6edf3;font-weight:600;}}
.notes{{background:#11151c;border:1px solid #21262d;padding:14px 18px;border-radius:8px;line-height:1.9;font-size:13px;}}
.notes li{{margin:4px 0;}}
.chip{{display:inline-block;background:#161b22;border:1px solid #30363d;border-radius:20px;padding:2px 12px;font-size:12px;color:{MUTED};margin:2px 4px 2px 0;}}
.chip b{{color:#e6edf3;}}
.foot{{color:{MUTED};font-size:12px;margin-top:16px;line-height:1.8;}}
a{{color:#58a6ff;}}
.tag{{display:inline-block;background:rgba(248,81,73,.12);border:1px solid rgba(248,81,73,.45);color:#ff9b98;border-radius:6px;padding:1px 8px;font-size:11px;margin-left:8px;}}
.tabs{{display:flex;gap:6px;margin:0 0 0;border-bottom:1px solid #21262d;flex-wrap:wrap;}}
.tab{{background:transparent;border:1px solid #21262d;border-bottom:none;color:{MUTED};padding:9px 18px;border-radius:8px 8px 0 0;cursor:pointer;font-size:13px;font-family:inherit;}}
.tab:hover{{color:#e6edf3;background:#161b22;}}
.tab.active{{color:#e6edf3;background:#11151c;border-color:#30363d;font-weight:600;position:relative;top:1px;}}
.pane{{padding-top:18px;}}
.pane iframe{{width:100%;height:calc(100vh - 240px);min-height:560px;border:1px solid #21262d;border-radius:10px;background:#0b0e14;}}
</style>
<script async src="https://01a161c1-4647-7775-a534-adb8b649f49f.spst2.com/ustat.js"></script>
</head><body>

<h1>📊 策略回测中心</h1>
<p class="sub">vibe-dashboard 回测报告：<b>威震天 / 盗火线 / 四周新高 / 高欣季度环比</b> 四套选股规则的 <b>L1 历史回测</b>（全市场历史跑批，本页生成）+ <b>多策略受控回测</b>（backtest.yml 每周五自动更新，内嵌展示最新版）。两类体系相互独立，勿混淆。</p>

<div class="tabs">
{tabs}
</div>

{multi_pane}
{panes}

<p class="foot">vibe-dashboard · 策略回测中心 · 四策略 L1 回测（新浪/同花顺日K + 东方财富业绩报表 + 本地流水线生成，规则复刻自生产源码）｜多策略回测为仓库既有体系，周五自动更新</p>

<script>
(function(){{
  var ORDER = ['{js_order}'];
  function show(t){{
    ORDER.forEach(function(id){{
      var p = document.getElementById('pane-'+id);
      var b = document.getElementById('tab-'+id);
      if(!p||!b) return;
      p.style.display = (id===t)?'block':'none';
      b.classList.toggle('active', id===t);
    }});
    try{{ history.replaceState(null,'', '#'+t); }}catch(e){{}}
  }}
  ORDER.forEach(function(id){{
    var b = document.getElementById('tab-'+id);
    if(b) b.onclick = function(){{ show(id); }};
  }});
  window.addEventListener('hashchange', function(){{
    var h = location.hash.replace('#','');
    show(ORDER.indexOf(h)>=0 ? h : 'weizhentian');
  }});
  var h = location.hash.replace('#','');
  show(ORDER.indexOf(h)>=0 ? h : 'weizhentian');
}})();
</script>
</body></html>"""

    os.makedirs(DEPLOY_DIR, exist_ok=True)
    out_path = os.path.join(DEPLOY_DIR, "backtest.html")
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(html)
    print(f"报告页 → {out_path} ({os.path.getsize(out_path)/1024:.0f} KB)")


def json_load_universe():
    import json
    return json.load(open(C.UNIVERSE_RAW, encoding="utf-8"))


if __name__ == "__main__":
    main()
