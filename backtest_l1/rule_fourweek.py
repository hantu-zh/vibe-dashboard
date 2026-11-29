# -*- coding: utf-8 -*-
"""四周新高规则 —— 严格复刻生产源码 gen_fourweek_newhigh.py 的 qualifies()（逐日判定）。

生产规则（日线，收盘对收盘）：
  A. 相对强度：收盘 ≥ 近 250 日(≈52周)最高价 ×(1−0.05)  → 一年高位（距高 ≤5%）
  B. 温和突破：当日收盘 > 前20日最高收盘，且突破幅度(收盘/前20日高−1) ∈ (0, 0.035] → 新高不透支
  D. 贴近25日线：收盘/MA25 − 1 ∈ [−0.08, +0.12]  → 不远离中线、不过度超买
  F. 流动性：近5日日均成交额 ≥ 1 亿（缓存里 amount 为空，用 volume(股)×close/1e8 还原）
  E. 趋势(MA25>MA60)：仅展示/辅助，不硬过滤
  （北交所流动性多数不达标自然剔除；ST 由 run_universe 按名称剔除）

与威震天不同：本规则无"涨停回溯"，是单日形态。find_signals 逐日判定，满足条件的每一天都作为信号日 D。
数据列（标准列）：date, open, close, high, low, volume, amount, pct, turnover
  volume 单位为【股】（已用 turnover% 反推总市值校验一致）；amount 列为空，成交额 = volume×close/1e8（亿）。
"""
import numpy as np
import pandas as pd

import config as C


# ── 四周新高参数（对齐 gen_fourweek_newhigh.py 顶部常量） ──
LOOKBACK_52W = 250      # 近一年最高价窗口（交易日）
NEAR_52W_PCT = 0.05     # A：收盘距52周高 ≤ 5%
WIN_4W = 20             # 4周新高窗口
GENTLE_MAX = 0.035      # B：突破幅度 ≤ 3.5%（且 >0）
DEV25_MIN = -0.08       # D：偏离25日线下限
DEV25_MAX = 0.12        # D：偏离25日线上限
AMOUNT_5D_MIN_YI = 1.0  # F：近5日日均成交额下限（亿）
MIN_BARS = 260          # 最少历史交易日（覆盖 250 日窗口 + 缓冲）


def _sma(vals, i, n):
    if i + 1 < n or i < 0:
        return None
    return float(sum(vals[i - n + 1:i + 1]) / n)


def qualifies(closes, highs, vols, i):
    """判定第 i 日（0 基）是否满足四周新高单日核心信号；满足返回指标 dict，否则 None。"""
    n = i + 1
    if n < MIN_BARS:
        return None
    c0 = closes[i]

    # A. 近52周高
    high52 = max(highs[max(0, n - LOOKBACK_52W):n])
    if high52 <= 0:
        return None
    near_thr = high52 * (1 - NEAR_52W_PCT)
    if c0 < near_thr:
        return None

    # B. 温和 4 周突破（前20日最高收盘，不含今日）
    ref20 = max(closes[max(0, i - WIN_4W):i])
    if ref20 <= 0:
        return None
    break_today = c0 / ref20 - 1.0
    if break_today <= 0 or break_today > GENTLE_MAX:
        return None

    # D. 贴近25日线
    ma25 = _sma(closes, i, 25)
    if ma25 is None or ma25 <= 0:
        return None
    dev25 = c0 / ma25 - 1.0
    if dev25 < DEV25_MIN or dev25 > DEV25_MAX:
        return None

    # F. 流动性（成交额 = volume(股)×close/1e8 亿）
    if i - 4 < 0:
        return None
    amt5 = sum(vols[i - 4:i + 1]) * c0 / 1e8
    if amt5 < AMOUNT_5D_MIN_YI:
        return None

    # E. 趋势（展示，不硬过滤）
    ma60 = _sma(closes, i, 60)
    trend = (ma60 is not None) and (ma25 > ma60)
    dist_52w = c0 / high52 - 1.0

    return {
        "dist_52w_pct": round(dist_52w * 100, 2),
        "break_pct": round(break_today * 100, 2),
        "dev25_pct": round(dev25 * 100, 2),
        "ma25": round(ma25, 2),
        "ma60": round(ma60, 2) if ma60 is not None else None,
        "trend": bool(trend),
        "amount_5d_yi": round(amt5, 2),
    }


def find_signals(df_raw, code):
    """对单票全历史逐日评估（向量化），返回信号 list[dict]（字段与四周新高 picks 对齐）。"""
    if df_raw is None or len(df_raw) < MIN_BARS:
        return []
    df = df_raw.copy()
    df["close"] = df["close"].astype(float)
    df["high"] = df["high"].astype(float)
    df["volume"] = df["volume"].astype(float)
    df = df.sort_values("date").reset_index(drop=True)

    c = df["close"]
    high52 = c * 0 + np.nan
    # 近250日(含当日)最高价
    high52 = df["high"].rolling(LOOKBACK_52W, min_periods=LOOKBACK_52W).max()
    ref20 = df["close"].shift(1).rolling(WIN_4W, min_periods=WIN_4W).max()  # 前20日最高收盘
    ma25 = c.rolling(25, min_periods=25).mean()
    ma60 = c.rolling(60, min_periods=60).mean()
    amt5 = df["volume"].rolling(5, min_periods=5).sum() * c / 1e8          # 近5日均额(亿)

    dist_52w = c / high52 - 1.0
    break_today = c / ref20 - 1.0
    dev25 = c / ma25 - 1.0

    m = pd.Series(True, index=df.index)
    m &= high52.notna()
    m &= (c >= high52 * (1 - NEAR_52W_PCT))          # A 近52周高
    m &= (break_today > 0) & (break_today <= GENTLE_MAX)  # B 温和4周突破
    m &= (dev25 >= DEV25_MIN) & (dev25 <= DEV25_MAX)       # D 贴近25日线
    m &= (amt5 >= AMOUNT_5D_MIN_YI)                  # F 流动性

    sig = df[m.fillna(False)]
    out = []
    for _, r in sig.iterrows():
        i = r.name
        out.append({
            "code": code,
            "date_D": str(r["date"]),
            "close_D": round(float(r["close"]), 4),
            "dist_52w_pct": round(float(dist_52w.loc[i]) * 100, 2),
            "break_pct": round(float(break_today.loc[i]) * 100, 2),
            "dev25_pct": round(float(dev25.loc[i]) * 100, 2),
            "ma25": round(float(ma25.loc[i]), 2),
            "ma60": round(float(ma60.loc[i]), 2) if pd.notna(ma60.loc[i]) else None,
            "trend": bool(pd.notna(ma60.loc[i]) and ma25.loc[i] > ma60.loc[i]),
            "amount_5d_yi": round(float(amt5.loc[i]), 2),
        })
    return out


def run_universe(codes, names=None, exclude_st=True, progress_every=200):
    """全池跑规则，返回信号 DataFrame。"""
    import os
    rows = []
    skipped_st = 0
    for i, code in enumerate(codes, 1):
        if exclude_st and names and "ST" in (names.get(code) or "").upper():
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
