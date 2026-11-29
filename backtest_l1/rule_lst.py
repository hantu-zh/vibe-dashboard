# -*- coding: utf-8 -*-
"""LST · 周线 LST 刚突破 —— 严格复刻生产源码 gen_lst.py 的 evaluate()（逐日判定）。

生产规则（通达信条件选股，周线口径；H#WEEK/L#WEEK/C#WEEK 由日K 按「周一起、周五止」聚合）：
    N     := 55
    周HH   := HHV(H#WEEK, N)
    周LL   := LLV(L#WEEK, N)
    周LST  := (周HH + 周LL) / 2
    周突破 := C#WEEK > 周LST AND REF(C#WEEK,1) <= REF(周LST,1)
    周溢价 := C#WEEK <= 周LST * 1.03
    股价条件 := C < 20
    去ST / 去停牌 / 非北交所
    XG     := 周突破 AND 周溢价 AND 股价条件 AND 去ST AND 去停牌

白话：以最近 55 周高低中点为「长期成本中枢」，本周收盘首次站上 LST（上周还在下方）、
溢价不超过 3%、收盘价低于 20 元时触发 —— 属「长期横盘后的周线突破」。

逐日复刻要点（与 gen_lst.evaluate 一致）：
  - 当前周是「部分周」：C#WEEK = 当日收盘；H#WEEK/L#WEEK = 本周一至当日的最高/最低
    （生产每天用截至当日的日K 重新 aggregate_weekly，本实现用组内 cummax/cummin 等价）
  - 上周已是完整周，其 LST = 完整周序列上的 55 周滚动 (HHV+LLV)/2，与当日无关
  - 需要至少 55 根完整周（≈275 个交易日）预热，故有效信号晚于数据起点约 1 年
  - 同一周内可能连续多日满足（生产每日快照会重复列出），回测按 (code, 周) 只保留
    该周【首个】触发日，避免同一事件被重复计数

数据列（标准列）：date, open, close, high, low, volume, amount, pct, turnover
"""
import numpy as np
import pandas as pd

import config as C


# ── LST 参数（对齐 gen_lst.py 顶部常量） ──
N_WEEK = 55                  # LST 窗口（周）
PREMIUM_MAX = 1.03           # 周溢价上限：C <= LST × 1.03
PRICE_MAX = 20.0             # 股价条件：收盘 < 20 元
MIN_BARS = 300               # 最少历史交易日（覆盖 55 周 ≈ 275 日 + 缓冲）


def _week_key(dates):
    """交易日序列 -> 所属周的「周一日期」字符串（缓存 date 为 YYYY-MM-DD）。"""
    dt = pd.to_datetime(pd.Series(dates).astype(str))
    return (dt - pd.to_timedelta(dt.dt.weekday, unit="D")).dt.strftime("%Y-%m-%d")


def find_signals(df_raw, code):
    """对单票全历史逐日评估（向量化），返回信号 list[dict]。"""
    if df_raw is None or len(df_raw) < MIN_BARS:
        return []
    df = df_raw.copy()
    for col in ("close", "high", "low", "volume"):
        df[col] = df[col].astype(float)
    df["date"] = df["date"].astype(str)
    df = df.sort_values("date").reset_index(drop=True)

    # 周序号：0..W-1，按周一升序
    df["wi"] = pd.factorize(_week_key(df["date"]), sort=True)[0]

    # 周级静态聚合（用于「上周及更早」的滚动窗口；这些周均已结束，值固定）
    wk = df.groupby("wi").agg(high=("high", "max"), low=("low", "min"),
                              close=("close", "last"), vol=("volume", "sum")).sort_index()
    hhv55 = wk["high"].rolling(N_WEEK, min_periods=N_WEEK).max()      # 周 k 的 55 周高（含 k）
    llv55 = wk["low"].rolling(N_WEEK, min_periods=N_WEEK).min()
    hhv54 = wk["high"].rolling(N_WEEK - 1, min_periods=N_WEEK - 1).max()  # k-54..k，用于拼本周
    llv54 = wk["low"].rolling(N_WEEK - 1, min_periods=N_WEEK - 1).min()
    lst_full = (hhv55 + llv55) / 2.0        # 完整周序列上的 55 周 LST（REF(周LST,1)）

    # 日级：当前「部分周」截至当日的高/低
    run_h = df.groupby("wi")["high"].cummax().to_numpy()
    run_l = df.groupby("wi")["low"].cummin().to_numpy()
    c = df["close"].to_numpy()
    vol = df["volume"].to_numpy()
    wi = df["wi"].to_numpy()

    ok = wi >= N_WEEK                       # 需要 w-1 >= 54 且 lst_full[w-1] 有效（w-55 >= 0）
    if not ok.any():
        return []

    prev = np.clip(wi - 1, 0, None)
    lst_w1 = np.where(ok, lst_full.to_numpy()[prev], np.nan)      # REF(周LST,1)
    cw1 = np.where(ok, wk["close"].to_numpy()[prev], np.nan)      # REF(C#WEEK,1)
    h54 = np.where(ok, hhv54.to_numpy()[prev], np.nan)
    l54 = np.where(ok, llv54.to_numpy()[prev], np.nan)

    # 本周 LST：前 54 个完整周 与 本周（部分）逐日累积极值 合并
    hhv_w = np.maximum(h54, run_h)
    llv_w = np.minimum(l54, run_l)
    lst_w = (hhv_w + llv_w) / 2.0

    with np.errstate(invalid="ignore"):
        cond = (ok & (c > lst_w) & (cw1 <= lst_w1)
                & (c <= lst_w * PREMIUM_MAX)
                & (c < PRICE_MAX)
                & (vol > 0))
    cond = np.nan_to_num(cond, nan=False).astype(bool)

    sig = df[cond].copy()
    if sig.empty:
        return []
    # 同一周内只保留首个触发日（避免同一突破事件重复计数）
    sig = sig.sort_values("date").drop_duplicates(subset=["wi"], keep="first")

    out = []
    for _, r in sig.iterrows():
        i = r.name
        out.append({
            "code": code,
            "date_D": str(r["date"]),
            "close_D": round(float(c[i]), 4),
            "lst": round(float(lst_w[i]), 4),
            "premium_pct": round((c[i] / lst_w[i] - 1.0) * 100.0, 2),
            "prev_lst": round(float(lst_w1[i]), 4),
            "prev_week_close": round(float(cw1[i]), 4),
        })
    return out


def run_universe(codes, names=None, exclude_st=True, progress_every=200):
    """全池跑规则，返回信号 DataFrame。"""
    import os
    rows = []
    skipped_st = 0
    for i, code in enumerate(codes, 1):
        if exclude_st and names and ("ST" in (names.get(code) or "").upper() or "退" in (names.get(code) or "")):
            skipped_st += 1
            continue
        p = os.path.join(C.DATA_KLINES, f"{code}.csv")
        if not os.path.exists(p):
            continue
        try:
            df = pd.read_csv(p)
        except Exception:
            continue
        rows.extend(find_signals(df, code))
        if progress_every and i % progress_every == 0:
            print(f"  规则进度 {i}/{len(codes)}，累计信号 {len(rows)}", flush=True)
    if not rows:
        return pd.DataFrame(), skipped_st
    return pd.DataFrame(rows), skipped_st
