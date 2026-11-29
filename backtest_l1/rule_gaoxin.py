# -*- coding: utf-8 -*-
"""高欣-季度环比增长选股 · 全历史信号重建（L1 回测用）。

规则逐行复刻生产脚本 _gx_quarter_rank.py：
  1) 初筛：季度归母净利环比 10%~5000%（剔除基数异常），非 ST/退市，非北交所(8/4/83/87/43 开头)
  2) 财务分（满分 90）= 净利同比(30) + 营收同比(20) + 季度环比(15) + ROE(15) + 毛利率(10)
  3) 技术分（封顶 10） = 均线多头(最高30) + 近20日趋势(最高20)，再 min(x, 10)
  4) 每个公告日：按财务分取前 30 → 计算技术分 → 按「财务分+技术分」取前 10（复刻生产 Top10 输出）
  5) 信号日 = 公告日后第一个交易日（用 NOTICE_DATE，避免用报告期造成前视偏差）

数据源：东方财富「业绩报表」累计营收/归母净利（差分得单季） + 本地缓存日K。
"""
import bisect
import os

import numpy as np
import pandas as pd

import config as C
import fin_data

# 北交所前缀（生产脚本剔除）
_BJ_PREFIX = ("8", "4", "83", "87", "43")


def _financial_score(pg, rg, qoq, roe, gm):
    """纯财务分（90 分制），逐行复刻 _gx_quarter_rank.py:_financial_score。"""
    s = 0
    # 净利润增速（最高30）
    if pg >= 100:
        s += 30
    elif pg >= 50:
        s += 25
    elif pg >= 30:
        s += 20
    elif pg >= 10:
        s += 12
    elif pg > 0:
        s += 5
    # 营收增长（最高20）
    if rg >= 50:
        s += 20
    elif rg >= 30:
        s += 15
    elif rg >= 15:
        s += 10
    elif rg > 0:
        s += 5
    # 季度环比（最高15）
    if qoq >= 50:
        s += 15
    elif qoq >= 20:
        s += 10
    elif qoq > 0:
        s += 5
    # ROE（最高15）
    if roe >= 20:
        s += 15
    elif roe >= 10:
        s += 10
    elif roe >= 5:
        s += 6
    elif roe > 0:
        s += 3
    # 毛利率（最高10）
    if gm >= 50:
        s += 10
    elif gm >= 30:
        s += 7
    elif gm >= 15:
        s += 4
    elif gm > 0:
        s += 2
    return s


def analyze_tech(closes):
    """技术分（未封顶），复刻 _gx_quarter_rank.py:analyze_tech（最多用近 20 根）。"""
    if len(closes) < 5:
        return 0
    c = list(closes[-20:])
    ma5 = sum(c[-5:]) / 5
    ma10 = sum(c[-10:]) / 10 if len(c) >= 10 else ma5
    ma20 = sum(c[-20:]) / 20 if len(c) >= 20 else ma10
    last = c[-1]
    score = 0
    if last > ma5 > ma10 > ma20:
        score += 30
    elif last > ma5 > ma10:
        score += 20
    elif last > ma5:
        score += 10
    if len(c) >= 20:
        trend = (c[-1] - c[-20]) / c[-20] * 100
        if trend > 10:
            score += 20
        elif trend > 5:
            score += 15
        elif trend > 0:
            score += 10
    return score


def _load_klines(codes):
    """code -> (dates[list], closes[np])"""
    store = {}
    for code in codes:
        p = os.path.join(C.DATA_KLINES, f"{code}.csv")
        if not os.path.exists(p):
            continue
        try:
            df = pd.read_csv(p)
        except Exception:
            continue
        if df.empty:
            continue
        store[code] = (df["date"].astype(str).tolist(),
                       df["close"].to_numpy(dtype=float))
    return store


def run_universe(codes, names=None, exclude_st=True, progress_every=200):
    """全池跑规则，返回信号 DataFrame。"""
    names = names or {}
    codes = [c for c in codes if not str(c).startswith(_BJ_PREFIX)]
    print(f"[gaoxin] 载入财务数据（{len(codes)} 只）…", flush=True)
    raw = fin_data.load_raw(set(codes))
    qdata = fin_data.build_quarterly(raw, set(codes))
    print(f"[gaoxin] 财务序列 {len(qdata)} 只，载入日K…", flush=True)
    store = _load_klines(codes)

    # 1) 逐票逐报告期生成候选
    cands = []
    skipped_st = 0
    for idx, (code, items) in enumerate(qdata.items(), 1):
        nm = names.get(code, "")
        if exclude_st and ("ST" in nm.upper() or "退" in nm):
            skipped_st += 1
            continue
        st = store.get(code)
        if st is None:
            continue
        dates, closes = st
        for it in items:
            if it.get("name") and ("ST" in it["name"].upper() or "退" in it["name"]):
                continue
            notice = it["notice"]
            if notice.replace("-", "") < C.START_DATE:
                continue
            # 信号日 = 公告日后第一个交易日
            i = bisect.bisect_left(dates, notice)
            if i >= len(dates):
                continue
            pg = it.get("np_yoy") or 0.0      # 净利同比
            rg = it.get("rev_yoy") or 0.0     # 营收同比
            roe = it.get("roe") or 0.0
            gm = it.get("gm") or 0.0
            # 生产口径：qoq 缺失或为 0 时降级用 profit_growth
            qoq_v = it.get("qoq_np") or pg
            # 质量过滤：环比 10% ~ 5000%
            if qoq_v < 10 or qoq_v > 5000:
                continue
            fs = _financial_score(pg, rg, qoq_v, roe, gm)
            cands.append({
                "code": code,
                "date_D": dates[i],
                "notice": notice,
                "period": it["period"],
                "fin_score": fs,
                "qoq": round(float(qoq_v), 2),
                "profit_growth": round(float(pg), 2),
                "revenue_growth": round(float(rg), 2),
                "roe": round(float(roe), 2),
                "gross_margin": round(float(gm), 2),
                "_i": i,
            })
        if progress_every and idx % progress_every == 0:
            print(f"  候选进度 {idx}/{len(qdata)}，累计 {len(cands)}", flush=True)

    if not cands:
        return pd.DataFrame(), skipped_st

    # 2) 每个公告日：财务分前30 → 算技术分 → 总分前10（复刻生产 Top10）
    from collections import defaultdict
    by_date = defaultdict(list)
    for c in cands:
        by_date[c["date_D"]].append(c)

    rows = []
    for d, lst in by_date.items():
        lst.sort(key=lambda x: x["fin_score"], reverse=True)
        for c in lst[:30]:
            st = store.get(c["code"])
            if st is None:
                continue
            dates, closes = st
            i = c["_i"]
            if i < 19:
                tech = 0
            else:
                tech = min(analyze_tech(closes[:i + 1]), 10)
            c["tech_score"] = tech
            c["score"] = c["fin_score"] + tech
        # 仅前30进入总分排序（生产：fin[:30] 才去抓行情）
        ranked = [c for c in lst[:30] if "score" in c]
        ranked.sort(key=lambda x: x["score"], reverse=True)
        for c in ranked[:10]:
            rows.append({k: v for k, v in c.items() if k != "_i"})

    print(f"[gaoxin] 候选 {len(cands)} 条 → Top10 后 {len(rows)} 条信号（{len(by_date)} 个公告日）", flush=True)
    return pd.DataFrame(rows), skipped_st
