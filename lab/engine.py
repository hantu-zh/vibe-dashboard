# -*- coding: utf-8 -*-
"""模拟盘云端引擎（GitHub Actions 版）——全自动化，无需本地开机
================================================================
数据源（已由 lab/probe.py 在 runner 上实测可达）：
  - 新浪全市场快照（universe，含流通市值）
  - 新浪个股日K（不复权原始量，datalen=60，仅扫描需要）
  - 新浪上证指数日K（情绪过滤）
  - 腾讯 qt.gtimg.cn 实时/竞价报价（morning 闸门 + 止损挂单执行）

命令：
  python lab/engine.py eod      # 收盘后：settle → scan → report（cron UTC 07:05）
  python lab/engine.py morning  # 早盘：止损挂单执行 → 竞价闸门成交 → report（cron UTC 01:25）
  python lab/engine.py report   # 仅重新生成 king/paper.html
  python lab/engine.py note "…" # 心性日志（手动/工作流触发均可）

账户状态：lab/paper_account.json（随运行提交回仓库，跨运行持久化）。
看板输出：king/paper.html（含 king 导航，GitHub Pages 直接可见）。

与本地 shortline_lab/paper_trader.py 的差异：
  1. 数据不依赖本地缓存，每次现拉新浪（约10-15分钟，全市场5223只）
  2. scan 用修正版 scan_candidates：突破日=最新交易日 的信号可在无未来K线时产生
     （本地 find_signals 要求信号后有10根未来K线，导致 scan 结构上永远扫不出候选——已修）
  3. 防重：morning 只执行 as_of < 今日 的预案；eod 若数据未更新（节假日）自动跳过
"""
import json
import os
import ssl
import statistics
import sys
import time
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

# ---------------------------------------------------------------- 常量（与 V2 回测完全同口径）
FEE = 0.0015
SLIP = 0.005
MAX_HOLD = 5
CHG_MIN, CHG_MAX = 5.0, 9.5
VOLRATIO_MIN = 2.5
TURN_MIN, TURN_MAX = 5.0, 10.0
PULL_VOL_RATIO = 0.60
PULL_DAYS = 3
BREAK_VOL_RATIO = 1.5
BREAK_VS_T = 0.80
MIN_MKT_CAP = 30.0
PRINCIPAL = 1_000_000
POS_SIZE = 100_000
GAP_MAX = 5.0
DATALEN = 60              # 每票拉60根日K（扫描只需近16根 + 量比5根 + 富余）
KWORKERS = 16             # 新浪并发（probe 实测可达，全市场约12-15分钟）
BREADTH_MIN_SAMPLE = 400

BASE = os.path.dirname(os.path.abspath(__file__))
ACCOUNT = os.path.join(BASE, "paper_account.json")
KING_OUT = os.path.join(BASE, "..", "king", "paper.html")
TZ = timezone(timedelta(hours=8))

SINA_KLINE = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
              "CN_MarketData.getKLineData?symbol=%s&scale=240&ma=no&datalen=%d")
SINA_LIST = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
             "Market_Center.getHQNodeData?page=%d&num=100&sort=symbol&asc=1&node=hs_a")
SINA_INDEX = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
              "CN_MarketData.getKLineData?symbol=sh000001&scale=240&ma=no&datalen=60")
TENCENT_QT = "https://qt.gtimg.cn/q=%s"

CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}


def now_bj():
    return datetime.now(TZ)


def today():
    return now_bj().strftime("%Y%m%d")


def http_get(url, timeout=25, decode="utf-8", retries=2):
    last = None
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=UA)
            return urllib.request.urlopen(req, timeout=timeout, context=CTX).read().decode(decode, "ignore")
        except Exception as e:
            last = e
            if i < retries:
                time.sleep(1.5 * (i + 1))
    raise last


# ---------------------------------------------------------------- 策略判定（与 vbp_v2_strategy 逐字同口径）

def pct(a, b):
    return (a / b - 1) * 100 if b else 0


def volume_ratio(rows, i):
    if i < 5:
        return 0
    avg = sum(rows[j]["volume"] for j in range(i - 5, i)) / 5.0
    return rows[i]["volume"] / avg if avg else 0


def turnover_pct(day, float_shares):
    if not float_shares or float_shares <= 0:
        return None
    return day["volume"] / float_shares * 100


def is_yizi(day, prev_close):
    flat = day["open"] == day["high"] == day["low"] == day["close"]
    return flat and pct(day["close"], prev_close) >= 9.5


def scan_candidates(rows, code, fs, nmc):
    """突破日=最新交易日的候选（无未来数据依赖——修正版扫描）。
    T板在近16根内；回踩T+1~T+3；突破回踩后1-5日且必须落在末根。"""
    out = []
    n = len(rows)
    if nmc and nmc < MIN_MKT_CAP:
        return out
    last_idx = n - 1
    for i in range(max(6, n - 16), last_idx):
        t = rows[i]
        prev = rows[i - 1]
        chg = pct(t["close"], prev["close"])
        if not (CHG_MIN <= chg <= CHG_MAX):
            continue
        if t["close"] <= t["open"]:
            continue
        if is_yizi(t, prev["close"]):
            continue
        vr = volume_ratio(rows, i)
        if vr < VOLRATIO_MIN:
            continue
        to = turnover_pct(t, fs)
        if to is not None and not (TURN_MIN <= to <= TURN_MAX):
            continue
        mid = (t["open"] + t["close"]) / 2.0
        pull_idx = None
        for j in range(i + 1, min(i + 1 + PULL_DAYS, last_idx + 1)):
            p = rows[j]
            if p["close"] <= p["open"] and p["low"] >= mid \
                    and p["volume"] < t["volume"] * PULL_VOL_RATIO:
                pull_idx = j
                break
        if pull_idx is None:
            continue
        for b in range(pull_idx + 1, min(pull_idx + 6, last_idx + 1)):
            brk = rows[b]
            if brk["close"] <= t["high"]:
                continue
            if brk["volume"] < rows[pull_idx]["volume"] * BREAK_VOL_RATIO:
                continue
            if brk["volume"] < t["volume"] * BREAK_VS_T:
                continue
            if is_yizi(brk, rows[b - 1]["close"]):
                continue
            if b != last_idx:
                continue          # 只取"末日=突破日"→ 次日买入
            out.append({
                "code": code, "t_date": t["date"], "t_high": t["high"],
                "t_low": t["low"], "break_date": brk["date"],
                "break_close": brk["close"], "buy_date": None,
            })
            break
        if out and out[-1]["code"] == code and out[-1]["t_date"] == t["date"]:
            break                 # 一次首板只取第一次突破
    return out


# ---------------------------------------------------------------- 数据层

def fetch_universe():
    """新浪全市场快照。返回 {code: {name, price, nmc(亿)}}（只留沪深A股主板/创业/科创）。"""
    out = {}
    page = 1
    while page <= 80:
        txt = http_get(SINA_LIST % page)
        txt = txt.strip()
        if not txt or txt == "null":
            break
        try:
            rows = json.loads(txt)
        except Exception:
            break
        if not rows:
            break
        for r in rows:
            sym = r.get("symbol", "")
            num = sym[2:] if len(sym) > 2 else ""
            if not ((sym.startswith("sh") and num.startswith(("60", "68"))) or
                    (sym.startswith("sz") and num.startswith(("00", "30")))):
                continue
            name = r.get("name", "") or ""
            if name.startswith(("ST", "*ST", "N", "C", "XD", "XR", "DR")):
                continue
            try:
                out[sym] = {
                    "name": name,
                    "price": float(r.get("trade") or 0),
                    "nmc": float(r.get("nmc") or 0) / 10000.0,   # 万元→亿
                }
            except Exception:
                continue
        page += 1
        time.sleep(0.12)
    return out


def fetch_kline_one(sym, datalen=DATALEN):
    txt = http_get(SINA_KLINE % (sym, datalen))
    raw = json.loads(txt)
    return [{"date": r["day"].replace("-", ""), "open": float(r["open"]),
             "high": float(r["high"]), "low": float(r["low"]),
             "close": float(r["close"]), "volume": float(r["volume"])} for r in raw]


def fetch_all_klines(codes, datalen=DATALEN, workers=KWORKERS):
    data, failed = {}, []
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(fetch_kline_one, c, datalen): c for c in codes}
        for k, fut in enumerate(as_completed(futs)):
            c = futs[fut]
            try:
                rows = fut.result()
                if len(rows) >= 30:
                    data[c] = rows
                else:
                    failed.append(c)
            except Exception:
                failed.append(c)
            if (k + 1) % 500 == 0:
                print("  kline %d/%d (%.0fs)" % (k + 1, len(codes), time.time() - t0), flush=True)
    print("  kline done: %d ok, %d failed, %.0fs" % (len(data), len(failed), time.time() - t0), flush=True)
    return data, failed


def fetch_index():
    txt = http_get(SINA_INDEX)
    raw = json.loads(txt)
    rows = [{"date": r["day"].replace("-", ""), "open": float(r["open"]),
             "high": float(r["high"]), "low": float(r["low"]),
             "close": float(r["close"]), "volume": int(float(r["volume"]))} for r in raw]
    rows.sort(key=lambda x: x["date"])
    return rows


def tencent_quotes(codes):
    out = {}
    for i in range(0, len(codes), 50):
        batch = ",".join(codes[i:i + 50])
        try:
            txt = http_get(TENCENT_QT % batch, decode="gbk")
        except Exception as e:
            print("  报价获取失败:", e)
            continue
        for m in txt.strip().split(";"):
            m = m.strip()
            if '="' not in m:
                continue
            key, val = m.split('="', 1)
            code = key.replace("v_", "").strip()
            f = val.rstrip('"').split("~")
            if len(f) < 6:
                continue
            try:
                out[code] = {"name": f[1], "price": float(f[3]), "prev_close": float(f[4]),
                             "open": float(f[5])}
            except (ValueError, IndexError):
                continue
        time.sleep(0.2)
    return out


# ---------------------------------------------------------------- 情绪过滤（与 sentiment_v2 同口径，指数现拉）

def index_state(idx_rows):
    state = {}
    closes, vols = [], []
    for r in idx_rows:
        closes.append(r["close"])
        vols.append(r["volume"])
        ma5 = sum(closes[-5:]) / 5 if len(closes) >= 5 else None
        ma10 = sum(closes[-10:]) / 10 if len(closes) >= 10 else None
        ma20 = sum(closes[-20:]) / 20 if len(closes) >= 20 else None
        ma_bear = bool(ma5 and ma10 and ma20 and ma5 < ma10 < ma20)
        v5 = sum(vols[:-1][-5:]) / 5 if len(vols) >= 6 else None
        vol_up = bool(v5 and r["volume"] > v5 * 1.1)
        chg = (r["close"] / closes[-2] - 1) * 100 if len(closes) >= 2 else 0
        state[r["date"]] = {"ma_bear": ma_bear, "vol_up": vol_up, "up": chg > 0, "chg": round(chg, 2)}
    return state


def breadth_map(data):
    up, down, total = defaultdict(int), defaultdict(int), defaultdict(int)
    for rows in data.values():
        for i in range(1, len(rows)):
            d = rows[i]["date"]
            p, c = rows[i - 1]["close"], rows[i]["close"]
            if p <= 0:
                continue
            chg = c / p - 1
            total[d] += 1
            if chg >= 0.095:
                up[d] += 1
            if chg <= -0.095:
                down[d] += 1
    return {d: (up[d], down[d], total[d]) for d in total}


def can_open(idx_state, breadth, date):
    lu, ld, tot = breadth.get(date, (0, 0, 0))
    if tot < BREADTH_MIN_SAMPLE:
        return False, "样本不足"
    if ld > 5:
        return False, "跌停家数>5"
    st = idx_state.get(date)
    if st is None:
        return False, "无指数数据"
    if st["ma_bear"]:
        return False, "大盘均线空头排列"
    if lu <= 50:
        return False, "涨停家数<=50"
    if not (st["vol_up"] and st["up"]):
        return False, "指数未放量上攻"
    return True, "允许"


# ---------------------------------------------------------------- 账户

def load_acc():
    if not os.path.exists(ACCOUNT):
        acc = {"principal": PRINCIPAL, "cash": PRINCIPAL, "positions": {}, "trades": [],
               "pending": {}, "daily": [], "journal": [], "gate_log": [],
               "created": now_bj().strftime("%Y-%m-%d %H:%M"),
               "note": "云端引擎接管（GitHub Actions），承接本地账户"}
        save_acc(acc)
        return acc
    return json.load(open(ACCOUNT, encoding="utf-8"))


def save_acc(acc):
    json.dump(acc, open(ACCOUNT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def _log_daily(acc, note):
    equity = acc["cash"] + sum(p["shares"] * p["entry"] for p in acc["positions"].values())
    d = {"date": today(), "equity": round(equity, 0), "cash": round(acc["cash"], 0),
         "positions": len(acc["positions"]), "note": note}
    dl = acc.get("daily") or []
    if dl and dl[-1]["date"] == d["date"]:
        dl[-1] = d
    else:
        dl.append(d)
    acc["daily"] = dl[-400:]
    save_acc(acc)


def _do_sell(acc, code, px, date, reason):
    p = acc["positions"].pop(code)
    gross = px / p["entry"] - 1
    pnl = round((gross - FEE * 2) * 100, 3)
    acc["cash"] += p["shares"] * px
    acc["trades"].append({
        "code": code, "name": p["name"], "entry_date": p["entry_date"],
        "entry": p["entry"], "exit_date": date, "exit": round(px, 3),
        "shares": p["shares"], "pnl": pnl, "reason": reason,
        "amount": round(p["shares"] * p["entry"], 0),
    })
    print("   %s 卖出 %.2f（%s）收益 %s%%" % (code, px, reason, pnl))


# ---------------------------------------------------------------- 命令

def yesterday_limitups(data, last_date):
    ups = []
    for code, rows in data.items():
        if rows and rows[-1]["date"] == last_date and len(rows) >= 2:
            prev, cur = rows[-2], rows[-1]
            if prev["close"] > 0 and cur["close"] / prev["close"] - 1 >= 0.095:
                ups.append(code)
    return ups


def cmd_scan():
    acc = load_acc()
    print("[scan] 拉取全市场快照...", flush=True)
    uni = fetch_universe()
    print("[scan] universe %d 只（沪深A股，剔除ST/新股）" % len(uni), flush=True)
    print("[scan] 现拉新浪日K datalen=%d 并发%d（约10-15分钟）..." % (DATALEN, KWORKERS), flush=True)
    data, failed = fetch_all_klines(list(uni))
    if not data:
        print("[scan] 无数据，中止"); return
    last_date = max(r[-1]["date"] for r in data.values())
    prev_scan = (acc.get("pending") or {}).get("as_of")
    if prev_scan == last_date and not os.environ.get("FORCE_SCAN"):
        print("[scan] 数据未更新（%s 已扫过，可能为节假日），跳过。" % last_date)
        return
    print("[scan] 数据截至 %s" % last_date, flush=True)
    idx_state = index_state(fetch_index())
    breadth = breadth_map(data)
    ok, reason = can_open(idx_state, breadth, last_date)
    print("[scan] 情绪闸门（突破日收盘判定）: %s — %s" % (ok, reason), flush=True)
    cands = []
    for code, rows in data.items():
        s = uni.get(code, {})
        nmc = s.get("nmc", 0)
        fs = (nmc * 1e8 / s["price"]) if s.get("price") else 0
        for sig in scan_candidates(rows, code, fs, nmc):
            sig["name"] = s.get("name", "")
            sig["gate"] = "%s:%s" % (ok, reason)
            cands.append(sig)
            break
    ups = yesterday_limitups(data, last_date)
    rec = {"as_of": last_date, "generated": now_bj().strftime("%Y-%m-%d %H:%M"),
           "candidates": cands, "yesterday_limitups": ups,
           "gate": {"allow": ok, "reason": reason}}
    acc["pending"] = rec
    acc["pending_history"] = (acc.get("pending_history") or [])[-40:] + [rec]
    save_acc(acc)
    print("[scan] 候选 %d 笔；昨日涨停 %d 只（供竞价溢价率）" % (len(cands), len(ups)))
    for c in cands:
        print("   候选 %s %s 突破收盘 %.2f 首板低 %.2f" % (c["code"], c["name"][:6], c["break_close"], c["t_low"]))
    if not cands:
        print("   （无候选就是无候选——无效周纪律，不硬凑）")


def auction_premium(quotes, limitup_codes):
    vals = []
    for c in limitup_codes:
        q = quotes.get(c)
        if q and q.get("prev_close"):
            vals.append((q["price"] / q["prev_close"] - 1) * 100)
    return round(statistics.mean(vals), 3) if vals else None


def cmd_morning():
    acc = load_acc()
    # 1) 先处理昨晚挂出的止损/止盈单（实时开盘价成交）
    pe = acc.get("pending_exits") or {}
    if pe:
        quotes = tencent_quotes(list(pe))
        for code, reason in list(pe.items()):
            q = quotes.get(code)
            p = acc["positions"].get(code)
            if not q or not p:
                continue
            px = (q["open"] or q["price"]) * (1 - SLIP)
            _do_sell(acc, code, px, today(), reason)
            del pe[code]
        acc["pending_exits"] = pe
        save_acc(acc)
    # 2) 竞价闸门：只执行"昨晚扫描"的预案（防节假日/重复执行）
    pend = acc.get("pending") or {}
    cands = pend.get("candidates") or []
    ups = pend.get("yesterday_limitups") or []
    as_of = pend.get("as_of")
    if not cands:
        print("[morning] 无候选，空仓日。")
        _log_daily(acc, "无候选，空仓。")
        return
    if as_of == today():
        print("[morning] 预案 as_of=%s=今日，已执行过或非新预案，跳过。" % as_of)
        return
    codes = [c["code"] for c in cands] + ups
    print("[morning] 获取竞价报价 %d 只（预案 as_of=%s）..." % (len(codes), as_of))
    quotes = tencent_quotes(codes)
    prem = auction_premium(quotes, ups)
    log = {"date": today(), "auction_premium": prem,
           "yesterday_limitups_n": len(ups), "decisions": [], "as_of": as_of}
    print("[morning] 竞价溢价率 %s%%（昨日涨停 %d 只）" % (prem, len(ups)))
    if prem is not None and prem < 0:
        log["decision"] = "溢价率<0，全部候选作废（关掉交易软件）"
        print("[morning] ★ 溢价率<0 → 全部候选作废，当日不开仓。")
        acc["pending"] = {}
        acc["gate_log"] = (acc.get("gate_log") or [])[-60:] + [log]
        save_acc(acc)
        _log_daily(acc, "竞价溢价率 %.2f%%<0 → 全撤，空仓。" % prem)
        return
    for c in cands:
        q = quotes.get(c["code"])
        d = {"code": c["code"], "name": c.get("name", "")}
        if not q or not q.get("prev_close"):
            d["act"] = "无报价，放弃"
        else:
            gap = (q["price"] / q["prev_close"] - 1) * 100
            d["gap"] = round(gap, 2)
            if gap > GAP_MAX:
                d["act"] = "高开>5%秒板/追高禁区，放弃"
            elif gap <= -2:
                d["act"] = "大幅低开，突破结构已破坏，放弃"
            elif q["price"] <= c["break_close"]:
                d["act"] = "竞价未站上突破价，放弃"
            elif acc["cash"] < POS_SIZE:
                d["act"] = "资金红线：现金不足10万，放弃"
            else:
                entry = round(q["price"] * (1 + SLIP), 3)
                shares = int(POS_SIZE / entry / 100) * 100
                acc["cash"] -= shares * entry
                acc["positions"][c["code"]] = {
                    "name": c.get("name", ""), "entry_date": today(), "entry": entry,
                    "shares": shares, "t_low": c["t_low"], "break_close": c["break_close"],
                    "max_high": entry, "new_high_after": False,
                }
                d["act"] = "成交：%.2f 元 × %d 股（仓位10万）" % (entry, shares)
                d["gap_note"] = "2-4%理想区间" if 2 <= gap <= 4 else "区间外"
        log["decisions"].append(d)
        print("   %s %s → %s" % (c["code"], str(c.get("name", ""))[:6], d["act"]))
    acc["pending"] = {}
    acc["gate_log"] = (acc.get("gate_log") or [])[-60:] + [log]
    save_acc(acc)
    _log_daily(acc, "竞价闸门执行，成交 %d 笔。" %
               sum(1 for d in log["decisions"] if "成交" in str(d.get("act", ""))))


def fetch_recent_bar(sym, n=8):
    try:
        return fetch_kline_one(sym, n)
    except Exception as e:
        print("  %s 结算数据获取失败: %s" % (sym, e))
        return []


def cmd_settle():
    acc = load_acc()
    pos = acc["positions"]
    if not pos:
        print("[settle] 无持仓。")
        _log_daily(acc, "无持仓。")
        return
    print("[settle] 结算 %d 只持仓..." % len(pos))
    for code in list(pos):
        p = pos[code]
        bars = fetch_recent_bar(code)
        if not bars:
            continue
        last = bars[-1]
        if last["date"] <= p["entry_date"]:
            continue
        p["max_high"] = max(p["max_high"], last["high"])
        if last["close"] > p["break_close"]:
            p["new_high_after"] = True
        idx = next((i for i, b in enumerate(bars) if b["date"] == p["entry_date"]), 0)
        held = max(len(bars) - 1 - idx, 0)
        if last["close"] < p["t_low"]:
            acc.setdefault("pending_exits", {})[code] = "硬止损破首板低"
            print("   %s → 硬止损（明日开盘执行）" % code)
        elif p["new_high_after"] and last["close"] < min(b["low"] for b in bars[-3:]) and held >= 2:
            px = last["close"] * (1 - SLIP)
            _do_sell(acc, code, px, last["date"], "移动止盈")
        elif held >= MAX_HOLD:
            acc.setdefault("pending_exits", {})[code] = "时间止损5日"
            print("   %s → 时间止损5日（明日开盘执行）" % code)
        else:
            print("   %s 持有 %d 日，收盘 %.2f" % (code, held, last["close"]))
    save_acc(acc)
    _log_daily(acc, "结算完成，持仓 %d。" % len(acc["positions"]))


def cmd_note(text):
    acc = load_acc()
    acc.setdefault("journal", []).append(
        {"date": today(), "time": now_bj().strftime("%H:%M"), "note": text})
    save_acc(acc)
    print("已记录心性日志:", text)


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "help"
    if cmd == "eod":
        cmd_settle()
        cmd_scan()
        import report as RP
        RP.render()
    elif cmd == "morning":
        cmd_morning()
        import report as RP
        RP.render()
    elif cmd == "report":
        import report as RP
        RP.render()
    elif cmd == "scan":
        cmd_scan()
        import report as RP
        RP.render()
    elif cmd == "note":
        cmd_note(sys.argv[2] if len(sys.argv) > 2 else "")
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
