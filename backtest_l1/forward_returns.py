# -*- coding: utf-8 -*-
"""前向收益：对每条信号算 口径A(信号日收盘买)/口径B(次日开盘买) × N∈{1,5,10,20} 的前向收益、
指数基准同期收益、持有期内最大回撤。数据末尾不足 N 根的信号剔除并计数。"""
import os

import numpy as np
import pandas as pd

import config as C


def load_klines(codes):
    """一次性读入所有个股日K：code -> (dates[list], close[np], open[np], low[np])"""
    store = {}
    for code in codes:
        p = os.path.join(C.DATA_KLINES, f"{code}.csv")
        if not os.path.exists(p):
            continue
        df = pd.read_csv(p)
        if df.empty:
            continue
        store[code] = (
            df["date"].astype(str).tolist(),
            df["close"].to_numpy(dtype=float),
            df["open"].to_numpy(dtype=float),
            df["low"].to_numpy(dtype=float),
        )
    return store


def load_bench():
    out = {}
    for code in C.BENCHMARKS:
        p = os.path.join(C.DATA_BENCH, f"{code}.csv")
        if not os.path.exists(p):
            continue
        df = pd.read_csv(p)
        if df.empty:
            continue
        out[code] = (df["date"].astype(str).tolist(),
                     df["close"].to_numpy(dtype=float),
                     df["open"].to_numpy(dtype=float))
    return out


def _bench_fwd(bench, date_D, N, base="close"):
    """指数前向收益；base=close 从 D 日收盘起算，base=open_next 从 D+1 开盘起算。找不到返回 nan。"""
    if not bench:
        return np.nan
    dates, close, opn = bench
    import bisect
    i = bisect.bisect_left(dates, date_D)
    if base == "open_next":
        if i + 1 >= len(dates) or i + 1 + N >= len(dates):
            return np.nan
        return close[i + 1 + N] / opn[i + 1] - 1.0
    if i >= len(dates) or i + N >= len(dates):
        return np.nan
    return close[i + N] / close[i] - 1.0


# 已单独处理的列（不透传）；其余信号列原样透传，供分档/画像使用
_HANDLED_COLS = {"code", "date_D", "date_T", "n", "close_D"}


def _passthrough_cols(df):
    """信号表里需要原样带进 enriched 的特征列（排除已处理列与收益列）。"""
    out = []
    for c in df.columns:
        if c in _HANDLED_COLS:
            continue
        if c.startswith(("fwdA_", "fwdB_", "dd_", "benchA_", "benchB_")):
            continue
        out.append(c)
    return out


def enrich(signals_df, store, bench, jumps=None):
    """jumps: {code: set(跳空日)}（见 jumps.py）。持有期内含跳空的信号剔除并计数，
    避免不复权价格的除权断层污染收益统计。"""
    rows = []
    excluded_tail = 0
    excluded_missing = 0
    excluded_jump = 0
    # 该信号表实际含有的额外列（原样透传）
    have = _passthrough_cols(signals_df)
    for r in signals_df.itertuples(index=False):
        code, date_D = r.code, r.date_D
        st = store.get(code)
        if st is None:
            excluded_missing += 1
            continue
        dates, close, opn, low = st
        try:
            i = dates.index(date_D)
        except ValueError:
            excluded_missing += 1
            continue
        rec = {"code": code, "date_D": date_D,
               "date_T": getattr(r, "date_T", ""),
               "d_minus_T": getattr(r, "n", np.nan),
               "turnover_ratio": getattr(r, "turnover_ratio", np.nan),
               "close_D": close[i]}
        for c in have:
            rec[c] = getattr(r, c, np.nan)
        need = 1 + max(C.HOLDING_N)
        if i + need > len(dates):
            excluded_tail += 1
            continue
        # 持有期（D+1 ~ D+maxN）内若含除权/新股跳空，收益不可信，剔除
        if jumps and code in jumps:
            jd = jumps[code]
            if any(d in jd for d in dates[i + 1:i + need + 1]):
                excluded_jump += 1
                continue
        open_d1 = opn[i + 1]
        ok = True
        for N in C.HOLDING_N:
            j = i + N
            if not (np.isfinite(close[j]) and np.isfinite(close[i]) and np.isfinite(open_d1)):
                ok = False
                break
            rec[f"fwdA_{N}"] = close[j] / close[i] - 1.0
            rec[f"fwdB_{N}"] = close[j] / open_d1 - 1.0
            rec[f"dd_{N}"] = float(np.min(low[i:j + 1])) / close[i] - 1.0
            rec[f"benchA_{N}"] = _bench_fwd(bench.get("399006"), date_D, N, "close")
            rec[f"benchB_{N}"] = _bench_fwd(bench.get("399006"), date_D, N, "open_next")
            rec[f"benchA_688_{N}"] = _bench_fwd(bench.get("000688"), date_D, N, "close")
            rec[f"benchB_688_{N}"] = _bench_fwd(bench.get("000688"), date_D, N, "open_next")
        if ok:
            rows.append(rec)
    out = pd.DataFrame(rows)
    meta = {"excluded_tail": excluded_tail, "excluded_missing": excluded_missing,
            "excluded_jump": excluded_jump}
    return out, meta
