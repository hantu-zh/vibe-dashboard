#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
sector_members.py — 采集同花顺 90 个一级行业的成分股（含流通市值/成交额/涨跌幅）

输出：sector_members.json
  { "generated_at":..., "trade_date":..., "count":90,
    "sectors": { "881178": { "name":"教育", "n":15, "members":[
        {"code":"003032","name":"传智教育","price":9.67,"chg":10.01,
         "mcap":3.5,"amount":0.96,"turnover":3.5} ] } } }

热力图用：方块大小 = mcap（流通市值，亿元），颜色 = chg（涨跌幅）
频率建议：每周一次（周日晚），不参与每日资金流快照。
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
CST = timezone(timedelta(hours=8))
OUT = os.path.join(HERE, "sector_members.json")
FLOW = os.path.join(HERE, "sector_flow.json")

# 按流通市值(field=3475914)降序，同花顺免费额度只开放前 5 页(100 只)
# 覆盖每个行业流通市值 Top100，热力图面积占比 >95%
SORT = "field/3475914/order/desc/"
URL1 = "http://q.10jqka.com.cn/thshy/detail/code/%s/" + SORT
URLN = "http://q.10jqka.com.cn/thshy/detail/code/%s/" + SORT + "page/%d/"
MAX_PAGES = 5


def fetch(url, retries=2):
    last = None
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA,
                "Referer": "http://q.10jqka.com.cn/thshy/",
                "Accept": "text/html,application/xhtml+xml",
                "Accept-Language": "zh-CN,zh;q=0.9",
            })
            with urllib.request.urlopen(req, timeout=15) as r:
                body = r.read()
                if r.status != 200:
                    raise IOError("HTTP %s" % r.status)
                return body.decode("gbk", "ignore")
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(0.8 * (i + 1))
    raise IOError("fetch fail %s: %s" % (url, last))


def num(s):
    """'0.96亿' -> 0.96 ; '1.2万' -> 0.00012(亿) ; '--' -> None"""
    if s is None:
        return None
    s = s.strip().replace(",", "")
    if s in ("", "--", "-", "—"):
        return None
    mul = 1.0
    if s.endswith("亿"):
        s = s[:-1]
    elif s.endswith("万"):
        s, mul = s[:-1], 0.0001
    try:
        return round(float(s) * mul, 4)
    except ValueError:
        return None


def parse(html):
    m = re.search(r"<tbody>(.*?)</tbody>", html, re.S)
    if not m:
        return [], 0
    rows = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", m.group(1), re.S):
        tds = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)
        if len(tds) < 13:
            continue
        t = [re.sub(r"<[^>]+>", "", x).strip() for x in tds]
        code = t[1]
        if not re.match(r"^\d{6}$", code):
            continue
        rows.append({
            "code": code,
            "name": t[2],
            "price": num(t[3]),
            "chg": num(t[4]),
            "turnover": num(t[7]),   # 换手 %
            "amount": num(t[10]),    # 成交额 亿
            "mcap": num(t[12]),      # 流通市值 亿
        })
    pages = 1
    pi = re.search(r'page_info">(\d+)/(\d+)', html)
    if pi:
        pages = int(pi.group(2))
    return rows, pages


def one_sector(code):
    html = fetch(URL1 % code)
    rows, pages = parse(html)
    time.sleep(0.25)
    for p in range(2, min(pages, MAX_PAGES) + 1):
        try:
            h2 = fetch(URLN % (code, p))
            r2, _ = parse(h2)
            rows.extend(r2)
        except Exception as e:  # noqa: BLE001
            print("   ! page %d of %s failed: %s" % (p, code, e), file=sys.stderr)
        time.sleep(0.25)
    # 去重
    seen, out = set(), []
    for r in rows:
        if r["code"] in seen:
            continue
        seen.add(r["code"])
        out.append(r)
    return code, out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=5)
    ap.add_argument("--only", default=None, help="只采某个行业代码，调试用")
    args = ap.parse_args()

    if not os.path.exists(FLOW):
        print("!! 缺 sector_flow.json，先跑 sector_flow.py", file=sys.stderr)
        return 2
    flow = json.load(open(FLOW, encoding="utf-8"))
    targets = [(s["code"], s["name"]) for s in flow["sectors"]]
    if args.only:
        targets = [t for t in targets if t[0] == args.only]

    print("采集 %d 个行业成分股，workers=%d" % (len(targets), args.workers), flush=True)
    t0 = time.time()
    result, done = {}, 0
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(one_sector, c): (c, n) for c, n in targets}
        for f in as_completed(futs):
            code, name = futs[f]
            try:
                c, members = f.result()
                result[c] = {"name": name, "n": len(members), "members": members}
                done += 1
                print("  [%d/%d] %s %s -> %d 只" % (done, len(targets), c, name, len(members)), flush=True)
            except Exception as e:  # noqa: BLE001
                print("  !! %s %s failed: %s" % (code, name, e), file=sys.stderr)

    cost = time.time() - t0
    total_stocks = sum(v["n"] for v in result.values())
    now = datetime.now(CST)
    payload = {
        "generated_at": now.strftime("%Y-%m-%d %H:%M:%S"),
        "trade_date": flow.get("trade_date"),
        "source": "同花顺 行业详情页（thshy/detail）",
        "count": len(result),
        "total_stocks": total_stocks,
        "fetch_seconds": round(cost, 1),
        "sectors": result,
    }
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    print("写入 %s  %d KB / %d 行业 / %d 只股票 / %.1fs"
          % (OUT, os.path.getsize(OUT) // 1024, len(result), total_stocks, cost))
    return 0


if __name__ == "__main__":
    sys.exit(main())
