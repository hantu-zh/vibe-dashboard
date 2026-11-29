# -*- coding: utf-8 -*-
"""L1 一键流水线：规则 → 前向收益 → 报表。

用法:
    python run_l1.py --sample 100     # 小样本（M1/M2）
    python run_l1.py --all            # 全市场
数据拉取单独跑 fetch_data.py。
"""
import argparse
import json
import os
import sys
import time

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C
from rule_weizhentian import run_universe
from forward_returns import load_klines, load_bench, enrich
from report import build_report, plot_equity


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=int, default=0)
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args()

    os.makedirs(C.OUT_DIR, exist_ok=True)
    codes = json.load(open(C.UNIVERSE_RAW, encoding="utf-8"))
    if args.sample:
        codes = codes[:args.sample]
    names = {}
    if os.path.exists(C.NAME_MAP_JSON):
        names = json.load(open(C.NAME_MAP_JSON, encoding="utf-8"))
    print(f"股票池 {len(codes)} 只，开始跑规则…", flush=True)

    t0 = time.time()
    sig, skipped_st = run_universe(codes, names=names, progress_every=100)
    print(f"规则完成：{len(sig)} 条信号（ST 剔除 {skipped_st} 只），耗时 {time.time() - t0:.1f}s", flush=True)
    if sig.empty:
        print("无信号，终止。请检查数据/规则。")
        return

    sig_path = os.path.join(C.OUT_DIR, "signals_raw.csv")
    sig.to_csv(sig_path, index=False)
    print(f"原始信号表 → {sig_path}")

    store = load_klines(codes)
    bench = load_bench()
    if not bench:
        print("警告：无指数基准，超额指标为 NaN")
    enriched, meta = enrich(sig, store, bench)
    print(f"前向收益完成：有效 {len(enriched)} 条，剔除 {meta}", flush=True)

    en_path = os.path.join(C.OUT_DIR, "signals.csv")
    enriched.to_csv(en_path, index=False)
    print(f"信号+收益表 → {en_path}")

    rp = build_report(enriched, store, bench, meta, C.OUT_DIR, len(codes))
    png = plot_equity(enriched, store, C.OUT_DIR)
    print(f"报表 → {rp}" + (f"\n净值曲线 → {png}" if png else ""))
    print("L1 流水线完成 ✅")


if __name__ == "__main__":
    main()
