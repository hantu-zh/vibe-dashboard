# -*- coding: utf-8 -*-
"""M1 数据层：akshare 拉取个股日K（qfq）+ 指数基准，本地 CSV 缓存，断点续跑。

用法:
    python fetch_data.py --sample 100     # 先拉前 100 只（M1/M2 小样本）
    python fetch_data.py --all            # 全量 1954 只
    python fetch_data.py --bench          # 只拉指数基准
"""
import argparse
import json
import os
import re
import sys
import threading
import time
import traceback
import urllib.request

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C

os.makedirs(C.DATA_KLINES, exist_ok=True)
os.makedirs(C.DATA_BENCH, exist_ok=True)

STD_COLS = ["date", "open", "close", "high", "low", "volume", "amount", "pct", "turnover"]
ADJ_MARKER = os.path.join(C.DATA_KLINES, ".adjust_flag")   # 数据源/口径标记：漂移即全库过期
SRC_MARKER = "sina-v1"     # 新浪K线 + 腾讯流通股本近似换手率（baostock 备用）


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def load_universe(limit=None):
    codes = json.load(open(C.UNIVERSE_RAW, encoding="utf-8"))
    if limit:
        codes = codes[:limit]
    return codes


def load_name_map():
    """code -> name，取自 vibe-dashboard 特征库索引备份（含 ST 判定）。"""
    if os.path.exists(C.NAME_MAP_JSON):
        return json.load(open(C.NAME_MAP_JSON, encoding="utf-8"))
    # 云端化：code_name_map.json 已随引擎入库，缺失时不再依赖本机 D:/backup 路径，
    # 改为从仓库根 trend_features_index.json 取（若存在），否则返回空（仅影响 ST 名称判定）。
    repo_root = os.path.dirname(BASE)
    src = os.path.join(repo_root, "trend_features_index.json")
    if os.path.exists(src):
        d = json.load(open(src, encoding="utf-8"))
        m = {s["code"]: s.get("name", "") for s in d["stocks"]}
        json.dump(m, open(C.NAME_MAP_JSON, "w", encoding="utf-8"), ensure_ascii=False)
        return m
    print("[warn] code_name_map.json 与 trend_features_index.json 均缺失，名称/ST 判定可能不准", flush=True)
    return {}


def normalize_hist(df, with_turnover=True):
    """akshare 日K -> 标准列。指数无换手率列。"""
    ren = {"日期": "date", "开盘": "open", "收盘": "close", "最高": "high", "最低": "low",
           "成交量": "volume", "成交额": "amount", "涨跌幅": "pct", "换手率": "turnover"}
    df = df.rename(columns=ren)
    for col in STD_COLS:
        if col not in df.columns:
            df[col] = pd.NA
    df = df[STD_COLS].copy()
    df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
    for col in ["open", "close", "high", "low", "volume", "amount", "pct", "turnover"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    if df["pct"].isna().all():                      # 指数：用收盘价自算涨跌幅
        df["pct"] = df["close"].pct_change() * 100
    df = df.dropna(subset=["close"]).drop_duplicates(subset=["date"]).sort_values("date")
    return df.reset_index(drop=True)


def cache_ok(code):
    p = os.path.join(C.DATA_KLINES, f"{code}.csv")
    if not os.path.exists(p):
        return False
    # 数据源/口径漂移（如 baostock → sina-v1）→ 全部缓存视为过期，逐文件覆盖重拉
    try:
        with open(ADJ_MARKER, encoding="utf-8") as f:
            if f.read().strip() != SRC_MARKER:
                return False
    except Exception:
        return False
    try:
        df = pd.read_csv(p)
        if len(df) < 100:
            return False
        # 动态新鲜度阈值：缓存最新日期距今天 <= FRESH_DAYS 天才算新鲜。
        # 原写死 "2026-10-15" 会让 10 月后的缓存永远被判新鲜→每周跳过拉数→数据停滞。
        # 用自然日（含周末），FRESH_DAYS=5 表示周末跑时上周五的数据仍算新鲜、周一后自动补拉。
        import datetime as _dt
        fresh_days = int(os.environ.get("L1_FRESH_DAYS", "5"))
        cutoff = (_dt.date.today() - _dt.timedelta(days=fresh_days)).isoformat()
        return str(df["date"].max()) >= cutoff
    except Exception:
        return False


# ── 主源：新浪日K（quotes.sina.cn getKLineData，0.1~0.2s/只，无挂起风险） ──
# 2026-10-22 切换：baostock 在沙箱 IP 连续查询 ~325 次后进入限流（rs.next() 读体永久
# 挂起、gzip 流被代理截断），恢复窗口不稳定。实测新浪 getKLineData：
#   · 日K JSON（day/open/high/low/close/volume），datalen=920 覆盖 2023-01 ~ 2026-10
#   · 与 baostock 不复权口径 12/12 抽样零差异（收盘≤0.5%），成交量完全一致
#   · 无换手率/涨跌幅字段 → 换手率用「新浪volume ÷ 腾讯当前流通股本」近似
#     （COND_TURN 主条件是 V/VZT 纯量比不受影响；HS∈(1.5,12)% 为辅助带，
#       历史流通股本变动影响有限，已写入报告诚实性备注）
# baostock 保留为备用源（限流恢复后可提高换手率精度）。
_BS_LOGGED_IN = False
_BS_LOCK = __import__("threading").Lock()
_FLOAT_SHARES = None   # code -> 流通股本(股)，腾讯实时报价 [72] 字段


def _bs_login(force=False):
    global _BS_LOGGED_IN
    with _BS_LOCK:
        if _BS_LOGGED_IN and not force:
            return True
        import baostock as bs
        try:
            bs.logout()
        except Exception:
            pass
        lg = bs.login()
        _BS_LOGGED_IN = (lg.error_code == "0")
        return _BS_LOGGED_IN


def fetch_float_shares():
    """腾讯实时报价批量抓流通股本（字段[72]，股）。缓存 data/float_shares.json。"""
    global _FLOAT_SHARES
    if _FLOAT_SHARES is not None:
        return _FLOAT_SHARES
    p = os.path.join(C.DATA_KLINES, "float_shares.json")
    if os.path.exists(p):
        try:
            _FLOAT_SHARES = json.load(open(p, encoding="utf-8"))
            if len(_FLOAT_SHARES) > 1500:
                return _FLOAT_SHARES
        except Exception:
            pass
    codes = load_universe()
    out = {}
    B = 60
    for i in range(0, len(codes), B):
        batch = codes[i:i + B]
        q = ",".join(("sh" if c.startswith("6") else "sz") + c for c in batch)
        url = "https://qt.gtimg.cn/q=" + q
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=20) as r:
                text = r.read().decode("gbk", errors="ignore")
        except Exception as e:
            log(f" 腾讯流通股本第{i // B + 1}批失败: {str(e)[:100]}")
            continue
        for line in text.split(";"):
            line = line.strip()
            if not line.startswith("v_"):
                continue
            m = re.match(r'v_(?:sh|sz)(\d+)="([^"]*)"', line)
            if not m:
                continue
            code, payload = m.group(1), m.group(2).split("~")
            if len(payload) > 72 and payload[72].strip():
                try:
                    out[code] = float(payload[72])
                except ValueError:
                    pass
        time.sleep(0.15)
    json.dump(out, open(p, "w", encoding="utf-8"))
    _FLOAT_SHARES = out
    log(f" 腾讯流通股本抓取完成：{len(out)}/{len(codes)}")
    return out


def _bs_code(code):
    c = str(code)
    return ("sh." if c.startswith("6") else "sz.") + c


def fetch_sina(code, datalen=920):
    """新浪日K → 标准列 DataFrame；换手率 = volume ÷ 腾讯流通股本 ×100。失败返回 None。"""
    sym = ("sh" if str(code).startswith("6") else "sz") + str(code)
    url = (f"https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketData.getKLineData"
           f"?symbol={sym}&scale=240&ma=no&datalen={datalen}")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=C.STOCK_TIMEOUT) as r:
        data = json.loads(r.read().decode("utf-8"))
    if not data or len(data) < 30:
        return None
    df = pd.DataFrame(data).rename(columns={"day": "date"})
    df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=["close"]).drop_duplicates(subset=["date"]).sort_values("date")
    df["pct"] = df["close"].pct_change() * 100          # 涨跌幅自算
    fs = (_FLOAT_SHARES or {}).get(str(code))
    if fs and fs > 0:
        df["turnover"] = df["volume"] / fs * 100        # 换手率%（近似，见头部注释）
    else:
        df["turnover"] = pd.NA
    df["amount"] = pd.NA
    return df.reset_index(drop=True)[STD_COLS]


def fetch_bs(code):
    """baostock 备用：不复权日K → 标准列 DataFrame；失败返回 None。"""
    if not _bs_login():
        return None
    import baostock as bs
    rs = bs.query_history_k_data_plus(
        _bs_code(code),
        "date,open,high,low,close,volume,amount,turn,pctChg,isST",
        start_date=f"{C.START_DATE[:4]}-{C.START_DATE[4:6]}-{C.START_DATE[6:]}",
        end_date=f"{C.END_DATE[:4]}-{C.END_DATE[4:6]}-{C.END_DATE[6:]}",
        frequency="d", adjustflag=C.ADJUST_FLAG)
    if rs.error_code != "0":
        return None
    rows = []
    while rs.error_code == "0" and rs.next():
        rows.append(rs.get_row_data())
    if len(rows) < 30:
        return None
    # ⚠ 列名顺序必须与查询字段顺序一致：date,open,high,low,close,volume,amount,turn,pctChg,isST
    df = pd.DataFrame(rows, columns=["date", "open", "high", "low", "close",
                                     "volume", "amount", "turnover", "pct", "isST"])
    for col in ["open", "close", "high", "low", "volume", "amount", "turnover", "pct"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
    df = df.dropna(subset=["close"]).drop_duplicates(subset=["date"]).sort_values("date")
    return df.reset_index(drop=True)[STD_COLS + ["isST"]]


def fetch_one(code):
    """多源 failover：新浪（快）→ baostock（精确换手率，限流时自动跳过）。"""
    for fn in (fetch_sina, fetch_bs):
        try:
            df = fn(code)
            if df is not None and len(df) >= 30:
                return df
        except Exception:
            pass
    return None


def fetch_bench():
    import akshare as ak
    for code, sym in C.BENCHMARKS.items():
        p = os.path.join(C.DATA_BENCH, f"{code}.csv")
        if os.path.exists(p) and str(pd.read_csv(p)["date"].max()) >= "2026-10-15":
            log(f"bench {code} 已缓存，跳过")
            continue
        df = None
        for attempt, fn in enumerate([lambda: ak.stock_zh_index_daily(symbol=sym),
                                      lambda: ak.stock_zh_a_hist(symbol=code, period="daily",
                                                                  start_date=C.START_DATE,
                                                                  end_date=C.END_DATE, adjust="qfq")]):
            try:
                d = fn()
                if d is not None and not d.empty:
                    df = normalize_hist(d)
                    break
            except Exception as e:
                log(f"bench {code} 尝试{attempt + 1}失败: {e}")
            time.sleep(1.0)
        if df is None:
            log(f"bench {code} 全部方式失败！超额指标将不可用")
            continue
        df.to_csv(p, index=False)
        log(f"bench {code} OK {len(df)} 根 ({df['date'].min()} ~ {df['date'].max()})")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=int, default=0, help="只拉前 N 只")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--bench", action="store_true")
    args = ap.parse_args()

    if args.bench:
        fetch_bench()
        return

    codes = load_universe(args.sample if args.sample else None)
    names = load_name_map()
    log(f" universe {len(codes)} 只；抓取腾讯流通股本（换手率换算用）…")
    fetch_float_shares()

    ok = skip = fail = 0
    failed = []
    consec_fail = 0
    t0 = time.time()
    for i, code in enumerate(codes, 1):
        if cache_ok(code):
            skip += 1
            continue
        df = None
        # 自适应降级：连续失败 ≥3 次说明大概率在全局限流窗口内，每票只试 1 次、超时压到 20s，
        # 避免 1600 只票各耗 3 分钟；连续失败 10 次整轮终止，进度已在缓存里，稍后重跑续拉。
        attempts = 1 if consec_fail >= 3 else (C.RETRY_PER_STOCK + 1)
        wd_timeout = 20 if consec_fail >= 3 else C.STOCK_TIMEOUT
        for attempt in range(attempts):
            # 看门狗：fetch_one 放 daemon 线程里跑，超时即放弃本轮（挂起的 socket 线程泄漏无害）
            box = {}

            def _worker():
                try:
                    box["df"] = fetch_one(code)
                except Exception as e:
                    box["err"] = str(e)[:150]

            th = threading.Thread(target=_worker, daemon=True)
            th.start()
            th.join(wd_timeout)
            if th.is_alive():
                log(f" {code} 第{attempt + 1}次看门狗超时（>{wd_timeout}s，疑似限流挂起）")
            else:
                df = box.get("df")
                if df is not None and len(df) >= 30:
                    break
                if box.get("err"):
                    log(f" {code} 第{attempt + 1}次异常: {box['err']}")
            if attempt < attempts - 1:
                time.sleep(1.5 * (attempt + 1))
        if df is None or len(df) < 30:
            fail += 1
            failed.append(code)
            consec_fail += 1
            log(f" {code} ({names.get(code, '?')}) 拉取失败，记入 failed（连续失败 {consec_fail}）")
            if consec_fail >= 10:
                log("连续失败 10 次，判定为全局限流窗口，本轮终止。已拉取进度均已缓存，网络恢复后重跑 --all 自动续拉。")
                json.dump(failed, open(os.path.join(C.DATA_KLINES, "..", "failed.json"), "w"))
                with open(ADJ_MARKER, "w", encoding="utf-8") as f:
                    f.write(SRC_MARKER)
                sys.exit(3)
            if consec_fail == 5:
                log(" 连续失败 5 次，熔断：休眠 90s 并强制重新登录…")
                time.sleep(90)
                _bs_login(force=True)
        else:
            df.to_csv(os.path.join(C.DATA_KLINES, f"{code}.csv"), index=False)
            ok += 1
            consec_fail = 0
        if i % 25 == 0:
            el = time.time() - t0
            log(f" 进度 {i}/{len(codes)}  新拉{ok} 跳过{skip} 失败{fail}  已用{el / 60:.1f}min")
        time.sleep(C.SLEEP_BETWEEN)

    json.dump(failed, open(os.path.join(C.DATA_KLINES, "..", "failed.json"), "w"))
    with open(ADJ_MARKER, "w", encoding="utf-8") as f:
        f.write(SRC_MARKER)
    log(f"完成：新拉 {ok}，跳过 {skip}，失败 {fail}，总耗时 {(time.time() - t0) / 60:.1f}min")
    if failed:
        log(f"失败清单（前20）: {failed[:20]}")


if __name__ == "__main__":
    main()
