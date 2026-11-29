# -*- coding: utf-8 -*-
"""strategy_lab 验证引擎 v1。

读取 backtest_l1/out/*_signals.csv，按时间切 walk-forward folds，
输出 report.json 供策略验证台与 5 步执行闸门消费。

不联网、不接券商、不产生订单。所有指标仅用于策略稳健性比较，
不预测未来收益。
"""
import argparse
import datetime as dt
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd


def clamp01(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return 0.0
    if math.isnan(v):
        return 0.0
    return max(0.0, min(1.0, v))


def sharpe_ratio(series, periods):
    r = pd.Series(series).replace([np.inf, -np.inf], np.nan).dropna()
    if len(r) < 3:
        return 0.0
    sd = r.std(ddof=1)
    if not sd or np.isnan(sd):
        return 0.0
    return float(r.mean() / sd * math.sqrt(252.0 / periods))


def deflated_sharpe(series, trials, periods):
    """简化 Deflated Sharpe：Sharpe 减去多重试验期望最大值后做偏度峰度校正。"""
    r = pd.Series(series).replace([np.inf, -np.inf], np.nan).dropna()
    if len(r) < 5:
        return 0.0
    sr = sharpe_ratio(r, periods)
    if abs(sr) < 1e-9:
        return 0.0
    sd = r.std(ddof=1)
    if not sd or np.isnan(sd):
        return 0.0
    m = r.mean()
    skew = float(((r - m) ** 3).mean() / (sd ** 3))
    kurt = float(((r - m) ** 4).mean() / (sd ** 4))
    sr0 = math.sqrt(2.0 * math.log(max(2, int(trials))))
    denom = math.sqrt(max(1e-6, 1.0 - skew * sr + (kurt - 3.0) / 4.0 * sr * sr))
    return float((sr - sr0) / denom)


def status_from_score(score):
    if score >= 75:
        return "通过", 0.60
    if score >= 50:
        return "观察", 0.30
    return "否决", 0.0


def load_names(root):
    p = root / "backtest_l1" / "code_name_map.json"
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def prepare_frame(path, periods):
    df = pd.read_csv(path)
    ret_col = "fwdB_%d" % periods if "fwdB_%d" % periods in df.columns else "fwdA_%d" % periods
    bench_col = "benchB_%d" % periods if "benchB_%d" % periods in df.columns else "benchA_%d" % periods
    bench688_col = "benchB_688_%d" % periods if "benchB_688_%d" % periods in df.columns else "benchA_688_%d" % periods
    if ret_col not in df.columns:
        return None
    df["ret"] = pd.to_numeric(df[ret_col], errors="coerce")
    df["bench"] = pd.to_numeric(df[bench_col], errors="coerce")
    if bench688_col in df.columns:
        alt = pd.to_numeric(df[bench688_col], errors="coerce")
        df["bench"] = np.where(df["code"].astype(str).str.startswith("688"), alt, df["bench"])
    df["excess"] = df["ret"] - df["bench"]
    df = df.replace([np.inf, -np.inf], np.nan)
    df["date_D"] = df["date_D"].astype(str)
    return df


def fold_table(df, n_folds, periods, cost):
    dates = sorted(df["date_D"].unique())
    if not dates:
        return [], pd.DataFrame(), pd.DataFrame()
    n_folds = max(1, min(int(n_folds), len(dates)))
    chunks = np.array_split(np.array(dates), n_folds)
    folds = []
    for idx, ds in enumerate(chunks, 1):
        sub = df[df["date_D"].isin(ds)]
        r = sub["ret"].dropna()
        e = sub["excess"].dropna()
        rc = r - cost
        folds.append({
            "fold": idx,
            "from": str(ds[0]),
            "to": str(ds[-1]),
            "signals": int(len(sub)),
            "win_rate": round(float((r > 0).mean()), 4) if len(r) else 0.0,
            "mean_ret": round(float(r.mean()), 4) if len(r) else 0.0,
            "mean_excess": round(float(e.mean()), 4) if len(e) else 0.0,
            "win_rate_after_cost": round(float((rc > 0).mean()), 4) if len(rc) else 0.0,
            "sharpe": round(sharpe_ratio(r, periods), 3),
        })
    blind = df[df["date_D"].isin(chunks[-1])]
    return folds, blind, pd.DataFrame(folds)


def latest_signals(raw_path, names, limit=5):
    if not raw_path.exists():
        return []
    try:
        raw = pd.read_csv(raw_path)
    except Exception:
        return []
    if "date_D" not in raw.columns:
        return []
    raw["date_D"] = raw["date_D"].astype(str)
    last_date = raw["date_D"].max()
    sub = raw[raw["date_D"] == last_date].tail(limit)
    out = []
    for _, row in sub.iterrows():
        code = str(row.get("code", ""))
        out.append({
            "code": code,
            "name": names.get(code, code),
            "date": last_date,
            "close": row.get("close_D"),
            "turnover": row.get("turnover"),
            "volume_ratio": row.get("turnover_ratio"),
        })
    return out


def validate_one(spec, root, cfg, names, trials):
    source = root / spec["source"]
    if not source.exists():
        return {
            "id": spec["id"],
            "name": spec["name"],
            "status": "无数据",
            "score": 0,
            "position_cap": 0.0,
            "metrics": {},
            "folds": [],
            "latest_signals": [],
            "contract": {k: spec.get(k) for k in ("universe", "timeframe", "entry_rule", "exit_rule", "stop_rule", "sizing", "risk_budget")},
        }

    periods = int(cfg.get("primary_horizon", 5))
    cost = float(cfg.get("cost_bps_round_trip", 20)) / 10000.0
    df = prepare_frame(source, periods)
    if df is None or df.empty:
        raise RuntimeError("empty signals: " + spec["id"])

    folds, blind, _ = fold_table(df, int(cfg.get("folds", 4)), periods, cost)
    valid = df[df["excess"].notna()]
    if valid.empty:
        raise RuntimeError("no forward returns: " + spec["id"])

    win = float((valid["ret"] > 0).mean())
    mean_ret = float(valid["ret"].mean())
    mean_excess = float(valid["excess"].mean())
    blind_ret = blind["ret"].dropna()
    blind_win = float((blind_ret > 0).mean()) if len(blind_ret) else 0.0
    after_cost = valid["ret"] - cost
    win_cost = float((after_cost > 0).mean())
    mean_cost = float(after_cost.mean())

    fold_means = [f["mean_ret"] for f in folds] or [0.0]
    top_n = max(2, math.ceil(len(fold_means) / 2.0))
    top_idx = np.argsort(fold_means)[-top_n:]
    pbo_proxy = float(sum(fold_means[i] <= 0 for i in top_idx) / top_n)

    sr = sharpe_ratio(valid["excess"], periods)
    ds = deflated_sharpe(valid["excess"], trials, periods)

    score = 100.0 * (
        0.25 * clamp01(win / 0.60) +
        0.20 * clamp01(mean_excess / 0.030) +
        0.15 * clamp01(blind_win / 0.60) +
        0.15 * (1.0 - pbo_proxy) +
        0.15 * clamp01((ds + 1.0) / 3.0) +
        0.10 * clamp01((mean_cost + 0.020) / 0.040)
    )
    score = round(score, 1)
    status, cap = status_from_score(score)

    raw_path = root / spec.get("raw_source", spec["source"].replace("_signals.csv", "_signals_raw.csv"))
    return {
        "id": spec["id"],
        "name": spec["name"],
        "status": status,
        "score": score,
        "position_cap": cap,
        "metrics": {
            "signals": int(len(valid)),
            "win_rate": round(win, 4),
            "mean_ret": round(mean_ret, 4),
            "mean_excess": round(mean_excess, 4),
            "blind_win_rate": round(blind_win, 4),
            "win_rate_after_cost": round(win_cost, 4),
            "mean_ret_after_cost": round(mean_cost, 4),
            "pbo_proxy": round(pbo_proxy, 4),
            "deflated_sharpe": round(ds, 3),
            "excess_sharpe": round(sr, 3),
        },
        "folds": folds,
        "latest_signals": latest_signals(raw_path, names),
        "contract": {k: spec.get(k) for k in ("universe", "timeframe", "entry_rule", "exit_rule", "stop_rule", "sizing", "risk_budget")},
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="", help="repo root override, mainly for isolated local runs")
    ap.add_argument("--out", default="", help="report.json output path override")
    args = ap.parse_args()

    here = Path(__file__).resolve().parent
    root = Path(args.root).resolve() if args.root else here.parent
    cfg_path = here / "registry.json"
    if args.root:
        alt = root / "strategy_lab" / "registry.json"
        if alt.exists():
            cfg_path = alt
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    names = load_names(root)
    trials = len(cfg.get("strategies", [])) * max(1, int(cfg.get("folds", 4)))

    results = []
    for spec in cfg.get("strategies", []):
        results.append(validate_one(spec, root, cfg, names, trials))

    # 合并现成股票池适配卡（strong/ma/king/week）：A 级真实收益、B 级信号流未验证。
    # 去重与剔除由 pool_adapter 负责；失败不影响 L1 主报告。
    try:
        import pool_adapter
        pool_cards, dropped = pool_adapter.build(root)
        for card in pool_cards:
            # 去重：把池卡的最新信号并进同名 L1 卡，不新增重复卡
            merged = False
            for r in results:
                if r.get("id") == card.get("id") or (
                    "盗火线" in r.get("name", "") and "盗火线" in card.get("name", "")
                ) or ("高欣" in r.get("name", "") and "高欣" in card.get("name", "")):
                    seen = {(s.get("code"), s.get("date")) for s in r.get("latest_signals", [])}
                    for s in card.get("latest_signals", []):
                        if (s.get("code"), s.get("date")) not in seen:
                            r.setdefault("latest_signals", []).append(s)
                    r.setdefault("pool_signals", 0)
                    r["pool_signals"] += card.get("metrics", {}).get("signals", 0) or 0
                    merged = True
                    break
            if not merged:
                results.append(card)
        print("POOL_CARDS", len(pool_cards), "DROPPED", len(dropped))
    except Exception as e:
        print("POOL_ADAPTER_SKIPPED", repr(e))

    results.sort(key=lambda x: (x.get("score") is not None, x.get("score") or 0), reverse=True)
    # 总闸门只由 L1 回测卡（无 tier）决定；池卡口径不同（T+1/持仓收益），不主导仓位
    ranked = [r for r in results if r.get("status") != "无数据" and not r.get("tier")]
    best = ranked[0] if ranked else {"status": "无数据", "score": 0, "position_cap": 0.0, "name": "—"}

    all_dates = []
    for spec in cfg.get("strategies", []):
        p = root / spec.get("raw_source", spec["source"])
        if p.exists():
            try:
                d = pd.read_csv(p, usecols=["date_D"])
                all_dates.extend(d["date_D"].astype(str).tolist())
            except Exception:
                pass

    # data_asof 取所有卡（含新池）里的最新日期，避免 badge 停在 L1 旧缓存日
    card_dates = [str(c.get("data_asof", "")) for c in results if c.get("data_asof")]
    all_asof = [d for d in all_dates + card_dates if d]
    now = dt.datetime.now().replace(microsecond=0)
    report = {
        "generated_at": now.isoformat(sep=" "),
        "data_asof": max(all_asof) if all_asof else "",
        "engine_version": cfg.get("engine_version", "v1"),
        "site_version": cfg.get("site_version", ""),
        "primary_horizon": cfg.get("primary_horizon", 5),
        "cost_bps_round_trip": cfg.get("cost_bps_round_trip", 20),
        "overall": {
            "status": best.get("status", "无数据"),
            "score": best.get("score", 0),
            "position_cap": best.get("position_cap", 0.0),
            "top_strategy": best.get("name", "—"),
        },
        "strategies": results,
        "note": "总闸门只由 5 张 L1 回测卡决定；A级池卡为真实 T+1/持仓收益口径，B级池卡为信号流未验证，均不主导仓位。PBO/Deflated Sharpe 为简化实现，仅用于策略间比较，不预测未来收益。",
    }

    out_path = Path(args.out).resolve() if args.out else (root / "strategy_lab" / "report.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8"))

    audit_path = out_path.parent / "audit.jsonl"
    audit_entry = {
        "ts": report["generated_at"],
        "engine": report["engine_version"],
        "data_asof": report["data_asof"],
        "top": report["overall"]["top_strategy"],
        "status": report["overall"]["status"],
        "scores": {r["id"]: r.get("score", 0) for r in results},
    }
    with audit_path.open("ab") as f:
        f.write((json.dumps(audit_entry, ensure_ascii=False) + "\n").encode("utf-8"))

    print("REPORT", out_path)
    print("TOP", report["overall"])
    for r in results:
        print("STRATEGY", r["id"], r["status"], r["score"], r.get("metrics", {}).get("win_rate", 0))


if __name__ == "__main__":
    main()
