# -*- coding: utf-8 -*-
"""M1 验收：抽样与 kline_cache 逐根比对；M2：规则跑样本 + 与线上 weizhentian picks 对答案 + 人工案例转储。"""
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C
from rule_weizhentian import find_signals

BASE = "D:/backup_vibe-dashboard_20261021_201125/repo-tarball/vibe-dashboard-main"
KC = json.load(open(f"{BASE}/kline_cache.json", encoding="utf-8"))["stocks"]

# ── M1: 与 kline_cache 比对（日期集合 + 日收益率一致性；绝对价可能因复权锚点不同，不比绝对值） ──
print("=== M1 数据校验：抽样 vs kline_cache ===")
sample = sorted(os.listdir(C.DATA_KLINES))
sample = [f[:-4] for f in sample if f.endswith(".csv")][:10]
worst = 0.0
for code in sample:
    df = pd.read_csv(os.path.join(C.DATA_KLINES, f"{code}.csv"))
    if code not in KC:
        print(f"  {code}: 不在 kline_cache（跳过）")
        continue
    kl = KC[code]["kline"]
    # kline_cache 行格式探测
    r0 = kl[0]
    kc_dates = [str(r[0])[:10] for r in kl]
    kc_close = np.array([float(r[4]) for r in kl])
    my = df[df["date"].isin(kc_dates)]
    if len(my) < 50:
        print(f"  {code}: 重叠日仅 {len(my)}，跳过")
        continue
    kc_ret = pd.Series(kc_close).pct_change().dropna().values
    my_ret = my["close"].pct_change().dropna().values
    n = min(len(kc_ret), len(my_ret))
    diff = np.abs(kc_ret[-n:] - my_ret[-n:])
    dmax = float(diff.max())
    worst = max(worst, dmax)
    flag = "OK " if dmax < 0.002 else "DIFF"
    print(f"  {code}: 重叠{len(my)}日 日收益最大偏差 {dmax:.5f} [{flag}]")
print(f"M1 结论：抽样最大日收益偏差 {worst:.5f}（<0.002=一致，复权锚点差异不影响收益）")

# ── M2: 100 只跑规则 ──
print("\n=== M2：100 只样本跑威震天规则 ===")
codes = [f[:-4] for f in os.listdir(C.DATA_KLINES) if f.endswith(".csv")]
all_sig = []
for code in codes:
    df = pd.read_csv(os.path.join(C.DATA_KLINES, f"{code}.csv"))
    all_sig.extend(find_signals(df, code))
sig = pd.DataFrame(all_sig)
print(f"信号总数: {len(sig)}  (来自 {sig['code'].nunique() if len(sig) else 0} 只票)")
if len(sig):
    print("按年份分布:")
    print(pd.to_datetime(sig["date_D"]).dt.year.value_counts().sort_index().to_string())
    print("\n按 D-T 分布:")
    print(sig["d_minus_T"].value_counts().sort_index().to_string())

# ── M2 对答案：与线上 weizhentian.json 的 picks 比对 ──
print("\n=== M2 对答案：线上 weizhentian picks vs 我的规则 ===")
wz = json.load(open(f"{BASE}/weizhentian.json", encoding="utf-8"))
print(f"线上威震天日期: {wz.get('date')}  picks: {[p['code'] for p in wz.get('picks', [])]}")
target = str(wz.get("date", "")).replace("-", "")
if target and len(sig):
    hit = sig[sig["date_D"] == target]
    print(f"我的规则在该日信号: {hit['code'].tolist() if len(hit) else '（无）'}")
    online = [p["code"] for p in wz.get("picks", [])]
    if online:
        print("线上picks明细(首条):", {k: wz["picks"][0][k] for k in list(wz["picks"][0])[:8]})
        for oc in online:
            r = hit[hit["code"] == oc]
            if len(r):
                print(f"  {oc} 我的信号: D-T={r.iloc[0]['d_minus_T']} turnover_ratio={r.iloc[0]['turnover_ratio']} close_D={r.iloc[0]['close_D']}")
            else:
                print(f"  {oc} 我的规则当日未出信号（可能参数细节差异，需查）")

# ── M2 人工案例：转储一条信号的窗口明细 ──
if len(sig):
    r = sig.iloc[len(sig) // 2]
    df = pd.read_csv(os.path.join(C.DATA_KLINES, f"{r['code']}.csv"))
    i = df.index[df["date"] == r["date_D"]][0]
    print(f"\n=== 人工案例: {r['code']} T={r['date_T']} D={r['date_D']} ===")
    cols = ["date", "open", "close", "high", "low", "pct", "turnover", "ma10", "ma25"]
    from indicators import add_indicators
    d2 = add_indicators(df)
    lo = max(0, i - 12)
    print(d2.iloc[lo:i + 2][cols].to_string(index=False))
