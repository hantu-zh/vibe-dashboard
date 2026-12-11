#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
sector_flow.py — 同花顺一级行业资金流采集（90 个行业）

输出：
  sector_flow.json                        当日最新快照（页面读取）
  sector_flow_history/YYYY-MM-DD.json     每日收盘快照归档（用于算连续流入天数）

口径说明（必须与前端 FLOW_CALIBER 保持一致）：
  流入 = 主动买入金额，流出 = 主动卖出金额，净额 = 流入 - 流出
  成交额 = 流入 + 流出（每笔成交必属主动买或主动卖，故两者之和即成交金额）

用法：
  python sector_flow.py                # 采集并写入快照
  python sector_flow.py --dry-run      # 只打印，不落盘
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = "http://data.10jqka.com.cn/funds/hyzjl/"
PAGES = [BASE, BASE + "page/2/"]
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
CST = timezone(timedelta(hours=8))

HIST_DIR = os.path.join(HERE, "sector_flow_history")
OUT_JSON = os.path.join(HERE, "sector_flow.json")


def fetch(url, retries=2):
    last = None
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA,
                "Referer": BASE,
                "Accept": "text/html,application/xhtml+xml",
                "Accept-Language": "zh-CN,zh;q=0.9",
            })
            with urllib.request.urlopen(req, timeout=15) as r:
                raw = r.read()
                if r.status != 200:
                    raise IOError("HTTP %s" % r.status)
                return raw.decode("gbk", "ignore")
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.2 * (i + 1))
    raise IOError("fetch failed %s: %s" % (url, last))


def parse_rows(html):
    """解析 tbody 内数据行 -> list[dict]"""
    if "<tbody>" in html:
        body = html.split("<tbody>")[-1]
    else:
        body = html
    rows = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S):
        tds = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)
        if len(tds) < 10:
            continue
        txt = [re.sub(r"<[^>]+>", "", x).replace("&nbsp;", " ").strip() for x in tds]
        m_code = re.search(r"/code/(\d+)/", tr)
        if not m_code:
            continue

        def num(s):
            s = s.replace(",", "").replace("%", "").strip()
            try:
                return float(s)
            except ValueError:
                return None

        rows.append({
            "code": m_code.group(1),
            "name": txt[1],
            "idx": num(txt[2]),
            "chg": num(txt[3]),
            "inflow": num(txt[4]),
            "outflow": num(txt[5]),
            "net": num(txt[6]),
            "companies": int(num(txt[7]) or 0),
            "leader": txt[8] if len(txt) > 8 else "",
            "leader_chg": num(txt[9]) if len(txt) > 9 else None,
            "leader_price": num(txt[10]) if len(txt) > 10 else None,
        })
    return rows


def collect():
    allrows, seen = [], set()
    for url in PAGES:
        html = fetch(url)
        page_rows = parse_rows(html)
        for r in page_rows:
            if r["code"] in seen:
                continue
            seen.add(r["code"])
            allrows.append(r)
        time.sleep(0.4)
    return allrows


def load_hist_days(exclude_date=None, limit=30):
    """返回 {date: {code: net}}，按日期升序，最多 limit 天"""
    if not os.path.isdir(HIST_DIR):
        return []
    files = sorted(f for f in os.listdir(HIST_DIR) if re.match(r"^\d{4}-\d{2}-\d{2}\.json$", f))
    out = []
    for f in files[-limit:]:
        d = f[:10]
        if d == exclude_date:
            continue
        try:
            with open(os.path.join(HIST_DIR, f), "r", encoding="utf-8") as fh:
                js = json.load(fh)
            out.append((d, {s["code"]: s.get("net") for s in js.get("sectors", [])}))
        except Exception:  # noqa: BLE001
            continue
    return out


def streak_days(code, today_net, hist):
    """连续净流入天数（含今日）。今日 net<=0 -> 0"""
    if today_net is None or today_net <= 0:
        return 0
    n = 1
    for _d, m in reversed(hist):
        v = m.get(code)
        if v is None or v <= 0:
            break
        n += 1
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force-date", default=None, help="YYYY-MM-DD，用于回补")
    args = ap.parse_args()

    now = datetime.now(CST)
    trade_date = args.force_date or now.strftime("%Y-%m-%d")

    print("[1/3] fetching 同花顺 hyzjl ...", flush=True)
    t0 = time.time()
    rows = collect()
    cost = time.time() - t0
    print("      got %d sectors in %.2fs" % (len(rows), cost), flush=True)
    if len(rows) < 80:
        print("!! 行数异常（<80），放弃写入", file=sys.stderr)
        return 2

    hist = load_hist_days(exclude_date=trade_date)
    for r in rows:
        r["streak"] = streak_days(r["code"], r.get("net"), hist)
        r["amount"] = None
        if r.get("inflow") is not None and r.get("outflow") is not None:
            r["amount"] = round(r["inflow"] + r["outflow"], 2)

    rows.sort(key=lambda x: (x.get("net") if x.get("net") is not None else -1e9), reverse=True)

    payload = {
        "generated_at": now.strftime("%Y-%m-%d %H:%M:%S"),
        "trade_date": trade_date,
        "source": "同花顺 数据中心 · 行业资金流（hyzjl）",
        "source_url": BASE,
        "caliber": "净额 = 流入 − 流出；流入/流出为主动买/主动卖金额；成交额 = 流入 + 流出",
        "unit": "亿元",
        "count": len(rows),
        "fetch_seconds": round(cost, 2),
        "history_days": len(hist),
        "sectors": rows,
    }

    if args.dry_run:
        print(json.dumps(payload, ensure_ascii=False, indent=1)[:2500])
        return 0

    os.makedirs(HIST_DIR, exist_ok=True)
    hist_path = os.path.join(HIST_DIR, "%s.json" % trade_date)
    with open(hist_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    with open(OUT_JSON, "w", encoding="utf-8", newline="\n") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))

    top_in = [s for s in rows[:3]]
    top_out = [s for s in rows[-3:]][::-1]
    print("[2/3] wrote %s (%d KB)" % (OUT_JSON, os.path.getsize(OUT_JSON) // 1024))
    print("[3/3] wrote %s   history=%d days" % (hist_path, len(hist)))
    print("      流入Top3: " + " | ".join("%s %+.2f亿" % (s["name"], s["net"]) for s in top_in))
    print("      流出Top3: " + " | ".join("%s %+.2f亿" % (s["name"], s["net"]) for s in top_out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
