#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stock_pool.py — 「月线启动前夜」股票池（每交易日更新 / 每月末再平衡）

口径（对齐 out/formula_v5.txt，独立实现，不依赖任何回测脚本）
    周期    月线；复权  不复权(bfq) 出信号
    动能    gspt5>REF(gspt5,1)，不是 gspt5>0
    趋势    EMA(C,5)>EMA(C,25)>EMA(C,30)
    连升    A 档 = COUNT(M25>REF(M25,1) AND M30>REF(M30,1),3)>2（已修原式笔误）
    F1      用 COUNT(C>REF(C,1),3)>2 代替 ZIG(3,N)：ZIG 是未来函数，
            实盘池不能用会重绘的判定；ZIG10/ZIG15 仍计算，仅作参考列
    样本    BARSCOUNT(C)>36（满 36 根月线，排除次新股 EMA 初值失真）
    月线    当月未收盘月线一律剔除，避免未完月制造假信号
    收益    展示用 bfq 价格口径（含除权跳空），只作跟踪，不用于绩效结论

三个职责
    init        建池 + 按月末历史回填，算出「已入选天数」的起点
    update      每个交易日收盘后跑：刷新行情、刷新天数、写日快照；不改成分
    rebalance   每月末跑：重跑口径，剔除不合格、纳入新票（默认非月末只预演）
    report      重出 CSV / HTML，不改状态
    status      控制台摘要
    refresh     刷新本地月线缓存（可只刷池内票）

    python stock_pool.py init
    python stock_pool.py update                    # 每个交易日
    python stock_pool.py rebalance --force        # 3/6/9/12 月最后交易日
    python stock_pool.py rebalance                # 非月末：只预演，不落盘
    python stock_pool.py update --offline
    python stock_pool.py report / status
    python stock_pool.py refresh --members-only

状态唯一真源 = pool_state.json。每次 rebalance/init 落盘前自动备份到 out/backup/。
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import html
import json
import re
import random
import shutil
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import pandas as pd

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent
BFQ_DIR = ROOT / "data" / "monthly_bfq"
DATA = ROOT / "data"
OUT = ROOT / "out"
BACKUP = OUT / "backup"
STATE_FP = ROOT / "pool_state.json"
CAL_FP = DATA / "trading_days.json"
A_LIST_FP = DATA / "all_a.json"
FIN_FP = DATA / "financials.json"      # 财务缓存：code -> {报告期: 归母净利润}
CSV_CURRENT = OUT / "pool_current.csv"
CSV_CHANGES = OUT / "pool_changes.csv"
CSV_DAILY = OUT / "pool_daily.csv"
HTML_FP = OUT / "pool.html"
# 2026-11-29 云端化：前端快照直接写到仓库根 king/（abc_pool.html fetch 的路径）。
# 本机时代写 out/web/king/ 再由 deploy_abc.py 推，云端直接落 king/ 由 workflow commit。
WEB_DIR = ROOT.parent / "king"
WEB_JSON = WEB_DIR / "abc_pool.json"
for _d in (OUT, BACKUP, DATA, BFQ_DIR, WEB_DIR):
    _d.mkdir(parents=True, exist_ok=True)

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
# 2026-11-29 用户确认：正式主表再平衡从「季末」改为「每月末」；
# 每周末另有 abc_preview.py 用当月未收盘月线预演观察名单。
REBALANCE_CYCLE = "monthly"
BACKFILL_PERIODS = 12          # 历史回放的月末数（原 8 个季度）

# 门槛分层。默认 core：完整定稿公式在近 11 个季度里 10 个季度选出 0 只，
# 直接当池子会长期空仓；core 是定稿公式的必要核心，strict 保留作 A 级确认。
TIERS = {
    "strict": ["VALID", "TREND", "MOM", "PRICE", "NOHIGH112", "F1", "UP"],
    "core": ["VALID", "TREND", "MOM", "PRICE"],
    "wide": ["VALID", "TREND", "MOM"],
}
TIER_DESC = {
    "strict": "定稿全条件（对齐软件，历史上多数季度 0 只）",
    "core": "核心4条：满36月 + 月线多头排列 + 动能边际改善 + 价格<28（默认）",
    "wide": "宽口径：满36月 + 月线多头排列 + 动能边际改善",
}
COND_DESC = {
    "VALID": "BARSCOUNT(C)>36",
    "TREND": "EMA5>EMA25>EMA30",
    "MOM": "gspt5>REF(gspt5,1)",
    "PRICE": "C<28",
    "NOHIGH112": "近3月 H 均未超 E30*1.12",
    "NOHIGH120": "近3月 H 均未超 E30*1.20",
    "F1": "连涨3月（ZIG 无未来函数替代）",
    "ZIG10": "ZIG(3,10) 连升（未来函数，仅参考）",
    "ZIG15": "ZIG(3,15) 连升（未来函数，仅参考）",
    "UP": "A档连升：M25&M30 连升3期",
    "UPMA20": "B档连升：MA(C,20) 连升3期",
    "UPEMA20": "EMA(C,20) 连升3期",
    "NEAR": "C>E30 且 偏离<=30%（未远离成本线）",
}
CONFIRM_A = ["VALID", "TREND", "MOM", "PRICE", "NOHIGH112", "F1", "UP"]


def p(s: str = "") -> None:
    try:
        print(s, flush=True)
    except OSError:
        pass  # 输出被管道截断 / 控制台不可用时不影响主流程


def today_str() -> str:
    return dt.date.today().isoformat()


def json_read(fp: Path, default=None):
    try:
        return json.loads(fp.read_text(encoding="utf-8"))
    except Exception:
        return default


def atomic_write(fp: Path, text: str) -> None:
    tmp = fp.with_suffix(fp.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(fp)


def save_state(st: dict, backup: bool = False) -> None:
    if backup and STATE_FP.exists():
        ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        shutil.copy2(STATE_FP, BACKUP / f"pool_state_{ts}.json")
        olds = sorted(BACKUP.glob("pool_state_*.json"))
        for f in olds[:-10]:
            f.unlink(missing_ok=True)
    atomic_write(STATE_FP, json.dumps(st, ensure_ascii=False, indent=2))


# ------------------------------------------------------------------ 数据层
def read_month(fp: Path, sym: str):
    """读 bfq 月线；剔除当月未收盘月线。列顺序 = 日期/开/收/高/低/量。"""
    try:
        raw = json.loads(fp.read_text(encoding="utf-8"))
    except Exception:
        return None
    node = ((raw.get("data") or {}).get(sym) or {})
    arr = node.get("month") or node.get("qfqmonth") or node.get("hfqmonth") or []
    rec = []
    for r in arr:
        try:
            rec.append((r[0], float(r[1]), float(r[2]), float(r[3]),
                        float(r[4]), float(r[5])))
        except (ValueError, IndexError, TypeError):
            continue
    if not rec:
        return None
    d = pd.DataFrame(rec, columns=["date", "open", "close", "high", "low", "volume"])
    d["date"] = pd.to_datetime(d["date"])
    d = d.drop_duplicates("date").sort_values("date").reset_index(drop=True)
    d = d[(d["close"] > 0) & (d["volume"] > 0)].reset_index(drop=True)
    if len(d):
        last, now = d["date"].iloc[-1], pd.Timestamp.today()
        if last.year == now.year and last.month == now.month:
            d = d.iloc[:-1].reset_index(drop=True)
    return d if len(d) >= 40 else None


def universe() -> dict[str, pd.DataFrame]:
    out = {}
    for fp in sorted(BFQ_DIR.glob("*.json")):
        d = read_month(fp, fp.stem)
        if d is not None:
            out[fp.stem] = d
    return out


def name_map() -> dict[str, str]:
    arr = json_read(A_LIST_FP, []) or []
    return {r["symbol"]: r.get("name", "") for r in arr if isinstance(r, dict)}


def http_get(url: str, timeout: int = 15, decode: str = "utf-8") -> str | None:
    candidates = ([url] if url.startswith("https://")
                  else [url, url.replace("http://", "https://")])
    for u in candidates:
        try:
            req = urllib.request.Request(u, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode(decode, errors="replace")
        except Exception:
            continue
    return None


def load_calendar(refresh: bool = False) -> dict:
    """真实交易日历：上证指数日线。联网失败则回退工作日估算并标注。"""
    cached = json_read(CAL_FP)
    if cached and cached.get("days") and not refresh:
        return cached
    txt = http_get("https://ifzq.gtimg.cn/appstock/app/kline/kline"
                   "?param=sh000001,day,,,1200")
    days = []
    if txt:
        try:
            arr = json.loads(txt)["data"]["sh000001"]["day"]
            days = sorted(str(r[0])[:10] for r in arr)
        except Exception:
            days = []
    if days:
        cal = {"source": "sh000001 day kline", "updated": today_str(), "days": days}
    elif cached and cached.get("days"):
        return cached
    else:
        start = dt.date(2018, 1, 1)
        end = dt.date.today() + dt.timedelta(days=180)
        days = [(start + dt.timedelta(days=i)).isoformat()
                for i in range((end - start).days + 1)
                if (start + dt.timedelta(days=i)).weekday() < 5]
        cal = {"source": "fallback_weekday_no_holiday", "updated": today_str(),
               "days": days}
    atomic_write(CAL_FP, json.dumps(cal, ensure_ascii=False))
    return cal


def parse_quotes(syms: list[str]) -> tuple[dict, str | None]:
    """腾讯实时报价，一次最多 40 只。返回 (sym->quote, 最新交易日)。"""
    out, dates = {}, []
    for i in range(0, len(syms), 40):
        batch = syms[i:i + 40]
        txt = http_get("http://qt.gtimg.cn/q=" + ",".join(batch), decode="gbk")
        if not txt:
            continue
        for line in txt.split(";"):
            line = line.strip()
            if not line.startswith("v_") or "=" not in line:
                continue
            sym = line[2:line.index("=")].strip()
            body = line[line.index("=") + 1:].strip().strip('"')
            f = body.split("~")
            if len(f) < 10:
                continue
            try:
                price, prev = float(f[3]), float(f[4])
            except ValueError:
                continue
            ts = next((s for s in f if re.fullmatch(r"\d{14}", s)), None)
            date = None
            chg = chgpct = None
            if ts:
                date = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"
                dates.append(date)
                k = f.index(ts)
                try:
                    chg, chgpct = float(f[k + 1]), float(f[k + 2])
                except (ValueError, IndexError):
                    pass
            if price > 0:
                out[sym] = {"name": f[1], "price": price, "prev_close": prev,
                            "chg": chg, "chg_pct": chgpct, "quote_date": date}
            time.sleep(0.02)
    return out, max(dates) if dates else None


def refresh_months(syms: list[str], workers: int = 8,
                   stale_before: str | None = None) -> tuple[int, int]:
    """刷新 bfq 月线缓存。stale_before=YYYY-MM 时，已含该月及以后数据的缓存直接跳过（计成功）。

    CI 出口 IP 对腾讯两域名容易被 WAF 限流（全量一轮成功率常 <90%），
    首轮后自动补刷：收集失败票，冷却+降并发再试，最多 3 轮。"""

    def one(sym: str) -> bool:
        # 增量模式：缓存最后一根月线 >= stale_before 就跳过联网，避免每次全量重刷已有缓存。
        if stale_before:
            fp0 = BFQ_DIR / f"{sym}.json"
            old0 = json_read(fp0) or {}
            node0 = (old0.get("data") or {}).get(sym) or {}
            arr0 = (node0.get("month") or node0.get("qfqmonth")
                    or node0.get("hfqmonth") or [])
            last = (arr0[-1][0] if arr0 and isinstance(arr0[-1], list) and arr0[-1] else "")
            if last[:7] >= stale_before:
                return True
        # 腾讯两个域名会轮流被 WAF 501 限流（大批量抓取尤其明显），
        # 任一不可用就切到另一个；失败加指数退避+抖动重试，降低 CI 出口 IP 被限流的影响。
        q = f"param={sym},month,,,400,bfq"
        urls = [
            "https://ifzq.gtimg.cn/appstock/app/fqkline/get?" + q,
            "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?" + q,
        ]
        txt = None
        for attempt in range(3):
            for u in urls:
                txt = http_get(u)
                if txt:
                    break
            if txt:
                break
            if attempt < 2:
                time.sleep(0.6 * (2 ** attempt) + random.random() * 0.4)
        if not txt:
            return False
        try:
            obj = json.loads(txt)
            if obj.get("code") != 0:
                return False
            node = (obj.get("data") or {}).get(sym) or {}
            fresh = node.get("month") or []
            fp = BFQ_DIR / f"{sym}.json"
            old = json_read(fp) or {}
            old_node = (old.get("data") or {}).get(sym) or {}
            old_arr = old_node.get("month") or []
            if old_arr:
                # 按月份合并：保留全部历史，同月用最新数据覆盖。
                # 腾讯接口有时只返回近 N 根，直接覆盖会截短历史、毁掉 EMA 初值。
                merged = {r[0]: r for r in old_arr + fresh
                          if isinstance(r, list) and r}
                node["month"] = [merged[k] for k in sorted(merged)]
            if not node.get("month"):
                return False
            atomic_write(fp, json.dumps(obj, ensure_ascii=False))
            return True
        except Exception:
            return False

    def run_pass(batch: list[str], w: int) -> list[str]:
        bad: list[str] = []
        with ThreadPoolExecutor(max_workers=w) as ex:
            futs = {ex.submit(one, s): s for s in batch}
            for fut in as_completed(futs):
                if not fut.result():
                    bad.append(futs[fut])
        return bad

    if not syms:
        return 0, 0
    # CI 出口 IP 容易被腾讯 WAF 限流：首轮后收集失败票，冷却+降并发补刷
    plans = [(workers, 0.0), (max(4, min(8, workers)), 40.0), (4, 75.0)]
    pending = list(syms)
    for rnd, (w, cooldown) in enumerate(plans):
        if cooldown and pending:
            p(f"[补刷] 第 {rnd + 1}/{len(plans)} 轮：冷却 {int(cooldown)}s，"
              f"并发 {w}，待补 {len(pending)} 只")
            time.sleep(cooldown + random.random() * 10)
        pending = run_pass(pending, w)
        if not pending:
            break
    fail = len(pending)
    ok = len(syms) - fail
    if fail:
        show = " ".join(pending[:50])
        p(f"[补刷] 仍有 {fail} 只失败：{show}{' ...' if fail > 50 else ''}")
    return ok, fail


# ------------------------------------------------------------------ 财务层
# 亏损判定口径（用户指定）：上一财政年年报 + 本财政年已披露季报，均看归母净利润。
# 数据源：东方财富业绩报表 RPT_LICO_FN_CPD（只含正式披露报告，无快报）。
FIN_COLS = "SECURITY_CODE,SECURITY_NAME_ABBR,REPORTDATE,PARENT_NETPROFIT"


def _fetch_fin_one(sym: str, since: str) -> dict:
    code = sym[2:] if len(sym) > 6 else sym
    flt = f'(SECURITY_CODE="{code}")(REPORTDATE>=\'{since}\')'
    url = ("https://datacenter-web.eastmoney.com/api/data/v1/get"
           "?reportName=RPT_LICO_FN_CPD&columns=" + FIN_COLS +
           "&filter=" + urllib.parse.quote(flt) +
           "&pageNumber=1&pageSize=50"
           "&sortColumns=REPORTDATE&sortTypes=-1")
    txt = http_get(url)
    if not txt:
        return {}
    try:
        rows = ((json.loads(txt).get("result") or {}).get("data") or [])
    except Exception:
        return {}
    out = {}
    for r in rows:
        d = str(r.get("REPORTDATE") or "")[:10]
        np_ = r.get("PARENT_NETPROFIT")
        if d and isinstance(np_, (int, float)):
            out[d] = float(np_)
    return out


def fetch_financials(syms: list[str], force: bool = False,
                     workers: int = 6) -> dict:
    """按票缓存财务；只补缺失的票，force=True 时全部重拉。"""
    cache = json_read(FIN_FP) or {}
    data = cache.get("data") or {}
    since = f"{dt.date.today().year - 1}-01-01"
    todo = [s for s in syms if force or not data.get(s)]
    if todo:
        def one(sym: str):
            return sym, _fetch_fin_one(sym, since)

        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(one, s) for s in todo]
            for fut in as_completed(futs):
                try:
                    sym, d = fut.result()
                except Exception:
                    continue
                if d:
                    data[sym] = d
                time.sleep(0.01)
    cache = {"_meta": {"updated": today_str(), "n": len(data)}, "data": data}
    atomic_write(FIN_FP, json.dumps(cache, ensure_ascii=False))
    return cache


def loss_info(fin: dict, year: int | None = None) -> dict:
    """上一财年年报 + 本财年最新已披露季报，任一归母净利润<0 记为亏损。"""
    year = year or dt.date.today().year
    fin = fin or {}
    prev_fy = f"{year - 1}-12-31"
    cur_periods = sorted(k for k in fin if k.startswith(f"{year}-"))
    cur = cur_periods[-1] if cur_periods else None
    prev_np = fin.get(prev_fy)
    cur_np = fin.get(cur) if cur else None
    prev_loss = prev_np is not None and prev_np < 0
    cur_loss = cur_np is not None and cur_np < 0
    if prev_np is None and cur_np is None:
        label = "无数据"
    elif prev_loss and cur_loss:
        label = "上年+本期"
    elif prev_loss:
        label = "上年"
    elif cur_loss:
        label = "本期"
    else:
        label = "-"
    return {"prev_fy": prev_fy, "prev_np": prev_np, "prev_loss": prev_loss,
            "cur_period": cur, "cur_np": cur_np, "cur_loss": cur_loss,
            "label": label, "any_loss": bool(prev_loss or cur_loss),
            "both_loss": bool(prev_loss and cur_loss),
            "all": {k: fin[k] for k in cur_periods}}   # 本财年各期（元）


# ------------------------------------------------------------------ 指标层
def ema(s: pd.Series, n: int) -> pd.Series:
    """通达信 EMA(X,N) == ewm(span=N, adjust=False)。"""
    return s.ewm(span=n, adjust=False).mean()


def zig_line(close, pct_th: float) -> np.ndarray:
    c = np.asarray(close, dtype=float)
    n = len(c)
    if n < 2:
        return c.copy()
    piv, direction = [], 0
    ext_i, ext_p = 0, c[0]
    for i in range(1, n):
        price = c[i]
        if direction >= 0:
            if price >= ext_p:
                ext_i, ext_p = i, price
            elif ext_p > 0 and (ext_p - price) / ext_p * 100 >= pct_th:
                piv.append((ext_i, ext_p))
                direction, ext_i, ext_p = -1, i, price
        else:
            if price <= ext_p:
                ext_i, ext_p = i, price
            elif ext_p > 0 and (price - ext_p) / ext_p * 100 >= pct_th:
                piv.append((ext_i, ext_p))
                direction, ext_i, ext_p = 1, i, price
    pp = [(0, c[0])] + piv + [(ext_i, ext_p)]
    if pp[-1][0] != n - 1:
        pp.append((n - 1, c[-1]))
    clean = []
    for i, price in pp:
        if not clean or i > clean[-1][0]:
            clean.append((i, price))
    z = np.full(n, np.nan)
    for (i0, p0), (i1, p1) in zip(clean[:-1], clean[1:]):
        z[i0:i1 + 1] = np.linspace(p0, p1, i1 - i0 + 1)
    z[0] = c[0] if np.isnan(z[0]) else z[0]
    return pd.Series(z).ffill().to_numpy()


def zig_flags(c: np.ndarray, pct_th: float) -> np.ndarray:
    z = pd.Series(zig_line(c, pct_th))
    up = (z > z.shift(1)).fillna(False)
    return ((up.rolling(3, min_periods=3).sum() > 2)
            .fillna(False).to_numpy(dtype=bool))


def indicators(d: pd.DataFrame) -> pd.DataFrame:
    x = d.copy()
    o, c, h, v = x["open"], x["close"], x["high"], x["volume"]

    def cnt3(s: pd.Series) -> pd.Series:
        return (s.rolling(3, min_periods=3).sum() > 2).fillna(False)

    x["E5"], x["E25"], x["E30"] = ema(c, 5), ema(c, 25), ema(c, 30)
    x["E20"] = ema(c, 20)
    s20 = c.rolling(20, min_periods=1).mean()
    x["U_S20"] = cnt3(s20 > s20.shift(1))
    x["U_E20"] = cnt3(x["E20"] > x["E20"].shift(1))
    x["U_E25E30"] = cnt3((x["E25"] > x["E25"].shift(1))
                         & (x["E30"] > x["E30"].shift(1)))
    x["Z_C3"] = cnt3(c > c.shift(1))
    for n in (10, 15):
        x[f"Z_ZIG{n}"] = zig_flags(c.to_numpy(float), float(n))

    # 引力场：真实 GRAVITY 可正可负；gspt3_NORM 分母是 30 月均量
    x["gspt1"] = ((c * v).rolling(20, min_periods=1).sum()
                  / v.rolling(20, min_periods=1).sum())
    x["gspt2"] = (c - x["gspt1"]) / x["gspt1"] * 100.0
    x["G"] = ema(x["gspt2"], 30)
    bull = pd.Series(np.where(c > o, v, 0.0), index=x.index)
    bear = pd.Series(np.where(c < o, v, 0.0), index=x.index)
    x["gspt3"] = (bull.rolling(30, min_periods=1).sum()
                  - bear.rolling(30, min_periods=1).sum())
    x["NORM"] = x["gspt3"] / v.rolling(30, min_periods=1).mean().replace(0, np.nan)
    x["P"] = x["G"] * x["NORM"]
    x["gspt5"] = ema(x["P"], 3) - ema(x["P"], 13)

    x["bar"] = np.arange(len(x))
    x["finite"] = np.isfinite(x["gspt5"]) & np.isfinite(x["NORM"])
    x["VALID"] = x["bar"] >= 36
    x["TREND"] = (x["E5"] > x["E25"]) & (x["E25"] > x["E30"])
    x["MOM"] = x["gspt5"] > x["gspt5"].shift(1)
    x["PRICE"] = c < 28.0
    x["NOHIGH112"] = (h > x["E30"] * 1.12).rolling(3, min_periods=3).sum() == 0
    x["NOHIGH120"] = (h > x["E30"] * 1.20).rolling(3, min_periods=3).sum() == 0
    x["bias"] = c / x["E30"] - 1.0
    x["NEAR"] = (c > x["E30"]) & (x["bias"] <= 0.30)
    x["month"] = x["date"].dt.strftime("%Y-%m")
    return x


CONDS = ["VALID", "TREND", "MOM", "PRICE", "NOHIGH112", "NOHIGH120",
         "F1", "ZIG10", "ZIG15", "UP", "UPMA20", "UPEMA20", "NEAR"]


def evaluate_at(x: pd.DataFrame, i: int) -> dict:
    def b(col: str) -> bool:
        try:
            return bool(x[col].iloc[i])
        except Exception:
            return False

    c = {
        "VALID": b("VALID"), "TREND": b("TREND"), "MOM": b("MOM"),
        "PRICE": b("PRICE"), "NOHIGH112": b("NOHIGH112"),
        "NOHIGH120": b("NOHIGH120"), "F1": b("Z_C3"),
        "ZIG10": b("Z_ZIG10"), "ZIG15": b("Z_ZIG15"),
        "UP": b("U_E25E30"), "UPMA20": b("U_S20"),
        "UPEMA20": b("U_E20"), "NEAR": b("NEAR"),
    }
    if not (c["VALID"] and x["finite"].iloc[i]):
        for k in CONDS:
            c[k] = False
        return c
    return c


def grade_of(c: dict) -> str:
    if all(c.get(k) for k in CONFIRM_A):
        return "A"
    if c.get("NOHIGH120") and c.get("NEAR"):
        return "B"
    return "C"


def passes(c: dict, tier: str) -> bool:
    return all(c.get(k, False) for k in TIERS[tier])


def compute_all() -> tuple[dict[str, pd.DataFrame], dict[str, dict]]:
    u = universe()
    comp = {s: indicators(d) for s, d in u.items()}
    return u, comp


def month_index(x: pd.DataFrame) -> dict[str, int]:
    return {m: i for i, m in enumerate(x["month"].to_list())}


def pass_set(comp: dict[str, pd.DataFrame], month: str, tier: str,
             detail: dict | None = None) -> set[str]:
    out = set()
    for sym, x in comp.items():
        mi = month_index(x)
        i = mi.get(month)
        if i is None:
            continue
        c = evaluate_at(x, i)
        if detail is not None:
            detail[sym] = c
        if passes(c, tier):
            out.add(sym)
    return out


def baseline_month(u: dict[str, pd.DataFrame]) -> str:
    months = [d["date"].iloc[-1].strftime("%Y-%m") for d in u.values() if len(d)]
    return max(months)


# ------------------------------------------------------------------ 日历/状态
def month_end_months(baseline: str, n: int = BACKFILL_PERIODS) -> list[str]:
    """从 baseline 往回数 n 个「已收盘」月末，按时间升序返回（2026-11-29 起月度再平衡）。"""
    y, m = int(baseline[:4]), int(baseline[5:7])
    months = []
    yy, mm = y, m
    for _ in range(n):
        months.append(f"{yy:04d}-{mm:02d}")
        mm -= 1
        if mm <= 0:
            yy, mm = yy - 1, 12
    return months[::-1]


def month_last_trading_day(cal_days: list[str], ym: str) -> str:
    ds = [d for d in cal_days if d[:7] == ym]
    if ds:
        return ds[-1]
    y, m = int(ym[:4]), int(ym[5:7])
    if m == 12:
        nxt = dt.date(y + 1, 1, 1)
    else:
        nxt = dt.date(y, m + 1, 1)
    d = nxt - dt.timedelta(days=1)
    while d.weekday() >= 5:
        d -= dt.timedelta(days=1)
    return d.isoformat()


def next_month_end(cal_days: list[str], asof: str) -> tuple[str, bool]:
    """返回 (下一次月末日期, 是否由日历精确给出)。2026-11-29 起按月度再平衡。"""
    y, m = int(asof[:4]), int(asof[5:7])
    asof_mend = month_last_trading_day(cal_days, f"{y:04d}-{m:02d}")
    if asof >= asof_mend:              # 本月末已过 → 下一个月末
        if m == 12:
            y, m = y + 1, 1
        else:
            m += 1
    ym = f"{y:04d}-{m:02d}"
    exact = any(d[:7] == ym for d in cal_days)
    # 日历尚未覆盖该月时，月末日期由「当月最后一个工作日」估算
    return month_last_trading_day(cal_days, ym), not exact


def trading_days_between(cal_days: list[str], d0: str, d1: str) -> int:
    return sum(1 for d in cal_days if d0 <= d <= d1)


def calendar_days_between(d0: str, d1: str) -> int:
    try:
        return (dt.date.fromisoformat(d1) - dt.date.fromisoformat(d0)).days + 1
    except Exception:
        return 0


def active(st: dict) -> dict[str, dict]:
    return {s: m for s, m in st["members"].items() if m.get("status") == "active"}


def effective_date(args, cal_days: list[str], quotes: dict,
                   quote_date: str | None) -> str:
    if args.asof:
        return args.asof
    if quote_date and quote_date in set(cal_days) and quote_date <= today_str():
        return quote_date
    past = [d for d in cal_days if d <= today_str()]
    return past[-1] if past else today_str()


def is_trading_day(cal_days: list[str], date: str) -> bool:
    return date in set(cal_days)


def new_state(tier: str) -> dict:
    return {
        "schema": "stock_pool_v1",
        "meta": {
            "created": today_str(), "tier": tier,
            "formula": "v5 / 月线·不复权(bfq) / gspt5>REF / A档连升 / F1无未来函数替代",
            "baseline_month": None, "asof": None,
            "last_update": None, "update_count": 0, "missing_days": 0,
            "last_rebalance": None, "next_rebalance": None,
            "next_rebalance_estimated": False,
            "calendar_source": None, "quote_source": "qt.gtimg.cn",
            "note": "收益为不复权价格口径，含除权跳空，仅作跟踪",
        },
        "members": {}, "changes": [], "quarter_stats": [],
    }


# ------------------------------------------------------------------ 导出层
CSV_COLS = ["symbol", "name", "grade", "loss_label", "tier", "entry_date",
            "first_entry", "days_in_pool", "calendar_days", "quarters_held",
            "entry_close", "last_price", "pnl_pct", "chg_pct",
            "still_qualified", "miss_conditions", "prev_fy_np",
            "cur_fy_period", "cur_fy_np", "cur_fy_detail", "loss_any", "loss_both",
            "conditions", "status", "exit_date", "exit_reason", "asof",
            "last_update"]


def member_rows(st: dict, only_active: bool = True) -> list[dict]:
    rows = []
    for sym, m in st["members"].items():
        if only_active and m.get("status") != "active":
            continue
        c = m.get("conditions", {}) or {}
        fin = m.get("fin", {}) or {}
        miss = ",".join(k for k in TIERS[st["meta"]["tier"]] if not c.get(k))
        rows.append({
            "symbol": sym, "name": m.get("name", ""),
            "grade": m.get("grade", ""),
            "loss_label": fin.get("label", ""), "tier": st["meta"]["tier"],
            "entry_date": m.get("entry_date", ""),
            "first_entry": m.get("first_entry", ""),
            "days_in_pool": m.get("days_in_pool", 0),
            "calendar_days": m.get("calendar_days", 0),
            "quarters_held": m.get("quarters_held", 0),
            "entry_close": m.get("entry_close", ""),
            "last_price": m.get("last_price", ""),
            "pnl_pct": m.get("pnl_pct", ""),
            "chg_pct": m.get("chg_pct", ""),
            "still_qualified": m.get("still_qualified", ""),
            "miss_conditions": miss,
            "prev_fy_np": "" if fin.get("prev_np") is None else round(fin["prev_np"] / 1e8, 3),
            "cur_fy_period": fin.get("cur_period", ""),
            "cur_fy_np": "" if fin.get("cur_np") is None else round(fin["cur_np"] / 1e8, 3),
            "cur_fy_detail": ";".join(
                f"{k[5:]}:{v / 1e8:.2f}"
                for k, v in sorted((fin.get("all") or {}).items())),
            "loss_any": int(bool(fin.get("any_loss"))),
            "loss_both": int(bool(fin.get("both_loss"))),
            "conditions": ";".join(f"{k}={int(bool(v))}" for k, v in c.items()),
            "status": m.get("status", ""),
            "exit_date": m.get("exit_date", ""),
            "exit_reason": m.get("exit_reason", ""),
            "asof": st["meta"].get("asof", ""),
            "last_update": st["meta"].get("last_update", ""),
        })
    rows.sort(key=lambda r: (-r["days_in_pool"], r["symbol"]))
    return rows


def write_csv(fp: Path, rows: list[dict], cols: list[str], append: bool = False) -> None:
    exists = fp.exists() and fp.stat().st_size > 0
    mode = "a" if append else "w"
    with fp.open(mode, newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        if not (append and exists):
            w.writeheader()
        for r in rows:
            w.writerow(r)


def fmt_pct(v) -> str:
    try:
        return f"{float(v):+.2f}%"
    except (ValueError, TypeError):
        return "-"


def pnl_class(v) -> str:
    try:
        f = float(v)
    except (ValueError, TypeError):
        return "flat"
    return "up" if f > 0 else ("down" if f < 0 else "flat")


def loss_cell(r: dict) -> str:
    lab = r.get("loss_label") or "-"
    if lab in ("-", "无数据", ""):
        return f"<span class='lnone'>{html.escape(lab or '-')}</span>"
    cls = "lboth" if r.get("loss_both") else "lone"
    tip = (f"上年年报 {r.get('prev_fy_np')} 亿 | 本财年各期 "
           f"{r.get('cur_fy_detail') or '未披露'} 亿")
    return f"<span class='{cls}' title='{html.escape(tip)}'>{html.escape(lab)}</span>"


def render_html(st: dict, rows: list[dict]) -> str:
    meta = st["meta"]
    grades = {g: sum(1 for r in rows if r["grade"] == g) for g in "ABC"}
    avg_days = (sum(r["days_in_pool"] for r in rows) / len(rows)) if rows else 0
    max_days = max((r["days_in_pool"] for r in rows), default=0)
    n_loss = sum(1 for r in rows if r["loss_any"])
    n_both = sum(1 for r in rows if r["loss_both"])
    fy_prev = f"{dt.date.today().year - 1} 年报"
    fy_cur = f"{dt.date.today().year} 季报"
    nq = meta.get("next_rebalance") or "-"
    if meta.get("next_rebalance_estimated"):
        nq += " (估算)"
    miss = meta.get("missing_days", 0)
    health = ("正常" if miss == 0 else f"疑似漏跑 {miss} 个交易日")
    hclass = "ok" if miss == 0 else "warn"

    trs = []
    for r in rows:
        cond = r["conditions"].replace(";", " ")
        trs.append(
            "<tr>"
            f"<td class='mono'>{html.escape(r['symbol'])}</td>"
            f"<td>{html.escape(str(r['name']))}</td>"
            f"<td><span class='grade g{r['grade']}'>{r['grade']}</span></td>"
            f"<td>{loss_cell(r)}</td>"
            f"<td class='mono'>{r['entry_date']}</td>"
            f"<td class='num strong'>{r['days_in_pool']}</td>"
            f"<td class='num'>{r['calendar_days']}</td>"
            f"<td class='num'>{r['quarters_held']}</td>"
            f"<td class='num'>{r['entry_close']}</td>"
            f"<td class='num'>{r['last_price']}</td>"
            f"<td class='num {pnl_class(r['pnl_pct'])}'>{fmt_pct(r['pnl_pct'])}</td>"
            f"<td class='num {pnl_class(r['chg_pct'])}'>{fmt_pct(r['chg_pct'])}</td>"
            f"<td>{'是' if r['still_qualified'] else '否'}</td>"
            f"<td class='mono tiny' title='{html.escape(cond)}'>"
            f"{html.escape(r['miss_conditions'] or '-')}</td>"
            "</tr>")
    changes = list(reversed(st.get("changes", [])))[:40]
    chg_trs = []
    for c in changes:
        tag = "in" if c.get("event") in ("ADD", "INIT") else "out"
        chg_trs.append(
            "<tr>"
            f"<td class='mono'>{html.escape(str(c.get('date','')))}</td>"
            f"<td><span class='tag {tag}'>{html.escape(str(c.get('event','')))}</span></td>"
            f"<td class='mono'>{html.escape(str(c.get('symbol','')))}</td>"
            f"<td>{html.escape(str(c.get('name','')))}</td>"
            f"<td class='tiny'>{html.escape(str(c.get('reason','')))}</td>"
            f"<td class='tiny'>{html.escape(str(c.get('source','')))}</td>"
            "</tr>")
    qs = list(reversed(st.get("quarter_stats", [])))[:12]
    q_trs = "".join(
        f"<tr><td class='mono'>{q['quarter']}</td><td class='num'>{q['n']}</td>"
        f"<td class='num'>+{q['added']}</td><td class='num'>-{q['removed']}</td>"
        f"<td class='num'>{q['kept']}</td></tr>" for q in qs)

    cond_rows = "".join(
        f"<tr><td class='mono'>{k}</td><td>{html.escape(v)}</td>"
        f"<td class='tiny'>{'硬门槛' if k in TIERS[meta['tier']] else '确认项'}</td></tr>"
        for k, v in COND_DESC.items())

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>月线启动前夜 · 股票池</title>
<style>
:root{{--bg:#f6f7f9;--card:#fff;--bd:#e3e6ea;--tx:#20242a;--mut:#6b7280;
--up:#d5342b;--down:#128a54;--accent:#2b5bd7}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--tx);
font:14px/1.55 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif}}
.wrap{{max-width:1400px;margin:0 auto;padding:24px 20px 60px}}
h1{{font-size:22px;margin:0 0 4px}} h2{{font-size:16px;margin:28px 0 10px}}
.sub{{color:var(--mut);font-size:13px;margin-bottom:18px}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}}
.card{{background:var(--card);border:1px solid var(--bd);border-radius:8px;padding:12px 14px}}
.card .k{{color:var(--mut);font-size:12px}} .card .v{{font-size:20px;font-weight:600;margin-top:2px}}
.card .n{{color:var(--mut);font-size:11px;margin-top:2px}}
.bar{{background:var(--card);border:1px solid var(--bd);border-radius:8px;
padding:10px 14px;margin-top:10px;font-size:13px;color:var(--mut)}}
.ok{{color:var(--down);font-weight:600}} .warn{{color:#b26a00;font-weight:600}}
table{{width:100%;border-collapse:collapse;background:var(--card);
border:1px solid var(--bd);border-radius:8px;overflow:hidden;font-size:13px}}
th{{background:#eef1f5;text-align:left;padding:8px 9px;font-weight:600;
white-space:nowrap;border-bottom:1px solid var(--bd);
position:sticky;top:0;z-index:1}}
td{{padding:7px 9px;border-bottom:1px solid #f0f2f5;white-space:nowrap}}
tr:last-child td{{border-bottom:0}} tr:hover td{{background:#fafbfd}}
.num{{text-align:right;font-variant-numeric:tabular-nums}}
.mono{{font-family:Consolas,Menlo,monospace}} .tiny{{font-size:11px;color:var(--mut)}}
.strong{{font-weight:700}} .up{{color:var(--up)}} .down{{color:var(--down)}}
.flat{{color:var(--mut)}}
.grade{{display:inline-block;width:20px;text-align:center;border-radius:4px;
font-weight:700;color:#fff}} .gA{{background:#c0392b}} .gB{{background:#d98324}}
.gC{{background:#7b8794}}
.lone{{color:#d5342b;font-weight:600}} .lboth{{color:#8e1b13;font-weight:700}}
.lnone{{color:var(--mut)}}
.tag{{padding:1px 6px;border-radius:4px;font-size:11px;font-weight:600}}
.tag.in{{background:#fdecea;color:var(--up)}} .tag.out{{background:#e6f5ee;color:var(--down)}}
.note{{background:var(--card);border:1px solid var(--bd);border-radius:8px;
padding:14px 16px;font-size:13px;color:var(--mut)}}
.note b{{color:var(--tx)}} .note li{{margin:4px 0}}
.scroll{{overflow:auto;max-height:620px}}
.grid2{{display:grid;grid-template-columns:1fr 1fr;gap:16px}}
@media(max-width:900px){{.grid2{{grid-template-columns:1fr}}}}
</style></head><body><div class="wrap">
<h1>月线启动前夜 · 股票池</h1>
<div class="sub">口径 {html.escape(TIER_DESC[meta['tier']])} ｜ 基准月线 {meta.get('baseline_month')}
 ｜ 数据截至 {meta.get('asof')} ｜ 生成 {dt.datetime.now().strftime('%Y-%m-%d %H:%M')}</div>

<div class="cards">
<div class="card"><div class="k">池内只数</div><div class="v">{len(rows)}</div>
<div class="n">A {grades['A']} / B {grades['B']} / C {grades['C']}</div></div>
<div class="card"><div class="k">平均已入选</div><div class="v">{avg_days:.0f} 天</div>
<div class="n">交易日口径，最长 {max_days} 天</div></div>
<div class="card"><div class="k">亏损标注</div>
<div class="v {('warn' if n_loss else 'ok')}">{n_loss} 只</div>
<div class="n">连亏 {n_both}｜{fy_prev} + {fy_cur}</div></div>
<div class="card"><div class="k">最近更新</div><div class="v" style="font-size:15px">
{html.escape(str(meta.get('last_update') or '-'))}</div>
<div class="n">累计更新 {meta.get('update_count',0)} 次</div></div>
<div class="card"><div class="k">最近再平衡</div><div class="v" style="font-size:15px">
{html.escape(str(meta.get('last_rebalance') or '-'))}</div>
<div class="n">下次（月末） {html.escape(nq)}</div></div>
<div class="card"><div class="k">调度健康</div><div class="v {hclass}" style="font-size:15px">
{health}</div><div class="n">日历源 {html.escape(str(meta.get('calendar_source') or '-'))}</div></div>
</div>
<div class="bar">日更新只刷新行情与天数，不改成份；成分只在每月末 <b>rebalance</b> 时剔除/纳入。
「已入选天数」按上证指数真实交易日历计算，漏跑也会算准，但会在上方标出漏跑天数。</div>

<h2>当前成分（{len(rows)} 只，按已入选天数降序）</h2>
<div class="scroll"><table><thead><tr>
<th>代码</th><th>名称</th><th>级别</th><th>亏损</th><th>入选日</th><th>已入选<br>交易日</th>
<th>自然日</th><th>连续<br>月</th><th>入选价</th><th>最新价</th>
<th>入池以来</th><th>当日</th><th>仍达标</th><th>缺失条件</th>
</tr></thead><tbody>{''.join(trs) or '<tr><td colspan=14>池内暂无标的</td></tr>'}</tbody></table></div>

<div class="grid2">
<div><h2>月度再平衡历史</h2><div class="scroll"><table><thead><tr>
<th>月末</th><th>池内</th><th>纳入</th><th>剔除</th><th>保留</th>
</tr></thead><tbody>{q_trs}</tbody></table></div></div>
<div><h2>最近变更记录</h2><div class="scroll"><table><thead><tr>
<th>日期</th><th>事件</th><th>代码</th><th>名称</th><th>原因</th><th>来源</th>
</tr></thead><tbody>{''.join(chg_trs) or '<tr><td colspan=6>暂无</td></tr>'}</tbody></table></div></div>
</div>

<h2>条件明细与口径</h2>
<div class="grid2"><div class="scroll"><table><thead><tr>
<th>条件</th><th>定义</th><th>作用</th></tr></thead><tbody>{cond_rows}</tbody></table></div>
<div class="note"><b>使用与边界</b>
<ul>
<li>级别 <b>A</b> = 完整定稿公式全达标（含 F1 连涨、A 档连升、近 3 月未超 E30*1.12）；
<b>B</b> = 放宽到 1.20 倍且仍贴近 30 月线；<b>C</b> = 仅达核心门槛。</li>
<li>定稿完整公式在近 11 个季度末有 10 个季度选出 0 只，故默认门槛用
<b>core</b> 四条；需要完全对齐软件时用 <code>--tier strict</code> 重建。</li>
<li>F1 用「连涨 3 月」替代 ZIG(3,N)：<b>ZIG 是未来函数会重绘</b>，
实盘池不能用；ZIG10/ZIG15 仍计算但只作参考，不参与判定。</li>
<li>选股用<b>不复权</b>月线（对齐软件截图）；不做绩效结论，
「入池以来」为不复权价格口径，含除权跳空。</li>
<li><b>亏损列</b>：按「上一财政年年报 + 本财政年已披露季报」的归母净利润判定，
任一期为负即标注；<b>上年+本期</b> 表示两边都亏（连亏），悬停可看具体金额（亿元）。
财务取东方财富业绩报表，只含正式披露报告；亏损只标注，不参与池子剔除。</li>
<li>剔除只在每月末发生；日更新里「仍达标」是预警列，不触发剔除。</li>
<li>历史回填按月末月线回放，仅用于给出每票首次入选日与连续入选月数。</li>
<li>缓存月线固定为 {html.escape(str(meta.get('baseline_month')))} 已收盘月；
月末执行 <code>rebalance</code> 会刷新全池月线后再判定。</li>
</ul></div></div>
</div></body></html>"""


def web_payload(st: dict) -> dict:
    """给前端（king/abc_pool.html）用的精简快照，单位：金额亿元、涨跌 %。"""
    meta = st["meta"]
    mem = active(st)
    members = []
    for sym, m in sorted(mem.items()):
        c = m.get("conditions", {}) or {}
        f = m.get("fin", {}) or {}

        def yi(v):
            return None if v is None else round(float(v) / 1e8, 2)

        cur_all = {k: yi(v) for k, v in sorted((f.get("all") or {}).items())}
        members.append({
            "code": sym, "name": m.get("name", "") or "",
            "grade": m.get("grade", "C"),
            "entry": m.get("entry_date", ""),
            "days": int(m.get("days_in_pool") or 0),
            "quarters": int(m.get("quarters_held") or 0),
            "entry_close": m.get("entry_close"),
            "price": m.get("last_price"),
            "pnl": m.get("pnl_pct"),
            "chg": m.get("chg_pct"),
            "ok": 1 if m.get("still_qualified", True) else 0,
            "loss": f.get("label", "-") or "-",
            "loss_prev": yi(f.get("prev_np")),
            "loss_cur": yi(f.get("cur_np")),
            "loss_period": f.get("cur_period", "") or "",
            "loss_q": cur_all,
            # 距离 A 级还差哪几条（用于「距A」列与悬停说明）
            "miss": [k for k in CONFIRM_A if not c.get(k)],
        })
    members.sort(key=lambda r: (r["grade"], -r["days"], r["code"]))
    grades = {g: sum(1 for r in members if r["grade"] == g) for g in "ABC"}
    loss_any = sum(1 for r in members if r["loss"] != "-")
    loss_both = sum(1 for r in members if r["loss"] == "上年+本期")
    days = [r["days"] for r in members] or [0]
    return {
        "schema": "abc_pool/1",
        "meta": {
            "asof": meta.get("asof", ""),
            "baseline_month": meta.get("baseline_month", ""),
            "tier": meta.get("tier", "core"),
            "tier_desc": TIER_DESC.get(meta.get("tier", "core"), ""),
            "formula": meta.get("formula", ""),
            "last_rebalance": meta.get("last_rebalance", ""),
            "next_rebalance": meta.get("next_rebalance", ""),
            "next_rebalance_est": bool(meta.get("next_rebalance_estimated")),
            "last_update": meta.get("last_update", ""),
            "update_count": meta.get("update_count", 0),
            "missing_days": meta.get("missing_days", 0),
            "quote_date": meta.get("quote_date", ""),
            "total": len(members), "grades": grades,
            "loss_any": loss_any, "loss_both": loss_both,
            "avg_days": round(sum(days) / len(days), 1), "max_days": max(days),
            "generated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
            "note": "入池以来为不复权价格口径，含除权跳空，仅作跟踪",
        },
        "quarters": st.get("quarter_stats", []),
        "changes": [
            {"date": x.get("date", ""), "ev": x.get("event", ""),
             "code": x.get("symbol", ""), "name": x.get("name", ""),
             "reason": x.get("reason", ""), "src": x.get("source", "")}
            for x in st.get("changes", [])[-80:]
        ],
        "members": members,
    }


def export_all(st: dict) -> None:
    rows = member_rows(st)
    write_csv(CSV_CURRENT, rows, CSV_COLS)
    atomic_write(HTML_FP, render_html(st, rows))
    try:
        payload = web_payload(st)
        atomic_write(WEB_JSON, json.dumps(payload, ensure_ascii=False,
                                          separators=(",", ":")))
    except Exception as e:      # 前端快照失败不影响主流程
        p(f"[警告] 前端快照写入失败：{e}")


# ------------------------------------------------------------------ 命令层
def cmd_init(args) -> None:
    if STATE_FP.exists() and not args.force:
        p(f"[跳过] {STATE_FP.name} 已存在；要重建请加 --force（旧状态会自动备份）")
        return
    cal = load_calendar(args.refresh_calendar)
    cal_days = cal["days"]
    u, comp = compute_all()
    base = baseline_month(u)
    tier = args.tier
    nm = name_map()
    quarters = month_end_months(base, args.quarters)
    p(f"建池：{len(u)} 只候选，基准月线 {base}，口径 {tier}，"
      f"回填月末 {quarters[0]} ~ {quarters[-1]}")

    # 检查点 = 各月末 + 最新已收盘月（用于确定当前成分与连续入选起点）
    checkpoints = quarters + ([base] if base not in quarters else [])
    hist = [pass_set(comp, q, tier) for q in checkpoints]
    cur_detail: dict = {}
    cur = pass_set(comp, base, tier, detail=cur_detail)
    st = new_state(tier)
    st["meta"].update({
        "baseline_month": base, "calendar_source": cal["source"],
        "last_rebalance": month_last_trading_day(cal_days, quarters[-1]),
    })
    nq, est = next_month_end(cal_days, today_str())
    st["meta"]["next_rebalance"], st["meta"]["next_rebalance_estimated"] = nq, est

    # 月度变更史（回填）
    for k, q in enumerate(quarters):
        prev = hist[k - 1] if k else set()
        added, removed = hist[k] - prev, prev - hist[k]
        st["quarter_stats"].append({
            "quarter": q, "n": len(hist[k]), "added": len(added),
            "removed": len(removed), "kept": len(hist[k] & prev),
        })
        for s in sorted(added):
            st["changes"].append({"date": month_last_trading_day(cal_days, q),
                                  "event": "ADD", "symbol": s,
                                  "name": nm.get(s, ""), "reason": "月末达标",
                                  "source": "backfill"})
        for s in sorted(removed):
            st["changes"].append({"date": month_last_trading_day(cal_days, q),
                                  "event": "REMOVE", "symbol": s,
                                  "name": nm.get(s, ""), "reason": "月末不达标",
                                  "source": "backfill"})

    # 财务（亏损标注）：只补缺失票，--refresh-fin 时全量重拉
    fin_data = {}
    n_loss = 0
    if not args.offline:
        fin_data = fetch_financials(sorted(cur),
                                     force=args.refresh_fin).get("data", {})
        n_loss = sum(1 for s in cur if loss_info(fin_data.get(s))["any_loss"])
        p(f"财务：覆盖 {sum(1 for s in cur if fin_data.get(s))}/{len(cur)} 只，"
          f"亏损 {n_loss} 只")

    # 连续入选段：从最近月末往前数
    quotes, qdate = ({}, None)
    if not args.offline:
        quotes, qdate = parse_quotes(sorted(cur))
    asof = effective_date(args, cal_days, quotes, qdate)
    st["meta"]["asof"] = asof
    st["meta"]["last_update"] = asof
    st["meta"]["update_count"] = 1
    st["meta"]["quote_date"] = qdate

    for sym in sorted(cur):
        k0 = len(checkpoints)
        for k in range(len(checkpoints) - 1, -1, -1):
            if sym in hist[k]:
                k0 = k
            else:
                break
        start_cp = checkpoints[k0] if k0 < len(checkpoints) else base
        held = sum(1 for q in quarters if q >= start_cp)   # 连续入选的月末个数
        entry = month_last_trading_day(cal_days, start_cp)
        x = comp[sym]
        mi = month_index(x)
        i = mi.get(start_cp, len(x) - 1)
        entry_close = round(float(x["close"].iloc[i]), 3)
        c = cur_detail.get(sym, evaluate_at(x, len(x) - 1))
        q = quotes.get(sym, {})
        last = q.get("price", entry_close)
        st["members"][sym] = {
            "name": q.get("name") or nm.get(sym, ""), "status": "active",
            "grade": grade_of(c), "fin": loss_info(fin_data.get(sym)),
            "entry_date": entry, "first_entry": entry,
            "entry_close": entry_close, "quarters_held": held,
            "days_in_pool": trading_days_between(cal_days, entry, asof),
            "calendar_days": calendar_days_between(entry, asof),
            "last_price": last,
            "pnl_pct": round((last / entry_close - 1) * 100, 2) if entry_close else "",
            "chg_pct": q.get("chg_pct", ""), "quote_date": q.get("quote_date", ""),
            "still_qualified": passes(c, tier), "conditions": c,
        }
    save_state(st, backup=True)
    write_csv(CSV_CHANGES, st["changes"],
              ["date", "event", "symbol", "name", "reason", "source"])
    export_all(st)
    append_daily(st)
    p(f"完成：池内 {len(cur)} 只，A/B/C = "
      f"{sum(1 for m in st['members'].values() if m['grade']=='A')}/"
      f"{sum(1 for m in st['members'].values() if m['grade']=='B')}/"
      f"{sum(1 for m in st['members'].values() if m['grade']=='C')}；"
      f"行情 {len(quotes)} 只，亏损标注 {n_loss} 只，asof={asof}")
    p(f"下次月末再平衡：{nq}{'（估算）' if est else ''}")
    p(f"产出：{STATE_FP.name} / {CSV_CURRENT.name} / {HTML_FP.name}")


def append_daily(st: dict) -> None:
    date = st["meta"].get("asof")
    rows = []
    for sym, m in active(st).items():
        rows.append({"date": date, "symbol": sym, "name": m.get("name", ""),
                     "grade": m.get("grade", ""), "days_in_pool": m.get("days_in_pool"),
                     "entry_date": m.get("entry_date", ""),
                     "last_price": m.get("last_price", ""),
                     "pnl_pct": m.get("pnl_pct", ""), "chg_pct": m.get("chg_pct", "")})
    cols = ["date", "symbol", "name", "grade", "days_in_pool", "entry_date",
            "last_price", "pnl_pct", "chg_pct"]
    # 同一天重跑覆盖当天快照，不产生重复行
    if CSV_DAILY.exists():
        try:
            df = pd.read_csv(CSV_DAILY, dtype=str, encoding="utf-8-sig")
            df = df[df["date"] != date]
            df.to_csv(CSV_DAILY, index=False, encoding="utf-8-sig", columns=cols)
        except Exception:
            pass
    write_csv(CSV_DAILY, rows, cols, append=True)


def cmd_update(args) -> None:
    st = json_read(STATE_FP)
    if not st:
        p("[错误] 尚未建池，请先运行 init")
        return
    cal = load_calendar(args.refresh_calendar)
    cal_days = cal["days"]
    st["meta"]["calendar_source"] = cal["source"]
    tier = st["meta"]["tier"]
    mem = active(st)

    quotes, qdate = ({}, None)
    fin_data = {}
    if not args.offline:
        quotes, qdate = parse_quotes(sorted(mem))
        if args.refresh_month and mem:
            ok, fail = refresh_months(sorted(mem))
            p(f"池内月线刷新：成功 {ok} / 失败 {fail}")
        # 财务默认只补缺失票（季报不会每天变），--refresh-fin 强制重拉
        fin_data = fetch_financials(sorted(mem),
                                     force=args.refresh_fin).get("data", {})
    asof = effective_date(args, cal_days, quotes, qdate)
    prev = st["meta"].get("last_update")
    same_day = (prev == asof)
    if not args.force and not is_trading_day(cal_days, asof):
        p(f"[拒绝] {asof} 不在交易日历中；如确需推进请加 --force")
        return
    if prev and asof < prev and not args.force:
        p(f"[拒绝] {asof} 早于最近更新 {prev}，不允许时间倒退；"
          f"如确需回退请加 --force")
        return
    if prev and not same_day:
        st["meta"]["missing_days"] = max(
            0, trading_days_between(cal_days, prev, asof) - 1)
    else:
        st["meta"]["missing_days"] = 0 if same_day else st["meta"].get("missing_days", 0)
    st["meta"]["asof"] = asof
    if qdate:
        st["meta"]["quote_date"] = qdate
    if not same_day:
        st["meta"]["update_count"] = st["meta"].get("update_count", 0) + 1
        st["meta"]["last_update"] = asof

    # 仍达标：只需重算池内成分（全市场重算留给月末 rebalance），只预警不剔除
    detail = {}
    if args.check_conditions or not args.fast:
        u = {}
        for sym in mem:
            d = read_month(BFQ_DIR / f"{sym}.json", sym)
            if d is not None:
                u[sym] = d
        comp = {s: indicators(d) for s, d in u.items()}
        if u:
            st["meta"]["baseline_month"] = baseline_month(u)
        for sym, x in comp.items():
            detail[sym] = evaluate_at(x, len(x) - 1)

    for sym, m in mem.items():
        q = quotes.get(sym, {})
        if q.get("price"):
            m["last_price"] = q["price"]
            m["chg_pct"] = q.get("chg_pct", m.get("chg_pct", ""))
            m["quote_date"] = q.get("quote_date", "")
            ec = m.get("entry_close")
            if ec:
                m["pnl_pct"] = round((q["price"] / float(ec) - 1) * 100, 2)
        if q.get("name"):
            m["name"] = q["name"]
        m["days_in_pool"] = trading_days_between(cal_days, m["entry_date"], asof)
        m["calendar_days"] = calendar_days_between(m["entry_date"], asof)
        c = detail.get(sym)
        if c:
            m["conditions"] = c
            m["still_qualified"] = passes(c, tier)
            m["grade"] = grade_of(c)
        elif args.check_conditions or not args.fast:
            m["still_qualified"] = False  # 月线数据缺失：预警，不剔除
        if sym in fin_data:
            m["fin"] = loss_info(fin_data[sym])
    save_state(st)
    export_all(st)
    append_daily(st)
    bad = sum(1 for m in mem.values() if not m.get("still_qualified", True))
    n_loss = sum(1 for m in mem.values() if (m.get("fin") or {}).get("any_loss"))
    p(f"日更新 {asof}：池内 {len(mem)} 只，行情 {len(quotes)} 只，"
      f"仍达标 {len(mem)-bad} / 预警 {bad}，亏损标注 {n_loss} 只，"
      f"{'幂等重复运行（不累加次数）' if same_day else '新交易日 +1 次'}")
    if st["meta"].get("missing_days"):
        p(f"[警告] 距上次更新疑似漏跑 {st['meta']['missing_days']} 个交易日")


def cmd_rebalance(args) -> None:
    st = json_read(STATE_FP)
    if not st:
        p("[错误] 尚未建池，请先运行 init")
        return
    cal = load_calendar(args.refresh_calendar)
    cal_days = cal["days"]
    tier = st["meta"]["tier"]
    asof = effective_date(args, cal_days, {}, None)

    # 幂等护栏：workflow 在每月 28-31 号每天试跑（cron 无法表达「最后交易日」），
    # 当月一旦落盘过就跳过，避免同一月重复 +1 quarters_held / 重复加减仓。
    # 历史回放（--asof）与显式 --force 不受此限。
    last_rb = st["meta"].get("last_rebalance") or ""
    if last_rb[:7] == asof[:7] and not args.force and not args.asof:
        p(f"[跳过] {asof[:7]} 已于 {last_rb} 完成月末再平衡，本次幂等跳过（未落盘）。")
        return

    ymd = int(asof[5:7])
    m_end = month_last_trading_day(cal_days, f"{asof[:4]}-{ymd:02d}")
    # 月末判定：asof 落在「当月最后一个交易日」前 4 天内即视为月末再平衡窗口。
    # 2026-11-29 起每月末都跑（原仅 3/6/9/12 季末）。
    is_month_end = (asof >= (dt.date.fromisoformat(m_end) - dt.timedelta(days=4)).isoformat())
    if not is_month_end and not args.force:
        nm, _ = next_month_end(cal_days, asof)
        p(f"[预演] {asof} 不在月末再平衡窗口（下一次月末约 {nm}），未落盘。"
          f"确认要在月末执行请加 --force；只想看结果可加 --dry-run")
        args.dry_run = True
    history_dry = bool(args.asof and args.asof[:7] < st["meta"]["baseline_month"]
                       and not args.force)
    if not args.offline and not args.no_refresh and not args.dry_run and not history_dry:
        syms = sorted(universe().keys())
        p(f"刷新全池月线缓存（{len(syms)} 只）...")
        ok, fail = refresh_months(syms, workers=args.workers)
        p(f"月线刷新：成功 {ok} / 失败 {fail}")
    u, comp = compute_all()
    base = baseline_month(u)
    # 判定月线：真实月末用最新已收盘月；指定历史 asof 时回退到对应月份，
    # 避免「拿着 10 月月线去判 9 月季末」的前视偏差。
    target = (args.asof or base)[:7]
    if target > base:
        target = base
    detail = {}
    cur = pass_set(comp, target, tier, detail=detail)
    prev = set(active(st))
    added, removed, kept = cur - prev, prev - cur, cur & prev
    nm = name_map()
    fin_data = {}
    if not args.offline:
        fin_data = fetch_financials(sorted(cur | prev),
                                     force=args.refresh_fin).get("data", {})

    p(f"再平衡 {asof}｜判定月线 {target}｜缓存最新 {base}｜口径 {tier}")
    if target != base:
        p(f"  [历史预演] 按 {target} 月线判定，未使用其后的月线数据")
    p(f"  现有 {len(prev)} → 新池 {len(cur)}：纳入 {len(added)} / "
      f"剔除 {len(removed)} / 保留 {len(kept)}")
    for s in sorted(removed):
        c = detail.get(s, {})
        miss = ",".join(k for k in TIERS[tier] if not c.get(k)) or "数据缺失"
        p(f"    - {s} {st['members'][s].get('name','')} 缺 {miss}")
    for s in sorted(added):
        p(f"    + {s} {nm.get(s,'')}")
    if target != base and not args.force:
        p("[预演] 历史日期的再平衡默认只预演；确需按该日期落盘请加 --force")
        args.dry_run = True
    if args.dry_run:
        p("[dry-run] 未写任何文件")
        return

    for s in removed:
        m = st["members"][s]
        c = detail.get(s, {})
        m["status"] = "exited"
        m["exit_date"] = asof
        m["exit_reason"] = "月末复核不达标: " + (
            ",".join(k for k in TIERS[tier] if not c.get(k)) or "数据缺失")
        st["changes"].append({"date": asof, "event": "REMOVE", "symbol": s,
                              "name": m.get("name", ""), "reason": m["exit_reason"],
                              "source": "rebalance"})
    for s in kept:
        m = st["members"][s]
        c = detail.get(s, {})
        m["conditions"] = c
        m["grade"] = grade_of(c)
        m["fin"] = loss_info(fin_data.get(s))
        m["still_qualified"] = True
        m["quarters_held"] = m.get("quarters_held", 0) + 1
    for s in added:
        x = comp[s]
        mi = month_index(x)
        ec = round(float(x["close"].iloc[mi.get(target, len(x) - 1)]), 3)
        c = detail.get(s, {})
        st["members"][s] = {
            "name": nm.get(s, ""), "status": "active", "grade": grade_of(c),
            "fin": loss_info(fin_data.get(s)),
            "entry_date": asof, "first_entry": asof, "entry_close": ec,
            "quarters_held": 1, "days_in_pool": 1,
            "calendar_days": 1, "last_price": ec, "pnl_pct": 0.0,
            "chg_pct": "", "still_qualified": True, "conditions": c,
        }
        st["changes"].append({"date": asof, "event": "ADD", "symbol": s,
                              "name": nm.get(s, ""),
                              "reason": f"月末达标（{target} 月线）",
                              "source": "rebalance"})
    for s, m in active(st).items():
        m["days_in_pool"] = trading_days_between(cal_days, m["entry_date"], asof)
        m["calendar_days"] = calendar_days_between(m["entry_date"], asof)
    st["meta"].update({
        "baseline_month": base, "asof": asof, "last_rebalance": asof,
        "calendar_source": cal["source"],
    })
    nq, est = next_month_end(cal_days, asof)
    st["meta"]["next_rebalance"], st["meta"]["next_rebalance_estimated"] = nq, est
    st["quarter_stats"].append({
        "quarter": target, "n": len(cur), "added": len(added),
        "removed": len(removed), "kept": len(kept), "source": "rebalance"})
    save_state(st, backup=True)
    write_csv(CSV_CHANGES, st["changes"],
              ["date", "event", "symbol", "name", "reason", "source"])
    export_all(st)
    append_daily(st)
    p(f"已落盘并备份；下次月末 {nq}{'（估算）' if est else ''}")


def cmd_report(args) -> None:
    st = json_read(STATE_FP)
    if not st:
        p("[错误] 尚未建池")
        return
    write_csv(CSV_CHANGES, st.get("changes", []),
              ["date", "event", "symbol", "name", "reason", "source"])
    export_all(st)
    p(f"已重出 {CSV_CURRENT.name} / {CSV_CHANGES.name} / {HTML_FP.name}")


def cmd_status(args) -> None:
    st = json_read(STATE_FP)
    if not st:
        p("[错误] 尚未建池")
        return
    m = st["meta"]
    rows = member_rows(st)
    p(f"口径 {m['tier']}｜基准月线 {m['baseline_month']}｜asof {m['asof']}｜"
      f"池内 {len(rows)} 只｜最近更新 {m['last_update']}（{m['update_count']} 次）")
    p(f"上次再平衡 {m['last_rebalance']}｜下次 {m['next_rebalance']}"
      f"{'（估算）' if m.get('next_rebalance_estimated') else ''}｜"
      f"漏跑 {m.get('missing_days',0)} 天")
    p("-" * 92)
    p(f"{'代码':<10}{'名称':<10}{'级':<3}{'入选日':<12}{'天数':>6}"
      f"{'月数':>5}{'入选价':>9}{'最新价':>9}{'收益':>10}  仍达标")
    for r in rows[:40]:
        p(f"{r['symbol']:<10}{str(r['name'])[:9]:<10}{r['grade']:<3}"
          f"{r['entry_date']:<12}{r['days_in_pool']:>6}{r['quarters_held']:>5}"
          f"{str(r['entry_close']):>9}{str(r['last_price']):>9}"
          f"{fmt_pct(r['pnl_pct']):>10}  {'是' if r['still_qualified'] else '否'}")
    if len(rows) > 40:
        p(f"... 其余 {len(rows)-40} 只见 {CSV_CURRENT.name}")


def cmd_refresh(args) -> None:
    if args.all_a:
        all_syms = [r["symbol"] for r in (json_read(A_LIST_FP) or [])
                    if isinstance(r, dict) and r.get("symbol")]
        shard = getattr(args, "shard", None)
        if shard:
            try:
                si, sn = (int(x) for x in shard.split("/"))
                if not (0 <= si < sn):
                    raise ValueError
            except Exception:
                raise SystemExit("--shard 格式应为 I/N（0 <= I < N）")
            all_syms = [s for k, s in enumerate(all_syms) if k % sn == si]
            p(f"分片 {si}/{sn}：本片 {len(all_syms)} 只（交错分片）")
        have = {fp.stem for fp in BFQ_DIR.glob("*.json")}
        # 有 --stale-before / --shard 时保留全部票，由 refresh_months 内部跳过新鲜缓存
        syms = (all_syms if (args.include_existing or args.stale_before or shard)
                else [s for s in all_syms if s not in have])
        p(f"全 A {len(all_syms)} 只，本地已有 {len(have)} 只，本次候选 {len(syms)} 只"
          + (f"（缓存 >= {args.stale_before} 自动跳过）" if args.stale_before else ""))
    elif args.members_only:
        syms = sorted(active(json_read(STATE_FP) or {}).keys())
    else:
        syms = sorted(universe().keys())
    if args.limit:
        syms = syms[:args.limit]
    p(f"刷新 {len(syms)} 只票的 bfq 月线缓存（并发 {args.workers}）...")
    t0 = time.time()
    ok, fail = refresh_months(syms, workers=args.workers,
                              stale_before=getattr(args, "stale_before", None))
    p(f"完成：成功 {ok} / 失败 {fail}，耗时 {time.time()-t0:.1f}s")
    p(f"当前缓存总数 {len(list(BFQ_DIR.glob('*.json')))}；"
      f"补全后执行 python stock_pool.py init --force 重建池子")


def main() -> None:
    ap = argparse.ArgumentParser(description="月线启动前夜股票池")
    sub = ap.add_subparsers(dest="cmd", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--asof", help="指定基准交易日 YYYY-MM-DD")
    common.add_argument("--offline", action="store_true", help="不联网")
    common.add_argument("--refresh-calendar", action="store_true")
    common.add_argument("--force", action="store_true")
    common.add_argument("--dry-run", action="store_true")
    common.add_argument("--refresh-fin", action="store_true",
                        help="强制重拉财务（默认只用本地缓存，缺失的票自动补）")

    a = sub.add_parser("init", parents=[common])
    a.add_argument("--tier", choices=TIERS, default="core")
    a.add_argument("--quarters", type=int, default=BACKFILL_PERIODS)
    a.set_defaults(func=cmd_init)
    b = sub.add_parser("update", parents=[common])
    b.add_argument("--refresh-month", action="store_true", help="同时刷新池内票月线")
    b.add_argument("--check-conditions", action="store_true")
    b.add_argument("--fast", action="store_true", help="跳过月线重算，只刷行情")
    b.set_defaults(func=cmd_update)
    c = sub.add_parser("rebalance", parents=[common])
    c.add_argument("--no-refresh", action="store_true", help="不刷新全池月线")
    c.add_argument("--workers", type=int, default=8)
    c.set_defaults(func=cmd_rebalance)
    d = sub.add_parser("refresh", parents=[common])
    d.add_argument("--members-only", action="store_true")
    d.add_argument("--all-a", action="store_true",
                   help="从 data/all_a.json 补全全市场，默认只补本地缺失的票")
    d.add_argument("--include-existing", action="store_true",
                   help="配合 --all-a：连已有缓存也一起刷新")
    d.add_argument("--stale-before", metavar="YYYY-MM",
                   help="配合 --all-a：缓存最后月线 >= 该月则跳过，避免全量重刷")
    d.add_argument("--limit", type=int, default=0, help="只处理前 N 只（试探用）")
    d.add_argument("--shard", metavar="I/N",
                   help="配合 --all-a：只处理第 I 片（共 N 片，交错分片），用于 CI matrix 分散出口 IP")
    d.add_argument("--workers", type=int, default=5)
    d.set_defaults(func=cmd_refresh)
    sub.add_parser("report", parents=[common]).set_defaults(func=cmd_report)
    sub.add_parser("status", parents=[common]).set_defaults(func=cmd_status)
    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
