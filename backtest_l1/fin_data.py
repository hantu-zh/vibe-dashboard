# -*- coding: utf-8 -*-
"""高欣季度环比：财务数据加载与「单季 / 环比」推导。

数据源：东方财富「业绩报表」RPT_LICO_FN_CPD（fetch_fin.py 抓取的 raw_{period}.json）。
口径要点：
  * 接口给的是**累计值**（TOTAL_OPERATE_INCOME 累计营收 / PARENT_NETPROFIT 累计归母净利），
    需自行差分出**单季值**；Q1 单季＝Q1 累计，Q2＝H1−Q1，Q3＝前三季−H1，Q4＝全年−前三季。
  * 环比 QoQ = (本期单季 − 上期单季) / |上期单季| × 100，Q1 的上期为上一年 Q4。
  * 信号日必须用 NOTICE_DATE（公告日期）而非 REPORTDATE（报告期），否则引入前视偏差。
"""
import json
import os

BASE = os.path.dirname(os.path.abspath(__file__))
FIN_DIR = os.path.join(BASE, "data", "fin")

# 报告期 → (年份, 季度序号)
_Q_ORDER = {"03-31": 1, "06-30": 2, "09-30": 3, "12-31": 4}


def _period_key(p):
    y, md = p.split("-")[0], "-".join(p.split("-")[1:])
    return int(y), _Q_ORDER.get(md, 0)


def load_raw(universe=None):
    """读取所有 raw_{period}.json，返回 {period: [row, ...]}（可选按股票池过滤）。"""
    out = {}
    if not os.path.isdir(FIN_DIR):
        return out
    for fn in sorted(os.listdir(FIN_DIR)):
        if not fn.startswith("raw_") or not fn.endswith(".json"):
            continue
        period = fn[4:-5]
        try:
            rows = json.load(open(os.path.join(FIN_DIR, fn), encoding="utf-8"))
        except Exception:
            continue
        if universe is not None:
            uset = set(universe)
            rows = [r for r in rows if str(r.get("SECURITY_CODE", "")) in uset]
        out[period] = rows
    return out


def _f(v):
    try:
        if v is None or v == "":
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def build_quarterly(raw, universe=None):
    """构造每票的季度序列。

    返回 {code: [ {period, notice, cum_rev, cum_np, sq_rev, sq_np, qoq_np, qoq_rev,
                    roe, gm, rev_yoy, np_yoy, name}, ... ]}  按报告期升序。
    """
    by_code = {}
    for period, rows in raw.items():
        y, q = _period_key(period)
        if not q:
            continue
        for r in rows:
            code = str(r.get("SECURITY_CODE", "")).strip()
            if not code:
                continue
            if universe is not None and code not in universe:
                continue
            notice = (r.get("NOTICE_DATE") or "")[:10]
            if not notice:
                continue
            by_code.setdefault(code, []).append({
                "period": period,
                "year": y,
                "q": q,
                "notice": notice,
                "name": r.get("SECURITY_NAME_ABBR") or "",
                "cum_rev": _f(r.get("TOTAL_OPERATE_INCOME")),
                "cum_np": _f(r.get("PARENT_NETPROFIT")),
                "roe": _f(r.get("WEIGHTAVG_ROE")),
                "gm": _f(r.get("XSMLL")),
                "rev_yoy": _f(r.get("YSTZ")),
                "np_yoy": _f(r.get("SJLTZ")),
            })

    result = {}
    for code, items in by_code.items():
        items.sort(key=lambda x: (x["year"], x["q"]))
        # 差分出单季值（同一会计年度内累计值相减）
        prev_cum_rev = {"v": None, "y": None}
        prev_cum_np = {"v": None, "y": None}
        for it in items:
            if prev_cum_np["y"] == it["year"]:
                it["sq_np"] = (None if (it["cum_np"] is None or prev_cum_np["v"] is None)
                               else it["cum_np"] - prev_cum_np["v"])
                it["sq_rev"] = (None if (it["cum_rev"] is None or prev_cum_rev["v"] is None)
                                else it["cum_rev"] - prev_cum_rev["v"])
            else:
                it["sq_np"] = it["cum_np"]
                it["sq_rev"] = it["cum_rev"]
            prev_cum_np = {"v": it["cum_np"], "y": it["year"]}
            prev_cum_rev = {"v": it["cum_rev"], "y": it["year"]}
        # 环比：用相邻两个单季值（跨年时上期为上一年 Q4）
        for k, it in enumerate(items):
            qoq_np = qoq_rev = None
            if k > 0 and items[k]["year"] == items[k - 1]["year"] or k > 0:
                p = items[k - 1]
                # 仅当与上一条为连续季度时才计算（缺一期则不计算，交给调用方降级）
                consecutive = ((p["year"] == it["year"] and p["q"] == it["q"] - 1)
                               or (it["q"] == 1 and p["q"] == 4 and p["year"] == it["year"] - 1))
                if consecutive and p.get("sq_np") not in (None, 0) and it.get("sq_np") is not None:
                    qoq_np = (it["sq_np"] - p["sq_np"]) / abs(p["sq_np"]) * 100.0
                if consecutive and p.get("sq_rev") not in (None, 0) and it.get("sq_rev") is not None:
                    qoq_rev = (it["sq_rev"] - p["sq_rev"]) / abs(p["sq_rev"]) * 100.0
            it["qoq_np"] = qoq_np
            it["qoq_rev"] = qoq_rev
        result[code] = items
    return result
