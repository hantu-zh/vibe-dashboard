# -*- coding: utf-8 -*-
"""威震天规则 —— 严格复刻生产源码 gen_weizhentian.py（evaluate() 逐行对照）。

生产规则（源自 strong.html 通达信公式）：
  ZT  := (C/REF(C,1) >= 1.195 AND C = H)        # 涨停：20%板(300/301/688)且收盘封板
  N   := BARSLAST(ZT)                            # 距最近一次涨停天数（回溯≤40天，取最近）
  LTP := REF(C, N)                               # 涨停价 = 涨停日收盘
  COND_DIST  := 3 <= N <= 8
  COND_PRICE := C > MA(C,10) AND C < LTP         # 收在10日线上方、涨停价下方（回踩）
  COND_MA    := MA10>REF(MA10,1) AND MA25>REF(MA25,1) AND MA25>=REF(MA25,5) AND MA10>=MA25
  COND_UNDER := C < MA(C,25) * 1.08
  COND_TURN  := V/VZT in [0.45,0.80] AND 1.5<HS<12 AND V < MA(V,20)*1.5

差异点（相对早期口述版，已按源码修正）：
  - 回踩不是"未破涨停价"，而是"收盘跌破涨停价但仍在10日线上方"；
  - 均线看日环比(REF,1)而非比5日前；
  - 缩量指成交量比(V/VZT)，另有换手率绝对值带(1.5~12%)与量能上限(V<MA(V,20)*1.5)；
  - 每个交易日独立评估，N∈[3,8] 内满足即出信号（同一票可连续多日出）；
  - 价格用不复权（生产用同花顺01），baostock adjustflag='3'。

数据列（标准列 + turnover 即 baostock turn=换手率%）：
  date, open, high, low, close, volume, amount, pct, turnover, isST
"""
import numpy as np
import pandas as pd

import config as C


def _sma(vals, i, n):
    """与生产 sma() 一致：数据不足返回 None。"""
    if i + 1 < n or i < 0:
        return None
    return float(sum(vals[i - n + 1:i + 1]) / n)


def find_signals(df_raw, code):
    """对单票全历史逐日评估，返回信号 list[dict]（字段与生产 picks 对齐）。"""
    if df_raw is None or len(df_raw) < 30:
        return []
    closes = df_raw["close"].to_numpy(dtype=float)
    highs = df_raw["high"].to_numpy(dtype=float)
    vols = df_raw["volume"].to_numpy(dtype=float)
    turn = df_raw["turnover"].to_numpy(dtype=float) if "turnover" in df_raw.columns else np.zeros(len(df_raw))
    dates = df_raw["date"].astype(str).values
    n_rows = len(df_raw)

    signals = []
    for i in range(26, n_rows):
        # N := BARSLAST(ZT)：从 i 往前≤40天找最近一次涨停
        zt_idx = None
        for j in range(i, max(-1, i - C.ZT_LOOKBACK), -1):
            if j - 1 < 0:
                continue
            prev = closes[j - 1]
            if prev <= 0:
                continue
            ratio = closes[j] / prev
            near_high = closes[j] >= highs[j] - max(1e-6, highs[j] * 1e-4)   # C = H（封板）
            if ratio >= C.LIMIT_UP_RATIO and near_high:
                zt_idx = j
                break
        if zt_idx is None:
            continue
        N = i - zt_idx
        if not (3 <= N <= 8):
            continue

        LTP = closes[zt_idx]
        VZT = vols[zt_idx]
        if VZT <= 0:
            continue
        Cc = closes[i]
        V = vols[i]

        ma10 = _sma(closes, i, 10)
        ma10p = _sma(closes, i - 1, 10)
        ma25 = _sma(closes, i, 25)
        ma25p = _sma(closes, i - 1, 25)
        ma25_5 = _sma(closes, i - 5, 25)
        ma20v = _sma(vols, i, 20)
        if None in (ma10, ma10p, ma25, ma25p, ma25_5, ma20v):
            continue

        if not (Cc > ma10 and Cc < LTP):                                   # COND_PRICE
            continue
        if not (ma10 > ma10p and ma25 > ma25p and ma25 >= ma25_5 and ma10 >= ma25):  # COND_MA
            continue
        if not (Cc < ma25 * C.UNDER_MA25_MULT):                            # COND_UNDER
            continue
        vr = V / VZT
        if not (C.VOL_RATIO_LO <= vr <= C.VOL_RATIO_HI):                   # COND_TURN ① 量比
            continue
        if not (V < ma20v * C.VOL_MA20_MULT):                              # COND_TURN ② 量能上限
            continue
        hs = turn[i]                                                        # COND_TURN ③ 换手率带
        if not (C.HS_LO < hs < C.HS_HI):
            continue

        signals.append({
            "code": code,
            "date_D": str(dates[i]),
            "date_T": str(dates[zt_idx]),
            "n": int(N),
            "close_D": round(float(Cc), 4),
            "zt_price": round(float(LTP), 4),
            "ma10": round(float(ma10), 4),
            "ma25": round(float(ma25), 4),
            "turnover": round(float(hs), 4),                # 换手率%
            "turnover_ratio": round(float(vr), 4),          # 量比 V/VZT
            "volume": int(V),
            "ma20vol": int(ma20v),
        })
    return signals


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
