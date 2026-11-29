# -*- coding: utf-8 -*-
"""多策略一键流水线：规则 → 前向收益 → 落盘 out/{strategy}_signals.csv。

用法:
    python run_all.py --strategy fourweek --sample 200
    python run_all.py --strategy fourweek --all
    python run_all.py --strategy daohuoxian --all
    python run_all.py --all            # 重跑全部（威震天/盗火线/四周新高）
"""
import argparse
import importlib
import json
import os
import sys
import time

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C
from forward_returns import load_klines, load_bench, enrich
from strategies import STRATEGIES
from jumps import load_jump_dates


def run_one(strategy, codes, names, sample=0):
    spec = STRATEGIES[strategy]
    mod = importlib.import_module(spec["rule_module"])
    if sample:
        codes = codes[:sample]
    print(f"[{strategy}] 股票池 {len(codes)} 只，开始跑规则…", flush=True)
    t0 = time.time()
    sig, skipped_st = mod.run_universe(codes, names=names, progress_every=100)
    print(f"[{strategy}] 规则完成：{len(sig)} 条信号（ST 剔除 {skipped_st} 只），耗时 {time.time()-t0:.1f}s", flush=True)
    if sig.empty:
        print(f"[{strategy}] 无信号，终止。")
        return
    sig.to_csv(os.path.join(C.OUT_DIR, f"{strategy}_signals_raw.csv"), index=False)
    print(f"[{strategy}] 原始信号 → out/{strategy}_signals_raw.csv")

    store = load_klines(codes)
    bench = load_bench()
    if not bench:
        print("警告：无指数基准，超额指标为 NaN")
    print(f"[{strategy}] 扫描除权/新股跳空…", flush=True)
    jumps = load_jump_dates(codes)
    enriched, meta = enrich(sig, store, bench, jumps=jumps)
    print(f"[{strategy}] 前向收益完成：有效 {len(enriched)} 条，剔除 {meta}", flush=True)
    en_path = os.path.join(C.OUT_DIR, f"{strategy}_signals.csv")
    enriched.to_csv(en_path, index=False)
    print(f"[{strategy}] 信号+收益表 → {en_path}")
    with open(os.path.join(C.OUT_DIR, f"{strategy}_meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--strategy", default="")
    ap.add_argument("--sample", type=int, default=0)
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args()

    os.makedirs(C.OUT_DIR, exist_ok=True)
    codes = json.load(open(C.UNIVERSE_RAW, encoding="utf-8"))
    names = {}
    if os.path.exists(C.NAME_MAP_JSON):
        names = json.load(open(C.NAME_MAP_JSON, encoding="utf-8"))

    if args.all:
        for s in STRATEGIES:
            run_one(s, codes, names, args.sample)
    elif args.strategy:
        if args.strategy not in STRATEGIES:
            print(f"未知策略 {args.strategy}，可选: {list(STRATEGIES)}")
            return
        # 映射策略 key -> rule_module 名
        run_one(args.strategy, codes, names, args.sample)
    else:
        print("需指定 --strategy <name> 或 --all")


if __name__ == "__main__":
    main()
