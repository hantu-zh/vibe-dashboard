# -*- coding: utf-8 -*-
"""盗火线规则 —— 复刻生产源码 screen_similar.py（截面相似度打分，全市场取 top25）。

与威震天/四周新高不同：盗火线是【截面】策略——每日对全市场初筛池做 7 维「连板启动前画像」
相似度打分，取 top25 作为当日信号。故本模块 run_universe 是逐日截面引擎，不能单票独立跑。

生产信号来源 screen_similar.py：
  - 初筛池：市值 20~120 亿、价 ≤30、换手>0.8%、非 ST/退市、非涨停
  - 特征 compute_window_features（analyze.py）：启动前 20 日窗口
      小市值(由 mcap)、前期弱势(pre_ret20)、低位蓄势(dist_from_high)、量能回升(vol_ratio_l5_f10)、
      振幅相当(pre_amp)、已有回撤(max_dd)、波动温和(pre_vol)
  - similarity()：7 维加权打分（权重见下），0~100

历史重建要点（用缓存 K 线逐日重建，无未来函数）：
  - mcap 由 volume/turnover 反推：total_shares = volume×100/turnover；mcap_yi = close×total_shares/1e8
    （已用 300001 校验：2022-12-29 → 156 亿，与真实流通市值一致）
  - 截面 = 当日有数据且通过初筛池的全部缓存票；信号日 = 打分当日
  - 缓存 K 线字段：date,open,close,high,low,volume,amount,pct,turnover
    volume 单位为【股】，turnover 为换手率%（与 volume/total_shares×100 一致，已验证）
"""
import os
import math

import numpy as np
import pandas as pd

import config as C


# ── 初筛池参数（对齐 screen_similar._pass_filter / is_excluded） ──
MCAP_LO, MCAP_HI = 20.0, 120.0
PRICE_HI = 30.0
TOR_LO = 0.8


def limit_pct(code):
    """创业板 300/301、科创板 688 为 20% 板；其余主板 10%。"""
    c = code[:3]
    return 0.20 if c in ("300", "301", "688") else 0.10


def is_limit_up(close_d, high_d, prev_close, lp):
    if prev_close <= 0:
        return False
    ret = close_d / prev_close - 1
    closed_at_high = (high_d - close_d) <= max(0.02, prev_close * 0.002)
    return ret >= (lp - 0.005) and closed_at_high


def compute_window_features(window):
    """window = 信号日前 20 个交易日的 bar 列表（不含信号日），每个 bar 含 close/open/high/low/volume。
    返回 analyze.compute_window_features 的同款字段 dict；不足 15 根返回 None。"""
    m = len(window)
    if m < 15:
        return None
    closes = [b["close"] for b in window]
    highs = [b["high"] for b in window]
    lows = [b["low"] for b in window]
    vols = [b["volume"] for b in window]
    daily_rets = [closes[k] / closes[k - 1] - 1 for k in range(1, m)]
    pre_ret20 = closes[-1] / closes[0] - 1
    pre_vol = float(np.std(daily_rets, ddof=0)) if len(daily_rets) > 1 else 0.0
    pre_amp = (max(highs) - min(lows)) / (sum(closes) / len(closes))
    vol_last5 = sum(vols[-5:]) / 5.0
    vol_first10 = sum(vols[:10]) / 10.0
    vol_ratio = vol_last5 / vol_first10 if vol_first10 else 0.0
    vol_min_ratio = min(vols) / (sum(vols) / len(vols))
    peak = closes[0]
    mdd = 0.0
    for c in closes:
        peak = max(peak, c)
        mdd = max(mdd, (peak - c) / peak)
    gap_ups = 0
    for k in range(1, m):
        if window[k]["open"] > window[k - 1]["close"] * 1.03:
            gap_ups += 1
    ma5 = sum(closes[-5:]) / 5.0
    ma10 = sum(closes[-10:]) / 10.0
    ma20 = sum(closes) / len(closes)
    ma_align = 1 if (ma5 > ma10 > ma20) else 0
    dist_from_high = (closes[-1] - max(highs)) / max(highs)
    last3_ret = closes[-1] / closes[-4] - 1 if m >= 4 else 0.0
    last_day_vol_ratio = vols[-1] / (sum(vols) / len(vols))
    return {
        "pre_ret20": pre_ret20, "pre_vol": pre_vol, "pre_amp": pre_amp,
        "vol_ratio_l5_f10": vol_ratio, "vol_min_ratio": vol_min_ratio,
        "max_dd": mdd, "gap_ups": gap_ups, "ma_align": ma_align,
        "dist_from_high": dist_from_high, "last3_ret": last3_ret,
        "last_day_vol_ratio": last_day_vol_ratio,
    }


def similarity(feat, mcap):
    """0~100 相似度（与 screen_similar.similarity 逐行一致）。"""
    if not feat:
        return 0.0, {}
    sc = {}
    if mcap is not None:
        sc["小市值"] = 1.0 if mcap < 50 else (0.6 if mcap < 100 else 0.2)
    else:
        sc["小市值"] = 0.5
    pr = feat["pre_ret20"]
    sc["前期弱势"] = 1.0 if -0.20 <= pr <= 0.10 else (0.5 if -0.35 <= pr <= 0.20 else 0.1)
    dfh = feat["dist_from_high"]
    sc["低位蓄势"] = 1.0 if -0.35 <= dfh <= -0.03 else (0.45 if -0.50 <= dfh <= 0.0 else 0.1)
    vr = feat["vol_ratio_l5_f10"]
    sc["量能回升"] = 1.0 if 0.8 <= vr <= 2.0 else (0.5 if 0.5 <= vr < 0.8 or 2.0 < vr <= 3.0 else 0.15)
    amp = feat["pre_amp"]
    sc["振幅相当"] = 1.0 if 0.15 <= amp <= 0.55 else (0.4 if amp < 0.70 else 0.15)
    dd = feat["max_dd"]
    sc["已有回撤"] = 1.0 if dd >= 0.08 else (0.6 if dd >= 0.05 else 0.2)
    vol = feat["pre_vol"]
    sc["波动温和"] = 1.0 if vol <= 0.055 else (0.5 if vol <= 0.075 else 0.2)
    weights = {"小市值": 1.3, "前期弱势": 1.3, "低位蓄势": 1.2, "量能回升": 1.2,
               "振幅相当": 0.8, "已有回撤": 0.7, "波动温和": 0.6}
    total = sum(sc[k] * weights[k] for k in sc)
    return round(100 * total / sum(weights.values()), 1), sc


def _st_excluded(name):
    if not name:
        return False
    u = (name or "").upper().replace(" ", "")
    return ("ST" in u) or u.startswith("*") or ("退" in u)


def run_universe(codes, names=None, exclude_st=True, progress_every=200):
    """逐日截面引擎：对每只票预计算「信号日前20日窗口特征」，再逐交易日做截面打分取 top25。"""
    # 1) 预计算每只票：date -> (feat, close, high, prev_close, vol, tor)
    per_stock = {}
    skipped = 0
    for idx, code in enumerate(codes, 1):
        p = os.path.join(C.DATA_KLINES, f"{code}.csv")
        if not os.path.exists(p):
            continue
        try:
            df = pd.read_csv(p)
        except Exception:
            continue
        if len(df) < 25:
            continue
        df = df.sort_values("date").reset_index(drop=True)
        closes = df["close"].astype(float).tolist()
        highs = df["high"].astype(float).tolist()
        lows = df["low"].astype(float).tolist()
        opens = df["open"].astype(float).tolist()
        vols = df["volume"].astype(float).tolist()
        tors = df["turnover"].astype(float).tolist()
        dates = df["date"].astype(str).tolist()
        n = len(df)
        feat_by_date = {}
        name = (names or {}).get(code, "")
        for i in range(20, n):  # 窗口 = [i-20, i-1]，信号日 = i
            if dates[i].replace("-", "") < C.START_DATE:
                continue  # 与报告标注的数据区间对齐
            window = [{"close": closes[k], "open": opens[k], "high": highs[k], "low": lows[k], "volume": vols[k]}
                      for k in range(i - 20, i)]
            feat = compute_window_features(window)
            if not feat:
                continue
            feat_by_date[dates[i]] = (
                feat,
                closes[i], highs[i], closes[i - 1],
                vols[i], tors[i],
                name,
            )
        if feat_by_date:
            per_stock[code] = feat_by_date
        if progress_every and idx % progress_every == 0:
            print(f"  预处理进度 {idx}/{len(codes)}，已载入 {len(per_stock)} 只", flush=True)

    if not per_stock:
        return pd.DataFrame(), 0

    # 2) 主日历 = 所有票 date 的并集（升序）
    all_dates = set()
    for fd in per_stock.values():
        all_dates.update(fd.keys())
    calendar = sorted(all_dates)

    # 3) 逐交易日截面打分
    signals = []
    for D in calendar:
        pool = []
        for code, fd in per_stock.items():
            rec = fd.get(D)
            if rec is None:
                continue
            feat, close_d, high_d, prev_close, vol_d, tor_d, name = rec
            # 市值（由 volume/turnover 反推，点同时间）
            if tor_d is None or tor_d <= 0 or vol_d <= 0 or close_d <= 0:
                continue
            total_shares = vol_d * 100.0 / tor_d
            mcap_yi = close_d * total_shares / 1e8
            # 初筛池
            if mcap_yi < MCAP_LO or mcap_yi > MCAP_HI:
                continue
            if close_d > PRICE_HI:
                continue
            if tor_d <= TOR_LO:
                continue
            if exclude_st and _st_excluded(name):
                continue
            lp = limit_pct(code)
            if is_limit_up(close_d, high_d, prev_close, lp):
                continue
            score, _ = similarity(feat, mcap_yi)
            pool.append((score, code, name, mcap_yi, close_d, feat))
        if not pool:
            continue
        pool.sort(key=lambda x: x[0], reverse=True)
        top = pool[:25]
        for score, code, name, mcap_yi, close_d, feat in top:
            signals.append({
                "code": code,
                "date_D": D,
                "score": score,
                "mcap_yi": round(mcap_yi, 1),
                "price": round(close_d, 2),
                "pre_ret20": round(feat["pre_ret20"], 4),
                "pre_amp": round(feat["pre_amp"], 4),
                "vol_ratio_l5_f10": round(feat["vol_ratio_l5_f10"], 3),
                "max_dd": round(feat["max_dd"], 4),
                "dist_from_high": round(feat["dist_from_high"], 4),
                "last3_ret": round(feat["last3_ret"], 4),
                "ma_align": feat["ma_align"],
            })
    if not signals:
        return pd.DataFrame(), 0
    return pd.DataFrame(signals), 0
