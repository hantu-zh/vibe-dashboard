# -*- coding: utf-8 -*-
"""现成股票池 -> 策略验证卡 适配器。

把 strong / ma-strategy / king / week 四个页面已有的股票池，
适配成与 validate.py 输出完全一致的策略卡结构，合并进 report.json。

铁律：
1. 不编数据。有真实事后收益的 A 级池（strategy_tabs / abc_pool）才算分数和胜率；
   只有名单/计划价的 B 级池一律标"未验证"，胜率留空、综合分不计入总闸门。
2. 去重：高欣季度环比并入 L1 高欣；盗火线蓄势并入 L1 盗火线。
3. 剔除：无持仓且长期无信号的僵尸策略、样本量过小的信号类别。
4. 不联网、不接券商、不产生订单。
"""
import datetime as dt
import json
import math
from pathlib import Path


def clamp01(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return 0.0
    if math.isnan(v):
        return 0.0
    return max(0.0, min(1.0, v))


def load_json(root, rel):
    p = root / rel
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def days_old(date_str, today):
    s = str(date_str or "").replace("-", "")[:8]
    if len(s) != 8 or not s.isdigit():
        return None
    try:
        d = dt.date(int(s[:4]), int(s[4:6]), int(s[6:8]))
    except ValueError:
        return None
    return (today - d).days


def base_card(sid, name, tier, source, data_asof, universe, timeframe, entry_rule,
              exit_rule, stop_rule, sizing, risk_budget):
    return {
        "id": sid,
        "name": name,
        "tier": tier,
        "data_source": source,
        "data_asof": data_asof,
        "status": "未验证",
        "score": None,
        "position_cap": 0.0,
        "metrics": {},
        "folds": [],
        "latest_signals": [],
        "contract": {
            "universe": universe, "timeframe": timeframe,
            "entry_rule": entry_rule, "exit_rule": exit_rule,
            "stop_rule": stop_rule, "sizing": sizing, "risk_budget": risk_budget,
        },
        "note": "",
    }


# ---------- A 级：有真实事后收益，可算分数 ----------

def from_strategy_tabs(root, today):
    """杰克船长 / 船长钓鱼战法：逐笔带 t1_pct / t5_pct 真实收益。"""
    d = load_json(root, "strategy_tabs.json")
    if not d:
        return [], []
    out, dropped = [], []
    for s in d.get("strategies", []):
        key = str(s.get("key", ""))
        # 高欣季度环比并入 L1 高欣，不单独出卡
        if "高欣" in key:
            dropped.append({"id": "tab_" + key, "name": key, "reason": "去重并入 L1 高欣卡"})
            continue
        summary = s.get("summary") or {}
        days = s.get("days") or []
        # 逐笔收益：优先用 t1/t5 的汇总统计（页面已按选出日收盘价为基准算好）
        t1 = summary.get("t1") or {}
        t5 = summary.get("t5") or {}
        n = int(summary.get("n") or 0)
        if n < 10:
            dropped.append({"id": "tab_" + key, "name": key, "reason": "样本不足10"})
            continue
        fold_rows = []
        for day in days:
            st = day.get("stats") or {}
            dt1 = st.get("t1") or {}
            fold_rows.append({
                "fold": len(fold_rows) + 1,
                "from": day.get("date", ""),
                "to": day.get("date", ""),
                "signals": int(st.get("n") or 0),
                "win_rate": round(clamp01((dt1.get("win") or 0) / 100.0), 4),
                "mean_ret": round((dt1.get("avg") or 0) / 100.0, 4),
            })
        # 最新一批 picks
        latest = []
        for day in days:
            for p in (day.get("picks") or [])[:5]:
                latest.append({"code": str(p.get("code", "")), "name": p.get("name", ""),
                               "date": day.get("date", ""), "close": p.get("close"),
                               "score": p.get("score")})
            if latest:
                break
        win1 = clamp01((t1.get("win") or 0) / 100.0)
        avg1 = (t1.get("avg") or 0) / 100.0
        win5 = clamp01((t5.get("win") or 0) / 100.0) if t5 else None
        # 综合分：T+1 胜率为主（样本更全），T+5 作加分，都无则 0
        score = round(100.0 * (0.6 * win1 + 0.4 * clamp01(avg1 / 0.03)), 1)
        if t5:
            score = round(0.75 * score + 25.0 * win5, 1)
        status = "通过" if score >= 75 else ("观察" if score >= 50 else "否决")
        cap = 0.60 if status == "通过" else (0.30 if status == "观察" else 0.0)
        card = base_card("tab_" + key, key, "A（真实收益）", "strategy_tabs.json",
                         str(d.get("data_through", "")), "strong.html 选股池", "日线",
                         "战法精选（逐日明细）", "持有 T+1 / T+5", "不设固定止损", "按推荐仓位",
                         "见选股 tag 建议")
        card.update({
            "status": status, "score": score, "position_cap": cap,
            "metrics": {
                "signals": n,
                "win_rate": round(win1, 4),
                "mean_ret": round(avg1, 4),
                "blind_win_rate": round(win5, 4) if win5 is not None else None,
                "t5_mean_ret": round((t5.get("avg") or 0) / 100.0, 4) if t5 else None,
            },
            "folds": fold_rows,
            "latest_signals": latest,
            "note": "胜率来自页面逐笔 T+1 实际收益（选出日收盘价为基准）；T+5 未到期的不计入。非 walk-forward 口径。",
        })
        out.append(card)
    return out, dropped


def from_abc_pool(root, today):
    """ABC 月线池：member 带 pnl / ok 真实收益。"""
    d = load_json(root, "king/abc_pool.json")
    if not d:
        return [], []
    members = d.get("members") or []
    ok_list = [m for m in members if str(m.get("ok", "")) in ("1", "True", "true")]
    n = len(members)
    if n < 10:
        return [], []
    win = clamp01(len(ok_list) / n)
    pnls = []
    for m in ok_list:
        try:
            pnls.append(float(m.get("pnl")))
        except (TypeError, ValueError):
            pass
    avg = (sum(pnls) / len(pnls) / 100.0) if pnls else 0.0
    score = round(100.0 * (0.6 * win + 0.4 * clamp01(avg / 0.10)), 1)
    status = "通过" if score >= 75 else ("观察" if score >= 50 else "否决")
    cap = 0.60 if status == "通过" else (0.30 if status == "观察" else 0.0)
    latest = [{"code": m.get("code", ""), "name": m.get("name", ""),
               "date": m.get("entry", ""), "close": m.get("price"),
               "grade": m.get("grade")} for m in members[:5]]
    meta = d.get("meta") or {}
    card = base_card("abc_pool", "ABC月线池", "A（真实收益）", "king/abc_pool.json",
                     str(meta.get("asof", "")), "月线核心池", "月线",
                     "月末再平衡：满36月+月线多头+动能改善", "持有至下月末", "月线止损规则",
                     "等权分层", "单票不超过10%")
    card.update({
        "status": status, "score": score, "position_cap": cap,
        "metrics": {"signals": n, "win_rate": round(win, 4), "mean_ret": round(avg, 4),
                    "winners": len(ok_list)},
        "latest_signals": latest,
        "note": "胜率=池内 pnl 为正的会员占比，均值取正收益会员。月线持仓池口径，非短线信号胜率。",
    })
    return [card], []


# ---------- B 级：只有名单/评分/计划价，一律"未验证"，不编胜率 ----------

def from_week(root, today):
    d = load_json(root, "short_week.json")
    if not d:
        return [], []
    buckets = {}
    for day in d.get("days", []):
        date = day.get("date", "")
        for w in (day.get("windows") or {}).values():
            for p in (w.get("picks") or []):
                sig = str(p.get("signal") or "其他")
                buckets.setdefault(sig, []).append((date, p))
    out, dropped = [], []
    # 去重：盗火线蓄势并入 L1 盗火线
    for sig, items in buckets.items():
        if "盗火线" in sig:
            dropped.append({"id": "week_" + sig, "name": sig, "reason": "去重并入 L1 盗火线卡"})
            continue
        n = len(items)
        if n < 10:
            dropped.append({"id": "week_" + sig, "name": sig, "reason": "样本不足10（%d）" % n})
            continue
        date, sample = items[0]
        latest = []
        for dd, p in items[:5]:
            latest.append({"code": str(p.get("code", "")), "name": p.get("name", ""),
                           "date": dd, "close": p.get("price"), "target": p.get("target"),
                           "stop": p.get("stop")})
        card = base_card("week_" + sig, sig, "B（信号流）", "short_week.json",
                         str(date), "短线全市场", "日线", sig, "按计划目标价", "按计划止损价",
                         str(sample.get("position", "—")), "单票不超过10%")
        card.update({
            "metrics": {"signals": n, "sample_notice": "有目标价/止损价，无事后兑现数据"},
            "latest_signals": latest,
            "note": "来自 week 页当日信号计划；只有 entry/target/stop 计划价，无实际结果，不计算胜率。",
        })
        out.append(card)
    return out, dropped


def from_ma_pool(root, today):
    d = load_json(root, "ma_strategy_pool.json")
    if not d:
        return [], []
    stocks = d.get("stocks") or []
    n = len(stocks)
    if n < 10:
        return [], []
    latest = [{"code": s.get("code", ""), "name": s.get("name", ""),
               "close": s.get("price"), "score": (s.get("strategies") or [{}])[0].get("score")}
              for s in stocks[:5]]
    meta = d.get("meta") or {}
    card = base_card("ma_pullback", "回踩低吸", "B（信号流）", "ma_strategy_pool.json",
                     str(meta.get("generated", ""))[:10], "全市场5014只筛选", "日线",
                     "缩量回踩MA25获支撑，多头排列未坏", "—", "—", "等权", "单票不超过10%")
    card.update({
        "metrics": {"signals": n, "sample_notice": "有入选评分，无事后收益"},
        "latest_signals": latest,
        "note": "来自盯盘参考页；score 为入选评分（非胜率），无事后兑现数据，不计算胜率。",
    })
    return [card], []


def from_abc_preview(root, today):
    d = load_json(root, "king/abc_preview.json")
    if not d:
        return [], []
    items = d.get("preview") or []
    n = len(items)
    if n < 10:
        return [], []
    latest = [{"code": x.get("code", ""), "name": x.get("name", ""),
               "close": x.get("close"), "grade": x.get("grade")} for x in items[:5]]
    card = base_card("abc_preview", "ABC每周预选", "B（信号流）", "king/abc_preview.json",
                     str(d.get("as_of", "")), "月线预备池", "周线/月线",
                     "月末条件预选，未确认入池", "观察", "—", "观察不计仓", "0%")
    card.update({
        "metrics": {"signals": n, "sample_notice": "预选观察，未确认、无事后收益"},
        "latest_signals": latest,
        "note": "每周预选观察池，尚未并入主表；无事后收益，不计算胜率、不计仓位。",
    })
    return [card], []


def from_king_picks(root, today):
    """king 精选：最后信号距今过久且无持仓 -> 剔除。"""
    d = load_json(root, "king/picks.json")
    if not d:
        return [], []
    status = d.get("status") or {}
    last = status.get("last_signal_date", "")
    age = days_old(last, today)
    if status.get("open_position") is False and (age is None or age > 30):
        return [], [{"id": "king_picks", "name": "king精选",
                     "reason": "无持仓且最后信号距今 %s 天，实质暂停" % age}]
    return [], [{"id": "king_picks", "name": "king精选", "reason": "未纳入（不满足接入条件）"}]


def build(root, today=None):
    root = Path(root)
    today = today or dt.date.today()
    cards, dropped = [], []
    for fn in (from_strategy_tabs, from_abc_pool, from_week, from_ma_pool,
               from_abc_preview, from_king_picks):
        cs, ds = fn(root, today)
        cards.extend(cs)
        dropped.extend(ds)
    # B 级排前按信号数降序；A 级按分数降序，A 在前
    cards.sort(key=lambda c: (0 if str(c.get("tier", "")).startswith("A") else 1,
                              -(c.get("score") or 0), -(c.get("metrics", {}).get("signals") or 0)))
    return cards, dropped


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    cards, dropped = build(a.root)
    Path(a.out).write_bytes(json.dumps(cards, ensure_ascii=False, indent=2).encode("utf-8"))
    print("CARDS", len(cards))
    for c in cards:
        print(" ", c["id"], c["tier"], c["status"], c.get("score"))
    print("DROPPED", len(dropped))
    for d in dropped:
        print(" -", d["id"], d["reason"])
