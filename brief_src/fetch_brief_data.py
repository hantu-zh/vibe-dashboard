#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""每日短评卡 · 数据提取器

从 vibe-dashboard 线上数据源抓取 ETF 资金观测台 + 跨资产共振的最新读数，
计算关键派生量，输出口径化的 digest.json 与人可读的 digest.md。
文案生成端只读 digest，不直接解析原始大 JSON，避免口径读错。

用法: python fetch_brief_data.py
输出: 同目录 digest.json / digest.md
"""
import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE = "https://hantu-zh.github.io/vibe-dashboard/"
# 方案B：简报 workflow 前置重算 ETF 快照/信号到工作区后，用 BRIEF_LOCAL_ETF=1
# 让本脚本直接读本地产物，避免依赖 Pages 发布延迟（早间 Pages 上可能还是隔夜版）。
# 仅覆盖两个核心 ETF 源；其余源仍走线上公开 URL。
LOCAL_ETF = os.environ.get("BRIEF_LOCAL_ETF", "").strip() == "1"
SOURCES = {
    "etf_snapshot": "etf/data/snapshot.json",
    "etf_signal": "etf/data/signal.json",
    "regime": "regime_data.json",
    "ai": "ai_analysis_data.json",
    "veto": "etf_veto_comment.json",
    # 大盘分析三块（只读线上公开数据，失败均降级不阻断主简报）
    "breadth": "breadth_snapshot.json",
    "gjd": "gjd_data.json",
    "chan": "chan_report.html",  # 缠论结论文字内嵌在静态报告 HTML 中
    # 市场活跃度备选源：当 breadth 快照 stale 时顶上（板块轮动 + RPS 强弱）
    # 两个源都必须新鲜（日期 == 期望交易日）才可用，否则整段跳过，绝不用旧数据
    "sector_snapshot": "sector_snapshot.json",
    "sector_funnel": "sector_funnel.json",
}


def fetch_text(path):
    """抓取原始文本（HTML 用），与 fetch(JSON) 共用超时/UA。"""
    req = urllib.request.Request(BASE + path, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "ignore")
HERE = Path(__file__).resolve().parent
CST = timezone(timedelta(hours=8))

# A 股休市日（仅列「工作日里的法定休市日」；周末由 weekday 判断，调休上班的周末 A 股仍不开市）
# 来源：上交所《关于 2026 年部分节假日休市安排的通知》，2027 按国务院办公厅放假安排推算
# （交易所细则以公告为准，每年 12 月更新次年日期）
MARKET_CLOSED = {
    # 2026：元旦 / 春节 / 清明 / 劳动节 / 端午 / 中秋 / 国庆
    "2026-01-01", "2026-01-02",
    "2026-02-16", "2026-02-17", "2026-02-18", "2026-02-19", "2026-02-20", "2026-02-23",
    "2026-04-06",
    "2026-05-01", "2026-05-04", "2026-05-05",
    "2026-06-19",
    "2026-09-25",
    "2026-10-01", "2026-10-02", "2026-10-05", "2026-10-06", "2026-10-07",
    # 2027：春节 2/5-2/13、国庆 10/1-10/7 等（长假DAY逐日列出）
    "2027-01-01",
    "2027-02-05", "2027-02-08", "2027-02-09", "2027-02-10", "2027-02-11", "2027-02-12",
    "2027-04-05",
    "2027-05-03", "2027-05-04", "2027-05-05",
    "2027-06-09",
    "2027-09-15",
    "2027-10-01", "2027-10-04", "2027-10-05", "2027-10-06", "2027-10-07",
}


def is_trading_day(d):
    """A 股交易日：工作日且不在法定休市表（周末/调休周末都不开市）。"""
    return d.weekday() < 5 and d.isoformat() not in MARKET_CLOSED


def prev_trading_day(d):
    """d 之前（不含 d）最近一个交易日；30 天上限足以跨任一长假。"""
    x = d - timedelta(days=1)
    for _ in range(30):
        if is_trading_day(x):
            return x
        x -= timedelta(days=1)
    return x


def next_trading_day(d):
    """d 之后（不含 d）最近一个交易日；30 天上限足以跨任一长假。"""
    x = d + timedelta(days=1)
    for _ in range(30):
        if is_trading_day(x):
            return x
        x += timedelta(days=1)
    return x


def is_last_trading_day_of_week(d):
    """d 是否为其所在自然周（ISO 周一~周日）的最后一个交易日。

    判定口径：d 本身是交易日，且下一个交易日已跨到另一个 ISO 周。
    这样节前周（周五休市、周四为最后交易日）也能正确命中，
    普通周则由周五命中。长假跨周时，节前最后一个交易日自然命中。
    """
    try:
        if not is_trading_day(d):
            return False
        nxt = next_trading_day(d)
        return nxt.isocalendar()[:2] != d.isocalendar()[:2]
    except Exception:
        return False


def expected_trade_day(n):
    """当前应得的最新交易日：交易日 15:00 收盘后=当天；收盘前/周末/节假日=最近交易日。"""
    d = n.date()
    if is_trading_day(d):
        return d if n.hour >= 15 else prev_trading_day(d)
    return prev_trading_day(d)


def fetch(path):
    # 方案B：前置采集已把当日 ETF 快照/信号写到工作区，优先读本地，
    # 避免早间 Pages 仍是隔夜版导致简报用错配数据；仅覆盖两个核心 ETF 源。
    if LOCAL_ETF and path in ("etf/data/snapshot.json", "etf/data/signal.json"):
        local = HERE.parent / path
        if local.exists():
            return json.loads(local.read_text(encoding="utf-8"))
    req = urllib.request.Request(BASE + path, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def yi(v):
    """元 -> 亿元，保留 1 位"""
    return round((v or 0) / 1e8, 1)


def pct(v):
    return None if v is None else round(v * 100, 2)


def trailing_count(arr, predicate):
    n = 0
    for v in reversed(arr):
        if v is not None and predicate(v):
            n += 1
        else:
            break
    return n


def last_cross(arr, dates, hi=2.5):
    """最近一次上穿 hi 档的日期与指数位置"""
    for i in range(len(arr) - 1, 0, -1):
        if arr[i] is not None and arr[i - 1] is not None and arr[i] >= hi and arr[i - 1] < hi:
            return {"date": dates[i], "index": i, "bars_ago": len(arr) - 1 - i}
    return None


def plain(html):
    """去掉页面文案里的 HTML 标签，保留中文字面值"""
    return re.sub(r"<[^>]+>", "", html or "")


def build_veto(raw):
    """双确认图：融资余额周环比 vs 沪深300 周环比，周度口径，单独标注数据日"""
    if not raw:
        return None
    ch = raw.get("chart") or {}
    weeks = ch.get("weeks") or []          # [date, fin%, idx%, both, veto]
    kv = raw.get("kv") or {}
    meta = ch.get("meta") or {}
    asof = raw.get("asof") or {}
    badge = plain(kv.get("veto_badge"))
    m = re.search(r"连降计数\s*(\d+)\s*周\s*/\s*N=(\d+)", badge)
    fall, n = (int(m.group(1)), int(m.group(2))) if m else (None, 4)
    # 最近一段“两柱同时朝下”的连续周
    run = []
    for w in reversed(weeks):
        if len(w) >= 5 and w[1] is not None and w[2] is not None and w[1] < 0 and w[2] < 0:
            run.append(w)
        else:
            break
    run = list(reversed(run))
    # VETO 历史触发次数
    hm = re.search(r"(\d+)\s*次", plain(kv.get("nval_count")))
    hist = int(hm.group(1)) if hm else None
    # 指数收盘（页面上 probe_a 里给出）
    cm = re.search(r"(\d+\.\d+)\s*MA20", plain(kv.get("probe_a")))
    close = float(cm.group(1)) if cm else None
    # 全历史最长“两柱同时朝下”连续段
    runs = []
    cur = []
    for w in weeks:
        if len(w) >= 5 and w[1] is not None and w[2] is not None and w[1] < 0 and w[2] < 0:
            cur.append(w)
        else:
            if cur:
                runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)
    longest = max(runs, key=len) if runs else []
    last = weeks[-1] if weeks else []
    return {
        "asof": asof,
        "generated_at": raw.get("generated_at"),
        "last_fin": meta.get("last_fin"),
        "last_idx": meta.get("last_idx"),
        "t1_missing": bool(meta.get("t1_missing")),
        "veto_badge": badge,
        "veto_triggered": "未触发" not in badge if badge else None,
        "fin_down_streak": fall,
        "n_threshold": n,
        "hist_veto_count": hist,
        "hs300_close": close,
        "last_week": {"date": last[0], "fin": last[1], "idx": last[2],
                      "both": last[3], "veto": last[4]} if last else None,
        "data_date": raw.get("date"),   # 顶层数据日（如 2026-11-21），供周度新鲜度判定
        "both_down_run": [{"date": w[0], "fin": w[1], "idx": w[2], "veto": w[4]} for w in run],
        "longest_both_run": {
            "start": longest[0][0], "end": longest[-1][0], "weeks": len(longest),
            "veto_weeks": [w[0] for w in longest if len(w) > 4 and w[4]],
        } if longest else None,
        "recent_weeks": [{"date": w[0], "fin": w[1], "idx": w[2], "both": w[3], "veto": w[4]}
                         for w in weeks[-8:]],
        "verdict": plain(kv.get("verdict")),
        "map_cur": plain(kv.get("map_cur")),
    }


FACTOR_LABELS = {
    "max_lb": "最高连板", "lb_cnt": "连板家数", "up_down_ratio": "涨跌比",
    "zt_dt": "涨停+跌停", "bomb_rate": "炸板率", "up_ratio": "上涨占比",
}
FACTOR_MAX = {"max_lb": 20, "lb_cnt": 15, "up_down_ratio": 15,
              "zt_dt": 15, "bomb_rate": 15, "up_ratio": 20}
LEVEL_TXT = {"green": "强势", "yellow": "震荡", "red": "退潮冰点"}


def build_breadth(raw):
    """市场宽度/情绪：只做状态识别，不把情绪分当买卖信号。
    displayable=false 时返回 None（数据不足/非交易日，不显示这一段）。"""
    if not raw or not raw.get("displayable"):
        return None
    factors = raw.get("factors") or {}
    # 贡献排序：按得分/满分比例（谁拿满、谁拖后腿）
    ranked = []
    for k, v in factors.items():
        if isinstance(v, (int, float)):
            mx = FACTOR_MAX.get(k, 100)
            ranked.append({"key": k, "label": FACTOR_LABELS.get(k, k),
                           "score": v, "max": mx, "full": v >= mx})
    ranked.sort(key=lambda x: -(x["score"] / x["max"] if x["max"] else 0))
    rawd = raw.get("raw") or {}
    der = raw.get("derived") or {}
    return {
        "trading_day": raw.get("trading_day"),
        "as_of": raw.get("as_of"),
        "score": raw.get("score"),
        "level": raw.get("level"),
        "level_txt": LEVEL_TXT.get(raw.get("level"), raw.get("level")),
        "coverage": raw.get("coverage"),
        "coverage_total": raw.get("coverage_total"),
        "data_quality": raw.get("data_quality"),
        "backfill": bool(raw.get("backfill")),
        "up": rawd.get("up"), "down": rawd.get("down"), "flat": rawd.get("flat"),
        "total": rawd.get("total"), "zt": rawd.get("zt"), "dt": rawd.get("dt"),
        "max_lb": rawd.get("max_lb"),
        "seal_rate": round(der.get("seal_rate"), 2) if der.get("seal_rate") is not None else None,
        "up_ratio": round(der.get("up_ratio"), 1) if der.get("up_ratio") is not None else None,
        "factors": ranked,
    }



def build_activity(snap_raw, funnel_raw, expected):
    """市场活跃度备选口径：只用板块轮动 + RPS 强弱，不碰情绪分/涨跌家数。
    关键约束：两个源的交易日都必须 == expected（严格新鲜），否则返回 None——
    绝不用旧板块数据冒充当天活跃度。失败/过期一律降级为 None，不阻断主简报。"""
    if not snap_raw or not funnel_raw:
        return None
    try:
        # sector_snapshot.updated = "2026-12-01 15:54"；sector_funnel.date/asof = "2026-12-01"
        sdate = str(snap_raw.get("updated") or "")[:10]
        fdate = str(funnel_raw.get("date") or funnel_raw.get("asof") or "")[:10]
        if not sdate or not fdate or sdate != expected.isoformat() or fdate != expected.isoformat():
            return None
        ind = snap_raw.get("industry") or []
        con = snap_raw.get("concept") or []
        boards = funnel_raw.get("boards") or []
        ind_up = sum(1 for x in ind if (x.get("change") or 0) > 0)
        con_up = sum(1 for x in con if (x.get("change") or 0) > 0)
        top_ind = sorted(ind, key=lambda x: x.get("change") or 0, reverse=True)[:3]
        top_con = sorted(con, key=lambda x: x.get("change") or 0, reverse=True)[:3]
        top_board = sorted(boards, key=lambda x: x.get("score") or 0, reverse=True)[:3]
        return {
            "data_date": expected.isoformat(),
            "source": "板块轮动 + RPS（备选口径）",
            "industry_up": ind_up, "industry_total": len(ind),
            "concept_up": con_up, "concept_total": len(con),
            "top_industry": [{"name": x.get("name"), "change": x.get("change")} for x in top_ind],
            "top_concept": [{"name": x.get("name"), "change": x.get("change")} for x in top_con],
            "signal_count": funnel_raw.get("total_signals"),
            "top_board": [{"name": b.get("name"), "rps60": b.get("rps60"), "score": b.get("score")}
                          for b in top_board],
        }
    except Exception as e:
        print(f"activity build skipped: {type(e).__name__}: {e}", file=sys.stderr)
        return None


def build_gjd(raw):
    """国家队托底：存量占比与净申购强度。口径 = 存量托底，区别于 ETF 段的资金流向。
    brief.signals / brief.metrics 是页面现成汇总，直接取，避免自行换算出错。"""
    if not raw:
        return None
    brief = raw.get("brief") or {}
    sig = brief.get("signals") or []
    met = brief.get("metrics") or {}
    meta = raw.get("meta") or {}
    sig_map = {x.get("label"): x.get("value") for x in sig if isinstance(x, dict)}
    return {
        "as_of": brief.get("asOf") or meta.get("cutoff"),
        "state": brief.get("state"),
        "ratio": meta.get("lastRatio"),          # 占沪深300流通市值比（本身即百分数，如 0.8613 表示 0.8613%）
        "ratio_pct": round(meta.get("lastRatio") or 0, 3),
        "ratio_pct252": sig_map.get("占比 252 日分位") or (f"{met['ratioPct252']}%" if met.get("ratioPct252") is not None else None),
        "net20_bp": sig_map.get("20D 净申购") or (f"+{met['net20']} bp" if met.get("net20") is not None else None),
        "px20": sig_map.get("近 20 日指数") or (f"+{met['dPx20']}%" if met.get("dPx20") is not None else None),
        "aum_yi": met.get("aum"),
        "generated": meta.get("generatedAtBeijing"),
        "stat_significant": "未达到统计显著" in (brief.get("conclusion") or ""),
    }


def build_chan(html):
    """大盘技术结构：只取结论文字（结构位置第一句 + 今日预案状态行），只讲位置不讲预测。
    从静态报告 HTML 的 <h2>一、综合结论</h2><div class="ok"> 与 <div class="plan-state"> 提取。"""
    if not html:
        return None
    # 数据截至（报告头）
    dm = re.search(r"数据截至\s*(\d{4}-\d{2}-\d{2})", html)
    # 综合结论第一句：从 .ok 起点到第一个 <br>
    m1 = re.search(r"一、综合结论</h2>\s*<div class=\"ok\">(.*?)<br", html, re.S)
    first = plain(m1.group(1)).strip() if m1 else None
    # 今日预案状态行
    m2 = re.search(r"<div class=\"plan-state\">(.*?)</div>", html, re.S)
    plan = plain(m2.group(1)).strip() if m2 else None
    if not first and not plan:
        return None
    # 指数现价/涨跌幅（结构位抓手）
    mi = re.search(r"id=\"idxPrice\"[^>]*>([\d.]+)", html) or re.search(r"上证指数</?[^>]*>\s*([\d.]+)", html)
    return {
        "data_date": dm.group(1) if dm else None,
        "verdict_first": first,
        "plan_state": plan,
    }


def fetch_macro():
    """截稿时外围速览：标普500 / 沪深300 / 纽约原油 / 纽约黄金。
    任一接口异常时返回已取到的部分，绝不阻断主简报。"""
    items = []
    h = {"User-Agent": "Mozilla/5.0"}
    try:
        url = "https://qt.gtimg.cn/q=usINX,sh000300"
        txt = urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=20).read().decode("gb18030", "replace")
        for code, label in (("usINX", "标普500"), ("sh000300", "沪深300")):
            m = re.search(r'v_' + code + r'="([^"]*)"', txt)
            if not m:
                continue
            p = m.group(1).split("~")
            cur, prev = float(p[3]), float(p[4])
            if not prev:
                continue
            chg = (cur - prev) / prev * 100
            items.append({"k": label, "v": f"{cur:,.2f}", "chg": f"{chg:+.2f}%",
                          "c": "up" if chg >= 0 else "down",
                          "asof": p[30] if len(p) > 30 else ""})
    except Exception as e:
        print(f"macro/tencent skipped: {type(e).__name__}: {e}", file=sys.stderr)
    try:
        hh = dict(h, Referer="https://finance.sina.com.cn")
        url = "https://hq.sinajs.cn/list=hf_CL,hf_GC"
        txt = urllib.request.urlopen(urllib.request.Request(url, headers=hh), timeout=20).read().decode("gb18030", "replace")
        for code, label in (("hf_CL", "纽约原油"), ("hf_GC", "纽约黄金")):
            m = re.search(r'hq_str_' + code + r'="([^"]*)"', txt)
            if not m:
                continue
            f = m.group(1).split(",")
            cur, prev = float(f[0]), float(f[7])
            if not cur or not prev:
                continue
            chg = (cur - prev) / prev * 100
            asof = f"{f[12]} {f[6]}" if len(f) > 12 else f[6]
            items.append({"k": label, "v": f"{cur:,.2f}", "chg": f"{chg:+.2f}%",
                          "c": "up" if chg >= 0 else "down", "asof": asof})
    except Exception as e:
        print(f"macro/sina skipped: {type(e).__name__}: {e}", file=sys.stderr)
    return {"captured_at": datetime.now(CST).isoformat(timespec="seconds"), "items": items}


def build_weekly(snap, sig, reg, tdate):
    """数据交易日所在自然周的周度指标（仅本周最后一个交易日使用）。
    全部从已抓取的 snap/sig/reg 历史序列派生，不新增网络请求。
    ETF 资金比率受 T+1 份额口径影响，最新点可能落后 tdate 一日，照实记录其日期。
    对比上一交易周只派生重点字段（沪深300周涨跌、共振档位、资金比率周变化），
    不做逐字段全量对齐——文案层挑最有信息量的点讲，不逐条罗列。
    """
    try:
        if not is_last_trading_day_of_week(tdate):
            return None
    except Exception:
        return None
    mon = tdate - timedelta(days=tdate.weekday())   # 本周一（ISO 周，节前周四期也对齐）
    prev_fri = mon - timedelta(days=3)              # 上周五
    prev_mon = mon - timedelta(days=7)              # 上周一
    prev_prev_fri = prev_fri - timedelta(days=7)    # 上上周五（算上一周涨跌用）
    dates, hs, rr = reg.get("dates") or [], reg.get("hs300") or [], reg.get("regime") or []
    if not dates or not hs or len(dates) != len(hs):
        return None
    idx = {d: i for i, d in enumerate(dates)}
    i_end = idx.get(tdate.isoformat())
    if i_end is None:
        return None
    i_prev = idx.get(prev_fri.isoformat())
    week = [(d, hs[i], rr[i] if i < len(rr) else None)
            for i, d in enumerate(dates) if mon.isoformat() <= d <= tdate.isoformat()]
    if not week:
        return None
    out = {
        "week_start": mon.isoformat(),
        "week_end": tdate.isoformat(),
        "trade_days": len(week),
        "hs300_high": round(max(x[1] for x in week), 2),
        "hs300_low": round(min(x[1] for x in week), 2),
        "hs300_last": round(week[-1][1], 2),
        "regime_first": week[0][2],
        "regime_last": week[-1][2],
    }
    if i_prev is not None:
        out["hs300_prev_fri"] = round(hs[i_prev], 2)
        out["hs300_pct"] = round((hs[i_end] / hs[i_prev] - 1) * 100, 2) if hs[i_prev] else None
    # signal 的 T+1 份额口径：最新点常落后 tdate 一日，取 <= tdate 的最后一点
    sd, sr = sig.get("dates") or [], sig.get("ratio") or []
    sidx = {d: i for i, d in enumerate(sd)}
    j_end = sidx.get(tdate.isoformat())
    if j_end is None:
        cands = [i for i, d in enumerate(sd) if d <= tdate.isoformat()]
        j_end = max(cands) if cands else None
    j_prev = sidx.get(prev_fri.isoformat())
    if j_end is not None and j_end < len(sr):
        out["ratio_last"] = round(sr[j_end], 2)
        out["ratio_date"] = sd[j_end]
        if j_prev is not None and j_prev < len(sr):
            out["ratio_prev"] = round(sr[j_prev], 2)
            out["ratio_delta"] = round(sr[j_end] - sr[j_prev], 2)
    # ---- 上一交易周重点对比字段（挑重点，不逐条对齐）----
    prev_week = [(d, hs[i], rr[i] if i < len(rr) else None)
                 for i, d in enumerate(dates) if prev_mon.isoformat() <= d <= prev_fri.isoformat()]
    if prev_week:
        out["prev_week_start"] = prev_week[0][0]
        out["prev_week_end"] = prev_week[-1][0]
        out["prev_regime_first"] = prev_week[0][2]
        out["prev_regime_last"] = prev_week[-1][2]
        out["prev_hs300_last"] = round(prev_week[-1][1], 2)
        i_pp = idx.get(prev_prev_fri.isoformat())
        if i_pp is None:  # 上上周五若休市，往前找最近交易日
            cands = [i for i, d in enumerate(dates) if d < prev_fri.isoformat()]
            i_pp = max(cands) if cands else None
        if i_pp is not None and hs[i_pp]:
            out["prev_hs300_pct"] = round((prev_week[-1][1] / hs[i_pp] - 1) * 100, 2)
    # 上一周资金比率周变化（同样受 T+1 口径影响，取 <= 上周五的最后一点）
    k_last = sidx.get(prev_fri.isoformat())
    if k_last is None:
        cands = [i for i, d in enumerate(sd) if d <= prev_fri.isoformat()]
        k_last = max(cands) if cands else None
    k_prev = sidx.get(prev_prev_fri.isoformat())
    if k_prev is None:
        cands = [i for i, d in enumerate(sd) if d <= prev_prev_fri.isoformat()]
        k_prev = max(cands) if cands else None
    if (k_last is not None and k_prev is not None
            and k_last < len(sr) and k_prev < len(sr)):
        out["prev_ratio_delta"] = round(sr[k_last] - sr[k_prev], 2)
    return out


def build():
    raw = {}
    # 可选源：失败降级为 None，绝不阻断主简报（veto + 大盘分析三块）
    optional = {"veto", "breadth", "gjd", "chan", "sector_snapshot", "sector_funnel"}
    for k, p in SOURCES.items():
        try:
            raw[k] = fetch_text(p) if k == "chan" else fetch(p)
        except Exception as e:
            if k in optional:
                print(f"{k} skipped: {type(e).__name__}: {e}", file=sys.stderr)
                raw[k] = None
            else:
                raise
    snap, sig, reg, ai = (raw[k] for k in ("etf_snapshot", "etf_signal", "regime", "ai"))

    m = snap.get("market", {})
    now = sig.get("now", {})
    rn = reg.get("now", {})
    meta = reg.get("meta", {})
    sb = (sig.get("stats") or {}).get("bottom", {})
    sp = (sig.get("stats") or {}).get("top", {})
    dates, rr = reg.get("dates", []), reg.get("regime", [])
    hs = reg.get("hs300", [])
    cont = trailing_count(rr, lambda v: v >= 2.5)

    now_cst = datetime.now(CST)
    today = now_cst.date()
    etf_date = datetime.strptime(snap["trade_date"], "%Y-%m-%d").date()
    sig_date = datetime.strptime(now["date"], "%Y-%m-%d").date()
    reg_date = datetime.strptime(meta["latest"], "%Y-%m-%d").date()

    # 新鲜度：数据交易日必须 == 「当前应得的最新交易日」，落后即 stale（不拿旧数据出稿）。
    # 期望交易日走 A 股交易日历（含法定休市表）：交易日 15:00 后=当天，收盘前/周末/节假日=最近交易日。
    # 长假里「最近交易日」会停在节前最后一个交易日，不会因长假工作日误判为交易日而误拦。
    expected = expected_trade_day(now_cst)

    def _is_fresh(d):
        return d == expected

    stale = {}
    for k, d in (("etf_snapshot", etf_date), ("etf_signal", sig_date), ("regime", reg_date)):
        stale[k] = not _is_fresh(d)

    # 双确认段：周度数据，允许"数据周末在本周或上周"；落后两周即视为过期，
    # 由 gen 层整段跳过，绝不拿几周前的融资/指数数字冒充当期信号。
    veto = build_veto(raw.get("veto"))
    veto_stale = None
    veto_week = None
    if veto:
        vd = veto.get("data_date") or (veto.get("last_week") or {}).get("date")
        try:
            d = datetime.strptime(str(vd)[:10], "%Y-%m-%d").date()
            veto_week = d.isocalendar()[:2]
            cur_week = expected.isocalendar()[:2]
            # 允许滞后 1 周（周度数据 T+1 才落地）；落后 ≥2 周判过期
            veto_stale = (cur_week[0] * 52 + cur_week[1]) - (veto_week[0] * 52 + veto_week[1]) > 1
        except Exception:
            veto_stale = None
    # 双确认段过期留痕在 stale_flags(aux_veto)，但不阻断整期出稿：
    # gen_brief_rules 会整段跳过它，其余照常生成（辅助源分段降级，同 breadth/chan）。

    # 大盘分析三块：过期纳入硬性 guard（stale[aux_*]），抓取失败(None)只降级不阻断
    breadth = build_breadth(raw.get("breadth"))
    gjd = build_gjd(raw.get("gjd"))
    chan = build_chan(raw.get("chan"))
    # 市场活跃度备选：只在 breadth 过期/缺失时才需要，但无论如何都构建好供 gen 层判断
    activity = build_activity(raw.get("sector_snapshot"), raw.get("sector_funnel"), expected)
    aux_dates = {
        "breadth": breadth.get("trading_day") if breadth else None,
        "gjd": gjd.get("as_of") if gjd else None,
        "chan": chan.get("data_date") if chan else None,
    }
    aux_stale = {}
    for k, ds in aux_dates.items():
        try:
            aux_stale[k] = (not _is_fresh(datetime.strptime(ds, "%Y-%m-%d").date())) if ds else None
        except Exception:
            aux_stale[k] = None
    aux_stale["veto"] = veto_stale
    # 过期段纳入硬性 guard：任一确认过期即阻断出稿（值为 None 表示抓取失败/未知，不阻断）
    for k, v in aux_stale.items():
        if v is True:
            stale["aux_" + k] = True

    # 人工确认的重大事件注入口（失败降级为空，不影响主简报）
    try:
        inject = json.loads((HERE / "event_inject.json").read_text(encoding="utf-8"))
        inject_events = [e for e in (inject.get("events") or []) if e.get("short")]
        # 突发/重大事件点评：只取 date 等于本期数据交易日的条目，避免旧事件串场
        inject_reviews = [r for r in (inject.get("reviews") or [])
                          if r.get("date") == expected.isoformat() and r.get("lines")]
    except Exception as e:
        print(f"event_inject skipped: {type(e).__name__}: {e}", file=sys.stderr)
        inject_events = []
        inject_reviews = []

    etf = {
        "trade_date": snap.get("trade_date"),
        "generated_at": snap.get("generated_at"),
        "core_count": snap.get("core_count"),
        "fund_count": snap.get("fund_count"),
        "core_amount_yi": yi(m.get("core_amount")),
        "ma20_yi": yi(m.get("ma20")),
        "ma60_yi": yi(m.get("ma60")),
        "ratio20": round(m.get("ratio20") or 0, 3),
        "ratio60": round(m.get("ratio60") or 0, 3),
        "total_flow_yi": yi(m.get("total_flow")),
        "up_count": m.get("up_count"),
        "inflow_cats": m.get("inflow_cats"),
        "signal": {
            "date": now.get("date"),
            "generated_at": sig.get("generated_at"),
            "def": sig.get("def"),
            "caliber": sig.get("caliber"),
            "ratio": now.get("ratio"),
            "pr": now.get("pr"),
            "pidx": now.get("pidx"),
            "flow20_yi": now.get("flow20"),
            "state": now.get("state"),
            "light": now.get("light"),
            "zone": now.get("zone"),
            "invalid": now.get("invalid"),
        },
        "levels": sig.get("levels"),
        "stats_bottom": {k: sb.get(k) for k in ("n", "ndays", "t20m", "t20w", "t60m", "t60w", "t120m", "t120w", "md60m")},
        "stats_top": {k: sp.get(k) for k in ("n", "ndays", "t20m", "t20w", "t60m", "t60w", "t120m", "t120w", "md60m")},
        "top_inflow_funds": [
            {"name": x.get("name"), "flow_yi": yi(x.get("flow")), "pct": x.get("pct")}
            for x in sorted((snap.get("radar") or []), key=lambda x: -(x.get("flow") or 0))[:3]
        ],
        # 当日 ETF 增减（独立于 20 日资金信号）：全池当日净申赎 + 价量背离 + 结构切换
        "today": {
            "net_flow_yi": yi(m.get("total_flow")),                   # 当日全池净申赎（亿元，负=净赎回）
            "core_up": m.get("up_count"),                             # 核心池当日上涨家数
            "core_total": snap.get("core_count"),
            "all_up": sum(1 for x in (snap.get("funds_today") or []) if (x.get("pct") or 0) > 0),
            "all_down": sum(1 for x in (snap.get("funds_today") or []) if (x.get("pct") or 0) < 0),
            "all_total": snap.get("fund_count"),
            "share_chg_yi": round(sum((x.get("share_chg") or 0)
                                      for x in (snap.get("funds_today") or [])) / 1e8, 1),
            "top_in": [{"name": x.get("name"), "flow_yi": yi(x.get("flow")), "pct": x.get("pct")}
                       for x in sorted((snap.get("funds_today") or []),
                                       key=lambda x: -(x.get("flow") or 0))[:3]],
            "top_out": [{"name": x.get("name"), "flow_yi": yi(x.get("flow")), "pct": x.get("pct")}
                        for x in sorted((snap.get("funds_today") or []),
                                        key=lambda x: (x.get("flow") or 0))[:3]],
            # 双线校验浓缩要点（核心池口径）；R=radar, F=funds_today
            "core_dual": (lambda R, F, C: {
                "net_yi": round(sum((x.get("flow") or 0) for x in R) / 1e8, 1),
                "top_share": round((max(R, key=lambda x: x.get("flow") or 0, default={}).get("flow") or 0) / sum(max(0, x.get("flow") or 0) for x in R) * 100) if sum(max(0, x.get("flow") or 0) for x in R) > 0 else 0,
                "top_name": max(R, key=lambda x: x.get("flow") or 0, default={}).get("name"),
                "coverage": round(sum(max(0, x.get("flow") or 0) for x in F if x.get("code") in C) / sum(max(0, x.get("flow") or 0) for x in F) * 100, 1) if sum(max(0, x.get("flow") or 0) for x in F) > 0 else None,
                "all_pos_yi": round(sum(max(0, x.get("flow") or 0) for x in F) / 1e8, 1),
                "core_pos_yi": round(sum(max(0, x.get("flow") or 0) for x in F if x.get("code") in C) / 1e8, 1),
                "gap_yi": round((sum(max(0, x.get("flow") or 0) for x in F) - sum(max(0, x.get("flow") or 0) for x in F if x.get("code") in C)) / 1e8, 1),
                "gap": (lambda g: {"name": g.get("name"), "yi": yi(g.get("flow"))} if g else None)(max((x for x in F if x.get("code") not in C and (x.get("flow") or 0) > 0), key=lambda x: x.get("flow") or 0, default=None)),
            })(snap.get("radar") or [], snap.get("funds_today") or [], {x.get("code") for x in (snap.get("radar") or [])}),
        },
    }
    regime = {
        "latest": meta.get("latest"),
        "generated": meta.get("generated"),
        "regime": rn.get("regime"),
        "up": rn.get("up"),
        "down": rn.get("down"),
        "level": rn.get("level"),
        "hint": rn.get("hint"),
        "consecutive_ge_2_5_days": cont,
        "consecutive_start": dates[len(dates) - cont] if cont and cont <= len(dates) else None,
        "last_cross_up_2_5": last_cross(rr, dates),
        "hs300_latest": {"date": dates[-1] if dates else None, "close": hs[-1] if hs else None},
        "event_count": len(reg.get("events", [])),
        "events_last3": reg.get("events", [])[-3:],
        "stale_meta": meta.get("stale"),
    }
    sent = ai.get("sentiment", {})
    ai_brief = {
        "timestamp": ai.get("timestamp"),
        "sentiment_value": sent.get("value"),
        "sentiment_date": sent.get("date"),
        "sentiment_complete": sent.get("complete"),
        "note": sent.get("note"),
    }
    macro = fetch_macro()

    weekly = build_weekly(snap, sig, reg, etf_date)
    # 本周重大金融事件（复用人工注入口 reviews，按数据交易日本周过滤）
    weekly_reviews = []
    if weekly:
        try:
            inj = json.loads((HERE / "event_inject.json").read_text(encoding="utf-8"))
            ws, we = weekly["week_start"], weekly["week_end"]
            weekly_reviews = [
                {"date": r.get("date"), "headline": r.get("headline")}
                for r in (inj.get("reviews") or [])
                if r.get("date") and ws <= r["date"] <= we and r.get("headline")
            ]
        except Exception as e:
            print(f"weekly_reviews skipped: {type(e).__name__}: {e}", file=sys.stderr)

    digest = {
        "fetched_at": datetime.now(CST).isoformat(timespec="seconds"),
        "weekly": weekly,
        "weekly_reviews": weekly_reviews,
        "stale_flags": stale,
        "expected_trade_date": expected.isoformat(),
        "etf": etf,
        "regime": regime,
        "ai": ai_brief,
        "macro": macro,
        "veto": veto,
        "breadth": breadth,
        "gjd": gjd,
        "chan": chan,
        "activity": activity,
        "aux_stale": aux_stale,
        "inject_events": inject_events,
        "inject_reviews": inject_reviews,
        "source_urls": SOURCES,
    }
    (HERE / "digest.json").write_text(json.dumps(digest, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        f"# 短评数据 digest · {digest['fetched_at']}",
        "",
        f"新鲜度: {stale}  (期望交易日 {expected}；数据日不等即拦截，任一 true 不得出稿)",
        "",
        "## ETF 资金观测台",
        f"- 本周小结: {json.dumps(weekly, ensure_ascii=False)}" if weekly else "- 本周小结: 非周五期，无",
        f"- 交易日 {etf['trade_date']} | 核心池成交 {etf['core_amount_yi']} 亿 / 20日均量 {etf['ma20_yi']} 亿 = {etf['ratio20']}× / 60日 {etf['ratio60']}×",
        f"- 全池净申购 {etf['total_flow_yi']} 亿 | 核心池上涨 {etf['up_count']}/{etf['core_count']} | 流入类别 {etf['inflow_cats']}",
        f"- 当日: 净申赎 {etf['today']['net_flow_yi']} 亿 | 全池涨/跌 {etf['today']['all_up']}/{etf['today']['all_down']} "
        f"(共 {etf['today']['all_total']}) | 份额变化 {etf['today']['share_chg_yi']} 亿份 | "
        f"流入前3 {[(x['name'], x['flow_yi']) for x in etf['today']['top_in']]}",
        f"- 信号 {sig_date}: state={etf['signal']['state']} light={etf['signal']['light']} | 流温度 {etf['signal']['ratio']}% (历史 {etf['signal']['pr']} 分位) | 指数120日 {etf['signal']['pidx']} 分位",
        f"- 20日累计净申赎 {etf['signal']['flow20_yi']} 亿 | 连续区段 {etf['signal']['zone']} | 失效锚 {etf['signal']['invalid']}",
        f"- 底部样本 {sb.get('n')} 段: 20日中位 {sb.get('t20m')}% 胜率 {sb.get('t20w')}% | 60日中位 {sb.get('t60m')}% | 120日中位 {sb.get('t120m')}%",
        f"- 主力吸金: {[(x['name'], x['flow_yi']) for x in etf['top_inflow_funds']]}",
        "",
        "## 跨资产共振",
        f"- 最新 {regime['latest']} | 共振 {regime['regime']} 档 | up={regime['up']} down={regime['down']} | {regime['level']}",
        f"- 连续 >=2.5 档 {regime['consecutive_ge_2_5_days']} 日起于 {regime['consecutive_start']} | 最近上穿 {regime['last_cross_up_2_5']}",
        f"- 沪深300 {regime['hs300_latest']} | 事件总数 {regime['event_count']}",
        f"- 情绪 {ai_brief['sentiment_value']} ({ai_brief['sentiment_date']}, complete={ai_brief['sentiment_complete']})",
        f"- 外围速览（截稿时）: " + (" | ".join(f"{x['k']} {x['v']} ({x['chg']})" for x in macro["items"]) if macro["items"] else "暂无"),
        "",
        "## 融资 × 指数双确认（周度，单独口径）",
        (f"- 数据截至 融资 {veto['last_fin']} / 指数 {veto['last_idx']}"
         f" | T+1 缺失 {veto['t1_missing']} | {veto['veto_badge']}"
         f" | 历史触发 {veto['hist_veto_count']} 次" if veto else "- 暂不可用"),
        (f"- 最近连续两柱朝下: {[(w['date'], w['fin'], w['idx']) for w in veto['both_down_run']]}" if veto else ""),
        (f"- 末周: {veto['last_week']}" if veto else ""),
        "",
        "## 市场宽度 / 情绪（状态识别，非买卖信号）",
        (f"- 交易日 {breadth['trading_day']} | 情绪总分 {breadth['score']} / 档位 {breadth['level_txt']}({breadth['level']})"
         f" | 覆盖 {breadth['coverage']}/{breadth['coverage_total']} | 数据质量 {breadth['data_quality']}"
         f"{' · 回填快照' if breadth['backfill'] else ''}" if breadth else "- 暂不可用（数据不足/非交易日）"),
        (f"- 全市场 涨 {breadth['up']} / 跌 {breadth['down']} / 平 {breadth['flat']}（共 {breadth['total']}）"
         f" | 上涨占比 {breadth['up_ratio']}% | 涨停 {breadth['zt']} / 跌停 {breadth['dt']}" if breadth else ""),
        (f"- 六因子贡献: " + " | ".join(f"{x['label']} {x['score']}/{x['max']}{'✓' if x['full'] else ''}" for x in breadth['factors']) if breadth else ""),
        "",
        "## 国家队托底（存量口径，区别于 ETF 资金流向）",
        (f"- 截至 {gjd['as_of']} | 头部300ETF占沪深300流通市值 {gjd['ratio_pct']}%"
         f" | 252日分位 {gjd['ratio_pct252']} | 20D净申购 {gjd['net20_bp']} | 近20日指数 {gjd['px20']}"
         f" | 规模 {gjd['aum_yi']} 亿 | 状态 {gjd['state']}" if gjd else "- 暂不可用"),
        (f"- 信号统计显著性: {gjd['stat_significant']}（三角/菱形只标状态切换，非见顶见底预测）" if gjd else ""),
        "",
        "## 大盘技术结构（只讲位置，不讲预测）",
        (f"- 数据截至 {chan.get('data_date')}" if chan else "- 暂不可用"),
        (f"- 综合结论首句: {chan.get('verdict_first')}" if chan and chan.get('verdict_first') else ""),
        (f"- 今日预案状态: {chan.get('plan_state')}" if chan and chan.get('plan_state') else ""),
        "",
        "## 口径提醒（写文案前必读）",
        "- ETF 底部承接 = 资金底信号，不是买点；60日中位为负说明「跌不动」≠「要涨」。",
        "- ETF 确认信号 = 缩量后重新放量上行；失效 = 跌破近月低点且单日净赎回放大。",
        "- 成交额(倒手) ≠ 净申购(真进钱)，两者背离是题眼。",
        "- 跨资产只做状态识别、不预测涨跌；风险释放 ≠ 减仓指令。",
        "- sentiment.complete=false 时不得把情绪值当正式收盘值引用。",
        "- 双确认图是周度口径（融资 T+1），数据日与日频面板不同，必须单独标注，不能混用。",
        "- 双确认=融资周环比与指数周环比同周同向朝下；连续 N=4 周才触发否决，当前连降 1 周，未触发。"
        "末周融资缺 11-20，数据尾部不完整。只做纪律检查，不是买卖信号。",
        "- 情绪档位 level: green=强势 / yellow=震荡 / red=退潮冰点，必须写中文，绝不写英文或按红涨绿跌误解。分数只做状态识别，不是买卖信号。",
        "- 六因子满分: 最高连板20/连板家数15/涨跌比15/涨停+跌停15/炸板率15/上涨占比20；说谁满分谁拖后腿只看得分/满分比。",
        "- 国家队占比是存量托底（当前占流通市值比、252日分位），净申购 bp 是近20日份额变化；与 ETF 段的「资金流向」严格区分，同为辅助判断、非买卖信号；交叉信号未达统计显著。",
        "- 缠论技术结构只讲「位置」（中枢上下、波浪定位），If-Then 是条件式预案，不讲点位预测、不喊买卖；结论照抄报告文字，不自行推导。",
        "- 红涨绿跌；画面/文字零网址零来源名；保底免责声明。",
    ]
    (HERE / "digest.md").write_text("\n".join(lines), encoding="utf-8")
    print("OK ->", HERE / "digest.json")
    print("OK ->", HERE / "digest.md")
    print("\n".join(lines))


if __name__ == "__main__":
    try:
        build()
    except Exception as e:
        print(f"FETCH FAILED: {type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(1)
