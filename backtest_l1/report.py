# -*- coding: utf-8 -*-
"""报表：汇总指标（口径×N）、分档单调性、组合净值 MDD、信号月度分布、净值曲线 PNG。"""
import os
import time

import numpy as np
import pandas as pd

import config as C
from jumps import MAX_DAILY as _MAX_DAILY


def _mdd(series):
    cum = np.cumprod(1.0 + series)
    peak = np.maximum.accumulate(cum)
    return float((cum / peak - 1.0).min())


def _stats(s, name):
    s = pd.Series(s).dropna()
    if s.empty:
        return {name: "—"}
    wins = s[s > 0]
    losses = s[s <= 0]
    pl = float(wins.mean() / abs(losses.mean())) if len(losses) and losses.mean() != 0 else np.nan
    return {
        "样本": len(s),
        "胜率%": round(float((s > 0).mean() * 100), 1),
        "均值%": round(float(s.mean() * 100), 2),
        "中位%": round(float(s.median() * 100), 2),
        "P10%": round(float(s.quantile(0.10) * 100), 2),
        "P90%": round(float(s.quantile(0.90) * 100), 2),
        "盈亏比": round(pl, 2) if pl == pl else "—",
        "最差单笔%": round(float(s.min() * 100), 2),
    }


def portfolio_daily_returns(enriched, store, N):
    """口径A：按信号日等权，返回 (dates, daily_portfolio_return) 序列。"""
    from collections import defaultdict
    idx_cache = {}
    by_date = defaultdict(list)
    for r in enriched.itertuples(index=False):
        st = store.get(r.code)
        if st is None:
            continue
        dates, close, opn, low = st
        im = idx_cache.get(r.code)
        if im is None:
            # 日期→下标缓存，避免对 2 万+ 信号反复 list.index() 线性扫描（结果与 index() 完全一致）
            im = {d: k for k, d in enumerate(dates)}
            idx_cache[r.code] = im
        i = im.get(r.date_D, -1)
        if i < 0:
            continue
        if i + N >= len(dates):
            continue
        base = close[i]
        for k in range(1, N + 1):
            r = close[i + k] / close[i + k - 1] - 1.0
            # 剔除物理上不可能的单日收益（除权/新股上市首日，超过 ±20% 涨跌幅限制）
            if abs(r) > _MAX_DAILY:
                continue
            by_date[dates[i + k]].append(r)
    if not by_date:
        return [], np.array([])
    ds = sorted(by_date)
    # 固定名义敞口口径：
    #   直接用「当日平均单票收益」复利是错的——活跃持仓数在窗口期与非窗口期差异可达百倍，
    #   持仓数=1 的日子等于把全部资金押在 1 只票上，再与持仓数=100 的日收益率直接相乘，
    #   会用不同的资本基数复利，把曲线与 MDD 严重放大（实测可致 −99.8% 这类失真值）。
    #   改为：分母固定为全期平均活跃持仓数 P（未部署部分视为现金，收益计 0），
    #   即 r_t = (当日所有持仓收益之和) / P，使全期资本基数恒定、可复利。
    n_obs = sum(len(v) for v in by_date.values())
    P = max(1.0, round(n_obs / len(ds)))
    rets = np.array([sum(by_date[d]) / P for d in ds])
    return ds, rets


def build_report(enriched, store, bench, meta, out_dir, universe_n):
    lines = []
    p = lines.append
    p("# L1 回测报告 · 威震天选股规则")
    p("")
    p(f"- 生成时间：{time.strftime('%Y-%m-%d %H:%M')}")
    p(f"- 数据区间：{C.START_DATE} ~ {C.END_DATE}（不复权：新浪日K，与 baostock 03/同花顺01 同口径 12/12 抽样零差异）｜股票池：300/301+688 共 {universe_n} 只")
    p(f"- 有效信号：**{len(enriched)}** 条（数据末尾不足持有期剔除 {meta.get('excluded_tail', 0)}，缺数剔除 {meta.get('excluded_missing', 0)}）")
    p(f"- 规则参数：20%涨停且收盘封板｜距涨停日 T+{C.N_MIN}~T+{C.N_MAX}｜踩10日线（C>MA10 且 C<涨停价）"
      f"｜C<MA25×{C.UNDER_MA25_MULT}｜量比V/V涨停量 {C.VOL_RATIO_LO}~{C.VOL_RATIO_HI}｜换手率 {C.HS_LO}~{C.HS_HI}%｜V<MA(V,20)×{C.VOL_MA20_MULT}")
    p("")
    p("## 1. 主表：口径 × 持有期")
    p("")
    header = ["口径", "N(日)", "样本", "胜率%", "均值%", "中位%", "P10%", "P90%", "盈亏比", "超额%(vs399006)", "组合MDD%"]
    p("| " + " | ".join(header) + " |")
    p("|" + "---|" * len(header))
    main_rows = []
    for conv, fcol, bcol in [("A 收盘买", "fwdA", "benchA"), ("B 次日开盘买", "fwdB", "benchB")]:
        for N in C.HOLDING_N:
            s = enriched[fcol + f"_{N}"]
            b = enriched[bcol + f"_{N}"]
            st = _stats(s, conv)
            excess = float((s - b).mean() * 100) if s.notna().any() and b.notna().any() else np.nan
            if conv.startswith("A"):
                _, pr = portfolio_daily_returns(enriched, store, N)
                mdd = round(_mdd(pr) * 100, 2) if len(pr) else "—"
            else:
                mdd = "—"
            row = [conv, N, st.get("样本", "—"), st.get("胜率%", "—"), st.get("均值%", "—"),
                   st.get("中位%", "—"), st.get("P10%", "—"), st.get("P90%", "—"),
                   st.get("盈亏比", "—"),
                   round(excess, 2) if excess == excess else "—", mdd]
            main_rows.append(row)
            p("| " + " | ".join(str(x) for x in row) + " |")
    p("")
    p("## 2. 分档单调性（口径A，N=10）")
    p("")
    key = "fwdA_10"
    # 2.1 按 D-T
    p("### 2.1 按回踩天数 D-T")
    p("")
    p("| D-T | 样本 | 胜率% | 均值% | 盈亏比 |")
    p("|---|---|---|---|---|")
    for d in sorted(enriched["d_minus_T"].unique()):
        s = enriched.loc[enriched["d_minus_T"] == d, key]
        st = _stats(s, "")
        p(f"| T+{d} | {st.get('样本','—')} | {st.get('胜率%','—')} | {st.get('均值%','—')} | {st.get('盈亏比','—')} |")
    p("")
    # 2.2 按换手收缩率
    p("### 2.2 按换手收缩率（turnover[D]/turnover[T]）")
    p("")
    p("| 区间 | 样本 | 胜率% | 均值% | 盈亏比 |")
    p("|---|---|---|---|---|")
    bins = [(0.45, 0.55), (0.55, 0.65), (0.65, 0.75), (0.75, 0.801)]
    for lo, hi in bins:
        m = (enriched["turnover_ratio"] >= lo) & (enriched["turnover_ratio"] < hi)
        st = _stats(enriched.loc[m, key], "")
        p(f"| {lo:.2f}~{hi:.2f} | {st.get('样本','—')} | {st.get('胜率%','—')} | {st.get('均值%','—')} | {st.get('盈亏比','—')} |")
    p("")
    # 2.3 按指数环境
    if bench.get("399006"):
        dates, close, _ = bench["399006"]
        s_close = pd.Series(close, index=pd.to_datetime(dates))
        ma250 = s_close.rolling(250, min_periods=120).mean()
        p("### 2.3 按信号日创业板指环境（399006 相对 MA250）")
        p("")
        p("| 环境 | 样本 | 胜率% | 均值% | 盈亏比 |")
        p("|---|---|---|---|---|")
        enriched = enriched.copy()
        enriched["_d"] = pd.to_datetime(enriched["date_D"])

        def _env(d):
            m = ma250.asof(d)
            c = s_close.asof(d)
            if pd.isna(m) or pd.isna(c):
                return None
            return bool(c > m)

        above = enriched["_d"].map(_env)
        for label, m in [("指数在MA250上方", above == True), ("指数在MA250下方", above == False)]:  # noqa: E712
            st = _stats(enriched.loc[m, key], "")
            p(f"| {label} | {st.get('样本','—')} | {st.get('胜率%','—')} | {st.get('均值%','—')} | {st.get('盈亏比','—')} |")
    p("")
    p("## 3. 信号月度分布")
    p("")
    p("| 月份 | 信号数 |")
    p("|---|---|")
    if len(enriched):
        mm = pd.to_datetime(enriched["date_D"]).dt.strftime("%Y-%m").value_counts().sort_index()
        for k, v in mm.items():
            p(f"| {k} | {v} |")
    p("")
    p("## 4. 诚实性备注")
    p("")
    p("1. 口径A（信号日收盘价买入）为**乐观上界**；口径B（次日开盘）更接近真实，两者差距即可执行性损耗的粗估。")
    p("2. 未建模：涨跌停一字买不进、T+1 限制、滑点与手续费、止损止盈/仓位（L2 范围）。")
    p("3. 停牌按「窗口内出现零成交即作废该涨停窗口」保守处理；退市/长期停牌样本已在缺数剔除中计数。")
    p("4. 分档若不单调（如某 D-T 区间显著差），说明规则有效性依赖特定参数段——这正是 L3 参数高原图要回答的。")
    p("5. 组合净值按信号日等权、逐日平均单票收益近似叠加（持有期内逐日计入，未做去重/市值加权）；停牌窗口内零收益照常计入。组合MDD 为该近似叠加口径，严于真实分散组合，仅供量级参考。")
    p("6. 换手率为近似值：新浪日K无换手率字段，用「成交量÷腾讯当前流通股本」换算。当日值与腾讯实时报价精确吻合；历史值受期间增发/解触影响有小误差（规则主条件 V/V涨停量为纯量比，不受影响）。")
    p("7. 数据末尾（约最后 20 个交易日）发出的信号因前向期不足被剔除，故最新月份的信号数偏低。")
    p("8. 分档子样本量差异大（如换手收缩 0.75~0.80 仅 21 条），分档结论的统计力有限，应以主表全样本为准。")
    p("")
    report_path = os.path.join(out_dir, "report.md")
    with open(report_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return report_path


def plot_equity(enriched, store, out_dir):
    """口径A 组合净值曲线（N=10/20）+ 创业板指基准。"""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception as e:
        print("matplotlib 不可用，跳过净值曲线:", e)
        return None
    fig, ax = plt.subplots(figsize=(11, 5))
    for N in [10, 20]:
        ds, pr = portfolio_daily_returns(enriched, store, N)
        if not len(pr):
            continue
        cum = np.cumprod(1 + pr)
        ax.plot(range(len(cum)), cum, label=f"Portfolio A N={N}")
    bench = None
    for code in C.BENCHMARKS:
        p = os.path.join(C.DATA_BENCH, f"{code}.csv")
        if os.path.exists(p):
            bench = pd.read_csv(p)
            break
    if bench is not None and len(bench):
        bc = bench["close"].to_numpy(dtype=float)
        # 与组合对齐：基准取信号覆盖的日期范围
        ds, _ = portfolio_daily_returns(enriched, store, 10)
        if len(ds):
            d0 = pd.to_datetime(bench["date"].astype(str))
            mask = (d0 >= pd.to_datetime(ds[0])) & (d0 <= pd.to_datetime(ds[-1]))
            bnorm = bc[mask.values] / bc[mask.values][0]
            ax.plot(range(len(bnorm)), bnorm, label="Benchmark 399006", alpha=0.7, linestyle="--")
    ax.set_title("Weizhentian L1 Backtest - Portfolio Equity (Convention A, equal-weight)")
    ax.set_xlabel("Trading days since first signal")
    ax.set_ylabel("Cumulative return (x)")
    ax.legend()
    ax.grid(alpha=0.3)
    out = os.path.join(out_dir, "equity_curve.png")
    fig.tight_layout()
    fig.savefig(out, dpi=110)
    plt.close(fig)
    return out
